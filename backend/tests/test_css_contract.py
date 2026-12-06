"""CSS 契约守卫。

真实事故：一个代理把 dist/ui.css 删了 333 行（.send/.composer/.composer-area 等核心规则
全丢），而 451 个后端测试 + 4 套现有 E2E 依然全绿——因为 E2E 只用 getBoundingClientRect
判断"可见"，没有样式的元素同样"可见"。这个测试从契约层兜住：关键选择器必须存在，
且关键元素必须有预期计算样式。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "dist"


def _css(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "selector",
    [
        r"\.composer\b",            # 输入框外壳
        r"\.composer-inner\b",      # 输入框宽度容器
        r"\.composer-area\b",       # 底部区域
        r"\.composer-toolbar\b",    # 工具行
        r"\.send\b",                # 发送键
        r"\.context-strip\b",       # 上下文条
        r"\.inspector\b",           # 右栏
        r"\.sidebar\b",             # 左栏
        r"\.turn\b",                # 对话轮
        r"\.answer\b",              # 回答
        r"\.vui-root\b",            # VisualUI 根
        r"\.md-code-inline\b",      # 行内代码
    ],
)
def test_critical_selectors_exist(selector):
    combined = _css("ui.css") + _css("model-picker.css")
    assert re.search(selector, combined), f"critical selector missing from CSS: {selector}"


def test_user_mandated_rules_survive():
    ui = _css("ui.css")
    # 用户裁定：新对话隐藏上下文条；工作区左对齐进工具行；发送键大圆
    assert re.search(r"#contextStrip:empty\s*\{[^}]*display\s*:\s*none", ui)
    assert ".home-workspace" in ui
    send = re.findall(r"\.send\s*\{[^}]*\}", ui)
    assert send, ".send block missing"
    assert any(re.search(r"border-radius\s*:\s*50%", block) for block in send), "send button must stay a circle"
    assert any(re.search(r"width\s*:\s*(3[8-9]|4[0-9])px", block) for block in send), "send button must stay 38-49px"


def test_stylesheets_are_not_emptied():
    ui_lines = len(_css("ui.css").splitlines())
    picker_lines = len(_css("model-picker.css").splitlines())
    # 事故阈值：曾从 1242 行被删到 899 行；留足余量但不允许大面积删除
    assert ui_lines > 900, f"ui.css shrank suspiciously: {ui_lines} lines"
    assert picker_lines > 900, f"model-picker.css shrank suspiciously: {picker_lines} lines"
    for name in ("ui.css", "model-picker.css"):
        text = _css(name)
        opens, closes = text.count("{"), text.count("}")
        assert abs(opens - closes) <= 2, f"{name} has unbalanced braces ({opens}/{closes})"


def test_scripts_referenced_by_index_exist():
    html = (DIST / "index.html").read_text(encoding="utf-8")
    for src in re.findall(r'src="([^"?]+)', html):
        assert (DIST / src).is_file(), f"index.html references missing script: {src}"
    for href in re.findall(r'href="([^"?]+\.css)', html):
        assert (DIST / href).is_file(), f"index.html references missing stylesheet: {href}"
