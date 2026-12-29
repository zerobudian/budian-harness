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
    assert any(re.search(r"width\s*:\s*28px", block) for block in send), "send button must stay 28px (ZCode icon-md)"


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


def test_zcode_conversation_and_composer_contract():
    """ZCode 对话/输入契约：气泡、输入胶囊、运行状态和富回答容器。"""
    conv = _css("zd-conversation.css")
    comp = _css("zd-composer.css")
    tokens = _css("zd-tokens.css")
    app = (DIST / "app.js").read_text(encoding="utf-8")

    bubble = conv.split("#conversation .turn.user-turn .user-message", 1)[1].split("}", 1)[0]
    assert "max-width: 100%;" in bubble
    assert "padding: 12px 16px;" in bubble
    assert "border: 0;" in bubble
    assert "border-radius: var(--zd-radius-lg);" in bubble
    assert "background: var(--zd-user-bubble);" in bubble
    assert "--zd-user-max: 36rem;" in tokens
    assert "--zd-radius-lg: 12px;" in tokens
    assert "--zd-user-bubble: rgba(13, 13, 13, 0.05);" in tokens
    assert "--zd-user-bubble: rgba(255, 255, 255, 0.08);" in tokens

    chip = comp.split("#app .context-chip {", 1)[1].split("}", 1)[0]
    assert "height: 32px;" in chip
    assert "border: 0.5px solid var(--zd-input-border);" in chip
    assert "border-radius: 999px;" in chip
    assert "background: color-mix(in srgb, var(--zd-input) 72%, transparent);" in chip
    assert "font-size: var(--zd-text-base);" in chip
    assert "justify-content: center;" in comp.split("#app .composer-status {", 1)[1].split("}", 1)[0]
    assert "color: var(--zd-fg-subtle);" in comp.split("#app .context-chip .status-capsule-secondary {", 1)[1].split("}", 1)[0]
    # The reasoning-token pill was intentionally removed from above the composer.
    assert ".reasoning-chip" not in comp
    assert "reasoning-chip" not in app

    # Run status line: reasoning tokens + per-type tool counts; no file-count duplicate.
    joined = app + conv + comp
    for label in ("思考 {n} tokens", "写入 {n} 次", "读取 {n} 次", "搜索 {n} 次", "Shell {n} 次"):
        assert label in joined, f"run status label missing: {label}"
    # 思考 token 并入运行状态行，不再作为摘要气泡单独 push。
    assert "summary.push(t('思考 {n} tokens'" not in app
    assert "run-trace-reasoning" in app and "run-trace-reasoning" in conv
    assert "tool-failed" in conv
    assert ".run-trace-elapsed" in conv

    # Rich answers (code fences / VisualUI blocks) must not be nested in <p>:
    # the HTML parser would close it and the trailing content would escape .answer.
    assert '<div class="answer ' in app
    assert '<p class="answer ' not in app
    assert ".answer pre.md-code" in conv
    code = conv.split(".answer pre.md-code", 1)[1].split("}", 1)[0]
    assert "overflow-x: auto;" in code
    assert ".answer-note" in conv


def test_agents_runtime_endpoint_contract():
    """Active sub-agents/background tasks expose cumulative usage additively."""
    root = DIST.parent
    app_py = (root / "backend" / "budian_harness" / "app.py").read_text(encoding="utf-8")
    runtime_py = (root / "backend" / "budian_harness" / "runtime.py").read_text(encoding="utf-8")
    store_py = (root / "backend" / "budian_harness" / "store.py").read_text(encoding="utf-8")

    assert '@app.get("/api/sessions/{session_id}/agents"' in app_py
    assert "def agent_overview" in runtime_py
    assert "def active_background_tasks" in runtime_py
    assert "def session_runs" in store_py
    for key in ("input_tokens", "output_tokens", "cached_tokens"):
        assert key in runtime_py, f"agent usage field missing: {key}"


def test_stats_panel_and_slash_receipt_contract():
    """第 5 个「统计」tab、命令回执与 5 个斜杠命令的接线守卫。"""
    html = (DIST / "index.html").read_text(encoding="utf-8")
    app = (DIST / "app.js").read_text(encoding="utf-8")
    bridge = (DIST / "api-bridge.js").read_text(encoding="utf-8")
    picker = _css("model-picker.css")
    stats_css = _css("session-stats.css")
    stats_js = (DIST / "session-stats.js").read_text(encoding="utf-8")
    slash_js = (DIST / "slash-commands.js").read_text(encoding="utf-8")

    # 资源必须被 index 引入，且统计脚本先于 app.js 就绪。
    assert "session-stats.css" in html and "session-stats.js" in html
    assert html.index("session-stats.js") < html.index("app.js")

    # 5 个命令：/model 和 /context 必须在命令清单里（app 的 fallback 或 slash-commands.js）。
    assert "BudianSlashCommands" in app
    for name in ("/plan", "/goal", "/compact", "/model", "/context"):
        assert f"'{name}'" in app, name
        assert f"'{name}'" in slash_js, name
    assert "slash-commands.js" in html

    # 回执透传 + 渲染分流：command_result 不能显示成用户气泡。
    assert "command_result" in bridge
    assert "commandResult" in bridge and "commandResult" in app
    assert "command-note" in app and ".command-note" in picker
    assert "command-note-turn" in app

    # 统计卡片：四个大数字、上下文进度条、底部总计；窄屏两列。
    for selector in (
        ".session-stats-card",
        ".session-stats-grid",
        ".session-stats-context",
        ".session-stats-bar",
        ".session-stats-foot",
    ):
        assert selector in stats_css, f"stats stylesheet missing {selector}"
    assert "grid-template-columns: repeat(4, minmax(0, 1fr))" in stats_css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in stats_css
    assert "--session-stats-brand" in stats_css
    for label in ("用时", "步骤", "改动文件", "tokens/秒", "上下文"):
        assert label in stats_js or label in app, f"stats label missing: {label}"

    # 第五项是「统计」浮窗按钮：它在 tab 条里，但不是 role="tab"（否则读屏会
    # 认为它选中而面板没换）。4 个真 tab 必须包在 .inspector-tablist 里。
    assert 'class="inspector-tab inspector-tab-action"' in app
    assert 'data-do="stats-open" aria-haspopup="dialog"' in app
    assert "inspector-tablist" in app and "role=\"tablist\"" in app
    assert ".inspector-tablist" in _css("model-picker.css")
    assert "['task','list','To Do']" in app
    assert "BudianSessionStats.mount" in app
    assert "syncSessionStats" in app and "setInterval" in app


def test_markdown_table_and_dark_focus_contract():
    """Markdown 表格渲染与中性聚焦 token 的守卫（浅/深色共用同一套边界）。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    conv = _css("zd-conversation.css")
    comp = _css("zd-composer.css")
    tokens = _css("zd-tokens.css")

    # 表格：分隔行判定 + 表头/表体拼装 + 块级容器（不放 <br>）。
    for symbol in ("mdTableCells", "mdTableSeparator", "mdTableMarkup", "md-table-wrap"):
        assert symbol in app, f"table renderer missing: {symbol}"
    assert "class=\"md-table-wrap\"" in app
    assert "block:true" in app

    # 样式：ZCode 表格外框圆角 + 行分隔线（无竖向线），窄屏可横向滚动。
    for selector in (
        "#conversation .answer .md-table-wrap",
        "#conversation .answer .md-table-wrap table",
        "#conversation .answer .md-table-wrap th",
        "#conversation .answer .md-table-wrap td",
    ):
        assert selector in conv, f"table stylesheet missing {selector}"
    assert "border-collapse: separate;" in conv
    assert "border-spacing: 0;" in conv
    assert "overflow-x: auto;" in conv

    # 聚焦：浅/深色都走中性亮边 token，不再出现高饱和描边或 3px 光圈。
    focus = comp.split("#app .composer:focus-within", 1)[1].split("}", 1)[0]
    assert "border-color: var(--zd-input-border-focused);" in focus
    assert "background: var(--zd-input-focused);" in focus
    assert "var(--zd-accent)" not in focus
    assert "--zd-border-hover: rgba(13, 13, 13, 0.15);" in tokens
    assert "--zd-border-hover: rgba(255, 255, 255, 0.15);" in tokens


def test_code_block_copy_contract():
    """对话正文代码块：语言标签 + 复制按钮 + 12.5px 正文。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    css = _css("ui.css")

    for symbol in ("codeBlockMarkup", "md-code-wrap", "md-code-head", "md-code-lang", "md-code-copy"):
        assert symbol in app, f"code block markup missing: {symbol}"
    assert "case 'copy-code'" in app
    assert "navigator.clipboard.writeText" in app
    assert "execCommand('copy')" in app, "复制需要在非安全上下文里也有兜底"

    for selector in (".md-code-wrap", ".md-code-head", ".md-code-copy", ".md-code-lang"):
        assert selector in css, f"code block stylesheet missing {selector}"
    assert "font-size: 12.5px" in css


def test_truncated_answer_note_contract():
    """finish_reason=length 必须有可见提示（审计：截断曾被当成正常完成）。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    bridge = (DIST / "api-bridge.js").read_text(encoding="utf-8")
    root = Path(__file__).resolve().parents[2]
    runtime_py = (root / "backend" / "budian_harness" / "runtime.py").read_text(encoding="utf-8")

    assert 'chunk.type == "done" and chunk.finish_reason' in runtime_py
    assert '"finish_reason": finish_reason' in runtime_py
    assert "message.finishReason" in bridge
    assert "finishReasonNote" in app and "answer-note" in app
    assert ".answer-note" in _css("ui.css")



def test_touch_targets_are_44_and_do_not_depend_on_width():
    """ZCode 紧凑控件：28px 视觉，44px 隐形热区，且热区不依赖屏幕宽度。"""
    css = _css("zd-composer.css")
    hit = '#app .composer-toolbar [data-do="attach"]::after,'
    assert hit in css
    for marker in (
        "#app .composer-toolbar #permission::after",
        "#app .composer-toolbar #context::after",
        "#app .composer-toolbar #modelControl::after",
    ):
        assert marker in css
    block = css.split(hit, 1)[1].split("}", 1)[0]
    assert "inset: -8px;" in block
    assert css.index(hit) < css.index("@media"), "热区不能依赖宽度断点"
    attach = css.split('#app .composer-toolbar [data-do="attach"] {', 1)[1].split("}", 1)[0]
    assert "width: 28px;" in attach and "height: 28px;" in attach
    context = css.split("#app .composer-toolbar #context {", 1)[1].split("}", 1)[0]
    assert "width: 28px;" in context and "height: 28px;" in context


def test_toolbar_survives_200_percent_text_zoom():
    """放大到 200% 后有效宽度约 195px：整组换行，不再把模型控件挤成 2px。"""
    css = _css("zd-composer.css")
    marker = "@media (max-width: 240px)"
    assert marker in css
    narrow = css.split(marker, 1)[1].split("@media (prefers-reduced-motion", 1)[0]
    assert "flex-wrap: wrap;" in narrow
    assert "flex-basis: 100%;" in narrow
    assert "min-width: 92px;" in narrow


def test_mobile_provider_workspace_fits_full_provider_names():
    """供应商列 152px + 列间距 6px；总宽不变，390/320 下 OpenCode Go 不再截断。"""
    css = _css("model-picker.css")
    assert "grid-template-columns:152px minmax(0,1fr);gap:6px;" in css


def test_mobile_model_control_meets_touch_width():
    """模型触发器视觉保持 28px；44px 热区由 ::after 提供，极窄时保留 92px 可读宽度。"""
    css = _css("zd-composer.css")
    control = css.split("#app .composer-toolbar #modelControl {", 1)[1].split("}", 1)[0]
    assert "height: 28px;" in control
    hit = css.split("#app .composer-toolbar #modelControl::after", 1)[1].split("}", 1)[0]
    assert "inset: -8px;" in hit
    narrow = css.split("@media (max-width: 240px)", 1)[1]
    assert "min-width: 92px;" in narrow


def test_inspector_empty_panel_flexes_to_fill_available_height():
    """空态要跟随右栏真实高度居中，不能靠固定减 230px 猜高度。"""
    css = _css("model-picker.css")
    assert ".inspector-body > .panel-empty { flex: 1 1 auto; }" in css
    assert "min-height: calc(100dvh - 230px)" not in css


def test_context_and_model_hit_areas_do_not_cover_each_other():
    """context 与 model 同组相邻（6px 间距），28px 视觉各外扩 8px；模型 DOM 更晚。"""
    css = _css("zd-composer.css")
    groups = css.split("#app .composer-toolbar .tools + .tools {", 1)[1].split("}", 1)[0]
    assert "gap: 6px;" in groups
    html = (DIST / "index.html").read_text(encoding="utf-8")
    assert html.index('id="context"') < html.index('id="modelControl"')
    assert "#app .composer-toolbar #context::after" in css
    assert "#app .composer-toolbar #modelControl::after" in css
    hit = css.split("#app .composer-toolbar #context::after", 1)[1].split("}", 1)[0]
    assert "inset: -8px;" in hit


def test_mobile_composer_input_stays_compact_and_uses_16px_text():
    """手机输入框保持 ZCode 的 40px 最小高度，16px 字号避免 iOS 聚焦整页放大。"""
    css = _css("zd-composer.css")
    tokens = _css("zd-tokens.css")
    mobile = css.split("@media (max-width: 650px)", 1)[1].split("@media (max-width: 359px)", 1)[0]
    assert "min-height: 40px;" in mobile
    assert "font-size: var(--zd-text-lg);" in mobile
    assert "--zd-text-lg: 16px;" in tokens


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(fg: str, bg: str) -> float:
    a, b = _luminance(fg), _luminance(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def test_light_theme_secondary_text_meets_aa_on_tinted_surfaces():
    """浅色主题次级文字必须在 --soft 底上也 ≥4.5:1（WCAG AA / HIG）。

    真实事故（2026-12-14 实测 8 种视口/主题组合）：`--muted` 4.45、`--hint` 4.35、
    diff 绿色 4.37，都只差 0.05–0.15。之前「全部 ≥4.5」的结论是按白底算的，而这些
    11–12px 小字实际落在 `--soft`（#f3f5f7）的代码块、trace 行、diff 计数上。
    """
    css = _css("ui.css")
    themes: dict[bool, dict[str, str]] = {False: {}, True: {}}
    for match in re.finditer(
        r'(?m)^:root(\[data-theme="dark"\])?\s*\{([^}]*)\}', css
    ):
        dark = bool(match.group(1))
        for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", match.group(2)):
            themes[dark][name] = value.strip()
    for dark in (False, True):
        theme = themes[dark]
        soft = theme.get("--soft", "")
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", soft), f"dark={dark} --soft={soft!r}"
        for name in ("--muted", "--hint", "--green"):
            value = theme.get(name, "")
            assert re.fullmatch(r"#[0-9a-fA-F]{6}", value), (
                f"dark={dark} {name}={value!r}"
            )
            ratio = _contrast(value, soft)
            assert ratio >= 4.5, (
                f"dark={dark} {name} {value} 在 {soft} 上只有 {ratio:.2f}:1"
            )
    # 关键规则必须真正消费这些 token：--soft 底上的次级文字不能用硬编码色。
    for selector in (r"\.secondary", r":root\[data-theme=\"dark\"\] \.top-task"):
        match = re.search(rf"(?m)^{selector}\s*\{{([^}}]*)\}}", css)
        assert match, f"missing rule: {selector}"
        body = re.sub(r"\s+", "", match.group(1))
        assert "color:var(--muted)" in body, selector
        assert "background:var(--soft)" in body, selector
    deliverable = re.search(r"(?m)^\.deliverable-icon\s*\{([^}]*)\}", css)
    assert deliverable
    dbody = re.sub(r"\s+", "", deliverable.group(1))
    assert "color:var(--muted)" in dbody and "background:var(--soft)" in dbody


def test_permission_menu_uses_auto_approval_copy():
    """2026-12-14：权限入口改叫「自动审批」（默认放行，只拦明显恶意）。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    assert "自动审批" in app
    assert "替我审批" not in app
    assert "明显恶意时拦截，其余自动放行" in app


def test_composer_ai_disclaimer_contract():
    """输入框下方免责小字（用户 2026-12-14 要求）。

    中文正文 + 英文 data-i18n-text（本仓约定：属性写英文、正文写中文），11px，
    用 --muted-strong 这个「次级文字 ≥4.5:1」token，且 home/chat 两种模式都不许隐藏。
    """
    html = (DIST / "index.html").read_text(encoding="utf-8")
    note = re.search(r'<p class="composer-note" data-i18n-text="([^"]+)">([^<]+)</p>', html)
    assert note, "输入框下方免责小字缺失"
    english, chinese = note.group(1).strip(), note.group(2).strip()
    assert chinese == "AI 可能有误，请注意甄别"
    assert "mistake" in english.lower(), "英文文案没给全"
    assert html.index("composer-note") > html.index("composer-foot"), "小字应在输入框下方"

    ui = _css("ui.css")
    assert "--muted-strong" in ui, "依赖的次级文字 token 不见了"
    rule = re.search(r"\.composer-note\s*\{([^}]*)\}", ui)
    assert rule, "ui.css 缺少 .composer-note 规则"
    body = rule.group(1).replace(" ", "")
    size = re.search(r"font-size:(\d+(?:\.\d+)?)px", body)
    assert size and 11 <= float(size.group(1)) <= 12, "小字必须是 11–12px"
    assert "color:var(--muted-strong)" in body, "小字必须用 ≥4.5:1 的次级文字 token"
    assert "text-align:center" in body, "小字应居中"

    for stylesheet in ("ui.css", "model-picker.css"):
        assert not re.search(
            r"\.(?:home|chat)-mode\s+\.composer-note\s*\{[^}]*display\s*:\s*none",
            _css(stylesheet),
        ), f"{stylesheet} 把免责小字隐藏了"


def test_deliverable_card_contract():
    """交付物卡片（present_files）：前端要能打开或用文件管理器显示。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    bridge = (DIST / "api-bridge.js").read_text(encoding="utf-8")
    ui = _css("ui.css")
    assert 'case "deliverables.presented"' in bridge
    assert "deliverableCards(" in app
    assert "/deliverables/" in app, "卡片操作应走会话级交付物接口"
    for selector in (".deliverable-cards", ".deliverable-card", ".deliverable-name", ".deliverable-meta"):
        assert selector in ui, f"缺少样式：{selector}"
    assert 'data-do="deliverable-open"' in app
    assert 'data-do="deliverable-reveal"' in app
    assert "打开 {name}" in app
    assert "在访达中显示" in app and "在文件管理器中显示" in app
    assert 'class="deliverable-card" href=' not in app

def test_danger_text_uses_accessible_token_everywhere():
    """危险态文字统一用 --danger-text（5.22:1），不再散落 #d85f28（3.76:1）。

    2026-12-14 实测：权限胶囊的 color-mix 只有 4.18、代理卡片失败态 3.76，
    而同一语义的其它三处早已是 --danger-text；统一后浅色 5.22、深色 8.03。
    """
    css = _css("ui.css")
    assert ".agent-card-state.failed { color:var(--danger-text); }" in css
    assert "#permission.danger { color:var(--danger-text); }" in css
    assert ":root[data-theme=\"dark\"] #permission.danger { color:var(--danger-text); }" in css
    assert "#d85f28" not in css, "危险态不应再出现 3.76:1 的旧橙色"


def test_scroll_containers_use_thin_scrollbars():
    """工具卡/详情/预览的滚动容器统一 scrollbar-width:thin，避免 2px 视觉抖动。"""
    css = _css("ui.css").replace(" ", "")
    for rule in (".code{", ".file-preview-body{", ".inspector-body{"):
        start = css.index(rule)
        end = css.index("}", start)
        assert "scrollbar-width:thin" in css[start:end], rule
    picker = _css("model-picker.css").replace(" ", "")
    start = picker.index(".trace-scroll{")
    end = picker.index("}", start)
    assert "scrollbar-width:thin" in picker[start:end], ".trace-scroll"


def test_light_composer_focus_is_neutral_like_zcode():
    """浅色输入聚焦也只用中性边界，不能退回高饱和蓝框和蓝色发光。"""
    comp = _css("zd-composer.css")
    focus = comp.split("#app .composer:focus-within", 1)[1].split("}", 1)[0]
    assert "border-color: var(--zd-input-border-focused);" in focus
    assert "background: var(--zd-input-focused);" in focus
    assert "box-shadow: var(--zd-shadow-composer);" in focus
    assert "var(--zd-accent)" not in focus
    assert "rgba(13, 13, 13" not in focus


def test_dark_session_action_hover_uses_theme_surface():
    """暗色会话“…”不能沿用浅色主题的浅蓝 hover 底，否则会变成一块白。"""
    picker = _css("model-picker.css")
    selector = ':root[data-theme="dark"] .session > .icon-btn:hover'
    assert selector in picker
    block = picker.split(selector, 1)[1].split("}", 1)[0]
    assert "background: var(--hover)" in block
    assert "#e4ebf7" not in block


def test_session_menu_prefers_below_trigger_with_above_fallback():
    """会话菜单优先贴在触发按钮下方，空间不足才向上；不再总是盖住顶部操作。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    marker = "const above=Math.max(8,Math.min(rect.top-pop.offsetHeight-8,innerHeight-pop.offsetHeight-8));"
    assert marker in app
    block = app.split(marker, 1)[1].split("}else{", 1)[0]
    assert "anchor.dataset.do==='session-menu'" in block
    assert "const below=rect.bottom+6;" in block
    assert "below+pop.offsetHeight<=innerHeight-8?below:above" in block


def test_sidebar_omits_empty_pinned_group():
    """没有置顶会话时不渲染空的“置顶”标题，避免与工作区分组混淆。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    assert "const pinned=sessions.filter(session=>session.pin&&!session.archived).map(row).join('');" in app
    assert "(pinned?'<div class=\"nav-group\"><div class=\"nav-label\">'+t('置顶')+'</div>'+pinned+'</div>':'')" in app


def test_custom_instruction_copy_is_accurate_and_localized():
    """自定义指令失焦自动保存；旧英文“只作草稿、永不下发”与实际行为相反，必须去掉。"""
    settings = (DIST / "settings-page.js").read_text(encoding="utf-8")
    assert "保存后会写入本机设置，并注入系统提示。" not in settings
    assert "Kept as a draft only for this page session; never sent to the backend system prompt." not in settings
    assert "'离开输入框后自动保存到本机，并注入系统提示。':'Saved to this device when you leave the field, then injected into the system prompt.'" in settings
    assert "'自定义指令已保存':'Custom instructions saved'" in settings
    assert "'自定义指令保存失败':'Failed to save custom instructions'" in settings
    assert "t('离开输入框后自动保存到本机，并注入系统提示。')" in settings


def test_trace_chevron_uses_hover_reveal_on_fine_pointers():
    """ZCode 对齐：桌面默认隐藏折叠箭头，hover/聚焦/打开时显示；触屏常显。"""
    picker = _css("model-picker.css")
    assert "@media (hover: hover) and (pointer: fine) {" in picker
    assert ".run-trace-chevron { opacity:0; transition:opacity .12s; }" in picker
    assert ".run-trace-heading:hover .run-trace-chevron," in picker
    assert ".run-trace-heading:focus-visible .run-trace-chevron," in picker
    assert ".run-trace[open] > .run-trace-heading .run-trace-chevron { opacity:1; }" in picker


def test_trace_group_header_has_leading_icon_and_completed_steps_scroll():
    """ZCode 对齐：组头用现有 spark 作为前置图标；仅已完成组限制高度并内部滚动。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    picker = _css("model-picker.css")
    assert '<span class="run-trace-overview"><span class="run-trace-icon" aria-hidden="true">' in app
    assert "icon('spark')+'</span><span class=\"run-trace-overview-text\">" in app
    assert 'data-trace-scroll="steps"' in app
    assert ".run-trace-overview { display:flex;align-items:center;gap:6px;min-width:0;overflow:hidden;font-variant-numeric:tabular-nums; }" in picker
    assert ".run-trace-overview-text { min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap; }" in picker
    assert '.run-trace[data-trace-live="false"] > .run-trace-steps {' in picker
    block = picker.split('.run-trace[data-trace-live="false"] > .run-trace-steps {', 1)[1].split("}", 1)[0]
    assert "max-height:min(calc(16lh + 120px),55dvh);" in block
    assert "overflow-y:auto;" in block
    assert "scrollbar-width:thin;" in block


def test_system_theme_preview_split_aligns_with_main_pane():
    """系统主题卡外层 50% 分割与主面板中线（61.5% + 0.85px）错位会产生上下黑条。"""
    picker = _css("model-picker.css")
    assert ".theme-system { background:linear-gradient(90deg,#edf2fb calc(61.5% + 0.85px),#1a2130 calc(61.5% + 0.85px)); }" in picker
    assert "background:linear-gradient(90deg,#edf2fb 50%,#1a2130 50%);" not in picker


def test_send_button_is_brand_circle_with_hidden_touch_target():
    """发送键 28px 品牌色圆；扩大命中区由 ui.css 的 .send::before 提供。"""
    comp = _css("zd-composer.css")
    ui = _css("ui.css")
    send = comp.split("#app .composer-toolbar #send {", 1)[1].split("}", 1)[0]
    assert "flex: 0 0 28px;" in send
    assert "width: 28px;" in send and "height: 28px;" in send
    assert "background: var(--zd-brand);" in send
    assert "color: var(--zd-brand-foreground);" in send
    assert "border-radius: 50%;" in send
    assert ".send::before { content:\"\"; position:absolute; inset:-8px -8px -8px -4px; border-radius:50%; }" in ui


def test_touch_model_popover_clears_composer():
    """触屏与桌面共用锚定弹层，必须位于整个输入壳上方，不能继续用底部抽屉。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    assert "model-sheet" not in app
    assert "composerHost.closest('.composer-inner')" in app
    assert "pop.style.bottom=(container.height+6)+'px';" not in app


def test_narrow_theme_cards_use_two_columns():
    """≤360px 时三列主题卡过窄，改为两列。"""
    picker = _css("model-picker.css")
    assert "@media(max-width:360px) { .theme-choices { grid-template-columns:repeat(2,minmax(0,1fr)); } }" in picker


def test_setup_page_centers_like_welcome_page():
    """首次引导配置页要与欢迎页共用视觉中心；超高时 margin:auto 退化为 0 可滚动。"""
    picker = _css("model-picker.css")
    assert "  /* 与欢迎页共用同一个视觉中心；内容高于视口时 auto 退化为 0，仍可顶部滚动。 */\n  margin:auto;" in picker
    assert "  margin:0 auto;\n  padding:max(48px, env(safe-area-inset-top))" not in picker


def test_deepseek_1214_release_tag_and_model_page_note():
    """oc 与 DeepSeek 官方的静默升级要在选择器和模型页可见，模型名/id 不改。"""
    picker = (DIST / "model-picker.js").read_text(encoding="utf-8")
    settings = (DIST / "settings-page.js").read_text(encoding="utf-8")
    css = _css("model-picker.css")
    comp = _css("zd-composer.css")
    assert "function isDeepSeek1214Model(provider,id)" in picker
    assert "deepseek-v4.1-flash" in picker and "deepseek-flash" in picker
    assert 'class="release-tail"' in picker
    assert 'model-release-note' in settings
    assert "模型名不变，已静默升级至 DeepSeek-v4.1-1214；1M 上下文、384K 最大输出、128K 思考预算，支持图文输入；并行工具调用大幅降低端到端（e2e）耗时。" in settings
    assert "#popover.model-popover .release-tail" in comp
    assert ".settings-page .model-release-note" in css


def test_minimax_deepseek_flash_1214_integration():
    """MiniMax 自部署 DeepSeek-Flash（1214）要进入预设、能力表、选择器短名和模型页说明。"""
    app = (DIST / "app.js").read_text(encoding="utf-8")
    picker = (DIST / "model-picker.js").read_text(encoding="utf-8")
    settings = (DIST / "settings-page.js").read_text(encoding="utf-8")
    assert "function isMiniMaxProvider(provider)" in picker
    assert "'DeepSeek-Flash':{context:1000000" in picker
    assert "MiniMax 自部署 DeepSeek V4.1 Flash（1214）已上线，官方 API 全量开放；1M 上下文、图文输入、可开关思考；并行工具调用大幅降低端到端（e2e）耗时。" in picker
    assert "models:['MiniMax-M4','DeepSeek-Flash']" in settings
    assert "isMiniMaxProvider(p)?(String(p.base_url||p.url||'').includes('/anthropic')?'minimax-mplan':'minimax')" in settings
    assert "models:['MiniMax-M4','DeepSeek-Flash']" in app
    assert "'DeepSeek-Flash':'DeepSeek V4.1 Flash'" in app


def test_settings_and_about_reserve_bottom_safe_area():
    """关于页最后一行要能滚出底部手势条：壳层保留底部 padding + safe-area，而不是裁切内容。"""
    picker = _css("model-picker.css")
    assert ".settings-page { position:fixed;inset:0;z-index:4;overflow:auto;background:var(--bg);color:var(--ink); }" in picker
    assert ".settings-page-shell { max-width:1120px;margin:0 auto;padding:28px 24px calc(48px + env(safe-area-inset-bottom, 0px)); }" in picker
    assert "  .settings-page-shell { padding:20px 16px calc(96px + env(safe-area-inset-bottom, 0px)); }" in picker

    for selector in (
        ".about-website { margin-top:28px;border-top:1px solid var(--line);padding-top:14px; }",
        ".about-website-row { align-items:center;border-bottom:0;padding:12px 0; }",
        ".about-website-row:focus-visible { outline:2px solid var(--accent);outline-offset:2px;border-radius:8px; }",
    ):
        assert selector in picker

    # 官网行不再展示长隐私说明。
    assert ".about-website-privacy" not in picker
