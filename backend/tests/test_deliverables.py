from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.settings_store import MemorySecretStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.present import PresentFilesTool


def _ctx(
    tmp_path: Path,
    events: list[tuple[str, dict]],
    *,
    workspace: Path | None = None,
    data_dir: Path | None = None,
) -> ToolContext:
    workspace = workspace or (tmp_path / "ws")
    workspace.mkdir(exist_ok=True)
    data_dir = data_dir or (tmp_path / "data")
    data_dir.mkdir(exist_ok=True)
    return ToolContext(
        session_id="ses_test",
        run_id="run_test",
        workspace=workspace,
        store=None,
        tool_call_id="call_present",
        data_dir=data_dir,
        emit=lambda event_type, data: events.append((event_type, data)),
    )


async def test_present_files_emits_deliverables_for_workspace_file(tmp_path):
    ctx = _ctx(tmp_path, events := [])
    report = ctx.workspace / "out" / "report.md"
    report.parent.mkdir()
    report.write_text("# 报告\n", encoding="utf-8")

    result = await PresentFilesTool().run({"files": [{"path": "out/report.md", "description": "周报"}]}, ctx)

    assert not result.is_error
    assert "report.md" in result.content
    assert len(events) == 1
    event_type, data = events[0]
    assert event_type == "deliverables.presented"
    assert data["tool_call_id"] == "call_present"
    item = data["items"][0]
    assert item["path"] == "out/report.md"
    assert item["name"] == "report.md"
    assert item["size"] == report.stat().st_size
    assert item["mime"].startswith("text/markdown")
    assert item["description"] == "周报"


async def test_present_files_rejects_paths_outside_workspace(tmp_path):
    ctx = _ctx(tmp_path, events := [])
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    ctx.workspace.joinpath("inside.txt").write_text("ok", encoding="utf-8")
    (ctx.workspace / "sub").mkdir()

    for raw in ("../outside.txt", str(outside), ".", "sub", "missing.txt"):
        result = await PresentFilesTool().run({"files": [{"path": raw}]}, ctx)
        assert result.is_error, raw
    assert events == []


async def test_present_files_rejects_data_dir_and_oversized(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, events := [])
    secret = ctx.data_dir / "secrets.json"
    secret.write_text("{}", encoding="utf-8")
    big = ctx.workspace / "big.bin"
    big.write_bytes(b"0" * 64)

    result = await PresentFilesTool().run({"files": [{"path": str(secret)}]}, ctx)
    assert result.is_error
    assert events == []

    monkeypatch.setattr("budian_harness.tools.present.MAX_PRESENTED_BYTES", 32)
    result = await PresentFilesTool().run({"files": [{"path": str(big)}]}, ctx)
    assert result.is_error
    assert events == []


async def test_present_files_rejects_nested_and_symlinked_data_dir(tmp_path):
    # data_dir 嵌套在工作区内：不能因为“路径在工作区内”就放过密钥/设置文件。
    workspace = tmp_path / "proj"
    workspace.mkdir()
    nested_data = workspace / "private"
    nested_data.mkdir()
    nested_secret = nested_data / "secrets.json"
    nested_secret.write_text("{}", encoding="utf-8")
    nested_events: list[tuple[str, dict]] = []
    nested_ctx = _ctx(
        tmp_path, nested_events, workspace=workspace, data_dir=nested_data,
    )
    result = await PresentFilesTool().run(
        {"files": [{"path": "private/secrets.json"}]}, nested_ctx,
    )
    assert result.is_error
    assert "数据目录" in result.content, result.content
    assert nested_events == []

    # 工作区内符号链接指向工作区内的 data_dir：解析真实路径后同样必须拒绝。
    link_workspace = tmp_path / "linkws"
    link_workspace.mkdir()
    link_data = link_workspace / "private"
    link_data.mkdir()
    linked_secret = link_data / "secret.json"
    linked_secret.write_text("{}", encoding="utf-8")
    os.symlink(link_data, link_workspace / "linked")
    link_events: list[tuple[str, dict]] = []
    link_ctx = _ctx(
        tmp_path, link_events, workspace=link_workspace, data_dir=link_data,
    )
    link_result = await PresentFilesTool().run(
        {"files": [{"path": "linked/secret.json"}]}, link_ctx,
    )
    assert link_result.is_error
    assert "数据目录" in link_result.content, link_result.content
    assert link_events == []


async def test_present_files_dedupes_and_requires_files(tmp_path):
    ctx = _ctx(tmp_path, events := [])
    ctx.workspace.joinpath("a.txt").write_text("a", encoding="utf-8")

    empty = await PresentFilesTool().run({"files": []}, ctx)
    assert empty.is_error

    result = await PresentFilesTool().run({"files": ["a.txt", {"path": "a.txt"}]}, ctx)
    assert not result.is_error
    assert len(events[0][1]["items"]) == 1


@pytest.fixture()
def deliverable_client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings, provider=MockProvider(), secrets=MemorySecretStore())
    with TestClient(app) as client:
        yield client


def _register_deliverable(client: TestClient, workspace: Path, item: dict) -> str:
    store = client.app.state.store
    session = store.create_session(title="交付物", workspace=str(workspace))
    store.append_event(session["id"], "deliverables.presented", {
        "tool_call_id": "call_present",
        "items": [item],
    })
    return session["id"]


def test_deliverable_download_serves_registered_file(deliverable_client, tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "report.md"
    target.write_text("# hello deliverable\n", encoding="utf-8")
    session_id = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_test1", "path": "report.md", "name": "report.md",
        "size": target.stat().st_size, "mime": "text/markdown",
    })

    response = deliverable_client.get(f"/api/sessions/{session_id}/deliverables/dlv_test1")
    assert response.status_code == 200, response.text
    assert response.text == "# hello deliverable\n"
    assert "attachment" in response.headers.get("content-disposition", "")


def test_deliverable_download_rejects_unknown_and_traversal(deliverable_client, tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    inside = workspace / "ok.txt"
    inside.write_text("ok", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    session_id = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_ok", "path": "ok.txt", "name": "ok.txt", "size": 2,
        "mime": "text/plain",
    })
    assert deliverable_client.get(
        f"/api/sessions/{session_id}/deliverables/dlv_missing"
    ).status_code == 404

    # 登记后把事件里的路径改成穿越路径，下载时必须重新校验并拒绝。
    store = deliverable_client.app.state.store
    store.append_event(session_id, "deliverables.presented", {
        "tool_call_id": "call_present",
        "items": [{"id": "dlv_evil", "path": "../outside.txt", "name": "outside.txt",
                   "size": 6, "mime": "text/plain"}],
    })
    assert deliverable_client.get(
        f"/api/sessions/{session_id}/deliverables/dlv_evil"
    ).status_code == 404

    # 会话不存在时同样 404，不泄露 id 是否存在。
    assert deliverable_client.get(
        "/api/sessions/ses_missing/deliverables/dlv_ok"
    ).status_code == 404


def test_deliverable_download_404_when_file_removed(deliverable_client, tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "temp.txt"
    target.write_text("bye", encoding="utf-8")
    session_id = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_gone", "path": "temp.txt", "name": "temp.txt", "size": 3,
        "mime": "text/plain",
    })
    target.unlink()
    assert deliverable_client.get(
        f"/api/sessions/{session_id}/deliverables/dlv_gone"
    ).status_code == 404


def test_deliverable_open_and_reveal_call_system_helpers(deliverable_client, tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    target = workspace / "report.md"
    target.write_text("# hi\n", encoding="utf-8")
    session_id = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_open", "path": "report.md", "name": "report.md",
        "size": target.stat().st_size, "mime": "text/markdown",
    })
    calls: list[tuple[str, Path]] = []
    monkeypatch.setattr("budian_harness.app.open_with_default_app", lambda p: calls.append(("open", p)))
    monkeypatch.setattr("budian_harness.app.reveal_in_file_manager", lambda p: calls.append(("reveal", p)))

    opened = deliverable_client.post(f"/api/sessions/{session_id}/deliverables/dlv_open/open")
    assert opened.status_code == 200, opened.text
    assert opened.json() == {"ok": True, "action": "open", "name": "report.md"}
    revealed = deliverable_client.post(f"/api/sessions/{session_id}/deliverables/dlv_open/reveal")
    assert revealed.status_code == 200, revealed.text
    assert revealed.json() == {"ok": True, "action": "reveal", "name": "report.md"}
    assert calls == [("open", target.resolve()), ("reveal", target.resolve())]

    # These actions must be POST-only (a GET could be triggered cross-site).
    assert deliverable_client.get(f"/api/sessions/{session_id}/deliverables/dlv_open/open").status_code == 405
    assert deliverable_client.get(f"/api/sessions/{session_id}/deliverables/dlv_open/reveal").status_code == 405


def test_deliverable_open_and_reveal_reject_unknown_traversal_and_removed(deliverable_client, tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    inside = workspace / "ok.txt"
    inside.write_text("ok", encoding="utf-8")
    session_id = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_ok", "path": "ok.txt", "name": "ok.txt", "size": 2,
        "mime": "text/plain",
    })
    store = deliverable_client.app.state.store
    store.append_event(session_id, "deliverables.presented", {
        "tool_call_id": "call_present",
        "items": [{"id": "dlv_evil", "path": "../outside.txt", "name": "outside.txt",
                   "size": 6, "mime": "text/plain"}],
    })
    for action in ("open", "reveal"):
        assert deliverable_client.post(
            f"/api/sessions/{session_id}/deliverables/dlv_missing/{action}"
        ).status_code == 404
        assert deliverable_client.post(
            f"/api/sessions/{session_id}/deliverables/dlv_evil/{action}"
        ).status_code == 404
        assert deliverable_client.post(
            f"/api/sessions/ses_missing/deliverables/dlv_ok/{action}"
        ).status_code == 404
    inside.unlink()
    for action in ("open", "reveal"):
        assert deliverable_client.post(
            f"/api/sessions/{session_id}/deliverables/dlv_ok/{action}"
        ).status_code == 404


def test_deliverable_open_and_reveal_reject_data_dir_and_report_system_errors(
    deliverable_client, tmp_path, monkeypatch
):
    workspace = tmp_path
    secret = tmp_path / "data" / "secrets.json"
    secret.parent.mkdir(exist_ok=True)
    secret.write_text("{}", encoding="utf-8")
    session_id = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_secret", "path": "data/secrets.json", "name": "secrets.json",
        "size": 2, "mime": "application/json",
    })
    for action in ("open", "reveal"):
        response = deliverable_client.post(
            f"/api/sessions/{session_id}/deliverables/dlv_secret/{action}"
        )
        assert response.status_code == 403
        assert "data directory" in response.text

    target = workspace / "report.md"
    target.write_text("# ok\n", encoding="utf-8")
    ok_session = _register_deliverable(deliverable_client, workspace, {
        "id": "dlv_fail", "path": "report.md", "name": "report.md",
        "size": target.stat().st_size, "mime": "text/markdown",
    })
    from budian_harness.system_files import SystemFileActionError

    def boom(_path):
        raise SystemFileActionError("无法启动系统命令：找不到 xdg-open")

    monkeypatch.setattr("budian_harness.app.open_with_default_app", boom)
    monkeypatch.setattr("budian_harness.app.reveal_in_file_manager", boom)
    for action in ("open", "reveal"):
        response = deliverable_client.post(
            f"/api/sessions/{ok_session}/deliverables/dlv_fail/{action}"
        )
        assert response.status_code == 500
        assert "xdg-open" in response.json()["detail"]
