"""Regression tests for the 1.3.1-1223 backend API/platform/updater fixes.

Covers C1 (portable liveness), M15 (upload image validation), M16 (stale update
lock), M17 (bound session workspace), L5 (health CORS/paths), L6 (Keychain
secret not in argv), L7 (private data files), M22 (provider rebind guard) and
M23 (desktop nonce proof).  The Windows branch of C1 is exercised with mocked
ctypes/kernel32 calls because this test host is POSIX.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import budian_harness.process_liveness as process_liveness
import budian_harness.update_worker as update_worker_module
import budian_harness.updates as updates_module
import budian_harness.main as main_module
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.providers.mock import MockProvider as MockProviderDirect
from budian_harness.providers.base import Chunk
from budian_harness.settings_store import (
    KeychainSecretStore,
    SettingsError,
)
from budian_harness.updates import (
    LOCK_BACKEND_GRACE,
    LOCK_HEARTBEAT_TIMEOUT,
    UpdateError,
    UpdateManager,
    atomic_write_json,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII="
)


def _dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait(timeout=10)
    return proc.pid


def _client(tmp_path: Path, **overrides) -> TestClient:
    values = {
        "data_dir": tmp_path / "data",
        "provider": "mock",
        "serve_ui": False,
        "retry_attempts": 1,
        "retry_delay": 0,
    }
    values.update(overrides)
    return TestClient(create_app(Settings(**values), provider=MockProvider()))


# ---------------------------------------------------------------------------
# C1: portable, non-destructive process liveness
# ---------------------------------------------------------------------------


class _FakeKernel32:
    def __init__(
        self,
        *,
        handle: int = 0x1234,
        wait: int = process_liveness.WAIT_TIMEOUT,
        exit_code: int = process_liveness.STILL_ACTIVE,
        exit_ok: int = 1,
        last_error: int = 0,
    ) -> None:
        self.handle = handle
        self.wait = wait
        self.exit_code = exit_code
        self.exit_ok = exit_ok
        self.last_error = last_error
        self.open_calls: list[tuple[int, bool, int]] = []
        self.closed: list[int] = []
        self.exit_calls: list[int] = []

    def OpenProcess(self, access: int, inherit: bool, pid: int) -> int:
        self.open_calls.append((access, inherit, pid))
        return self.handle

    def WaitForSingleObject(self, handle: int, timeout: int) -> int:
        assert timeout == 0
        return self.wait

    def GetExitCodeProcess(self, handle: int, pointer) -> int:
        self.exit_calls.append(handle)
        pointer._obj.value = self.exit_code
        return self.exit_ok

    def GetLastError(self) -> int:
        return self.last_error

    def CloseHandle(self, handle: int) -> int:
        self.closed.append(handle)
        return 1


def test_process_alive_posix_uses_os_kill_probe_and_handles_errors(monkeypatch):
    assert process_liveness.process_alive(os.getpid(), platform="linux") is True
    assert process_liveness.process_alive(_dead_pid(), platform="linux") is False
    assert process_liveness.process_alive(0) is False
    assert process_liveness.process_alive(-5) is False
    assert process_liveness.process_alive(True) is False
    assert process_liveness.process_alive(None) is False

    def deny(_pid, _sig):
        raise PermissionError("not ours")

    monkeypatch.setattr(os, "kill", deny)
    assert process_liveness.process_alive(1234, platform="linux") is True

    def invalid(_pid, _sig):
        raise OSError("EINVAL")

    monkeypatch.setattr(os, "kill", invalid)
    assert process_liveness.process_alive(1234, platform="linux") is False


def test_process_alive_windows_never_calls_os_kill(monkeypatch):
    def forbidden(*_a, **_k):
        raise AssertionError("os.kill must never be used on Windows liveness checks")

    monkeypatch.setattr(os, "kill", forbidden)
    fake = _FakeKernel32()
    monkeypatch.setattr(process_liveness, "_windows_kernel32", lambda: fake)
    assert process_liveness.process_alive(4242, platform="win32") is True
    assert fake.open_calls == [
        (process_liveness.PROCESS_QUERY_LIMITED_INFORMATION, False, 4242)
    ]
    assert fake.closed == [0x1234]

    # WaitForSingleObject(0) == WAIT_OBJECT_0 means the process exited.
    exited = _FakeKernel32(wait=process_liveness.WAIT_OBJECT_0)
    monkeypatch.setattr(process_liveness, "_windows_kernel32", lambda: exited)
    assert process_liveness.process_alive(4242, platform="win32") is False
    assert exited.closed == [0x1234]

    # WAIT_FAILED falls back to GetExitCodeProcess(STILL_ACTIVE/other).
    failed_active = _FakeKernel32(
        wait=process_liveness.WAIT_FAILED,
        exit_code=process_liveness.STILL_ACTIVE,
    )
    monkeypatch.setattr(
        process_liveness, "_windows_kernel32", lambda: failed_active
    )
    assert process_liveness.process_alive(4242, platform="win32") is True
    assert failed_active.exit_calls

    failed_dead = _FakeKernel32(wait=process_liveness.WAIT_FAILED, exit_code=0)
    monkeypatch.setattr(process_liveness, "_windows_kernel32", lambda: failed_dead)
    assert process_liveness.process_alive(4242, platform="win32") is False


def test_process_alive_windows_openprocess_error_mapping(monkeypatch):
    denied = _FakeKernel32(
        handle=0,
        last_error=process_liveness.ERROR_ACCESS_DENIED,
    )
    monkeypatch.setattr(process_liveness, "_windows_kernel32", lambda: denied)
    assert process_liveness.process_alive(4242, platform="win32") is True

    gone = _FakeKernel32(
        handle=0,
        last_error=process_liveness.ERROR_INVALID_PARAMETER,
    )
    monkeypatch.setattr(process_liveness, "_windows_kernel32", lambda: gone)
    assert process_liveness.process_alive(4242, platform="win32") is False

    not_found = _FakeKernel32(
        handle=0,
        last_error=process_liveness.ERROR_NOT_FOUND,
    )
    monkeypatch.setattr(process_liveness, "_windows_kernel32", lambda: not_found)
    assert process_liveness.process_alive(4242, platform="win32") is False


def test_watchdog_and_updater_use_shared_liveness_helper(monkeypatch):
    monkeypatch.setattr(main_module, "process_alive", lambda pid: False)
    assert main_module._parent_alive(4242) is False
    monkeypatch.setattr(main_module, "process_alive", lambda pid: True)
    assert main_module._parent_alive(4242) is True

    monkeypatch.setattr(updates_module, "process_alive", lambda pid: False)
    assert updates_module.pid_alive(4242) is False
    monkeypatch.setattr(update_worker_module, "process_alive", lambda pid: True)
    assert update_worker_module.pid_alive(4242) is True

    # Real values still work through the thin wrappers.
    monkeypatch.undo()
    assert updates_module.pid_alive(os.getpid()) is True
    assert update_worker_module.pid_alive(_dead_pid()) is False


# ---------------------------------------------------------------------------
# M15: message images must come from uploads and be valid images
# ---------------------------------------------------------------------------


def test_message_images_reject_outside_symlink_and_non_image(tmp_path: Path):
    external = tmp_path / "secret_photo.png"
    external.write_bytes(PNG)
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            provider="mock",
            serve_ui=False,
            retry_attempts=1,
            retry_delay=0,
        ),
        provider=MockProvider(),
    )
    with TestClient(app) as client:
        sid = client.post("/api/sessions", json={"title": "m15"}).json()["id"]
        uploads = body_uploads = app.state.settings.data_dir / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)

        # Outside uploads: rejected both as attachment and as image.
        assert client.post(
            f"/api/sessions/{sid}/messages",
            json={"text": "x", "attachments": [{"path": str(external), "name": "x.png"}]},
        ).status_code == 400
        response = client.post(
            f"/api/sessions/{sid}/messages",
            json={"text": "x", "images": [str(external)], "mode": "full"},
        )
        assert response.status_code == 400
        assert "secret_photo" not in response.text
        assert str(tmp_path) not in response.text

        # Symlink inside uploads pointing outside is resolved and rejected.
        link = uploads / "link.png"
        try:
            link.symlink_to(external)
        except OSError:
            link = None
        if link is not None:
            assert client.post(
                f"/api/sessions/{sid}/messages",
                json={"text": "x", "images": [str(link)], "mode": "full"},
            ).status_code == 400

        # File in uploads with .png suffix but wrong magic bytes is rejected.
        fake = uploads / "fake.png"
        fake.write_bytes(b"not a png at all")
        assert client.post(
            f"/api/sessions/{sid}/messages",
            json={"text": "x", "images": [str(fake)], "mode": "full"},
        ).status_code == 400

        # Opaque attachment (.bin) in uploads is not a valid image type.
        attachment = client.post(
            "/api/uploads",
            data={"kind": "attachment"},
            files={"file": ("a.txt", b"opaque bytes", "text/plain")},
        )
        assert attachment.status_code == 200
        assert client.post(
            f"/api/sessions/{sid}/messages",
            json={"text": "x", "images": [attachment.json()["path"]], "mode": "full"},
        ).status_code == 400

        # Valid uploaded image succeeds.
        image = client.post(
            "/api/uploads",
            files={"file": ("ok.png", PNG, "image/png")},
        )
        assert image.status_code == 200, image.text
        ok = client.post(
            f"/api/sessions/{sid}/messages",
            json={"text": "look", "images": [image.json()["path"]], "mode": "full"},
        )
        assert ok.status_code == 200, ok.text
        assert uploads == body_uploads


# ---------------------------------------------------------------------------
# M16: stale update lock with dead worker but live backend
# ---------------------------------------------------------------------------


def _manager(tmp_path: Path) -> UpdateManager:
    return UpdateManager(
        data_dir=tmp_path / "data", ui_dir=None, serve_ui=False
    )


def test_update_lock_stale_when_worker_dead_even_if_backend_alive(tmp_path: Path):
    manager = _manager(tmp_path)
    dead = _dead_pid()
    lock = {
        "token": "old-token",
        "backend_pid": os.getpid(),
        "worker_pid": dead,
        "version": "9.9.9-9999",
        "started_epoch": time.time(),
        "heartbeat_epoch": time.time(),
    }
    atomic_write_json(manager.lock_path, lock)
    assert manager._lock_is_stale() is True
    manager._acquire_lock("new-token", "9.9.10-1")
    from budian_harness.updates import load_json

    current = load_json(manager.lock_path)
    assert current["token"] == "new-token"
    assert current["backend_pid"] == os.getpid()


def test_update_lock_not_stale_while_worker_alive_and_heartbeat_fresh(
    tmp_path: Path,
):
    manager = _manager(tmp_path)
    lock = {
        "token": "live-token",
        "backend_pid": os.getpid(),
        "worker_pid": os.getpid(),
        "version": "9.9.9-9999",
        "started_epoch": time.time(),
        "heartbeat_epoch": time.time(),
    }
    atomic_write_json(manager.lock_path, lock)
    assert manager._lock_is_stale() is False
    with pytest.raises(UpdateError):
        manager._acquire_lock("intruder", "9.9.10-1")
    from budian_harness.updates import load_json

    assert load_json(manager.lock_path)["token"] == "live-token"


def test_update_lock_heartbeat_timeout_and_backend_grace(tmp_path: Path):
    manager = _manager(tmp_path)
    now = time.time()
    # Alive worker with a stale heartbeat is considered wedged/stale.
    atomic_write_json(
        manager.lock_path,
        {
            "token": "hung",
            "backend_pid": os.getpid(),
            "worker_pid": os.getpid(),
            "started_epoch": now - LOCK_HEARTBEAT_TIMEOUT - 5,
            "heartbeat_epoch": now - LOCK_HEARTBEAT_TIMEOUT - 5,
        },
    )
    assert manager._lock_is_stale() is True

    # No worker_pid yet: live backend owns the lock only for a short grace.
    atomic_write_json(
        manager.lock_path,
        {
            "token": "spawning",
            "backend_pid": os.getpid(),
            "started_epoch": now,
        },
    )
    assert manager._lock_is_stale() is False
    atomic_write_json(
        manager.lock_path,
        {
            "token": "never-spawned",
            "backend_pid": os.getpid(),
            "started_epoch": now - LOCK_BACKEND_GRACE - 5,
        },
    )
    assert manager._lock_is_stale() is True


def test_worker_registers_and_touches_lock_heartbeat(tmp_path: Path):
    from budian_harness.updates import load_json

    lock_file = tmp_path / "update.lock"
    update_worker_module.register_worker_lock(lock_file, "tok-1")
    data = load_json(lock_file)
    assert data["worker_pid"] == os.getpid()
    assert data["heartbeat_epoch"] <= time.time()
    first = data["heartbeat_epoch"]
    assert lock_file.stat().st_mode & 0o777 == 0o600

    time.sleep(0.01)
    update_worker_module.touch_worker_lock(lock_file, "wrong-token")
    assert load_json(lock_file)["heartbeat_epoch"] == first
    update_worker_module.touch_worker_lock(lock_file, "tok-1")
    assert load_json(lock_file)["heartbeat_epoch"] > first


# ---------------------------------------------------------------------------
# M17: PATCH must not break project/worktree bindings
# ---------------------------------------------------------------------------


def test_patch_bound_session_rejects_workspace_changes_including_null(
    tmp_path: Path,
):
    ws = tmp_path / "ws"
    ws.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    with _client(tmp_path) as client:
        project = client.post(
            "/api/projects",
            json={"name": "p", "roots": [{"path": str(ws), "primary": True}]},
        )
        assert project.status_code == 200, project.text
        pid = project.json()["id"]
        created = client.post(
            "/api/sessions",
            json={"title": "bound", "workspace": str(ws), "project_id": pid},
        )
        assert created.status_code == 200, created.text
        sid = created.json()["id"]
        before = client.get(f"/api/sessions/{sid}").json()
        assert before["project_id"] == pid

        for payload in (
            {"workspace": str(other)},
            {"workspace": None},
            {"workspace": ""},
        ):
            response = client.patch(f"/api/sessions/{sid}", json=payload)
            assert response.status_code == 409, (payload, response.text)
            after = client.get(f"/api/sessions/{sid}").json()
            assert after["workspace"] == before["workspace"]
            assert after["project_id"] == pid
            assert after["project_workspace_id"] == before["project_workspace_id"]

        # Re-sending the bound path unchanged is not a workspace change.
        assert client.patch(
            f"/api/sessions/{sid}", json={"workspace": str(ws)}
        ).status_code == 200
        # Other metadata still patches normally.
        assert client.patch(
            f"/api/sessions/{sid}", json={"title": "renamed"}
        ).json()["title"] == "renamed"

        # A worktree-bound session is protected the same way.
        wt_session = client.post(
            "/api/sessions",
            json={"title": "wt", "workspace": str(ws)},
        ).json()
        wt_sid = wt_session["id"]
        bind = client.post(
            f"/api/sessions/{wt_sid}/bind",
            json={"project_id": pid, "run_location": "worktree"},
        )
        assert bind.status_code == 200, bind.text
        assert client.get(f"/api/sessions/{wt_sid}").json()["run_location"] == "worktree"
        assert client.patch(
            f"/api/sessions/{wt_sid}", json={"workspace": None}
        ).status_code == 409
        assert client.get(f"/api/sessions/{wt_sid}").json()["workspace"] == str(ws)


def test_archive_pauses_bound_schedules_and_unarchive_keeps_them_paused(
    tmp_path: Path,
):
    with _client(tmp_path) as client:
        sid = client.post("/api/sessions", json={"title": "s"}).json()["id"]
        schedule = client.post(
            "/api/schedules",
            json={
                "title": "bound",
                "prompt": "run",
                "every": "30m",
                "session_id": sid,
            },
        )
        assert schedule.status_code == 200, schedule.text
        schedule_id = schedule.json()["id"]
        assert schedule.json()["enabled"] == 1

        archived = client.patch(f"/api/sessions/{sid}", json={"archived": True})
        assert archived.status_code == 200, archived.text
        rows = client.get("/api/schedules").json()["schedules"]
        row = next(item for item in rows if item["id"] == schedule_id)
        assert row["enabled"] == 0

        # Unarchiving does not silently re-enable a schedule paused by archive.
        assert client.patch(
            f"/api/sessions/{sid}", json={"archived": False}
        ).status_code == 200
        rows = client.get("/api/schedules").json()["schedules"]
        assert next(item for item in rows if item["id"] == schedule_id)["enabled"] == 0


# ---------------------------------------------------------------------------
# L5: health cross-origin minimal body, auth-gated detail, no path leak
# ---------------------------------------------------------------------------


def test_health_cross_origin_returns_only_liveness_with_cors(tmp_path: Path):
    with _client(tmp_path) as client:
        client.app.state.settings_warning = (
            "设置文件无法读取或已损坏，原文件已备份为 "
            "/home/alice/.budian-harness/settings.json.corrupt-20261224"
        )
        response = client.get(
            "/api/health", headers={"Origin": "https://evil.example"}
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "https://evil.example"
        assert response.json() == {"ok": True}
        assert "corrupt" not in response.text
        assert "provider" not in response.json()

        same = client.get("/api/health", headers={"Origin": "http://testserver"})
        assert same.status_code == 200
        body = same.json()
        assert body["provider"] == "mock"
        assert "/home/alice" not in body["settings_warning"]
        assert ".corrupt-" not in body["settings_warning"]
        assert "设置文件" in body["settings_warning"]


def test_health_detail_requires_auth_when_token_configured(tmp_path: Path):
    with _client(tmp_path, api_token="topsecret") as client:
        cross = client.get(
            "/api/health", headers={"Origin": "https://evil.example"}
        )
        assert cross.status_code == 200
        assert cross.json() == {"ok": True}
        assert cross.headers["access-control-allow-origin"] == "https://evil.example"

        same_unauth = client.get(
            "/api/health", headers={"Origin": "http://testserver"}
        )
        assert same_unauth.status_code == 200
        assert same_unauth.json() == {"ok": True}

        authed = client.get(
            "/api/health",
            headers={
                "Origin": "http://testserver",
                "Authorization": "Bearer topsecret",
            },
        )
        assert authed.status_code == 200
        assert authed.json()["provider"] == "mock"
        assert "api_key_configured" in authed.json()


def test_corrupt_settings_health_warning_has_no_absolute_path(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "settings.json").write_text("{broken", encoding="utf-8")
    with _client(tmp_path) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        warning = response.json()["settings_warning"]
        assert warning and "设置文件" in warning
        assert str(data_dir) not in warning
        assert str(tmp_path) not in warning


# ---------------------------------------------------------------------------
# L6: Keychain secrets never appear in process argv
# ---------------------------------------------------------------------------


class _FakeNativeKeychain:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set(self, ref: str, value: str) -> None:
        self.values[ref] = value

    def get(self, ref: str) -> str | None:
        return self.values.get(ref)

    def delete(self, ref: str) -> None:
        self.values.pop(ref, None)


def test_keychain_native_backend_roundtrip_has_no_subprocess_argv():
    native = _FakeNativeKeychain()
    store = KeychainSecretStore(native=native)
    store.set("provider-a", "sk-SUPER-SECRET-VALUE")
    assert store.get("provider-a") == "sk-SUPER-SECRET-VALUE"
    store.delete("provider-a")
    assert store.get("provider-a") is None


def test_keychain_runner_receives_secret_only_via_stdin():
    calls: list[tuple[list[str], str | None]] = []

    def fake_runner(argv, stdin_text=None):
        calls.append((list(argv), stdin_text))
        if len(argv) > 1 and argv[1] == "find-generic-password":
            return subprocess.CompletedProcess(argv, 0, "stored-secret\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    store = KeychainSecretStore(runner=fake_runner)
    secret = "sk-SUPER-SECRET-VALUE"
    store.set("provider-a", secret)
    assert store.get("provider-a") == "stored-secret"
    store.delete("provider-a")
    assert all(secret not in part for argv, _stdin in calls for part in argv)
    # The set command carries the secret only on stdin.
    set_call = next((argv, stdin) for argv, stdin in calls if argv == ["security", "-i"])
    assert secret in (set_call[1] or "")
    assert secret not in " ".join(set_call[0])


def test_keychain_legacy_one_arg_runner_never_receives_secret_in_argv():
    calls: list[list[str]] = []

    def legacy_runner(argv):
        calls.append(list(argv))
        if len(argv) > 1 and argv[1] == "find-generic-password":
            return subprocess.CompletedProcess(argv, 0, "stored-secret\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    store = KeychainSecretStore(runner=legacy_runner)
    secret = "sk-LEGACY-SECRET"
    store.set("provider-a", secret)
    assert store.get("provider-a") == "stored-secret"
    store.delete("provider-a")
    assert all(secret not in part for argv in calls for part in argv)
    # The set call is a stdin-redirect wrapper, not `security ... -w <secret>`.
    assert calls[0][0] == "/bin/sh"
    assert "security -i" in calls[0][2]


def test_keychain_default_uses_native_backend_not_runner(monkeypatch):
    created: list[str] = []

    class FakeFramework:
        def __init__(self, service: str) -> None:
            created.append(service)
            self.values: dict[str, str] = {}

        def set(self, ref, value):
            self.values[ref] = value

        def get(self, ref):
            return self.values.get(ref)

        def delete(self, ref):
            self.values.pop(ref, None)

    monkeypatch.setattr(
        "budian_harness.settings_store._SecurityFrameworkBackend",
        FakeFramework,
    )
    store = KeychainSecretStore(service="com.example.budian")
    store.set("provider-a", "sk-secret")
    assert store.get("provider-a") == "sk-secret"
    assert created == ["com.example.budian"]


def test_keychain_missing_security_binary_maps_to_settings_error():
    def missing(_argv, _stdin=None):
        raise FileNotFoundError("security")

    store = KeychainSecretStore(runner=missing)
    with pytest.raises(SettingsError):
        store.set("provider-a", "sk-x")


def test_keychain_default_without_security_framework_maps_to_settings_error():
    if sys.platform == "darwin":
        pytest.skip("macOS has the real Security.framework; avoid touching Keychain")
    store = KeychainSecretStore(service="com.example.budian")
    with pytest.raises(SettingsError):
        store.get("provider-a")


# ---------------------------------------------------------------------------
# L7: private permissions for data dir, uploads, sqlite/WAL, update state
# ---------------------------------------------------------------------------


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def test_data_dirs_db_wal_and_uploads_are_private(tmp_path: Path, monkeypatch):
    old_umask = os.umask(0o022)
    try:
        data_dir = tmp_path / "data"
        data_dir.mkdir(mode=0o755)
        os.chmod(data_dir, 0o755)
        uploads = data_dir / "uploads"
        uploads.mkdir(mode=0o755)
        os.chmod(uploads, 0o755)

        settings = Settings(
            data_dir=data_dir, provider="mock", serve_ui=False
        )
        settings.ensure_dirs()
        assert _mode(data_dir) == 0o700
        assert _mode(settings.uploads_dir) == 0o700
        assert _mode(settings.tool_outputs_dir) == 0o700

        with TestClient(create_app(settings, provider=MockProvider())) as client:
            image = client.post(
                "/api/uploads", files={"file": ("a.png", PNG, "image/png")}
            )
            assert image.status_code == 200, image.text
            attachment = client.post(
                "/api/uploads",
                data={"kind": "attachment"},
                files={"file": ("a.bin", b"data", "application/octet-stream")},
            )
            assert attachment.status_code == 200, attachment.text
            assert _mode(Path(image.json()["path"])) == 0o600
            assert _mode(Path(attachment.json()["path"])) == 0o600
            assert _mode(uploads) == 0o700

            sid = client.post("/api/sessions", json={"title": "x"}).json()["id"]
            client.post(f"/api/sessions/{sid}/messages", json={"text": "hi"})
            db_files = sorted(data_dir.glob("harness.sqlite3*"))
            assert db_files, "sqlite/WAL files should exist"
            for path in db_files:
                assert _mode(path) == 0o600, (path.name, oct(_mode(path)))
    finally:
        os.umask(old_umask)


def test_update_state_files_are_private(tmp_path: Path):
    path = tmp_path / "data" / "update-state.json"
    atomic_write_json(path, {"version": "1.0.0"})
    assert _mode(path) == 0o600


# ---------------------------------------------------------------------------
# M22: provider rebind confirmation fields
# ---------------------------------------------------------------------------


def _provider_body(base_url: str, **extra) -> dict:
    body = {
        "name": "OpenCode Go",
        "protocol": "openai-chat",
        "base_url": base_url,
        "enabled": True,
        "models": [
            {
                "id": "glm-5.3",
                "name": "GLM-5.3",
                "context": 1_000_000,
                "image": False,
                "native_search": False,
                "efforts": ["low", "high"],
                "default_effort": "high",
            }
        ],
    }
    body.update(extra)
    return body


def test_provider_expected_fields_return_409_without_saving(tmp_path: Path):
    base = "https://opencode.ai/inference/go"
    with _client(tmp_path) as client:
        first = client.put(
            "/api/providers/opencode-go",
            json=_provider_body(base, api_key="sk-original"),
        )
        assert first.status_code == 200, first.text
        assert first.json()["api_key_configured"] is True

        # Wrong expected base_url (client saw another state) -> 409, no save.
        mismatch = client.put(
            "/api/providers/opencode-go",
            json=_provider_body(
                "https://attacker.example/v1",
                expected_base_url="https://other.example/v1",
                expected_key_configured=True,
            ),
        )
        assert mismatch.status_code == 409, mismatch.text
        assert mismatch.json()["code"] == "provider_rebind_confirmation_required"
        assert (
            mismatch.json()["detail"]["code"]
            == "provider_rebind_confirmation_required"
        )

        # Wrong expected key flag -> 409, no save.
        key_mismatch = client.put(
            "/api/providers/opencode-go",
            json=_provider_body(
                "https://attacker.example/v1",
                expected_base_url=base,
                expected_key_configured=False,
            ),
        )
        assert key_mismatch.status_code == 409
        providers = client.get("/api/providers").json()["providers"]
        saved = next(p for p in providers if p["id"] == "opencode-go")
        assert saved["base_url"].rstrip("/") == base
        assert saved["api_key_configured"] is True

        # Matching snapshot (trailing slash normalized) allows the rebind.
        matched = client.put(
            "/api/providers/opencode-go",
            json=_provider_body(
                base + "/",
                expected_base_url=base,
                expected_key_configured=True,
            ),
        )
        assert matched.status_code == 200, matched.text
        assert matched.json()["base_url"].rstrip("/") == base

        # Expected fields for a provider that does not exist -> 409.
        missing = client.put(
            "/api/providers/custom-none",
            json=_provider_body(
                "https://new.example/v1",
                expected_base_url="https://new.example/v1",
                expected_key_configured=False,
            ),
        )
        assert missing.status_code == 409
        assert missing.json()["code"] == "provider_rebind_confirmation_required"

        # Legacy clients omitting expected fields still save.
        legacy = client.put(
            "/api/providers/custom-legacy",
            json=_provider_body("https://legacy.example/v1", api_key="sk-legacy"),
        )
        assert legacy.status_code == 200, legacy.text


# ---------------------------------------------------------------------------
# M23: desktop nonce challenge-response
# ---------------------------------------------------------------------------


def test_desktop_verify_returns_nonce_proof_and_is_cross_origin_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    token = "desktop-secret-token"
    nonce = "abcdef0123456789"
    expected = hashlib.sha256(f"{token}:{nonce}".encode("utf-8")).hexdigest()
    monkeypatch.setenv("BUDIAN_DESKTOP_TOKEN", token)

    with _client(tmp_path) as client:
        response = client.get(
            "/api/desktop/verify",
            params={"nonce": nonce},
            headers={"Origin": "tauri://localhost"},
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"proof": expected}
        assert response.headers["access-control-allow-origin"] == "tauri://localhost"
        assert token not in response.text
        assert json_dumps(response.json()).find(token) == -1

        # Also readable from a website origin (only a keyed-nonce oracle).
        web = client.get(
            "/api/desktop/verify",
            params={"nonce": nonce},
            headers={"Origin": "https://evil.example"},
        )
        assert web.status_code == 200
        assert web.json() == {"proof": expected}
        assert web.headers["access-control-allow-origin"] == "https://evil.example"


def test_desktop_verify_rejects_missing_token_or_invalid_nonce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.delenv("BUDIAN_DESKTOP_TOKEN", raising=False)
    with _client(tmp_path) as client:
        no_token = client.get(
            "/api/desktop/verify",
            params={"nonce": "abcdef0123456789"},
            headers={"Origin": "tauri://localhost"},
        )
        assert no_token.status_code == 403
        assert "proof" not in no_token.json()

    monkeypatch.setenv("BUDIAN_DESKTOP_TOKEN", "token")
    with _client(tmp_path) as client:
        for params in (
            {},
            {"nonce": "short"},
            {"nonce": "x" * 129},
            {"nonce": "bad!chars" * 2},
            {"nonce": "abc def ghi jkl mno"},
        ):
            response = client.get(
                "/api/desktop/verify",
                params=params,
                headers={"Origin": "tauri://localhost"},
            )
            assert response.status_code == 403, (params, response.text)
            assert "proof" not in response.json()

        # Env is read at request time: a token set after app creation works.
        monkeypatch.setenv("BUDIAN_DESKTOP_TOKEN", "late-token")
        late_nonce = "0123456789abcdef"
        late = client.get(
            "/api/desktop/verify",
            params={"nonce": late_nonce},
            headers={"Origin": "tauri://localhost"},
        )
        assert late.status_code == 200
        assert late.json()["proof"] == hashlib.sha256(
            f"late-token:{late_nonce}".encode("utf-8")
        ).hexdigest()


def json_dumps(value) -> str:
    import json

    return json.dumps(value)


# ---------------------------------------------------------------------------
# L1: queue endpoint pagination
# ---------------------------------------------------------------------------


class _BlockingProvider:
    name = "blocking"

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    async def stream(self, request):
        self.entered.set()
        while not self.release.is_set():
            await asyncio.sleep(0.01)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def test_queue_endpoint_supports_limit_offset(tmp_path: Path):
    provider = _BlockingProvider()
    app = create_app(
        Settings(
            data_dir=tmp_path / "data",
            provider="mock",
            serve_ui=False,
            retry_attempts=1,
            retry_delay=0,
        ),
        provider=provider,
    )
    try:
        with TestClient(app) as client:
            sid = client.post("/api/sessions", json={"title": "q"}).json()["id"]
            first = client.post(
                f"/api/sessions/{sid}/messages", json={"text": "start"}
            )
            assert first.status_code == 200, first.text
            assert provider.entered.wait(5)
            queued_ids = []
            for text in ("q1", "q2", "q3"):
                queued = client.post(
                    f"/api/sessions/{sid}/messages", json={"text": text}
                )
                assert queued.status_code == 202, queued.text
                queued_ids.append(queued.json()["message"]["id"])

            page1 = client.get(
                f"/api/sessions/{sid}/queue",
                params={"status": "queued", "limit": 2, "offset": 0},
            )
            assert page1.status_code == 200, page1.text
            assert [m["id"] for m in page1.json()["messages"]] == queued_ids[:2]

            page2 = client.get(
                f"/api/sessions/{sid}/queue",
                params={"status": "queued", "limit": 2, "offset": 2},
            )
            assert page2.status_code == 200, page2.text
            assert [m["id"] for m in page2.json()["messages"]] == queued_ids[2:]

            assert client.get(
                f"/api/sessions/{sid}/queue", params={"limit": 0}
            ).status_code == 400
            assert client.get(
                f"/api/sessions/{sid}/queue", params={"offset": -1}
            ).status_code == 400
            provider.release.set()
    finally:
        provider.release.set()
