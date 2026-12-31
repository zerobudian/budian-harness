"""2027 New Year easter egg contracts.

The New Year greeting, fireworks art and Xiaolan crown may only activate on
2026-12-31 and 2027-01-01 in the user's local timezone. App icon artwork stays
unchanged.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _node_script(script: str, timeout: int = 45) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, "-e", "(async()=>{\n" + script + "\n})().catch(err=>{console.error(err);process.exit(1);});"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    lines = [line for line in completed.stdout.splitlines() if line.startswith("__RESULT__")]
    assert lines, completed.stdout + completed.stderr
    return json.loads(lines[-1][len("__RESULT__") :])


def test_newyear_easter_egg_wiring_and_plain_app_icon():
    holiday = _read("dist/holiday.js")
    for marker in (
        "const NEW_YEAR_EVE_YEAR = 2026;",
        "const NEW_YEAR_EVE_MONTH = 11;",
        "const NEW_YEAR_EVE_DAY = 31;",
        "const NEW_YEAR_DAY_YEAR = 2027;",
        "const NEW_YEAR_DAY_MONTH = 0;",
        "const NEW_YEAR_DAY_DAY = 1;",
        "function isNewYear",
    ):
        assert marker in holiday, marker

    index = _read("dist/index.html")
    assert "home-holiday-art-newyear" in index
    assert 'class="home-holiday-spark"' in index
    assert ">2027</text>" in index
    assert index.index("holiday.js") < index.index("greeting.js") < index.index("xiaolan-ui.js")

    home_css = _read("dist/zd-home-shell.css")
    assert 'html[data-budian-holiday="newyear"] #app.home-mode #home .home-intro .home-holiday' in home_css
    assert "html[data-budian-holiday=\"newyear\"] #app.home-mode #home .home-intro .home-holiday-art-newyear" in home_css
    assert "@keyframes zd-home-holiday-spark" in home_css
    assert "animation: zd-home-holiday-spark" in home_css
    assert "home-holiday-spark" in home_css.split("@media (prefers-reduced-motion: reduce)")[1]

    greeting = _read("dist/greeting.js")
    for copy in (
        "跨年快乐呀 (｡･ω･)ﾉ🎆",
        "元旦快乐呀 (｡･ω･)ﾉ✨",
        "New Year's Eve (｡･ω･)ﾉ🎆",
        "Happy New Year (｡･ω･)ﾉ✨",
    ):
        assert copy in greeting
    assert "GREETING_NEW_YEAR" in greeting and "greeting-newyear" in greeting

    ui = _read("dist/assets/xiaolan-ui.js")
    assert 'class="xiaolan-newyear-crown"' in ui
    assert 'value === "newyear"' in ui

    pet_page = _read("dist/xiaolan/index.html")
    assert 'class="pet-newyear-crown"' in pet_page
    assert "html[data-budian-holiday=\"newyear\"] .pet-newyear-crown" in pet_page
    assert ".mini-newyear-crown" in pet_page

    pet_js = _read("dist/xiaolan/pet.js")
    assert 'class="mini-newyear-crown"' in pet_js

    for source in (ui, pet_page, pet_js):
        assert "M69 34 L63 8 L85 22 L95 3 L105 22 L127 8 L121 34 Z" in source
        # Christmas accessory must remain present in the same bundle.
        assert "M71 32 C76 13 92 5 111 7" in source

    assert "crown" not in _read("dist/assets/xiaolan.svg").lower()
    assert "newyear-crown" not in _read("src-tauri/icons/gen_icons.py")


def test_newyear_2027_gate_and_greeting_use_local_dates():
    holiday_path = json.dumps(str(DIST / "holiday.js"))
    greeting_path = json.dumps(str(DIST / "greeting.js"))
    script = f"""
const fs = require("fs");
const vm = require("vm");
const holidaySource = fs.readFileSync({holiday_path}, "utf8");
const greetingSource = fs.readFileSync({greeting_path}, "utf8");

class FixedDate extends Date {{
  constructor(...args) {{
    if (args.length === 0) super(2026, 11, 30, 12, 0, 0);
    else super(...args);
  }}
  static now() {{ return new Date(2026, 11, 30, 12, 0, 0).getTime(); }}
}}

const attrs = new Map();
const events = [];
const document = {{
  documentElement: {{
    lang: "zh-CN",
    getAttribute(name) {{ return attrs.has(name) ? attrs.get(name) : null; }},
    setAttribute(name, value) {{ attrs.set(name, String(value)); }},
    removeAttribute(name) {{ attrs.delete(name); }}
  }},
  getElementById() {{ return null; }},
  addEventListener() {{}},
  dispatchEvent(event) {{ events.push({{type: event && event.type, detail: event && event.detail}}); return true; }}
}};
const sandbox = {{
  document,
  console,
  Date: FixedDate,
  CustomEvent: class {{
    constructor(type, init) {{ this.type = type; this.detail = init && init.detail; }}
  }},
  setInterval() {{ return 0; }},
  addEventListener() {{}}
}};
sandbox.window = sandbox;
const context = vm.createContext(sandbox);
vm.runInContext(holidaySource, context, {{filename: "holiday.js"}});
vm.runInContext(greetingSource, context, {{filename: "greeting.js"}});

const result = vm.runInContext(`
(() => {{
  const holidays = {{
    eveStart: budianHoliday.isNewYear(new Date(2026, 11, 31, 0, 0, 0)),
    eveEnd: budianHoliday.isNewYear(new Date(2026, 11, 31, 23, 59, 59)),
    dayStart: budianHoliday.isNewYear(new Date(2027, 0, 1, 0, 0, 0)),
    dayEnd: budianHoliday.isNewYear(new Date(2027, 0, 1, 23, 59, 59)),
    before: budianHoliday.isNewYear(new Date(2026, 11, 30, 23, 59, 59)),
    after: budianHoliday.isNewYear(new Date(2027, 0, 2, 0, 0, 0)),
    nextEve: budianHoliday.isNewYear(new Date(2027, 11, 31, 12)),
    wrongMonth: budianHoliday.isNewYear(new Date(2026, 10, 30, 12)),
    invalid: budianHoliday.isNewYear(new Date(NaN))
  }};
  const greet = {{
    zhEve: greetingForTime(new Date(2026, 11, 31, 10), 0.5),
    zhDay: greetingForTime(new Date(2027, 0, 1, 10), 0.5)
  }};
  document.documentElement.lang = "en";
  greet.enEve = greetingForTime(new Date(2026, 11, 31, 10), 0.5);
  greet.enDay = greetingForTime(new Date(2027, 0, 1, 10), 0.5);
  document.documentElement.lang = "zh-CN";
  greet.before = greetingForTime(new Date(2026, 11, 30, 10), 0.5);
  greet.after = greetingForTime(new Date(2027, 0, 2, 10), 0.5);
  const beforeAttr = document.documentElement.getAttribute("data-budian-holiday");
  const syncOn = budianHoliday.sync(new Date(2026, 11, 31, 12));
  const attrOn = document.documentElement.getAttribute("data-budian-holiday");
  const activeOn = budianHoliday.active();
  const christmasSync = budianHoliday.sync(new Date(2026, 11, 25, 12));
  const christmasAttr = document.documentElement.getAttribute("data-budian-holiday");
  const syncOff = budianHoliday.sync(new Date(2027, 0, 2, 12));
  const attrOff = document.documentElement.getAttribute("data-budian-holiday");
  const activeOff = budianHoliday.active();
  return {{
    holidays, greet, beforeAttr, syncOn, attrOn, activeOn,
    christmasSync, christmasAttr, syncOff, attrOff, activeOff
  }};
}})()
`, context);
result.events = events;
console.log("__RESULT__" + JSON.stringify(result));
"""
    data = _node_script(script)

    assert data["holidays"] == {
        "eveStart": True,
        "eveEnd": True,
        "dayStart": True,
        "dayEnd": True,
        "before": False,
        "after": False,
        "nextEve": False,
        "wrongMonth": False,
        "invalid": False,
    }
    assert data["greet"] == {
        "zhEve": "跨年快乐呀 (｡･ω･)ﾉ🎆",
        "zhDay": "元旦快乐呀 (｡･ω･)ﾉ✨",
        "enEve": "New Year's Eve (｡･ω･)ﾉ🎆",
        "enDay": "Happy New Year (｡･ω･)ﾉ✨",
        "before": "今天要构建些什么呢？",
        "after": "今天要构建些什么呢？",
    }
    assert data["beforeAttr"] is None
    assert data["syncOn"] is True and data["attrOn"] == "newyear" and data["activeOn"] is True
    assert data["christmasSync"] is True and data["christmasAttr"] == "christmas"
    assert data["syncOff"] is False and data["attrOff"] is None and data["activeOff"] is False
    assert [event["type"] for event in data["events"]] == ["budian:holiday"] * 3
    assert [event["detail"]["holiday"] for event in data["events"]] == ["newyear", "christmas", None]


def test_xiaolan_ui_sync_matches_current_version_without_remount_loop():
    ui_path = json.dumps(str(DIST / "assets" / "xiaolan-ui.js"))
    script = f"""
const fs = require("fs");
const vm = require("vm");
const source = fs.readFileSync({ui_path}, "utf8");

let mounts = 0;
let observerCb = null;
const eyes = {{
  transform: "",
  setAttribute(name, value) {{ if (name === "transform") this.transform = value; }}
}};
const svg = {{
  querySelector(sel) {{ return sel === ".xiaolan-eyes" ? eyes : null; }},
  querySelectorAll() {{ return []; }},
  addEventListener() {{}},
  getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 100, height: 100 }}; }},
  setPointerCapture() {{}}
}};
const host = {{
  isConnected: true,
  dataset: {{}},
  classList: {{ add() {{}} }},
  get firstElementChild() {{ return svg; }},
  querySelectorAll() {{ return []; }},
  set innerHTML(val) {{
    mounts += 1;
    // Simulate MutationObserver firing after innerHTML replacement.
    if (mounts < 10 && observerCb) observerCb();
  }}
}};

const document = {{
  documentElement: {{
    getAttribute(name) {{ return name === "data-budian-holiday" ? "newyear" : null; }}
  }},
  head: {{ appendChild() {{}} }},
  body: {{}},
  createElement() {{ return {{ setAttribute() {{}}, rel: "", href: "" }}; }},
  querySelector() {{ return null; }},
  querySelectorAll(sel) {{
    const match = sel.match(/data-xiaolan-version='([^']+)'/);
    if (!match) return [];
    return host.dataset.xiaolanVersion === match[1] ? [] : [host];
  }},
  addEventListener() {{}}
}};
let rafCb = null;
const sandbox = {{
  document,
  console,
  performance: {{ now: () => 0 }},
  matchMedia: () => ({{ matches: false }}),
  requestAnimationFrame(cb) {{ rafCb = cb; return 1; }},
  MutationObserver: class {{
    constructor(cb) {{ observerCb = cb; }}
    observe() {{}}
  }}
}};
sandbox.window = sandbox;
vm.runInNewContext(source, sandbox, {{ filename: "xiaolan-ui.js" }});

// Trigger observer manually as if an unrelated DOM mutation occurred.
if (observerCb) observerCb();
console.log("__RESULT__" + JSON.stringify({{
  mounts,
  version: host.dataset.xiaolanVersion,
  hasRaf: Boolean(rafCb)
}}));
"""
    data = _node_script(script)
    assert data["mounts"] == 1
    assert data["version"] == "1.3"
    assert data["hasRaf"] is True
