"""Static contracts for the ZCode parity QA tooling.

These tests guard the *tooling and evidence*, not the current visual state:
the baseline intentionally records mismatches.  Runtime parity is measured by
``docs/ui-qa/zcode_parity_capture.py``; this file makes sure a future change
cannot silently weaken the target values or break the selectors the harness
depends on.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
DOCS = ROOT / "docs"
HARNESS = DOCS / "ui-qa" / "zcode_parity_capture.py"
SLOW_MOCK = DOCS / "ui-qa" / "slow_turn_mock.py"


def _module_literal(name: str):
    tree = ast.parse(HARNESS.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {HARNESS}")


def test_harness_targets_match_zcode_spec():
    targets = _module_literal("TARGETS")
    assert targets["composer"] == {
        "radiusPx": 16,
        "paddingPx": 12,
        "gapPx": 12,
        "borderPx": 0.5,
        "fontPx": 14,
    }
    assert targets["send"] == {"wPx": 28, "hPx": 28}
    assert targets["modelControl"] == {"hPx": 28, "radiusPx": 6}
    assert targets["userMessage"] == {
        "borderPx": 0,
        "topRightRadiusPx": 12,
        "paddingY": 12,
        "paddingX": 16,
    }
    assert targets["statusPreview"] == {"wPx": 320, "radiusPx": 12, "paddingPx": 8}
    assert targets["modelPopover"] == {"wPx": 288, "radiusPx": 8, "paddingPx": 4}

    assert _module_literal("VIEWPORTS") == (
        ("mobile", 390, 844),
        ("desktop", 1440, 900),
    )
    assert _module_literal("THEMES") == ("light", "dark")
    assert _module_literal("PROMPT") == "慢速界面测试"


def test_harness_selectors_exist_in_dist():
    html = (DIST / "index.html").read_text(encoding="utf-8")
    for marker in (
        'id="conversation"',
        'id="composer"',
        'id="prompt"',
        'id="modelControl"',
        'id="send"',
        'id="statusPreview"',
    ):
        assert marker in html, f"harness selector marker missing from index.html: {marker}"
    # The harness selects `.top-task`; the button also carries the composer
    # capsule class, so do not couple this guard to the exact class attribute.
    assert re.search(r'class="[^"]*\btop-task\b[^"]*"', html), (
        "harness selector .top-task missing from index.html"
    )

    css = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(DIST.glob("*.css"))
    )
    app = (DIST / "app.js").read_text(encoding="utf-8")
    source = css + "\n" + app
    for marker in (
        "public-reasoning",
        "run-tool",
        "user-message",
        "composer-toolbar",
        "#modelControl",
        "#send",
        ".top-task",
        "statusPreview",
    ):
        assert marker in source, f"harness marker missing from dist: {marker}"


def test_slow_mock_is_scoped_to_the_qa_prompt():
    source = SLOW_MOCK.read_text(encoding="utf-8")
    assert '_TRIGGER = "慢速界面测试"' in source
    assert 'role == "user" and _TRIGGER in text' in source
    assert 'role == "tool"' in source
    assert '"name": "list_dir"' in source
    assert "MockProvider._original_stream = MockProvider.stream" in source


def test_parity_docs_and_baseline_evidence_are_present():
    spec = (DOCS / "zcode-parity.md").read_text(encoding="utf-8")
    readme = (DOCS / "ui-qa" / "README.md").read_text(encoding="utf-8")
    report = (DOCS / "ui-qa" / "baseline-report.md").read_text(encoding="utf-8")

    for heading in (
        "## 1. 页面结构",
        "## 2. 设计 token",
        "## 3. 组件对照与验收优先级",
        "## 4. 现有静态契约测试的冲突（必须先处理）",
        "## 5. 测量方法与基线",
        "## 6. 建议的验收门槛",
    ):
        assert heading in spec
    assert "test_css_contract.py::test_zcode_conversation_and_composer_contract" in spec
    assert "zcode_parity_capture.py" in readme
    assert "slow_turn_mock.py" in readme
    assert "baseline-report.md" in readme
    assert "test_css_contract.py::test_zcode_conversation_and_composer_contract" in report

    baseline = DOCS / "ui-qa" / "baseline"
    metrics = json.loads((baseline / "metrics.json").read_text(encoding="utf-8"))
    cases = metrics["cases"]
    assert {
        (case["label"], case["theme"])
        for case in cases
    } == {
        ("mobile", "light"),
        ("mobile", "dark"),
        ("desktop", "light"),
        ("desktop", "dark"),
    }
    for case in cases:
        assert len(case["checks"]) == 23, (
            f"unexpected parity check count for {case['label']}-{case['theme']}: "
            f"{len(case['checks'])}"
        )
        assert {
            check["name"] for check in case["checks"]
        } >= {
            "status panel width",
            "status panel within viewport",
            "model menu width",
            "model menu height <= 60dvh",
        }
        for phase in ("empty", "running", "completed", "statusRunning", "modelMenu"):
            assert phase in case
        # 原始 baseline PNG 截图已从仓库移除；metrics.json 仍保留每张截图的
        # 历史相对路径。这里只校验记录结构，不要求已删除的图片文件存在。
        shots = case["shots"]
        assert shots, f"no screenshots recorded for {case['label']}-{case['theme']}"
        for relative in shots.values():
            assert relative.endswith(".png"), f"unexpected screenshot name: {relative}"
            assert relative.startswith(
                f"{case['label']}-{case['theme']}/"
            ), f"screenshot path outside its case directory: {relative}"


def _load_harness_module():
    spec = importlib.util.spec_from_file_location("zcode_parity_capture", HARNESS)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_harness_collects_composer_border_from_cssom():
    source = HARNESS.read_text(encoding="utf-8")
    assert "rule.type === CSSRule.MEDIA_RULE" in source
    assert "window.matchMedia(rule.conditionText)" in source
    assert 'rule.style.getPropertyValue(prop)' in source
    assert "cssomComposerBorder" in source
    assert 'add("composer border", declared_border' in source


def test_declared_border_value_uses_cssom_order_and_longhand_precedence():
    harness = _load_harness_module()
    assert harness.declared_border_value(
        [
            {"selector": "#app .composer", "border": "0.5px solid var(--zd-input-border)"},
            {"selector": "#app .composer", "border": "1px solid var(--zd-input-border)"},
        ]
    ) == "1px solid var(--zd-input-border)"
    assert harness.declared_border_value(
        [{"border": "0.5px solid var(--zd-input-border)", "borderTopWidth": "1px"}]
    ) == "1px"
    assert harness.declared_border_value([]) is None


def test_composer_border_check_uses_declaration_not_chromium_used_value():
    harness = _load_harness_module()
    baseline = json.loads(
        (DOCS / "ui-qa" / "baseline" / "metrics.json").read_text(encoding="utf-8")
    )
    base_case = deepcopy(baseline["cases"][0])
    # Chromium reports 1px for a declared 0.5px border; that used value must
    # not decide this check.
    base_case["completed"]["elements"]["composer"]["borderWidth"] = "1px"

    base_case["composerBorder"] = {
        "declared": "0.5px solid var(--zd-input-border)",
    }
    passing = harness.evaluate_checks(base_case)
    border_check = next(item for item in passing if item["name"] == "composer border")
    assert border_check == {
        "name": "composer border",
        "actual": "0.5px solid var(--zd-input-border)",
        "expected": "0.5px",
        "ok": True,
    }

    base_case["composerBorder"] = {
        "declared": "1px solid var(--zd-input-border)",
    }
    failing = harness.evaluate_checks(base_case)
    border_check = next(item for item in failing if item["name"] == "composer border")
    assert border_check["ok"] is False
    assert border_check["actual"] == "1px solid var(--zd-input-border)"

    assert harness.composer_border_ok(None) is False
