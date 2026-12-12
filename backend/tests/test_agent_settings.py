from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.runtime import Runtime
from budian_harness.settings_store import SettingsError, load_basic_settings, save_basic_settings
from budian_harness.store import EventStore


def test_basic_settings_default_and_validation(tmp_path: Path):
    assert load_basic_settings(tmp_path)["agents_enabled"] is True
    saved = save_basic_settings(tmp_path, {"agents_enabled": False, "max_subagents": 3})
    assert saved["agents_enabled"] is False and saved["max_subagents"] == 3
    with pytest.raises(SettingsError):
        save_basic_settings(tmp_path, {"max_subagents": 9})
    with pytest.raises(SettingsError):
        save_basic_settings(tmp_path, {"agents_enabled": "no"})


@pytest.mark.asyncio
async def test_disabled_agents_blocks_spawn(tmp_path: Path):
    store = EventStore(tmp_path / "h.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    runtime = Runtime(store, object(), settings, default_model="m")
    try:
        parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")["id"]
        save_basic_settings(tmp_path, {"agents_enabled": False})
        with pytest.raises(RuntimeError, match="已在设置中关闭"):
            await runtime.spawn_agent(parent, name="w", description="d", prompt="p", permission="read-only")

        save_basic_settings(tmp_path, {"agents_enabled": True, "max_subagents": 1})
        await runtime.spawn_agent(parent, name="w1", description="d", prompt="p", permission="read-only")
        children = store.list_children(parent)
        assert [child["agent_name"] for child in children] == ["w1"]
    finally:
        await runtime.shutdown()


def test_approval_auditor_toggle_via_basic_settings_api(tmp_path: Path):
    from fastapi.testclient import TestClient

    from budian_harness.app import create_app
    from budian_harness.providers.mock import MockProvider

    app = create_app(Settings(data_dir=tmp_path, provider="mock", serve_ui=False), provider=MockProvider())
    with TestClient(app) as client:
        assert client.get("/api/settings/basic").json()["approval_auditor"] is False
        saved = client.put("/api/settings/basic", json={"approval_auditor": True})
        assert saved.status_code == 200
        assert client.get("/api/settings/basic").json()["approval_auditor"] is True
