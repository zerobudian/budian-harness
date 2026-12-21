from __future__ import annotations

import asyncio
import threading
import time

import httpx
import pytest

from budian_harness.tools import web as web_mod
from budian_harness.tools.web import _direct_fetch


def test_unclosed_script_extraction_is_linear():
    page = "<p>before</p><script>" + "x" * 1_500_000

    started = time.monotonic()
    _, text = web_mod._html_to_text(page)
    elapsed = time.monotonic() - started

    assert elapsed < 3.0
    assert "before" in text
    assert "xxxx" not in text


def test_unclosed_title_extraction_is_bounded_and_linear():
    page = "<title>" + "y" * 1_500_000

    started = time.monotonic()
    title, text = web_mod._html_to_text(page)
    elapsed = time.monotonic() - started

    assert elapsed < 3.0
    assert title == "y" * 1000
    assert text == ""


def test_tag_count_limit_bounds_work():
    # 标签上限之后追加可见内容，确保“截断后不再解析”真的生效，而不是空标签页天然得到空文本。
    page = (
        "<p>head</p>"
        + "<i>" * web_mod.MAX_HTML_TAGS
        + "<p>after-limit-marker</p>"
    )

    started = time.monotonic()
    _, text = web_mod._html_to_text(page)
    elapsed = time.monotonic() - started

    assert elapsed < 3.0
    assert text == "head"
    assert "after-limit-marker" not in text


def test_input_size_limit_truncates_before_parsing():
    page = (
        "<title>Size</title><p>"
        + "a" * (web_mod.MAX_HTML_CHARS + 50_000)
        + "</p><p>tail-marker</p>"
    )

    title, text = web_mod._html_to_text(page)

    assert title == "Size"
    assert len(text) <= web_mod.MAX_TEXT_CHARS + len("\n\n[truncated]")
    assert text.endswith("\n\n[truncated]")
    assert "tail-marker" not in text


@pytest.mark.asyncio
async def test_direct_fetch_malformed_html_does_not_hang(monkeypatch):
    monkeypatch.setattr(web_mod, "_resolve_target", lambda raw: (raw, "93.184.216.34"))
    page = "<title>Bad</title><p>ok</p><script>" + "x" * 200_000

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    payload = await asyncio.wait_for(
        _direct_fetch("https://example.com/bad", transport=httpx.MockTransport(handler)), 5.0,
    )

    assert payload["title"] == "Bad"
    assert "ok" in payload["text"]
    assert "xxxx" not in payload["text"]


@pytest.mark.asyncio
async def test_html_parse_runs_in_worker_thread_with_hard_timeout(monkeypatch):
    release = threading.Event()
    worker_threads: list[int] = []

    def slow(page, *, deadline=None):
        worker_threads.append(threading.get_ident())
        release.wait(5)
        return "", ""

    monkeypatch.setattr(web_mod, "_html_to_text", slow)
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.01)

    tick_task = asyncio.create_task(ticker())
    parse_task = asyncio.create_task(web_mod._html_to_text_async("<p>x</p>", timeout=0.3))
    try:
        for _ in range(100):
            if worker_threads:
                break
            await asyncio.sleep(0.01)
        assert worker_threads
        assert worker_threads[0] != threading.get_ident()
        ticks_before_timeout = ticks
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            await parse_task
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        # The worker ignores its deadline here; the wrapper still returns on time
        # and the event loop kept ticking while the blocked worker thread waited.
        assert ticks > ticks_before_timeout
    finally:
        release.set()
        tick_task.cancel()
        try:
            await tick_task
        except asyncio.CancelledError:
            pass
        if not parse_task.done():
            parse_task.cancel()
