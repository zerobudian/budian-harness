from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.lan_share import (
    LAN_DEVICE_COOKIE,
    LAN_SESSION_COOKIE,
    LanShareManager,
)
from budian_harness.providers import MockProvider

LAN_IP = "192.168.1.23"
CODE_RE = re.compile(r"^[A-Z0-9]{3}-[A-Z0-9]{3}$")


def _make_app(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        host="0.0.0.0",
        retry_attempts=1,
        retry_delay=0,
    )
    return create_app(
        settings,
        provider=MockProvider(),
        lan_addresses=lambda: [LAN_IP],
    )


@pytest.fixture()
def lan_app(tmp_path):
    app = _make_app(tmp_path)
    with TestClient(app) as local:
        yield app, local


def _remote(app, ip="192.168.1.50"):
    return TestClient(
        app,
        client=(ip, 50000),
        base_url=f"http://{LAN_IP}:8787",
    )


def _code(local):
    return local.get("/api/remote").json()["pairing_code"]


def _enable(local, max_online=3):
    response = local.post("/api/remote/enable", json={"max_online": max_online})
    assert response.status_code == 200, response.text
    return response.json()


def _pair(local, ip, name, code=None, *, follow=False):
    remote = _remote(_app_of(local), ip)
    response = remote.post(
        "/lan-pair",
        data={"code": code if code is not None else _code(local), "device_name": name},
        follow_redirects=follow,
    )
    if response.status_code == 303:
        remote.cookies.update(response.cookies)
    return remote, response


def _app_of(local):
    # TestClient exposes .app; keeps _pair call sites short.
    return local.app


def test_enable_reports_address_and_code_stays_valid_within_15_minutes(lan_app):
    app, local = lan_app
    state = _enable(local)

    assert state["enabled"] is True
    assert state["available"] is True
    assert state["bind_required"] is False
    assert state["address"] == f"http://{LAN_IP}:8787"
    assert state["max_online"] == 3
    assert CODE_RE.match(state["pairing_code"])
    assert state["code_ttl_seconds"] == 900
    assert 850 <= state["pairing_code_expires_in"] <= 900
    assert state["online_count"] == 0
    assert state["devices"] == []

    first_code = state["pairing_code"]
    # 大小写不敏感，且允许省略连字符。
    remote, paired = _pair(
        local,
        "192.168.1.50",
        "MacBook Pro",
        code=first_code.lower().replace("-", ""),
    )
    assert paired.status_code == 303
    assert paired.headers["location"] == "/"
    assert remote.cookies.get(LAN_SESSION_COOKIE)
    assert remote.cookies.get(LAN_DEVICE_COOKIE)

    after_pair = local.get("/api/remote").json()
    assert after_pair["online_count"] == 1
    assert after_pair["devices"][0]["name"] == "MacBook Pro"
    assert after_pair["devices"][0]["online"] is True
    # 配对成功不立刻换码：15 分钟内同一配对码可继续给其他设备使用。
    assert after_pair["pairing_code"] == first_code

    second_remote, second = _pair(local, "192.168.1.51", "Second device", code=first_code)
    assert second.status_code == 303
    assert local.get("/api/remote").json()["pairing_code"] == first_code

    rotated = local.post("/api/remote/rotate-code").json()
    assert rotated["pairing_code"] != first_code
    assert CODE_RE.match(rotated["pairing_code"])

    # 已配对会话不因配对码刷新而失效。
    assert remote.get("/api/models").status_code == 200
    assert second_remote.get("/api/models").status_code == 200

    # 旧配对码不能再让新设备加入。
    other = _remote(app, "192.168.1.52")
    response = other.post(
        "/lan-pair",
        data={"code": first_code, "device_name": "Old code"},
        follow_redirects=False,
    )
    assert response.status_code in {400, 401}


def test_state_reports_https_address_and_secure_flag():
    manager = LanShareManager(addresses_provider=lambda: [LAN_IP])

    state = manager.state(port=8787, bind_host="0.0.0.0", scheme="https")

    assert state["address"] == f"https://{LAN_IP}:8787"
    assert state["secure"] is True


def test_remote_api_uses_https_scheme_from_request(tmp_path):
    app = _make_app(tmp_path)
    with TestClient(app, base_url=f"https://{LAN_IP}:8787") as local:
        state = local.get("/api/remote").json()

    assert state["secure"] is True
    assert state["address"] == f"https://{LAN_IP}:8787"


def test_lan_gate_pair_page_and_local_only_controls(lan_app):
    app, local = lan_app
    remote = _remote(app)

    # 共享关闭：API 403、HTML 提示页 403、配对页也关闭。
    assert remote.get("/api/models").status_code == 403
    page = remote.get("/", headers={"Accept": "text/html"})
    assert page.status_code == 403
    assert "局域网共享未开启" in page.text
    assert remote.get("/lan-pair").status_code == 403

    _enable(local)
    unauth = remote.get("/api/models")
    assert unauth.status_code == 401
    assert unauth.json()["detail"] == "lan pairing required"

    redirect = remote.get(
        "/", headers={"Accept": "text/html"}, follow_redirects=False
    )
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "/lan-pair"

    pair_page = remote.get("/lan-pair")
    assert pair_page.status_code == 200
    assert "输入配对码" in pair_page.text
    assert f"ws://{LAN_IP}:8787" in pair_page.headers["content-security-policy"]
    # 表单 POST 需要正确的 Origin；否则 no-referrer 会令浏览器发送 Origin: null。
    assert pair_page.headers["referrer-policy"] == "same-origin"

    wrong = remote.post(
        "/lan-pair",
        data={"code": "ZZZ-999", "device_name": "<b>not markup</b>"},
        follow_redirects=False,
    )
    assert wrong.status_code == 401
    assert "配对码不正确" in wrong.text
    assert "<b>not markup</b>" not in wrong.text
    assert "&lt;b&gt;not markup&lt;/b&gt;" in wrong.text

    remote, paired = _pair(local, "192.168.1.50", "Browser")
    assert paired.status_code == 303
    assert remote.get("/api/models").status_code == 200
    assert remote.get("/api/workspaces").status_code == 200

    # 已配对客户端仍是受限用户：不能开关共享、读取 Key、改供应商或应用更新。
    assert remote.get("/api/remote").status_code == 403
    assert remote.post("/api/remote/disable", json={}).status_code == 403
    assert remote.get("/api/providers/p1/key").status_code == 403
    assert remote.put("/api/providers/p1", json={"name": "x"}).status_code == 403
    assert remote.post("/api/update/apply", json={}).status_code == 403


def test_paired_lan_client_cannot_open_or_reveal_deliverables(lan_app, tmp_path, monkeypatch):
    import tempfile

    app, local = lan_app
    _enable(local)
    remote, paired = _pair(local, "192.168.1.60", "Browser")
    assert paired.status_code == 303

    with tempfile.TemporaryDirectory() as workspace_value:
        workspace = Path(workspace_value)
        target = workspace / "report.md"
        target.write_text("# report\n", encoding="utf-8")
        store = app.state.store
        session = store.create_session(title="交付物", workspace=str(workspace))
        store.append_event(session["id"], "deliverables.presented", {
            "tool_call_id": "call_present",
            "items": [{"id": "dlv_lan", "path": "report.md", "name": "report.md",
                       "size": target.stat().st_size, "mime": "text/markdown"}],
        })
        calls: list[tuple[str, object]] = []
        monkeypatch.setattr("budian_harness.app.open_with_default_app", lambda p: calls.append(("open", p)))
        monkeypatch.setattr("budian_harness.app.reveal_in_file_manager", lambda p: calls.append(("reveal", p)))

        # A paired LAN browser is still a remote client: opening a file on the
        # host machine is a host-only action.
        for action in ("open", "reveal"):
            response = remote.post(
                f"/api/sessions/{session['id']}/deliverables/dlv_lan/{action}", json={}
            )
            assert response.status_code == 403
        assert calls == []

        opened = local.post(f"/api/sessions/{session['id']}/deliverables/dlv_lan/open")
        assert opened.status_code == 200
        assert calls == [("open", target.resolve())]


def test_online_limit_trust_and_disconnect_rejoin_rules(lan_app):
    app, local = lan_app
    _enable(local, max_online=3)

    devices = []
    for index in range(3):
        remote, response = _pair(local, f"192.168.1.{50 + index}", f"Device {index + 1}")
        assert response.status_code == 303
        devices.append(remote)

    state = local.get("/api/remote").json()
    assert state["online_count"] == 3
    assert len([item for item in state["devices"] if item["online"]]) == 3

    # 第四台设备被默认 3 台上限挡住，不会挤掉已有设备。
    fourth = _remote(app, "192.168.1.60")
    response = fourth.post(
        "/lan-pair",
        data={"code": _code(local), "device_name": "Device 4"},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert "上限" in response.text
    assert local.get("/api/remote").json()["online_count"] == 3

    first_id = next(item["id"] for item in state["devices"] if item["name"] == "Device 1")
    assert local.post(f"/api/remote/devices/{first_id}/trust").status_code == 200

    # 已记住设备的浏览器只剩设备 cookie 时，自动恢复会话，且按设备去重计数。
    device_cookie = devices[0].cookies.get(LAN_DEVICE_COOKIE)
    assert device_cookie
    restored = _remote(app, "192.168.1.50")
    restored.cookies.set(LAN_DEVICE_COOKIE, device_cookie)
    assert restored.get("/api/models").status_code == 200
    assert local.get("/api/remote").json()["online_count"] == 3

    # 断开已记住设备：当前会话撤销，但保留信任；下次请求免码自动恢复。
    saved_session = devices[0].cookies.get(LAN_SESSION_COOKIE)
    session_only = _remote(app, "192.168.1.50")
    session_only.cookies.set(LAN_SESSION_COOKIE, saved_session)
    disconnected = local.post(f"/api/remote/devices/{first_id}/disconnect")
    assert disconnected.status_code == 200
    state = disconnected.json()
    assert state["online_count"] == 2
    trusted_offline = next(item for item in state["devices"] if item["id"] == first_id)
    assert trusted_offline["online"] is False
    assert trusted_offline["trusted"] is True
    # 旧会话本身已被撤销（不带设备 cookie 的客户端不能靠旧会话回来）。
    assert session_only.get("/api/models").status_code == 401
    # 信任设备带设备 cookie 下次请求自动恢复，不需要重新配对。
    assert restored.get("/api/models").status_code == 200
    assert local.get("/api/remote").json()["online_count"] == 3

    # 未信任设备被断开后设备记录与会话都清除，必须重新配对。
    state = local.get("/api/remote").json()
    third_id = next(item["id"] for item in state["devices"] if item["name"] == "Device 3")
    third_device_cookie = devices[2].cookies.get(LAN_DEVICE_COOKIE)
    removed = local.post(f"/api/remote/devices/{third_id}/disconnect")
    assert removed.status_code == 200
    assert removed.json()["online_count"] == 2
    assert all(item["id"] != third_id for item in removed.json()["devices"])
    assert devices[2].get("/api/models").status_code == 401
    stale_reader = _remote(app, "192.168.1.52")
    stale_reader.cookies.set(LAN_DEVICE_COOKIE, third_device_cookie)
    assert stale_reader.get("/api/models").status_code == 401

    again = _remote(app, "192.168.1.52")
    response = again.post(
        "/lan-pair",
        data={"code": _code(local), "device_name": "Device 3"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert local.get("/api/remote").json()["online_count"] == 3

    # 信任/取消信任都即时生效；取消免配对后设备仍在线。
    state = local.get("/api/remote").json()
    second_id = next(item["id"] for item in state["devices"] if item["name"] == "Device 2")
    assert local.post(f"/api/remote/devices/{second_id}/trust").status_code == 200
    state = local.get("/api/remote").json()
    second = next(item for item in state["devices"] if item["id"] == second_id)
    assert second["trusted"] is True
    assert local.delete(f"/api/remote/devices/{second_id}/trust").status_code == 200
    state = local.get("/api/remote").json()
    second = next(item for item in state["devices"] if item["id"] == second_id)
    assert second["online"] is True
    assert second["trusted"] is False

    # 调低上限会断开超出部分的设备，在线数立刻收敛。
    lowered = local.patch("/api/remote", json={"max_online": 1})
    assert lowered.status_code == 200
    assert lowered.json()["max_online"] == 1
    assert lowered.json()["online_count"] == 1
    assert local.patch("/api/remote", json={"max_online": 0}).status_code == 400
    assert local.patch("/api/remote", json={"max_online": 11}).status_code == 400


def test_pairing_failures_are_rate_limited_per_ip(lan_app):
    app, local = lan_app
    _enable(local)
    remote = _remote(app, "192.168.1.77")
    for _ in range(15):
        response = remote.post(
            "/lan-pair",
            data={"code": "ZZZ-999"},
            follow_redirects=False,
        )
        assert response.status_code == 401

    locked = remote.post(
        "/lan-pair",
        data={"code": _code(local)},
        follow_redirects=False,
    )
    assert locked.status_code == 429
    assert locked.headers.get("retry-after")

    # 单 IP 限速不能挡住其他设备使用仍然有效的配对码。
    other = _remote(app, "192.168.1.78")
    response = other.post(
        "/lan-pair",
        data={"code": _code(local), "device_name": "Other IP"},
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_websocket_gate_and_active_connection_follows_share_state(lan_app):
    app, local = lan_app
    session_id = local.post("/api/sessions", json={"title": "LAN ws"}).json()["id"]
    url = f"/ws/sessions/{session_id}"
    remote = _remote(app)
    ws_headers = {
        "host": f"{LAN_IP}:8787",
        "origin": f"http://{LAN_IP}:8787",
    }

    with remote.websocket_connect(url, headers=ws_headers) as websocket:
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()
        assert closed.value.code == 4403

    _enable(local)
    with remote.websocket_connect(url, headers=ws_headers) as websocket:
        with pytest.raises(WebSocketDisconnect) as closed:
            websocket.receive_json()
        assert closed.value.code == 4401

    paired, response = _pair(local, "192.168.1.50", "Live device")
    assert response.status_code == 303

    # Starlette 的 WebSocketTestSession 不像 HTTP 请求那样自动携带 cookie jar，
    # 真实浏览器握手会自动带 Cookie；这里显式模拟它。
    paired_headers = dict(ws_headers)
    paired_headers["cookie"] = "; ".join(
        f"{name}={value}" for name, value in paired.cookies.items()
    )
    with paired.websocket_connect(url, headers=paired_headers) as websocket:
        assert local.post("/api/remote/disable").status_code == 200
        with pytest.raises(WebSocketDisconnect) as closed:
            # 连接建立后会先回放历史事件，读到守护任务发出的关闭帧为止。
            for _ in range(1000):
                websocket.receive_json()
        assert closed.value.code == 4403


def test_shared_workspace_list_is_visible_to_lan_clients(lan_app, tmp_path):
    app, local = lan_app
    first = tmp_path / "project-a"
    first.mkdir()
    created = local.post("/api/workspaces", json={"path": str(first), "create": False})
    assert created.status_code == 200
    assert str(first.resolve()) in local.get("/api/workspaces").json()["workspaces"]

    _enable(local)
    remote, response = _pair(local, "192.168.1.50", "LAN browser")
    assert response.status_code == 303
    assert str(first.resolve()) in remote.get("/api/workspaces").json()["workspaces"]

    second = tmp_path / "lan-created-project"
    made = remote.post("/api/workspaces", json={"path": str(second), "create": True})
    assert made.status_code == 200
    assert made.json()["created"] is True
    assert str(second.resolve()) in local.get("/api/workspaces").json()["workspaces"]


def test_code_is_valid_for_15_minutes_and_active_session_survives_rotation():
    clock = [1000.0]
    manager = LanShareManager(
        now=lambda: clock[0],
        addresses_provider=lambda: [LAN_IP],
    )
    manager.enable()
    code = manager.pairing_code
    session, _device = manager.pair_with_code(
        code,
        device_id=None,
        device_name="Long lived",
        user_agent="",
        peer_ip="192.168.1.50",
    )
    assert manager.pairing_code == code

    # 持续有心跳：每 60 秒 touch 一次，到第 899 秒配对码仍然有效、设备仍在线。
    for _ in range(14):
        clock[0] += 60
        assert manager.touch_session(session.token) is True
    clock[0] += 59
    assert manager.touch_session(session.token) is True
    before = manager.state(port=8787, bind_host="0.0.0.0")
    assert before["pairing_code"] == code
    assert before["online_count"] == 1

    # 到 900 秒自动换码；活跃会话不因换码而掉线。
    clock[0] += 1
    assert manager.touch_session(session.token) is True
    after = manager.state(port=8787, bind_host="0.0.0.0")
    assert after["pairing_code"] != code
    assert after["online_count"] == 1
    assert manager.touch_session(session.token) is True
