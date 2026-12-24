from __future__ import annotations

import asyncio
import difflib
import errno
import fnmatch
import json
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..path_policy import (
    is_credential_path_resolved,
    is_in_data_read_dir_resolved,
    is_pseudo_fs_resolved,
    read_access_reason_resolved,
)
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


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    """Atomically replace ``path`` with ``data``.

    The bytes go to a unique temporary file in the same directory and are
    swapped in with ``os.replace`` only after a full write + fsync, so an IO
    error mid-write can never leave a truncated target.  Existing permission
    bits are preserved (a plain temp file would otherwise reset them); best
    effort ownership preservation keeps same-owner reads/copies working.
    Existing targets that must keep their inode (hardlinks, other owners) or
    that the current process could not open for writing follow the historical
    in-place write semantics instead of being replaced by rename.
    Callers must pass a resolved, non-symlink path so ``os.replace`` cannot
    swap out a link entry by accident.
    """

    try:
        existing = path.stat()
    except OSError:
        existing = None
    if existing is not None and not stat.S_ISREG(existing.st_mode):
        # FIFOs, devices and sockets are nodes, not mutable regular files.
        # Replacing them by rename would destroy the special node; preserve
        # the historical in-place write semantics for these targets.
        _write_in_place(path, data)
        return
    if existing is not None and _must_write_in_place(path, existing):
        _write_in_place(path, data)
        return
    # Keep ordinary rwx bits only: in-place writes clear setuid/setgid, and a
    # temp file should not expose new content under a wider mode while it is
    # being prepared.
    mode = (
        stat.S_IMODE(existing.st_mode) & 0o777
        if existing is not None
        else None
    )
    parent = path.parent
    base_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    base_flags |= getattr(os, "O_BINARY", 0)
    base_flags |= getattr(os, "O_CLOEXEC", 0)
    fd = -1
    tmp_path: Path | None = None
    temp_denied = False
    for _ in range(16):
        # Fixed short name: embedding the target basename overflowed NAME_MAX
        # (255 bytes) for long but valid filenames and turned writes into
        # ENAMETOOLONG failures.
        candidate = parent / f".dsh-{os.getpid()}-{secrets.token_hex(6)}.tmp"
        try:
            # Existing targets start private and get their preserved mode
            # before the swap; brand-new targets use 0o666 masked by umask,
            # matching normal file creation.
            fd = os.open(candidate, base_flags, 0o600 if mode is not None else 0o666)
        except FileExistsError:
            continue
        except OSError as exc:
            if existing is not None and exc.errno in (
                errno.EACCES,
                errno.EPERM,
                errno.EROFS,
            ):
                # The target is writable but its directory is not (or is
                # read-only): rename cannot be done, while in-place writing
                # the existing file historically succeeded.  Let the
                # in-place open report the real error when the filesystem is
                # read-only.
                temp_denied = True
                break
            raise
        tmp_path = candidate
        break
    if temp_denied:
        _write_in_place(path, data)
        return
    if tmp_path is None or fd < 0:
        raise OSError("无法创建临时文件")
    try:
        with os.fdopen(fd, "wb") as stream:
            fd = -1
            stream.write(data)
            stream.flush()
            if mode is not None and hasattr(os, "fchmod"):
                try:
                    os.fchmod(stream.fileno(), mode)
                except OSError:
                    pass
            if (
                existing is not None
                and hasattr(os, "fchown")
                and hasattr(os, "geteuid")
                and os.geteuid() == 0
            ):
                try:
                    os.fchown(
                        stream.fileno(), existing.st_uid, existing.st_gid
                    )
                except OSError:
                    pass
            os.fsync(stream.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if fd != -1:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _write_in_place(path: Path, data: bytes) -> None:
    """Write directly to an existing inode (FIFO/special/hardlinked target)."""

    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_TRUNC
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(path, flags, 0o666)
    try:
        stream = os.fdopen(fd, "wb")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise
    with stream:
        stream.write(data)


def _path_is_writable(path: Path) -> bool:
    try:
        return os.access(path, os.W_OK)
    except (OSError, NotImplementedError):
        return False


def _must_write_in_place(path: Path, existing: os.stat_result) -> bool:
    """True when rename-replacing would bypass old in-place semantics."""

    # Match the historical write_text() permission check: a non-writable
    # target (for non-root) must fail, not be replaced via a writable parent
    # directory.  Root can open read-only files, so os.access() keeps that
    # behavior too.
    if not _path_is_writable(path):
        return True
    try:
        parent_writable = os.access(path.parent, os.W_OK)
    except (OSError, NotImplementedError):
        parent_writable = True
    if not parent_writable:
        # Rename needs a writable directory even when the file itself is
        # writable; historical in-place writes only needed the file.
        return True
    # Renaming breaks hardlink aliases and (for non-root) changes ownership.
    if existing.st_nlink > 1:
        return True
    if hasattr(os, "geteuid") and existing.st_uid != os.geteuid():
        return True
    return False


def _normalized_newlines_with_index(raw: str) -> tuple[str, list[int]]:
    """Normalize CRLF/CR/LF to LF and map LF char boundaries back to raw indexes."""

    chars: list[str] = []
    boundaries: list[int] = [0]
    index = 0
    length = len(raw)
    while index < length:
        char = raw[index]
        if char == "\r":
            if index + 1 < length and raw[index + 1] == "\n":
                index += 2
            else:
                index += 1
            chars.append("\n")
        elif char == "\n":
            index += 1
            chars.append("\n")
        else:
            index += 1
            chars.append(char)
        boundaries.append(index)
    return "".join(chars), boundaries


def _preferred_newline(raw: str, start: int, end: int) -> str:
    """Pick the local line-ending style for replacement text in mixed files."""

    segment = raw[start:end]
    match = re.search(r"\r\n|\r|\n", segment)
    if match is not None:
        return match.group(0)
    match = re.search(r"\r\n|\r|\n", raw[end:])
    if match is not None:
        return match.group(0)
    matches = list(re.finditer(r"\r\n|\r|\n", raw[:start]))
    if matches:
        return matches[-1].group(0)
    return "\n"


def _replace_text_once_or_all(
    raw: str,
    needle: str,
    replacement: str,
    replace_all: bool,
) -> tuple[str | None, int, str | None]:
    """Replace normalized ``needle`` occurrences in evolving raw text.

    Returns ``(new_raw, replaced_count, error)``. Untouched bytes and local
    line endings stay exact; replacement-only normalization is local.  The
    helper never writes to disk, so callers can apply a batch in memory and
    persist only after every replacement succeeds.
    """

    needle_norm, _ = _normalized_newlines_with_index(needle)
    replacement_norm, _ = _normalized_newlines_with_index(replacement)
    old_norm, raw_boundaries = _normalized_newlines_with_index(raw)
    matches: list[int] = []
    search_from = 0
    while True:
        found = old_norm.find(needle_norm, search_from)
        if found < 0:
            break
        matches.append(found)
        search_from = found + max(1, len(needle_norm))
    count = len(matches)
    if count == 0:
        return None, 0, "没有找到 old_string"
    if count > 1 and not replace_all:
        return (
            None,
            count,
            f"old_string 出现了 {count} 次；请提供更精确的上下文，或设置 replace_all=true",
        )
    selected = matches if replace_all else matches[:1]
    raw_parts: list[str] = []
    last_char = ""
    raw_cursor = 0

    def emit(piece: str) -> None:
        nonlocal last_char
        if not piece:
            return
        # Splicing can bring a bare CR and LF together; without a separator the
        # pair would read back as one CRLF, silently dropping a line break.
        if last_char == "\r" and piece[0] == "\n":
            raw_parts.append("\r")
        raw_parts.append(piece)
        last_char = piece[-1]

    for found in selected:
        raw_start = raw_boundaries[found]
        raw_end = raw_boundaries[found + len(needle_norm)]
        emit(raw[raw_cursor:raw_start])
        newline = _preferred_newline(raw, raw_start, raw_end)
        emit(replacement_norm.replace("\n", newline))
        raw_cursor = raw_end
    emit(raw[raw_cursor:])
    return "".join(raw_parts), len(selected), None


def _denied_path(
    ctx: ToolContext,
    path: Path,
    *,
    write: bool = False,
    resolved: bool = False,
) -> str | None:
    """应用数据目录（密钥/设置/事件库）对 agent 一律不可见。

    审计（2026-12-14）：``/api/files`` 早就拒绝 data_dir，但 ``read_file`` 接受任意
    绝对路径且不是敏感工具，``cat <data_dir>/secrets.json`` 还能命中只读白名单——
    真实 Key 因此可能进入事件库、上下文和供应商请求。这里在工具层统一拦掉。

    审批边界（2026-12-21）：这里只做硬拒绝；工作区外的读取以及凭据/密钥位置
    （~/.ssh、~/.aws、浏览器凭据库、token/key 文件等）由
    ``permissions.dynamic_sensitive_reason`` 判定为动态敏感并转显式人工审批，
    正常工作区内的普通文件读取仍保持只读免审批。
    """

    if resolved:
        target = path
    else:
        try:
            target = path.resolve()
        except OSError:
            return None
    text_target = str(target)
    if text_target.startswith("//"):
        target = Path("/" + text_target.lstrip("/"))
    # 伪文件系统：/proc/self/environ 里就有供应商 Key（环境变量注入是受支持的配置方式），
    # 只挡 data_dir 不够（审计 2026-12-14）。/sys、/dev 同理没有读取价值。
    if is_pseudo_fs_resolved(target):
        return f"拒绝访问伪文件系统：{target}"
    data_dir = getattr(ctx, "data_dir", None)
    if not data_dir:
        return None
    base = getattr(ctx, "resolved_data_dir", None)
    if base is None:
        try:
            base = Path(data_dir).resolve()
        except OSError:
            return None
    else:
        base = Path(base)
    base_text = str(base)
    if base_text.startswith("//"):
        base = Path("/" + base_text.lstrip("/"))
    if target == base or base in target.parents:
        if not write and is_in_data_read_dir_resolved(target, base):
            return None
        return f"拒绝访问应用数据目录：{target}（密钥与设置不属于工作区内容）"
    return None


def _safe_rel(ctx: ToolContext, path: Path) -> str:
    try:
        base = (
            ctx.workspace
            if getattr(ctx, "workspace_resolved", False)
            else ctx.workspace.resolve()
        )
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def _workspace_resolved(ctx: ToolContext) -> Path:
    try:
        if getattr(ctx, "workspace_resolved", False):
            return Path(ctx.workspace)
        return Path(ctx.workspace).resolve()
    except (OSError, RuntimeError, ValueError):
        return Path(ctx.workspace)


def _lexical_abs(ctx: ToolContext, raw: str) -> Path | None:
    """Absolute lexical path without following symlinks."""

    try:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = Path(ctx.workspace) / candidate
        text = os.path.normpath(str(candidate))
        if text.startswith("//"):
            text = "/" + text.lstrip("/")
        return Path(text)
    except (OSError, RuntimeError, ValueError):
        return None


def _approved_read_target(ctx: ToolContext, target: Path, tool: str = "read_file") -> bool:
    """True when an explicit approval/allow rule covers ``target`` for this call."""

    store = getattr(ctx, "store", None)
    if store is None:
        return False
    scope_text = str(target)
    try:
        from ..permission_rules import RememberScope, find_matching_rule

        scope = RememberScope(
            scope_type="file_path",
            scope=scope_text,
            display=scope_text,
            argument_hash="",
        )
        if find_matching_rule(store, ctx.session_id, tool, scope, "allow") is not None:
            return True
    except Exception:  # noqa: BLE001 - missing rule table must fail closed
        pass
    try:
        events = store.events_of_type(ctx.session_id, "approval.resolved", limit=200)
    except Exception:  # noqa: BLE001
        return False
    for event in events:
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        if data.get("decision") not in {"allow", "allow_always"}:
            continue
        if ctx.run_id and data.get("run_id") not in {None, ctx.run_id}:
            continue
        if data.get("scope_type") != "file_path":
            continue
        if str(data.get("scope")) == scope_text:
            return True
    return False


def _read_target_denied(
    ctx: ToolContext,
    *,
    raw: str,
    opened: Path,
    tool: str = "read_file",
) -> str | None:
    """Re-apply the full read policy to the object actually opened.

    Credential paths and paths outside the workspace normally required an
    explicit approval at authorization time, based on the requested path.  If
    the opened object differs from the lexical request (symlink swap or
    ancestor-directory replacement), only an explicit approval/rule naming the
    real opened target can authorize it.
    """

    if getattr(ctx, "mode", "") == "full":
        return None
    workspace = _workspace_resolved(ctx)
    reason = read_access_reason_resolved(opened, workspace=workspace)
    if reason is None:
        return None
    lexical = _lexical_abs(ctx, raw)
    if lexical is not None and opened == lexical:
        return None
    if _approved_read_target(ctx, opened, tool):
        return None
    return f"{reason}（实际打开对象与请求路径不一致，拒绝读取）"


_WALK_SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".tox",
}
_MAX_SCAN_ENTRIES = 20_000
_GREP_MAX_FILE_BYTES = 2_000_000
_GREP_MAX_LINE_CHARS = 400
_GREP_TIMEOUT_MS = 15_000
_GREP_TIMEOUT_MAX_MS = 60_000
_FILE_EDIT_MAX_BYTES = 10_000_000

# Regex search runs in a dedicated Python process: a pathological pattern can
# pin CPython's ``re`` in backtracking with no way to interrupt it in-thread,
# which used to freeze the whole event loop. The worker receives the file list
# once (no per-line or per-file spawn) and returns only bounded match records.
_GREP_WORKER_SOURCE = r'''
import json
import os
import re
import stat
import sys


def main():
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    regex = re.compile(
        payload["pattern"],
        re.IGNORECASE if payload.get("ignore_case") else 0,
    )
    files = payload.get("files") or []
    max_results = int(payload.get("max_results", 100))
    max_bytes = int(payload.get("max_file_bytes", 2000000))
    max_line_chars = int(payload.get("max_line_chars", 400))
    matches = []
    skipped = 0
    has_more = False
    for index, path in enumerate(files):
        if has_more:
            break
        try:
            fd = os.open(
                path,
                os.O_RDONLY
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_NOFOLLOW", 0),
            )
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    skipped += 1
                    continue
                # Bind the read to the path that passed the parent's policy
                # walk: a swap to another file must not be returned.
                try:
                    opened = os.readlink(f"/proc/self/fd/{stream.fileno()}")
                except OSError:
                    opened = None
                if opened is not None:
                    if opened.endswith(" (deleted)"):
                        opened = opened[: -len(" (deleted)")]
                    if opened != path:
                        skipped += 1
                        continue
                if info.st_size > max_bytes:
                    skipped += 1
                    continue
                raw = stream.read(max_bytes + 1)
        except (OSError, ValueError):
            skipped += 1
            continue
        if len(raw) > max_bytes:
            skipped += 1
            continue
        if b"\x00" in raw[:4096]:
            skipped += 1
            continue
        text = raw.decode("utf-8", errors="replace")
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not regex.search(line):
                continue
            if len(matches) >= max_results:
                has_more = True
                break
            snippet = line[:max_line_chars]
            if len(line) > max_line_chars:
                snippet += "\u2026"
            matches.append([index, line_number, snippet])
    sys.stdout.buffer.write(json.dumps(
        {"matches": matches, "skipped": skipped, "has_more": has_more},
        ensure_ascii=False,
    ).encode("utf-8"))


if __name__ == "__main__":
    main()
'''


def _grep_launch_kwargs() -> dict[str, Any]:
    if os.name == "posix":
        return {"start_new_session": True}
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {}


def _grep_worker_env() -> dict[str, str]:
    """Minimal environment for the isolated grep worker."""

    if os.name == "nt":
        keys = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
    else:
        keys = ()
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env["LC_ALL"] = "C.UTF-8"
    env["PYTHONSAFEPATH"] = "1"
    return env


async def _terminate_grep_worker(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        if os.name == "posix":
            try:
                if process.pid and process.pid > 1 and process.pid != os.getpgrp():
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    process.kill()
                except (ProcessLookupError, OSError):
                    pass
        else:
            try:
                process.kill()
            except (ProcessLookupError, OSError):
                pass
    try:
        await asyncio.wait_for(process.wait(), timeout=2)
    except (asyncio.TimeoutError, ProcessLookupError, OSError):
        pass


async def _run_grep_worker(
    payload: dict[str, Any], timeout_ms: int
) -> dict[str, Any]:
    command = [sys.executable or "python3"]
    if sys.version_info >= (3, 11):
        command.append("-P")
    command.extend(["-I", "-c", _GREP_WORKER_SOURCE])
    neutral_cwd = os.path.abspath(os.sep) if os.name == "posix" else None
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_grep_worker_env(),
        cwd=neutral_cwd,
        **_grep_launch_kwargs(),
    )
    request = json.dumps(payload).encode("utf-8")

    async def feed() -> None:
        try:
            if process.stdin is not None:
                process.stdin.write(request)
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            try:
                if process.stdin is not None:
                    process.stdin.close()
                    await process.stdin.wait_closed()
            except (OSError, RuntimeError):
                pass

    async def read_all(stream: asyncio.StreamReader | None) -> bytes:
        if stream is None:
            return b""
        try:
            return await stream.read()
        except (OSError, asyncio.IncompleteReadError):
            return b""

    async def wait_exit() -> int:
        while process.returncode is None:
            await asyncio.sleep(0.005)
        return int(process.returncode)

    wait_task = asyncio.create_task(wait_exit())
    out_task = asyncio.create_task(read_all(process.stdout))
    err_task = asyncio.create_task(read_all(process.stderr))
    feed_task = asyncio.create_task(feed())
    tasks = (wait_task, out_task, err_task, feed_task)
    try:
        done, pending = await asyncio.wait(
            tasks,
            timeout=timeout_ms / 1000.0,
            return_when=asyncio.FIRST_EXCEPTION,
        )
        if pending:
            for task in done:
                if task.done() and not task.cancelled():
                    exc = task.exception()
                    if exc is not None:
                        raise exc
            raise asyncio.TimeoutError
        for task in tasks:
            task.result()
        stdout = out_task.result()
        stderr = err_task.result()
    except asyncio.TimeoutError:
        await _terminate_grep_worker(process)
        raise
    except asyncio.CancelledError:
        await _terminate_grep_worker(process)
        raise
    except BaseException:
        await _terminate_grep_worker(process)
        raise
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        transport = getattr(process, "_transport", None)
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()[:500]
        raise RuntimeError(
            f"grep 工作进程异常退出（{process.returncode}）"
            + (f"：{detail}" if detail else "")
        )
    try:
        decoded = json.loads(stdout.decode("utf-8", errors="replace"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"grep 工作进程返回了无效结果：{exc}") from None
    if not isinstance(decoded, dict):
        raise RuntimeError("grep 工作进程返回了无效结果。")
    return decoded


def _parse_glob_pattern(raw: Any) -> list[str]:
    pattern = str(raw or "").strip()
    if not pattern:
        raise ValueError("glob 模式不能为空")
    if pattern.startswith("/") or (
        len(pattern) >= 2 and pattern[0].isalpha() and pattern[1] == ":"
    ):
        raise ValueError("glob 模式必须是相对路径")
    while pattern.startswith("./"):
        pattern = pattern[2:]
    parts = [part for part in pattern.split("/") if part not in ("", ".")]
    if not parts:
        raise ValueError("glob 模式不能为空")
    if any(part == ".." for part in parts):
        raise ValueError("glob 模式不能包含 ..")
    return parts


def _glob_matches(
    rel_parts: tuple[str, ...],
    pattern_parts: list[str],
    *,
    basename_anywhere: bool,
) -> bool:
    if basename_anywhere and len(pattern_parts) == 1:
        return bool(rel_parts) and fnmatch.fnmatchcase(
            rel_parts[-1], pattern_parts[0]
        )
    memo: dict[tuple[int, int], bool] = {}

    def match(pattern_index: int, path_index: int) -> bool:
        key = (pattern_index, path_index)
        if key in memo:
            return memo[key]
        if pattern_index == len(pattern_parts):
            result = path_index == len(rel_parts)
        elif pattern_parts[pattern_index] == "**":
            result = match(pattern_index + 1, path_index) or (
                path_index < len(rel_parts)
                and match(pattern_index, path_index + 1)
            )
        elif path_index >= len(rel_parts):
            result = False
        else:
            result = fnmatch.fnmatchcase(
                rel_parts[path_index], pattern_parts[pattern_index]
            ) and match(pattern_index + 1, path_index + 1)
        memo[key] = result
        return result

    return match(0, 0)


def _walk_entries(root: Path, ctx: ToolContext, state: dict[str, Any]):
    """Traverse root without following links; skip blocked data trees and noise."""

    stack: list[tuple[Path, tuple[str, ...]]] = [(root, ())]
    while stack:
        directory, rel = stack.pop()
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda item: item.name)
        except OSError:
            continue
        children: list[tuple[Path, tuple[str, ...]]] = []
        for entry in entries:
            state["entries"] += 1
            if state["entries"] > _MAX_SCAN_ENTRIES:
                state["truncated"] = True
                return
            try:
                if entry.is_symlink():
                    continue
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                continue
            if is_dir and entry.name in _WALK_SKIP_DIRS:
                continue
            path = Path(entry.path)
            if is_dir:
                if _denied_path(ctx, path):
                    continue
            elif not is_file:
                continue
            child_rel = rel + (entry.name,)
            yield path, child_rel, is_dir
            if is_dir:
                children.append((path, child_rel))
        for child in reversed(children):
            stack.append(child)


def _clamped_int(
    args: dict[str, Any], name: str, default: int, low: int, high: int
) -> int:
    raw = args.get(name, default)
    try:
        value = int(default if raw is None else raw)
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def _format_range_unified(start: int, stop: int) -> str:
    """Mirror ``difflib._format_range_unified`` for hunk headers."""

    beginning = start + 1
    length = stop - start
    if length == 1:
        return str(beginning)
    if not length:
        beginning -= 1
    return f"{beginning},{length}"


def _unified_from_opcodes(
    old_lines: list[str],
    new_lines: list[str],
    opcodes: list[tuple[str, int, int, int, int]],
    fromfile: str,
    tofile: str,
    *,
    n: int = 3,
    max_chars: int = 120_000,
) -> list[str]:
    """Build ``difflib.unified_diff`` lines from one SequenceMatcher pass.

    ``difflib.unified_diff`` constructs its own SequenceMatcher, so calling it
    after ``get_opcodes()`` ran the O(ND) diff twice.  Grouping and formatting
    below mirror ``SequenceMatcher.get_grouped_opcodes``/``unified_diff`` and
    stop appending once the caller's truncation budget is exceeded.
    """

    if not opcodes:
        return []
    codes = [list(code) for code in opcodes]
    if codes[0][0] == "equal":
        tag, i1, i2, j1, j2 = codes[0]
        codes[0] = [tag, max(i1, i2 - n), i2, max(j1, j2 - n), j2]
    if codes[-1][0] == "equal":
        tag, i1, i2, j1, j2 = codes[-1]
        codes[-1] = [tag, i1, min(i2, i1 + n), j1, min(j2, j1 + n)]
    nn = n + n
    groups: list[list[tuple[str, int, int, int, int]]] = []
    group: list[tuple[str, int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal" and i2 - i1 > nn:
            group.append((tag, i1, min(i2, i1 + n), j1, min(j2, j1 + n)))
            groups.append(group)
            group = []
            i1, j1 = max(i1, i2 - n), max(j1, j2 - n)
        group.append((tag, i1, i2, j1, j2))
    if group and not (len(group) == 1 and group[0][0] == "equal"):
        groups.append(group)
    if not groups:
        return []

    lines = [f"--- {fromfile}", f"+++ {tofile}"]
    used = sum(len(line) + 1 for line in lines)
    budget = max_chars + 1
    for group in groups:
        first, last = group[0], group[-1]
        lines.append(
            f"@@ -{_format_range_unified(first[1], last[2])} "
            f"+{_format_range_unified(first[3], last[4])} @@"
        )
        used += len(lines[-1]) + 1
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for line in old_lines[i1:i2]:
                    lines.append(" " + line)
                    used += len(line) + 2
                    if used > budget:
                        return lines
                continue
            if tag in {"replace", "delete"}:
                for line in old_lines[i1:i2]:
                    lines.append("-" + line)
                    used += len(line) + 2
                    if used > budget:
                        return lines
            if tag in {"replace", "insert"}:
                for line in new_lines[j1:j2]:
                    lines.append("+" + line)
                    used += len(line) + 2
                    if used > budget:
                        return lines
    return lines


def build_diff(old: str, new: str, path: str) -> tuple[int, int, str]:
    if old == new:
        return 0, 0, ""
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    opcodes = _positional_opcodes_if_safe(old_lines, new_lines)
    if opcodes is None:
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
        opcodes = matcher.get_opcodes()
    plus = minus = 0
    for tag, i1, i2, j1, j2 in opcodes:
        if tag in {"replace", "delete"}:
            minus += i2 - i1
        if tag in {"replace", "insert"}:
            plus += j2 - j1
    diff_lines = _unified_from_opcodes(
        old_lines,
        new_lines,
        opcodes,
        f"a/{path}",
        f"b/{path}",
    )
    return plus, minus, "\n".join(diff_lines)[:120_000]


def _positional_opcodes_if_safe(
    old_lines: list[str], new_lines: list[str],
) -> list[tuple[str, int, int, int, int]] | None:
    """Return SequenceMatcher-compatible opcodes for pure in-place edits.

    Fast path only when both sides have equal length, every line is unique
    within its own side, and every shared line occurs at the same index.
    Under those conditions no shifted match can exist, so SequenceMatcher's
    greedy longest-match blocks are exactly the aligned equal runs separated
    by ``replace`` runs.  Anything outside this shape (inserts/deletes,
    duplicates, moves) returns ``None`` and uses SequenceMatcher unchanged.
    """

    count = len(old_lines)
    if count != len(new_lines):
        return None
    old_positions: dict[str, int] = {}
    for index, line in enumerate(old_lines):
        if line in old_positions:
            return None
        old_positions[line] = index
    new_positions: dict[str, int] = {}
    for index, line in enumerate(new_lines):
        if line in new_positions:
            return None
        new_positions[line] = index
    for line, index in old_positions.items():
        new_index = new_positions.get(line)
        if new_index is not None and new_index != index:
            return None
    opcodes: list[tuple[str, int, int, int, int]] = []
    index = 0
    while index < count:
        equal = old_lines[index] == new_lines[index]
        end = index + 1
        while end < count and (old_lines[end] == new_lines[end]) == equal:
            end += 1
        opcodes.append(
            ("equal" if equal else "replace", index, end, index, end)
        )
        index = end
    return opcodes


_FAST_LINE_BREAK_BYTES = (
    b"\r",
    b"\x0b",
    b"\x0c",
    b"\x1c",
    b"\x1d",
    b"\x1e",
    # 任一多字节行分隔符（U+0085/U+2028/U+2029）的 UTF-8 首字节；
    # 首字节命中即保守回退，避免逐条扫描多字节模式。
    b"\xc2",
    b"\xe2",
)


def _page_lines(raw: bytes, offset: int, limit: int) -> tuple[list[str], int]:
    """Return ``(selected_lines, total_lines)`` like ``str.splitlines()``.

    For the common case (LF-only UTF-8 text) only the selected lines are
    decoded/split, avoiding a full-file string copy and list of line
    strings on large files.  Any other Unicode line boundary falls back to
    the exact ``decode().splitlines()`` semantics.
    """

    if not raw:
        return [], 0
    if not any(raw.find(marker) != -1 for marker in _FAST_LINE_BREAK_BYTES):
        total = raw.count(b"\n")
        if not raw.endswith(b"\n"):
            total += 1
        start_line = offset - 1
        if start_line >= total:
            return [], total
        remaining = min(limit, total - start_line)
        if start_line > 1000:
            # 大 offset 时 Python 逐行 index 循环很贵，用 C 层 split(maxsplit)
            # 一次定位（只解码选中的切片），仍显著快于整文件 decode。
            parts = raw.split(b"\n", start_line + remaining)
            return [
                part.decode("utf-8", errors="replace")
                for part in parts[start_line:start_line + remaining]
            ], total
        pos = 0
        for _ in range(start_line):
            pos = raw.index(b"\n", pos) + 1
        selected: list[str] = []
        for _ in range(remaining):
            end = raw.find(b"\n", pos)
            if end == -1:
                end = len(raw)
            selected.append(raw[pos:end].decode("utf-8", errors="replace"))
            pos = end + 1
        return selected, total
    lines = raw.decode("utf-8", errors="replace").splitlines()
    return lines[offset - 1:offset - 1 + limit], len(lines)


def _opened_path(fd: int) -> Path | None:
    """Return the actual path behind an open fd via /proc when available."""

    try:
        target = os.readlink(f"/proc/self/fd/{fd}")
    except OSError:
        return None
    if not target or not os.path.isabs(target):
        return None
    if target.endswith(" (deleted)"):
        target = target[: -len(" (deleted)")]
        if not target:
            return None
    return Path(target)


class ReadFileTool:
    spec = ToolSpec(
        name="read_file",
        description="读取文本文件（带行号、offset/limit 分页），可读工作区外。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对或绝对）"},
                "offset": {"type": "integer", "minimum": 1, "description": "起始行号，默认 1"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 2000, "description": "最多行数，默认 400"},
            },
            "required": ["path"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        # Always resolve from the caller's argument at execution time.  A
        # pre-resolved path hint can be stale if a symlink was swapped after
        # approval/preparation, and blindly trusting it would bypass both the
        # data_dir and pseudo-fs policy checks.
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        max_bytes = 10_000_000
        try:
            # NONBLOCK prevents opening a FIFO from waiting for a writer. Check
            # the opened descriptor rather than the path to avoid replacement races.
            flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
            flags |= getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(path, flags)
            try:
                stream = os.fdopen(fd, "rb")
            except BaseException:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            with stream:
                info = os.fstat(stream.fileno())
                opened = _opened_path(stream.fileno())
                if opened is not None:
                    opened_denied = _denied_path(ctx, opened, resolved=True)
                    if opened_denied:
                        return ToolResult(opened_denied, is_error=True)
                    opened_denied = _read_target_denied(
                        ctx,
                        raw=str(args["path"]),
                        opened=opened,
                        tool="read_file",
                    )
                    if opened_denied:
                        return ToolResult(opened_denied, is_error=True)
                if stat.S_ISDIR(info.st_mode):
                    return ToolResult(f"这是一个目录，请使用 list_dir：{path}", is_error=True)
                if not stat.S_ISREG(info.st_mode):
                    return ToolResult(f"只能读取普通文件：{path}", is_error=True)
                if info.st_size > max_bytes:
                    return ToolResult(f"文件过大（上限 {max_bytes} bytes）：{path}", is_error=True)
                raw = stream.read(max_bytes + 1)
        except IsADirectoryError:
            return ToolResult(f"这是一个目录，请使用 list_dir：{path}", is_error=True)
        except OSError as exc:
            return ToolResult(f"无法读取文件：{path}（{exc}）", is_error=True)
        if len(raw) > max_bytes:
            return ToolResult(f"文件过大（上限 {max_bytes} bytes）：{path}", is_error=True)
        if b"\x00" in raw[:4096]:
            return ToolResult(f"二进制文件不能按文本读取：{path}（{len(raw)} bytes）", is_error=True)
        offset = max(1, int(args.get("offset", 1) or 1))
        limit = min(2000, max(1, int(args.get("limit", 400) or 400)))
        selected, total_lines = _page_lines(raw, offset, limit)
        numbered = "\n".join(f"{number}: {line}" for number, line in enumerate(selected, start=offset))
        if not selected:
            return ToolResult(f"{_safe_rel(ctx, path)} 没有可显示的内容（共 {total_lines} 行）")
        footer = ""
        if offset - 1 + limit < total_lines:
            footer = f"\n\n[还有 {total_lines - (offset - 1 + limit)} 行未显示，继续用 offset={offset + limit}]"
        return ToolResult(f"{_safe_rel(ctx, path)}（{total_lines} 行）\n{numbered}{footer}")


class WriteFileTool:
    spec = ToolSpec(
        name="write_file",
        description="写入文件（已存在则整体覆盖），返回 +/− 行数并推送实时差异。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径（相对或绝对）"},
                "content": {"type": "string", "description": "完整内容"},
            },
            "required": ["path", "content"],
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path, write=True, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        content = str(args["content"])
        try:
            encoded = content.encode("utf-8")
        except UnicodeEncodeError as exc:
            return ToolResult(
                f"写入内容无法编码为 UTF-8（字符位置 {exc.start}）；"
                f"文件未修改。",
                is_error=True,
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        old = ""
        if path.exists() and path.is_file():
            try:
                size = path.stat().st_size
            except OSError as exc:
                return ToolResult(f"无法读取文件：{path}（{exc}）", is_error=True)
            if size > _FILE_EDIT_MAX_BYTES:
                return ToolResult(
                    f"文件过大（上限 {_FILE_EDIT_MAX_BYTES} bytes），"
                    f"拒绝读取旧内容生成差异：{path}",
                    is_error=True,
                )
            old = _read_text(path)
        try:
            _write_bytes_atomic(path, encoded)
        except OSError as exc:
            return ToolResult(f"无法写入文件：{path}（{exc}）；原文件未修改。", is_error=True)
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
        description=(
            "精确字符串替换；old_string 须唯一。edits 可按顺序原子应用多条替换，"
            "任一条失败则文件不变。返回 +/− 行数。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "文件路径"},
                "old_string": {"type": "string", "description": "要替换的原文（单次模式）"},
                "new_string": {"type": "string", "description": "替换后文本（单次模式）"},
                "replace_all": {"type": "boolean", "description": "单次模式替换全部匹配，默认 false"},
                "edits": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "description": "批量替换（与 old_string/new_string 二选一）；顺序应用，任一失败不改文件",
                    "items": {
                        "type": "object",
                        "properties": {
                            "old_string": {"type": "string"},
                            "new_string": {"type": "string"},
                            "replace_all": {"type": "boolean"},
                        },
                        "required": ["old_string", "new_string"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["path"],
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = _resolve(ctx, str(args["path"]))
        denied = _denied_path(ctx, path, write=True, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        if not path.exists() or not path.is_file():
            return ToolResult(f"文件不存在：{path}", is_error=True)
        try:
            size = path.stat().st_size
        except OSError as exc:
            return ToolResult(f"无法读取文件：{path}（{exc}）", is_error=True)
        if size > _FILE_EDIT_MAX_BYTES:
            return ToolResult(
                f"文件过大（上限 {_FILE_EDIT_MAX_BYTES} bytes），拒绝编辑：{path}",
                is_error=True,
            )
        try:
            raw_bytes = path.read_bytes()
            old = raw_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            return ToolResult(
                f"文件为非 UTF-8 文本（不是有效的 UTF-8），已拒绝编辑：{path}（字节位置 {exc.start}）；原文件字节保持不变。",
                is_error=True,
            )
        except OSError as exc:
            return ToolResult(f"无法读取文件：{path}（{exc}）", is_error=True)
        has_edits = "edits" in args
        has_legacy = "old_string" in args or "new_string" in args
        if has_edits and has_legacy:
            return ToolResult(
                "edits 不能与 old_string/new_string 同时提供，文件未修改。",
                is_error=True,
            )
        batch_edits: list[dict[str, Any]] = []
        if has_edits:
            raw_edits = args["edits"]
            if not isinstance(raw_edits, list):
                return ToolResult("edits 必须是数组，文件未修改。", is_error=True)
            if not raw_edits or len(raw_edits) > 50:
                return ToolResult("edits 必须包含 1 到 50 条替换，文件未修改。", is_error=True)
            allowed = {"old_string", "new_string", "replace_all"}
            for position, item in enumerate(raw_edits, 1):
                if not isinstance(item, dict):
                    return ToolResult(
                        f"edits 第 {position} 条必须是对象，文件未修改。",
                        is_error=True,
                    )
                unknown = sorted(set(item) - allowed)
                if unknown:
                    return ToolResult(
                        f"edits 第 {position} 条包含未知字段：{', '.join(unknown)}，文件未修改。",
                        is_error=True,
                    )
                needle = item.get("old_string")
                replacement = item.get("new_string")
                if not isinstance(needle, str) or not isinstance(replacement, str):
                    return ToolResult(
                        f"edits 第 {position} 条必须有字符串 old_string 和 new_string，文件未修改。",
                        is_error=True,
                    )
                if not needle:
                    return ToolResult(
                        f"edits 第 {position} 条 old_string 不能为空，文件未修改。",
                        is_error=True,
                    )
                replace_all = item.get("replace_all", False)
                if not isinstance(replace_all, bool):
                    return ToolResult(
                        f"edits 第 {position} 条 replace_all 必须是布尔值，文件未修改。",
                        is_error=True,
                    )
                batch_edits.append({
                    "old_string": needle,
                    "new_string": replacement,
                    "replace_all": replace_all,
                })
        else:
            if "old_string" not in args or "new_string" not in args:
                return ToolResult("必须提供 old_string 和 new_string。", is_error=True)
            needle = args["old_string"]
            replacement = args["new_string"]
            if not isinstance(needle, str) or not isinstance(replacement, str):
                return ToolResult("old_string 和 new_string 必须是字符串。", is_error=True)
            if not needle:
                return ToolResult("old_string 不能为空，文件未修改。", is_error=True)
            replace_all = args.get("replace_all", False)
            if not isinstance(replace_all, bool):
                return ToolResult("replace_all 必须是布尔值。", is_error=True)
            batch_edits = [{
                "old_string": needle,
                "new_string": replacement,
                "replace_all": replace_all,
            }]
        # Match against logical LF text for LF / CRLF / CR-only / mixed-EOL
        # files, but splice replacements into the evolving raw string so
        # untouched lines keep their exact bytes and line endings.  Every
        # batch replacement happens in memory before the single disk write.
        new_raw = old
        for position, edit in enumerate(batch_edits, 1):
            new_raw, _replaced, error = _replace_text_once_or_all(
                new_raw,
                edit["old_string"],
                edit["new_string"],
                edit["replace_all"],
            )
            if error is not None:
                if has_edits:
                    return ToolResult(
                        f"第 {position} 条编辑失败：{error}；文件未修改。",
                        is_error=True,
                    )
                suffix = "，文件未修改。" if error == "没有找到 old_string" else "。"
                return ToolResult(error + suffix, is_error=True)
        try:
            encoded = new_raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            return ToolResult(
                f"编辑结果无法编码为 UTF-8（字符位置 {exc.start}）；"
                f"文件未修改。",
                is_error=True,
            )
        old_norm, _ = _normalized_newlines_with_index(old)
        new_norm, _ = _normalized_newlines_with_index(new_raw)
        try:
            _write_bytes_atomic(path, encoded)
        except OSError as exc:
            return ToolResult(f"无法写入文件：{path}（{exc}）；原文件未修改。", is_error=True)
        rel = _safe_rel(ctx, path)
        plus, minus, patch = build_diff(old_norm, new_norm, rel)
        change: dict[str, Any] = {
            "path": rel,
            "absolute_path": str(path),
            "operation": "edit",
            "plus": plus,
            "minus": minus,
            "patch": patch,
        }
        if has_edits:
            change["edits"] = len(batch_edits)
        return ToolResult(
            f"已修改 {rel}（{len(batch_edits)} 条编辑，+{plus} −{minus}）"
            if has_edits
            else f"已修改 {rel}（+{plus} −{minus}）",
            data={"file_change": change},
        )


class ListDirTool:
    spec = ToolSpec(
        name="list_dir",
        description="列出目录（默认一层），跳过 .git、node_modules、.venv 等。",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目录，默认工作区"},
                "depth": {"type": "integer", "minimum": 1, "maximum": 3, "description": "递归深度，默认 1"},
            },
        },
        read_only=True,
    )

    _SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist/assets"}
    _MAX_ROWS = 1000

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        root = _resolve(ctx, str(args.get("path", ".")))
        denied = _denied_path(ctx, root, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        if not root.exists() or not root.is_dir():
            return ToolResult(f"目录不存在：{root}", is_error=True)
        depth = min(3, max(1, int(args.get("depth", 1) or 1)))
        rows: list[str] = []
        truncated = False

        def append_row(row: str) -> bool:
            nonlocal truncated
            if len(rows) >= self._MAX_ROWS:
                truncated = True
                return False
            rows.append(row)
            return True

        def walk(path: Path, level: int, prefix: str) -> None:
            if truncated:
                return
            # os.scandir 复用 readdir 的 d_type，避免 pathlib 每个条目多次 stat
            # （本机 50 个文件：pathlib 60ms → scandir 23ms）。
            import os as _os

            try:
                with _os.scandir(path) as iterator:
                    entries = list(iterator)
            except OSError as exc:
                append_row(f"{prefix}[无法读取：{exc}]")
                return
            entries.sort(key=lambda item: (item.is_file(), item.name.lower()))
            for entry in entries:
                if truncated:
                    return
                if entry.name in self._SKIP:
                    continue
                if entry.is_symlink():
                    # Do not follow directory links: a workspace entry can point at
                    # the app data directory or another forbidden tree.
                    if not append_row(f"{prefix}{entry.name} (符号链接)"):
                        return
                    continue
                path = Path(entry.path)
                if _denied_path(ctx, path):
                    # 数据目录可能嵌套在工作区里：逐项拒绝，避免递归列出
                    # 其中的密钥/设置/事件库文件名与大小。
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if not append_row(f"{prefix}{entry.name}/"):
                        return
                    if level < depth:
                        walk(path, level + 1, prefix + "  ")
                        if truncated:
                            return
                else:
                    try:
                        size = entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        size = "?"
                    if not append_row(f"{prefix}{entry.name} ({size} B)"):
                        return

        walk(root, 1, "")
        if not rows:
            return ToolResult(f"{_safe_rel(ctx, root)} 是空目录")
        suffix = (
            f"\n[仅显示前 {self._MAX_ROWS} 项，目录内容未完全列出]"
            if truncated
            else ""
        )
        return ToolResult(
            f"{_safe_rel(ctx, root)}/\n" + "\n".join(rows) + suffix
        )


class GlobTool:
    spec = ToolSpec(
        name="glob",
        description=(
            "按 glob 查找文件/目录（支持 **；无斜杠时匹配任意层文件名，如 *.py）；"
            "跳过 .git、node_modules、.venv 等，不跟随符号链接。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "相对模式，如 **/*.py"},
                "path": {"type": "string", "description": "搜索根，默认工作区"},
                "max_results": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 1000,
                    "description": "最多项数，默认 200",
                },
            },
            "required": ["pattern"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        try:
            pattern_parts = _parse_glob_pattern(args.get("pattern"))
        except ValueError as exc:
            return ToolResult(str(exc), is_error=True)
        root = _resolve(ctx, str(args.get("path", ".")))
        denied = _denied_path(ctx, root, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        if not root.exists() or not root.is_dir():
            return ToolResult(f"搜索根目录不存在或不是目录：{root}", is_error=True)
        max_results = _clamped_int(args, "max_results", 200, 1, 1000)
        basename_anywhere = len(pattern_parts) == 1
        state: dict[str, Any] = {"entries": 0, "truncated": False}
        matches: list[str] = []
        for path, rel, is_dir in _walk_entries(root, ctx, state):
            if not _glob_matches(
                rel, pattern_parts, basename_anywhere=basename_anywhere
            ):
                continue
            display = _safe_rel(ctx, path).replace(os.sep, "/")
            matches.append(display + ("/" if is_dir else ""))
        matches.sort()
        scope = _safe_rel(ctx, root).replace(os.sep, "/") or "."
        pattern = str(args.get("pattern", "")).strip()
        notes: list[str] = []
        if len(matches) > max_results:
            notes.append(f"仅显示前 {max_results} 项（共 {len(matches)} 项）")
        if state["truncated"]:
            notes.append(
                f"已达到扫描上限 {_MAX_SCAN_ENTRIES} 项，结果可能不完整"
            )
        suffix = "".join(f"\n[{note}]" for note in notes)
        if not matches:
            return ToolResult(f"{scope} 未找到匹配 {pattern} 的文件或目录{suffix}")
        shown = matches[:max_results]
        header = f"{scope} 匹配 {pattern}（{len(matches)} 项）"
        return ToolResult(header + "\n" + "\n".join(shown) + suffix)


class GrepTool:
    spec = ToolSpec(
        name="grep",
        description=(
            "Python 正则逐行搜文本，返回 路径:行号:内容；include 按 glob 过滤；跳过二进制、超大文件与符号链接。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "正则"},
                "path": {"type": "string", "description": "文件或目录，默认工作区"},
                "include": {
                    "type": "string",
                    "description": "glob 过滤，如 *.py 或 src/**/*.ts",
                },
                "ignore_case": {"type": "boolean", "description": "忽略大小写，默认 false"},
                "max_results": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "description": "最多匹配行数，默认 100",
                },
                "timeout_ms": {
                    "type": "integer",
                    "minimum": 100,
                    "maximum": _GREP_TIMEOUT_MAX_MS,
                    "description": f"超时毫秒，默认 {_GREP_TIMEOUT_MS}；超时终止并报错。",
                },
            },
            "required": ["pattern"],
        },
        read_only=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        pattern = str(args.get("pattern") or "")
        if not pattern:
            return ToolResult("搜索正则不能为空", is_error=True)
        ignore_case_raw = args.get("ignore_case", False)
        if not isinstance(ignore_case_raw, bool):
            return ToolResult("ignore_case 必须是布尔值。", is_error=True)
        ignore_case = ignore_case_raw
        try:
            re.compile(
                pattern,
                re.IGNORECASE if ignore_case else 0,
            )
        except re.error as exc:
            return ToolResult(f"正则表达式无效：{exc}", is_error=True)
        include_parts: list[str] | None = None
        if args.get("include"):
            try:
                include_parts = _parse_glob_pattern(args.get("include"))
            except ValueError as exc:
                return ToolResult(f"include 无效：{exc}", is_error=True)
        root = _resolve(ctx, str(args.get("path", ".")))
        denied = _denied_path(ctx, root, resolved=True)
        if denied:
            return ToolResult(denied, is_error=True)
        root_raw = str(args.get("path", "."))
        denied = _read_target_denied(
            ctx, raw=root_raw, opened=root, tool="grep"
        )
        if denied:
            return ToolResult(denied, is_error=True)
        if not root.exists():
            return ToolResult(f"路径不存在：{root}", is_error=True)
        if not root.is_dir():
            try:
                if not stat.S_ISREG(root.stat().st_mode):
                    return ToolResult(f"grep 只能搜索普通文件或目录：{root}", is_error=True)
            except OSError as exc:
                return ToolResult(f"无法读取文件：{root}（{exc}）", is_error=True)
        max_results = _clamped_int(args, "max_results", 100, 1, 500)
        timeout_ms = _clamped_int(
            args, "timeout_ms", _GREP_TIMEOUT_MS, 100, _GREP_TIMEOUT_MAX_MS
        )
        state: dict[str, Any] = {"entries": 0, "truncated": False}
        paths: list[str] = []
        displays: list[str] = []
        skipped_sensitive = 0
        workspace = _workspace_resolved(ctx)
        # A sensitive root explicitly targeted by the caller (already approved)
        # covers its own subtree; otherwise each candidate file is policy-checked
        # so a recursive scan of a normal workspace never reads credentials.
        root_is_sensitive = read_access_reason_resolved(
            root, workspace=workspace
        ) is not None
        filter_candidates = (
            getattr(ctx, "mode", "") != "full" and not root_is_sensitive
        )

        def selected(rel_parts: tuple[str, ...]) -> bool:
            if include_parts is None:
                return True
            return _glob_matches(
                rel_parts,
                include_parts,
                basename_anywhere=len(include_parts) == 1,
            )

        if root.is_dir():
            for path, rel, is_dir in _walk_entries(root, ctx, state):
                if is_dir or not selected(rel):
                    continue
                if filter_candidates and read_access_reason_resolved(
                    path, workspace=workspace
                ) is not None:
                    skipped_sensitive += 1
                    continue
                paths.append(str(path))
                displays.append(_safe_rel(ctx, path).replace(os.sep, "/"))
        elif selected((root.name,)):
            paths.append(str(root))
            displays.append(_safe_rel(ctx, root).replace(os.sep, "/"))

        matches: list[tuple[str, int, str]] = []
        skipped = 0
        has_more = False
        if paths:
            try:
                result_data = await _run_grep_worker(
                    {
                        "pattern": pattern,
                        "ignore_case": ignore_case,
                        "files": paths,
                        "max_results": max_results,
                        "max_file_bytes": _GREP_MAX_FILE_BYTES,
                        "max_line_chars": _GREP_MAX_LINE_CHARS,
                    },
                    timeout_ms,
                )
            except asyncio.TimeoutError:
                return ToolResult(
                    f"grep 超时（{timeout_ms} ms），已终止搜索进程；"
                    "复杂正则可能产生严重回溯，请简化模式或缩小搜索范围。",
                    is_error=True,
                )
            except (OSError, RuntimeError) as exc:
                return ToolResult(f"grep 执行失败：{exc}", is_error=True)
            found = result_data.get("matches")
            if isinstance(found, list):
                for item in found:
                    if (
                        not isinstance(item, list)
                        or len(item) != 3
                        or isinstance(item[0], bool)
                        or not isinstance(item[0], int)
                        or isinstance(item[1], bool)
                        or not isinstance(item[1], int)
                        or not isinstance(item[2], str)
                        or not (0 <= item[0] < len(displays))
                    ):
                        continue
                    matches.append((displays[item[0]], item[1], item[2]))
            raw_skipped = result_data.get("skipped", 0)
            if isinstance(raw_skipped, int) and not isinstance(raw_skipped, bool):
                skipped = max(0, raw_skipped)
            has_more = bool(result_data.get("has_more"))
        scope = _safe_rel(ctx, root).replace(os.sep, "/") or "."
        notes: list[str] = []
        if has_more:
            notes.append(f"仅显示前 {max_results} 处匹配")
        if skipped:
            notes.append(f"已跳过 {skipped} 个二进制、超大或不可读文件")
        if skipped_sensitive:
            notes.append(f"已跳过 {skipped_sensitive} 个敏感凭据文件（需显式指定并审批）")
        if state["truncated"]:
            notes.append(
                f"已达到扫描上限 {_MAX_SCAN_ENTRIES} 项，结果可能不完整"
            )
        suffix = "".join(f"\n[{note}]" for note in notes)
        if not matches:
            return ToolResult(f"{scope} 中未找到匹配 {pattern}{suffix}")
        shown = matches[:max_results]
        header = f"{scope} 中搜索 {pattern}：{len(shown)} 处匹配"
        body = "\n".join(
            f"{display}:{line_number}: {snippet}"
            for display, line_number, snippet in shown
        )
        return ToolResult(header + "\n" + body + suffix)
