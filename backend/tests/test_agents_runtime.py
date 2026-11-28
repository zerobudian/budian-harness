from __future__ import annotations

import json
import time
from typing import Any

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.settings_store import MemorySecretStore


def _content(message) -> str:
    if isinstance(message.content, str):
        return message.content
    return " ".join(
        part.get("text", "") for part in message.content if isinstance(part, dict)
    )


class AgentProvider:
    name = "agent-script"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        last = _content(request.messages[-1]) if request.messages else ""
        has_tool = any(message.role == "tool" for message in request.messages)
        if "只读测试" in last:
            if has_tool:
                yield Chunk(type="text", text="只读子代理无法写入。")
            else:
                yield Chunk(type="tool_call", tool_call={
                    "index": 0,
                    "id": "call_write",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "child.txt", "content": "no"}),
                    },
                })
        elif "子任务" in last:
            yield Chunk(type="text", text="子代理完成结果")
        elif "启动子代理" in last and not has_tool:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_spawn",
                "type": "function",
                "function": {
                    "name": "spawn_agent",
                    "arguments": json.dumps({
                        "name": "worker",
                        "description": "测试子代理",
                        "prompt": "只读测试：尝试写文件" if "只读" in last else "子任务：汇报结果",
                        "permission": "read-only",
                    }),
                },
            })
        elif "启动子代理" in last and has_tool:
            yield Chunk(type="text", text="已启动子代理。")
        elif "已完成" in last or "执行失败" in last:
            yield Chunk(type="text", text="父代理收到结果。")
        else:
            yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client: TestClient, session_id: str, predicate, timeout: float = 8.0) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        if predicate(events):
            return events
        time.sleep(0.02)
    raise AssertionError("timed out")


def _app(tmp_path, provider):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    return create_app(settings, provider=provider, secrets=MemorySecretStore())


def test_spawn_agent_runs_child_and_notifies_parent(tmp_path):
    provider = AgentProvider()
    with TestClient(_app(tmp_path, provider)) as client:
        session = client.post("/api/sessions", json={
            "title": "parent", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "启动子代理"})

        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "agent.completed" for event in items
        ))
        assert any(event["type"] == "agent.spawned" for event in events)
        children = client.app.state.store.list_children(session["id"])
        assert len(children) == 1
        assert children[0]["agent_permission"] == "read-only"
        assert children[0]["agent_status"] == "completed"

        child_events = _events(client, children[0]["id"])
        assert any(
            event["type"] == "assistant.message"
            and "子代理完成结果" in event["data"].get("text", "")
            for event in child_events
        )
        assert not (tmp_path / "child.txt").exists()

        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "assistant.message"
            and "父代理收到结果" in event["data"].get("text", "")
            for event in items
        ))
        assert any(event["type"] == "agent.completed" for event in events)


def test_read_only_child_cannot_write(tmp_path):
    provider = AgentProvider()
    with TestClient(_app(tmp_path, provider)) as client:
        session = client.post("/api/sessions", json={
            "title": "parent-ro", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "启动子代理（只读）"})
        _wait(client, session["id"], lambda items: any(
            event["type"] == "agent.completed" for event in items
        ))
        child = client.app.state.store.list_children(session["id"])[0]
        child_events = _events(client, child["id"])
        denied = next(
            event for event in child_events if event["type"] == "tool.result"
        )
        assert denied["data"]["is_error"] is True
        assert "权限不允许" in denied["data"]["content"]
        assert not (tmp_path / "child.txt").exists()
