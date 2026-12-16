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


def test_block_goal_requires_double_confirmation(tmp_path):
    """用户 2026-12-05 口径：标记受阻与完成一样需要二次确认。"""
    import asyncio
    from budian_harness.store import EventStore
    from budian_harness.tools.state import BlockGoalTool, goal_user_started
    from budian_harness.tools.base import ToolContext

    store = EventStore(tmp_path / "g.sqlite3")
    sid = store.create_session(title="block-confirm", workspace=str(tmp_path))["id"]
    goal = goal_user_started(None, "完成验收收尾")
    store.append_event(sid, "goal.updated", goal)
    ctx = ToolContext(
        session_id=sid, run_id="run_confirm_1", workspace=tmp_path, store=store,
        emit=lambda event_type, data: store.append_event(sid, event_type, data),
    )
    tool = BlockGoalTool()

    first = asyncio.run(tool.run({"reason": "缺 Key"}, ctx))
    assert first.is_error is False
    assert first.data.get("needs_confirmation") is True, "首次调用必须只提示确认"

    latest = store.latest_event(sid, "goal.updated")
    assert latest["data"]["status"] == "active", "首次调用不得写入 blocked"

    second = asyncio.run(tool.run({"reason": "缺 Key"}, ctx))
    assert second.is_error is False
    latest = store.latest_event(sid, "goal.updated")
    assert latest["data"]["status"] == "blocked", "二次调用才正式受阻"
    assert latest["data"]["reason"] == "缺 Key"


def test_active_goal_is_resident_in_context_reminder(tmp_path):
    """目标模式：active goal 常驻注入每次请求末尾合成的 <context-reminder>
    （用户 2026-12-05 口径；前缀缓存改造后不再写进 system）。"""
    import asyncio
    from pathlib import Path
    import tempfile

    from budian_harness.config import Settings
    from budian_harness.providers.base import ChatRequest, Chunk
    from budian_harness.runtime import Runtime
    from budian_harness.store import EventStore

    class Scripted:
        name = "scripted"
        def __init__(self): self.requests = []
        async def stream(self, request):
            self.requests.append(request)
            yield Chunk(type="text", text="ok")

    async def main():
        tmp = Path(tempfile.mkdtemp())
        store = EventStore(tmp / "h.sqlite3")
        sid = store.create_session(title="resident", workspace=str(tmp), mode="full")["id"]
        store.append_event(sid, "goal.updated", {"goal_id": "g1", "text": "交付可视化总结", "status": "active"})
        settings = Settings(data_dir=tmp, provider="mock", serve_ui=False, goal_auto_continue=False)
        runtime = Runtime(store, Scripted(), settings, default_model="m", model_contexts={"m": 100000})
        await runtime.start_run(sid, text="开始", model="m", effort="high", mode="full")
        await asyncio.sleep(0.3)
        system = runtime_store_requests(runtime) if False else None
        await runtime.shutdown()

    # 直接捕获：用一个带 requests 的 provider
    async def run_check():
        tmp = Path(tempfile.mkdtemp())
        store = EventStore(tmp / "h.sqlite3")
        sid = store.create_session(title="resident", workspace=str(tmp), mode="full")["id"]
        store.append_event(sid, "goal.updated", {"goal_id": "g1", "text": "交付可视化总结", "status": "active"})
        provider = Scripted()
        settings = Settings(data_dir=tmp, provider="mock", serve_ui=False, goal_auto_continue=False)
        runtime = Runtime(store, provider, settings, default_model="m", model_contexts={"m": 100000})
        await runtime.start_run(sid, text="开始", model="m", effort="high", mode="full")
        await asyncio.sleep(0.3)
        await runtime.shutdown()
        reminder = next(
            m for m in provider.requests[0].messages
            if m.role == "user" and "<context-reminder>" in str(m.content)
        )
        assert "Current goal (pinned)" in reminder.content
        assert "交付可视化总结" in reminder.content
        assert "second confirmation" in reminder.content
        assert "prefer continuing" in reminder.content
        # goal 属于动态内容：system（前缀缓存静态段）不得再携带它。
        system = next(m for m in provider.requests[0].messages if m.role == "system")
        assert "Current goal" not in system.content
        assert "交付可视化总结" not in system.content

    asyncio.run(run_check())
