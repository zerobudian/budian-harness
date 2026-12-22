from __future__ import annotations

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path) -> tuple[Runtime, EventStore, str]:
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(
        title="slash-extra", workspace=str(tmp_path), mode="full", model="tiny",
    )["id"]
    runtime = Runtime(
        store,
        MockProvider(),
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
        default_model="tiny",
        model_contexts={"tiny": 1_000, "large-model": 8_000},
    )
    return runtime, store, session_id


@pytest.mark.asyncio
async def test_model_command_error_lists_available_models(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    try:
        with pytest.raises(ValueError) as raised:
            await runtime.start_run(session_id, text="/model missing-model")
    finally:
        await runtime.shutdown()

    detail = str(raised.value)
    assert "找不到模型" in detail
    assert "可用模型" in detail
    assert "tiny" in detail
    assert "large-model" in detail
    # Validation happens before any run/user turn/session mutation.
    assert store.get_session(session_id)["model"] == "tiny"
    assert [event["type"] for event in store.all_events(session_id)] == ["session.created"]
    assert store.session_runs(session_id) == []
    assert store.provider_messages(session_id) == []


@pytest.mark.asyncio
async def test_context_command_reports_used_limit_percent_threshold_and_cache(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    store.append_event(session_id, "context.updated", {
        "model": "large-model",
        "used_tokens": 372_000,
        "context_limit": 1_000_000,
        "percent": 0.372,
        "threshold": 0.75,
        "cached_tokens": 334_800,
        "cache_hit_rate": 0.9,
    })
    try:
        await runtime.start_run(session_id, text="/context")
    finally:
        await runtime.shutdown()

    notes = [
        event for event in store.all_events(session_id)
        if event["type"] == "user.message" and event["data"].get("command_result") == "context"
    ]
    assert len(notes) == 1
    text = notes[0]["data"]["text"]
    assert "模型：large-model" in text
    assert "已用 / 上限：372K / 1M（37.2%）" in text
    assert "压缩阈值：75%" in text
    assert "缓存命中：90%" in text
    # The note is visible to the UI but not a model-visible turn, and /context
    # must not invent usage or a second context event.
    assert store.provider_messages(session_id) == []
    assert sum(
        1 for event in store.all_events(session_id) if event["type"] == "context.updated"
    ) == 1


@pytest.mark.asyncio
async def test_model_command_switch_is_not_announced_twice_on_next_run(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    try:
        await runtime.start_run(session_id, text="/model large-model")
        result = await runtime.start_run(session_id, text="hello")
        run_id = result["run"]["id"]
        await asyncio_wait(runtime, run_id)
    finally:
        await runtime.shutdown()

    changes = [
        event for event in store.all_events(session_id)
        if event["type"] == "session.model.changed"
    ]
    assert len(changes) == 1
    assert changes[0]["data"] == {"from": "tiny", "to": "large-model"}
    messages = store.provider_messages(session_id)
    assert any("hello" in str(message.get("content", "")) for message in messages)
    assert not any(
        marker in str(message.get("content", ""))
        for message in messages
        for marker in ("/model", "模型已切换")
    )


async def asyncio_wait(runtime: Runtime, run_id: str) -> None:
    import asyncio

    task = runtime._tasks.get(run_id)
    if task is not None:
        await asyncio.wait_for(task, timeout=10)
