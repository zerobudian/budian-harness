from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.mock import MockProvider
from budian_harness.settings_store import MemorySecretStore


class ScriptedProvider:
    name = "scripted"

    def __init__(self, scripts):
        self.scripts = scripts
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.scripts) - 1)
        for kind, value in self.scripts[index]:
            if kind == "text":
                yield Chunk(type="text", text=value)
            elif kind == "tool":
                yield Chunk(type="tool_call", tool_call=value)
        yield Chunk(type="done")


def _tool_call(name: str, arguments: dict[str, Any], call_id: str = "call_1"):
    return ("tool", {
        "index": 0,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    })


def _client(tmp_path: Path, *, provider=None, secrets=None) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    return TestClient(create_app(
        settings,
        provider=provider or MockProvider(),
        secrets=secrets if secrets is not None else MemorySecretStore(),
    ))


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait_for(client: TestClient, session_id: str, event_type: str, timeout: float = 4.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for event in _events(client, session_id):
            if event["type"] == event_type:
                return event
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {event_type}")


def test_provider_api_crud_and_secret_isolation(tmp_path):
    secrets = MemorySecretStore()
    with _client(tmp_path, secrets=secrets) as client:
        providers = client.get("/api/providers").json()["providers"]
        assert {item["id"] for item in providers} == {"deepseek", "opencode-go"}

        body = {
            "name": "Custom",
            "protocol": "openai-chat",
            "base_url": "https://api.example.com",
            "models": [{
                "id": "custom-model",
                "name": "Custom Model",
                "context": 128000,
                "output": 4096,
                "image": True,
                "native_search": False,
                "efforts": ["low", "high", "max"],
                "default_effort": "high",
            }],
            "api_key": "sk-test-secret",
        }
        response = client.put("/api/providers/custom", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["api_key_configured"] is True
        assert "sk-test-secret" not in (tmp_path / "data" / "settings.json").read_text()
        assert secrets.get("custom") == "sk-test-secret"

        revealed = client.get("/api/providers/custom/key").json()
        assert revealed["api_key"] == "sk-test-secret"

        disabled = client.patch("/api/providers/custom/enabled", json={"enabled": False})
        assert disabled.status_code == 200
        assert disabled.json()["enabled"] is False

        assert client.delete("/api/providers/custom").status_code == 200
        assert secrets.get("custom") is None

        too_many = dict(body)
        too_many["models"] = [
            {**body["models"][0], "id": f"m{index}"} for index in range(21)
        ]
        assert client.put("/api/providers/custom2", json=too_many).status_code == 400


def test_skill_api_install_list_get_delete(tmp_path):
    with _client(tmp_path) as client:
        content = "---\nname: test-skill\ndescription: A test skill\n---\n\nDo useful things.\n"
        response = client.post(
            "/api/skills",
            files={"file": ("SKILL.md", content, "text/markdown")},
        )
        assert response.status_code == 200, response.text
        assert response.json()["name"] == "test-skill"

        listing = client.get("/api/skills").json()["skills"]
        assert [item["name"] for item in listing] == ["test-skill"]

        detail = client.get("/api/skills/test-skill").json()
        assert "Do useful things." in detail["content"]

        assert client.delete("/api/skills/test-skill").status_code == 200
        assert client.get("/api/skills/test-skill").status_code == 404


def test_manual_compaction_endpoint_keeps_original_history(tmp_path):
    with _client(tmp_path) as client:
        session = client.post("/api/sessions", json={"title": "compact"}).json()
        store = client.app.state.store
        for index in range(5):
            store.append_event(session["id"], "user.message", {"text": f"问题 {index}"})
            store.append_event(session["id"], "assistant.message", {"text": f"回答 {index}"})
            store.append_event(session["id"], "tool.result", {
                "tool_call_id": f"call_{index}", "content": "x" * 1000,
            })
        before = len(store.all_events(session["id"]))
        response = client.post(f"/api/sessions/{session['id']}/compact")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert "before_tokens" in payload and "after_tokens" in payload
        after = store.all_events(session["id"])
        assert len(after) == before + 1
        assert after[-1]["type"] == "context.compacted"
        assert any(event["type"] == "user.message" for event in after)


def test_question_api_roundtrip(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("ask_user", {
            "questions": [{
                "question": "选哪个方案？",
                "options": [{"label": "A", "description": "方案 A"}, {"label": "B"}],
                "allow_custom": True,
            }],
        })],
        [("text", "已收到选择。")],
    ])
    with _client(tmp_path, provider=provider) as client:
        session = client.post("/api/sessions", json={
            "title": "ask", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "问我"})
        asked = _wait_for(client, session["id"], "question.asked")
        question_id = asked["data"]["question_id"]
        assert asked["data"]["questions"][0]["id"] == "q1"

        pending = client.get("/api/questions").json()["questions"]
        assert pending and pending[0]["question_id"] == question_id

        answer = client.post(
            f"/api/questions/{question_id}/answer",
            json={"answers": [{"question_id": "q1", "choice": "A"}]},
        )
        assert answer.status_code == 200
        _wait_for(client, session["id"], "run.completed")

        result = next(
            event for event in _events(client, session["id"])
            if event["type"] == "tool.result"
        )
        assert "A" in result["data"]["content"]
        assert "timeout" not in result["data"]["content"]


def test_image_message_is_encoded_for_the_model(tmp_path):
    import base64
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2n9sAAAAASUVORK5CYII="
    )
    provider = ScriptedProvider([[("text", "已看图。")]])
    with _client(tmp_path, provider=provider) as client:
        uploads = tmp_path / "data" / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        image_path = uploads / "pixel.png"
        image_path.write_bytes(png)
        session = client.post("/api/sessions", json={
            "title": "image", "workspace": str(tmp_path), "mode": "full",
        }).json()
        response = client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"text": "这是什么？", "images": [str(image_path)]},
        )
        assert response.status_code == 200, response.text
        _wait_for(client, session["id"], "run.completed")

        user_message = next(
            message for message in provider.requests[0].messages if message.role == "user"
        )
        assert isinstance(user_message.content, list)
        assert user_message.content[0]["type"] == "text"
        assert user_message.content[1]["type"] == "image_url"
        assert user_message.content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_skill_is_injected_and_readable_by_agent(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("read_skill", {"name": "test-skill"})],
        [("text", "已读取 Skill。")],
    ])
    with _client(tmp_path, provider=provider) as client:
        content = "---\nname: test-skill\ndescription: A test skill\n---\n\nDo useful things.\n"
        installed = client.post(
            "/api/skills",
            files={"file": ("SKILL.md", content, "text/markdown")},
        )
        assert installed.status_code == 200

        session = client.post("/api/sessions", json={
            "title": "skill", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "使用 skill"})
        _wait_for(client, session["id"], "run.completed")

        system = next(
            message for message in provider.requests[0].messages
            if message.role == "system"
        )
        assert "test-skill" in system.content
        result = next(
            event for event in _events(client, session["id"])
            if event["type"] == "tool.result"
        )
        assert "Do useful things." in result["data"]["content"]


def test_router_mode_uses_saved_providers_and_reports_missing_key(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="router",
        serve_ui=False,
    )
    app = create_app(settings, secrets=MemorySecretStore())
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["provider"] == "router"
        assert health["api_key_configured"] is False

        payload = client.get("/api/models").json()
        assert payload["source"] == "settings"
        ids = [model["id"] for model in payload["models"]]
        assert "deepseek-flash" in ids
        assert "kimi-k3.1-pro" in ids
        assert "minimax-m4" in ids
        assert "glm-5.4" not in ids

        session = client.post("/api/sessions", json={
            "title": "router", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "测试路由"})
        failed = _wait_for(client, session["id"], "run.failed")
        assert "无法解析模型供应商" in failed["data"]["error"]


def test_slash_commands_plan_goal_compact(tmp_path):
    provider = ScriptedProvider([[("text", "ok")], [("text", "ok")]])
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    app = create_app(settings, provider=provider, secrets=MemorySecretStore())
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "commands", "workspace": str(tmp_path), "mode": "full",
        }).json()

        plan = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "/plan 设计缓存层"})
        assert plan.status_code == 200
        _wait_for(client, session["id"], "run.completed")
        # 计划模式标记进入末尾合成的 <context-reminder>（前缀缓存友好）。
        reminder = next(
            message for message in provider.requests[0].messages
            if message.role == "user" and "<context-reminder>" in str(message.content)
        )
        assert "[计划模式]" in reminder.content
        user_message = next(
            message for message in provider.requests[0].messages
            if message.role == "user"
            and "设计缓存层" in str(message.content)
            and "<context-reminder>" not in str(message.content)
        )
        assert user_message is not reminder

        goal = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "/goal 完成交付"})
        assert goal.status_code == 200
        _wait_for(client, session["id"], "run.completed")
        goal_event = next(
            event for event in _events(client, session["id"])
            if event["type"] == "goal.updated"
        )
        assert goal_event["data"]["status"] == "active"
        assert goal_event["data"]["text"] == "完成交付"

        before = len(provider.requests)
        compact = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "/compact"})
        assert compact.status_code == 200
        _wait_for(client, session["id"], "run.completed")
        assert len(provider.requests) == before + 1
        assert any(
            "You maintain the compaction summary for Budian Harness" in str(message.content)
            for message in provider.requests[-1].messages
        )
        assert any(
            event["type"] == "context.compacted"
            for event in _events(client, session["id"])
        )

        empty_goal = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "/goal"})
        assert empty_goal.status_code == 400


def test_question_answer_injects_at_next_tool_round(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("ask_user", {
            "questions": [{"question": "继续吗？", "options": [{"label": "A"}, {"label": "B"}]}],
        })],
        [("text", "我先继续工作。")],
        [("text", "收到回答。")],
    ])
    with _client(tmp_path, provider=provider) as client:
        session = client.post("/api/sessions", json={
            "title": "inject", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "问我"})
        asked = _wait_for(client, session["id"], "question.asked")
        question_id = asked["data"]["question_id"]

        answer = client.post(
            f"/api/questions/{question_id}/answer",
            json={"answers": [{"question_id": "q1", "choice": "A"}]},
        )
        assert answer.status_code == 200
        assert answer.json()["delivery"] in {"queued", "woken"}

        deadline = time.monotonic() + 5
        injection = None
        while time.monotonic() < deadline:
            injection = next(
                (event for event in _events(client, session["id"])
                 if event["type"] == "user.message" and event["data"].get("injection")),
                None,
            )
            if injection:
                break
            time.sleep(0.02)
        assert injection is not None
        assert "[User answered question" in injection["data"]["text"]
        assert any(
            "[User answered question" in str(message.content)
            for request in provider.requests
            for message in request.messages
        )


def test_question_api_unknown_returns_404(tmp_path):
    with _client(tmp_path) as client:
        response = client.post(
            "/api/questions/q_missing/answer",
            json={"answers": [{"question_id": "q1", "choice": "A"}]},
        )
        assert response.status_code == 404
