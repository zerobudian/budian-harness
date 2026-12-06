"""队列 pop 后崩溃：sent 行必须被收尾，而不是让消息静默消失。

交接本来非原子（queue.py 文档写明），审计指出这是"无告知的数据丢失"。
启动时对账：sent 且找不到对应 user.message 的行 → failed + queue.updated 事件。
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.db import connect
from budian_harness.providers import MockProvider


def _seed(db_path, session_id, text, status="sent"):
    conn = connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO queue_messages (id, session_id, text, images, status, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (f"msg_{status}_{abs(hash(text))%10000}", session_id, text, json.dumps([]), status,
                 "2026-01-01T00:00:00Z"),
            )
    finally:
        conn.close()


def test_orphan_sent_row_is_marked_failed_with_event(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    store = __import__("budian_harness.store", fromlist=["EventStore"]).EventStore(settings.db_path)
    sid = store.create_session(title="s")["id"]
    _seed(settings.db_path, sid, "这条消息在 pop 后崩溃了")
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        rows = {r["id"]: r for r in client.get(f"/api/sessions/{sid}/queue").json()["messages"]}
        target = next(r for r in rows.values() if r["text"] == "这条消息在 pop 后崩溃了")
        assert target["status"] == "failed"
        assert "restart" in (target["error"] or "")
        events = client.get(f"/api/sessions/{sid}/events").json()["events"]
        assert any(e["type"] == "queue.updated" and e["data"].get("queue_id") == target["id"] for e in events)


def test_delivered_sent_row_is_left_alone(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    from budian_harness.store import EventStore
    store = EventStore(settings.db_path)
    sid = store.create_session(title="s")["id"]
    text = "这条其实已经投递了"
    _seed(settings.db_path, sid, text)
    store.append_event(sid, "user.message", {"message_id": "m1", "text": text})
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        rows = client.get(f"/api/sessions/{sid}/queue").json()["messages"]
        target = next(r for r in rows if r["text"] == text)
        assert target["status"] == "sent", "已投递的 sent 行不能误标失败"
