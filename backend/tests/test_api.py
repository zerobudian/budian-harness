from __future__ import annotations

import asyncio
import threading
import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import Chunk, MockProvider


def _events(client: TestClient, session_id: str) -> list[dict]:
    response = client.get(f"/api/sessions/{session_id}/events")
    assert response.status_code == 200
    return response.json()["events"]


def _wait_for(client: TestClient, session_id: str, event_type: str, timeout: float = 3.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for event in _events(client, session_id):
            if event["type"] == event_type:
                return event
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {event_type}")


def test_chat_roundtrip_is_persisted(client):
    session = client.post("/api/sessions", json={"title": "demo"}).json()
    assert session["id"].startswith("ses_")

    response = client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"text": "你好", "model": "deepseek-v4.1-flash", "effort": "high"},
    )
    assert response.status_code == 200
    run_id = response.json()["run"]["id"]

    completed = _wait_for(client, session["id"], "run.completed")
    assert completed["data"]["run_id"] == run_id

    events = _events(client, session["id"])
    types = [event["type"] for event in events]
    assert types[:3] == ["session.created", "user.message", "run.started"]
    assert "assistant.message" in types

    assistant = next(event for event in events if event["type"] == "assistant.message")
    assert "收到：你好" in assistant["data"]["text"]
    assert assistant["data"]["message_id"].startswith("msg_")

    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["messages"]
    assert messages == [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": assistant["data"]["text"]},
    ]

    context = _wait_for(client, session["id"], "context.updated")
    assert context["data"]["threshold"] == 0.85
    assert context["data"]["compaction_required"] is False


def test_message_sent_while_running_is_queued_and_then_sent(tmp_path):
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    # 0.15s/块：保证第二条在第一条 run 结束前被观察到为 queued；0.02s 时
    # run 常在 GET /queue 之前就完成，断言变成对机器速度的竞态。
    app = create_app(settings, provider=MockProvider(delay=0.15))
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={"title": "busy"}).json()
        first = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "第一条"})
        assert first.status_code == 200

        second = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "第二条"})
        assert second.status_code == 202
        assert second.json()["queued"] is True
        queued_id = second.json()["message"]["id"]

        queue = client.get(f"/api/sessions/{session['id']}/queue").json()["messages"]
        assert any(message["id"] == queued_id and message["status"] == "queued" for message in queue)

        deadline = time.monotonic() + 5
        events = []
        while time.monotonic() < deadline:
            events = _events(client, session["id"])
            if sum(1 for event in events if event["type"] == "run.completed") >= 2:
                break
            time.sleep(0.02)
        assert sum(1 for event in events if event["type"] == "run.completed") == 2
        user_texts = [
            event["data"]["text"] for event in events if event["type"] == "user.message"
        ]
        assert user_texts == ["第一条", "第二条"]


def test_cancel_keeps_partial_history(tmp_path):
    # 固定 sleep 在高负载机器上会输掉竞态（回复先跑完，取消变成 200 但状态 completed）。
    # 用一个卡在首段之后的 provider：先确认首段已落库，再取消，最后放行。
    started = threading.Event()
    released = threading.Event()

    class BlockingProvider(MockProvider):
        async def stream(self, request):
            yield Chunk(type="text", text="部分响应")
            # 流式 delta 是瞬态事件、assistant.message 要等 run 结束才落库，
            # 所以用 provider 自己发信号：runtime 已消费首段后测试才去取消。
            started.set()
            while not released.is_set():
                await asyncio.sleep(0.01)
            yield Chunk(type="done")

    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    app = create_app(settings, provider=BlockingProvider())
    try:
        with TestClient(app) as client:
            session = client.post("/api/sessions", json={"title": "cancel"}).json()
            response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "取消测试"})
            run_id = response.json()["run"]["id"]

            assert started.wait(3.0), "provider 没有开始输出"
            cancelled = client.post(f"/api/runs/{run_id}/cancel")
            released.set()
            assert cancelled.status_code == 200
            assert cancelled.json()["run"]["status"] == "cancelled"

            events = _events(client, session["id"])
            assert any(event["type"] == "run.cancelled" for event in events)
            interrupted = [event for event in events if event["type"] == "assistant.message"]
            assert interrupted and interrupted[0]["data"].get("interrupted") is True
    finally:
        released.set()


def test_models_and_health_are_available(client):
    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert health["provider"] == "mock"

    models = client.get("/api/models").json()
    assert models["source"] == "preset"
    assert len(models["models"]) == 7


def test_deepseek_provider_uses_its_own_catalog(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        provider="deepseek",
        deepseek_api_key=None,
        serve_ui=False,
    )
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["provider"] == "deepseek"
        assert health["api_key_configured"] is False

        payload = client.get("/api/models").json()
        assert payload["source"] == "preset"
        assert [model["id"] for model in payload["models"]] == ["deepseek-flash"]
        assert payload["models"][0]["context"] == 1_048_576


def test_unknown_session_returns_404(client):
    assert client.get("/api/sessions/ses_missing/events").status_code == 404
    assert client.post("/api/sessions/ses_missing/messages", json={"text": "x"}).status_code == 404


def test_economy_context_caps_effective_context_per_model(tmp_path):
    settings = Settings(data_dir=tmp_path, provider="router", serve_ui=False)
    app = create_app(settings)

    def provider_body(economy: bool) -> dict:
        return {
            "name": "Economy",
            "protocol": "openai-chat",
            "base_url": "https://api.example.com",
            "models": [
                {
                    "id": "eco-big",
                    "name": "Big window",
                    "context": 1_000_000,
                    "output": 64_000,
                    "efforts": ["high"],
                    "default_effort": "high",
                    "economy_context": economy,
                },
                {
                    "id": "eco-small",
                    "name": "Small window",
                    "context": 300_000,
                    "output": 32_000,
                    "efforts": ["high"],
                    "default_effort": "high",
                    "economy_context": economy,
                },
            ],
        }

    with TestClient(app) as client:
        saved = client.put("/api/providers/eco", json=provider_body(False))
        assert saved.status_code == 200, saved.text
        saved_models = {item["id"]: item for item in saved.json()["models"]}
        assert saved_models["eco-big"]["economy_context"] is False
        # 供应商接口保存原始上限，前端切换开关时不丢原值。
        assert saved_models["eco-big"]["context"] == 1_000_000

        models = {item["id"]: item for item in client.get("/api/models").json()["models"]}
        assert models["eco-big"]["context"] == 1_000_000
        assert models["eco-big"]["context_original"] == 1_000_000
        assert models["eco-big"]["economy_context"] is False
        assert models["eco-small"]["context"] == 300_000
        assert app.state.runtime.model_contexts["eco-big"] == 1_000_000

        assert client.put("/api/providers/eco", json=provider_body(True)).status_code == 200
        saved_models = {
            item["id"]: item
            for item in client.get("/api/providers").json()["providers"][-1]["models"]
        }
        assert saved_models["eco-big"]["economy_context"] is True
        assert saved_models["eco-big"]["context"] == 1_000_000

        models = {item["id"]: item for item in client.get("/api/models").json()["models"]}
        assert models["eco-big"]["context"] == 384_000
        assert models["eco-big"]["context_original"] == 1_000_000
        assert models["eco-big"]["economy_context"] is True
        # 原本低于 384K 的模型不抬高。
        assert models["eco-small"]["context"] == 300_000
        assert models["eco-small"]["context_original"] == 300_000
        assert models["eco-small"]["economy_context"] is True
        assert app.state.runtime.model_contexts["eco-big"] == 384_000
        assert app.state.runtime.model_contexts["eco-small"] == 300_000
