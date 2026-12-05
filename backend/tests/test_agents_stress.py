from __future__ import annotations

import asyncio
import time

import pytest

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


@pytest.mark.asyncio
async def test_eight_concurrent_children_and_ninth_rejected(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    runtime = Runtime(
        store,
        MockProvider(delay=0.15),
        settings,
        default_model="mock-model",
        model_contexts={"mock-model": 1_000_000},
    )
    parent = store.create_session(
        title="parent", workspace=str(tmp_path), mode="full",
    )
    try:
        for index in range(8):
            record = await runtime.spawn_agent(
                parent["id"],
                name=f"worker-{index}",
                description="stress",
                prompt=f"task {index}",
                permission="read-only",
            )
            assert record["status"] == "running"

        with pytest.raises(RuntimeError) as caught:
            await runtime.spawn_agent(
                parent["id"],
                name="worker-8",
                description="stress",
                prompt="task 8",
                permission="read-only",
            )
        assert "8" in str(caught.value)

        deadline = time.monotonic() + 10
        children = []
        while time.monotonic() < deadline:
            children = store.list_children(parent["id"])
            if len(children) == 8 and all(
                child.get("agent_status") == "completed" for child in children
            ):
                break
            await asyncio.sleep(0.05)
        else:
            raise AssertionError("children did not complete in time")

        assert len(children) == 8
        assert store.count_active_children(parent["id"]) == 0
        for child in children:
            assert child["agent_status"] == "completed"
            assert any(
                event["type"] == "run.completed"
                for event in store.all_events(child["id"])
            )
        completed_events = [
            event for event in store.all_events(parent["id"])
            if event["type"] == "agent.completed"
        ]
        assert len(completed_events) == 8
    finally:
        await runtime.shutdown()
