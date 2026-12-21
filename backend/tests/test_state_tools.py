from __future__ import annotations

import asyncio

import pytest

from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.state import (
    BlockGoalTool,
    CompleteGoalTool,
    EditGoalTool,
    SetGoalTool,
    StartGoalTool,
    UpdatePlanTool,
    latest_goal,
)


def _context(store: EventStore, session_id: str, workspace, *, run_id: str = "run_state_test") -> ToolContext:
    return ToolContext(
        session_id=session_id,
        run_id=run_id,
        workspace=workspace,
        store=store,
        emit=lambda event_type, data: store.append_event(session_id, event_type, data),
    )


def _events(store: EventStore, session_id: str, event_type: str) -> list[dict]:
    return [event for event in store.list_events(session_id) if event["type"] == event_type]


def test_latest_goal_reads_past_2000_events(tmp_path):
    """审计 H-1 回归：latest_goal 曾只扫最早 2000 条事件，长会话越过后
    goal 工具读到陈旧状态、REST 目标操作 409。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="long-session")
    sid = session["id"]
    for index in range(2001):
        store.append_event(sid, "user.message", {"text": f"noise {index}"})
    store.append_event(sid, "goal.updated", {
        "goal_id": "goal_long", "text": "越过 2000 事件后的目标",
        "status": "active",
    })
    goal = latest_goal(store, sid)
    assert goal is not None and goal["text"] == "越过 2000 事件后的目标"


async def test_update_plan_emits_normalized_items(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="plan", workspace=str(tmp_path))
    ctx = _context(store, session["id"], tmp_path)

    result = await UpdatePlanTool().run({
        "items": [
            {"text": "读取现有工具", "status": "completed"},
            {"text": "实现状态工具", "status": "in_progress"},
            {"text": "补充测试"},
            {"text": "运行测试", "status": "completed"},
        ],
    }, ctx)

    assert result.is_error is False
    assert result.content == "计划已更新：2/4 完成"

    events = _events(store, session["id"], "plan.updated")
    assert len(events) == 1
    payload = events[0]["data"]
    assert payload["updated_at"]
    assert payload["items"] == [
        {"id": "p1", "text": "读取现有工具", "status": "completed"},
        {"id": "p2", "text": "实现状态工具", "status": "in_progress"},
        {"id": "p3", "text": "补充测试", "status": "pending"},
        {"id": "p4", "text": "运行测试", "status": "completed"},
    ]


async def test_update_plan_rejects_invalid_status(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="plan")
    ctx = _context(store, session["id"], tmp_path)

    result = await UpdatePlanTool().run({
        "items": [{"text": "坏状态", "status": "done"}],
    }, ctx)

    assert result.is_error is True
    assert _events(store, session["id"], "plan.updated") == []


async def test_goal_lifecycle_create_edit_start_block(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    created = await SetGoalTool().run({"text": "完成状态工具"}, ctx)
    assert created.is_error is False
    goal_id = created.data["goal_id"]
    first = _events(store, session["id"], "goal.updated")[-1]["data"]
    assert first["goal_id"] == goal_id
    assert first["text"] == "完成状态工具"
    assert first["status"] == "draft"
    assert first["updated_at"]

    edited = await EditGoalTool().run({"text": "完成状态工具与测试"}, ctx)
    assert edited.is_error is False
    edited_event = _events(store, session["id"], "goal.updated")[-1]["data"]
    assert edited_event["goal_id"] == goal_id
    assert edited_event["text"] == "完成状态工具与测试"
    assert edited_event["status"] == "draft"

    started = await StartGoalTool().run({}, ctx)
    assert started.is_error is False
    active_event = _events(store, session["id"], "goal.updated")[-1]["data"]
    assert active_event["goal_id"] == goal_id
    assert active_event["status"] == "active"
    assert active_event["started_at"]
    assert active_event["updated_at"]

    edited_active = await EditGoalTool().run({"text": "完成状态工具（进行中修订）"}, ctx)
    assert edited_active.is_error is False
    assert edited_active.data["status"] == "active"
    assert edited_active.data["started_at"] == active_event["started_at"]

    # 用户 2026-12-05 口径：block_goal 与 complete_goal 同样需要二次确认。
    block_tool = BlockGoalTool()  # 生产路径为注册表单例；同一实例内二次确认才有效
    blocked_first = await block_tool.run({"reason": "等待外部依赖"}, ctx)
    assert blocked_first.is_error is False
    assert blocked_first.data.get("needs_confirmation") is True
    assert _events(store, session["id"], "goal.updated")[-1]["data"]["status"] == "active"

    blocked = await block_tool.run({"reason": "等待外部依赖"}, ctx)
    assert blocked.is_error is False
    blocked_event = _events(store, session["id"], "goal.updated")[-1]["data"]
    assert blocked_event["goal_id"] == goal_id
    assert blocked_event["status"] == "blocked"
    assert blocked_event["reason"] == "等待外部依赖"
    assert blocked_event["ended_at"]
    assert blocked_event["updated_at"]

    assert len(_events(store, session["id"], "goal.updated")) == 5


async def test_set_goal_rejects_while_goal_is_active(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    await SetGoalTool().run({"text": "第一个目标"}, ctx)
    await StartGoalTool().run({}, ctx)
    result = await SetGoalTool().run({"text": "第二个目标"}, ctx)

    assert result.is_error is True
    assert "已有进行中的目标" in result.content
    assert len(_events(store, session["id"], "goal.updated")) == 2


async def test_complete_goal_requires_second_call(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path, run_id="run_complete_once")
    complete = CompleteGoalTool()

    created = await SetGoalTool().run({"text": "确认后完成"}, ctx)
    goal_id = created.data["goal_id"]
    await StartGoalTool().run({}, ctx)

    first = await complete.run({}, ctx)
    assert first.is_error is False
    assert "需要确认" in first.content
    assert first.data["needs_confirmation"] is True
    assert [
        event for event in _events(store, session["id"], "goal.updated")
        if event["data"]["status"] == "completed"
    ] == []

    second = await complete.run({}, ctx)
    assert second.is_error is False
    assert "目标已完成" in second.content
    completed = [
        event["data"] for event in _events(store, session["id"], "goal.updated")
        if event["data"]["status"] == "completed"
    ]
    assert len(completed) == 1
    assert completed[0]["goal_id"] == goal_id
    assert completed[0]["text"] == "确认后完成"
    assert completed[0]["ended_at"]
    assert completed[0]["updated_at"]

    third = await complete.run({}, ctx)
    assert third.is_error is True


async def test_goal_tools_error_when_no_goal_exists(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    cases = [
        (EditGoalTool(), {"text": "新文本"}),
        (StartGoalTool(), {}),
        (CompleteGoalTool(), {}),
        (BlockGoalTool(), {"reason": "原因"}),
    ]
    for tool, args in cases:
        result = await tool.run(args, ctx)
        assert result.is_error is True
        assert "没有目标" in result.content

    assert _events(store, session["id"], "goal.updated") == []


@pytest.mark.asyncio
async def test_goal_confirmations_demand_evidence_before_ending(tmp_path):
    """结束目标前的二次确认必须要求自查证据，而不是一句"请再次确认"。"""
    store = EventStore(tmp_path / "h.sqlite3")
    sid = store.create_session(title="g", workspace=str(tmp_path), mode="full")["id"]
    ctx = ToolContext(session_id=sid, run_id="r1", workspace=tmp_path, store=store,
                      emit=lambda etype, data: store.append_event(sid, etype, data))

    await SetGoalTool().run({"text": "交付 X"}, ctx)
    await StartGoalTool().run({}, ctx)

    first = await CompleteGoalTool().run({}, ctx)
    assert "严格自查" in first.content and "测试" in first.content
    assert "再次调用" in first.content

    second = await BlockGoalTool().run({"reason": "外部依赖不可用"}, ctx)
    assert "严格自查" in second.content
    assert "替代路径" in second.content


async def test_goal_confirmations_isolated_across_concurrent_sessions(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    sid_a = store.create_session(title="goal-a")["id"]
    sid_b = store.create_session(title="goal-b")["id"]
    ctx_a = _context(store, sid_a, tmp_path, run_id="run_a")
    ctx_b = _context(store, sid_b, tmp_path, run_id="run_b")
    complete = CompleteGoalTool()

    for ctx, text in ((ctx_a, "目标 A"), (ctx_b, "目标 B")):
        assert (await SetGoalTool().run({"text": text}, ctx)).is_error is False
        assert (await StartGoalTool().run({}, ctx)).is_error is False

    first_a, first_b = await asyncio.gather(
        complete.run({}, ctx_a), complete.run({}, ctx_b)
    )
    assert first_a.is_error is False and first_b.is_error is False
    assert first_a.data.get("needs_confirmation") is True
    assert first_b.data.get("needs_confirmation") is True
    assert _events(store, sid_a, "goal.updated")[-1]["data"]["status"] == "active"
    assert _events(store, sid_b, "goal.updated")[-1]["data"]["status"] == "active"

    second_a, second_b = await asyncio.gather(
        complete.run({}, ctx_a), complete.run({}, ctx_b)
    )
    assert second_a.is_error is False and second_b.is_error is False
    a_final = _events(store, sid_a, "goal.updated")[-1]["data"]
    b_final = _events(store, sid_b, "goal.updated")[-1]["data"]
    assert a_final["status"] == "completed" and a_final["text"] == "目标 A"
    assert b_final["status"] == "completed" and b_final["text"] == "目标 B"


async def test_goal_confirmation_reuse_same_run_id_cannot_cross_complete(tmp_path):
    """即使调用方误复用 run_id，确认身份仍绑定 goal_id，不能完成另一个会话的目标。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    sid_a = store.create_session(title="goal-a")["id"]
    sid_b = store.create_session(title="goal-b")["id"]
    ctx_a = _context(store, sid_a, tmp_path, run_id="shared_run")
    ctx_b = _context(store, sid_b, tmp_path, run_id="shared_run")
    complete = CompleteGoalTool()
    for ctx, text in ((ctx_a, "目标 A"), (ctx_b, "目标 B")):
        await SetGoalTool().run({"text": text}, ctx)
        await StartGoalTool().run({}, ctx)

    first_a = await complete.run({}, ctx_a)
    assert first_a.data.get("needs_confirmation") is True
    first_b = await complete.run({}, ctx_b)
    assert first_b.data.get("needs_confirmation") is True
    assert _events(store, sid_a, "goal.updated")[-1]["data"]["status"] == "active"

    second_b = await complete.run({}, ctx_b)
    assert second_b.is_error is False
    assert _events(store, sid_b, "goal.updated")[-1]["data"]["status"] == "completed"
    a_events = _events(store, sid_a, "goal.updated")
    assert a_events[-1]["data"]["status"] == "active"
    assert not any(event["data"]["status"] == "completed" for event in a_events)
