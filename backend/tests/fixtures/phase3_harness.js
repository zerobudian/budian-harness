"use strict";
/*
 * M30 / 真实前端行为测试夹具。
 *
 * 不是源码字符串匹配：这里在 Node vm 里加载真实的 dist/*.js，提供最小 DOM 桩、
 * 可推进的假定时器、可观测的 fetch 与 WebSocket，然后由 scenarios 驱动真实的
 * 点击/发送/回执路径，把可观测结果（请求、DOM、状态）交给 Python 断言。
 */
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ROOT = path.resolve(__dirname, "..", "..", "..");
const DIST = path.join(ROOT, "dist");

function readDist(name) {
  return fs.readFileSync(path.join(DIST, name), "utf8");
}

function createClassList(el) {
  const classes = new Set();
  return {
    add(...names) { names.forEach(n => classes.add(String(n))); },
    remove(...names) { names.forEach(n => classes.delete(String(n))); },
    toggle(name, force) {
      const on = force === undefined ? !classes.has(name) : Boolean(force);
      if (on) classes.add(name); else classes.delete(name);
      return on;
    },
    contains(name) { return classes.has(name); },
    get length() { return classes.size; },
    _el: el,
  };
}

class FakeElement {
  constructor(tag, id) {
    this.tagName = String(tag || "div").toUpperCase();
    this.nodeName = this.tagName;
    this.id = id || "";
    this.dataset = {};
    this.style = {
      setProperty(name, value) { /* noop */ },
      removeProperty() { /* noop */ },
      getPropertyValue() { return ""; },
    };
    this.classList = createClassList(this);
    this.children = [];
    this.childNodes = this.children;
    this.parentElement = null;
    this.parentNode = null;
    this.attributes = new Map();
    this.listeners = new Map();
    this.hidden = false;
    this.open = false;
    this.value = "";
    this.textContent = "";
    this.title = "";
    this.type = "";
    this.disabled = false;
    this.checked = false;
    this.files = [];
    this.selectedIndex = 0;
    this._innerHTML = "";
    this.elements = {};
  }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(value) {
    this._innerHTML = String(value == null ? "" : value);
    this.children = [];
    this.childNodes = this.children;
  }
  get className() {
    const out = [];
    // classList internal set is not enumerated; tests only need
    // contains/add/remove behavior, so expose what we can.
    return out.join(" ");
  }
  set className(value) {
    this.classList = createClassList(this);
    String(value || "").split(/\s+/).filter(Boolean).forEach(name => this.classList.add(name));
  }
  appendChild(node) {
    if (node) {
      node.parentElement = this;
      node.parentNode = this;
      this.children.push(node);
    }
    return node;
  }
  append(...nodes) {
    nodes.forEach(node => {
      if (typeof node === "string") return;
      this.appendChild(node);
    });
  }
  insertBefore(node, ref) {
    if (!node) return node;
    node.parentElement = this;
    node.parentNode = this;
    const at = ref ? this.children.indexOf(ref) : -1;
    if (at >= 0) this.children.splice(at, 0, node);
    else this.children.push(node);
    return node;
  }
  replaceChildren(...nodes) {
    this.children.length = 0;
    this.append(...nodes);
  }
  remove() {
    const parent = this.parentElement;
    if (!parent) return;
    const at = parent.children.indexOf(this);
    if (at >= 0) parent.children.splice(at, 1);
    this.parentElement = null;
    this.parentNode = null;
  }
  removeChild(node) {
    const at = this.children.indexOf(node);
    if (at >= 0) this.children.splice(at, 1);
    return node;
  }
  cloneNode() { return new FakeElement(this.tagName, this.id); }
  setAttribute(name, value) { this.attributes.set(String(name), String(value)); }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  removeAttribute(name) { this.attributes.delete(String(name)); }
  hasAttribute(name) { return this.attributes.has(String(name)); }
  addEventListener(type, fn) {
    if (typeof fn !== "function") return;
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  removeEventListener(type, fn) {
    const list = this.listeners.get(type);
    if (!list) return;
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  }
  dispatchEvent(event) {
    const list = this.listeners.get(event.type) || [];
    for (const fn of list.slice()) fn.call(this, event);
    return true;
  }
  querySelector(selector) {
    if (!this._queryCache) this._queryCache = new Map();
    const key = String(selector);
    if (!this._queryCache.has(key)) this._queryCache.set(key, new FakeElement("div"));
    return this._queryCache.get(key);
  }
  querySelectorAll(selector) {
    if (String(selector).includes("data-icon")) return [];
    return [];
  }
  closest() { return null; }
  matches() { return false; }
  contains(node) { return node === this || this.children.includes(node); }
  focus() { /* noop */ }
  blur() { /* noop */ }
  select() { /* noop */ }
  click() { /* noop */ }
  scrollTo() { /* noop */ }
  setPointerCapture() { /* noop */ }
  releasePointerCapture() { /* noop */ }
  getBoundingClientRect() { return { top: 0, left: 0, right: 100, bottom: 100, width: 100, height: 100 }; }
  showModal() { this.open = true; }
  close() { this.open = false; }
}

function createHarness() {
  let now = 0;
  let nextTimerId = 1;
  const timers = new Map();
  const fetchCalls = [];
  const wsInstances = [];
  const localStorageData = new Map();
  let fetchHandler = async () => jsonResponse({ ok: true });

  function jsonResponse(data, status = 200) {
    const body = JSON.stringify(data);
    return {
      ok: status >= 200 && status < 300,
      status,
      headers: { get: () => "application/json" },
      async text() { return body; },
      async json() { return JSON.parse(body); },
    };
  }

  function fakeSetTimeout(fn, ms, ...args) {
    const id = nextTimerId++;
    timers.set(id, { id, fn, at: now + Math.max(0, Number(ms) || 0), interval: null, args });
    return id;
  }
  function fakeSetInterval(fn, ms, ...args) {
    const id = nextTimerId++;
    const every = Math.max(1, Number(ms) || 0);
    timers.set(id, { id, fn, at: now + every, interval: every, args });
    return id;
  }
  function clearTimer(id) { timers.delete(id); }
  async function flushMicrotasks(times = 8) {
    for (let i = 0; i < times; i++) await new Promise(resolve => setImmediate(resolve));
  }
  async function advance(ms) {
    const target = now + Math.max(0, Number(ms) || 0);
    await flushMicrotasks();
    for (let guard = 0; guard < 10000; guard++) {
      let next = null;
      for (const timer of timers.values()) {
        if (timer.at <= target && (!next || timer.at < next.at)) next = timer;
      }
      if (!next) break;
      now = next.at;
      if (next.interval == null) timers.delete(next.id);
      else next.at = now + next.interval;
      try { next.fn(...next.args); } catch (e) { /* keep timer loop alive */ }
      await flushMicrotasks();
    }
    now = target;
    await flushMicrotasks();
  }

  const elements = new Map();
  const documentQueryCache = new Map();
  const documentListeners = new Map();
  const windowListeners = new Map();

  function makeElement(id, tag) {
    const el = new FakeElement(tag || "div", id || "");
    if (id) elements.set(id, el);
    return el;
  }

  const documentElement = makeElement("__html", "html");
  const body = makeElement("__body", "body");
  const head = makeElement("__head", "head");
  documentElement.appendChild(body);

  function getElementById(id) {
    if (!elements.has(id)) elements.set(id, new FakeElement("div", id));
    return elements.get(id);
  }
  function addDocumentListener(type, fn, options) {
    if (typeof fn !== "function") return;
    if (!documentListeners.has(type)) documentListeners.set(type, []);
    const capture = Boolean(options && (typeof options === "object" ? options.capture : options));
    documentListeners.get(type).push({ fn, capture });
  }
  function removeDocumentListener(type, fn) {
    const list = documentListeners.get(type);
    if (!list) return;
    const at = list.findIndex(item => item.fn === fn);
    if (at >= 0) list.splice(at, 1);
  }
  function fireDocument(type, event = {}) {
    const evt = Object.assign({
      type,
      target: event.target || new FakeElement("div"),
      preventDefault() {},
      stopPropagation() {},
      stopImmediatePropagation() {},
      defaultPrevented: false,
    }, event);
    evt.stopPropagation = () => { evt.__stopped = true; };
    evt.stopImmediatePropagation = () => { evt.__stopped = true; };
    const list = (documentListeners.get(type) || []).slice();
    // 先捕获阶段（document 上的 capture 监听），再冒泡阶段，符合浏览器委托顺序。
    const ordered = list.filter(item => item.capture).concat(list.filter(item => !item.capture));
    for (const item of ordered) {
      if (evt.__stopped) break;
      try { item.fn.call(documentStub, evt); } catch (e) { evt.__error = e; }
    }
    return evt;
  }
  function addWindowListener(type, fn) {
    if (typeof fn !== "function") return;
    if (!windowListeners.has(type)) windowListeners.set(type, []);
    windowListeners.get(type).push(fn);
  }
  function removeWindowListener(type, fn) {
    const list = windowListeners.get(type);
    if (!list) return;
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  }

  const documentStub = {
    readyState: "loading",
    documentElement,
    body,
    head,
    visibilityState: "visible",
    hidden: false,
    activeElement: body,
    getElementById,
    createElement: tag => new FakeElement(tag),
    createDocumentFragment: () => new FakeElement("fragment"),
    querySelector: selector => {
      const key = "doc:" + String(selector);
      if (!documentQueryCache.has(key)) documentQueryCache.set(key, new FakeElement("div"));
      return documentQueryCache.get(key);
    },
    querySelectorAll: () => [],
    addEventListener: addDocumentListener,
    removeEventListener: removeDocumentListener,
    dispatchEvent: evt => fireDocument(evt && evt.type, evt || {}),
  };

  const locationStub = {
    protocol: "http:",
    host: "127.0.0.1:8787",
    hostname: "127.0.0.1",
    port: "8787",
    href: "http://127.0.0.1:8787/",
    origin: "http://127.0.0.1:8787",
    pathname: "/",
    search: "",
    hash: "",
    reload() {},
    assign() {},
  };

  const historyEntries = [{ state: null, hash: "" }];
  let historyIndex = 0;
  function hashFromUrl(url) {
    const text = String(url || "");
    const at = text.indexOf("#");
    return at >= 0 ? text.slice(at) : "";
  }
  function cloneState(state) {
    return state === undefined ? null : JSON.parse(JSON.stringify(state));
  }
  function syncLocationFromHistory() {
    const entry = historyEntries[historyIndex] || { hash: "" };
    locationStub.hash = entry.hash;
    locationStub.href = "http://127.0.0.1:8787/" + entry.hash;
  }
  function dispatchPopState() {
    const evt = {
      type: "popstate",
      state: historyStub.state,
      preventDefault() {},
      stopPropagation() {},
    };
    for (const fn of (windowListeners.get("popstate") || []).slice()) {
      try { fn.call(context, evt); } catch (e) { vmConsole.error(e); }
    }
  }
  const historyStub = {
    get length() { return historyEntries.length; },
    get state() { const entry = historyEntries[historyIndex]; return entry ? entry.state : null; },
    pushState(state, _title, url) {
      const hash = hashFromUrl(url);
      historyEntries.splice(historyIndex + 1);
      historyEntries.push({ state: cloneState(state), hash });
      historyIndex = historyEntries.length - 1;
      syncLocationFromHistory();
    },
    replaceState(state, _title, url) {
      const hash = hashFromUrl(url);
      historyEntries[historyIndex] = { state: cloneState(state), hash };
      syncLocationFromHistory();
    },
    back() {
      if (historyIndex <= 0) return;
      historyIndex -= 1;
      syncLocationFromHistory();
      queueMicrotask(dispatchPopState);
    },
    forward() {
      if (historyIndex >= historyEntries.length - 1) return;
      historyIndex += 1;
      syncLocationFromHistory();
      queueMicrotask(dispatchPopState);
    },
    go(delta) {
      const next = historyIndex + Number(delta || 0);
      if (next < 0 || next >= historyEntries.length || next === historyIndex) return;
      historyIndex = next;
      syncLocationFromHistory();
      queueMicrotask(dispatchPopState);
    },
  };

  class FakeWebSocket {
    constructor(url) {
      this.url = String(url);
      this.readyState = 0;
      this.sent = [];
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      this._listeners = new Map();
      wsInstances.push(this);
    }
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    }
    removeEventListener(type, fn) {
      const list = this._listeners.get(type) || [];
      const at = list.indexOf(fn);
      if (at >= 0) list.splice(at, 1);
    }
    send(data) { this.sent.push(String(data)); }
    close(code = 1000, reason = "") {
      if (this.readyState === 3) return;
      this.readyState = 3;
      this.closeCode = code;
      this.closeReason = reason;
      this._emit("close", { code, reason, wasClean: code === 1000 });
    }
    _emit(type, event) {
      const handler = this["on" + type];
      if (typeof handler === "function") handler.call(this, event);
      for (const fn of (this._listeners.get(type) || []).slice()) fn.call(this, event);
    }
    open() {
      this.readyState = 1;
      this._emit("open", {});
    }
    message(payload) {
      this._emit("message", { data: JSON.stringify(payload) });
    }
    fail(code = 1006) {
      this.readyState = 3;
      this._emit("close", { code, wasClean: false });
    }
  }

  const localStorage = {
    getItem(key) { return localStorageData.has(String(key)) ? localStorageData.get(String(key)) : null; },
    setItem(key, value) { localStorageData.set(String(key), String(value)); },
    removeItem(key) { localStorageData.delete(String(key)); },
    clear() { localStorageData.clear(); },
  };

  const vmConsole = {
    log: (...args) => process.stderr.write(args.map(String).join(" ") + "\n"),
    info: (...args) => process.stderr.write(args.map(String).join(" ") + "\n"),
    warn: (...args) => process.stderr.write(args.map(String).join(" ") + "\n"),
    error: (...args) => process.stderr.write(args.map(String).join(" ") + "\n"),
    debug: () => {},
  };
  const context = {
    console: vmConsole,
    document: documentStub,
    location: locationStub,
    history: historyStub,
    localStorage,
    navigator: { userAgent: "node-phase3-harness", language: "zh-CN" },
    innerWidth: 1280,
    innerHeight: 800,
    getComputedStyle: () => ({ getPropertyValue: () => "260px" }),
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }),
    setTimeout: fakeSetTimeout,
    clearTimeout: clearTimer,
    setInterval: fakeSetInterval,
    clearInterval: clearTimer,
    requestAnimationFrame: fn => fakeSetTimeout(fn, 16),
    cancelAnimationFrame: clearTimer,
    queueMicrotask,
    fetch: async (url, options = {}) => {
      const call = {
        url: String(url),
        method: String((options && options.method) || "GET").toUpperCase(),
        headers: (options && options.headers) || {},
        body: options && options.body !== undefined ? String(options.body) : undefined,
      };
      fetchCalls.push(call);
      const result = await fetchHandler(call);
      if (result && typeof result === "object" && typeof result.ok === "boolean" && typeof result.status === "number") return result;
      return jsonResponse(result === undefined ? { ok: true } : result, 200);
    },
    WebSocket: FakeWebSocket,
    URL,
    URLSearchParams,
    TextEncoder,
    TextDecoder,
    AbortController,
    AbortSignal,
    Event: class Event { constructor(type, init = {}) { Object.assign(this, init); this.type = type; } },
    CustomEvent: class CustomEvent extends Event { constructor(type, init = {}) { super(type, init); this.detail = init.detail; } },
    FormData: class FormData {
      constructor(form) {
        this._values = new Map();
        if (form && form.elements) {
          for (const [name, el] of Object.entries(form.elements)) {
            if (el && el.name === undefined) el.name = name;
          }
        }
      }
      has(name) { return this._values.has(name); }
      get(name) { return this._values.has(name) ? this._values.get(name) : ""; }
      set(name, value) { this._values.set(name, String(value)); }
    },
    fetchCalls,
    wsInstances,
    documentListeners,
    addEventListener: addWindowListener,
    removeEventListener: removeWindowListener,
    dispatchEvent(evt) {
      for (const fn of (windowListeners.get(evt && evt.type) || []).slice()) fn.call(context, evt);
      return true;
    },
  };
  context.window = context;
  context.self = context;
  context.globalThis = context;
  // Aliases that app.js expects on `window`.
  context.setTimeout = fakeSetTimeout;
  context.clearTimeout = clearTimer;

  function exposeElement(id) {
    return getElementById(id);
  }

  const loadedScripts = new Set();
  function loadScript(name) {
    if (name === "app.js") {
      for (const dependency of ["client-store.js", "client-router.js"]) {
        if (!loadedScripts.has(dependency)) loadScript(dependency);
      }
    }
    loadedScripts.add(name);
    const source = readDist(name);
    vm.runInContext(source, vmContext, { filename: path.join(DIST, name) });
  }

  const vmContext = vm.createContext(context);

  const harness = {
    context,
    vmContext,
    document: documentStub,
    elements,
    fetchCalls,
    wsInstances,
    localStorage,
    location: locationStub,
    history: historyStub,
    FakeElement,
    FakeWebSocket,
    getElementById,
    exposeElement,
    fireDocument,
    fireWindow(type, event = {}) {
      for (const fn of (windowListeners.get(type) || []).slice()) fn.call(context, Object.assign({ type, preventDefault() {}, stopPropagation() {} }, event));
    },
    setFetchHandler(handler) { fetchHandler = handler; },
    respondJson(data, status = 200) { return jsonResponse(data, status); },
    addWindowListener,
    removeWindowListener,
    loadScript,
    flushMicrotasks,
    advance,
    now: () => now,
    pendingTimers: () => [...timers.values()],
    loadFrontend(names) {
      for (const name of names) loadScript(name);
    },
    bootDocument() {
      documentStub.readyState = "interactive";
      fireDocument("DOMContentLoaded", {});
    },
    evalInContext(code) {
      return vm.runInContext(code, vmContext);
    },
    async evalAsync(code) {
      return await vm.runInContext(code, vmContext);
    },
  };
  return harness;
}

module.exports = { createHarness, readDist, ROOT, DIST };
