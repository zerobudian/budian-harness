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


def test_removed_entries_notice_persists_after_change_turn():
    previous = Experience(entries=["A", "B"])
    changed = Experience(entries=["A"])
    first = reminder_section(changed, previous)
    assert "Removed (no longer applies):" in first
    assert "- B" in first
    assert "supersedes earlier experience" in first
    assert changed.removed == ("B",)

    # Next turn: the runtime parses a fresh object from the same event and
    # only remembers the previous turn's object.
    next_turn = Experience(entries=["A"])
    second = reminder_section(next_turn, changed)
    assert "Removed (no longer applies):" in second
    assert "- B" in second
    assert "supersedes earlier experience" in second
    assert next_turn.removed == ("B",)

    third = reminder_section(Experience(entries=["A"]), next_turn)
    assert "Removed (no longer applies):" in third
    assert "- B" in third


def test_removed_metadata_survives_event_round_trip():
    current = Experience(entries=["A", "B", "C"])
    updated = replace(current, ["A", "C"], updated_at="t")
    assert updated.removed == ("B",)
    data = updated.as_event_data()
    assert data["removed"] == ["B"]
    parsed = from_event({"data": data})
    assert parsed.removed == ("B",)

    first = reminder_section(parsed, current)
    assert "Removed (no longer applies):" in first
    assert "- B" in first
    persisted = reminder_section(from_event({"data": data}), parsed)
    assert "Removed (no longer applies):" in persisted
    assert "- B" in persisted
    assert "supersedes earlier experience" in persisted

    # Re-adding the entry clears its stale removed marker.
    restored = replace(parsed, ["A", "B", "C"], updated_at="t2")
    assert restored.removed == ()
    restored_text = reminder_section(restored, parsed)
    assert "Removed (no longer applies):" not in restored_text
    assert "- B" in restored_text  # present again in the current list


def test_cleared_experience_notice_persists_across_turns():
    previous = Experience(entries=["A", "B"])
    cleared = replace(previous, [], updated_at="t")
    assert cleared.removed == ("A", "B")
    data = cleared.as_event_data()
    first = reminder_section(cleared, previous)
    assert "all entries cleared — supersedes earlier" in first
    persisted = reminder_section(from_event({"data": data}), cleared)
    assert "all entries cleared — supersedes earlier" in persisted
    assert "supersedes earlier experience" in persisted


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

        # 下一轮没有新的 experience 事件，冻结的系统提示仍含旧经验条目；
        # 清除声明必须继续留在最新的 context-reminder 中。
        await drive("第六轮")
        sixth = runtime.provider.requests[5]
        assert sixth.messages[0].content == fifth.messages[0].content
        sixth_reminders = [
            message.content for message in sixth.messages
            if message.role == "user"
            and "<context-reminder>" in str(message.content)
        ]
        assert "all entries cleared — supersedes earlier" in sixth_reminders[-1]
        assert "supersedes earlier experience" in sixth_reminders[-1]
    finally:
        await runtime.shutdown()


def test_update_experience_description_protects_recorded_preferences():
    description = UpdateExperienceTool.spec.description
    assert "保留已记录的用户偏好/小习惯" in description
    assert "只有用户明确撤回或覆盖才删偏好/小习惯" in description
    assert "用户原话" in description
