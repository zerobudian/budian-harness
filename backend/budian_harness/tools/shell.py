from __future__ import annotations

import asyncio
import fnmatch
import math
import os
import posixpath
import re
import shlex
import signal
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..path_policy import is_credential_path
from .base import ToolContext, ToolResult, ToolSpec


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _clip(text: str, limit: int = 2_000_000) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + f"\n\n[truncated: {len(text) - limit} chars omitted]", True


def _arg_preview(value: Any, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _clamped_int_arg(
    args: dict[str, Any],
    name: str,
    default: int,
    low: int,
    high: int | None = None,
) -> tuple[int | None, str | None]:
    """Parse an optional integer argument without crashing on model noise.

    Missing/empty values use ``default``; numeric out-of-range values clamp to
    the schema bounds. Non-numeric values return a deterministic
    ``(None, error)`` so callers can refuse the call before any side effect.
    """
    raw = args.get(name, default)
    if raw is None or raw == "":
        return default, None
    expected = f"{low} 以上的整数" if high is None else f"{low}–{high} 的整数"
    if isinstance(raw, bool):
        return None, (
            f"参数 {name} 必须是 {expected}，收到布尔值 {_arg_preview(raw)}；"
            "未执行任何操作，请修正后重试。"
        )
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None, (
            f"参数 {name} 必须是 {expected}，收到 {_arg_preview(raw)}；"
            "未执行任何操作，请修正后重试。"
        )
    value = max(value, low)
    if high is not None and value > high:
        value = high
    return value, None


def _clamped_number_arg(
    args: dict[str, Any],
    name: str,
    default: float,
    low: float,
    high: float,
) -> tuple[float | None, str | None]:
    raw = args.get(name, default)
    if raw is None or raw == "":
        return default, None
    expected = f"{low:g}–{high:g} 的数字"
    error = (
        f"参数 {name} 必须是 {expected}，收到 {_arg_preview(raw)}；"
        "未执行任何操作，请修正后重试。"
    )
    if isinstance(raw, bool):
        return None, error
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None, error
    if not math.isfinite(value):
        return None, error
    return max(low, min(high, value)), None


def _required_command(args: dict[str, Any]) -> tuple[str | None, str | None]:
    raw = args.get("command")
    if not isinstance(raw, str) or not raw.strip():
        return None, (
            "参数 command 必须是非空字符串；未执行任何命令。"
            "请检查 command 后重试。"
        )
    return raw, None


def _required_shell_id(args: dict[str, Any]) -> tuple[str | None, str | None]:
    raw = args.get("shell_id")
    if not isinstance(raw, str) or not raw.strip():
        return None, (
            "参数 shell_id 必须是非空字符串（shell_start 返回的任务 ID）；"
            "未执行任何操作。"
        )
    return raw.strip(), None


def _trim_tail_buffer(buffer: bytearray, cap: int) -> int:
    """Keep at most the last ``cap`` bytes of ``buffer``, on a UTF-8 boundary.

    Returns the number of bytes removed. A buffer already within the cap is
    left byte-for-byte untouched so ordinary output (including intentionally
    non-UTF-8 bytes) is unchanged. When trimming splits a multi-byte UTF-8
    character, the orphaned leading continuation bytes are dropped too so
    decoding does not prepend a spurious U+FFFD to the retained tail.
    """
    cap = max(0, cap)
    if len(buffer) <= cap:
        return 0
    dropped = len(buffer) - cap
    del buffer[:dropped]
    while buffer and (buffer[0] & 0xC0) == 0x80:
        del buffer[:1]
        dropped += 1
    return dropped


@dataclass
class ForegroundCall:
    """A running foreground command that can be addressed by its tool call."""

    session_id: str
    run_id: str
    tool_call_id: str
    command: str
    process: asyncio.subprocess.Process
    started_at: str


@dataclass
class BackgroundJob:
    id: str
    command: str
    cwd: str
    process: asyncio.subprocess.Process
    label: str = ""
    session_id: str = ""
    output: bytearray = field(default_factory=bytearray)
    status: str = "running"
    exit_code: int | None = None
    started_at: str = field(default_factory=_now)
    ended_at: str | None = None
    dropped_bytes: int = 0
    task: asyncio.Task[None] | None = None
    # leader 退出后 os.getpgid(pid) 会失败；停止时要靠开跑时记下的进程组。
    pgid: int | None = None
    # 后台任务 leader 退出后 reader 超时取消：输出尾部可能缺失，必须如实标注（M28）。
    incomplete: bool = False
    reader_timed_out: bool = False


async def _drain_capped(
    stream: asyncio.StreamReader | None,
    cap: int,
    sink: bytearray,
    *,
    stats: dict[str, int] | None = None,
) -> int:
    """边读边截断，只保留最后 cap 字节；返回丢弃的字节数。

    `process.communicate()` 会先把整段输出缓冲在内存里（审计实测 120MB 输出 → +225MB RSS），
    一条 `yes` / `cat 大文件` 就能把引擎 OOM 掉。这里流式读取，内存恒定在 cap + 一个 chunk。
    """
    dropped = 0
    if stream is None:
        return 0
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            return dropped
        sink.extend(chunk)
        removed = _trim_tail_buffer(sink, cap)
        if removed:
            dropped += removed
            if stats is not None:
                stats["dropped"] = dropped


async def _wait_process_exit(process: asyncio.subprocess.Process, *, poll: float = 0.02) -> int | None:
    """Wait for the OS process itself to exit, without requiring stdout EOF.

    ``asyncio.Process.wait()`` only resolves after every inherited pipe is closed:
    a background descendant that escaped the process group keeps stdout open, so
    the old code blocked for the whole descendant lifetime and the reader timeout
    never represented "output may be missing". Polling ``returncode`` (which the
    transport sets on process exit) decouples process lifetime from pipe lifetime.
    """
    while process.returncode is None:
        await asyncio.sleep(poll)
    return process.returncode


class ShellManager:
    MAX_BUFFER = 2_000_000  # 最后防线：命中外置阈值的结果已落盘为回执，这里只防单任务内存/事件失控

    def __init__(self, emit: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None):
        self.emit = emit
        self.jobs: dict[str, BackgroundJob] = {}
        # Foreground processes run in their own session (start_new_session=True).
        # Cancelling the awaiting task cancels communicate() but does NOT signal
        # that session, so the OS process (and its children) would leak forever.
        # Track them here so cancellation and shutdown can kill the process group.
        self._foreground: dict[int, asyncio.subprocess.Process] = {}
        # leader 可能先退出（`sleep 30 &`），之后 getpgid 会失败；保存开跑时的 pgid。
        self._foreground_pgids: dict[int, int] = {}
        # create_subprocess_shell() 返回前，子进程可能已经跑起来了（测试里
        # `echo $$ > pid` 甚至早于父任务恢复执行）。shutdown() 若在这个窗口里
        # 发生，就会看不到任何待杀进程而漏杀。计数器让 shutdown 先等登记完成。
        self._spawning = 0
        # Frontend can ask to move one running foreground command into the
        # background. Calls are keyed by tool_call_id (globally unique); the
        # recorded session/run ids let the API reject another run's call.
        self._foreground_calls: dict[str, ForegroundCall] = {}
        self._detach_requests: set[str] = set()
        self._detached_shells: dict[str, str] = {}
        # 会话归属解析：Runtime 会注入「同一代理树」的会话集合（自己 + 祖先 +
        # 后代）。默认只认调用者自己，避免空集合时把隔离关掉。
        self.session_family: Callable[[str], set[str]] | None = None
        self._counter = 0

    def _new_id(self) -> str:
        self._counter += 1
        return f"sh_{int(time.time() * 1000):x}{self._counter:03d}"

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self.emit is not None:
            try:
                self.emit(event_type, data)
            except Exception:
                pass

    def has_foreground(self, run_id: str, tool_call_id: str) -> bool:
        """Whether this exact run still owns a live foreground command."""
        call = self._foreground_calls.get(tool_call_id)
        if call is None or call.process.returncode is not None:
            return False
        return not run_id or call.run_id == run_id

    def request_detach(self, session_id: str, tool_call_id: str) -> bool:
        """Ask ``run_foreground`` to hand one live command over to the background.

        ``session_id`` may be either the owning session id or run id (the HTTP
        API passes the run id). Returns ``False`` for an unknown tool call, a
        command that has already exited, or a call owned by another session/run.
        ``run_foreground`` polls this request every 0.2s; when it observes it,
        the running process and its reader are promoted to a ``BackgroundJob``
        without being killed.
        """
        if not tool_call_id:
            return False
        call = self._foreground_calls.get(tool_call_id)
        if call is None or call.process.returncode is not None:
            return False
        if session_id and session_id not in {call.session_id, call.run_id}:
            return False
        self._detach_requests.add(tool_call_id)
        return True

    async def wait_for_detached(
        self, run_id: str, tool_call_id: str, *, timeout: float = 3.0,
    ) -> str | None:
        """Wait until the requested foreground call has a background shell id."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            shell_id = self._detached_shells.get(tool_call_id)
            if shell_id is not None:
                return shell_id
            call = self._foreground_calls.get(tool_call_id)
            if call is None or call.process.returncode is not None:
                return None
            if run_id and call.run_id != run_id:
                return None
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(0.05)

    async def _wait_exit_or_detach(
        self, tool_call_id: str, exit_waiter: asyncio.Task[int | None],
    ) -> str:
        """Wait for process exit, checking for a detach request every 0.2s."""
        while True:
            if exit_waiter.done():
                return "exited"
            if tool_call_id in self._detach_requests:
                return "detach"
            await asyncio.wait({exit_waiter}, timeout=0.2)

    def _detach_to_background(
        self,
        *,
        process: asyncio.subprocess.Process,
        buffer: bytearray,
        reader_task: asyncio.Task[int],
        reader_stats: dict[str, int],
        reader_timeout: float,
        command: str,
        cwd: Path,
        session_id: str,
        tool_call_id: str,
        started_at: str,
        started_monotonic: float,
        max_output: int,
    ) -> dict[str, Any]:
        """Promote a live foreground process and its shared output buffer to a job."""
        snapshot = bytes(buffer)
        output = snapshot.decode("utf-8", errors="replace")
        output, truncated = _clip(output, max_output)
        truncated = truncated or int(reader_stats.get("dropped", 0) or 0) > 0
        ended_at = _now()
        duration_ms = int((time.monotonic() - started_monotonic) * 1000)

        try:
            pgid = os.getpgid(process.pid)
        except OSError:
            pgid = process.pid
        job = BackgroundJob(
            id=self._new_id(),
            command=command,
            cwd=str(cwd),
            process=process,
            session_id=session_id,
            # Same bytearray as the still-running foreground reader: no chunk
            # is lost or read twice while ownership moves to the job.
            output=buffer,
            started_at=started_at,
            pgid=pgid,
        )
        job.dropped_bytes = int(reader_stats.get("dropped", 0) or 0)
        self.jobs[job.id] = job
        self._foreground_calls.pop(tool_call_id, None)
        self._detach_requests.discard(tool_call_id)
        self._foreground.pop(process.pid, None)
        self._foreground_pgids.pop(process.pid, None)
        self._detached_shells[tool_call_id] = job.id
        while len(self._detached_shells) > 50:
            self._detached_shells.pop(next(iter(self._detached_shells)))
        job.task = asyncio.create_task(
            self._finish_detached(job, reader_task, reader_stats, reader_timeout),
            name=f"shell:{job.id}",
        )
        self._prune()
        self._emit("shell.background.started", {
            "shell_id": job.id,
            "session_id": session_id,
            "command": command,
            "label": job.label,
            "cwd": str(cwd),
            "started_at": job.started_at,
            "detached_from_foreground": True,
        })
        return {
            "command": command,
            "status": "backgrounded",
            "exit_code": None,
            "output": output,
            "truncated": truncated,
            "dropped_bytes": job.dropped_bytes,
            "incomplete": False,
            "reader_timed_out": False,
            "duration_ms": duration_ms,
            "started_at": started_at,
            "ended_at": ended_at,
            "shell_id": job.id,
        }

    async def _finish_detached(
        self,
        job: BackgroundJob,
        reader_task: asyncio.Task[int],
        reader_stats: dict[str, int],
        reader_timeout: float,
    ) -> None:
        """Reap a detached job and publish its completion exactly once."""
        exit_code: int | None = job.process.returncode
        try:
            exit_code = await _wait_process_exit(job.process)
            try:
                dropped = await asyncio.wait_for(asyncio.shield(reader_task), timeout=reader_timeout)
            except asyncio.TimeoutError:
                # leader 已退出但后代仍占着 stdout：2s 后尾部可能缺失，不能
                # 伪装成完整输出（审计 M28）。
                job.reader_timed_out = True
                job.incomplete = True
                reader_task.cancel()
                await asyncio.gather(reader_task, return_exceptions=True)
                dropped = int(reader_stats.get("dropped", 0) or 0)
            except asyncio.CancelledError:
                raise
            except Exception:
                dropped = int(reader_stats.get("dropped", 0) or 0)
            job.dropped_bytes = int(dropped or 0)
            job.dropped_bytes += _trim_tail_buffer(job.output, self.MAX_BUFFER)
            if job.status == "running":
                job.status = "completed" if exit_code == 0 else "failed"
            job.exit_code = exit_code
        finally:
            if not reader_task.done():
                reader_task.cancel()
                await asyncio.gather(reader_task, return_exceptions=True)
            if job.exit_code is None:
                job.exit_code = job.process.returncode
            if job.ended_at is None:
                job.ended_at = _now()
            self._emit("shell.background.completed", {
                "shell_id": job.id,
                "session_id": job.session_id,
                "command": job.command,
                "label": job.label,
                "status": job.status,
                "exit_code": job.exit_code,
                "started_at": job.started_at,
                "ended_at": job.ended_at,
                "incomplete": job.incomplete,
                "reader_timed_out": job.reader_timed_out,
                "truncated": bool(job.incomplete or job.dropped_bytes > 0),
                "dropped_bytes": job.dropped_bytes,
            })

    async def run_foreground(
        self,
        command: str,
        *,
        cwd: Path,
        timeout: float = 120,
        max_output: int = 2_000_000,
        reader_timeout: float = 5.0,
        session_id: str = "",
        run_id: str = "",
        tool_call_id: str = "",
    ) -> dict[str, Any]:
        started = time.monotonic()
        started_at = _now()
        pgid = 0
        self._spawning += 1
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                cwd=str(cwd),
                env=_shell_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            # 先登记再让出：shutdown() 依赖 _foreground 才能杀掉进程组。
            try:
                pgid = os.getpgid(process.pid)
            except OSError:
                pgid = process.pid
            self._foreground[process.pid] = process
            self._foreground_pgids[process.pid] = pgid
        except OSError as exc:
            return {
                "command": command,
                "status": "failed",
                "exit_code": None,
                "output": (
                    f"无法启动 Shell：{exc}\n"
                    "请检查工作目录是否存在以及命令写法；命令未执行。"
                ),
                "truncated": False,
                "dropped_bytes": 0,
                "incomplete": False,
                "reader_timed_out": False,
                "duration_ms": 0,
                "started_at": started_at,
                "ended_at": _now(),
            }
        finally:
            self._spawning -= 1

        timed_out = False
        reader_timed_out = False
        detached = False
        detached_result: dict[str, Any] | None = None
        buffer = bytearray()
        dropped_bytes = 0
        reader_stats = {"dropped": 0}
        reader_task: asyncio.Task[int] | None = None
        detach_key = tool_call_id or ""
        call: ForegroundCall | None = None
        if detach_key:
            call = ForegroundCall(
                session_id=session_id,
                run_id=run_id,
                tool_call_id=detach_key,
                command=command,
                process=process,
                started_at=started_at,
            )
            self._foreground_calls[detach_key] = call
            self._detached_shells.pop(detach_key, None)
        try:
            reader_task = asyncio.create_task(
                _drain_capped(process.stdout, max_output, buffer, stats=reader_stats)
            )
            if call is None:
                # No addressable tool call: keep the historical wait exactly.
                try:
                    await asyncio.wait_for(_wait_process_exit(process, poll=0.002), timeout=timeout)
                except asyncio.TimeoutError:
                    timed_out = True
                    await self._kill(process, pgid)
                    try:
                        await asyncio.wait_for(_wait_process_exit(process), timeout=2)
                    except (asyncio.TimeoutError, ProcessLookupError):
                        pass
            else:
                # Same wait, but check every 0.2s whether the user asked to
                # move this command to the background (the process is not
                # killed on detach; it keeps running as a BackgroundJob).
                outcome: str | None = None
                exit_waiter = asyncio.create_task(_wait_process_exit(process, poll=0.002))
                try:
                    try:
                        outcome = await asyncio.wait_for(
                            self._wait_exit_or_detach(detach_key, exit_waiter),
                            timeout=timeout,
                        )
                    except asyncio.TimeoutError:
                        timed_out = True
                        await self._kill(process, pgid)
                        try:
                            await asyncio.wait_for(_wait_process_exit(process), timeout=2)
                        except (asyncio.TimeoutError, ProcessLookupError):
                            pass
                finally:
                    if not exit_waiter.done():
                        exit_waiter.cancel()
                    if outcome == "detach" and reader_task is not None:
                        detached_result = self._detach_to_background(
                            process=process,
                            buffer=buffer,
                            reader_task=reader_task,
                            reader_stats=reader_stats,
                            reader_timeout=reader_timeout,
                            command=command,
                            cwd=cwd,
                            session_id=session_id,
                            tool_call_id=detach_key,
                            started_at=started_at,
                            started_monotonic=started,
                            max_output=max_output,
                        )
                        detached = True
                    await asyncio.gather(exit_waiter, return_exceptions=True)
                if detached_result is not None:
                    return detached_result
            # 进程结束后把剩余输出读完（有上限，不会撑爆内存）。
            # 若有后代进程逃出进程组继续持有 stdout，reader 可能永远等不到 EOF；
            # 超时后必须如实标注 incomplete，不能把缺尾的输出伪装成完整结果（F-03）。
            try:
                dropped_bytes = await asyncio.wait_for(reader_task, timeout=reader_timeout)
            except asyncio.TimeoutError:
                reader_timed_out = True
                reader_task.cancel()
                await asyncio.gather(reader_task, return_exceptions=True)
            except asyncio.CancelledError:
                reader_task.cancel()
                await asyncio.gather(reader_task, return_exceptions=True)
                raise
            # reader 超时/取消时 wait_for 不会返回 dropped 数；流式阶段已经
            # 丢弃的字节数仍要如实报告，不能因为超时就归零。
            dropped_bytes = max(
                dropped_bytes, int(reader_stats.get("dropped", 0) or 0)
            )
            raw = bytes(buffer)
            output = raw.decode("utf-8", errors="replace")
            output, truncated = _clip(output, max_output)
            if reader_timed_out:
                output += (
                    f"\n\n[output incomplete: reader timed out after {reader_timeout:g}s "
                    "while stdout remained open; trailing output may be missing]"
                )
            # 流式阶段丢弃过字节也算截断（否则 dropped_bytes>0 但 truncated=False，自相矛盾）；
            # reader 超时属于“内容可能缺失”，同样必须 truncated=True。
            truncated = truncated or dropped_bytes > 0 or reader_timed_out
            duration_ms = int((time.monotonic() - started) * 1000)
            status = "timeout" if timed_out else ("completed" if process.returncode == 0 else "failed")
            return {
                "command": command,
                "status": status,
                "exit_code": process.returncode,
                "output": output,
                "truncated": truncated,
                "dropped_bytes": dropped_bytes,
                "incomplete": reader_timed_out,
                "reader_timed_out": reader_timed_out,
                "duration_ms": duration_ms,
                "started_at": started_at,
                "ended_at": _now(),
            }
        except asyncio.CancelledError:
            # Stop button / kill_agent / runtime.shutdown(): the caller is gone but
            # the process group still owns real OS processes. Reap before re-raising.
            # A detached job is now owned by its supervisor; do not kill it.
            if not detached:
                if reader_task is not None and not reader_task.done():
                    reader_task.cancel()
                    await asyncio.gather(reader_task, return_exceptions=True)
                await self._terminate_foreground(process, pgid)
            raise
        except BaseException:
            # Any other escape (including KeyboardInterrupt) must not leak the child.
            if not detached:
                if reader_task is not None and not reader_task.done():
                    reader_task.cancel()
                    await asyncio.gather(reader_task, return_exceptions=True)
                await self._terminate_foreground(process, pgid)
            raise
        finally:
            self._foreground.pop(process.pid, None)
            self._foreground_pgids.pop(process.pid, None)
            if detach_key:
                if self._foreground_calls.get(detach_key) is call:
                    self._foreground_calls.pop(detach_key, None)
                self._detach_requests.discard(detach_key)

    def _kill_group(
        self, process: asyncio.subprocess.Process, pgid: int | None = None,
    ) -> None:
        """SIGKILL the whole process group, falling back to the direct child.

        The leader may already be reaped while descendants still live in the
        group (`sleep 30 &` then cancel): use the saved pgid instead of
        returning early on ``process.returncode is not None`` (audit M26).
        """
        target = int(pgid or process.pid or 0)
        if target > 1 and target != os.getpgrp():
            try:
                os.killpg(target, signal.SIGKILL)
                return
            except ProcessLookupError:
                pass
            except (PermissionError, OSError):
                pass
        try:
            process.kill()
        except (ProcessLookupError, OSError):
            pass

    @staticmethod
    def _group_alive(pgid: int) -> bool:
        """Whether any process (including an unreaped zombie) is in ``pgid``."""
        if pgid <= 1:
            return False
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return False
        except (PermissionError, OSError):
            return True
        return True

    @staticmethod
    def _signal_group_id(
        pgid: int, process: asyncio.subprocess.Process, sig: int,
    ) -> bool:
        """Signal a shell's own process group; never signal our own group.

        Returns ``True`` when a signal was delivered. Background and foreground
        shells are started with ``start_new_session=True``, so their saved pgid
        must differ from the backend's own process group. If it does not (for
        example a corrupt/legacy job record), fall back to the direct child
        instead of killing the server or other shells.
        """
        if pgid > 1 and pgid != os.getpgrp():
            try:
                os.killpg(pgid, sig)
                return True
            except ProcessLookupError:
                return False
            except (PermissionError, OSError):
                pass
        try:
            if process.returncode is None:
                process.send_signal(sig)
                return True
        except (ProcessLookupError, OSError):
            pass
        return False

    async def _terminate_group_id(
        self,
        pgid: int,
        process: asyncio.subprocess.Process,
        *,
        grace: float = 1.0,
    ) -> bool:
        """SIGTERM the shell's process group, escalate to SIGKILL, await the reap.

        ``pgid`` is the group captured when the shell started: the leader may
        already have been reaped (``os.getpgid`` would then fail) while
        descendants keep running. Returns ``True`` only when the leader has
        exited *and* the group no longer contains a live process.
        """
        if pgid <= 1 or pgid == os.getpgrp():
            # Never signal the backend's own group; target only the direct child.
            pgid = 0

        if (pgid and self._group_alive(pgid)) or (
            not pgid and process.returncode is None
        ):
            self._signal_group_id(pgid, process, signal.SIGTERM)

        deadline = time.monotonic() + max(0.0, grace)
        while time.monotonic() < deadline:
            if process.returncode is not None and (
                not pgid or not self._group_alive(pgid)
            ):
                return True
            await asyncio.sleep(0.02)

        if process.returncode is None or (
            pgid and self._group_alive(pgid)
        ):
            self._signal_group_id(pgid, process, signal.SIGKILL)

        # SIGKILL cannot be trapped; give the OS a bounded window to release
        # the group and for the asyncio transport to report the return code.
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            if process.returncode is not None and (
                not pgid or not self._group_alive(pgid)
            ):
                return True
            await asyncio.sleep(0.02)
        if process.returncode is None:
            try:
                await asyncio.wait_for(
                    asyncio.shield(_wait_process_exit(process)), timeout=1.0,
                )
            except asyncio.TimeoutError:
                pass
        return process.returncode is not None and (
            not pgid or not self._group_alive(pgid)
        )

    async def _wait_job_task(self, job: BackgroundJob, timeout: float = 2.0) -> None:
        """Give the drain task a bounded chance to publish its final state."""
        task = job.task
        if task is None or task.done():
            return
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        except Exception:
            pass

    async def _terminate_foreground(
        self, process: asyncio.subprocess.Process, pgid: int | None = None,
    ) -> None:
        """Kill a foreground process group and await the reap (bounded)."""
        target = int(pgid or process.pid or 0)
        self._kill_group(process, target)
        try:
            await asyncio.wait_for(asyncio.shield(process.wait()), timeout=2)
        except (asyncio.TimeoutError, ProcessLookupError, asyncio.CancelledError):
            pass
        # leader 退出后同组后代仍可能活着：SIGKILL 后短暂确认整个组消失。
        deadline = time.monotonic() + 0.5
        while (
            target > 1
            and target != os.getpgrp()
            and self._group_alive(target)
            and time.monotonic() < deadline
        ):
            self._kill_group(process, target)
            await asyncio.sleep(0.01)


    async def _kill(
        self, process: asyncio.subprocess.Process, pgid: int | None = None,
    ) -> None:
        """Kill a shell's process group; works even after the leader exited."""
        await self._terminate_group_id(
            int(pgid or process.pid or 0), process, grace=2.0,
        )

    async def start_background(
        self,
        command: str,
        *,
        cwd: Path,
        label: str = "",
        session_id: str = "",
    ) -> BackgroundJob:
        # 与前台一样计入 spawn 窗口，shutdown 等登记完成后再清理（审计 M27）。
        self._spawning += 1
        try:
            process = await asyncio.create_subprocess_shell(
                command,
                cwd=str(cwd),
                env=_shell_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                pgid = os.getpgid(process.pid)
            except OSError:
                pgid = process.pid
            job = BackgroundJob(
                id=self._new_id(),
                command=command,
                cwd=str(cwd),
                process=process,
                label=label,
                session_id=session_id,
                pgid=pgid,
            )
            self.jobs[job.id] = job
            job.task = asyncio.create_task(self._drain(job), name=f"shell:{job.id}")
            self._prune()
            # 注：不再在这里 emit shell.background.started —— ShellStartTool 会
            # 通过 ToolResult.shell_event 由 runtime 写一次带 run_id/tool_call_id
            # 的事件，避免同一次启动出现两条（审计 L9）。
            return job
        except BaseException:
            # 启动中被取消/失败：如果子进程已经创建，不能把它孤儿化。
            process = locals().get("process")
            if process is not None:
                await self._terminate_foreground(
                    process, locals().get("pgid") or process.pid,
                )
            raise
        finally:
            self._spawning -= 1

    async def _pump_output(self, job: BackgroundJob) -> None:
        assert job.process.stdout is not None
        while True:
            chunk = await job.process.stdout.read(4096)
            if not chunk:
                return
            job.output.extend(chunk)
            removed = _trim_tail_buffer(job.output, self.MAX_BUFFER)
            if removed:
                job.dropped_bytes += removed

    async def _drain(self, job: BackgroundJob) -> None:
        # 审计（2026-12-14）：旧实现先等 stdout EOF 再等进程退出。`npm run dev &`
        # 这类命令里 sh 已经退出，但后代仍占着管道，EOF 永远不来，任务就会一直
        # running（不发完成事件、stop 也杀不到）。现在以进程退出为准，EOF 只负责
        # 收尾输出。
        reader = asyncio.create_task(self._pump_output(job))
        try:
            exit_code = await _wait_process_exit(job.process, poll=0.2)
            if job.status == "running":
                job.status = "completed" if exit_code == 0 else "failed"
            job.exit_code = exit_code
            job.ended_at = _now()
            # leader 已退出：给输出最后 2 秒收尾（后代可能还握着管道）。
            # 2 秒后仍未 EOF 说明尾部可能缺失：取消 reader 并如实标记不完整（M28）。
            try:
                await asyncio.wait_for(asyncio.shield(reader), timeout=2)
            except asyncio.TimeoutError:
                job.reader_timed_out = True
                job.incomplete = True
            except asyncio.CancelledError:
                pass
        finally:
            if not reader.done():
                reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            if job.ended_at is None:
                job.ended_at = _now()
            job.dropped_bytes += _trim_tail_buffer(job.output, self.MAX_BUFFER)
            self._emit("shell.background.completed", {
                "shell_id": job.id,
                "session_id": job.session_id,
                "command": job.command,
                "label": job.label,
                "status": job.status,
                "exit_code": job.exit_code,
                "started_at": job.started_at,
                "ended_at": job.ended_at,
                "incomplete": job.incomplete,
                "reader_timed_out": job.reader_timed_out,
                "truncated": bool(job.incomplete or job.dropped_bytes > 0),
                "dropped_bytes": job.dropped_bytes,
            })

    def _allowed_sessions(self, session_id: str) -> set[str] | None:
        """Return the set of sessions allowed to touch jobs for ``session_id``.

        ``None`` means "no caller identity given" (internal callers such as the
        event pipeline). An empty caller id must NOT mean unrestricted access——
        审计（2026-12-14）实测 `read(shell_id, session_id="")` 能读到任意任务。
        """

        if session_id is None:
            return None
        if not session_id:
            return set()
        allowed = {session_id}
        if self.session_family is not None:
            try:
                allowed.update(self.session_family(session_id))
            except Exception:
                pass
        return allowed

    def _owns(self, job: "BackgroundJob", session_id: str | None) -> bool:
        allowed = self._allowed_sessions(session_id)
        if allowed is None:
            return True
        # 任务没有归属（历史数据 / 未传 session 创建）视为不可读，防止空值即全通。
        return bool(job.session_id) and job.session_id in allowed

    def read(
        self, shell_id: str, *, offset: int = 0, limit: int = 20_000,
        session_id: str | None = None,
    ) -> dict[str, Any] | None:
        job = self.jobs.get(shell_id)
        # 审计（2026-12-14）：read/stop 只按 shell_id 查表，任何会话都能读别人的命令
        # 输出或杀进程（shell_read/shell_stop 不是敏感工具，连审批都不走）。
        if job is None or not self._owns(job, session_id):
            return None
        text = job.output.decode("utf-8", errors="replace")
        offset = min(max(0, offset), len(text))
        limit = min(2_000_000, max(0, limit))
        sliced = text[offset:offset + limit]
        return {
            "shell_id": job.id,
            "command": job.command,
            "label": job.label,
            "status": job.status,
            "exit_code": job.exit_code,
            "started_at": job.started_at,
            "ended_at": job.ended_at,
            "output": sliced,
            "offset": offset,
            "next_offset": offset + len(sliced),
            "total_chars": len(text),
            "dropped_bytes": job.dropped_bytes,
            "incomplete": job.incomplete,
            "reader_timed_out": job.reader_timed_out,
            "truncated": bool(job.incomplete or job.dropped_bytes > 0),
        }

    async def stop(self, shell_id: str, *, session_id: str | None = None) -> dict[str, Any] | None:
        job = self.jobs.get(shell_id)
        if job is None or not self._owns(job, session_id):
            return None
        pgid = int(job.pgid or job.process.pid or 0)
        was_running = job.status == "running"
        leader_already_exited = job.process.returncode is not None
        group_was_alive = self._group_alive(pgid) if pgid != os.getpgrp() else False
        group_cleaned = False
        group_gone = True
        outcome = ""

        if not was_running:
            # 任务此前已完成（或被停过）：不能把它改写成 stopped 并谎称刚停的。
            # 但 leader 退出后同进程组的后代（例如 `npm run dev &`）可能仍在跑，
            # 仍需按保存的 pgid 兜底清理。
            if group_was_alive or job.process.returncode is None:
                group_gone = await self._terminate_group_id(
                    pgid, job.process, grace=1.0,
                )
                group_cleaned = group_was_alive and group_gone
            await self._wait_job_task(job)
            if group_gone:
                outcome = "already_stopped" if job.status == "stopped" else "already_finished"
            else:
                # 任务本体早已结束，但后代仍在进程组里：清理未完成，不能报成功。
                outcome = "stop_failed"
        elif leader_already_exited:
            # 竞态：stop 到达时 leader 恰好已自然退出，drain 还没来得及改状态。
            exit_code = job.process.returncode
            job.exit_code = exit_code
            job.status = "completed" if exit_code == 0 else "failed"
            if job.ended_at is None:
                job.ended_at = _now()
            if group_was_alive:
                group_gone = await self._terminate_group_id(
                    pgid, job.process, grace=1.0,
                )
                group_cleaned = group_gone
            await self._wait_job_task(job)
            outcome = "already_finished" if group_gone else "stop_failed"
        else:
            group_gone = await self._terminate_group_id(pgid, job.process, grace=1.0)
            group_cleaned = group_was_alive and group_gone
            if job.process.returncode is not None:
                job.exit_code = job.process.returncode
                job.status = "stopped"
                job.ended_at = _now()
                await self._wait_job_task(job)
                if group_gone:
                    outcome = "stopped"
                else:
                    # leader 收掉了，但进程组里还有杀不掉的残留：不能只说成功。
                    outcome = "stop_failed"
            else:
                # SIGTERM/SIGKILL 都没能确认退出：保持 running，绝不虚报 stopped。
                outcome = "stop_failed"

        info = self.read(shell_id, limit=0, session_id=session_id)
        if info is not None:
            info.update({
                "stop_outcome": outcome,
                "group_cleaned": group_cleaned,
                "group_gone": group_gone,
            })
        return info

    async def shutdown(self) -> None:
        # Foreground runs are owned by run tasks the caller is cancelling; kill
        # their process groups here so a shutdown never leaves OS processes.
        # 先等正在 spawn 的调用完成登记（最多 2s），否则可能漏杀“刚起还没登记”的进程。
        for _ in range(200):
            if not self._spawning:
                break
            await asyncio.sleep(0.01)
        for pid, process in list(self._foreground.items()):
            await self._terminate_foreground(
                process, self._foreground_pgids.get(pid, pid),
            )
        for job in list(self.jobs.values()):
            pgid = int(job.pgid or job.process.pid or 0)
            if job.status == "running":
                job.status = "stopped"
                await self._kill(job.process, pgid)
            elif job.process.returncode is None or (
                pgid > 1 and pgid != os.getpgrp() and self._group_alive(pgid)
            ):
                # 已完成任务的 leader 虽已退出，后代仍可能占着进程组（审计 M27）。
                await self._terminate_group_id(pgid, job.process, grace=0.3)
            if job.task is not None:
                job.task.cancel()
        tasks = [job.task for job in self.jobs.values() if job.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _prune(self) -> None:
        if len(self.jobs) <= 20:
            return
        finished = [job for job in self.jobs.values() if job.status != "running"]
        for job in sorted(finished, key=lambda item: item.started_at)[:len(self.jobs) - 20]:
            self.jobs.pop(job.id, None)


_SECRET_FILES = ("secrets.json", "settings.json", "harness.sqlite3")

# M2：SQLite 的 WAL/SHM/journal、迁移备份（harness.sqlite3.vN.bak）以及
# settings/secrets 的备份文件都属于同一份机密，按前缀而不是完整文件名拦截。
_SECRET_SIDECAR_SUFFIXES = (
    "", "-wal", "-wal2", "-shm", "-journal", ".bak", ".corrupt", ".tmp", ".old",
)

_DATA_READ_SUBDIRS = ("uploads", "tool-outputs")


def _shell_env() -> dict[str, str]:
    """Subprocess environment without the app's own credentials.

    审计（2026-12-14）：Shell 直接继承后端的 ``os.environ``，``BUDIAN_API_TOKEN`` /
    ``BUDIAN_*_API_KEY`` 等应用凭据因此会出现在命令输出、后台日志与模型上下文里。
    应用自己的变量统一用 ``BUDIAN_`` 前缀；保留其余环境，避免破坏用户已有的 CLI
    登录态（SSH_AUTH_SOCK、云厂商 profile 等）。
    """

    return {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith("BUDIAN_")
    }


def _clip_shell_output(text: str, limit: int = 8000) -> str:
    """事件里的 shell 输出摘要：保留头尾，中间标出省略量。"""

    if len(text) <= limit:
        return text
    head = limit * 3 // 5
    tail = limit - head
    dropped = len(text) - limit
    return f"{text[:head]}\n…[中间 {dropped} 字符见 tool.result / read_history]\n{text[-tail:]}"


_BRACE_PATTERN = re.compile(r"\{([^{}]*)\}")


def _brace_expand(text: str, *, limit: int = 64) -> set[str]:
    """Very small static brace expansion (enough to reveal secret paths)."""

    variants = {text}
    for _ in range(4):
        changed = False
        expanded: list[str] = []
        for variant in variants:
            match = _BRACE_PATTERN.search(variant)
            if match is None:
                expanded.append(variant)
                continue
            changed = True
            body = match.group(1)
            alternatives = body.split(",") if "," in body else [body]
            for alternative in alternatives[:16]:
                expanded.append(
                    variant[:match.start()] + alternative + variant[match.end():]
                )
                if len(expanded) >= limit:
                    break
            if len(expanded) >= limit:
                break
        variants = set(expanded[:limit])
        if not changed or len(expanded) >= limit:
            break
    return variants


def _shell_command_variants(command: str) -> list[str]:
    """Tokenize a command for static, path-aware secret detection."""

    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&")
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        try:
            return shlex.split(command, posix=True)
        except ValueError:
            return command.split()


_ASSIGNMENT_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
_VAR_REF_RE = re.compile(
    r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))"
)
_UNRESOLVED_VAR_RE = re.compile(
    r"\$(?:\{[^}]*\}|[A-Za-z0-9_@*#?$!-]+)?|`"
)


def _resolve_shell_vars(text: str, assignments: dict[str, str]) -> str:
    """Resolve HOME and simple NAME=value bindings visible in this command."""

    resolved = text
    for _ in range(8):
        changed = False

        def replace(match: re.Match[str]) -> str:
            nonlocal changed
            name = match.group(1) or match.group(2)
            if name == "HOME":
                changed = True
                return "~"
            value = assignments.get(name)
            if value is not None:
                changed = True
                return value
            return match.group(0)

        updated = _VAR_REF_RE.sub(replace, resolved)
        if not changed or updated == resolved:
            break
        resolved = updated
    return resolved


def _shell_path_candidates(token: str) -> list[str]:
    candidates = [token]
    if "=" in token:
        suffix = token.split("=", 1)[1]
        if suffix.startswith("~") or suffix.startswith("/"):
            candidates.append(suffix)
    return candidates


def _secret_path_anchors(data_dir: Any) -> list[tuple[str, ...]]:
    # Canonical home data dir (``~/.budian-harness``) plus the real configured
    # directory. Relative ``.budian-harness`` paths in the workspace are not
    # anchored and stay usable.
    anchors: list[tuple[str, ...]] = [("~", ".budian-harness")]
    # 也锚定展开后的家目录绝对路径，避免配置了自定义 data_dir 时
    # `/root/.budian-harness/secrets.json` 这类硬编码绝对路径漏网。
    try:
        home_candidate = str(
            Path(os.path.expanduser("~")).absolute() / ".budian-harness"
        ).lower()
        home_parts = tuple(
            [""] + [part for part in home_candidate.split("/") if part]
        )
        if home_parts not in anchors:
            anchors.append(home_parts)
    except (OSError, RuntimeError, ValueError):
        pass
    if data_dir:
        candidates: list[str] = []
        try:
            candidates.append(str(Path(data_dir).absolute()))
        except OSError:
            pass
        try:
            candidates.append(str(Path(data_dir).resolve()))
        except OSError:
            pass
        if not candidates:
            candidates.append(str(data_dir))
        for candidate in candidates:
            resolved = candidate.lower()
            if not resolved.startswith("/"):
                continue
            parts = tuple([""] + [part for part in resolved.split("/") if part])
            if parts not in anchors:
                anchors.append(parts)
    return anchors


def _shell_pattern_component(component: str) -> str:
    """Turn unresolved shell expansions in one path component into '*'."""

    pattern = _UNRESOLVED_VAR_RE.sub("*", component)
    pattern = pattern.replace("`", "*")
    return pattern


def _has_unresolved_expansion(text: str) -> bool:
    return bool(_UNRESOLVED_VAR_RE.search(text))


def _secret_pattern_matches(rest: str) -> bool:
    """Whether a (possibly globbed) data-dir-relative path could be a secret."""

    if not rest or rest == ".":
        return True
    normalized = posixpath.normpath(rest)
    if normalized in ("", "."):
        return True
    if normalized == ".." or normalized.startswith("../"):
        return False
    parts = [part for part in normalized.split("/") if part and part != "."]
    if not parts:
        return True
    basename = parts[-1].lower()
    for name in _SECRET_FILES:
        if basename.startswith(name):
            return True
    # glob 形式（secrets[.]json、harness.sqlite3*、*/secrets.json 等）按
    # 可能命中的机密文件名/备份名做模式匹配。
    lowered = normalized.lower()
    for name in _SECRET_FILES:
        for suffix in _SECRET_SIDECAR_SUFFIXES:
            candidate = name + suffix
            for depth in range(5):
                target = candidate if depth == 0 else f"{'x/' * depth}{candidate}"
                if fnmatch.fnmatchcase(target, lowered):
                    return True
    return False


def _is_exempt_data_subpath(rest: str) -> bool:
    return (
        rest in ("uploads", "tool-outputs")
        or rest.startswith("uploads/")
        or rest.startswith("tool-outputs/")
    )


def _anchored_data_paths(
    text: str,
    anchors: list[tuple[str, ...]],
    *,
    include_root: bool = True,
) -> list[tuple[str, bool]]:
    """Return (path-inside-data-dir, has-unresolved-expansion) tuples."""

    found: list[tuple[str, bool]] = []
    lowered = text.lower()
    variants = set(_brace_expand(lowered))
    # Brace ranges/nesting are not enumerated by _brace_expand; keep a
    # wildcard view so e.g. ``~/.budian-{h..h}arness`` cannot slip through.
    if (
        re.search(r"\{[^{}]*\.\.[^{}]*\}", lowered)
        or any("{" in variant or "}" in variant for variant in variants)
    ):
        variants.add(re.sub(r"\{[^{}]*\}", "*", lowered))
    for variant in variants:
        home_variant = variant
        if home_variant.startswith("~") and not home_variant.startswith("~/"):
            match = re.match(r"^~[^/]*", home_variant)
            if match is not None:
                home_variant = "~" + home_variant[match.end():]
        anchored_abs = (
            home_variant == "~"
            or home_variant.startswith("~/")
            or home_variant.startswith("/")
        )
        unresolved = _has_unresolved_expansion(variant)
        if anchored_abs:
            normalized = posixpath.normpath(home_variant)
            if normalized == "~" or normalized.startswith("~/"):
                components = ["~"] + [
                    part for part in normalized[2:].split("/") if part
                ]
            elif normalized.startswith("/"):
                components = [""] + [
                    part for part in normalized.split("/") if part
                ]
            else:
                continue
            patterns = [_shell_pattern_component(part) for part in components]
            for anchor in anchors:
                if len(components) < len(anchor):
                    continue
                if len(components) == len(anchor) and not include_root:
                    continue
                if not all(
                    fnmatch.fnmatchcase(anchor[index], patterns[index])
                    for index in range(len(anchor))
                ):
                    continue
                rest = posixpath.normpath("/".join(components[len(anchor):]))
                if rest in ("", "."):
                    if include_root:
                        found.append(("", unresolved))
                    continue
                if rest in ("..",) or rest.startswith("../"):
                    continue
                found.append((rest, unresolved))
            continue
        # Relative paths are not assumed to be the real data dir unless they
        # explicitly contain the canonical ``.budian-harness`` directory.
        relative = posixpath.normpath(variant)
        relative_parts = [
            part for part in relative.split("/") if part and part != "."
        ]
        marker_index = next(
            (
                index
                for index, part in enumerate(relative_parts)
                if re.sub(r"[\[\]]", "", part) == ".budian-harness"
            ),
            None,
        )
        if marker_index is None:
            continue
        rest_parts = relative_parts[marker_index + 1:]
        if not rest_parts:
            if include_root:
                found.append(("", unresolved))
            continue
        rest = posixpath.normpath("/".join(rest_parts))
        if rest in ("", "."):
            if include_root:
                found.append(("", unresolved))
            continue
        if rest in ("..",) or rest.startswith("../"):
            continue
        found.append((rest, unresolved))
    return found


def _secret_rest_matches(rest: str) -> bool:
    if _secret_pattern_matches(rest):
        return True
    if any(char in rest for char in "*?[]{}"):
        return False
    try:
        return is_credential_path(Path("/__budian_data__") / rest)
    except (OSError, RuntimeError, ValueError):
        return False


def _rest_is_blocked(rest: str, unresolved: bool) -> bool:
    if unresolved:
        return True
    if rest in ("", "."):
        # H1：数据目录根本身也不允许作为操作数/递归搜索/解包根（grep -r、
        # tar -C、find 等），不能因为“正好等于根”就跳过。
        return True
    if rest == ".." or rest.startswith("../"):
        return False
    if _is_exempt_data_subpath(rest):
        return False
    return _secret_rest_matches(rest)


def _data_dir_fs_bases(data_dir: Any) -> list[str]:
    bases: list[str] = []
    if not data_dir:
        return bases
    try:
        raw = str(data_dir)
    except (TypeError, ValueError):
        return bases
    for candidate in (os.path.abspath(raw), os.path.realpath(raw)):
        try:
            normalized = posixpath.normpath(candidate)
        except (OSError, RuntimeError, ValueError):
            continue
        if normalized and normalized not in bases:
            bases.append(normalized)
    return bases


def _path_has_symlink(base: str, parts: list[str]) -> bool:
    """Whether any component under ``base`` is a symlink (glob-aware)."""

    def walk(current: str, index: int) -> bool:
        if index >= len(parts):
            return False
        part = parts[index]
        if any(char in part for char in "*?[]{}"):
            try:
                names = os.listdir(current)
            except OSError:
                return False
            for name in sorted(names):
                if not fnmatch.fnmatchcase(name, part):
                    continue
                full = posixpath.join(current, name)
                try:
                    if os.path.islink(full):
                        return True
                    is_dir = os.path.isdir(full)
                except OSError:
                    continue
                if index + 1 < len(parts) and is_dir:
                    if walk(full, index + 1):
                        return True
            return False
        full = posixpath.join(current, part)
        if os.path.islink(full):
            return True
        if not os.path.exists(full):
            return False
        if index + 1 < len(parts):
            if not os.path.isdir(full):
                return False
            return walk(full, index + 1)
        return False

    return walk(base, 0)


def _exempt_raw_unsafe(text: str, data_dir: Any, base: str | None) -> bool:
    """M1: exempt uploads/tool-outputs paths must not traverse symlinks."""

    if not text or not data_dir:
        return False
    expanded = os.path.expanduser(text)
    if not expanded.startswith("/"):
        if base is None:
            return False
        expanded = posixpath.join(base, expanded)
    try:
        normalized = posixpath.normpath(expanded)
    except (OSError, RuntimeError, ValueError):
        return True
    for data_base in _data_dir_fs_bases(data_dir):
        for sub in _DATA_READ_SUBDIRS:
            root = posixpath.join(data_base, sub)
            if normalized == root:
                rel_parts: list[str] = []
            elif normalized.startswith(root + "/"):
                rel_parts = [
                    part for part in normalized[len(root) + 1:].split("/") if part
                ]
            else:
                continue
            if _path_has_symlink(data_base, [sub, *rel_parts]):
                return True
    return False


def _absolute_path(text: str, base: str | None) -> str | None:
    if not text:
        return None
    try:
        expanded = os.path.expanduser(text)
        if not expanded.startswith("/"):
            if base is None:
                return None
            expanded = posixpath.join(base, expanded)
        return posixpath.normpath(expanded)
    except (OSError, RuntimeError, ValueError):
        return None


_EMBEDDED_PATH_RE = re.compile(
    r"(?<![\w./-])(?:~|/(?=[^\s/])|\.{1,2}/|\.budian-harness/)"
    r"[A-Za-z0-9_./*?\[\]{}~+@%=-]*"
)
_QUOTED_STRING_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'')
_GLOB_CHARS = "*?[]{}"


def _embedded_path_fragments(text: str) -> list[str]:
    return [match.group(0) for match in _EMBEDDED_PATH_RE.finditer(text)]


def _quoted_string_candidates(text: str) -> list[str]:
    found: list[str] = []
    for match in _QUOTED_STRING_RE.finditer(text):
        value = match.group(1) if match.group(1) is not None else match.group(2)
        if value:
            found.append(value)
    return found


def _anchored_candidate_blocked(
    text: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any = None,
    base_cwd: str | None = None,
) -> bool:
    if not text:
        return False
    for rest, unresolved in _anchored_data_paths(text, anchors, include_root=True):
        if unresolved:
            return True
        if rest in ("", "."):
            # 数据目录根：任何直接/递归操作都拒绝。
            return True
        if rest == ".." or rest.startswith("../"):
            continue
        if _is_exempt_data_subpath(rest):
            if data_dir is not None and _exempt_raw_unsafe(text, data_dir, base_cwd):
                return True
            continue
        if _rest_is_blocked(rest, unresolved):
            return True
    return False


def _candidate_is_blocked(
    candidate: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any,
    base_cwd: str | None,
) -> bool:
    if not candidate:
        return False
    if _anchored_candidate_blocked(candidate, anchors, data_dir, base_cwd):
        return True
    if _exempt_raw_unsafe(candidate, data_dir, base_cwd):
        return True
    absolute = _absolute_path(candidate, base_cwd)
    if absolute is None:
        return False
    if _anchored_candidate_blocked(absolute, anchors, data_dir, None):
        return True
    try:
        real = os.path.realpath(absolute)
    except (OSError, RuntimeError, ValueError):
        return True
    if real != absolute:
        # 工作区符号链接（cfg -> ~/.budian-harness）解析后落入数据目录。
        if _anchored_candidate_blocked(real, anchors, data_dir, None):
            return True
    return False


def _raw_command_has_blocked_secret(
    command: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any = None,
    base_cwd: str | None = None,
) -> bool:
    """Scan raw command text for data-dir paths embedded in code/quotes."""

    views = [command]
    joined = re.sub(r"""["']\s*\+\s*["']""", "", command)
    joined = re.sub(r"""["']\s*,\s*["']""", "/", joined)
    joined = re.sub(r"""(["'])\s+(?=["'])""", r"\1", joined)
    joined = joined.replace('"', "").replace("'", "")
    if joined != command:
        views.append(joined)
    expanded = _resolve_shell_vars(command, {})
    if expanded != command:
        views.append(expanded)
    for view in views:
        for fragment in _embedded_path_fragments(view):
            if _candidate_is_blocked(fragment, anchors, data_dir, base_cwd):
                return True
    return False


def _apply_cd(cwd: str | None, target: str) -> tuple[str | None, bool]:
    if target == "-":
        return None, True
    if not target or _has_unresolved_expansion(target) or any(
        char in target for char in _GLOB_CHARS
    ):
        return None, True
    expanded = os.path.expanduser(target)
    if expanded.startswith("/"):
        try:
            return posixpath.normpath(expanded), False
        except (OSError, RuntimeError, ValueError):
            return None, True
    if cwd is None:
        return None, True
    try:
        return posixpath.normpath(posixpath.join(cwd, expanded)), False
    except (OSError, RuntimeError, ValueError):
        return None, True


def _command_token_candidates(token: str) -> list[str]:
    candidates: list[str] = []
    for item in _shell_path_candidates(token):
        candidates.append(item)
    if token.startswith("-") and token not in ("-", "--"):
        if token.startswith("--"):
            if "=" in token:
                value = token.split("=", 1)[1]
                if value:
                    candidates.append(value)
        else:
            tail = token[2:] if len(token) > 2 else ""
            if tail:
                candidates.append(tail)
            for offset in range(1, len(token)):
                if token[offset] in "/~":
                    candidates.append(token[offset:])
                    break
    return candidates


def _token_is_blocked(
    resolved: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any,
    cwd: str | None,
    cwd_unknown: bool,
    workspace: str | None,
) -> bool:
    base = cwd if cwd is not None else workspace
    for candidate in _command_token_candidates(resolved):
        if _candidate_is_blocked(candidate, anchors, data_dir, base):
            return True
        for fragment in _embedded_path_fragments(candidate):
            if _candidate_is_blocked(fragment, anchors, data_dir, base):
                return True
        if not candidate.startswith(("~", "/")):
            # 无 workspace/cwd 上下文时，未解析的相对变量不是数据目录证据；
            # 保持旧行为只检查明确的 anchor/fallback。
            if base is None and not cwd_unknown:
                continue
            relative_candidates = [candidate]
            relative_candidates.extend(_quoted_string_candidates(candidate))
            for relative in relative_candidates:
                if not relative or relative.startswith(("~", "/")):
                    continue
                if cwd_unknown:
                    return True
                if _has_unresolved_expansion(relative):
                    return True
                if base is not None:
                    absolute = _absolute_path(relative, base)
                    if absolute is not None and _candidate_is_blocked(
                        absolute, anchors, data_dir, None,
                    ):
                        return True
                elif _anchored_candidate_blocked(
                    relative, anchors, data_dir, None,
                ):
                    return True
    return False


_SHELL_INTERPRETERS = frozenset({"sh", "bash", "dash", "zsh", "ksh", "ash", "fish"})
_WRAPPER_NOOPS = frozenset({
    "command", "builtin", "exec", "nohup", "time", "nice", "ionice",
    "setsid", "stdbuf",
})

# 这些命令会写文件/建链接/改变权限；只要命令里任何路径片段指向数据目录
# （包括允许读取的 uploads/tool-outputs 子目录），就拒绝自动执行：先在里面
# 放一个指向 secrets.json 的符号链接、再用 cat 读取，不能靠两步绕过。
_WRITE_COMMANDS = frozenset({
    "ln", "cp", "mv", "install", "tee", "dd", "truncate", "touch", "rm",
    "unlink", "rmdir", "mkdir", "chmod", "chown", "chgrp", "rsync", "scp",
    "tar", "zip", "unzip", "gzip", "gunzip", "xz", "patch", "curl", "wget",
})


def _text_references_data_dir(
    text: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any,
    workspace: str | None,
) -> bool:
    if not text:
        return False
    resolved = _resolve_shell_vars(text, {})
    candidates = _command_token_candidates(resolved)
    candidates.extend(_embedded_path_fragments(resolved))
    for candidate in candidates:
        if not candidate:
            continue
        if _anchored_data_paths(candidate, anchors, include_root=True):
            return True
        absolute = _absolute_path(candidate, workspace)
        if absolute is not None:
            for data_base in _data_dir_fs_bases(data_dir):
                if absolute == data_base or absolute.startswith(data_base + "/"):
                    return True
    return False


def _write_touches_data_dir(
    command: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any,
    workspace: Any,
) -> bool:
    workspace_text: str | None = None
    if workspace is not None:
        try:
            workspace_text = posixpath.normpath(
                os.path.realpath(str(Path(workspace).expanduser()))
            )
        except (OSError, RuntimeError, ValueError):
            workspace_text = None
    lowered = command.lower()
    code_symlink = "symlink" in lowered or "os.link" in lowered or "shutil.copy" in lowered
    tokens = _shell_command_variants(command)
    references = any(
        _text_references_data_dir(token, anchors, data_dir, workspace_text)
        for token in tokens
    ) or any(
        _text_references_data_dir(fragment, anchors, data_dir, workspace_text)
        for fragment in _embedded_path_fragments(command)
    )
    if not references:
        return False
    if code_symlink:
        return True
    for index, token in enumerate(tokens):
        if not token:
            continue
        base = token.rsplit("/", 1)[-1]
        if base in _WRITE_COMMANDS:
            return True
        if ">" in token:
            # 重定向目标：同一 token 的后半段或下一个 token。
            target = token.split(">")[-1] or (
                tokens[index + 1] if index + 1 < len(tokens) else ""
            )
            if target and _text_references_data_dir(
                target, anchors, data_dir, workspace_text,
            ):
                return True
    return False


def _command_has_blocked_secret(
    command: str,
    anchors: list[tuple[str, ...]],
    data_dir: Any = None,
    workspace: Any = None,
    *,
    depth: int = 0,
) -> bool:
    if depth > 4:
        return True
    workspace_text: str | None = None
    if workspace is not None:
        try:
            workspace_text = posixpath.normpath(
                os.path.realpath(str(Path(workspace).expanduser()))
            )
        except (OSError, RuntimeError, ValueError):
            workspace_text = None
    assignments: dict[str, str] = {}
    expect_assignment = True
    export_mode = False
    env_mode = False
    cwd: str | None = workspace_text
    cwd_unknown = False
    pending_cd: str | None = None
    dir_stack: list[tuple[str | None, bool]] = []
    tokens = _shell_command_variants(command)
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not token:
            continue
        if all(char in "();<>|&\n\r" for char in token):
            if pending_cd is not None:
                if pending_cd == "pushd":
                    if dir_stack:
                        cwd, cwd_unknown = dir_stack.pop()
                    else:
                        cwd_unknown = True
                else:
                    cwd, cwd_unknown = None, False
                pending_cd = None
            expect_assignment = True
            export_mode = False
            env_mode = False
            continue
        if token in ("export", "local", "declare", "readonly", "typeset"):
            expect_assignment = True
            export_mode = True
            continue
        match = _ASSIGNMENT_RE.match(token)
        if match and (expect_assignment or export_mode or env_mode):
            name, raw_value = match.groups()
            if raw_value:
                assignments[name] = _resolve_shell_vars(raw_value, assignments)
            else:
                assignments.pop(name, None)
            continue
        if export_mode and token.startswith("-"):
            continue
        if env_mode:
            if token in ("-C", "--chdir"):
                if index < len(tokens):
                    target = _resolve_shell_vars(tokens[index], assignments)
                    index += 1
                    if _token_is_blocked(
                        target, anchors, data_dir, cwd, cwd_unknown, workspace_text,
                    ):
                        return True
                    cwd, cwd_unknown = _apply_cd(cwd, target)
                continue
            if token in ("-u", "--unset", "-S", "--split-string"):
                if index < len(tokens):
                    index += 1
                continue
            if token.startswith("-"):
                if token == "--":
                    env_mode = False
                continue
            env_mode = False
        if token in _WRAPPER_NOOPS:
            continue
        if token in _SHELL_INTERPRETERS:
            look = index
            while look < len(tokens) and tokens[look].startswith("-") and tokens[look] != "--":
                option = tokens[look]
                if option == "-c" or (
                    not option.startswith("--") and "c" in option[1:]
                ):
                    if look + 1 < len(tokens):
                        script = _resolve_shell_vars(tokens[look + 1], assignments)
                        if _command_has_blocked_secret(
                            script, anchors, data_dir,
                            workspace=cwd if cwd is not None else workspace,
                            depth=depth + 1,
                        ):
                            return True
                        if _raw_command_has_blocked_secret(
                            script, anchors, data_dir, cwd,
                        ):
                            return True
                    break
                look += 1
        if pending_cd is not None:
            if token.startswith("-") and token != "-":
                continue
            target = _resolve_shell_vars(token, assignments)
            if _token_is_blocked(
                target, anchors, data_dir, cwd, cwd_unknown, workspace_text,
            ):
                return True
            if pending_cd == "pushd":
                dir_stack.append((cwd, cwd_unknown))
            cwd, cwd_unknown = _apply_cd(cwd, target)
            pending_cd = None
            continue
        if expect_assignment:
            expect_assignment = False
            if token in ("cd", "pushd", "popd"):
                if token == "popd":
                    if dir_stack:
                        cwd, cwd_unknown = dir_stack.pop()
                    else:
                        cwd_unknown = True
                else:
                    pending_cd = token
                continue
        if token == "env":
            env_mode = True
            continue
        export_mode = False
        resolved = _resolve_shell_vars(token, assignments)
        if _token_is_blocked(
            resolved, anchors, data_dir, cwd, cwd_unknown, workspace_text,
        ):
            return True
    if pending_cd is not None:
        if pending_cd == "pushd":
            if dir_stack:
                cwd, cwd_unknown = dir_stack.pop()
        else:
            cwd, cwd_unknown = None, False
    return False


def _secret_command(
    command: str,
    data_dir: Any,
    workspace: Any = None,
) -> str | None:
    """应用自己的密钥文件永远不交给 shell。

    审计（2026-12-14）：``cat <data_dir>/secrets.json`` 既命中只读白名单，又会把真实
    Key 带进事件库与供应商请求。这里在工具入口硬拦（不是只降级成审批）；工作区里
    同名的普通文件不受影响。
    """

    # 除了原样路径，还要挡住 shell 的 glob / 引号 / 转义 / 花括号 / 变量拼接：
    # `.*/[b]udian-harness/secrets[.]json`、`cat ~/.budian-harness/*`、
    # `x=harness; cat ~/.budian-$x/secrets.json` 等。只检查真正落在数据目录
    # （真实 data_dir 或 ~/.budian-harness）内的路径 token；uploads/tool-outputs
    # 是允许读取的白名单子目录，相对路径也不受影响。
    anchors = _secret_path_anchors(data_dir)
    blocked = (
        _command_has_blocked_secret(
            command, anchors, data_dir, workspace=workspace,
        )
        or _raw_command_has_blocked_secret(
            command,
            anchors,
            data_dir,
            posixpath.normpath(os.path.realpath(str(Path(workspace).expanduser())))
            if workspace is not None else None,
        )
    )
    if not blocked and ("$(" in command or "`" in command):
        # Command substitutions can build the data-dir prefix or filename
        # (``cat $(echo ~/.budian-harness)/secrets.json``). Re-check a flattened
        # view with grouping punctuation/quotes removed and backticks kept as
        # unresolved '$' so the path is still recognisable.
        flattened = re.sub(r"[\"'()]", "", command).replace("`", "$")
        blocked = (
            _command_has_blocked_secret(
                flattened, anchors, data_dir, workspace=workspace,
            )
            or _raw_command_has_blocked_secret(
                flattened,
                anchors,
                data_dir,
                posixpath.normpath(os.path.realpath(str(Path(workspace).expanduser())))
                if workspace is not None else None,
            )
        )
    if not blocked:
        blocked = _write_touches_data_dir(command, anchors, data_dir, workspace)
    if blocked:
        return (
            "拒绝执行：命令指向应用密钥文件（secrets.json），"
            "它不属于工作区内容。"
        )
    return None


class ShellTool:
    spec = ToolSpec(
        name="shell",
        description="执行 Shell 命令并等待完成；继承系统 CLI，最长 15 分钟，通常 1 分钟内完成。",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "要执行的命令"},
                "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 900, "description": "超时秒数，默认 120"},
            },
            "required": ["command"],
        },
        sensitive=True,
    )

    def __init__(self, manager: ShellManager):
        self.manager = manager

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        command, error = _required_command(args)
        if error:
            return ToolResult(error, is_error=True)
        assert command is not None
        blocked = _secret_command(
            command,
            getattr(ctx, "data_dir", None),
            workspace=getattr(ctx, "workspace", None),
        )
        if blocked:
            return ToolResult(blocked, is_error=True)
        timeout_value, error = _clamped_int_arg(
            args, "timeout_seconds", 120, 1, 900,
        )
        if error:
            return ToolResult(error, is_error=True)
        assert timeout_value is not None
        timeout = timeout_value
        result = await self.manager.run_foreground(
            command, cwd=ctx.workspace, timeout=timeout,
            session_id=ctx.session_id, run_id=ctx.run_id, tool_call_id=ctx.tool_call_id,
        )
        result["run_id"] = ctx.run_id
        result["tool_call_id"] = ctx.tool_call_id
        output = result["output"] or "(no output)"
        if result.get("status") == "backgrounded":
            shell_id = str(result.get("shell_id") or "")
            return ToolResult(
                f"$ {result['command']}\n"
                f"用户已将该命令转入后台，任务 ID={shell_id}；可用 shell_read 查询，任务结束会通知。\n"
                f"{output}",
                is_error=False,
                data={"shell": result},
            )
        summary = (
            f"$ {result['command']}\n"
            f"status: {result['status']} · exit {result['exit_code']} · {result['duration_ms']}ms\n"
            f"{output}"
        )
        # 审计（2026-12-14）：`shell.completed` 曾把整段输出（最多 2M）再写一遍事件库，
        # 而 tool.result 已经带同样内容——DB 双份、WS 订阅者还要收 2MB 事件。
        # 事件里只保留有界摘要，全文仍由 tool.result / 外置文件承担。
        shell_event = {
            **result,
            "output": _clip_shell_output(str(result.get("output") or "")),
            "output_chars": len(str(result.get("output") or "")),
        }
        return ToolResult(
            summary,
            is_error=result["status"] not in {"completed"},
            data={"shell": result, "shell_event": {"type": "shell.completed", "data": shell_event}},
        )


class ShellStartTool:
    spec = ToolSpec(
        name="shell_start",
        description="后台启动 Shell 命令（如 dev server、长任务）；用 shell_read 读输出，shell_stop 停止。",
        parameters={
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "要后台执行的命令"},
                "label": {"type": "string", "description": "可选标签"},
            },
            "required": ["command"],
        },
        sensitive=True,
    )

    def __init__(self, manager: ShellManager):
        self.manager = manager

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        command, error = _required_command(args)
        if error:
            return ToolResult(error, is_error=True)
        assert command is not None
        blocked = _secret_command(
            command,
            getattr(ctx, "data_dir", None),
            workspace=getattr(ctx, "workspace", None),
        )
        if blocked:
            return ToolResult(blocked, is_error=True)
        raw_label = args.get("label", "")
        label = "" if raw_label is None else str(raw_label)
        try:
            job = await self.manager.start_background(
                command,
                cwd=ctx.workspace,
                label=label,
                session_id=ctx.session_id,
            )
        except OSError as exc:
            return ToolResult(
                f"无法启动后台 Shell：{exc}\n"
                "请检查工作目录是否存在以及命令写法；任务未启动。",
                is_error=True,
            )
        info = {
            "shell_id": job.id,
            "command": job.command,
            "label": job.label,
            "status": job.status,
            "started_at": job.started_at,
            "cwd": job.cwd,
        }
        return ToolResult(
            f"后台任务已启动：{job.id}\n$ {job.command}",
            data={"shell": info, "shell_event": {"type": "shell.background.started", "data": info}},
        )


class ShellReadTool:
    spec = ToolSpec(
        name="shell_read",
        description="读取后台 Shell 任务当前输出（运行中可读）。",
        parameters={
            "type": "object",
            "properties": {
                "shell_id": {"type": "string", "description": "shell_start 返回的任务 ID"},
                "offset": {"type": "integer", "minimum": 0, "description": "字符偏移，默认 0"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 2000000, "description": "最多字符数，默认 20000"},
            },
            "required": ["shell_id"],
        },
        read_only=True,
    )

    def __init__(self, manager: ShellManager):
        self.manager = manager

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        shell_id, error = _required_shell_id(args)
        if error:
            return ToolResult(error, is_error=True)
        offset, error = _clamped_int_arg(args, "offset", 0, 0)
        if error:
            return ToolResult(error, is_error=True)
        limit, error = _clamped_int_arg(args, "limit", 20_000, 1, 2_000_000)
        if error:
            return ToolResult(error, is_error=True)
        assert shell_id is not None and offset is not None and limit is not None
        info = self.manager.read(
            shell_id,
            offset=offset,
            limit=limit,
            session_id=ctx.session_id,
        )
        if info is None:
            return ToolResult(f"后台任务不存在：{shell_id}", is_error=True)
        flags: list[str] = []
        if info.get("truncated"):
            flags.append(
                f"capture truncated (dropped_bytes={info.get('dropped_bytes', 0)})"
            )
        if info.get("incomplete") or info.get("reader_timed_out"):
            flags.append(
                "output incomplete (reader timed out; trailing output may be missing)"
            )
        lines = [
            f"$ {info['command']}",
            (
                f"status: {info['status']} · exit {info['exit_code']} · "
                f"chars {info['offset']}-{info['next_offset']}/{info['total_chars']}"
            ),
        ]
        if flags:
            lines.append("flags: " + "; ".join(flags))
        remaining = info["total_chars"] - info["next_offset"]
        if remaining > 0 and info["next_offset"] > info["offset"]:
            lines.append(
                f"next: 还有 {remaining} 字符未读，可用 "
                f"shell_read(shell_id={info['shell_id']}, "
                f"offset={info['next_offset']}) 继续"
            )
        lines.append(info["output"])
        return ToolResult(
            "\n".join(lines),
            data={"shell": info},
        )


class ShellStopTool:
    spec = ToolSpec(
        name="shell_stop",
        description="停止后台 Shell 任务。",
        parameters={
            "type": "object",
            "properties": {"shell_id": {"type": "string", "description": "后台任务 ID"}},
            "required": ["shell_id"],
        },
    )

    def __init__(self, manager: ShellManager):
        self.manager = manager

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        shell_id, error = _required_shell_id(args)
        if error:
            return ToolResult(error, is_error=True)
        assert shell_id is not None
        info = await self.manager.stop(shell_id, session_id=ctx.session_id)
        if info is None:
            return ToolResult(f"后台任务不存在：{shell_id}", is_error=True)
        outcome = str(info.get("stop_outcome") or "")
        if outcome != "stop_failed" and info.get("group_gone") is False:
            # Defensive: never claim a successful stop while the group still
            # contains live descendants, even if a caller supplied stale info.
            outcome = "stop_failed"
        base = (
            f"{info['shell_id']}（status: {info['status']} · "
            f"exit {info.get('exit_code')}）"
        )
        if outcome == "stopped":
            content = f"已停止 {base}"
        elif outcome == "already_stopped":
            content = f"后台任务此前已停止：{base}，无需再次停止。"
        elif outcome == "already_finished":
            detail = "；已清理残留子进程" if info.get("group_cleaned") else ""
            content = f"后台任务已结束：{base}，无需停止{detail}。"
        elif outcome == "stop_failed":
            content = f"停止未成功：{base}"
            if info.get("status") == "running":
                content += "，任务仍在运行"
            if info.get("group_gone") is False:
                content += "，进程组仍有残留"
            content += "。"
        else:
            # Defensive fallback for callers/tests that construct info directly.
            content = (
                f"已停止 {info['shell_id']}（status: {info['status']}）"
                if info.get("status") == "stopped"
                else f"后台任务已结束：{base}，无需停止。"
            )
        return ToolResult(
            content,
            is_error=outcome == "stop_failed",
            data={"shell": info},
        )


class WaitTool:
    spec = ToolSpec(
        name="wait",
        description="等待指定秒数；最长 15 分钟，一般不超过 1 分钟。",
        parameters={
            "type": "object",
            "properties": {
                "seconds": {"type": "number", "minimum": 0, "maximum": 900, "description": "等待秒数"},
                "reason": {"type": "string", "description": "等待原因"},
            },
            "required": ["seconds"],
        },
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        raw_seconds = args.get("seconds")
        if raw_seconds is None or raw_seconds == "":
            return ToolResult(
                "缺少必填参数 seconds（0–900 秒的数字）；请提供等待秒数后重试。",
                is_error=True,
            )
        seconds, error = _clamped_number_arg(args, "seconds", 0.0, 0.0, 900.0)
        if error:
            return ToolResult(error, is_error=True)
        assert seconds is not None
        await asyncio.sleep(seconds)
        raw_reason = args.get("reason", "")
        reason = "" if raw_reason is None else str(raw_reason).strip()
        return ToolResult(f"已等待 {seconds:g} 秒" + (f"（{reason}）" if reason else ""))
