"""2026 Christmas easter egg contracts.

The seasonal greeting, homepage tree/gift and Xiaolan Santa hats may only
activate on 2026-12-24 and 2026-12-25 in the user's local timezone. App icon
artwork stays unchanged.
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


def test_christmas_easter_eggs_are_wired_to_the_2026_gate_and_icons_stay_plain():
    holiday = _read("dist/holiday.js")
    assert "const CHRISTMAS_YEAR = 2026;" in holiday
    assert "const CHRISTMAS_MONTH = 11;" in holiday
    assert "const CHRISTMAS_DAYS = [24, 25];" in holiday

    index = _read("dist/index.html")
    assert 'src="holiday.js?v=20261229a"' in index
    assert index.index("holiday.js") < index.index("greeting.js") < index.index("xiaolan-ui.js")
    assert 'class="home-holiday"' in index
    assert 'class="home-holiday-tree"' in index and 'class="home-holiday-gift"' in index

    home_css = _read("dist/zd-home-shell.css")
    assert "html[data-budian-holiday=\"christmas\"] #app.home-mode #home .home-intro .home-holiday" in home_css
    assert "@keyframes zd-home-holiday-star" in home_css
    assert "animation: zd-home-holiday-star" in home_css
    assert "animation: none;" in home_css

    greeting = _read("dist/greeting.js")
    for copy in (
        "平安夜快乐 ٩(ˊᗜˋ*)و🎄🎁",
        "圣诞快乐呀 (｡･ω･)ﾉ🔔",
        "Christmas Eve ٩(ˊᗜˋ*)و🎄🎁",
        "Merry Christmas (｡･ω･)ﾉ🔔",
    ):
        assert copy in greeting
    assert "greeting-christmas" in greeting

    ui = _read("dist/assets/xiaolan-ui.js")
    assert 'class="xiaolan-santa-hat"' in ui
    assert "syncHolidayHats" in ui and "data-budian-holiday" in ui

    pet_page = _read("dist/xiaolan/index.html")
    assert '<script src="../holiday.js?v=20261229a"></script>' in pet_page
    assert 'class="pet-santa-hat"' in pet_page
    assert ".mini-santa-hat" in pet_page
    assert "html[data-budian-holiday=\"christmas\"] .pet-santa-hat" in pet_page

    pet_js = _read("dist/xiaolan/pet.js")
    assert 'class="mini-santa-hat"' in pet_js
    assert "v=20261229a" in _read("dist/xiaolan.js")

    splash = _read("dist/desktop-splash.html")
    assert '<script src="holiday.js?v=20261229a"></script>' in splash
    assert '<script src="assets/xiaolan-ui.js?v=20261229a"></script>' in splash

    for source in (ui, pet_page, pet_js):
        assert "M71 32 C76 13 92 5 111 7" in source

    assert "santa" not in _read("dist/assets/xiaolan.svg").lower()
    assert "xiaolan-santa-hat" not in _read("src-tauri/icons/gen_icons.py")


def test_christmas_2026_gate_and_welcome_copy_use_local_dates():
    holiday_path = json.dumps(str(DIST / "holiday.js"))
    greeting_path = json.dumps(str(DIST / "greeting.js"))
    script = f"""
const fs = require("fs");
const vm = require("vm");
const holidaySource = fs.readFileSync({holiday_path}, "utf8");
const greetingSource = fs.readFileSync({greeting_path}, "utf8");

class FixedDate extends Date {{
  constructor(...args) {{
    if (args.length === 0) super(2026, 11, 23, 12, 0, 0);
    else super(...args);
  }}
  static now() {{ return new Date(2026, 11, 23, 12, 0, 0).getTime(); }}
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
  dispatchEvent(event) {{ events.push(event && event.type); return true; }}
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
    eveStart: budianHoliday.isChristmas(new Date(2026, 11, 24, 0, 0, 0)),
    dayEnd: budianHoliday.isChristmas(new Date(2026, 11, 25, 23, 59, 59)),
    before: budianHoliday.isChristmas(new Date(2026, 11, 23, 23, 59, 59)),
    after: budianHoliday.isChristmas(new Date(2026, 11, 26, 0, 0, 0)),
    lastYear: budianHoliday.isChristmas(new Date(2025, 11, 24, 12)),
    nextYear: budianHoliday.isChristmas(new Date(2027, 11, 24, 12)),
    wrongMonth: budianHoliday.isChristmas(new Date(2026, 10, 24, 12)),
    invalid: budianHoliday.isChristmas(new Date(NaN))
  }};
  const greet = {{
    zhEve: greetingForTime(new Date(2026, 11, 24, 10), 0.5),
    zhDay: greetingForTime(new Date(2026, 11, 25, 10), 0.5)
  }};
  document.documentElement.lang = "en";
  greet.enEve = greetingForTime(new Date(2026, 11, 24, 10), 0.5);
  greet.enDay = greetingForTime(new Date(2026, 11, 25, 10), 0.5);
  document.documentElement.lang = "zh-CN";
  greet.before = greetingForTime(new Date(2026, 11, 23, 10), 0.5);
  greet.nextYear = greetingForTime(new Date(2027, 11, 24, 10), 0.5);
  const beforeAttr = document.documentElement.getAttribute("data-budian-holiday");
  const syncOn = budianHoliday.sync(new Date(2026, 11, 24, 12));
  const attrOn = document.documentElement.getAttribute("data-budian-holiday");
  const syncOff = budianHoliday.sync(new Date(2026, 11, 26, 12));
  const attrOff = document.documentElement.getAttribute("data-budian-holiday");
  return {{holidays, greet, beforeAttr, syncOn, attrOn, syncOff, attrOff}};
}})()
`, context);
result.events = events;
console.log("__RESULT__" + JSON.stringify(result));
"""
    data = _node_script(script)

    assert data["holidays"] == {
        "eveStart": True,
        "dayEnd": True,
        "before": False,
        "after": False,
        "lastYear": False,
        "nextYear": False,
        "wrongMonth": False,
        "invalid": False,
    }
    assert data["greet"] == {
        "zhEve": "平安夜快乐 ٩(ˊᗜˋ*)و🎄🎁",
        "zhDay": "圣诞快乐呀 (｡･ω･)ﾉ🔔",
        "enEve": "Christmas Eve ٩(ˊᗜˋ*)و🎄🎁",
        "enDay": "Merry Christmas (｡･ω･)ﾉ🔔",
        "before": "今天要构建些什么呢？",
        "nextYear": "今天要构建些什么呢？",
    }
    assert data["beforeAttr"] is None
    assert data["syncOn"] is True and data["attrOn"] == "christmas"
    assert data["syncOff"] is False and data["attrOff"] is None
    assert data["events"] == ["budian:holiday", "budian:holiday"]


def test_release_history_retains_the_christmas_easter_eggs():
    # Historical release notes live in the external history file; README keeps
    # only the current release. Verify both languages retain the Christmas note.
    history = _read("历史更新日志.md")
    assert "### 1.3.1-1223" in history
    assert "- 加了一些小彩蛋，预祝圣诞快乐" in history
    assert "Merry Christmas in advance" in history
    assert "修复 95 个已知问题，优化用户体验。🎄❤️" in history
    assert "Fixed 95 known issues and improved the user experience. 🎄❤️" in history
    # README keeps only the current release (1.3.3-1229).
    assert "### 1.3.3-1229" in _read("README.md")
    assert "### 1.3.3-1229" in _read("README.en.md")
