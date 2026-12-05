from __future__ import annotations

import asyncio
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest

from budian_harness import tools
from budian_harness.search import SearchClient
from budian_harness.tools import ToolContext
from budian_harness.tools import web as web_mod
from budian_harness.tools.web import WebFetchTool, _direct_fetch, _guard_url


def _ctx(runtime=None):
    return ToolContext(
        session_id="s", run_id="r", workspace=__import__("pathlib").Path("."),
        store=None, runtime=runtime,
    )


def _addr_info(ip: str, port: int = 443):
    # getaddrinfo 5-tuple；sockaddr[0] 是地址字符串。
    return [(2, 1, 6, "", (ip, port))]


# ---------- SSRF 守卫 ----------


def test_guard_rejects_non_http_schemes():
    for url in ("ftp://example.com/a", "file:///etc/passwd", "gopher://x", "example.com/no-scheme"):
        with pytest.raises(ValueError):
            _guard_url(url)


def test_guard_rejects_missing_host_and_overlong_url():
    with pytest.raises(ValueError):
        _guard_url("https:///path-only")
    with pytest.raises(ValueError):
        _guard_url("https://example.com/" + "a" * 9000)


def test_guard_rejects_private_and_loopback(monkeypatch):
    for ip in ("127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.5", "::1", "169.254.1.1"):
        monkeypatch.setattr(
            web_mod.socket, "getaddrinfo",
            lambda host, port, proto=None: _addr_info(ip),
        )
        with pytest.raises(ValueError, match="非公网"):
            _guard_url(f"https://host-for-{ip.replace(':', '-')}.test/a")


def test_guard_allows_public_host(monkeypatch):
    monkeypatch.setattr(
        web_mod.socket, "getaddrinfo",
        lambda host, port, proto=None: _addr_info("93.184.216.34"),
    )
    assert _guard_url("https://docs.example.com/page") == "https://docs.example.com/page"


def test_guard_rejects_private_on_any_resolved_address(monkeypatch):
    # 多地址解析里只要有一个内网结果就整体拒绝。
    monkeypatch.setattr(
        web_mod.socket, "getaddrinfo",
        lambda host, port, proto=None: _addr_info("93.184.216.34") + _addr_info("10.0.0.9"),
    )
    with pytest.raises(ValueError, match="非公网"):
        _guard_url("https://multi.example.com/a")


# ---------- 直连抓取 ----------


HTML_PAGE = """<!doctype html><html><head><title>Docs Page</title>
<style>body{color:red}</style><script>window.x=1;</script></head>
<body><h1>Heading</h1><p>First paragraph &amp; more.</p>
<script>evil()</script><div>Second block</div></body></html>"""


def test_direct_fetch_extracts_text_and_title(monkeypatch):
    monkeypatch.setattr(web_mod, "_guard_url", lambda url: url)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_PAGE, headers={"content-type": "text/html; charset=utf-8"})

    payload = asyncio.run(_direct_fetch("https://example.com/docs", transport=httpx.MockTransport(handler)))
    assert payload["via"] == "direct"
    assert payload["title"] == "Docs Page"
    assert "First paragraph & more." in payload["text"]
    assert "Second block" in payload["text"]
    assert "evil()" not in payload["text"]
    assert "window.x" not in payload["text"]


def test_direct_fetch_json_passthrough(monkeypatch):
    monkeypatch.setattr(web_mod, "_guard_url", lambda url: url)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True}, headers={"content-type": "application/json"})

    payload = asyncio.run(_direct_fetch("https://example.com/api.json", transport=httpx.MockTransport(handler)))
    assert '"ok":true' in payload["text"]
    assert payload["title"] == ""


def test_direct_fetch_redirects_are_reguarded(monkeypatch):
    # 公网起始页 302 到内网地址：必须被逐跳守卫拒绝。
    dns = {"public.example.com": "93.184.216.34", "internal.example.com": "10.0.0.5"}
    monkeypatch.setattr(
        web_mod.socket, "getaddrinfo",
        lambda host, port, proto=None: _addr_info(dns[host]),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://internal.example.com/secret"})

    with pytest.raises(ValueError, match="非公网"):
        asyncio.run(_direct_fetch("https://public.example.com/a", transport=httpx.MockTransport(handler)))


def test_direct_fetch_follows_public_redirects(monkeypatch):
    monkeypatch.setattr(
        web_mod.socket, "getaddrinfo",
        lambda host, port, proto=None: _addr_info("93.184.216.34"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return httpx.Response(302, headers={"location": "https://example.com/b"})
        return httpx.Response(200, text="<p>landed</p>", headers={"content-type": "text/html"})

    payload = asyncio.run(_direct_fetch("https://example.com/a", transport=httpx.MockTransport(handler)))
    assert payload["final_url"] == "https://example.com/b"
    assert "landed" in payload["text"]


def test_direct_fetch_caps_body_size(monkeypatch):
    monkeypatch.setattr(web_mod, "_guard_url", lambda url: url)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * (web_mod.MAX_BYTES + 100_000),
                              headers={"content-type": "text/plain"})

    payload = asyncio.run(_direct_fetch("https://example.com/big", transport=httpx.MockTransport(handler)))
    assert payload["truncated"] is True
    assert payload["bytes"] == web_mod.MAX_BYTES


def test_direct_fetch_reports_http_errors(monkeypatch):
    monkeypatch.setattr(web_mod, "_guard_url", lambda url: url)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="nope")

    with pytest.raises(ValueError, match="404"):
        asyncio.run(_direct_fetch("https://example.com/missing", transport=httpx.MockTransport(handler)))


def test_direct_fetch_rejects_private_without_monkeypatch():
    # 不打桩：127.0.0.1 字面量直接被 getaddrinfo 解析回环。
    with pytest.raises(ValueError, match="非公网"):
        asyncio.run(_direct_fetch("http://127.0.0.1:8787/api/providers/deepseek/key"))


# ---------- 工具层：直连为主、API 回退 ----------


def test_tool_direct_path_success(monkeypatch):
    monkeypatch.setattr(web_mod, "_guard_url", lambda url: url)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML_PAGE, headers={"content-type": "text/html"})

    async def fake_direct(url, *, transport=None):
        return await _direct_fetch("https://x", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(web_mod, "_direct_fetch", fake_direct)
    result = asyncio.run(WebFetchTool().run({"url": "https://example.com/docs"}, _ctx()))
    assert result.is_error is False
    assert "Docs Page" in result.content
    assert "[直连抓取" in result.content
    assert result.data["via"] == "direct"


def test_tool_falls_back_to_deepseek_fetch(monkeypatch):
    async def failing(url, *, transport=None):
        raise ValueError("HTTP 403")

    monkeypatch.setattr(web_mod, "_direct_fetch", failing)

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.deepseek.com/v1/tools/fetch"
        return httpx.Response(200, json={"title": "Rendered", "content": "JS-rendered content"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runtime = SimpleNamespace(search_client=SearchClient(api_key="k", client=client))
    result = asyncio.run(WebFetchTool().run({"url": "https://example.com/js-page"}, _ctx(runtime)))
    assert result.is_error is False
    assert "已回退 DeepSeek Fetch API" in result.content
    assert "JS-rendered content" in result.content
    assert result.data["via"] == "deepseek-fetch"


def test_tool_error_without_fallback(monkeypatch):
    async def failing(url, *, transport=None):
        raise ValueError("HTTP 500")

    monkeypatch.setattr(web_mod, "_direct_fetch", failing)
    result = asyncio.run(WebFetchTool().run({"url": "https://example.com/x"}, _ctx()))
    assert result.is_error is True
    assert "直连抓取失败：HTTP 500" in result.content
    assert "无回退路径" in result.content


def test_tool_requires_url():
    result = asyncio.run(WebFetchTool().run({}, _ctx()))
    assert result.is_error is True


def test_web_fetch_registered_and_not_read_only_child():
    from budian_harness.runtime import READ_ONLY_TOOLS
    from budian_harness.tools.registry import default_registry
    from budian_harness.tools.shell import ShellManager

    registry = default_registry(ShellManager(emit=lambda *a, **k: None))
    assert registry.get("web_fetch") is not None
    # PRD §7：只读子代理只能读文件；联网抓取不在只读集合。
    assert "web_fetch" not in READ_ONLY_TOOLS
    spec = registry.spec("web_fetch")
    assert spec.read_only is True
    assert spec.sensitive is False


def test_guard_fake_ip_dns_concession(monkeypatch):
    # fake-ip DNS 环境：域名解析到 198.18.0.0/15 放行。
    monkeypatch.setattr(
        web_mod.socket, "getaddrinfo",
        lambda host, port, proto=None: _addr_info("198.18.0.4"),
    )
    assert _guard_url("https://docs.example.com/a") == "https://docs.example.com/a"


def test_guard_rejects_fake_ip_range_literals():
    # 字面量 IP 不享受 fake-ip 让步。
    with pytest.raises(ValueError, match="非公网"):
        _guard_url("http://198.18.0.4:8787/api/providers/deepseek/key")
