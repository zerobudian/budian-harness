from __future__ import annotations

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp_path) -> tuple[Runtime, EventStore, str]:
    store = EventStore(tmp_path / "harness.sqlite3")
    session_id = store.create_session(
        title="slash", workspace=str(tmp_path), mode="full", model="tiny",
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
async def test_model_command_switches_and_announces(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    try:
        await runtime.start_run(session_id, text="/model large-model")
    finally:
        await runtime.shutdown()

    assert store.get_session(session_id)["model"] == "large-model"
    events = store.all_events(session_id)
    changed = [event for event in events if event["type"] == "session.model.changed"]
    assert changed and changed[0]["data"]["to"] == "large-model"
    note = [event for event in events if event["type"] == "user.message"]
    assert note and note[0]["data"].get("command_result") == "model"
    assert "模型已切换" in note[0]["data"]["text"]
    assert any(event["type"] == "run.completed" for event in events)
    # The command note is not a model-visible user turn.
    assert store.provider_messages(session_id) == []


@pytest.mark.asyncio
async def test_model_command_rejects_unknown_model_without_side_effects(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    try:
        with pytest.raises(ValueError, match="找不到模型"):
            await runtime.start_run(session_id, text="/model nope")
    finally:
        await runtime.shutdown()

    assert store.get_session(session_id)["model"] == "tiny"
    types = [event["type"] for event in store.all_events(session_id)]
    assert types == ["session.created"]
    assert store.session_runs(session_id) == []


@pytest.mark.asyncio
async def test_model_command_accepts_index(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    try:
        await runtime.start_run(session_id, text="/model 2")
    finally:
        await runtime.shutdown()

    assert store.get_session(session_id)["model"] == "large-model"


@pytest.mark.asyncio
async def test_context_command_reports_usage(tmp_path):
    runtime, store, session_id = _runtime(tmp_path)
    try:
        await runtime.start_run(session_id, text="/context")
    finally:
        await runtime.shutdown()

    note = [event for event in store.all_events(session_id) if event["type"] == "user.message"]
    text = note[0]["data"]["text"]
    assert "上下文" in text
    assert "tiny" in text
    assert store.provider_messages(session_id) == []
