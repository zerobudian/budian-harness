"""Model-maintained compaction summaries and post-compaction trajectory drops."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore
from budian_harness.summary_memory import (
    SUMMARY_SECTION_HEADINGS,
    SummaryDraft,
    build_rewrite_messages,
    clean_summary,
    merge_summary_fallback,
    rewrite_drops_constraints,
)


def _templated_summary(marker: str) -> str:
    return (
        f"## Decisions\n- {marker}\n"
        "## Files changed\n- (none)\n"
        "## Current task and remaining work\n- (none)\n"
        "## Constraints and pitfalls\n- (none)\n"
        "## Key commands\n- (none)"
    )


class RewritingProvider:
    name = "rewriting"

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []
        self.summary_calls = 0

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        is_summary = any(
            "You maintain the compaction summary for Budian Harness" in str(m.content)
            for m in request.messages
        )
        if is_summary:
            self.summary_calls += 1
            text = _templated_summary(f"REWRITTEN-SUMMARY-{self.summary_calls}")
        else:
            text = "ok"
        yield Chunk(type="text", text=text)
        yield Chunk(type="done")


def _runtime(tmp_path: Path, provider: RewritingProvider, limit: int = 200_000):
    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(
        store,
        provider,
        Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False),
        default_model="tiny",
        model_contexts={"tiny": limit},
    )
    return store, runtime


def _add_turn(store: EventStore, sid: str, n: int) -> None:
    store.append_event(sid, "user.message", {"text": f"OLD-USER-{n}"})
    store.append_event(sid, "assistant.message", {"text": f"OLD-ANSWER-{n}"})
    store.append_event(sid, "tool.result", {
        "tool_call_id": f"old-call-{n}", "content": f"OLD-TOOL-{n}-" + "x" * 500,
    })


def test_rewrite_messages_are_english_and_replace_not_append():
    messages = build_rewrite_messages(SummaryDraft(
        previous_summary="PREVIOUS",
        digest="NEW DIGEST",
        directives="DIRECTIVE",
        experience="EXPERIENCE",
    ))
    system = messages[0]["content"]
    user = messages[1]["content"]
    assert messages[0]["role"] == "system" and messages[1]["role"] == "user"
    assert "Do not append" in system
    assert "Write in English" in system
    for heading in SUMMARY_SECTION_HEADINGS:
        assert f"## {heading}" in system
    assert "Recent turns after the compaction boundary are preserved verbatim" in system
    assert "never drop a user preference" in system
    assert "even tiny or mentioned once" in system
    assert "If a durable user preference is not yet recorded there" in system
    assert "evidence-backed" in system
    assert "## Previous summary\nPREVIOUS" in user
    assert "## New trajectory digest" in user and "NEW DIGEST" in user
    assert "Output the complete rewritten handoff summary in English." in user

    assert clean_summary("```\nREWRITTEN\n```") == "REWRITTEN"
    assert clean_summary("   ") is None
    assert len(clean_summary("x" * 50, limit=10) or "") == 10
    assert clean_summary("plain unstructured summary", require_template=True) is None
    assert clean_summary(
        _templated_summary("OK"), require_template=True,
    ) is not None


def test_summary_composition_keeps_preamble_constraints_and_fallback():
    preamble = "# Session handoff — test\n\nStable handoff note."
    previous = (
        preamble
        + "\n\n## Decisions\n- " + "决定" * 120
        + "\n\n## Files changed\n- a.py\n"
        + "## Current task and remaining work\n- finish tests\n"
        + "## Constraints and pitfalls\n- 用户要求：回答中文；不要删除旧偏好\n"
        + "## Key commands\n- pytest\n"
    )
    clipped = clean_summary(previous, limit=420, require_template=True)
    assert clipped is not None
    assert preamble in clipped
    for heading in SUMMARY_SECTION_HEADINGS:
        assert f"## {heading}" in clipped
    assert len(clipped) <= 420

    fallback = merge_summary_fallback(previous, _templated_summary("NEW"), limit=900)
    assert preamble in fallback
    assert "用户要求：回答中文" in fallback
    assert "NEW" in fallback
    assert all(f"## {heading}" in fallback for heading in SUMMARY_SECTION_HEADINGS)

    cleared = _templated_summary("NEW")
    assert rewrite_drops_constraints(previous, cleared, "updated code and tests") is True
    assert rewrite_drops_constraints(
        previous, cleared, "用户说撤回之前的偏好",
    ) is False
    kept = previous.replace("不要删除旧偏好", "保留用户偏好")
    assert rewrite_drops_constraints(previous, kept, "updated code") is False


@pytest.mark.asyncio
async def test_manual_compaction_rewrites_summary_and_drops_current_tool_trajectory(
    tmp_path: Path,
):
    provider = RewritingProvider()
    store, runtime = _runtime(tmp_path, provider)
    sid = store.create_session(title="s", workspace=str(tmp_path), mode="full")["id"]
    for n in range(4):
        _add_turn(store, sid, n)
    store.append_event(sid, "user.message", {"text": "CURRENT-INSTRUCTION"})
    store.append_event(sid, "assistant.message", {"text": "CURRENT-WORK"})
    store.append_event(sid, "tool.result", {
        "tool_call_id": "current-call", "content": "CURRENT-TOOL-RESULT",
    })

    first = await runtime.compact_session(sid, "tiny")
    assert first["summary_source"] == "model"
    latest = store.latest_event(sid, "context.compacted")
    assert latest is not None
    data = latest["data"]
    assert "REWRITTEN-SUMMARY-1" in data["summary"]
    assert data["summary_mode"] == "model"
    assert data["active_user_event_id"]
    # 最近 4 轮原文保留，最早一轮进摘要。
    only = runtime._history_messages(sid, "tiny")
    contents = [str(m.content) for m in only]
    assert all("OLD-USER-0" not in content for content in contents)
    assert any("OLD-USER-1" in content for content in contents)
    assert any("CURRENT-INSTRUCTION" in content for content in contents)
    assert any("CURRENT-WORK" in content for content in contents)
    assert any("CURRENT-TOOL-RESULT" in content for content in contents)

    # 第二次压缩必须把上一份摘要交给模型重写，并完整替换而不是追加。
    store.append_event(sid, "user.message", {"text": "SECOND-INSTRUCTION"})
    store.append_event(sid, "assistant.message", {"text": "SECOND-WORK"})
    store.append_event(sid, "tool.result", {
        "tool_call_id": "second-call", "content": "SECOND-TOOL-RESULT-" + "y" * 1000,
    })
    second = await runtime.compact_session(sid, "tiny")
    assert second["summary_source"] == "model"
    latest = store.latest_event(sid, "context.compacted")
    assert latest is not None
    assert "REWRITTEN-SUMMARY-2" in latest["data"]["summary"]
    assert "REWRITTEN-SUMMARY-1" not in latest["data"]["summary"]
    second_prompt = "\n".join(
        str(m.content) for m in provider.requests[1].messages
    )
    assert "## Previous summary\n## Decisions\n- REWRITTEN-SUMMARY-1" in second_prompt
    assert "OLD-USER-1" in second_prompt
    assert "SECOND-TOOL-RESULT-" not in second_prompt
    only = runtime._history_messages(sid, "tiny")
    contents = [str(m.content) for m in only]
    assert all("OLD-USER-1" not in content for content in contents)
    assert any("SECOND-INSTRUCTION" in content for content in contents)
    assert any("SECOND-TOOL-RESULT-" in content for content in contents)
    await runtime.shutdown()


@pytest.mark.asyncio
async def test_auto_compaction_uses_model_rewrite(tmp_path: Path):
    provider = RewritingProvider()
    store, runtime = _runtime(tmp_path, provider, limit=1_000)
    sid = store.create_session(title="auto", workspace=str(tmp_path), mode="full")["id"]
    for n in range(8):
        _add_turn(store, sid, n)
    run = await runtime.start_run(sid, text="NEXT-INSTRUCTION", model="tiny", mode="full")
    for _ in range(200):
        current = store.get_run(run["run"]["id"])
        if current and current.get("status") in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.02)
    assert current is not None and current["status"] == "completed", current
    latest = store.latest_event(sid, "context.compacted")
    assert latest is not None
    assert "REWRITTEN-SUMMARY-1" in latest["data"]["summary"]
    assert latest["data"]["summary_mode"] == "model"
    assert provider.summary_calls >= 1
    # 主请求不应再带被压缩掉的旧轨迹，但当前用户消息必须原样保留。
    run_requests = [
        request for request in provider.requests
        if any(m.role == "user" and str(m.content) == "NEXT-INSTRUCTION" for m in request.messages)
    ]
    assert run_requests
    run_request = run_requests[-1]
    contents = [str(m.content) for m in run_request.messages]
    assert all("OLD-TOOL-0-" not in content for content in contents)
    assert all("OLD-TOOL-4-" not in content for content in contents)
    assert any("OLD-TOOL-5-" in content for content in contents)
    assert any("OLD-TOOL-7-" in content for content in contents)
    assert any("<context-reminder>" in content and "REWRITTEN-SUMMARY-1" in content
               for content in contents)
    await runtime.shutdown()


async def _drain_compaction_events(queue) -> list[dict]:
    events: list[dict] = []
    while not queue.empty():
        event = queue.get_nowait()
        if str(event.get("type") or "").startswith("context.compact"):
            events.append(event)
    return events


@pytest.mark.asyncio
async def test_compaction_progress_is_transient_for_manual_and_auto_paths(
    tmp_path: Path,
):
    manual_dir = tmp_path / "manual"
    manual_dir.mkdir()
    provider = RewritingProvider()
    store, runtime = _runtime(manual_dir, provider)
    sid = store.create_session(title="manual-progress", workspace=str(manual_dir), mode="full")["id"]
    for n in range(4):
        _add_turn(store, sid, n)
    queue = runtime.bus.subscribe(sid)
    result = await runtime.compact_session(sid, "tiny")
    assert result["triggered"] and result["summary_source"] == "model"
    progress = await _drain_compaction_events(queue)
    assert [e["type"] for e in progress] == ["context.compacting", "context.compacted"], progress
    assert progress[0]["transient"] is True and "seq" not in progress[0]
    assert progress[0]["data"]["manual"] is True
    assert not progress[1].get("transient") and "seq" in progress[1]
    assert all(e["type"] != "context.compacting" for e in store.all_events(sid))
    await runtime.shutdown()

    auto_dir = tmp_path / "auto"
    auto_dir.mkdir()
    auto_provider = RewritingProvider()
    auto_store, auto_runtime = _runtime(auto_dir, auto_provider, limit=1_000)
    auto_sid = auto_store.create_session(
        title="auto-progress", workspace=str(auto_dir), mode="full",
    )["id"]
    for n in range(8):
        _add_turn(auto_store, auto_sid, n)
    auto_queue = auto_runtime.bus.subscribe(auto_sid)
    run = await auto_runtime.start_run(
        auto_sid, text="NEXT-INSTRUCTION", model="tiny", mode="full",
    )
    for _ in range(200):
        current = auto_store.get_run(run["run"]["id"])
        if current and current.get("status") in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(0.02)
    assert current is not None and current["status"] == "completed", current
    auto_progress = await _drain_compaction_events(auto_queue)
    assert [e["type"] for e in auto_progress] == [
        "context.compacted", "context.compacting", "context.compacted",
    ], auto_progress
    deterministic_id = auto_progress[0]["id"]
    assert auto_progress[1]["transient"] is True
    assert auto_progress[1]["data"]["manual"] is False
    assert auto_progress[1]["data"]["event_id"] == deterministic_id
    assert auto_progress[2]["data"]["refined_from"] == deterministic_id
    assert all(e["type"] != "context.compacting" for e in auto_store.all_events(auto_sid))
    await auto_runtime.shutdown()
