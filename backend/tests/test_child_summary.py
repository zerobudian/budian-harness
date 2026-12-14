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


@pytest.mark.asyncio
async def test_child_completion_keeps_parent_model(tmp_path: Path):
    """子代理完成不得改父会话的 model/effort（审计 P1）。

    修复前 `_notify_parent` 把子代理的 model 传给 `start_run`，而 `_launch_run_locked`
    会把它写回父会话行：父代理换过模型后，子代理一完成就被改回旧模型。
    """
    store, runtime, parent, child = _runtime(tmp_path)
    store.update_session(parent["id"], model="model-parent", effort="low")
    store.update_session(child["id"], model="model-child", effort="high")
    captured: dict[str, object] = {}

    async def fake_start(session_id, text, **kwargs):
        captured.update(kwargs)
        captured["session_id"] = session_id
        return {"run": {"id": "r"}}

    runtime.start_run = fake_start  # type: ignore[method-assign]
    await runtime._notify_parent(
        child_session=store.get_session(child["id"]) or child,
        final_text="子代理完成", usage={}, model="model-child", effort="high", mode="full",
    )

    assert captured["session_id"] == parent["id"]
    assert captured["model"] == "model-parent"
    assert captured["effort"] == "low"
    assert captured["mode"] == "full"  # 父会话自己没有 mode 时回退到原来的入参
    # 父会话行本身没有被改动
    row = store.get_session(parent["id"]) or {}
    assert row["model"] == "model-parent" and row["effort"] == "low"
