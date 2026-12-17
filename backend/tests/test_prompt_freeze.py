from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


class Capture:
    name = "capture"

    def __init__(self):
        self.requests = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


class FakeSkills:
    def __init__(self):
        self.items = [{"name": "alpha", "description": "first"}]

    def list_skills(self):
        return list(self.items)


@pytest.mark.asyncio
async def test_skill_changes_only_notify_until_rebuild(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    provider = Capture()
    skills = FakeSkills()
    runtime = Runtime(store, provider, Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      default_model="m", model_contexts={"m": 100_000}, skill_manager=skills)
    sid = store.create_session(title="t", workspace=str(tmp_path), mode="full")["id"]

    async def drive(text):
        run = await runtime.start_run(sid, text=text, model="m", effort="high", mode="full")
        await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=10)

    try:
        await drive("第一轮")
        first_system = provider.requests[0].messages[0].content
        assert "alpha" in first_system

        skills.items = [{"name": "alpha", "description": "first"},
                        {"name": "beta", "description": "second"}]
        await drive("第二轮")
        system2 = provider.requests[1].messages[0].content
        reminder2 = provider.requests[1].messages[-1].content
        assert system2 == first_system, "system prompt must stay frozen"
        assert "beta" not in system2
        assert "## Tool index changed" in reminder2 and "beta" in reminder2

        runtime._rebuild_pending.add(sid)
        await drive("第三轮")
        system3 = provider.requests[2].messages[0].content
        assert "beta" in system3 and system3 != first_system
    finally:
        await runtime.shutdown()
