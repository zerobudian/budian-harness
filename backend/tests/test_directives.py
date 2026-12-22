from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.directives import (
    SESSION_RULES_LIMIT,
    USER_INSTRUCTION_LIMIT,
    Directives,
    DirectivesError,
    append_rules_to_agents_md,
    from_event,
    merge_update,
    reminder_section,
    sanitize,
    system_prompt_section,
)
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.directives import UpdateDirectivesTool


def test_limits_are_enforced_with_actionable_message():
    with pytest.raises(DirectivesError, match="750"):
        merge_update(Directives(), user_instruction="x" * (USER_INSTRUCTION_LIMIT + 1))
    with pytest.raises(DirectivesError, match="500"):
        merge_update(Directives(), session_rules="x" * (SESSION_RULES_LIMIT + 1))
    ok = merge_update(Directives(), user_instruction="x" * USER_INSTRUCTION_LIMIT)
    assert len(ok.user_instruction) == USER_INSTRUCTION_LIMIT


def test_sanitize_drops_zero_width_and_control_chars():
    assert sanitize("正常\u200b文本\u0007\n保留") == "正常文本\n保留"


def test_partial_update_keeps_other_slot():
    current = Directives(user_instruction="旧目标", session_rules="旧规则")
    updated = merge_update(current, session_rules="新规则")
    assert updated.user_instruction == "旧目标"
    assert updated.session_rules == "新规则"


def test_reminder_marks_only_changed_field():
    previous = Directives(user_instruction="旧目标", session_rules="旧规则")
    current = Directives(user_instruction="旧目标", session_rules="新规则")
    text = reminder_section(current, previous)
    assert "Session rules (just updated)" in text
    assert "User instruction (just updated)" not in text


def test_reminder_stays_quiet_when_nothing_changed():
    same = Directives(user_instruction="目标", session_rules="规则")
    text = reminder_section(same, same)
    assert "just updated" not in text
    assert "目标" in text


def test_first_request_has_no_update_marker():
    text = reminder_section(Directives(user_instruction="目标"), None)
    assert "just updated" not in text
    assert "目标" in text


def test_empty_directives_render_nothing():
    assert reminder_section(Directives(), None) == ""
    assert system_prompt_section(Directives()) == ""


def test_cleared_directives_emit_explicit_supersede_notice():
    previous = Directives(user_instruction="旧目标", session_rules="旧规则")
    cleared = reminder_section(Directives(), previous)
    assert "supersedes earlier" in cleared
    assert cleared.count("cleared — supersedes earlier") == 2

    partial = reminder_section(
        Directives(user_instruction="旧目标"), previous,
    )
    assert "User instruction" in partial
    assert "Session rules (just updated): (cleared — supersedes earlier)" in partial
    assert "supersedes earlier directives" in partial


def test_cleared_directives_notice_persists_after_change_turn():
    previous = Directives(user_instruction="旧目标", session_rules="旧规则")
    cleared = Directives()
    first = reminder_section(cleared, previous)
    assert "cleared — supersedes earlier" in first
    assert cleared.cleared == ("user_instruction", "session_rules")

    # Next turn: runtime parses a fresh empty object from the same event and
    # only remembers the previous turn's object.
    next_turn = Directives()
    second = reminder_section(next_turn, cleared)
    assert second == first
    assert next_turn.cleared == ("user_instruction", "session_rules")

    third = reminder_section(Directives(), next_turn)
    assert third == first


def test_partial_clear_metadata_persists_across_turns():
    current = Directives(user_instruction="旧目标", session_rules="旧规则")
    updated = merge_update(current, user_instruction="")
    assert updated.cleared == ("user_instruction",)
    data = updated.as_event_data()
    assert data["cleared"] == ["user_instruction"]
    parsed = from_event({"data": data})
    assert parsed.cleared == ("user_instruction",)

    first = reminder_section(parsed, current)
    assert "Session rules (just updated)" not in first
    assert "User instruction (just updated): (cleared — supersedes earlier)" in first
    assert "supersedes earlier directives" in first

    # Even after the event becomes the previous state, the cleared-slot
    # notice remains authoritative while the slot is still empty.
    persisted = reminder_section(from_event({"data": data}), parsed)
    assert "User instruction (just updated): (cleared — supersedes earlier)" in persisted
    assert "supersedes earlier directives" in persisted
    # Re-setting the slot clears the stale marker and restores the normal block.
    reset = merge_update(parsed, user_instruction="新目标")
    assert reset.cleared == ()
    reset_text = reminder_section(reset, parsed)
    assert "cleared — supersedes earlier" not in reset_text
    assert "User instruction (just updated)" in reset_text


def test_agents_md_promotion_is_idempotent(tmp_path: Path):
    target = append_rules_to_agents_md(tmp_path, "提交前必须跑测试")
    assert target is not None
    body = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Session rules (persisted)" in body and "提交前必须跑测试" in body
    assert append_rules_to_agents_md(tmp_path, "提交前必须跑测试") is None
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == body


@pytest.mark.asyncio
async def test_tool_persists_and_validates(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    session = store.create_session(title="dir", workspace=str(tmp_path))
    ctx = ToolContext(session_id=session["id"], run_id="r", workspace=tmp_path, store=store,
                      emit=lambda etype, data: store.append_event(session["id"], etype, data))
    tool = UpdateDirectivesTool()

    ok = await tool.run({"user_instruction": "把 MCP 接进来", "session_rules": "每步都推送"}, ctx)
    assert not ok.is_error
    stored = from_event(store.latest_event(session["id"], "session.directives"))
    assert stored.user_instruction == "把 MCP 接进来"

    too_long = await tool.run({"session_rules": "x" * 501}, ctx)
    assert too_long.is_error and "500" in too_long.content

    promoted = await tool.run({"session_rules": "提交前必须跑测试", "persist_rules": True}, ctx)
    assert not promoted.is_error
    assert "AGENTS.md" in promoted.content


@pytest.mark.asyncio
async def test_tool_persist_rules_null_defaults_to_false(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    session = store.create_session(title="dir", workspace=str(tmp_path))
    ctx = ToolContext(session_id=session["id"], run_id="r", workspace=tmp_path, store=store,
                      emit=lambda etype, data: store.append_event(session["id"], etype, data))
    tool = UpdateDirectivesTool()

    result = await tool.run(
        {"session_rules": "规则一", "persist_rules": None}, ctx
    )
    assert not result.is_error
    assert not (tmp_path / "AGENTS.md").exists()
    stored = from_event(store.latest_event(session["id"], "session.directives"))
    assert stored.session_rules == "规则一"

    bad = await tool.run({"session_rules": "规则二", "persist_rules": "false"}, ctx)
    assert bad.is_error and "persist_rules" in bad.content
    stored_after = from_event(store.latest_event(session["id"], "session.directives"))
    assert stored_after.session_rules == "规则一"


class Capture:
    name = "mock"

    def __init__(self):
        self.requests = []

    async def stream(self, request):
        from budian_harness.providers.base import Chunk

        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_runtime_injects_directives_in_tail_and_merges_after_rebuild(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False)
    runtime = Runtime(store, Capture(), settings, default_model="m", model_contexts={"m": 100_000})
    try:
        sid = store.create_session(title="mix", workspace=str(tmp_path), mode="full")["id"]
        store.append_event(sid, "session.directives", {
            "user_instruction": "先做 MCP", "session_rules": "只改必要文件", "updated_at": "t1",
        })

        async def drive(text: str):
            run = await runtime.start_run(sid, text=text, model="m", effort="high", mode="full")
            await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)

        await drive("第一轮")
        first = runtime.provider.requests[0]
        system = first.messages[0].content
        reminder = first.messages[-1].content
        assert "先做 MCP" in reminder
        assert "先做 MCP" not in system  # 冻结：未重建时不进系统提示

        # 指令更新 -> 只标记变动字段
        store.append_event(sid, "session.directives", {
            "user_instruction": "先做 MCP", "session_rules": "只改必要文件，且提交前跑测试", "updated_at": "t2",
        })
        await drive("第二轮")
        second_reminder = runtime.provider.requests[1].messages[-1].content
        assert "Session rules (just updated)" in second_reminder
        assert "User instruction (just updated)" not in second_reminder

        # 重建（模拟压缩后）-> 系统提示并入，且尾部不再重复标记
        runtime._rebuild_pending.add(sid)
        await drive("第三轮")
        third = runtime.provider.requests[2]
        assert "先做 MCP" in third.messages[0].content
        assert "merged into the system prompt" in third.messages[0].content
        third_reminders = [
            message.content for message in third.messages
            if message.role == "user"
            and "<context-reminder>" in str(message.content)
        ]
        assert len(third_reminders) == 3
        assert "Session rules" not in third_reminders[-1]
        # append-only：旧提醒保留在历史中，最后一份为权威。
        assert "Session rules" in third_reminders[0]
        # 重建后的下一轮：已并入的指令块必须继续冻结在系统提示里，
        # 不能因 rebuild=false 被拿掉；状态未变时也不追加新的 reminder。
        await drive("第四轮")
        fourth = runtime.provider.requests[3]
        assert fourth.messages[0].content == third.messages[0].content
        assert "先做 MCP" in fourth.messages[0].content
        assert len([
            event for event in store.all_events(sid)
            if event["type"] == "context.reminder"
        ]) == 3

        # 撤回：system 继续冻结不重建，尾部明确 supersede 已并入的旧规则。
        store.append_event(sid, "session.directives", {
            "user_instruction": "", "session_rules": "", "updated_at": "t3",
        })
        await drive("第五轮")
        fifth = runtime.provider.requests[4]
        assert fifth.messages[0].content == fourth.messages[0].content
        assert "先做 MCP" in fifth.messages[0].content
        assert "cleared — supersedes earlier" in fifth.messages[-1].content
        assert "supersedes earlier directives" in fifth.messages[-1].content

        # 下一轮没有新指令事件，但冻结的系统提示仍含旧指令；清除声明必须
        # 继续留在最新的 context-reminder 中，而不是只在变化当轮出现。
        await drive("第六轮")
        sixth = runtime.provider.requests[5]
        assert sixth.messages[0].content == fifth.messages[0].content
        sixth_reminders = [
            message.content for message in sixth.messages
            if message.role == "user"
            and "<context-reminder>" in str(message.content)
        ]
        assert "cleared — supersedes earlier" in sixth_reminders[-1]
        assert "supersedes earlier directives" in sixth_reminders[-1]
    finally:
        await runtime.shutdown()


@pytest.mark.asyncio
async def test_agent_roster_is_only_repeated_when_it_changes(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False)
    runtime = Runtime(store, Capture(), settings, default_model="m", model_contexts={"m": 100_000})
    try:
        sid = store.create_session(title="roster", workspace=str(tmp_path), mode="full")["id"]

        async def drive(text: str):
            run = await runtime.start_run(sid, text=text, model="m", effort="high", mode="full")
            await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)

        await drive("第一轮")
        await drive("第二轮")
        first_request = runtime.provider.requests[0]
        second_request = runtime.provider.requests[1]
        first = next(
            message.content for message in reversed(first_request.messages)
            if message.role == "user" and "<context-reminder>" in str(message.content)
        )
        # reminder 只在变化时追加：名册未变时第二轮直接复用第一轮请求前缀，
        # 模型仍能在历史里看到成员与状态。
        assert "Agent team:" in first
        assert first_request.messages == second_request.messages[:len(first_request.messages)]
        assert "Current subagents (at most 8 concurrent):" in first
        assert len([
            event for event in store.all_events(sid)
            if event["type"] == "context.reminder"
        ]) == 1
    finally:
        await runtime.shutdown()


def test_update_directives_is_sensitive():
    assert UpdateDirectivesTool.spec.sensitive is True


def test_update_directives_description_guides_durable_preferences():
    description = UpdateDirectivesTool.spec.description
    assert "用户小习惯/偏好" in description
    assert "仅当用户明确撤回或覆盖才删旧偏好" in description
    assert "不复述原话" in description
    assert "不要记进度或笔记" in description
    session_rules = UpdateDirectivesTool.spec.parameters["properties"]["session_rules"]
    assert "用户偏好/小习惯" in session_rules["description"]


def test_agents_md_symlink_is_refused_without_modifying_target(tmp_path: Path):
    outside = tmp_path / "outside.md"
    outside.write_text("original", encoding="utf-8")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "AGENTS.md").symlink_to(outside)

    with pytest.raises(OSError, match="符号链接"):
        append_rules_to_agents_md(workspace, "必须跑测试")
    assert outside.read_text(encoding="utf-8") == "original"
    assert not (workspace / "Agents.md").exists()

    store = EventStore(tmp_path / "h.sqlite3")
    session = store.create_session(title="dir", workspace=str(workspace))
    ctx = ToolContext(session_id=session["id"], run_id="r", workspace=workspace, store=store,
                      emit=lambda etype, data: store.append_event(session["id"], etype, data))
    result = asyncio.run(UpdateDirectivesTool().run(
        {"session_rules": "必须跑测试", "persist_rules": True}, ctx))
    assert "符号链接" in result.content
    assert outside.read_text(encoding="utf-8") == "original"
