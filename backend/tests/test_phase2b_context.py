"""Phase 2B H3 regression tests: the compaction boundary keeps the current user message.

The boundary is anchored at the last model-visible ``user.message`` (command
results and empty texts are skipped).  That message and every later event are
replayed verbatim as model messages; the handoff summary covers only the older
history before the boundary.  This prevents a long current instruction from
existing solely inside the bounded/truncated summary.
"""

from __future__ import annotations

import copy

from budian_harness.context import compact_events


def _event(event_id: str, event_type: str, data: dict, seq: int) -> dict:
    return {
        "id": event_id,
        "session_id": "ses_h3",
        "seq": seq,
        "type": event_type,
        "data": data,
        "created_at": "2026-12-16T00:00:00.000+00:00",
    }


class _History:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def add(self, event_type: str, data: dict, event_id: str | None = None) -> str:
        seq = len(self.events) + 1
        event_id = event_id or f"evt_{seq:03d}"
        self.events.append(_event(event_id, event_type, data, seq))
        return event_id


def _old_history(history: _History) -> None:
    history.add("user.message", {"text": "旧需求：查看大日志"}, "evt_u_old")
    history.add("assistant.message", {
        "text": "旧回答：正在查看。",
        "tool_calls": [{
            "id": "call_old",
            "type": "function",
            "function": {"name": "shell", "arguments": '{"command": "cat big.log"}'},
        }],
    }, "evt_a_old")
    history.add("tool.call", {
        "tool_call_id": "call_old",
        "name": "shell",
        "arguments": {"command": "cat big.log"},
    }, "evt_c_old")
    history.add("tool.result", {
        "tool_call_id": "call_old",
        "content": "OLD-LOG-LINE\n" + "X" * 12_000,
    }, "evt_r_old")
    history.add("file.changed", {
        "path": "src/app.py",
        "operation": "edit",
        "plus": 5,
        "minus": 1,
        "patch": "P" * 4_000,
    }, "evt_f_old")


def _long_instruction(mark: str) -> str:
    return (
        "STARTMARK-" + mark + " " + "指令细节。" * 1_500
        + " 中间内容 " + "A" * 3_000
        + " TAILMARK-" + mark
    )


def test_first_auto_compaction_keeps_current_user_message_verbatim() -> None:
    history = _History()
    _old_history(history)
    instruction = _long_instruction("FIRST")
    user_id = history.add("user.message", {"text": instruction}, "evt_u_current")

    events = history.events
    original = copy.deepcopy(events)
    result = compact_events(events, context_limit=1_500, threshold=0.80)

    assert result.triggered is True
    assert events == original
    # First auto compaction has rebuild_after_seq=None; it must still replay the
    # current user message (and everything after it) instead of summarizing it.
    assert result.messages[0] == {"role": "user", "content": instruction}
    assert result.kept_event_ids[0] == user_id
    assert user_id in result.kept_event_ids
    assert result.boundary_seq == events[-1]["seq"]
    assert "TAILMARK-FIRST" in result.messages[0]["content"]

    # The summary covers only history strictly before the boundary.
    assert user_id not in result.compacted_event_ids
    assert "STARTMARK-FIRST" not in result.summary
    assert "TAILMARK-FIRST" not in result.summary
    assert "旧需求：查看大日志" not in result.summary
    assert "[trace:evt_u_old]" in result.summary


def test_command_result_is_not_a_boundary_user_message() -> None:
    history = _History()
    history.add("assistant.message", {"text": "准备执行命令"}, "evt_a1")
    visible_id = history.add(
        "user.message", {"text": "真正的用户指令 START tail"}, "evt_u_visible",
    )
    history.add("user.message", {
        "text": "/compact 命令反馈",
        "command_result": True,
    }, "evt_cmd")
    history.add("assistant.message", {"text": "完成"}, "evt_a2")
    history.add("user.message", {"text": ""}, "evt_empty")

    result = compact_events(history.events, context_limit=1, threshold=0.0)

    assert result.triggered is True
    assert result.messages[0] == {"role": "user", "content": "真正的用户指令 START tail"}
    assert all("/compact 命令反馈" != m.get("content") for m in result.messages)
    assert all("" != m.get("content") for m in result.messages if m["role"] == "user")
    assert result.kept_event_ids[0] == visible_id
    assert "真正的用户指令 START tail" not in result.summary


def test_multiple_compaction_runs_preserve_each_current_instruction_tail() -> None:
    history = _History()
    _old_history(history)
    first = _long_instruction("RUN1")
    history.add("user.message", {"text": first}, "evt_u_run1")
    history.add("assistant.message", {"text": "第一轮处理完成"}, "evt_a_run1")

    # First auto compaction: rebuild_after_seq=None.
    first_result = compact_events(
        history.events, context_limit=1_500, threshold=0.80, rebuild_after_seq=None,
    )
    assert first_result.triggered is True
    assert first_result.messages[0]["content"] == first
    assert "TAILMARK-RUN1" in first_result.messages[0]["content"]

    # Simulate runtime: the first context.compacted event is appended after the
    # boundary user message, then a new run appends its user message and answer.
    compaction_seq = len(history.events) + 1
    history.add("context.compacted", {"summary": first_result.summary}, "evt_compacted1")
    second = _long_instruction("RUN2")
    history.add("user.message", {"text": second}, "evt_u_run2")
    history.add("assistant.message", {"text": "第二轮处理完成"}, "evt_a_run2")

    events = [e for e in history.events if e["type"] != "context.compacted"]
    second_result = compact_events(
        events, context_limit=1_500, threshold=0.80,
        rebuild_after_seq=compaction_seq,
    )
    assert second_result.triggered is True
    # 最近两轮（RUN1、RUN2）都原文保留；更早的旧历史进摘要。
    assert second_result.messages[0] == {"role": "user", "content": first}
    assert second_result.messages[2] == {"role": "user", "content": second}
    assert "TAILMARK-RUN2" in second_result.messages[2]["content"]
    assert "TAILMARK-RUN1" in str(second_result.messages[0]["content"])
    assert "STARTMARK-RUN1" not in second_result.summary
    assert "旧需求：查看大日志" not in second_result.summary
    assert "TAILMARK-RUN2" not in second_result.summary

    # Repeating the projection with the same inputs is deterministic.
    again = compact_events(
        events, context_limit=1_500, threshold=0.80,
        rebuild_after_seq=compaction_seq,
    )
    assert again.messages == second_result.messages
    assert again.summary == second_result.summary


def test_manual_compaction_keeps_last_user_message_after_previous_compaction() -> None:
    history = _History()
    _old_history(history)
    # Previous compaction point sits *after* the last visible user message.
    history.add("assistant.message", {"text": "上一轮继续中"}, "evt_a_prev")
    previous_seq = len(history.events) + 1
    history.add("context.compacted", {"summary": "旧摘要"}, "evt_prev_compacted")
    instruction = _long_instruction("MANUAL")
    user_id = history.add("user.message", {"text": instruction}, "evt_u_manual")

    events = [e for e in history.events if e["type"] != "context.compacted"]
    result = compact_events(
        events, context_limit=10_000_000, threshold=0.0,
        rebuild_after_seq=previous_seq,
    )

    assert result.triggered is True
    assert result.messages == [{"role": "user", "content": instruction}]
    assert result.kept_event_ids == [user_id]
    assert "TAILMARK-MANUAL" not in result.summary
    assert "TAILMARK-MANUAL" in result.messages[0]["content"]


def test_incremental_projection_replays_from_last_user_message() -> None:
    history = _History()
    _old_history(history)
    previous_seq = len(history.events)
    history.add("context.compacted", {"summary": "旧摘要"}, "evt_compacted")
    history.add("assistant.message", {"text": "压缩点后的旧回答"}, "evt_a_after")
    history.add("user.message", {"text": "旧一轮追问"}, "evt_u_after")
    history.add("assistant.message", {"text": "旧一轮回答"}, "evt_a_after2")
    history.add("tool.result", {
        "tool_call_id": "call_new", "content": "新工具结果",
    }, "evt_r_after")
    current = _long_instruction("INCR")
    current_id = history.add("user.message", {"text": current}, "evt_u_incr")
    history.add("assistant.message", {"text": "处理当前指令"}, "evt_a_incr")

    events = [e for e in history.events if e["type"] != "context.compacted"]
    result = compact_events(
        events, context_limit=10_000_000, threshold=0.0,
        rebuild_after_seq=previous_seq,
    )

    assert result.triggered is True
    assert result.messages[0] == {"role": "user", "content": "旧一轮追问"}
    assert result.messages[-2:] == [
        {"role": "user", "content": current},
        {"role": "assistant", "content": "处理当前指令"},
    ]
    assert result.kept_event_ids == [
        "evt_u_after", "evt_a_after2", "evt_r_after", current_id, "evt_a_incr",
    ]
    # Events before the first kept recent turn are summarized.
    assert "evt_u_old" in result.compacted_event_ids
    assert "evt_a_old" in result.compacted_event_ids
    assert "TAILMARK-INCR" not in result.summary
    assert "旧一轮追问" not in result.summary
    assert "旧需求：查看大日志" not in result.summary


def test_long_instruction_tail_never_lives_only_in_truncated_summary() -> None:
    history = _History()
    for turn in range(6):
        history.add("user.message", {"text": f"历史问题 {turn} " + "问" * 300})
        history.add("assistant.message", {"text": f"历史回答 {turn} " + "答" * 300})
        history.add("tool.result", {
            "tool_call_id": f"call_{turn}", "content": "R" * 8_000,
        })
    instruction = _long_instruction("LONGTASK")
    user_id = history.add("user.message", {"text": instruction})
    history.add("assistant.message", {"text": "收到长指令"})

    result = compact_events(history.events, context_limit=2_000, threshold=0.85)

    assert result.triggered is True
    assert user_id in result.kept_event_ids
    user_message = next(
        message for message in result.messages
        if message["role"] == "user" and message["content"] == instruction
    )
    assert user_message["role"] == "user"
    assert user_message["content"] == instruction
    assert "STARTMARK-LONGTASK" in user_message["content"]
    assert "TAILMARK-LONGTASK" in user_message["content"]
    # The bounded summary (runtime later slices it to 6000 chars) cannot be the
    # only carrier of the current instruction.
    assert "LONGTASK" not in result.summary
    assert len(result.summary) < len(instruction) + 20_000
