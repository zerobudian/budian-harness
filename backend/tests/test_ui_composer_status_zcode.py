"""ZCode 对齐：输入框上方状态层（胶囊、浮层、单行运行状态、队列贴附）。

参考：zcode-ui-extract/ui/src/v4/ConversationStatusPanel.tsx 的 StatusCapsule /
ComposerStatusRow，以及 v4/ConversationComposer.tsx 中状态行在队列与输入壳之间的位置。
"""
from __future__ import annotations

from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _block(css: str, opener: str) -> str:
    """Return the declaration block after the first exact CSS opener."""
    return css.split(opener, 1)[1].split("}", 1)[0]


def test_status_capsules_live_above_composer_not_in_topbar():
    html = _read("index.html")
    app = _read("app.js")

    # 顶栏只保留会话标题/侧栏开关；状态胶囊迁移到输入框上方。
    topbar = html.split('<header class="topbar">', 1)[1].split("</header>", 1)[0]
    assert "top-task" not in topbar
    assert "statusPreview" not in topbar
    assert 'class="top-actions"' not in topbar

    status_row = html.split('id="composerStatus"', 1)[1].split('id="interaction"', 1)[0]
    assert 'class="top-task context-chip"' in status_row
    assert 'data-do="status-preview"' in status_row
    assert 'aria-controls="statusPreview"' in status_row
    assert 'aria-expanded="false"' in status_row
    assert " hidden>" in status_row.split('class="top-task context-chip"', 1)[1].split("</button>", 1)[0]
    assert 'data-icon="list"' in status_row
    assert 'id="contextStrip"' in status_row and 'id="statusPreview"' in status_row
    # 状态行在队列与输入壳之前，与 ZCode 的 ComposerStatusRow → Queue → Composer 顺序一致。
    assert html.index('id="composerStatus"') < html.index('id="queue"') < html.index('id="composer"')

    strip = app.split("function renderStrip()", 1)[1].split("function renderHomeWorkspaceControl", 1)[0]
    assert "'context-chip change-chip'" in strip
    assert "'context-chip goal-chip'" in strip
    assert "'context-chip activity-chip'" in strip
    assert "status-capsule-icon" in strip and "status-capsule-label" in strip
    assert "status-capsule-secondary" in strip
    assert "runningAgentCount()+backgroundCount" in strip
    assert "t('活跃中')" in strip
    # 思考 token 不回到输入框上方。
    assert "reasoning-chip" not in strip and "'思考" not in strip

    preview = app[app.index("function renderStatusPreview(") : app.index("function closeStatusPreview")]
    assert 'class="status-preview-row' in preview
    assert "status-preview-icon" in preview
    assert "status-preview-head" in preview
    # 背景任务与子代理共用一条摘要，不新增第二套数据源。
    assert "agentOverview.background" in preview


def test_status_row_css_matches_zcode_capsule_measurements():
    css = _read("zd-composer.css")
    tokens = _read("zd-tokens.css")

    row = _block(css, "#app .composer-status {")
    assert "display: flex;" in row
    assert "justify-content: center;" in row
    assert "gap: 8px;" in row
    assert "margin: 0 auto 16px;" in row
    assert "position: relative;" in row

    chip = _block(css, "#app .context-chip {")
    assert "height: 32px;" in chip
    assert "min-height: 32px;" in chip
    assert "border: 0.5px solid var(--zd-input-border);" in chip
    assert "border-radius: 999px;" in chip
    assert "background: color-mix(in srgb, var(--zd-input) 72%, transparent);" in chip
    assert "box-shadow: var(--zd-shadow-composer);" in chip
    assert "font-size: var(--zd-text-base);" in chip
    assert "gap: 6px;" in chip
    assert "backdrop-filter: blur(12px);" in chip
    hover = _block(css, "#app .context-chip:hover {")
    assert "background: color-mix(in srgb, var(--zd-surface-hover) 78%, transparent);" in hover
    # 底部停靠区实际高度同步给 feed 滚动留白，并在状态胶囊/队列出现时保持贴底。
    app = _read("app.js")
    assert "function syncComposerDock(" in app
    assert "--zd-composer-dock-height" in app
    assert "observer.observe(dock);" in app and "observer.observe(feed);" in app
    assert "isNearScrollEnd(feed,96)" in app
    assert "feed.scrollTop=feed.scrollHeight;" in app
    assert "#app .feed {" in css
    assert "scroll-padding-bottom: calc(var(--zd-composer-dock-height, 0px) + 16px);" in css
    assert "--zd-text-base: 14px;" in tokens

    secondary = _block(css, "#app .context-chip .status-capsule-secondary {")
    assert "font-size: var(--zd-text-sm);" in secondary
    assert "color: var(--zd-fg-subtle);" in secondary
    assert "font-variant-numeric: tabular-nums;" in secondary

    icon = _block(css, "#app .context-chip .status-capsule-icon,")
    assert "width: 16px;" in icon and "height: 16px;" in icon

    # 状态浮层从胶囊行上方展开，320px 宽、8px 内边距、36px 行高，与 ZCode Popover 对齐。
    preview = _block(css, "#app .status-preview {")
    assert "bottom: calc(100% + 8px);" in preview
    assert "width: min(20rem, calc(100vw - 24px));" in preview
    assert "padding: 8px;" in preview
    assert "max-height: min(60dvh, calc(100dvh - 24px));" in preview
    assert "border-radius: var(--zd-radius-lg);" in preview
    assert "background: var(--zd-popover);" in preview
    assert "scale(" not in css.split("@keyframes zd-status-pop-in", 1)[1].split("\n}", 1)[0]
    row_block = _block(css, "#app .status-preview-row {")
    assert "min-height: 36px;" in row_block
    assert "padding: 8px;" in row_block
    assert "border-radius: var(--zd-radius-sm);" in row_block
    assert "font-size: var(--zd-text-base);" in _block(css, "#app .status-preview-copy > strong {")

    # 队列面板贴附在输入壳上方（ZCode 的负下边距衔接）。
    queue = _block(css, "#app #queue {")
    assert "border-radius: var(--zd-radius-xl) var(--zd-radius-xl) 0 0;" in queue
    assert "border-bottom: 0;" in queue
    assert "padding: 4px 4px 16px;" in queue
    assert "#app #queue:not([hidden]) + .composer" in css
    assert "margin-top: -16px;" in css

    # 390 窄屏：胶囊行收窄间距，允许换行，不横向溢出。
    mobile = css.split("@media (max-width: 650px) {", 1)[1]
    assert "#app .composer-status { gap: 4px; }" in mobile
    assert "#app .context-chip { max-width: 100%; gap: 4px; }" in mobile
    assert "max-width: 100%;" in mobile


def test_run_status_line_merges_reasoning_tokens_and_keeps_elapsed():
    app = _read("app.js")
    conv = _read("zd-conversation.css")

    trace = app.split("function renderRunTrace(", 1)[1].split("function formatToolDuration", 1)[0]
    assert "const reasoningLabel=" in trace
    assert "t('思考 {n} tokens'" in trace
    assert "run-trace-reasoning" in trace
    # 状态行始终包含实时/完成用时，不再因活跃思考而隐藏。
    assert "const elapsed=live&&runStartedAt?formatRunDuration(Date.now()-runStartedAt)" in trace
    assert "hasActiveThinking" not in trace
    # 摘要不再单独 push 思考 token 气泡。
    assert "summary.push(t('思考 {n} tokens'" not in trace
    assert "thinking-seconds" in trace

    state = _block(conv, "#conversation .run-trace-state strong,")
    assert "font-size: var(--zd-text-base);" in state
    assert "color: var(--zd-fg-subtle);" in state
    assert "font-weight: 500;" in state
    reasoning = _block(conv, "#conversation .run-trace-reasoning {")
    assert "font-size: var(--zd-text-caption);" in reasoning
    assert "color: var(--zd-fg-subtle);" in reasoning
    elapsed = _block(conv, "#conversation .run-trace-elapsed {")
    assert "font-variant-numeric: tabular-nums;" in elapsed
    # 窄屏状态行换行，避免 390 宽度横向溢出。
    assert "flex-wrap: wrap;" in conv.split("@media (max-width: 720px)", 1)[1]


def test_status_preview_interaction_contract_survives_move():
    app = _read("app.js")
    html = _read("index.html")

    assert "const statusHost=document.querySelector('.composer-status');" in app
    assert "if(!event.target.closest('.composer-status'))closeStatusPreview();" in app
    assert "statusButton.dataset.value='task';" in app
    assert "statusButton.hidden=!hasActivity;" in app
    assert "if(!hasActivity)statusPreviewOpen=false;" in app
    assert "statusButton.setAttribute('aria-expanded',String(statusPreviewOpen));" in app
    assert "renderStatusPreview('task')" in app
    # focusin 先于 click 的触屏首击不能再把刚打开的浮层合上。
    assert "let statusPreviewPointerDownOpen=false;" in app
    assert "statusPreviewPointerDownOpen=statusPreviewOpen;" in app
    assert "statusPreviewOpen=event.pointerType==='touch'?!statusPreviewPointerDownOpen:true;" in app
    assert 'aria-controls="statusPreview"' in html
    # 队列行保留立即发送/撤回的键盘可达名称与现有 data-do 协议。
    assert "data-do=\"queue-send\"" in app and "data-do=\"remove-queue\"" in app
    assert "aria-label=\"'+t('立即发送')+'\"" in app


def test_status_entry_remains_after_completion():
    app = _read("app.js")
    inspector = app.split("function renderInspector()", 1)[1].split("function renderStatusPreview", 1)[0]

    # 完成态仍保留入口：有计划、有消息或运行中时都能打开合并状态面板。
    assert "const hasConversation=Array.isArray(session?.messages)&&session.messages.length>0;" in inspector
    assert "const hasActivity=!isHome&&(busy||planItems.length>0||hasConversation);" in inspector
    assert "t('本轮状态')" in inspector
