from __future__ import annotations

import time
from typing import Any


def _events(client, session_id: str) -> list[dict[str, Any]]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait_until(client, session_id: str, predicate, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        value = predicate(events)
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not met; events: " + str([e["type"] for e in _events(client, session_id)]))


def test_mock_demo_delegation_spawns_child_and_reports_back(client):
    """离线 mock 也能跑通核心功能：主代理主动派子代理，子代理完成后回传结果。"""
    session = client.post("/api/sessions", json={"title": "团队演示"}).json()
    response = client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"text": "请演示子代理协作", "effort": "high"},
    )
    assert response.status_code == 200, response.text

    # 派发子代理属于敏感操作：先在审批流里允许（同时验证审批三态链路）
    approval = _wait_until(
        client,
        session["id"],
        lambda events: next((e for e in events if e["type"] == "approval.requested"), None),
    )
    approval_id = approval["data"]["approval_id"]
    resolved = client.post(
        f"/api/approvals/{approval_id}", json={"decision": "allow", "remember": False}
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["decision"] == "allow"

    spawned = _wait_until(
        client,
        session["id"],
        lambda events: next((e for e in events if e["type"] == "agent.spawned"), None),
    )
    assert spawned["data"]["name"] == "调研子代理"
    assert spawned["data"]["permission"] == "read-only"

    completed = _wait_until(
        client,
        session["id"],
        lambda events: next((e for e in events if e["type"] == "agent.completed"), None),
    )
    assert completed["data"]["name"] == "调研子代理"
    assert completed["data"]["output"], "child should report a non-empty result"
    assert completed["data"]["failed"] is False

    # 子代理会话是独立会话，且 parent 指向主会话
    child_id = completed["data"]["agent_id"]
    child = client.get(f"/api/sessions/{child_id}").json()
    child_session = child.get("session", child)
    assert child_session.get("parent_session_id") == session["id"]

    # 主代理最终应拿到子代理结果（注入后至少有一次 assistant 消息含子代理汇报）
    final = _wait_until(
        client,
        session["id"],
        lambda events: next(
            (
                e
                for e in events
                if e["type"] == "assistant.message"
                and "[子代理「调研子代理」已完成]" in (e["data"].get("text") or "")
            ),
            None,
        ),
        timeout=8.0,
    )
    assert "工作区" in final["data"]["text"]


def test_mock_without_marker_does_not_spawn(client):
    session = client.post("/api/sessions", json={"title": "普通对话"}).json()
    client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"text": "你好", "effort": "high"},
    )
    events = _wait_until(
        client,
        session["id"],
        lambda events: events if any(e["type"] == "run.completed" for e in events) else None,
    )
    assert not any(e["type"].startswith("agent.") for e in events)
