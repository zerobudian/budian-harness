"""LAN sharing for the single local Budian Harness service.

The feature is intentionally runtime-only for access state: every process start
starts with sharing off, no pairing code and no trusted devices.  Only the
server-side service holds the live pairing code, device and session records.
"""

from __future__ import annotations

import html
import ipaddress
import math
import re
import secrets
import socket
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

LAN_SESSION_COOKIE = "budian_lan_session"
LAN_DEVICE_COOKIE = "budian_lan_device"
DEFAULT_MAX_ONLINE = 3
MIN_MAX_ONLINE = 1
MAX_ONLINE_CAP = 10
DEFAULT_CODE_TTL = 900.0  # 配对码 15 分钟有效
DEFAULT_ONLINE_TTL = 120.0
PAIR_FAILURE_WINDOW = 900.0  # 同一 IP 在 15 分钟内最多尝试 15 次
PAIR_FAILURE_LIMIT = 15
DEVICE_NAME_MAX = 40
DEVICE_TRUST_MAX_AGE = 30 * 24 * 60 * 60

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_RE = re.compile(r"^[A-Za-z0-9]{3}-?[A-Za-z0-9]{3}$")


class LanShareError(Exception):
    """A user-visible LAN sharing error with an HTTP status."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass
class _Device:
    id: str
    name: str
    trusted: bool
    created_at: float
    last_seen: float
    user_agent: str = ""
    # Trust is valid for DEVICE_TRUST_MAX_AGE from the moment it was granted;
    # records serialized before this field existed (None) are not trusted.
    trusted_at: float | None = None


@dataclass
class _Session:
    id: str
    token: str
    device_id: str
    peer_ip: str
    created_at: float
    last_seen: float


def is_loopback_host(host: str | None) -> bool:
    """Whether a socket peer/host is the local machine."""

    value = (host or "").strip().strip("[]").lower()
    if not value:
        return False
    if value == "localhost":
        return True
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        return address.is_loopback
    except ValueError:
        return False


def bind_supports_lan(host: str | None) -> bool:
    """Whether a uvicorn bind host can accept LAN connections."""

    value = (host or "").strip().strip("[]").lower()
    if not value or value == "localhost":
        return False
    if value in {"0.0.0.0", "::", "*"}:
        return True
    try:
        return not ipaddress.ip_address(value).is_loopback
    except ValueError:
        return True


def _usable_ipv4(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return bool(
        address.version == 4
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_unspecified
        and not address.is_reserved
    )


def lan_ipv4_addresses() -> list[str]:
    """Best-effort LAN IPv4 discovery, primary route first.

    The UDP connect does not send packets; it only asks the OS which source
    address would be used.  It is a much better hint than interface order.
    """

    primary: list[str] = []
    for target in (("8.8.8.8", 80), ("10.255.255.255", 80)):
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect(target)
                address = probe.getsockname()[0]
            finally:
                probe.close()
        except OSError:
            continue
        if _usable_ipv4(address) and address not in primary:
            primary.append(address)
    resolved: list[str] = []
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = item[4][0]
            if _usable_ipv4(address) and address not in primary and address not in resolved:
                resolved.append(address)
    except OSError:
        pass
    return primary + resolved


def normalize_pairing_code(value: str | None) -> str:
    """Return compact uppercase code, or raise a generic validation error."""

    raw = str(value or "").strip()
    if not _CODE_RE.fullmatch(raw):
        raise LanShareError("invalid_code", "配对码格式不正确，请输入 6 位字母数字（如 ABC-123）。", status_code=400)
    return raw.replace("-", "").upper()


def _format_code(compact: str) -> str:
    return f"{compact[:3]}-{compact[3:]}"


def _clean_device_name(value: str | None) -> str:
    text = " ".join(str(value or "").split())
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:DEVICE_NAME_MAX].strip()


def default_device_name(
    user_agent: str | None,
    *,
    platform: str | None = None,
    model: str | None = None,
) -> str:
    """A friendly default; users can override it on the pairing page."""

    model_name = _clean_device_name(model)
    if model_name:
        return model_name
    ua = (user_agent or "").lower()
    platform_name = (platform or "").strip().lower()
    if "iphone" in ua or "iphone" in platform_name:
        return "iPhone"
    if "ipad" in ua or "ipad" in platform_name:
        return "iPad"
    if "android" in ua or "android" in platform_name:
        return "Android 设备"
    if "macintosh" in ua or "mac os x" in ua or platform_name in {"macos", "mac os x"}:
        return "Mac"
    if "windows" in ua or platform_name == "windows":
        return "Windows 电脑"
    if "chrome os" in ua or platform_name == "chromeos":
        return "Chromebook"
    if "linux" in ua or platform_name == "linux":
        return "Linux 电脑"
    return "局域网设备"


class LanShareManager:
    """In-memory pairing, device trust and session manager for one app process."""

    def __init__(
        self,
        *,
        max_online: int = DEFAULT_MAX_ONLINE,
        code_ttl: float = DEFAULT_CODE_TTL,
        online_ttl: float = DEFAULT_ONLINE_TTL,
        now: Callable[[], float] | None = None,
        addresses_provider: Callable[[], list[str]] | None = None,
    ) -> None:
        self.enabled = False
        self.max_online = self._validate_max_online(max_online)
        self.code_ttl = max(5.0, float(code_ttl))
        self.online_ttl = max(10.0, float(online_ttl))
        self._now = now or time.time
        self._addresses_provider = addresses_provider or lan_ipv4_addresses
        self.pairing_code = ""
        self.code_issued_at = 0.0
        self._sessions: dict[str, _Session] = {}
        self._devices: dict[str, _Device] = {}
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._addresses_cache: tuple[float, list[str]] | None = None

    # ---- limits / clock helpers ---------------------------------------
    @staticmethod
    def _validate_max_online(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise LanShareError("invalid_limit", "最高同时在线数必须是整数。", status_code=400)
        if not MIN_MAX_ONLINE <= value <= MAX_ONLINE_CAP:
            raise LanShareError(
                "invalid_limit",
                f"最高同时在线数需在 {MIN_MAX_ONLINE}–{MAX_ONLINE_CAP} 之间。",
                status_code=400,
            )
        return value

    def bind_required(self, bind_host: str | None) -> bool:
        return not bind_supports_lan(bind_host)

    def available(self, bind_host: str | None) -> bool:
        return not self.bind_required(bind_host) and bool(self._addresses())

    def _addresses(self) -> list[str]:
        now = self._now()
        if self._addresses_cache is not None:
            cached_at, cached = self._addresses_cache
            if now - cached_at < 10.0:
                return list(cached)
        try:
            values = list(self._addresses_provider() or [])
        except Exception:  # noqa: BLE001 - discovery must never break requests
            values = []
        cleaned: list[str] = []
        for value in values:
            text = str(value).strip()
            if _usable_ipv4(text) and text not in cleaned:
                cleaned.append(text)
        self._addresses_cache = (now, cleaned)
        return list(cleaned)

    def is_local_host(self, hostname: str) -> bool:
        value = (hostname or "").strip().strip("[]").lower()
        if not value:
            return False
        addresses = self._addresses()
        if value in addresses:
            return True
        # Hostname / mDNS names are useful on some LANs; only accept the local
        # machine's own names while a LAN address actually exists.
        if addresses:
            try:
                own = socket.gethostname().strip().lower()
            except OSError:
                own = ""
            if own and value in {own, f"{own}.local"}:
                return True
        return False

    # ---- lane state ----------------------------------------------------
    def _normalize_pairing_code(self, value: str | None) -> str:
        return normalize_pairing_code(value)

    def _new_code(self) -> str:
        return _format_code("".join(secrets.choice(_CODE_ALPHABET) for _ in range(6)))

    def rotate_code(self) -> str:
        if not self.enabled:
            self.pairing_code = ""
            return ""
        self.pairing_code = self._new_code()
        self.code_issued_at = self._now()
        return self.pairing_code

    def _current_code(self, now: float) -> str:
        if not self.enabled:
            self.pairing_code = ""
            return ""
        if not self.pairing_code or now - self.code_issued_at >= self.code_ttl:
            return self.rotate_code()
        return self.pairing_code

    def _prune(self, now: float) -> None:
        expired = [
            token
            for token, session in self._sessions.items()
            if now - session.last_seen > self.online_ttl
        ]
        for token in expired:
            session = self._sessions.pop(token, None)
            if session is None:
                continue
            device = self._devices.get(session.device_id)
            if device is not None and session.last_seen > device.last_seen:
                device.last_seen = session.last_seen
        for device in self._devices.values():
            if device.trusted and self._trust_expired(device, now):
                device.trusted = False
                device.trusted_at = None
        if not self.enabled:
            self._sessions.clear()

    @staticmethod
    def _trust_expired(device: _Device, now: float) -> bool:
        trusted_at = device.trusted_at
        if (
            isinstance(trusted_at, bool)
            or not isinstance(trusted_at, (int, float))
            or not math.isfinite(float(trusted_at))
        ):
            # Legacy/corrupt records have no trustworthy grant time.
            return True
        return trusted_at > now or now - trusted_at >= DEVICE_TRUST_MAX_AGE

    def enable(self, max_online: int | None = None) -> None:
        if max_online is not None:
            self.set_max_online(max_online)
        if self.enabled:
            return
        self.enabled = True
        self._sessions.clear()
        self._devices.clear()
        self._failures.clear()
        self.rotate_code()

    def disable(self) -> None:
        self.enabled = False
        self.pairing_code = ""
        self.code_issued_at = 0.0
        self._sessions.clear()
        self._devices.clear()
        self._failures.clear()

    def set_max_online(self, value: Any) -> int:
        limit = self._validate_max_online(value)
        self.max_online = limit
        if not self.enabled:
            return limit
        now = self._now()
        self._prune(now)
        active = self._online_devices(now)
        if len(active) <= limit:
            return limit
        # Keep the most recently active devices when the owner lowers the cap.
        ordered = sorted(active.items(), key=lambda item: (item[1]["last_seen"], item[0]), reverse=True)
        for device_id, _info in ordered[limit:]:
            for token in [
                token
                for token, session in self._sessions.items()
                if session.device_id == device_id
            ]:
                self._sessions.pop(token, None)
            device = self._devices.get(device_id)
            if device is not None:
                device.last_seen = now
        return limit

    # ---- device/session lookup ----------------------------------------
    def _online_devices(self, now: float) -> dict[str, dict[str, Any]]:
        """Unique online devices with their most recent activity."""

        online: dict[str, dict[str, Any]] = {}
        for session in self._sessions.values():
            if now - session.last_seen > self.online_ttl:
                continue
            current = online.get(session.device_id)
            if current is None:
                online[session.device_id] = {
                    "last_seen": session.last_seen,
                    "connected_at": session.created_at,
                    "session_count": 1,
                }
            else:
                current["last_seen"] = max(current["last_seen"], session.last_seen)
                current["connected_at"] = min(current["connected_at"], session.created_at)
                current["session_count"] += 1
        return online

    def _create_session(
        self,
        device: _Device,
        *,
        peer_ip: str,
        now: float,
    ) -> _Session:
        session = _Session(
            id="lan-" + secrets.token_urlsafe(12),
            token=secrets.token_urlsafe(32),
            device_id=device.id,
            peer_ip=peer_ip,
            created_at=now,
            last_seen=now,
        )
        self._sessions[session.token] = session
        device.last_seen = now
        return session

    def authenticate_session(self, token: str | None) -> _Session | None:
        if not self.enabled or not token:
            return None
        now = self._now()
        self._prune(now)
        session = self._sessions.get(token)
        if session is None:
            return None
        session.last_seen = now
        device = self._devices.get(session.device_id)
        if device is not None:
            device.last_seen = now
        return session

    def touch_session(self, token: str | None) -> bool:
        return self.authenticate_session(token) is not None

    # ---- pairing / trust ----------------------------------------------
    def _record_failure(self, peer_ip: str, now: float) -> None:
        failures = self._failures[peer_ip]
        cutoff = now - PAIR_FAILURE_WINDOW
        while failures and failures[0] <= cutoff:
            failures.pop(0)
        failures.append(now)

    def _check_failures(self, peer_ip: str, now: float) -> None:
        failures = self._failures.get(peer_ip)
        if not failures:
            return
        cutoff = now - PAIR_FAILURE_WINDOW
        while failures and failures[0] <= cutoff:
            failures.pop(0)
        if len(failures) >= PAIR_FAILURE_LIMIT:
            retry_after = max(1, int(PAIR_FAILURE_WINDOW - (now - failures[0])) + 1)
            raise LanShareError(
                "too_many_attempts",
                f"尝试次数过多，请在 {retry_after} 秒后重试。",
                status_code=429,
                retry_after=retry_after,
            )

    def pair_with_code(
        self,
        code: str,
        *,
        device_id: str | None,
        device_name: str | None,
        user_agent: str | None,
        peer_ip: str,
        platform: str | None = None,
        model: str | None = None,
    ) -> tuple[_Session, _Device]:
        if not self.enabled:
            raise LanShareError("disabled", "局域网共享未开启。", status_code=403)
        now = self._now()
        self._prune(now)
        self._check_failures(peer_ip, now)
        try:
            compact = normalize_pairing_code(code)
        except LanShareError:
            self._record_failure(peer_ip, now)
            raise
        if not self.pairing_code or not secrets.compare_digest(
            compact, self.pairing_code.replace("-", "")
        ):
            self._record_failure(peer_ip, now)
            raise LanShareError("invalid_code", "配对码不正确，请查看主设备上的最新配对码。", status_code=401)
        # Expired codes must be rotated before a success can be accepted.
        current = self._current_code(now)
        if not secrets.compare_digest(compact, current.replace("-", "")):
            self._record_failure(peer_ip, now)
            raise LanShareError("invalid_code", "配对码不正确，请查看主设备上的最新配对码。", status_code=401)
        device = self._devices.get(device_id or "")
        online = self._online_devices(now)
        if device is None or device.id not in online:
            if len(online) >= self.max_online:
                raise LanShareError(
                    "online_limit",
                    f"在线设备已达上限（{self.max_online} 台），请先在主设备断开一台设备。",
                    status_code=403,
                )
        requested_name = _clean_device_name(device_name)
        if device is None:
            device = _Device(
                id=secrets.token_urlsafe(24),
                name=requested_name or default_device_name(user_agent, platform=platform, model=model),
                trusted=False,
                created_at=now,
                last_seen=now,
                user_agent=str(user_agent or "")[:300],
                trusted_at=None,
            )
            self._devices[device.id] = device
        elif requested_name:
            device.name = requested_name
        session = self._create_session(device, peer_ip=peer_ip, now=now)
        self._failures.pop(peer_ip, None)
        # 配对码在 15 分钟有效期内可继续给其他设备使用；自动轮换由定时器
        # 触发，且只影响后续配对，始终不触碰已配对的会话。
        return session, device

    def auto_login_trusted(
        self,
        device_id: str | None,
        *,
        peer_ip: str,
        user_agent: str | None = None,
    ) -> tuple[_Session, _Device] | None:
        if not self.enabled or not device_id:
            return None
        now = self._now()
        self._prune(now)
        device = self._devices.get(device_id)
        if device is None or not device.trusted:
            return None
        if self._trust_expired(device, now):
            # Expired trust must require a fresh pairing code; keep the device
            # record (now untrusted) so re-pairing can reuse its id.
            device.trusted = False
            device.trusted_at = None
            return None
        online = self._online_devices(now)
        if device.id not in online and len(online) >= self.max_online:
            raise LanShareError(
                "online_limit",
                f"在线设备已达上限（{self.max_online} 台），请先在主设备断开一台设备。",
                status_code=403,
            )
        if user_agent:
            device.user_agent = str(user_agent)[:300]
        session = self._create_session(device, peer_ip=peer_ip, now=now)
        return session, device

    def trust_device(self, device_id: str, trusted: bool = True) -> None:
        now = self._now()
        self._prune(now)
        device = self._devices.get(device_id)
        if device is None:
            raise LanShareError("device_not_found", "设备不存在或已离线。", status_code=404)
        device.trusted = bool(trusted)
        device.trusted_at = now if device.trusted else None

    def disconnect_device(self, device_id: str) -> None:
        """Kick a device. Untrusted devices must pair again; trusted ones keep trust."""

        device = self._devices.get(device_id)
        if device is None:
            raise LanShareError("device_not_found", "设备不存在或已离线。", status_code=404)
        now = self._now()
        for token in [
            token
            for token, session in self._sessions.items()
            if session.device_id == device_id
        ]:
            self._sessions.pop(token, None)
        device.last_seen = now
        if not device.trusted:
            # 未信任设备：忘掉设备记录，下一次打开页面必须重新输入配对码。
            self._devices.pop(device_id, None)
        # 信任设备：保留设备记录和 trust，下一次请求可用设备 cookie 免码恢复；
        # 要永久取消免配对，主端需点“取消免配对”。

    # ---- serialization -------------------------------------------------
    def state(
        self,
        *,
        port: int,
        bind_host: str | None,
        scheme: str = "http",
    ) -> dict[str, Any]:
        now = self._now()
        self._prune(now)
        self._current_code(now)
        online = self._online_devices(now)
        devices: list[dict[str, Any]] = []
        for device in self._devices.values():
            info = online.get(device.id)
            devices.append(
                {
                    "id": device.id,
                    "name": device.name,
                    "trusted": bool(device.trusted),
                    "trusted_at": device.trusted_at,
                    "online": info is not None,
                    "last_seen": info["last_seen"] if info is not None else device.last_seen,
                    "connected_at": info["connected_at"] if info is not None else None,
                    "session_count": info["session_count"] if info is not None else 0,
                }
            )
        devices.sort(
            key=lambda item: (
                not item["online"],
                not item["trusted"],
                -float(item["last_seen"] or 0),
                item["name"].lower(),
            )
        )
        addresses = self._addresses()
        bind_required = self.bind_required(bind_host)
        primary = addresses[0] if addresses else ""
        secure = scheme == "https"
        remote_scheme = "https" if secure else "http"
        return {
            "enabled": self.enabled,
            "available": bool(not bind_required and addresses),
            "bind_required": bind_required,
            "secure": secure,
            "port": int(port),
            "addresses": addresses,
            "address": f"{remote_scheme}://{primary}:{int(port)}" if primary else "",
            "pairing_code": self.pairing_code if self.enabled else "",
            "pairing_code_expires_in": max(
                0, int(round(self.code_issued_at + self.code_ttl - now))
            ) if self.enabled else 0,
            "code_ttl_seconds": int(self.code_ttl),
            "max_online": self.max_online,
            "max_online_min": MIN_MAX_ONLINE,
            "max_online_cap": MAX_ONLINE_CAP,
            "online_count": len(online),
            "devices": devices,
        }


_PAGE_STYLE = """
:root{color-scheme:light dark;--bg:#f5f7fb;--card:#fff;--ink:#1b2430;--muted:#637083;--line:#dfe6f0;--accent:#3479e3;--bad:#b5453a}
@media(prefers-color-scheme:dark){:root{--bg:#101720;--card:#182230;--ink:#eef3fa;--muted:#9aa9bd;--line:#2b394c;--accent:#7aa9ff;--bad:#ff9c8e}}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:20px;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
main{width:min(400px,100%);background:var(--card);border:1px solid var(--line);border-radius:18px;padding:26px;box-shadow:0 22px 50px -32px rgba(27,36,48,.55)}
h1{margin:0 0 8px;font-size:21px}
p{margin:8px 0;color:var(--muted)}
form{margin-top:18px}
label{display:block;margin-top:14px;font-size:13px;color:var(--muted)}
input{display:block;width:100%;margin-top:6px;padding:12px 13px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);font:16px/1.4 inherit;outline:none}
input:focus{border-color:var(--accent);box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 22%,transparent)}
.code{font:600 20px/1.2 ui-monospace,SFMono-Regular,Consolas,monospace;letter-spacing:.12em;text-align:center;text-transform:uppercase}
button{width:100%;margin-top:18px;padding:12px;border:0;border-radius:10px;background:var(--accent);color:#fff;font:600 15px/1.2 inherit;cursor:pointer}
.error{padding:10px 12px;border-radius:10px;background:color-mix(in srgb,var(--bad) 12%,transparent);color:var(--bad);font-size:13px}
.note{margin-top:16px;font-size:12px;line-height:1.55;color:var(--muted)}
.brand{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin-bottom:10px}
"""


def _page_shell(title: str, body: str) -> str:
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{html.escape(title)}</title><style>{_PAGE_STYLE}</style></head>"
        f"<body><main>{body}</main></body></html>"
    )


def render_pair_page(*, error: str = "", device_name: str = "") -> str:
    error_html = f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""
    name_value = html.escape(device_name, quote=True)
    body = (
        '<div class="brand">Budian Harness · 局域网访问</div>'
        "<h1>输入配对码</h1>"
        "<p>在主设备上打开「远程控制」，查看当前配对码。配对码大小写不限，连字符可省略。</p>"
        f"{error_html}"
        '<form method="post" action="/lan-pair">'
        "<label for=\"code\">配对码</label>"
        '<input class="code" id="code" name="code" maxlength="7" pattern="[A-Za-z0-9]{3}-?[A-Za-z0-9]{3}" '
        'placeholder="ABC-123" autocomplete="one-time-code" autocapitalize="characters" '
        'spellcheck="false" required autofocus aria-describedby="pairHint">'
        "<label for=\"deviceName\">设备名称（可选）</label>"
        '<input id="deviceName" name="device_name" maxlength="40" placeholder="例如：MacBook Pro" '
        f'value="{name_value}" autocomplete="off">'
        '<p class="note" id="pairHint">仅支持字母和数字，共 6 位；配对码 15 分钟内有效。已配对的设备在本次共享期间不会因配对码刷新而掉线。</p>'
        '<button type="submit">连接</button>'
        "</form>"
        '<p class="note">局域网连接走 HTTP 明文传输，同一网络中的其他人可能截获或篡改消息与文件。请只在可信网络中开启共享。</p>'
    )
    return _page_shell("局域网访问 · Budian Harness", body)


def render_lan_message_page(title: str, message: str) -> str:
    body = (
        '<div class="brand">Budian Harness · 局域网访问</div>'
        f"<h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(message)}</p>"
    )
    return _page_shell(title + " · Budian Harness", body)
