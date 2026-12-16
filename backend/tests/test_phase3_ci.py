"""M29 桌面打包链契约：workflow 在 Tauri 构建前按平台产出带三元组的 sidecar。

真实脚本执行需要 PyInstaller/网络，这里用静态契约 + bash 语法检查兜底：
* workflow 必须安装 Python 3.12，并在 `tauri-action` 之前运行 sidecar 脚本；
* 脚本必须用平台对应的 venv python 调 `-m pip` / `-m PyInstaller`；
* 必须校验 `<name>-<triple>` 产物，缺三元组或产物时非零退出。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_workflow_builds_sidecar_before_tauri_on_each_platform():
    workflow = (ROOT / ".github/workflows/desktop-build.yml").read_text(encoding="utf-8")
    sidecar_at = workflow.index("- name: Build sidecar")
    tauri_at = workflow.index("- name: Build Tauri bundles")
    assert sidecar_at < tauri_at, "sidecar must be built before tauri-action packages externalBin"
    step = workflow[sidecar_at:tauri_at]
    assert "shell: bash" in step
    assert "PYTHON: python" in step
    assert "bash desktop/build-sidecar.sh" in step
    assert "actions/setup-python@v5" in workflow
    assert 'python-version: "3.12"' in workflow
    assert "matrix.platform" in workflow  # runs on ubuntu/windows/macos runners


def test_sidecar_script_uses_cross_platform_python_and_module_invocations():
    script = (ROOT / "desktop/build-sidecar.sh").read_text(encoding="utf-8")
    assert "Scripts/python.exe" in script and "venv/bin/python" in script
    assert '"$venv_python" -m "pip" install' in script
    assert '"$venv_python" -m PyInstaller' in script
    assert "venv/bin/pip" not in script


def test_sidecar_script_requires_target_triple_and_validates_artifacts():
    script = (ROOT / "desktop/build-sidecar.sh").read_text(encoding="utf-8")
    assert "TAURI_TARGET_TRIPLE" in script and "rustc -vV" in script
    assert 'triple_name="budian-harness-sidecar-${triple}${exe_suffix}"' in script
    assert 'cp "$out_dir/$built_name" "$triple_target"' in script
    assert "缺少 sidecar 产物" in script
    assert "找不到目标三元组" in script
    # 缺三元组时必须失败，而不是只打印警告后继续产出无法打包的文件。
    triple_start = script.index('找不到目标三元组')
    triple_branch = script[triple_start:script.index("fi", triple_start)]
    assert "exit 1" in script[triple_start:triple_start + 400]
    assert triple_branch
    self_check = script.rsplit('"$triple_target" --help', 1)[1]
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
