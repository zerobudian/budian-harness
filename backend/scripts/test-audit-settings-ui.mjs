#!/usr/bin/env node
// Regression checks for the settings/UI confirmation audit fixes.
// Loads the real dist scripts in VM environments; no browser or server needed.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { createHarness, DIST } = require("../tests/fixtures/phase3_harness.js");

const results = [];
async function test(name, fn) {
  try {
    await fn();
    results.push({ name, ok: true });
    process.stdout.write("PASS " + name + "\n");
  } catch (error) {
    results.push({ name, ok: false, error });
    process.stdout.write("FAIL " + name + "\n" + ((error && error.stack) || error) + "\n");
  }
}

function loadSettingsHarness(fetchHandler) {
  const h = createHarness();
  h.setFetchHandler(fetchHandler || (async () => h.respondJson({}, 200)));
  for (const name of ["i18n.js", "app.js", "model-picker.js", "settings-page.js"]) h.loadScript(name);
  return h;
}

function loadPickerHarness(fetchHandler) {
  const h = createHarness();
  h.setFetchHandler(fetchHandler || (async () => h.respondJson({}, 200)));
  for (const name of ["i18n.js", "app.js", "model-picker.js"]) h.loadScript(name);
  return h;
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

async function flushAsync(rounds = 4) {
  for (let i = 0; i < rounds; i += 1) await new Promise((resolve) => setImmediate(resolve));
}

const PROVIDERS_JSON = JSON.stringify([
  {
    id: "p1", name: "P1", base_url: "https://p1.example/v1", protocol: "openai-chat",
    enabled: true, api_key_configured: true,
    models: [{ id: "m1", name: "M1", efforts: ["low", "high"], default_effort: "low", effort_field: "reasoning_effort" }],
  },
  {
    id: "p2", name: "P2", base_url: "https://p2.example/v1", protocol: "openai-chat",
    enabled: true, api_key_configured: true,
    models: [{ id: "m2", name: "M2", efforts: ["low", "high"], default_effort: "high", effort_field: "reasoning_effort" }],
  },
]);

function configureProviders(h) {
  h.evalInContext(`
    providerData.mode = "router";
    providerData.request = null;
    providerData.configured = ${PROVIDERS_JSON};
  `);
}

// ---------------------------------------------------------------------------
// 1. Provider draft retention across switching / toggling / new-provider drafts
// ---------------------------------------------------------------------------
await test("settings provider drafts keep unsaved model edits across switches", async () => {
  const h = loadSettingsHarness();
  configureProviders(h);
  const data = JSON.parse(h.evalInContext(`(() => {
    settingsSelectedProviderId = null; settingsDraft = null;
    providerDraftCache.clear(); providerDraftStates.clear();
    selectSettingsProvider("p1");
    settingsDraft.name = "P1 草稿";
    settingsDraft.base_url = "https://edited.example/v1";
    settingsDraft.protocol = "openai-responses";
    settingsDraft.models[0].name = "M1 改名";
    settingsDraft.models.push({ id: "m1-extra", name: "额外模型", efforts: ["high"] });
    const form = $("providerForm");
    form.dataset.providerId = "p1";
    form.elements = {
      name: { value: "P1 草稿" },
      base_url: { value: "https://edited.example/v1" },
      protocol: { value: "openai-responses" }
    };
    stashProviderForm();
    selectSettingsProvider("p2");
    const p2Name = settingsDraft.name;
    const p2Models = settingsDraft.models.map((m) => m.id);
    selectSettingsProvider("p1");
    return JSON.stringify({
      p2Name, p2Models,
      memo: providerDraftCache.get("p1"),
      saved: providerDraftStates.get("p1"),
      draft: {
        name: settingsDraft.name,
        base_url: settingsDraft.base_url,
        protocol: settingsDraft.protocol,
        models: settingsDraft.models.map((m) => ({ id: m.id, name: m.name, efforts: m.efforts }))
      }
    });
  })()`));
  assert.equal(data.p2Name, "P2");
  assert.deepEqual(data.p2Models, ["m2"]);
  assert.deepEqual(data.memo, { name: "P1 草稿", base_url: "https://edited.example/v1", protocol: "openai-responses" });
  assert.ok(data.saved.models.some((m) => m.id === "m1-extra"), "full draft state should include unsaved models");
  assert.equal(data.draft.name, "P1 草稿");
  assert.equal(data.draft.base_url, "https://edited.example/v1");
  assert.equal(data.draft.protocol, "openai-responses");
  assert.deepEqual(data.draft.models.map((m) => m.id), ["m1", "m1-extra"]);
  assert.equal(data.draft.models[0].name, "M1 改名");
  assert.deepEqual(Array.from(data.draft.models[0].efforts), ["low", "high"]);

  const fresh = JSON.parse(h.evalInContext(`(() => {
    providerDraftCache.clear(); providerDraftStates.clear();
    settingsSelectedProviderId = null; settingsDraft = null;
    selectSettingsProvider("p1");
    return JSON.stringify({
      name: settingsDraft.name, base_url: settingsDraft.base_url, protocol: settingsDraft.protocol,
      models: settingsDraft.models.map((m) => m.id)
    });
  })()`));
  assert.equal(fresh.name, "P1");
  assert.equal(fresh.base_url, "https://p1.example/v1");
  assert.equal(fresh.protocol, "openai-chat");
  assert.deepEqual(fresh.models, ["m1"]);
});

await test("new-provider draft survives switching and appears in the model settings rows", async () => {
  const h = loadSettingsHarness();
  configureProviders(h);
  h.evalInContext(`
    onboardingStep = ""; settingsTab = "模型"; $("settingsPage").hidden = false;
    settingsConfirmedProviderId = null;
    selectSettingsProvider("p1");
    const form = $("providerForm");
    form.dataset.providerId = "p1";
    form.elements = { name: { value: "P1" }, base_url: { value: "https://p1.example/v1" }, protocol: { value: "openai-chat" } };
  `);
  const first = JSON.parse(h.evalInContext(`(() => {
    settingsSelectedProviderId = "new1";
    settingsDraft = {
      id: "new1", name: "新供应商草稿", base_url: "https://new.example/v1", protocol: "openai-chat",
      enabled: true, api_key_configured: false, preset: "custom",
      models: [{ id: "nm1", name: "新模型", efforts: ["low", "high"] }]
    };
    const form = $("providerForm");
    form.dataset.providerId = "new1";
    form.elements = { name: { value: "新供应商草稿" }, base_url: { value: "https://new.example/v1" }, protocol: { value: "openai-chat" } };
    stashProviderForm();
    handleSettingsPageAction("settings-provider", "p1", "");
    const body = $("settingsPageBody").innerHTML;
    return JSON.stringify({
      selected: settingsSelectedProviderId,
      draftName: settingsDraft.name,
      hasRow: body.includes('data-value="new1"'),
      hasLabel: body.includes("新供应商草稿"),
      hasDeleteMenu: body.includes('data-do="settings-delete-provider"')
    });
  })()`));
  assert.equal(first.selected, "p1");
  assert.equal(first.draftName, "P1");
  assert.equal(first.hasRow, true);
  assert.equal(first.hasLabel, true);
  assert.equal(first.hasDeleteMenu, false, "unsaved new-provider drafts must not expose a delete menu");

  const restored = JSON.parse(h.evalInContext(`(() => {
    handleSettingsPageAction("settings-provider", "new1", "");
    return JSON.stringify({
      selected: settingsSelectedProviderId,
      draft: settingsDraft,
      rowContains: $("settingsPageBody").innerHTML.includes("新供应商草稿")
    });
  })()`));
  assert.equal(restored.selected, "new1");
  assert.equal(restored.draft.name, "新供应商草稿");
  assert.equal(restored.draft.base_url, "https://new.example/v1");
  assert.deepEqual(Array.from(restored.draft.models.map((m) => m.id)), ["nm1"]);
  assert.equal(restored.rowContains, true);
});

await test("toggling provider updates enabled/api_key flags but keeps unsaved model edits", async () => {
  let patchBody = null;
  const h = loadSettingsHarness(async (call) => {
    if (call.method === "PATCH" && call.url === "/api/providers/p1/enabled") {
      patchBody = call.body;
      return h.respondJson({
        id: "p1", name: "P1", base_url: "https://p1.example/v1", protocol: "openai-chat",
        enabled: false, api_key_configured: true,
        models: [{ id: "m1", name: "M1", efforts: ["low", "high"] }],
      }, 200);
    }
    return h.respondJson({}, 200);
  });
  configureProviders(h);
  h.evalInContext(`
    onboardingStep = ""; settingsTab = "模型"; $("settingsPage").hidden = true;
    providerDraftCache.clear(); providerDraftStates.clear();
    selectSettingsProvider("p1");
    settingsDraft.name = "P1 草稿";
    settingsDraft.models[0].name = "M1 改名";
    settingsDraft.models.push({ id: "extra", name: "Extra", efforts: ["high"] });
    const form = $("providerForm");
    form.dataset.providerId = "p1";
    form.elements = { name: { value: "P1 草稿" }, base_url: { value: "https://p1.example/v1" }, protocol: { value: "openai-chat" } };
    stashProviderForm();
  `);
  await h.evalAsync('changeConfiguredProvider("toggle-provider")');
  assert.ok(patchBody, "toggle should PATCH /api/providers/p1/enabled");
  const data = JSON.parse(h.evalInContext(`JSON.stringify({
    enabled: settingsDraft.enabled,
    api_key_configured: settingsDraft.api_key_configured,
    name: settingsDraft.name,
    models: settingsDraft.models.map((m) => m.id + ":" + m.name),
    providerEnabled: providerData.configured.find((p) => p.id === "p1").enabled
  })`));
  assert.equal(data.providerEnabled, false);
  assert.equal(data.enabled, false);
  assert.equal(data.api_key_configured, true);
  assert.equal(data.name, "P1 草稿");
  assert.deepEqual(data.models, ["m1:M1 改名", "extra:Extra"]);
});

// ---------------------------------------------------------------------------
// 2. Language switch waits for custom-instruction save before reloading
// ---------------------------------------------------------------------------
await test("language switch waits for pending instruction save before setBudianLang reload", async () => {
  const put = deferred();
  let putCount = 0;
  let putBody = null;
  const h = loadSettingsHarness(async (call) => {
    if (call.url === "/api/settings/basic" && call.method === "PUT") {
      putCount += 1;
      putBody = JSON.parse(call.body);
      await put.promise;
      return h.respondJson({}, 200);
    }
    return h.respondJson({}, 200);
  });
  h.reloadCount = 0;
  h.location.reload = () => { h.reloadCount += 1; };
  h.evalInContext(`
    basicSettings = { ...basicSettings, instruction: "", language: "简体中文" };
    basicSettingsDirty = false; basicSettingsSavedInstruction = null;
  `);
  const field = h.getElementById("instruction");
  field.value = "新的自定义指令";
  h.fireDocument("input", { target: field });
  h.fireDocument("change", { target: field });
  h.evalInContext('handleSettingsPageAction("choose-language", "English", null)');
  await h.flushMicrotasks();
  assert.equal(putCount, 1);
  assert.equal(h.reloadCount, 0, "must not reload while instruction PUT is pending");
  assert.equal(h.evalInContext("basicSettings.language"), "简体中文");
  put.resolve();
  await h.flushMicrotasks(20);
  assert.equal(putBody.custom_instructions, "新的自定义指令");
  assert.equal(h.reloadCount, 1);
  assert.equal(h.evalInContext("basicSettings.language"), "English");
  assert.equal(h.evalInContext("basicSettingsSavedInstruction"), "新的自定义指令");
  assert.equal(h.evalInContext("basicSettingsDirty"), false);

  // No instruction changes: switch reloads without an extra PUT.
  const h2 = loadSettingsHarness(async (call) => {
    if (call.url === "/api/settings/basic" && call.method === "GET") {
      return h2.respondJson({ custom_instructions: "KEEP" }, 200);
    }
    return h2.respondJson({}, 200);
  });
  h2.reloadCount = 0;
  h2.location.reload = () => { h2.reloadCount += 1; };
  h2.evalInContext(`
    basicSettings = { ...basicSettings, instruction: "", language: "简体中文" };
    basicSettingsDirty = false; basicSettingsSavedInstruction = null;
    basicSettingsLoadStarted = false; basicSettingsLoadPromise = null; basicSettingsSaveSeq = 0;
    $("instruction").value = "";
  `);
  await h2.evalAsync("ensureBasicSettingsLoaded()");
  await h2.flushMicrotasks();
  assert.equal(h2.getElementById("instruction").value, "KEEP");
  h2.evalInContext('handleSettingsPageAction("choose-language", "English", null)');
  await h2.flushMicrotasks(20);
  assert.equal(h2.reloadCount, 1);
  assert.equal(h2.fetchCalls.filter((c) => c.url === "/api/settings/basic" && c.method === "PUT").length, 0);
});

await test("language switch does not reload or discard input when instruction save fails", async () => {
  let putCount = 0;
  const h = loadSettingsHarness(async (call) => {
    if (call.url === "/api/settings/basic" && call.method === "PUT") {
      putCount += 1;
      return h.respondJson({ detail: "boom" }, 500);
    }
    return h.respondJson({}, 200);
  });
  h.reloadCount = 0;
  h.location.reload = () => { h.reloadCount += 1; };
  h.evalInContext(`
    basicSettings = { ...basicSettings, instruction: "", language: "简体中文" };
    basicSettingsDirty = false; basicSettingsSavedInstruction = null;
  `);
  const field = h.getElementById("instruction");
  field.value = "不能丢的指令";
  h.fireDocument("input", { target: field });
  h.fireDocument("change", { target: field });
  h.evalInContext('handleSettingsPageAction("choose-language", "English", null)');
  await h.flushMicrotasks(30);
  assert.ok(putCount >= 1, "save should have been attempted");
  assert.equal(h.reloadCount, 0, "failed save must not trigger reload");
  assert.equal(h.evalInContext("basicSettings.language"), "简体中文");
  assert.equal(h.getElementById("instruction").value, "不能丢的指令");
  assert.equal(h.evalInContext("basicSettingsDirty"), true);
  assert.equal(h.getElementById("toast").textContent, "自定义指令保存失败");
});

await test("initial custom-instruction load is deduplicated", async () => {
  const h = loadSettingsHarness(async (call) => {
    if (call.url === "/api/settings/basic" && call.method === "GET") {
      return h.respondJson({ custom_instructions: "X" }, 200);
    }
    return h.respondJson({}, 200);
  });
  h.evalInContext(`
    basicSettings = { ...basicSettings, instruction: "", language: "简体中文" };
    basicSettingsDirty = false; basicSettingsSavedInstruction = null;
    basicSettingsLoadStarted = false; basicSettingsLoadPromise = null;
  `);
  await h.evalAsync("Promise.all([ensureBasicSettingsLoaded(), ensureBasicSettingsLoaded()])");
  await h.flushMicrotasks();
  assert.equal(h.fetchCalls.filter((c) => c.url === "/api/settings/basic" && c.method === "GET").length, 1);
  assert.equal(h.getElementById("instruction").value, "X");
  // Calling again after completion still does not issue another GET.
  await h.evalAsync("ensureBasicSettingsLoaded()");
  assert.equal(h.fetchCalls.filter((c) => c.url === "/api/settings/basic" && c.method === "GET").length, 1);
});

// ---------------------------------------------------------------------------
// 3. (Deferred) About-page website links are intentionally locked by tests.
// ---------------------------------------------------------------------------
await test("about website contract remains untouched (deferred item)", async () => {
  const source = fs.readFileSync(path.join(DIST, "settings-page.js"), "utf8");
  assert.match(source, /https:\/\/b23\.tv\/F1ty7bh/);
  assert.match(source, /https:\/\/www\.youtube\.com\/watch\?v=dQw4w9WgXcQ/);
  assert.match(source, /fetch\('https:\/\/ipwho\.is\/'/);
  const contract = fs.readFileSync(path.join(DIST, "..", "backend", "tests", "test_ui_content_contract.py"), "utf8");
  assert.match(contract, /b23\.tv\/F1ty7bh/);
});

// ---------------------------------------------------------------------------
// 4. Model picker saves preference only after an explicit selection
// ---------------------------------------------------------------------------
await test("opening the model picker does not write a model preference", async () => {
  const h = loadPickerHarness();
  configureProviders(h);
  const data = JSON.parse(h.evalInContext(`(() => {
    localStorage.removeItem("budian-model-preference");
    model = "m1"; effort = "high"; pickerProviderId = "p1"; modelPreferenceRestored = false;
    openModelPicker();
    return JSON.stringify({
      saved: localStorage.getItem("budian-model-preference"),
      model, providerId: pickerProviderId
    });
  })()`));
  assert.equal(data.saved, null);
  assert.equal(data.model, "m1");
  assert.equal(data.providerId, "p1");
});

await test("missing saved model falls back visually without overwriting the saved preference", async () => {
  const h = loadPickerHarness();
  configureProviders(h);
  const savedBefore = JSON.stringify({ model: "missing-model", effort: "high", providerId: "p1" });
  const data = JSON.parse(h.evalInContext(`(() => {
    localStorage.setItem("budian-model-preference", ${JSON.stringify(savedBefore)});
    model = ""; effort = ""; pickerProviderId = ""; modelPreferenceRestored = false;
    openModelPicker();
    return JSON.stringify({
      raw: localStorage.getItem("budian-model-preference"),
      model, providerId: pickerProviderId, effort
    });
  })()`));
  assert.equal(data.raw, savedBefore, "opening with a missing preferred model must not overwrite stored preference");
  assert.equal(data.model, "m1");
  assert.equal(data.providerId, "p1");
  assert.equal(data.effort, "low");
});

await test("explicit model/provider selection and effort changes persist preferences", async () => {
  const h = loadPickerHarness();
  configureProviders(h);
  h.evalInContext(`
    providerData.configured[0].models.push({ id: "m1b", name: "M1B", efforts: ["low", "high"], default_effort: "high", effort_field: "reasoning_effort" });
  `);
  const modelChoice = h.evalInContext(`(() => {
    localStorage.removeItem("budian-model-preference");
    model = "m1"; effort = "low"; pickerProviderId = "p1"; modelPreferenceRestored = true;
    handleModelPickerAction("picker-model", "m1b");
    return localStorage.getItem("budian-model-preference");
  })()`);
  assert.deepEqual(JSON.parse(modelChoice), { model: "m1b", effort: "high", providerId: "p1" });
  const providerChoice = h.evalInContext(`(() => {
    handleModelPickerAction("picker-provider", "p2");
    return localStorage.getItem("budian-model-preference");
  })()`);
  assert.deepEqual(JSON.parse(providerChoice), { model: "m2", effort: "high", providerId: "p2" });
  const effortLive = JSON.parse(h.evalInContext(`(() => {
    updatePickerEffort(0, true);
    return localStorage.getItem("budian-model-preference");
  })()`));
  assert.equal(effortLive.effort, "high", "live dragging must not save effort yet");
  const effortCommitted = JSON.parse(h.evalInContext(`(() => {
    updatePickerEffort(0, false);
    return localStorage.getItem("budian-model-preference");
  })()`));
  assert.equal(effortCommitted.effort, "low");
});

// ---------------------------------------------------------------------------
// 5. Remote-control focus preservation + stale response guards
// ---------------------------------------------------------------------------
function createRemoteHarness() {
  const calls = [];
  const toasts = [];
  const focusLog = [];
  const documentListeners = new Map();
  const intervals = new Map();
  const rafQueue = [];
  let nextTimer = 1;
  let fetchHandler = async () => makeResponse({});
  let rootEl = null;
  let document = null;

  class El {
    constructor(tag, attrs = {}) {
      this.tagName = String(tag || "div").toUpperCase();
      this._attrs = {};
      this.children = [];
      this.parent = null;
      this._html = "";
      this._listeners = new Map();
      this.value = "";
      this.checked = false;
      this.type = "";
      this.disabled = false;
      this.selectionStart = 0;
      this.selectionEnd = 0;
      this._classSet = new Set();
      this.classList = {
        add: (name) => { this._classSet.add(name); },
        remove: (name) => { this._classSet.delete(name); },
        contains: (name) => this._classSet.has(name),
      };
      for (const [key, value] of Object.entries(attrs)) this.setAttribute(key, value);
    }
    get id() { return this._attrs.id || ""; }
    set id(value) { this._attrs.id = String(value); }
    setAttribute(name, value) {
      this._attrs[name] = String(value);
      if (name === "value") this.value = String(value);
      if (name === "type") this.type = String(value);
      if (name === "disabled") this.disabled = true;
      if (name === "checked") this.checked = true;
    }
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(this._attrs, name) ? this._attrs[name] : null;
    }
    hasAttribute(name) { return Object.prototype.hasOwnProperty.call(this._attrs, name); }
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    }
    removeEventListener() {}
    focus() {
      if (this.disabled) return;
      focusLog.push(this);
      if (document) document.activeElement = this;
    }
    setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }
    contains(node) {
      if (!node) return false;
      if (node === this) return true;
      return this.children.some((child) => child === node || child.contains(node));
    }
    closest(selector) {
      if (selector === "[data-remote-action]" && this.hasAttribute("data-remote-action")) return this;
      return null;
    }
    querySelectorAll(selector) {
      const out = [];
      const tokens = String(selector).split(",").map((token) => token.trim()).filter(Boolean);
      const matches = (node) => tokens.some((token) => {
        if (token.startsWith("[") && token.endsWith("]")) return node.hasAttribute(token.slice(1, -1));
        return /^[a-zA-Z][a-zA-Z0-9-]*$/.test(token) && node.tagName.toLowerCase() === token.toLowerCase();
      });
      const walk = (node) => {
        for (const child of node.children) {
          if (matches(child)) out.push(child);
          walk(child);
        }
      };
      walk(this);
      return out;
    }
    get innerHTML() { return this._html; }
    set innerHTML(html) {
      this._html = String(html);
      this.children = [];
      parseInto(this, this._html);
    }
  }

  function decodeAttr(value) {
    return value.replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
  }

  function parseInto(parent, html) {
    const tagRe = /<(button|input|section|div|span|label|h3|p|ul|li|strong|output)\b([^>]*)>/g;
    let match;
    while ((match = tagRe.exec(html))) {
      const attrs = {};
      const attrRe = /([a-zA-Z0-9_:-]+)(?:\s*=\s*"([^"]*)")?/g;
      let attr;
      while ((attr = attrRe.exec(match[2]))) {
        attrs[attr[1]] = attr[2] === undefined ? "" : decodeAttr(attr[2]);
      }
      const el = new El(match[1], attrs);
      el.parent = parent;
      parent.children.push(el);
    }
  }

  function findById(root, id) {
    if (!root) return null;
    if (root.id === id) return root;
    for (const child of root.children) {
      const found = findById(child, id);
      if (found) return found;
    }
    return null;
  }

  const dialogEl = new El("dialog", { id: "dialog" });
  rootEl = new El("div", { id: "remoteShareRoot" });
  document = {
    hidden: false,
    activeElement: null,
    getElementById(id) {
      if (id === "dialog") return dialogEl;
      if (id === "remoteShareRoot") return rootEl;
      const found = findById(rootEl, id);
      if (found) return found;
      return null;
    },
    createElement(tag) { return new El(tag); },
    querySelector(selector) {
      return rootEl.querySelectorAll(selector)[0] || null;
    },
    querySelectorAll(selector) { return rootEl.querySelectorAll(selector); },
    addEventListener(type, fn) {
      if (!documentListeners.has(type)) documentListeners.set(type, []);
      documentListeners.get(type).push(fn);
    },
    removeEventListener() {},
  };

  function makeResponse(data, status = 200) {
    return {
      ok: status >= 200 && status < 300,
      status,
      async json() { return data; },
    };
  }

  const context = {
    console: { log() {}, warn() {}, error() {}, info() {} },
    document,
    location: { hostname: "127.0.0.1", reload() {} },
    navigator: {},
    localStorage: { getItem() { return null; }, setItem() {} },
    t: (text, params) => {
      if (!params) return String(text);
      return String(text).replace(/\{(\w+)\}/g, (_, key) => (Object.prototype.hasOwnProperty.call(params, key) ? String(params[key]) : "{" + key + "}"));
    },
    escapeHTML: (value) => String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;",
    }[ch])),
    icon: () => "",
    i18nRegister: () => {},
    toast: (message) => { toasts.push(String(message)); },
    dialog: () => {},
    fetch: async (url, init = {}) => {
      const call = { url: String(url), method: String(init.method || "GET").toUpperCase(), body: init.body };
      calls.push(call);
      return await fetchHandler(call);
    },
    setInterval: (fn) => {
      const id = nextTimer++;
      intervals.set(id, fn);
      return id;
    },
    clearInterval: (id) => { intervals.delete(id); },
    setTimeout: (fn) => {
      const id = nextTimer++;
      void fn;
      return id;
    },
    clearTimeout: () => {},
    requestAnimationFrame: (fn) => { rafQueue.push(fn); return rafQueue.length; },
    queueMicrotask,
  };
  context.window = context;
  context.self = context;
  context.globalThis = context;
  vm.createContext(context);
  const source = fs.readFileSync(path.join(DIST, "remote-control.js"), "utf8");
  vm.runInContext(source, context, { filename: path.join(DIST, "remote-control.js") });

  return {
    context,
    document,
    calls,
    toasts,
    focusLog,
    get root() { return rootEl; },
    setFetchHandler(fn) { fetchHandler = fn; },
    makeResponse,
    findByAction(action, attrs = {}) {
      const nodes = rootEl.querySelectorAll("[data-remote-action]");
      return nodes.find((node) => {
        if (node.getAttribute("data-remote-action") !== action) return false;
        for (const [key, value] of Object.entries(attrs)) {
          if (node.getAttribute(key) !== value) return false;
        }
        return true;
      }) || null;
    },
    click(node) {
      document.activeElement = node;
      for (const fn of (documentListeners.get("click") || []).slice()) {
        fn({ target: node, preventDefault() {} });
      }
    },
    tickPoll() {
      for (const fn of intervals.values()) fn();
    },
    flushRaf() {
      while (rafQueue.length) rafQueue.shift()();
    },
  };
}

function remoteState(overrides = {}) {
  return Object.assign({
    enabled: true,
    available: true,
    bind_required: false,
    secure: false,
    pairing_code: "CODE1",
    pairing_code_expires_in: 120,
    address: "http://192.168.1.5:8787",
    max_online: 3,
    max_online_min: 1,
    max_online_cap: 10,
    devices: [{ id: "d1", name: "Phone", online: true, trusted: false, session_count: 1 }],
  }, overrides);
}

await test("remote-control render preserves focus on device buttons, inputs and copy buttons", async () => {
  const rh = createRemoteHarness();
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") return rh.makeResponse(remoteState(), 200);
    return rh.makeResponse({}, 200);
  });
  await rh.context.window.openRemoteShareDialog();
  assert.match(rh.root.innerHTML, /CODE1/);
  assert.match(rh.root.innerHTML, /Phone/);

  // Poll refresh (innerHTML replacement) keeps focus on the same device action.
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") {
      return rh.makeResponse(remoteState({ pairing_code: "CODE2" }), 200);
    }
    return rh.makeResponse({}, 200);
  });
  const oldTrust = rh.findByAction("trust", { "data-remote-id": "d1" });
  assert.ok(oldTrust);
  rh.document.activeElement = oldTrust;
  rh.tickPoll();
  await flushAsync();
  assert.match(rh.root.innerHTML, /CODE2/);
  const newTrust = rh.findByAction("trust", { "data-remote-id": "d1" });
  assert.ok(newTrust);
  assert.notEqual(newTrust, oldTrust);
  assert.equal(rh.document.activeElement, newTrust);
  assert.equal(rh.focusLog.at(-1), newTrust);

  // Input focus and selection range survive a direct refresh.
  const oldInput = rh.document.getElementById("remoteMaxOnline");
  assert.ok(oldInput);
  oldInput.selectionStart = 1;
  oldInput.selectionEnd = 3;
  rh.document.activeElement = oldInput;
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") {
      return rh.makeResponse(remoteState({ pairing_code: "CODE3", max_online: 4 }), 200);
    }
    return rh.makeResponse({}, 200);
  });
  rh.context.window.openRemoteShareDialog();
  await flushAsync();
  const newInput = rh.document.getElementById("remoteMaxOnline");
  assert.ok(newInput);
  assert.notEqual(newInput, oldInput);
  assert.equal(newInput.value, "4");
  assert.equal(rh.document.activeElement, newInput);
  assert.equal(newInput.selectionStart, 1);
  assert.equal(newInput.selectionEnd, 3);

  // Copy button selection matches the exact copied value.
  const oldCopy = rh.findByAction("copy", { "data-remote-copy": "CODE3" });
  assert.ok(oldCopy);
  rh.document.activeElement = oldCopy;
  rh.context.window.openRemoteShareDialog();
  await flushAsync();
  const newCopy = rh.findByAction("copy", { "data-remote-copy": "CODE3" });
  assert.ok(newCopy);
  assert.notEqual(newCopy, oldCopy);
  assert.equal(rh.document.activeElement, newCopy);
});

await test("remote-control disabled toggle in warning state falls back to an available control", async () => {
  const rh = createRemoteHarness();
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") {
      return rh.makeResponse(remoteState({ enabled: false, pairing_code: "OFF1" }), 200);
    }
    return rh.makeResponse({}, 200);
  });
  await rh.context.window.openRemoteShareDialog();
  const toggle = rh.findByAction("toggle");
  assert.ok(toggle);
  assert.equal(toggle.disabled, false);
  rh.click(toggle);
  // beginEnable() queues the checkbox focus in rAF; restoration must already
  // avoid focusing the disabled switch and move to the first usable control.
  assert.match(rh.root.innerHTML, /remoteWarningAck/);
  const disabledToggle = rh.findByAction("toggle");
  assert.ok(disabledToggle);
  assert.equal(disabledToggle.disabled, true);
  const focused = rh.document.activeElement;
  assert.notEqual(focused, disabledToggle, "disabled toggle must not receive focus");
  assert.equal(focused.disabled, false);
  assert.equal(rh.root.contains(focused), true);
  assert.equal(focused.id, "remoteWarningAck", "fallback should pick the available warning checkbox first");
  // The queued rAF focus remains on an enabled control.
  rh.flushRaf();
  assert.equal(rh.document.activeElement.disabled, false);
  assert.equal(rh.document.activeElement.id, "remoteWarningAck");
});

await test("remote-control disabled toggle during busy falls back to the first available control", async () => {
  const rh = createRemoteHarness();
  const disable = deferred();
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") return rh.makeResponse(remoteState(), 200);
    if (call.url === "/api/remote/disable" && call.method === "POST") return await disable.promise;
    return rh.makeResponse({}, 200);
  });
  await rh.context.window.openRemoteShareDialog();
  const toggle = rh.findByAction("toggle");
  assert.ok(toggle);
  assert.equal(toggle.disabled, false);
  rh.click(toggle);
  await flushAsync();
  const busyToggle = rh.findByAction("toggle");
  assert.ok(busyToggle);
  assert.equal(busyToggle.disabled, true, "toggle should be disabled while request is in flight");
  const focused = rh.document.activeElement;
  assert.notEqual(focused, busyToggle, "disabled busy toggle must not steal focus");
  assert.equal(focused.disabled, false);
  assert.equal(rh.root.contains(focused), true);
  assert.equal(focused.id, "remoteMaxOnline", "fallback should focus the first available control in the dialog");
  assert.ok(rh.calls.some((call) => call.url === "/api/remote/disable" && call.method === "POST"));
  disable.resolve(rh.makeResponse(remoteState({ enabled: false, pairing_code: "OFF2" }), 200));
  await flushAsync();
});

await test("remote-control stale poll response does not overwrite an action result", async () => {
  const rh = createRemoteHarness();
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") return rh.makeResponse(remoteState(), 200);
    return rh.makeResponse({}, 200);
  });
  await rh.context.window.openRemoteShareDialog();
  assert.match(rh.root.innerHTML, /CODE1/);

  const getWaiting = deferred();
  const rotateWaiting = deferred();
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") return await getWaiting.promise;
    if (call.url === "/api/remote/rotate-code" && call.method === "POST") return await rotateWaiting.promise;
    return rh.makeResponse({}, 200);
  });
  const getsBefore = rh.calls.filter((c) => c.url === "/api/remote" && c.method === "GET").length;
  rh.context.window.openRemoteShareDialog(); // stale refresh starts before the action
  await flushAsync();
  assert.equal(rh.calls.filter((c) => c.url === "/api/remote" && c.method === "GET").length, getsBefore + 1);

  const rotate = rh.findByAction("rotate");
  assert.ok(rotate);
  rh.click(rotate);
  await flushAsync();
  assert.ok(rh.calls.some((c) => c.url === "/api/remote/rotate-code" && c.method === "POST"));
  rotateWaiting.resolve(rh.makeResponse(remoteState({ pairing_code: "CODE4" }), 200));
  await flushAsync();
  assert.match(rh.root.innerHTML, /CODE4/);
  const newRotate = rh.findByAction("rotate");
  assert.ok(newRotate);
  assert.equal(rh.document.activeElement, newRotate, "action render should restore focus to rotate");

  getWaiting.resolve(rh.makeResponse(remoteState({ pairing_code: "CODE_OLD" }), 200));
  await flushAsync();
  assert.match(rh.root.innerHTML, /CODE4/);
  assert.ok(!rh.root.innerHTML.includes("CODE_OLD"), "older GET that started before action must be ignored");
});

await test("remote-control out-of-order refresh responses keep the newest state", async () => {
  const rh = createRemoteHarness();
  const first = deferred();
  const second = deferred();
  let getIndex = 0;
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") {
      getIndex += 1;
      return getIndex === 1 ? await first.promise : await second.promise;
    }
    return rh.makeResponse({}, 200);
  });
  rh.context.window.openRemoteShareDialog();
  await flushAsync();
  // Initial load awaiting `first`; provide initial state so the root is open.
  first.resolve(rh.makeResponse(remoteState({ pairing_code: "CODE1" }), 200));
  await flushAsync();
  assert.match(rh.root.innerHTML, /CODE1/);

  const d1 = deferred();
  const d2 = deferred();
  let pendingIndex = 0;
  rh.setFetchHandler(async (call) => {
    if (call.url === "/api/remote" && call.method === "GET") {
      pendingIndex += 1;
      return pendingIndex === 1 ? await d1.promise : await d2.promise;
    }
    return rh.makeResponse({}, 200);
  });
  rh.context.window.openRemoteShareDialog();
  rh.context.window.openRemoteShareDialog();
  await flushAsync();
  assert.equal(pendingIndex, 2);
  d2.resolve(rh.makeResponse(remoteState({ pairing_code: "CODE_NEW" }), 200));
  await flushAsync();
  assert.match(rh.root.innerHTML, /CODE_NEW/);
  d1.resolve(rh.makeResponse(remoteState({ pairing_code: "CODE_STALE" }), 200));
  await flushAsync();
  assert.match(rh.root.innerHTML, /CODE_NEW/);
  assert.ok(!rh.root.innerHTML.includes("CODE_STALE"), "older refresh resolving later must not overwrite newer state");
});

// ---------------------------------------------------------------------------
// 6. Delete provider requires confirmation
// ---------------------------------------------------------------------------
await test("deleting a provider requires confirmation; cancel sends no DELETE", async () => {
  let deleteCount = 0;
  const h = loadSettingsHarness(async (call) => {
    if (call.method === "DELETE" && call.url === "/api/providers/p1") {
      deleteCount += 1;
      return h.respondJson({ id: "p1" }, 200);
    }
    return h.respondJson({}, 200);
  });
  configureProviders(h);
  h.evalInContext(`
    onboardingStep = ""; settingsTab = ""; $("settingsPage").hidden = true;
    providerDraftCache.clear(); providerDraftStates.clear();
    selectSettingsProvider("p1");
    const form = $("providerForm");
    form.dataset.providerId = "p1";
    form.elements = { name: { value: "P1" }, base_url: { value: "https://p1.example/v1" }, protocol: { value: "openai-chat" } };
    stashProviderForm();
  `);
  const cancelRun = h.evalAsync('changeConfiguredProvider("delete-provider")');
  await h.flushMicrotasks();
  const dialogInfo = JSON.parse(h.evalInContext(`JSON.stringify({
    open: $("dialog").open,
    body: $("dialogBody").innerHTML
  })`));
  assert.equal(dialogInfo.open, true);
  assert.match(dialogInfo.body, /确认删除供应商/);
  assert.match(dialogInfo.body, /供应商“P1”/);
  assert.match(dialogInfo.body, /API Key/);
  assert.match(dialogInfo.body, /data-do="cancel-provider-delete"/);
  assert.match(dialogInfo.body, /data-do="confirm-provider-delete"/);
  h.evalInContext('handleSettingsPageAction("cancel-provider-delete", "", "")');
  await cancelRun;
  await h.flushMicrotasks();
  assert.equal(deleteCount, 0, "cancel must not send DELETE");
  assert.equal(h.evalInContext("providerData.configured.length"), 2);

  const confirmRun = h.evalAsync('changeConfiguredProvider("delete-provider")');
  await h.flushMicrotasks();
  assert.equal(h.evalInContext('$("dialog").open'), true);
  h.evalInContext('handleSettingsPageAction("confirm-provider-delete", "", "")');
  await confirmRun;
  await h.flushMicrotasks();
  assert.equal(deleteCount, 1, "confirm should send DELETE exactly once");
  assert.equal(h.evalInContext("providerData.configured.length"), 1);
  assert.equal(h.evalInContext('providerDraftCache.has("p1")'), false);
  assert.equal(h.evalInContext('providerDraftStates.has("p1")'), false);
});

// ---------------------------------------------------------------------------
// 7. API key field is cleared only after the backend save succeeds
// ---------------------------------------------------------------------------
await test("API key remains typed in the field when save fails and clears after success", async () => {
  let fail = true;
  let putCount = 0;
  let lastPut = null;
  const h = loadSettingsHarness(async (call) => {
    if (call.url === "/api/providers/p1" && call.method === "PUT") {
      putCount += 1;
      lastPut = JSON.parse(call.body);
      if (fail) return h.respondJson({ detail: "boom" }, 500);
      return h.respondJson({
        id: "p1", name: "P1", base_url: "https://p1.example/v1", protocol: "openai-chat",
        enabled: true, api_key_configured: true,
        models: [{ id: "m1", name: "M1", efforts: ["low", "high"] }],
      }, 200);
    }
    return h.respondJson({}, 200);
  });
  configureProviders(h);
  h.evalInContext(`
    providerData.configured[0].api_key_configured = false;
    onboardingStep = ""; settingsTab = ""; $("settingsPage").hidden = true; $("dialog").hidden = true;
    providerDraftCache.clear(); providerDraftStates.clear();
    selectSettingsProvider("p1");
    window.__key = { value: "sk-secret", type: "password" };
    const form = $("providerForm");
    form.dataset.providerId = "p1";
    form.elements = {
      name: { value: "P1" }, base_url: { value: "https://p1.example/v1" },
      protocol: { value: "openai-chat" }, key: window.__key
    };
    stashProviderForm();
  `);
  await h.evalAsync('saveSettingsProvider($("providerForm"))');
  let data = JSON.parse(h.evalInContext(`JSON.stringify({
    value: window.__key.value, type: window.__key.type,
    draftState: providerDraftStates.has("p1"),
    toast: $("toast").textContent
  })`));
  assert.equal(putCount, 1);
  assert.equal(lastPut.api_key, "sk-secret");
  assert.equal(data.value, "sk-secret", "failed save must keep typed API key");
  assert.equal(data.type, "password");
  assert.equal(data.draftState, true);
  assert.match(data.toast, /后端保存失败/);

  fail = false;
  await h.evalAsync('saveSettingsProvider($("providerForm"))');
  data = JSON.parse(h.evalInContext(`JSON.stringify({
    value: window.__key.value, type: window.__key.type,
    draftState: providerDraftStates.has("p1"),
    draftCache: providerDraftCache.has("p1"),
    configuredKey: providerData.configured[0].api_key_configured,
    draftKey: settingsDraft.api_key_configured,
    toast: $("toast").textContent
  })`));
  assert.equal(putCount, 2);
  assert.equal(lastPut.api_key, "sk-secret");
  assert.equal(data.value, "", "successful save should clear API key input");
  assert.equal(data.type, "password");
  assert.equal(data.draftState, false);
  assert.equal(data.draftCache, false);
  assert.equal(data.configuredKey, true);
  assert.equal(data.draftKey, true);
  assert.match(data.toast, /供应商配置已保存到后端/);
});

// ---------------------------------------------------------------------------
// 8. Slider pointercancel removes the exact listeners it registered
// ---------------------------------------------------------------------------
await test("model picker slider removes pointer listeners on cancel/up and ignores later pointerup", async () => {
  const h = loadPickerHarness();
  configureProviders(h);
  h.evalInContext(`
    providerData.configured[0].models[0].efforts = ["low", "high"];
    model = "m1"; effort = "low"; pickerProviderId = "p1"; modelPreferenceRestored = true;
    efforts = ["low", "high"];
    renderStrip();
    localStorage.removeItem("budian-model-preference");
  `);
  const listeners = new Map();
  const slider = {
    _classes: new Set(),
    classList: {
      add(name) { slider._classes.add(name); },
      remove(name) { slider._classes.delete(name); },
      contains(name) { return slider._classes.has(name); },
    },
    getBoundingClientRect() { return { left: 0, width: 1000, top: 0, height: 10 }; },
  };
  const input = {
    value: "0",
    disabled: false,
    listeners,
    addEventListener(type, fn, options) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push({ fn, once: Boolean(options && options.once) });
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type) || [];
      listeners.set(type, list.filter((item) => item.fn !== fn));
    },
    emit(type, event) {
      const list = (listeners.get(type) || []).slice();
      for (const item of list) {
        if (item.once) input.removeEventListener(type, item.fn);
        item.fn(event);
      }
    },
    closest(selector) {
      if (selector === "#effortRange") return input;
      if (selector === ".thinking-slider") return slider;
      return null;
    },
    focus() {},
    setPointerCapture() {},
  };
  const pointer = (clientX) => ({
    clientX,
    pointerId: 1,
    button: 0,
    target: input,
    preventDefault() {},
  });
  h.fireDocument("pointerdown", pointer(500));
  assert.ok((listeners.get("pointermove") || []).length === 1, "pointermove listener should be attached");
  assert.ok((listeners.get("pointerup") || []).length === 1, "pointerup listener should be attached");
  assert.ok((listeners.get("pointercancel") || []).length === 1, "pointercancel listener should be attached");
  assert.equal(slider.classList.contains("is-dragging"), true);

  input.emit("pointermove", pointer(500));
  input.emit("pointercancel", pointer(500));
  assert.equal(slider.classList.contains("is-dragging"), false);
  assert.equal((listeners.get("pointermove") || []).length, 0, "pointercancel must remove pointermove");
  assert.equal((listeners.get("pointerup") || []).length, 0, "pointercancel must remove pointerup");
  assert.equal((listeners.get("pointercancel") || []).length, 0, "pointercancel must remove pointercancel");
  const savedAfterCancel = h.localStorage.getItem("budian-model-preference");
  assert.ok(savedAfterCancel, "pointercancel still commits and saves once as before");
  // A later pointerup must not run a stale finish handler.
  input.emit("pointerup", pointer(900));
  assert.equal(h.localStorage.getItem("budian-model-preference"), savedAfterCancel);
  assert.equal((listeners.get("pointermove") || []).length, 0);

  // Normal pointerup path cleans up all listeners too.
  h.localStorage.removeItem("budian-model-preference");
  h.fireDocument("pointerdown", pointer(500));
  input.emit("pointermove", pointer(600));
  input.emit("pointerup", pointer(600));
  assert.equal(slider.classList.contains("is-dragging"), false);
  assert.equal((listeners.get("pointermove") || []).length, 0);
  assert.equal((listeners.get("pointerup") || []).length, 0);
  assert.equal((listeners.get("pointercancel") || []).length, 0);
  assert.ok(h.localStorage.getItem("budian-model-preference"), "pointerup commits and saves");
});

// ---------------------------------------------------------------------------
// Minor cleanups / invariants
// ---------------------------------------------------------------------------
await test("session-stats duplicate/dead stat writes are removed and polling cadence is unchanged", async () => {
  const stats = fs.readFileSync(path.join(DIST, "session-stats.js"), "utf8");
  assert.equal((stats.match(/setText\('files',/g) || []).length, 1);
  assert.ok(!stats.includes("setText('threshold'"));
  const remote = fs.readFileSync(path.join(DIST, "remote-control.js"), "utf8");
  assert.equal((remote.match(/setRootHtml\(/g) || []).length >= 4, true);
  assert.equal((remote.match(/rootEl\.innerHTML\s*=/g) || []).length, 1, "all root HTML updates should go through setRootHtml");
  assert.match(remote, /var POLL_MS = 2000;/);
});

const failed = results.filter((result) => !result.ok);
process.stdout.write(`\n${results.length - failed.length} passed, ${failed.length} failed\n`);
if (failed.length) process.exit(1);
