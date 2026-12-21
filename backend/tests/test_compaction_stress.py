from __future__ import annotations

import copy
import json

import pytest

from budian_harness.config import Settings
from budian_harness.context import compact_events
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _trajectory(turns: int = 30) -> list[dict]:
    events: list[dict] = []
    seq = 0
    def add(event_type: str, data: dict) -> None:
        nonlocal seq
        seq += 1
        events.append({
            "id": f"evt_{seq:04d}",
            "session_id": "ses_stress",
            "seq": seq,
            "type": event_type,
            "data": data,
            "created_at": "2026-11-29T00:00:00.000Z",
        })
    for index in range(turns):
        add("user.message", {"text": f"USER-{index}-" + "u" * 120})
        add("assistant.message", {"text": f"ASSISTANT-{index}-" + "a" * 200})
        add("tool.call", {
            "tool_call_id": f"call_{index}",
            "name": "shell",
            "arguments": json.dumps({"command": "x" * 800}),
        })
        add("tool.result", {
            "tool_call_id": f"call_{index}",
            "content": "R" * 20_000,
            "is_error": False,
        })
        add("file.changed", {
            "path": f"file_{index}.py",
            "plus": index % 7,
            "minus": 1,
            "patch": "P" * 8_000,
        })
    add("goal.updated", {"goal_id": "goal_1", "text": "最终目标：完成交付", "status": "active"})
    add("plan.updated", {"items": [{"id": "p1", "text": "压缩长跑", "status": "in_progress"}]})
    return events


def test_compaction_reduces_long_trajectory_without_mutating_history():
    events = _trajectory()
    original = copy.deepcopy(events)

    result = compact_events(
        events, context_limit=80_000, threshold=0.80, keep_recent_turns=3,
    )

    assert result.triggered is True
    assert result.before_tokens > 80_000 * 0.8
    assert result.after_tokens < result.before_tokens
    assert events == original

    # 新上下文机制：旧轨迹折进交接摘要，最近 3 轮原样保留。
    assert result.messages
    assert result.messages[0]["role"] == "user"
    assert str(result.messages[0]["content"]).startswith("USER-27-")
    assert any(
        message["role"] == "assistant"
        and str(message.get("content", "")).startswith("ASSISTANT-29-")
        for message in result.messages
    )
    summary = result.summary
    assert "[trace:" in summary
    assert "最终目标：完成交付" in summary
    assert "压缩长跑" in summary
    assert result.compacted_event_ids


def test_repeated_compaction_is_stable_and_keeps_new_turns():
    events = _trajectory(turns=20)
    first = compact_events(events, context_limit=60_000)
    assert first.triggered

    extra = _trajectory(turns=3)
    offset = events[-1]["seq"]
    for step, event in enumerate(extra, start=1):
        event["seq"] = offset + step
        event["id"] = f"evt_{offset + step:04d}"
    assert len({event["id"] for event in events + extra}) == len(events) + len(extra)
    assert [event["seq"] for event in extra] == list(
        range(offset + 1, offset + 1 + len(extra))
    )
    events.extend(extra)
    second = compact_events(events, context_limit=60_000)
    assert second.triggered
    assert second.messages
    # 保留最近 4 轮：原轨迹最后一轮 + 新增轨迹的 3 轮。
    assert str(second.messages[0]["content"]).startswith("USER-19-")
    assert any(
        message["role"] == "assistant"
        and str(message.get("content", "")).startswith("ASSISTANT-19-")
        for message in second.messages
    )
    assert any(
        message["role"] == "assistant"
        and str(message.get("content", "")).startswith("ASSISTANT-2-")
        for message in second.messages
    )
    assert "USER-18-" not in second.summary
    assert "ASSISTANT-18-" not in second.summary
    assert "[trace:evt_0091]" in second.summary
    assert "[trace:evt_0092]" in second.summary
    assert "USER-19-" not in second.summary
    assert second.after_tokens < second.before_tokens


@pytest.mark.asyncio
async def test_runtime_auto_compacts_at_threshold(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="compact", workspace=str(tmp_path))
    for index in range(10):
        store.append_event(session["id"], "user.message", {"text": f"u{index}" + "u" * 400})
        store.append_event(session["id"], "assistant.message", {"text": f"a{index}" + "a" * 800})
        store.append_event(session["id"], "tool.result", {
            "tool_call_id": f"c{index}", "content": "R" * 20_000,
        })
    before = len(store.all_events(session["id"]))

    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="tiny",
        model_contexts={"tiny": 10_000},
    )
    try:
        messages = runtime._history_messages(session["id"], "tiny")
        # 旧轨迹折叠进摘要，最近 4 轮原文保留。
        assert messages
        assert messages[0].role == "user"
        assert messages[0].content.startswith("u6")
        assert any(
            message.role == "assistant" and message.content.startswith("a6")
            for message in messages
        )
        assert any(
            message.role == "user" and message.content.startswith("u9")
            for message in messages
        )
        events = store.all_events(session["id"])
        assert len(events) == before + 1
        assert events[-1]["type"] == "context.compacted"
        assert events[-1]["data"]["after_tokens"] < events[-1]["data"]["before_tokens"]
        assert any(event["type"] == "user.message" for event in events)
        assert any(event["type"] == "assistant.message" for event in events)
    finally:
        await runtime.shutdown()
