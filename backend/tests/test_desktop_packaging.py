"""桌面打包链的契约（审计 2026-12-14：装出来的包既没有 sidecar 也没有 UI）。

真实缺陷：
* `tauri.conf.json` 没有 `externalBin` → 安装包里没有 sidecar，壳只会显示“请手动启动后端”；
* `build-sidecar.sh` 不把 `dist/` 打进可执行文件，`ui_dir` 又基于 `__file__` →
  冻结后指向 `<tmp>/dist`，`GET /` 直接 404（白屏）；
* 壳 spawn 完就把 Child 丢了，退出/崩溃会留下孤儿后端。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from budian_harness import main as cli
from budian_harness.app import create_app
from budian_harness.config import Settings, resolve_ui_dir

ROOT = Path(__file__).resolve().parents[2]


def _make_ui(directory: Path) -> Path:
    ui = directory / "dist"
    ui.mkdir(parents=True)
    (ui / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    return ui


def test_ui_dir_honours_env(monkeypatch, tmp_path):
    ui = _make_ui(tmp_path)
    monkeypatch.setenv("BUDIAN_UI_DIR", str(ui))
    assert resolve_ui_dir() == ui


def test_ui_dir_uses_bundle_when_frozen(monkeypatch, tmp_path):
    ui = _make_ui(tmp_path / "bundle")
    monkeypatch.delenv("BUDIAN_UI_DIR", raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    assert resolve_ui_dir() == ui


def test_ui_dir_falls_back_to_source_tree(monkeypatch):
    monkeypatch.delenv("BUDIAN_UI_DIR", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    assert resolve_ui_dir() == ROOT / "dist"


def test_health_reports_ui_availability(tmp_path):
    ui = _make_ui(tmp_path / "ui")
    settings = Settings(data_dir=tmp_path, provider="mock", serve_ui=True, ui_dir=ui)
    app = create_app(settings)
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        assert client.get("/api/health").json()["ui_available"] is True
        assert client.get("/").status_code == 200

    missing = Settings(data_dir=tmp_path, provider="mock", serve_ui=True, ui_dir=tmp_path / "nope")
    app2 = create_app(missing)
    with TestClient(app2) as client:
        assert client.get("/api/health").json()["ui_available"] is False


def test_parent_watchdog_detects_dead_parent():
    assert cli._parent_alive(os.getpid()) is True
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    time.sleep(0.1)
    assert cli._parent_alive(child.pid) is False


def test_parent_watchdog_fires_once_when_parent_dies():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    fired: list[bool] = []
    thread = cli._watch_parent(child.pid, interval=0.05, on_dead=lambda: fired.append(True))
    thread.join(timeout=3)
    assert fired == [True]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_tauri_bundle_declares_external_bin():
    config = json.loads(_read("src-tauri/tauri.conf.json"))
    assert config["bundle"]["externalBin"] == ["binaries/budian-harness-sidecar"]


def test_build_script_bundles_ui_and_triple_name():
    script = _read("desktop/build-sidecar.sh")
    assert "--add-data" in script and "dist${add_data_sep}dist" in script
    assert "budian-harness-sidecar-${triple}" in script
    entry = _read("desktop/sidecar_entry.py")
    assert "BUDIAN_UI_DIR" in entry


def test_build_script_installs_non_editable():
    """可编辑安装会让 PyInstaller 只收进 budian_harness，丢掉所有第三方依赖。

    实测：`pip install -e backend` 构建出的二进制启动即 ModuleNotFoundError:
    No module named 'uvicorn'；分析树里 fastapi/starlette/httpx 计数全为 0。
    """
    script = _read("desktop/build-sidecar.sh")
    install_lines = [line for line in script.splitlines() if "pip\" install" in line or "pip' install" in line]
    assert install_lines, script
    assert not any(' -e ' in line for line in install_lines), install_lines
    # 也不能在包目录里构建（同名目录会遮蔽已安装的包）
    assert 'cd "$repo/backend"' not in script


def test_tauri_shell_passes_parent_pid():
    source = _read("src-tauri/src/lib.rs")
    assert 'arg("--parent-pid")' in source
    assert "std::process::id()" in source
