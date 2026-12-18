from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.settings_store import MemorySecretStore


class AgentProvider:
    name = "agent-user-api"

    async def stream(self, request: ChatRequest):
        # 末尾合成的 <context-reminder> 不是对话内容；脚本按最后一条真实消息走。
        last = next(
            (
                m for m in reversed(request.messages)
                if not (
                    m.role == "user"
                    and isinstance(m.content, str)
                    and "<context-reminder>" in m.content
                )
            ),
            None,
        )
        content = last.content if last is not None and isinstance(last.content, str) else ""
        if content == "派出子代理":
            yield Chunk(type="tool_call", tool_call={
                "index": 0, "id": "call_spawn", "type": "function",
                "function": {
                    "name": "spawn_agent",
                    "arguments": json.dumps({
                        "name": "worker",
                        "description": "用户 API 测试",
                        "prompt": "子任务：完成",
                        "permission": "read-only",
                    }),
                },
            })
        elif "用户插话" in content:
            yield Chunk(type="text", text="子代理收到用户消息")
        elif "子任务：完成" in content:
            # 留出用户消息注入窗口
            await asyncio.sleep(1.5)
            yield Chunk(type="text", text="子代理完成")
        else:
            yield Chunk(type="text", text="主代理完成")
        yield Chunk(type="usage", usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2})
        yield Chunk(type="done")


def _wait(client: TestClient, sid: str, expect: str) -> list[dict[str, Any]]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        events = client.get(f"/api/sessions/{sid}/events").json()["events"]
        if any(e["type"] == expect for e in events):
            return events
        time.sleep(0.01)
    raise AssertionError(f"event {expect} never arrived")


def _app(tmp_path, provider) -> TestClient:
    app = create_app(
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False, retry_attempts=1, retry_delay=0),
        provider=provider,
        secrets=MemorySecretStore(),
    )
    return TestClient(app)


def test_user_message_wakes_and_kill_ends_agent(tmp_path):
    with _app(tmp_path, AgentProvider()) as client:
        session = client.post("/api/sessions", json={
            "title": "parent", "workspace": str(tmp_path), "mode": "full",
        }).json()
        sid = session["id"]
        client.post(f"/api/sessions/{sid}/messages", json={"text": "派出子代理"})
        events = _wait(client, sid, "agent.completed")
        child = next(e["data"]["agent_id"] for e in events if e["type"] == "agent.spawned")

        # 已完成的子代理不能再收消息 → 409
        blocked = client.post(f"/api/sessions/{sid}/agents/{child}/message", json={"text": "hi"})
        assert blocked.status_code == 409

        # 已完成的代理不可被重新标为 killed。
        killed = client.post(f"/api/sessions/{sid}/agents/{child}/kill")
        assert killed.status_code == 409
        assert not any(e["type"] == "agent.killed" for e in client.get(f"/api/sessions/{sid}/events").json()["events"])


def test_user_message_to_running_agent_is_injected(tmp_path):
    with _app(tmp_path, AgentProvider()) as client:
        session = client.post("/api/sessions", json={
            "title": "parent2", "workspace": str(tmp_path), "mode": "full",
        }).json()
        sid = session["id"]
        client.post(f"/api/sessions/{sid}/messages", json={"text": "派出子代理"})
        events = _wait(client, sid, "agent.spawned")
        child = next(e["data"]["agent_id"] for e in events if e["type"] == "agent.spawned")

        sent = client.post(f"/api/sessions/{sid}/agents/{child}/message", json={"text": "用户插话：继续"})
        assert sent.status_code == 200
        assert sent.json()["target"] == child

        child_events = _wait(client, child, "run.completed")
        assert any(
            "用户插话" in e["data"].get("text", "")
            for e in child_events if e["type"] == "user.message"
        )
        assert any(
            "子代理收到用户消息" in e["data"].get("text", "")
            for e in child_events if e["type"] == "assistant.message"
        )

        missing = client.post(f"/api/sessions/{sid}/agents/ses_missing/message", json={"text": "x"})
        assert missing.status_code == 404
        empty = client.post(f"/api/sessions/{sid}/agents/{child}/message", json={"text": "  "})
        assert empty.status_code == 400
