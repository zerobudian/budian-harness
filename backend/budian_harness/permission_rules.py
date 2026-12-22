"""Narrow, resource-scoped permission rules.

A remembered allowance ("allow_always") must not turn into "this tool is always
allowed".  Each approval is reduced to a deterministic ``RememberScope`` that
names the exact resource the user approved:

* file tools -> the canonical path of the file;
* shell -> the exact argv plus working directory, and only when the command has
  no shell metacharacters;
* ``web_fetch`` -> the URL origin (scheme + host + optional port);
* everything else -> a hash of the normalised arguments.

Calls that cannot be reduced to a safe, narrow scope are still allowed once,
but are marked ``rememberable=False`` so no rule is persisted for them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .db import connect
from .ids import new_id
from .store import utc_now

# Shell syntax that can compose commands, redirect, expand, glob or run
# substitutions.  Matches the conservative gate in approval_rules.py.
_SHELL_META = re.compile(r"[;|&<>`$(){}[\]*?!~#\n\r]")

_FILE_TOOLS = frozenset({
    "read_file",
    "write_file",
    "edit_file",
    "list_dir",
    "glob",
    "grep",
    "read_image",
    "repo_map",
})
_SHELL_TOOLS = frozenset({"shell", "shell_start"})


@dataclass(frozen=True)
class RememberScope:
    scope_type: str
    scope: str
    display: str
    argument_hash: str
    rememberable: bool = True
    reason: str = ""


def _spec_get(spec: Any, key: str, default: Any = None) -> Any:
    if spec is None:
        return default
    if isinstance(spec, dict):
        return spec.get(key, default)
    return getattr(spec, key, default)


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def argument_hash(tool: str, arguments: Any) -> str:
    """Stable hash of (tool, normalised arguments) for display/audit events."""
    return _sha256(f"{tool}\n{_canonical_json(arguments)}")


def _exact_args_scope(tool: str, arguments: Any, arg_hash: str) -> RememberScope:
    canonical = _canonical_json(arguments)
    scope = f"sha256:{_sha256(canonical)}"
    return RememberScope(
        scope_type="exact_args",
        scope=scope,
        display=f"{tool} {canonical}"[:500],
        argument_hash=arg_hash,
        rememberable=True,
    )


def _workspace_path(workspace: Any, resolved: bool = False) -> Path:
    if workspace is None or (isinstance(workspace, str) and not workspace.strip()):
        return Path.cwd().resolve()
    if resolved and isinstance(workspace, Path):
        # Runtime already validated/resolved the workspace; avoid rebuilding and
        # expanduser() on the same Path at every tool authorization.
        return workspace
    try:
        raw = Path(workspace).expanduser()
        return raw if resolved else raw.resolve()
    except (OSError, RuntimeError, ValueError):
        return Path(workspace).expanduser().absolute()


def _is_file_tool(tool: str, spec: Any) -> bool:
    if tool in _FILE_TOOLS:
        return True
    if spec is None:
        return False
    parameters = _spec_get(spec, "parameters")
    if not isinstance(parameters, dict):
        return False
    properties = parameters.get("properties")
    return isinstance(properties, dict) and "path" in properties


def _has_parent_segment(raw: str) -> bool:
    try:
        return ".." in Path(raw).parts
    except (OSError, RuntimeError, ValueError):
        return True


def _symlink_component(raw: Path, base: Path) -> bool:
    """True when any component of the supplied path is a symlink."""
    return _symlink_component_and_final(raw, base)[0]


def _symlink_component_and_final(
    raw: Path, base: Path,
) -> tuple[bool, os.stat_result | None]:
    """Check symlinks and return the final component's lstat when available.

    Callers can use the final lstat mode to answer ``is_dir`` without a second
    ``stat`` syscall on the common safe path. Missing components behave like
    ``Path.is_symlink`` (not a symlink) and yield ``None``.
    """
    try:
        if raw.is_absolute():
            parts = raw.parts[1:]
            current = Path(raw.anchor)
        else:
            parts = [part for part in raw.parts if part not in ("", ".")]
            current = base
        final_info: os.stat_result | None = None
        for part in parts:
            if part == "..":
                return True, None
            current = current / part
            try:
                info = os.lstat(current)
            except OSError:
                info = None
            if info is not None and stat.S_ISLNK(info.st_mode):
                return True, None
            final_info = info
        if not parts:
            try:
                final_info = os.lstat(current)
            except OSError:
                final_info = None
        return False, final_info
    except (OSError, RuntimeError, ValueError):
        return True, None


def _file_scope(
    tool: str,
    arguments: dict[str, Any],
    workspace: Any,
    arg_hash: str,
    *,
    workspace_resolved: bool = False,
) -> RememberScope | None:
    raw_value = arguments.get("path")
    if not isinstance(raw_value, str) or not raw_value.strip():
        return None
    base = _workspace_path(workspace, workspace_resolved)
    raw_text = raw_value
    try:
        raw_path = Path(os.path.expanduser(raw_text))
    except (OSError, RuntimeError, ValueError):
        raw_path = Path(raw_text)
    absolute = raw_path if raw_path.is_absolute() else base / raw_path

    reasons: list[str] = []
    if str(absolute).startswith("//"):
        # Path("//proc/...") keeps anchor "//" and is not canonical: POSIX
        # treats it as implementation-defined, while resolved checks expect
        # a single "/".  Never reuse such a lexical scope.
        reasons.append("路径包含非规范前导斜杠")
    has_parent = _has_parent_segment(raw_text)
    if has_parent:
        reasons.append("路径包含 .. 段")
    has_symlink, final_info = _symlink_component_and_final(raw_path, base)
    if has_symlink:
        reasons.append("路径包含符号链接")

    if not reasons:
        # No ``..`` and every component was checked as a non-symlink above:
        # the lexical absolute path already equals realpath(absolute).
        target = absolute
    else:
        try:
            target = absolute.resolve(strict=False)
        except (OSError, RuntimeError, ValueError):
            target = absolute.absolute()
            reasons.append("路径无法解析")

    is_directory = False
    if not reasons and final_info is not None:
        is_directory = stat.S_ISDIR(final_info.st_mode) or target == base
    else:
        try:
            is_directory = target.is_dir() or target == base
        except OSError:
            is_directory = target == base
    if is_directory:
        reasons.append("不能按目录或整个工作区保存规则")

    scope = str(target)
    return RememberScope(
        scope_type="file_path",
        scope=scope,
        display=scope,
        argument_hash=arg_hash,
        rememberable=not reasons,
        reason="；".join(reasons),
    )


def _shell_cwd(workspace: Any, resolved: bool = False) -> str:
    return str(_workspace_path(workspace, resolved))


def _shell_scope(
    tool: str,
    arguments: dict[str, Any],
    workspace: Any,
    arg_hash: str,
    *,
    workspace_resolved: bool = False,
) -> RememberScope:
    command = arguments.get("command")
    cwd = _shell_cwd(workspace, workspace_resolved)
    if not isinstance(command, str) or not command.strip():
        return RememberScope(
            scope_type="shell_argv",
            scope=f"sha256:{_sha256(_canonical_json(arguments))}",
            display=(command if isinstance(command, str) else "")[:500],
            argument_hash=arg_hash,
            rememberable=False,
            reason="shell 命令为空或无效",
        )
    display = f"{command} (cwd: {cwd})"[:500]
    if _SHELL_META.search(command):
        return RememberScope(
            scope_type="shell_argv",
            scope=f"sha256:{_sha256(_canonical_json(arguments))}",
            display=display,
            argument_hash=arg_hash,
            rememberable=False,
            reason="shell 命令包含元字符",
        )
    try:
        argv = shlex.split(command, posix=True)
    except ValueError:
        return RememberScope(
            scope_type="shell_argv",
            scope=f"sha256:{_sha256(_canonical_json(arguments))}",
            display=display,
            argument_hash=arg_hash,
            rememberable=False,
            reason="shell 命令无法解析为 argv",
        )
    if not argv:
        return RememberScope(
            scope_type="shell_argv",
            scope=f"sha256:{_sha256(_canonical_json(arguments))}",
            display=display,
            argument_hash=arg_hash,
            rememberable=False,
            reason="shell 命令为空",
        )
    scope = _canonical_json({"argv": argv, "cwd": cwd})
    return RememberScope(
        scope_type="shell_argv",
        scope=scope,
        display=display,
        argument_hash=arg_hash,
        rememberable=True,
    )


def _web_origin(url: Any) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        parsed = urlsplit(url.strip())
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"}:
            return None
        host = parsed.hostname
        if not host:
            return None
        port = parsed.port
    except ValueError:
        return None
    host = host.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    netloc = f"{host}:{port}" if port is not None and port != default_port else host
    return f"{scheme}://{netloc}"


def build_scope(
    tool: str,
    arguments: Any,
    *,
    workspace: Path | str | None = None,
    spec: Any = None,
    workspace_resolved: bool = False,
) -> RememberScope:
    """Reduce one tool call to the narrowest rule scope we can justify."""
    if not isinstance(arguments, dict):
        arguments = {}
    tool_name = str(tool or "")
    arg_hash = argument_hash(tool_name, arguments)

    # Unknown tools and MCP tools have no schema we can reason about: a single
    # approval must never be promoted to a durable rule.
    if tool_name.startswith("mcp_") or spec is None:
        base = _exact_args_scope(tool_name, arguments, arg_hash)
        return RememberScope(
            scope_type=base.scope_type,
            scope=base.scope,
            display=base.display,
            argument_hash=arg_hash,
            rememberable=False,
            reason="MCP 工具" if tool_name.startswith("mcp_") else "未知工具（缺少工具定义）",
        )

    if tool_name == "web_fetch":
        origin = _web_origin(arguments.get("url"))
        if origin is not None:
            return RememberScope(
                scope_type="web_origin",
                scope=origin,
                display=origin,
                argument_hash=arg_hash,
                rememberable=True,
            )
        base = _exact_args_scope(tool_name, arguments, arg_hash)
        return RememberScope(
            scope_type=base.scope_type,
            scope=base.scope,
            display=base.display,
            argument_hash=arg_hash,
            rememberable=True,
            reason="URL 无法解析，按精确参数记忆",
        )

    if tool_name in _SHELL_TOOLS:
        return _shell_scope(
            tool_name, arguments, workspace, arg_hash,
            workspace_resolved=workspace_resolved,
        )

    if _is_file_tool(tool_name, spec):
        scoped = _file_scope(
            tool_name, arguments, workspace, arg_hash,
            workspace_resolved=workspace_resolved,
        )
        if scoped is not None:
            return scoped
        return _exact_args_scope(tool_name, arguments, arg_hash)

    return _exact_args_scope(tool_name, arguments, arg_hash)


def _default_scope_type(tool: str) -> str:
    tool = str(tool or "")
    if tool == "web_fetch":
        return "web_origin"
    if tool in _SHELL_TOOLS:
        return "shell_argv"
    if tool in _FILE_TOOLS:
        return "file_path"
    return "exact_args"


def _coerce_scope(
    tool: str,
    scope: Any,
    *,
    scope_type: str | None = None,
    display: str | None = None,
) -> RememberScope:
    if isinstance(scope, RememberScope):
        if scope_type is None or scope_type == scope.scope_type:
            return scope
        return RememberScope(
            scope_type=str(scope_type),
            scope=scope.scope,
            display=display or scope.display,
            argument_hash=scope.argument_hash,
            rememberable=scope.rememberable,
            reason=scope.reason,
        )
    if hasattr(scope, "scope_type") and hasattr(scope, "scope"):
        return RememberScope(
            scope_type=str(getattr(scope, "scope_type")),
            scope=str(getattr(scope, "scope")),
            display=str(display or getattr(scope, "display", getattr(scope, "scope"))),
            argument_hash=str(getattr(scope, "argument_hash", "")),
            rememberable=bool(getattr(scope, "rememberable", True)),
            reason=str(getattr(scope, "reason", "")),
        )
    scope_text = str(scope)
    return RememberScope(
        scope_type=str(scope_type or _default_scope_type(tool)),
        scope=scope_text,
        display=str(display or scope_text),
        argument_hash="",
        rememberable=True,
    )


def _row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "tool": row["tool"],
        "scope_type": row["scope_type"],
        "scope": row["scope"],
        "effect": row["effect"],
        "created_at": row["created_at"],
        "last_used_at": row["last_used_at"],
    }


def _db_path(store: Any) -> Path:
    return Path(store.db_path)


def add_rule(
    store: Any,
    session_id: str,
    tool: str,
    scope: Any,
    effect: str = "allow",
    *,
    scope_type: str | None = None,
    display: str | None = None,
) -> dict[str, Any]:
    """Persist one rule (idempotent on the unique key) and return its row."""
    scoped = _coerce_scope(tool, scope, scope_type=scope_type, display=display)
    effect = str(effect or "allow")
    if effect == "allow" and not scoped.rememberable:
        raise ValueError(f"scope is not rememberable: {scoped.reason or scoped.scope}")
    conn = connect(_db_path(store))
    try:
        with conn:
            conn.execute(
                "INSERT INTO permission_rules"
                "(id, session_id, tool, scope_type, scope, effect, created_at, last_used_at) "
                "VALUES(?,?,?,?,?,?,?,NULL) "
                "ON CONFLICT(session_id, tool, scope_type, scope, effect) DO NOTHING",
                (
                    new_id("pmr"),
                    session_id,
                    tool,
                    scoped.scope_type,
                    scoped.scope,
                    effect,
                    utc_now(),
                ),
            )
        row = conn.execute(
            "SELECT * FROM permission_rules WHERE session_id=? AND tool=? "
            "AND scope_type=? AND scope=? AND effect=?",
            (session_id, tool, scoped.scope_type, scoped.scope, effect),
        ).fetchone()
    finally:
        conn.close()
    if row is None:  # pragma: no cover - INSERT above guarantees the row
        raise RuntimeError("permission rule could not be stored")
    return _row_to_dict(row)


def find_matching_rule(
    store: Any,
    session_id: str,
    tool: str,
    scope: Any,
    effect: str = "allow",
    *,
    scope_type: str | None = None,
) -> dict[str, Any] | None:
    scoped = _coerce_scope(tool, scope, scope_type=scope_type)
    conn = connect(_db_path(store))
    try:
        row = conn.execute(
            "SELECT * FROM permission_rules WHERE session_id=? AND tool=? "
            "AND scope_type=? AND scope=? AND effect=?",
            (session_id, tool, scoped.scope_type, scoped.scope, str(effect)),
        ).fetchone()
    finally:
        conn.close()
    return _row_to_dict(row) if row is not None else None


def has_any_rule(
    store: Any,
    session_id: str,
    tool: str,
    effect: str = "allow",
) -> bool:
    """Cheap existence check before building a full path/argv scope."""

    conn = connect(_db_path(store))
    try:
        row = conn.execute(
            "SELECT 1 FROM permission_rules WHERE session_id=? AND tool=? "
            "AND effect=? LIMIT 1",
            (session_id, tool, str(effect)),
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def is_denied(
    store: Any,
    session_id: str,
    tool: str,
    scope: Any,
    scope_type: str | None = None,
) -> bool:
    return (
        find_matching_rule(
            store,
            session_id,
            tool,
            scope,
            effect="deny",
            scope_type=scope_type,
        )
        is not None
    )


def list_rules(store: Any, session_id: str | None = None) -> list[dict[str, Any]]:
    conn = connect(_db_path(store))
    try:
        if session_id is None:
            rows = conn.execute(
                "SELECT * FROM permission_rules ORDER BY created_at, id"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM permission_rules WHERE session_id=? "
                "ORDER BY created_at, id",
                (session_id,),
            ).fetchall()
    finally:
        conn.close()
    return [_row_to_dict(row) for row in rows]


def revoke_rule(store: Any, rule_id: str) -> bool:
    conn = connect(_db_path(store))
    try:
        with conn:
            cursor = conn.execute("DELETE FROM permission_rules WHERE id=?", (rule_id,))
            deleted = cursor.rowcount
    finally:
        conn.close()
    return bool(deleted)


def mark_rule_used(store: Any, rule_id: str) -> None:
    conn = connect(_db_path(store))
    try:
        with conn:
            conn.execute(
                "UPDATE permission_rules SET last_used_at=? WHERE id=?",
                (utc_now(), rule_id),
            )
    finally:
        conn.close()
