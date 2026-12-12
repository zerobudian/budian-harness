"""Desktop splash probes /api/health from the tauri:// origin.

Only that read-only, data-free endpoint may be cross-origin; everything else
stays blocked so a random website cannot read the local API.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider


def _client(tmp_path):
    app = create_app(
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
        provider=MockProvider(),
    )
    return app


def test_health_allows_tauri_origin_but_api_does_not(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        headers = {"Origin": "tauri://localhost"}
        health = client.get("/api/health", headers=headers)
        assert health.status_code == 200
        assert health.headers["access-control-allow-origin"] == "tauri://localhost"
        assert client.get("/api/sessions", headers=headers).status_code == 403


def test_health_still_blocks_foreign_host(tmp_path):
    with TestClient(_client(tmp_path)) as client:
        response = client.get(
            "/api/health",
            headers={"Origin": "tauri://localhost", "Host": "evil.example:8787"},
        )
        assert response.status_code == 403
