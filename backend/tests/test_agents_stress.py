from __future__ import annotations

import asyncio
import time

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class _GatedProvider:
    """所有子代理的流都卡在同一个闸门上，杜绝时序导致的“已完成”竞态。"""

    name = "gated"

    def __init__(self):
        self.release = asyncio.Event()
        self.started = 0

    async def stream(self, request):
        self.started += 1
        yield Chunk(type="text", text="ok")
        await self.release.wait()
        yield Chunk(type="done")


@pytest.mark.asyncio
async def test_eight_concurrent_children_and_ninth_rejected(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    provider = _GatedProvider()
    runtime = Runtime(
        store,
        provider,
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

        deadline = time.monotonic() + 5
        while provider.started < 8 and time.monotonic() < deadline:
            await asyncio.sleep(0)
        assert provider.started == 8, "8 个子代理的模型流都应处于运行中"

        with pytest.raises(RuntimeError) as caught:
            await runtime.spawn_agent(
                parent["id"],
                name="worker-8",
                description="stress",
                prompt="task 8",
                permission="read-only",
            )
        assert "8" in str(caught.value)

        # 只有显式放行，8 个子代理才可能完成；此前第 9 个必须一直被拒绝。
        provider.release.set()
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
