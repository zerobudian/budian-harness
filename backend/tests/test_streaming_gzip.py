"""A6: gzip must never buffer a streaming response.

The app currently streams to the browser over WebSocket, but the audit also
calls out the ``/api/runs/...`` family as the place where future SSE/NDJSON
endpoints live.  These tests inject such a route into the *real* application
(the whole middleware stack runs, including the gzip middleware) and observe
raw ASGI frames:

* the first chunk must reach ``send`` while the generator is still blocked;
* with ``Accept-Encoding: gzip`` the stream must be passed through, not
  buffered and not gzipped;
* after releasing the generator the remaining chunks arrive in order.

If the middleware ever buffers streamed bodies, the first ``wait_for`` times
out and the test fails instead of silently "passing" on a complete body.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from starlette.responses import StreamingResponse
from starlette.routing import Route

from budian_harness.app import create_app
from budian_harness.compression import TextGZipMiddleware
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider

STREAM_PATH = "/api/runs/stream-test"
OFF_API_STREAM_PATH = "/stream-test"


def _make_app(tmp_path, media_type: str, path: str = STREAM_PATH):
    app = create_app(
        Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
        provider=MockProvider(),
    )
    release = asyncio.Event()

    async def generator():
        yield b"first-chunk\n"
        # Hold the stream open.  A buffering middleware would wait here and
        # never deliver the first chunk.
        await release.wait()
        yield b"second-chunk\n"

    async def endpoint(request):
        return StreamingResponse(generator(), media_type=media_type)

    # Insert before the catch-all StaticFiles mount (not mounted here, but this
    # also keeps the route ahead of any future "/" route).
    app.router.routes.insert(0, Route(path, endpoint, methods=["GET"]))
    return app, release


async def _collect_stream(app, release: asyncio.Event, path: str = STREAM_PATH):
    first_body = asyncio.Event()
    allow_disconnect = asyncio.Event()
    chunks: list[bytes] = []
    start_message: dict = {}

    async def send(message):
        if message["type"] == "http.response.start":
            start_message.update(message)
        elif message["type"] == "http.response.body":
            body = message.get("body", b"")
            if body:
                chunks.append(body)
                first_body.set()
            if not message.get("more_body", False):
                allow_disconnect.set()

    async def receive():
        # StreamingResponse listens for disconnect in parallel with sending.
        await allow_disconnect.wait()
        return {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"accept-encoding", b"gzip"),
        ],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }

    task = asyncio.create_task(app(scope, receive, send))
    try:
        # Must arrive before the generator is released.
        await asyncio.wait_for(first_body.wait(), timeout=2)
    except asyncio.TimeoutError as exc:  # pragma: no cover - failure path
        task.cancel()
        raise AssertionError(
            "streaming endpoint was buffered: first chunk did not arrive "
            "before the generator completed"
        ) from exc

    assert chunks == [b"first-chunk\n"]
    assert not release.is_set()
    release.set()
    await asyncio.wait_for(task, timeout=2)
    return start_message, chunks


@pytest.mark.parametrize(
    ("media_type", "expected_content_type"),
    [
        ("text/event-stream", "text/event-stream"),
        # A JSON stream is also text, but must not be compressed/buffered once
        # it starts streaming.
        ("application/json", "application/json"),
    ],
)
async def test_streaming_response_is_incremental_with_gzip(
    tmp_path, media_type, expected_content_type
):
    app, release = _make_app(tmp_path, media_type)
    start, chunks = await _collect_stream(app, release)

    headers = dict(start["headers"])
    assert headers.get(b"content-type", b"").decode().startswith(expected_content_type)
    # Passed through untouched: no gzip, no content-length (chunked transport).
    assert b"content-encoding" not in headers
    assert b"content-length" not in headers
    assert chunks == [b"first-chunk\n", b"second-chunk\n"]


async def test_off_api_chunked_stream_is_not_buffered(tmp_path):
    # No Content-Length + more_body=True means "stream", wherever it lives.
    app, release = _make_app(tmp_path, "application/json", path=OFF_API_STREAM_PATH)
    start, chunks = await _collect_stream(app, release, path=OFF_API_STREAM_PATH)
    headers = dict(start["headers"])
    assert b"content-encoding" not in headers
    assert chunks == [b"first-chunk\n", b"second-chunk\n"]


async def test_websocket_scopes_bypass_the_gzip_middleware():
    seen: dict = {}

    async def fake_app(scope, receive, send):
        seen["scope"] = scope

    middleware = TextGZipMiddleware(fake_app, minimum_size=1024)
    scope = {
        "type": "websocket",
        "path": "/ws/sessions/demo",
        "headers": [(b"host", b"testserver"), (b"accept-encoding", b"gzip")],
    }
    await middleware(scope, None, None)  # type: ignore[arg-type]
    assert seen["scope"] is scope
