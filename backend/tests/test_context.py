from __future__ import annotations

import copy
import json

from budian_harness.context import compact_events


def _event(event_id: str, event_type: str, data: dict, seq: int) -> dict:
    return {
        "id": event_id,
        "session_id": "ses_test",
        "seq": seq,
        "type": event_type,
        "data": data,
        "created_at": "2026-11-28T00:00:00.000+00:00",
    }


def _large_events(extra_old: list[tuple[str, dict, str]] | None = None) -> list[dict]:
    events: list[dict] = []

    def add(event_type: str, data: dict, event_id: str | None = None) -> None:
        seq = len(events) + 1
        events.append(_event(event_id or f"evt_{seq:03d}", event_type, data, seq))

    add("user.message", {"text": "第一问：读取大日志"})
    add("assistant.message", {
        "text": "我来读取大日志。",
        "tool_calls": [{
            "id": "call_big",
            "type": "function",
            "function": {
                "name": "shell",
                "arguments": json.dumps({"command": "cat big.log"}, ensure_ascii=False),
            },
        }],
    })
    add("tool.call", {
        "tool_call_id": "call_big",
        "name": "shell",
        "arguments": {"command": "cat big.log"},
    })
    add("tool.result", {
        "tool_call_id": "call_big",
        "content": "日志行\n" + "X" * 12_000,
    })
    add("file.changed", {
        "path": "src/app.py",
        "operation": "edit",
        "plus": 10,
        "minus": 2,
        "patch": "P" * 6_000,
    })
    add("run.completed", {
        "run_id": "run_1",
        "status": "completed",
        "usage": {"prompt_tokens": 9_000},
    })

    for event_type, data, event_id in extra_old or []:
        add(event_type, data, event_id)

    for turn in range(2, 6):
        add("user.message", {"text": f"第{turn}问"})
        add("assistant.message", {"text": f"第{turn}答"})

    return events


def test_small_context_is_not_compacted() -> None:
    events = [
        _event("evt_u1", "user.message", {"text": "你好"}, 1),
        _event("evt_a1", "assistant.message", {"text": "收到"}, 2),
        _event("evt_run", "run.started", {"run_id": "run_1"}, 3),
        _event("evt_u2", "user.message", {"text": "继续"}, 4),
        _event("evt_a2", "assistant.message", {"text": "好"}, 5),
    ]
    original = copy.deepcopy(events)

    result = compact_events(events, context_limit=100_000, threshold=0.80)

    assert result.triggered is False
    assert result.summary == ""
    assert result.messages == [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "收到"},
        {"role": "user", "content": "继续"},
        {"role": "assistant", "content": "好"},
    ]
    assert len(result.messages) == 4
    assert result.kept_event_ids == [event["id"] for event in events]
    assert result.compacted_event_ids == []
    assert result.threshold == 0.80
    assert events == original


def test_large_tool_result_triggers_compaction_and_preserves_messages() -> None:
    events = _large_events()
    original = copy.deepcopy(events)

    result = compact_events(events, context_limit=1_000, threshold=0.80)

    assert result.triggered is True
    assert result.after_tokens < result.before_tokens
    assert result.before_tokens >= 0.80 * 1_000

    # 新上下文机制：摘要只覆盖最早那轮之前的历史；最近 4 轮原文进入模型上下文。
    assert result.messages == [
        {"role": "user", "content": "第2问"},
        {"role": "assistant", "content": "第2答"},
        {"role": "user", "content": "第3问"},
        {"role": "assistant", "content": "第3答"},
        {"role": "user", "content": "第4问"},
        {"role": "assistant", "content": "第4答"},
        {"role": "user", "content": "第5问"},
        {"role": "assistant", "content": "第5答"},
    ]
    assert result.kept_event_ids == [f"evt_{index:03d}" for index in range(7, 15)]

    # 旧用户原文不永久注入摘要，只留 trace 以便 read_history 回读。
    assert "# Session handoff" in result.summary
    for heading in (
        "## Decisions",
        "## Files changed",
        "## Current task and remaining work",
        "## Constraints and pitfalls",
        "## Key commands",
    ):
        assert heading in result.summary
    for text in ("第一问：读取大日志",):
        assert text not in result.summary
    for text in ("第2问", "第3问", "第4问", "第5问"):
        assert text not in result.summary
    assert "[trace:evt_001]" in result.summary

    # 经验区只留 trace 与状态；工具原文不进入持久摘要，可用 read_history 回读。
    assert "日志行" not in result.summary
    assert "output archived; read_history" in result.summary
    assert "[trace:evt_004]" in result.summary

    assert "## Files changed" in result.summary
    assert "src/app.py" in result.summary
    assert "+10 -2" in result.summary
    assert "[trace:evt_005]" in result.summary
    assert "run.completed" in result.summary
    assert "P" * 100 not in result.summary

    assert "evt_004" in result.compacted_event_ids
    assert "evt_005" in result.compacted_event_ids
    assert events == original


def test_latest_goal_and_plan_are_pinned_into_summary() -> None:
    events = _large_events(extra_old=[
        ("goal.updated", {"text": "旧目标：不要出现", "status": "active"}, "evt_goal_old"),
        ("plan.updated", {"text": "旧计划：不要出现"}, "evt_plan_old"),
        ("goal.updated", {"text": "交付 context.py 与测试", "status": "active"}, "evt_goal_new"),
        ("plan.updated", {
            "status": "approved",
            "steps": ["实现 compact_events", "补充确定性测试", "运行 pytest"],
        }, "evt_plan_new"),
    ])

    result = compact_events(events, context_limit=1_000, threshold=0.80)
    again = compact_events(events, context_limit=1_000, threshold=0.80)

    assert result.triggered is True
    assert "## Current task and remaining work" in result.summary
    assert "交付 context.py 与测试" in result.summary
    assert "[trace:evt_goal_new]" in result.summary
    assert "补充确定性测试" in result.summary
    assert "运行 pytest" in result.summary
    assert "旧目标：不要出现" not in result.summary
    assert "旧计划：不要出现" not in result.summary

    # Same input must produce byte-identical output (no model, no clock).
    assert again.summary == result.summary
    assert again.messages == result.messages


def test_summary_omits_telemetry_and_superseded_memory_snapshots() -> None:
    events = [
        _event("u1", "user.message", {"text": "保留小习惯"}, 1),
        _event("ctx1", "context.updated", {"marker": "OLD-TELEMETRY"}, 2),
        _event("d1", "session.directives", {
            "user_instruction": "旧目标", "session_rules": "OLD-DIRECTIVE",
        }, 3),
        _event("e1", "session.experience", {"entries": ["OLD-EXPERIENCE"]}, 4),
        _event("a1", "assistant.message", {"text": "旧回答"}, 5),
    ]
    for turn in range(2, 6):
        events.append(_event(f"u{turn}", "user.message", {"text": f"第{turn}问"}, len(events) + 1))
        events.append(_event(f"a{turn}", "assistant.message", {"text": f"第{turn}答"}, len(events) + 1))
    result = compact_events(events, context_limit=1, threshold=0.0)
    assert result.triggered is True
    assert "OLD-TELEMETRY" not in result.summary
    assert "OLD-DIRECTIVE" not in result.summary
    assert "OLD-EXPERIENCE" not in result.summary
    assert "[trace:u1]" in result.summary and "[trace:a1]" in result.summary


def test_tool_calls_stay_paired_with_tool_results() -> None:
    events: list[dict] = []

    def add(event_type: str, data: dict, event_id: str | None = None) -> None:
        seq = len(events) + 1
        events.append(_event(event_id or f"evt_{seq:03d}", event_type, data, seq))

    add("user.message", {"text": "第一问"})
    add("assistant.message", {
        "text": "并行检查两个文件。",
        "tool_calls": [
            {
                "id": "call_a",
                "type": "function",
                "function": {"name": "shell", "arguments": '{"command": "cat a.log"}'},
            },
            {
                "id": "call_b",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path": "b.py"}'},
            },
        ],
    })
    add("tool.call", {"tool_call_id": "call_a", "name": "shell", "arguments": {"command": "cat a.log"}})
    add("tool.call", {"tool_call_id": "call_b", "name": "read_file", "arguments": {"path": "b.py"}})
    add("tool.result", {"tool_call_id": "call_a", "content": "A" * 9_000})
    add("tool.result", {"tool_call_id": "call_b", "content": "small file"})

    # 唯一条可见用户消息就是边界，整段工具轨迹重放，用来验证配对不变量。
    result = compact_events(
        events, context_limit=1_000, threshold=0.80, rebuild_after_seq=0,
    )
    assert result.triggered is True

    declared: set[str] = set()
    paired: list[str] = []
    for message in result.messages:
        if message["role"] == "assistant":
            for call in message.get("tool_calls", []):
                assert call["id"] not in declared
                declared.add(call["id"])
        elif message["role"] == "tool":
            assert message["tool_call_id"] in declared
            paired.append(message["tool_call_id"])

    assert declared == {"call_a", "call_b"}
    assert paired == ["call_a", "call_b"]


def test_tool_call_event_can_synthesize_missing_assistant_call() -> None:
    events = [
        _event("evt_u", "user.message", {"text": "读一下"}, 1),
        _event("evt_a", "assistant.message", {"text": "我先读文件。"}, 2),
        _event("evt_c", "tool.call", {
            "tool_call_id": "call_read",
            "name": "read_file",
            "arguments": {"path": "a.py"},
        }, 3),
        _event("evt_r", "tool.result", {
            "tool_call_id": "call_read",
            "content": "print('hi')",
        }, 4),
    ]

    result = compact_events(events, context_limit=10_000)

    assert result.triggered is False
    assert [message["role"] for message in result.messages] == [
        "user", "assistant", "assistant", "tool",
    ]
    synthesized = result.messages[2]
    assert synthesized["tool_calls"][0]["id"] == "call_read"
    assert synthesized["tool_calls"][0]["function"]["name"] == "read_file"
    assert result.messages[3]["tool_call_id"] == "call_read"


def test_rebuild_boundary_keeps_only_the_new_trajectory() -> None:
    events = [
        _event("evt_u1", "user.message", {"text": "旧需求：先看日志"}, 1),
        _event("evt_a1", "assistant.message", {"text": "旧回答：已看完"}, 2),
        _event("evt_u2", "user.message", {"text": "新需求：改代码"}, 3),
        _event("evt_a2", "assistant.message", {"text": "新回答：改好了"}, 4),
    ]

    result = compact_events(
        events, context_limit=1_000, threshold=0.0, rebuild_after_seq=2,
    )

    assert result.triggered is True
    assert [m["content"] for m in result.messages] == ["新需求：改代码", "新回答：改好了"]
    assert "旧需求：先看日志" not in result.summary
    assert "[trace:evt_u1]" not in result.summary
    assert result.kept_event_ids == ["evt_u2", "evt_a2"]
    assert "evt_u1" in result.compacted_event_ids


def test_incremental_rebuild_keeps_latest_goal_and_plan_pinned() -> None:
    events = [
        _event("evt_g", "goal.updated", {
            "goal_id": "g1", "text": "最终目标：交付修复", "status": "active",
        }, 1),
        _event("evt_p", "plan.updated", {
            "items": [{"id": "p1", "text": "完成回归测试", "status": "in_progress"}],
        }, 2),
        _event("evt_u1", "user.message", {"text": "旧需求"}, 3),
        _event("evt_a1", "assistant.message", {"text": "旧回答"}, 4),
        _event("evt_u2", "user.message", {"text": "新需求"}, 5),
        _event("evt_a2", "assistant.message", {"text": "新回答"}, 6),
    ]

    result = compact_events(
        events, context_limit=1_000, threshold=0.0, rebuild_after_seq=2,
    )

    assert result.triggered is True
    assert [m["content"] for m in result.messages] == ["新需求", "新回答"]
    assert "最终目标：交付修复" in result.summary
    assert "完成回归测试" in result.summary
