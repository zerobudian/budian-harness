"""Regression tests for the exec/compression I/O audit fixes."""

from __future__ import annotations

import asyncio
import gzip
import io
import json
from pathlib import Path

import pytest

from budian_harness import exec as exec_module
from budian_harness.compression import TextGZipMiddleware
from budian_harness.config import Settings
from budian_harness.exec import EXIT_CONFIG, run_exec


# ---------------------------------------------------------------------------
# exec: runtime setup failure has exactly one terminal exec.completed
# ---------------------------------------------------------------------------


def _exec_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_attempts=1,
        retry_delay=0,
    )


@pytest.mark.parametrize("session_id", [None, "ses_given"])
async def test_exec_runtime_setup_failure_emits_single_terminal_with_error(
    tmp_path, monkeypatch, session_id
):
    def boom(*_args, **_kwargs):
        raise RuntimeError("runtime exploded")

    monkeypatch.setattr(exec_module, "build_runtime", boom)
    out = io.StringIO()
    err = io.StringIO()
    code = await asyncio.wait_for(
        run_exec(
            _exec_settings(tmp_path),
            ["hi"],
            session_id=session_id,
            provider=object(),
            stdout=out,
            stderr=err,
        ),
        timeout=5,
    )

    assert code == EXIT_CONFIG
    events = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(events) == 1
    event = events[0]
    assert event["type"] == "exec.completed"
    assert event["schemaVersion"] == 1
    assert event["sequence"] == 1
    assert event["sessionId"] == (session_id or "")
    data = event["data"]
    assert data["status"] == "error"
    assert data["exit_code"] == EXIT_CONFIG
    assert data["turns"] == 0
    assert data["error"]["code"] == "runtime_setup_failed"
    assert "RuntimeError: runtime exploded" in data["error"]["message"]
    assert data["error"]["retryable"] is False
    assert "runtime setup failed" in err.getvalue()


# ---------------------------------------------------------------------------
# compression helpers
# ---------------------------------------------------------------------------


def _scope(*, path="/index.html", method="GET", headers=None):
    raw_headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in (headers or {}).items()
    ]
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": b"",
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }


def _raw_headers(headers):
    return [
        (name.lower().encode("latin-1"), str(value).encode("latin-1"))
        for name, value in headers.items()
    ]


def _header_dict(message):
    result = {}
    for name, value in message["headers"]:
        if isinstance(name, bytes):
            name = name.decode("latin-1")
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        result[name.lower()] = value
    return result


def _start(status=200, headers=None):
    return {
        "type": "http.response.start",
        "status": status,
        "headers": _raw_headers(headers or {"content-type": "text/plain"}),
    }


def _body(data, *, more_body=False):
    return {"type": "http.response.body", "body": data, "more_body": more_body}


async def _run_middleware(app, scope, **kwargs):
    sent = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    middleware = TextGZipMiddleware(app, **kwargs)
    await middleware(scope, receive, send)
    return sent


def _static_app(start, *messages):
    async def app(scope, receive, send):
        await send(start)
        for message in messages:
            await send(message)

    return app


# ---------------------------------------------------------------------------
# compression issue 2: skip branch + pathsend must send start exactly once
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "method", "status", "extra_headers"),
    [
        ("head", "HEAD", 200, {}),
        ("range", "GET", 200, {"range": "bytes=0-3"}),
        ("status206", "GET", 206, {}),
        ("status204", "GET", 204, {}),
        ("status304", "GET", 304, {}),
        ("non_whitelisted", "GET", 200, {"content-type": "application/octet-stream"}),
        ("existing_encoding", "GET", 200, {"content-encoding": "br"}),
    ],
)
async def test_skip_start_then_pathsend_emits_one_response_start(
    tmp_path, case, method, status, extra_headers
):
    asset = tmp_path / "asset.txt"
    asset.write_bytes(b"hello")
    headers = {"content-type": "text/plain", "content-length": "5"}
    headers.update(extra_headers)
    scope = _scope(
        method=method,
        headers={"accept-encoding": "gzip", **extra_headers},
    )
    pathsend = {"type": "http.response.pathsend", "path": str(asset)}
    app = _static_app(_start(status=status, headers=headers), pathsend)

    sent = await _run_middleware(app, scope)

    assert [m["type"] for m in sent] == [
        "http.response.start",
        "http.response.pathsend",
    ], case
    assert _header_dict(sent[0])["content-type"] == headers["content-type"]
    assert sent[1]["path"] == str(asset)


async def test_api_pathsend_passes_through_with_one_start(tmp_path):
    asset = tmp_path / "asset.txt"
    asset.write_bytes(b"hello")
    scope = _scope(path="/api/files/asset", headers={"accept-encoding": "gzip"})
    pathsend = {"type": "http.response.pathsend", "path": str(asset)}
    app = _static_app(
        _start(headers={"content-type": "text/plain", "content-length": "5"}),
        pathsend,
    )

    sent = await _run_middleware(app, scope)

    assert [m["type"] for m in sent] == [
        "http.response.start",
        "http.response.pathsend",
    ]
    assert sent[1]["path"] == str(asset)


async def test_small_static_pathsend_still_compresses(tmp_path):
    asset = tmp_path / "asset.txt"
    payload = b"compress me please " * 100
    asset.write_bytes(payload)
    scope = _scope(headers={"accept-encoding": "gzip"})
    pathsend = {"type": "http.response.pathsend", "path": str(asset)}
    app = _static_app(
        _start(headers={"content-type": "text/plain", "content-length": str(len(payload))}),
        pathsend,
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=4096)

    assert [m["type"] for m in sent] == [
        "http.response.start",
        "http.response.body",
    ]
    headers = _header_dict(sent[0])
    assert headers["content-encoding"] == "gzip"
    assert int(headers["content-length"]) == len(sent[1]["body"])
    assert sent[1]["more_body"] is False
    assert gzip.decompress(sent[1]["body"]) == payload


# ---------------------------------------------------------------------------
# compression issue 3: buffer limit covers a single complete body message
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("with_content_length", [True, False])
async def test_single_oversized_body_is_not_compressed(with_content_length):
    payload = b"a" * 500
    start_headers = {"content-type": "text/plain"}
    if with_content_length:
        start_headers["content-length"] = str(len(payload))
    scope = _scope(headers={"accept-encoding": "gzip"})
    app = _static_app(
        _start(headers=start_headers),
        _body(payload, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=64)

    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    headers = _header_dict(sent[0])
    assert "content-encoding" not in headers
    if with_content_length:
        assert headers["content-length"] == str(len(payload))
    assert sent[1]["body"] == payload
    assert sent[1]["more_body"] is False


async def test_buffered_response_crossing_limit_falls_back_to_identity():
    payload = bytes(range(256)) * 4
    first = payload[:64]
    second = payload[64:128]
    rest = payload[128:]
    scope = _scope(headers={"accept-encoding": "gzip"})
    app = _static_app(
        _start(headers={"content-type": "text/plain", "content-length": str(len(payload))}),
        _body(first, more_body=True),
        _body(second, more_body=True),
        _body(rest, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=100)

    assert [m["type"] for m in sent] == [
        "http.response.start",
        "http.response.body",
        "http.response.body",
    ]
    assert "content-encoding" not in _header_dict(sent[0])
    assert sent[1]["body"] == first + second
    assert sent[1]["more_body"] is True
    assert sent[2]["body"] == rest
    assert sent[2]["more_body"] is False
    assert sent[1]["body"] + sent[2]["body"] == payload


async def test_small_buffered_response_still_compresses():
    payload = b"small text body " * 50
    scope = _scope(headers={"accept-encoding": "gzip"})
    app = _static_app(
        _start(headers={"content-type": "text/plain", "content-length": str(len(payload))}),
        _body(payload, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=4096)

    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    headers = _header_dict(sent[0])
    assert headers["content-encoding"] == "gzip"
    assert "accept-encoding" in headers["vary"].lower()
    assert gzip.decompress(sent[1]["body"]) == payload


async def test_streaming_api_response_passes_through_without_buffering():
    chunks = [b"data: one\n\n", b"data: two\n\n"]
    scope = _scope(path="/api/runs/run_x/events", headers={"accept-encoding": "gzip"})
    app = _static_app(
        _start(headers={"content-type": "text/event-stream"}),
        _body(chunks[0], more_body=True),
        _body(chunks[1], more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=4096)

    assert [m["type"] for m in sent] == [
        "http.response.start",
        "http.response.body",
        "http.response.body",
    ]
    assert _header_dict(sent[0])["content-type"] == "text/event-stream"
    assert sent[1]["body"] == chunks[0]
    assert sent[1]["more_body"] is True
    assert sent[2]["body"] == chunks[1]
    assert sent[2]["more_body"] is False


# ---------------------------------------------------------------------------
# compression issue 4: ETag validators for gzip vs identity representations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("original_etag", "expected_etag"),
    [
        ('"abc123"', 'W/"abc123"'),
        ('W/"abc123"', 'W/"abc123"'),
    ],
)
async def test_gzip_response_weakens_strong_etag_and_preserves_weak_etag(
    original_etag, expected_etag
):
    payload = b"etag test payload " * 100
    scope = _scope(headers={"accept-encoding": "gzip"})
    app = _static_app(
        _start(
            headers={
                "content-type": "text/plain",
                "content-length": str(len(payload)),
                "etag": original_etag,
            }
        ),
        _body(payload, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=4096)

    headers = _header_dict(sent[0])
    assert headers["content-encoding"] == "gzip"
    assert headers["etag"] == expected_etag
    assert gzip.decompress(sent[1]["body"]) == payload


async def test_identity_response_keeps_strong_etag_unchanged():
    payload = b"identity payload " * 100
    scope = _scope(headers={"accept-encoding": "identity"})
    app = _static_app(
        _start(
            headers={
                "content-type": "text/plain",
                "content-length": str(len(payload)),
                "etag": '"abc123"',
            }
        ),
        _body(payload, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=4096)

    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    headers = _header_dict(sent[0])
    assert "content-encoding" not in headers
    assert headers["etag"] == '"abc123"'
    assert sent[1]["body"] == payload


async def test_small_gzip_eligible_response_keeps_strong_etag_unchanged():
    payload = b"tiny"
    scope = _scope(headers={"accept-encoding": "gzip"})
    app = _static_app(
        _start(
            headers={
                "content-type": "text/plain",
                "content-length": str(len(payload)),
                "etag": '"small123"',
            }
        ),
        _body(payload, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=1024, buffer_limit=4096)

    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    headers = _header_dict(sent[0])
    assert "content-encoding" not in headers
    assert headers["etag"] == '"small123"'
    assert sent[1]["body"] == payload


async def test_range_response_keeps_strong_etag_unchanged():
    payload = b"range payload " * 100
    scope = _scope(
        headers={"accept-encoding": "gzip", "range": "bytes=0-9"},
    )
    app = _static_app(
        _start(
            status=206,
            headers={
                "content-type": "text/plain",
                "content-length": str(len(payload)),
                "etag": '"abc123"',
            },
        ),
        _body(payload, more_body=False),
    )

    sent = await _run_middleware(app, scope, minimum_size=16, buffer_limit=4096)

    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    headers = _header_dict(sent[0])
    assert "content-encoding" not in headers
    assert headers["etag"] == '"abc123"'
    assert sent[1]["body"] == payload
