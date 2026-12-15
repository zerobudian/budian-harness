from __future__ import annotations

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.providers.base import Message
from budian_harness.search import SearchClient, SearchError
from budian_harness.tools import ToolContext
from budian_harness.tools.web import WebFetchTool, WebSearchTool


SEARCH_RESPONSE = {
    "results": [
        {
            "title": "Example result",
            "url": "https://example.com/a",
            "summary": "A useful summary",
            "snippet": "snippet",
            "content": "full page content",
        }
    ]
}


@pytest.mark.asyncio
async def test_search_client_contract():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json=SEARCH_RESPONSE)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    search = SearchClient(api_key="test-key", client=client)

    payload = await search.search("DeepSeek V4", count=5, need_content=True)
    assert payload["results"][0]["title"] == "Example result"
    assert captured["url"] == "https://api.deepseek.com/v1/tools/search"
    assert captured["headers"]["authorization"] == "Bearer test-key"
    assert captured["body"] == {
        "query": "DeepSeek V4",
        "count": 5,
        "need_content": True,
    }

    page = await search.fetch("https://example.com/a")
    assert captured["url"] == "https://api.deepseek.com/v1/tools/fetch"
    assert captured["body"] == {"url": "https://example.com/a"}


@pytest.mark.asyncio
async def test_search_client_requires_key_and_validates():
    with pytest.raises(SearchError):
        await SearchClient(api_key=None).search("x")
    search = SearchClient(api_key="k")
    with pytest.raises(SearchError):
        await search.search("")
    with pytest.raises(SearchError):
        await search.fetch("ftp://example.com")


@pytest.mark.asyncio
async def test_web_search_tool_formats_results(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/tools/fetch":
            return httpx.Response(200, json={"title": "Example result", "content": "full page content"})
        return httpx.Response(200, json=SEARCH_RESPONSE)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runtime = SimpleNamespace(search_client=SearchClient(api_key="k", client=client))
    ctx = ToolContext(
        session_id="s", run_id="r", workspace=__import__("pathlib").Path("."),
        store=None, runtime=runtime,
    )
    result = await WebSearchTool().run({"query": "test"}, ctx)
    assert result.is_error is False
    assert "Example result" in result.content
    assert "https://example.com/a" in result.content

    # Ordinary direct failures fall back to the DeepSeek Fetch API when a key
    # is configured; unsafe local rejections are covered separately.
    from budian_harness.tools import web as web_mod

    async def _failing_direct(url, *, transport=None):
        raise ValueError("stubbed: direct fetch disabled in unit test")

    monkeypatch.setattr(web_mod, "_direct_fetch", _failing_direct)
    fetch = await WebFetchTool().run({"url": "https://example.com/a"}, ctx)
    assert fetch.is_error is False
    assert "已回退 DeepSeek Fetch API" in fetch.content
    assert "full page content" in fetch.content


class ScriptedProvider:
    name = "scripted"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def test_native_server_tools_are_added_for_deepseek(tmp_path):
    provider = ScriptedProvider()
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="deepseek",
        serve_ui=False,
    )
    app = create_app(settings, provider=provider)
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "search", "workspace": str(tmp_path), "mode": "full",
            "model": "deepseek-flash",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "搜索测试"})
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if provider.requests:
                break
            time.sleep(0.02)
        request = provider.requests[0]
        assert request.server_tools is not None
        names = [tool["name"] for tool in request.server_tools]
        assert names == ["deepseek_web_search", "deepseek_read_url"]


def test_server_tools_are_not_added_for_mock_or_go(tmp_path):
    provider = ScriptedProvider()
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings, provider=provider)
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "search", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "搜索测试"})
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if provider.requests:
                break
            time.sleep(0.02)
        assert provider.requests[0].server_tools is None


def test_adapter_merges_function_and_server_tools():
    provider = OpenAIChatProvider(api_key="k")
    body = provider._body(ChatRequest(
        model="deepseek-flash",
        messages=[Message(role="user", content="hi")],
        session_id="s",
        tools=[{"type": "function", "function": {"name": "read_file"}}],
        server_tools=[{"type": "deepseek_web_search", "name": "deepseek_web_search"}],
    ))
    assert [tool["type"] for tool in body["tools"]] == ["function", "deepseek_web_search"]
