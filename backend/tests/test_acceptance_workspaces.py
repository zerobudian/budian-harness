"""PRD §3：工作区可选择文件夹或创建文件夹（POST /api/workspaces）。"""

from __future__ import annotations

from pathlib import Path


def test_create_workspace_directory(client, tmp_path: Path):
    target = tmp_path / "projects" / "brand-new"
    response = client.post("/api/workspaces", json={"path": str(target), "create": True})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["created"] is True
    assert Path(payload["path"]).is_dir()
    assert Path(payload["path"]) == target.resolve()


def test_existing_workspace_directory_is_reused(client, tmp_path: Path):
    existing = tmp_path / "existing"
    existing.mkdir()
    response = client.post("/api/workspaces", json={"path": str(existing)})
    assert response.status_code == 200, response.text
    assert response.json()["created"] is False


def test_workspace_requires_absolute_path(client, tmp_path: Path):
    response = client.post("/api/workspaces", json={"path": "relative/dir"})
    assert response.status_code == 400
    assert "绝对路径" in response.json()["detail"]


def test_workspace_rejects_file_path(client, tmp_path: Path):
    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    response = client.post("/api/workspaces", json={"path": str(file_path)})
    assert response.status_code == 400
    assert "不是目录" in response.json()["detail"]


def test_missing_workspace_without_create_is_404(client, tmp_path: Path):
    response = client.post(
        "/api/workspaces", json={"path": str(tmp_path / "nope"), "create": False}
    )
    assert response.status_code == 404
