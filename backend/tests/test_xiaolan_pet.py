"""Xiaolan desktop pet: snapshot endpoint, product page contract, host behavior."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
TAURI = ROOT / "src-tauri"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _node(script: str, *args: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, "-e", script, *args], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_pet_state_snapshot_aggregates_current_session(client, monkeypatch):
    session = client.post("/api/sessions", json={"title": "pet"}).json()
    sid = session["id"]
    base = client.get(f"/api/sessions/{sid}/pet-state")
    assert base.status_code == 200
    assert base.json() == {
        "session_id": sid,
        "state": "idle",
        "active_run_id": None,
        "pending_approvals": 0,
        "pending_questions": 0,
        "agents": 0,
        "background": 0,
    }
    assert client.get("/api/sessions/missing/pet-state").status_code == 404

    runtime = client.app.state.runtime
    store = client.app.state.store
    monkeypatch.setattr(store, "active_run", lambda session_id: {"id": "run-live"})
    monkeypatch.setattr(
        runtime, "agent_overview", lambda session_id: {"agents": [{"agent_id": "a"}], "background": [{"id": "b"}]}
    )
    thinking = client.get(f"/api/sessions/{sid}/pet-state").json()
    assert thinking["state"] == "thinking"
    assert thinking["active_run_id"] == "run-live"
    assert thinking["agents"] == 1
    assert thinking["background"] == 1

    monkeypatch.setattr(runtime.permissions, "pending", lambda session_id=None: [{"approval_id": "ap"}])
    monkeypatch.setattr(runtime.questions, "pending", lambda session_id=None: [{"question_id": "q"}, {"question_id": "q2"}])
    asking = client.get(f"/api/sessions/{sid}/pet-state").json()
    assert asking["state"] == "ask"
    assert asking["pending_approvals"] == 1
    assert asking["pending_questions"] == 2


def test_product_pet_page_and_settings_contract():
    index = _read(DIST / "index.html")
    page = _read(DIST / "xiaolan" / "index.html")
    settings = _read(DIST / "settings-page.js")
    host = _read(DIST / "xiaolan.js")
    pet_script = _read(DIST / "xiaolan" / "pet.js")
    bridge = _read(DIST / "api-bridge.js")
    css = _read(DIST / "model-picker.css")
    feedback = _read(DIST / "feedback.css")

    assert 'src="xiaolan.js' in index
    assert "xiaolan.js" in index and "settings-page.js" in index
    assert index.index("xiaolan.js") < index.index("settings-page.js")
    assert "budian.xiaolanPet.v1" in host
    assert "budian.xiaolanPet.v1" in settings
    assert "budian.xiaolanPet.v1" in pet_script
    assert "enabled: false" in host  # default off
    assert "xiaoLan" not in page and "xiaoLan" not in host
    assert 'min="48"' in settings and 'max="72"' in settings
    assert "size:[48,52,56,60,64,68,72]" in settings
    assert "48, 72" in host and "48, 72" in pet_script
    assert 'data-size="48"' in page and 'data-size="64"' in page and 'data-size="72"' in page
    assert "--s:48px" in page
    assert "budian:active-session" in host and "document.addEventListener" in host
    assert "notifyActiveSessionChange" in bridge
    assert "say(LABELS[name])" in pet_script

    for text in ("外观", "小蓝桌宠", "小蓝桌宠设置", "大小", "气泡", "减少动态", "自动休息", "重置位置", "恢复默认值"):
        assert text in settings
    for english in ("Appearance", "Xiaolan desktop pet", "Xiaolan desktop pet settings"):
        assert english in settings
    assert "xiaolanAppearanceMarkup()" in settings
    assert "role=\"switch\"" in settings and "aria-checked" in settings
    assert "data-do=\"toggle-xiaolan\"" in settings
    assert "xiaolan-reset-position" in settings and "xiaolan-reset-defaults" in settings
    assert "不会改变桌宠开关" in settings
    assert "显示小蓝；桌面版为原生桌宠，网页版在页面内显示并可拖动位置；关闭后隐藏。" in settings
    assert "Shows Xiaolan; the desktop app uses the native pet" in settings
    for stale in ("小蓝桌宠需要桌面版", "纯浏览器中开关不可用", "当前浏览器中只保存外观参数", "在桌面上显示小蓝"):
        assert stale not in settings
    assert "keydown" not in settings  # Esc handled by native dialog; no duplicate global hijack
    assert "event.target===dlg" in settings and "trigger.focus()" in settings
    assert "xiaolan-field" in css and ".xiaolan-switch" in css
    assert "dialog#dialog:has(.xiaolan-settings-form)" in feedback and "margin: auto" in feedback
    assert "max-width:560px" in css and "@media" in css
    assert "xiaolanHostEvent" in bridge and "xiaolanHostReplayEnd" in bridge
    assert bridge.index("xiaolanHostEvent") > bridge.index("function handleEvent")
    assert "WEB_PET_PAGE" in host and "openWebPet" in host
    assert "xiaolan:web-drag" in host and "xiaolan:web-reset-position" in host
    assert '<script src="shell.js' in page and '<script src="pet.js' in page
    assert "<script>" not in page  # CSP script-src 'self' 下不能有内联脚本
    for token in ("WEB_EMBED", "HOSTED_MODE", "xiaolan:web-drag", "xiaolan:web-drag-end", "xiaolan:web-size", "xiaolan:web-reset-position"):
        assert token in pet_script

    # Product page never exposes demo console/desktop/buttons.
    for bad in ("演示控制台", "独立窗口", "控制台", "demo", "topbar", "dock", "wallpaper", "panel-head", "reopen", "popout", "ctxHidePanel", "eventPopout", "eventDispatch", "green"):
        assert bad not in page
    assert 'id="petStage"' in page and 'id="ctxMenu"' in page
    assert 'shell=1' in _read(TAURI / "src" / "lib.rs")
    assert 'src="xiaolan/index.html"' not in _read(TAURI / "src" / "lib.rs")


def test_pet_page_can_only_be_framed_same_origin(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=True,
        ui_dir=DIST,
        retry_attempts=1,
        retry_delay=0,
    )
    with TestClient(create_app(settings, provider=MockProvider())) as client:
        pet = client.get("/xiaolan/index.html")
        assert pet.status_code == 200
        pet_csp = pet.headers["content-security-policy"]
        assert "frame-ancestors 'self'" in pet_csp
        assert "frame-ancestors 'none'" not in pet_csp
        assert "script-src 'self'" in pet_csp
        assert pet.headers["x-frame-options"] == "SAMEORIGIN"

        # 主页面与 API 仍禁止任何框架嵌入，避免放宽全局点击劫持防护。
        index = client.get("/")
        assert index.status_code == 200
        assert "frame-ancestors 'none'" in index.headers["content-security-policy"]
        assert index.headers["x-frame-options"] == "DENY"
        health = client.get("/api/health")
        assert health.headers["x-frame-options"] == "DENY"


def test_tauri_window_and_permissions_contract():
    lib = _read(TAURI / "src" / "lib.rs")
    conf = json.loads(_read(TAURI / "tauri.conf.json"))
    caps = json.loads(_read(TAURI / "capabilities" / "default.json"))
    assert [w["label"] for w in conf["app"]["windows"]] == ["main"]  # no startup flash
    assert '"xiaolan"' in lib or "PET_LABEL" in lib
    for token in (
        "decorations(false)",
        "transparent(true)",
        "always_on_top(true)",
        "skip_taskbar(true)",
        "resizable(false)",
        "shadow(false)",
        "visible(false)",
        "xiaolan_open",
        "xiaolan_close",
        "xiaolan_set_size",
        "xiaolan_reset_position",
        "xiaolan_position",
        "xiaolan_drag_start",
        "invoke_handler",
    ):
        assert token in lib
    assert "xiaolan" in caps["windows"] and "main" in caps["windows"]
    assert caps["remote"]["urls"] == ["http://127.0.0.1:8787/*", "http://localhost:8787/*"]
    # 内嵌 Web UI / 桌宠窗口来自远程源（127.0.0.1:8787），自定义命令需在 app manifest
    # 声明并由 capability 授予 allow-* 权限，否则被 IPC 以 "not allowed by ACL" 拒绝。
    assert caps["permissions"][0] == "core:default"
    for permission in (
        "allow-open-external-url",
        "allow-pick-folder",
        "allow-xiaolan-open",
        "allow-xiaolan-close",
        "allow-xiaolan-set-size",
        "allow-xiaolan-reset-position",
        "allow-xiaolan-position",
        "allow-xiaolan-drag-start",
    ):
        assert permission in caps["permissions"]


HOST_BEHAVIOR = r"""
const fs = require('fs');
const vm = require('vm');
const path = process.argv[1];
const source = fs.readFileSync(path, 'utf8');

function makeEnv(options) {
  const store = new Map();
  if (options.stored) {
    for (const [key, value] of Object.entries(options.stored)) {
      store.set(key, typeof value === 'string' ? value : JSON.stringify(value));
    }
  }
  const messages = [];
  const invoked = [];
  const listeners = {};
  function makeElement(tag) {
    const el = {
      tagName: String(tag).toUpperCase(), id: '', className: '', style: {}, attributes: {},
      children: [], parentNode: null, contentWindow: tag === 'iframe' ? {} : undefined,
      setAttribute(name, value) { el.attributes[name] = String(value); },
      appendChild(child) { child.parentNode = el; el.children.push(child); return child; },
      removeChild(child) {
        const index = el.children.indexOf(child);
        if (index >= 0) el.children.splice(index, 1);
        child.parentNode = null;
        return child;
      },
      addEventListener() {},
      remove() { if (el.parentNode) el.parentNode.removeChild(el); }
    };
    return el;
  }
  const body = makeElement('body');
  const env = {};
  env.window = env;
  env.innerWidth = 1280;
  env.innerHeight = 800;
  env.location = { origin: 'http://localhost' };
  env.document = {
    readyState: 'complete', body,
    createElement: (tag) => makeElement(tag),
    addEventListener() {}, querySelector() { return null; }
  };
  env.localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key)
  };
  env.__TAURI_INTERNALS__ = options.desktop ? {
    invoke: (cmd, args) => {
      invoked.push([cmd, args]);
      if (cmd === 'xiaolan_reset_position') return Promise.resolve([900, 600]);
      if (cmd === 'xiaolan_position') return Promise.resolve([10, 20]);
      return Promise.resolve(null);
    }
  } : undefined;
  env.BroadcastChannel = class {
    constructor(name) { this.name = name; }
    addEventListener() {}
    postMessage(data) { messages.push(data); }
  };
  env.fetch = async () => ({
    ok: true,
    json: async () => ({ state: 'idle', active_run_id: null, pending_approvals: 0, pending_questions: 0, agents: 0, background: 0 })
  });
  env.addEventListener = (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); };
  env.fire = (type, event) => { for (const fn of listeners[type] || []) fn(event); };
  env.setTimeout = setTimeout;
  env.clearTimeout = clearTimeout;
  vm.createContext(env);
  vm.runInContext(source, env);
  return { env, store, messages, invoked };
}

(async () => {
  const result = {};
  // Browser boot: enabled=true creates the in-page iframe on load and restores x/y.
  const browserBoot = makeEnv({
    desktop: false,
    stored: { 'budian.xiaolanPet.v1': { enabled: true, size: 96, x: 10, y: 20 } }
  });
  const bootWrap = browserBoot.env.document.body.children.find((el) => el.id === 'xiaolanWebPet') || null;
  const bootFrame = bootWrap && bootWrap.children.find((el) => el.tagName === 'IFRAME') || null;
  result.browserBoot = bootWrap ? {
    left: bootWrap.style.left, top: bootWrap.style.top,
    width: bootWrap.style.width, height: bootWrap.style.height,
    src: bootFrame ? bootFrame.src : null
  } : null;

  // Browser: the same switch opens a draggable, persistent in-page pet.
  const browser = makeEnv({ desktop: false });
  const browserHost = browser.env.xiaolanPetHost;
  const bstate = browserHost.setSettings({ enabled: true, size: 128 });
  const body = browser.env.document.body;
  const wrap = body.children.find((el) => el.id === 'xiaolanWebPet') || null;
  const frame = wrap && wrap.children.find((el) => el.tagName === 'IFRAME') || null;
  const initial = wrap ? {
    left: wrap.style.left, top: wrap.style.top,
    width: wrap.style.width, height: wrap.style.height,
    src: frame ? frame.src : null
  } : null;
  if (frame && wrap) {
    browser.env.fire('message', { source: frame.contentWindow, data: { type: 'xiaolan:web-drag', dx: -100, dy: -50 } });
    browser.env.fire('message', { source: frame.contentWindow, data: { type: 'xiaolan:web-drag-end' } });
    // 非当前 iframe 来源的消息必须忽略。
    browser.env.fire('message', { source: {}, data: { type: 'xiaolan:web-drag', dx: -1000, dy: -1000 } });
    browser.env.fire('message', { source: frame.contentWindow, data: { type: 'xiaolan:web-size', size: 64 } });
  }
  const afterMessages = browserHost.getSettings();
  const resized = wrap ? { left: wrap.style.left, top: wrap.style.top, width: wrap.style.width, height: wrap.style.height } : null;
  const resetPos = await browserHost.resetPosition();
  const afterReset = {
    settings: browserHost.getSettings(),
    left: wrap ? wrap.style.left : null, top: wrap ? wrap.style.top : null
  };
  browserHost.setSettings({ enabled: false });
  result.browser = {
    enabled: bstate.enabled, size: bstate.size, invoked: browser.invoked.length, desktop: browserHost.isDesktop(),
    initial, afterMessages, resized, resetPos, afterReset,
    removed: body.children.indexOf(wrap) === -1
  };

  // Desktop: defaults, open/size/settings/close and durability.
  const desktop = makeEnv({ desktop: true });
  const host = desktop.env.xiaolanPetHost;
  const before = host.getSettings();
  host.setSettings({ enabled: true });
  await Promise.resolve();
  host.setSettings({ size: 128 });
  await Promise.resolve();
  host.setSettings({ bubble: false, reduceMotion: true, sleepAfter: 0 });
  const settingsCommand = desktop.messages.map((m) => m.command).filter((c) => c && c.type === 'settings').pop();
  host.setSettings({ enabled: false });
  await Promise.resolve();
  result.desktop = {
    before,
    open: desktop.invoked.find((x) => x[0] === 'xiaolan_open') || null,
    size: desktop.invoked.filter((x) => x[0] === 'xiaolan_set_size').pop() || null,
    close: Boolean(desktop.invoked.find((x) => x[0] === 'xiaolan_close')),
    settings: settingsCommand ? settingsCommand.value : null,
    stored: JSON.parse(desktop.store.get('budian.xiaolanPet.v1'))
  };

  // Desktop boot with enabled=true restores the pet window automatically.
  const restoredStore = JSON.stringify({ enabled: true, size: 104, bubble: true, reduceMotion: null, sleepAfter: 180000, x: 50, y: 60 });
  const restored = makeEnv({ desktop: true, stored: { 'budian.xiaolanPet.v1': restoredStore } });
  await Promise.resolve();
  result.restored = {
    settings: restored.env.xiaolanPetHost.getSettings(),
    opened: restored.invoked.find((entry) => entry[0] === 'xiaolan_open') || null,
    closed: restored.invoked.some((entry) => entry[0] === 'xiaolan_close'),
  };

  // Event mapping and ask persistence.
  const events = makeEnv({ desktop: true });
  events.env.xiaolanPetHost.setSettings({ enabled: true });
  events.env.fire('budian:active-session', { detail: { id: 's1' } });
  events.messages.length = 0;
  events.env.xiaolanHostEvent('s1', { type: 'run.started', data: {} }, { replaying: false });
  events.env.xiaolanHostEvent('s1', { type: 'assistant.delta', data: {} }, { replaying: false });
  const m1 = events.messages.map((m) => m.command);
  const beforeAsk = events.messages.length;
  events.env.xiaolanHostEvent('s1', { type: 'question.asked', data: { question_id: 'q1' } }, { replaying: false });
  events.env.xiaolanHostEvent('s1', { type: 'assistant.delta', data: {} }, { replaying: false });
  const mAsk = events.messages.slice(beforeAsk).map((m) => m.command);
  events.env.xiaolanHostEvent('s1', { type: 'question.answered', data: { question_id: 'q1' } }, { replaying: false });
  events.env.xiaolanHostEvent('s1', { type: 'agent.spawned', data: {} }, { replaying: false });
  events.env.xiaolanHostEvent('s1', { type: 'agent.completed', data: {} }, { replaying: false });
  events.env.xiaolanHostEvent('s1', { type: 'run.completed', data: {} }, { replaying: false });
  const mEnd = events.messages.map((m) => m.command);
  result.events = { m1, mAsk, mEnd };

  // Replay never emits transient celebration; replay end sends one static snapshot.
  const replay = makeEnv({ desktop: true });
  replay.env.xiaolanPetHost.setSettings({ enabled: true });
  replay.env.fire('budian:active-session', { detail: { id: 's1' } });
  await Promise.resolve(); await Promise.resolve();
  replay.messages.length = 0;
  replay.env.xiaolanHostEvent('s1', { type: 'run.started', data: {} }, { replaying: true });
  replay.env.xiaolanHostEvent('s1', { type: 'question.asked', data: { question_id: 'q1' } }, { replaying: true });
  replay.env.xiaolanHostEvent('s1', { type: 'agent.spawned', data: {} }, { replaying: true });
  const replayDuring = replay.messages.map((m) => m.command);
  replay.env.xiaolanHostReplayEnd();
  await Promise.resolve();
  const replayAfter = replay.messages.map((m) => m.command);
  result.replay = { during: replayDuring, after: replayAfter };

  // Reset defaults keeps enabled unchanged; reset position writes returned physical coordinates.
  const defaults = makeEnv({ desktop: true });
  defaults.env.xiaolanPetHost.setSettings({ enabled: true, size: 128, bubble: false, reduceMotion: true, sleepAfter: 0 });
  const resetDefaults = defaults.env.xiaolanPetHost.resetDefaults();
  const pos = await defaults.env.xiaolanPetHost.resetPosition();
  result.defaults = { resetDefaults, pos, stored: JSON.parse(defaults.store.get('budian.xiaolanPet.v1')) };

  console.log(JSON.stringify(result));
})().catch((err) => { console.error(err); process.exit(1); });
"""


def test_xiaolan_host_behavior():
    data = _node(HOST_BEHAVIOR, str(DIST / "xiaolan.js"))

    assert data["browserBoot"] == {
        "left": "10px", "top": "20px", "width": "180px", "height": "166px",
        "src": "/xiaolan/index.html?web=1&v=20261224a&size=72",
    }

    browser = data["browser"]
    assert browser["desktop"] is False
    assert browser["enabled"] is True
    assert browser["size"] == 72  # 超出新上限 72 时夹回 72
    assert browser["invoked"] == 0
    assert browser["initial"] == {
        "left": "1076px", "top": "610px", "width": "180px", "height": "166px",
        "src": "/xiaolan/index.html?web=1&v=20261224a&size=72",
    }
    assert browser["afterMessages"]["enabled"] is True
    assert browser["afterMessages"]["size"] == 64
    assert browser["afterMessages"]["x"] == 976 and browser["afterMessages"]["y"] == 560
    assert browser["resized"] == {
        "left": "976px", "top": "560px", "width": "160px", "height": "147px",
    }
    assert browser["resetPos"] == [1096, 629]
    assert browser["afterReset"]["settings"]["x"] is None
    assert browser["afterReset"]["settings"]["y"] is None
    assert browser["afterReset"]["left"] == "1096px"
    assert browser["afterReset"]["top"] == "629px"
    assert browser["removed"] is True

    before = data["desktop"]["before"]
    assert before == {"enabled": False, "size": 48, "bubble": True, "reduceMotion": None, "sleepAfter": 180000, "x": None, "y": None}
    assert data["desktop"]["open"][0] == "xiaolan_open"
    assert data["desktop"]["open"][1]["size"] == 48
    assert data["desktop"]["open"][1]["x"] is None and data["desktop"]["open"][1]["y"] is None
    assert data["desktop"]["size"][1]["size"] == 72
    assert data["desktop"]["close"] is True
    assert data["desktop"]["settings"] == {
        "enabled": True, "size": 72, "bubble": False, "reduceMotion": True,
        "sleepAfter": 0, "x": None, "y": None,
    }
    assert data["desktop"]["stored"]["enabled"] is False
    assert data["desktop"]["stored"]["size"] == 72

    assert data["restored"]["settings"] == {
        "enabled": True, "size": 72, "bubble": True, "reduceMotion": None,
        "sleepAfter": 180000, "x": 50, "y": 60,
    }
    assert data["restored"]["opened"] == [
        "xiaolan_open", {"size": 72, "x": 50, "y": 60},
    ]
    assert data["restored"]["closed"] is False

    states1 = [c["value"] for c in data["events"]["m1"] if c["type"] == "state"]
    assert states1 == ["thinking", "coding"]
    states_ask = [c["value"] for c in data["events"]["mAsk"] if c["type"] == "state"]
    assert states_ask == ["ask"]  # later assistant.delta cannot change ask
    states_end = [c["value"] for c in data["events"]["mEnd"] if c["type"] == "state"]
    assert "thinking" in states_end
    assert "dispatch" in states_end
    assert "finishMini" in states_end
    assert states_end[-1] == "done"

    assert data["replay"]["during"] == []
    after = data["replay"]["after"]
    assert any(c["type"] == "state" and c["value"] == "ask" for c in after)
    assert any(c["type"] == "minis" and c["value"] == 1 for c in after)
    assert not any(c["type"] == "state" and c["value"] in {"done", "dispatch", "message", "finishMini"} for c in after)

    assert data["defaults"]["resetDefaults"]["enabled"] is True
    assert data["defaults"]["resetDefaults"]["size"] == 48
    assert data["defaults"]["pos"] == [900, 600]
    assert data["defaults"]["stored"]["x"] == 900 and data["defaults"]["stored"]["y"] == 600
    assert data["defaults"]["stored"]["enabled"] is True
