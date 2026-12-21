// Regression contracts for chunk-24 boot/i18n fixes (no browser or network):
// 1. desktop-splash.html health probe is bounded (AbortController + timeout race),
//    still retries, rotates welcome lines and shows the 4.5s/90s hints.
// 2. client-router navigate never publishes a route when URL/hash update failed.
// 3. external-links about:blank proxy supports location.href/replace/assign,
//    delegates same-origin/non-http URLs to window.open, and exposes safe
//    document/focus/close behavior.
// 4. i18n.js dispatches budian:language before reloading on language change.
// 5. model-picker.css thinking particles use --particle-strength (not --intensity).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const root = new URL('../../', import.meta.url);
const read = (rel) => fs.readFileSync(fileURLToPath(new URL(rel, root)), 'utf8');

const tests = [];
function test(name, fn) {
  tests.push({name, fn});
}

function makeStorage() {
  const map = new Map();
  return {
    getItem(key) { return map.has(key) ? map.get(key) : null; },
    setItem(key, value) { map.set(String(key), String(value)); },
    removeItem(key) { map.delete(key); },
  };
}

const nextTurn = () => new Promise((resolve) => setImmediate(resolve));

// ---------------------------------------------------------------------------
// 1. desktop-splash.html
// ---------------------------------------------------------------------------

const splashHtml = read('dist/desktop-splash.html');
const splashScripts = [...splashHtml.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
assert.equal(splashScripts.length, 1, 'expected one inline splash script');
const splashSource = splashScripts[0];

function loadSplash({fetchImpl, withAbortController = true}) {
  let now = 0;
  let nextTimerId = 1;
  const timers = new Map();
  const replaced = [];
  const fetchCalls = [];
  const controllers = [];
  const aborted = [];
  const welcomeSeen = [];
  const welcomeClasses = new Set();
  const welcome = {
    textContent: '',
    classList: {
      add(name) { welcomeClasses.add(name); },
      remove(name) { welcomeClasses.delete(name); },
      contains(name) { return welcomeClasses.has(name); },
    },
  };
  const note = {hidden: true, textContent: ''};
  const document = {
    getElementById(id) {
      if (id === 'welcome') return welcome;
      if (id === 'note') return note;
      return null;
    },
  };
  class FakeAbortController {
    constructor() {
      this.aborted = false;
      this.signal = {aborted: false};
      controllers.push(this);
    }
    abort() {
      this.aborted = true;
      this.signal.aborted = true;
      aborted.push(this);
    }
  }
  const sandbox = {
    Math,
    Date: {now: () => now},
    console,
    document,
    location: {replace(url) { replaced.push(url); }},
    setTimeout(fn, ms) {
      const id = nextTimerId++;
      timers.set(id, {fn, at: now + Math.max(0, Number(ms) || 0)});
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
    requestAnimationFrame(fn) { fn(); return 1; },
    Promise,
    Error,
    fetch(url, options) {
      fetchCalls.push({
        url,
        options,
        at: now,
        controller: controllers[controllers.length - 1] || null,
      });
      return fetchImpl(url, options);
    },
  };
  if (withAbortController) sandbox.AbortController = FakeAbortController;

  function recordWelcome() {
    if (welcome.textContent && welcomeSeen[welcomeSeen.length - 1] !== welcome.textContent) {
      welcomeSeen.push(welcome.textContent);
    }
  }

  async function runUntil(target) {
    await nextTurn();
    recordWelcome();
    for (let steps = 0; steps < 2000; steps += 1) {
      let bestId = null;
      let best = null;
      for (const [id, timer] of timers) {
        if (timer.at <= target && (!best || timer.at < best.at)) {
          best = timer;
          bestId = id;
        }
      }
      if (!best) break;
      timers.delete(bestId);
      now = best.at;
      best.fn();
      await nextTurn();
      recordWelcome();
    }
    if (now < target) now = target;
    await nextTurn();
    recordWelcome();
  }

  return {
    sandbox,
    note,
    welcome,
    timers,
    replaced,
    fetchCalls,
    controllers,
    aborted,
    welcomeSeen,
    recordWelcome,
    runUntil,
    get now() { return now; },
  };
}

test('splash health probe times out, aborts, retries and shows waiting/timeout notes while fetch hangs', async () => {
  const h = loadSplash({fetchImpl: () => new Promise(() => {})});
  vm.createContext(h.sandbox);
  vm.runInContext(splashSource, h.sandbox);

  // A hung fetch must not block retries: 2.5s timeout + 600ms poll interval.
  await h.runUntil(5700);
  assert.equal(h.fetchCalls.length, 2, 'hung fetch must be retried');
  assert.equal(h.fetchCalls[0].at, 0);
  assert.equal(h.fetchCalls[1].at, 3100, 'retry must happen after probe timeout + 600ms');
  assert.ok(h.fetchCalls.every((call) => call.options.signal), 'probe should pass AbortSignal');
  assert.equal(h.controllers.length, 2);
  assert.ok(h.controllers.every((controller) => controller.aborted), 'timed-out probes must abort');
  assert.equal(h.aborted.length, 2);
  assert.equal(h.replaced.length, 0);
  assert.equal(h.note.hidden, false);
  assert.match(h.note.textContent, /首次启动约需 1 分钟/);
  assert.ok(h.welcomeSeen.length >= 2, 'welcome carousel must keep rotating while backend hangs');

  // 90s hint still appears because probe keeps running.
  await h.runUntil(92999);
  assert.ok(h.fetchCalls.length >= 30);
  const gaps = h.fetchCalls.slice(1).map((call, index) => call.at - h.fetchCalls[index].at);
  assert.ok(Math.max(...gaps) <= 3100, `retry gaps too long: ${Math.max(...gaps)}`);
  assert.ok(h.controllers.every((controller) => controller.aborted));
  assert.equal(h.replaced.length, 0);
  assert.match(h.note.textContent, /后台服务仍未就绪/);
  assert.ok(h.welcomeSeen.length >= 3);
});

test('splash health probe stays bounded when AbortController is unavailable', async () => {
  const h = loadSplash({fetchImpl: () => new Promise(() => {}), withAbortController: false});
  vm.createContext(h.sandbox);
  vm.runInContext(splashSource, h.sandbox);
  await h.runUntil(3200);
  assert.equal(h.fetchCalls.length, 2, 'timeout race must retry without AbortController');
  assert.equal(h.fetchCalls[1].at, 3100);
  assert.ok(h.fetchCalls.every((call) => call.options.signal === undefined));
  assert.equal(h.replaced.length, 0);
});

test('splash fast-ready path still redirects once and clears timers', async () => {
  const h = loadSplash({fetchImpl: async () => ({ok: true})});
  vm.createContext(h.sandbox);
  vm.runInContext(splashSource, h.sandbox);
  h.recordWelcome();
  await nextTurn();
  await nextTurn();
  assert.deepEqual([...h.replaced], ['http://127.0.0.1:8787/']);
  assert.equal(h.fetchCalls.length, 1);
  assert.equal(h.fetchCalls[0].options.cache, 'no-store');
  assert.ok(h.fetchCalls[0].options.signal);
  assert.equal(h.fetchCalls[0].controller.aborted, false);
  assert.equal(h.timers.size, 0, 'successful probe must clear welcome and probe timers');
  assert.equal(h.note.hidden, true);
  assert.ok(h.welcomeSeen.length >= 1);
});

// ---------------------------------------------------------------------------
// 2. client-router.js
// ---------------------------------------------------------------------------

function makeLocation(initialHash = '', mode = 'normal') {
  const loc = {pathname: '/', search: ''};
  const hashFrom = (value) => String(value || '');
  if (mode === 'readonly-throw') {
    Object.defineProperty(loc, 'hash', {
      get() { return initialHash; },
      set() { throw new Error('SecurityError'); },
    });
  } else if (mode === 'readonly-silent') {
    Object.defineProperty(loc, 'hash', {
      get() { return initialHash; },
      set() {},
    });
  } else {
    let value = initialHash;
    Object.defineProperty(loc, 'hash', {
      enumerable: true,
      configurable: true,
      get() { return value; },
      set(next) { value = hashFrom(next); },
    });
  }
  return loc;
}

function makeHistory(loc, mode = 'ok') {
  let state = null;
  const entries = [];
  const hashFromUrl = (url) => {
    const text = String(url || '');
    const at = text.indexOf('#');
    return at >= 0 ? text.slice(at) : '';
  };
  return {
    entries,
    get state() { return state; },
    pushState(next, _title, url) {
      entries.push(['push', url]);
      if (mode === 'throw') throw new Error('SecurityError');
      state = next;
      loc.hash = hashFromUrl(url);
    },
    replaceState(next, _title, url) {
      entries.push(['replace', url]);
      if (mode === 'throw') throw new Error('SecurityError');
      state = next;
      loc.hash = hashFromUrl(url);
    },
  };
}

function loadRouter({loc, hist}) {
  const storeState = {route: null};
  const store = {
    get(key) { return key === 'route' ? storeState.route : undefined; },
    set(key, value) { if (key === 'route') storeState.route = value; },
  };
  const popstate = [];
  const win = {
    BudianClientStore: store,
    addEventListener(type, fn) { if (type === 'popstate') popstate.push(fn); },
  };
  const context = {window: win, location: loc, history: hist, console};
  vm.createContext(context);
  vm.runInContext(read('dist/client-router.js'), context);
  return {router: win.BudianRouter, storeState, popstate};
}

test('client-router normal push/replace updates URL and published route', () => {
  const loc = makeLocation('');
  const hist = makeHistory(loc);
  const {router, storeState} = loadRouter({loc, hist});
  assert.equal(storeState.route.page, 'home');

  const pushed = router.navigate('#session/s1', {push: true});
  assert.equal(pushed.page, 'session');
  assert.equal(pushed.id, 's1');
  assert.equal(storeState.route.page, 'session');
  assert.equal(storeState.route.id, 's1');
  assert.equal(loc.hash, '#session/s1');
  assert.deepEqual(hist.entries.at(-1), ['push', '/#session/s1']);

  const replaced = router.navigate('#settings');
  assert.equal(replaced.page, 'settings');
  assert.equal(replaced.returnHash, '#session/s1');
  assert.equal(replaced.sessionId, 's1');
  assert.equal(storeState.route.page, 'settings');
  assert.equal(storeState.route.sessionId, 's1');
  assert.equal(storeState.route.hash, '#settings');
  assert.equal(loc.hash, '#settings');
  assert.deepEqual(hist.entries.at(-1), ['replace', '/#settings']);
  assert.equal(router.current().page, 'settings');
});

test('client-router History SecurityError falls back to hash and publishes consistent route', () => {
  const loc = makeLocation('');
  const hist = makeHistory(loc, 'throw');
  const {router, storeState} = loadRouter({loc, hist});
  assert.equal(storeState.route.page, 'home');

  const pushed = router.navigate('#usage', {push: true});
  assert.equal(pushed.page, 'usage');
  assert.equal(storeState.route.page, 'usage');
  assert.equal(loc.hash, '#usage');
  assert.equal(router.current().page, 'usage');

  const replaced = router.navigate('#settings');
  assert.equal(replaced.page, 'settings');
  assert.equal(storeState.route.page, 'settings');
  assert.equal(loc.hash, '#settings');
  assert.equal(router.current().page, 'settings');
});

test('client-router missing History API falls back to location.hash', () => {
  const loc = makeLocation('');
  const {router, storeState} = loadRouter({loc, hist: null});
  const ret = router.navigate('#session/s2', {push: true});
  assert.equal(ret.page, 'session');
  assert.equal(ret.id, 's2');
  assert.equal(storeState.route.page, 'session');
  assert.equal(storeState.route.id, 's2');
  assert.equal(loc.hash, '#session/s2');
  assert.equal(router.current().page, 'session');

  const home = router.navigate('', {push: true});
  assert.equal(home.page, 'home');
  assert.equal(storeState.route.page, 'home');
  assert.equal(loc.hash, '');
  assert.equal(router.current().page, 'home');
});

test('client-router aborts publish when both History and hash updates fail', () => {
  for (const mode of ['readonly-throw', 'readonly-silent']) {
    const loc = makeLocation('', mode);
    const hist = makeHistory(loc, 'throw');
    const {router, storeState} = loadRouter({loc, hist});
    const before = JSON.stringify(storeState.route);
    assert.equal(storeState.route.page, 'home');

    const ret = router.navigate('#settings', {push: true});
    assert.equal(ret, null, `${mode}: failed navigate must report failure`);
    assert.equal(JSON.stringify(storeState.route), before, `${mode}: store must not publish`);
    assert.equal(storeState.route.page, 'home');
    assert.equal(loc.hash, '');
    assert.equal(router.current().page, 'home');
  }
});

// ---------------------------------------------------------------------------
// 3. external-links.js
// ---------------------------------------------------------------------------

function loadExternalLinks() {
  const listeners = [];
  const opened = [];
  const calls = [];
  const window = {
    location: {href: 'http://127.0.0.1:8787/'},
    open: (...args) => { opened.push(args); return {native: true}; },
  };
  window.__TAURI_INTERNALS__ = {
    invoke: (cmd, args) => { calls.push([cmd, args]); return Promise.resolve(); },
  };
  const document = {
    addEventListener(type, fn, capture) { listeners.push({type, fn, capture}); },
  };
  const context = {window, document, URL, console, Promise};
  vm.createContext(context);
  vm.runInContext(read('dist/external-links.js'), context);
  return {window, document, listeners, opened, calls};
}

test('external-links about:blank proxy handles location.href/replace/assign and safe no-ops', () => {
  const env = loadExternalLinks();
  const popup = env.window.open('about:blank', '_blank', 'noopener');
  assert.ok(popup, 'about:blank must return a proxy');
  assert.equal(popup.closed, false);
  assert.equal(popup.opener, null);
  assert.equal(popup.location.href, 'about:blank');
  assert.equal(typeof popup.focus, 'function');
  assert.equal(typeof popup.blur, 'function');
  assert.equal(typeof popup.close, 'function');
  assert.equal(typeof popup.document.write, 'function');
  assert.notEqual(popup.document, env.document, 'proxy document must not alias app document');
  const hrefDesc = Object.getOwnPropertyDescriptor(popup.location, 'href');
  assert.equal(typeof hrefDesc?.get, 'function');
  assert.equal(typeof hrefDesc?.set, 'function');
  assert.equal(env.calls.length, 0);
  assert.equal(env.opened.length, 0);

  popup.location.href = 'https://example.com/href';
  popup.location.replace('https://example.com/replace');
  popup.location.assign('https://example.com/assign');
  popup.location = 'https://example.com/location-set';
  assert.deepEqual(JSON.parse(JSON.stringify(env.calls)), [
    ['open_external_url', {url: 'https://example.com/href'}],
    ['open_external_url', {url: 'https://example.com/replace'}],
    ['open_external_url', {url: 'https://example.com/assign'}],
    ['open_external_url', {url: 'https://example.com/location-set'}],
  ]);
  assert.equal(env.opened.length, 0);

  // Same-origin and non-http navigation is not sent to the system browser;
  // it follows the plain window.open fallback instead of being silently ignored.
  env.calls.length = 0;
  popup.location.href = '/settings';
  popup.location.replace('mailto:someone@example.com');
  popup.location.assign('#section');
  assert.equal(env.calls.length, 0);
  assert.deepEqual(env.opened, [
    ['/settings', '_blank', 'noopener'],
    ['mailto:someone@example.com', '_blank', 'noopener'],
    ['#section', '_blank', 'noopener'],
  ]);

  env.opened.length = 0;
  popup.location.href = 'about:blank';
  popup.location.replace('');
  assert.equal(env.opened.length, 0);
  assert.equal(env.calls.length, 0);

  assert.doesNotThrow(() => {
    popup.focus();
    popup.blur();
    popup.document.open();
    popup.document.write('<p>hello</p>');
    popup.document.writeln('world');
    popup.document.body.innerHTML = '<p>ok</p>';
    popup.document.close();
    popup.opener = null;
  });
  assert.equal(popup.window, popup);
  assert.equal(popup.self, popup);
  assert.equal(popup.document.defaultView, popup);
  assert.equal(popup.closed, false);
  popup.close();
  assert.equal(popup.closed, true);

  // Direct window.open behavior stays unchanged.
  env.calls.length = 0;
  assert.equal(env.window.open('https://example.com/direct', '_blank'), null);
  assert.deepEqual(JSON.parse(JSON.stringify(env.calls)), [
    ['open_external_url', {url: 'https://example.com/direct'}],
  ]);
  env.opened.length = 0;
  env.window.open('/local', '_blank');
  assert.equal(env.calls.length, 1);
  assert.deepEqual(env.opened, [['/local', '_blank', undefined]]);
});

// ---------------------------------------------------------------------------
// 4. i18n.js
// ---------------------------------------------------------------------------

test('i18n setBudianLang dispatches budian:language before reload', () => {
  const local = makeStorage();
  const session = makeStorage();
  const events = [];
  const order = [];
  let langAtDispatch = null;
  const document = {
    documentElement: {lang: 'zh-CN'},
    addEventListener() {},
    getElementById() { return null; },
    querySelectorAll() { return []; },
    dispatchEvent(event) {
      events.push(event);
      order.push(`dispatch:${event.type}`);
      langAtDispatch = document.documentElement.lang;
      return true;
    },
  };
  const location = {reload() { order.push('reload'); }};
  class FakeCustomEvent {
    constructor(type, init) {
      this.type = type;
      this.detail = init && init.detail;
    }
  }
  const window = {};
  const context = {window, document, localStorage: local, sessionStorage: session, location, CustomEvent: FakeCustomEvent, console};
  vm.createContext(context);
  vm.runInContext(read('dist/i18n.js'), context);

  window.setBudianLang('en');
  assert.equal(local.getItem('budian-lang'), 'en');
  assert.equal(document.documentElement.lang, 'en');
  assert.equal(events.length, 1);
  assert.equal(events[0].type, 'budian:language');
  assert.deepEqual(JSON.parse(JSON.stringify(events[0].detail)), {lang: 'en'});
  assert.equal(langAtDispatch, 'en');
  assert.deepEqual(order, ['dispatch:budian:language', 'reload']);

  order.length = 0;
  events.length = 0;
  window.setBudianLang('zh');
  assert.equal(local.getItem('budian-lang'), 'zh');
  assert.equal(document.documentElement.lang, 'zh-CN');
  assert.deepEqual(JSON.parse(JSON.stringify(events[0].detail)), {lang: 'zh'});
  assert.deepEqual(order, ['dispatch:budian:language', 'reload']);
});

test('i18n setBudianLang still reloads when CustomEvent/dispatchEvent is unavailable', () => {
  const local = makeStorage();
  const document = {
    documentElement: {lang: 'zh-CN'},
    addEventListener() {},
    getElementById() { return null; },
    querySelectorAll() { return []; },
  };
  let reloaded = 0;
  const location = {reload() { reloaded += 1; }};
  const window = {};
  const context = {window, document, localStorage: local, sessionStorage: makeStorage(), location, console};
  vm.createContext(context);
  vm.runInContext(read('dist/i18n.js'), context);
  assert.doesNotThrow(() => window.setBudianLang('en'));
  assert.equal(reloaded, 1);
  assert.equal(local.getItem('budian-lang'), 'en');
});

// ---------------------------------------------------------------------------
// 5. model-picker.css
// ---------------------------------------------------------------------------

test('model-picker thinking animations use --particle-strength with preserved levels', () => {
  const css = read('dist/model-picker.css');
  const picker = read('dist/model-picker.js');

  assert.doesNotMatch(css, /--intensity/);
  assert.match(picker, /'--particle-strength': \(0\.18 \+ 0\.62 \* p\)\.toFixed\(2\)/);
  assert.doesNotMatch(picker, /--intensity/);

  const softBlocks = [...css.matchAll(/@keyframes thinking-stream-soft\s*\{([\s\S]*?)\n\}/g)].map((m) => m[1]);
  assert.ok(softBlocks.length >= 2, 'expected thinking-stream-soft keyframes');
  const soft = softBlocks.at(-1);
  assert.match(soft, /opacity:calc\(var\(--opacity\) \* var\(--particle-strength,0\.2\) \* \.72\)/);
  assert.match(soft, /opacity:calc\(var\(--opacity\) \* var\(--particle-strength,0\.2\)\)/);

  const streamBlocks = [...css.matchAll(/@keyframes thinking-stream\s*\{([\s\S]*?)\n\}/g)].map((m) => m[1]);
  assert.ok(streamBlocks.length >= 2, 'expected thinking-stream keyframes');
  const stream = streamBlocks.at(-1);
  assert.match(stream, /12% \{[^}]*opacity:calc\(var\(--opacity\) \* var\(--particle-strength,\.85\)\)/);
  assert.match(stream, /82% \{[^}]*opacity:calc\(var\(--opacity\) \* var\(--particle-strength,\.85\)\)/);

  // Live particle rules select the animations whose keyframes now scale by --particle-strength.
  const liveSoft = css.match(/\.thinking-slider \.thinking-particles i,\s*\.thinking-slider:not\(\.is-maximum\) \.thinking-particles i\s*\{([^}]*)\}/);
  assert.ok(liveSoft, 'live non-max particle rule missing');
  assert.match(liveSoft[1], /opacity:calc\(var\(--opacity\) \* var\(--particle-strength,\.35\)\)/);
  assert.match(liveSoft[1], /animation-name:thinking-stream-soft/);
  const liveMax = css.match(/\.thinking-slider\.is-maximum \.thinking-particles i\s*\{\s*opacity:calc\(var\(--opacity\) \* var\(--particle-strength,\.85\)\);\s*animation-name:thinking-stream;/);
  assert.ok(liveMax, 'live max particle rule missing');
  assert.equal((css.match(/\{/g) || []).length, (css.match(/\}/g) || []).length, 'CSS braces unbalanced');
});

// ---------------------------------------------------------------------------
// Runner
// ---------------------------------------------------------------------------

let failed = 0;
for (const {name, fn} of tests) {
  try {
    await fn();
    console.log(`ok - ${name}`);
  } catch (error) {
    failed += 1;
    console.error(`not ok - ${name}`);
    console.error(String(error && error.stack ? error.stack : error));
  }
}
console.log(`\n${tests.length - failed}/${tests.length} boot/i18n audit checks passed`);
if (failed) process.exitCode = 1;
