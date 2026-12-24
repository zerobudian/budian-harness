"""M29 桌面打包链契约：workflow 在 Tauri 构建前按平台产出 onedir sidecar。

真实脚本执行需要 PyInstaller/网络，这里用静态契约 + bash 语法检查兜底：
* workflow 必须安装 Python 3.12，并在 `tauri-action` 之前运行 sidecar 脚本；
* 脚本必须用平台对应的 venv python 调 `-m pip` / `-m PyInstaller`；
* 必须用 `--onedir` 产出可执行文件 + `_internal/`，产物缺失时非零退出。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_workflow_builds_sidecar_before_tauri_on_each_platform():
    workflow = (ROOT / ".github/workflows/desktop-build.yml").read_text(encoding="utf-8")
    sidecar_at = workflow.index("- name: Build sidecar")
    tauri_at = workflow.index("- name: Build Tauri bundles")
    assert sidecar_at < tauri_at, "sidecar must be built before tauri-action bundles the sidecar resources"
    step = workflow[sidecar_at:tauri_at]
    assert "shell: bash" in step
    assert "PYTHON: python" in step
    assert "bash desktop/build-sidecar.sh" in step
    assert re.search(r"uses:\s*actions/setup-python@[0-9a-f]{40}\b", workflow)
    assert 'python-version: "3.12"' in workflow
    assert "matrix.platform" in workflow  # runs on ubuntu/windows/macos runners
    assert "macos-26-intel" in workflow
    assert "mac_arch: x86_64" in workflow
    assert "budian-harness-macos-x64" in workflow
    # 1.3.2-1224 temporarily omits the macOS arm64 target.
    assert "budian-harness-macos-arm64" not in workflow
    assert "name: ${{ matrix.artifact }}" in workflow
    assert "expected_arch='${{ matrix.mac_arch }}'" in workflow
    assert "Verify macOS ad-hoc signature" in workflow
    assert "codesign --verify --deep --strict --verbose=2" in workflow


def test_sidecar_script_uses_cross_platform_python_and_module_invocations():
    script = (ROOT / "desktop/build-sidecar.sh").read_text(encoding="utf-8")
    assert "Scripts/python.exe" in script and "venv/bin/python" in script
    assert '"$venv_python" -m "pip" install' in script
    assert '"$venv_python" -m PyInstaller' in script
    assert "venv/bin/pip" not in script


def test_sidecar_script_builds_onedir_and_validates_artifacts():
    script = (ROOT / "desktop/build-sidecar.sh").read_text(encoding="utf-8")
    assert "--onedir" in script and "--onefile" not in script
    assert 'bundle_dir="$out_dir/budian-harness-sidecar"' in script
    assert 'cp -RL "$built_dir" "$bundle_dir"' in script
    # macOS: Tauri 解引用符号链接会让 _internal/Python 的 rpath 失效，构建时展开并补 rpath。
    assert "install_name_tool -add_rpath" in script and "@loader_path" in script
    assert "codesign --force --sign -" in script
    assert "缺少 sidecar 产物" in script
    # 缺可执行文件或 _internal 时必须失败，而不是静默产出无法打包的目录。
    missing_start = script.index("缺少 sidecar 产物")
    assert "exit 1" in script[missing_start:missing_start + 400]
    self_check = script.rsplit('"$built" --help', 1)[1]
    assert "exit 1" in self_check


def test_sidecar_script_is_valid_bash():
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is not installed")
    completed = subprocess.run(
        [bash, "-n", str(ROOT / "desktop/build-sidecar.sh")],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert completed.returncode == 0, completed.stderr
