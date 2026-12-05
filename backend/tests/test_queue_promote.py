"""「立即发送」：原子提升队列项，失败绝不丢消息。

这是此前被诚实降级的功能：旧实现是「删除队列项 → 取消运行 → 重发文本」，
既可能丢消息、也会丢掉附件与参数。新实现走 CAS 抢占 + 失败回滚。
"""
from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk


class Gate:
    """第一次调用卡住，方便制造"运行中"状态。"""

    name = "gate"

    def __init__(self):
        self.requests = []
        self.release = threading.Event()

    async def stream(self, request):
        self.requests.append(request)
        if len(self.requests) == 1:
            while not self.release.is_set():
                await asyncio.sleep(0.01)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def _client(tmp_path):
    provider = Gate()
    app = create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=provider)
    return TestClient(app), provider


def test_promote_idle_item_starts_run_and_marks_sent(tmp_path):
    client, provider = _client(tmp_path)
    with client:
        sid = client.post("/api/sessions", json={"title": "p", "mode": "full"}).json()["id"]
        runtime = client.app.state.runtime
        item = runtime.enqueue_message(sid, text="立即发送我", model=None, effort="high", mode="full")
        response = client.post(f"/api/sessions/{sid}/queue/{item.id}/promote")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["promoted"] is True and body["run"]["id"]
        queued = {m["id"]: m for m in client.get(f"/api/sessions/{sid}/queue").json()["messages"]}
        assert queued[item.id]["status"] == "sent"
        deadline = time.monotonic() + 5
        while not provider.requests and time.monotonic() < deadline:
            time.sleep(0.02)
        assert provider.requests
        # 文本原样送达，且真的只起了一个 run
        assert any("立即发送我" in str(m.content) for m in provider.requests[0].messages)
        events = client.get(f"/api/sessions/{sid}/events").json()["events"]
        assert len([e for e in events if e["type"] == "run.started"]) == 1


def test_promote_twice_does_not_duplicate(tmp_path):
    client, provider = _client(tmp_path)
    with client:
        sid = client.post("/api/sessions", json={"title": "p2", "mode": "full"}).json()["id"]
        runtime = client.app.state.runtime
        item = runtime.enqueue_message(sid, text="只发一次", mode="full")
        first = client.post(f"/api/sessions/{sid}/queue/{item.id}/promote")
        assert first.status_code == 200
        second = client.post(f"/api/sessions/{sid}/queue/{item.id}/promote")
        assert second.status_code == 409, second.text
        events = client.get(f"/api/sessions/{sid}/events").json()["events"]
        assert len([e for e in events if e["type"] == "run.started"]) == 1


def test_promote_while_running_keeps_message_queued(tmp_path):
    client, provider = _client(tmp_path)
    with client:
        sid = client.post("/api/sessions", json={"title": "p3", "mode": "full"}).json()["id"]
        runtime = client.app.state.runtime
        client.post(f"/api/sessions/{sid}/messages", json={"text": "先跑起来"})
        deadline = time.monotonic() + 5
        while not provider.requests and time.monotonic() < deadline:
            time.sleep(0.02)
        item = runtime.enqueue_message(sid, text="排队中的这条", mode="full")
        response = client.post(f"/api/sessions/{sid}/queue/{item.id}/promote")
        assert response.status_code == 409
        assert "队列" in response.json()["detail"]
        queued = {m["id"]: m for m in client.get(f"/api/sessions/{sid}/queue").json()["messages"]}
        assert queued[item.id]["status"] == "queued", "失败必须回滚为 queued，绝不能丢"
        provider.release.set()


def test_promote_unknown_id_is_404_and_double_promote_missing_is_404(tmp_path):
    client, provider = _client(tmp_path)
    with client:
        sid = client.post("/api/sessions", json={"title": "p4"}).json()["id"]
        assert client.post(f"/api/sessions/{sid}/queue/msg_missing/promote").status_code == 404
        assert client.post("/api/sessions/ses_missing/queue/msg_x/promote").status_code == 404
