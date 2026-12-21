from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.experience import (
    EXPERIENCE_LIMIT,
    Experience,
    ExperienceError,
    from_event,
    reminder_section,
    replace,
    system_prompt_section,
)
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.experience import UpdateExperienceTool


def test_replace_rewrites_and_deduplicates_entries():
    updated = replace(
        Experience(entries=["旧经验"], updated_at="old"),
        ["新经验", "新经验", "另一条"],
        updated_at="now",
    )
    assert updated.entries == ["新经验", "另一条"]
    assert updated.updated_at == "now"
    assert updated.as_event_data()["entries"] == ["新经验", "另一条"]


def test_replace_rejects_oversized_or_too_many_entries():
    with pytest.raises(ExperienceError, match="character limit"):
        replace(Experience(), ["x" * 301])
    with pytest.raises(ExperienceError, match="At most"):
        replace(Experience(), [f"entry-{i}" for i in range(13)])
    with pytest.raises(ExperienceError, match="Total experience length"):
        replace(Experience(), [f"{i}" + "x" * 299 for i in range(5)])
    assert EXPERIENCE_LIMIT == 1200


def test_reminder_and_system_prompt_sections():
    current = Experience(entries=["A", "B"])
    assert "- A" in reminder_section(current, current)
    assert "just updated" not in reminder_section(current, current)
    assert "just updated" in reminder_section(current, Experience(entries=["A"]))
    assert "Session experience" in system_prompt_section(current)
    assert system_prompt_section(Experience()) == ""
    assert reminder_section(Experience(), None) == ""


@pytest.mark.asyncio
async def test_update_experience_tool_replaces_whole_list(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    session = store.create_session(title="exp", workspace=str(tmp_path))
    ctx = ToolContext(
        session_id=session["id"],
        run_id="r",
        workspace=tmp_path,
        store=store,
        emit=lambda event_type, data: store.append_event(session["id"], event_type, data),
    )
    tool = UpdateExperienceTool()
    first = await tool.run({"entries": ["先读文件", "先读文件"]}, ctx)
    assert not first.is_error
    stored = from_event(store.latest_event(session["id"], "session.experience"))
    assert stored.entries == ["先读文件"]
    second = await tool.run({"entries": []}, ctx)
    assert not second.is_error
    assert from_event(store.latest_event(session["id"], "session.experience")).entries == []
    bad = await tool.run({"entries": "not-a-list"}, ctx)
    assert bad.is_error


class Capture:
    name = "capture"

    def __init__(self):
        self.requests = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_runtime_injects_experience_in_tail_and_merges_after_rebuild(
    tmp_path: Path,
):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(
        store,
        Capture(),
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False),
        default_model="m",
        model_contexts={"m": 100_000},
    )
    try:
        sid = store.create_session(title="exp-runtime", workspace=str(tmp_path), mode="full")["id"]
        store.append_event(sid, "session.experience", {
            "entries": ["先复现再修", "失败两次就换路径"],
            "updated_at": "t1",
        })

        async def drive(text: str):
            run = await runtime.start_run(sid, text=text, model="m", effort="high", mode="full")
            await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)

        await drive("第一轮")
        first = runtime.provider.requests[0]
        system = first.messages[0].content
        reminder = first.messages[-1].content
        assert "Session experience" in reminder
        assert "先复现再修" in reminder and "失败两次就换路径" in reminder
        assert "Session experience" not in system

        store.append_event(sid, "session.experience", {
            "entries": ["先复现再修", "失败两次就换路径", "提交前跑定向测试"],
            "updated_at": "t2",
        })
        await drive("第二轮")
        second_reminder = runtime.provider.requests[1].messages[-1].content
        assert "Session experience" in second_reminder
        assert "(just updated)" in second_reminder
        assert "提交前跑定向测试" in second_reminder

        runtime._rebuild_pending.add(sid)
        await drive("第三轮")
        third = runtime.provider.requests[2]
        assert "Session experience" in third.messages[0].content
        assert "merged into the system prompt" in third.messages[0].content
        assert "先复现再修" in third.messages[0].content
        third_reminders = [
            message.content for message in third.messages
            if message.role == "user"
            and "<context-reminder>" in str(message.content)
        ]
        assert len(third_reminders) == 3
        assert "Session experience" not in third_reminders[-1]
        # append-only：旧提醒仍可回放，最后一条是当前权威。
        assert "Session experience" in third_reminders[0]

        await drive("第四轮")
        fourth = runtime.provider.requests[3]
        assert fourth.messages[0].content == third.messages[0].content
        assert "Session experience" in fourth.messages[0].content

        # 清空经验：system 继续冻结，尾部明确声明全部清除并覆盖旧快照。
        store.append_event(sid, "session.experience", {
            "entries": [], "updated_at": "t3",
        })
        await drive("第五轮")
        fifth = runtime.provider.requests[4]
        assert fifth.messages[0].content == fourth.messages[0].content
        assert "all entries cleared — supersedes earlier" in fifth.messages[-1].content
        assert "supersedes earlier experience" in fifth.messages[-1].content
    finally:
        await runtime.shutdown()


def test_update_experience_description_protects_recorded_preferences():
    description = UpdateExperienceTool.spec.description
    assert "保留已记录的用户偏好/小习惯" in description
    assert "只有用户明确撤回或覆盖才删偏好/小习惯" in description
    assert "用户原话" in description
