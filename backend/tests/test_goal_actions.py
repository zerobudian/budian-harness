from __future__ import annotations

from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.registry import default_registry
from budian_harness.tools.shell import ShellManager
from budian_harness.tools.state import (
    DeleteGoalTool,
    PauseGoalTool,
    ResumeGoalTool,
    SetGoalTool,
    StartGoalTool,
)


def _context(
    store: EventStore,
    session_id: str,
    workspace,
    *,
    run_id: str = "run_goal_action_test",
) -> ToolContext:
    return ToolContext(
        session_id=session_id,
        run_id=run_id,
        workspace=workspace,
        store=store,
        emit=lambda event_type, data: store.append_event(session_id, event_type, data),
    )


def _goal_events(store: EventStore, session_id: str) -> list[dict]:
    return [
        event for event in store.list_events(session_id)
        if event["type"] == "goal.updated"
    ]


async def test_pause_then_resume_keeps_goal_identity(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    created = await SetGoalTool().run({"text": "可暂停的目标"}, ctx)
    goal_id = created.data["goal_id"]
    await StartGoalTool().run({}, ctx)

    paused = await PauseGoalTool().run({}, ctx)
    assert paused.is_error is False
    assert "目标已暂停" in paused.content
    paused_event = _goal_events(store, session["id"])[-1]["data"]
    assert paused_event["goal_id"] == goal_id
    assert paused_event["status"] == "paused"
    assert paused_event["text"] == "可暂停的目标"
    assert paused_event["updated_at"]
    assert paused_event["started_at"]

    resumed = await ResumeGoalTool().run({}, ctx)
    assert resumed.is_error is False
    assert "目标已恢复" in resumed.content
    resumed_event = _goal_events(store, session["id"])[-1]["data"]
    assert resumed_event["goal_id"] == goal_id
    assert resumed_event["status"] == "active"
    assert resumed_event["updated_at"] >= paused_event["updated_at"]


async def test_pause_and_resume_reject_wrong_states(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    await SetGoalTool().run({"text": "状态校验"}, ctx)
    pause_draft = await PauseGoalTool().run({}, ctx)
    assert pause_draft.is_error is True
    assert "只有进行中的目标可以暂停" in pause_draft.content

    resume_draft = await ResumeGoalTool().run({}, ctx)
    assert resume_draft.is_error is True
    assert "只有已暂停的目标可以恢复" in resume_draft.content

    await StartGoalTool().run({}, ctx)
    resume_active = await ResumeGoalTool().run({}, ctx)
    assert resume_active.is_error is True
    assert "已经在进行中" in resume_active.content

    await PauseGoalTool().run({}, ctx)
    pause_again = await PauseGoalTool().run({}, ctx)
    assert pause_again.is_error is True
    assert "已经暂停" in pause_again.content

    await ResumeGoalTool().run({}, ctx)
    resume_again = await ResumeGoalTool().run({}, ctx)
    assert resume_again.is_error is True

    statuses = [event["data"]["status"] for event in _goal_events(store, session["id"])]
    assert statuses == ["draft", "active", "paused", "active"]


async def test_delete_goal_marks_deleted_and_allows_new_goal(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    created = await SetGoalTool().run({"text": "要删除的目标"}, ctx)
    goal_id = created.data["goal_id"]
    await StartGoalTool().run({}, ctx)
    await PauseGoalTool().run({}, ctx)

    deleted = await DeleteGoalTool().run({}, ctx)
    assert deleted.is_error is False
    assert "目标已删除" in deleted.content
    deleted_event = _goal_events(store, session["id"])[-1]["data"]
    assert deleted_event["goal_id"] == goal_id
    assert deleted_event["status"] == "deleted"
    assert deleted_event["text"] == "要删除的目标"
    assert deleted_event["ended_at"]
    assert deleted_event["updated_at"]

    repeated = await DeleteGoalTool().run({}, ctx)
    assert repeated.is_error is True
    assert "已经删除" in repeated.content

    # A deleted goal no longer blocks creating the next one.
    next_goal = await SetGoalTool().run({"text": "下一个目标"}, ctx)
    assert next_goal.is_error is False
    assert next_goal.data["status"] == "draft"
    assert next_goal.data["goal_id"] != goal_id


async def test_goal_action_tools_error_when_no_goal_exists(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="goal")
    ctx = _context(store, session["id"], tmp_path)

    for tool in (PauseGoalTool(), ResumeGoalTool(), DeleteGoalTool()):
        result = await tool.run({}, ctx)
        assert result.is_error is True
        assert "没有目标" in result.content

    assert _goal_events(store, session["id"]) == []


def test_goal_action_tools_are_registered():
    names = set(default_registry(ShellManager()).names())
    assert {"pause_goal", "resume_goal", "delete_goal"} <= names
