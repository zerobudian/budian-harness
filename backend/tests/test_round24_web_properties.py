"""Round 24 web/search property regressions.

* ``WebSearchTool`` crashed on malformed/unexpected API payload shapes, sliced
  its output through the middle of a result, and re-emitted duplicate links.
* ``SearchClient`` leaked raw ``JSONDecodeError`` for non-JSON responses and
  accepted malformed URLs (``https://``, spaces, credentials) before calling
  the remote endpoint.
* ``_direct_fetch`` reported ``truncated=True`` for a body that landed exactly
  on ``MAX_BYTES`` and stopped reading a chunk early.
"""

from __future__ import annotations

import random
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from budian_harness.search import SearchClient, SearchError
from budian_harness.tools import ToolContext
from budian_harness.tools import web as web_mod
from budian_harness.tools.base import UNTRUSTED_PREFIX, UNTRUSTED_SUFFIX
from budian_harness.tools.web import (
    SEARCH_OUTPUT_CHARS,
    WebSearchTool,
    _direct_fetch,
)


def _ctx(runtime=None) -> ToolContext:
    return ToolContext(
        session_id="s",
        run_id="r",
        workspace=Path("."),
        store=None,
        runtime=runtime,
    )


class _SearchStub:
    def __init__(self, payload=None, *, error: Exception | None = None):
        self.payload = payload
        self.error = error
        self.calls: list[tuple[str, int, bool]] = []

    async def search(self, query, *, count=10, need_content=False):
        self.calls.append((query, count, need_content))
        if self.error is not None:
            raise self.error
        return self.payload


async def _run_search(args: dict | None = None, *, payload=None, error=None):
    stub = _SearchStub(payload, error=error)
    ctx = _ctx(SimpleNamespace(search_client=stub))
    result = await WebSearchTool().run(
        {"query": "probe"} if args is None else args, ctx
    )
    return result, stub


def _unwrap(content: str) -> str:
    assert content.startswith(UNTRUSTED_PREFIX)
    assert content.endswith(UNTRUSTED_SUFFIX)
    return content[len(UNTRUSTED_PREFIX) : -len(UNTRUSTED_SUFFIX)]


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "plain text",
        123,
        {"results": "not-a-list"},
        {"results": {"url": "https://example.com/"}},
        {"results": [None, 3, "bad-item"]},
    ],
)
async def test_web_search_malformed_payloads_never_escape(payload):
    result, _ = await _run_search(payload=payload)
    assert result.is_error is True
    inner = _unwrap(result.content)
    assert "搜索失败" in inner


@pytest.mark.parametrize("payload", [{"results": []}, {"results": None}, {"other": 1}])
async def test_web_search_empty_results_stay_local(payload):
    result, _ = await _run_search(payload=payload)
    assert result.is_error is False
    assert result.content == "没有搜索到结果。"
    assert not result.content.startswith(UNTRUSTED_PREFIX)


async def test_web_search_non_scalar_fields_are_coerced_without_crashing():
    raw_results = [
        {"title": 123, "url": "https://example.com/1", "summary": 456, "content": {"nested": True}},
        {
            "title": ["bad"],
            "url": 999,
            "summary": ["bad"],
            "snippet": "fallback snippet",
            "content": 42,
        },
        {"title": "ok", "url": "https://example.com/3", "summary": "s", "content": ["x"]},
        None,
    ]
    result, _ = await _run_search(payload={"results": raw_results})
    assert result.is_error is False
    inner = _unwrap(result.content)
    assert "123" in inner and "456" in inner
    assert "https://example.com/1" in inner
    assert "fallback snippet" in inner
    assert "正文：42" in inner
    assert "搜索到 3 条结果：" in inner
    # The data payload keeps mirroring the API response verbatim.
    assert result.data["results"] == raw_results


async def test_search_output_budget_truncates_on_result_boundaries():
    raw_results = [
        {
            "title": f"Title {index}",
            "url": f"https://example.com/r/{index}/end",
            "summary": "s" * 800,
            "content": "c" * 1500,
        }
        for index in range(120)
    ]
    first, _ = await _run_search(payload={"results": raw_results})
    second, _ = await _run_search(payload={"results": raw_results})
    assert first.is_error is False
    assert first.content == second.content
    inner = _unwrap(first.content)
    assert inner.endswith("\n\n[truncated]")
    assert len(inner) <= SEARCH_OUTPUT_CHARS + len("\n\n[truncated]")
    # Every emitted source URL is complete and results remain in API order.
    emitted_urls = re.findall(r"https://example\.com/r/\S*", inner)
    assert emitted_urls
    assert all(re.fullmatch(r"https://example\.com/r/\d+/end", url) for url in emitted_urls)
    assert [int(url.split("/")[-2]) for url in emitted_urls] == list(range(len(emitted_urls)))
    assert len(first.data["results"]) == 120


async def test_search_output_keeps_first_complete_url_when_first_result_is_huge():
    first_url = "https://example.com/first/complete-url"
    raw_results = [
        {
            "title": "T" * (SEARCH_OUTPUT_CHARS - 30),
            "url": first_url,
            "summary": "s" * (SEARCH_OUTPUT_CHARS * 2),
            "content": "c" * (SEARCH_OUTPUT_CHARS * 2),
        },
        {
            "title": "Second",
            "url": "https://example.com/second/complete-url",
            "summary": "small",
        },
    ]
    result, _ = await _run_search(payload={"results": raw_results})
    assert result.is_error is False
    inner = _unwrap(result.content)
    assert inner.endswith("\n\n[truncated]")
    assert len(inner) <= SEARCH_OUTPUT_CHARS + len("\n\n[truncated]")
    assert first_url in inner
    urls = re.findall(r"https://example\.com/\S*", inner)
    assert urls == [first_url]


async def test_search_results_stable_dedup_preserves_first_seen_order():
    raw_results = [
        {"title": "A", "url": "https://example.com/a", "summary": "first"},
        {"title": "B", "url": "https://example.com/b", "summary": "b"},
        {"title": "A duplicate", "url": "https://example.com/a", "summary": "second"},
        {"title": "C", "url": "https://example.com/c", "summary": "c"},
        {"title": "B duplicate", "url": "https://example.com/b", "summary": "b2"},
    ]
    result, _ = await _run_search(payload={"results": raw_results})
    assert result.is_error is False
    inner = _unwrap(result.content)
    assert inner.startswith("搜索到 3 条结果（已合并 2 条重复链接）：")
    positions = [inner.index(url) for url in (
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    )]
    assert positions == sorted(positions)
    assert "first" in inner and "A duplicate" not in inner and "second" not in inner
    assert result.data["results"] == raw_results


async def test_web_search_local_input_errors_never_call_client():
    for args in (
        {},
        {"query": ""},
        {"query": "   "},
        {"query": 123},
        {"query": "x" * 129},
        {"query": "x", "need_content": "yes"},
    ):
        result, stub = await _run_search(args, payload={"results": []})
        assert result.is_error is True
        assert not result.content.startswith(UNTRUSTED_PREFIX)
        assert stub.calls == []


@pytest.mark.parametrize(
    "bad_count", [True, False, 0, -1, 51, 100, "10", 10.0, 1.5, None, [1]]
)
async def test_web_search_invalid_count_is_a_local_error(bad_count):
    result, stub = await _run_search(
        {"query": "probe", "count": bad_count}, payload={"results": []}
    )
    assert result.is_error is True
    assert "count" in result.content
    assert "搜索失败" not in result.content
    assert not result.content.startswith(UNTRUSTED_PREFIX)
    assert stub.calls == []


async def test_web_search_count_boundaries_and_default():
    cases = [
        ({"query": "probe"}, 10),
        ({"query": "probe", "count": 1}, 1),
        ({"query": "probe", "count": 50}, 50),
    ]
    for args, expected_count in cases:
        result, stub = await _run_search(args, payload={"results": []})
        assert result.is_error is False, (args, result.content)
        assert stub.calls == [("probe", expected_count, False)]


async def test_web_search_randomized_payloads_are_total_and_bounded():
    rng = random.Random(20261222)
    values = [
        None,
        "",
        "plain",
        "w" * 900,
        0,
        7,
        -1,
        2.5,
        True,
        [],
        ["x"],
        {},
        {"k": "v"},
    ]
    urls = [
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/a",
        "",
    ]
    for _ in range(60):
        shape = rng.randrange(4)
        if shape == 0:
            payload = rng.choice(values)
        elif shape == 1:
            payload = {"results": rng.choice(values)}
        else:
            items = []
            for _ in range(rng.randrange(0, 8)):
                if rng.random() < 0.2:
                    items.append(rng.choice(values))
                else:
                    items.append(
                        {
                            "title": rng.choice(values),
                            "url": rng.choice(urls),
                            "summary": rng.choice(values),
                            "snippet": rng.choice(values),
                            "content": rng.choice(values),
                        }
                    )
            payload = {"results": items}
        first, _ = await _run_search(payload=payload)
        second, _ = await _run_search(payload=payload)
        assert isinstance(first.is_error, bool)
        assert first.content == second.content
        if first.content.startswith(UNTRUSTED_PREFIX):
            inner = _unwrap(first.content)
            assert len(inner) <= SEARCH_OUTPUT_CHARS + len("\n\n[truncated]")
        else:
            assert first.content == "没有搜索到结果。"


@pytest.mark.parametrize("body", [b"<html>not json</html>", b'{"results": [', b"\xff\xfe"])
async def test_search_client_invalid_json_raises_search_error(body):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, content=body, headers={"content-type": "application/json"}
            )
        )
    ) as client:
        search = SearchClient(api_key="k", client=client)
        with pytest.raises(SearchError, match="invalid JSON"):
            await search.search("q")


async def test_search_client_non_object_json_raises_search_error():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=[{"results": []}])
        )
    ) as client:
        search = SearchClient(api_key="k", client=client)
        with pytest.raises(SearchError, match="non-object"):
            await search.fetch("https://example.com/a")


async def test_search_client_fetch_validates_url_before_request():
    search = SearchClient(api_key="k")
    calls: list[tuple[str, dict]] = []

    async def fake_post(path, body):
        calls.append((path, body))
        return {"ok": True}

    search._post = fake_post
    for bad in (
        None,
        "",
        "   ",
        "ftp://example.com/a",
        "file:///etc/passwd",
        "https://",
        "http:///path-only",
        "https://exa mple.com",
        "https://example.com/a\nb",
        "https://example.com/\x00",
        "https://user:pass@example.com/",
        "https://example.com:99999/",
        "http://[::1",
    ):
        with pytest.raises(SearchError):
            await search.fetch(bad)
    assert calls == []

    assert await search.fetch("  https://example.com/a  ") == {"ok": True}
    assert await search.fetch("HTTP://EXAMPLE.COM/B") == {"ok": True}
    assert calls == [
        ("/v1/tools/fetch", {"url": "https://example.com/a"}),
        ("/v1/tools/fetch", {"url": "HTTP://EXAMPLE.COM/B"}),
    ]


class _AsyncChunks(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]):
        self.chunks = chunks

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk


async def _fetch_chunks(chunks: list[bytes]) -> dict:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=_AsyncChunks(chunks),
            headers={"content-type": "text/plain"},
        )

    return await _direct_fetch(
        "https://example.com/cap", transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize(
    ("chunks", "expected_bytes", "expected_truncated"),
    [
        ([b"abc", b"def"], 6, False),
        ([b"a" * (web_mod.MAX_BYTES - 1), b"b"], web_mod.MAX_BYTES, False),
        ([b"a" * web_mod.MAX_BYTES], web_mod.MAX_BYTES, False),
        ([b"a" * web_mod.MAX_BYTES, b"b"], web_mod.MAX_BYTES, True),
        ([b"a" * (web_mod.MAX_BYTES - 1), b"bb"], web_mod.MAX_BYTES, True),
    ],
)
async def test_direct_fetch_exact_byte_cap_is_not_falsely_truncated(
    monkeypatch, chunks, expected_bytes, expected_truncated
):
    monkeypatch.setattr(
        web_mod, "_resolve_target", lambda raw: (raw, "93.184.216.34")
    )
    payload = await _fetch_chunks(chunks)
    assert payload["bytes"] == expected_bytes
    assert payload["truncated"] is expected_truncated


async def test_direct_fetch_random_chunk_boundaries_obey_cap(monkeypatch):
    monkeypatch.setattr(
        web_mod, "_resolve_target", lambda raw: (raw, "93.184.216.34")
    )
    rng = random.Random(20261222)
    totals = [
        0,
        1,
        web_mod.MAX_BYTES - 1,
        web_mod.MAX_BYTES,
        web_mod.MAX_BYTES + 1,
        web_mod.MAX_BYTES + 4096,
    ] + [web_mod.MAX_BYTES + rng.randint(1, 5000) for _ in range(4)]
    for total in totals:
        chunks: list[bytes] = []
        remaining = total
        while remaining > 0:
            size = min(remaining, rng.randint(1, 300_000))
            chunks.append(b"x" * size)
            remaining -= size
        payload = await _fetch_chunks(chunks)
        assert payload["bytes"] == min(total, web_mod.MAX_BYTES)
        assert payload["truncated"] is (total > web_mod.MAX_BYTES)
