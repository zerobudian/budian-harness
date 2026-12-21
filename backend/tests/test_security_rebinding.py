"""安全回归：DNS 重绑定 Host 白名单 + WebSocket Origin + events 边界 + 安全响应头。

对应 2026-12-06 边界审计：
- F-01 [HIGH] Origin==Host 判定可被 DNS 重绑定绕过（Host 由浏览器按访问域名填写）。
- F-02 [MED]  无 token 模式 WebSocket 不校验 Origin（跨站 WebSocket 劫持）。
- F-04 [LOW]  events?after 超过 int64 触发 OverflowError -> HTTP 500。
- F-07 [LOW]  缺 CSP / X-Frame-Options / nosniff 安全响应头。
"""
from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.settings_store import FileSecretStore


def _client(tmp_path: pathlib.Path, **overrides) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False, **overrides)
    return TestClient(
        create_app(settings, provider=MockProvider(), secrets=FileSecretStore(settings.data_dir))
    )


# ---------------------------------------------------------------- F-01 宿主白名单


def test_forged_host_with_matching_origin_is_rejected(tmp_path):
    """DNS 重绑定形态：Host 与 Origin 同时是攻击者域名，旧实现返回 200，现在必须 403。"""
    with _client(tmp_path) as client:
        # 诚实本机访问不受影响（TestClient 的进程内 Host 为 testserver）。
        assert client.get("/api/models").status_code == 200
        assert client.get("/api/models", headers={"Origin": "http://testserver"}).status_code == 200

        forged_host = {"Host": "evil.example:8787"}
        for headers in (
            forged_host,
            {**forged_host, "Origin": "http://evil.example:8787"},
            {**forged_host, "Origin": "http://testserver"},
        ):
            response = client.get("/api/models", headers=headers)
            assert response.status_code == 403, headers
            assert response.json()["detail"] == "host not allowed"

        # 写操作同样拒绝（防止重绑定后建会话/投提示词/RCE）。
        assert (
            client.post("/api/sessions", json={}, headers={**forged_host, "Origin": "http://evil.example:8787"}).status_code
            == 403
        )


def test_loopback_and_configured_hosts_are_allowed(tmp_path, monkeypatch):
    monkeypatch.setenv("BUDIAN_ALLOWED_HOSTS", "mybox.local")
    with _client(tmp_path) as client:
        for host, origin in (
            ("127.0.0.1:8787", "http://127.0.0.1:8787"),
            ("localhost:8787", "http://localhost:8787"),
            ("[::1]:8787", "http://[::1]:8787"),
            ("mybox.local:8787", "http://mybox.local:8787"),
        ):
            response = client.get("/api/models", headers={"Host": host, "Origin": origin})
            assert response.status_code == 200, (host, response.text)
            assert response.headers["access-control-allow-origin"] == origin

        # 白名单主机 + 异源 Origin 仍按跨域拒绝。
        assert (
            client.get("/api/models", headers={"Host": "127.0.0.1:8787", "Origin": "http://evil.example"}).status_code
            == 403
        )


def test_forged_host_is_rejected_even_for_health_and_unknown_paths(tmp_path):
    with _client(tmp_path) as client:
        assert client.get("/api/health", headers={"Host": "evil.example:8787"}).status_code == 403
        assert client.get("/nope", headers={"Host": "evil.example:8787"}).status_code == 403


# ---------------------------------------------------------------- F-02 WS Origin


def test_websocket_rejects_foreign_origin_without_token(tmp_path):
    with _client(tmp_path) as client:
        sid = client.post("/api/sessions", json={"title": "ws"}).json()["id"]

        # 非浏览器客户端（无 Origin）仍允许：CLI / 测试 / 重连回放。
        with client.websocket_connect(f"/ws/sessions/{sid}") as socket:
            socket.send_json({"type": "ping"})
            while socket.receive_json().get("type") != "pong":
                pass

        # 浏览器同源（TestClient 进程内 Host=testserver）允许。
        with client.websocket_connect(
            f"/ws/sessions/{sid}", headers={"Origin": "http://testserver"}
        ) as socket:
            socket.send_json({"type": "ping"})
            while socket.receive_json().get("type") != "pong":
                pass

        # 异源 Origin -> 先 accept 再 close(1008)：客户端可观察标准策略违规关闭码，
        # 且 accept 后立即关闭、不订阅事件不回放历史。
        with client.websocket_connect(
            f"/ws/sessions/{sid}", headers={"Origin": "http://evil.example"}
        ) as socket:
            with pytest.raises(WebSocketDisconnect) as excinfo:
                socket.receive_json()
            assert excinfo.value.code == 1008

        # DNS 重绑定形态：Host 与 Origin 同为攻击者域名 -> 握手前拒绝（HTTP 403）。
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                f"/ws/sessions/{sid}",
                headers={"Host": "evil.example:8787", "Origin": "http://evil.example:8787"},
            ):
                pass


def test_websocket_token_mode_still_works(tmp_path):
    """token 模式的既有鉴权语义不能被新增校验破坏。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False, api_token="tok")
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        sid = client.post("/api/sessions", json={}, headers={"Authorization": "Bearer tok"}).json()["id"]
        with client.websocket_connect(
            f"/ws/sessions/{sid}", headers={"Authorization": "Bearer tok"}
        ) as socket:
            socket.send_json({"type": "ping"})
            while socket.receive_json().get("type") != "pong":
                pass
        with client.websocket_connect(f"/ws/sessions/{sid}") as socket:
            with pytest.raises(WebSocketDisconnect) as excinfo:
                socket.receive_json()
            assert excinfo.value.code == 4401


# ---------------------------------------------------------------- F-04 events 边界


def test_events_after_is_bounded_instead_of_overflowing(tmp_path):
    with _client(tmp_path) as client:
        sid = client.post("/api/sessions", json={"title": "ev"}).json()["id"]
        store = client.app.state.store
        for index in range(2000):
            store.append_event(sid, "plan.updated", {"items": [{"id": f"p{index}"}]})
        total = store.last_seq(sid)
        assert total == 2001
        base = f"/api/sessions/{sid}/events"

        head = client.get(base, params={"after": 0})
        assert head.status_code == 200
        assert [e["seq"] for e in head.json()["events"]] == list(range(1, 501))
        assert len(head.json()["events"]) == 500
        assert head.json()["last_seq"] == total
        tail = client.get(base, params={"after": 2**63 - 1})
        assert tail.status_code == 200
        assert tail.json() == {"events": [], "last_seq": total}
        # 越界（>= 2^63，旧实现 OverflowError -> 500）与负数现在都是 422。
        for bad in (2**63, 2**70, 10**40):
            response = client.get(base, params={"after": bad})
            assert response.status_code == 422, (bad, response.text)
        assert client.get(base, params={"after": -1}).status_code == 422
        # limit 由 store 层 clamp 到 [1, 2000]，并实际返回对应条数。
        tiny = client.get(base, params={"limit": -1})
        assert tiny.status_code == 200
        assert [e["seq"] for e in tiny.json()["events"]] == [1]
        huge = client.get(base, params={"limit": 10**9})
        assert huge.status_code == 200
        huge_events = huge.json()["events"]
        assert len(huge_events) == 2000
        assert huge_events[0]["seq"] == 1 and huge_events[-1]["seq"] == 2000
        assert huge.json()["last_seq"] == total
        window = client.get(base, params={"after": 2, "limit": 10**9})
        assert window.status_code == 200
        window_events = window.json()["events"]
        assert len(window_events) == 1999
        assert window_events[0]["seq"] == 3 and window_events[-1]["seq"] == 2001


# ---------------------------------------------------------------- F-07 安全响应头


def test_security_headers_are_applied(tmp_path):
    with _client(tmp_path) as client:
        response = client.get("/api/health")
        csp = response.headers["content-security-policy"]
        assert "default-src 'self'" in csp
        assert "script-src 'self'" in csp
        assert "style-src 'self' 'unsafe-inline'" in csp
        assert "ws://127.0.0.1:*" in csp
        assert "connect-src 'self'" in csp
        assert "ipc:" in csp and "http://ipc.localhost" in csp
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"

        # 403 拒绝响应也带安全头。
        denied = client.get("/api/models", headers={"Host": "evil.example:8787"})
        assert denied.status_code == 403
        assert denied.headers["x-content-type-options"] == "nosniff"
        assert "default-src 'self'" in denied.headers["content-security-policy"]


def test_base_url_change_with_retained_key_returns_warning(tmp_path):
    """Z-20（F-05）：换 base_url 且不重填 Key 时，响应必须显式警告 Key 将发往新地址。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        put = client.put("/api/providers/opencode", json={
            "name": "OpenCode Go", "protocol": "openai-chat",
            "base_url": "https://opencode.ai/inference/go", "enabled": True,
            "models": [{"id": "glm-5.3", "name": "GLM-5.3", "context": 1000000,
                        "image": True, "native_search": False, "efforts": ["low", "high", "max"]}],
            "api_key": "sk-original",
        })
        assert put.status_code == 200, put.text
        assert "warning" not in put.json()
        # 同一 base_url 重发（例如只改名字）：无警告
        again = client.put("/api/providers/opencode", json={
            "name": "OpenCode Go 2", "protocol": "openai-chat",
            "base_url": "https://opencode.ai/inference/go", "enabled": True,
            "models": [{"id": "glm-5.3", "name": "GLM-5.3", "context": 1000000,
                        "image": True, "native_search": False, "efforts": ["low", "high", "max"]}],
        })
        assert again.status_code == 200 and "warning" not in again.json()
        # 换 base_url 不带 Key：必须警告（Key 会被发往新地址）
        hijack = client.put("/api/providers/opencode", json={
            "name": "OpenCode Go 2", "protocol": "openai-chat",
            "base_url": "https://attacker.example/v1", "enabled": True,
            "models": [{"id": "glm-5.3", "name": "GLM-5.3", "context": 1000000,
                        "image": True, "native_search": False, "efforts": ["low", "high", "max"]}],
        })
        assert hijack.status_code == 200, hijack.text
        assert "warning" in hijack.json() and "新地址" in hijack.json()["warning"]


def test_csp_header_has_no_bracketed_ipv6_ws_source(tmp_path):
    """Z-59：ws://[::1]:* 这类方括号 IPv6 源被浏览器判非法，头里不得出现。"""
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        response = client.get("/api/health")
        csp = response.headers.get("content-security-policy", "")
        assert "[::" not in csp, csp
        assert "ipc:" in csp and "http://ipc.localhost" in csp
        assert "ws://127.0.0.1:*" in csp or "connect-src 'self'" in csp
