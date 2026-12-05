from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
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


def _tool(name: str, args: dict, call_id: str, index: int = 0):
    return ("tool", {
        "index": index,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
    })


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client: TestClient, session_id: str, predicate, timeout: float = 6.0) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        if predicate(events):
            return events
        time.sleep(0.02)
    raise AssertionError("timed out waiting for goal condition")


def test_active_goal_auto_continues_until_completed(tmp_path):
    provider = ScriptedProvider([
        [
            _tool("set_goal", {"text": "完成交付"}, "call_1", 0),
            _tool("start_goal", {}, "call_2", 1),
        ],
        [("text", "目标已开始。")],
        [
            _tool("complete_goal", {}, "call_3", 0),
            _tool("complete_goal", {}, "call_4", 1),
        ],
        [("text", "目标已完成。")],
    ])
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=True,
        max_goal_continuations=5,
    )
    app = create_app(settings, provider=provider, secrets=MemorySecretStore())
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "goal", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "开始目标"})

        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "goal.updated"
            and event["data"].get("status") == "completed"
            for event in items
        ))
        assert any(
            event["type"] == "goal.continued" for event in events
        )
        synthetic = [
            event for event in events
            if event["type"] == "user.message" and event["data"].get("synthetic")
        ]
        assert synthetic and synthetic[0]["data"].get("goal_continuation") is True
        assert len(provider.requests) == 4
        assert not any(event["type"] == "goal.continuation.stopped" for event in events)


def test_goal_continuation_stops_at_limit(tmp_path):
    provider = ScriptedProvider([
        [
            _tool("set_goal", {"text": "永远不结束"}, "call_1", 0),
            _tool("start_goal", {}, "call_2", 1),
        ],
        [("text", "继续。")],
    ])
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=True,
        max_goal_continuations=2,
    )
    app = create_app(settings, provider=provider, secrets=MemorySecretStore())
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "goal-limit", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "开始"})
        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "goal.continuation.stopped" for event in items
        ), timeout=8)
        stopped = next(
            event for event in events if event["type"] == "goal.continuation.stopped"
        )
        assert stopped["data"]["reason"] == "max_continuations"
        assert stopped["data"]["count"] == 2
        assert len(provider.requests) == 4
