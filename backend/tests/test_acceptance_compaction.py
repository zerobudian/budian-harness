"""Acceptance tests for the PRD P2 85% deterministic compaction contract.

Additive only: no existing assertion is changed. ``test_context.py`` and
``test_compaction_stress.py`` keep their explicit 0.80 thresholds; this file
pins the shipped default (0.85), the retention window and the trace-id
read-back loop.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.context import compact_events
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.history import ReadHistoryTool, SearchHistoryTool


class ScriptedProvider:
    name = "scripted"

    def __init__(self, scripts: list[list[tuple[str, object]]]):
        self.scripts = scripts
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.scripts) - 1)
        for kind, value in self.scripts[index]:
            if kind == "text":
                yield Chunk(type="text", text=str(value))
            elif kind == "usage":
                yield Chunk(type="usage", usage=value)  # type: ignore[arg-type]
        yield Chunk(type="done")


def _event(event_id: str, event_type: str, data: dict, seq: int) -> dict:
    return {
        "id": event_id,
        "session_id": "ses_acceptance",
        "seq": seq,
        "type": event_type,
        "data": data,
        "created_at": "2026-12-05T00:00:00.000+00:00",
    }


def _trajectory() -> list[dict]:
    """Six user turns: two old (compacted region), four recent (retention)."""

    events: list[dict] = []

    def add(event_id: str, event_type: str, data: dict) -> None:
        events.append(_event(event_id, event_type, data, len(events) + 1))

    add("evt_old_user", "user.message", {"text": "第一问：读大日志"})
    add("evt_old_assistant", "assistant.message", {
        "text": "我来读取。",
        "tool_calls": [{
            "id": "call_old",
            "type": "function",
            "function": {"name": "shell", "arguments": '{"command": "cat big.log"}'},
        }],
    })
    add("evt_old_call", "tool.call", {
        "tool_call_id": "call_old",
        "name": "shell",
        "arguments": {"command": "cat big.log"},
    })
    add("evt_old_big", "tool.result", {
        "tool_call_id": "call_old",
        "content": "日志行\n" + "X" * 12_000 + "LONG-TOKEN-END",
    })
    add("evt_old_file", "file.changed", {
        "path": "src/app.py",
        "operation": "edit",
        "plus": 10,
        "minus": 2,
        "patch": "P" * 6_000,
    })
    add("evt_old_run", "run.completed", {
        "run_id": "run_1",
        "status": "completed",
        "usage": {"prompt_tokens": 9_000},
    })
    add("evt_mid_user", "user.message", {"text": "第二问：小结果"})
    add("evt_mid_assistant", "assistant.message", {
        "text": "读取小文件。",
        "tool_calls": [{
            "id": "call_mid",
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path": "small.txt"}'},
        }],
    })
    add("evt_mid_call", "tool.call", {
        "tool_call_id": "call_mid",
        "name": "read_file",
        "arguments": {"path": "small.txt"},
    })
    add("evt_mid_small", "tool.result", {
        "tool_call_id": "call_mid",
        "content": "small result",
    })
    for turn in (3, 4, 5):
        add(f"evt_u{turn}", "user.message", {"text": f"第{turn}问"})
        add(f"evt_a{turn}", "assistant.message", {"text": f"第{turn}答"})
    add("evt_recent_user", "user.message", {"text": "第六问：大结果"})
    add("evt_recent_assistant", "assistant.message", {
        "text": "读取大文件。",
        "tool_calls": [{
            "id": "call_recent",
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path": "big.txt"}'},
        }],
    })
    add("evt_recent_call", "tool.call", {
        "tool_call_id": "call_recent",
        "name": "read_file",
        "arguments": {"path": "big.txt"},
    })
    add("evt_recent_big", "tool.result", {
        "tool_call_id": "call_recent",
        "content": "Y" * 5_000,
    })
    return events


def _triggering_limit(events: list[dict], *, threshold: float = 0.85) -> tuple[int, int]:
    """Smallest context limit (and measured before_tokens) that triggers."""

    before = compact_events(events, context_limit=10**9).before_tokens
    limit = int(before / threshold)
    while before < threshold * limit:
        limit -= 1
    return limit, before


def test_default_threshold_is_085_and_boundary_is_exact():
    settings = Settings(data_dir=Path("."), provider="mock", serve_ui=False)
    assert settings.compact_threshold == 0.85

    events = _trajectory()
    baseline = compact_events(events, context_limit=10_000_000)
    assert baseline.triggered is False
    assert baseline.threshold == 0.85
    before = baseline.before_tokens
    assert before > 0

    limit, before = _triggering_limit(events)
    assert compact_events(events, context_limit=limit).triggered is True
    assert compact_events(events, context_limit=limit + 1).triggered is False
    # The explicit parameter still wins for callers that pass 0.80.
    limit_80, _ = _triggering_limit(events, threshold=0.80)
    assert limit_80 > limit
    triggered_80 = compact_events(events, context_limit=limit_80, threshold=0.80)
    assert triggered_80.triggered is True
    assert triggered_80.threshold == 0.80


def test_retention_window_keeps_recent_turns_and_truncates_old_results():
    events = _trajectory()
    limit, _ = _triggering_limit(events)
    result = compact_events(events, context_limit=limit)

    assert result.triggered is True
    user_texts = [m["content"] for m in result.messages if m["role"] == "user"]
    assert user_texts == [
        "第一问：读大日志",
        "第二问：小结果",
        "第3问",
        "第4问",
        "第5问",
        "第六问：大结果",
    ]
    assistant_texts = [
        m["content"] for m in result.messages
        if m["role"] == "assistant" and m.get("content")
    ]
    for expected in ("我来读取。", "读取小文件。", "第3答", "第4答", "第5答", "读取大文件。"):
        assert expected in assistant_texts

    tool_messages = {
        m["tool_call_id"]: m["content"]
        for m in result.messages
        if m["role"] == "tool"
    }
    old_big = tool_messages["call_old"]
    assert old_big.startswith(("日志行\n" + "X" * 12_000)[:800])
    assert "[trace:evt_old_big]" in old_big
    assert len(old_big) < 12_000
    # Old but short result needs no truncation.
    assert tool_messages["call_mid"] == "small result"
    # Recent zone keeps the whole result even though it exceeds max_tool_chars.
    assert tool_messages["call_recent"] == "Y" * 5_000

    assert "evt_old_big" in result.compacted_event_ids
    assert "evt_old_file" in result.compacted_event_ids
    assert "evt_recent_big" in result.kept_event_ids
    assert "[trace:evt_old_big]" in result.summary
    assert "[trace:evt_old_file]" in result.summary
    assert "src/app.py" in result.summary
    assert "P" * 100 not in result.summary


async def test_compaction_trace_ids_read_back_original_events(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="trace", workspace=str(tmp_path))
    session_id = session["id"]
    workspace = Path(tmp_path)

    store.append_event(session_id, "user.message", {"text": "第一问：读大日志"})
    store.append_event(session_id, "assistant.message", {
        "text": "我来读取。",
        "tool_calls": [{
            "id": "call_1",
            "type": "function",
            "function": {"name": "shell", "arguments": '{"command": "cat big.log"}'},
        }],
    })
    store.append_event(session_id, "tool.call", {
        "tool_call_id": "call_1",
        "name": "shell",
        "arguments": {"command": "cat big.log"},
    })
    tool_event = store.append_event(session_id, "tool.result", {
        "tool_call_id": "call_1",
        "content": "日志行\n" + "X" * 12_000 + "LONG-TOKEN-END",
    })
    file_event = store.append_event(session_id, "file.changed", {
        "path": "src/app.py",
        "operation": "edit",
        "plus": 1,
        "minus": 1,
        "patch": "P" * 6_000,
    })
    for turn in range(2, 6):
        store.append_event(session_id, "user.message", {"text": f"第{turn}问"})
        store.append_event(session_id, "assistant.message", {"text": f"第{turn}答"})

    events = store.all_events(session_id)
    limit, _ = _triggering_limit(events)
    result = compact_events(events, context_limit=limit)
    assert result.triggered is True

    tool_message = next(
        m for m in result.messages if m.get("tool_call_id") == "call_1"
    )
    marker = re.search(r"\[trace:([A-Za-z0-9_]+)\]", tool_message["content"])
    assert marker is not None
    assert marker.group(1) == tool_event["id"]
    assert f"[trace:{file_event['id']}]" in result.summary

    ctx = ToolContext(
        session_id=session_id,
        run_id="run_read",
        workspace=workspace,
        store=store,
    )
    read = await ReadHistoryTool().run({"event_id": marker.group(1)}, ctx)
    assert read.is_error is False
    assert "X" * 12_000 in read.content
    assert "LONG-TOKEN-END" in read.content

    file_read = await ReadHistoryTool().run({"event_id": file_event["id"]}, ctx)
    assert file_read.is_error is False
    assert "P" * 6_000 in file_read.content

    found = await SearchHistoryTool().run({"query": "LONG-TOKEN-END"}, ctx)
    assert found.is_error is False
    assert tool_event["id"] in found.content


async def test_runtime_auto_compaction_fires_at_85_percent(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(
        title="runtime-compact", workspace=str(tmp_path), mode="full",
    )["id"]
    for index in range(8):
        store.append_event(session_id, "user.message", {"text": f"u{index}" + "u" * 500})
        store.append_event(session_id, "assistant.message", {"text": f"a{index}" + "a" * 800})
        store.append_event(session_id, "tool.result", {
            "tool_call_id": f"c{index}", "content": "R" * 20_000,
        })

    event_limit, before = _triggering_limit(store.all_events(session_id))
    provider = ScriptedProvider([[("text", "完成"), (
        "usage", {"prompt_tokens": 10, "completion_tokens": 2},
    )]])
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False,
    )
    runtime = Runtime(
        store,
        provider,
        settings,
        default_model="tiny",
        model_contexts={"tiny": event_limit},
    )
    queue = runtime.bus.subscribe(session_id)
    try:
        await runtime.start_run(session_id, text="继续", model="tiny", mode="full")
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] == "run.completed":
                break
            if event["type"] == "run.failed":
                raise AssertionError(event["data"])
    finally:
        runtime.bus.unsubscribe(session_id, queue)
        await runtime.shutdown()

    compacted = [
        event for event in store.all_events(session_id)
        if event["type"] == "context.compacted"
    ]
    assert len(compacted) == 1
    payload = compacted[0]["data"]
    assert payload["threshold"] == 0.85
    assert payload["before_tokens"] >= 0.85 * event_limit
    assert payload["after_tokens"] < payload["before_tokens"]

    request = provider.requests[0]
    joined = "\n".join(str(message.content) for message in request.messages)
    assert "[trace:evt_" in joined
    assert "u7" in joined
    assert "a7" in joined


@pytest.mark.xfail(
    strict=False,
    reason="KNOWN GAP: runtime persists the deterministic summary in context.compacted "
           "but never feeds it back to the next model request",
)
async def test_runtime_feeds_compaction_summary_back_to_the_model(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(
        title="summary-gap", workspace=str(tmp_path), mode="full",
    )["id"]
    for index in range(8):
        store.append_event(session_id, "user.message", {"text": f"u{index}" + "u" * 500})
        store.append_event(session_id, "assistant.message", {"text": f"a{index}" + "a" * 800})
        store.append_event(session_id, "tool.result", {
            "tool_call_id": f"c{index}", "content": "R" * 20_000,
        })
    store.append_event(session_id, "goal.updated", {
        "text": "目标：完成验收", "status": "active",
    })

    event_limit, _ = _triggering_limit(store.all_events(session_id))
    provider = ScriptedProvider([[("text", "完成")]])
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False,
    )
    runtime = Runtime(
        store,
        provider,
        settings,
        default_model="tiny",
        model_contexts={"tiny": event_limit},
    )
    queue = runtime.bus.subscribe(session_id)
    try:
        await runtime.start_run(session_id, text="继续", model="tiny", mode="full")
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] in {"run.completed", "run.failed"}:
                break
    finally:
        runtime.bus.unsubscribe(session_id, queue)
        await runtime.shutdown()

    joined = "\n".join(str(message.content) for message in provider.requests[0].messages)
    assert "Deterministic context compaction" in joined
    assert "目标：完成验收" in joined
