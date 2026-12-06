"""回归测试：Shell 前台流式读取的超时诚实性（F-03）。

审计发现：后代进程逃出进程组继续持有 stdout 时，reader_task 5s 超时后
旧实现直接 cancel 且不 await，返回 truncated=False / dropped_bytes=0，
把缺失尾部的输出伪装成完整结果。修复后必须：
- truncated=True、incomplete=True、reader_timed_out=True，并在 output 里标注；
- reader task 被 cancel 且 await 完成，不留 pending task；
- 正常命令不得被误标 incomplete。
"""

from __future__ import annotations

import asyncio
import os
import signal
from pathlib import Path

from budian_harness.tools.shell import ShellManager


def _kill_escaped(pidfile: Path) -> None:
    try:
        pid = int(pidfile.read_text().strip())
    except (FileNotFoundError, ValueError, OSError):
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def _pending_reader_tasks() -> list[asyncio.Task]:
    current = asyncio.current_task()
    tasks = []
    for task in asyncio.all_tasks():
        if task is current or task.done():
            continue
        coro = task.get_coro()
        qualname = getattr(coro, "__qualname__", "")
        if "_drain_capped" in qualname:
            tasks.append(task)
    return tasks


async def test_reader_timeout_is_honestly_marked_incomplete(tmp_path):
    """F-03 回归：EARLY 之后由逃逸子进程迟到的 LATE 不得被伪装成“完整输出”。"""
    manager = ShellManager()
    pidfile = tmp_path / "late.pid"
    # reader_timeout=0.2s 让“超时窗口”远小于 LATE 的 1.5s 延迟，
    # 不依赖机器速度，整条用例 <2s 且确定性复现。
    cmd = (
        f"setsid sh -c 'echo $$ > {pidfile}; sleep 1.5; echo LATE-OUTPUT' & "
        "printf 'EARLY-OUTPUT'; exit 0"
    )
    try:
        result = await manager.run_foreground(
            cmd, cwd=tmp_path, timeout=30, max_output=1_000_000, reader_timeout=0.2,
        )
        assert result["status"] == "completed"
        assert result["exit_code"] == 0
        assert "EARLY-OUTPUT" in result["output"]
        # LATE 在 5s reader 窗口之后才写，必然缺失——但必须如实标注。
        assert "LATE-OUTPUT" not in result["output"]
        assert result["reader_timed_out"] is True
        assert result["incomplete"] is True
        assert result["truncated"] is True
        assert "output incomplete" in result["output"]
        assert "reader timed out after 0.2s" in result["output"]
        assert 150 <= result["duration_ms"] < 1_400  # 等满 0.2s 窗口，但远小于 1.5s 延迟
        assert _pending_reader_tasks() == []
    finally:
        _kill_escaped(pidfile)
        await manager.shutdown()


async def test_normal_command_is_not_marked_incomplete(tmp_path):
    """修复不得把正常命令误标 incomplete/truncated。"""
    manager = ShellManager()
    try:
        result = await manager.run_foreground("printf 'hello'", cwd=tmp_path, timeout=10)
        assert result["status"] == "completed"
        assert result["output"] == "hello"
        assert result["reader_timed_out"] is False
        assert result["incomplete"] is False
        assert result["truncated"] is False
        assert result["dropped_bytes"] == 0

        merged = await manager.run_foreground(
            "echo err >&2; echo out", cwd=tmp_path, timeout=10,
        )
        assert merged["status"] == "completed"
        assert merged["output"] == "err\nout\n"
        assert merged["incomplete"] is False
    finally:
        await manager.shutdown()
