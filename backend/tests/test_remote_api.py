from __future__ import annotations


def test_remote_endpoint_reports_real_lan_share_state(client):
    response = client.get("/api/remote")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is False
    assert body["max_online"] == 3
    assert body["pairing_code"] == ""
    assert body["devices"] == []
    # 测试配置只监听回环地址：不伪装成可接受的局域网服务。
    assert body["bind_required"] is True
    assert body["available"] is False


def test_remote_enable_refuses_loopback_only_service(client):
    response = client.post("/api/remote/enable", json={"max_online": 3})
    assert response.status_code == 409
    assert "只监听本机" in response.json()["detail"]
    assert "此功能开发中" not in response.text
