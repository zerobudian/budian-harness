"""用户手动把前台 shell 命令转入后台的回归测试。

覆盖：
- 没有 detach 请求时前台命令行为完全不变；
- 运行中的 ``sleep 5`` 被 detach 后返回 backgrounded，进程仍存活，
  已有输出和后续输出都能被 shell_read 读到；
- 未知 / 跨 run 的 tool_call_id 返回 False（API 为 404）；
- 带 tool_call_id 的超时/取消路径仍正确回收进程；
- 后台任务结束仍通过 ``shell.background.completed`` 通知，含 shell_id 与 exit_code。

所有用例都用 stop/短命令收尾，整文件明显低于 10 秒。
"""

from __future__ import annotations

import asyncio
import functools
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.tools.base import ToolContext
from budian_harness.tools.shell import (
    ShellManager,
    ShellReadTool,
    ShellStartTool,
    ShellStopTool,
    ShellTool,
)


def _ctx(tmp_path: Path, *, session_id: str = "ses_bg", run_id: str = "run_bg",
         tool_call_id: str = "call_bg") -> ToolContext:
    return ToolContext(
        session_id=session_id,
        run_id=run_id,
        workspace=tmp_path,
        store=None,
        tool_call_id=tool_call_id,
    )


async def _wait_foreground(
    manager: ShellManager, run_id: str, tool_call_id: str, timeout: float = 3.0,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if manager.has_foreground(run_id, tool_call_id):
            return True
        await asyncio.sleep(0.01)
    return False


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


async def _wait_for_event(
    events: list[tuple[str, dict]], event_type: str, *, timeout: float = 5.0,
) -> dict | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for name, data in events:
            if name == event_type:
                return data
        await asyncio.sleep(0.02)
    return None


async def test_foreground_behavior_is_unchanged_without_detach_request(tmp_path):
    """默认路径零行为变化：不请求 detach 时仍按前台完成返回。"""
    manager = ShellManager()
    try:
        plain = await manager.run_foreground("printf before", cwd=tmp_path, timeout=5)
        assert plain["status"] == "completed"
        assert plain["exit_code"] == 0
        assert plain["output"] == "before"
        assert "shell_id" not in plain

        # 带 tool_call_id 的普通调用同样不受影响，且调用结束后映射被清理。
        addressed = await manager.run_foreground(
            "printf after", cwd=tmp_path, timeout=5,
            session_id="ses_plain", run_id="run_plain", tool_call_id="call_plain",
        )
        assert addressed["status"] == "completed"
        assert addressed["output"] == "after"
        assert "shell_id" not in addressed
        assert manager.has_foreground("run_plain", "call_plain") is False
        assert manager.request_detach("run_plain", "call_plain") is False
    finally:
        await manager.shutdown()


async def test_request_detach_promotes_live_foreground_and_keeps_output(tmp_path):
    """detach 不杀进程：进程继续跑，缓冲输出与后续输出都归新 shell_id。"""
    events: list[tuple[str, dict]] = []
    manager = ShellManager(emit=lambda event_type, data: events.append((event_type, data)))
    shell_id: str | None = None
    task = asyncio.create_task(manager.run_foreground(
        "printf 'READY'; sleep 5",
        cwd=tmp_path,
        timeout=30,
        session_id="ses_bg",
        run_id="run_bg",
        tool_call_id="call_bg",
    ))
    try:
        assert await _wait_foreground(manager, "run_bg", "call_bg")
        assert manager.request_detach("run_bg", "call_bg") is True

        result = await asyncio.wait_for(task, timeout=3)
        assert result["status"] == "backgrounded"
        shell_id = result["shell_id"]
        assert shell_id.startswith("sh_")
        assert "READY" in result["output"]
        assert result["exit_code"] is None
        # 进程没有被 detach 杀掉，仍在执行 sleep 5。
        job = manager.jobs[shell_id]
        assert job.process.returncode is None
        assert manager.has_foreground("run_bg", "call_bg") is False
        assert any(
            name == "shell.background.started" and data.get("shell_id") == shell_id
            for name, data in events
        )

        info = manager.read(shell_id)
        assert info is not None
        assert info["status"] == "running"
        assert "READY" in info["output"]

        read = await ShellReadTool(manager).run(
            {"shell_id": shell_id}, _ctx(tmp_path),
        )
        assert read.is_error is False
        assert "READY" in read.content
    finally:
        if shell_id is not None:
            await manager.stop(shell_id)
        await manager.shutdown()


async def test_request_detach_rejects_unknown_and_foreign_calls(tmp_path):
    """未知 tool_call_id 返回 False；不属于该 run 的调用同样不能 detach。"""
    manager = ShellManager()
    task: asyncio.Task | None = None
    try:
        assert manager.request_detach("run_missing", "call_missing") is False

        task = asyncio.create_task(manager.run_foreground(
            "sleep 5", cwd=tmp_path, timeout=30,
            session_id="ses_a", run_id="run_a", tool_call_id="call_a",
        ))
        assert await _wait_foreground(manager, "run_a", "call_a")
        assert manager.request_detach("run_other", "call_a") is False
        assert manager.has_foreground("run_a", "call_a") is True

        assert manager.request_detach("run_a", "call_a") is True
        result = await asyncio.wait_for(task, timeout=3)
        assert result["status"] == "backgrounded"
        # detach 后前台登记已清理，重复请求不再命中。
        assert manager.request_detach("run_a", "call_a") is False
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await manager.shutdown()


async def test_shell_tool_reports_backgrounded_result_without_error(tmp_path):
    """ShellTool 在 backgrounded 时必须 is_error=False 并给出 shell_read 指引。"""
    manager = ShellManager()
    ctx = _ctx(tmp_path, run_id="run_tool", tool_call_id="call_tool")
    shell_id: str | None = None
    task = asyncio.create_task(ShellTool(manager).run(
        {"command": "printf 'TOOL'; sleep 5"}, ctx,
    ))
    try:
        assert await _wait_foreground(manager, ctx.run_id, ctx.tool_call_id)
        assert manager.request_detach(ctx.run_id, ctx.tool_call_id) is True

        result = await asyncio.wait_for(task, timeout=3)
        assert result.is_error is False
        shell = result.data["shell"]
        assert shell["status"] == "backgrounded"
        shell_id = shell["shell_id"]
        assert shell_id in result.content
        assert "转入后台" in result.content
        assert "shell_read" in result.content
        assert "TOOL" in result.content
        assert manager.read(shell_id)["status"] == "running"
    finally:
        if shell_id is not None:
            await manager.stop(shell_id)
        await manager.shutdown()


async def test_timeout_path_still_reaps_tracked_foreground(tmp_path):
    """带 tool_call_id 的超时仍走 _kill/_terminate 回收，不因 detach 轮询而泄漏。"""
    manager = ShellManager()
    try:
        result = await asyncio.wait_for(
            manager.run_foreground(
                "sleep 5", cwd=tmp_path, timeout=0.3,
                session_id="ses_timeout", run_id="run_timeout", tool_call_id="call_timeout",
            ),
            timeout=5,
        )
        assert result["status"] == "timeout"
        assert result["exit_code"] is not None
        assert manager.has_foreground("run_timeout", "call_timeout") is False
        assert manager.request_detach("run_timeout", "call_timeout") is False
    finally:
        await manager.shutdown()


async def test_cancelled_tracked_foreground_is_reaped(tmp_path):
    """取消 await 前台的 task 时，被登记的命令仍必须被杀死并回收。"""
    manager = ShellManager()
    pid_file = tmp_path / "cancel.pid"
    task = asyncio.create_task(manager.run_foreground(
        f"echo $$ > {pid_file}; sleep 5", cwd=tmp_path, timeout=30,
        session_id="ses_cancel", run_id="run_cancel", tool_call_id="call_cancel",
    ))
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not pid_file.exists():
            await asyncio.sleep(0.01)
        assert pid_file.exists()
        pid = int(pid_file.read_text().strip())

        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and _pid_alive(pid):
            await asyncio.sleep(0.02)
        assert not _pid_alive(pid)
        assert manager.has_foreground("run_cancel", "call_cancel") is False
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await manager.shutdown()


async def test_background_completion_event_includes_shell_id_and_exit_code(tmp_path):
    """转后台后自然结束，仍发 shell.background.completed（含 shell_id/exit_code）。"""
    events: list[tuple[str, dict]] = []
    manager = ShellManager(emit=lambda event_type, data: events.append((event_type, data)))
    task = asyncio.create_task(manager.run_foreground(
        "printf 'DONE'; sleep 0.8",
        cwd=tmp_path, timeout=10,
        session_id="ses_done", run_id="run_done", tool_call_id="call_done",
    ))
    try:
        assert await _wait_foreground(manager, "run_done", "call_done")
        assert manager.request_detach("run_done", "call_done") is True
        result = await asyncio.wait_for(task, timeout=3)
        shell_id = result["shell_id"]

        completed = await _wait_for_event(events, "shell.background.completed")
        assert completed is not None
        assert completed["shell_id"] == shell_id
        assert completed["exit_code"] == 0
        assert manager.read(shell_id)["status"] == "completed"
        assert "DONE" in manager.read(shell_id)["output"]
    finally:
        await manager.shutdown()


def test_api_backgrounds_only_current_run_foreground(tmp_path):
    """POST /api/runs/{run_id}/shells/{tool_call_id}/background 的 404/成功契约。"""
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        api_token="test-token",
    )
    app = create_app(settings, provider=MockProvider())
    headers = {"Authorization": "Bearer test-token"}
    with TestClient(app) as client:
        manager = app.state.runtime.shells
        url = "/api/runs/{run_id}/shells/{tool_call_id}/background"

        # auth 依赖生效。
        assert client.post(url.format(run_id="run_missing", tool_call_id="call_missing")).status_code == 401

        future = client.portal.start_task_soon(functools.partial(
            manager.run_foreground,
            "printf 'API'; sleep 5",
            cwd=tmp_path,
            timeout=30,
            session_id="ses_api",
            run_id="run_api",
            tool_call_id="call_api",
        ))
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not manager.has_foreground("run_api", "call_api"):
            time.sleep(0.01)
        assert manager.has_foreground("run_api", "call_api") is True

        # 未知 run / 未知 tool_call_id / 别的 run 的调用都是 404。
        assert client.post(
            url.format(run_id="run_missing", tool_call_id="call_api"), headers=headers,
        ).status_code == 404
        assert client.post(
            url.format(run_id="run_api", tool_call_id="call_missing"), headers=headers,
        ).status_code == 404
        assert client.post(
            url.format(run_id="run_other", tool_call_id="call_api"), headers=headers,
        ).status_code == 404

        response = client.post(
            url.format(run_id="run_api", tool_call_id="call_api"), headers=headers,
        )
        assert response.status_code == 200
        body = response.json()
        assert body["backgrounded"] is True
        assert body["shell_id"].startswith("sh_")

        result = future.result(timeout=5)
        assert result["status"] == "backgrounded"
        assert result["shell_id"] == body["shell_id"]
        assert "API" in manager.read(body["shell_id"])["output"]
        client.portal.call(manager.stop, body["shell_id"])


@pytest.mark.asyncio
async def test_background_job_completes_when_leader_exits_despite_open_pipe(tmp_path):
    """`sh -c 'sleep 30 &'`：sh 已退出但后代占着 stdout，任务必须立即完成。

    审计（2026-12-14）：旧实现先等 stdout EOF 再等进程退出，这种命令会永远
    running（不发完成事件、stop 也杀不到）。
    """
    manager = ShellManager()
    events: list[tuple[str, dict]] = []
    manager._emit = lambda kind, data: events.append((kind, data))  # type: ignore[assignment]

    job = await manager.start_background("sleep 30 &", cwd=tmp_path)
    deadline = time.time() + 5
    completed: list[dict] = []
    while time.time() < deadline:
        completed = [data for kind, data in events if kind == "shell.background.completed"]
        if completed:
            break
        await asyncio.sleep(0.05)

    assert job.status == "completed", f"job stuck in {job.status}"
    assert job.exit_code == 0
    assert completed and completed[-1]["shell_id"] == job.id
    # 收尾：leader 已退出，但 stop 仍要能清掉后代 sleep
    await manager.stop(job.id)
    await asyncio.sleep(0.1)
    await manager.shutdown()


@pytest.mark.asyncio
async def test_background_stop_uses_saved_pgid(tmp_path):
    """leader 已被 reap 后 stop 仍能按保存的进程组清理（getpgid 会失败）。"""
    manager = ShellManager()
    job = await manager.start_background("sleep 60", cwd=tmp_path)
    assert job.pgid
    await manager.stop(job.id)
    assert job.status == "stopped"
    # 进程组里的 sleep 必须已经不在
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.killpg(job.pgid, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        pytest.fail("process group still alive after stop()")
    await manager.shutdown()


@pytest.mark.asyncio
async def test_background_jobs_are_session_scoped(tmp_path):
    """后台任务只能被自己的会话读到/停掉（审计 2026-12-14）。

    修复前 read/stop 只按 shell_id 查表，而 shell_read/shell_stop 不是敏感工具：
    任何会话都能读别的会话命令输出，或直接杀掉别人的进程。
    """
    manager = ShellManager()
    job = await manager.start_background("sleep 60", cwd=tmp_path, session_id="ses_owner")

    assert manager.read(job.id, session_id="ses_other") is None
    assert await manager.stop(job.id, session_id="ses_other") is None
    assert job.status == "running"  # 别人的 stop 不能生效

    assert manager.read(job.id, session_id="ses_owner") is not None
    stopped = await manager.stop(job.id, session_id="ses_owner")
    assert stopped is not None and stopped["status"] == "stopped"
    await manager.shutdown()


async def _wait_until(predicate, *, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


@pytest.mark.asyncio
async def test_shell_stop_terminates_running_process_group(tmp_path):
    """shell_stop 必须真正杀掉运行中的进程组，而不是只标记状态。

    回归自 35 工具自测：停止带间隔输出的后台循环后，命令仍继续输出并
    exit 0。这里断言 leader 与进程组消失、不再收到输出、回执 status 为
    stopped 且 exit_code 是信号退出码。
    """
    events: list[tuple[str, dict]] = []
    manager = ShellManager(emit=lambda kind, data: events.append((kind, data)))
    ctx = _ctx(tmp_path, session_id="ses_stop", run_id="run_stop", tool_call_id="call_stop")
    pid_file = tmp_path / "stop.pid"
    job = await manager.start_background(
        f"echo $$ > {pid_file}; while true; do echo tick; sleep 0.05; done",
        cwd=tmp_path,
        session_id="ses_stop",
    )
    try:
        assert await _wait_until(lambda: pid_file.exists())
        pid = int(pid_file.read_text().strip())
        assert _pid_alive(pid)
        assert await _wait_until(lambda: "tick" in manager.read(job.id, session_id="ses_stop")["output"])
        assert job.pgid and job.pgid != os.getpgrp()

        result = await ShellStopTool(manager).run({"shell_id": job.id}, ctx)

        assert result.is_error is False
        info = result.data["shell"]
        assert info["status"] == "stopped"
        assert info["stop_outcome"] == "stopped"
        assert info["exit_code"] is not None and info["exit_code"] < 0
        assert info["group_gone"] is True
        assert "已停止" in result.content
        assert not _pid_alive(pid)
        assert await _wait_until(lambda: not _group_alive(job.pgid))
        assert job.process.returncode is not None
        assert job.task is not None and job.task.done()

        output_after_stop = manager.read(job.id, session_id="ses_stop")["output"]
        await asyncio.sleep(0.3)
        assert manager.read(job.id, session_id="ses_stop")["output"] == output_after_stop

        completed = [
            data for kind, data in events
            if kind == "shell.background.completed" and data.get("shell_id") == job.id
        ]
        assert completed and completed[-1]["status"] == "stopped"
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_shell_stop_after_natural_completion_is_reported_honestly(tmp_path):
    """任务已自然完成时 stop 不能谎称\"已停止\"。

    自测报告里的 12:46:43.332 完成事件早于 12:46:44.061 的 shell_stop，
    status: completed 是真实状态；回执必须说明任务已结束、无需停止。
    """
    manager = ShellManager()
    ctx = _ctx(tmp_path, session_id="ses_done", run_id="run_done", tool_call_id="call_done")
    job = await manager.start_background("printf done", cwd=tmp_path, session_id="ses_done")
    try:
        assert await _wait_until(lambda: job.status != "running")
        assert job.status == "completed" and job.exit_code == 0

        result = await ShellStopTool(manager).run({"shell_id": job.id}, ctx)

        assert result.is_error is False
        info = result.data["shell"]
        assert info["status"] == "completed"
        assert info["exit_code"] == 0
        assert info["stop_outcome"] == "already_finished"
        assert info["group_cleaned"] is False
        assert "已停止" not in result.content
        assert "已结束" in result.content
        assert "无需停止" in result.content
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_shell_stop_cleans_orphan_group_after_leader_exit(tmp_path):
    """leader 先退出但后代仍占着进程组时，stop 要如实报 completed 并清理残组。"""
    manager = ShellManager()
    ctx = _ctx(tmp_path, session_id="ses_orphan", run_id="run_orphan", tool_call_id="call_orphan")
    job = await manager.start_background(
        "sleep 30 & echo started", cwd=tmp_path, session_id="ses_orphan",
    )
    try:
        assert await _wait_until(lambda: job.status != "running")
        assert job.status == "completed" and job.exit_code == 0
        assert job.pgid and _group_alive(job.pgid)

        result = await ShellStopTool(manager).run({"shell_id": job.id}, ctx)

        assert result.is_error is False
        info = result.data["shell"]
        assert info["status"] == "completed"
        assert info["stop_outcome"] == "already_finished"
        assert info["group_cleaned"] is True
        assert info["group_gone"] is True
        assert "已停止" not in result.content
        assert "已结束" in result.content
        assert "已清理残留子进程" in result.content
        assert await _wait_until(lambda: not _group_alive(job.pgid))
    finally:
        await manager.shutdown()


@pytest.mark.asyncio
async def test_shell_stop_escalates_to_sigkill_when_sigterm_is_ignored(tmp_path):
    """进程忽略 SIGTERM 时，stop 必须在 grace 后升级 SIGKILL 并确认组已消失。"""
    manager = ShellManager()
    ctx = _ctx(tmp_path, session_id="ses_kill", run_id="run_kill", tool_call_id="call_kill")
    pid_file = tmp_path / "sigkill.pid"
    job = await manager.start_background(
        f"trap '' TERM; echo $$ > {pid_file}; while true; do echo tick; sleep 0.05; done",
        cwd=tmp_path,
        session_id="ses_kill",
    )
    try:
        assert await _wait_until(lambda: pid_file.exists())
        pid = int(pid_file.read_text().strip())
        assert _pid_alive(pid)
        assert await _wait_until(lambda: "tick" in manager.read(job.id, session_id="ses_kill")["output"])

        result = await ShellStopTool(manager).run({"shell_id": job.id}, ctx)

        assert result.is_error is False
        info = result.data["shell"]
        assert info["status"] == "stopped"
        assert info["stop_outcome"] == "stopped"
        assert info["group_gone"] is True
        assert "已停止" in result.content
        assert not _pid_alive(pid)
        assert await _wait_until(lambda: not _group_alive(job.pgid))
    finally:
        await manager.shutdown()
