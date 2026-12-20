// Provider key guidance contracts (no browser/backend required).
//
// Covers the 2026-12-20 bug where settings.json had enabled router providers without any
// API key: real sends failed with "无法解析模型供应商" instead of guiding the user.
//   - api-bridge send precheck: no key => no POST, prompt preserved, not busy, setup opened;
//     any keyed enabled provider serving the selected model => send proceeds (keyed duplicate
//     after keyless defaults still wins); mock/loading modes are never blocked.
//   - model-picker auto-open: router + no keyed provider + idle home => provider setup opens
//     after provider data loads; keyed/mock/preview/onboarding-active/settings-open/no-key-
//     while-loading cases behave; finishing/skipping does not resurrect the guide.
//   - settings-page: preset flow dedupes existing providers (DeepSeek/OpenCode Go defaults,
//     same base_url/site, preset identity) instead of creating provider-<uuid> duplicates;
//     unmatched presets still create a new draft; onboarding continue/skip still works.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const read = name => fs.readFileSync(fileURLToPath(new URL('../../dist/' + name, import.meta.url)), 'utf8');
const bridgeSource = read('api-bridge.js');
const pickerSource = read('model-picker.js');
const settingsSource = read('settings-page.js');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitFor(fn, label = 'condition', timeout = 3000) {
  const start = Date.now();
  while (!fn()) {
    if (Date.now() - start > timeout) throw new Error('timeout waiting for ' + label);
    await sleep(5);
  }
}

// model-picker.js slice with providerData + loadProviderData + the auto-open helpers, but
// without the file's auto-run lines so tests control when provider data loads.
const pickerCut = pickerSource.indexOf('installProviderSetupAutoSettleGuards();\nloadProviderData();');
assert.ok(pickerCut > 100, 'model-picker auto-init marker not found');
const pickerUnit = pickerSource.slice(0, pickerCut);

// settings-page.js slices mirror backend/scripts/test-onboarding.mjs.
const SETTINGS_FORMS_MARKER = '// Handle these forms before';
const settingsTop = settingsSource.slice(0, settingsSource.indexOf(SETTINGS_FORMS_MARKER));
const settingsSetup = settingsSource.slice(
  settingsSource.indexOf('function renderSetupProvider(){'),
  settingsSource.indexOf('/* 2026-12-05：自定义指令'),
);
assert.ok(settingsTop.length > 1000 && settingsSetup.includes('function finishApiSetup'), 'settings-page slices not found');

const KEYLESS_PROVIDERS = [
  {id: 'deepseek', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: false,
    models: [{id: 'deepseek-flash', name: 'deepseek-flash'}]},
  {id: 'opencode-go', name: 'OpenCode Go', protocol: 'openai-chat', base_url: 'https://opencode.ai/inference/go', enabled: true, api_key_configured: false,
    models: [{id: 'deepseek-v4.1-flash', name: 'deepseek-v4.1-flash'}, {id: 'glm-5.3', name: 'glm-5.3'}]},
];
const ROUTER_MODELS = [
  {id: 'deepseek-flash', provider: 'deepseek', name: 'DeepSeek Flash', context: 1000000, efforts: ['high']},
  {id: 'deepseek-v4.1-flash', provider: 'opencode-go', name: 'DeepSeek V4.1 Flash', context: 1000000, efforts: ['high']},
];
const KEYED_DUPLICATE_PROVIDERS = [
  ...KEYLESS_PROVIDERS,
  {id: 'provider-d56b', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: true,
    models: [{id: 'deepseek-flash', name: 'deepseek-flash'}]},
  {id: 'provider-8fbe', name: 'OpenCode Go', protocol: 'openai-chat', base_url: 'https://opencode.ai/inference/go', enabled: true, api_key_configured: true,
    models: [{id: 'deepseek-v4.1-flash', name: 'deepseek-v4.1-flash'}, {id: 'glm-5.3', name: 'glm-5.3'}]},
];

function response(status, payload) {
  return {ok: status >= 200 && status < 300, status: status, json: async () => payload};
}

// VM sandbox with the real api-bridge.js + the real model-picker provider loader/auto-open
// code, sharing app.js-style globals (global lexical `onboardingStep`, window properties
// `isHome`/`busy`/`model`, `showApiSetup`/`renderSettings` stubs).
function createSandbox(options = {}) {
  const cfg = {
    health: {ok: true, provider: 'router', api_key_configured: false},
    providers: [], models: [], model: 'deepseek-flash', isHome: true, busy: false,
    onboardingStep: '', onboardingHidden: true, settingsHidden: true, prompt: '',
    missingOnboarding: false,
    ...options,
  };
  // Clone per sandbox: tests mutate providerData.configured / provider objects freely, and
  // the fetch mock returns these same references.
  cfg.providers = (cfg.providers || []).map(p => ({...p, models: (p.models || []).map(m => ({...m}))}));
  cfg.models = (cfg.models || []).map(m => ({...m}));
  const requests = [];
  const toasts = [];
  const calls = {showApiSetup: 0, renderSettings: 0, renderStrip: 0, updateSendControl: 0};
  const elements = new Map();
  function makeElement(id) {
    const attrs = {};
    return {
      id: id || '', value: '', hidden: false, textContent: '', innerHTML: '', dataset: {}, style: {},
      scrollTop: 0, scrollHeight: 100, clientHeight: 100, parentElement: null, children: [],
      classList: {add() {}, remove() {}, toggle() {}, contains() { return false; }},
      setAttribute(k, v) { attrs[k] = String(v); }, removeAttribute(k) { delete attrs[k]; },
      getAttribute(k) { return attrs[k] === undefined ? null : attrs[k]; },
      addEventListener() {}, removeEventListener() {}, appendChild(c) { this.children.push(c); return c; },
      append(...items) { this.children.push(...items); }, before() {}, after() {}, remove() {},
      focus() {}, select() {}, contains() { return false; }, closest() { return null; },
      querySelector() { return null; }, querySelectorAll() { return []; }, setSelectionRange() {},
    };
  }
  function element(id, init) {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    const el = elements.get(id);
    if (init) Object.assign(el, init);
    return el;
  }
  element('prompt', {value: cfg.prompt});
  element('feed'); element('suggestions');
  element('toast', {hidden: true}); element('toastStack'); element('send');
  element('popover', {hidden: true});
  element('onboarding', {hidden: cfg.onboardingHidden});
  element('onboardingContent');
  element('settingsPage', {hidden: cfg.settingsHidden});
  const docListeners = {};
  const doc = {
    readyState: 'complete', head: makeElement('head'), body: makeElement('body'),
    activeElement: null, visibilityState: 'visible',
    addEventListener(type, fn) { (docListeners[type] || (docListeners[type] = [])).push(fn); },
    removeEventListener() {},
    getElementById(id) {
      if (id === 'onboarding' && cfg.missingOnboarding) return null;
      if (!elements.has(id)) elements.set(id, makeElement(id));
      return elements.get(id);
    },
    querySelector() { return null; }, querySelectorAll() { return []; },
    createElement(tag) { return makeElement(tag); },
    createTextNode(text) { return {textContent: String(text)}; },
    _fire(type, event) { for (const fn of (docListeners[type] || [])) fn(event || {}); },
  };
  const fetchState = {handler: null};
  function defaultResponse(req) {
    const url = req.url, method = req.method;
    if (url === '/api/health') {
      if (cfg.health && cfg.health.status) return response(cfg.health.status, null);
      return response(200, cfg.health);
    }
    if (url === '/api/models' && method === 'GET') return response(200, {models: cfg.models, source: 'settings'});
    if (url === '/api/sessions' && method === 'GET') return response(200, {sessions: [{id: 's1', title: 'S1', workspace: '/w'}]});
    if (url === '/api/providers' && method === 'GET') return response(200, {providers: cfg.providers});
    if (url === '/api/workspaces' && method === 'GET') return response(200, {workspaces: []});
    if (url === '/api/sessions' && method === 'POST') return response(200, {id: 's-new', title: 'New chat', workspace: '/w'});
    if (/\/messages$/.test(url) && method === 'POST') return response(200, {message_id: 'mid-1'});
    if (url.includes('/queue') && method === 'GET') return response(200, {messages: []});
    if (url.startsWith('/api/approvals') || url.startsWith('/api/questions')) return response(200, {});
    if (method === 'PATCH' && url.startsWith('/api/sessions/')) return response(200, {});
    return response(200, {});
  }
  async function fetchMock(url, init) {
    const method = ((init && init.method) || 'GET').toUpperCase();
    let body = null;
    if (init && init.body !== undefined) {
      try { body = typeof init.body === 'string' ? JSON.parse(init.body) : init.body; } catch (_) { body = init.body; }
    }
    const req = {url: String(url), method: method, body: body};
    requests.push(req);
    if (fetchState.handler) {
      const handled = await fetchState.handler(req);
      if (handled !== undefined) return handled;
    }
    return defaultResponse(req);
  }
  const wsInstances = [];
  function MockWebSocket(url) {
    this.url = String(url); this.readyState = 1;
    this.onopen = null; this.onmessage = null; this.onclose = null; this.onerror = null;
    wsInstances.push(this);
  }
  MockWebSocket.prototype.close = function () {};
  MockWebSocket.prototype.send = function () {};
  const windowListeners = {};
  const ctx = {
    console: console, setTimeout: setTimeout, clearTimeout: clearTimeout,
    setInterval: setInterval, clearInterval: clearInterval,
    fetch: fetchMock, WebSocket: MockWebSocket, document: doc,
    location: {protocol: 'http:', host: 'localhost:8000', hash: ''},
    history: {pushState() {}, state: null},
    localStorage: {removeItem() {}, getItem() { return null; }, setItem() {}},
    navigator: {}, innerWidth: 1200, innerHeight: 800,
    addEventListener(type, fn) { (windowListeners[type] || (windowListeners[type] = [])).push(fn); },
    removeEventListener() {},
    sessions: [{id: 's1', name: 'S1', workspace: '/w', workspaceShort: 'w', messages: [], backend: {}}],
    files: {}, tasks: [], queue: [], refs: [], workspaceNames: [], homeWorkspace: '/w',
    active: 's1', isHome: cfg.isHome, referenceDraftKey: 'home', referenceDraftRevision: 0,
    adoptReferenceDraft() { ctx.referenceDraftRevision += 1; },
    switchReferenceDraft() { ctx.referenceDraftRevision += 1; },
    busy: cfg.busy, model: cfg.model, effort: 'high', efforts: ['high'],
    providers: [], providerIndex: 0, configFor() { return null; }, permission: 'approval',
    goalText: '', goalActive: false, goalPaused: false, contextTokens: 0,
    runStartedAt: null, activeRunMessage: null, modelConfigs: {}, quotaCache: null,
    t: function (text, vars) {
      return String(text).replace(/\{(\w+)\}/g, (match, key) =>
        vars && Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : match);
    },
    toast: function (message) { toasts.push(String(message)); },
    renderFeed() {}, renderStrip() { calls.renderStrip += 1; }, renderQueue() {},
    updateSendControl() { calls.updateSendControl += 1; }, renderReferences() {},
    startRunClock() {}, stopRunClock() {}, openInspector() {},
    refreshSessionStats() {}, answerInnerHTML(text) { return String(text); },
  };
  ctx.current = () => ctx.sessions.find(item => item.id === ctx.active) || null;
  ctx.$ = id => doc.getElementById(id);
  ctx.showApiSetup = function () {
    calls.showApiSetup += 1;
    const el = elements.get('onboarding');
    if (el) el.hidden = false;
  };
  ctx.renderSettings = function () { calls.renderSettings += 1; };
  const context = vm.createContext(ctx);
  ctx.window = context;
  ctx.globalThis = context;
  // app.js declares `let onboardingStep=''` at top level: shared global lexical binding across
  // classic scripts (api-bridge / model-picker / settings-page).
  vm.runInContext(`let onboardingStep=${JSON.stringify(cfg.onboardingStep)};`, context, {filename: 'app-state.js'});
  vm.runInContext(pickerUnit, context, {filename: 'model-picker.js'});
  vm.runInContext(bridgeSource, context, {filename: 'api-bridge.js'});
  const evalIn = code => vm.runInContext(code, context);
  return {ctx, context, evalIn, elements, requests, toasts, calls, cfg, doc, fetchState};
}

async function bootSandbox(options = {}) {
  const sb = createSandbox(options);
  await waitFor(
    () => typeof sb.ctx.window.send === 'function' && String(sb.ctx.window.send).includes('bridgeSend'),
    3000, 'bridge boot',
  );
  await sleep(10);
  return sb;
}
async function loadProviders(sb) {
  sb.evalIn('installProviderSetupAutoSettleGuards(); loadProviderData();');
  await waitFor(
    () => sb.evalIn("providerData.mode !== 'loading' && providerData.request === null"),
    3000, 'provider data load',
  );
  await sleep(10);
}
const posts = (sb, re) => sb.requests.filter(r => r.method === 'POST' && re.test(r.url));
const hasGuidanceToast = sb => sb.toasts.some(m => m.includes('API Key'));

function resetIdleHome(sb) {
  sb.evalIn("onboardingStep=''; document.getElementById('onboarding').hidden=true; document.getElementById('settingsPage').hidden=true;");
  sb.ctx.showApiSetup = function () { sb.calls.showApiSetup += 1; sb.elements.get('onboarding').hidden = false; };
}

async function testBlockedSendNoKey() {
  const sb = await bootSandbox({providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS, prompt: '帮我写一个脚本'});
  await loadProviders(sb);
  // Auto-open fires first (idle home + router + no key). Simulate the user skipping it.
  assert.equal(sb.evalIn('onboardingStep'), 'provider', 'auto-open should have opened provider setup');
  resetIdleHome(sb);
  sb.calls.showApiSetup = 0;
  sb.calls.updateSendControl = 0;
  sb.toasts.length = 0;
  sb.requests.length = 0;
  sb.elements.get('prompt').value = '帮我写一个脚本';
  const sessionsBefore = sb.ctx.sessions.length;

  await sb.ctx.window.send();

  assert.equal(posts(sb, /\/messages$/).length, 0, 'blocked send must not POST /messages');
  assert.equal(posts(sb, /^\/api\/sessions$/).length, 0, 'blocked send must not create a session');
  assert.equal(sb.ctx.sessions.length, sessionsBefore, 'blocked send must not add a local session');
  assert.equal(sb.elements.get('prompt').value, '帮我写一个脚本', 'typed prompt must be preserved');
  assert.equal(sb.ctx.busy, false, 'blocked send must not leave the composer busy');
  assert.equal(sb.ctx.isHome, true, 'blocked send must stay on the home screen');
  assert.equal(sb.evalIn('onboardingStep'), 'provider', 'blocked send should open the provider step');
  assert.equal(sb.elements.get('onboarding').hidden, false, 'onboarding should be visible');
  assert.equal(sb.calls.showApiSetup, 1, 'showApiSetup should be called once');
  assert.ok(hasGuidanceToast(sb), 'guidance toast should mention API Key: ' + JSON.stringify(sb.toasts));
  assert.ok(sb.calls.updateSendControl >= 1, 'send control should be refreshed');

  // Queued-text sends (bridgeSend(queuedText)) must be guarded too; setup already open => no re-render.
  await sb.ctx.window.send('排队文本');
  assert.equal(posts(sb, /\/messages$/).length, 0, 'queued send must not bypass the guard');
  assert.equal(sb.elements.get('prompt').value, '帮我写一个脚本', 'queued guard must preserve prompt');
  assert.equal(sb.calls.showApiSetup, 1, 'already-visible provider step must not be rebuilt (keeps typed key)');

  // After the user adds a keyed provider and finishes setup, the preserved prompt can be sent.
  sb.evalIn("providerData.configured.push({id:'provider-d56b',name:'DeepSeek',protocol:'openai-chat',base_url:'https://api.deepseek.com',enabled:true,api_key_configured:true,models:[{id:'deepseek-flash'}]}); onboardingStep=''; document.getElementById('onboarding').hidden=true;");
  assert.equal(sb.elements.get('prompt').value, '帮我写一个脚本', 'prompt must survive finishing setup');
  sb.toasts.length = 0;
  await sb.ctx.window.send();
  await sleep(10);
  const created = posts(sb, /^\/api\/sessions$/);
  const sent = posts(sb, /\/messages$/);
  assert.equal(created.length, 1, 'keyed provider should allow session creation');
  assert.equal(sent.length, 1, 'keyed provider should allow POST /messages');
  assert.equal(sent[0].body.text, '帮我写一个脚本');
  assert.ok(!hasGuidanceToast(sb), 'no guidance toast once a keyed provider exists');
  await sleep(20);
}

async function testAllowedSendKeyedDuplicates() {
  // Keyless defaults listed first, keyed duplicates after => any keyed provider serving the
  // selected model wins (matches backend _find_route preference).
  const sb = await bootSandbox({
    providers: KEYED_DUPLICATE_PROVIDERS, models: ROUTER_MODELS, model: 'deepseek-flash', prompt: 'keyed send',
  });
  await loadProviders(sb);
  await sleep(120);
  assert.equal(sb.calls.showApiSetup, 0, 'auto-open must not fire when a keyed provider exists');
  assert.equal(sb.evalIn('onboardingStep'), '', 'no onboarding step when keyed provider exists');
  sb.requests.length = 0;
  sb.toasts.length = 0;
  await sb.ctx.window.send();
  await sleep(15);
  const sent = posts(sb, /\/messages$/);
  assert.equal(sent.length, 1, 'keyed duplicate after keyless defaults must be allowed');
  assert.equal(sent[0].body.model, 'deepseek-flash');
  assert.equal(sent[0].body.text, 'keyed send');
  assert.equal(posts(sb, /^\/api\/sessions$/).length, 1, 'home send creates a session');
  assert.ok(!hasGuidanceToast(sb), 'no guidance toast when keyed provider serves the model');
  assert.equal(sb.calls.showApiSetup, 0, 'allowed send must not open provider setup');
  assert.equal(sb.evalIn('onboardingStep'), '');

  // Same rule for a second model served by keyless opencode-go + keyed provider-8fbe.
  const sb2 = await bootSandbox({
    providers: KEYED_DUPLICATE_PROVIDERS, models: ROUTER_MODELS, model: 'deepseek-v4.1-flash', prompt: 'second model',
  });
  await loadProviders(sb2);
  sb2.requests.length = 0;
  sb2.toasts.length = 0;
  await sb2.ctx.window.send();
  await sleep(15);
  const sent2 = posts(sb2, /\/messages$/);
  assert.equal(sent2.length, 1, 'keyed provider-8fbe serves deepseek-v4.1-flash');
  assert.equal(sent2[0].body.model, 'deepseek-v4.1-flash');
}

async function testBlockedWhenNoKeyedProviderServesModel() {
  // A keyed provider exists, but it does not serve the selected model => still blocked.
  const providers = [
    {id: 'provider-d56b', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: true,
      models: [{id: 'deepseek-flash', name: 'deepseek-flash'}]},
  ];
  const sb = await bootSandbox({
    providers, models: [{id: 'deepseek-flash', provider: 'provider-d56b', name: 'DeepSeek Flash', context: 1000000, efforts: ['high']}],
    model: 'deepseek-flash', prompt: 'stale model',
  });
  await loadProviders(sb);
  // Simulate a stale/restored selection not served by any configured provider (pickerModel
  // normally re-syncs it on load, so set it after provider data is ready).
  sb.ctx.model = 'deepseek-v4.1-flash';
  sb.requests.length = 0;
  sb.toasts.length = 0;
  await sb.ctx.window.send();
  assert.equal(posts(sb, /\/messages$/).length, 0, 'unserved/stale model must be blocked');
  assert.equal(posts(sb, /^\/api\/sessions$/).length, 0);
  assert.equal(sb.elements.get('prompt').value, 'stale model');
  assert.ok(hasGuidanceToast(sb));
}

async function testNonRouterModesSendAllowed() {
  // Mock mode: providerData.mode==='mock' => guard must allow (never block mock/preview).
  const mock = await bootSandbox({
    health: {ok: true, provider: 'mock', api_key_configured: false},
    providers: [], models: [{id: 'mock-model', provider: 'mock', name: 'Mock', context: 1000, efforts: ['high']}],
    model: 'deepseek-flash', prompt: 'mock hello',
  });
  await loadProviders(mock);
  assert.equal(mock.evalIn('providerData.mode'), 'mock');
  await sleep(120);
  assert.equal(mock.calls.showApiSetup, 0, 'mock mode must not auto-open provider setup');
  mock.requests.length = 0;
  mock.toasts.length = 0;
  await mock.ctx.window.send();
  await sleep(15);
  assert.equal(posts(mock, /\/messages$/).length, 1, 'mock mode send must not be blocked');
  assert.ok(!hasGuidanceToast(mock));

  // Router data not loaded yet (mode 'loading'): guard must allow instead of false-blocking.
  const loading = await bootSandbox({providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS, prompt: 'before load'});
  loading.requests.length = 0;
  loading.toasts.length = 0;
  await loading.ctx.window.send();
  await sleep(15);
  assert.equal(posts(loading, /\/messages$/).length, 1, 'loading providerData must not block sends');
  assert.ok(!hasGuidanceToast(loading));
}

async function testAutoOpen() {
  // 1) router + no keyed provider + idle home => opens after provider data load; no resurrection.
  const idle = await bootSandbox({providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS});
  await loadProviders(idle);
  await waitFor(() => idle.evalIn("onboardingStep === 'provider'"), 'auto-open idle home');
  assert.equal(idle.calls.showApiSetup, 1);
  assert.equal(idle.elements.get('onboarding').hidden, false);
  // Simulate finishing/skipping setup: should settle, never re-open.
  idle.evalIn("onboardingStep=''; document.getElementById('onboarding').hidden=true;");
  await sleep(320);
  assert.equal(idle.evalIn('onboardingStep'), '', 'onboarding must not resurrect after finish/skip');
  assert.equal(idle.calls.showApiSetup, 1);

  // 2) keyed provider exists => no auto-open.
  const keyed = await bootSandbox({providers: KEYED_DUPLICATE_PROVIDERS, models: ROUTER_MODELS});
  await loadProviders(keyed);
  await sleep(280);
  assert.equal(keyed.calls.showApiSetup, 0, 'keyed provider must suppress auto-open');
  assert.equal(keyed.evalIn('onboardingStep'), '');

  // 2b) keyed provider without models does not count as usable => auto-open still runs.
  const keyedNoModels = await bootSandbox({
    providers: [{id: 'provider-d56b', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: true, models: []}],
    models: ROUTER_MODELS,
  });
  await loadProviders(keyedNoModels);
  await waitFor(() => keyedNoModels.evalIn("onboardingStep === 'provider'"), 'auto-open keyed-without-models');
  assert.equal(keyedNoModels.calls.showApiSetup, 1);

  // 3) preview mode (health 404) => no auto-open.
  const preview = createSandbox({health: {status: 404}, providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS});
  await loadProviders(preview);
  assert.equal(preview.evalIn('providerData.mode'), 'preview');
  await sleep(250);
  assert.equal(preview.calls.showApiSetup, 0, 'preview mode must not auto-open');
  assert.equal(preview.evalIn('onboardingStep'), '');

  // 4) onboarding already active (first-run welcome / provider step) => no extra auto-open.
  for (const step of ['welcome', 'provider']) {
    const active = await bootSandbox({
      providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS, onboardingStep: step, onboardingHidden: false,
    });
    await loadProviders(active);
    await sleep(250);
    assert.equal(active.calls.showApiSetup, 0, 'onboarding ' + step + ' must not be interrupted');
    assert.equal(active.evalIn('onboardingStep'), step);
  }

  // 5) settings page already open => no auto-open, and closing settings must not resurrect it.
  const inSettings = await bootSandbox({
    providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS, settingsHidden: false,
  });
  await loadProviders(inSettings);
  await sleep(250);
  assert.equal(inSettings.calls.showApiSetup, 0, 'settings page must suppress auto-open');
  inSettings.evalIn("document.getElementById('settingsPage').hidden=true;");
  await sleep(320);
  assert.equal(inSettings.calls.showApiSetup, 0, 'closing settings must not resurrect the guide');
  assert.equal(inSettings.evalIn('onboardingStep'), '');

  // 6) not idle home (session open) => no auto-open.
  const inChat = await bootSandbox({providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS});
  inChat.ctx.isHome = false;
  await loadProviders(inChat);
  await sleep(250);
  assert.equal(inChat.calls.showApiSetup, 0, 'non-home state must suppress auto-open');
  assert.equal(inChat.evalIn('onboardingStep'), '');

  // 7) startup loading in progress => waits for the boot loading screen to finish, then opens.
  const loading = await bootSandbox({
    providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS, onboardingStep: 'loading', onboardingHidden: false,
  });
  await loadProviders(loading);
  await sleep(150);
  assert.equal(loading.calls.showApiSetup, 0, 'must not open while startup loading is active');
  loading.evalIn("onboardingStep=''; document.getElementById('onboarding').hidden=true;");
  await waitFor(() => loading.evalIn("onboardingStep === 'provider'"), 'auto-open after loading');
  assert.equal(loading.calls.showApiSetup, 1);

  // 8) missing onboarding DOM (minimal headless sandbox) => quiet no-op, no thrown error.
  const bare = createSandbox({providers: KEYLESS_PROVIDERS, models: ROUTER_MODELS, missingOnboarding: true});
  await loadProviders(bare);
  await sleep(200);
  assert.equal(bare.calls.showApiSetup, 0);
  assert.equal(bare.evalIn('onboardingStep'), '');
}

// settings-page harness: runs everything before the form listeners with stubs like test-onboarding.mjs.
function createSettingsHarness({configured, withSetup = false, providerHandler = null} = {}) {
  const nodes = {
    onboarding: {hidden: true, dataset: {}},
    onboardingContent: {innerHTML: '', classList: {add() {}, remove() {}}},
    settingsPage: {hidden: false, scrollTop: 0},
    settingsPageBody: {innerHTML: ''},
    app: {hidden: false},
    dialog: {open: false, close() {}},
    dialogBody: {innerHTML: ''},
    providerKey: null,
    providerForm: null,
    toast: {hidden: true, textContent: ''},
  };
  const calls = {fetch: [], toasts: [], renderSettings: 0, showApiSetup: 0};
  const storage = {};
  const providerData = {mode: 'router', request: null, configured: configured, hasKey: false};
  const escapeHTML = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;');
  const context = {
    t: (s, p) => String(s).replace(/\{(\w+)\}/g, (_, k) => p?.[k] ?? ''),
    i18nRegister() {},
    escapeHTML,
    button: (action, text, value, cls) => `<button type="button" data-do="${action}"${value === undefined ? '' : ` data-value="${escapeHTML(value)}"`}>${text}</button>`,
    icon: () => '', $: id => nodes[id] ?? null, openCodeGoPresetModels: ['deepseek-v4.1-flash'],
    providerData, onboardingStep: '', settingsTab: '模型', localStorage: {
      getItem: k => (k in storage ? storage[k] : null),
      setItem: (k, v) => { storage[k] = String(v); },
      removeItem: k => { delete storage[k]; },
    }, crypto: {randomUUID: () => 'dedupe-new-uuid'}, location: {hash: ''},
    history: {pushState() {}, state: null}, window: {}, URL,
    presetModelCapability: () => ({context: 1000, efforts: ['high']}),
    providerHostname: url => { try { return new URL(url).hostname.toLowerCase(); } catch (_) { return ''; } },
    isGoProvider: p => /opencode/i.test(String(p?.id || '')) || String(p?.base_url || '').includes('opencode.ai'),
    isGlmProvider: p => /glm/i.test(String(p?.id || '')) || /bigmodel\.cn|z\.ai/.test(String(p?.base_url || '')),
    isMiniMaxProvider: p => /minimax/i.test(String(p?.id || '')) || /minimax/.test(String(p?.base_url || '')),
    isDeepSeek1214Model: () => false, deepSeek1214Note: () => '', nativeSearchAllowed: () => false,
    closeMenu() {}, menu() {}, closeDialog() {}, dialog() {}, renderStrip() {},
    toast: msg => { calls.toasts.push(String(msg)); },
    mountSettingsPage() {},
    providerApi: async (path, options = {}) => {
      calls.fetch.push({path, method: (options.method || 'GET').toUpperCase(), body: options.body});
      if (providerHandler) {
        const handled = await providerHandler(path, options);
        if (handled !== undefined) return handled;
      }
      if (path.startsWith('/api/providers/')) {
        let body = {};
        try { body = JSON.parse(options.body || '{}'); } catch (_) { body = {}; }
        return {ok: true, status: 200, data: {id: decodeURIComponent(path.split('/api/providers/')[1]), base_url: body.base_url || 'https://api.deepseek.com', name: body.name || 'DeepSeek', enabled: true, api_key_configured: Boolean(body.api_key), models: body.models || []}};
      }
      return {ok: true, status: 200, data: {}};
    },
    document: {querySelector: () => null}, settingsDraft: null,
  };
  const code = settingsTop + (withSetup ? '\n' + settingsSetup + '\nthis.__api={showApiSetup,finishApiSetup,renderSetupProvider,handleSettingsPageAction,saveSettingsProvider,startProviderPresetDraft,selectSettingsProvider};' : '\nthis.__api={handleSettingsPageAction,saveSettingsProvider,startProviderPresetDraft,selectSettingsProvider};');
  const vmContext = vm.createContext(context);
  vm.runInContext(code, vmContext, {filename: 'settings-page.js'});
  const evalIn = src => vm.runInContext(src, vmContext);
  return {ctx: context, nodes, calls, providerData, evalIn, storage};
}

function providerFormStub(providerId, keyValue = '', onFocus = null) {
  const focus = name => () => { if (onFocus) onFocus(name); };
  return {
    id: 'providerForm', dataset: {providerId},
    elements: {
      key: {value: keyValue, type: 'password', focus: focus('key')},
      name: {value: 'DeepSeek', focus: focus('name')},
      base_url: {value: 'https://api.deepseek.com', focus: focus('base_url')},
      protocol: {value: 'openai-chat', focus: focus('protocol')},
    },
    querySelector: () => null,
  };
}

async function testPresetDedupe() {
  // existing keyless default DeepSeek + click DeepSeek preset => edit 'deepseek', PUT same id, no new provider.
  const h = createSettingsHarness({configured: [
    {id: 'deepseek', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: false,
      models: [{id: 'deepseek-flash', name: 'deepseek-flash', context: 1000000, efforts: ['high']}]},
  ]});
  // Stub render so the test focuses on the draft/save contract.
  h.ctx.renderSettings = () => { h.calls.renderSettings += 1; };
  const focusLog = [];
  h.nodes.providerForm = providerFormStub('deepseek', '', name => focusLog.push(name));
  const handled = h.ctx.__api.handleSettingsPageAction('choose-preset', 'deepseek');
  assert.equal(handled, true);
  assert.equal(h.evalIn('settingsDraft.id'), 'deepseek', 'DeepSeek preset must reuse existing deepseek id');
  assert.equal(h.evalIn('settingsSelectedProviderId'), 'deepseek');
  assert.equal(h.evalIn('settingsDraft.api_key_configured'), false, 'draft keeps existing api_key_configured flag');
  assert.equal(h.evalIn('settingsDraft.preset'), 'deepseek');
  assert.equal(h.providerData.configured.length, 1, 'no duplicate provider draft is created');
  assert.deepEqual(focusLog, ['key'], 'existing provider key field should be focused');

  // Saving with a key PUTs /api/providers/deepseek (no new provider id).
  const form = providerFormStub('deepseek', 'sk-test-key');
  h.nodes.providerForm = form;
  await h.ctx.__api.saveSettingsProvider(form);
  const put = h.calls.fetch.find(req => req.method === 'PUT');
  assert.ok(put, 'saving must PUT the existing provider: ' + JSON.stringify(h.calls.fetch));
  assert.equal(put.path, '/api/providers/deepseek');
  const payload = JSON.parse(put.body);
  assert.equal(payload.api_key, 'sk-test-key');
  assert.equal(payload.name, 'DeepSeek');
  assert.deepEqual(payload.models.map(m => m.id), ['deepseek-flash']);
  assert.equal(h.providerData.configured.length, 1, 'saving must not add a duplicate provider');
  assert.ok(h.calls.toasts.some(msg => msg.includes('供应商配置已保存')), 'save toast expected: ' + JSON.stringify(h.calls.toasts));

  // OpenCode Go preset with existing id opencode-go => edits it too.
  const h2 = createSettingsHarness({configured: [
    {id: 'opencode-go', name: 'OpenCode Go', protocol: 'openai-chat', base_url: 'https://opencode.ai/inference/go', enabled: true, api_key_configured: false,
      models: [{id: 'deepseek-v4.1-flash', name: 'deepseek-v4.1-flash', context: 1000000, efforts: ['high']}]},
  ]});
  h2.ctx.renderSettings = () => {};
  h2.nodes.providerForm = providerFormStub('opencode-go');
  h2.ctx.__api.handleSettingsPageAction('choose-preset', 'opencode-go');
  assert.equal(h2.evalIn('settingsDraft.id'), 'opencode-go');
  assert.equal(h2.providerData.configured.length, 1);

  // Keyed copy saved under provider-<uuid> with the same base_url is reused (no third provider).
  const h3 = createSettingsHarness({configured: [
    {id: 'deepseek', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: false, models: [{id: 'deepseek-flash'}]},
    {id: 'provider-d56b', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: true, models: [{id: 'deepseek-flash'}]},
  ]});
  h3.ctx.renderSettings = () => {};
  h3.nodes.providerForm = providerFormStub('deepseek');
  h3.ctx.__api.handleSettingsPageAction('choose-preset', 'deepseek');
  assert.equal(h3.evalIn('settingsDraft.id'), 'deepseek', 'exact preset id wins over duplicates');
  assert.equal(h3.providerData.configured.length, 2);

  // A provider-<uuid> copy without an exact id match is matched by base_url (keeps key flag).
  const h4 = createSettingsHarness({configured: [
    {id: 'provider-aaaa', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: true, models: [{id: 'deepseek-flash'}]},
  ]});
  h4.ctx.renderSettings = () => {};
  h4.nodes.providerForm = providerFormStub('provider-aaaa');
  h4.ctx.__api.handleSettingsPageAction('choose-preset', 'deepseek');
  assert.equal(h4.evalIn('settingsDraft.id'), 'provider-aaaa', 'same base_url must reuse the existing copy');
  assert.equal(h4.evalIn('settingsDraft.api_key_configured'), true);
  assert.equal(h4.providerData.configured.length, 1);

  // Site preset (GLM) reuses the provider already saved for the same site.
  const h5 = createSettingsHarness({configured: [
    {id: 'provider-bbbb', name: 'GLM', protocol: 'openai-chat', base_url: 'https://open.bigmodel.cn/api/paas/v4', enabled: true, api_key_configured: true, models: [{id: 'glm-5.4'}]},
  ]});
  h5.ctx.renderSettings = () => {};
  h5.nodes.providerForm = providerFormStub('provider-bbbb');
  h5.ctx.__api.startProviderPresetDraft('glm', 'cn');
  assert.equal(h5.evalIn('settingsDraft.id'), 'provider-bbbb', 'same site base_url must reuse GLM provider');
  assert.equal(h5.providerData.configured.length, 1);

  // Unmatched preset still creates provider-<uuid>.
  const h6 = createSettingsHarness({configured: [
    {id: 'deepseek', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: false, models: [{id: 'deepseek-flash'}]},
  ]});
  h6.ctx.renderSettings = () => {};
  h6.nodes.providerForm = providerFormStub('provider-dedupe-new-uuid');
  h6.ctx.__api.handleSettingsPageAction('choose-preset', 'opencode-go');
  assert.equal(h6.evalIn('settingsDraft.id'), 'provider-dedupe-new-uuid', 'unmatched preset must create provider-<uuid>');
  assert.equal(h6.providerData.configured.length, 1, 'creating a draft must not mutate saved providers');
}

async function testOnboardingFlow() {
  const configured = [
    {id: 'deepseek', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: false, models: [{id: 'deepseek-flash'}]},
  ];
  const h = createSettingsHarness({configured, withSetup: true});
  h.ctx.onboardingStep = 'provider';
  h.nodes.onboarding.hidden = false;
  h.ctx.__api.showApiSetup();
  let html = h.nodes.onboardingContent.innerHTML;
  assert.ok(html.includes('添加供应商'), 'setup should offer adding a provider');
  assert.ok(html.includes('跳过'), 'setup should still allow skipping');
  assert.ok(html.includes('在供应商设置中添加你的 API 和模型'), 'setup status copy expected');

  // Configure flow opens the provider choices; choosing DeepSeek edits existing default.
  h.ctx.__api.handleSettingsPageAction('configure-api-setup');
  assert.ok(h.nodes.onboardingContent.innerHTML.includes('选择供应商'));
  assert.ok(h.nodes.onboardingContent.innerHTML.includes('data-value="deepseek"'));
  h.ctx.__api.handleSettingsPageAction('setup-preset', 'deepseek');
  assert.equal(h.evalIn('settingsDraft.id'), 'deepseek', 'onboarding DeepSeek preset must reuse existing id');
  html = h.nodes.onboardingContent.innerHTML;
  assert.ok(html.includes('id="providerForm"'), 'provider form should render in onboarding');
  assert.ok(html.includes('data-provider-id="deepseek"'), 'form must target existing provider id');
  assert.ok(!/data-provider-id="provider-/.test(html), 'must not create a provider-<uuid> duplicate');

  // Continue/skip still finishes onboarding and persists the onboarded flag.
  h.ctx.__api.handleSettingsPageAction('finish-api-setup', 'configured');
  assert.equal(h.ctx.onboardingStep, '', 'finishApiSetup clears onboardingStep');
  assert.equal(h.nodes.onboarding.hidden, true, 'finishApiSetup hides onboarding');
  assert.equal(h.storage['budian-onboarded'], 'true');
  assert.equal('budian-onboard-skip' in h.storage, false);
  assert.equal(h.evalIn('settingsDraft'), null);
  assert.equal(h.evalIn('settingsSelectedProviderId'), null);

  // Keyed provider => setup shows the configured summary and continue action.
  const keyed = createSettingsHarness({configured: [
    {id: 'provider-d56b', name: 'DeepSeek', protocol: 'openai-chat', base_url: 'https://api.deepseek.com', enabled: true, api_key_configured: true, models: [{id: 'deepseek-flash'}]},
  ], withSetup: true});
  keyed.ctx.onboardingStep = 'provider';
  keyed.ctx.__api.showApiSetup();
  const keyedHtml = keyed.nodes.onboardingContent.innerHTML;
  assert.ok(keyedHtml.includes('继续使用'), 'configured key should offer continue');
  assert.ok(keyedHtml.includes('添加其他供应商'), 'configured key should offer adding another provider');
  assert.ok(keyedHtml.includes('DeepSeek'));
}

async function main() {
  await testBlockedSendNoKey();
  console.log('  ok send blocked without API key (prompt kept, no POST, setup opened, recovery allowed)');
  await testAllowedSendKeyedDuplicates();
  console.log('  ok keyed provider wins over keyless defaults (any keyed provider serving model)');
  await testBlockedWhenNoKeyedProviderServesModel();
  console.log('  ok unserved/stale model blocked even when another keyed provider exists');
  await testNonRouterModesSendAllowed();
  console.log('  ok mock/loading modes never blocked');
  await testAutoOpen();
  console.log('  ok auto-open only for router+no-key+idle-home, retries during startup, no resurrection');
  await testPresetDedupe();
  console.log('  ok provider presets reuse existing providers (no provider-<uuid> duplicates)');
  await testOnboardingFlow();
  console.log('  ok onboarding setup flow still works (add/skip/continue)');
  console.log('provider key guidance: PASS');
}

main().then(() => process.exit(0), error => {
  console.error(error && error.stack ? error.stack : error);
  process.exit(1);
});
