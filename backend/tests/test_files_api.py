from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.settings_store import MemorySecretStore


def test_file_preview_serves_images_and_text(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(
        settings, provider=MockProvider(), secrets=MemorySecretStore(),
    )) as client:
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        image = tmp_path / "pixel.png"
        image.write_bytes(png)
        text = tmp_path / "note.txt"
        text.write_text("hello preview", encoding="utf-8")

        response = client.get("/api/files", params={"path": str(image)})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/png")
        assert response.content == png

        response = client.get("/api/files", params={"path": str(text)})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        assert response.text == "hello preview"

        assert client.get("/api/files", params={"path": str(tmp_path / "missing")}).status_code == 404

        upload = client.post(
            "/api/uploads",
            files={"file": ("pixel.png", png, "image/png")},
        )
        assert upload.status_code == 200, upload.text
        uploaded = Path(upload.json()["path"])
        assert uploaded.is_file()
        assert upload.json()["mime"] == "image/png"

        bad = client.post(
            "/api/uploads",
            files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
        )
        assert bad.status_code == 400
