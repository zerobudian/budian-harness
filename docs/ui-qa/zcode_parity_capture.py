#!/usr/bin/env python3
"""Capture ZCode-parity screenshots and measurements for the conversation UI.

Usage (server must already be running, e.g. the slow-turn mock on :8820):

    python3 docs/ui-qa/zcode_parity_capture.py \
        --base-url http://127.0.0.1:8820 \
        --out docs/ui-qa/baseline

The script creates one fresh session per viewport/theme, sends the deterministic
slow-turn prompt "慢速界面测试", and records:

* conversation completed + in-flight (viewport-element) screenshots
* composer shell, toolbar and model/send control screenshots/metrics
* model menu screenshot/metrics
* status preview screenshot/metrics (when the baseline exposes one)

It is read-only against the server except for creating sessions and sending the
test prompt.  Output is always a `metrics.json` plus PNGs under `--out`.
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

PROMPT = "慢速界面测试"
COMPLETION_TEXT = "流式验证结束"
VIEWPORTS = (("mobile", 390, 844), ("desktop", 1440, 900))
THEMES = ("light", "dark")


def create_session(base_url: str, title: str) -> str:
    body = json.dumps({"title": title}).encode("utf-8")
    request = urllib.request.Request(
        base_url.rstrip("/") + "/api/sessions",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return str(payload["id"])


def open_session(page: Page, title: str) -> None:
    locator = page.locator('.session [data-do="session"]', has_text=title).first
    locator.wait_for(state="attached", timeout=15000)
    try:
        locator.click(timeout=2500)
    except Exception:
        # The 390px layout keeps the sidebar mounted off-canvas.  Clicking the
        # button directly still exercises the app's normal delegation path.
        locator.evaluate("(el) => el.click()")
    page.wait_for_function(
        "() => document.querySelector('#app').classList.contains('chat-mode')",
        timeout=10000,
    )
    page.wait_for_timeout(500)


MEASURE_JS = r"""
() => {
  const pick = (selector) => {
    const e = document.querySelector(selector);
    if (!e) return null;
    const c = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    const visible = e.getClientRects().length > 0 && c.visibility !== "hidden" && c.display !== "none";
    return {
      selector,
      visible,
      x: Math.round(r.x * 100) / 100,
      y: Math.round(r.y * 100) / 100,
      w: Math.round(r.width * 100) / 100,
      h: Math.round(r.height * 100) / 100,
      text: (e.innerText || "").replace(/\s+/g, " ").trim().slice(0, 120),
      display: c.display,
      position: c.position,
      fontFamily: c.fontFamily,
      fontSize: c.fontSize,
      lineHeight: c.lineHeight,
      fontWeight: c.fontWeight,
      color: c.color,
      backgroundColor: c.backgroundColor,
      borderWidth: c.borderTopWidth,
      borderColor: c.borderTopColor,
      borderRadius: c.borderRadius,
      borderTopRightRadius: c.borderTopRightRadius,
      padding: c.padding,
      gap: c.gap,
      boxShadow: c.boxShadow,
      maxWidth: c.maxWidth,
    };
  };
  const many = (selector) => Array.from(document.querySelectorAll(selector)).map((e) => {
    const c = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return {
      w: Math.round(r.width * 100) / 100,
      h: Math.round(r.height * 100) / 100,
      fontSize: c.fontSize,
      borderRadius: c.borderRadius,
      padding: c.padding,
      text: (e.innerText || "").replace(/\s+/g, " ").trim().slice(0, 80),
    };
  });
  // Chromium rounds used border widths: a declared 0.5px border computes as
  // 1px at DPR1 and DPR2, so the parity check must read the declaration from
  // the loaded stylesheets instead of getComputedStyle().borderTopWidth.
  const cssomComposerBorder = [];
  const visitCssRules = (rules) => {
    for (const rule of rules) {
      if (rule.type === CSSRule.MEDIA_RULE) {
        if (window.matchMedia(rule.conditionText).matches) visitCssRules(rule.cssRules);
        continue;
      }
      if (rule.type === CSSRule.SUPPORTS_RULE) {
        let supported = true;
        try {
          supported = CSS.supports(rule.conditionText);
        } catch (_) {}
        if (supported) visitCssRules(rule.cssRules);
        continue;
      }
      if (rule.type === CSSRule.KEYFRAMES_RULE || rule.type === CSSRule.FONT_FACE_RULE) continue;
      if (!rule.selectorText) {
        if (rule.cssRules) visitCssRules(rule.cssRules);
        continue;
      }
      const selectors = rule.selectorText.split(",").map((item) => item.trim());
      if (!selectors.includes("#app .composer")) continue;
      const record = { selector: rule.selectorText };
      for (const prop of ["border", "border-top", "border-top-width", "border-width"]) {
        const value = rule.style.getPropertyValue(prop).trim();
        if (!value) continue;
        const key = prop.replace(/-([a-z])/g, (_, letter) => letter.toUpperCase());
        record[key] = value;
      }
      if (Object.keys(record).length > 1) cssomComposerBorder.push(record);
    }
  };
  for (const sheet of document.styleSheets) {
    try {
      visitCssRules(sheet.cssRules);
    } catch (_) {}
  }
  return {
    htmlTheme: document.documentElement.dataset.theme,
    viewport: { width: window.innerWidth, height: window.innerHeight },
    document: {
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      scrollHeight: document.documentElement.scrollHeight,
      clientHeight: document.documentElement.clientHeight,
    },
    elements: {
      app: pick("#app"),
      topbar: pick(".topbar"),
      stage: pick("#stage"),
      feed: pick("#feed"),
      conversation: pick("#conversation"),
      userTurn: pick("#conversation .turn.user-turn"),
      userSlot: pick("#conversation .user-slot"),
      userMessage: pick("#conversation .user-message"),
      userActions: pick("#conversation .user-actions"),
      assistantAnswer: pick("#conversation .turn.assistant-turn .answer"),
      assistantTurn: pick("#conversation .turn.assistant-turn"),
      traceSlot: pick("#conversation .trace-slot"),
      actionsSlot: pick("#conversation .actions-slot"),
      reasoning: pick("#conversation .public-reasoning"),
      runTrace: pick("#conversation .run-trace"),
      runTool: pick("#conversation .run-tool"),
      toolSummary: pick("#conversation .run-tool > summary"),
      toolBody: pick("#conversation .run-tool .tool-info"),
      thinkingToggle: pick("#conversation .thinking-toggle"),
      composerArea: pick("#composerArea"),
      composerInner: pick(".composer-inner"),
      composer: pick("#composer"),
      prompt: pick("#prompt"),
      composerToolbar: pick(".composer-toolbar"),
      composerToolbarLeft: pick("#toolbarLeft"),
      permission: pick("#permission"),
      context: pick("#context"),
      modelControl: pick("#modelControl"),
      send: pick("#send"),
      composerMeta: pick("#composerMeta"),
      contextStrip: pick("#contextStrip"),
      statusButton: pick(".top-task"),
      statusPreview: pick("#statusPreview"),
      modelPopover: pick("#popover.model-popover"),
      modelOptions: many("#popover.model-popover .picker-model, #popover.model-popover [role='option'], #popover.model-popover .model-option"),
      statusRows: many("#statusPreview .status-preview-row"),
    },
    cssom: { composerBorder: cssomComposerBorder },
  };
}
"""


TARGETS = {
    # Source: zcode-ui-extract/ui/src/prompt-editor/ChatPromptEditor.tsx
    "composer": {
        "radiusPx": 16,
        "paddingPx": 12,
        "gapPx": 12,
        "borderPx": 0.5,
        "fontPx": 14,
    },
    # Source: zcode-ui-extract/ui/src/components/ui/button.tsx (size=icon-md) and
    # ChatPromptEditor submit control (`rounded-full bg-brand`).
    "send": {"wPx": 28, "hPx": 28},
    # Source: ModelConfigSelect.tsx -> SelectTrigger default (h-7 rounded-md).
    "modelControl": {"hPx": 28, "radiusPx": 6},
    # Source: ConversationUserInputBubble.tsx + styles.css overrides:
    # border-width: 0; border-top-right-radius: 12px; padding 12px 16px.
    "userMessage": {
        "borderPx": 0,
        "topRightRadiusPx": 12,
        "paddingY": 12,
        "paddingX": 16,
    },
    # Source: ConversationStatusPanel.tsx (w-80 rounded-xl p-2, max-h 60dvh).
    "statusPreview": {"wPx": 320, "radiusPx": 12, "paddingPx": 8},
    # Source: ModelConfigSelect.tsx (w-72 dropdown menu / rounded-lg p-1).
    "modelPopover": {"wPx": 288, "radiusPx": 8, "paddingPx": 4},
}


def px(value: str | None) -> float | None:
    if not value:
        return None
    # border-radius may be reported as four corner values (e.g. a bottom
    # sheet with "16px 16px 0px 0px"); compare the first corner.
    text = str(value).strip().split()[0]
    if text.endswith("px"):
        text = text[:-2]
    try:
        return float(text)
    except ValueError:
        return None


def declared_border_value(records: list[dict[str, Any]] | None) -> str | None:
    """Pick the last CSSOM declaration affecting the composer top border."""
    value: str | None = None
    for record in records or []:
        top_width = record.get("borderTopWidth")
        width = record.get("borderWidth")
        top = record.get("borderTop")
        shorthand = record.get("border")
        if top_width:
            value = top_width
        elif width:
            value = width
        elif top:
            value = top
        elif shorthand:
            value = shorthand
    return value


def composer_border_ok(value: str | None) -> bool:
    """Judge the declared border, never Chromium's rounded used width."""
    return px(value) == TARGETS["composer"]["borderPx"]


def box_padding(box: dict[str, Any] | None) -> tuple[float | None, float | None]:
    if not box:
        return None, None
    parts = str(box.get("padding") or "").split()
    values: list[float] = []
    for part in parts:
        number = px(part)
        if number is not None:
            values.append(number)
    if not values:
        return None, None
    if len(values) == 1:
        return values[0], values[0]
    if len(values) == 2:
        return values[0], values[1]
    if len(values) == 3:
        return values[0], values[1]
    return values[0], values[1]


def evaluate_checks(case: dict[str, Any]) -> list[dict[str, Any]]:
    completed = case["completed"]
    elements = dict(completed["elements"])
    # Merge the state-specific elements that are only visible while running or
    # while an overlay is open into the completed-state snapshot.
    for phase in ("statusRunning", "status", "modelMenu"):
        phase_elements = (case.get(phase) or {}).get("elements") or {}
        for name in ("statusButton", "statusPreview"):
            candidate = phase_elements.get(name)
            if candidate and candidate.get("visible"):
                elements[name] = candidate
        popover = phase_elements.get("modelPopover")
        if popover and popover.get("visible"):
            elements["modelPopover"] = popover
    checks: list[dict[str, Any]] = []

    def add(name: str, actual: Any, expected: Any, ok: bool) -> None:
        checks.append({"name": name, "actual": actual, "expected": expected, "ok": bool(ok)})

    document = completed["document"]
    add(
        "no horizontal overflow",
        f"{document['scrollWidth']} / {document['clientWidth']}",
        "scrollWidth <= clientWidth",
        document["scrollWidth"] <= document["clientWidth"] + 1,
    )

    composer = elements.get("composer") or {}
    add("composer radius", px(composer.get("borderRadius")), "16px", px(composer.get("borderRadius")) == 16)
    pad_y, pad_x = box_padding(composer)
    add("composer padding-y", pad_y, "12px", pad_y == 12)
    add("composer padding-x", pad_x, "12px", pad_x == 12)
    add("composer gap", px(composer.get("gap")), "12px", px(composer.get("gap")) == 12)
    declared_border = (case.get("composerBorder") or {}).get("declared")
    add("composer border", declared_border, "0.5px", composer_border_ok(declared_border))
    add("composer font", px(composer.get("fontSize")), "14px", px(composer.get("fontSize")) == 14)

    send = elements.get("send") or {}
    add("send width", send.get("w"), "28px", send.get("w") == 28)
    add("send height", send.get("h"), "28px", send.get("h") == 28)

    model = elements.get("modelControl") or {}
    add("model trigger height", model.get("h"), "28px", model.get("h") == 28)
    add("model trigger radius", px(model.get("borderRadius")), "6px", px(model.get("borderRadius")) == 6)

    user = elements.get("userMessage") or {}
    add("user bubble border", px(user.get("borderWidth")), "0px", px(user.get("borderWidth")) == 0)
    add(
        "user bubble top-right radius",
        px(user.get("borderTopRightRadius")),
        "12px",
        px(user.get("borderTopRightRadius")) == 12,
    )
    upad_y, upad_x = box_padding(user)
    add("user bubble padding-y", upad_y, "12px", upad_y == 12)
    add("user bubble padding-x", upad_x, "16px", upad_x == 16)

    status = elements.get("statusPreview") or {}
    status_visible = bool(status.get("visible"))
    add(
        "status panel width",
        status.get("w") if status_visible else None,
        "320px",
        status_visible and status.get("w") == 320,
    )
    right = float(status.get("x") or 0) + float(status.get("w") or 0)
    add(
        "status panel within viewport",
        f"x={status.get('x')} right={right:.2f}" if status_visible else None,
        f"0 <= x and right <= {case['viewport']['width']}",
        status_visible
        and float(status.get("x") or 0) >= -1
        and right <= case["viewport"]["width"] + 1,
    )
    add(
        "status panel radius",
        px(status.get("borderRadius")) if status_visible else None,
        "12px",
        status_visible and px(status.get("borderRadius")) == 12,
    )
    spad_y, _ = box_padding(status)
    add(
        "status panel padding-y",
        spad_y if status_visible else None,
        "8px",
        status_visible and spad_y == 8,
    )

    popover = elements.get("modelPopover") or {}
    popover_visible = bool(popover.get("visible"))
    add(
        "model menu width",
        popover.get("w") if popover_visible else None,
        "288px",
        popover_visible and popover.get("w") == 288,
    )
    right = float(popover.get("x") or 0) + float(popover.get("w") or 0)
    bottom = float(popover.get("y") or 0) + float(popover.get("h") or 0)
    add(
        "model menu within viewport",
        f"x={popover.get('x')} right={right:.2f} bottom={bottom:.2f}"
        if popover_visible
        else None,
        f"inside {case['viewport']['width']}x{case['viewport']['height']}",
        popover_visible
        and float(popover.get("x") or 0) >= -1
        and right <= case["viewport"]["width"] + 1
        and float(popover.get("y") or 0) >= -1
        and bottom <= case["viewport"]["height"] + 1,
    )
    add(
        "model menu height <= 60dvh",
        popover.get("h") if popover_visible else None,
        round(case["viewport"]["height"] * 0.6, 2),
        popover_visible
        and float(popover.get("h") or 0) <= case["viewport"]["height"] * 0.6 + 1,
    )
    add(
        "model menu radius",
        px(popover.get("borderRadius")) if popover_visible else None,
        "8px",
        popover_visible and px(popover.get("borderRadius")) == 8,
    )
    return checks


def capture_case(
    browser: Any,
    base_url: str,
    out_dir: Path,
    label: str,
    width: int,
    height: int,
    theme: str,
    stamp: str,
) -> dict[str, Any]:
    title = f"QA ZCode {label} {theme} {stamp}"
    session_id = create_session(base_url, title)
    context = browser.new_context(
        viewport={"width": width, "height": height},
        color_scheme=theme,
        device_scale_factor=1,
    )
    page = context.new_page()
    page.add_init_script(
        "localStorage.setItem('budian-onboarded','true');"
        f"localStorage.setItem('budian-theme','{theme}');"
    )
    page.goto(base_url, wait_until="domcontentloaded")
    open_session(page, title)

    case_dir = out_dir / f"{label}-{theme}"
    case_dir.mkdir(parents=True, exist_ok=True)
    shots: dict[str, str] = {}
    notes: list[str] = []

    def shot(name: str, full_page: bool = False) -> None:
        path = case_dir / f"{name}.png"
        try:
            page.screenshot(path=str(path), full_page=full_page)
            shots[name] = str(path.relative_to(out_dir))
        except Exception as exc:  # pragma: no cover - best effort reporting
            notes.append(f"screenshot {name} failed: {exc}")

    def element_shot(name: str, selector: str) -> None:
        path = case_dir / f"{name}.png"
        try:
            page.locator(selector).first.screenshot(path=str(path), timeout=3000)
            shots[name] = str(path.relative_to(out_dir))
        except Exception as exc:  # pragma: no cover - best effort reporting
            notes.append(f"element screenshot {name} failed: {exc}")

    # Baseline composer before sending.
    empty_metrics = page.evaluate(MEASURE_JS)
    shot("page-empty")
    element_shot("composer-empty", "#composerArea")

    page.fill("#prompt", PROMPT)
    page.click("#send")

    # In the baseline the topbar trigger is only visible while a run is active.
    # It appears as soon as busy flips, before any message row.  Capture it at
    # the earliest possible moment, then go back for the running message shot;
    # waiting for the tool row first leaves too little of the slow turn to
    # reliably open and measure the panel.
    status_running_metrics: dict[str, Any] = {}
    try:
        page.wait_for_selector(".top-task", state="visible", timeout=5000)
    except Exception:
        notes.append("status trigger never became visible while running")
    status_button = page.locator(".top-task")
    if status_button.count() and status_button.is_visible():
        try:
            # The run can end at any moment; a native click waits for stability
            # and may miss the narrow running window (especially at 390px).
            status_button.evaluate("(el) => el.click()")
            page.wait_for_selector("#statusPreview", state="visible", timeout=1500)
            page.wait_for_timeout(60)
            status_running_metrics = page.evaluate(MEASURE_JS)
            shot("status-running")
        except Exception as exc:
            notes.append(f"running status preview failed: {exc}")
            status_running_metrics = page.evaluate(MEASURE_JS)
        try:
            page.evaluate(
                "() => { const p = document.querySelector('#statusPreview');"
                " if (p && !p.hidden) document.querySelector('.top-task')?.click(); }"
            )
            page.wait_for_timeout(80)
        except Exception:
            pass
    else:
        notes.append("no visible .top-task status trigger while running")
        status_running_metrics = page.evaluate(MEASURE_JS)

    page.wait_for_selector("#conversation .run-tool", state="attached", timeout=10000)
    page.wait_for_timeout(80)
    running_metrics = page.evaluate(MEASURE_JS)
    shot("page-running")
    element_shot("composer-running", "#composerArea")

    page.wait_for_function(
        """(text) => {
          const send = document.querySelector('#send');
          const conv = document.querySelector('#conversation');
          return send && !send.classList.contains('is-stop') && conv && conv.innerText.includes(text);
        }""",
        arg=COMPLETION_TEXT,
        timeout=20000,
    )
    page.wait_for_timeout(300)
    completed_metrics = page.evaluate(MEASURE_JS)
    shot("page-completed")
    element_shot("conversation-completed", "#conversation")
    element_shot("composer-completed", "#composerArea")
    composer_border_records = (completed_metrics.get("cssom") or {}).get("composerBorder") or []
    composer_border_declared = declared_border_value(composer_border_records)

    # Status preview (baseline: topbar trigger; target: composer status capsules).
    status_button = page.locator(".top-task")
    if status_button.count() and status_button.is_visible():
        try:
            status_button.click(timeout=2000)
            page.wait_for_timeout(180)
            status_metrics = page.evaluate(MEASURE_JS)
            shot("status-preview")
            element_shot("status-preview-element", "#statusPreview")
        except Exception as exc:
            notes.append(f"status preview failed: {exc}")
            status_metrics = page.evaluate(MEASURE_JS)
        try:
            status_button.click(timeout=2000)
            page.wait_for_timeout(100)
        except Exception:
            pass
    else:
        notes.append("no visible .top-task status trigger after completion")
        status_metrics = page.evaluate(MEASURE_JS)

    # Model menu.
    menu_metrics: dict[str, Any] = {}
    try:
        page.locator("#modelControl").click(timeout=3000)
        page.wait_for_selector("#popover.model-popover", state="visible", timeout=5000)
        page.wait_for_timeout(150)
        menu_metrics = page.evaluate(MEASURE_JS)
        shot("model-menu")
        if page.locator("#popover.model-popover").count():
            element_shot("model-menu-element", "#popover.model-popover")
    except Exception as exc:
        notes.append(f"model menu failed: {exc}")
        menu_metrics = page.evaluate(MEASURE_JS)
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(120)
    except Exception:
        pass

    page.screenshot(path=str(case_dir / "final-viewport.png"))
    shots["final-viewport"] = str((case_dir / "final-viewport.png").relative_to(out_dir))

    context.close()
    case: dict[str, Any] = {
        "label": label,
        "theme": theme,
        "sessionId": session_id,
        "sessionTitle": title,
        "viewport": {"width": width, "height": height},
        "shots": shots,
        "notes": notes,
        "empty": empty_metrics,
        "running": running_metrics,
        "completed": completed_metrics,
        "statusRunning": status_running_metrics,
        "status": status_metrics,
        "modelMenu": menu_metrics,
        "zcodeTargets": TARGETS,
        "composerBorder": {
            "source": "CSSOM #app .composer (media rules matched for viewport)",
            "declared": composer_border_declared,
            "declaredPx": px(composer_border_declared),
            "computedPx": px(
                ((completed_metrics.get("elements") or {}).get("composer") or {}).get("borderWidth")
            ),
            "cssom": composer_border_records,
        },
    }
    case["checks"] = evaluate_checks(case)
    return case


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8820")
    parser.add_argument("--out", type=Path, default=Path("docs/ui-qa/baseline"))
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report: dict[str, Any] = {
        "baseUrl": args.base_url,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "prompt": PROMPT,
        "viewports": [f"{w}x{h}" for _, w, h in VIEWPORTS],
        "themes": list(THEMES),
        "targets": TARGETS,
        "cases": [],
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not args.headed)
        try:
            for label, width, height in VIEWPORTS:
                for theme in THEMES:
                    print(f"[qa] capturing {label} {width}x{height} {theme}", flush=True)
                    case = capture_case(
                        browser, args.base_url, out_dir, label, width, height, theme, stamp
                    )
                    report["cases"].append(case)
        finally:
            browser.close()
    metrics_path = out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[qa] wrote {metrics_path}", flush=True)
    for case in report["cases"]:
        failed = [item["name"] for item in case["checks"] if not item["ok"]]
        print(
            f"[qa] {case['label']}-{case['theme']}: "
            f"{len(case['checks']) - len(failed)}/{len(case['checks'])} parity checks; "
            f"failed: {', '.join(failed) or '-'}",
            flush=True,
        )


if __name__ == "__main__":
    main()
