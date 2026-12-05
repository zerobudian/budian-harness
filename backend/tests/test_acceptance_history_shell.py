"""Acceptance tests for background Shell and history read-back tools.

The existing suites cover the ShellManager primitive and a basic history
search; this file pins the tool-level lifecycle (shell_start / shell_read /
shell_stop), the session boundary of read_history and the trace-id fallback
that the truncation notices point at.
"""

from __future__ import annotations

import asyncio
import time

from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.history import ReadHistoryTool, SearchHistoryTool
from budian_harness.tools.shell import (
    ShellManager,
    ShellReadTool,
    ShellStartTool,
    ShellStopTool,
    ShellTool,
    WaitTool,
)


def _ctx(tmp_path, store=None, *, session_id: str = "ses_tools", run_id: str = "run_tools") -> ToolContext:
    return ToolContext(
        session_id=session_id,
        run_id=run_id,
        workspace=tmp_path,
        store=store,
        mode="full",
    )


async def test_search_history_returns_event_ids_and_respects_limit(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="search")
    session_id = session["id"]
    for index in range(5):
        store.append_event(session_id, "user.message", {"text": f"needle-{index}"})
    ctx = _ctx(tmp_path, store, session_id=session_id)

    found = await SearchHistoryTool().run({"query": "needle", "limit": 2}, ctx)
    assert found.is_error is False
    assert "找到 2 条" in found.content
    expected_ids = [event["id"] for event in store.search_events(session_id, "needle")][:2]
    assert all(event_id in found.content for event_id in expected_ids)

    missing = await SearchHistoryTool().run({"query": "不存在的关键词"}, ctx)
    assert missing.is_error is False
    assert "没有找到" in missing.content

    blank = await SearchHistoryTool().run({"query": "   "}, ctx)
    assert blank.is_error is True


async def test_read_history_honours_session_boundary_and_trace_ids(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="read")
    session_id = session["id"]
    other = store.create_session(title="other")
    ctx = _ctx(tmp_path, store, session_id=session_id)

    original = store.append_event(session_id, "tool.result", {
        "tool_call_id": "call_own",
        "content": "原始轨迹内容" * 500,
    })
    read = await ReadHistoryTool().run({"event_id": original["id"]}, ctx)
    assert read.is_error is False
    assert original["id"] in read.content
    assert "原始轨迹内容" in read.content

    unknown = await ReadHistoryTool().run({"event_id": "evt_does_not_exist"}, ctx)
    assert unknown.is_error is True
    assert "事件不存在" in unknown.content

    stranger = store.append_event(other["id"], "user.message", {"text": "别人的消息"})
    blocked = await ReadHistoryTool().run({"event_id": stranger["id"]}, ctx)
    assert blocked.is_error is True
    assert "不属于当前会话" in blocked.content

    # Runtime truncation notices point at trace:trc_<id>; the raw trc_ id resolves
    # through the search fallback in ReadHistoryTool.
    traced = store.append_event(session_id, "tool.result", {
        "tool_call_id": "call_trace",
        "content": "超长结果的开头",
        "trace_id": "trc_acceptance_1",
    })
    by_trace = await ReadHistoryTool().run({"event_id": "trc_acceptance_1"}, ctx)
    assert by_trace.is_error is False
    assert by_trace.data["event"]["id"] == traced["id"]


async def test_background_shell_tool_lifecycle(tmp_path):
    manager = ShellManager()
    ctx = _ctx(tmp_path)
    try:
        started = await ShellStartTool(manager).run(
            {"command": "printf bg-tool; sleep 0.05; printf done", "label": "acceptance"},
            ctx,
        )
        assert started.is_error is False
        shell_id = started.data["shell"]["shell_id"]
        assert started.data["shell_event"]["type"] == "shell.background.started"

        info = manager.read(shell_id)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            info = manager.read(shell_id)
            if info["status"] != "running":
                break
            await asyncio.sleep(0.02)
        assert info is not None
        assert info["status"] == "completed"
        assert info["exit_code"] == 0

        read = await ShellReadTool(manager).run({"shell_id": shell_id}, ctx)
        assert read.is_error is False
        assert "bg-tool" in read.content and "done" in read.content
        assert info["shell_id"] == shell_id

        missing = await ShellReadTool(manager).run({"shell_id": "sh_missing"}, ctx)
        assert missing.is_error is True

        slow = await ShellStartTool(manager).run({"command": "sleep 30"}, ctx)
        slow_id = slow.data["shell"]["shell_id"]
        stopped = await ShellStopTool(manager).run({"shell_id": slow_id}, ctx)
        assert stopped.is_error is False
        assert "已停止" in stopped.content
        assert manager.read(slow_id)["status"] == "stopped"
    finally:
        await manager.shutdown()


async def test_foreground_shell_tool_reports_completion_event(tmp_path):
    manager = ShellManager()
    ctx = _ctx(tmp_path)
    try:
        result = await ShellTool(manager).run({"command": "printf shell-ok"}, ctx)
        assert result.is_error is False
        assert "shell-ok" in result.content
        assert result.data["shell"]["status"] == "completed"
        assert result.data["shell_event"]["type"] == "shell.completed"
        assert result.data["shell_event"]["data"]["exit_code"] == 0

        failure = await ShellTool(manager).run({"command": "exit 3"}, ctx)
        assert failure.is_error is True
        assert failure.data["shell"]["exit_code"] == 3
    finally:
        await manager.shutdown()


def test_wait_and_shell_timeout_caps_are_900_seconds():
    assert WaitTool.spec.parameters["properties"]["seconds"]["maximum"] == 900
    assert ShellTool.spec.parameters["properties"]["timeout_seconds"]["maximum"] == 900
