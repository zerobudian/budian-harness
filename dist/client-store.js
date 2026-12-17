(function () {
  if (typeof window === "undefined" || window.BudianClientStore) return;

  const DRAFT_STORAGE_KEY = "budian-prompt-drafts-v1";
  const MODEL_PREF_KEY = "budian-model-preference";

  function safeStorage() {
    try { return window.localStorage || null; } catch (_) { return null; }
  }

  function loadPromptDrafts() {
    const drafts = new Map();
    try {
      const storage = safeStorage();
      const raw = JSON.parse((storage && storage.getItem(DRAFT_STORAGE_KEY)) || "{}");
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) return drafts;
      for (const [key, value] of Object.entries(raw)) {
        if (typeof value === "string" && value) drafts.set(String(key), value);
      }
    } catch (_) { /* corrupted or unavailable storage falls back to an empty draft map */ }
    return drafts;
  }

  const state = {
    sessions: [],
    workspaceNames: [],
    homeWorkspace: undefined,
    active: "",
    isHome: true,
    tab: "task",
    selectedFile: "",
    openFiles: [],
    busy: false,
    queue: [],
    refs: [],
    permission: "full",
    model: "",
    effort: "",
    efforts: [],
    providers: [],
    providerIndex: 0,
    settingsTab: "基础",
    goalPaused: false,
    goalText: "",
    goalActive: false,
    contextTokens: 0,
    tasks: [],
    files: {},
    promptDrafts: loadPromptDrafts(),
    referenceDrafts: new Map(),
    referenceDraftKey: "home",
    runStartedAt: null,
    activeRunMessage: null,
    route: null
  };

  const listeners = new Set();

  function notify(change) {
    for (const listener of Array.from(listeners)) {
      try { listener(change, state); } catch (error) { try { console.warn("[client-store]", error); } catch (_) { /* noop */ } }
    }
  }

  function get(key) {
    return state[key];
  }

  function set(key, value) {
    if (!Object.prototype.hasOwnProperty.call(state, key)) {
      throw new Error("unknown client state key: " + String(key));
    }
    if (state[key] === value) return value;
    state[key] = value;
    notify({ type: "set", key, value });
    return value;
  }

  function patch(values) {
    const changes = [];
    for (const [key, value] of Object.entries(values || {})) {
      if (!Object.prototype.hasOwnProperty.call(state, key)) continue;
      if (state[key] === value) continue;
      state[key] = value;
      changes.push({ key, value });
    }
    if (changes.length) notify({ type: "patch", changes });
  }

  function subscribe(listener) {
    if (typeof listener !== "function") return () => {};
    listeners.add(listener);
    return () => listeners.delete(listener);
  }

  function persistPromptDrafts() {
    const storage = safeStorage();
    if (!storage) return;
    try {
      const serialized = {};
      for (const [key, value] of state.promptDrafts) {
        if (typeof value === "string" && value) serialized[String(key)] = value;
      }
      if (Object.keys(serialized).length) storage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(serialized));
      else storage.removeItem(DRAFT_STORAGE_KEY);
    } catch (_) { /* persistence is best effort */ }
  }

  function getDraft(key) {
    return state.promptDrafts.get(String(key || "")) || "";
  }

  function setDraft(key, text) {
    const normalizedKey = String(key || "");
    const normalizedText = typeof text === "string" ? text : "";
    if (!normalizedText) {
      if (!state.promptDrafts.has(normalizedKey)) return;
      state.promptDrafts.delete(normalizedKey);
    } else {
      if (state.promptDrafts.get(normalizedKey) === normalizedText) return;
      state.promptDrafts.set(normalizedKey, normalizedText);
    }
    persistPromptDrafts();
  }

  function readJson(key, fallback) {
    try {
      const storage = safeStorage();
      const raw = storage && storage.getItem(key);
      if (raw === null || raw === undefined) return fallback;
      return JSON.parse(raw);
    } catch (_) { return fallback; }
  }

  function writeJson(key, value) {
    try {
      const storage = safeStorage();
      if (!storage) return false;
      storage.setItem(key, JSON.stringify(value));
      return true;
    } catch (_) { return false; }
  }

  function removeKey(key) {
    try {
      const storage = safeStorage();
      if (storage) storage.removeItem(key);
    } catch (_) { /* ignore */ }
  }

  const preferences = {
    readModel() {
      const saved = readJson(MODEL_PREF_KEY, null);
      if (!saved || typeof saved !== "object") return null;
      const modelId = typeof saved.model === "string" ? saved.model.trim() : "";
      if (!modelId) return null;
      return {
        model: modelId,
        effort: typeof saved.effort === "string" ? saved.effort : "",
        providerId: typeof saved.providerId === "string" ? saved.providerId : ""
      };
    },
    writeModel(preference) {
      const value = preference && typeof preference === "object" ? preference : {};
      const modelId = typeof value.model === "string" ? value.model.trim() : "";
      if (!modelId) return false;
      return writeJson(MODEL_PREF_KEY, {
        model: modelId,
        effort: typeof value.effort === "string" ? value.effort : "",
        providerId: typeof value.providerId === "string" ? value.providerId : ""
      });
    },
    readJson,
    writeJson,
    remove: removeKey
  };

  const store = {
    state,
    keys: Object.keys(state),
    get,
    set,
    patch,
    subscribe,
    getDraft,
    setDraft,
    clearDraft(key) { setDraft(key, ""); },
    persistPromptDrafts,
    preferences,
    storageKeys: { drafts: DRAFT_STORAGE_KEY, modelPreference: MODEL_PREF_KEY }
  };

  for (const key of Object.keys(state)) {
    Object.defineProperty(window, key, {
      configurable: true,
      enumerable: true,
      get() { return state[key]; },
      set(value) { set(key, value); }
    });
  }

  window.BudianClientStore = store;
})();
