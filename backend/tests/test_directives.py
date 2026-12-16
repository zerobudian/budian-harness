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
    assert "会话规则（刚刚更新）" in text
    assert "用户指示（刚刚更新）" not in text


def test_reminder_stays_quiet_when_nothing_changed():
    same = Directives(user_instruction="目标", session_rules="规则")
    text = reminder_section(same, same)
    assert "刚刚更新" not in text
    assert "目标" in text


def test_first_request_has_no_update_marker():
    text = reminder_section(Directives(user_instruction="目标"), None)
    assert "刚刚更新" not in text
    assert "目标" in text


def test_empty_directives_render_nothing():
    assert reminder_section(Directives(), None) == ""
    assert system_prompt_section(Directives()) == ""


def test_agents_md_promotion_is_idempotent(tmp_path: Path):
    target = append_rules_to_agents_md(tmp_path, "提交前必须跑测试")
    assert target is not None
    body = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "## 会话规则（持久化）" in body and "提交前必须跑测试" in body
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
        assert "会话规则（刚刚更新）" in second_reminder
        assert "用户指示（刚刚更新）" not in second_reminder

        # 重建（模拟压缩后）-> 系统提示并入，且尾部不再重复标记
        runtime._rebuild_pending.add(sid)
        await drive("第三轮")
        third = runtime.provider.requests[2]
        assert "先做 MCP" in third.messages[0].content
        assert "已并入系统提示" in third.messages[0].content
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
        first = runtime.provider.requests[0].messages[-1].content
        second = runtime.provider.requests[1].messages[-1].content
        # reminder 不落历史：名册必须每轮重发，模型才看得到成员与状态
        assert "代理团队" in first and "代理团队" in second
        assert "当前子代理（最多 8 个并行）" in second
    finally:
        await runtime.shutdown()


def test_update_directives_is_sensitive():
    assert UpdateDirectivesTool.spec.sensitive is True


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
