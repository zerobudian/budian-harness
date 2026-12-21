"""Native browser tool backed by the vendored ``agent-browser`` CLI.

Design notes
------------
* The CLI stays the single source of truth for capability and fidelity. The
  tool does **not** re-implement snapshots, selectors or waiting: it forwards
  one command line per call and returns the CLI's full output. Anything the
  CLI can do (screenshot, trace, network, auth, tabs, frames, ...) therefore
  works without a second tool schema.
* No shell is involved. The command line is parsed with :mod:`shlex` and
  executed as an argv vector, so quoting bugs cannot turn into command
  injection.
* Resolution order for the executable: ``BUDIAN_BROWSER_CLI`` env var, the CLI
  embedded in a desktop sidecar, binaries under ``third_party/agent-browser``,
  the managed CLI installed by ``start.sh``, then ``agent-browser`` on ``PATH``.
  When no CLI is found, the managed install is attempted once unless
  ``BUDIAN_BROWSER_AUTO_INSTALL`` is disabled.
* The CLI reuses an installed Chrome/Chromium automatically. When no browser
  is found, this tool first retries with a Chromium already present in the
  Playwright cache, then (unless ``BUDIAN_BROWSER_AUTO_INSTALL`` is disabled)
  runs ``agent-browser install`` and retries once. Installation happens only
  when the browser is first needed, never at backend startup.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from ..browser_bootstrap import install_cli, resolve_managed_cli
from .base import ToolContext, ToolResult, ToolSpec, wrap_untrusted

MAX_OUTPUT_CHARS = 2_000_000
DEFAULT_TIMEOUT_MS = 120_000
MAX_TIMEOUT_MS = 600_000
AUTO_INSTALL_TIMEOUT_MS = 300_000

_MISSING_BROWSER_MARKERS = (
    "chrome not found",
    "engine_not_installed",
    "no chrome binary found",
    "could not find chrome",
)

#: Commands that only read the page and never change remote state. Kept for
#: callers that want to reason about read-only browser work; the tool itself
#: does not downgrade them, because a stale page is still remote state.
READ_ONLY_COMMANDS = frozenset(
    {
        "snapshot",
        "get",
        "console",
        "errors",
        "network",
        "vitals",
        "inspect",
        "state",
        "flow",
        "skills",
        "tab",
        "auth",
    }
)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_VENDORED_BIN_DIRS = (
    _REPO_ROOT / "third_party" / "agent-browser" / "bin",
    _REPO_ROOT / "third_party" / "agent-browser" / "cli" / "target" / "release",
)


def _candidate_binaries() -> list[Path]:
    candidates: list[Path] = []
    env_path = os.environ.get("BUDIAN_BROWSER_CLI", "").strip()
    if env_path:
        candidates.append(Path(env_path))
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        base = Path(bundle_root) / "agent-browser"
        candidates.extend([base / "agent-browser", base / "agent-browser.exe"])
    for directory in _VENDORED_BIN_DIRS:
        if not directory.is_dir():
            continue
        for name in ("agent-browser", "agent-browser-linux-arm64", "agent-browser-linux-x64"):
            path = directory / name
            if path.is_file():
                candidates.append(path)
    managed = resolve_managed_cli()
    if managed is not None:
        candidates.append(managed)
    return candidates


def resolve_cli() -> str | None:
    """Return the agent-browser executable to use, or ``None`` when absent."""
    for candidate in _candidate_binaries():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        path = Path(directory) / "agent-browser"
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def _split_command(command: str) -> list[str]:
    if not isinstance(command, str):
        raise ValueError("command 必须是字符串。")
    if "\x00" in command:
        raise ValueError("command 不能包含空字符。")
    try:
        parts = shlex.split(command, posix=True)
    except ValueError as exc:
        raise ValueError(f"command 解析失败：{exc}") from None
    if not parts:
        raise ValueError("command 不能为空。")
    return parts


def _clip(text: str, limit: int = MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + f"\n\n[truncated: {len(text) - limit} chars omitted]", True


def _group_launch_kwargs() -> dict[str, Any]:
    """Run the CLI in its own process group so timeout can kill descendants."""
    if os.name == "posix":
        return {"start_new_session": True}
    if os.name == "nt":
        return {
            "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        }
    return {}


async def _terminate_process_tree(process: asyncio.subprocess.Process) -> None:
    """Best-effort cleanup of the CLI and every descendant it spawned."""
    pid = getattr(process, "pid", None)
    pgid = 0
    if os.name == "posix" and pid:
        try:
            pgid = os.getpgid(pid)
        except OSError:
            pgid = pid
        if pgid > 1 and pgid != os.getpgrp():
            try:
                os.killpg(pgid, getattr(signal, "SIGKILL", signal.SIGTERM))
            except (ProcessLookupError, PermissionError, OSError):
                pass
    elif os.name == "nt" and pid:
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/PID", str(pid), "/T", "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=5)
        except (OSError, asyncio.TimeoutError):
            pass
    try:
        if process.returncode is None:
            process.kill()
    except (ProcessLookupError, OSError):
        pass
    try:
        await asyncio.wait_for(process.wait(), timeout=2)
    except (ProcessLookupError, asyncio.TimeoutError):
        pass
    if pgid > 1 and pgid != os.getpgrp():
        # Give the OS a bounded moment to finish reaping the killed group.
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            try:
                os.killpg(pgid, 0)
            except (ProcessLookupError, PermissionError, OSError):
                break
            await asyncio.sleep(0.02)


def _auto_install_enabled() -> bool:
    value = os.environ.get("BUDIAN_BROWSER_AUTO_INSTALL", "").strip().lower()
    return value not in {"0", "false", "no", "off"}


def _uses_explicit_browser(parts: list[str], env: dict[str, str]) -> bool:
    if env.get("AGENT_BROWSER_EXECUTABLE_PATH", "").strip():
        return True
    return any(
        part == "--executable-path" or part.startswith("--executable-path=")
        for part in parts
    )


def _missing_browser(output: str) -> bool:
    lowered = output.lower()
    return any(marker in lowered for marker in _MISSING_BROWSER_MARKERS)


def _playwright_cache_roots() -> list[Path]:
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if configured:
        # Playwright uses "0" for package-local browsers; that is not a directory.
        return [] if configured == "0" else [Path(configured).expanduser()]
    home = Path.home()
    roots = [
        home / ".cache" / "ms-playwright",
        home / "Library" / "Caches" / "ms-playwright",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        roots.append(Path(local_app_data) / "ms-playwright")
    return roots


def find_cached_browser() -> str | None:
    """Return a local Playwright Chromium when the CLI cannot find a browser."""
    patterns = (
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium-*/chrome-win*/chrome.exe",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-headless-shell-mac*/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-headless-shell-win*/chrome-headless-shell.exe",
    )
    candidates: list[Path] = []
    for root in _playwright_cache_roots():
        if not root.is_dir():
            continue
        for pattern in patterns:
            try:
                matches = list(root.glob(pattern))
            except OSError:
                continue
            for candidate in matches:
                try:
                    if candidate.is_file() and os.access(candidate, os.X_OK):
                        candidates.append(candidate)
                except OSError:
                    continue
    if not candidates:
        return None
    best: Path | None = None
    best_mtime = -1.0
    for candidate in candidates:
        try:
            mtime = candidate.stat().st_mtime
        except OSError:
            continue
        if mtime > best_mtime:
            best, best_mtime = candidate, mtime
    return str(best) if best is not None else None


class BrowserTool:
    spec = ToolSpec(
        name="browser",
        description=(
            "驱动本机浏览器（agent-browser CLI）做真实网页操作：每次转发一条 CLI 命令并原样返回输出。\n"
            "核心循环：open URL → snapshot -i 取 @e1 引用 → click @e1 → 再 snapshot 确认。"
            "页面变化或跳转后 @eN 失效，必须重新 snapshot。\n"
            "首次使用可先 browser(\"skills get core\") 读匹配 CLI 版本的用法；"
            "浏览器缺失时会自动复用本机缓存或尝试安装，首次可能较慢。"
            "静态页优先 web_fetch，交互/登录/截图/渲染结果用本工具。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": (
                        "要执行的 agent-browser 命令，如 \"open https://example.com\"、"
                        "\"snapshot -i\"、\"click @e1\"、\"get url\"；按 shell 语法分词，但不经过 shell。"
                    ),
                },
                "session": {
                    "type": "string",
                    "description": "浏览器会话名，隔离不同任务的标签页/登录态；省略用默认会话。",
                },
                "timeout_ms": {
                    "type": "integer",
                    "description": f"执行超时毫秒，默认 {DEFAULT_TIMEOUT_MS}，上限 {MAX_TIMEOUT_MS}。",
                    "minimum": 1000,
                    "maximum": MAX_TIMEOUT_MS,
                },
            },
            "required": ["command"],
        },
        sensitive=True,
    )

    def __init__(
        self,
        *,
        cli_resolver=None,
        browser_finder=find_cached_browser,
        cli_installer=None,
    ):
        self._resolve_cli = cli_resolver or resolve_cli
        if cli_installer is not None:
            self._cli_installer = cli_installer
        elif cli_resolver is None:
            self._cli_installer = install_cli
        else:
            # Tests and callers that inject a resolver own CLI acquisition.
            self._cli_installer = None
        self._find_browser = browser_finder
        self._install_lock = asyncio.Lock()

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            parts = _split_command(args.get("command", ""))
        except ValueError as exc:
            return ToolResult(content=str(exc), is_error=True)

        cli = self._resolve_cli()
        cli_install_error = ""
        if (
            not cli
            and self._cli_installer is not None
            and _auto_install_enabled()
        ):
            async with self._install_lock:
                cli = self._resolve_cli()
                if not cli:
                    try:
                        installed = await asyncio.to_thread(self._cli_installer)
                    except Exception as exc:  # noqa: BLE001 - surfaced to the model
                        cli_install_error = str(exc) or type(exc).__name__
                    else:
                        cli = str(installed) if installed else self._resolve_cli()
        if not cli:
            content = (
                "未找到 agent-browser CLI。运行 ./start.sh 会自动安装；"
                "也可设置 BUDIAN_BROWSER_CLI 指向已安装的可执行文件。"
            )
            if cli_install_error:
                clipped, _ = _clip(cli_install_error)
                content += "\n自动准备 CLI 失败：" + wrap_untrusted(clipped)
            return ToolResult(
                content=content,
                is_error=True,
            )

        session = args.get("session")
        argv = [cli, *parts]
        if isinstance(session, str) and session.strip():
            argv.extend(["--session", session.strip()])

        timeout_ms = args.get("timeout_ms")
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool):
            timeout_ms = DEFAULT_TIMEOUT_MS
        timeout_ms = max(1000, min(MAX_TIMEOUT_MS, timeout_ms))

        env = dict(os.environ)
        # The desktop bundle cannot rely on a global install path.
        env.setdefault("AGENT_BROWSER_HOME", str(Path.home() / ".agent-browser"))

        async def execute(command: list[str], run_env: dict[str, str], limit_ms: int):
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=str(ctx.workspace) if ctx.workspace else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=run_env,
                **_group_launch_kwargs(),
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=limit_ms / 1000
                )
            except asyncio.TimeoutError:
                await _terminate_process_tree(process)
                raise
            except asyncio.CancelledError:
                await _terminate_process_tree(process)
                raise
            return (
                process.returncode,
                stdout.decode("utf-8", errors="replace"),
                stderr.decode("utf-8", errors="replace"),
            )

        def combined(out: str, err: str) -> str:
            return out + (("\n" + err) if err.strip() else "")

        def launch_error(exc: BaseException) -> ToolResult:
            if isinstance(exc, asyncio.TimeoutError):
                return ToolResult(
                    content=f"浏览器命令超时（{timeout_ms} ms）：{' '.join(parts)}",
                    is_error=True,
                )
            if isinstance(exc, FileNotFoundError):
                return ToolResult(content=f"无法执行浏览器 CLI：{cli} 不存在。", is_error=True)
            return ToolResult(content=f"无法执行浏览器 CLI：{exc}", is_error=True)

        def build_result(
            returncode: int,
            out: str,
            err: str,
            extra: dict[str, Any] | None = None,
        ) -> ToolResult:
            text, truncated = _clip(combined(out, err))
            data: dict[str, Any] = {"exit_code": returncode, "truncated": truncated}
            if extra:
                data.update(extra)
            if returncode != 0:
                # Failure output is still page/CLI text (stderr often carries the
                # DOM snippet that made the command fail), so it is third-party
                # data exactly like a successful snapshot.
                return ToolResult(
                    content=wrap_untrusted(text or f"agent-browser 退出码 {returncode}"),
                    is_error=True,
                    data=data,
                )
            return ToolResult(content=wrap_untrusted(text), data=data)

        def setup_failure(details: str) -> ToolResult:
            clipped, truncated = _clip(details)
            content = (
                "浏览器未就绪，自动安装没有成功。请安装系统 Chrome/Chromium，"
                "或用 `--executable-path` / `AGENT_BROWSER_EXECUTABLE_PATH` 指定浏览器。"
            )
            if clipped:
                content += "\n\n" + wrap_untrusted(clipped)
            return ToolResult(
                content=content,
                is_error=True,
                data={"exit_code": returncode, "truncated": truncated, "setup_failed": True},
            )

        try:
            returncode, out, err = await execute(argv, env, timeout_ms)
        except (asyncio.TimeoutError, OSError) as exc:
            return launch_error(exc)

        if not (
            returncode != 0
            and _missing_browser(combined(out, err))
            and not _uses_explicit_browser(parts, env)
        ):
            return build_result(returncode, out, err)

        setup: dict[str, Any] = {}
        # 1) Reuse a Chromium already present in the Playwright cache.
        fallback = self._find_browser()
        if fallback:
            fallback_env = {**env, "AGENT_BROWSER_EXECUTABLE_PATH": fallback}
            try:
                fallback_code, fallback_out, fallback_err = await execute(
                    argv, fallback_env, timeout_ms
                )
            except (asyncio.TimeoutError, OSError) as exc:
                return launch_error(exc)
            if fallback_code == 0 or not _missing_browser(
                combined(fallback_out, fallback_err)
            ):
                setup["auto_executable_path"] = fallback
                return build_result(
                    fallback_code, fallback_out, fallback_err, setup
                )

        # 2) Install Chrome for Testing once, then retry the original command.
        if not _auto_install_enabled():
            return build_result(returncode, out, err)
        install_text = ""
        install_ok = False
        try:
            async with self._install_lock:
                install_code, install_out, install_err = await execute(
                    [cli, "install"], env, AUTO_INSTALL_TIMEOUT_MS
                )
            install_text = combined(install_out, install_err)
            install_ok = install_code == 0
        except asyncio.TimeoutError:
            install_text = f"自动安装浏览器超时（{AUTO_INSTALL_TIMEOUT_MS} ms）"
        except OSError as exc:
            install_text = f"无法执行自动安装：{exc}"
        if not install_ok:
            return setup_failure(install_text)

        setup["auto_installed"] = True
        try:
            retry_code, retry_out, retry_err = await execute(argv, env, timeout_ms)
        except (asyncio.TimeoutError, OSError) as exc:
            return launch_error(exc)
        if retry_code == 0:
            return build_result(retry_code, retry_out, retry_err, setup)
        if _missing_browser(combined(retry_out, retry_err)):
            return setup_failure(install_text)
        return build_result(retry_code, retry_out, retry_err, setup)
