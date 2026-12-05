"""P0-01 回归：Linux/Android 上密钥存储与供应商保存。

默认 KeychainSecretStore 只支持 macOS；本机（Linux）必须回退到
0600 文件存储，保存/读取/删除供应商 Key 全程不 500。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.settings_store import (
    FileSecretStore,
    KeychainSecretStore,
    SettingsError,
    default_secret_store,
)


def test_file_secret_store_roundtrip(tmp_path: Path):
    store = FileSecretStore(tmp_path / "secrets.json")
    store.set("provider-1", "sk-test-123")
    assert store.get("provider-1") == "sk-test-123"
    assert store.get("missing") is None
    store.delete("provider-1")
    assert store.get("provider-1") is None
    # 文件权限 0600，不随 umask 泄漏
    mode = (tmp_path / "secrets.json").stat().st_mode & 0o777
    assert mode == 0o600


def test_default_secret_store_platform(tmp_path: Path):
    if sys.platform == "darwin":
        assert isinstance(default_secret_store(tmp_path), KeychainSecretStore)
    else:
        assert isinstance(default_secret_store(tmp_path), FileSecretStore)


def test_keychain_missing_binary_raises_settings_error():
    def missing(argv):
        raise FileNotFoundError("security")

    store = KeychainSecretStore(runner=missing)
    with pytest.raises(SettingsError):
        store.set("provider-1", "sk-x")


def _client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    return TestClient(create_app(settings, provider=MockProvider()))


def test_save_provider_with_api_key_on_linux(tmp_path: Path):
    """P0-01 复现：Linux 上 PUT /api/providers 带 api_key 必须 200，不能 500。"""
    with _client(tmp_path) as client:
        body = {
            "name": "custom-openai",
            "protocol": "openai-chat",
            "base_url": "https://api.example.com/v1",
            "enabled": True,
            "api_key": "sk-live-abc",
            "models": [{
                "id": "model-x", "name": "Model X", "context": 1000000,
                "image": False, "native_search": False,
                "efforts": ["low", "high"], "default_effort": "high",
            }],
        }
        response = client.put("/api/providers/custom-openai", json=body)
        assert response.status_code == 200, response.text
        # Key 已存（文件存储），标记为已配置
        assert response.json()["api_key_configured"] is True
        # 查看接口可取回
        revealed = client.get("/api/providers/custom-openai/key")
        assert revealed.status_code == 200
        assert revealed.json()["api_key"] == "sk-live-abc"
        # 密钥文件不可全局读
        secrets_path = tmp_path / "data" / "secrets.json"
        if secrets_path.exists():
            assert secrets_path.stat().st_mode & 0o777 == 0o600


def test_provider_upsert_rejects_persistent_ultra(tmp_path: Path):
    """P1-6：ultra 是 UI 专属档，不得写进供应商配置。"""
    with _client(tmp_path) as client:
        body = {
            "name": "u-provider", "protocol": "openai-chat",
            "base_url": "https://api.example.com/v1", "enabled": True,
            "models": [{
                "id": "m1", "name": "M1", "context": 1000000,
                "efforts": ["low", "ultra"], "default_effort": "ultra",
            }],
        }
        response = client.put("/api/providers/u-provider", json=body)
        assert response.status_code == 200, response.text
        model = response.json()["models"][0]
        assert "ultra" not in model["efforts"]
        assert model["default_effort"] != "ultra"


def test_provider_upsert_ultra_only_model_rejected(tmp_path: Path):
    with _client(tmp_path) as client:
        body = {
            "name": "u-only", "protocol": "openai-chat",
            "base_url": "https://api.example.com/v1", "enabled": True,
            "models": [{
                "id": "m1", "name": "M1", "context": 1000000,
                "efforts": ["ultra"], "default_effort": "high",
            }],
        }
        response = client.put("/api/providers/u-only", json=body)
        assert response.status_code == 400
        assert "ultra" in response.json()["detail"]
