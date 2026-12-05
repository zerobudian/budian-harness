"""演示提问链路：mock 触发 ask_user → 前端/API 回答 → 注入下一轮。"""

from __future__ import annotations

import time
from typing import Any


def _events(client, session_id: str) -> list[dict[str, Any]]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client, session_id: str, predicate, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate(_events(client, session_id))
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(
        "timeout; events=" + str([e["type"] for e in _events(client, session_id)])
    )


def test_demo_question_flow_answers_and_injects(client):
    session = client.post("/api/sessions", json={"title": "提问演示", "mode": "full"}).json()
    sid = session["id"]
    client.post(f"/api/sessions/{sid}/messages", json={"text": "演示提问", "effort": "high"})

    asked = _wait(client, sid, lambda events: next((e for e in events if e["type"] == "question.asked"), None))
    payload = asked["data"]
    assert payload["questions"], payload
    first = payload["questions"][0]
    assert first["question"].startswith("演示")
    assert [option["label"] for option in first["options"]] == ["A 方案", "B 方案", "C 方案"]
    assert first.get("allow_custom") is True

    pending = client.get("/api/questions", params={"session_id": sid}).json()["questions"]
    assert [item["question_id"] for item in pending] == [payload["question_id"]]

    answered = client.post(
        f"/api/questions/{payload['question_id']}/answer",
        json={"answers": [{"question_id": first.get("id") or first.get("question_id") or first["question"], "choice": "B 方案"}]},
    )
    assert answered.status_code == 200, answered.text
    assert answered.json()["ok"] is True

    _wait(client, sid, lambda events: next((e for e in events if e["type"] == "question.answered"), None))
    # 回答会作为工具结果注入，下一轮 assistant 文本应能看到答案
    replies = _wait(
        client,
        sid,
        lambda events: [
            e for e in events
            if e["type"] == "assistant.message" and "B 方案" in (e["data"].get("text") or "")
        ] or None,
    )
    assert replies
