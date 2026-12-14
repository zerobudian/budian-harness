"""CLI 入口与「显式离线」语义（此前零覆盖，见 docs/code-index/04）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness import main as cli
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.settings_store import (
    ModelConfig,
    SettingsStore,
    default_secret_store,
    default_settings,
)


def _run_cli(monkeypatch, argv: list[str]) -> dict:
    captured: dict = {}

    def fake_run(app, host=None, port=None, log_level=None):
        captured.update({"app": app, "host": host, "port": port})

    monkeypatch.setattr(sys, "argv", ["budian-harness", *argv])
    monkeypatch.setattr(cli.uvicorn, "run", fake_run)
    monkeypatch.setattr(cli, "_open_browser_later", lambda settings: captured.setdefault("opened", True))
    cli.main()
    return captured


def test_cli_applies_host_port_and_data_dir(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    captured = _run_cli(
        monkeypatch,
        ["--host", "0.0.0.0", "--port", "9100", "--data-dir", str(data_dir), "--mock", "--no-ui"],
    )
    settings = captured["app"].state.settings
    assert settings.host == "0.0.0.0"
    assert settings.port == 9100
    assert settings.data_dir == data_dir
    assert settings.provider == "mock"
    assert settings.mock_only is True
    assert settings.serve_ui is False
    assert "opened" not in captured  # --no-ui 时不开浏览器


def test_cli_open_flag_only_when_ui_served(monkeypatch, tmp_path):
    captured = _run_cli(monkeypatch, ["--data-dir", str(tmp_path), "--open"])
    assert captured.get("opened") is True


def _seed_provider_with_key(data_dir: Path) -> None:
    # 必须用落盘 secret store：create_app 会自己开一个 FileSecretStore 读同一个目录。
    data_dir.mkdir(parents=True, exist_ok=True)
    store = SettingsStore(data_dir / "settings.json", default_secret_store(data_dir))
    provider = default_settings()[0]
    provider.api_key_ref = "deepseek-real"
    provider.models = [ModelConfig(
        id="deepseek-test", name="DeepSeek Test", context=128_000, output=8_192,
        image=False, native_search=False, efforts=["low", "high"], default_effort="high",
    )]
    store.save([provider])
    store.secrets.set("deepseek-real", "sk-real-key")


def test_mock_only_stays_offline_even_with_configured_keys(tmp_path):
    """`./start.sh mock` 承诺离线：即使本机配了带 Key 的供应商也不能偷偷走真实 API。"""
    _seed_provider_with_key(tmp_path)
    settings = Settings(data_dir=tmp_path, provider="mock", mock_only=True, serve_ui=False)
    app = create_app(settings)
    with TestClient(app) as client:
        body = client.get("/api/health").json()
    assert body["provider"] == "mock"
    assert body["lost_queue_items"] == 0


def test_mock_upgrades_to_router_without_mock_only(tmp_path):
    """不带 --mock 时保留原有行为：有可用 Key 就自动升级 router（P1-01）。"""
    _seed_provider_with_key(tmp_path)
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=False)
    app = create_app(settings)
    with TestClient(app) as client:
        body = client.get("/api/health").json()
    assert body["provider"] == "router"
