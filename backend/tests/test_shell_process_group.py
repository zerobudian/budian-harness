"""Phase 2B shell process-group regressions: M26/M27/M28."""

from __future__ import annotations

import asyncio
import os
import signal
import time
from pathlib import Path

import pytest

from budian_harness.tools.shell import ShellManager


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def _wait_pid_gone(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        await asyncio.sleep(0.02)
    return False


async def _wait_pidfile(path: Path, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            text = path.read_text().strip()
        except FileNotFoundError:
            text = ""
        if text:
            return int(text)
        await asyncio.sleep(0.02)
    raise AssertionError(f"pid file {path} was not written")


def _kill_pid(pid: int | None) -> None:
    if pid is None:
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass


@pytest.mark.asyncio
async def test_m26_foreground_cancel_after_leader_exit_reaps_group(tmp_path):
    manager = ShellManager()
    pidfile = tmp_path / "child.pid"
    pid: int | None = None
    task = asyncio.create_task(manager.run_foreground(
        f"sleep 30 & echo $! > {pidfile}; exit 0",
        cwd=tmp_path, timeout=60, reader_timeout=30,
    ))
    try:
        pid = await _wait_pidfile(pidfile)
        assert _pid_alive(pid)
        # shell leader 已退出，但后代占着 stdout，run_foreground 仍在等 reader。
        await asyncio.sleep(0.1)
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await _wait_pid_gone(pid), "leader 退出后的同组后代未被取消回收"
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        _kill_pid(pid)
        await manager.shutdown()


@pytest.mark.asyncio
async def test_m26_shutdown_reaps_foreground_descendant_after_leader_exit(tmp_path):
    manager = ShellManager()
    pidfile = tmp_path / "shutdown.pid"
    pid: int | None = None
    task = asyncio.create_task(manager.run_foreground(
        f"sleep 30 & echo $! > {pidfile}; exit 0",
        cwd=tmp_path, timeout=60, reader_timeout=30,
    ))
    try:
        pid = await _wait_pidfile(pidfile)
        assert _pid_alive(pid)
        await manager.shutdown()
        assert await _wait_pid_gone(pid), "shutdown 未清理 leader 退出后的前台后代"
        await asyncio.wait_for(task, timeout=5)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        _kill_pid(pid)
        await manager.shutdown()


@pytest.mark.asyncio
async def test_m27_shutdown_cleans_completed_job_with_live_descendant(tmp_path):
    manager = ShellManager()
    pidfile = tmp_path / "bg.pid"
    pid: int | None = None
    try:
        job = await manager.start_background(
            f"sleep 30 </dev/null >/dev/null 2>&1 & echo $! > {pidfile}",
            cwd=tmp_path, session_id="ses_m27",
        )
        pid = await _wait_pidfile(pidfile)
        if job.task is not None:
            await asyncio.wait_for(asyncio.shield(job.task), timeout=5)
        assert job.status == "completed"
        assert _pid_alive(pid)
        await manager.shutdown()
        assert await _wait_pid_gone(pid), "已完成任务的后代进程在 shutdown 后仍存活"
    finally:
        _kill_pid(pid)
        await manager.shutdown()


@pytest.mark.asyncio
async def test_m27_shutdown_waits_for_background_spawn_and_cleans_it(
    tmp_path, monkeypatch,
):
    manager = ShellManager()
    pidfile = tmp_path / "spawning.pid"
    pid: int | None = None
    original = asyncio.create_subprocess_shell

    async def slow_spawn(*args, **kwargs):
        process = await original(*args, **kwargs)
        await asyncio.sleep(0.2)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_shell", slow_spawn)
    task = asyncio.create_task(manager.start_background(
        f"sleep 30 </dev/null >/dev/null 2>&1 & echo $! > {pidfile}",
        cwd=tmp_path, session_id="ses_spawn",
    ))
    try:
        pid = await _wait_pidfile(pidfile)
        assert _pid_alive(pid)
        await manager.shutdown()
        await asyncio.wait_for(task, timeout=5)
        assert await _wait_pid_gone(pid), "启动中的后台任务在 shutdown 后遗留"
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        _kill_pid(pid)
        await manager.shutdown()


@pytest.mark.asyncio
async def test_m28_leader_exit_keeps_reading_then_marks_incomplete(tmp_path):
    events: list[tuple[str, dict]] = []
    manager = ShellManager(emit=lambda kind, data: events.append((kind, data)))
    try:
        # 后代在 leader 退出后 0.2s 输出：reader 应继续读完并标完整。
        job = await manager.start_background(
            "(sleep 0.2; echo LATE-SOON) &", cwd=tmp_path, session_id="ses_m28a",
        )
        if job.task is not None:
            await asyncio.wait_for(asyncio.shield(job.task), timeout=5)
        info = manager.read(job.id)
        assert info is not None
        assert job.status == "completed"
        assert "LATE-SOON" in info["output"]
        assert info["incomplete"] is False
        assert info["reader_timed_out"] is False
        assert info["truncated"] is False

        # 后代 3s 后才输出，超过 2s 收尾窗口：输出缺失必须如实标记不完整。
        job2 = await manager.start_background(
            "(sleep 3; echo LATE-OUTPUT) &", cwd=tmp_path, session_id="ses_m28b",
        )
        if job2.task is not None:
            await asyncio.wait_for(asyncio.shield(job2.task), timeout=6)
        info2 = manager.read(job2.id)
        assert info2 is not None
        assert job2.status == "completed"
        assert "LATE-OUTPUT" not in info2["output"]
        assert info2["incomplete"] is True
        assert info2["reader_timed_out"] is True
        assert info2["truncated"] is True
        completed = [
            data for kind, data in events
            if kind == "shell.background.completed" and data.get("shell_id") == job2.id
        ]
        assert completed
        assert completed[-1]["incomplete"] is True
        assert completed[-1]["reader_timed_out"] is True
        assert completed[-1]["truncated"] is True
    finally:
        await manager.shutdown()
