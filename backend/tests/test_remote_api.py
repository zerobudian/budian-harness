from __future__ import annotations


def test_remote_endpoint_is_explicitly_unimplemented(client):
    response = client.get("/api/remote")

    assert response.status_code == 501
    assert response.json() == {"detail": "此功能开发中"}


def test_remote_endpoint_does_not_pretend_to_work(client):
    response = client.get("/api/remote")
    body = response.json()

    # No fake devices/sessions payload: the endpoint only reports the gap.
    assert set(body) == {"detail"}
