#!/usr/bin/env node
/*
 * Audit regressions for dist/api-bridge.js and backend/playground/index.html.
 * Self-contained Node VM tests: no server, browser, network or package installs.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { createHarness } = require("../tests/fixtures/phase3_harness.js");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const DIST = path.join(ROOT, "dist");
const BRIDGE_SOURCE = fs.readFileSync(path.join(DIST, "api-bridge.js"), "utf8");
const I18N_SOURCE = fs.readFileSync(path.join(DIST, "i18n.js"), "utf8");
const PLAYGROUND_HTML = fs.readFileSync(path.join(ROOT, "backend/playground/index.html"), "utf8");

let passed = 0;
const failures = [];

async function test(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log("ok - " + name);
  } catch (error) {
    failures.push({ name, error });
    console.error("not ok - " + name);
    console.error((error && error.stack) || error);
  }
}

function actionTarget(action, value) {
  const target = {
    dataset: { do: action, value: value === undefined ? "" : String(value) },
    classList: { contains() { return false; }, add() {}, remove() {}, toggle() {} },
    closest(selector) {
      const sel = String(selector || "");
      if (sel.includes("data-do") && sel.includes(action)) return target;
      if (sel === "[data-do]") return target;
      return null;
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getAttribute() { return null; },
    setAttribute() {},
    focus() {},
  };
  return target;
}

async function bootBridge(options = {}) {
  const h = createHarness();
  if (typeof options.beforeLoad === "function") await options.beforeLoad(h);
  const sessions = options.sessions || [
    { id: "s1", title: "S1", workspace: "/w" },
    { id: "s2", title: "S2", workspace: "/w" },
  ];
  const queueRows = options.queueRows || [];

  h.setFetchHandler(async call => {
    if (typeof options.beforeFetch === "function") {
      const custom = await options.beforeFetch(call, h);
      if (custom) return custom;
    }
    if (call.url === "/api/health") return h.respondJson({ ok: true, provider: "router", api_key_configured: true });
    if (call.url === "/api/models") return h.respondJson({ models: [{ id: "deepseek-flash", name: "DeepSeek Flash" }], source: "catalog" });
    if (call.url === "/api/sessions" && call.method === "GET") return h.respondJson({ sessions });
    if (call.url === "/api/providers") return h.respondJson({ providers: [] });
    if (call.url.includes("/queue?status=queued")) return h.respondJson({ messages: queueRows });
    return h.respondJson({ ok: true });
  });

  for (const name of ["i18n.js", "app.js", "api-bridge.js"]) h.loadScript(name);
  for (const name of (options.extraScripts || [])) h.loadScript(name);
  h.bootDocument();
  await h.flushMicrotasks(30);
  return h;
}

async function switchToSessionViaClick(h, sid) {
  h.fireDocument("click", { target: actionTarget("session", sid) });
  await h.flushMicrotasks(8);
}

function setText(h, id, text) {
  const el = h.getElementById(id);
  el.textContent = text;
}

function lastToast(h) {
  const el = h.getElementById("toast");
  return el ? String(el.textContent || "") : "";
}

function liveNote(h) {
  const el = h.getElementById("liveNote");
  return el ? String(el.textContent || "") : "";
}

function clearNotices(h) {
  setText(h, "toast", "");
  setText(h, "liveNote", "");
}

function queuedText(h) {
  return JSON.parse(h.evalInContext("JSON.stringify(queue)"));
}

/* ------------------------------------------------------------------ *
 * 1. Historical WebSocket replay must not toast / announce.
 * ------------------------------------------------------------------ */
async function testHistoricalReplaySuppressesNotices() {
  const h = await bootBridge();
  await switchToSessionViaClick(h, "s1");
  const ws = h.wsInstances[h.wsInstances.length - 1];
  assert.ok(ws && ws.url.includes("/ws/sessions/s1"), "expected websocket for s1");
  const oldAt = new Date(Date.now() - 60000).toISOString();
  const freshAt = new Date().toISOString();
  let seq = 0;
  const send = (type, data, created_at) => {
    seq += 1;
    ws.message({ type, seq, created_at, data });
  };

  clearNotices(h);
  send("agent.completed", { agent_id: "a1", name: "旧代理" }, oldAt);
  assert.equal(lastToast(h), "", "replayed agent.completed must not toast");
  send("agent.failed", { agent_id: "a2", name: "旧代理二" }, oldAt);
  assert.equal(lastToast(h), "", "replayed agent.failed must not toast");
  send("agent.completed", { agent_id: "a1", name: "新代理" }, freshAt);
  assert.ok(lastToast(h).includes("子代理「新代理」已完成"), "fresh agent.completed should toast");
  clearNotices(h);
  send("agent.failed", { agent_id: "a2", name: "新代理二" }, freshAt);
  assert.ok(lastToast(h).includes("子代理「新代理二」失败"), "fresh agent.failed should toast");

  clearNotices(h);
  send("run.completed", {}, oldAt);
  assert.equal(liveNote(h), "", "replayed run.completed must not announce");
  send("run.completed", {}, freshAt);
  assert.equal(liveNote(h), "回复已完成", "fresh run.completed should announce");

  clearNotices(h);
  send("run.interrupted", {}, oldAt);
  assert.equal(lastToast(h), "", "replayed run.interrupted must not toast");
  assert.equal(liveNote(h), "", "replayed run.interrupted must not announce");
  send("run.interrupted", {}, freshAt);
  assert.equal(lastToast(h), "运行因进程重启被中断", "fresh run.interrupted should toast");
  assert.equal(liveNote(h), "运行因进程重启被中断", "fresh run.interrupted should announce");

  clearNotices(h);
  send("run.failed", { error: "旧错误" }, oldAt);
  assert.equal(lastToast(h), "", "replayed run.failed must not toast");
  send("run.failed", { error: "新错误" }, freshAt);
  assert.equal(lastToast(h), "运行失败：新错误", "fresh run.failed should toast");

  clearNotices(h);
  send("run.cancelled", {}, oldAt);
  assert.equal(lastToast(h), "", "replayed run.cancelled must not toast");
  send("run.cancelled", {}, freshAt);
  assert.equal(lastToast(h), "已停止运行", "fresh run.cancelled should toast");

  clearNotices(h);
  send("approval.resolved", { approval_id: "ap-old", decision: "timeout" }, oldAt);
  assert.equal(lastToast(h), "", "replayed approval timeout must not toast");
  send("approval.resolved", { approval_id: "ap-new", decision: "timeout" }, freshAt);
  assert.equal(lastToast(h), "审批超时，工具未执行", "fresh approval timeout should toast");

  clearNotices(h);
  send("goal.continuation.stopped", {}, oldAt);
  assert.equal(lastToast(h), "", "replayed goal continuation stop must not toast");
  send("goal.continuation.stopped", {}, freshAt);
  assert.equal(lastToast(h), "已停止目标自动续跑", "fresh goal continuation stop should toast");
}

async function testFreshEventUsesServerClock() {
  const skewMs = 60000;
  const h = await bootBridge({
    beforeFetch(call) {
      if (call.url !== "/api/health") return undefined;
      const date = new Date(Date.now() + skewMs).toUTCString();
      return {
        ok: true,
        status: 200,
        headers: {
          get(name) {
            return String(name).toLowerCase() === "date" ? date : "application/json";
          },
        },
        async json() { return { ok: true, provider: "router", api_key_configured: true }; },
      };
    },
  });
  await switchToSessionViaClick(h, "s1");
  const ws = h.wsInstances[h.wsInstances.length - 1];
  assert.ok(ws && ws.url.includes("/ws/sessions/s1"), "expected websocket for s1");
  clearNotices(h);
  ws.message({
    type: "run.completed",
    seq: 1,
    created_at: new Date(Date.now() + skewMs).toISOString(),
    data: {},
  });
  assert.equal(liveNote(h), "回复已完成", "live event must announce despite client clock skew");
  ws.message({
    type: "run.failed",
    seq: 2,
    created_at: new Date(Date.now() + skewMs - 60000).toISOString(),
    data: { error: "旧错误" },
  });
  assert.equal(lastToast(h), "", "old server-time event must stay suppressed with clock skew");
}

/* ------------------------------------------------------------------ *
 * 4. Session route changes clear stale queue even if refresh fails.
 * ------------------------------------------------------------------ */
async function testRouteQueueClearing() {
  const rowsBySession = {
    s1: [{ id: "q1", text: "旧会话排队", status: "queued" }],
    s2: [],
  };
  let failS2 = false;
  const queueRequests = [];
  const h = await bootBridge({
    sessions: [
      { id: "s1", title: "S1", workspace: "/w" },
      { id: "s2", title: "S2", workspace: "/w" },
    ],
    beforeFetch(call, harness) {
      const match = /^\/api\/sessions\/([^/]+)\/queue\?status=queued$/.exec(call.url);
      if (!match) return undefined;
      const sid = decodeURIComponent(match[1]);
      queueRequests.push(sid);
      if (sid === "s2" && failS2) return harness.respondJson({ detail: "queue down" }, 500);
      return harness.respondJson({ messages: rowsBySession[sid] || [] });
    },
    beforeLoad(harness) {
      harness.history.pushState({ page: "session", id: "s1" }, "", "#session/s1");
    },
  });
  await h.flushMicrotasks(12);
  assert.equal(h.evalInContext("active"), "s1");
  assert.deepEqual(queuedText(h), ["旧会话排队"], "initial visible session should load its queue");
  assert.ok(String(h.getElementById("queue").innerHTML).includes("旧会话排队"), "queue DOM should show queued text");

  // Same-session route refresh (e.g. popstate to the current session) must keep text.
  const sameSame = h.history.length;
  h.history.pushState({ page: "session", id: "s1" }, "", "#session/s1");
  h.fireWindow("popstate", {});
  await h.flushMicrotasks(12);
  assert.equal(h.evalInContext("active"), "s1");
  assert.ok(h.history.length > sameSame);
  assert.deepEqual(queuedText(h), ["旧会话排队"], "same-session route must not clear queue");

  // Route to another session: clear immediately, and keep cleared when refresh fails.
  failS2 = true;
  h.history.pushState({ page: "session", id: "s2" }, "", "#session/s2");
  h.fireWindow("popstate", {});
  await h.flushMicrotasks(20);
  assert.equal(h.evalInContext("active"), "s2", "route should switch active session to s2");
  assert.equal(h.history.state && h.history.state.id, "s2");
  assert.ok(queueRequests.includes("s2"), "s2 queue refresh should be attempted after clearing");
  assert.deepEqual(queuedText(h), [], "stale queue must be cleared when session changes");
  const queueEl = h.getElementById("queue");
  assert.equal(queueEl.hidden, true, "empty queue UI should be hidden");
  assert.equal(queueEl.innerHTML, "", "empty queue UI should not retain old text");
}

/* ------------------------------------------------------------------ *
 * 5. Missing-key precheck must not block Stop/Cancel during a busy run.
 * ------------------------------------------------------------------ */
function installKeylessRouterState(h) {
  h.context.providerData = {
    mode: "router",
    configured: [{
      id: "provider-keyless",
      name: "Keyless",
      protocol: "openai-chat",
      base_url: "http://127.0.0.1",
      enabled: true,
      api_key_configured: false,
      models: ["unkeyed-model"],
    }],
  };
  h.context.model = "unkeyed-model";
}

async function testStopIntentNotBlockedByMissingKey() {
  // Active busy run + empty draft => send key press is Stop/Cancel, not a real send.
  const h = await bootBridge({
    extraScripts: ["settings-page.js"],
    beforeLoad(harness) {
      harness.localStorage.setItem("budian-onboarded", "true");
      harness.getElementById("settingsPage").hidden = true;
      harness.getElementById("usagePage").hidden = true;
    },
  });
  await h.advance(220);
  installKeylessRouterState(h);
  await switchToSessionViaClick(h, "s1");
  const ws = h.wsInstances[h.wsInstances.length - 1];
  ws.message({ type: "run.started", seq: 1, created_at: new Date().toISOString(), data: { run_id: "r1" } });
  await h.flushMicrotasks(4);
  assert.equal(h.evalInContext("busy"), true, "run.started should put UI in busy state");
  h.getElementById("prompt").value = "";
  h.fetchCalls.length = 0;
  clearNotices(h);

  await h.context.window.send();
  await h.flushMicrotasks(10);
  const cancelCalls = h.fetchCalls.filter(call => call.url === "/api/runs/r1/cancel" && call.method === "POST");
  assert.equal(cancelCalls.length, 1, "empty draft on busy run should call cancel endpoint");
  assert.equal(h.fetchCalls.filter(call => /\/messages$/.test(call.url) && call.method === "POST").length, 0, "cancel must not POST messages");
  assert.ok(!lastToast(h).includes("API Key"), "cancel must not show missing-key guidance: " + lastToast(h));
  assert.equal(h.evalInContext("onboardingStep"), "", "cancel must not open provider setup");
  assert.equal(lastToast(h), "已请求停止运行", "cancel request should report success");

  // Busy + typed draft is a real queued send: key precheck must still block it.
  h.getElementById("prompt").value = "排队消息";
  h.fetchCalls.length = 0;
  clearNotices(h);
  await h.context.window.send();
  await h.flushMicrotasks(10);
  assert.equal(h.fetchCalls.filter(call => /\/(messages|queue)/.test(call.url) && call.method === "POST").length, 0, "busy typed send must still be blocked without a key");
  assert.ok(lastToast(h).includes("当前模型没有可用的 API Key"), "blocked typed send should show guidance");
  assert.equal(h.evalInContext("onboardingStep"), "provider", "blocked typed send should open provider setup");
  assert.equal(h.getElementById("prompt").value, "排队消息", "blocked send must preserve typed draft");

  // Idle real send is likewise blocked.
  const idle = await bootBridge({
    extraScripts: ["settings-page.js"],
    beforeLoad(harness) {
      harness.localStorage.setItem("budian-onboarded", "true");
      harness.getElementById("settingsPage").hidden = true;
      harness.getElementById("usagePage").hidden = true;
    },
  });
  await idle.advance(220);
  installKeylessRouterState(idle);
  await switchToSessionViaClick(idle, "s1");
  idle.getElementById("prompt").value = "真实发送";
  idle.fetchCalls.length = 0;
  clearNotices(idle);
  await idle.context.window.send();
  await idle.flushMicrotasks(10);
  assert.equal(idle.fetchCalls.filter(call => call.url.endsWith("/messages") && call.method === "POST").length, 0, "idle send must not POST without a key");
  assert.ok(lastToast(idle).includes("当前模型没有可用的 API Key"), "idle send should show key guidance");
  assert.equal(idle.getElementById("prompt").value, "真实发送", "idle blocked send must preserve draft");
}

/* ------------------------------------------------------------------ *
 * 6. WebSocket close 1008 is terminal and must not reconnect forever.
 * ------------------------------------------------------------------ */
async function testPolicyViolationCloseStopsReconnect() {
  const h = await bootBridge();
  await switchToSessionViaClick(h, "s1");
  const ws = h.wsInstances[h.wsInstances.length - 1];
  const before = h.wsInstances.length;
  clearNotices(h);
  ws.fail(1008);
  await h.flushMicrotasks(8);
  assert.equal(lastToast(h), "连接被拒绝：来源不受信任", "1008 should show terminal policy message");
  await h.advance(20000);
  assert.equal(h.wsInstances.length, before, "1008 must not schedule reconnect retries");

  // Preserve transient 1006 probing/reconnect behavior.
  const transient = await bootBridge({
    beforeFetch(call, harness) {
      if (/^\/api\/sessions\/s1$/.test(call.url)) return harness.respondJson({ id: "s1", archived: false }, 200);
      return undefined;
    },
  });
  await switchToSessionViaClick(transient, "s1");
  const ws2 = transient.wsInstances[transient.wsInstances.length - 1];
  const before2 = transient.wsInstances.length;
  ws2.fail(1006);
  await transient.flushMicrotasks(10);
  await transient.advance(3000);
  assert.ok(transient.wsInstances.length > before2, "1006 should still reconnect after probe");
}

/* ------------------------------------------------------------------ *
 * 7. Thinking seconds finalize before clearing steps.
 * ------------------------------------------------------------------ */
async function testThinkingSecondsFinalizeOnInterrupt() {
  const h = await bootBridge();
  await switchToSessionViaClick(h, "s1");
  const ws = h.wsInstances[h.wsInstances.length - 1];
  h.context.__fakeNow = 1700000000000;
  h.evalInContext("Date.now = () => __fakeNow");
  const fresh = () => new Date(h.context.__fakeNow).toISOString();
  ws.message({ type: "run.started", seq: 1, created_at: fresh(), data: { run_id: "r1" } });
  ws.message({ type: "run.status", seq: 2, created_at: fresh(), data: { status: "running", run_id: "r1", message_id: "m1", step: 0 } });
  assert.equal(h.evalInContext("busy"), true);
  h.context.__fakeNow += 1500;
  ws.message({ type: "run.completed", seq: 3, created_at: fresh(), data: {} });
  await h.flushMicrotasks(4);
  const tools = JSON.parse(h.evalInContext(
    "JSON.stringify(sessions.find(s => s.id === 's1').messages.flatMap(m => (m.tools || []).filter(t => t.type === 'thinking').map(t => ({ seconds: t.seconds, active: t.active }))))"
  ));
  assert.equal(tools.length, 1, "expected one thinking step");
  assert.equal(tools[0].active, false, "thinking step should finish");
  assert.equal(tools[0].seconds, 2, "final seconds must reflect last 1.5s at completion");
}

/* ------------------------------------------------------------------ *
 * Small DOM for schedule panel tests.
 * ------------------------------------------------------------------ */
function createMiniDocument() {
  function attrValue(el, name) {
    if (name.startsWith("data-")) {
      const camel = name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      return el.dataset ? el.dataset[camel] : undefined;
    }
    if (name === "class") return el.className;
    if (name === "type") return el.type;
    if (name === "id") return el.id;
    if (el.attributes && Object.prototype.hasOwnProperty.call(el.attributes, name)) return el.attributes[name];
    return el[name];
  }
  function matches(el, selector) {
    const selectors = String(selector || "").split(",");
    return selectors.some(raw => {
      let rest = raw.trim();
      if (!rest) return false;
      const tag = /^([a-zA-Z][\w-]*)/.exec(rest);
      if (tag) {
        if (String(el.tagName || "").toLowerCase() !== tag[1].toLowerCase()) return false;
        rest = rest.slice(tag[0].length);
      }
      while (rest) {
        if (rest[0] === ".") {
          const m = /^\.([\w-]+)/.exec(rest);
          if (!m || !String(el.className || "").split(/\s+/).includes(m[1])) return false;
          rest = rest.slice(m[0].length);
        } else if (rest[0] === "#") {
          const m = /^#([\w-]+)/.exec(rest);
          if (!m || el.id !== m[1]) return false;
          rest = rest.slice(m[0].length);
        } else if (rest[0] === "[") {
          const end = rest.indexOf("]");
          if (end < 0) return false;
          const body = rest.slice(1, end);
          const eq = body.indexOf("=");
          const name = (eq < 0 ? body : body.slice(0, eq)).trim();
          const expected = eq < 0 ? null : body.slice(eq + 1).trim().replace(/^["']|["']$/g, "");
          const actual = attrValue(el, name);
          if (actual === undefined || actual === null) return false;
          if (expected !== null && String(actual) !== expected) return false;
          rest = rest.slice(end + 1);
        } else {
          return false;
        }
      }
      return true;
    });
  }
  class MiniElement {
    constructor(tag) {
      this.tagName = String(tag || "div").toUpperCase();
      this.children = [];
      this.parentNode = null;
      this.dataset = {};
      this.attributes = {};
      this.listeners = {};
      this.style = {};
      this.className = "";
      this.id = "";
      this.name = "";
      this.value = "";
      this.type = "";
      this.hidden = false;
      this.textContentValue = "";
      this._innerHTML = "";
      this.scrollTop = 0;
      this.scrollHeight = 0;
      this.focused = false;
      this._selectedOption = false;
    }
    get textContent() {
      if (this.children.length) return this.children.map(child => child.textContent).join("");
      return this.textContentValue;
    }
    set textContent(value) {
      this.textContentValue = String(value == null ? "" : value);
      for (const child of this.children) child.parentNode = null;
      this.children = [];
      this._innerHTML = "";
    }
    get innerHTML() {
      return this._innerHTML;
    }
    set innerHTML(value) {
      this._innerHTML = String(value == null ? "" : value);
      for (const child of this.children) child.parentNode = null;
      this.children = [];
      this.textContentValue = "";
    }
    get classList() {
      const el = this;
      const list = () => String(el.className || "").split(/\s+/).filter(Boolean);
      return {
        contains(name) { return list().includes(name); },
        add(...names) { const current = list(); names.forEach(name => { if (!current.includes(name)) current.push(name); }); el.className = current.join(" "); },
        remove(...names) { el.className = list().filter(name => !names.includes(name)).join(" "); },
        toggle(name, force) { const has = list().includes(name); const next = force === undefined ? !has : Boolean(force); if (next) this.add(name); else this.remove(name); return next; },
      };
    }
    appendChild(child) {
      if (!child) return child;
      child.parentNode = this;
      this.children.push(child);
      if (this.tagName === "SELECT" && child.tagName === "OPTION" && !this._selectedOption) {
        this.value = child.value || child.textContent;
        this._selectedOption = true;
      }
      return child;
    }
    append(...nodes) { nodes.forEach(node => this.appendChild(node)); }
    remove() {
      if (!this.parentNode) return;
      const index = this.parentNode.children.indexOf(this);
      if (index >= 0) this.parentNode.children.splice(index, 1);
      this.parentNode = null;
    }
    setAttribute(name, value) {
      this.attributes[name] = String(value);
      if (name === "class") this.className = String(value);
    }
    getAttribute(name) {
      if (Object.prototype.hasOwnProperty.call(this.attributes, name)) return this.attributes[name];
      return null;
    }
    addEventListener(type, fn) {
      if (!this.listeners[type]) this.listeners[type] = [];
      this.listeners[type].push(fn);
    }
    focus() { this.focused = true; }
    closest(selector) {
      let node = this;
      while (node) {
        if (matches(node, selector)) return node;
        node = node.parentNode;
      }
      return null;
    }
    querySelectorAll(selector) {
      const result = [];
      const walk = parent => {
        for (const child of parent.children) {
          if (matches(child, selector)) result.push(child);
          walk(child);
        }
      };
      walk(this);
      return result;
    }
    querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
    getBoundingClientRect() { return { left: 100, top: 100, right: 180, bottom: 130, width: 80, height: 30 }; }
    get elements() {
      const map = {};
      const walk = parent => {
        for (const child of parent.children) {
          if (child.name) map[child.name] = child;
          walk(child);
        }
      };
      walk(this);
      return map;
    }
    get offsetWidth() { return 280; }
    get offsetHeight() { return 320; }
    get isConnected() {
      let node = this;
      while (node.parentNode && node.parentNode.children.includes(node)) node = node.parentNode;
      return node === body;
    }
  }

  const elements = new Map();
  const body = new MiniElement("body");
  const document = {
    readyState: "complete",
    body,
    createElement(tag) { return new MiniElement(tag); },
    getElementById(id) {
      if (!elements.has(id)) {
        const el = new MiniElement("div");
        el.id = id;
        elements.set(id, el);
      }
      return elements.get(id);
    },
    addEventListener() {},
    removeEventListener() {},
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  return { document, MiniElement };
}

function okResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    async json() { return data; },
  };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function nodeText(node) {
  return node ? node.textContent : "";
}

async function settlePromises(times = 12) {
  for (let i = 0; i < times; i += 1) await Promise.resolve();
}

function createScheduleSandbox(fetchImpl) {
  const { document } = createMiniDocument();
  const toasts = [];
  const fetchCalls = [];
  const windowListeners = new Map();
  const context = {
    console: { log() {}, info() {}, warn() {}, error() {}, debug() {} },
    document,
    location: { protocol: "http:", host: "127.0.0.1:8787", hash: "", pathname: "/", search: "", href: "http://127.0.0.1:8787/" },
    history: { state: null, pushState() {}, replaceState() {}, back() {}, forward() {} },
    localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
    navigator: { userAgent: "node", language: "zh-CN" },
    innerWidth: 1280,
    innerHeight: 800,
    getComputedStyle: () => ({ getPropertyValue: () => "260px" }),
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    setTimeout, clearTimeout, setInterval, clearInterval,
    requestAnimationFrame: fn => setTimeout(fn, 16), cancelAnimationFrame: clearTimeout,
    queueMicrotask,
    URL, URLSearchParams, Date, JSON, Promise, Object, Array, String, Number, Boolean, Math, RegExp, Error, Map, Set,
    FormData: class FormData {
      constructor(form) {
        this.values = new Map();
        if (!form || !form.elements) return;
        for (const [name, field] of Object.entries(form.elements)) {
          if (field.type === "checkbox") {
            if (!field.checked) continue;
            if (!this.values.has(name)) this.values.set(name, []);
            this.values.get(name).push(String(field.value == null ? "" : field.value));
          } else {
            this.values.set(name, String(field.value == null ? "" : field.value));
          }
        }
      }
      append(k, v) {
        const key = String(k);
        if (!this.values.has(key)) this.values.set(key, []);
        this.values.get(key).push(String(v));
      }
      get(k) {
        const value = this.values.get(String(k));
        if (Array.isArray(value)) return value.length ? value[0] : undefined;
        return value;
      }
      getAll(k) {
        const value = this.values.get(String(k));
        if (Array.isArray(value)) return value.slice();
        return value === undefined ? [] : [value];
      }
      has(k) { return this.values.has(String(k)); }
    },
    CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init && init.detail; } },
    Event: class Event { constructor(type) { this.type = type; } },
    addEventListener(type, fn) {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = windowListeners.get(type) || [];
      const index = list.indexOf(fn);
      if (index >= 0) list.splice(index, 1);
    },
    fetch: async (url, init = {}) => {
      const call = {
        url: String(url),
        method: String(init.method || "GET").toUpperCase(),
        body: init.body,
      };
      fetchCalls.push(call);
      return fetchImpl(call, init);
    },
    toast: message => { toasts.push(String(message)); },
  };
  context.window = context;
  context.self = context;
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(I18N_SOURCE, context, { filename: path.join(DIST, "i18n.js") });
  vm.runInContext(BRIDGE_SOURCE, context, { filename: path.join(DIST, "api-bridge.js") });
  const anchor = {
    getBoundingClientRect: () => ({ left: 20, top: 20, bottom: 50, right: 120, width: 100, height: 30 }),
    focus() {},
  };
  return {
    context,
    document,
    toasts,
    fetchCalls,
    anchor,
    panel() {
      return document.body.children.find(child => child.classList.contains("schedule-popover")) || null;
    },
    async fire(element, type, event = {}) {
      const evt = Object.assign({
        type,
        target: element,
        preventDefault() {},
        stopPropagation() {},
        stopImmediatePropagation() {},
      }, event);
      for (const fn of (element.listeners[type] || []).slice()) {
        await fn.call(element, evt);
      }
    },
  };
}

/* ------------------------------------------------------------------ *
 * 2. Late /api/schedules list response cannot wipe an opened form.
 * ------------------------------------------------------------------ */
async function testScheduleListFormRace() {
  const getQueue = [];
  const sb = createScheduleSandbox(call => {
    if (call.url === "/api/schedules" && call.method === "GET") {
      const next = getQueue.shift();
      assert.ok(next, "unexpected extra schedule GET");
      return next();
    }
    return Promise.resolve(okResponse({ ok: true }));
  });
  const first = deferred();
  getQueue.push(() => first.promise);
  sb.context.openSchedulePanel(sb.anchor);
  const panel = sb.panel();
  assert.ok(panel, "schedule panel should open");
  let body = panel.querySelector(".schedule-body");
  assert.ok(nodeText(body).includes("正在读取"), "initial list should show loading");

  const addButton = panel.querySelector('[data-schedule="new"]');
  assert.ok(addButton, "new schedule button should exist");
  await sb.fire(panel, "click", { target: addButton });
  assert.ok(panel.querySelector(".schedule-form"), "clicking new should render form");
  assert.equal(addButton.hidden, true, "new button should hide while form is open");

  first.resolve(okResponse({
    schedules: [{ id: "old", title: "旧任务", kind: "daily", enabled: 1, at_time: "09:00" }],
  }));
  await settlePromises();
  assert.ok(panel.querySelector(".schedule-form"), "late schedule list must not wipe open form");
  assert.equal(panel.querySelectorAll(".schedule-row").length, 0, "late list rows must not replace form");
  assert.ok(!nodeText(panel).includes("旧任务"), "stale old list text must not appear");

  // Cancel form -> request 2; re-open form before response -> response must be ignored.
  const second = deferred();
  getQueue.push(() => second.promise);
  const cancelButton = panel.querySelector(".schedule-form").querySelector('[data-schedule="cancel"]');
  await sb.fire(panel, "click", { target: cancelButton });
  assert.equal(panel.querySelector(".schedule-form"), null, "cancel should return to list loading");
  assert.ok(nodeText(panel.querySelector(".schedule-body")).includes("正在读取"));
  await sb.fire(panel, "click", { target: addButton });
  assert.ok(panel.querySelector(".schedule-form"), "second open should render form");
  second.resolve(okResponse({
    schedules: [{ id: "fresh", title: "新任务", kind: "daily", enabled: 1, at_time: "10:00" }],
  }));
  await settlePromises();
  assert.ok(panel.querySelector(".schedule-form"), "late second response must not wipe reopened form");
  assert.equal(panel.querySelectorAll(".schedule-row").length, 0);

  // Cancel again -> request 3 resolves and renders rows normally.
  const third = deferred();
  getQueue.push(() => third.promise);
  await sb.fire(panel, "click", {
    target: panel.querySelector(".schedule-form").querySelector('[data-schedule="cancel"]'),
  });
  third.resolve(okResponse({
    schedules: [{ id: "fresh", title: "新任务", kind: "daily", enabled: 1, at_time: "10:00" }],
  }));
  await settlePromises();
  assert.equal(panel.querySelector(".schedule-form"), null, "list should replace form after cancel");
  const rows = panel.querySelectorAll(".schedule-row");
  assert.equal(rows.length, 1, "schedule row should render once");
  assert.ok(nodeText(panel).includes("新任务"), "fresh row title should be visible");
  assert.ok(!nodeText(panel).includes("旧任务"));

  // Older response resolving after a newer list must not overwrite newer rows.
  const race = createScheduleSandbox(call => {
    if (call.url === "/api/schedules" && call.method === "GET") {
      return getQueue2.shift()();
    }
    return Promise.resolve(okResponse({ ok: true }));
  });
  const getQueue2 = [() => older.promise, () => newer.promise];
  const older = deferred();
  const newer = deferred();
  race.context.openSchedulePanel(race.anchor);
  const racePanel = race.panel();
  const raceAdd = racePanel.querySelector('[data-schedule="new"]');
  await race.fire(racePanel, "click", { target: raceAdd });
  await race.fire(racePanel, "click", {
    target: racePanel.querySelector(".schedule-form").querySelector('[data-schedule="cancel"]'),
  });
  newer.resolve(okResponse({ schedules: [{ id: "n1", title: "最新任务", kind: "daily", enabled: 1, at_time: "11:00" }] }));
  await settlePromises();
  older.resolve(okResponse({ schedules: [{ id: "o1", title: "最早任务", kind: "daily", enabled: 1, at_time: "08:00" }] }));
  await settlePromises();
  assert.equal(racePanel.querySelectorAll(".schedule-row").length, 1);
  assert.ok(nodeText(racePanel).includes("最新任务"), "newer list must win");
  assert.ok(!nodeText(racePanel).includes("最早任务"), "older response must be ignored");
}

/* ------------------------------------------------------------------ *
 * 3. Schedule list/action failures are handled and toast errors.
 * ------------------------------------------------------------------ */
async function testScheduleFailures() {
  // GET network rejection must render failure text instead of sticking on loading.
  const loadFail = createScheduleSandbox(call => {
    if (call.url === "/api/schedules" && call.method === "GET") {
      return Promise.reject(new Error("network down"));
    }
    return Promise.resolve(okResponse({ ok: true }));
  });
  loadFail.context.openSchedulePanel(loadFail.anchor);
  await settlePromises();
  const failPanel = loadFail.panel();
  const failText = nodeText(failPanel);
  assert.ok(failText.includes("读取失败，请稍后重试"), "failed GET should render retry text: " + failText);
  assert.ok(!failText.includes("正在读取"), "failed GET must not remain in loading state");

  // Action request failures: reject and non-ok HTTP both toast and refresh list.
  const rows = [{ id: "job1", title: "任务一", kind: "daily", enabled: 1, at_time: "09:00" }];
  let actionCalls = [];
  const actionSb = createScheduleSandbox(call => {
    if (call.url === "/api/schedules" && call.method === "GET") {
      return Promise.resolve(okResponse({ schedules: rows }));
    }
    if (call.url === "/api/schedules/job1" && call.method === "PATCH") {
      actionCalls.push("PATCH");
      return Promise.reject(new Error("patch boom"));
    }
    if (call.url === "/api/schedules/job1" && call.method === "DELETE") {
      actionCalls.push("DELETE");
      return Promise.resolve(okResponse({ detail: "删除被拒绝" }, 500));
    }
    return Promise.resolve(okResponse({ ok: true }));
  });
  actionSb.context.openSchedulePanel(actionSb.anchor);
  await settlePromises();
  const panel = actionSb.panel();
  assert.equal(panel.querySelectorAll(".schedule-row").length, 1, "initial action list should render");
  let getCount = actionSb.fetchCalls.filter(call => call.url === "/api/schedules" && call.method === "GET").length;

  actionSb.toasts.length = 0;
  actionSb.fetchCalls.length = 0;
  const toggle = panel.querySelector('[data-schedule="toggle"]');
  assert.ok(toggle, "toggle button should exist");
  await actionSb.fire(panel, "click", { target: toggle });
  await settlePromises();
  assert.ok(actionCalls.includes("PATCH"), "clicking toggle should issue PATCH");
  assert.ok(actionSb.toasts.some(text => text.includes("操作失败：patch boom")), "rejected PATCH should toast error: " + JSON.stringify(actionSb.toasts));
  const refreshAfterPatch = actionSb.fetchCalls.filter(call => call.url === "/api/schedules" && call.method === "GET").length;
  assert.ok(refreshAfterPatch >= 1, "failed toggle should refresh schedule list");
  assert.equal(panel.querySelectorAll(".schedule-row").length, 1, "list should still render after refresh");
  getCount += refreshAfterPatch;

  actionSb.toasts.length = 0;
  actionSb.fetchCalls.length = 0;
  const remove = panel.querySelector('[data-schedule="delete"]');
  assert.ok(remove, "delete button should exist");
  await actionSb.fire(panel, "click", { target: remove });
  await settlePromises();
  assert.ok(actionCalls.includes("DELETE"), "clicking delete should issue DELETE");
  assert.ok(actionSb.toasts.some(text => text.includes("操作失败：删除被拒绝")), "non-ok DELETE should toast error: " + JSON.stringify(actionSb.toasts));
  const refreshAfterDelete = actionSb.fetchCalls.filter(call => call.url === "/api/schedules" && call.method === "GET").length;
  assert.ok(refreshAfterDelete >= 1, "non-ok delete should refresh schedule list");
  assert.ok(getCount + refreshAfterDelete >= 3, "all schedule list GETs accounted for");
}

/* ------------------------------------------------------------------ *
 * 3b. Schedule submit completion must only touch the still-current form.
 * ------------------------------------------------------------------ */
async function testScheduleSubmitStaysOnCurrentForm() {
  const rows = [];
  const posts = [];
  const sb = createScheduleSandbox(call => {
    if (call.url === "/api/schedules" && call.method === "GET") {
      return Promise.resolve(okResponse({ schedules: rows.slice() }));
    }
    if (call.url === "/api/schedules" && call.method === "POST") {
      const next = posts.shift();
      assert.ok(next, "unexpected schedule POST");
      return next.promise;
    }
    return Promise.resolve(okResponse({ ok: true }));
  });
  const getCount = () => sb.fetchCalls.filter(call => call.url === "/api/schedules" && call.method === "GET").length;
  const postCount = () => sb.fetchCalls.filter(call => call.url === "/api/schedules" && call.method === "POST").length;
  const fillForm = (form, title, prompt) => {
    form.elements.title.value = title;
    form.elements.prompt.value = prompt;
    form.elements.frequency.value = "daily";
    form.elements.at.value = "09:30";
  };

  // Pending POST, then close and reopen the panel with a fresh form.
  sb.context.openSchedulePanel(sb.anchor);
  await settlePromises();
  const oldPanel = sb.panel();
  assert.ok(oldPanel, "schedule panel should open");
  await sb.fire(oldPanel, "click", { target: oldPanel.querySelector('[data-schedule="new"]') });
  const oldForm = oldPanel.querySelector(".schedule-form");
  assert.ok(oldForm, "new form should render");
  fillForm(oldForm, "旧提交任务", "旧内容");
  const firstPost = deferred();
  posts.push(firstPost);
  await sb.fire(oldPanel, "submit", { target: oldForm });
  await settlePromises();
  assert.equal(postCount(), 1, "submit should issue one POST");
  assert.equal(oldForm.querySelector('button[type="submit"]').disabled, true, "submit button should disable while pending");

  await sb.fire(oldPanel, "click", { target: oldPanel.querySelector('[data-schedule="close"]') });
  assert.equal(sb.panel(), null, "close should remove panel");
  sb.context.openSchedulePanel(sb.anchor);
  await settlePromises();
  const reopened = sb.panel();
  assert.ok(reopened && reopened !== oldPanel, "reopen should create a new panel");
  await sb.fire(reopened, "click", { target: reopened.querySelector('[data-schedule="new"]') });
  const reopenedForm = reopened.querySelector(".schedule-form");
  assert.ok(reopenedForm, "reopened panel should render a new form");
  const getsBeforeOldResolve = getCount();
  sb.toasts.length = 0;
  rows.push({ id: "created", title: "旧提交任务", kind: "daily", enabled: 1, at_time: "09:30" });
  firstPost.resolve(okResponse({ id: "created" }, 201));
  await settlePromises(20);
  assert.ok(sb.toasts.some(text => text.includes("定时任务已创建")), "stale submit success should still toast creation");
  assert.equal(sb.panel(), reopened, "stale completion must not replace current panel");
  assert.ok(reopened.querySelector(".schedule-form"), "stale completion must not wipe reopened form");
  assert.equal(getCount(), getsBeforeOldResolve, "stale completion must not refresh list after panel change");

  // Same panel but the submitted form was removed by Cancel before completion.
  fillForm(reopenedForm, "取消任务", "取消内容");
  const secondPost = deferred();
  posts.push(secondPost);
  await sb.fire(reopened, "submit", { target: reopenedForm });
  await settlePromises();
  assert.equal(postCount(), 2, "second submit should issue another POST");
  const getsBeforeCancel = getCount();
  await sb.fire(reopened, "click", { target: reopenedForm.querySelector('[data-schedule="cancel"]') });
  await settlePromises();
  assert.equal(getCount(), getsBeforeCancel + 1, "cancel should start one list refresh");
  const getsAfterCancel = getCount();
  secondPost.resolve(okResponse({ id: "cancelled" }, 201));
  await settlePromises(20);
  assert.equal(getCount(), getsAfterCancel, "detached form completion must not trigger list refresh");
  assert.equal(reopened.querySelector(".schedule-form"), null, "cancelled form must remain gone");
}

async function testScheduleSubmitRefreshesCurrentForm() {
  const rows = [];
  const posts = [];
  const sb = createScheduleSandbox(call => {
    if (call.url === "/api/schedules" && call.method === "GET") {
      return Promise.resolve(okResponse({ schedules: rows.slice() }));
    }
    if (call.url === "/api/schedules" && call.method === "POST") {
      const next = posts.shift();
      assert.ok(next, "unexpected schedule POST");
      return next.promise;
    }
    return Promise.resolve(okResponse({ ok: true }));
  });
  const getCount = () => sb.fetchCalls.filter(call => call.url === "/api/schedules" && call.method === "GET").length;
  const fillForm = (form, title, prompt) => {
    form.elements.title.value = title;
    form.elements.prompt.value = prompt;
    form.elements.frequency.value = "daily";
    form.elements.at.value = "09:30";
  };

  sb.context.openSchedulePanel(sb.anchor);
  await settlePromises();
  const panel = sb.panel();
  assert.ok(panel, "schedule panel should open");
  await sb.fire(panel, "click", { target: panel.querySelector('[data-schedule="new"]') });
  const form = panel.querySelector(".schedule-form");
  assert.ok(form, "new form should render");
  fillForm(form, "正常任务", "正常内容");
  const post = deferred();
  posts.push(post);
  await sb.fire(panel, "submit", { target: form });
  await settlePromises();
  const getsBeforeResolve = getCount();
  rows.push({ id: "normal", title: "正常任务", kind: "daily", enabled: 1, at_time: "09:30" });
  post.resolve(okResponse({ id: "normal" }, 201));
  await settlePromises(20);
  assert.equal(getCount(), getsBeforeResolve + 1, "current submit should refresh schedule list");
  assert.equal(panel.querySelector(".schedule-form"), null, "current submit should replace form with list");
  assert.ok(nodeText(panel).includes("正常任务"), "fresh list should show created schedule");

  // Failure on a still-current form displays the error and re-enables submit.
  await sb.fire(panel, "click", { target: panel.querySelector('[data-schedule="new"]') });
  const failingForm = panel.querySelector(".schedule-form");
  assert.ok(failingForm, "retry form should render");
  fillForm(failingForm, "失败任务", "失败内容");
  const failedPost = deferred();
  posts.push(failedPost);
  await sb.fire(panel, "submit", { target: failingForm });
  await settlePromises();
  failedPost.reject(new Error("boom"));
  await settlePromises(20);
  assert.ok(nodeText(panel).includes("创建失败：boom"), "current form failure should show error");
  assert.equal(failingForm.querySelector('button[type="submit"]').disabled, false, "connected submit button should re-enable after failure");
}

/* ------------------------------------------------------------------ *
 * 8. Playground: failed newSession/send must preserve state/draft.
 * ------------------------------------------------------------------ */
function createPlaygroundSandbox() {
  const elements = new Map();
  const wsInstances = [];
  function makeElement(id, tagName = "div") {
    return {
      id,
      tagName: tagName.toUpperCase(),
      value: "",
      textContent: "",
      _innerHTML: "",
      children: [],
      className: "",
      scrollTop: 0,
      scrollHeight: 0,
      onclick: null,
      listeners: {},
      get innerHTML() { return this._innerHTML; },
      set innerHTML(value) { this._innerHTML = String(value == null ? "" : value); this.children = []; },
      appendChild(child) { this.children.push(child); return child; },
      addEventListener(type, fn) { if (!this.listeners[type]) this.listeners[type] = []; this.listeners[type].push(fn); },
    };
  }
  function el(id) {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
  }
  el("model").value = "deepseek-flash";
  el("workspace").value = "/w";
  el("mode").value = "full";
  el("effort").value = "high";

  const document = {
    getElementById(id) { return el(id); },
    createElement(tag) { return makeElement("", tag); },
  };
  class FakeWebSocket {
    constructor(url) {
      this.url = String(url);
      this.closed = false;
      this.onopen = null;
      this.onclose = null;
      this.onerror = null;
      this.onmessage = null;
      wsInstances.push(this);
    }
    close() {
      this.closed = true;
      if (typeof this.onclose === "function") this.onclose({ code: 1000 });
    }
  }
  const fetchCalls = [];
  let handler = (url, init = {}) => {
    const method = String(init.method || "GET").toUpperCase();
    if (url === "/api/models" && method === "GET") {
      return jsonResponse({
        models: [{ id: "deepseek-flash", name: "DeepSeek Flash", provider: "DeepSeek" }],
        source: "catalog",
      });
    }
    if (url === "/api/sessions" && method === "POST") return jsonResponse({ id: "initial-session" });
    return jsonResponse({ ok: true });
  };
  function jsonResponse(data, status = 200, statusText = "") {
    return {
      ok: status >= 200 && status < 300,
      status,
      statusText: statusText || (status >= 400 ? "HTTP " + status : "OK"),
      async json() { return data; },
    };
  }
  const context = {
    console: { log() {}, info() {}, error() {}, warn() {}, debug() {} },
    document,
    fetch: async (url, init = {}) => {
      fetchCalls.push({ url: String(url), method: String(init.method || "GET").toUpperCase(), body: init.body });
      return handler(String(url), init);
    },
    WebSocket: FakeWebSocket,
    location: { protocol: "http:", host: "127.0.0.1:8787" },
    setTimeout, clearTimeout, URL, JSON, Date,
  };
  context.window = context;
  context.globalThis = context;
  const scriptMatch = PLAYGROUND_HTML.match(/<script>([\s\S]*?)<\/script>/);
  assert.ok(scriptMatch, "playground inline script should exist");
  vm.createContext(context);
  vm.runInContext(scriptMatch[1], context, { filename: "backend/playground/index.html#script" });
  return {
    context,
    el,
    wsInstances,
    fetchCalls,
    jsonResponse,
    setHandler(fn) { handler = fn; },
    eval(code) { return vm.runInContext(code, context); },
    run(code) { return vm.runInContext(code, context); },
    async flush() {
      for (let i = 0; i < 12; i += 1) await new Promise(resolve => setImmediate(resolve));
    },
  };
}

async function testPlaygroundFailureStatePreservation() {
  const sb = createPlaygroundSandbox();
  await sb.flush();
  assert.equal(sb.el("status").textContent, "会话已创建", "auto-bootstrap should create initial session");
  assert.equal(sb.eval("sessionId"), "initial-session");
  assert.equal(sb.wsInstances.length, 1);

  // newSession failure: old session, ws, log, seq and seen must stay untouched.
  const oldWs = sb.wsInstances[sb.wsInstances.length - 1];
  sb.setHandler((url, init = {}) => {
    if (url === "/api/sessions" && String(init.method || "GET").toUpperCase() === "POST") {
      return sb.jsonResponse({ detail: "创建会话被拒绝" }, 500, "Server Error");
    }
    return sb.jsonResponse({ ok: true });
  });
  sb.eval("lastSeq = 7; seen.add(42); activeAssistant = { marker: 'keep' };");
  sb.el("log").innerHTML = "<div>旧日志</div>";
  await sb.run("newSession()");
  await sb.flush();
  assert.equal(oldWs.closed, false, "failed newSession must not close current websocket");
  assert.equal(sb.el("log").innerHTML, "<div>旧日志</div>", "failed newSession must preserve log");
  assert.equal(sb.eval("sessionId"), "initial-session", "failed newSession must keep session id");
  assert.equal(sb.eval("lastSeq"), 7, "failed newSession must keep lastSeq");
  assert.equal(sb.eval("seen.has(42)"), true, "failed newSession must keep seen seqs");
  assert.equal(sb.eval("activeAssistant && activeAssistant.marker"), "keep");
  assert.ok(sb.el("status").textContent.startsWith("创建失败"), "status should report create failure");
  assert.equal(sb.wsInstances.length, 1, "failed newSession must not open a websocket");

  // newSession success: old ws detached/closed, log/seq/seen reset, new socket connected.
  sb.eval("lastSeq = 9; seen.add(7); activeAssistant = { marker: 'clear' };");
  sb.el("log").innerHTML = "<div>旧日志</div>";
  sb.setHandler((url, init = {}) => {
    if (url === "/api/sessions" && String(init.method || "GET").toUpperCase() === "POST") {
      return sb.jsonResponse({ id: "s-new" });
    }
    return sb.jsonResponse({ ok: true });
  });
  await sb.run("newSession()");
  await sb.flush();
  assert.equal(oldWs.closed, true, "successful newSession should close old websocket");
  assert.equal(oldWs.onclose, null, "old websocket handlers should be detached before close");
  assert.equal(sb.el("log").innerHTML, "", "successful newSession should clear log");
  assert.equal(sb.eval("sessionId"), "s-new");
  assert.equal(sb.eval("lastSeq"), 0);
  assert.equal(sb.eval("seen.size"), 0);
  assert.equal(sb.eval("activeAssistant"), null);
  assert.equal(sb.wsInstances.length, 2, "successful newSession should connect new websocket");
  assert.ok(sb.wsInstances[1].url.endsWith("/ws/sessions/s-new?after=0"), "new socket URL should use new session");
  assert.equal(sb.el("status").textContent, "会话已创建");

  // send failure: restore draft and assistant pointer, show error.
  sb.el("log").innerHTML = "";
  sb.el("text").value = "  原始草稿  ";
  sb.eval("activeAssistant = { marker: 'keep' };");
  sb.setHandler((url, init = {}) => {
    if (url === "/api/sessions/s-new/messages" && String(init.method || "GET").toUpperCase() === "POST") {
      return sb.jsonResponse({ detail: "写入失败" }, 500, "Server Error");
    }
    return sb.jsonResponse({ ok: true });
  });
  await sb.run("send()");
  await sb.flush();
  assert.equal(sb.el("text").value, "  原始草稿  ", "failed send should restore original draft");
  assert.equal(sb.eval("activeAssistant && activeAssistant.marker"), "keep", "failed send should restore activeAssistant");
  const failedNode = sb.el("log").children[sb.el("log").children.length - 1];
  assert.ok(failedNode && failedNode.innerHTML.includes("发送失败"), "failed send should log error");
  assert.ok(failedNode.innerHTML.includes("写入失败"), "failed send should include error detail");

  // send failure while user typed new text must not clobber the new text.
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  sb.el("log").innerHTML = "";
  sb.el("text").value = "旧草稿";
  sb.setHandler((url, init = {}) => {
    if (url === "/api/sessions/s-new/messages" && String(init.method || "GET").toUpperCase() === "POST") {
      return pending.then(() => sb.jsonResponse({ detail: "排队失败" }, 500));
    }
    return sb.jsonResponse({ ok: true });
  });
  const pendingSend = sb.run("send()");
  await sb.flush();
  sb.el("text").value = "新输入";
  release();
  await pendingSend;
  await sb.flush();
  assert.equal(sb.el("text").value, "新输入", "failed send must not overwrite newly typed draft");

  // send success (queued): clears textarea and shows queued tool note.
  sb.el("log").innerHTML = "";
  sb.el("text").value = "排队消息";
  sb.eval("activeAssistant = null;");
  sb.setHandler((url, init = {}) => {
    if (url === "/api/sessions/s-new/messages" && String(init.method || "GET").toUpperCase() === "POST") {
      return sb.jsonResponse({ queued: true });
    }
    return sb.jsonResponse({ ok: true });
  });
  await sb.run("send()");
  await sb.flush();
  assert.equal(sb.el("text").value, "", "successful send should clear textarea");
  const okNode = sb.el("log").children[sb.el("log").children.length - 1];
  assert.ok(okNode && okNode.textContent.includes("消息已排队"), "queued send should show queued note");
}

/* ------------------------------------------------------------------ */

await test("historical replay notices are suppressed", testHistoricalReplaySuppressesNotices);
await test("freshness survives client clock skew", testFreshEventUsesServerClock);
await test("schedule form survives late list response", testScheduleListFormRace);
await test("schedule load/action failures are handled", testScheduleFailures);
await test("schedule submit completion only touches current form", testScheduleSubmitStaysOnCurrentForm);
await test("schedule submit refreshes current form", testScheduleSubmitRefreshesCurrentForm);
await test("session route clears stale queue on session change", testRouteQueueClearing);
await test("missing key precheck does not block busy stop intent", testStopIntentNotBlockedByMissingKey);
await test("websocket 1008 stops reconnect loop", testPolicyViolationCloseStopsReconnect);
await test("thinking seconds finalize before steps clear", testThinkingSecondsFinalizeOnInterrupt);
await test("playground preserves state on newSession/send failure", testPlaygroundFailureStatePreservation);

if (failures.length) {
  console.error(`\n${passed} passed, ${failures.length} failed`);
  for (const failure of failures) console.error("FAILED: " + failure.name);
  process.exit(1);
}
console.log(`\n${passed} passed, 0 failed`);
