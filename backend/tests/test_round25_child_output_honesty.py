from __future__ import annotations

import random
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _runtime(tmp: Path):
    store = EventStore(tmp / "h.sqlite3")
    runtime = Runtime(
        store,
        MockProvider(),
        Settings(data_dir=tmp, provider="mock", serve_ui=False),
        default_model="m",
        model_contexts={"m": 100_000},
    )
    parent = store.create_session(title="p", workspace=str(tmp), mode="full")
    child = store.create_session(
        title="c",
        workspace=str(tmp),
        mode="full",
        parent_session_id=parent["id"],
        agent_name="worker",
    )
    return store, runtime, parent, child


async def _notify(runtime, child, final_text: str) -> str:
    captured: list[str] = []

    async def fake_start(session_id, text, **kwargs):
        captured.append(text)
        return {"run": {"id": "r"}}

    runtime.start_run = fake_start  # type: ignore[method-assign]
    await runtime._notify_parent(
        child_session=child,
        final_text=final_text,
        usage={},
        model="m",
        effort="high",
    )
    return captured[-1]


@pytest.mark.asyncio
async def test_event_stores_full_text_when_under_20k(tmp_path: Path):
    store, runtime, parent, child = _runtime(tmp_path)
    final_text = "x" * 5_000
    message = await _notify(runtime, child, final_text)
    event = store.events_of_type(parent["id"], "agent.completed")[0]
    assert event["data"]["output"] == final_text
    assert event["data"]["output_chars"] == 5_000
    assert event["data"]["output_truncated"] is False
    assert "完整内容见事件" in message
    assert event["id"] in message


@pytest.mark.asyncio
async def test_event_truncation_is_reported_honestly(tmp_path: Path):
    store, runtime, parent, child = _runtime(tmp_path)
    final_text = "y" * 25_000
    message = await _notify(runtime, child, final_text)
    event = store.events_of_type(parent["id"], "agent.completed")[0]
    data = event["data"]
    assert data["output"] == final_text[:20_000]
    assert data["output_chars"] == 25_000
    assert data["output_truncated"] is True
    assert "完整输出共 25000 字符" in message
    assert "仅保存前 20000 字符" in message
    assert "完整内容见事件" not in message
    assert event["id"] in message


@pytest.mark.asyncio
async def test_random_output_lengths_preserve_honesty_invariant(tmp_path: Path):
    store, runtime, parent, child = _runtime(tmp_path)
    rng = random.Random(20261222)
    lengths = [0, 1, 4_000, 4_001, 19_999, 20_000, 20_001, 25_000, 60_000]
    lengths += [rng.randrange(0, 70_000) for _ in range(8)]
    for length in lengths:
        final_text = f"{length}:" + "z" * max(0, length - len(f"{length}:"))
        final_text = final_text[:length]
        message = await _notify(runtime, child, final_text)
        event = store.events_of_type(parent["id"], "agent.completed")[0]
        data = event["data"]
        assert data["output"] == final_text[:20_000], length
        assert data["output_chars"] == length, length
        assert data["output_truncated"] is (length > 20_000), length
        if length > 20_000:
            assert "完整内容见事件" not in message, length
            assert f"仅保存前 20000 字符" in message, length
        elif length > 4_000:
            assert "完整内容见事件" in message, length
        else:
            assert "已截断" not in message, length
