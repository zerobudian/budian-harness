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
* Resolution order for the executable: ``BUDIAN_BROWSER_CLI`` env var, then
  ``agent-browser`` on ``PATH``, then the binaries shipped under
  ``third_party/agent-browser/bin``. Desktop packaging ships the binary; the
  backend never downloads a browser at runtime.
"""

from __future__ import annotations

import asyncio
import os
import shlex
from pathlib import Path
from typing import Any

from .base import ToolContext, ToolResult, ToolSpec

MAX_OUTPUT_CHARS = 2_000_000
DEFAULT_TIMEOUT_MS = 120_000
MAX_TIMEOUT_MS = 600_000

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
    for directory in _VENDORED_BIN_DIRS:
        if not directory.is_dir():
            continue
        for name in ("agent-browser", "agent-browser-linux-arm64", "agent-browser-linux-x64"):
            path = directory / name
            if path.is_file():
                candidates.append(path)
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


class BrowserTool:
    spec = ToolSpec(
        name="browser",
        description=(
            "驱动本机浏览器（agent-browser CLI）进行真实的网页操作。每次调用转发一条 CLI 命令，"
            "返回 CLI 的完整输出，不做摘要或截断语义改写，因此能力与精度与 CLI 完全一致。\n"
            "核心循环：browser(\"open https://example.com\") → browser(\"snapshot -i\") 拿到带 @e1 "
            "引用的可交互元素 → browser(\"click @e1\") → 再看 snapshot 确认结果。\n"
            "常用：open / snapshot / click / fill / type / press / hover / scroll / get url / find / wait / "
            "back / forward / reload / screenshot / pdf / tab / console / network / close。"
            "页面变化或跳转后，旧的 @eN 引用会失效，必须重新 snapshot 再操作。\n"
            "首次使用前可运行 browser(\"skills get core\") 读取与当前 CLI 版本匹配的用法说明。"
            "是否需要浏览器取决于任务：要读静态网页优先 web_fetch，要交互、登录、截图或看渲染结果时用本工具。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": (
                        "要执行的 agent-browser 命令，例如 \"open https://example.com\"、"
                        "\"snapshot -i\"、\"click @e1\"、\"get url\"、\"screenshot --path /tmp/a.png\"。"
                        "按 shell 语法分词，但不会经过 shell。"
                    ),
                },
                "session": {
                    "type": "string",
                    "description": "浏览器会话名，用于隔离不同任务的标签页/登录态；省略则用默认会话。",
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

    def __init__(self, *, cli_resolver=resolve_cli):
        self._resolve_cli = cli_resolver

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            parts = _split_command(args.get("command", ""))
        except ValueError as exc:
            return ToolResult(content=str(exc), is_error=True)

        cli = self._resolve_cli()
        if not cli:
            return ToolResult(
                content=(
                    "未找到 agent-browser CLI。桌面安装包里会随应用打包；"
                    "开发环境可设置 BUDIAN_BROWSER_CLI 指向已构建的二进制，"
                    "或把 agent-browser 放到 PATH 中。"
                ),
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

        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(ctx.workspace) if ctx.workspace else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
        except FileNotFoundError:
            return ToolResult(content=f"无法执行浏览器 CLI：{cli} 不存在。", is_error=True)
        except OSError as exc:
            return ToolResult(content=f"无法执行浏览器 CLI：{exc}", is_error=True)

        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_ms / 1000)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            return ToolResult(
                content=f"浏览器命令超时（{timeout_ms} ms）：{' '.join(parts)}",
                is_error=True,
            )

        out = stdout.decode("utf-8", errors="replace")
        err = stderr.decode("utf-8", errors="replace")
        text, truncated = _clip(out + (("\n" + err) if err.strip() else ""))
        if process.returncode != 0:
            return ToolResult(
                content=(text or f"agent-browser 退出码 {process.returncode}"),
                is_error=True,
                data={"exit_code": process.returncode, "truncated": truncated},
            )
        return ToolResult(content=text, data={"exit_code": 0, "truncated": truncated})
