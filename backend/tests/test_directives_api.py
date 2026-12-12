from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider


def _client(tmp_path):
    return create_app(Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
                      provider=MockProvider())


def test_put_and_get_directives(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        sid = client.post("/api/sessions", json={"title": "d"}).json()["id"]
        assert client.get(f"/api/sessions/{sid}/directives").json() == {
            "user_instruction": "", "session_rules": "", "updated_at": "",
        }

        saved = client.put(f"/api/sessions/{sid}/directives", json={
            "user_instruction": "先做 MCP", "session_rules": "只改必要文件",
        })
        assert saved.status_code == 200
        assert saved.json()["user_instruction"] == "先做 MCP"

        fetched = client.get(f"/api/sessions/{sid}/directives").json()
        assert fetched["user_instruction"] == "先做 MCP"
        assert fetched["session_rules"] == "只改必要文件"
        assert fetched["updated_at"]


def test_limits_and_partial_update(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        sid = client.post("/api/sessions", json={"title": "d"}).json()["id"]
        assert client.put(f"/api/sessions/{sid}/directives", json={
            "user_instruction": "x" * 751,
        }).status_code == 400

        client.put(f"/api/sessions/{sid}/directives", json={"user_instruction": "目标"})
        client.put(f"/api/sessions/{sid}/directives", json={"session_rules": "规则"})
        data = client.get(f"/api/sessions/{sid}/directives").json()
        assert data["user_instruction"] == "目标"
        assert data["session_rules"] == "规则"


def test_unknown_session_404(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        assert client.get("/api/sessions/nope/directives").status_code == 404
        assert client.put("/api/sessions/nope/directives", json={}).status_code == 404
