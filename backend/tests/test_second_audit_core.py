"""Regression tests for the second core-security audit fixes (2026-12-21)."""

from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.approval_rules import classify_shell
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.tools.base import ToolContext
from budian_harness.tools.shell import ShellManager, ShellTool, _secret_command
from budian_harness.updates import (
    PINNED_REPO_URL,
    UpdateError,
    UpdateManager,
    normalize_manifest,
)

VERSION = "1.0.4-1216"
CURRENT = "1.0.3-1216"
COMMIT = "a" * 40
SHA = "b" * 64
LAN_IP = "192.168.1.23"
REMOTE_IP = "192.168.1.50"


# ---------------------------------------------------------------------------
# 1. approval_rules: path-qualified argv[0] must be a trusted system binary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "./ls",
        "./ls -la",
        "bin/ls -la",
        "/tmp/ls -la",
        "/tmp/cat README.md",
        "/bin/../tmp/ls -la",
        "/usr/bin/../../tmp/cat README.md",
    ],
)
def test_path_qualified_argv0_outside_trusted_dirs_is_not_read_only(command: str):
    assert classify_shell(command) is None


def test_untrusted_executable_path_is_rejected_even_when_basename_matches(tmp_path: Path):
    fake = tmp_path / "ls"
    fake.write_text("#!/bin/sh\necho fake\n", encoding="utf-8")
    fake.chmod(0o755)
    assert classify_shell(f"{fake} -la") is None

    link = tmp_path / "cat"
    link.symlink_to("/usr/bin/cat")
    assert classify_shell(f"{link} README.md") is None


@pytest.mark.parametrize(
    "command",
    [
        "cat README.md",
        "ls -la",
        "/bin/ls -la",
        "/usr/bin/cat README.md",
    ],
)
def test_plain_and_trusted_system_binaries_still_classify_read_only(command: str):
    assert classify_shell(command) is not None


# ---------------------------------------------------------------------------
# 2. shell secret hard block: cd/pushd and interpreter code strings
# ---------------------------------------------------------------------------


def test_secret_command_blocks_cd_pushd_and_interpreter_bypasses(tmp_path: Path):
    data_dir = tmp_path / "custom-data"
    commands = [
        "cd ~/.budian-harness && cat secrets.json",
        "cd ~/.budian-harness; head secrets.json",
        "cd ~/.budian-harness && cat ./secrets.json",
        "pushd ~/.budian-harness && cat secrets.json",
        "cd ~/.budian-harness/uploads && cat ../secrets.json",
        "cd ~/.budian-harness && python3 -c 'print(open(\"secrets.json\").read())'",
        'python3 -c \'print(open("/root/.budian-harness/secrets.json").read())\'',
        'python3 -c \'print(open("~/.budian-harness/secrets.json").read())\'',
        'python3 -c \'print(open(".budian-harness/secrets.json").read())\'',
        'python3 -c \'print(open("/root/.budian-harness/" + "secrets.json").read())\'',
        'python3 -c \'print(open("/root/.budian-harness/" "secrets.json").read())\'',
        f"cd {data_dir} && cat secrets.json",
        f'python3 -c \'print(open("{data_dir}/secrets.json").read())\'',
    ]
    for command in commands:
        assert _secret_command(command, data_dir), command


def test_secret_command_preserves_normal_workspace_reads(tmp_path: Path):
    data_dir = tmp_path / "custom-data"
    commands = [
        "cat README.md",
        "cat ./secrets.json",
        "cat src/secrets.json",
        'python3 -c \'print(open("./secrets.json").read())\'',
        "cd /tmp && cat secrets.json",
        "cat ~/.budian-harness/README.md",
        "ls ~/.budian-harness/uploads/*",
        "cat ~/.budian-harness/tool-outputs/output.txt",
    ]
    for command in commands:
        assert _secret_command(command, data_dir) is None, command


def test_shell_tool_blocks_cd_into_data_dir(tmp_path: Path):
    data_dir = tmp_path / ".budian-harness"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    ctx = ToolContext(
        session_id="ses",
        run_id="run",
        workspace=workspace,
        store=None,
        data_dir=data_dir,
    )
    result = asyncio.run(
        ShellTool(ShellManager()).run(
            {"command": "cd ~/.budian-harness && cat secrets.json"}, ctx,
        )
    )
    assert result.is_error and "密钥" in result.content


# ---------------------------------------------------------------------------
# 3. /api/files: credential denial + LAN callers limited to app artifacts
# ---------------------------------------------------------------------------


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_files_api_denies_credentials_and_keeps_local_previews(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as client:
        note = _write(tmp_path / "note.txt", "normal preview")
        preview = client.get("/api/files", params={"path": str(note)})
        assert preview.status_code == 200 and preview.text == "normal preview"

        ssh_key = _write(tmp_path / ".ssh" / "id_rsa", "PRIVATE-KEY-BODY")
        denied = client.get("/api/files", params={"path": str(ssh_key)})
        assert denied.status_code == 403
        assert "PRIVATE-KEY-BODY" not in denied.text

        env_file = _write(tmp_path / "project" / ".env", "API_KEY=secret")
        assert client.get("/api/files", params={"path": str(env_file)}).status_code == 403

        data_secret = _write(settings.data_dir / "secrets.json", '{"k":"sk-secret"}')
        denied_data = client.get("/api/files", params={"path": str(data_secret)})
        assert denied_data.status_code == 403
        assert "sk-secret" not in denied_data.text

        # uploads/tool-outputs 仍是允许的本地预览（含交付物）
        upload = _write(settings.data_dir / "uploads" / "pic.txt", "upload-body")
        assert client.get("/api/files", params={"path": str(upload)}).status_code == 200
        output = _write(settings.data_dir / "tool-outputs" / "out.txt", "tool-body")
        assert client.get("/api/files", params={"path": str(output)}).status_code == 200


def test_files_api_limits_lan_callers_to_app_and_user_artifacts(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        host="0.0.0.0",
        retry_attempts=1,
        retry_delay=0,
    )
    app = create_app(
        settings,
        provider=MockProvider(),
        lan_addresses=lambda: [LAN_IP],
    )
    with TestClient(app) as local:
        enabled = local.post("/api/remote/enable", json={"max_online": 3})
        assert enabled.status_code == 200, enabled.text
        code = local.get("/api/remote").json()["pairing_code"]

        remote = TestClient(
            app,
            client=(REMOTE_IP, 50000),
            base_url=f"http://{LAN_IP}:8787",
        )
        try:
            paired = remote.post(
                "/lan-pair",
                data={"code": code, "device_name": "Audit Remote"},
                follow_redirects=False,
            )
            assert paired.status_code == 303, paired.text
            remote.cookies.update(paired.cookies)

            local_file = _write(tmp_path / "outside.txt", "private local file")
            assert local.get("/api/files", params={"path": str(local_file)}).status_code == 200
            remote_local = remote.get("/api/files", params={"path": str(local_file)})
            assert remote_local.status_code == 403
            assert "private local file" not in remote_local.text

            ssh_key = _write(tmp_path / ".ssh" / "id_rsa", "REMOTE-PRIVATE-KEY")
            assert remote.get("/api/files", params={"path": str(ssh_key)}).status_code == 403

            upload = _write(settings.data_dir / "uploads" / "upload.txt", "upload-body")
            upload_resp = remote.get("/api/files", params={"path": str(upload)})
            assert upload_resp.status_code == 200 and upload_resp.text == "upload-body"

            output = _write(settings.data_dir / "tool-outputs" / "out.txt", "tool-body")
            assert remote.get("/api/files", params={"path": str(output)}).status_code == 200

            # 已登记交付物（工作区内）也允许远程预览。
            workspace = tmp_path / "ws"
            workspace.mkdir()
            report = _write(workspace / "out" / "report.md", "deliverable")
            store = app.state.store
            session = store.create_session(title="remote", workspace=str(workspace))
            store.append_event(
                session["id"],
                "deliverables.presented",
                {"items": [{"id": "dlv_1", "path": "out/report.md", "name": "report.md"}]},
            )
            delivered = remote.get("/api/files", params={"path": str(report)})
            assert delivered.status_code == 200 and delivered.text == "deliverable"
        finally:
            remote.close()


# ---------------------------------------------------------------------------
# 4. updates.py: post-lock failures must release the lock and write failed
# ---------------------------------------------------------------------------


def _update_manager(tmp_path: Path) -> tuple[UpdateManager, Path]:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
    ui = repo / "dist"
    ui.mkdir()
    (ui / "settings-page.js").write_text(
        f"const APP_VERSION='{CURRENT}';\n", encoding="utf-8"
    )
    manifest = {
        "schema": 1,
        "product": "budian-harness",
        "version": VERSION,
        "changelog": [],
        "source": {
            "type": "github-archive",
            "repo": PINNED_REPO_URL,
            "url": f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz",
            "branch": "main",
            "commit": COMMIT,
            "sha256": SHA,
        },
    }
    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: 1_000_000.0,
        fetcher=lambda _url: normalize_manifest(manifest),
    )
    manager.check(force=True)
    return manager, repo


def test_apply_write_status_failure_releases_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    manager, _repo = _update_manager(tmp_path)
    original = manager._write_status
    calls: list[dict] = []

    def flaky_write_status(**fields):
        calls.append(fields)
        if fields.get("state") == "starting":
            raise OSError("disk full")
        return original(**fields)

    monkeypatch.setattr(manager, "_write_status", flaky_write_status)
    with pytest.raises(UpdateError, match="无法写入更新状态"):
        manager.apply(VERSION)

    assert not manager.lock_path.exists()
    assert calls[-1]["state"] == "failed"
    status = manager.status()
    assert status["state"] == "failed"
    assert status["error"] == "无法写入更新状态"


def test_apply_spawn_failure_releases_lock_and_writes_failed_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    manager, _repo = _update_manager(tmp_path)

    def fail_spawn(command):
        raise OSError("spawn failed")

    monkeypatch.setattr(manager, "_spawn_worker", fail_spawn)
    with pytest.raises(UpdateError, match="无法启动更新维护进程"):
        manager.apply(VERSION)

    assert not manager.lock_path.exists()
    status = manager.status()
    assert status["state"] == "failed"
    assert status["error"] == "无法启动更新维护进程"


def test_apply_command_construction_failure_releases_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    manager, _repo = _update_manager(tmp_path)

    def fail_health_url():
        raise RuntimeError("bad host")

    monkeypatch.setattr(manager, "_health_url", fail_health_url)
    with pytest.raises(UpdateError):
        manager.apply(VERSION)

    assert not manager.lock_path.exists()
    status = manager.status()
    assert status["state"] == "failed"


# ---------------------------------------------------------------------------
# 5. prewarm loop exists even when disabled at startup and runs once enabled
# ---------------------------------------------------------------------------


def test_prewarm_loop_exists_when_disabled_and_runs_after_enable(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        cache_prewarm=False,
        cache_prewarm_interval=1.0,
    )
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as client:
        prewarmer = app.state.cache_prewarm
        task = app.state.cache_prewarm_task
        assert prewarmer.enabled is False
        assert isinstance(task, asyncio.Task)
        assert not task.done()

        toggled = client.put("/api/settings/basic", json={"cache_prewarm": True})
        assert toggled.status_code == 200, toggled.text
        assert toggled.json()["cache_prewarm"] is True
        assert prewarmer.enabled is True

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and prewarmer.stats()["runs"] < 1:
            time.sleep(0.05)
        assert prewarmer.stats()["runs"] >= 1

    assert task.done()
    assert task.cancelled()
