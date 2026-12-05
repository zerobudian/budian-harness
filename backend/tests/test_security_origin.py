"""安全回归：跨域隔离 + 凭据不出数据目录。

审计实测过的两个真实漏洞：
1. CORS allow_origins=['*'] + 默认无 token → 任意网页可跨域读取本机 API，
   包括 GET /api/providers/{id}/key 返回的真实 API Key。
2. GET /api/files 可读 data_dir/secrets.json（密钥库明文）。
"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.settings_store import FileSecretStore


def _client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    return TestClient(create_app(settings, provider=MockProvider(), secrets=FileSecretStore(settings.data_dir)))


def test_foreign_origin_is_rejected(tmp_path):
    with _client(tmp_path) as client:
        assert client.get("/api/models", headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.get("/api/providers", headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.get("/api/providers/opencode-go/key", headers={"Origin": "https://evil.example"}).status_code == 403
        # 无 Origin（CLI/curl）与同源都正常
        assert client.get("/api/models").status_code == 200
        same = client.get("/api/models", headers={"Origin": "http://testserver"})
        assert same.status_code == 200
        assert same.headers.get("access-control-allow-origin") == "http://testserver"


def test_secrets_file_cannot_be_previewed(tmp_path):
    with _client(tmp_path) as client:
        settings = client.app.state.settings
        secrets_path = settings.data_dir / "secrets.json"
        secrets_path.parent.mkdir(parents=True, exist_ok=True)
        secrets_path.write_text(json.dumps({"opencode-go": "sk-should-never-leak"}))
        for path in (str(secrets_path), str(settings.data_dir / "settings.json"), str(settings.db_path)):
            response = client.get("/api/files", params={"path": path})
            assert response.status_code in {403, 404}, (path, response.status_code)
            assert "sk-should-never-leak" not in response.text


def test_uploaded_attachment_is_still_previewable(tmp_path):
    import base64
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    with _client(tmp_path) as client:
        upload = client.post("/api/uploads", files={"file": ("t.png", png, "image/png")})
        assert upload.status_code == 200
        preview = client.get("/api/files", params={"path": upload.json()["path"]})
        assert preview.status_code == 200 and preview.content == png
