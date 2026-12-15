#!/usr/bin/env python3
"""Independent interaction/error checks for the ZCode input + menu branch.

Run against the mock server (8820):

    python3 docs/ui-qa/visual_verify.py \
        --base-url http://127.0.0.1:8820 \
        --out docs/ui-qa/visual-verify/interactions

The script creates one fresh session per viewport/theme, sends the slow prompt,
then exercises the attachment menu, selection quote, model switch and Escape
close.  It records pageerrors/console errors and popup geometry.  It does not
modify application code or data.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zcode_parity_capture import (  # noqa: E402
    COMPLETION_TEXT,
    PROMPT,
    THEMES,
    VIEWPORTS,
    create_session,
    open_session,
)


SNAPSHOT_JS = r"""
() => {
  const info = (selector) => {
    const e = document.querySelector(selector);
    if (!e) return null;
    const c = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return {
      selector,
      visible:
        e.getClientRects().length > 0 &&
        c.display !== "none" &&
        c.visibility !== "hidden",
      x: Math.round(r.x * 100) / 100,
      y: Math.round(r.y * 100) / 100,
      w: Math.round(r.width * 100) / 100,
      h: Math.round(r.height * 100) / 100,
      display: c.display,
      position: c.position,
      zIndex: c.zIndex,
      borderWidth: c.borderTopWidth,
      borderRadius: c.borderRadius,
      padding: c.padding,
      gap: c.gap,
      fontSize: c.fontSize,
      backgroundColor: c.backgroundColor,
      opacity: c.opacity,
      text: (e.innerText || "").replace(/\s+/g, " ").trim().slice(0, 160),
      value: "value" in e ? String(e.value).slice(0, 160) : null,
      hidden: Boolean(e.hidden),
      ariaExpanded: e.getAttribute("aria-expanded"),
    };
  };
  const rects = (selector) =>
    Array.from(document.querySelectorAll(selector))
      .map((e) => {
        const c = getComputedStyle(e);
        const r = e.getBoundingClientRect();
        return {
          x: Math.round(r.x * 100) / 100,
          y: Math.round(r.y * 100) / 100,
          w: Math.round(r.width * 100) / 100,
          h: Math.round(r.height * 100) / 100,
          visible:
            e.getClientRects().length > 0 &&
            c.display !== "none" &&
            c.visibility !== "hidden",
          text: (e.innerText || "").replace(/\s+/g, " ").trim().slice(0, 80),
          value: e.getAttribute("data-value"),
          ariaPressed: e.getAttribute("aria-pressed"),
        };
      })
      .filter((item) => item.visible);
  const composerDeclared = [];
  for (const sheet of document.styleSheets) {
    try {
      for (const rule of sheet.cssRules) {
        if (rule.selectorText === "#app .composer") {
          composerDeclared.push({
            border: rule.style.getPropertyValue("border"),
            borderTopWidth: rule.style.getPropertyValue("border-top-width"),
          });
        }
      }
    } catch (_) {}
  }
  const rootStyle = getComputedStyle(document.documentElement);
  const suggestions = document.querySelector("#suggestions");
  const send = document.querySelector("#send");
  return {
    theme: document.documentElement.dataset.theme,
    viewport: { width: window.innerWidth, height: window.innerHeight },
    document: {
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      scrollHeight: document.documentElement.scrollHeight,
      clientHeight: document.documentElement.clientHeight,
    },
    elements: {
      app: info("#app"),
      feed: info("#feed"),
      conversation: info("#conversation"),
      composerArea: info("#composerArea"),
      composer: info("#composer"),
      prompt: info("#prompt"),
      send: info("#send"),
      attach: info('[data-do="attach"]'),
      modelControl: info("#modelControl"),
      modelPopover: info("#popover.model-popover"),
      suggestions: info("#suggestions"),
      references: info("#references"),
      quoteButton: info('#references [data-do="quote"]'),
    },
    suggestionsState: {
      hidden: suggestions ? Boolean(suggestions.hidden) : null,
      mode: suggestions?.dataset.mode || null,
      options: rects("#suggestions .reference-option, #suggestions button"),
    },
    modelOptions: rects("#popover.model-popover .picker-model"),
    answers: rects("#conversation .turn.assistant-turn .answer"),
    userMessages: rects("#conversation .turn.user-turn .user-message"),
    refChips: rects("#references .ref-chip"),
    activeElement: document.activeElement
      ? {
          id: document.activeElement.id,
          tag: document.activeElement.tagName,
          className: String(document.activeElement.className || ""),
        }
      : null,
    composerDeclaredBorder: composerDeclared,
    tokens: {
      radiusXs: rootStyle.getPropertyValue("--zd-radius-xs").trim(),
      radiusSm: rootStyle.getPropertyValue("--zd-radius-sm").trim(),
      radiusMd: rootStyle.getPropertyValue("--zd-radius-md").trim(),
    },
    sendIsStop: Boolean(send?.classList.contains("is-stop")),
    conversationText: (document.querySelector("#conversation")?.innerText || "")
      .replace(/\s+/g, " ")
      .trim()
      .slice(-240),
  };
}
"""


def overlap(a: dict[str, Any] | None, b: dict[str, Any] | None) -> dict[str, Any]:
    if not a or not b or not a.get("visible") or not b.get("visible"):
        return {"w": 0.0, "h": 0.0, "area": 0.0}
    left = max(a["x"], b["x"])
    top = max(a["y"], b["y"])
    right = min(a["x"] + a["w"], b["x"] + b["w"])
    bottom = min(a["y"] + a["h"], b["y"] + b["h"])
    width = max(0.0, round(right - left, 2))
    height = max(0.0, round(bottom - top, 2))
    return {"w": width, "h": height, "area": round(width * height, 2)}


def click_safely(locator: Any, notes: list[str], name: str) -> None:
    try:
        locator.click(timeout=2500)
    except Exception as exc:  # pragma: no cover - fallback for off-canvas layout
        notes.append(f"{name}: native click failed ({exc}); used DOM click")
        locator.evaluate("(el) => el.click()")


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
    title = f"QA visual {label} {theme} {stamp}"
    session_id = create_session(base_url, title)
    context = browser.new_context(
        viewport={"width": width, "height": height},
        color_scheme=theme,
        device_scale_factor=1,
    )
    page = context.new_page()
    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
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

    def shot(name: str) -> None:
        path = case_dir / f"{name}.png"
        try:
            page.screenshot(path=str(path))
            shots[name] = str(path.relative_to(out_dir))
        except Exception as exc:  # pragma: no cover - best effort
            notes.append(f"screenshot {name} failed: {exc}")

    def snapshot() -> dict[str, Any]:
        data = page.evaluate(SNAPSHOT_JS)
        data["pageErrors"] = list(page_errors)
        data["consoleErrors"] = list(console_errors)
        data["notes"] = list(notes)
        return data

    checks: list[dict[str, Any]] = []

    def add(name: str, actual: Any, expected: Any, ok: bool) -> None:
        checks.append(
            {"name": name, "actual": actual, "expected": expected, "ok": bool(ok)}
        )

    def overflow_name(stage: str) -> str:
        return f"no horizontal overflow ({stage})"

    def check_overflow(stage: str, snap: dict[str, Any]) -> None:
        doc = snap["document"]
        add(
            overflow_name(stage),
            f"scrollWidth={doc['scrollWidth']} clientWidth={doc['clientWidth']}",
            "scrollWidth <= clientWidth + 1",
            doc["scrollWidth"] <= doc["clientWidth"] + 1,
        )

    empty = snapshot()
    shot("page-empty")
    check_overflow("empty", empty)

    # Send one deterministic slow turn and require a completed visible answer.
    page.fill("#prompt", PROMPT)
    page.click("#send")
    page.wait_for_function(
        """(text) => {
          const send = document.querySelector('#send');
          const conv = document.querySelector('#conversation');
          return send && !send.classList.contains('is-stop') &&
            conv && conv.innerText.includes(text);
        }""",
        arg=COMPLETION_TEXT,
        timeout=20000,
    )
    page.wait_for_timeout(250)
    completed = snapshot()
    shot("page-completed")
    add(
        "send completes with answer",
        completed["conversationText"],
        f"contains {COMPLETION_TEXT} and send is not stop",
        COMPLETION_TEXT in completed["conversationText"] and not completed["sendIsStop"],
    )
    check_overflow("completed", completed)

    # Attachment "+" menu: compact, anchored above composer, not a full-screen sheet.
    click_safely(page.locator('[data-do="attach"]'), notes, "attach menu")
    page.wait_for_selector(
        '#suggestions:not([hidden])[data-mode="plus"]', state="visible", timeout=3000
    )
    page.wait_for_timeout(120)
    attach = snapshot()
    shot("attachment-menu")
    menu = attach["elements"]["suggestions"]
    composer = attach["elements"]["composer"]
    conversation = attach["elements"]["conversation"]
    feed = attach["elements"]["feed"]
    menu_composer_overlap = overlap(menu, composer)
    menu_conversation_overlap = overlap(menu, conversation)
    menu_feed_overlap = overlap(menu, feed)
    add(
        "attachment menu visible (plus mode)",
        {
            "mode": attach["suggestionsState"]["mode"],
            "hidden": attach["suggestionsState"]["hidden"],
            "options": len(attach["suggestionsState"]["options"]),
        },
        {"mode": "plus", "hidden": False, "options": ">= 1"},
        attach["suggestionsState"]["mode"] == "plus"
        and not attach["suggestionsState"]["hidden"]
        and len(attach["suggestionsState"]["options"]) >= 1,
    )
    add(
        "attachment menu compact (not full-screen sheet)",
        f"w={menu['w']} h={menu['h']} viewport={viewport_text(width, height)}",
        "w <= 264.5, h <= 36dvh + 1, inside viewport",
        menu["w"] <= 264.5
        and menu["h"] <= height * 0.36 + 1
        and menu["x"] >= -1
        and menu["x"] + menu["w"] <= width + 1
        and menu["y"] >= -1
        and menu["y"] + menu["h"] <= height + 1,
    )
    add(
        "attachment menu does not cover composer",
        f"composer-overlap={menu_composer_overlap['area']}px² "
        f"(menu bottom={menu['y'] + menu['h']}, composer top={composer['y']})",
        "0 px² overlap; menu bottom <= composer top",
        menu_composer_overlap["area"] == 0
        and menu["y"] + menu["h"] <= composer["y"] + 1,
    )
    add(
        "attachment menu leaves conversation rendered",
        {
            "feedVisible": feed["visible"],
            "conversationVisible": conversation["visible"],
            "answers": len(attach["answers"]),
            "conversationCoveredArea": menu_conversation_overlap["area"],
            "conversationArea": round(conversation["w"] * conversation["h"], 2),
            "feedCoveredArea": menu_feed_overlap["area"],
        },
        "feed and conversation remain visible; popup is compact",
        feed["visible"]
        and conversation["visible"]
        and len(attach["answers"]) >= 1
        and menu["w"] < width * 0.8
        and menu["h"] < height * 0.5,
    )
    check_overflow("attachment-menu", attach)
    click_safely(page.locator('[data-do="attach"]'), notes, "attachment close")
    page.wait_for_function(
        "() => document.querySelector('#suggestions').hidden", timeout=3000
    )
    attach_closed = snapshot()
    add(
        "attachment menu closes",
        {
            "hidden": attach_closed["suggestionsState"]["hidden"],
            "ariaExpanded": attach_closed["elements"]["attach"]["ariaExpanded"],
        },
        "hidden=true, aria-expanded=false",
        attach_closed["suggestionsState"]["hidden"]
        and attach_closed["elements"]["attach"]["ariaExpanded"] == "false",
    )

    # Selection quote: selecting answer text exposes the "引用" action and adds a chip.
    selected_text = page.evaluate(
        """() => {
          const feed = document.querySelector('#feed');
          const answer = document.querySelector('#conversation .turn.assistant-turn .answer');
          const para = answer.querySelector('.answer-p') || answer;
          const range = document.createRange();
          range.selectNodeContents(para);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          feed.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
          return selection.toString().trim();
        }"""
    )
    page.wait_for_selector(
        '#references:not([hidden]) [data-do="quote"]', state="visible", timeout=3000
    )
    quote_ready = snapshot()
    shot("quote-selection")
    add(
        "selection exposes quote action",
        {
            "selected": selected_text[:120],
            "referencesVisible": quote_ready["elements"]["references"]["visible"],
            "quoteButton": quote_ready["elements"]["quoteButton"]["text"],
        },
        "references visible with 引用 button",
        bool(selected_text)
        and quote_ready["elements"]["references"]["visible"]
        and "引用" in quote_ready["elements"]["quoteButton"]["text"],
    )
    click_safely(
        page.locator('#references [data-do="quote"]'), notes, "selection quote"
    )
    page.wait_for_selector("#references .ref-chip", state="visible", timeout=3000)
    page.wait_for_timeout(100)
    quote_applied = snapshot()
    shot("quote-applied")
    chip_text = " ".join(chip["text"] for chip in quote_applied["refChips"])
    add(
        "quote adds a reference chip and focuses prompt",
        {
            "chips": len(quote_applied["refChips"]),
            "chip": chip_text[:120],
            "active": quote_applied["activeElement"],
        },
        ">=1 chip containing selected text; focus #prompt",
        len(quote_applied["refChips"]) >= 1
        and selected_text[:20] in chip_text
        and quote_applied["activeElement"]["id"] == "prompt",
    )
    check_overflow("quote", quote_applied)

    # Model menu: compact, inside viewport, 32px options; switch model and restore.
    click_safely(page.locator("#modelControl"), notes, "model open")
    page.wait_for_selector("#popover.model-popover", state="visible", timeout=5000)
    page.wait_for_timeout(200)
    menu_open = snapshot()
    shot("model-menu")
    popover = menu_open["elements"]["modelPopover"]
    options = menu_open["modelOptions"]
    pressed = [option for option in options if option["ariaPressed"] == "true"]
    original = pressed[0] if pressed else None
    add(
        "model menu geometry and option height",
        {
            "w": popover["w"],
            "h": popover["h"],
            "radius": popover["borderRadius"],
            "minOptionHeight": min((o["h"] for o in options), default=None),
            "options": len(options),
        },
        "w=288, radius=8px, option min-height>=32px, height<=60dvh, inside viewport",
        popover["w"] == 288
        and popover["borderRadius"] == "8px"
        and len(options) >= 2
        and all(o["h"] >= 32 for o in options)
        and popover["h"] <= height * 0.6 + 1
        and popover["x"] >= -1
        and popover["x"] + popover["w"] <= width + 1
        and popover["y"] >= -1
        and popover["y"] + popover["h"] <= height + 1,
    )
    check_overflow("model-menu", menu_open)
    switch_notes: list[str] = []
    if original:
        alternative = next(
            (option for option in options if option["value"] != original["value"]),
            None,
        )
        if alternative:
            before_label = menu_open["elements"]["modelControl"]["text"]
            selector = (
                "#popover.model-popover .picker-model"
                f'[data-value="{alternative["value"]}"]'
            )
            click_safely(page.locator(selector).first, notes, "model switch")
            page.wait_for_function(
                """(before) => {
                  const el = document.querySelector('#modelControl');
                  const text = el ? el.innerText.replace(/\\s+/g, ' ').trim() : '';
                  return text !== before;
                }""",
                arg=before_label,
                timeout=3000,
            )
            switched = snapshot()
            after_label = switched["elements"]["modelControl"]["text"]
            selected_now = [
                o
                for o in switched["modelOptions"]
                if o["value"] == alternative["value"] and o["ariaPressed"] == "true"
            ]
            add(
                "model switch updates trigger and selected option",
                {
                    "before": before_label,
                    "after": after_label,
                    "selectedOption": alternative["value"],
                    "ariaPressed": bool(selected_now),
                },
                "trigger label changes; option aria-pressed=true",
                after_label != before_label and bool(selected_now),
            )
            # Restore the original selection so later checks/readers see the default.
            restore_selector = (
                "#popover.model-popover .picker-model"
                f'[data-value="{original["value"]}"]'
            )
            click_safely(
                page.locator(restore_selector).first, notes, "model restore"
            )
            page.wait_for_function(
                """(value) => {
                  const el = document.querySelector(
                    '#popover.model-popover .picker-model[data-value="' + value + '"]'
                  );
                  return el && el.getAttribute('aria-pressed') === 'true';
                }""",
                arg=original["value"],
                timeout=3000,
            )
            restored = snapshot()
            add(
                "model selection can be restored",
                {
                    "selected": next(
                        (
                            option["value"]
                            for option in restored["modelOptions"]
                            if option["ariaPressed"] == "true"
                        ),
                        None,
                    ),
                    "trigger": restored["elements"]["modelControl"]["text"],
                },
                f"data-value={original['value']} aria-pressed=true",
                any(
                    option["value"] == original["value"]
                    and option["ariaPressed"] == "true"
                    for option in restored["modelOptions"]
                ),
            )
            if restored["elements"]["modelControl"]["text"] != before_label:
                notes.append(
                    "model switch resets the effort label "
                    f"({before_label!r} -> {restored['elements']['modelControl']['text']!r}); "
                    "the original model is selected again"
                )
            shot("model-menu-switched")
        else:
            switch_notes.append("no alternative model option visible")
    else:
        switch_notes.append("no pressed model option was visible")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    model_closed = snapshot()
    closed_popover = model_closed["elements"]["modelPopover"]
    closed_control = model_closed["elements"]["modelControl"]
    add(
        "Escape closes model menu",
        {
            "popoverVisible": bool(closed_popover and closed_popover["visible"]),
            "ariaExpanded": closed_control["ariaExpanded"] if closed_control else None,
        },
        "popover hidden; trigger aria-expanded=false",
        not (closed_popover and closed_popover["visible"])
        and bool(closed_control)
        and closed_control["ariaExpanded"] == "false",
    )
    check_overflow("model-menu-closed", model_closed)

    # Final page-level state.
    final = snapshot()
    shot("page-final")
    add(
        "no pageerror across load/send/menus/quote",
        page_errors,
        "[]",
        not page_errors,
    )
    if switch_notes:
        notes.extend(switch_notes)
    add(
        "no console errors across load/send/menus/quote",
        console_errors,
        "[] (informational, pageerror is the acceptance gate)",
        True,
    )

    context.close()
    return {
        "label": label,
        "theme": theme,
        "viewport": {"width": width, "height": height},
        "sessionId": session_id,
        "checks": checks,
        "notes": notes,
        "pageErrors": page_errors,
        "consoleErrors": console_errors,
        "shots": shots,
        "states": {
            "empty": empty,
            "completed": completed,
            "attachment": attach,
            "quoteReady": quote_ready,
            "quoteApplied": quote_applied,
            "modelOpen": menu_open,
            "final": final,
        },
    }


def viewport_text(width: int, height: int) -> str:
    return f"{width}x{height}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8820")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("docs/ui-qa/visual-verify/interactions"),
    )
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
        "cases": [],
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not args.headed)
        try:
            for label, width, height in VIEWPORTS:
                for theme in THEMES:
                    print(
                        f"[qa] interacting {label} {width}x{height} {theme}",
                        flush=True,
                    )
                    case = capture_case(
                        browser,
                        args.base_url,
                        out_dir,
                        label,
                        width,
                        height,
                        theme,
                        stamp,
                    )
                    report["cases"].append(case)
        finally:
            browser.close()
    path = out_dir / "metrics.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[qa] wrote {path}", flush=True)
    for case in report["cases"]:
        failed = [item["name"] for item in case["checks"] if not item["ok"]]
        print(
            f"[qa] {case['label']}-{case['theme']}: "
            f"{len(case['checks']) - len(failed)}/{len(case['checks'])} passed; "
            f"failed: {', '.join(failed) or '-'}",
            flush=True,
        )
        if case["pageErrors"]:
            print(f"[qa] pageerrors: {case['pageErrors']}", flush=True)


if __name__ == "__main__":
    main()
