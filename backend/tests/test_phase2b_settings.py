"""Phase 2B 回归：设置/会话路径/WebSocket 关闭码（H15 M10 M11 M14 L16 M23）。"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsError,
    SettingsStore,
    load_basic_settings,
    save_basic_settings,
)
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def _provider(
    provider_id: str = "custom", *, api_key_ref: str | None = None
) -> ProviderConfig:
    return ProviderConfig(
        id=provider_id,
        name=f"{provider_id} provider",
        protocol="openai-chat",
        base_url="https://api.example.com",
        enabled=True,
        models=[
            ModelConfig(
                id="model-1",
                name="Model 1",
                context=128_000,
                output=8_192,
                efforts=["low", "high"],
                default_effort="high",
            )
        ],
        api_key_ref=api_key_ref,
    )


class _FailingSetSecrets(MemorySecretStore):
    def __init__(self, fail_ref: str) -> None:
        super().__init__()
        self.fail_ref = fail_ref

    def set(self, ref: str, value: str) -> None:
        if ref == self.fail_ref:
            raise SettingsError("keychain set failed")
        super().set(ref, value)


class _FailingDeleteSecrets(MemorySecretStore):
    def __init__(self) -> None:
        super().__init__()
        self.fail_ref: str | None = None

    def delete(self, ref: str) -> None:
        if ref == self.fail_ref:
            raise SettingsError("keychain delete failed")
        super().delete(ref)


# ------------------------------------------------------------------ H15


def test_partial_basic_put_preserves_custom_instructions(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        saved = client.put(
            "/api/settings/basic",
            json={
                "custom_instructions": "KEEP ME",
                "agents_enabled": False,
                "max_subagents": 3,
                "approval_auditor": True,
                "cache_prewarm": True,
            },
        )
        assert saved.status_code == 200, saved.text

        # 前端切换「全局缓存预热」只发送这一个字段，不能丢失其它设置。
        toggled = client.put("/api/settings/basic", json={"cache_prewarm": False})
        assert toggled.status_code == 200, toggled.text
        data = client.get("/api/settings/basic").json()
        assert data["custom_instructions"] == "KEEP ME"
        assert data["agents_enabled"] is False
        assert data["max_subagents"] == 3
        assert data["approval_auditor"] is True
        assert data["cache_prewarm"] is False

        # 另一个部分更新也不能把 cache_prewarm 重置回默认值。
        changed = client.put("/api/settings/basic", json={"agents_enabled": True})
        assert changed.status_code == 200
        data = client.get("/api/settings/basic").json()
        assert data["custom_instructions"] == "KEEP ME"
        assert data["agents_enabled"] is True
        assert data["cache_prewarm"] is False

        # 显式空串仍然表示清空自定义指令，而不是「未传入」。
        cleared = client.put("/api/settings/basic", json={"custom_instructions": ""})
        assert cleared.status_code == 200
        data = client.get("/api/settings/basic").json()
        assert data["custom_instructions"] == ""
        assert data["cache_prewarm"] is False
        assert data["approval_auditor"] is True


# ------------------------------------------------------------------ M10


def test_failed_write_keeps_memory_and_disk_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path = tmp_path / "settings.json"
    secrets = MemorySecretStore()
    store = SettingsStore(path, secrets)
    store.upsert_provider(_provider("a"), api_key="old-key")
    before = path.read_text(encoding="utf-8")

    def fail_write(providers):
        raise SettingsError("disk full")

    monkeypatch.setattr(store, "_write", fail_write)
    with pytest.raises(SettingsError, match="disk full"):
        store.set_enabled("a", False)

    assert store.get_provider("a").enabled is True
    assert store.list_providers()[0].enabled is True
    assert path.read_text(encoding="utf-8") == before
    assert secrets.get("a") == "old-key"


def test_failed_write_on_key_update_rolls_back_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path = tmp_path / "settings.json"
    secrets = MemorySecretStore()
    store = SettingsStore(path, secrets)
    store.upsert_provider(_provider("a"), api_key="old-key")
    before = path.read_text(encoding="utf-8")

    def fail_write(providers):
        raise SettingsError("disk full")

    monkeypatch.setattr(store, "_write", fail_write)
    with pytest.raises(SettingsError, match="disk full"):
        store.upsert_provider(_provider("a"), api_key="new-key")

    assert secrets.get("a") == "old-key"
    assert store.get_provider("a").api_key_ref == "a"
    assert path.read_text(encoding="utf-8") == before


def test_secret_set_failure_leaves_no_partial_provider(tmp_path: Path):
    path = tmp_path / "settings.json"
    secrets = _FailingSetSecrets("b")
    store = SettingsStore(path, secrets)

    with pytest.raises(SettingsError, match="keychain set failed"):
        store.upsert_provider(_provider("b"), api_key="secret")

    assert store.get_provider("b") is None
    assert not path.exists()
    assert secrets.get("b") is None


def test_secret_delete_failure_leaves_no_partial_key_update(tmp_path: Path):
    path = tmp_path / "settings.json"
    secrets = _FailingDeleteSecrets()
    store = SettingsStore(path, secrets)
    store.upsert_provider(_provider("a", api_key_ref="old-ref"))
    secrets.set("old-ref", "old-key")
    before = path.read_text(encoding="utf-8")

    secrets.fail_ref = "old-ref"
    with pytest.raises(SettingsError, match="keychain delete failed"):
        store.upsert_provider(_provider("a"), api_key="new-key")

    assert secrets.get("a") is None
    assert secrets.get("old-ref") == "old-key"
    assert store.get_provider("a").api_key_ref == "old-ref"
    assert path.read_text(encoding="utf-8") == before


def test_failed_delete_provider_preserves_memory_and_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path = tmp_path / "settings.json"
    secrets = MemorySecretStore()
    store = SettingsStore(path, secrets)
    store.upsert_provider(_provider("a"), api_key="key")

    def fail_write(providers):
        raise SettingsError("disk full")

    monkeypatch.setattr(store, "_write", fail_write)
    with pytest.raises(SettingsError, match="disk full"):
        assert store.delete_provider("a") is True

    assert store.get_provider("a") is not None
    assert secrets.get("a") == "key"


# ------------------------------------------------------------------ M11


def test_concurrent_basic_saves_are_serialized_without_lost_updates(tmp_path: Path):
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def writer(field: str, value) -> None:
        try:
            barrier.wait(timeout=5)
            for _ in range(40):
                save_basic_settings(tmp_path, {field: value})
        except BaseException as exc:  # noqa: BLE001 - 收集线程内失败供断言
            errors.append(exc)

    threads = [
        threading.Thread(target=writer, args=("cache_prewarm", False)),
        threading.Thread(target=writer, args=("approval_auditor", True)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert all(not thread.is_alive() for thread in threads)
    assert errors == []
    data = load_basic_settings(tmp_path)
    assert data["cache_prewarm"] is False
    assert data["approval_auditor"] is True
    assert list(tmp_path.glob(".basic.json.*.tmp")) == []


# ------------------------------------------------------------------ M14


@pytest.mark.parametrize(
    "content",
    [
        "{not valid json",
        '{"providers": "not-a-list"}',
        '{"providers": [{"id": "x", "protocol": {}, "models": []}]}',
    ],
)
def test_corrupt_settings_is_preserved_and_warns(tmp_path: Path, content: str):
    path = tmp_path / "settings.json"
    path.write_text(content, encoding="utf-8")
    store = SettingsStore(path, MemorySecretStore())

    assert store.load() == []
    # 后续懒加载读取同一实例不能再次崩溃。
    assert store.list_providers() == []
    assert store.get_provider("missing") is None
    assert store.recovery_warning
    backups = list(tmp_path.glob("settings.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == content
    assert store.recovery_backup == backups[0]
    assert not path.exists()


def test_app_starts_with_corrupt_settings_and_exposes_warning(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    corrupt = data_dir / "settings.json"
    original = '{"providers": ['
    corrupt.write_text(original, encoding="utf-8")
    settings = Settings(data_dir=data_dir, provider="mock", serve_ui=False)

    success = False
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        warning = health.json()["settings_warning"]
        assert warning and "设置文件" in warning

        # API 可用，后续懒加载不再抛 SettingsError 令服务不可用。
        assert client.get("/api/providers").status_code == 200
        assert client.get("/api/settings/basic").status_code == 200
        assert (
            client.put("/api/settings/basic", json={"cache_prewarm": False}).status_code
            == 200
        )
        success = True
    assert success
    backups = list(data_dir.glob("settings.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original


# ------------------------------------------------------------------ L16


def test_patch_session_workspace_uses_creation_validation(tmp_path: Path):
    existing = tmp_path / "existing-dir"
    existing.mkdir()
    regular_file = tmp_path / "not-a-directory.txt"
    regular_file.write_text("file", encoding="utf-8")
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        session = client.post("/api/sessions", json={"title": "ws"}).json()
        sid = session["id"]
        before = client.get(f"/api/sessions/{sid}").json()

        for bad in (
            "",
            "   ",
            "relative/dir",
            str(tmp_path / "does-not-exist"),
            str(regular_file),
        ):
            response = client.patch(
                f"/api/sessions/{sid}", json={"workspace": bad}
            )
            assert response.status_code == 400, (bad, response.text)
            assert client.get(f"/api/sessions/{sid}").json() == before

        # 创建接口同样拒绝非法 workspace。
        assert (
            client.post("/api/sessions", json={"workspace": "relative/dir"}).status_code
            == 400
        )
        assert (
            client.post(
                "/api/sessions", json={"workspace": str(tmp_path / "missing")}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/sessions", json={"workspace": str(regular_file)}
            ).status_code
            == 400
        )

        ok = client.patch(f"/api/sessions/{sid}", json={"workspace": str(existing)})
        assert ok.status_code == 200, ok.text
        assert client.get(f"/api/sessions/{sid}").json()["workspace"] == str(existing)


# ------------------------------------------------------------------ M23


def test_websocket_auth_and_missing_session_use_observable_close_codes(
    tmp_path: Path,
):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        api_token="tok",
    )
    auth = {"Authorization": "Bearer tok"}
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        sid = client.post("/api/sessions", json={}, headers=auth).json()["id"]

        # 未认证：accept 后以 4401 关闭，浏览器可观察并停止重连。
        with client.websocket_connect(f"/ws/sessions/{sid}") as socket:
            with pytest.raises(WebSocketDisconnect) as exc_info:
                socket.receive_json()
            assert exc_info.value.code == 4401

        # 会话不存在：accept 后以 4404 关闭。
        with client.websocket_connect(
            "/ws/sessions/missing-session", headers=auth
        ) as socket:
            with pytest.raises(WebSocketDisconnect) as exc_info:
                socket.receive_json()
            assert exc_info.value.code == 4404
