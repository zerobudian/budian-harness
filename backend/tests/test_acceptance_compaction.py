"""Acceptance tests for the PRD P2 85% context-compaction contract.

Auto compaction first writes a deterministic marker and may then append a
model-refined marker; both are append-only. ``test_context.py`` and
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


def _templated_summary(marker: str) -> str:
    return (
        f"## Decisions\n- {marker}\n"
        "## Files changed\n- (none)\n"
        "## Current task and remaining work\n- (none)\n"
        "## Constraints and pitfalls\n- (none)\n"
        "## Key commands\n- (none)"
    )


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


def test_handoff_summary_replaces_the_old_trajectory():
    events = _trajectory()
    limit, _ = _triggering_limit(events)

    result = compact_events(events, context_limit=limit)

    assert result.triggered is True
    # 新上下文机制：交接摘要覆盖旧历史，最近 4 轮原文保留。
    assert [message["role"] for message in result.messages] == [
        "user", "assistant", "user", "assistant",
        "user", "assistant", "user", "assistant", "tool",
    ]
    assert result.messages[0]["content"] == "第3问"
    assert result.messages[-1]["content"].startswith("Y" * 100)

    summary = result.summary
    # 旧用户原文不再永久注入摘要，只留 trace 可回读；最近 4 轮在 messages 中不重复。
    for text in ("第一问：读大日志", "第二问：小结果"):
        assert text not in summary, text
    assert "[trace:evt_old_user]" in summary
    assert "[trace:evt_mid_user]" in summary
    for text in ("第3问", "第4问", "第5问", "第六问：大结果"):
        assert text not in summary
        # 经验区保留 trace/状态，工具原文不进入持久摘要。
        assert "[trace:evt_old_big]" in summary
        assert "日志行" not in summary
        assert "output archived; read_history" in summary
    assert "LONG-TOKEN-END" not in summary
    # 文件变更、运行状态照旧钉在摘要里。
    assert "[trace:evt_old_file]" in summary
    assert "src/app.py" in summary
    assert "P" * 100 not in summary

    assert "evt_old_big" in result.compacted_event_ids
    assert "evt_old_file" in result.compacted_event_ids
    assert result.kept_event_ids == [
        "evt_u3", "evt_a3", "evt_u4", "evt_a4", "evt_u5", "evt_a5",
        "evt_recent_user", "evt_recent_assistant", "evt_recent_call", "evt_recent_big",
    ]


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

    # 旧轨迹折进摘要；最近 4 轮原样保留，摘要里的 [trace:id] 可回读原始事件。
    assert [message["content"] for message in result.messages] == [
        "第2问", "第2答", "第3问", "第3答", "第4问", "第4答", "第5问", "第5答",
    ]
    assert f"[trace:{tool_event['id']}]" in result.summary
    assert f"[trace:{file_event['id']}]" in result.summary
    marker = re.search(r"\[trace:" + re.escape(tool_event["id"]) + r"\]", result.summary)
    assert marker is not None
    marker = re.search(r"\[trace:(" + re.escape(tool_event["id"]) + r")\]", result.summary)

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
    provider = ScriptedProvider([
        [("text", _templated_summary("MODEL-SUMMARY-1"))],
        [("text", "完成"), (
            "usage", {"prompt_tokens": 10, "completion_tokens": 2},
        )],
    ])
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
    assert len(compacted) == 2
    deterministic, refined = compacted
    payload = deterministic["data"]
    assert payload["threshold"] == 0.85
    assert payload["before_tokens"] >= 0.85 * event_limit
    assert payload["after_tokens"] < payload["before_tokens"]
    assert "MODEL-SUMMARY-1" in refined["data"]["summary"]
    assert refined["data"]["summary_mode"] == "model"
    assert refined["data"]["refined_from"] == deterministic["id"]

    main_requests = [
        request for request in provider.requests
        if any(
            message.role == "user" and str(message.content) == "继续"
            for message in request.messages
        )
    ]
    assert main_requests
    joined = "\n".join(
        str(message.content) for message in main_requests[-1].messages
    )
    assert "MODEL-SUMMARY-1" in joined
    assert "u4" + "u" * 500 not in joined
    assert "a4" + "a" * 800 not in joined
    assert "u7" + "u" * 500 in joined
    assert "a7" + "a" * 800 in joined


async def test_runtime_feeds_compaction_summary_back_to_the_model(tmp_path):
    # 2026-12-05 修复 GAP-1：压缩 summary 现在会作为 system 背景注入下一次请求。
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
    provider = ScriptedProvider([
        [("text", _templated_summary("MODEL-SUMMARY-WITH-GOAL"))],
        [("text", "完成")],
    ])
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

    assert len(provider.requests) >= 2
    rewrite = "\n".join(
        str(message.content) for message in provider.requests[0].messages
    )
    assert "## New trajectory digest" in rewrite
    joined = "\n".join(
        str(message.content) for message in provider.requests[-1].messages
    )
    assert "MODEL-SUMMARY-WITH-GOAL" in joined
    assert "继续" in joined
    assert "目标：完成验收" in joined


async def test_runtime_keeps_only_the_new_trajectory_after_compaction(tmp_path):
    """压缩后：旧轨迹只在摘要里，新请求携带重建点之后的消息。"""
    from budian_harness.providers.mock import MockProvider

    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(
        title="new-trajectory", workspace=str(tmp_path), mode="full",
    )["id"]
    for index in range(8):
        store.append_event(session_id, "user.message", {"text": f"OLD-USER-{index}"})
        store.append_event(session_id, "assistant.message", {"text": f"OLD-ASSISTANT-{index}"})
        store.append_event(session_id, "tool.result", {
            "tool_call_id": f"c{index}", "content": "R" * 20_000,
        })

    class Echo(MockProvider):
        def __init__(self):
            super().__init__()
            self.requests = []

        async def stream(self, request):
            self.requests.append(request)
            async for chunk in super().stream(request):
                yield chunk

    provider = Echo()
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, goal_auto_continue=False,
    )
    runtime = Runtime(store, provider, settings, default_model="tiny",
                      model_contexts={"tiny": 2_000})
    queue = runtime.bus.subscribe(session_id)

    async def run(text: str) -> None:
        await runtime.start_run(session_id, text=text, model="tiny", mode="full")
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] in {"run.completed", "run.failed"}:
                break

    try:
        await run("触发压缩")
        await run("新轨迹问题")
    finally:
        runtime.bus.unsubscribe(session_id, queue)
        await runtime.shutdown()

    assert len(provider.requests) >= 2
    messages = provider.requests[-1].messages
    joined = "\n".join(str(message.content) for message in messages)
    assert "# Session handoff" in joined
    # 旧轨迹不再作为独立消息重放；旧内容只活在摘要文本里。
    assert not any(m.role == "user" and m.content == "OLD-USER-0" for m in messages)
    assert not any(m.role == "assistant" and m.content == "OLD-ASSISTANT-0" for m in messages)
    # 新轨迹本身必须作为真实消息出现。
    assert any(m.role == "user" and m.content == "新轨迹问题" for m in messages)
