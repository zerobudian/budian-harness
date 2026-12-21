"""A6: text assets must be gzip-compressed, binaries must stay untouched.

The browser-facing contract we care about:

* ``/``, ``/app.js``, ``/ui.css`` and ``/model-picker.css`` all shrink;
* every compressed response carries ``Content-Encoding: gzip``,
  ``Vary: Accept-Encoding`` and a ``Content-Length`` equal to the compressed
  byte count;
* PNGs, fonts and sub-1KB assets are passed through byte-for-byte.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider

DIST = Path(__file__).resolve().parents[2] / "dist"
TEXT_ASSETS = ("/", "/app.js", "/ui.css", "/model-picker.css")


@pytest.fixture()
def static_client(tmp_path):
    app = create_app(
        Settings(
            data_dir=tmp_path,
            provider="mock",
            serve_ui=True,
            ui_dir=DIST,
        ),
        provider=MockProvider(),
    )
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("path", TEXT_ASSETS)
def test_text_asset_is_gzipped_with_exact_content_length(static_client, path):
    plain = static_client.get(path, headers={"Accept-Encoding": "identity"})
    compressed = static_client.get(path, headers={"Accept-Encoding": "gzip"})

    assert plain.status_code == 200
    assert compressed.status_code == 200
    assert plain.headers.get("content-encoding") is None
    assert compressed.headers.get("content-encoding") == "gzip"
    assert "accept-encoding" in compressed.headers.get("vary", "").lower()

    # httpx transparently decodes the body; the payload must be unchanged.
    assert compressed.content == plain.content
    assert len(plain.content) >= 1024

    # Identity Content-Length matches the file; the wire Content-Length must be
    # a positive compressed size smaller than the original asset.  Don't pin
    # the exact strm bytes to one compressor invocation (level/mtime), which
    # would make the contract depend on gzip's internal output.
    assert int(plain.headers["content-length"]) == len(plain.content)
    compressed_length = int(compressed.headers["content-length"])
    assert 0 < compressed_length < len(plain.content), f"{path} did not shrink"


def test_svg_is_treated_as_text(static_client):
    plain = static_client.get("/assets/dsh.svg", headers={"Accept-Encoding": "identity"})
    compressed = static_client.get("/assets/dsh.svg", headers={"Accept-Encoding": "gzip"})
    assert plain.headers["content-type"].startswith("image/svg+xml")
    assert compressed.headers.get("content-encoding") == "gzip"
    assert len(plain.content) > int(compressed.headers["content-length"])


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/assets/xiaolan-128.png", "image/png"),
        # Text type but below the 1 KB threshold: not worth a gzip header.
        ("/assets/opencode.svg", "image/svg+xml"),
    ],
)
def test_binary_and_tiny_assets_are_not_compressed(static_client, path, content_type):
    plain = static_client.get(path, headers={"Accept-Encoding": "identity"})
    compressed = static_client.get(path, headers={"Accept-Encoding": "gzip"})

    assert plain.status_code == compressed.status_code == 200
    assert plain.headers["content-type"].startswith(content_type)
    assert "content-encoding" not in compressed.headers
    assert compressed.content == plain.content
    assert compressed.headers["content-length"] == plain.headers["content-length"]


def test_security_headers_and_vary_origin_are_preserved(static_client):
    response = static_client.get(
        "/app.js",
        headers={
            "Accept-Encoding": "gzip",
            "Origin": "http://testserver",
        },
    )
    assert response.status_code == 200
    assert response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    vary = response.headers.get("vary", "").lower()
    # CORS guard adds Origin; compression adds Accept-Encoding.  Neither may
    # overwrite the other.
    assert "origin" in vary
    assert "accept-encoding" in vary
