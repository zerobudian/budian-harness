// Desktop shell contracts (no browser or network required):
// 1. dist/desktop-splash.html waits for /api/health then navigates the app window
//    to the local web UI (never opens the system browser on startup).
// 2. dist/external-links.js hands external links (anchors / window.open /
//    about:blank popups) to the Tauri `open_external_url` command, keeps
//    same-origin links in the window and is a no-op in plain browsers.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const root = new URL('../../', import.meta.url);
const read = (rel) => fs.readFileSync(fileURLToPath(new URL(rel, root)), 'utf8');

// ---------- desktop-splash.html ----------
{
  const html = read('dist/desktop-splash.html');
  assert.doesNotMatch(html, /open_in_browser|open_external_url/);
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  assert.equal(scripts.length, 1, 'expected one inline splash script');
  const replaced = [];
  const note = {hidden: true, textContent: ''};
  let fetchCalls = 0;
  const context = {
    document: {getElementById: (id) => (id === 'note' ? note : null)},
    fetch: async () => { fetchCalls += 1; return {ok: true}; },
    location: {replace: (url) => replaced.push(url)},
    setTimeout: () => 0,
    Date,
    console,
  };
  vm.createContext(context);
  vm.runInContext(scripts[0], context);
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(fetchCalls, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(replaced)), ['http://127.0.0.1:8787/']);
  assert.equal(note.hidden, true);
}

// ---------- external-links.js ----------
function loadExternalLinks({tauri}) {
  const listeners = [];
  const opened = [];
  const calls = [];
  const window = {
    location: {href: 'http://127.0.0.1:8787/'},
    open: (...args) => { opened.push(args); return {native: true}; },
  };
  if (tauri) {
    window.__TAURI__ = {core: {invoke: (cmd, args) => { calls.push([cmd, args]); return Promise.resolve(); }}};
  }
  const document = {
    addEventListener: (type, fn, capture) => listeners.push({type, fn, capture}),
  };
  const context = {window, document, URL, console};
  vm.createContext(context);
  vm.runInContext(read('dist/external-links.js'), context);
  return {window, listeners, opened, calls};
}

function anchor(href, flags = {}) {
  return {
    getAttribute: (name) => (name === 'href' ? href : null),
    hasAttribute: (name) => Object.prototype.hasOwnProperty.call(flags, name),
    closest: function (selector) { return selector === 'a[href]' ? this : null; },
  };
}

function clickEvent(target, button = 0, type = 'click') {
  const state = {defaultPrevented: false, propagationStopped: false};
  return {
    type, button, target,
    get defaultPrevented() { return state.defaultPrevented; },
    preventDefault() { state.defaultPrevented = true; },
    stopPropagation() { state.propagationStopped = true; },
    _state: state,
  };
}

{
  // Plain browser: no Tauri bridge -> no interception, original window.open stays.
  const plain = loadExternalLinks({tauri: false});
  assert.equal(plain.listeners.length, 0);
  assert.equal(typeof plain.window.open, 'function');
}

{
  const tauri = loadExternalLinks({tauri: true});
  const click = tauri.listeners.find((item) => item.type === 'click');
  assert.ok(click && click.capture, 'click listener must be capture phase');
  assert.ok(tauri.listeners.find((item) => item.type === 'auxclick'), 'auxclick listener missing');

  // External anchor -> preventDefault + system browser command.
  const external = clickEvent(anchor('https://github.com/zerobudian/budian-harness/releases/latest'));
  click.fn(external);
  assert.equal(external._state.defaultPrevented, true);
  assert.deepEqual(JSON.parse(JSON.stringify(tauri.calls)), [
    ['open_external_url', {url: 'https://github.com/zerobudian/budian-harness/releases/latest'}],
  ]);

  // Same-origin / relative / hash links stay inside the window.
  tauri.calls.length = 0;
  for (const href of ['/settings', 'http://127.0.0.1:8787/x', '#section']) {
    const ev = clickEvent(anchor(href));
    click.fn(ev);
    assert.equal(ev._state.defaultPrevented, false, href);
  }
  assert.equal(tauri.calls.length, 0);
  // Download links keep native behavior even when pointing elsewhere.
  const dl = clickEvent(anchor('https://example.com/file.zip', {download: ''}));
  click.fn(dl);
  assert.equal(dl._state.defaultPrevented, false);
  assert.equal(tauri.calls.length, 0);

  // External anchor opened with middle click is intercepted too.
  const middle = clickEvent(anchor('https://example.com/doc'), 1, 'auxclick');
  tauri.listeners.find((item) => item.type === 'auxclick').fn(middle);
  assert.equal(middle._state.defaultPrevented, true);
  assert.deepEqual(JSON.parse(JSON.stringify(tauri.calls)), [
    ['open_external_url', {url: 'https://example.com/doc'}],
  ]);

  // window.open(external) -> system browser; original window.open not used.
  tauri.calls.length = 0;
  const returned = tauri.window.open('https://github.com/zerobudian/budian-harness/releases/latest', '_blank', 'noopener,noreferrer');
  assert.equal(returned, null);
  assert.deepEqual(JSON.parse(JSON.stringify(tauri.calls)), [
    ['open_external_url', {url: 'https://github.com/zerobudian/budian-harness/releases/latest'}],
  ]);
  assert.equal(tauri.opened.length, 0);

  // about:blank popup + location.replace (about page) -> system browser.
  tauri.calls.length = 0;
  const popup = tauri.window.open('about:blank', '_blank');
  assert.ok(popup && popup.closed === false);
  popup.location.replace('https://b23.tv/F1ty7bh');
  assert.deepEqual(JSON.parse(JSON.stringify(tauri.calls)), [
    ['open_external_url', {url: 'https://b23.tv/F1ty7bh'}],
  ]);
  assert.equal(tauri.opened.length, 0);

  // Same-origin window.open falls through to the original implementation.
  tauri.calls.length = 0;
  tauri.window.open('/local', '_blank');
  assert.equal(tauri.calls.length, 0);
  assert.equal(tauri.opened.length, 1);
}

console.log('desktop shell contracts: PASS');
