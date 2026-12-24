"""Real-browser UI screenshots + computed-style checks (Playwright).

Requires `python3 -m playwright install chromium` once. Starts no server: point
`--base` at a running backend (mock is fine).

Usage:
  python3 scripts/ui_screenshots.py --base http://127.0.0.1:8795 --out ../docs/ui-review
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

try:  # optional dependency: keep report/exit-code helpers importable offline
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - exercised only without Playwright
    PlaywrightTimeout = None  # type: ignore[assignment,misc]
    sync_playwright = None  # type: ignore[assignment]

DESKTOP = {"width": 1280, "height": 800}
MOBILE = {"width": 390, "height": 844}


def _dismiss_onboarding(page) -> dict:
    """First run shows a full-screen onboarding overlay.

    Real pointer clicks are intercepted by the overlay itself, so drive the same
    handlers through DOM events: tick the agreement, start, then skip the
    optional provider setup step. Returns what actually happened for the report.
    """
    info: dict = {"needed": False, "path": None, "error": None}
    try:
        if page.evaluate("document.getElementById('onboarding')?.hidden === false"):
            info["needed"] = True
            # The 1.5s startup ritual renders the welcome step after boot.
            page.wait_for_selector("#onboardingContent [data-do='start']", timeout=15000)
            page.evaluate(
                """() => {
                    const box = document.querySelector('#agreement');
                    if (box && !box.checked) {
                        box.checked = true;
                        box.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                    const start = document.querySelector('#onboardingContent [data-do="start"]');
                    if (start) { start.disabled = false; start.click(); }
                }"""
            )
            info["path"] = "start"
            # Provider step: mock/offline needs no key; "进入工作区"/"跳过" both
            # land on `finish-api-setup`.
            try:
                page.wait_for_function(
                    "!!document.querySelector('#onboardingContent [data-do=\"finish-api-setup\"]')",
                    timeout=10000,
                )
                page.evaluate(
                    "document.querySelector('#onboardingContent [data-do=\"finish-api-setup\"]').click()"
                )
                info["path"] = "start+finish"
            except PlaywrightTimeout:
                pass
            page.wait_for_function(
                "document.getElementById('onboarding').hidden === true", timeout=10000
            )
    except Exception as exc:  # noqa: BLE001 - report instead of aborting
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


def _wait_ready(page) -> None:
    """Wait until the workspace is usable: overlay gone, model loaded, WS-fed UI visible."""
    page.wait_for_function(
        "document.getElementById('onboarding').hidden === true", timeout=15000
    )
    page.wait_for_function(
        """() => {
            const el = document.querySelector('.composer textarea');
            if (!el) return false;
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
        }""",
        timeout=15000,
    )
    page.wait_for_function(
        "() => (document.getElementById('modelControl')?.innerText || '').trim().length > 0",
        timeout=15000,
    )
    page.evaluate("() => document.fonts.ready.then(() => true)")
    page.wait_for_timeout(400)


def _check_console(page, tag: str, errors: list[str], warnings: list[str]) -> None:
    page.on(
        "pageerror",
        lambda exc: errors.append(f"{tag}: pageerror: {exc}"),
    )
    page.on(
        "console",
        lambda msg: errors.append(f"{tag}: console.error: {msg.text}")
        if msg.type == "error"
        else warnings.append(f"{tag}: console.warning: {msg.text}")
        if msg.type == "warning"
        else None,
    )


def _track_ws(page, wslog: dict) -> None:
    def on_ws(sock) -> None:
        wslog["opened"].append(sock.url)
        try:
            sock.on("close", lambda closed: wslog["closed"].append(closed.url))
        except Exception:  # noqa: BLE001 - never fail a screenshot on WS bookkeeping
            pass

    page.on("websocket", on_ws)


_STYLES_JS = """() => {
    const pick = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const cs = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        const fs = parseFloat(cs.fontSize) || 0;
        const lh = parseFloat(cs.lineHeight) || 0;
        return {
            fontSize: cs.fontSize,
            lineHeight: cs.lineHeight,
            lineHeightRatio: fs ? Math.round((lh / fs) * 100) / 100 : null,
            fontWeight: cs.fontWeight,
            fontFamily: (cs.fontFamily || '').split(',')[0].replace(/["']/g, ''),
            color: cs.color,
            padding: cs.padding,
            width: Math.round(r.width),
            height: Math.round(r.height),
        };
    };
    return {
        body: pick('body'),
        answer: pick('.answer'),
        turn: pick('.turn'),
        sidebarItem: pick('.session > button:first-child'),
        toolDetail: pick('.tool-detail summary'),
        composer: pick('.composer textarea'),
        homeTitle: pick('#greeting'),
        newChat: pick('.new-chat'),
        topTask: pick('.top-task-label'),
        pickerModel: pick('.picker-model'),
        pickerLabel: pick('#effortLabel'),
        settingsTitle: pick('.settings-page-shell h1'),
        settingsNavItem: pick('.settings-nav button'),
    };
}"""

_LAYOUT_JS = """() => {
    const box = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        const visible = r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' &&
            cs.display !== 'none';
        return {
            visible,
            width: Math.round(r.width),
            height: Math.round(r.height),
            scrollWidth: el.scrollWidth,
            clientWidth: el.clientWidth,
            scrollHeight: el.scrollHeight,
            clientHeight: el.clientHeight,
            horizontalOverflow: visible && el.scrollWidth - el.clientWidth > 1,
        };
    };
    const doc = document.documentElement;
    return {
        viewport: { width: innerWidth, height: innerHeight, dpr: devicePixelRatio },
        document: {
            scrollWidth: doc.scrollWidth,
            clientWidth: doc.clientWidth,
            horizontalOverflow: doc.scrollWidth - doc.clientWidth > 1,
        },
        app: box('.app'),
        sidebar: box('.sidebar'),
        topbar: box('.topbar'),
        stage: box('#stage'),
        feed: box('.feed'),
        composerArea: box('#composerArea'),
        composer: box('.composer'),
        inspector: box('.inspector'),
        settingsPage: box('#settingsPage'),
        settingsShell: box('.settings-page-shell'),
        settingsBody: box('#settingsPageBody'),
        picker: box('.model-picker'),
        pickerSlider: box('#effortRange'),
    };
}"""


def _measure(page) -> dict:
    try:
        return {"styles": page.evaluate(_STYLES_JS), "layout": page.evaluate(_LAYOUT_JS)}
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


REQUIRED_CHECKS = (
    "onboarding_dismissed",
    "picker_extremes_ok",
    "ws_connected",
    "console_errors_empty",
)
PICKER_MIN_LABEL = "Low"
PICKER_MAX_LABEL = "Ultra"


def _picker_extremes_ok(states: object) -> bool:
    """Require the low/high slider states to report the expected tier labels."""
    if not isinstance(states, dict):
        return False
    low = states.get("min")
    high = states.get("max")
    if not isinstance(low, dict) or not isinstance(high, dict):
        return False
    return (
        low.get("ariaValueText") == PICKER_MIN_LABEL
        and high.get("ariaValueText") == PICKER_MAX_LABEL
    )


def _report_ok(report: dict, errors: list[str]) -> bool:
    """Pass only when console is clean and every required check is true."""
    if errors:
        return False
    checks = report.get("checks")
    if not isinstance(checks, dict):
        return False
    return all(checks.get(key) is True for key in REQUIRED_CHECKS)


def _slider_state(page) -> dict:
    return page.evaluate(
        """() => {
            const s = document.querySelector('.thinking-slider');
            const input = document.getElementById('effortRange');
            if (!s || !input) return null;
            const cs = getComputedStyle(s);
            const stops = [...document.querySelectorAll('.thinking-stops em')].map(e => e.textContent);
            return {
                label: document.getElementById('effortLabel')?.textContent ?? null,
                ariaValueText: input.getAttribute('aria-valuetext'),
                value: input.value,
                min: input.min,
                max: input.max,
                effort: s.getAttribute('data-effort'),
                isUltra: s.classList.contains('is-ultra'),
                stops,
                cssVars: {
                    progress: cs.getPropertyValue('--progress').trim(),
                    particleDuration: cs.getPropertyValue('--particle-duration').trim(),
                    nebulaHue: cs.getPropertyValue('--nebula-hue').trim(),
                    meteorDuration: cs.getPropertyValue('--meteor-duration').trim(),
                    meteorStrength: cs.getPropertyValue('--meteor-strength').trim(),
                    particleStrength: cs.getPropertyValue('--particle-strength').trim(),
                },
            };
        }"""
    )


def _drag_slider(page, direction: str) -> str:
    """Drag the thinking slider to an extreme; fall back to Home/End keys."""
    box = page.locator("#effortRange").bounding_box()
    if not box:
        raise RuntimeError("effortRange has no box")
    y = box["y"] + box["height"] / 2
    center = box["x"] + box["width"] / 2
    target = max(1, box["x"] - 24) if direction == "min" else min(DESKTOP["width"] - 2, box["x"] + box["width"] + 24)
    page.mouse.move(center, y)
    page.mouse.down()
    page.mouse.move(target, y, steps=16)
    page.mouse.up()
    page.wait_for_timeout(250)
    return "drag"


def _ensure_extreme(page, direction: str) -> str:
    """Drag, then verify; keyboard is a documented fallback, not the default path."""
    method = _drag_slider(page, direction)
    state = _slider_state(page)
    expected_last = bool(state and state["ariaValueText"] in {"Low", "Ultra"})
    got = state and state["ariaValueText"] == ("Low" if direction == "min" else "Ultra")
    if not got:
        # Drag did not settle (headless pointer quirks): use the same key path a user has.
        page.focus("#effortRange")
        page.keyboard.press("Home" if direction == "min" else "End")
        page.wait_for_timeout(200)
        method = "drag+key"
    elif not expected_last:
        method = "drag"
    return method


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8795")
    parser.add_argument("--out", type=Path, default=Path("../docs/ui-review"))
    parser.add_argument(
        "--no-fail", action="store_true",
        help="always exit 0 after writing the report (screenshots only)",
    )
    args = parser.parse_args()
    if sync_playwright is None:
        print("ui_screenshots: Playwright is not installed; "
              "run `python3 -m playwright install chromium` first", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    warnings: list[str] = []
    wslog: dict = {"opened": [], "closed": []}
    report: dict = {
        "base": args.base,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "shots": [],
        "styles": {},
        "layout": {},
        "picker": {"states": {}, "errors": [], "method": {}},
        "websockets": wslog,
        "console_errors": errors,
        "console_warnings": warnings,
    }

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        report["browser"] = {
            "version": browser.version,
            "user_agent": "",
        }
        desktop = browser.new_context(
            viewport=DESKTOP, device_scale_factor=1, locale="zh-CN"
        )
        page = desktop.new_page()
        report["browser"]["user_agent"] = page.evaluate("navigator.userAgent")
        _check_console(page, "desktop", errors, warnings)
        _track_ws(page, wslog)

        page.goto(args.base, wait_until="networkidle")
        report["onboarding"] = _dismiss_onboarding(page)
        _wait_ready(page)
        report["checks"] = {"onboarding_dismissed": page.evaluate(
            "document.getElementById('onboarding').hidden === true"
        )}

        page.screenshot(path=str(args.out / "desktop-home.png"))
        report["shots"].append(
            {"file": "desktop-home.png", "viewport": "1280x800", "state": "home / new chat"}
        )

        # One real turn (mock replies) to measure the conversation and answer type.
        page.fill("#prompt", "你好")
        page.keyboard.press("Enter")
        page.wait_for_function(
            """() => {
                const answers = [...document.querySelectorAll('.answer')];
                return answers.length > 0 &&
                    (answers[answers.length - 1].innerText || '').trim().length > 0;
            }""",
            timeout=25000,
        )
        page.wait_for_timeout(700)
        page.screenshot(path=str(args.out / "desktop-chat.png"))
        report["shots"].append(
            {"file": "desktop-chat.png", "viewport": "1280x800", "state": "after sending 你好 (mock reply)"}
        )
        report["measurements"] = {"desktop": _measure(page)}

        # Model picker: initial, slider min, slider max.
        picker_errors_before = len(errors)
        page.click("#modelControl")
        page.wait_for_selector(".model-picker", timeout=10000)
        page.wait_for_timeout(300)
        report["picker"]["states"]["initial"] = _slider_state(page)
        page.screenshot(path=str(args.out / "desktop-picker.png"))
        report["shots"].append(
            {"file": "desktop-picker.png", "viewport": "1280x800", "state": "model picker open"}
        )

        report["picker"]["method"]["min"] = _ensure_extreme(page, "min")
        report["picker"]["states"]["min"] = _slider_state(page)
        page.screenshot(path=str(args.out / "picker-min.png"))
        report["shots"].append(
            {"file": "picker-min.png", "viewport": "1280x800", "state": "picker, slider at lowest tier"}
        )

        report["picker"]["method"]["max"] = _ensure_extreme(page, "max")
        report["picker"]["states"]["max"] = _slider_state(page)
        page.screenshot(path=str(args.out / "picker-max.png"))
        report["shots"].append(
            {"file": "picker-max.png", "viewport": "1280x800", "state": "picker, slider at highest tier"}
        )
        report["picker"]["errors"] = errors[picker_errors_before:]
        report["checks"]["picker_extremes_ok"] = _picker_extremes_ok(
            report["picker"]["states"]
        )
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)

        # Settings is a full page opened from the sidebar footer (a `#settings`
        # reload lands before the app has settled, so click like a user).
        page.click(".side-footer [data-do='settings']")
        page.wait_for_selector("#settingsPage:not([hidden]) .settings-layout", timeout=10000)
        page.wait_for_timeout(500)
        page.screenshot(path=str(args.out / "desktop-settings.png"))
        report["shots"].append(
            {"file": "desktop-settings.png", "viewport": "1280x800", "state": "settings page (基础 tab)"}
        )
        report["measurements"]["settings"] = _measure(page)

        mobile = browser.new_context(
            viewport=MOBILE, device_scale_factor=2, locale="zh-CN", is_mobile=True, has_touch=True
        )
        mp = mobile.new_page()
        _check_console(mp, "mobile", errors, warnings)
        _track_ws(mp, wslog)
        mp.goto(args.base, wait_until="networkidle")
        report["onboarding_mobile"] = _dismiss_onboarding(mp)
        _wait_ready(mp)
        mp.screenshot(path=str(args.out / "mobile-home.png"))
        report["shots"].append(
            {"file": "mobile-home.png", "viewport": "390x844@2x", "state": "mobile home"}
        )
        report["measurements"]["mobile"] = _measure(mp)


        dark = browser.new_context(
            viewport=DESKTOP, color_scheme="dark", locale="zh-CN"
        )
        dp = dark.new_page()
        _check_console(dp, "dark", errors, warnings)
        _track_ws(dp, wslog)
        dp.goto(args.base, wait_until="networkidle")
        report["onboarding_dark"] = _dismiss_onboarding(dp)
        _wait_ready(dp)
        dp.screenshot(path=str(args.out / "dark-home.png"))
        report["shots"].append(
            {"file": "dark-home.png", "viewport": "1280x800", "state": "dark theme home"}
        )
        dp.fill("#prompt", "深色测试")
        dp.keyboard.press("Enter")
        dp.wait_for_function(
            """() => {
                const answers = [...document.querySelectorAll('.answer')];
                return answers.length > 0 &&
                    (answers[answers.length - 1].innerText || '').trim().length > 0;
            }""",
            timeout=25000,
        )
        dp.wait_for_timeout(700)
        dp.screenshot(path=str(args.out / "dark-chat.png"))
        report["shots"].append(
            {"file": "dark-chat.png", "viewport": "1280x800", "state": "dark theme chat"}
        )
        report["measurements"]["dark"] = _measure(dp)
        browser.close()

    report["checks"]["ws_connected"] = bool(wslog["opened"])
    report["checks"]["console_errors_empty"] = not errors
    report["console_errors"] = errors
    ok = _report_ok(report, errors)
    report["ok"] = ok
    (args.out / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(
        {
            "ok": ok,
            "shots": [shot["file"] for shot in report["shots"]],
            "console_errors": errors,
            "picker": report["picker"],
            "checks": report["checks"],
        },
        ensure_ascii=False,
        indent=2,
    ))
    if not ok and not args.no_fail:
        failed = [key for key in REQUIRED_CHECKS if report["checks"].get(key) is not True]
        print(
            "ui_screenshots: FAILED checks=" + ",".join(failed)
            + (f" console_errors={len(errors)}" if errors else ""),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
