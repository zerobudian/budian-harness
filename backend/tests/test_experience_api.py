from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider


def _client(tmp_path):
    return create_app(
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
        provider=MockProvider(),
    )


def _event_count(client: TestClient, sid: str) -> int:
    events = client.get(f"/api/sessions/{sid}/events", params={"after": 0}).json()["events"]
    return sum(1 for event in events if event.get("type") == "session.experience")


def test_get_and_put_experience_replaces_and_clears(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        sid = client.post("/api/sessions", json={"title": "e"}).json()["id"]
        assert client.get(f"/api/sessions/{sid}/experience").json() == {
            "entries": [], "updated_at": "",
        }

        saved = client.put(
            f"/api/sessions/{sid}/experience",
            json={"entries": ["先读文件", "先读文件", "另一条"]},
        )
        assert saved.status_code == 200
        body = saved.json()
        assert body["entries"] == ["先读文件", "另一条"]
        assert body["updated_at"]
        assert client.get(f"/api/sessions/{sid}/experience").json() == body

        # Repeating the same full list is a no-op and must not spam the event log.
        count = _event_count(client, sid)
        same = client.put(
            f"/api/sessions/{sid}/experience",
            json={"entries": ["先读文件", "另一条"]},
        )
        assert same.status_code == 200
        assert _event_count(client, sid) == count

        cleared = client.put(f"/api/sessions/{sid}/experience", json={"entries": []})
        assert cleared.status_code == 200
        assert cleared.json()["entries"] == []
        assert _event_count(client, sid) == count + 1
        assert client.get(f"/api/sessions/{sid}/experience").json()["entries"] == []


def test_experience_limits_and_validation(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        sid = client.post("/api/sessions", json={"title": "e"}).json()["id"]
        assert client.put(
            f"/api/sessions/{sid}/experience", json={"entries": ["x" * 301]}
        ).status_code == 400
        assert client.put(
            f"/api/sessions/{sid}/experience",
            json={"entries": [f"entry-{i}" for i in range(13)]},
        ).status_code == 400
        assert client.put(
            f"/api/sessions/{sid}/experience",
            json={"entries": [f"{i}" + "x" * 299 for i in range(5)]},
        ).status_code == 400
        assert client.put(
            f"/api/sessions/{sid}/experience", json={"entries": "not-a-list"}
        ).status_code == 422


def test_experience_is_isolated_per_session(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        first = client.post("/api/sessions", json={"title": "one"}).json()["id"]
        second = client.post("/api/sessions", json={"title": "two"}).json()["id"]
        client.put(f"/api/sessions/{first}/experience", json={"entries": ["只属于一"]})
        assert client.get(f"/api/sessions/{first}/experience").json()["entries"] == ["只属于一"]
        assert client.get(f"/api/sessions/{second}/experience").json()["entries"] == []


def test_experience_unknown_session_404(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        assert client.get("/api/sessions/nope/experience").status_code == 404
        assert client.put(
            "/api/sessions/nope/experience", json={"entries": []}
        ).status_code == 404
