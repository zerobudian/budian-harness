"""Selective gzip for the zero-build static frontend.

Audit A6: ``StaticFiles`` used to ship ~642 KB of text assets uncompressed.  The
obvious fix (``starlette.middleware.gzip.GZipMiddleware``) compresses every
non-excluded content type and, more importantly for this app, cannot promise
that a streaming API response is never buffered.

This middleware is deliberately narrower:

* only an allow-list of text-ish media types is compressed (JS/CSS/HTML/JSON/
  SVG/plain text); images, fonts, video, uploads and unknown binaries stay
  byte-identical;
* a response that starts streaming (``more_body=True``) under ``/api/`` is
  forwarded immediately and *never* buffered or compressed -- SSE, NDJSON and
  future ``/api/runs/...`` streams keep their incremental delivery semantics;
* static UI files are small (the largest is ~160 KB), so they are buffered up
  to a bounded limit and compressed as one buffer.  That lets us send an exact
  ``Content-Length`` for the compressed representation and a proper
  ``Vary: Accept-Encoding``, while still falling back to pass-through above the
  limit;
* WebSocket scopes and ``HEAD``/``Range``/``206``/``304`` responses are passed
  through untouched.

Compression is deterministic (``mtime=0``) so tests and caches see identical
bytes for identical input.
"""
from __future__ import annotations

import gzip
from pathlib import Path

import anyio.to_thread
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Media types that are safe and worthwhile to gzip.  Keep this an allow-list:
# a new binary endpoint must never be compressed just because nobody remembered
# to add it to a deny-list.
COMPRESSIBLE_CONTENT_TYPES = frozenset(
    {
        "text/html",
        "text/css",
        "text/plain",
        "text/javascript",
        "text/xml",
        "text/csv",
        "application/javascript",
        "application/x-javascript",
        "application/ecmascript",
        "application/json",
        "application/ld+json",
        "application/manifest+json",
        "application/problem+json",
        "application/xml",
        "application/xhtml+xml",
        "application/rss+xml",
        "application/atom+xml",
        "image/svg+xml",
    }
)

# Compressing a huge buffered response would just move the memory problem.
DEFAULT_BUFFER_LIMIT = 4 * 1024 * 1024


def _content_type(headers: Headers) -> str:
    return headers.get("content-type", "").partition(";")[0].strip().lower()


def _accepts_gzip(value: str) -> bool:
    """Honour explicit ``gzip;q=0`` even when a wildcard accepts gzip."""
    gzip_quality: float | None = None
    wildcard_quality: float | None = None
    for item in value.split(","):
        encoding, _, params = item.strip().partition(";")
        encoding = encoding.strip().lower()
        if encoding not in {"gzip", "*"}:
            continue
        quality = 1.0
        for param in params.split(";"):
            name, _, raw = param.strip().partition("=")
            if name.strip().lower() == "q":
                try:
                    quality = float(raw.strip())
                except ValueError:
                    quality = 1.0
        if encoding == "gzip":
            if gzip_quality is None:
                gzip_quality = quality
        elif wildcard_quality is None:
            wildcard_quality = quality
    quality = gzip_quality if gzip_quality is not None else wildcard_quality
    return quality is not None and quality > 0


class TextGZipMiddleware:
    """ASGI middleware: gzip text responses without touching streams."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        minimum_size: int = 1024,
        compresslevel: int = 6,
        buffer_limit: int = DEFAULT_BUFFER_LIMIT,
    ) -> None:
        self.app = app
        self.minimum_size = max(0, int(minimum_size))
        self.compresslevel = int(compresslevel)
        self.buffer_limit = max(0, int(buffer_limit))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # HTTP only; WebSocket handshakes and frames must stay untouched.
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        # Repeated Accept-Encoding field lines are equivalent to one
        # comma-joined list (RFC 9110 §5.3); ``Headers.get`` would only expose
        # the first line and silently miss gzip in later ones.
        accept_encoding = ", ".join(headers.getlist("accept-encoding"))
        if not _accepts_gzip(accept_encoding):
            await self.app(scope, receive, send)
            return
        responder = _GZipResponder(self, scope, send)
        await self.app(scope, receive, responder)


class _GZipResponder:
    """One request's compression state machine."""

    def __init__(self, middleware: TextGZipMiddleware, scope: Scope, send: Send) -> None:
        self.middleware = middleware
        self.scope = scope
        self.send = send
        self.path = scope.get("path", "")
        self.method = scope.get("method", "GET").upper()
        self.is_api = self.path.startswith("/api/") or self.path.startswith("/ws/")
        self.range_requested = any(
            name.lower() == b"range" for name, _ in scope.get("headers", [])
        )
        self.start_message: Message | None = None
        self.start_sent = False
        self.compressible = False
        # Static files carry Content-Length; a chunked stream usually does not.
        # Unknown-length streams are always passed through, even off /api/.
        self.has_content_length = False
        # undecided -> buffering -> finished, or undecided -> passthrough
        self.mode = "undecided"
        self.buffered = bytearray()

    async def __call__(self, message: Message) -> None:
        message_type = message["type"]
        if message_type == "http.response.start":
            await self._on_start(message)
        elif message_type == "http.response.body":
            await self._on_body(message)
        elif message_type == "http.response.pathsend":
            await self._on_pathsend(message)
        else:
            # http.response.early_hint / http.response.trailers / debug frames.
            await self.send(message)

    async def _on_start(self, message: Message) -> None:
        self.start_message = message
        headers = Headers(raw=message["headers"])
        status = message.get("status", 200)
        skip = (
            self.method == "HEAD"
            or status in {204, 206, 304}
            or self.range_requested
            or "content-encoding" in headers
            or _content_type(headers) not in COMPRESSIBLE_CONTENT_TYPES
        )
        if skip:
            self.mode = "passthrough"
            # Record that the held start message has been forwarded so a
            # later passthrough path (notably pathsend) cannot send it twice.
            await self._send_start()
            return
        # Hold the start message until we know whether this is a stream or a
        # complete body.  Nothing is held in memory except the header list.
        self.compressible = True
        self.has_content_length = "content-length" in headers

    async def _on_body(self, message: Message) -> None:
        if self.mode == "passthrough":
            await self.send(message)
            return
        body = message.get("body", b"") or b""
        more_body = bool(message.get("more_body", False))

        if self.mode == "finished":
            # Defensive: a well-behaved app sends nothing after the final body.
            await self.send(message)
            return

        if self.mode == "undecided":
            if more_body and (self.is_api or not self.has_content_length):
                # Streaming response: flush headers + first chunk now and
                # never buffer.  This is the SSE / /api/runs/... guarantee;
                # the no-Content-Length check also covers chunked streams on
                # any other path.  Static FileResponse always has a length, so
                # it still gets compressed below.
                self.mode = "passthrough"
                await self._send_start()
                await self.send(message)
                return
            self.mode = "buffering"

        # mode == "buffering"
        # Enforce the bound before retaining or compressing the chunk.  This
        # also covers a single complete body message (more_body=False).
        if len(self.buffered) + len(body) > self.middleware.buffer_limit:
            await self._flush_identity(more_body=more_body, tail=body)
            return
        self.buffered.extend(body)
        if not more_body:
            await self._flush_buffered()

    async def _on_pathsend(self, message: Message) -> None:
        """Optional ASGI ``pathsend`` extension used by some servers."""
        if self.is_api or self.mode == "passthrough" or not self.compressible:
            # /api/files (and any other API file stream) stays byte-identical;
            # only static UI files are candidates for compression.
            self.mode = "passthrough"
            await self._send_start()
            await self.send(message)
            return
        path = Path(str(message.get("path", "")))
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        if size < 0 or size > self.middleware.buffer_limit:
            self.mode = "passthrough"
            await self._send_start()
            await self.send(message)
            return
        self.mode = "buffering"
        self.buffered = bytearray(await anyio.to_thread.run_sync(path.read_bytes))
        await self._flush_buffered()

    async def _send_start(self) -> None:
        if not self.start_sent and self.start_message is not None:
            self.start_sent = True
            await self.send(self.start_message)

    async def _flush_buffered(self) -> None:
        """Compress the complete buffered body (or send it below the threshold)."""
        data = bytes(self.buffered)
        self.buffered.clear()
        self.mode = "finished"
        if len(data) < self.middleware.minimum_size:
            # Too small to be worth a gzip header; keep the original headers
            # (including any Content-Length / ETag) intact.
            await self._send_start()
            await self.send({"type": "http.response.body", "body": data, "more_body": False})
            return
        compressed = gzip.compress(
            data, compresslevel=self.middleware.compresslevel, mtime=0
        )
        headers = MutableHeaders(raw=self.start_message["headers"])  # type: ignore[index]
        headers["Content-Encoding"] = "gzip"
        headers["Content-Length"] = str(len(compressed))
        # Do not overwrite an existing Vary (the CORS guard adds "Origin").
        headers.add_vary_header("Accept-Encoding")
        # The gzip representation is byte-different from the identity body, so
        # a strong validator cannot be shared.  Keep the opaque tag for weak
        # comparison / conditional requests but mark it weak.
        etag = headers.get("etag")
        if etag is not None:
            etag_value = etag.strip()
            if etag_value and etag_value[:2].casefold() != "w/":
                headers["ETag"] = f"W/{etag_value}"
        await self._send_start()
        await self.send(
            {"type": "http.response.body", "body": compressed, "more_body": False}
        )

    async def _flush_identity(self, *, more_body: bool, tail: bytes = b"") -> None:
        """Above the buffer limit: release what we have and pass the rest through."""
        buffered = bytes(self.buffered)
        self.buffered.clear()
        data = buffered + tail if buffered else tail
        self.mode = "passthrough"
        await self._send_start()
        await self.send(
            {"type": "http.response.body", "body": data, "more_body": more_body}
        )
