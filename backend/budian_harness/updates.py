"""Source-update checks and maintenance-worker orchestration.

The Cloudflare Pages manifest is only a pointer.  It must name the pinned
GitHub repository, a commit, and the sha256 of that commit's source archive.
The maintenance worker downloads the archive from the pinned repository,
verifies sha256, and applies those bytes; it never checks out the manifest's
commit directly.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .process_liveness import process_alive

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX hosts
    fcntl = None  # type: ignore[assignment]

DEFAULT_MANIFEST_URL = "https://budian-updates.pages.dev/latest.json"
PINNED_REPO_URL = "https://github.com/zerobudian/budian-harness"
RELEASES_URL = f"{PINNED_REPO_URL}/releases/latest"
CHECK_INTERVAL_SECONDS = 60 * 60
MAX_MANIFEST_BYTES = 256 * 1024
MAX_CHANGELOG_ENTRIES = 20
MAX_CHANGELOG_CHANGES = 30
# 更新锁存活性：worker 周期性刷新 heartbeat_epoch；超时未刷新视为陈旧。
# backend 自己持有锁的窗口（从启动 worker 到 worker 注册 worker_pid）用较短的宽限。
LOCK_HEARTBEAT_INTERVAL = 2.0
LOCK_HEARTBEAT_TIMEOUT = 120.0
LOCK_BACKEND_GRACE = 60.0


class UpdateError(Exception):
    """A user-visible update failure."""


def utc_iso(epoch: float | None = None) -> str:
    value = time.time() if epoch is None else epoch
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat(timespec="seconds")


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        fd = os.open(temp, flags, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def pid_alive(pid: int | None) -> bool:
    """Backward-compatible name for the shared portable liveness probe."""

    return process_alive(pid)


def parse_version(value: Any) -> tuple[int, int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-(\d+))?", value.strip())
    if not match:
        return None
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
        int(match.group(4) or 0),
    )


def version_is_newer(remote: Any, local: Any) -> bool:
    remote_key = parse_version(remote)
    local_key = parse_version(local)
    return bool(remote_key is not None and local_key is not None and remote_key > local_key)


_APP_VERSION_CACHE: dict[tuple[str, int, int, int, int, int], str | None] = {}


def read_app_version(ui_dir: Path | None) -> str | None:
    if ui_dir is None:
        return None
    path = Path(ui_dir) / "settings-page.js"
    try:
        info = path.stat()
    except OSError:
        return None
    # st_ctime_ns catches same-inode/same-size rewrites that preserve mtime
    # (e.g. tools restoring the original timestamp after updating the file).
    key = (
        str(path),
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )
    if key in _APP_VERSION_CACHE:
        return _APP_VERSION_CACHE[key]
    try:
        source = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"const\s+APP_VERSION\s*=\s*['\"]([^'\"]+)['\"]", source)
    version = match.group(1) if match else None
    if len(_APP_VERSION_CACHE) >= 64:
        _APP_VERSION_CACHE.clear()
    _APP_VERSION_CACHE[key] = version
    return version


def _clean_text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def normalize_manifest(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise UpdateError("更新清单格式无效")
    product = payload.get("product")
    if product is not None and product != "budian-harness":
        raise UpdateError("更新清单产品标识不匹配")
    version = _clean_text(payload.get("version"), 64)
    if parse_version(version) is None:
        raise UpdateError("更新清单版本号无效")
    source = payload.get("source")
    if not isinstance(source, dict):
        raise UpdateError("更新清单缺少源码信息")
    repo = _clean_text(source.get("repo"), 300).rstrip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    parsed_repo = urlsplit(repo)
    if (
        parsed_repo.scheme != "https"
        or parsed_repo.hostname != "github.com"
        or parsed_repo.path.rstrip("/") != "/zerobudian/budian-harness"
    ):
        raise UpdateError("更新清单仓库不是固定官方仓库")
    commit = _clean_text(source.get("commit"), 64).lower()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise UpdateError("更新清单提交号无效")
    sha256 = _clean_text(source.get("sha256"), 64).lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise UpdateError("更新清单缺少有效的源码包 sha256")
    archive_url = _clean_text(source.get("url"), 500) or f"{PINNED_REPO_URL}/archive/{commit}.tar.gz"
    expected_archive_url = f"{PINNED_REPO_URL}/archive/{commit}.tar.gz"
    if archive_url != expected_archive_url:
        raise UpdateError("更新清单源码包地址与固定仓库/提交不一致")
    branch = _clean_text(source.get("branch"), 120) or "main"
    if (
        not re.fullmatch(r"[A-Za-z0-9._/-]+", branch)
        or ".." in branch
        or branch.startswith("/")
        or branch.endswith("/")
    ):
        raise UpdateError("更新清单分支名无效")
    changelog: list[dict[str, Any]] = []
    raw_changelog = payload.get("changelog")
    if isinstance(raw_changelog, list):
        for item in raw_changelog[:MAX_CHANGELOG_ENTRIES]:
            if not isinstance(item, dict):
                continue
            changes = []
            raw_changes = item.get("changes")
            if isinstance(raw_changes, list):
                changes = [
                    _clean_text(change, 500)
                    for change in raw_changes[:MAX_CHANGELOG_CHANGES]
                    if _clean_text(change, 500)
                ]
            changelog.append({
                "version": _clean_text(item.get("version"), 64),
                "date": _clean_text(item.get("date"), 40),
                "changes": changes,
            })
    return {
        "version": version,
        "released_at": _clean_text(payload.get("released_at"), 80),
        "changelog": changelog,
        "source": {
            "type": "github-archive",
            "repo": PINNED_REPO_URL,
            "url": archive_url,
            "branch": branch,
            "commit": commit,
            "sha256": sha256,
        },
        "commit": commit,
    }


def fetch_manifest(url: str, timeout: float = 6.0) -> dict[str, Any]:
    if urlsplit(url).scheme != "https":
        raise UpdateError("更新清单地址必须使用 HTTPS")
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "budian-harness-updater/1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise UpdateError(f"更新服务器返回 HTTP {response.status}")
            raw = response.read(MAX_MANIFEST_BYTES + 1)
    except UpdateError:
        raise
    except Exception as exc:
        name = type(exc).__name__
        raise UpdateError(f"无法连接更新服务器（{name}）") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateError("更新清单过大")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise UpdateError("更新清单不是有效 JSON") from exc
    return normalize_manifest(payload)


class UpdateManager:
    def __init__(
        self,
        *,
        data_dir: Path,
        ui_dir: Path | None,
        host: str = "127.0.0.1",
        port: int = 8787,
        mock: bool = False,
        serve_ui: bool = True,
        open_browser: bool = False,
        parent_pid: int | None = None,
        manifest_url: str | None = None,
        now: Any = None,
        fetcher: Any = None,
        https: bool | None = None,
    ) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.ui_dir = Path(ui_dir).expanduser().resolve() if ui_dir else None
        self.repo_root = self.ui_dir.parent if self.ui_dir else None
        self.host = host
        self.port = port
        self.mock = mock
        self.serve_ui = serve_ui
        self.open_browser = open_browser
        self.parent_pid = parent_pid
        self.manifest_url = manifest_url or os.getenv(
            "BUDIAN_UPDATE_MANIFEST_URL", DEFAULT_MANIFEST_URL
        )
        self._now = now or time.time
        self._fetcher = fetcher or (lambda url: fetch_manifest(url))
        if https is None:
            env_flag = os.getenv("BUDIAN_HTTPS", "").strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
            https = "--https" in sys.argv[1:] or env_flag
        self.https = bool(https)
        self.state_path = self.data_dir / "update-state.json"
        self.status_path = self.data_dir / "update-status.json"
        self.lock_path = self.data_dir / "update.lock"

    # ---- inspection -----------------------------------------------------
    def current_version(self) -> str | None:
        return read_app_version(self.ui_dir)

    def can_apply(self) -> bool:
        return bool(self.repo_root and (self.repo_root / ".git").exists())

    def _load_state(self) -> dict[str, Any]:
        state = load_json(self.state_path)
        latest = state.get("latest")
        return {
            "last_check_at": state.get("last_check_at"),
            "last_check_epoch": state.get("last_check_epoch"),
            "latest": latest if isinstance(latest, dict) else None,
            "skipped_version": state.get("skipped_version"),
            "skipped_at": state.get("skipped_at"),
        }

    def _save_state(self, state: dict[str, Any]) -> None:
        atomic_write_json(self.state_path, state)

    def _run_git(self, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
        if not self.repo_root:
            raise UpdateError("未找到源码仓库")
        try:
            return subprocess.run(
                ["git", "-C", str(self.repo_root), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise UpdateError("无法执行 Git 命令") from exc

    def _local_contains_commit(self, commit: Any) -> bool:
        if not self.repo_root or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-fA-F]{7,40}", commit):
            return False
        try:
            result = self._run_git("merge-base", "--is-ancestor", commit, "HEAD")
        except UpdateError:
            return False
        return result.returncode == 0

    def _describe(
        self,
        state: dict[str, Any],
        *,
        checked: bool = False,
        throttled: bool = False,
        force: bool = False,
    ) -> dict[str, Any]:
        current = self.current_version()
        latest = state.get("latest")
        available = False
        local_ahead = False
        if isinstance(latest, dict):
            available = version_is_newer(latest.get("version"), current)
            if available and self._local_contains_commit(latest.get("commit")):
                # The checkout already contains the manifest commit, so the
                # numeric version is not evidence that an update would add
                # anything. Never prompt developers to "update" backwards.
                available = False
                local_ahead = True
        skipped_version = state.get("skipped_version")
        skipped = bool(available and latest and skipped_version == latest.get("version"))
        return {
            "current_version": current,
            "latest": latest,
            "update_available": available,
            "local_ahead": local_ahead,
            "skipped": skipped,
            "skipped_version": skipped_version,
            "checked": checked,
            "throttled": throttled,
            "should_prompt": bool(checked and available and (force or not skipped)),
            "last_check_at": state.get("last_check_at"),
            "last_check_epoch": state.get("last_check_epoch"),
            "can_apply": self.can_apply(),
            "release_url": RELEASES_URL,
        }

    def snapshot(self) -> dict[str, Any]:
        return self._describe(self._load_state())

    # ---- check / skip ---------------------------------------------------
    def check(self, force: bool = False) -> dict[str, Any]:
        state = self._load_state()
        now = float(self._now())
        last_epoch = state.get("last_check_epoch")
        if (
            not force
            and isinstance(last_epoch, (int, float))
            and now - float(last_epoch) < CHECK_INTERVAL_SECONDS
        ):
            return self._describe(state, checked=False, throttled=True)
        latest = self._fetcher(self.manifest_url)
        state["last_check_epoch"] = now
        state["last_check_at"] = utc_iso(now)
        state["latest"] = latest
        self._save_state(state)
        return self._describe(state, checked=True, force=force)

    def skip(self, version: str) -> dict[str, Any]:
        state = self._load_state()
        described = self._describe(state)
        latest = state.get("latest")
        if not isinstance(latest, dict) or latest.get("version") != version:
            raise UpdateError("更新清单已变化，请重新检查更新")
        if not described.get("update_available"):
            raise UpdateError("当前没有可跳过的更新")
        state["skipped_version"] = version
        state["skipped_at"] = utc_iso(float(self._now()))
        self._save_state(state)
        return self._describe(state)

    # ---- status / lock --------------------------------------------------
    def status(self) -> dict[str, Any]:
        status = load_json(self.status_path)
        defaults: dict[str, Any] = {
            "state": "idle",
            "current_version": self.current_version(),
            "target_version": None,
            "message": "",
            "error": None,
            "rolled_back": False,
            "started_at": None,
            "updated_at": None,
        }
        defaults.update(status)
        if defaults.get("state") == "completed":
            # Success status files written by an older worker carried the
            # pre-update version.  Always surface the live checkout version.
            defaults["current_version"] = self.current_version()
        return defaults

    def _write_status(self, **fields: Any) -> dict[str, Any]:
        current = load_json(self.status_path)
        current.update(fields)
        current["updated_at"] = utc_iso(float(self._now()))
        atomic_write_json(self.status_path, current)
        return current

    def _lock_is_stale(self) -> bool:
        data = load_json(self.lock_path)
        now = float(self._now())
        age = self._lock_age_seconds(data, now)
        worker_pid = data.get("worker_pid")
        if isinstance(worker_pid, int) and not isinstance(worker_pid, bool) and worker_pid > 0:
            # 一旦 worker 注册了 pid，只按 worker 判活：backend 仍存活不能
            # 让已死 worker 留下的锁永远“非陈旧”。心跳超时用于回收卡死 worker。
            if not pid_alive(worker_pid):
                return True
            return age > LOCK_HEARTBEAT_TIMEOUT
        backend_pid = data.get("backend_pid")
        if (
            isinstance(backend_pid, int)
            and not isinstance(backend_pid, bool)
            and backend_pid > 0
        ):
            if not pid_alive(backend_pid):
                return True
            # backend 刚发布锁、尚未启动 worker 的短窗口；超时说明 worker 没起来。
            return age > LOCK_BACKEND_GRACE
        # 没有可识别的 pid（损坏/旧格式）：按文件年龄兜底，避免永久卡死。
        return age > LOCK_BACKEND_GRACE

    def _lock_age_seconds(self, data: dict[str, Any], now: float) -> float:
        for key in ("heartbeat_epoch", "started_epoch"):
            value = data.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return max(0.0, now - float(value))
        try:
            mtime = self.lock_path.stat().st_mtime
        except OSError:
            return float("inf")
        return max(0.0, now - float(mtime))

    @contextmanager
    def _lock_guard(self):
        """Serialize lock publication/stale cleanup across updater processes."""

        fd: int | None = None
        try:
            fd = os.open(str(self.data_dir), os.O_RDONLY)
        except OSError:
            fd = None
        if fd is not None and fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError:
                os.close(fd)
                fd = None
        try:
            yield
        finally:
            if fd is not None:
                if fcntl is not None:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(fd)

    def _publish_lock(self, payload: dict[str, Any]) -> None:
        """Atomically create the lock file with its complete JSON body."""

        temp_path: Path | None = None
        try:
            fd, name = tempfile.mkstemp(
                prefix=f".{self.lock_path.name}.", dir=str(self.data_dir)
            )
            temp_path = Path(name)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
            os.link(temp_path, self.lock_path)
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except FileNotFoundError:
                    pass

    def _acquire_lock(self, token: str, version: str) -> None:
        _ensure_private_dir(self.data_dir)
        payload = {
            "token": token,
            "backend_pid": os.getpid(),
            "version": version,
            "started_at": utc_iso(float(self._now())),
            "started_epoch": float(self._now()),
        }
        with self._lock_guard():
            for _ in range(2):
                if os.path.lexists(self.lock_path):
                    if not self._lock_is_stale():
                        raise UpdateError("已有更新进程正在进行")
                    try:
                        self.lock_path.unlink()
                    except FileNotFoundError:
                        pass
                try:
                    self._publish_lock(payload)
                    return
                except FileExistsError:
                    continue
                except OSError as exc:
                    raise UpdateError("无法创建更新锁") from exc
            raise UpdateError("已有更新进程正在进行")

    def release_lock(self, token: str) -> None:
        with self._lock_guard():
            data = load_json(self.lock_path)
            if data.get("token") == token:
                try:
                    self.lock_path.unlink()
                except FileNotFoundError:
                    pass

    # ---- apply ----------------------------------------------------------
    def _health_url(self) -> str:
        host = self.host
        if host in {"0.0.0.0", "::", "*", ""}:
            host = "127.0.0.1"
        elif ":" in host and not host.startswith("["):
            host = f"[{host}]"
        scheme = "https" if self.https else "http"
        return f"{scheme}://{host}:{self.port}/api/health"

    def _restart_argv(self) -> list[str]:
        argv = [
            sys.executable,
            "-m",
            "budian_harness.main",
            "--host",
            str(self.host),
            "--port",
            str(self.port),
            "--data-dir",
            str(self.data_dir),
        ]
        if self.mock:
            argv.append("--mock")
        if not self.serve_ui:
            argv.append("--no-ui")
        if self.https:
            argv.append("--https")
        if self.open_browser:
            argv.append("--open")
        if self.parent_pid:
            argv.extend(["--parent-pid", str(self.parent_pid)])
        return argv

    def _validate_git_for_apply(self, latest: dict[str, Any]) -> None:
        if not self.repo_root or not (self.repo_root / ".git").exists():
            raise UpdateError("当前运行方式不支持源码自动更新，请拉取源码后手动重启")
        branch = (latest.get("source") or {}).get("branch") or "main"
        status = self._run_git("status", "--porcelain", "--untracked-files=no")
        if status.returncode != 0:
            raise UpdateError("无法检查源码工作区")
        if status.stdout.strip():
            raise UpdateError("工作区有未提交的修改，无法自动更新")
        current_branch = self._run_git("symbolic-ref", "--short", "HEAD")
        if current_branch.returncode != 0:
            raise UpdateError("当前源码处于分离头指针，无法自动更新")
        if current_branch.stdout.strip() != branch:
            raise UpdateError(
                f"当前分支 {current_branch.stdout.strip()} 与更新分支 {branch} 不一致，已取消更新"
            )

    def _spawn_worker(self, command: list[str]) -> None:
        log_path = self.data_dir / "update-worker.log"
        _ensure_private_dir(self.data_dir)
        fd = os.open(
            log_path,
            os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_CLOEXEC", 0),
            0o600,
        )
        try:
            os.chmod(log_path, 0o600)
        except OSError:
            pass
        with os.fdopen(fd, "ab") as log:
            subprocess.Popen(
                command,
                cwd=str(self.repo_root),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )

    def apply(self, version: str) -> dict[str, Any]:
        state = self._load_state()
        latest = state.get("latest")
        if not isinstance(latest, dict) or latest.get("version") != version:
            raise UpdateError("更新清单已变化，请重新检查更新")
        described = self._describe(state)
        if not described.get("update_available"):
            raise UpdateError("当前版本已是最新，无需更新")
        self._validate_git_for_apply(latest)
        token = uuid.uuid4().hex
        self._acquire_lock(token, version)
        failure_error = "无法写入更新状态"
        failure_message = "更新状态写入失败"
        try:
            source = latest.get("source") or {}
            self._write_status(
                state="starting",
                current_version=self.current_version(),
                target_version=version,
                started_at=utc_iso(float(self._now())),
                message="正在启动更新维护进程…",
                error=None,
                rolled_back=False,
            )
            failure_error = "无法启动更新维护进程"
            failure_message = "更新维护进程启动失败"
            command = [
                sys.executable,
                str(Path(__file__).resolve().with_name("update_worker.py")),
                "--repo",
                str(self.repo_root),
                "--data-dir",
                str(self.data_dir),
                "--branch",
                str(source.get("branch") or "main"),
                "--version",
                version,
                "--commit",
                str(source.get("commit") or ""),
                "--sha256",
                str(source.get("sha256") or ""),
                "--repo-url",
                str(source.get("repo") or ""),
                "--archive-url",
                str(source.get("url") or ""),
                "--backend-pid",
                str(os.getpid()),
                "--health-url",
                self._health_url(),
                "--lock-file",
                str(self.lock_path),
                "--lock-token",
                token,
                "--restart-argv",
                json.dumps(self._restart_argv(), ensure_ascii=False),
            ]
            self._spawn_worker(command)
        except BaseException as exc:
            try:
                self.release_lock(token)
            except BaseException:
                pass
            try:
                self._write_status(
                    state="failed",
                    error=failure_error,
                    message=failure_message,
                )
            except BaseException:
                pass
            if isinstance(exc, Exception):
                raise UpdateError(failure_error) from exc
            raise
        return self.status()
