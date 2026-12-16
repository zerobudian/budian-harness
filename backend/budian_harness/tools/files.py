from __future__ import annotations

import difflib
import os
import stat
from pathlib import Path
from typing import Any

from ..path_policy import is_in_data_read_dir, is_pseudo_fs
from .base import ToolContext, ToolResult, ToolSpec


def _resolve(ctx: ToolContext, raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = ctx.workspace / path
    return path.resolve()


def _read_text(path: Path, *, strict: bool = False) -> str:
    """读取文本；默认容错解码仅供 write_file 生成差异，edit_file 用严格 UTF-8。

    审计（2026-12-16）H8：edit_file 曾以 ``errors="replace"`` 读入非 UTF-8 文件，
    再把替换字符写回，永久破坏原字节。编辑路径必须严格解码并在失败时拒绝。
    """

    if strict:
        return path.read_text(encoding="utf-8", errors="strict")
    return path.read_text(encoding="utf-8", errors="replace")


def _denied_path(ctx: ToolContext, path: Path, *, write: bool = False) -> str | None:
    """应用数据目录（密钥/设置/事件库）对 agent 一律不可见。

    审计（2026-12-14）：``/api/files`` 早就拒绝 data_dir，但 ``read_file`` 接受任意
    绝对路径且不是敏感工具，``cat <data_dir>/secrets.json`` 还能命中只读白名单——
    真实 Key 因此可能进入事件库、上下文和供应商请求。这里在工具层统一拦掉。
    """

    try:
        target = path.resolve()
    except OSError:
        return None
    # 伪文件系统：/proc/self/environ 里就有供应商 Key（环境变量注入是受支持的配置方式），
    # 只挡 data_dir 不够（审计 2026-12-14）。/sys、/dev 同理没有读取价值。
    if is_pseudo_fs(target):
        return f"拒绝访问伪文件系统：{target}"
    data_dir = getattr(ctx, "data_dir", None)
    if not data_dir:
        return None
    try:
        base = Path(data_dir).resolve()
    except OSError:
        return None
    if target == base or base in target.parents:
        if not write and is_in_data_read_dir(target, base):
            return None
        return f"拒绝访问应用数据目录：{target}（密钥与设置不属于工作区内容）"
    return None


def _safe_rel(ctx: ToolContext, path: Path) -> str:
    try:
        return str(path.relative_to(ctx.workspace.resolve()))
    except ValueError:
        return str(path)


def build_diff(old: str, new: str, path: str) -> tuple[int, int, str]:
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    plus = minus = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            minus += i2 - i1
        if tag in {"replace", "insert"}:
            plus += j2 - j1
    diff_lines = list(difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="",
        n=3,
    ))
    return plus, minus, "\n".join(diff_lines)[:120_000]


class ReadFileTool:
    spec = ToolSpec(
        name="read_file",
        description="读取文本文件，带行号并支持 offset/limit 分页，可读工作区外。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对工作区或绝对）"},
                "offset": {"type": "integer", "minimum": 1, "description": "起始行号，默认 1"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 2000, "description": "最多读取行数，默认 400"},
            },
            "required": ["path"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path)
        if denied:
            return ToolResult(denied, is_error=True)
        max_bytes = 10_000_000
        try:
            initial = path.stat()
            if stat.S_ISDIR(initial.st_mode):
                return ToolResult(f"这是一个目录，请使用 list_dir：{path}", is_error=True)
            if not stat.S_ISREG(initial.st_mode):
                return ToolResult(f"只能读取普通文件：{path}", is_error=True)
            # NONBLOCK prevents opening a FIFO from waiting for a writer. Check
            # the opened descriptor rather than the path to avoid replacement races.
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if stat.S_ISDIR(info.st_mode):
                    return ToolResult(f"这是一个目录，请使用 list_dir：{path}", is_error=True)
                if not stat.S_ISREG(info.st_mode):
                    return ToolResult(f"只能读取普通文件：{path}", is_error=True)
                if info.st_size > max_bytes:
                    return ToolResult(f"文件过大（上限 {max_bytes} bytes）：{path}", is_error=True)
                raw = stream.read(max_bytes + 1)
        except OSError as exc:
            return ToolResult(f"无法读取文件：{path}（{exc}）", is_error=True)
        if len(raw) > max_bytes:
            return ToolResult(f"文件过大（上限 {max_bytes} bytes）：{path}", is_error=True)
        if b"\x00" in raw[:4096]:
            return ToolResult(f"二进制文件不能按文本读取：{path}（{len(raw)} bytes）", is_error=True)
        text = raw.decode("utf-8", errors="replace")
        lines = text.splitlines()
        offset = max(1, int(args.get("offset", 1) or 1))
        limit = min(2000, max(1, int(args.get("limit", 400) or 400)))
        selected = lines[offset - 1:offset - 1 + limit]
        numbered = "\n".join(f"{number}: {line}" for number, line in enumerate(selected, start=offset))
        if not selected:
            return ToolResult(f"{_safe_rel(ctx, path)} 没有可显示的内容（共 {len(lines)} 行）")
        footer = ""
        if offset - 1 + limit < len(lines):
            footer = f"\n\n[还有 {len(lines) - (offset - 1 + limit)} 行未显示，继续用 offset={offset + limit}]"
        return ToolResult(f"{_safe_rel(ctx, path)}（{len(lines)} 行）\n{numbered}{footer}")


class WriteFileTool:
    spec = ToolSpec(
        name="write_file",
        description="写入文件，已存在则整体覆盖；返回 +/− 行数并推送实时差异。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对工作区或绝对）"},
                "content": {"type": "string", "description": "完整文件内容"},
            },
            "required": ["path", "content"],
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path, write=True)
        if denied:
            return ToolResult(denied, is_error=True)
        content = str(args["content"])
        path.parent.mkdir(parents=True, exist_ok=True)
        old = _read_text(path) if path.exists() and path.is_file() else ""
        path.write_text(content, encoding="utf-8")
        rel = _safe_rel(ctx, path)
        plus, minus, patch = build_diff(old, content, rel)
        return ToolResult(
            f"已写入 {rel}（+{plus} −{minus}）",
            data={
                "file_change": {
                    "path": rel,
                    "absolute_path": str(path),
                    "operation": "write",
                    "plus": plus,
                    "minus": minus,
                    "patch": patch,
                }
            },
        )


class EditFileTool:
    spec = ToolSpec(
        name="edit_file",
        description="按精确字符串替换；old_string 必须唯一。返回 +/− 行数。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "old_string": {"type": "string", "description": "要替换的原始文本"},
                "new_string": {"type": "string", "description": "替换后的文本"},
                "replace_all": {"type": "boolean", "description": "替换所有匹配，默认 false"},
            },
            "required": ["path", "old_string", "new_string"],
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path, write=True)
        if denied:
            return ToolResult(denied, is_error=True)
        if not path.exists() or not path.is_file():
            return ToolResult(f"文件不存在：{path}", is_error=True)
        try:
            old = _read_text(path, strict=True)
        except UnicodeDecodeError as exc:
            return ToolResult(
                f"文件为非 UTF-8 文本（不是有效的 UTF-8），已拒绝编辑：{path}（字节位置 {exc.start}）；原文件字节保持不变。",
                is_error=True,
            )
        except OSError as exc:
            return ToolResult(f"无法读取文件：{path}（{exc}）", is_error=True)
        needle = str(args["old_string"])
        replacement = str(args["new_string"])
        count = old.count(needle)
        if count == 0:
            return ToolResult("没有找到 old_string，文件未修改。", is_error=True)
        replace_all = bool(args.get("replace_all"))
        if count > 1 and not replace_all:
            return ToolResult(
                f"old_string 出现了 {count} 次；请提供更精确的上下文，或设置 replace_all=true。",
                is_error=True,
            )
        new = old.replace(needle, replacement, -1 if replace_all else 1)
        path.write_text(new, encoding="utf-8")
        rel = _safe_rel(ctx, path)
        plus, minus, patch = build_diff(old, new, rel)
        return ToolResult(
            f"已修改 {rel}（+{plus} −{minus}）",
            data={
                "file_change": {
                    "path": rel,
                    "absolute_path": str(path),
                    "operation": "edit",
                    "plus": plus,
                    "minus": minus,
                    "patch": patch,
                }
            },
        )


class ListDirTool:
    spec = ToolSpec(
        name="list_dir",
        description="列出目录，默认一层；跳过 .git、node_modules、.venv 等。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目录路径，默认工作区"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 3, "description": "递归深度，默认 1"},
            },
        },
        read_only=True,
    )

    _SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist/assets"}

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        root = _resolve(ctx, str(args.get("path", ".")))
        denied = _denied_path(ctx, root)
        if denied:
            return ToolResult(denied, is_error=True)
        if not root.exists() or not root.is_dir():
            return ToolResult(f"目录不存在：{root}", is_error=True)
        depth = min(3, max(1, int(args.get("depth", 1) or 1)))
        rows: list[str] = []

        def walk(path: Path, level: int, prefix: str) -> None:
            # os.scandir 复用 readdir 的 d_type，避免 pathlib 每个条目多次 stat
            # （本机 50 个文件：pathlib 60ms → scandir 23ms）。
            import os as _os

            try:
                with _os.scandir(path) as iterator:
                    entries = list(iterator)
            except OSError as exc:
                rows.append(f"{prefix}[无法读取：{exc}]")
                return
            entries.sort(key=lambda item: (item.is_file(), item.name.lower()))
            for entry in entries:
                if entry.name in self._SKIP:
                    continue
                if entry.is_symlink():
                    # Do not follow directory links: a workspace entry can point at
                    # the app data directory or another forbidden tree.
                    rows.append(f"{prefix}{entry.name} (符号链接)")
                    continue
                if entry.is_dir(follow_symlinks=False):
                    rows.append(f"{prefix}{entry.name}/")
                    if level < depth:
                        walk(Path(entry.path), level + 1, prefix + "  ")
                else:
                    try:
                        size = entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        size = "?"
                    rows.append(f"{prefix}{entry.name} ({size} B)")

        walk(root, 1, "")
        if not rows:
            return ToolResult(f"{_safe_rel(ctx, root)} 是空目录")
        return ToolResult(f"{_safe_rel(ctx, root)}/\n" + "\n".join(rows[:1000]))
