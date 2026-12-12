from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp: Path):
    store = EventStore(tmp / "h.sqlite3")
    runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp, provider="mock", serve_ui=False),
                      default_model="m", model_contexts={"m": 100_000})
    parent = store.create_session(title="p", workspace=str(tmp), mode="full")
    child = store.create_session(title="c", workspace=str(tmp), mode="full",
                                 parent_session_id=parent["id"], agent_name="worker")
    return store, runtime, parent, child


@pytest.mark.asyncio
async def test_long_child_output_is_summarized_with_event_pointer(tmp_path: Path):
    store, runtime, parent, child = _runtime(tmp_path)
    captured: list[str] = []

    async def fake_start(session_id, text, **kwargs):
        captured.append(text)
        return {"run": {"id": "r"}}

    runtime.start_run = fake_start  # type: ignore[method-assign]
    await runtime._notify_parent(
        child_session=child, final_text="x" * 5000, usage={}, model="m",
        effort="high", mode="full",
    )
    text = captured[-1]
    assert len(text) < 4600
    assert "已截断" in text and "read_history" in text
    events = store.events_of_type(parent["id"], "agent.completed")
    assert events and events[0]["id"] in text


@pytest.mark.asyncio
async def test_short_child_output_is_passed_through(tmp_path: Path):
    store, runtime, parent, child = _runtime(tmp_path)
    captured: list[str] = []

    async def fake_start(session_id, text, **kwargs):
        captured.append(text)
        return {"run": {"id": "r"}}

    runtime.start_run = fake_start  # type: ignore[method-assign]
    await runtime._notify_parent(
        child_session=child, final_text="短结论", usage={}, model="m",
        effort="high", mode="full",
    )
    assert "短结论" in captured[-1] and "已截断" not in captured[-1]
