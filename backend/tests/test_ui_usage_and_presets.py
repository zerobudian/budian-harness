"""用量页、模型预设与选择器的回归测试。

模型预设启用/禁用与选择器过滤已由 Node VM 场景驱动真实 dist 脚本验证；
这里保留用量页的内容/布局标记、设置页模型开关的表单序列化契约，以及
移动端弹出层的 CSS 布局契约（纯样式约束）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "dist"
SCENARIOS = Path(__file__).resolve().parent / "fixtures" / "phase3_scenarios.js"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _run(scenario: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, str(SCENARIOS), scenario],
        capture_output=True, text=True, check=True, timeout=40,
    )
    return json.loads(completed.stdout)


def test_usage_stats_page_has_required_sections_and_layout_markers():
    html = _read("index.html")
    usage = _read("usage-page.js")
    css = _read("usage-page.css")
    assert 'id="usagePage"' in html and 'usage-page.js' in html
    assert "token-usage-details" in usage
    for marker in ("usage-summary", "usage-heatmap", "usage-model-row"):
        assert marker in usage
    for marker in ("usage-summary", "usage-heatmap", "usage-model-row"):
        assert marker in css


def test_opencode_go_presets_and_picker_filter_disabled_models():
    data = _run("picker_filtering_and_presets")
    enabled = ["deepseek-v4.1-flash", "glm-5.3", "kimi-k3.1-pro", "minimax-m4"]
    assert data["routerIds"] == enabled
    assert data["previewIds"] == enabled
    assert data["routerQuota"] is True
    assert data["previewQuota"] is False
    assert data["presets"] == enabled + ["glm-5.4", "claude-haiku-5-5", "gpt-6-luna"]
    assert data["metadata"] == {
        "deepseek-v4.1-flash": True,
        "glm-5.3": True,
        "kimi-k3.1-pro": True,
        "minimax-m4": True,
        "glm-5.4": False,
        "claude-haiku-5-5": False,
        "gpt-6-luna": False,
    }


def test_model_settings_has_model_level_switch():
    settings = _read("settings-page.js")
    assert 'name="enabled"' in settings
    assert "enabled:data.has('enabled')" in settings
    assert "model-enabled-state" in settings


def test_mobile_picker_uses_the_compact_anchored_popover():
    css = _read("zd-composer.css")
    assert "model-sheet" not in css
    model_list = css.split("#popover.model-popover .picker-model-list", 1)[1].split("}", 1)[0]
    assert "max-height: none;" in model_list
    assert "overflow-y: visible;" in model_list
    app = _read("app.js")
    assert "modelSheetRequested" not in app
    legacy = _read("model-picker.css")
    assert ".model-popover:has(.model-picker:not(.provider-picker)) .picker-models" not in legacy
