#!/usr/bin/env node
/* Regression coverage for chunk-26 usage-page / xiaolan desktop pet / ui.css fixes.
 * Run: node backend/scripts/test-audit-usage-xiaolan.mjs
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const DIST = path.join(ROOT, 'dist');
const read = (name) => fs.readFileSync(path.join(DIST, name), 'utf8');

const tests = [];
const test = (name, fn) => tests.push({ name, fn });
const tick = () => new Promise((resolve) => setImmediate(resolve));
const flush = async (times = 6) => { for (let i = 0; i < times; i++) await tick(); };
const deferred = () => {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
};

function extractRule(css, selector) {
  const index = css.indexOf(selector);
  assert.ok(index >= 0, `missing CSS selector: ${selector}`);
  const open = css.indexOf('{', index);
  const close = css.indexOf('}', open);
  return css.slice(open + 1, close);
}

/* ------------------------------------------------------------------ *
 * CSS: send button cascade, prompt 16px override, dead gold bar rule
 * ------------------------------------------------------------------ */
test('ui.css: send button stays 28px ink circle without later accent override', () => {
  const css = read('ui.css');
  assert.match(css, /\.send,\s*\.home-mode \.send\s*\{[^}]*width:\s*28px;\s*height:\s*28px;/);
  assert.match(css, /\.send\s*\{[^}]*background:\s*var\(--ink\)/);
  assert.match(css, /:root\[data-theme="dark"\] \.send\s*\{[^}]*background:\s*#e6e6ef/);
  assert.match(css, /\.send::before\s*\{\s*content:"";\s*position:absolute;\s*inset:-8px -8px -8px -4px;\s*border-radius:50%;\s*\}/);
  assert.doesNotMatch(css, /\.composer \.send\s*\{[^}]*(?:width:\s*34px|background:\s*var\(--accent\))/);
  assert.doesNotMatch(css, /\.composer \.send:hover\s*\{/);
});

test('ui.css: iOS/mobile prompt override restores effective 16px without touching desktop 14px', () => {
  const css = read('ui.css');
  const density = '#prompt, .home-mode #prompt, .chat-mode #prompt, .composer textarea { font-size:14px; line-height:1.55; }';
  const densityAt = css.indexOf(density);
  assert.ok(densityAt >= 0, 'density layer prompt rule must stay');
  const tail = css.slice(densityAt + density.length);
  assert.match(tail, /@supports \(-webkit-touch-callout: none\)\s*\{\s*:root #app \.composer #prompt,\s*:root #app \.composer #prompt:focus\s*\{\s*font-size:16px;\s*\}\s*\}/);
  assert.match(tail, /@media \(max-width:650px\)\s*\{\s*:root #app \.composer #prompt,\s*:root #app \.composer #prompt:focus\s*\{\s*font-size:16px;\s*\}\s*\}/);
  // Higher specificity than the later-loaded zd-composer `#app .composer #prompt` (2 IDs, 1 class).
  assert.match(tail, /:root #app \.composer #prompt/);
});

test('ui.css: dead metric-box gold progress span rule removed, other metric-box styles kept', () => {
  const css = read('ui.css');
  assert.ok(!css.includes('#c9a74e'), 'obsolete gold progress color must be gone');
  assert.doesNotMatch(css, /\.metric-box \.progress-bar span/);
  assert.match(extractRule(css, '.metric-box {'), /padding:8px 10px; min-width:216px;/);
  assert.match(extractRule(css, '.metric-box dl {'), /display:grid; grid-template-columns:1fr auto;/);
});

/* ------------------------------------------------------------------ *
 * xiaolan.js VM harness
 * ------------------------------------------------------------------ */
function createXiaolanEnv() {
  const store = new Map();
  const messages = [];
  const invoked = [];
  const windowListeners = {};
  const documentListeners = {};
  const sizeDeferreds = [];
  const snapshotFetches = [];
  const elements = {};

  function makeElement(tag) {
    const el = {
      tagName: String(tag).toUpperCase(),
      id: '',
      className: '',
      style: {},
      attributes: {},
      children: [],
      parentNode: null,
      contentWindow: tag === 'iframe' ? {} : undefined,
      setAttribute(name, value) { el.attributes[name] = String(value); },
      appendChild(child) { child.parentNode = el; el.children.push(child); return child; },
      removeChild(child) {
        const index = el.children.indexOf(child);
        if (index >= 0) el.children.splice(index, 1);
        child.parentNode = null;
        return child;
      },
      addEventListener() {},
      removeEventListener() {},
      remove() { if (el.parentNode) el.parentNode.removeChild(el); },
      querySelector() { return null; },
      querySelectorAll() { return []; },
      closest() { return null; },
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
    readyState: 'complete',
    body,
    documentElement: makeElement('html'),
    createElement: (tag) => makeElement(tag),
    addEventListener(type, fn) { (documentListeners[type] = documentListeners[type] || []).push(fn); },
    querySelector() { return null; },
    getElementById(id) { return elements[id] || (elements[id] = makeElement('div')); },
  };
  env.localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
  };
  env.__TAURI_INTERNALS__ = {
    invoke(cmd, args) {
      invoked.push([cmd, args]);
      if (cmd === 'xiaolan_set_size') {
        const d = deferred();
        sizeDeferreds.push({ args, ...d });
        return d.promise;
      }
      if (cmd === 'xiaolan_open') return Promise.resolve(null);
      if (cmd === 'xiaolan_close') return Promise.resolve(null);
      if (cmd === 'xiaolan_reset_position') return Promise.resolve([900, 600]);
      if (cmd === 'xiaolan_position') return Promise.resolve([10, 20]);
      return Promise.resolve(null);
    },
  };
  env.BroadcastChannel = class {
    constructor(name) { this.name = name; }
    addEventListener() {}
    postMessage(data) { messages.push(data); }
  };
  env.fetch = (url) => {
    const d = deferred();
    snapshotFetches.push({ url: String(url), ...d });
    return d.promise;
  };
  env.addEventListener = (type, fn) => { (windowListeners[type] = windowListeners[type] || []).push(fn); };
  env.removeEventListener = (type, fn) => {
    const list = windowListeners[type] || [];
    const index = list.indexOf(fn);
    if (index >= 0) list.splice(index, 1);
  };
  let timerNow = 0;
  let nextTimerId = 1;
  const timers = new Map();
  env.setTimeout = (fn, ms) => {
    const id = nextTimerId++;
    timers.set(id, { fn, at: timerNow + Math.max(0, Number(ms) || 0) });
    return id;
  };
  env.clearTimeout = (id) => { timers.delete(id); };
  env.queueMicrotask = queueMicrotask;
  env.URLSearchParams = URLSearchParams;

  const ctx = vm.createContext(env);
  vm.runInContext(read('xiaolan.js'), ctx, { filename: 'dist/xiaolan.js' });

  const fire = (target, type, detail) => {
    const list = (target === 'document' ? documentListeners[type] : windowListeners[type]) || [];
    for (const fn of [...list]) fn({ type, detail });
  };
  const resolveFetch = async (record, data) => {
    record.resolve({
      ok: true,
      json: async () => Object.assign({
        state: 'idle', active_run_id: null, pending_approvals: 0,
        pending_questions: 0, agents: 0, background: 0,
      }, data || {}),
    });
    await flush();
  };
  const resolveSize = async (record) => { record.resolve(null); await flush(); };
  const advanceTimers = async (ms) => {
    timerNow += ms;
    for (const [id, timer] of [...timers]) {
      if (timer.at <= timerNow) {
        timers.delete(id);
        timer.fn();
      }
    }
    await flush();
  };
  const commands = () => messages.map((m) => m.command);
  const states = () => commands().filter((c) => c.type === 'state').map((c) => c.value);
  const minis = () => commands().filter((c) => c.type === 'minis').map((c) => c.value);

  return {
    env, ctx, store, messages, invoked, sizeDeferreds, snapshotFetches,
    fire, resolveFetch, resolveSize, advanceTimers, commands, states, minis,
  };
}

test('xiaolan: rapid desktop size changes are coalesced to persisted latest size', async () => {
  const h = createXiaolanEnv();
  const host = h.env.xiaolanPetHost;
  host.setSettings({ enabled: true });
  await flush();

  host.setSettings({ size: 52 });
  host.setSettings({ size: 56 });
  host.setSettings({ size: 60 });
  assert.equal(host.getSettings().size, 60);
  assert.equal(h.sizeDeferreds.length, 1, 'only one native resize request should be in flight');
  assert.equal(h.sizeDeferreds[0].args.size, 52);

  await h.resolveSize(h.sizeDeferreds[0]);
  assert.equal(h.sizeDeferreds.length, 2, 'completion should re-sync latest size');
  assert.equal(h.sizeDeferreds[1].args.size, 60);
  await h.resolveSize(h.sizeDeferreds[1]);
  assert.equal(h.sizeDeferreds.length, 2, 'no extra resize once latest is applied');
  assert.equal(host.getSettings().size, 60);
});

test('xiaolan: disabled-state live events keep reasoning/tool state; enable refreshes server snapshot', async () => {
  const h = createXiaolanEnv();
  const host = h.env.xiaolanPetHost;
  host.setSettings({ enabled: false });
  h.fire('document', 'budian:active-session', { id: 's1' });
  assert.equal(h.snapshotFetches.length, 1);
  await h.resolveFetch(h.snapshotFetches[0], { state: 'idle' });
  h.messages.length = 0;

  // Disabled: live events flow through replay reducer (no transient commands), including
  // assistant.reasoning.delta and tool.result which used to be omitted.
  h.env.xiaolanHostEvent('s1', { type: 'run.started', data: {} }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'assistant.delta', data: {} }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'tool.result', data: {} }, { replaying: false });
  assert.equal(h.messages.length, 0, 'disabled pet must not emit transient commands');
  h.env.xiaolanHostEvent('s1', { type: 'assistant.delta', data: {} }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'assistant.reasoning.delta', data: {} }, { replaying: false });

  host.setSettings({ enabled: true });
  assert.equal(h.snapshotFetches.length, 2, 'enabling must refresh pet-state');
  await flush();
  await h.advanceTimers(400);
  assert.equal(h.states().at(-1), 'thinking', 'replay reducer tracked reasoning/tool.result base');
  h.messages.length = 0;
  await h.resolveFetch(h.snapshotFetches[1], {
    state: 'ask', active_run_id: 'r1', pending_approvals: 2, pending_questions: 1, agents: 3,
  });
  const lastStates = h.states();
  assert.equal(lastStates[lastStates.length - 1], 'ask');
  assert.equal(h.minis()[h.minis().length - 1], 3);
});

test('xiaolan: high-frequency deltas do not invalidate snapshot; relevant events retry once', async () => {
  const h = createXiaolanEnv();
  const host = h.env.xiaolanPetHost;
  host.setSettings({ enabled: true });
  h.fire('document', 'budian:active-session', { id: 's1' });
  await h.resolveFetch(h.snapshotFetches[0], { state: 'idle' });
  h.messages.length = 0;

  // High-frequency deltas while snapshot request is in flight must not discard it.
  h.env.xiaolanHostReplayEnd();
  assert.equal(h.snapshotFetches.length, 2);
  h.env.xiaolanHostEvent('s1', { type: 'assistant.delta', data: {} }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'assistant.reasoning.delta', data: {} }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'tool.result', data: {} }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'tool.call', data: {} }, { replaying: false });
  await h.resolveFetch(h.snapshotFetches[1], { state: 'ask', pending_approvals: 1, agents: 2 });
  assert.equal(h.snapshotFetches.length, 2, 'delta events should not trigger a retry');
  assert.equal(h.minis().at(-1), 2);

  // Relevant pending event during fetch invalidates the response and triggers exactly one retry.
  h.messages.length = 0;
  h.env.xiaolanHostReplayEnd();
  assert.equal(h.snapshotFetches.length, 3);
  h.env.xiaolanHostEvent('s1', { type: 'question.asked', data: { question_id: 'q1' } }, { replaying: false });
  h.env.xiaolanHostEvent('s1', { type: 'approval.requested', data: { approval_id: 'a1' } }, { replaying: false });
  h.env.xiaolanHostReplayEnd(); // duplicate request while in flight must be coalesced
  assert.equal(h.snapshotFetches.length, 3, 'no concurrent duplicate request');
  await h.resolveFetch(h.snapshotFetches[2], { state: 'idle', agents: 0 });
  assert.equal(h.snapshotFetches.length, 4, 'stale snapshot should retry once');
  await h.resolveFetch(h.snapshotFetches[3], {
    state: 'ask', pending_approvals: 1, pending_questions: 1, agents: 4,
  });
  assert.equal(h.snapshotFetches.length, 4, 'retry settles without looping');
  assert.equal(h.states().at(-1), 'ask');
  assert.equal(h.minis().at(-1), 4);
});

/* ------------------------------------------------------------------ *
 * usage-page.js VM harness
 * ------------------------------------------------------------------ */
function createUsageEnv() {
  const elements = {
    usagePage: { hidden: false, scrollTop: 0 },
    usagePageBody: {
      innerHTML: '',
      attrs: {},
      setAttribute(k, v) { this.attrs[k] = String(v); },
      removeAttribute(k) { delete this.attrs[k]; },
    },
    settingsPage: { hidden: true },
    app: { hidden: true },
    dialog: { open: false },
  };
  let providerResult;
  let renderSettingsCalls = 0;
  let replaceCalls = 0;
  let backCalls = 0;
  const historyCalls = [];
  const env = {};
  env.window = env;
  env.location = { hash: '#settings' };
  env.history = {
    state: { page: 'settings' },
    replaceState(state, _title, url) {
      historyCalls.push(['replaceState', state, url]);
      env.history.state = state;
      env.location.hash = url;
    },
    back() { historyCalls.push(['back']); },
  };
  env.window.BudianRouter = {
    current() { return { page: 'settings' }; },
    state() { return env.history.state; },
    push() {},
    replace(url) {
      replaceCalls += 1;
      env.history.state = { page: 'settings', fromApp: false };
      env.location.hash = url;
    },
    back() { backCalls += 1; return true; },
  };
  env.$ = (id) => elements[id] || null;
  env.i18nRegister = () => {};
  env.t = (key, vars) => {
    let text = String(key);
    if (vars) for (const [name, value] of Object.entries(vars)) text = text.split('{' + name + '}').join(String(value));
    return text;
  };
  env.escapeHTML = (value) => String(value).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  env.formatTokenCount = (value) => {
    const n = Number(value);
    if (!Number.isFinite(n)) return '—';
    return n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, '') + 'K' : String(n);
  };
  env.providerApi = async () => providerResult;
  env.renderSettings = () => { renderSettingsCalls += 1; };
  env.setTimeout = setTimeout;
  env.clearTimeout = clearTimeout;
  env.Intl = Intl;
  env.Date = Date;
  env.Map = Map;

  const ctx = vm.createContext(env);
  vm.runInContext(read('usage-page.js'), ctx, { filename: 'dist/usage-page.js' });

  return {
    env, ctx, elements, historyCalls,
    setResult(result) { providerResult = result; },
    counts: () => ({ renderSettingsCalls, replaceCalls, backCalls }),
    resetCounts() { renderSettingsCalls = 0; replaceCalls = 0; backCalls = 0; historyCalls.length = 0; },
  };
}

const validUsageData = (overrides = {}) => Object.assign({
  daily: [{ date: '2026-12-20', total_tokens: 200 }],
  models: [
    { model: 'model-a', total_tokens: 200, input_tokens: 100, output_tokens: 80, cached_tokens: 20, cache_hit_rate: 0.2 },
    { model: 'model-b', total_tokens: 100, input_tokens: 50, output_tokens: 40, cached_tokens: 10, cache_hit_rate: 0.1 },
  ],
  total_tokens: 300, input_tokens: 150, output_tokens: 120, cached_tokens: 30,
  cache_hit_rate: 0.2, counted_steps: 2,
}, overrides);

test('usage-page: malformed model entries are normalized/filtered and valid entries still render', async () => {
  const h = createUsageEnv();
  h.setResult({
    ok: true,
    data: validUsageData({
      models: [
        null,
        42,
        ['array'],
        { model: 'model-a', total_tokens: 200, input_tokens: 100, output_tokens: 80, cached_tokens: 20, cache_hit_rate: 0.2 },
        { model: null, total_tokens: 'bad', input_tokens: null, output_tokens: {}, cached_tokens: [], cache_hit_rate: null },
      ],
    }),
  });
  await vm.runInContext('loadUsagePage()', h.ctx);
  const html = h.elements.usagePageBody.innerHTML;
  assert.match(html, /model-a/);
  assert.match(html, /坏|未知模型/); // malformed object normalized to unknown model, primitives dropped
  assert.equal((html.match(/usage-model-row/g) || []).length, 2);
  assert.doesNotMatch(html, /usage-spinner/);
  assert.doesNotMatch(html, /usage-error/);
});

test('usage-page: models [null] renders empty state instead of throwing/spinning', async () => {
  const h = createUsageEnv();
  h.setResult({ ok: true, data: validUsageData({ models: [null] }) });
  await vm.runInContext('loadUsagePage()', h.ctx);
  const html = h.elements.usagePageBody.innerHTML;
  assert.match(html, /暂无用量数据/);
  assert.doesNotMatch(html, /usage-spinner/);
  assert.doesNotMatch(html, /usage-error/);
});

test('usage-page: render exceptions are contained in error state, not spinner', async () => {
  const h = createUsageEnv();
  vm.runInContext('usagePageContent = () => { throw new Error("synthetic render failure"); };', h.ctx);
  h.setResult({ ok: true, data: validUsageData() });
  await vm.runInContext('loadUsagePage()', h.ctx);
  const html = h.elements.usagePageBody.innerHTML;
  assert.match(html, /读取用量失败/);
  assert.match(html, /data-do="usage-retry"/);
  assert.doesNotMatch(html, /usage-spinner/);
  assert.equal(h.elements.usagePageBody.attrs['aria-busy'], 'false');
});

test('usage-page: invalid non-array models still show error state', async () => {
  const h = createUsageEnv();
  h.setResult({ ok: true, data: validUsageData({ models: 'nope' }) });
  await vm.runInContext('loadUsagePage()', h.ctx);
  assert.match(h.elements.usagePageBody.innerHTML, /读取用量失败/);
});

test('usage-page: markup helpers tolerate null data and non-finite model counts', () => {
  const h = createUsageEnv();
  const nullHtml = vm.runInContext('usagePageContent(null)', h.ctx);
  assert.match(nullHtml, /暂无用量数据/);
  const oddHtml = vm.runInContext(
    "usageModelsMarkup({ total_tokens: Infinity, models: [{ model: 'odd', total_tokens: Infinity, input_tokens: NaN, output_tokens: -1 }] })",
    h.ctx
  );
  assert.match(oddHtml, /odd/);
  assert.match(oddHtml, /0\.00%|0%/);
});

test('usage-page: closeUsagePage falls back when router.back returns false', () => {
  const h = createUsageEnv();
  h.env.history.state = { page: 'usage', fromApp: true, returnHash: '#settings' };
  h.env.location.hash = '#usage';
  let replaceArgs = 0;
  let renderCalls = 0;
  h.env.window.BudianRouter = {
    current() { return { page: 'usage' }; },
    state() { return h.env.history.state; },
    replace(url) {
      replaceArgs += 1;
      this.lastReplace = url;
      h.env.history.state = { page: 'settings', fromApp: false };
      h.env.location.hash = url;
    },
    back() { return false; },
  };
  h.env.renderSettings = () => { renderCalls += 1; };

  vm.runInContext('closeUsagePage()', h.ctx);
  assert.equal(h.elements.usagePage.hidden, true);
  assert.equal(replaceArgs, 1);
  assert.equal(h.env.window.BudianRouter.lastReplace, '#settings');
  assert.equal(renderCalls, 1);
});

test('usage-page: closeUsagePage falls back when router.back throws', () => {
  const h = createUsageEnv();
  h.env.history.state = { page: 'usage', fromApp: true, returnHash: '#settings' };
  h.env.location.hash = '#usage';
  let replaceArgs = 0;
  let renderCalls = 0;
  h.env.window.BudianRouter = {
    current() { return { page: 'usage' }; },
    state() { return h.env.history.state; },
    replace(url) {
      replaceArgs += 1;
      this.lastReplace = url;
      h.env.history.state = { page: 'settings', fromApp: false };
      h.env.location.hash = url;
    },
    back() { throw new Error('navigation unavailable'); },
  };
  h.env.renderSettings = () => { renderCalls += 1; };
  vm.runInContext('closeUsagePage()', h.ctx);
  assert.equal(h.elements.usagePage.hidden, true);
  assert.equal(replaceArgs, 1);
  assert.equal(h.env.window.BudianRouter.lastReplace, '#settings');
  assert.equal(renderCalls, 1);
});

test('usage-page: closeUsagePage falls back when router.back returns true but does not navigate', async () => {
  const h = createUsageEnv();
  h.env.history.state = { page: 'usage', fromApp: true, returnHash: '#settings' };
  h.env.location.hash = '#usage';
  let replaceArgs = 0;
  let renderCalls = 0;
  h.env.window.BudianRouter = {
    current() { return { page: 'usage' }; },
    state() { return h.env.history.state; },
    replace(url) {
      replaceArgs += 1;
      this.lastReplace = url;
      h.env.history.state = { page: 'settings', fromApp: false };
      h.env.location.hash = url;
    },
    back() { return true; }, // claims success, but no popstate/route change arrives
  };
  h.env.renderSettings = () => { renderCalls += 1; };
  vm.runInContext('closeUsagePage()', h.ctx);
  assert.equal(h.elements.usagePage.hidden, false, 'waits briefly for real navigation');
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(h.elements.usagePage.hidden, true);
  assert.equal(replaceArgs, 1);
  assert.equal(h.env.window.BudianRouter.lastReplace, '#settings');
  assert.equal(renderCalls, 1);
});

test('usage-page: normal router.back navigation closes without fallback replace', async () => {
  const h = createUsageEnv();
  h.env.history.state = { page: 'usage', fromApp: true, returnHash: '#settings' };
  h.env.location.hash = '#usage';
  let replaceArgs = 0;
  let renderCalls = 0;
  let backCalls = 0;
  h.env.window.BudianRouter = {
    current() { return { page: 'usage' }; },
    state() { return h.env.history.state; },
    replace() { replaceArgs += 1; },
    back() {
      backCalls += 1;
      setTimeout(() => {
        // Simulate popstate route change handled by settings-page.
        h.env.history.state = { page: 'settings', fromApp: false };
        h.env.location.hash = '#settings';
        h.elements.usagePage.hidden = true;
        h.elements.usagePageBody.innerHTML = '';
      }, 0);
      return true;
    },
  };
  h.env.renderSettings = () => { renderCalls += 1; };
  vm.runInContext('closeUsagePage()', h.ctx);
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(backCalls, 1);
  assert.equal(replaceArgs, 0, 'normal history case must not double-navigate');
  assert.equal(renderCalls, 0);
  assert.equal(h.elements.usagePage.hidden, true);
});

let failures = 0;
for (const { name, fn } of tests) {
  try {
    await fn();
    console.log(`PASS  ${name}`);
  } catch (error) {
    failures += 1;
    console.error(`FAIL  ${name}`);
    console.error(error && error.stack ? error.stack : error);
  }
}
console.log(`\n${tests.length - failures}/${tests.length} passed`);
if (failures) process.exit(1);
