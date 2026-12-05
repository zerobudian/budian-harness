"""Acceptance tests for the PRD three-state approval contract.

Covers REST endpoints (``GET /api/approvals``, ``POST /api/approvals/{id}``) and
the runtime behaviour behind ``allow`` / ``allow_always`` / ``deny``.
"""

from __future__ import annotations

import json
import time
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
            elif kind == "tool":
                yield Chunk(type="tool_call", tool_call=value)
        yield Chunk(type="done")


def _tool_call(name: str, arguments: dict, call_id: str = "call_1") -> tuple[str, dict]:
    return ("tool", {
        "index": 0,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    })


def _client(tmp_path, provider: ScriptedProvider) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_delay=0,
        approval_timeout=10,
    )
    return TestClient(create_app(settings, provider=provider))


def _new_session(client: TestClient, tmp_path, mode: str = "approval") -> str:
    response = client.post("/api/sessions", json={
        "title": "approvals", "workspace": str(tmp_path), "mode": mode,
    })
    assert response.status_code == 200
    return response.json()["id"]


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait_count(
    client: TestClient,
    session_id: str,
    event_type: str,
    *,
    count: int = 1,
    timeout: float = 6.0,
) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        matched = [e for e in _events(client, session_id) if e["type"] == event_type]
        if len(matched) >= count:
            return matched
        time.sleep(0.02)
    raise AssertionError(
        f"timed out waiting for {count}x {event_type}; got "
        f"{[e['type'] for e in _events(client, session_id)]}"
    )


def _resolve(client: TestClient, approval_id: str, decision: str, **extra) -> dict:
    response = client.post(
        f"/api/approvals/{approval_id}",
        json={"decision": decision, **extra},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_rest_allow_is_single_use_and_not_remembered(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "allow.txt", "content": "one"})],
        [("text", "已写入。")],
        [_tool_call("write_file", {"path": "allow2.txt", "content": "two"}, "call_2")],
        [("text", "再次写入。")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _new_session(client, tmp_path)
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写第一个文件"})

        approval = _wait_count(client, session_id, "approval.requested")[-1]
        payload = approval["data"]
        assert payload["tool"] == "write_file"
        assert payload["options"] == ["allow", "allow_always", "deny"]
        assert payload["session_id"] == session_id

        pending = client.get(
            "/api/approvals", params={"session_id": session_id},
        ).json()["approvals"]
        assert [item["approval_id"] for item in pending] == [payload["approval_id"]]
        assert client.get(
            "/api/approvals", params={"session_id": "ses_other"},
        ).json()["approvals"] == []

        resolved = _resolve(client, payload["approval_id"], "allow")
        assert resolved["decision"] == "allow"
        assert resolved["remember"] is False
        _wait_count(client, session_id, "run.completed")
        assert (tmp_path / "allow.txt").read_text() == "one"
        assert client.app.state.store.is_tool_remembered(session_id, "write_file") is False

        resolved_event = _wait_count(client, session_id, "approval.resolved")[-1]["data"]
        assert resolved_event["decision"] == "allow"
        assert resolved_event["remembered"] is False

        # allow is one-shot: the next run must ask again.
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写第二个文件"})
        second = _wait_count(client, session_id, "approval.requested", count=2)[-1]
        assert second["data"]["approval_id"] != payload["approval_id"]
        _resolve(client, second["data"]["approval_id"], "allow")
        _wait_count(client, session_id, "run.completed", count=2)
        assert (tmp_path / "allow2.txt").read_text() == "two"


def test_rest_allow_always_is_remembered_and_skips_later_prompts(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "always.txt", "content": "one"})],
        [("text", "已写入。")],
        [_tool_call("write_file", {"path": "always2.txt", "content": "two"}, "call_2")],
        [("text", "再次写入。")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _new_session(client, tmp_path)
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写第一个文件"})

        approval = _wait_count(client, session_id, "approval.requested")[-1]
        resolved = _resolve(client, approval["data"]["approval_id"], "allow_always")
        assert resolved["remember"] is True
        _wait_count(client, session_id, "run.completed")
        assert (tmp_path / "always.txt").read_text() == "one"

        store = client.app.state.store
        assert store.is_tool_remembered(session_id, "write_file") is True
        resolved_event = _wait_count(client, session_id, "approval.resolved")[-1]["data"]
        assert resolved_event["decision"] == "allow_always"
        assert resolved_event["remembered"] is True

        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写第二个文件"})
        _wait_count(client, session_id, "run.completed", count=2)
        assert (tmp_path / "always2.txt").read_text() == "two"
        # The remembered tool never prompted again.
        assert len([
            e for e in _events(client, session_id) if e["type"] == "approval.requested"
        ]) == 1


def test_rest_deny_blocks_the_tool_and_is_not_remembered(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "denied.txt", "content": "no"})],
        [("text", "好的，我不会写入。")],
        [_tool_call("write_file", {"path": "denied2.txt", "content": "no"}, "call_2")],
        [("text", "仍然不写入。")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _new_session(client, tmp_path)
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写文件"})

        approval = _wait_count(client, session_id, "approval.requested")[-1]
        # remember=true must not persist a denial.
        resolved = _resolve(client, approval["data"]["approval_id"], "deny", remember=True)
        assert resolved["decision"] == "deny"
        _wait_count(client, session_id, "run.completed")

        assert not (tmp_path / "denied.txt").exists()
        assert client.app.state.store.is_tool_remembered(session_id, "write_file") is False
        resolved_event = _wait_count(client, session_id, "approval.resolved")[-1]["data"]
        assert resolved_event["decision"] == "deny"
        assert resolved_event["remembered"] is False

        result = next(e for e in _events(client, session_id) if e["type"] == "tool.result")
        assert result["data"]["is_error"] is True
        assert "用户未允许" in result["data"]["content"]
        tool_message = next(
            message for message in provider.requests[1].messages if message.role == "tool"
        )
        assert "用户未允许" in tool_message.content

        # deny is not remembered either: the second run prompts again.
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "再写文件"})
        second = _wait_count(client, session_id, "approval.requested", count=2)[-1]
        assert second["data"]["approval_id"] != approval["data"]["approval_id"]
        _resolve(client, second["data"]["approval_id"], "deny")
        _wait_count(client, session_id, "run.completed", count=2)
        assert not (tmp_path / "denied2.txt").exists()


def test_full_permission_mode_skips_approval_entirely(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "full.txt", "content": "ok"})],
        [("text", "已写入。")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _new_session(client, tmp_path, mode="full")
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写文件"})
        _wait_count(client, session_id, "run.completed")

        assert (tmp_path / "full.txt").read_text() == "ok"
        events = _events(client, session_id)
        assert [e for e in events if e["type"] == "approval.requested"] == []
        call = next(e for e in events if e["type"] == "tool.call")
        assert call["data"]["sensitive"] is True


def test_unknown_approval_is_404_and_bad_decision_is_422(tmp_path):
    provider = ScriptedProvider([
        [_tool_call("write_file", {"path": "late.txt", "content": "ok"})],
        [("text", "已写入。")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _new_session(client, tmp_path)
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写文件"})
        approval = _wait_count(client, session_id, "approval.requested")[-1]
        approval_id = approval["data"]["approval_id"]

        unknown = client.post(
            "/api/approvals/apr_does_not_exist", json={"decision": "allow"},
        )
        assert unknown.status_code == 404

        invalid = client.post(
            f"/api/approvals/{approval_id}", json={"decision": "maybe"},
        )
        assert invalid.status_code == 422

        _resolve(client, approval_id, "allow")
        _wait_count(client, session_id, "run.completed")
        assert (tmp_path / "late.txt").read_text() == "ok"
