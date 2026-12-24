"""Offline regressions for image failures and queued-message stop semantics."""
from __future__ import annotations

import asyncio
import base64
import json
import threading
import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import Chunk


# Complete 1x1 PNG, not merely a PNG signature.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aXQAAAAASUVORK5CYII="
)


class ScriptedProvider:
    name = "scripted"

    def __init__(self, *, block_first=False, tool_first=False):
        self.requests = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.block_first = block_first
        self.tool_first = tool_first

    async def stream(self, request):
        self.requests.append(request)
        first = len(self.requests) == 1
        self.entered.set()
        if first and self.block_first:
            while not self.release.is_set():
                await asyncio.sleep(0.005)
        if first and self.tool_first:
            yield Chunk(type="tool_call", tool_call={
                "index": 0, "id": "call1", "type": "function",
                "function": {"name": "read_file", "arguments": json.dumps({"path": "note.txt"})},
            })
        else:
            yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def _client(tmp_path, provider):
    app = create_app(Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False), provider=provider)
    return TestClient(app)


def _events(client, sid):
    return client.get(f"/api/sessions/{sid}/events").json()["events"]


def _wait(client, sid, predicate):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        events = _events(client, sid)
        if predicate(events):
            return events
        time.sleep(0.01)
    raise AssertionError(f"Timed out: {[(e['type'], e['data']) for e in events]}")


def _terminal(events, run_id):
    return next((e for e in events if e["type"] in {"run.completed", "run.failed", "run.cancelled"}
                 and e["data"]["run_id"] == run_id), None)


def test_missing_image_rejected_before_persisting_user_event(tmp_path):
    provider = ScriptedProvider()
    with _client(tmp_path, provider) as client:
        sid = client.post("/api/sessions", json={"title": "missing"}).json()["id"]
        response = client.post(f"/api/sessions/{sid}/messages", json={
            "text": "bad image", "images": [str(tmp_path / "missing.png")],
        })
        assert response.status_code == 400, response.text
        assert not any(e["type"] in {"user.message", "run.started"} for e in _events(client, sid))
        good = client.post(f"/api/sessions/{sid}/messages", json={"text": "still usable"}).json()["run"]["id"]
        events = _wait(client, sid, lambda es: _terminal(es, good))
        assert _terminal(events, good)["type"] == "run.completed"


def test_invalid_image_rejected_while_run_active(tmp_path):
    provider = ScriptedProvider(block_first=True)
    invalid = tmp_path / "bad.png"
    invalid.write_bytes(b"not an image")
    with _client(tmp_path, provider) as client:
        sid = client.post("/api/sessions", json={"title": "invalid"}).json()["id"]
        run_id = client.post(f"/api/sessions/{sid}/messages", json={"text": "start"}).json()["run"]["id"]
        assert provider.entered.wait(2)
        response = client.post(f"/api/sessions/{sid}/messages", json={"text": "bad", "images": [str(invalid)]})
        assert response.status_code == 400
        assert not client.get(f"/api/sessions/{sid}/queue").json()["messages"]
        provider.release.set()
        assert _terminal(_wait(client, sid, lambda es: _terminal(es, run_id)), run_id)["type"] == "run.completed"


def test_deleted_historical_image_does_not_poison_later_run(tmp_path):
    provider = ScriptedProvider()
    uploads = tmp_path / "data" / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    image = uploads / "old.png"
    image.write_bytes(PNG_1X1)
    with _client(tmp_path, provider) as client:
        sid = client.post("/api/sessions", json={"title": "history"}).json()["id"]
        first = client.post(f"/api/sessions/{sid}/messages", json={"text": "old text", "images": [str(image)]}).json()["run"]["id"]
        events = _wait(client, sid, lambda es: _terminal(es, first))
        assert _terminal(events, first)["type"] == "run.completed"
        image.unlink()
        second = client.post(f"/api/sessions/{sid}/messages", json={"text": "new text"}).json()["run"]["id"]
        events = _wait(client, sid, lambda es: _terminal(es, second))
        assert _terminal(events, second)["type"] == "run.completed", _terminal(events, second)
        old = next(m for m in provider.requests[-1].messages if m.role == "user" and "old text" in str(m.content))
        assert "Historical image unavailable" in str(old.content)
        assert all(part.get("type") != "image_url" for part in old.content)


def test_disappearing_queued_image_fails_item_not_run_or_later_queue(tmp_path):
    (tmp_path / "note.txt").write_text("tool data")
    uploads = tmp_path / "data" / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    image = uploads / "queued.png"
    image.write_bytes(PNG_1X1)
    provider = ScriptedProvider(block_first=True, tool_first=True)
    with _client(tmp_path, provider) as client:
        sid = client.post("/api/sessions", json={"title": "midrun", "workspace": str(tmp_path), "mode": "full"}).json()["id"]
        run_id = client.post(f"/api/sessions/{sid}/messages", json={"text": "start"}).json()["run"]["id"]
        assert provider.entered.wait(2)
        bad = client.post(f"/api/sessions/{sid}/messages", json={"text": "bad queued", "images": [str(image)]})
        assert bad.status_code == 202
        bad_id = bad.json()["message"]["id"]
        good = client.post(f"/api/sessions/{sid}/messages", json={"text": "good queued"})
        assert good.status_code == 202
        good_id = good.json()["message"]["id"]
        image.unlink()
        provider.release.set()
        events = _wait(client, sid, lambda es: _terminal(es, run_id))
        assert _terminal(events, run_id)["type"] == "run.completed", _terminal(events, run_id)
        _wait(client, sid, lambda es: any(e["type"] == "user.message" and e["data"].get("text") == "good queued" for e in es))
        items = {item["id"]: item for item in client.get(f"/api/sessions/{sid}/queue").json()["messages"]}
        assert items[bad_id]["status"] == "failed" and items[bad_id]["error"]
        assert items[good_id]["status"] == "sent"
        assert not any(e["type"] == "user.message" and e["data"].get("text") == "bad queued" for e in _events(client, sid))


def test_disappearing_image_on_postrun_drain_skips_to_next(tmp_path):
    uploads = tmp_path / "data" / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    image = uploads / "queued.png"
    image.write_bytes(PNG_1X1)
    provider = ScriptedProvider(block_first=True)
    with _client(tmp_path, provider) as client:
        sid = client.post("/api/sessions", json={"title": "drain"}).json()["id"]
        first = client.post(f"/api/sessions/{sid}/messages", json={"text": "start"}).json()["run"]["id"]
        assert provider.entered.wait(2)
        bad = client.post(f"/api/sessions/{sid}/messages", json={"text": "bad", "images": [str(image)]}).json()["message"]["id"]
        good = client.post(f"/api/sessions/{sid}/messages", json={"text": "good"}).json()["message"]["id"]
        image.unlink()
        provider.release.set()
        events = _wait(client, sid, lambda es: _terminal(es, first) and any(e["type"] == "user.message" and e["data"].get("text") == "good" for e in es))
        assert _terminal(events, first)["type"] == "run.completed"
        items = {item["id"]: item for item in client.get(f"/api/sessions/{sid}/queue").json()["messages"]}
        assert items[bad]["status"] == "failed" and items[bad]["error"]
        assert items[good]["status"] == "sent"
        assert not any(e["type"] == "user.message" and e["data"].get("text") == "bad" for e in events)


def test_explicit_cancel_preserves_queue_without_automatically_restart(tmp_path):
    provider = ScriptedProvider(block_first=True)
    with _client(tmp_path, provider) as client:
        sid = client.post("/api/sessions", json={"title": "stop"}).json()["id"]
        run_id = client.post(f"/api/sessions/{sid}/messages", json={"text": "start"}).json()["run"]["id"]
        assert provider.entered.wait(2)
        queued = client.post(f"/api/sessions/{sid}/messages", json={"text": "pending"})
        assert queued.status_code == 202
        queued_id = queued.json()["message"]["id"]
        cancelled = client.post(f"/api/runs/{run_id}/cancel")
        assert cancelled.json()["cancelled"] is True
        events = _wait(client, sid, lambda es: _terminal(es, run_id))
        assert _terminal(events, run_id)["type"] == "run.cancelled"
        assert len([e for e in events if e["type"] == "run.started"]) == 1
        items = client.get(f"/api/sessions/{sid}/queue").json()["messages"]
        assert next(item for item in items if item["id"] == queued_id)["status"] == "queued"
        # A subsequent explicit user message starts work again; queued work can then drain.
        resumed = client.post(f"/api/sessions/{sid}/messages", json={"text": "resume explicitly"}).json()["run"]["id"]
        _wait(client, sid, lambda es: _terminal(es, resumed) and any(e["type"] == "user.message" and e["data"].get("text") == "pending" for e in es))
