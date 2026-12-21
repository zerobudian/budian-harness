#!/usr/bin/env node
/*
 * Integration regressions for the remaining UI audit fixes:
 *  1. budian:usage producer wired from real token-usage loads into greeting.js;
 *  2. desktop sidebar cannot collide with an open right inspector;
 *  3. switching to home resets stale bridge busy/clock/active-run/queue state,
 *     old-run events stay off home, and returning restores the session state;
 *  4. programmatic #prompt changes in api-bridge.js re-run resizePrompt.
 *
 * Uses the real dist/*.js in Node VM through phase3_harness.js; no server needed.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { createHarness } = require("../tests/fixtures/phase3_harness.js");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const DIST = path.join(ROOT, "dist");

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

function freezeAfternoon(h) {
  h.evalInContext(`
    (() => {
      const RealDate = Date;
      const fixed = new RealDate(2026, 11, 21, 15, 0, 0).getTime();
      class FixedDate extends RealDate {
        constructor(...args) { if (args.length) super(...args); else super(fixed); }
        static now() { return fixed; }
      }
      Date = FixedDate;
    })();
  `);
}

async function bootBridge(options = {}) {
  const h = createHarness();
  if (options.fixDate) freezeAfternoon(h);
  if (typeof options.beforeLoad === "function") await options.beforeLoad(h);
  const sessions = options.sessions || [
    { id: "s1", title: "S1", workspace: "/w" },
    { id: "s2", title: "S2", workspace: "/w" },
  ];
  const queueRows = options.queueRows || [];

  h.setFetchHandler(async call => {
    if (typeof options.beforeFetch === "function") {
      const custom = await options.beforeFetch(call, h);
      if (custom !== undefined) return custom;
    }
    if (call.url === "/api/health") return h.respondJson({ ok: true, provider: "router", api_key_configured: true });
    if (call.url === "/api/models") return h.respondJson({ models: [{ id: "deepseek-flash", name: "DeepSeek Flash" }], source: "catalog" });
    if (call.url === "/api/sessions" && call.method === "GET") return h.respondJson({ sessions });
    if (call.url === "/api/providers") return h.respondJson({ providers: [] });
    if (call.url.includes("/queue?status=queued")) return h.respondJson({ messages: queueRows });
    if (call.method === "POST" && /\/messages$/.test(call.url)) return h.respondJson({ message_id: "mid" });
    if (call.method === "POST" && /\/compact$/.test(call.url)) return h.respondJson({ triggered: true, before_tokens: 10, after_tokens: 5 });
    return h.respondJson({ ok: true });
  });

  for (const name of (options.scripts || ["i18n.js", "app.js", "api-bridge.js"])) h.loadScript(name);
  h.bootDocument();
  await h.flushMicrotasks(options.flush === undefined ? 30 : options.flush);
  return h;
}

async function switchToSessionViaClick(h, sid) {
  h.fireDocument("click", { target: actionTarget("session", sid) });
  await h.flushMicrotasks(16);
}

function clickHome(h) {
  h.fireDocument("click", { target: actionTarget("home") });
  return h.flushMicrotasks(16);
}

/* ------------------------------------------------------------------ *
 * 1. budian:usage producer + greeting
 * ------------------------------------------------------------------ */
async function testUsageProducerCrossesGreetingThreshold() {
  let usage = { data: { total_tokens: 0, counted_steps: 0 }, status: 200 };
  let details = { data: { total_tokens: 0, counted_steps: 0, extra: "keep" }, status: 200 };
  const h = await bootBridge({
    fixDate: true,
    scripts: ["i18n.js", "app.js", "api-bridge.js", "model-picker.js", "greeting.js", "settings-page.js"],
    beforeFetch(call, harness) {
      if (call.url === "/api/settings/token-usage") return harness.respondJson(usage.data, usage.status);
      if (call.url.startsWith("/api/settings/token-usage-details")) return harness.respondJson(details.data, details.status);
      if (call.url === "/api/usage") return harness.respondJson({ usage: { total_tokens: 2000000 } });
      if (call.url === "/api/settings/basic") return harness.respondJson({ custom_instructions: "" });
      return undefined;
    },
  });

  assert.equal(h.evalInContext("typeof providerApi"), "function");
  assert.equal(h.evalInContext("providerApi.__budianGreetingUsage"), true, "providerApi should be wrapped after DOMContentLoaded");
  assert.equal(h.evalInContext(`document.getElementById('app').classList.contains('home-mode')`), true, "home page should be in home-mode");

  h.evalInContext(`
    window.__usageEvents = [];
    document.addEventListener("budian:usage", event => {
      window.__usageEvents.push(event && event.detail ? event.detail.totalTokens : null);
    });
  `);
  const greetingText = () => h.evalInContext(`document.getElementById('greeting').querySelector('.greeting-measure').textContent`);
  const events = () => JSON.parse(h.evalInContext("JSON.stringify(window.__usageEvents)"));
  const loadUsage = async (data, status = 200) => {
    usage = { data, status };
    await h.evalAsync("refreshTokenUsage()");
    await h.flushMicrotasks(4);
  };

  assert.equal(greetingText(), "下午好呀", "fixed afternoon greeting starts as the default Chinese copy");

  // Language event still refreshes the greeting immediately.
  h.evalInContext(`document.documentElement.lang = "en"; document.dispatchEvent(new CustomEvent("budian:language", { detail: { lang: "en" } }));`);
  assert.equal(greetingText(), "Good afternoon!");
  h.evalInContext(`document.documentElement.lang = "zh-CN"; document.dispatchEvent(new CustomEvent("budian:language", { detail: { lang: "zh" } }));`);
  assert.equal(greetingText(), "下午好呀");

  await loadUsage({ total_tokens: 0, counted_steps: 0 });
  assert.deepEqual(events(), [0], "first valid usage response dispatches one event");
  assert.equal(greetingText(), "下午好呀");

  await loadUsage({ total_tokens: 999999, counted_steps: 2 });
  assert.deepEqual(events(), [0, 999999]);
  assert.equal(greetingText(), "下午好呀", "below-threshold usage must not change the greeting");

  await loadUsage({ total_tokens: 1000000, counted_steps: 3 });
  assert.deepEqual(events(), [0, 999999, 1000000]);
  assert.equal(greetingText(), "Let's Go!", "crossing the 1,000,000 threshold refreshes the home greeting");

  await loadUsage({ total_tokens: 1000000, counted_steps: 3 });
  assert.deepEqual(events(), [0, 999999, 1000000], "duplicate total is not re-dispatched");

  await loadUsage({ total_tokens: -1, counted_steps: 3 });
  await loadUsage({ total_tokens: 1000000.5, counted_steps: 3 });
  await loadUsage({ total_tokens: "2000000", counted_steps: 3 });
  await loadUsage({ total_tokens: 3000000, counted_steps: 3 }, 500);
  assert.deepEqual(events(), [0, 999999, 1000000], "invalid/negative/non-safe/failed payloads are ignored");

  await h.evalAsync(`providerApi("/api/usage")`);
  assert.deepEqual(events(), [0, 999999, 1000000], "/api/usage is not a greeting usage source");

  details = { data: { total_tokens: 1000000, counted_steps: 4, extra: "keep" }, status: 200 };
  const detailResult = await h.evalAsync(`providerApi("/api/settings/token-usage-details?tz_offset=-480")`);
  assert.equal(detailResult.ok, true);
  assert.equal(detailResult.data.extra, "keep", "wrapper returns the original result unchanged");
  assert.deepEqual(events(), [0, 999999, 1000000], "same total from details endpoint still dedupes");
}

async function testUsageProducerWorksFromDetailsEndpoint() {
  let details = { data: { total_tokens: 1000000, counted_steps: 5 }, status: 200 };
  const h = await bootBridge({
    fixDate: true,
    scripts: ["i18n.js", "app.js", "api-bridge.js", "model-picker.js", "greeting.js"],
    beforeFetch(call, harness) {
      if (call.url.startsWith("/api/settings/token-usage-details")) return harness.respondJson(details.data, details.status);
      return undefined;
    },
  });
  h.evalInContext(`
    window.__usageEvents = [];
    document.addEventListener("budian:usage", event => window.__usageEvents.push(event.detail.totalTokens));
  `);
  const result = await h.evalAsync(`providerApi("/api/settings/token-usage-details?tz_offset=0")`);
  await h.flushMicrotasks(4);
  assert.equal(result.data.total_tokens, 1000000);
  assert.deepEqual(JSON.parse(h.evalInContext("JSON.stringify(window.__usageEvents)")), [1000000]);
  assert.equal(
    h.evalInContext(`document.getElementById('greeting').querySelector('.greeting-measure').textContent`),
    "Let's Go!",
  );
}

/* ------------------------------------------------------------------ *
 * 2. Desktop sidebar / inspector layout guard
 * ------------------------------------------------------------------ */
async function testSidebarLayoutKeepsRightInspectorClear() {
  const css = fs.readFileSync(path.join(DIST, "zd-home-shell.css"), "utf8");
  assert.ok(
    css.includes("@media (min-width: 911px)"),
    "desktop-only guard is required so narrow breakpoints keep their two-column layout",
  );
  const blockMatch = /@media \(min-width: 911px\) \{([\s\S]*?)\n\}/.exec(css);
  assert.ok(blockMatch, "missing min-width:911px media block");
  const block = blockMatch[1];
  assert.ok(block.includes("#app:not(.hide-right):not(.hide-left)"), "guard must apply only with both panels open");
  assert.ok(block.includes("clamp(0px, var(--left, var(--zd-sidebar-width, 264px)), calc(100vw - 24px))"));
  assert.ok(block.includes("max(0px, calc(100vw - var(--right) - 24px))"));
  assert.ok(block.includes("minmax(0, 1fr)"));
  assert.ok(block.includes("var(--right);"));
  assert.ok(
    css.includes("clamp(0px, var(--left, var(--zd-sidebar-width, 264px)), calc(100vw - 24px))"),
    "base clamp contract remains",
  );
  assert.ok(css.includes("#app.hide-right {\n  grid-template-columns:"), "right-closed behavior remains independent");
  assert.ok(css.includes("@media (max-width: 910px)"));
  assert.ok(css.includes("@media (max-width: 650px)"));
  assert.ok(!css.includes("!important"));

  // Numeric layout model of the CSS tracks at desktop widths.
  const columns = ({ vw, left, right, hideLeft = false, hideRight = false }) => {
    if (vw <= 650) return { left: 0, main: vw, right: 0 };
    if (vw <= 910) {
      if (hideLeft) return { left: 0, main: vw, right: 0 };
      const l = Math.min(Math.max(0, left), vw - 24);
      return { left: l, main: vw - l, right: 0 };
    }
    if (hideLeft && hideRight) return { left: 0, main: vw, right: 0 };
    if (hideLeft) return { left: 0, main: vw - right, right };
    const base = Math.min(Math.max(0, left), vw - 24);
    if (hideRight) return { left: base, main: vw - base, right: 0 };
    const guarded = Math.min(base, Math.max(0, vw - right - 24));
    return { left: guarded, main: vw - guarded - right, right };
  };

  const open = columns({ vw: 1280, left: 1256, right: 322 });
  assert.equal(open.left, 934, "wide stored sidebar is capped to leave right inspector + 24px gutter");
  assert.equal(open.main, 24);
  assert.equal(open.left + open.main + open.right, 1280);
  assert.ok(open.left <= 1280 - 322 - 24, "sidebar never collides with the open right panel");

  const normal = columns({ vw: 1280, left: 300, right: 322 });
  assert.deepEqual(normal, { left: 300, main: 658, right: 322 });
  const closed = columns({ vw: 1280, left: 1256, right: 322, hideRight: true });
  assert.deepEqual(closed, { left: 1256, main: 24, right: 0 }, "right-closed sidebar keeps its old full-width behavior");
  const leftHidden = columns({ vw: 1280, left: 500, right: 500, hideLeft: true });
  assert.deepEqual(leftHidden, { left: 0, main: 780, right: 500 });
  const narrow = columns({ vw: 800, left: 1256, right: 322 });
  assert.equal(narrow.left, 776, "<=910px still uses the two-column clamp without subtracting the inspector");
  assert.equal(narrow.main, 24);
  assert.equal(narrow.right, 0);
}

/* ------------------------------------------------------------------ *
 * 3. Home clears stale run UI; old events stay off home; return restores
 * ------------------------------------------------------------------ */
async function testHomeClearsAndRestoresRunState() {
  const state = {
    queueRows: [{ id: "q1", text: "后台队列一" }],
    queueRequests: [],
  };
  const h = await bootBridge({
    beforeFetch(call, harness) {
      const match = /^\/api\/sessions\/([^/]+)\/queue\?status=queued$/.exec(call.url);
      if (!match) return undefined;
      state.queueRequests.push(decodeURIComponent(match[1]));
      return harness.respondJson({ messages: state.queueRows.slice() });
    },
  });
  await switchToSessionViaClick(h, "s1");
  assert.equal(h.evalInContext("active"), "s1");
  assert.equal(h.evalInContext("isHome"), false);
  const ws = h.wsInstances.filter(item => item.url.includes("/ws/sessions/s1")).at(-1);
  assert.ok(ws, "expected ws for s1");
  assert.deepEqual(JSON.parse(h.evalInContext("JSON.stringify(queue)")), ["后台队列一"]);

  h.evalInContext(`
    window.__clock = { start: 0, stop: 0 };
    window.startRunClock = (function (orig) {
      return function () { window.__clock.start += 1; return orig.apply(this, arguments); };
    })(window.startRunClock);
    window.stopRunClock = (function (orig) {
      return function () { window.__clock.stop += 1; return orig.apply(this, arguments); };
    })(window.stopRunClock);
  `);
  const run1At = "2026-12-21T02:00:00.000Z";
  ws.message({ type: "run.started", seq: 1, created_at: run1At, data: { run_id: "r1", model: "m1" } });
  ws.message({ type: "run.status", seq: 2, created_at: run1At, data: { status: "running", run_id: "r1", message_id: "a1", step: 0 } });
  await h.flushMicrotasks(10);
  assert.equal(h.evalInContext("busy"), true);
  assert.ok(h.evalInContext("runStartedAt") > 0);
  assert.ok(h.evalInContext("runClock") !== null);
  assert.ok(h.evalInContext("activeRunMessage") !== null);
  assert.ok(h.evalInContext("window.__clock.start") >= 1);

  await clickHome(h);
  const stopAfterHome = h.evalInContext("window.__clock.stop");
  assert.equal(h.evalInContext("isHome"), true);
  assert.equal(h.evalInContext("busy"), false, "home must clear busy even when the old run is active");
  assert.equal(h.evalInContext("runStartedAt"), null);
  assert.equal(h.evalInContext("runClock"), null, "home must stop the run clock interval");
  assert.equal(h.evalInContext("activeRunMessage"), null);
  assert.deepEqual(JSON.parse(h.evalInContext("JSON.stringify(queue)")), [], "home clears stale local queue");
  assert.equal(h.evalInContext(`document.getElementById('queue').hidden`), true);
  assert.ok(stopAfterHome >= 1, "stopRunClock should have been called on home");

  // Old-run events while on home update session data but never touch home UI/state.
  h.evalInContext(`
    window.__renderCalls = 0;
    const __origRenderFeed = window.renderFeed;
    window.renderFeed = function () { window.__renderCalls += 1; return __origRenderFeed.apply(this, arguments); };
    document.getElementById('toast').textContent = '';
    document.getElementById('liveNote').textContent = '';
  `);
  const beforeClock = h.evalInContext("JSON.stringify(window.__clock)");
  ws.message({
    type: "assistant.delta", seq: 3, created_at: "2026-12-21T02:00:05.000Z",
    data: { run_id: "r1", message_id: "a1", text: "后台流式片段" },
  });
  await h.flushMicrotasks(10);
  assert.equal(h.evalInContext("busy"), false, "old-run delta must not relight busy on home");
  assert.equal(h.evalInContext("runStartedAt"), null);
  assert.equal(h.evalInContext("runClock"), null);
  assert.equal(h.evalInContext("activeRunMessage"), null);
  assert.equal(h.evalInContext("window.__renderCalls"), 0, "old-run delta must not schedule home renders");
  assert.equal(h.evalInContext("window.__clock.stop"), JSON.parse(beforeClock).stop, "old-run delta must not restart clock");

  const homeContextBefore = h.evalInContext("contextTokens");
  ws.message({
    type: "context.updated", seq: 4, created_at: "2026-12-21T02:00:06.000Z",
    data: { used_tokens: 4242 },
  });
  await h.flushMicrotasks(10);
  assert.equal(h.evalInContext("contextTokens"), homeContextBefore, "old-run context update must not change the global home context state");
  assert.equal(h.evalInContext(`sessions.find(item => item.id === 's1').contextTokens`), 4242, "old-run context still lands on the sid data");

  ws.message({
    type: "run.completed", seq: 5, created_at: "2026-12-21T02:00:08.000Z",
    data: { run_id: "r1", message_id: "a1", duration_ms: 8000 },
  });
  await h.flushMicrotasks(10);
  assert.equal(h.evalInContext("busy"), false);
  assert.equal(h.evalInContext("activeRunMessage"), null);
  assert.equal(h.evalInContext("window.__renderCalls"), 0, "old-run terminal event must not render home");
  assert.equal(h.evalInContext(`document.getElementById('liveNote').textContent`), "", "old-run completion must not announce on home");
  assert.equal(h.evalInContext(`document.getElementById('toast').textContent`), "", "old-run terminal event must not toast on home");
  const oldSession = JSON.parse(h.evalInContext(`
    JSON.stringify((() => {
      const session = sessions.find(item => item.id === 's1');
      const message = session.messages.find(item => item && item.id === 'a1');
      return { text: message && message.text, streaming: message && message.streaming, status: message && message.runStatus };
    })())
  `));
  assert.equal(oldSession.text, "后台流式片段", "old-run data still updates the old session for later return");
  assert.equal(oldSession.streaming, false);
  assert.equal(oldSession.status, "completed");

  // Returning after the background run finished restores an idle session and refreshes its queue.
  state.queueRows = [{ id: "q2", text: "后台队列二" }];
  const returnsBefore = state.queueRequests.length;
  await switchToSessionViaClick(h, "s1");
  assert.equal(h.evalInContext("isHome"), false);
  assert.equal(h.evalInContext("busy"), false, "finished background run returns idle");
  assert.equal(h.evalInContext("runStartedAt"), null);
  assert.equal(h.evalInContext("runClock"), null);
  assert.equal(h.evalInContext("activeRunMessage"), null);
  assert.ok(state.queueRequests.length > returnsBefore, "returning to the session refreshes its queue");
  assert.deepEqual(JSON.parse(h.evalInContext("JSON.stringify(queue)")), ["后台队列二"]);

  // Start a second run and verify returning mid-run restores busy/clock/message.
  const run2At = "2026-12-21T02:10:00.000Z";
  ws.message({ type: "run.started", seq: 6, created_at: run2At, data: { run_id: "r2", model: "m1" } });
  ws.message({ type: "run.status", seq: 7, created_at: run2At, data: { status: "running", run_id: "r2", message_id: "a2", step: 0 } });
  await h.flushMicrotasks(10);
  assert.equal(h.evalInContext("busy"), true);
  assert.ok(h.evalInContext("activeRunMessage") !== null);

  await clickHome(h);
  assert.equal(h.evalInContext("busy"), false);
  state.queueRows = [{ id: "q3", text: "运行中队列" }];
  const activeStartsBefore = h.evalInContext("window.__clock.start");
  await switchToSessionViaClick(h, "s1");
  assert.equal(h.evalInContext("busy"), true, "returning to an active run restores busy");
  assert.equal(h.evalInContext("runStartedAt"), Date.parse(run2At), "active run elapsed origin is restored");
  assert.ok(h.evalInContext("runClock") !== null, "active run clock restarts");
  assert.equal(h.evalInContext("activeRunMessage && activeRunMessage.id"), "a2", "active run message is restored");
  assert.ok(h.evalInContext("window.__clock.start") > activeStartsBefore, "startRunClock called on return");
  assert.deepEqual(JSON.parse(h.evalInContext("JSON.stringify(queue)")), ["运行中队列"]);
}

/* ------------------------------------------------------------------ *
 * 4. Programmatic prompt changes recompute height
 * ------------------------------------------------------------------ */
function installResizeSpy(h) {
  h.evalInContext(`
    window.__resizeCalls = 0;
    window.__origResizePrompt = window.resizePrompt;
    window.resizePrompt = function () {
      window.__resizeCalls += 1;
      return window.__origResizePrompt.apply(this, arguments);
    };
  `);
}
const resizeCalls = h => h.evalInContext("window.__resizeCalls");

async function testSendSuccessAndFailureResizePrompt() {
  const state = { messageStatus: 200, messageData: { message_id: "m1" }, posts: 0 };
  const h = await bootBridge({
    beforeFetch(call, harness) {
      if (call.method === "POST" && call.url === "/api/sessions/s1/messages") {
        state.posts += 1;
        return harness.respondJson(state.messageData, state.messageStatus);
      }
      return undefined;
    },
  });
  await switchToSessionViaClick(h, "s1");
  installResizeSpy(h);
  const prompt = h.getElementById("prompt");

  prompt.value = "hello world";
  prompt.style.height = "160px";
  const beforeSuccess = resizeCalls(h);
  await h.evalAsync("window.send()");
  await h.flushMicrotasks(8);
  assert.equal(prompt.value, "", "successful send clears the prompt");
  assert.equal(prompt.style.height, "auto", "clearing the prompt resets its measured height");
  assert.ok(resizeCalls(h) > beforeSuccess, "resizePrompt runs after clearing #prompt");
  assert.equal(state.posts, 1);

  // Failure restores the draft and resizes again. New run/session state first.
  const h2 = await bootBridge({
    beforeFetch(call, harness) {
      if (call.method === "POST" && call.url === "/api/sessions/s1/messages") {
        return harness.respondJson({ detail: "send failed" }, 500);
      }
      return undefined;
    },
  });
  await switchToSessionViaClick(h2, "s1");
  installResizeSpy(h2);
  const prompt2 = h2.getElementById("prompt");
  prompt2.value = "keep this draft";
  prompt2.style.height = "160px";
  const beforeFailure = resizeCalls(h2);
  await h2.evalAsync("window.send()");
  await h2.flushMicrotasks(8);
  assert.equal(prompt2.value, "keep this draft", "failed send restores the original draft");
  assert.equal(prompt2.style.height, "auto", "restoring the draft resets its measured height");
  assert.ok(resizeCalls(h2) >= beforeFailure + 2, "both clear and restore resize #prompt");
}

async function testPlanAndBusyQueueResizePrompt() {
  const h = await bootBridge({
    beforeFetch(call, harness) {
      if (call.method === "POST" && call.url === "/api/sessions/s1/messages") {
        return harness.respondJson({ message_id: "m1" }, 200);
      }
      return undefined;
    },
  });
  await switchToSessionViaClick(h, "s1");
  installResizeSpy(h);
  const prompt = h.getElementById("prompt");

  prompt.value = "/plan";
  prompt.style.height = "160px";
  let before = resizeCalls(h);
  await h.evalAsync("window.send()");
  await h.flushMicrotasks(8);
  assert.equal(prompt.value, "/plan ", "/plan expands to a draft command");
  assert.equal(prompt.style.height, "auto", "/plan resizes the prompt after setting the command");
  assert.ok(resizeCalls(h) > before);

  // Put the visible session in a live run, then queue a message (clear + failure restore).
  const ws = h.wsInstances.filter(item => item.url.includes("/ws/sessions/s1")).at(-1);
  ws.message({ type: "run.started", seq: 1, created_at: "2026-12-21T02:20:00.000Z", data: { run_id: "rq", model: "m1" } });
  ws.message({ type: "run.status", seq: 2, created_at: "2026-12-21T02:20:00.000Z", data: { status: "running", run_id: "rq", message_id: "aq", step: 0 } });
  await h.flushMicrotasks(8);
  assert.equal(h.evalInContext("busy"), true);

  prompt.value = "排队内容";
  prompt.style.height = "160px";
  before = resizeCalls(h);
  await h.evalAsync("window.send()");
  await h.flushMicrotasks(8);
  assert.equal(prompt.value, "", "busy enqueue clears the prompt draft");
  assert.equal(prompt.style.height, "auto");
  assert.ok(resizeCalls(h) > before);

  // Next busy enqueue rejects: restore original draft and resize once more.
  const h2 = await bootBridge({
    beforeFetch(call, harness) {
      if (call.method === "POST" && call.url === "/api/sessions/s1/messages") {
        return harness.respondJson({ detail: "queue failed" }, 500);
      }
      return undefined;
    },
  });
  await switchToSessionViaClick(h2, "s1");
  installResizeSpy(h2);
  const prompt2 = h2.getElementById("prompt");
  const ws2 = h2.wsInstances.filter(item => item.url.includes("/ws/sessions/s1")).at(-1);
  ws2.message({ type: "run.started", seq: 1, created_at: "2026-12-21T02:20:00.000Z", data: { run_id: "rq2", model: "m1" } });
  await h2.flushMicrotasks(8);
  prompt2.value = "失败排队";
  prompt2.style.height = "160px";
  const beforeRetry = resizeCalls(h2);
  await h2.evalAsync("window.send()");
  await h2.flushMicrotasks(8);
  assert.equal(prompt2.value, "失败排队", "failed enqueue restores the draft");
  assert.equal(prompt2.style.height, "auto");
  assert.ok(resizeCalls(h2) >= beforeRetry + 2, "failed enqueue resizes after clear and restore");

  const bridge = fs.readFileSync(path.join(DIST, "api-bridge.js"), "utf8");
  const directAssignments = [...bridge.matchAll(/promptEl\.value\s*=(?!=)/g)];
  assert.equal(directAssignments.length, 1, "only setPromptValue may assign promptEl.value directly");
  assert.ok(bridge.includes("promptEl.value = value;\n    resizePromptAfterProgrammaticChange();"));
}

await test("budian:usage producer feeds greeting and dedupes safely", testUsageProducerCrossesGreetingThreshold);
await test("budian:usage details endpoint also feeds greeting", testUsageProducerWorksFromDetailsEndpoint);
await test("desktop sidebar geometry leaves the right inspector clear", testSidebarLayoutKeepsRightInspectorClear);
await test("home clears stale run UI and restores session run state", testHomeClearsAndRestoresRunState);
await test("send success/failure resizes prompt after programmatic changes", testSendSuccessAndFailureResizePrompt);
await test("/plan and busy queueing resize prompt; no direct assignment escapes helper", testPlanAndBusyQueueResizePrompt);

if (failures.length) {
  console.error(`\n${failures.length} failed, ${passed} passed`);
  process.exit(1);
}
console.log(`\n${passed} passed, 0 failed`);
