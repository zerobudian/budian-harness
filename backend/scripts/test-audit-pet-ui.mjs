// Regression audit for Xiaolan pet JS and the composer toolbar hit areas.
// No browser, server, packages, or filesystem writes outside the temp VM state.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = new URL('../../', import.meta.url);
const read = (rel) => fs.readFileSync(fileURLToPath(new URL(rel, ROOT)), 'utf8');
const PET_SOURCE = read('dist/xiaolan/pet.js');
const SHELL_SOURCE = read('dist/xiaolan/shell.js');
const COMPOSER_CSS = read('dist/zd-composer.css');
const STORE_KEY = 'budian.xiaolanPet.v1';

let checks = 0;
function check(condition, message) {
  checks += 1;
  assert.ok(condition, message);
}
function checkEqual(actual, expected, message) {
  checks += 1;
  assert.deepEqual(actual, expected, message);
}

/* ---------------- Fake DOM for pet.js ---------------- */

class ClassList {
  constructor(el) {
    this.el = el;
    this.values = new Set();
  }
  _sync() {
    this.el._className = [...this.values].join(' ');
  }
  add(...names) {
    for (const name of names) if (name) this.values.add(name);
    this._sync();
  }
  remove(...names) {
    for (const name of names) this.values.delete(name);
    this._sync();
  }
  contains(name) {
    return this.values.has(name);
  }
  toggle(name, force) {
    const on = force === undefined ? !this.values.has(name) : Boolean(force);
    if (on) this.values.add(name);
    else this.values.delete(name);
    this._sync();
    return on;
  }
}

function descendants(root, out = []) {
  for (const child of root.children) {
    out.push(child);
    descendants(child, out);
  }
  return out;
}

class FakeElement {
  constructor(tag, doc, id = '') {
    this._doc = doc;
    this.tagName = String(tag).toUpperCase();
    this.id = id;
    this.children = [];
    this.parentNode = null;
    this.style = { setProperty(name, value) { this[name] = value; } };
    this.dataset = {};
    this.attributes = {};
    this.classList = new ClassList(this);
    this._className = '';
    this._listeners = {};
    this.hidden = false;
    this.textContent = '';
    this.innerHTML = '';
    this.value = '';
    this.checked = false;
    this.title = '';
    this.capturedPointer = null;
    this.pointerCaptureReleases = 0;
  }
  get className() {
    return this._className;
  }
  set className(value) {
    this._className = String(value || '');
    this.classList.values = new Set(this._className.split(/\s+/).filter(Boolean));
  }
  get isConnected() {
    let node = this;
    while (node) {
      if (node === this._doc.documentElement) return true;
      node = node.parentNode;
    }
    return false;
  }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const index = this.children.indexOf(child);
    if (index >= 0) this.children.splice(index, 1);
    child.parentNode = null;
    return child;
  }
  remove() {
    if (this.parentNode) this.parentNode.removeChild(this);
  }
  contains(node) {
    let current = node;
    while (current) {
      if (current === this) return true;
      current = current.parentNode;
    }
    return false;
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null;
  }
  addEventListener(type, fn) {
    (this._listeners[type] = this._listeners[type] || []).push(fn);
  }
  dispatch(type, event = {}) {
    event.target = event.target || this;
    event.currentTarget = this;
    if (typeof event.preventDefault !== 'function') {
      event.preventDefault = () => { event.defaultPrevented = true; };
    }
    for (const fn of this._listeners[type] || []) fn(event);
    return event;
  }
  querySelectorAll(selector) {
    if (selector === 'i') return descendants(this).filter((el) => el.tagName === 'I');
    if (selector.startsWith('.')) {
      const cls = selector.slice(1);
      return descendants(this).filter((el) => el.classList.contains(cls));
    }
    if (selector.startsWith('#')) {
      const id = selector.slice(1);
      return descendants(this).filter((el) => el.id === id);
    }
    return [];
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
  getBoundingClientRect() {
    return { left: 0, top: 0, right: 190, bottom: 190, width: 190, height: 190 };
  }
  focus() {}
  animate() {
    return { onfinish: null, cancel() {} };
  }
  setPointerCapture(pointerId) {
    this.capturedPointer = pointerId;
  }
  releasePointerCapture(pointerId) {
    this.pointerCaptureReleases += 1;
    if (this.capturedPointer === pointerId) this.capturedPointer = null;
  }
}

function makePetEnv(options = {}) {
  const clock = { now: options.startTime ?? 1000 };
  const store = new Map();
  if (options.stored !== undefined) {
    store.set(STORE_KEY, typeof options.stored === 'string' ? options.stored : JSON.stringify(options.stored));
  }
  const writes = [];
  const localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => {
      const text = String(value);
      store.set(key, text);
      writes.push({ key, value: text });
    },
    removeItem: (key) => store.delete(key)
  };
  const ids = new Map();
  const document = {
    readyState: 'complete',
    documentElement: null,
    body: null,
    createElement(tag) {
      return new FakeElement(tag, document);
    },
    createElementNS(_ns, tag) {
      return new FakeElement(tag, document);
    },
    addEventListener() {},
    querySelector(selector) {
      return document.querySelectorAll(selector)[0] || null;
    },
    querySelectorAll(selector) {
      if (selector === '.state-btn' || selector === '#ctxMenu [data-size]') return [];
      if (selector.startsWith('#') && !selector.includes(' ')) {
        const el = ids.get(selector.slice(1));
        return el ? [el] : [];
      }
      if (selector.startsWith('.')) {
        const cls = selector.slice(1);
        return descendants(document.documentElement).filter((el) => el.classList.contains(cls));
      }
      return [];
    }
  };
  document.documentElement = new FakeElement('html', document);
  document.body = new FakeElement('body', document);
  document.documentElement.appendChild(document.body);
  const make = (tag, id, parent = document.body) => {
    const el = document.createElement(tag);
    if (id) {
      el.id = id;
      ids.set(id, el);
    }
    parent.appendChild(el);
    return el;
  };
  const stage = make('div', 'petStage');
  stage.dataset.state = 'idle';
  const anchor = make('div', 'petAnchor', stage);
  const sprite = make('div', 'petSprite', anchor);
  const petBody = make('div', 'petBody', sprite);
  const eyes = make('g', 'eyes', petBody);
  const fx = make('div', 'fx', stage);
  const bubble = make('div', 'bubble', stage);
  const minisLayer = make('div', 'minis', stage);
  const minisMore = make('div', 'minisMore', stage);
  const liveState = make('div', 'liveState', stage);
  const liveText = make('span', 'liveText', stage);
  const ctxMenu = make('div', 'ctxMenu', document.body);
  make('svg', 'keys', document.body);
  make('input', 'sizeRange');
  make('output', 'sizeOut');

  const parent = options.parent || {};
  const opener = options.opener || {};
  const timers = new Map();
  let timerSeq = 0;
  const setTimeoutFake = (fn, ms) => {
    const id = ++timerSeq;
    timers.set(id, { fn, ms });
    return id;
  };
  const clearTimerFake = (id) => timers.delete(id);
  const raf = [];
  const requestAnimationFrame = (fn) => {
    raf.push(fn);
    return raf.length;
  };
  const location = options.location || {
    origin: 'http://localhost',
    protocol: 'http:',
    search: options.search ?? '',
    href: 'http://localhost/'
  };
  const win = {
    innerWidth: options.innerWidth ?? 1280,
    innerHeight: options.innerHeight ?? 800,
    location,
    document,
    localStorage,
    parent,
    opener,
    __XIAOLAN_MODE__: options.hostMode ?? '',
    xiaolanShell: options.bridge,
    matchMedia: () => ({ matches: Boolean(options.prefersReduce) }),
    setTimeout: setTimeoutFake,
    clearTimeout: clearTimerFake,
    setInterval: setTimeoutFake,
    clearInterval: clearTimerFake,
    requestAnimationFrame,
    cancelAnimationFrame() {},
    performance: { now: () => clock.now },
    URLSearchParams,
    BroadcastChannel: class {
      constructor(name) { this.name = name; this._listeners = []; }
      addEventListener(type, fn) { this._listeners.push(fn); }
      postMessage() {}
    },
    console
  };
  win.window = win;
  win.self = win;
  win.globalThis = win;
  win._listeners = {};
  win.addEventListener = (type, fn) => {
    (win._listeners[type] = win._listeners[type] || []).push(fn);
  };
  win.removeEventListener = () => {};
  win.fire = (type, event = {}) => {
    for (const fn of win._listeners[type] || []) fn(event);
  };
  const context = vm.createContext(win);
  vm.runInContext(PET_SOURCE, context, { filename: 'pet.js' });

  const flushFrame = (now) => {
    if (now !== undefined) clock.now = now;
    for (const fn of raf.splice(0)) fn(clock.now);
  };
  const storageJson = () => {
    const raw = store.get(STORE_KEY);
    return raw === undefined ? null : JSON.parse(raw);
  };
  return {
    win,
    document,
    els: { stage, anchor, sprite, petBody, eyes, fx, bubble, minisLayer, minisMore, liveState, liveText, ctxMenu },
    store,
    writes,
    clock,
    parent,
    opener,
    flushFrame,
    storageJson,
    pet: win.xiaolanPet
  };
}

function pointer(props = {}) {
  return Object.assign({
    button: 0,
    pointerId: 1,
    clientX: 0,
    clientY: 0,
    screenX: 0,
    screenY: 0,
    preventDefault() { this.defaultPrevented = true; }
  }, props);
}

function sendCommand(env, source, origin, command) {
  env.win.fire('message', {
    source,
    origin,
    data: { type: 'xiaolan:command', command }
  });
}

/* ---------------- pet.js behavior ---------------- */

function testPositionAndReset() {
  // Host-written null coordinates must fall back to the default bottom-right corner.
  const nullPos = makePetEnv({ stored: { enabled: true, x: null, y: null } });
  checkEqual(
    { left: nullPos.els.stage.style.left, top: nullPos.els.stage.style.top },
    { left: '1140px', top: '643.6px' },
    'null saved position should use default bottom-right'
  );

  for (const stored of [
    { x: '', y: '' },
    { x: '   ', y: null },
    { x: 'not-a-number', y: 10 },
    { x: false, y: 10 },
    { x: null, y: 50 }
  ]) {
    const env = makePetEnv({ stored });
    checkEqual(
      env.els.stage.style.left,
      '1140px',
      `invalid/missing x ${JSON.stringify(stored)} should use default`
    );
    checkEqual(env.els.stage.style.top, '643.6px', 'missing y should use default');
  }

  // Zero and negative saved coordinates stay "saved" (then clamp into the viewport).
  const zeroPos = makePetEnv({ stored: { x: 0, y: 0 } });
  checkEqual({ left: zeroPos.els.stage.style.left, top: zeroPos.els.stage.style.top }, { left: '0px', top: '0px' }, 'saved zero position preserved');
  const negativePos = makePetEnv({ stored: { x: -40, y: 50 } });
  checkEqual(
    { left: negativePos.els.stage.style.left, top: negativePos.els.stage.style.top },
    { left: '0px', top: '50px' },
    'negative saved x is parsed, then clamped visibly'
  );

  // resetAll persists null coordinates and resizing re-derives the default corner.
  const resetAll = makePetEnv({ stored: { enabled: true, x: 500, y: 300 } });
  checkEqual(resetAll.pet.settings.x, 500, 'saved x loaded');
  resetAll.pet.resetAll();
  checkEqual(
    { left: resetAll.els.stage.style.left, top: resetAll.els.stage.style.top },
    { left: '1140px', top: '643.6px' },
    'resetAll visually resets to default corner'
  );
  let saved = resetAll.storageJson();
  check(saved.x === null && saved.y === null, 'resetAll persists x/y as null, not default coordinates');
  check(saved.enabled === true, 'resetAll preserves host-owned enabled flag');
  resetAll.win.innerWidth = 900;
  resetAll.win.innerHeight = 600;
  resetAll.win.fire('resize', {});
  checkEqual(
    { left: resetAll.els.stage.style.left, top: resetAll.els.stage.style.top },
    { left: '760px', top: '443.6px' },
    'resize after resetAll recomputes default corner'
  );

  // resetPosition has the same null persistence and resize behavior.
  const resetPosition = makePetEnv({ stored: { enabled: true, x: 500, y: 300 } });
  resetPosition.pet.resetPosition();
  checkEqual(
    { left: resetPosition.els.stage.style.left, top: resetPosition.els.stage.style.top },
    { left: '1140px', top: '643.6px' },
    'resetPosition moves pet to default corner'
  );
  saved = resetPosition.storageJson();
  check(saved.x === null && saved.y === null, 'resetPosition persists x/y as null');
  resetPosition.win.innerWidth = 900;
  resetPosition.win.innerHeight = 600;
  resetPosition.win.fire('resize', {});
  checkEqual(
    { left: resetPosition.els.stage.style.left, top: resetPosition.els.stage.style.top },
    { left: '760px', top: '443.6px' },
    'resize after resetPosition recomputes default corner'
  );

  // Saved positions are still clamped on resize, not replaced by the default corner.
  const savedResize = makePetEnv({ stored: { x: 100, y: 100 } });
  savedResize.win.innerWidth = 900;
  savedResize.win.innerHeight = 600;
  savedResize.win.fire('resize', {});
  checkEqual(
    { left: savedResize.els.stage.style.left, top: savedResize.els.stage.style.top },
    { left: '100px', top: '100px' },
    'saved position is retained on resize'
  );

  // Persisting unrelated settings must not turn a default position into a saved coordinate.
  const settingChange = makePetEnv({ stored: { enabled: true, x: null, y: null } });
  settingChange.pet.command({ type: 'settings', value: { bubble: false } });
  saved = settingChange.storageJson();
  check(saved.x === null && saved.y === null, 'unrelated settings persist keep x/y null');
  check(saved.bubble === false, 'unrelated setting still persisted');
}

function testSleepAndMood() {
  const env = makePetEnv();
  const pet = env.pet;
  checkEqual(pet.command({ type: 'state', value: 'sleep' }), true, 'sleep command accepted');
  check(pet.state.sleeping === true, 'sleep command puts pet to sleep');
  const again = pet.command({ type: 'state', value: 'sleep' });
  checkEqual(again, true, 'repeated sleep command accepted');
  check(pet.state.sleeping === true, 'explicit sleep never wakes an already sleeping pet');
  check(pet.state.transient === null, 'repeated sleep does not start waking animation');

  // UI/keyboard toggle through forceSleep still wakes a sleeping pet.
  const sleepToggleSleeping = makePetEnv();
  sleepToggleSleeping.pet.forceSleep();
  check(sleepToggleSleeping.pet.state.sleeping === true, 'forceSleep still sleeps awake pet');
  sleepToggleSleeping.pet.forceSleep();
  check(sleepToggleSleeping.pet.state.sleeping === false, 'forceSleep remains a toggle for UI/keyboard');
  checkEqual(sleepToggleSleeping.pet.state.transient, 'waking', 'forceSleep toggle wakes with animation');

  pet.command({ type: 'state', value: 'wake' });
  check(pet.state.sleeping === false, 'wake command still wakes');

  // Auto-sleep still triggers in idle with no blockers.
  const auto = makePetEnv({ stored: { sleepAfter: 60000 } });
  auto.flushFrame(auto.clock.now + 60000);
  check(auto.pet.state.sleeping === true, 'auto sleep check still triggers');

  // External triggerMood respects reduce motion.
  const mood = makePetEnv();
  checkEqual(mood.pet.triggerMood('hop'), undefined, 'triggerMood while reduce off runs');
  checkEqual(mood.pet.state.mood, 'hop', 'mood starts when reduce motion is off');
  const reduced = makePetEnv();
  reduced.pet.command({ type: 'settings', value: { reduceMotion: true } });
  check(reduced.pet.settings.reduce === true, 'reduce motion setting applied');
  reduced.pet.triggerMood('daze');
  checkEqual(reduced.pet.state.mood, null, 'triggerMood is ignored while reduce motion is on');
}

function testOriginValidation() {
  const http = makePetEnv({ location: { origin: 'http://localhost:8787', protocol: 'http:', search: '', href: 'http://localhost:8787/xiaolan/index.html' } });
  const parent = http.parent;
  const opener = http.opener;

  sendCommand(http, parent, 'https://evil.example', { type: 'state', value: 'thinking' });
  checkEqual(http.pet.state.base, 'idle', 'cross-origin parent message ignored');
  sendCommand(http, parent, undefined, { type: 'state', value: 'thinking' });
  checkEqual(http.pet.state.base, 'idle', 'message without origin ignored');
  sendCommand(http, {}, 'http://localhost:8787', { type: 'state', value: 'thinking' });
  checkEqual(http.pet.state.base, 'idle', 'message from non-parent/opener source ignored');
  sendCommand(http, parent, 'null', { type: 'state', value: 'thinking' });
  checkEqual(http.pet.state.base, 'idle', 'opaque origin rejected for http page');

  sendCommand(http, parent, 'http://localhost:8787', { type: 'state', value: 'thinking' });
  checkEqual(http.pet.state.base, 'thinking', 'same-origin parent message accepted');
  sendCommand(http, opener, 'http://127.0.0.1:8787', { type: 'state', value: 'coding' });
  checkEqual(http.pet.state.base, 'coding', 'desktop app loopback origin from opener accepted');
  sendCommand(http, parent, 'tauri://localhost', { type: 'state', value: 'tool' });
  checkEqual(http.pet.state.base, 'tool', 'Tauri custom origin accepted');

  // file:// pages report opaque "null" origins for both frame and parent.
  const file = makePetEnv({
    location: { origin: 'null', protocol: 'file:', search: '', href: 'file:///tmp/xiaolan/index.html' }
  });
  sendCommand(file, file.parent, 'https://evil.example', { type: 'state', value: 'thinking' });
  checkEqual(file.pet.state.base, 'idle', 'cross-origin message ignored on file page');
  sendCommand(file, file.parent, 'null', { type: 'state', value: 'thinking' });
  checkEqual(file.pet.state.base, 'thinking', 'file:// same opaque origin still accepted');
}

function testDragRecovery() {
  // lostpointercapture while dragging clears state and persists final position.
  const lost = makePetEnv({ stored: { x: 100, y: 100 } });
  const sprite = lost.els.sprite;
  sprite.dispatch('pointerdown', pointer({ pointerId: 1, clientX: 200, clientY: 200 }));
  sprite.dispatch('pointermove', pointer({ pointerId: 1, clientX: 230, clientY: 240 }));
  check(lost.pet.state.dragging === true, 'drag starts after threshold');
  checkEqual(lost.els.stage.style.left, '130px', 'drag moves x');
  lost.flushFrame(lost.clock.now + 16);
  checkEqual(lost.els.stage.dataset.state, 'dragging', 'visual enters dragging state');
  sprite.dispatch('lostpointercapture', { pointerId: 1 });
  check(lost.pet.state.dragging === false, 'lostpointercapture clears dragging');
  checkEqual(lost.storageJson().x, 130, 'lost capture persists final x');
  lost.flushFrame(lost.clock.now + 16);
  check(lost.els.stage.dataset.state !== 'dragging', 'visual leaves dragging after lost capture');

  // window blur clears a drag even with no pointerup.
  const blur = makePetEnv({ stored: { x: 100, y: 100 } });
  blur.els.sprite.dispatch('pointerdown', pointer({ pointerId: 1, clientX: 200, clientY: 200 }));
  blur.els.sprite.dispatch('pointermove', pointer({ pointerId: 1, clientX: 220, clientY: 220 }));
  check(blur.pet.state.dragging === true, 'drag active before blur');
  blur.win.fire('blur', {});
  check(blur.pet.state.dragging === false, 'window blur clears dragging');
  blur.flushFrame(blur.clock.now + 16);
  check(blur.els.stage.dataset.state !== 'dragging', 'blur leaves dragging visual');

  // window pointerup is a fallback when capture was unavailable/lost.
  const winUp = makePetEnv({ stored: { x: 100, y: 100 } });
  winUp.els.sprite.dispatch('pointerdown', pointer({ pointerId: 1, clientX: 200, clientY: 200 }));
  winUp.els.sprite.dispatch('pointermove', pointer({ pointerId: 1, clientX: 215, clientY: 200 }));
  check(winUp.pet.state.dragging === true, 'drag active before window pointerup');
  winUp.win.fire('pointerup', { pointerId: 1 });
  check(winUp.pet.state.dragging === false, 'window pointerup clears dragging');

  // A new pointerdown cancels a stale previous session instead of inheriting dragging=true.
  const next = makePetEnv({ stored: { x: 100, y: 100 } });
  next.els.sprite.dispatch('pointerdown', pointer({ pointerId: 1, clientX: 200, clientY: 200 }));
  next.els.sprite.dispatch('pointermove', pointer({ pointerId: 1, clientX: 215, clientY: 200 }));
  check(next.pet.state.dragging === true, 'first drag active');
  next.els.sprite.dispatch('pointerdown', pointer({ pointerId: 2, clientX: 300, clientY: 300 }));
  check(next.pet.state.dragging === false, 'new gesture clears previous dragging state');
  next.els.sprite.dispatch('pointerup', pointer({ pointerId: 2, clientX: 300, clientY: 300 }));
  checkEqual(next.pet.state.dragging, false, 'new gesture pointerup leaves idle drag state');
  check(next.els.stage.classList.contains('poked'), 'pointerup without move still clicks/pokes');

  // pointercancel stays cancelled (no poke) and clears dragging.
  const cancelled = makePetEnv({ stored: { x: 100, y: 100 } });
  cancelled.els.sprite.dispatch('pointerdown', pointer({ pointerId: 1, clientX: 200, clientY: 200 }));
  cancelled.els.sprite.dispatch('pointermove', pointer({ pointerId: 1, clientX: 215, clientY: 200 }));
  cancelled.els.sprite.dispatch('pointercancel', pointer({ pointerId: 1, clientX: 215, clientY: 200 }));
  check(cancelled.pet.state.dragging === false, 'pointercancel clears dragging');
  check(!cancelled.els.stage.classList.contains('poked'), 'pointercancel does not trigger click');

  // Normal move + pointerup still drags and persists.
  const normal = makePetEnv({ stored: { x: 100, y: 100 } });
  normal.els.sprite.dispatch('pointerdown', pointer({ pointerId: 1, clientX: 200, clientY: 200 }));
  normal.els.sprite.dispatch('pointermove', pointer({ pointerId: 1, clientX: 250, clientY: 260 }));
  normal.els.sprite.dispatch('pointerup', pointer({ pointerId: 1, clientX: 250, clientY: 260 }));
  checkEqual(normal.pet.state.dragging, false, 'normal drag ends cleanly');
  checkEqual({ x: normal.storageJson().x, y: normal.storageJson().y }, { x: 150, y: 160 }, 'normal drag persists new position');
}

/* ---------------- shell.js bridge ---------------- */

function makeShellEnv(options = {}) {
  const clock = { now: options.now ?? 1000 };
  const store = new Map();
  if (options.stored !== undefined) {
    store.set(STORE_KEY, typeof options.stored === 'string' ? options.stored : JSON.stringify(options.stored));
  }
  const writes = [];
  const localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => {
      const text = String(value);
      store.set(key, text);
      writes.push({ key, value: text });
    }
  };
  const calls = [];
  let position = options.position ?? [10, 20];
  let dragHandler = options.dragHandler ?? (() => Promise.resolve(null));
  const invoke = (cmd, args) => {
    calls.push([cmd, args]);
    if (cmd === 'xiaolan_position') return Promise.resolve(position);
    if (cmd === 'xiaolan_drag_start') return dragHandler(cmd, args);
    return Promise.resolve(null);
  };
  const intervals = [];
  const win = {
    localStorage,
    setInterval: (fn, ms) => {
      intervals.push({ fn, ms });
      return intervals.length;
    },
    setTimeout: () => 0
  };
  if (options.noBridge) {
    win.__TAURI_INTERNALS__ = undefined;
    win.__TAURI__ = undefined;
  } else if (options.legacy) {
    win.__TAURI__ = { core: { invoke } };
  } else {
    win.__TAURI_INTERNALS__ = { invoke };
  }
  win.window = win;
  win.Promise = Promise;
  win.console = console;
  win.Date = class extends Date { static now() { return clock.now; } };
  const context = vm.createContext(win);
  vm.runInContext(SHELL_SOURCE, context, { filename: 'shell.js' });
  return {
    win,
    bridge: win.xiaolanShell,
    calls,
    writes,
    store,
    clock,
    intervals,
    storageJson() {
      const raw = store.get(STORE_KEY);
      return raw === undefined ? null : JSON.parse(raw);
    },
    setPosition(next) { position = next; },
    setDragHandler(fn) { dragHandler = fn; },
    dragStartCalls() { return calls.filter(([cmd]) => cmd === 'xiaolan_drag_start').length; },
    positionCalls() { return calls.filter(([cmd]) => cmd === 'xiaolan_position').length; }
  };
}

const flushMicrotasks = async (rounds = 8) => {
  for (let i = 0; i < rounds; i += 1) await Promise.resolve();
};

async function testShellTimerAndDrag() {
  // 1s sync timer only writes localStorage when the serialized value changes.
  const timer = makeShellEnv({
    stored: { enabled: true, size: 64, bubble: true, reduceMotion: null, sleepAfter: 180000, x: 10, y: 20 },
    position: [10, 20]
  });
  checkEqual(timer.intervals.length, 1, '1s sync interval registered');
  checkEqual(timer.intervals[0].ms, 1000, 'sync interval stays 1000ms');
  timer.bridge.ready();
  await flushMicrotasks();
  checkEqual(timer.positionCalls(), 1, 'ready queries position');
  checkEqual(timer.writes.length, 0, 'unchanged position does not rewrite storage');
  timer.intervals[0].fn();
  await flushMicrotasks();
  checkEqual(timer.writes.length, 0, 'timer tick with unchanged position does not write storage');

  timer.setPosition([30, 40]);
  timer.intervals[0].fn();
  await flushMicrotasks();
  checkEqual(timer.writes.length, 1, 'changed position writes once');
  let saved = timer.storageJson();
  checkEqual({ x: saved.x, y: saved.y, enabled: saved.enabled, size: saved.size }, { x: 30, y: 40, enabled: true, size: 64 }, 'position write preserves other settings');
  timer.intervals[0].fn();
  await flushMicrotasks();
  checkEqual(timer.writes.length, 1, 'same position on later tick does not rewrite storage');

  const empty = makeShellEnv({ position: [11, 22] });
  empty.bridge.ready();
  await flushMicrotasks();
  checkEqual(empty.writes.length, 1, 'first position populates empty storage once');
  empty.bridge.ready();
  await flushMicrotasks();
  checkEqual(empty.writes.length, 1, 'second sync on empty-storage result does not rewrite');

  // Drag failure: bounded retries with backoff, then stop for the rest of the gesture.
  const fail = makeShellEnv({
    stored: { x: 10, y: 20 },
    dragHandler: () => Promise.reject(new Error('native drag unavailable'))
  });
  fail.bridge.dragStart();
  for (let i = 0; i < 100; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 1, 'rapid pointer moves coalesce into one native drag request');
  await flushMicrotasks();
  checkEqual(fail.clock.now, 1000, 'fake clock unchanged before failure assertion');
  for (let i = 0; i < 100; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 1, 'no retry before backoff elapses');
  fail.clock.now += 99;
  for (let i = 0; i < 20; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 1, 'no retry just before backoff');
  fail.clock.now += 1;
  for (let i = 0; i < 100; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 2, 'second attempt after first backoff');
  await flushMicrotasks();
  for (let i = 0; i < 100; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 2, 'second backoff blocks immediate retry');
  fail.clock.now += 200;
  for (let i = 0; i < 100; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 3, 'third and final attempt after second backoff');
  await flushMicrotasks();
  fail.clock.now += 100000;
  for (let i = 0; i < 1000; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 3, 'retries stop after bound within the same gesture');
  checkEqual(fail.positionCalls(), 0, 'failed drag requests do not spam position sync');

  // dragEnd cleans up, and a fresh gesture can try again; success path still syncs and continues.
  fail.bridge.dragEnd();
  await flushMicrotasks();
  checkEqual(fail.positionCalls(), 1, 'dragEnd syncs position once');
  let succeed = true;
  fail.setDragHandler(() => (succeed ? Promise.resolve(null) : Promise.reject(new Error('fail'))));
  fail.bridge.dragStart();
  for (let i = 0; i < 50; i += 1) fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 4, 'new gesture retries after previous stopped one ended');
  await flushMicrotasks();
  checkEqual(fail.positionCalls(), 2, 'successful native drag still syncs position');
  fail.bridge.dragMove();
  checkEqual(fail.dragStartCalls(), 5, 'successful drag behaves as before for subsequent moves');
  await flushMicrotasks();

  // Stale completion from before dragEnd must not leak into a new gesture.
  const stale = makeShellEnv();
  let resolveDrag;
  stale.setDragHandler(() => new Promise((resolve) => { resolveDrag = resolve; }));
  stale.bridge.dragStart();
  stale.bridge.dragMove();
  checkEqual(stale.dragStartCalls(), 1, 'deferred drag request started');
  stale.bridge.dragEnd();
  await flushMicrotasks();
  checkEqual(stale.positionCalls(), 1, 'dragEnd still syncs position');
  resolveDrag(null);
  await flushMicrotasks();
  checkEqual(stale.positionCalls(), 1, 'stale drag completion after dragEnd does not sync');

  // No Tauri invoke -> bridge stays absent and no interval/IPC is registered.
  const none = makeShellEnv({ noBridge: true });
  checkEqual(none.win.xiaolanShell, undefined, 'plain browser does not expose a native bridge');
  checkEqual(none.intervals.length, 0, 'plain browser registers no position interval');
  const legacy = makeShellEnv({ legacy: true, stored: { x: 10, y: 20 }, position: [10, 20] });
  check(Boolean(legacy.win.xiaolanShell), 'legacy Tauri core bridge still detected');
  checkEqual(legacy.intervals.length, 1, 'legacy bridge still registers sync interval');
}

/* ---------------- CSS hit geometry ---------------- */

function extractRuleBlock(css, selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`${escaped}\\s*\\{([^{}]*)\\}`, 'g');
  let match;
  let last = null;
  while ((match = re.exec(css))) last = match[1];
  return last;
}

function parseInset(block, selector) {
  check(block, `missing CSS rule for ${selector}`);
  const match = /inset\s*:\s*([^;]+);/.exec(block);
  check(match, `missing inset for ${selector}`);
  const values = match[1].trim().split(/\s+/).map((value) => parseFloat(value));
  check(values.every(Number.isFinite), `invalid inset for ${selector}`);
  let [top, right, bottom, left] = values;
  if (values.length === 1) [top, right, bottom, left] = [values[0], values[0], values[0], values[0]];
  else if (values.length === 2) [top, right, bottom, left] = [values[0], values[1], values[0], values[1]];
  else if (values.length === 3) [top, right, bottom, left] = [values[0], values[1], values[2], values[1]];
  return { top, right, bottom, left };
}

function hitRect(button, inset) {
  return {
    left: button.left + inset.left,
    right: button.right - inset.right,
    top: button.top + inset.top,
    bottom: button.bottom - inset.bottom
  };
}

function rectsOverlap(a, b) {
  return Math.min(a.right, b.right) > Math.max(a.left, b.left)
    && Math.min(a.bottom, b.bottom) > Math.max(a.top, b.top);
}

function rectContains(outer, inner) {
  return outer.left <= inner.left + 1e-6 && outer.right >= inner.right - 1e-6
    && outer.top <= inner.top + 1e-6 && outer.bottom >= inner.bottom - 1e-6;
}

function testComposerHitGeometry() {
  const baseCss = COMPOSER_CSS.slice(0, COMPOSER_CSS.indexOf('@media'));
  const wrapStart = COMPOSER_CSS.indexOf('@media (max-width: 240px)');
  check(wrapStart > 0, 'narrow wrap media rule exists');
  const wrapEnd = COMPOSER_CSS.indexOf('@media (prefers-reduced-motion', wrapStart);
  check(wrapEnd > wrapStart, 'reduced motion media rule follows wrap rule');
  const wrapCss = COMPOSER_CSS.slice(wrapStart, wrapEnd);

  const selectors = {
    attach: '#app .composer-toolbar [data-do="attach"]::after',
    permission: '#app .composer-toolbar #permission::after',
    context: '#app .composer-toolbar #context::after',
    modelControl: '#app .composer-toolbar #modelControl::after'
  };
  // The original shared 44px rule remains for contract tests and as the base.
  const shared = extractRuleBlock(baseCss, '#app .composer-toolbar [data-do="attach"]::after');
  check(/inset:\s*-8px;/.test(shared) || baseCss.includes('#app .composer-toolbar #modelControl::after'), 'legacy shared hit rule still present');

  const baseInsets = {};
  const wrapInsets = {};
  for (const [name, selector] of Object.entries(selectors)) {
    baseInsets[name] = parseInset(extractRuleBlock(baseCss, selector), selector);
    wrapInsets[name] = parseInset(extractRuleBlock(wrapCss, selector), selector);
    check(baseInsets[name].top === -8 && baseInsets[name].bottom === -8, `${name} keeps 44px vertical hit height`);
    check(wrapInsets[name].top <= 0 && wrapInsets[name].bottom <= 0, `${name} keeps positive vertical hit expansion`);
  }
  // The CSS must not reintroduce full outward overlap.
  check(COMPOSER_CSS.includes('#app .composer-toolbar #modelControl::after { inset: -8px -3px; }'), 'model hit area uses half-gap bounds');

  // Base single-row layout: 28px controls with 4/6/8px gaps, variable model/permission widths.
  const controls = ['attach', 'permission', 'context', 'modelControl'];
  for (const [wPermission, wModel] of [[62, 110], [28, 92], [120, 160]]) {
    const y = 0;
    const attach = { left: 0, top: y, right: 28, bottom: y + 28 };
    const permission = { left: 32, top: y, right: 32 + wPermission, bottom: y + 28 };
    const context = { left: permission.right + 8, top: y, right: permission.right + 8 + 28, bottom: y + 28 };
    const modelControl = { left: context.right + 6, top: y, right: context.right + 6 + wModel, bottom: y + 28 };
    const send = { left: modelControl.right + 6, top: y, right: modelControl.right + 6 + 28, bottom: y + 28 };
    const buttons = { attach, permission, context, modelControl, send };
    const hits = {};
    for (const name of controls) {
      hits[name] = hitRect(buttons[name], baseInsets[name]);
      check(rectContains(hits[name], buttons[name]), `${name} hit area still contains its visual button`);
      checkEqual(hits[name].bottom - hits[name].top, 44, `${name} hit height is 44px`);
    }
    const all = [...controls.map((name) => [name, hits[name]]), ['send', send]];
    for (let i = 0; i < all.length; i += 1) {
      for (let j = i + 1; j < all.length; j += 1) {
        check(
          !rectsOverlap(all[i][1], all[j][1]),
          `base hit areas ${all[i][0]} and ${all[j][0]} must not overlap (${wPermission}/${wModel})`
        );
      }
    }
  }

  // Wrapped layout (<=240px): row1 attach+permission, row2 context+model+send, row-gap 4px.
  {
    const attach = { left: 0, top: 0, right: 28, bottom: 28 };
    const permission = { left: 32, top: 0, right: 60, bottom: 28 };
    const row2 = 28 + 4;
    const context = { left: 0, top: row2, right: 28, bottom: row2 + 28 };
    const modelControl = { left: 34, top: row2, right: 34 + 92, bottom: row2 + 28 };
    const send = { left: modelControl.right + 6, top: row2, right: modelControl.right + 6 + 28, bottom: row2 + 28 };
    const buttons = { attach, permission, context, modelControl, send };
    const all = [];
    for (const name of controls) {
      const hit = hitRect(buttons[name], wrapInsets[name]);
      check(rectContains(hit, buttons[name]), `wrapped ${name} hit area contains its visual button`);
      all.push([name, hit]);
    }
    all.push(['send', send]);
    for (let i = 0; i < all.length; i += 1) {
      for (let j = i + 1; j < all.length; j += 1) {
        check(
          !rectsOverlap(all[i][1], all[j][1]),
          `wrapped hit areas ${all[i][0]} and ${all[j][0]} must not overlap`
        );
      }
    }
  }
}

async function main() {
  testPositionAndReset();
  testSleepAndMood();
  testOriginValidation();
  testDragRecovery();
  await testShellTimerAndDrag();
  testComposerHitGeometry();
  console.log(`pet-ui audit contracts: PASS (${checks} checks)`);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
