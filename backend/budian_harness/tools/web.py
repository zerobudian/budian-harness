from __future__ import annotations

import asyncio
import html as html_lib
import ipaddress
import json
import re
import socket
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from .base import ToolContext, ToolResult, ToolSpec, wrap_untrusted

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

# 直连抓取上限：2MB 原始字节 / 80k 输出字符，超长截断（与事件库存储上限协调）。
MAX_BYTES = 2_000_000
MAX_TEXT_CHARS = 80_000
FETCH_TIMEOUT = 20.0
DOH_TIMEOUT = 3.0
MAX_REDIRECTS = 3
MAX_URL_CHARS = 8192
USER_AGENT = "budian-harness/1.0"

_DROP_BLOCK = re.compile(r"<(script|style|noscript|template|svg)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_BLOCK_TAGS = re.compile(r"</?(p|div|br|li|ul|ol|tr|table|h[1-6]|section|article|blockquote|pre|dt|dd|hr)\b[^>]*>", re.IGNORECASE)
_ANY_TAG = re.compile(r"<[^>]+>")
_WS_RUN = re.compile(r"[ \t\r\f\v]+")


class FetchPolicyError(ValueError):
    """A target could not be proven safe for a direct request."""


class ResolverUnavailable(Exception):
    """The DoH transport failed before a usable answer was received."""


_FAKE_IP = ipaddress.ip_network("198.18.0.0/15")


def _is_fake_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return isinstance(ip, ipaddress.IPv4Address) and ip in _FAKE_IP


def _public_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not (getattr(ip, "scope_id", None) is not None or not ip.is_global
                or _is_fake_ip(ip)
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified
                or (isinstance(ip, ipaddress.IPv6Address)
                    and (ip.ipv4_mapped is not None or ip.sixtofour is not None
                         or ip.teredo is not None
                         or ip in ipaddress.ip_network("64:ff9b::/96")
                         or ip in ipaddress.ip_network("64:ff9b:1::/48"))))


def _dns_name(name: str) -> str:
    if not isinstance(name, str):
        raise FetchPolicyError("DoH 响应无效。")
    name = name.rstrip(".").lower()
    if len(name) > 253 or not name or any(
        not re.fullmatch(r"[a-z0-9_-]{1,63}", label) for label in name.split(".")
    ):
        raise FetchPolicyError("DoH 响应域名无效。")
    return name


def _send_doh_query(client: httpx.Client, request: Any, content_types: frozenset[str]) -> dict:
    response = client.send(request, stream=True)
    try:
        response_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if (response.status_code != 200 or response_type not in content_types
                or response.headers.get("content-encoding", "identity").lower() not in ("", "identity")):
            raise FetchPolicyError("DoH 响应无效。")
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > 65536:
                raise FetchPolicyError("DoH 响应过大。")
        try:
            result = json.loads(body)
        except (ValueError, UnicodeError) as exc:
            raise FetchPolicyError("DoH 响应无效。") from exc
        if not isinstance(result, dict):
            raise FetchPolicyError("DoH 响应无效。")
        return result
    finally:
        response.close()


def _cloudflare_query(client: httpx.Client, name: str, qtype: int) -> dict:
    # The TCP destination is a literal bootstrap IP, while Host and SNI retain
    # Cloudflare's identity for certificate verification. No system DNS/proxy.
    request = client.build_request(
        "GET", "https://1.1.1.1/dns-query", params={"name": name, "type": str(qtype)},
        headers={"Host": "cloudflare-dns.com", "Accept": "application/dns-json", "Accept-Encoding": "identity"},
    )
    request.extensions["sni_hostname"] = "cloudflare-dns.com"
    return _send_doh_query(client, request, frozenset({"application/dns-json"}))


def _resolve_via_doh(host: str, query) -> list:
    """Resolve both families via a DoH query function, following bounded CNAMEs."""
    import httpx  # only web_fetch needs the HTTP client; keep imports off the boot path

    addresses = []
    try:
        with httpx.Client(timeout=min(DOH_TIMEOUT, FETCH_TIMEOUT / 2), trust_env=False, follow_redirects=False) as client:
            for qtype in (1, 28):
                name = _dns_name(host)
                seen = set()
                for _ in range(9):
                    if name in seen:
                        raise FetchPolicyError("DoH CNAME 循环。")
                    seen.add(name)
                    result = query(client, name, qtype)
                    if type(result.get("Status")) is not int or result["Status"] != 0 or result.get("TC") is not False:
                        raise FetchPolicyError("DoH 响应状态无效。")
                    questions = result.get("Question")
                    if (not isinstance(questions, list) or len(questions) != 1 or not isinstance(questions[0], dict)
                            or _dns_name(questions[0].get("name")) != name
                            or type(questions[0].get("type")) is not int or questions[0]["type"] != qtype):
                        raise FetchPolicyError("DoH 问题不匹配。")
                    records = result.get("Answer", [])
                    if not isinstance(records, list) or len(records) > 128:
                        raise FetchPolicyError("DoH 应答无效。")
                    by_name = {}
                    for record in records:
                        if not isinstance(record, dict) or type(record.get("type")) is not int or record["type"] not in (1, 28, 5):
                            raise FetchPolicyError("DoH 记录无效。")
                        owner = _dns_name(record.get("name"))
                        kind, data = record["type"], record.get("data")
                        if kind == 5:
                            value = _dns_name(data)
                        else:
                            if not isinstance(data, str):
                                raise FetchPolicyError("DoH 地址无效。")
                            value = ipaddress.ip_address(data)
                            if value.version != (4 if kind == 1 else 6) or not _public_address(value):
                                raise FetchPolicyError("拒绝访问非公网地址。")
                        by_name.setdefault(owner, []).append((kind, value))
                    current = name
                    local_seen = set()
                    while current in by_name:
                        if current in local_seen:
                            raise FetchPolicyError("DoH CNAME 循环。")
                        local_seen.add(current)
                        entries = by_name.pop(current)
                        aliases = [value for kind, value in entries if kind == 5]
                        ips = [value for kind, value in entries if kind != 5]
                        if aliases:
                            if len(aliases) != 1 or ips:
                                raise FetchPolicyError("DoH CNAME 无效。")
                            current = aliases[0]
                        else:
                            if any(kind != qtype for kind, _ in entries):
                                raise FetchPolicyError("DoH 地址类型无效。")
                            addresses.extend(ips)
                            break
                    if by_name:
                        raise FetchPolicyError("DoH 应答包含无关记录。")
                    if current != name and current not in local_seen:
                        name = current
                        continue
                    break
                else:
                    raise FetchPolicyError("DoH CNAME 过长。")
        if not addresses:
            raise FetchPolicyError("DoH 未返回公网地址。")
        return addresses
    except FetchPolicyError:
        raise
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        raise ResolverUnavailable("DoH 传输不可用。") from exc
    except (httpx.HTTPError, ValueError, TypeError, UnicodeError) as exc:
        raise FetchPolicyError("无法安全使用 DoH 解析主机。") from exc


def _cloudflare_resolve(host: str) -> list:
    """Resolve both families via verified Cloudflare DoH, following bounded CNAMEs."""
    return _resolve_via_doh(host, _cloudflare_query)


_DOH_HOST_ENDPOINTS = (
    ("https://cloudflare-dns.com/dns-query", frozenset({"application/dns-json"})),
    ("https://dns.google/resolve", frozenset({"application/dns-json", "application/json"})),
)


def _host_doh_query(client: httpx.Client, endpoint: str, name: str, qtype: int,
                    content_types: frozenset[str]) -> dict:
    request = client.build_request(
        "GET", endpoint, params={"name": name, "type": str(qtype)},
        headers={"Accept": "application/dns-json", "Accept-Encoding": "identity"},
    )
    return _send_doh_query(client, request, content_types)


def _hostname_doh_resolve(host: str) -> list:
    """Re-resolve through a trusted DoH provider addressed by hostname.

    This path is only used when the local resolver returned fake-IP addresses.
    Reaching the DoH provider may itself use that local resolver, but TLS
    certificate verification authenticates the provider and every answer is
    strictly validated before use. Transport failures may try the next
    provider; malformed or unsafe answers fail closed without fallback.
    """
    last_error = None
    for endpoint, content_types in _DOH_HOST_ENDPOINTS:
        def query(client, name, qtype, endpoint=endpoint, content_types=content_types):
            return _host_doh_query(client, endpoint, name, qtype, content_types)
        try:
            return _resolve_via_doh(host, query)
        except ResolverUnavailable as exc:
            last_error = exc
    raise ResolverUnavailable("受控 DoH 传输不可用。") from last_error


def _resolve_target(raw: str) -> tuple[str, str]:
    """Validate every DNS answer and return the URL and one pinned address."""
    import httpx

    url = str(raw or "").strip()
    if len(url) > MAX_URL_CHARS:
        raise FetchPolicyError(f"URL 超过 {MAX_URL_CHARS} 字符上限。")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if parsed.scheme not in {"http", "https"}:
            raise FetchPolicyError("仅支持 http/https URL。")
        if not host:
            raise FetchPolicyError("URL 缺少主机名。")
        if parsed.username is not None or parsed.password is not None:
            raise FetchPolicyError("URL 不允许包含用户凭据。")
        # Reject ambiguous or malformed URL syntax before asking DNS.
        normalized = httpx.URL(url)
        host = normalized.raw_host.decode("ascii")
    except (ValueError, UnicodeError, httpx.InvalidURL) as exc:
        if isinstance(exc, FetchPolicyError):
            raise
        raise FetchPolicyError("URL 格式无效。") from exc
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        addresses = [literal]
    else:
        try:
            addresses = _cloudflare_resolve(host)
        except ResolverUnavailable:
            # Only transport failure permits fallback; never bypass an unsafe answer.
            try:
                infos = socket.getaddrinfo(host, port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
                addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
            except (OSError, ValueError, IndexError, TypeError) as exc:
                raise FetchPolicyError("无法安全解析主机。") from exc
            # Some networks (notably Android fake-IP proxies) make the local
            # resolver return 198.18.0.0/15 for public domains. Never treat
            # those addresses as safe or connect to them; re-resolve through a
            # controlled DoH provider and validate every returned address.
            if any(_is_fake_ip(ip) for ip in addresses):
                if any(not _public_address(ip) and not _is_fake_ip(ip) for ip in addresses):
                    raise FetchPolicyError("拒绝访问非公网地址：web_fetch 只允许抓取公网页面。")
                try:
                    addresses = _hostname_doh_resolve(host)
                except (ResolverUnavailable, FetchPolicyError) as exc:
                    raise FetchPolicyError(f"本机 DNS 返回 fake-IP 保留段，DoH 复核失败：{exc}") from exc
    if not addresses:
        raise FetchPolicyError("无法安全解析主机。")
    if any(not _public_address(ip) for ip in addresses):
        raise FetchPolicyError("拒绝访问非公网地址：web_fetch 只允许抓取公网页面。")
    return url, str(addresses[0])


def _guard_url(raw: str) -> str:
    return _resolve_target(raw)[0]


def _html_to_text(page: str) -> tuple[str, str]:
    """Extract (title, readable text) from an HTML page; zero dependencies."""
    title_match = _TITLE_RE.search(page)
    title = html_lib.unescape(title_match.group(1)).strip()[:1000] if title_match else ""
    body = _DROP_BLOCK.sub(" ", page)
    body = _BLOCK_TAGS.sub("\n", body)
    body = _ANY_TAG.sub(" ", body)
    body = html_lib.unescape(body)
    lines = []
    for line in body.split("\n"):
        line = _WS_RUN.sub(" ", line).strip()
        if line:
            lines.append(line)
    text = "\n".join(lines)
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + "\n\n[truncated]"
    return title, text


async def _direct_fetch(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Bound the whole request including DNS and all redirects."""
    async with asyncio.timeout(FETCH_TIMEOUT):
        return await _direct_fetch_inner(url, transport=transport)


async def _direct_fetch_inner(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    import httpx

    target = url
    for hop in range(MAX_REDIRECTS + 1):
        target, address = await asyncio.to_thread(_resolve_target, target)
        final_url = target
        # A fresh pool per hop prevents sharing an IP-keyed TLS connection
        # between different hostnames with different certificate identities.
        async with httpx.AsyncClient(
            timeout=FETCH_TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5", "Accept-Encoding": "identity"},
            transport=transport,
        ) as client:
            request = client.build_request("GET", target)
            hostname = request.url.raw_host.decode("ascii")
            # Build first to preserve the original authority in Host; only the
            # TCP destination changes. httpcore uses this for SNI and TLS checks.
            request.url = request.url.copy_with(host=address)
            request.extensions["sni_hostname"] = hostname
            response = await client.send(request, stream=True)
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError(f"HTTP {response.status_code} 缺少 Location 头。")
                    # 相对地址补全后逐跳复检（防重定向绕过 SSRF 守卫）。
                    if hop == MAX_REDIRECTS:
                        raise FetchPolicyError(f"重定向超过 {MAX_REDIRECTS} 次上限。")
                    try:
                        target = str(httpx.URL(target).join(location))
                    except (ValueError, httpx.InvalidURL) as exc:
                        raise FetchPolicyError("重定向地址无效。") from exc
                    continue
                if response.status_code >= 400:
                    raise ValueError(f"HTTP {response.status_code}：{response.reason_phrase}")
                # 不接受压缩响应，避免解压炸弹在大小检查前占用大量内存。
                encoding = response.headers.get("content-encoding", "identity").strip().lower()
                if encoding not in {"", "identity"}:
                    raise ValueError("不支持压缩响应，请求已中止。")
                chunks: list[bytes] = []
                total = 0
                truncated = False
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total >= MAX_BYTES:
                        chunks.append(chunk[: MAX_BYTES - (total - len(chunk))])
                        truncated = True
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks)
                content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                decoded = raw.decode("utf-8", "replace")
                if "html" in content_type:
                    title, text = _html_to_text(decoded)
                else:
                    title, text = "", decoded[:MAX_TEXT_CHARS] + ("\n\n[truncated]" if len(decoded) > MAX_TEXT_CHARS else "")
                return {
                    "title": title,
                    "text": text if text.strip() else "(页面没有可读文本，可能是纯前端渲染页)",
                    "final_url": final_url,
                    "status": response.status_code,
                    "content_type": content_type,
                    "bytes": len(raw),
                    "truncated": truncated,
                    "via": "direct",
                }
            finally:
                await response.aclose()
    raise ValueError(f"重定向超过 {MAX_REDIRECTS} 次上限。")


def _client(ctx: ToolContext):
    runtime = getattr(ctx, "runtime", None)
    return getattr(runtime, "search_client", None) if runtime else None


class WebSearchTool:
    spec = ToolSpec(
        name="web_search",
        description=(
            "使用 DeepSeek Search API 搜索实时网页，返回标题、URL、摘要与可选正文。"
            "适合需要最新信息或核实事实时使用。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索词，最多 128 字符"},
                "count": {"type": "integer", "minimum": 1, "maximum": 50, "description": "结果数，默认 10"},
                "need_content": {"type": "boolean", "description": "是否返回网页正文，默认 false"},
            },
            "required": ["query"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        client = _client(ctx)
        if client is None:
            return ToolResult("未配置 DeepSeek Search API Key，无法联网搜索。", is_error=True)
        try:
            payload = await client.search(
                str(args["query"]),
                count=int(args.get("count", 10) or 10),
                need_content=bool(args.get("need_content")),
            )
        except Exception as exc:  # noqa: BLE001 - tool boundary
            # The search API is a third party: its error text may quote remote
            # content, so it is marked as data too.
            return ToolResult(wrap_untrusted(f"搜索失败：{exc}"), is_error=True)
        results = payload.get("results") or []
        if not results:
            return ToolResult("没有搜索到结果。")
        lines = [f"搜索到 {len(results)} 条结果："]
        for index, item in enumerate(results, start=1):
            title = item.get("title") or "(no title)"
            url = item.get("url") or ""
            summary = item.get("summary") or item.get("snippet") or ""
            lines.append(f"{index}. {title}\n   {url}\n   {summary[:800]}")
            content = item.get("content")
            if content:
                lines.append(f"   正文：{str(content)[:1500]}")
        text = "\n".join(lines)
        if len(text) > 50_000:
            text = text[:50_000] + "\n\n[truncated]"
        return ToolResult(wrap_untrusted(text), data={"results": results})


class WebFetchTool:
    """读取已知 URL 的网页正文。

    主路径为后端原生直连抓取（模型只传 url，不依赖任何搜索 API，任何供应商可用）；
    直连以非安全原因失败且配置了 DeepSeek Key 时，自动回退 DeepSeek Fetch API（可渲染 JS 页）。
    SSRF 守卫：只允许公网地址，内网/本机一律拒绝；被安全策略拒绝的地址不会发送到远端。
    域名默认发送至 Cloudflare DoH；仅传输不可用时回退系统 DNS，
    系统 DNS 返回 fake-IP 保留段时改用受控 DoH 复核；所有解析结果仍必须为
    公网地址，无效或不安全的应答直接拒绝。
    """

    spec = ToolSpec(
        name="web_fetch",
        description=(
            "读取一个已知 URL 的网页，返回标题与正文文本。"
            "默认由后端直接抓取公网页面（不依赖搜索 API）；直连以非安全原因失败且已配置 DeepSeek Key 时，"
            "自动回退 DeepSeek Fetch API。被安全策略拒绝的地址不会发送到远端。"
            "域名默认使用 Cloudflare DoH 解析，传输不可用时回退系统 DNS；"
            "系统 DNS 返回 fake-IP 保留段时改用受控 DoH 复核，不安全应答将被拒绝。"
            "适合查阅官方文档、API 说明等已知地址的内容，不要凭记忆猜测网页内容。"
        ),
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "http(s) 公网 URL，最多 8192 字符"}},
            "required": ["url"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        url = str(args.get("url") or "").strip()
        if not url:
            return ToolResult("缺少 url 参数。", is_error=True)
        direct_error = ""
        safety_error = False
        try:
            payload = await _direct_fetch(url)
        except FetchPolicyError as exc:
            # A local safety rejection must not be forwarded to the remote
            # Fetch API, whose resolver/redirect handling we cannot pin.
            safety_error = True
            direct_error = str(exc) or type(exc).__name__
            payload = None
        except TimeoutError:
            direct_error = f"抓取超时（{FETCH_TIMEOUT:g} 秒）"
            payload = None
        except Exception as exc:  # noqa: BLE001 - tool boundary
            direct_error = str(exc) or type(exc).__name__
            payload = None
        if payload is not None:
            title = payload.get("title") or ""
            head = (f"# {title}\n" if title else "")
            meta = (
                f"[直连抓取 · HTTP {payload.get('status')}"
                f"{' · 截断' if payload.get('truncated') else ''}"
                f" · {payload.get('bytes', 0)}B · {payload.get('content_type') or '未知类型'}]\n"
            )
            return ToolResult(
                wrap_untrusted(head + meta + str(payload.get("text") or "")),
                data={"title": title, "url": url, "via": "direct", "final_url": payload.get("final_url")},
            )
        if not safety_error:
            client = _client(ctx)
            if client is not None:
                try:
                    fallback = await client.fetch(url)
                    if not isinstance(fallback, dict):
                        raise ValueError("Fetch API returned a non-object payload")
                except Exception as exc:  # noqa: BLE001 - third-party boundary
                    return ToolResult(
                        wrap_untrusted(
                            f"直连抓取失败：{direct_error}\nDeepSeek Fetch API 回退也失败：{exc}"
                        ),
                        is_error=True,
                    )
                title = fallback.get("title") or ""
                content = fallback.get("content") or ""
                text = (f"# {title}\n\n" if title else "") + str(content)
                if len(text) > MAX_TEXT_CHARS:
                    text = text[:MAX_TEXT_CHARS] + "\n\n[truncated]"
                return ToolResult(
                    wrap_untrusted(
                        f"直连抓取失败：{direct_error}\n[已回退 DeepSeek Fetch API]\n{text}"
                    ),
                    data={"title": title, "url": url, "via": "deepseek-fetch"},
                )
        # The error text can quote the remote server (status line, body), so it
        # is untrusted data just like a successful page.
        reason = (
            "（安全原因，未发送到远端 Fetch API。）"
            if safety_error
            else "（未配置 DeepSeek Search API Key，无回退路径。）"
        )
        return ToolResult(
            wrap_untrusted(f"直连抓取失败：{direct_error}\n{reason}"),
            is_error=True,
        )
