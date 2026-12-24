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
import shlex
import shutil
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


def test_tauri_bundle_ships_onedir_sidecar_as_resource():
    config = json.loads(_read("src-tauri/tauri.conf.json"))
    assert "externalBin" not in config["bundle"]
    assert config["bundle"]["resources"] == {"binaries/budian-harness-sidecar/": "sidecar/"}
    assert config["bundle"]["macOS"]["signingIdentity"] == "-"
    # 前端只用 Tauri 2 始终注入的 __TAURI_INTERNALS__；不再向网页暴露 __TAURI__。
    assert config["app"]["withGlobalTauri"] is False


def test_build_script_builds_onedir_bundle_with_ui():
    script = _read("desktop/build-sidecar.sh")
    assert "--onedir" in script and "--onefile" not in script
    assert "--add-data" in script and "dist${add_data_sep}dist" in script
    assert 'bundle_dir="$out_dir/budian-harness-sidecar"' in script
    assert "缺少 sidecar 产物" in script
    # Tauri bundle.resources 会解引用符号链接；macOS 侧必须先展开并修 rpath。
    assert 'cp -RL "$built_dir" "$bundle_dir"' in script
    assert "install_name_tool -add_rpath" in script
    entry = _read("desktop/sidecar_entry.py")
    assert "BUDIAN_UI_DIR" in entry


def _logical_shell_lines(script: str) -> list[str]:
    """Join backslash-continued lines so multi-line commands are inspected whole."""
    lines: list[str] = []
    buffer = ""
    for raw in script.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        lines.append(buffer + line)
        buffer = ""
    if buffer:
        lines.append(buffer)
    return lines


def _pip_install_invocations(script: str) -> list[list[str]]:
    """Return token lists for every ``pip install`` invocation in the script.

    The previous contract only looked for literal ``pip" install`` lines and a
    space-padded ``-e``, so a quoted ``"-e"``, ``--editable``/``-e.`` or an
    unquoted ``python -m pip install -e .`` slipped through while the unrelated
    ``pip install --upgrade pip`` line kept the test green.
    """
    invocations: list[list[str]] = []
    for line in _logical_shell_lines(script):
        if "pip" not in line or "install" not in line:
            continue
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            continue
        for index, token in enumerate(tokens):
            if token != "install":
                continue
            prefix = tokens[max(0, index - 4):index]
            if any(
                item in {"pip", "pip3"} or item.endswith("/pip") or item.endswith("/pip3")
                for item in prefix
            ):
                invocations.append(tokens)
            break
    return invocations


def _editable_flags(tokens: list[str]) -> list[str]:
    """Flags pip accepts for editable installs, including attached short values."""
    flags: list[str] = []
    args = tokens[tokens.index("install") + 1:]
    for token in args:
        if token == "--":
            break
        if token == "--editable" or token.startswith("--editable="):
            flags.append(token)
        elif token == "-e" or (token.startswith("-e") and not token.startswith("--")):
            flags.append(token)
    return flags


def test_build_script_installs_non_editable():
    """可编辑安装会让 PyInstaller 只收进 budian_harness，丢掉所有第三方依赖。

    实测：`pip install -e backend` 构建出的二进制启动即 ModuleNotFoundError:
    No module named 'uvicorn'；分析树里 fastapi/starlette/httpx 计数全为 0。
    """
    script = _read("desktop/build-sidecar.sh")
    invocations = _pip_install_invocations(script)
    assert len(invocations) >= 2, invocations
    for tokens in invocations:
        assert not _editable_flags(tokens), tokens

    # 后端必须从包目录路径非可编辑安装进构建 venv，并和 PyInstaller 一起安装。
    backend_installs = [tokens for tokens in invocations if "$backend_native" in tokens]
    assert len(backend_installs) == 1, backend_installs
    # PyInstaller is version-pinned for supply-chain reproducibility; accept
    # either the bare name or an exact `pyinstaller==<version>` specifier.
    pyinstaller_tokens = [
        token for token in backend_installs[0]
        if token == "pyinstaller" or token.startswith("pyinstaller==")
    ]
    assert len(pyinstaller_tokens) == 1, backend_installs[0]
    assert "$backend_native" in backend_installs[0]

    # Shell 层的兜底：任何非注释行都不得夹带可编辑标志或切进 backend 目录
    #（同名包目录会遮蔽已安装的包，让 PyInstaller 只分析源码树）。
    code_lines = [
        line for line in _logical_shell_lines(script)
        if not line.lstrip().startswith("#")
    ]
    for line in code_lines:
        if "install" not in line:
            continue
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError:
            tokens = []
        for token in tokens:
            assert not (
                token in {"-e", "--editable"}
                or token.startswith("--editable=")
                or (token.startswith("-e") and not token.startswith("--"))
            ), line
    assert 'cd "$repo/backend"' not in "\n".join(code_lines)

    # 另一半保护：从 $work 构建，并显式收集整个 budian_harness 包及其依赖。
    assert "--collect-all budian_harness" in script
    pyinstaller_at = script.index('"$venv_python" -m PyInstaller')
    assert script.index('cd "$work"') < pyinstaller_at
    assert "--onedir" in script[pyinstaller_at:]


def test_editable_install_detector_catches_bypass_forms():
    """词法检测本身必须能识别带引号/连写/长选项的可编辑安装写法。"""
    bypass_lines = [
        '"$venv_python" -m "pip" install -e "$backend_native" pyinstaller',
        '$venv_python -m pip install --editable .',
        'python -m pip install -e. backend',
        'pip3 install "-e" "$backend_native"',
        'pip install --editable=backend',
    ]
    for line in bypass_lines:
        invocations = _pip_install_invocations(f"#!/usr/bin/env bash\n{line}\n")
        assert len(invocations) == 1, line
        assert _editable_flags(invocations[0]), line


def test_tauri_shell_passes_parent_pid():
    source = _read("src-tauri/src/lib.rs")
    assert 'arg("--parent-pid")' in source
    assert "std::process::id()" in source


def test_tauri_shell_defaults_to_full_mode_and_resolves_resource_sidecar():
    source = _read("src-tauri/src/lib.rs")
    assert 'command.env("BUDIAN_PROVIDER", "router")' in source
    assert "resource_dir()" in source
    assert 'join("sidecar")' in source
    assert "BUDIAN_BACKEND_BIN" in source


def test_desktop_window_embeds_web_ui_and_opens_external_links_in_browser():
    source = _read("src-tauri/src/lib.rs")
    assert "fn open_external_url(url: String)" in source
    assert "open_external_url," in source
    assert "open_in_browser" not in source
    assert 'Command::new("open")' in source and "xdg-open" in source
    assert '"http" | "https"' in source
    splash = _read("dist/desktop-splash.html")
    assert "open_in_browser" not in splash and "open_external_url" not in splash
    # 就绪后留在桌面窗口内进入本地 Web UI。
    assert "location.replace(BACKEND + '/')" in splash
    ext = _read("dist/external-links.js")
    assert 'invoke("open_external_url", { url })' in ext
    assert "window.open = function" in ext
    assert 'closest("a[href]")' in ext
    assert '"about:blank"' in ext
    assert 'src="external-links.js' in _read("dist/index.html")


def test_tauri_window_default_size_is_compact():
    config = json.loads(_read("src-tauri/tauri.conf.json"))
    window = config["app"]["windows"][0]
    assert (window["width"], window["height"]) == (1080, 720)
    assert (window["minWidth"], window["minHeight"]) == (900, 600)


def test_desktop_shell_external_link_and_splash_node_contract():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, str(ROOT / "backend" / "scripts" / "test-desktop-shell.mjs")],
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_splash_uses_web_loading_and_xiaolan_animation():
    splash = _read("dist/desktop-splash.html")
    for token in (
        "startup-loading",
        "startup-mascot",
        "BUDIAN HARNESS",
        "assets/xiaolan-ui.js",
        "assets/xiaolan.svg",
    ):
        assert token in splash
    assert "--mock" not in splash


def test_app_icons_are_xiaolan():
    from PIL import Image

    icon = Image.open(ROOT / "src-tauri/icons/icon.png").convert("RGBA")
    assert icon.size == (512, 512)
    # between the eyes: brand blue #3479E3
    r, g, b, a = icon.getpixel((256, 256))
    assert a == 255 and abs(r - 52) <= 3 and abs(g - 121) <= 3 and abs(b - 227) <= 3
    # inside the left eye: white
    r, g, b, a = icon.getpixel((200, 200))
    assert a == 255 and r > 240 and g > 240 and b > 240
    # rounded corner: transparent
    assert icon.getpixel((2, 2))[3] == 0
    gen = _read("src-tauri/icons/gen_icons.py")
    assert "xiaolan.svg" in gen and "3479E3" in gen
