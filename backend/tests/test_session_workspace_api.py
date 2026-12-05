from __future__ import annotations


def _create(client, **payload):
    return client.post("/api/sessions", json=payload)


def test_create_session_accepts_existing_absolute_dir(client, tmp_path):
    response = _create(client, title="workspace", workspace=str(tmp_path))
    assert response.status_code == 200
    assert response.json()["workspace"] == str(tmp_path)


def test_create_session_stores_workspace_verbatim(client, tmp_path):
    raw = f"{tmp_path}/"  # 带尾斜杠也原样保存，不做规范化
    response = _create(client, title="verbatim", workspace=raw)
    assert response.status_code == 200
    assert response.json()["workspace"] == raw


def test_create_session_without_workspace_keeps_none(client):
    response = _create(client, title="no workspace")
    assert response.status_code == 200
    assert response.json()["workspace"] is None


def test_create_session_rejects_relative_path(client):
    response = _create(client, title="relative", workspace="some/relative/dir")
    assert response.status_code == 400
    assert "绝对路径" in response.json()["detail"]


def test_create_session_rejects_missing_directory(client, tmp_path):
    response = _create(client, title="missing", workspace=f"{tmp_path}/does-not-exist")
    assert response.status_code == 400
    assert "目录不存在" in response.json()["detail"]


def test_create_session_rejects_file_path(client, tmp_path):
    target = tmp_path / "notes.txt"
    target.write_text("hello", encoding="utf-8")
    response = _create(client, title="file", workspace=str(target))
    assert response.status_code == 400
    assert "目录不存在" in response.json()["detail"]


def test_create_session_rejects_empty_workspace(client):
    response = _create(client, title="empty", workspace="")
    assert response.status_code == 400
    response = _create(client, title="blank", workspace="   ")
    assert response.status_code == 400


def test_create_session_failure_writes_no_session(client):
    before = client.get("/api/sessions").json()["sessions"]
    response = _create(client, title="bad", workspace="relative/dir")
    assert response.status_code == 400
    after = client.get("/api/sessions").json()["sessions"]
    assert len(after) == len(before)
