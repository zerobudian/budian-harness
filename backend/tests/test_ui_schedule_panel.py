"""Static contract for the compact scheduled-task panel and manual creation flow.

The backend already exposed POST /api/schedules; the phone UI previously had
only a large empty panel.  Guard the smaller panel, the header "+" entry, the
inline form fields, and the POST call that refreshes the list.
"""
from __future__ import annotations

import re
from pathlib import Path

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def test_schedule_panel_is_compact_and_keeps_list_actions():
    css = _read("model-picker.css")
    bridge = _read("api-bridge.js")
    popover = re.search(r"\.schedule-popover\s*\{([^}]*)\}", css)
    assert popover, "missing .schedule-popover rule"
    assert "width:min(260px,calc(100vw - 20px))" in popover.group(1)
    assert ".schedule-field[hidden]" in css
    # Existing list management remains available.
    assert 'toggle.dataset.schedule = "toggle"' in bridge
    assert 'remove.dataset.schedule = "delete"' in bridge


def test_schedule_panel_has_plus_button_and_inline_form():
    bridge = _read("api-bridge.js")
    assert 'add.dataset.schedule = "new"' in bridge
    assert 'add.setAttribute("aria-label", t("新建定时任务"))' in bridge
    assert 'M12 5v14M5 12h14' in bridge

    for marker in (
        'form.className = "schedule-form"',
        'scheduleInput("title", "text"',
        'prompt.name = "prompt"',
        'frequency.name = "frequency"',
        'scheduleInput("at", "time"',
        'box.name = "days"',
        'scheduleInput("every", "text"',
        'scheduleInput("every_hours", "number"',
        'scheduleInput("minute", "number"',
        'api("/api/schedules", { method: "POST", body: parsed.payload })',
        'showScheduleList()',
    ):
        assert marker in bridge, marker


def test_schedule_form_validates_before_posting_and_registers_english_copy():
    bridge = _read("api-bridge.js")
    app = _read("app.js")
    for marker in (
        "请填写名称",
        "请填写内容",
        "间隔要写成 30m / 2h / 1d",
        "间隔不能小于 1 分钟",
        "每几小时要写成 1–24 的整数",
        "分钟要写成 0–59",
        "时间要写成 HH:MM",
        "至少选一个星期",
        "创建失败：{detail}",
    ):
        assert marker in bridge, marker
    assert "'新建定时任务':" in app
    assert "'定时任务已创建':" in app


def test_schedule_panel_moves_focus_in_and_restores_it_on_escape():
    bridge = _read("api-bridge.js")
    # The popover is role=dialog and lives at the end of <body>, so focus must
    # move into it; otherwise Tab walks the rest of the page first.
    assert "panel.tabIndex = -1;" in bridge
    assert "panel.focus({ preventScroll: true });" in bridge
    assert "form.tabIndex = -1;" in bridge
    assert "form.focus({ preventScroll: true });" in bridge
    # Closing with Esc/close button returns focus to the sidebar entry, and the
    # panel must consume Escape before the mobile drawer handler sees it.
    assert "function closeSchedulePanel(restoreFocus)" in bridge
    assert 'if (action === "close") { closeSchedulePanel(true); return; }' in bridge
    assert (
        'if (!schedulePanel || event.key !== "Escape" || event.isComposing) return;'
        in bridge
    )
    assert "event.stopPropagation();" in bridge
    assert "closeSchedulePanel(true);" in bridge
