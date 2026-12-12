from __future__ import annotations

import os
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


@pytest.mark.asyncio
async def test_basic_settings_cache_invalidated_when_stat_is_unchanged(tmp_path: Path, monkeypatch):
    """回归：FAT/FUSE 粒度下两次保存 mtime 相同，第二次的值也必须立刻可见。

    这里把 basic.json 的 os.stat 冻结成同一组 (mtime_ns, st_size, st_ino)，
    模拟真实文件系统两次写入落在同一时间戳、且替换后 stat 三元组不变。
    修复前三个缓存只认 st_mtime_ns，第二次保存后会一直返回旧值。
    """
    from types import SimpleNamespace

    store = EventStore(tmp_path / "h.sqlite3")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    runtime = Runtime(store, object(), settings, default_model="m")
    try:
        save_basic_settings(
            tmp_path,
            {
                "agents_enabled": False,
                "max_subagents": 2,
                "custom_instructions": "第一版",
                "approval_auditor": False,
            },
        )
        assert runtime._agent_limits() == (False, 2)
        assert runtime._custom_instructions() == "第一版"
        assert runtime._approval_auditor_enabled() is False

        path = tmp_path / "basic.json"
        frozen = SimpleNamespace(
            st_mtime_ns=1_700_000_000_123_456_789,
            st_size=128,
            st_ino=424242,
        )
        real_stat = os.stat

        def fake_stat(target, *args, **kwargs):
            try:
                is_basic = os.fspath(target) == os.fspath(path)
            except TypeError:  # os.stat(fd)
                is_basic = False
            return frozen if is_basic else real_stat(target, *args, **kwargs)

        monkeypatch.setattr(os, "stat", fake_stat)
        # 用冻结后的同一 stat 再读一次，确保缓存键已落在“旧”三元组上。
        assert runtime._agent_limits() == (False, 2)
        assert path.stat().st_mtime_ns == frozen.st_mtime_ns

        save_basic_settings(
            tmp_path,
            {
                "agents_enabled": True,
                "max_subagents": 5,
                "custom_instructions": "第二版",
                "approval_auditor": True,
            },
        )
        assert path.stat().st_mtime_ns == frozen.st_mtime_ns
        # 保存代次变化必须让同一 stat 三元组的旧缓存立即失效。
        assert runtime._agent_limits() == (True, 5)
        assert runtime._custom_instructions() == "第二版"
        assert runtime._approval_auditor_enabled() is True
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
