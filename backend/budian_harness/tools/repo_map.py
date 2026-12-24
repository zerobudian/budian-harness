from __future__ import annotations

import ast
import os
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..context import estimate_tokens
from ..path_policy import read_access_reason_resolved
from .base import ToolContext, ToolResult, ToolSpec
from .files import (
    _denied_path,
    _read_target_denied,
    _resolve,
    _safe_rel,
    _walk_entries,
    _workspace_resolved,
)


_PY_SUFFIXES = {".py", ".pyi"}
_MAX_FILE_BYTES = 350_000
_MAX_LINE_CHARS = 220
_MAX_SCOPE_CHARS = 140
_FOOTER_RESERVE_TOKENS = 24
_MAX_NESTED_DEPTH = 2


def _clip_text(text: str, limit: int = _MAX_LINE_CHARS) -> str:
    text = text.replace("\r", " ").replace("\n", " ")
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def _unparse(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except Exception:  # noqa: BLE001 - source annotation can be malformed
        return "..."


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    args = _unparse(node.args)
    returns = f" -> {_unparse(node.returns)}" if node.returns is not None else ""
    return _clip_text(prefix + node.name + "(" + args + ")" + returns)


def _class_header(node: ast.ClassDef) -> str:
    bases = [_unparse(base) for base in node.bases]
    bases.extend(
        f"{keyword.arg}={_unparse(keyword.value)}"
        for keyword in node.keywords
        if keyword.arg
    )
    header = "class " + node.name
    if bases:
        header += "(" + ", ".join(bases) + ")"
    return _clip_text(header)


def _iter_symbol_statements(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Yield top-level symbols, descending into control-flow blocks.

    Definitions/imports guarded by ``if``/``try``/``with``/loops/match are
    still part of the module or enclosing body.  Class/function bodies are not
    entered here: callers handle those separately so the depth limit applies
    exactly as before.
    """

    match_type = getattr(ast, "Match", None)
    try_star_type = getattr(ast, "TryStar", None)
    stack = list(reversed(body))
    while stack:
        node = stack.pop()
        if isinstance(
            node,
            (
                ast.ClassDef,
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.Import,
                ast.ImportFrom,
            ),
        ):
            yield node
            continue
        children: list[ast.stmt] = []
        if isinstance(node, ast.If):
            children = [*node.body, *node.orelse]
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            children = [*node.body, *node.orelse]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            children = list(node.body)
        elif isinstance(node, ast.Try) or (
            try_star_type is not None and isinstance(node, try_star_type)
        ):
            children = list(node.body)
            for handler in node.handlers:
                children.extend(handler.body)
            children.extend(node.orelse)
            children.extend(node.finalbody)
        elif match_type is not None and isinstance(node, match_type):
            for case in node.cases:
                children.extend(case.body)
        if children:
            stack.extend(reversed(children))


def _append_nested_symbols(
    body: list[ast.stmt],
    *,
    indent: str,
    depth: int,
    output: list[str],
) -> None:
    """Append definitions down to ``_MAX_NESTED_DEPTH``; never include bodies."""
    for child in _iter_symbol_statements(body):
        if isinstance(child, ast.ClassDef):
            output.append(indent + _class_header(child))
            if depth < _MAX_NESTED_DEPTH:
                _append_nested_symbols(
                    child.body,
                    indent=indent + "  ",
                    depth=depth + 1,
                    output=output,
                )
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            output.append(indent + _signature(child))
            if depth < _MAX_NESTED_DEPTH:
                _append_nested_symbols(
                    child.body,
                    indent=indent + "  ",
                    depth=depth + 1,
                    output=output,
                )


def _parse_symbols(source: str | bytes) -> tuple[list[list[str]], str | None, bool]:
    """Return (symbol line groups, compact import line, parse_failed)."""

    try:
        # ast.parse accepts bytes and applies PEP 263 coding cookies and a
        # UTF-8 BOM exactly like the Python interpreter.  Decoding to str
        # ourselves used to leave U+FEFF behind or mojibake non-UTF-8 files.
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError, TypeError):
        return [], None, True

    imports: list[str] = []
    groups: list[list[str]] = []
    for node in _iter_symbol_statements(tree.body):
        if isinstance(node, ast.Import):
            for alias in node.names:
                suffix = f" as {alias.asname}" if alias.asname else ""
                imports.append("import " + alias.name + suffix)
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            names = ", ".join(
                alias.name + (f" as {alias.asname}" if alias.asname else "")
                for alias in node.names
            )
            imports.append(f"from {module} import {names}")
        elif isinstance(node, ast.ClassDef):
            group = [_class_header(node)]
            _append_nested_symbols(
                node.body, indent="  ", depth=1, output=group
            )
            groups.append(group)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            group = [_signature(node)]
            _append_nested_symbols(
                node.body, indent="  ", depth=1, output=group
            )
            groups.append(group)
    unique_imports = list(dict.fromkeys(imports))
    imports_text = (
        _clip_text("imports: " + "; ".join(unique_imports), _MAX_LINE_CHARS)
        if unique_imports
        else None
    )
    return groups, imports_text, False


def _read_source(path: Path) -> bytes | None:
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_FILE_BYTES:
            return None
        try:
            opened = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            opened = None
        if opened is not None:
            if opened.endswith(" (deleted)"):
                opened = opened[: -len(" (deleted)")]
            if opened != str(path):
                return None
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            raw = stream.read(_MAX_FILE_BYTES + 1)
        if len(raw) > _MAX_FILE_BYTES:
            return None
        return raw
    except OSError:
        return None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _clip_to_token_budget(text: str, budget: int) -> str:
    if estimate_tokens(text) <= budget:
        return text
    suffix = "\n[truncated]"
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if estimate_tokens(text[:middle] + suffix) <= budget:
            low = middle
        else:
            high = middle - 1
    clipped = text[:low] + suffix
    while clipped and estimate_tokens(clipped) > budget:
        clipped = clipped[:-1]
    return clipped


class RepoMapTool:
    spec = ToolSpec(
        name="repo_map",
        description=(
            "只读 Python AST 地图：文件、导入、类/函数签名（略函数体），省 token；不跟随链接、不读依赖目录。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Python 文件或目录，默认工作区",
                },
                "max_tokens": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": 4000,
                    "description": "输出 token 估算上限，默认 800",
                },
            },
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raw_path = args.get("path", ".")
        if raw_path is None or raw_path == "":
            raw_path = "."
        if not isinstance(raw_path, str):
            return ToolResult("path 必须是字符串。", is_error=True)
        raw_budget = args.get("max_tokens", 800)
        if isinstance(raw_budget, bool) or not isinstance(raw_budget, int):
            return ToolResult("max_tokens 必须是整数。", is_error=True)
        if raw_budget < 100 or raw_budget > 4000:
            return ToolResult("max_tokens 必须在 100 到 4000 之间。", is_error=True)
        budget = raw_budget

        root = _resolve(ctx, raw_path)
        denied = _denied_path(ctx, root, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        denied = _read_target_denied(
            ctx, raw=raw_path, opened=root, tool="repo_map"
        )
        if denied:
            return ToolResult(denied, is_error=True)
        try:
            is_file = root.is_file()
            is_dir = root.is_dir()
        except OSError as exc:
            return ToolResult(f"无法访问路径：{root}（{exc}）", is_error=True)
        if not is_file and not is_dir:
            return ToolResult(f"路径不存在或不是普通文件/目录：{root}", is_error=True)

        scan_capped = False
        if is_file:
            if root.suffix not in _PY_SUFFIXES:
                return ToolResult(
                    f"repo_map 只支持 Python 文件或目录：{root}", is_error=True
                )
            files = [(root, _safe_rel(ctx, root).replace(os.sep, "/"))]
            scope = files[0][1] or "."
        else:
            scope = _safe_rel(ctx, root).replace(os.sep, "/") or "."
            state: dict[str, Any] = {"entries": 0, "truncated": False}
            found: list[Path] = []
            workspace = _workspace_resolved(ctx)
            root_is_sensitive = read_access_reason_resolved(
                root, workspace=workspace
            ) is not None
            filter_candidates = (
                getattr(ctx, "mode", "") != "full" and not root_is_sensitive
            )
            for path, _rel, is_entry_dir in _walk_entries(root, ctx, state):
                if is_entry_dir or path.suffix not in _PY_SUFFIXES:
                    continue
                if filter_candidates and read_access_reason_resolved(
                    path, workspace=workspace
                ) is not None:
                    continue
                found.append(path)
            scan_capped = bool(state.get("truncated"))
            found.sort(key=lambda item: item.as_posix())
            files = [
                (path, _safe_rel(ctx, path).replace(os.sep, "/"))
                for path in found
            ]

        scope_display = _clip_text(scope, _MAX_SCOPE_CHARS)
        if not files:
            message = f"repo_map {scope_display}：未找到 Python 文件"
            if scan_capped:
                message += "\n[文件扫描达到 20000 项上限]"
            return ToolResult(_clip_to_token_budget(message, budget))

        header = f"repo_map {scope_display}（{len(files)} 个 Python 文件）"
        content_budget = max(20, budget - _FOOTER_RESERVE_TOKENS)
        lines: list[str] = [header]
        truncated = False
        skipped_read = 0
        skipped_parse = 0
        for path, display in files:
            if estimate_tokens("\n".join(lines)) >= content_budget:
                truncated = True
                break
            source = _read_source(path)
            if source is None:
                skipped_read += 1
                continue
            groups, imports_text, parse_failed = _parse_symbols(source)
            if parse_failed:
                skipped_parse += 1
                continue
            block = [_clip_text(display, _MAX_SCOPE_CHARS)]
            if imports_text is not None:
                block.append("  " + imports_text)
            for group in groups:
                block.extend("  " + line for line in group)
            for line in block:
                candidate = "\n".join(lines + [line])
                if estimate_tokens(candidate) > content_budget:
                    truncated = True
                    break
                lines.append(line)
            if truncated:
                break

        notes: list[str] = []
        if truncated:
            notes.append(
                f"输出已截断到 max_tokens={budget}；请缩小 path 或提高上限"
            )
        if skipped_read or skipped_parse:
            notes.append(
                f"跳过 {skipped_read + skipped_parse} 个不可读/过大/语法错误文件"
            )
        if scan_capped:
            notes.append("文件扫描达到 20000 项上限")
        text = "\n".join(lines)
        if notes:
            footer = "\n[" + "；".join(notes) + "]"
            if estimate_tokens(text + footer) <= budget:
                text += footer
            elif truncated:
                text += "\n[truncated]"
        text = _clip_to_token_budget(text, budget)
        return ToolResult(
            text,
            data={
                "python_files": len(files),
                "truncated": truncated or scan_capped,
                "skipped_files": skipped_read + skipped_parse,
            },
        )
