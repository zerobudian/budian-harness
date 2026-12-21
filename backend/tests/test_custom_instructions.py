"""PRD §8：设置里的「自定义指令」必须真的生效（此前只是前端草稿）。"""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime
from budian_harness.settings_store import load_basic_settings, save_basic_settings
from budian_harness.store import EventStore


class Capture:
    name = "capture"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")


def test_basic_settings_round_trip(tmp_path):
    data = tmp_path / "data"
    assert load_basic_settings(data)["custom_instructions"] == ""
    save_basic_settings(data, {"custom_instructions": "回答尽量短"})
    assert load_basic_settings(data)["custom_instructions"] == "回答尽量短"
    # 越界内容被截断而不是报错
    save_basic_settings(data, {"custom_instructions": "x" * 9000})
    assert len(load_basic_settings(data)["custom_instructions"]) == 8000


def test_api_and_system_prompt_end_to_end(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    provider = Capture()
    with TestClient(create_app(settings, provider=provider)) as client:
        put = client.put("/api/settings/basic", json={"custom_instructions": "永远先读代码再改"})
        assert put.status_code == 200, put.text
        assert client.get("/api/settings/basic").json()["custom_instructions"] == "永远先读代码再改"
        sid = client.post("/api/sessions", json={"title": "instr", "mode": "full"}).json()["id"]
        assert client.post(f"/api/sessions/{sid}/messages", json={"text": "你好"}).status_code == 200
        deadline = __import__("time").monotonic() + 5
        while not provider.requests and __import__("time").monotonic() < deadline:
            __import__("time").sleep(0.02)
        system = provider.requests[0].messages[0].content
        assert "User custom instructions" in system and "永远先读代码再改" in system


def test_custom_instructions_reach_child_agents_too(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    save_basic_settings(settings.data_dir, {"custom_instructions": "子代理也要遵守"})
    provider = Capture()
    store = EventStore(settings.db_path)
    runtime = Runtime(store, provider, settings, default_model="m", model_contexts={"m": 100_000})
    sid = store.create_session(title="parent", workspace=str(tmp_path), mode="full")["id"]

    async def main():
        try:
            child_ids = []
            for index in range(2):
                record = await runtime.spawn_agent(
                    sid, name=f"w{index}", description="d", prompt="p", permission="read-only",
                )
                child_ids.append(record["agent_id"])
            deadline = asyncio.get_running_loop().time() + 5
            while asyncio.get_running_loop().time() < deadline:
                if all(
                    any(r.session_id == child_id for r in provider.requests)
                    and any(e["type"] == "run.completed" for e in store.all_events(child_id))
                    for child_id in child_ids
                ):
                    break
                await asyncio.sleep(0.01)
            for child_id in child_ids:
                requests = [r for r in provider.requests if r.session_id == child_id]
                assert requests, f"子代理 {child_id} 未调用到 provider"
                system = next(
                    str(m.content) for m in requests[0].messages if m.role == "system"
                )
                assert "User custom instructions" in system
                assert "子代理也要遵守" in system
        finally:
            await runtime.shutdown()

    asyncio.run(main())
