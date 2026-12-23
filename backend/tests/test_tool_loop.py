from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk


class ScriptedProvider:
    """Yields pre-scripted chunks; one script per model request."""

    name = "scripted"

    def __init__(self, scripts: list[list[tuple[str, Any]]]):
        self.scripts = scripts
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.scripts) - 1)
        for kind, value in self.scripts[index]:
            if kind == "text":
                yield Chunk(type="text", text=value)
            elif kind == "reasoning":
                yield Chunk(type="reasoning", text=value)
            elif kind == "tool":
                yield Chunk(type="tool_call", tool_call=value)
            elif kind == "usage":
                yield Chunk(type="usage", usage=value)
        yield Chunk(type="done")


def _tool_call(name: str, arguments: dict, call_id: str = "call_1") -> tuple[str, dict]:
    return ("tool", {
        "index": 0,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    })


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


def _run(tmp_path: Path, provider: ScriptedProvider, *, mode: str = "full"):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_delay=0,
        approval_timeout=5,
    )
    app = create_app(settings, provider=provider)
    client = TestClient(app)
    client.__enter__()
    session = client.post("/api/sessions", json={
        "title": "tools", "workspace": str(tmp_path), "mode": mode,
    }).json()
    return client, session


def test_tool_loop_writes_file_and_replays_history(tmp_path):
    provider = ScriptedProvider([
        [
            _tool_call("write_file", {"path": "note.txt", "content": "hello\nworld"}),
            ("usage", {"prompt_tokens": 20, "completion_tokens": 5}),
        ],
        [
            ("text", "已完成写入。"),
            ("usage", {"prompt_tokens": 40, "completion_tokens": 6}),
        ],
    ])
    client, session = _run(tmp_path, provider)
    try:
        response = client.post(f"/api/sessions/{session['id']}/messages", json={"text": "写文件"})
        assert response.status_code == 200
        _wait_for(client, session["id"], "run.completed")
        assert (tmp_path / "note.txt").read_text() == "hello\nworld"

        events = _events(client, session["id"])
        types = [event["type"] for event in events]
        assert "tool.call" in types
        assert "tool.result" in types
        assert "file.changed" in types
        assert types.count("assistant.message") == 2
        assert "run.completed" in types

        change = next(event for event in events if event["type"] == "file.changed")
        assert change["data"]["path"] == "note.txt"
        assert change["data"]["plus"] == 2
        assert change["data"]["minus"] == 0

        assert len(provider.requests) == 2
        second = provider.requests[1]
        assert second.tools and any(
            tool["function"]["name"] == "write_file" for tool in second.tools
        )
        roles = [message.role for message in second.messages]
        assert "assistant" in roles and "tool" in roles
        assistant_tool = next(message for message in second.messages if message.role == "assistant")
        assert assistant_tool.tool_calls[0]["function"]["name"] == "write_file"
        tool_message = next(message for message in second.messages if message.role == "tool")
        assert tool_message.tool_call_id == "call_1"
    finally:
        client.__exit__(None, None, None)


def test_sensitive_tool_waits_for_approval_then_runs(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "approved.txt", "content": "ok"})],
        [("text", "已写入。")],
    ])
    client, session = _run(tmp_path, provider, mode="approval")
    try:
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "写文件"})
        approval = _wait_for(client, session["id"], "approval.requested")
        assert approval["data"]["tool"] == "write_file"
        assert not (tmp_path / "approved.txt").exists()

        pending = client.get("/api/approvals").json()["approvals"]
        assert pending and pending[0]["approval_id"] == approval["data"]["approval_id"]

        response = client.post(
            f"/api/approvals/{approval['data']['approval_id']}",
            json={"decision": "allow"},
        )
        assert response.status_code == 200
        _wait_for(client, session["id"], "run.completed")
        assert (tmp_path / "approved.txt").read_text() == "ok"

        resolved = next(
            event for event in _events(client, session["id"])
            if event["type"] == "approval.resolved"
        )
        assert resolved["data"]["decision"] == "allow"
    finally:
        client.__exit__(None, None, None)


def test_denied_tool_is_not_executed_and_model_is_told(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "denied.txt", "content": "no"})],
        [("text", "好的，我不会写入。")],
    ])
    client, session = _run(tmp_path, provider, mode="approval")
    try:
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "写文件"})
        approval = _wait_for(client, session["id"], "approval.requested")
        client.post(
            f"/api/approvals/{approval['data']['approval_id']}",
            json={"decision": "deny"},
        )
        _wait_for(client, session["id"], "run.completed")
        assert not (tmp_path / "denied.txt").exists()

        result = next(
            event for event in _events(client, session["id"])
            if event["type"] == "tool.result"
        )
        assert result["data"]["is_error"] is True
        assert "用户未允许" in result["data"]["content"]
        second = provider.requests[1]
        tool_message = next(message for message in second.messages if message.role == "tool")
        assert "用户未允许" in tool_message.content
    finally:
        client.__exit__(None, None, None)


def test_shell_tool_runs_and_emits_event(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("shell", {"command": "printf shell-ok"})],
        [("text", "Shell 完成。")],
    ])
    client, session = _run(tmp_path, provider)
    try:
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "跑 shell"})
        _wait_for(client, session["id"], "run.completed")
        events = _events(client, session["id"])
        shell_event = next(event for event in events if event["type"] == "shell.completed")
        assert shell_event["data"]["exit_code"] == 0
        assert "shell-ok" in shell_event["data"]["output"]
        result = next(event for event in events if event["type"] == "tool.result")
        assert "shell-ok" in result["data"]["content"]
    finally:
        client.__exit__(None, None, None)


def test_ultra_mode_maps_to_high_and_injects_prompt(tmp_path):
    provider = ScriptedProvider([[("text", "ok")]])
    client, session = _run(tmp_path, provider)
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"text": "ultra 测试", "effort": "ultra"},
        )
        _wait_for(client, session["id"], "run.completed")
        request = provider.requests[0]
        # Ultra 是行为档（挂载 agents 团队提示词），API 侧固定 high，避免过度思考与超支。
        assert request.effort == "high"
        system = next(message for message in request.messages if message.role == "system")
        # 2026-12-05：Ultra 由单句注入升级为用户提供的 Ultra Mode 调优全文，
        # 断言随之收紧到全文关键段落（不是放宽）。
        assert "# Ultra Mode" in system.content
        assert "Proactive multi-agent collaboration" in system.content
        assert "Do not trust subagent completion reports blindly" in system.content
        assert "推理档位：ultra（传输值：high）" in system.content
        user = next(
            event for event in _events(client, session["id"])
            if event["type"] == "user.message"
        )
        assert user["data"]["effort"] == "ultra"
    finally:
        client.__exit__(None, None, None)


def test_max_tool_steps_is_enforced(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        max_tool_steps=3,
        approval_timeout=2,
    )
    loop_call = [_tool_call("read_file", {"path": "missing.txt"})]
    provider = ScriptedProvider([loop_call, loop_call, loop_call, loop_call])
    app = create_app(settings, provider=provider)
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "loop", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "loop"})
        failed = _wait_for(client, session["id"], "run.failed")
        assert "max tool steps" in failed["data"]["error"]


def test_unknown_tool_error_is_returned_to_the_model(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("does_not_exist", {})],
        [("text", "收到错误，我换一种做法。")],
    ])
    client, session = _run(tmp_path, provider)
    try:
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "调用一个不存在的工具"})
        _wait_for(client, session["id"], "run.completed")
        events = _events(client, session["id"])
        assert not [event for event in events if event["type"] == "run.failed"]
        result = next(event for event in events if event["type"] == "tool.result")
        assert result["data"]["is_error"] is True
        assert "未知工具" in result["data"]["content"]
        second = provider.requests[1]
        tool_message = next(message for message in second.messages if message.role == "tool")
        assert "未知工具" in tool_message.content
    finally:
        client.__exit__(None, None, None)
