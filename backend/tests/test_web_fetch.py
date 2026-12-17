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


@pytest.fixture(autouse=True)
def offline_dns(monkeypatch, request):
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda host, port, proto=None: _addr_info("93.184.216.34", port))
    if request.node.name.startswith(("test_doh_cname_", "test_doh_malformed_", "test_doh_bootstrap_")):
        return
    def resolve(host):
        infos = web_mod.socket.getaddrinfo(host, 443, proto=web_mod.socket.IPPROTO_TCP)
        try:
            return [web_mod.ipaddress.ip_address(info[4][0]) for info in infos]
        except (ValueError, IndexError, TypeError) as exc:
            raise web_mod.FetchPolicyError("无效应答") from exc
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", resolve)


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
    assert "未配置 DeepSeek Search API Key，无回退路径" in result.content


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


def test_guard_rejects_fake_ip_dns(monkeypatch):
    # A DNS answer in the fake-ip range is not proof of a safe proxy.
    monkeypatch.setattr(
        web_mod.socket, "getaddrinfo",
        lambda host, port, proto=None: _addr_info("198.18.0.4"),
    )
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: (_ for _ in ()).throw(web_mod.FetchPolicyError("DoH failure")))
    with pytest.raises(ValueError, match="DoH failure"):
        _guard_url("https://docs.example.com/a")


def test_guard_rejects_fake_ip_range_literals():
    with pytest.raises(ValueError, match="非公网"):
        _guard_url("http://198.18.0.4:8787/api/providers/deepseek/key")


def test_real_transport_pins_dns_and_tls_and_ignores_proxy(monkeypatch):
    from httpcore._backends.auto import AutoBackend

    calls = []
    writes = []
    resolutions = []

    def dns(host, port, proto=None):
        resolutions.append(host)
        # A second resolution would rebind to loopback.
        return _addr_info("93.184.216.34" if len(resolutions) == 1 else "127.0.0.1", port)

    class Stream:
        async def start_tls(self, ssl_context, server_hostname, timeout=None):
            calls.append(("tls", server_hostname, ssl_context.check_hostname, ssl_context.verify_mode))
            return self

        async def write(self, buffer, timeout=None):
            writes.append(buffer)

        async def read(self, max_bytes, timeout=None):
            return b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"

        async def aclose(self):
            pass

        def get_extra_info(self, info):
            return None

    async def connect(self, host, port, **kwargs):
        calls.append(("tcp", host, port))
        return Stream()

    monkeypatch.setattr(web_mod.socket, "getaddrinfo", dns)
    monkeypatch.setattr(AutoBackend, "connect_tcp", connect)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:8888")
    result = asyncio.run(_direct_fetch("https://example.com:8443/path"))
    assert result["text"] == "ok"
    assert resolutions == ["example.com"]
    assert calls[0] == ("tcp", "93.184.216.34", 8443)
    assert calls[1][0:3] == ("tls", "example.com", True)
    assert calls[1][3] != 0
    assert b"Host: example.com:8443\r\n" in b"".join(writes)


def test_rejected_redirect_never_reaches_remote_fallback(monkeypatch):
    called = []
    dns = {"public.example.com": "93.184.216.34", "internal.example.com": "10.0.0.5"}
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda host, port, proto=None: _addr_info(dns[host], port))

    def handler(request):
        called.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://internal.example.com/secret"})

    async def direct(url):
        return await _direct_fetch(url, transport=httpx.MockTransport(handler))

    class Remote:
        async def fetch(self, url):
            pytest.fail("rejected URL must not be sent to remote fallback")

    monkeypatch.setattr(web_mod, "_direct_fetch", direct)
    result = asyncio.run(WebFetchTool().run({"url": "https://public.example.com/"}, _ctx(SimpleNamespace(search_client=Remote()))))
    assert result.is_error
    assert "非公网" in result.content
    assert len(called) == 1


@pytest.mark.parametrize("address", ["224.0.0.1", "ff0e::1", "2002:7f00:1::1", "::ffff:8.8.8.8"])
def test_special_address_ranges_are_rejected(address):
    with pytest.raises(web_mod.FetchPolicyError):
        _guard_url(f"http://[{address}]/" if ":" in address else f"http://{address}/")


def test_empty_and_invalid_dns_answers_fail_closed(monkeypatch):
    for infos in ([], [(2, 1, 6, "", ("invalid", 443))]):
        monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *args, **kwargs: infos)
        with pytest.raises(web_mod.FetchPolicyError):
            _guard_url("https://example.com/")


def test_fetch_rejects_compressed_response():
    def handler(request):
        import gzip
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"content-encoding": "gzip"}, content=gzip.compress(b"content"))

    with pytest.raises(ValueError, match="压缩响应"):
        asyncio.run(_direct_fetch("https://example.com/", transport=httpx.MockTransport(handler)))


def test_html_title_is_bounded():
    title, _ = web_mod._html_to_text("<title>" + "x" * 100_000 + "</title><p>hello</p>")
    assert len(title) == 1000


@pytest.mark.asyncio
async def test_dns_does_not_block_event_loop_or_exceed_deadline(monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(web_mod, "FETCH_TIMEOUT", 0.05)
    def slow_resolve(*args):
        release.wait(1)
        return "https://example.com/", "93.184.216.34"
    monkeypatch.setattr(web_mod, "_resolve_target", slow_resolve)
    try:
        with pytest.raises(TimeoutError):
            await _direct_fetch("https://example.com/", transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    finally:
        release.set()


def _doh_response(name, qtype, answers=None):
    return {"Status": 0, "TC": False, "Question": [{"name": name + ".", "type": qtype}],
            "Answer": answers or []}


def test_doh_cname_both_families_and_empty_family(monkeypatch):
    calls = []
    def query(client, name, qtype):
        calls.append((name, qtype))
        if name == "example.com":
            return _doh_response(name, qtype, [{"name": name + ".", "type": 5, "data": "target.example.com."}])
        return _doh_response(name, qtype, [{"name": name, "type": 1, "data": "8.8.8.8"}] if qtype == 1 else [])
    monkeypatch.setattr(web_mod, "_cloudflare_query", query)
    assert [str(ip) for ip in web_mod._cloudflare_resolve("example.com")] == ["8.8.8.8"]
    assert calls == [("example.com", 1), ("target.example.com", 1), ("example.com", 28), ("target.example.com", 28)]


@pytest.mark.parametrize("change", [
    {"Status": 2}, {"TC": True}, {"TC": None}, {"Question": []}, {"Answer": None},
    {"Answer": [{"name": "example.com.", "type": 1, "data": "127.0.0.1"}]},
    {"Answer": [{"name": "example.com.", "type": 1, "data": "198.18.0.1"}]},
    {"Answer": [{"name": "other.com.", "type": 1, "data": "8.8.8.8"}]},
    {"Answer": [{"name": "example.com.", "type": 5, "data": "example.com."}]},
    {"Answer": [{"name": "example.com.", "type": 1, "data": "bad"}]},
    {"Answer": [{"name": "example.com.", "type": 28, "data": "64:ff9b::808:808"}]},
])
def test_doh_malformed_or_unsafe_fails_closed(monkeypatch, change):
    def query(client, name, qtype):
        response = _doh_response(name, qtype)
        response.update(change)
        return response
    monkeypatch.setattr(web_mod, "_cloudflare_query", query)
    with pytest.raises(web_mod.FetchPolicyError):
        web_mod._cloudflare_resolve("example.com")


def test_fake_mixed_fallback_answers_are_rejected(monkeypatch):
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("198.18.0.1") + _addr_info("10.0.0.1"))
    def unavailable(host):
        raise web_mod.ResolverUnavailable()
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", unavailable)
    with pytest.raises(web_mod.FetchPolicyError):
        _guard_url("https://example.com/")


def test_doh_bootstrap_transport_and_target_pin(monkeypatch):
    import json
    import ssl
    from httpcore._backends.sync import SyncBackend
    from httpcore._backends.auto import AutoBackend
    calls, writes, resolutions = [], [], []
    class Stream:
        def __init__(self):
            self.request = b""
            self.read_done = False
        def start_tls(self, ssl_context, server_hostname, timeout=None):
            calls.append(("tls", server_hostname, ssl_context.check_hostname, ssl_context.verify_mode))
            return self
        def write(self, data, timeout=None):
            self.request += data
            writes.append(data)
        def read(self, max_bytes, timeout=None):
            if self.read_done:
                return b""
            self.read_done = True
            qtype = 28 if b"type=28" in self.request else 1
            answers = [{"name": "example.com.", "type": 1, "data": "8.8.8.8"}] if qtype == 1 else []
            body = json.dumps(_doh_response("example.com", qtype, answers)).encode()
            return b"HTTP/1.1 200 OK\r\nContent-Type: application/dns-json\r\nConnection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
        def close(self): pass
        def get_extra_info(self, info): return None
    def connect(self, host, port, **kwargs):
        calls.append(("tcp", host, port))
        return Stream()
    def dns(host, port, proto=None):
        resolutions.append(host)
        return _addr_info("198.18.0.1" if len(resolutions) == 1 else "127.0.0.1", port)
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", dns)
    monkeypatch.setattr(SyncBackend, "connect_tcp", connect)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8888")
    result = web_mod._resolve_target("https://example.com/")
    assert result == ("https://example.com/", "8.8.8.8")
    assert resolutions == []
    assert [c for c in calls if c[0] == "tcp"] == [("tcp", "1.1.1.1", 443)] * 2
    assert [c for c in calls if c[0] == "tls"] == [("tls", "cloudflare-dns.com", True, ssl.CERT_REQUIRED)] * 2
    assert b"Host: cloudflare-dns.com\r\n" in b"".join(writes)


@pytest.mark.parametrize("response", [
    httpx.Response(302, headers={"location": "https://evil.example/"}),
    httpx.Response(500),
    httpx.Response(200, content=b"not json", headers={"content-type": "application/dns-json"}),
    httpx.Response(200, content=b"{}", headers={"content-type": "text/html"}),
])
def test_doh_transport_rejects_redirect_and_invalid_response(response):
    with httpx.Client(transport=httpx.MockTransport(lambda request: response), follow_redirects=False, trust_env=False) as client:
        with pytest.raises((web_mod.FetchPolicyError, ValueError)):
            web_mod._cloudflare_query(client, "example.com", 1)


def test_doh_primary_ignores_system_dns(monkeypatch):
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: [web_mod.ipaddress.ip_address("8.8.8.8")])
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: pytest.fail("system DNS must not be used"))
    assert web_mod._resolve_target("https://example.com/")[1] == "8.8.8.8"


@pytest.mark.parametrize("answer,accepted", [("9.9.9.9", True), ("198.18.0.1", False), ("127.0.0.1", False)])
def test_system_fallback_only_on_transport_unavailability(monkeypatch, answer, accepted):
    def unavailable(host):
        raise web_mod.ResolverUnavailable()
    def hostname_unavailable(host):
        raise web_mod.ResolverUnavailable()
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", unavailable)
    # fake-IP 的受控 DoH 复核由 test_fake_ip_system_dns_is_rechecked_by_hostname_doh
    # 单独覆盖；这里显式模拟复核不可用，避免用例依赖真实外网可达性。
    monkeypatch.setattr(web_mod, "_hostname_doh_resolve", hostname_unavailable)
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info(answer))
    if accepted:
        assert web_mod._resolve_target("https://example.com/")[1] == answer
    else:
        with pytest.raises(web_mod.FetchPolicyError):
            _guard_url("https://example.com/")


def test_fake_ip_system_dns_is_rechecked_by_hostname_doh(monkeypatch):
    # Android fake-IP: local DNS returns a reserved address; re-resolve through
    # controlled DoH and connect only to the validated public answer.
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: (_ for _ in ()).throw(web_mod.ResolverUnavailable()))
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("198.18.0.40"))
    seen = []

    def host_query(client, endpoint, name, qtype, content_types):
        seen.append((endpoint, name, qtype))
        answers = [{"name": "example.com.", "type": 1, "data": "93.184.216.34"}] if qtype == 1 else []
        return _doh_response("example.com", qtype, answers)

    monkeypatch.setattr(web_mod, "_host_doh_query", host_query)
    assert web_mod._resolve_target("https://example.com/") == ("https://example.com/", "93.184.216.34")
    assert seen == [
        ("https://cloudflare-dns.com/dns-query", "example.com", 1),
        ("https://cloudflare-dns.com/dns-query", "example.com", 28),
    ]


@pytest.mark.parametrize("answers", [
    ("10.0.0.1",),
    ("127.0.0.1",),
    ("93.184.216.34", "10.0.0.1"),
])
def test_fake_ip_hostname_doh_rejects_non_public_answers(monkeypatch, answers):
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: (_ for _ in ()).throw(web_mod.ResolverUnavailable()))
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("198.18.0.40"))

    def host_query(client, endpoint, name, qtype, content_types):
        records = [{"name": "example.com.", "type": 1, "data": ip} for ip in answers] if qtype == 1 else []
        return _doh_response("example.com", qtype, records)

    monkeypatch.setattr(web_mod, "_host_doh_query", host_query)
    with pytest.raises(web_mod.FetchPolicyError) as excinfo:
        _guard_url("https://example.com/")
    assert "本机 DNS 返回 fake-IP 保留段，DoH 复核失败" in str(excinfo.value)
    assert "非公网" in str(excinfo.value)


def test_fake_ip_doh_failure_is_clear_and_never_requests_target(monkeypatch):
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: (_ for _ in ()).throw(web_mod.ResolverUnavailable()))
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("198.18.0.40"))
    monkeypatch.setattr(
        web_mod, "_host_doh_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ConnectError("blocked")),
    )
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(200, text="unexpected")

    with pytest.raises(web_mod.FetchPolicyError) as excinfo:
        asyncio.run(_direct_fetch("https://example.com/", transport=httpx.MockTransport(handler)))
    assert "本机 DNS 返回 fake-IP 保留段，DoH 复核失败" in str(excinfo.value)
    assert calls == []


def test_tool_fake_ip_doh_failure_is_safety_error_without_remote_fallback(monkeypatch):
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: (_ for _ in ()).throw(web_mod.ResolverUnavailable()))
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("198.18.0.40"))
    monkeypatch.setattr(
        web_mod, "_host_doh_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(httpx.ConnectError("blocked")),
    )

    class Remote:
        async def fetch(self, url):
            pytest.fail("fake-IP DoH failure must not be sent to remote fallback")

    result = asyncio.run(WebFetchTool().run(
        {"url": "https://example.com/"}, _ctx(SimpleNamespace(search_client=Remote()))
    ))
    assert result.is_error
    assert "本机 DNS 返回 fake-IP 保留段，DoH 复核失败" in result.content
    assert "安全原因，未发送到远端 Fetch API" in result.content


def test_non_fake_system_fallback_skips_doh_recheck(monkeypatch):
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", lambda host: (_ for _ in ()).throw(web_mod.ResolverUnavailable()))
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("93.184.216.34"))
    monkeypatch.setattr(web_mod, "_hostname_doh_resolve", lambda host: pytest.fail("non-fake path must be unchanged"))
    assert web_mod._resolve_target("https://example.com/")[1] == "93.184.216.34"


@pytest.mark.parametrize("change", [{"Status": 2}, {"Answer": [{"name": "example.com", "type": 1, "data": "127.0.0.1"}]}, {"Question": []}])
def test_doh_malformed_never_falls_back(monkeypatch, change):
    def query(client, name, qtype):
        response = _doh_response(name, qtype)
        response.update(change)
        return response
    monkeypatch.setattr(web_mod, "_cloudflare_query", query)
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: pytest.fail("unsafe answer must not fall back"))
    with pytest.raises(web_mod.FetchPolicyError):
        _guard_url("https://example.com/")


@pytest.mark.parametrize("error", [ValueError("bad JSON"), httpx.RemoteProtocolError("bad HTTP")])
def test_doh_malformed_transport_response_never_falls_back(monkeypatch, error):
    def query(client, name, qtype):
        raise error
    monkeypatch.setattr(web_mod, "_cloudflare_query", query)
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: pytest.fail("malformed response must not fall back"))
    with pytest.raises(web_mod.FetchPolicyError):
        _guard_url("https://example.com/")


def test_doh_cname_transport_failure_falls_back(monkeypatch):
    def query(client, name, qtype):
        raise httpx.ConnectError("unavailable")
    monkeypatch.setattr(web_mod, "_cloudflare_query", query)
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("9.9.9.9"))
    assert web_mod._resolve_target("https://example.com/")[1] == "9.9.9.9"


def test_fake_dns_redirect_is_rechecked_and_pinned(monkeypatch):
    monkeypatch.setattr(web_mod.socket, "getaddrinfo", lambda *a, **k: _addr_info("198.18.0.2"))
    resolved, sent = [], []
    def resolve(host):
        resolved.append(host)
        return [web_mod.ipaddress.ip_address("8.8.8.8" if host == "example.com" else "1.0.0.1")]
    monkeypatch.setattr(web_mod, "_cloudflare_resolve", resolve)
    def handler(request):
        sent.append((request.url.host, request.headers["host"], request.extensions["sni_hostname"]))
        return httpx.Response(302, headers={"location": "https://other.com/"}) if len(sent) == 1 else httpx.Response(200, text="ok")
    assert asyncio.run(_direct_fetch("https://example.com/", transport=httpx.MockTransport(handler)))["text"] == "ok"
    assert resolved == ["example.com", "other.com"]
    assert sent == [("8.8.8.8", "example.com", "example.com"), ("1.0.0.1", "other.com", "other.com")]


def test_tool_timeout_error_is_explained(monkeypatch):
    async def timed_out(url):
        raise TimeoutError()
    monkeypatch.setattr(web_mod, "_direct_fetch", timed_out)
    result = asyncio.run(WebFetchTool().run({"url": "https://example.com/"}, _ctx()))
    assert result.is_error and "抓取超时" in result.content
