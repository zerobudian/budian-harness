"""PRD §12：任务进行中追加的消息，应在当前工具执行后发出，而不是等整轮结束。

利用 mock 的「演示子代理」触发 spawn_agent（会进入审批），在审批等待窗口里
再发一条消息，此时它必须进入队列；批准后工具执行完，队列消息应在同一轮内
作为 user.message（queued=True）投递，并出现在 run.completed 之前。
"""

from __future__ import annotations

import time
from typing import Any


def _events(client, session_id: str) -> list[dict[str, Any]]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client, session_id: str, predicate, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate(_events(client, session_id))
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(
        "timeout; events=" + str([e["type"] for e in _events(client, session_id)])
    )


def test_queued_message_is_delivered_after_current_tool_round(client):
    session = client.post("/api/sessions", json={"title": "队列插话", "mode": "approval"}).json()
    sid = session["id"]
    client.post(f"/api/sessions/{sid}/messages", json={"text": "请演示子代理协作", "effort": "high"})

    approval = _wait(
        client, sid, lambda events: next((e for e in events if e["type"] == "approval.requested"), None)
    )

    # 运行中追加消息 → 必须进队列，而不是立刻新开一轮
    queued = client.post(
        f"/api/sessions/{sid}/messages",
        json={"text": "插话：顺便记录一下工作区结构", "effort": "high"},
    )
    assert queued.status_code in (200, 202), queued.text
    payload = queued.json()
    assert payload.get("queued") is True, payload
    queue_items = client.get(f"/api/sessions/{sid}/queue", params={"status": "queued"}).json()["messages"]
    assert any(item["text"].startswith("插话：") for item in queue_items)

    # 批准 → 工具执行完 → 队列消息在整轮结束前投递
    client.post(
        f"/api/approvals/{approval['data']['approval_id']}",
        json={"decision": "allow", "remember": False},
    )

    def queued_delivered(events):
        for index, event in enumerate(events):
            if event["type"] == "user.message" and (event["data"].get("queued") is True):
                after = [e["type"] for e in events[index + 1:]]
                return event if "run.completed" in after else None
        return None

    delivered = _wait(client, sid, queued_delivered)
    assert delivered["data"]["text"].startswith("插话：")

    events = _events(client, sid)
    # 队列里的条目已标记 sent，不再继续排队
    remaining = client.get(f"/api/sessions/{sid}/queue", params={"status": "queued"}).json()["messages"]
    assert not any(item["text"].startswith("插话：") for item in remaining)
    # 工具执行在前、插话投递在后
    types = [e["type"] for e in events]
    assert types.index("tool.result") < types.index("user.message", types.index("tool.result"))
