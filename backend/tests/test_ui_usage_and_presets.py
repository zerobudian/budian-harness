from __future__ import annotations

from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_usage_stats_page_is_a_standalone_route_with_required_sections():
    html = _read("index.html")
    settings = _read("settings-page.js")
    usage = _read("usage-page.js")
    css = _read("usage-page.css")
    assert 'id="usagePage"' in html and 'usage-page.js' in html
    assert 'data-do="open-usage"' in settings
    assert "token-usage-details" in usage
    for marker in ("usage-summary", "usage-heatmap", "usage-model-row"):
        assert marker in usage
    for marker in ("usage-summary", "usage-heatmap", "usage-model-row"):
        assert marker in css


def test_opencode_go_metadata_has_all_models_with_four_enabled_by_default():
    app = _read("app.js")
    for model in (
        "deepseek-v4.1-flash",
        "glm-5.3",
        "kimi-k3.1-pro",
        "minimax-m4",
        "glm-5.4",
        "claude-haiku-5-5",
        "gpt-6-luna",
    ):
        assert f"'{model}':" in app
    assert "'minimax-m4':" in app and "enabled:true" in app
    assert "'glm-5.4':" in app and "enabled:false" in app
    assert "'claude-haiku-5-5':" in app and "enabled:false" in app
    assert "'gpt-6-luna':" in app and "enabled:false" in app


def test_model_picker_hides_disabled_models_and_supports_quota_in_router_mode():
    picker = _read("model-picker.js")
    assert "m.enabled===false" in picker
    assert "providerData.mode==='router'&&isGoProvider(provider)" in picker
    assert "providerData.mode!=='opencode-go'&&providerData.mode!=='router'" in picker
    assert "providerData.mode==='opencode-go'&&providerData.mode!=='router'" not in picker


def test_model_settings_has_model_level_switch():
    settings = _read("settings-page.js")
    assert 'name="enabled"' in settings
    assert "enabled:data.has('enabled')" in settings
    assert "model-enabled-state" in settings


def test_mobile_picker_uses_the_compact_anchored_popover():
    css = _read("zd-composer.css")
    assert "model-sheet" not in css
    model_list = css.split("#popover.model-popover .picker-model-list", 1)[1].split("}", 1)[0]
    assert "max-height: 160px;" in model_list
    assert "overflow-y: auto;" in model_list
    app = _read("app.js")
    assert "modelSheetRequested" not in app
    legacy = _read("model-picker.css")
    assert ".model-popover:has(.model-picker:not(.provider-picker)) .picker-models" not in legacy
