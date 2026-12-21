"""ZCode v4 home-shell static contract.

Guards the home/sidebar/topbar/inspector/timeline pass:
- the placeholder top-bar stats entry is gone, while remote control is real;
- schedules and the inspector stats entry remain reachable;
- the status pill only appears for a session with activity;
- greeting fitting stays bounded at 20-30px and keeps the text logic;
- the new scoped CSS survives without global leaks or new !important rules.
"""
from __future__ import annotations

import re
from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _block(css: str, selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^{}]*)\}", css)
    assert match, f"missing CSS rule: {selector}"
    return match.group(1)


def test_removed_entries_keep_schedules_and_inspector_stats():
    html = _read("index.html")
    app = _read("app.js")
    bridge = _read("api-bridge.js")

    assert 'class="top-stats"' not in html
    assert 'class="side-remote" data-do="remote"' in html
    assert "action==='remote'" in app and "window.openRemoteShareDialog()" in app
    assert "remote-control.js" in html
    assert '[data-do="remote"]' not in bridge

    # Both real features stay wired end to end.
    assert 'data-do="schedules"' in html
    assert "case 'schedules'" in app
    assert "window.openSchedulePanel" in bridge
    assert ".schedule-popover" in bridge

    # The inspector action is a button, not a role="tab"; the four real tabs
    # stay inside .inspector-tablist and /context still opens the floating stats.
    assert 'class="inspector-tab inspector-tab-action" data-do="stats-open" aria-haspopup="dialog"' in app
    assert "icon('chart')+'<span>'+t('统计')" in app
    assert 'class="inspector-tablist"' in app
    assert "if(which==='stats'){openStatsFloat();return;}" in app
    assert "case 'stats-open': openStatsFloat();" in app


def test_main_stays_in_the_content_grid_column():
    css = _read("zd-home-shell.css")
    match = re.search(r"#app > \.main\s*\{([^{}]*)\}", css)
    assert match, "missing #app > .main rule"
    block = match.group(1)
    # Mobile drawers are position:fixed and leave the grid, so the main pane
    # cannot rely on auto-placement into the zero-width rail column.
    assert "grid-column: 2;" in block
    assert "grid-row: 1;" in block


def test_stats_float_prefers_inspector_and_falls_back_when_hidden():
    app = _read("app.js")
    assert "document.querySelector('.inspector')" in app
    assert "inspector?.querySelector('[data-do=\"stats-open\"]')" in app
    assert "$('app').classList.contains('hide-right')" in app
    assert "getComputedStyle(anchor).visibility!=='hidden'" in app
    assert "card.style.top='56px';card.style.right='16px';" in app


def test_top_task_is_hidden_without_activity_and_present_in_markup():
    html = _read("index.html")
    app = _read("app.js")
    assert 'class="top-task context-chip"' in html
    assert 'data-do="status-preview"' in html
    assert 'aria-controls="statusPreview"' in html
    assert " hidden>" in html.split('class="top-task context-chip"', 1)[1].split("</button>", 1)[0]
    # ZCode 状态胶囊住在输入框上方，不在顶栏重复一枚万能 pill。
    assert '<div class="top-actions">' not in html
    composer = html.split('id="composerStatus"', 1)[1]
    assert 'data-do="status-preview"' in composer
    assert 'id="contextStrip"' in composer
    assert 'id="statusPreview"' in composer
    assert "const hasActivity=!isHome&&(" in app
    assert "statusButton.hidden=!hasActivity;" in app
    assert "statusButton.classList.toggle('is-empty',!hasActivity);" in app
    assert "if(!hasActivity)statusPreviewOpen=false;" in app
    assert "if(document.querySelector('.top-task')?.hidden)return;" in app
    assert "event.target.closest('.top-task')&&!document.querySelector('.top-task')?.hidden" in app


def test_home_greeting_measurement_and_fitting_are_bounded():
    html = _read("index.html")
    app = _read("app.js")
    greeting = _read("greeting.js")

    assert 'id="greeting"' in html
    assert 'class="greeting-measure" aria-hidden="true"' in html
    assert 'class="greeting-visible"' in html
    assert 'class="budian greeting-mascot"' in html

    assert "const GREETING_MIN_FONT_SIZE_PX = 20;" in greeting
    assert "const GREETING_MAX_FONT_SIZE_PX = 30;" in greeting
    assert "function fitHomeGreeting()" in greeting
    assert "window.fitHomeGreeting=fitHomeGreeting;" in greeting
    assert "heading.style.setProperty('--zd-greeting-font-size',size+'px');" in greeting
    assert "measure.textContent=text;" in greeting
    assert "visible.textContent=text;" in greeting
    assert "document.fonts.ready.then(fitHomeGreeting)" in greeting
    assert "new ResizeObserver" in greeting
    assert "window.addEventListener('resize',fitHomeGreeting)" in greeting
    assert "document.getElementById('home')" in greeting

    # A home render from app.js refits after switching mode; greeting.js is
    # loaded later, so the optional call also covers the first paint.
    assert "if(isHome&&typeof window.fitHomeGreeting==='function')window.fitHomeGreeting();" in app

    # The user-approved copy, hour boundaries and language switch remain intact.
    assert "if(english){" in greeting
    for marker in (
        "if(hour<6)",
        "if(hour<8)",
        "if(hour<12)",
        "if(hour<18)",
        "if(hour<21)",
        "今天要构建些什么呢？",
        "你说的对，但是",
        "美国作息都没你牛逼",
        "Let\\'s Go!",
        "budian:language",
        "budian:usage",
    ):
        assert marker in greeting, f"greeting behavior marker missing: {marker}"


def test_home_shell_css_geometry_watermark_timeline_and_scoping():
    html = _read("index.html")
    css = _read("zd-home-shell.css")
    assert 'href="zd-home-shell.css?' in html

    # No new !important, no unscoped root/global controls, no composer edits
    # and no topbar-stats rules in this task's stylesheet.
    assert "!important" not in css
    assert ":root {" not in css
    assert ".composer-area" not in css
    assert ".composer-inner" not in css
    assert ".composer" not in css
    assert ".top-stats" not in css
    assert re.search(r"(?m)^\.icon-btn\s*\{", css) is None
    assert re.search(r"(?m)^#popover\b", css) is None
    assert "\n.sidebar" not in css and "\n#inspector" not in css

    # Desktop sidebar fills its draggable grid column (free within the window),
    # while the phone drawer keeps its compact width, rows and group labels.
    assert "clamp(0px, var(--left, var(--zd-sidebar-width, 264px)), calc(100vw - 24px))" in css
    assert "width: 100%;" in _block(css, "#app > .sidebar")
    assert "position: absolute;" in _block(css, "#app > .sidebar .brand-row")
    assert "display: flex;" in _block(css, "#app > .sidebar .brand-row")
    assert "width: 10px;" in _block(css, "#app > .sidebar .resize-left")
    assert "width: min(264px, 84vw);" in css
    assert "min-height: var(--zd-list-row, 28px);" in css
    assert "min-height: var(--zd-list-row-touch, 36px);" in css
    assert "font-size: var(--zd-text-base, 14px);" in css
    assert "background: var(--zd-selected);" in css
    assert "background: var(--zd-hover);" in css

    # 48px topbar, all chrome sizes, and hairline only in chat mode.
    assert "#app > .main > .topbar {" in css
    assert "height: 48px;" in css
    assert "#app.chat-mode > .main > .topbar {" in css
    assert "border-bottom: 1px solid transparent;" in css
    assert "border-bottom-color: var(--zd-border);" in css
    assert "#app.chat-mode > .main > .stage .timeline" in css

    # Empty state: 672 column, 24 gap to the input group, watermark and
    # 20-30px measured greeting.
    assert "max-width: var(--zd-draft-max, 672px);" in css
    assert "margin: 0 auto 24px;" in css
    assert "width: min(72vw, 25rem);" in css
    assert "height: min(72vw, 25rem);" in css
    assert "opacity: 0.11;" in css
    assert "pointer-events: none;" in css
    assert "font-size: var(--zd-greeting-font-size, 30px);" in css
    assert "font-size: 30px;" in css
    assert "#app.home-mode #home .home-intro #greeting .greeting-measure" in css
    assert "#app.home-mode #home .home-intro #greeting .greeting-visible" in css

    # Inspector: header 48, tab strip 40, compact 28px tabs, 32px panel rows
    # and a 36-40px touch variant. Existing markup is untouched.
    assert "#app #inspector .inspector-header {" in css
    assert "height: 48px;" in css
    assert "#app #inspector .inspector-tabs {" in css
    assert "height: 40px;" in css
    assert "overflow: hidden;" in css
    assert "min-height: 32px;" in css
    assert "min-height: 36px;" in css
    assert "min-height: 40px;" in css

    # Timeline: hidden by default, a 36px glass rail with pill-shaped waveform
    # marks that pulse in idle state, visible for >=600px containers and hidden
    # on phones.
    assert "display: none;" in css
    assert "width: 36px;" in css
    assert "@container conversation (min-width: 600px)" in css
    assert "@keyframes zd-timeline-wave" in css
    assert "container-name: conversation;" in css
    assert "container-type: inline-size;" in css
    assert "display: flex;" in css
    before = css.split(
        "#app.chat-mode > .main > .stage .timeline .jump-mark::before {", 1
    )[1].split("}", 1)[0]
    assert "width: 26px;" in before
    assert "height: 4px;" in before
    assert "animation: zd-timeline-wave 2.6s ease-in-out infinite;" in before
    assert "animation-delay: calc(var(--timeline-index, 0) * -0.18s);" in before
    assert "border-radius: 50%" not in before
    assert "#app.chat-mode > .main > .stage .timeline .jump-preview {" in css
    assert "width: 320px;" in css
    assert "font-size: var(--zd-text-base, 14px);" in css
    app = _read("app.js")
    assert 'style="--timeline-index:\'+index+\'"' in app
