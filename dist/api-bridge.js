/* api-bridge.js · 2026-11-28
 *
 * 把冻结的静态原型（dist/）接到 budian-harness 后端的 REST + WebSocket。
 * 不改 app.js / ui.css：只替换 window.send 与 window.newSession，
 * 并原地更新 app.js 的脚本级状态，保留现有 DOM 与视觉。
 *
 * 说明：app.js 用 script 顶层的 let/const 保存 sessions/active/files 等，
 * 这些是全局词法绑定，不是 window 属性；同页后续经典脚本可以直接读写，
 * 因此这里用带保护的 getter/setter 访问，失败时回退原 UI。
 */
(function () {
  "use strict";

  if (window.__budianApiBridge) return;
  window.__budianApiBridge = true;

  const warn = (...args) => {
    try { console.warn("[api-bridge]", ...args); } catch (_) { /* noop */ }
  };

  /* ------------------------------------------------------------------ *
   * app.js 状态访问（带存在性保护）
   * ------------------------------------------------------------------ */

  const A = {
    get sessions() { try { return typeof sessions === "undefined" ? null : sessions; } catch (_) { return null; } },
    get files() { try { return typeof files === "undefined" ? null : files; } catch (_) { return null; } },
    get tasks() { try { return typeof tasks === "undefined" ? null : tasks; } catch (_) { return null; } },
    get queue() { try { return typeof queue === "undefined" ? null : queue; } catch (_) { return null; } },
    get refs() { try { return typeof refs === "undefined" ? null : refs; } catch (_) { return null; } },
    get workspaceNames() { try { return typeof workspaceNames === "undefined" ? null : workspaceNames; } catch (_) { return null; } },
    get homeWorkspace() { try { return typeof homeWorkspace === "undefined" ? undefined : homeWorkspace; } catch (_) { return undefined; } },
    set homeWorkspace(v) { try { homeWorkspace = v; } catch (e) { warn("assign homeWorkspace", e); } },
    get active() { try { return typeof active === "undefined" ? undefined : active; } catch (_) { return undefined; } },
    set active(v) { try { active = v; } catch (e) { warn("assign active", e); } },
    get isHome() { try { return typeof isHome === "undefined" ? undefined : isHome; } catch (_) { return undefined; } },
    set isHome(v) { try { isHome = v; } catch (e) { warn("assign isHome", e); } },
    get busy() { try { return typeof busy === "undefined" ? undefined : busy; } catch (_) { return undefined; } },
    set busy(v) { try { busy = v; } catch (e) { warn("assign busy", e); } },
    get model() { try { return typeof model === "undefined" ? undefined : model; } catch (_) { return undefined; } },
    set model(v) { try { model = v; } catch (e) { warn("assign model", e); } },
    get effort() { try { return typeof effort === "undefined" ? undefined : effort; } catch (_) { return undefined; } },
    set effort(v) { try { effort = v; } catch (e) { warn("assign effort", e); } },
    get efforts() { try { return typeof efforts === "undefined" ? null : efforts; } catch (_) { return null; } },
    set efforts(v) { try { efforts = v; } catch (e) { warn("assign efforts", e); } },
    get providers() { try { return typeof providers === "undefined" ? null : providers; } catch (_) { return null; } },
    get providerIndex() { try { return typeof providerIndex === "undefined" ? 0 : providerIndex; } catch (_) { return 0; } },
    set providerIndex(v) { try { providerIndex = v; } catch (e) { warn("assign providerIndex", e); } },
    get configFor() { try { return typeof configFor === "function" ? configFor : null; } catch (_) { return null; } },
    get permission() { try { return typeof permission === "undefined" ? undefined : permission; } catch (_) { return undefined; } },
    get goalText() { try { return typeof goalText === "undefined" ? "" : goalText; } catch (_) { return ""; } },
    set goalText(v) { try { goalText = v; } catch (e) { warn("assign goalText", e); } },
    get goalActive() { try { return typeof goalActive === "undefined" ? false : goalActive; } catch (_) { return false; } },
    set goalActive(v) { try { goalActive = v; } catch (e) { warn("assign goalActive", e); } },
    get goalPaused() { try { return typeof goalPaused === "undefined" ? false : goalPaused; } catch (_) { return false; } },
    set goalPaused(v) { try { goalPaused = v; } catch (e) { warn("assign goalPaused", e); } },
    get contextTokens() { try { return typeof contextTokens === "undefined" ? 0 : contextTokens; } catch (_) { return 0; } },
    set contextTokens(v) { try { contextTokens = v; } catch (e) { warn("assign contextTokens", e); } },
    get runStartedAt() { try { return typeof runStartedAt === "undefined" ? null : runStartedAt; } catch (_) { return null; } },
    get activeRunMessage() { try { return typeof activeRunMessage === "undefined" ? null : activeRunMessage; } catch (_) { return null; } },
    set activeRunMessage(v) { try { activeRunMessage = v; } catch (e) { warn("assign activeRunMessage", e); } },
    get current() { try { return typeof current === "function" ? current : null; } catch (_) { return null; } }
  };

  const bridge = {
    installed: false,
    ready: false,
    sessionId: null,
    ws: null,
    wsSessionId: null,
    reconnectTimer: null,
    reconnectDelay: 1200,
    watcher: null,
    renderTimer: null,
    paintTimer: null,
    paintMessage: null,
    models: [],
    defaultModel: null,
    lastRunId: null,
    pendingUsers: [],
    pendingImages: [],
    handledApprovals: new Set(),
    handledQuestions: new Set(),
    thinkingSteps: new Set(),
    thinkingTimer: null,
    originalSend: window.send,
    originalNewSession: window.newSession,
    snapshot: null,
    sessions: new Map(),
    providerIds: new Set(),
    providerProtocols: new Map(),
    modelMeta: new Map(),
    usageInstalled: false
  };

  /* ------------------------------------------------------------------ *
   * 小工具
   * ------------------------------------------------------------------ */

  function say(text) {
    try {
      if (typeof window.toast === "function") window.toast(String(text));
    } catch (e) { warn("toast", e); }
  }

  function sessionMeta(id) {
    let meta = bridge.sessions.get(id);
    if (!meta) {
      meta = {
        lastSeq: 0,
        msgIds: new Map(),
        stepIndex: new Map(),
        stream: new Map(),
        activeRunId: null,
        lastAssistant: null
      };
      bridge.sessions.set(id, meta);
    }
    return meta;
  }

  function localSession(id) {
    if (!id) return null;
    const list = A.sessions;
    if (!Array.isArray(list)) return null;
    return list.find(item => item && item.id === id) || null;
  }

  function currentLocal() {
    const fn = A.current;
    if (!fn) return null;
    try { return fn() || null; } catch (e) { warn("current()", e); return null; }
  }

  function api(path, options) {
    const init = Object.assign({ method: "GET" }, options || {});
    if (String(init.method).toUpperCase() === "GET") init.cache = "no-store";
    init.headers = Object.assign({ Accept: "application/json" }, init.headers || {});
    if (init.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      if (typeof init.body !== "string") init.body = JSON.stringify(init.body);
    }
    return fetch(path, init).then(async response => {
      let data = null;
      try { data = await response.json(); } catch (_) { data = null; }
      return { ok: response.ok, status: response.status, data: data };
    });
  }

  function errText(result) {
    if (!result || !result.data) return "HTTP " + (result ? result.status : "?");
    const detail = result.data.detail;
    if (typeof detail === "string" && detail) return detail;
    if (detail) {
      try { return JSON.stringify(detail).slice(0, 200); } catch (_) { /* noop */ }
    }
    return "HTTP " + result.status;
  }

  function shortWorkspace(path) {
    const value = String(path || "").replace(/[\\/]+$/, "");
    if (!value) return "";
    const parts = value.split(/[\\/]/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : value;
  }

  function modeForSend() {
    return A.permission === "full" ? "full" : "approval";
  }

  function resolveModel() {
    const chosen = A.model;
    const models = bridge.models || [];
    const usable = models.filter(item => item && item.id);
    if (chosen === "deepseek-flash" || !chosen) {
      return bridge.defaultModel || (usable[0] && usable[0].id) || chosen || null;
    }
    return chosen;
  }

  function setBusy(value) {
    A.busy = Boolean(value);
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (e) { warn("updateSendControl", e); }
  }

  function startClock() {
    try { if (typeof window.startRunClock === "function") window.startRunClock(); } catch (e) { warn("startRunClock", e); }
  }

  function stopClock() {
    try { if (typeof window.stopRunClock === "function") window.stopRunClock(); } catch (e) { warn("stopRunClock", e); }
  }

  function scheduleRender(delay) {
    if (bridge.renderTimer) return;
    bridge.renderTimer = setTimeout(() => {
      bridge.renderTimer = null;
      renderNow();
    }, delay === undefined ? 50 : delay);
  }

  function renderNow() {
    if (!bridge.ready) return;
    try {
      if (typeof window.renderFeed === "function") window.renderFeed();
    } catch (e) { warn("renderFeed", e); }
  }

  function renderStripSafe() {
    if (!bridge.ready) return;
    try {
      if (typeof window.renderStrip === "function") window.renderStrip();
    } catch (e) { warn("renderStrip", e); }
  }

  function maybeScroll() {
    try {
      const feed = document.getElementById("feed");
      if (feed) feed.scrollTop = feed.scrollHeight;
    } catch (_) { /* noop */ }
  }

  /* ------------------------------------------------------------------ *
   * 启动
   * ------------------------------------------------------------------ */

  function hasAppState() {
    return Boolean(A.sessions && A.files && A.current && Array.isArray(A.sessions));
  }

  function takeSnapshot() {
    const list = A.sessions;
    return {
      sessions: Array.isArray(list) ? list.slice() : [],
      active: A.active,
      isHome: A.isHome
    };
  }

  function restore(snapshot) {
    try {
      if (!snapshot) return;
      const list = A.sessions;
      if (Array.isArray(list)) {
        list.length = 0;
        snapshot.sessions.forEach(item => list.push(item));
      }
      if (snapshot.active !== undefined) A.active = snapshot.active;
      if (snapshot.isHome !== undefined) A.isHome = snapshot.isHome;
      setBusy(false);
      if (!bridge.installed) {
        window.send = bridge.originalSend;
        window.newSession = bridge.originalNewSession;
      }
      if (typeof window.renderFeed === "function") window.renderFeed();
    } catch (e) { warn("restore failed", e); }
  }

  function toLocalSession(raw) {
    const workspace = raw.workspace ? (shortWorkspace(raw.workspace) || raw.workspace) : (A.homeWorkspace || "不点 AI");
    return {
      id: raw.id,
      name: raw.title || "新建对话",
      workspace: workspace,
      messages: [],
      pin: Boolean(raw.pinned),
      archived: Boolean(raw.archived),
      backend: raw
    };
  }

  async function createSession(options) {
    const title = (options && options.title) || "";
    const body = { title: title, mode: modeForSend() };
    const chosen = resolveModel();
    if (chosen) body.model = chosen;
    const effort = A.effort;
    if (effort) body.effort = effort;

    const result = await api("/api/sessions", { method: "POST", body: body });
    if (!result.ok) {
      warn("create session failed", result.status, result.data);
      say("无法创建会话：" + errText(result));
      return null;
    }
    const mapped = toLocalSession(result.data || {});
    const list = A.sessions;
    if (!Array.isArray(list)) return null;
    list.unshift(mapped);
    return mapped;
  }

  function applySessions(mapped) {
    const list = A.sessions;
    if (!Array.isArray(list)) throw new Error("sessions array unavailable");
    list.length = 0;
    mapped.forEach(item => list.push(item));

    const names = [];
    mapped.forEach(item => { if (item.workspace && !names.includes(item.workspace)) names.push(item.workspace); });
    const workspaceNames = A.workspaceNames;
    if (Array.isArray(workspaceNames)) {
      workspaceNames.length = 0;
      names.forEach(name => workspaceNames.push(name));
    }
    if (!A.homeWorkspace && names.length) A.homeWorkspace = names[0];

    const snapshotActive = bridge.snapshot ? bridge.snapshot.active : undefined;
    const pick = mapped.some(item => item.id === snapshotActive) ? snapshotActive : mapped[0].id;
    A.active = pick;
    A.isHome = false;
    A.activeRunMessage = null;
    setBusy(false);
    bridge.sessionId = pick;
    return pick;
  }

  async function boot() {
    if (!hasAppState()) {
      warn("app.js state unavailable; keeping original UI");
      return;
    }

    let health;
    try {
      health = await api("/api/health");
    } catch (e) {
      return; // 后端不存在：静默保留原 UI
    }
    if (!health.ok || !health.data || health.data.ok !== true) return;

    bridge.snapshot = takeSnapshot();
    try {
      const results = await Promise.all([api("/api/models"), api("/api/sessions"), api("/api/providers")]);
      const modelsResult = results[0];
      const sessionsResult = results[1];
      const providersResult = results[2];

      if (modelsResult.ok && modelsResult.data && Array.isArray(modelsResult.data.models)) {
        bridge.models = modelsResult.data.models;
        const first = bridge.models.find(item => item && item.id);
        bridge.defaultModel = first ? first.id : null;
      }

      // 后端供应商列表是设置页与模型选择器的数据源；失败时保留原 UI 数据。
      if (providersResult && providersResult.ok && providersResult.data &&
        Array.isArray(providersResult.data.providers)) {
        applyBackendProviders(providersResult.data.providers);
        try {
          applyModelCatalog(modelsResult.data.models, modelsResult.data.source);
        } catch (e) { warn("apply model catalog", e); }
      } else if (providersResult && !providersResult.ok) {
        warn("providers endpoint unavailable", providersResult.status);
      }

      if (!sessionsResult.ok) {
        warn("sessions endpoint unavailable", sessionsResult.status);
        return;
      }

      const rawSessions = (sessionsResult.data && sessionsResult.data.sessions) || [];
      let mapped = rawSessions.filter(item => item && !item.parent_session_id).map(toLocalSession);
      if (!mapped.length) {
        const created = await createSession({ title: "新建对话" });
        if (created) mapped = [created];
      }
      if (!mapped.length) return;

      applySessions(mapped);
      installOverrides();
      bridge.installed = true;
      bridge.ready = true;

      renderNow();
      connectWS(bridge.sessionId);
      refreshQueue(bridge.sessionId);

      if (!bridge.watcher) {
        bridge.watcher = setInterval(() => {
          if (!bridge.ready) return;
          const next = A.active;
          if (typeof next === "string" && next && next !== bridge.sessionId && localSession(next)) {
            switchTo(next);
          }
        }, 400);
      }
    } catch (e) {
      warn("bridge init failed", e);
      restore(bridge.snapshot);
    }
  }
  /* ------------------------------------------------------------------ *
   * 会话切换与实时连接
   * ------------------------------------------------------------------ */

  function switchTo(id) {
    if (!localSession(id)) return;
    bridge.sessionId = id;
    A.active = id;
    if (A.isHome !== false) A.isHome = false;
    A.activeRunMessage = null;
    connectWS(id);
    refreshQueue(id);
    scheduleRender(10);
  }

  function closeWS() {
    clearTimeout(bridge.reconnectTimer);
    bridge.reconnectTimer = null;
    const ws = bridge.ws;
    bridge.ws = null;
    bridge.wsSessionId = null;
    if (ws) {
      try {
        ws.onclose = null;
        ws.onmessage = null;
        ws.close();
      } catch (e) { warn("close ws", e); }
    }
  }

  function scheduleReconnect(id) {
    clearTimeout(bridge.reconnectTimer);
    const delay = bridge.reconnectDelay;
    bridge.reconnectTimer = setTimeout(() => {
      bridge.reconnectTimer = null;
      if (bridge.sessionId === id) connectWS(id);
    }, delay);
    bridge.reconnectDelay = Math.min(10000, Math.round(delay * 1.6));
  }

  function connectWS(id) {
    if (!id || typeof WebSocket !== "function") return;
    closeWS();
    const meta = sessionMeta(id);
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const url = scheme + "//" + location.host + "/ws/sessions/" + encodeURIComponent(id) + "?after=" + encodeURIComponent(meta.lastSeq);
    let ws;
    try {
      ws = new WebSocket(url);
    } catch (e) {
      warn("open ws", e);
      scheduleReconnect(id);
      return;
    }
    bridge.ws = ws;
    bridge.wsSessionId = id;

    ws.onopen = function () { bridge.reconnectDelay = 1200; };
    ws.onmessage = function (event) {
      let payload;
      try { payload = JSON.parse(event.data); } catch (_) { return; }
      if (!payload || typeof payload !== "object" || payload.type === "pong") return;
      handleEvent(id, payload);
    };
    ws.onclose = function (event) {
      if (bridge.ws !== ws) return;
      bridge.ws = null;
      bridge.wsSessionId = null;
      if (event && (event.code === 4401 || event.code === 4404)) {
        say(event.code === 4401 ? "后端要求 API Token，实时事件不可用" : "会话不存在或已归档");
        return;
      }
      if (bridge.sessionId === id) scheduleReconnect(id);
    };
    ws.onerror = function () { /* onclose 会处理重连 */ };
  }

  function renderConversation() {
    try { if (typeof window.renderFeed === "function") window.renderFeed(); } catch (e) { warn("renderFeed", e); }
  }

  async function refreshQueue(sid) {
    if (!sid) return;
    try {
      const result = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue?status=queued");
      if (!result.ok || !result.data) return;
      if (sid !== bridge.sessionId) return;
      const queue = A.queue;
      if (!Array.isArray(queue)) return;
      const texts = (result.data.messages || []).map(item => String(item.text == null ? "" : item.text));
      queue.length = 0;
      texts.forEach(text => queue.push(text));
      try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
      try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
      renderConversation();
    } catch (e) { warn("refresh queue", e); }
  }

  function pushQueued(text) {
    const queue = A.queue;
    if (Array.isArray(queue) && !queue.includes(text)) queue.push(text);
    try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
    renderConversation();
  }

  function removeQueuedText(text) {
    const queue = A.queue;
    if (!Array.isArray(queue)) return;
    const index = queue.indexOf(text);
    if (index < 0) return;
    queue.splice(index, 1);
    try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
    renderConversation();
  }

  async function sendQueuedNow(text) {
    const sid = bridge.sessionId;
    if (!sid) return;
    const queue = A.queue;
    const index = Array.isArray(queue) ? queue.indexOf(text) : -1;
    if (index >= 0) queue.splice(index, 1);
    try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (_) { /* noop */ }
    renderConversation();

    try {
      const list = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue?status=queued");
      const item = list.ok && list.data
        ? (list.data.messages || []).find(message => message && String(message.text) === text)
        : null;
      if (item) {
        await api("/api/sessions/" + encodeURIComponent(sid) + "/queue/" + encodeURIComponent(item.id), { method: "DELETE" });
      }
    } catch (e) { warn("withdraw for send now", e); }

    const runId = bridge.lastRunId;
    if (runId) {
      try { await api("/api/runs/" + encodeURIComponent(runId) + "/cancel", { method: "POST" }); } catch (e) { warn("cancel for send now", e); }
      for (let attempt = 0; attempt < 12; attempt += 1) {
        const result = await api("/api/sessions/" + encodeURIComponent(sid) + "/messages", {
          method: "POST", body: messageBody(text)
        });
        if (result.ok) { say("插话已立即发送"); return; }
        if (result.status !== 409) { say("立即发送失败：" + errText(result)); return; }
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      say("当前运行尚未停止，消息将在下一步发送");
      pushQueued(text);
      return;
    }

    const result = await api("/api/sessions/" + encodeURIComponent(sid) + "/messages", {
      method: "POST", body: messageBody(text)
    });
    if (result.ok) say("已发送");
    else if (result.status === 409) { pushQueued(text); say("已加入队列"); }
    else say("发送失败：" + errText(result));
  }

  // 现有 UI 的“撤回 / 编辑排队消息”只改本地数组；这里补一次后端 DELETE。
  document.addEventListener("click", event => {
    if (!bridge.ready) return;
    const target = event.target && event.target.closest ? event.target.closest('[data-do="remove-queue"], [data-do="edit-queue"], [data-do="queue-send"]') : null;
    if (!target) return;
    if (target.dataset.do === "queue-send") {
      const queue = A.queue;
      const text = Array.isArray(queue) ? queue[Number(target.dataset.value)] : null;
      if (!text) return;
      event.preventDefault();
      event.stopPropagation();
      sendQueuedNow(text).catch(e => warn("send now", e));
      return;
    }
    if (target.dataset.do === "edit-queue") {
      // app.js 在输入框有草稿时会拒绝“编辑排队消息”，此时不要撤回后端消息
      const promptEl = document.getElementById("prompt");
      if (promptEl && promptEl.value.trim()) return;
    }
    const queue = A.queue;
    if (!Array.isArray(queue)) return;
    const text = queue[Number(target.dataset.value)];
    if (!text) return;
    setTimeout(() => { withdrawQueued(text).catch(() => {}); }, 0);
  }, true);

  async function withdrawQueued(text) {
    const sid = bridge.sessionId;
    if (!sid) return;
    const list = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue?status=queued");
    if (!list.ok || !list.data) { renderConversation(); return; }
    const item = (list.data.messages || []).find(message => message && String(message.text) === text);
    if (!item) { renderConversation(); return; }
    const result = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue/" + encodeURIComponent(item.id), { method: "DELETE" });
    if (result.ok) say("已撤回排队消息");
    else if (result.status === 404) say("消息已开始执行或已被撤回");
    refreshQueue(sid);
  }

  /* ------------------------------------------------------------------ *
   * 发送 / 新建 / 压缩 / 停止
   * ------------------------------------------------------------------ */

  function installOverrides() {
    window.send = async function bridgeSend(queuedText) {
      try {
        return await sendImpl(queuedText);
      } catch (e) {
        warn("send failed", e);
        say("发送失败：" + (e && e.message ? e.message : "连接后端出错"));
        setBusy(false);
        stopClock();
        renderNow();
      }
    };
    window.newSession = async function bridgeNewSession(preserveReferences) {
      try {
        return await newSessionImpl(preserveReferences);
      } catch (e) {
        warn("newSession failed", e);
        return bridge.originalNewSession ? bridge.originalNewSession(preserveReferences) : undefined;
      }
    };
  }

  async function newSessionImpl(preserveReferences) {
    const created = await createSession({ title: "" });
    if (!created) {
      return bridge.originalNewSession ? bridge.originalNewSession(preserveReferences) : undefined;
    }
    bridge.sessionId = created.id;
    A.active = created.id;
    A.isHome = false;
    A.activeRunMessage = null;
    // 新会话不应继承上一个会话待发送的图片
    bridge.pendingImages.length = 0;
    if (!preserveReferences) {
      const refs = A.refs;
      if (Array.isArray(refs)) refs.length = 0;
      try { if (typeof window.renderReferences === "function") window.renderReferences(); } catch (e) { warn("renderReferences", e); }
    }
    const queue = A.queue;
    if (Array.isArray(queue) && queue.length) {
      queue.length = 0;
      try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (_) { /* noop */ }
    }
    connectWS(created.id);
    renderNow();
    return created.id;
  }

  function messageBody(text) {
    const body = { text: text, mode: modeForSend() };
    const chosen = resolveModel();
    if (chosen) body.model = chosen;
    const effort = A.effort;
    if (effort) body.effort = effort;
    if (bridge.pendingImages.length) body.images = bridge.pendingImages.slice();
    return body;
  }

  async function sendImpl(queuedText) {
    const promptEl = document.getElementById("prompt");
    const draft = promptEl ? promptEl.value.trim() : "";
    const isBusy = Boolean(A.busy);

    if (isBusy) {
      if (draft) {
        if (promptEl) promptEl.value = "";
        await enqueueMessage(draft);
        return;
      }
      await cancelRun();
      return;
    }

    let text = queuedText !== undefined ? String(queuedText) : draft;
    text = text.trim();
    if (!text) return;

    if (text === "/compact" || text === "/压缩") {
      if (promptEl) promptEl.value = "";
      await compactSession();
      return;
    }
    if (/^\/goal\s*$/.test(text)) {
      if (promptEl) promptEl.value = "";
      try { if (typeof window.openInspector === "function") window.openInspector("goal"); } catch (e) { warn("openInspector", e); }
      return;
    }
    if (/^\/plan\s*$/.test(text)) {
      if (promptEl) {
        promptEl.value = "/plan ";
        promptEl.focus();
      }
      return;
    }

    let sid = bridge.sessionId;
    let session = localSession(sid);
    if (!sid || !session || A.isHome === true) {
      const created = await createSession({ title: text.replace(/^\/(plan|goal)\s+/, "").slice(0, 18) });
      if (!created) return;
      session = created;
      sid = created.id;
      bridge.sessionId = sid;
      A.active = sid;
      A.isHome = false;
      connectWS(sid);
    }

    const refs = A.refs;
    let bodyText = text;
    if (Array.isArray(refs) && refs.length) {
      bodyText = text + "\n" + refs.map(item => "@" + item).join(" ");
      refs.length = 0;
      try { if (typeof window.renderReferences === "function") window.renderReferences(); } catch (e) { warn("renderReferences", e); }
      const refsBox = document.getElementById("references");
      if (refsBox) refsBox.hidden = true;
    }

    if (session.name === "新建对话") {
      const name = text.replace(/^\/(plan|goal)\s+/, "").slice(0, 18);
      if (name) {
        session.name = name;
        api("/api/sessions/" + encodeURIComponent(sid), { method: "PATCH", body: { title: name } }).catch(() => {});
      }
    }

    const msg = { role: "user", text: bodyText, local: true };
    session.messages.push(msg);
    bridge.pendingUsers.push({ text: bodyText, msg: msg });
    setBusy(true);
    startClock();
    if (promptEl && queuedText === undefined) promptEl.value = "";
    const suggestions = document.getElementById("suggestions");
    if (suggestions) suggestions.hidden = true;
    renderNow();
    maybeScroll();

    let result;
    try {
      result = await api("/api/sessions/" + encodeURIComponent(sid) + "/messages", { method: "POST", body: messageBody(bodyText) });
    } catch (e) {
      removePendingByMsg(msg);
      const nowMeta = sessionMeta(sid);
      if (nowMeta.activeRunId) {
        // 请求可能已到达后端：保留气泡，等 run.* 事件收尾
        say("网络中断，运行仍在继续");
      } else {
        if (!msg.id) dropMessage(session, msg);
        setBusy(false);
        stopClock();
        say("发送失败：网络错误");
        renderNow();
      }
      return;
    }

    if (result.status === 202) {
      dropMessage(session, msg);
      removePendingByMsg(msg);
      bridge.pendingImages.length = 0;
      pushQueued(bodyText);
      setBusy(true);
      say("运行中，已加入队列");
      renderNow();
      return;
    }

    if (!result.ok) {
      dropMessage(session, msg);
      removePendingByMsg(msg);
      if (result.status === 409) {
        // 服务端已有运行：保持忙碌态，只提示队列已满
        say("队列已满，请等待当前任务完成");
        setBusy(true);
      } else {
        if (result.status === 404) say("会话不存在，请新建对话");
        else say("发送失败：" + errText(result));
        setBusy(false);
        stopClock();
      }
      renderNow();
      return;
    }

    const meta = sessionMeta(sid);
    const messageId = result.data && result.data.message_id;
    if (messageId) {
      const existing = session.messages.find(item => item !== msg && item.id === messageId);
      if (existing) dropMessage(session, msg);
      else msg.id = messageId;
      meta.msgIds.set(messageId, existing || msg);
    }
    removePendingByMsg(msg);
    bridge.pendingImages.length = 0;
    // 200 时不覆盖 busy：极快的运行可能已经通过 WS 结束，避免把状态又设回忙碌
    renderNow();
  }

  async function enqueueMessage(text) {
    const sid = bridge.sessionId;
    if (!sid) {
      say("请先选择会话");
      return;
    }
    let result;
    try {
      result = await api("/api/sessions/" + encodeURIComponent(sid) + "/messages", { method: "POST", body: messageBody(text) });
    } catch (e) {
      say("发送失败：网络错误");
      return;
    }
    if (result.status === 202) {
      bridge.pendingImages.length = 0;
      pushQueued(text);
      say("已加入队列");
      return;
    }
    if (result.ok) {
      bridge.pendingImages.length = 0;
      say("已发送");
      return;
    }
    if (result.status === 409) say("队列已满，请等待当前任务完成");
    else say("发送失败：" + errText(result));
  }

  async function compactSession() {
    const sid = bridge.sessionId;
    if (!sid) {
      say("请先选择会话");
      return;
    }
    const chosen = resolveModel();
    const query = chosen ? "?model=" + encodeURIComponent(chosen) : "";
    let result;
    try {
      result = await api("/api/sessions/" + encodeURIComponent(sid) + "/compact" + query, { method: "POST" });
    } catch (e) {
      say("压缩失败：网络错误");
      return;
    }
    if (!result.ok) {
      say("压缩失败：" + errText(result));
      return;
    }
    const data = result.data || {};
    const after = Number(data.after_tokens) || 0;
    A.contextTokens = after;
    const session = localSession(sid);
    if (session) session.contextTokens = after;
    if (data.triggered) {
      say("上下文已压缩：" + (Number(data.before_tokens) || 0) + " → " + after + " tokens");
    } else {
      say("当前上下文未达到压缩阈值");
    }
    renderStripSafe();
    scheduleRender(0);
  }

  async function cancelRun() {
    const sid = bridge.sessionId;
    const meta = sessionMeta(sid || "");
    const runId = meta.activeRunId || bridge.lastRunId;
    if (!runId) {
      say("当前没有正在运行的任务");
      setBusy(false);
      renderNow();
      return;
    }
    let result;
    try {
      result = await api("/api/runs/" + encodeURIComponent(runId) + "/cancel", { method: "POST" });
    } catch (e) {
      say("停止失败：网络错误");
      return;
    }
    if (result.ok) say("已请求停止运行");
    else if (result.status === 404) say("运行已结束");
    else say("停止失败：" + errText(result));
  }

  function removePendingByMsg(msg) {
    const index = bridge.pendingUsers.findIndex(item => item.msg === msg);
    if (index >= 0) bridge.pendingUsers.splice(index, 1);
  }

  function dropMessage(session, msg) {
    if (!session || !Array.isArray(session.messages)) return;
    const index = session.messages.indexOf(msg);
    if (index >= 0) session.messages.splice(index, 1);
  }

  /* ------------------------------------------------------------------ *
   * 工具步骤与文件
   * ------------------------------------------------------------------ */

  function toolKind(name) {
    if (name === "write_file" || name === "edit_file") return "modify";
    if (name === "shell" || name === "shell_start" || name === "shell_read" || name === "shell_stop") return "shell";
    if (name === "read_file" || name === "list_dir" || name === "read_skill" || name === "read_history" ||
      name === "search_history" || name === "web_fetch" || name === "web_search") return "read";
    return "tool";
  }

  function argsObject(args) {
    if (args && typeof args === "object") return args;
    if (typeof args === "string" && args) {
      try { return JSON.parse(args); } catch (_) { return {}; }
    }
    return {};
  }

  function fileFromArgs(args) {
    const data = argsObject(args);
    const path = data.path || data.file || data.filename;
    return path ? String(path) : "";
  }

  function toolLabel(name, args) {
    const data = argsObject(args);
    const path = fileFromArgs(args);
    const command = data.command ? String(data.command).slice(0, 80) : "";
    switch (name) {
      case "read_file": return "读取 " + (path || "文件");
      case "write_file": return "写入 " + (path || "文件");
      case "edit_file": return "修改 " + (path || "文件");
      case "list_dir": return "浏览 " + (path || "目录");
      case "shell": return "Shell · " + (command || "命令");
      case "shell_start": return "后台 Shell · " + (command || "命令");
      case "shell_read": return "读取 Shell 输出";
      case "shell_stop": return "停止 Shell";
      case "update_plan": return "更新计划";
      case "ask_user": return "询问用户";
      case "spawn_agent": return "启动子代理 " + (data.name ? String(data.name) : "");
      case "send_agent_message": return "发消息给子代理";
      case "broadcast_agent_message": return "广播给子代理";
      case "kill_agent": return "停止子代理";
      case "list_agents": return "查看子代理";
      case "set_goal": return "设定目标";
      case "edit_goal": return "修改目标";
      case "complete_goal": return "完成目标";
      case "block_goal": return "阻塞目标";
      case "web_search": return "搜索 " + (data.query ? String(data.query).slice(0, 60) : "");
      case "web_fetch": return "读取网页 " + (data.url ? String(data.url).slice(0, 60) : "");
      case "read_skill": return "读取 Skill " + (data.name ? String(data.name) : "");
      default: return name + (path ? " · " + path : "");
    }
  }

  function upsertCallStep(meta, message, call) {
    if (!call) return null;
    const callId = call.id || call.tool_call_id || ("call-" + Math.random().toString(36).slice(2, 9));
    const fn = call.function || {};
    const name = fn.name || call.name || "tool";
    const args = fn.arguments !== undefined ? fn.arguments : call.arguments;

    let record = meta.stepIndex.get(callId);
    if (!record) {
      if (!Array.isArray(message.tools)) message.tools = [];
      const step = {
        type: "tool",
        id: "step-" + callId,
        callId: callId,
        kind: toolKind(name),
        label: toolLabel(name, args),
        status: "running"
      };
      const file = fileFromArgs(args);
      if (file) step.file = file;
      message.tools.push(step);
      record = { msg: message, step: step };
      meta.stepIndex.set(callId, record);
    } else {
      record.msg = message;
      const step = record.step;
      step.kind = toolKind(name);
      step.label = toolLabel(name, args);
      const file = fileFromArgs(args);
      if (file) step.file = file;
      step.status = "running";
    }
    return record;
  }

  function ensureAssistant(session, meta) {
    let message = meta.lastAssistant;
    if (message && Array.isArray(session.messages) && session.messages.indexOf(message) >= 0) return message;
    message = { role: "assistant", text: "", tools: [] };
    if (!Array.isArray(session.messages)) session.messages = [];
    session.messages.push(message);
    meta.lastAssistant = message;
    return message;
  }

  /* 思考状态：原型里的“思考中 N 秒”。只展示耗时，不展示隐藏 CoT。 */
  function startThinking(message, messageId, step) {
    if (!message) return;
    if (!Array.isArray(message.tools)) message.tools = [];
    const id = "think-" + messageId + "-" + (step == null ? 0 : step);
    if (message.tools.some(item => item && item.id === id)) return;
    const thought = { type: "thinking", id: id, seconds: 1, active: true, startedAt: Date.now() };
    message.tools.push(thought);
    bridge.thinkingSteps.add(thought);
    startThinkingTicker();
  }

  function finishThinking(message) {
    if (!message || !Array.isArray(message.tools)) return;
    const now = Date.now();
    message.tools.forEach(item => {
      if (item && item.type === "thinking" && item.active) {
        item.active = false;
        item.seconds = Math.max(1, Math.round((now - (item.startedAt || now)) / 1000));
        bridge.thinkingSteps.delete(item);
      }
    });
  }

  function finishAllThinking() {
    bridge.thinkingSteps.forEach(item => { item.active = false; });
    if (A.activeRunMessage) finishThinking(A.activeRunMessage);
    bridge.thinkingSteps.clear();
  }

  function startThinkingTicker() {
    if (bridge.thinkingTimer) return;
    bridge.thinkingTimer = setInterval(() => {
      if (!bridge.thinkingSteps.size) {
        clearInterval(bridge.thinkingTimer);
        bridge.thinkingTimer = null;
        return;
      }
      const now = Date.now();
      bridge.thinkingSteps.forEach(item => {
        item.seconds = Math.max(1, Math.round((now - item.startedAt) / 1000));
      });
      document.querySelectorAll(".thinking-seconds").forEach(el => {
        const step = [...bridge.thinkingSteps].find(item => item.id === el.dataset.step);
        if (step) el.textContent = String(step.seconds);
      });
    }, 1000);
  }

  function linesFromPatch(patch) {
    if (typeof patch !== "string" || !patch) return [];
    const lines = [];
    const parts = patch.split("\n");
    for (const line of parts) {
      if (!line) continue;
      if (line.startsWith("---") || line.startsWith("+++") || line.startsWith("@@") ||
        line.startsWith("diff ") || line.startsWith("index ")) continue;
      if (line.startsWith("+") || line.startsWith("-") || line.startsWith(" ")) lines.push(line);
      if (lines.length >= 400) break;
    }
    return lines;
  }

  function describeArgs(args) {
    if (args && typeof args === "object") {
      const parts = [];
      if (args.path) parts.push("路径：" + args.path);
      if (args.command) parts.push("命令：" + String(args.command).slice(0, 160));
      if (args.query) parts.push("查询：" + String(args.query).slice(0, 120));
      if (args.url) parts.push("URL：" + String(args.url).slice(0, 160));
      if (args.content) parts.push("内容：" + String(args.content).slice(0, 120));
      if (!parts.length) {
        try {
          const text = JSON.stringify(args);
          if (text && text !== "{}") parts.push(text.slice(0, 200));
        } catch (_) { /* noop */ }
      }
      return parts.join("\n") || "（无参数）";
    }
    return String(args || "").slice(0, 200) || "（无参数）";
  }

  function paintStream(message) {
    bridge.paintMessage = message;
    if (bridge.paintTimer) return;
    bridge.paintTimer = setTimeout(() => {
      bridge.paintTimer = null;
      const latest = bridge.paintMessage;
      bridge.paintMessage = null;
      paintStreamNow(latest);
    }, 70);
  }

  function paintStreamNow(message) {
    try {
      if (!message || bridge.sessionId === null) return;
      // 用户已经切到别的会话/首页时不要往当前 DOM 里写旧消息
      if (A.active !== bridge.sessionId) return;
      const session = localSession(bridge.sessionId);
      if (!session) return;
      const index = session.messages.indexOf(message);
      if (index < 0) return;
      const turn = document.getElementById("msg" + index);
      const answer = turn && turn.querySelector(".answer");
      if (answer) {
        answer.textContent = message.text;
        answer.classList.add("streaming-answer");
        answer.setAttribute("data-stream-answer", "true");
      } else {
        scheduleRender(60);
      }
    } catch (e) {
      warn("paint stream", e);
      scheduleRender(80);
    }
  }

  function scheduleRunFinished(sid) {
    const meta = sessionMeta(sid);
    clearTimeout(meta.finishTimer);
    meta.finishTimer = setTimeout(() => {
      meta.finishTimer = null;
      if (sid !== bridge.sessionId) return;
      renderNow();
      maybeScroll();
      refreshQueue(sid);
    }, 320);
  }

  function finalizeStreams(sid) {
    const meta = sessionMeta(sid);
    meta.stream.forEach(entry => {
      if (entry && entry.msg) entry.msg.streaming = false;
    });
    meta.stream.clear();
    const session = localSession(sid);
    if (session && Array.isArray(session.messages)) {
      session.messages.forEach(item => { if (item && item.streaming) item.streaming = false; });
    }
  }

  /* ------------------------------------------------------------------ *
   * 事件处理
   * ------------------------------------------------------------------ */

  function handleEvent(sid, event) {
    const type = event.type;
    const data = event.data || {};
    try {
      const meta = sessionMeta(sid);
      if (event.seq !== undefined && event.seq !== null) {
        if (typeof event.seq === "number") {
          if (event.seq <= meta.lastSeq) return;
          meta.lastSeq = event.seq;
        }
      }
      const isCurrent = sid === bridge.sessionId;

      switch (type) {
        case "session.created": {
          const session = localSession(sid);
          if (session && typeof data.title === "string" && data.title) session.name = data.title;
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "user.message": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id;
          const text = String(data.text == null ? "" : data.text);
          if (messageId && meta.msgIds.has(messageId)) return;

          let pending = null;
          if (!data.synthetic && messageId) {
            pending = bridge.pendingUsers.find(item => item.text === text && !item.messageId) || null;
          }
          if (pending) {
            pending.messageId = messageId;
            pending.msg.id = messageId;
            pending.msg.seq = event.seq;
            meta.msgIds.set(messageId, pending.msg);
            removePendingByMsg(pending.msg);
            removeQueuedText(text);
            if (isCurrent) scheduleRender(30);
            return;
          }

          const message = {
            role: "user",
            text: text,
            id: messageId || undefined,
            seq: event.seq,
            synthetic: Boolean(data.synthetic),
            injection: Boolean(data.injection),
            goalContinuation: Boolean(data.goal_continuation)
          };
          session.messages.push(message);
          if (messageId) meta.msgIds.set(messageId, message);
          removeQueuedText(text);
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "run.started": {
          meta.activeRunId = data.run_id || null;
          bridge.lastRunId = meta.activeRunId;
          if (isCurrent) {
            setBusy(true);
            startClock();
            scheduleRender(20);
          }
          break;
        }

        case "run.status": {
          if (data.status !== "running") break;
          const session = localSession(sid);
          if (!session) break;
          const messageId = data.message_id || ("run:" + (data.run_id || ""));
          let message = meta.msgIds.get(messageId) || null;
          if (!message) {
            message = { role: "assistant", text: "", tools: [], id: messageId, streaming: true, seq: event.seq };
            session.messages.push(message);
          }
          if (!Array.isArray(message.tools)) message.tools = [];
          message.streaming = true;
          meta.msgIds.set(messageId, message);
          meta.lastAssistant = message;
          if (meta.lastThinkingMessage && meta.lastThinkingMessage !== message) finishThinking(meta.lastThinkingMessage);
          meta.lastThinkingMessage = message;
          startThinking(message, messageId, data.step);
          if (isCurrent) {
            A.activeRunMessage = message;
            scheduleRender(20);
          }
          break;
        }

        case "assistant.reasoning.delta": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id || ("run:" + (data.run_id || ""));
          let message = meta.msgIds.get(messageId) || null;
          if (!message) {
            message = { role: "assistant", text: "", tools: [], id: messageId, streaming: true, seq: event.seq };
            session.messages.push(message);
            meta.msgIds.set(messageId, message);
          }
          if (!Array.isArray(message.tools)) message.tools = [];
          startThinking(message, messageId, data.step);
          const stepId = "think-" + messageId + "-" + (data.step == null ? 0 : data.step);
          const step = message.tools.find(item => item && item.id === stepId);
          if (step) step.reasoning = (step.reasoning || "") + String(data.text == null ? "" : data.text);
          meta.lastAssistant = message;
          meta.lastThinkingMessage = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            const expanded = (() => {
              try { return typeof cotExpandedStep !== "undefined" && cotExpandedStep === stepId; } catch (_) { return false; }
            })();
            const node = document.querySelector("[data-cot-placeholder]");
            if (expanded && node && step) {
              node.textContent = step.reasoning;
              node.scrollTop = node.scrollHeight;
            } else {
              scheduleRender(60);
            }
          }
          break;
        }

        case "assistant.delta": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id || ("run:" + (data.run_id || ""));
          let entry = meta.stream.get(messageId);
          let message = entry && entry.msg;
          if (!message) {
            message = meta.msgIds.get(messageId) || null;
            if (!message) {
              message = { role: "assistant", text: "", tools: [], id: messageId, seq: event.seq, streaming: true };
              session.messages.push(message);
            }
            meta.msgIds.set(messageId, message);
            entry = { msg: message };
            meta.stream.set(messageId, entry);
          }
          if (!Array.isArray(message.tools)) message.tools = [];
          message.streaming = true;
          finishThinking(meta.lastThinkingMessage || message);
          message.text = (message.text || "") + String(data.text == null ? "" : data.text);
          if (data.model) message.model = data.model;
          meta.lastAssistant = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            if (!A.runStartedAt) startClock();
            setBusy(true);
            paintStream(message);
          }
          break;
        }

        case "assistant.message": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id || ("evt-" + event.seq);
          let message = meta.msgIds.get(messageId) || null;
          if (!message) {
            message = { role: "assistant", text: "", tools: [], id: messageId, seq: event.seq };
            session.messages.push(message);
          }
          if (typeof data.text === "string") message.text = data.text;
          message.streaming = false;
          finishThinking(message);
          if (data.model) message.model = data.model;
          if (data.usage) message.usage = data.usage;
          if (!Array.isArray(message.tools)) message.tools = [];
          meta.stream.delete(messageId);
          if (Array.isArray(data.tool_calls)) {
            data.tool_calls.forEach(call => upsertCallStep(meta, message, call));
          }
          meta.msgIds.set(messageId, message);
          meta.lastAssistant = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            scheduleRender(20);
          }
          break;
        }

        case "tool.call": {
          const session = localSession(sid);
          if (!session) return;
          const message = ensureAssistant(session, meta);
          finishThinking(message);
          upsertCallStep(meta, message, data);
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "tool.result": {
          const record = meta.stepIndex.get(data.tool_call_id);
          if (!record) break;
          record.step.status = data.is_error ? "stopped" : "done";
          if (typeof data.duration_ms === "number") record.step.durationMs = data.duration_ms;
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "file.changed": {
          const path = data.path || data.absolute_path;
          if (!path) break;
          const files = A.files;
          if (files && typeof files === "object") {
            files[path] = {
              path: data.absolute_path || path,
              plus: Number(data.plus) || 0,
              minus: Number(data.minus) || 0,
              lines: linesFromPatch(data.patch)
            };
          }
          const record = data.tool_call_id ? meta.stepIndex.get(data.tool_call_id) : null;
          if (record) {
            record.step.kind = "modify";
            record.step.label = "修改 " + path;
            record.step.file = path;
          } else {
            const session = localSession(sid);
            if (session) {
              const message = ensureAssistant(session, meta);
              if (!Array.isArray(message.tools)) message.tools = [];
              const exists = message.tools.some(item => item && item.type === "tool" && item.kind === "modify" && item.file === path);
              if (!exists) {
                message.tools.push({
                  type: "tool",
                  id: "file-" + path,
                  kind: "modify",
                  label: "修改 " + path,
                  file: path,
                  status: "done"
                });
              }
            }
          }
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "context.updated": {
          const used = Number(data.used_tokens) || 0;
          A.contextTokens = used;
          const session = localSession(sid);
          if (session) session.contextTokens = used;
          if (isCurrent) renderStripSafe();
          break;
        }

        case "context.compacted": {
          if (isCurrent) {
            if (data.manual) say("上下文已压缩");
            renderStripSafe();
          }
          break;
        }

        case "approval.requested": {
          if (!isCurrent) break;
          handleApproval(sid, data).catch(e => warn("approval", e));
          break;
        }

        case "approval.resolved": {
          if (isCurrent && data.decision === "timeout") say("审批超时，工具未执行");
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "question.asked": {
          if (!isCurrent) break;
          handleQuestion(sid, data).catch(e => warn("question", e));
          break;
        }

        case "question.answered":
        case "question.timeout": {
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "plan.updated": {
          const items = Array.isArray(data.items) ? data.items : [];
          const tasks = A.tasks;
          if (Array.isArray(tasks) && items.length) {
            tasks.length = 0;
            items.forEach(item => tasks.push(Boolean(item && item.status === "completed")));
          }
          const session = localSession(sid);
          if (session) {
            session.hasPlan = true;
            session.plan = items;
          }
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "goal.updated": {
          if (typeof data.text === "string" && data.text.trim()) A.goalText = data.text;
          const status = data.status || "active";
          A.goalActive = status === "active" || status === "draft" || status === "blocked";
          A.goalPaused = false;
          const session = localSession(sid);
          if (session) session.goal = data;
          if (isCurrent) {
            renderStripSafe();
            scheduleRender(30);
          }
          break;
        }

        case "goal.continued": {
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "goal.continuation.stopped": {
          if (isCurrent) say("已停止目标自动续跑");
          break;
        }

        case "agent.spawned": {
          const session = localSession(sid);
          if (!session) break;
          if (!Array.isArray(session.agents)) session.agents = [];
          const existing = session.agents.find(item => item && item.id === data.agent_id);
          if (existing) {
            existing.name = data.name || existing.name;
            existing.status = "running";
          } else {
            session.agents.push({
              id: data.agent_id,
              name: data.name || "子代理",
              status: "running",
              description: data.description || "",
              permission: data.permission || "",
              messages: []
            });
          }
          if (isCurrent) {
            scheduleRender(30);
          }
          break;
        }

        case "agent.completed":
        case "agent.failed":
        case "agent.killed": {
          const session = localSession(sid);
          if (!session) break;
          if (!Array.isArray(session.agents)) session.agents = [];
          const agent = session.agents.find(item => item && item.id === data.agent_id);
          const status = type === "agent.completed" ? "completed" : "stopped";
          if (agent) agent.status = status;
          else if (data.agent_id) {
            session.agents.push({ id: data.agent_id, name: data.name || "子代理", status: status, messages: [] });
          }
          if (isCurrent) {
            if (type === "agent.completed") say("子代理「" + (data.name || "agent") + "」已完成");
            else if (type === "agent.failed") say("子代理「" + (data.name || "agent") + "」失败");
            scheduleRender(30);
          }
          break;
        }

        case "run.completed": {
          meta.activeRunId = null;
          finishAllThinking();
          finalizeStreams(sid);
          if (isCurrent) {
            setBusy(false);
            stopClock();
            A.activeRunMessage = null;
            scheduleRunFinished(sid);
          }
          break;
        }

        case "run.failed": {
          meta.activeRunId = null;
          finishAllThinking();
          finalizeStreams(sid);
          if (isCurrent) {
            setBusy(false);
            stopClock();
            A.activeRunMessage = null;
            const error = data.error ? String(data.error) : "未知错误";
            say("运行失败：" + error.slice(0, 140));
            scheduleRunFinished(sid);
          }
          break;
        }

        case "run.cancelled": {
          meta.activeRunId = null;
          finishAllThinking();
          finalizeStreams(sid);
          if (isCurrent) {
            setBusy(false);
            stopClock();
            A.activeRunMessage = null;
            say("已停止运行");
            scheduleRunFinished(sid);
          }
          break;
        }

        default:
          break;
      }
    } catch (e) {
      warn("event " + type, e);
    }
  }

  /* ------------------------------------------------------------------ *
   * 审批 / 提问（只能走 REST）
   * ------------------------------------------------------------------ */

  function safe(text) {
    return typeof escapeHTML === "function"
      ? escapeHTML(String(text ?? ""))
      : String(text ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }

  function ensureSheetStyle() {
    if (document.getElementById("bridge-sheet-style")) return;
    const style = document.createElement("style");
    style.id = "bridge-sheet-style";
    style.textContent = `
.bridge-sheet{position:fixed;z-index:70;display:flex;flex-direction:column;gap:10px;max-height:calc(100dvh - 32px);overflow:auto;padding:16px 18px 12px;border:1px solid var(--line);border-radius:18px;background:var(--panel);color:var(--ink);box-shadow:0 24px 70px #10102426,0 2px 6px #1010240f;font:14px/1.55 var(--font);outline:none;animation:bridge-sheet-in .18s var(--motion-enter)}
@keyframes bridge-sheet-in{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.bridge-head{display:flex;align-items:center;justify-content:space-between;gap:10px}
.bridge-kicker{display:inline-flex;align-items:center;gap:7px;padding:3px 10px;border:1px solid var(--line);border-radius:999px;color:var(--muted);font-size:12.5px;flex:none}
.bridge-kicker.plain{border:0;padding:0;font-size:14.5px;color:var(--muted)}
.bridge-qtext{font-size:15px;font-weight:600;letter-spacing:-.01em;min-width:0}
.bridge-close{width:30px;height:30px;flex:none;display:grid;place-items:center;border-radius:8px;color:var(--hint)}
.bridge-close:hover{background:var(--hover);color:var(--ink)}
.bridge-tool{display:flex;align-items:center;gap:8px;min-width:0;color:var(--muted);font-size:13.5px}
.bridge-tool svg{width:17px;height:17px;color:var(--muted)}
.bridge-tool strong{color:var(--ink);font-weight:600}
.bridge-chip{display:inline-flex;align-items:center;gap:6px;max-width:100%;padding:2px 9px;border-radius:999px;background:var(--soft);color:var(--ink);font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bridge-chip svg{width:14px;height:14px;color:var(--muted)}
.bridge-chip .up{color:var(--green)}
.bridge-chip .down{color:var(--red)}
.bridge-detail{display:flex;flex-direction:column;gap:2px;padding:8px 12px;border-radius:12px;background:var(--soft);color:var(--muted);font-size:13px;max-height:132px;overflow:auto}
.bridge-detail b{color:var(--ink);font-weight:600}
.bridge-detail code{font-family:var(--mono);font-size:12.5px;color:var(--ink);overflow-wrap:anywhere}
.bridge-options{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:2px}
.bridge-option{display:flex;align-items:baseline;gap:12px;padding:9px 12px;border-radius:12px;cursor:pointer;transition:background var(--motion-fast)}
.bridge-option:hover{background:var(--soft)}
.bridge-option.selected{background:var(--soft);box-shadow:inset 0 0 0 1px var(--line)}
.bridge-num{flex:none;width:16px;text-align:right;color:var(--hint);font-variant-numeric:tabular-nums}
.bridge-opt-text{min-width:0}
.bridge-opt-text strong{font-weight:600}
.bridge-opt-text small{color:var(--muted);margin-left:10px;font-size:13px}
.bridge-option.custom{cursor:text;align-items:center;margin-top:2px;background:var(--soft)}
.bridge-option.custom.selected{box-shadow:inset 0 0 0 1px var(--accent)}
.bridge-option.custom input{flex:1;min-width:0;border:0;background:transparent;outline:none;color:var(--ink);padding:0}
.bridge-option.custom input::placeholder{color:var(--hint)}
.bridge-pager{margin-left:auto;display:flex;align-items:center;gap:2px;color:var(--hint);font-size:13px;flex:none}
.bridge-pager button{width:26px;height:26px;display:grid;place-items:center;border-radius:7px;color:var(--muted)}
.bridge-pager button:hover:not(:disabled){background:var(--hover);color:var(--ink)}
.bridge-pager button:disabled{opacity:.35}
.bridge-pager svg{width:14px;height:14px}
.bridge-foot{display:flex;align-items:center;justify-content:space-between;gap:12px;padding-top:9px;border-top:1px solid var(--line)}
.bridge-hint{display:flex;align-items:center;gap:6px;min-width:0;color:var(--hint);font-size:12.5px}
.bridge-hint svg{width:14px;height:14px;flex:none}
.bridge-hint span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bridge-actions{display:flex;gap:8px;flex:none}
.bridge-btn{height:34px;padding:0 15px;border-radius:10px;font-weight:600;border:1px solid transparent;transition:background var(--motion-fast),opacity var(--motion-fast)}
.bridge-btn.ghost{background:var(--panel);border-color:var(--line);color:var(--ink)}
.bridge-btn.ghost:hover{background:var(--soft)}
.bridge-btn.solid{background:var(--ink);color:var(--panel)}
.bridge-btn.solid:hover{opacity:.88}
.bridge-btn:disabled{opacity:.45}
@media (prefers-reduced-motion:reduce){.bridge-sheet{animation:none}}
`;
    document.head.appendChild(style);
  }

  function sheetIcon(name) {
    return typeof icon === "function" ? icon(name) : "";
  }

  function mountSheet(node) {
    ensureSheetStyle();
    document.body.appendChild(node);
    node.tabIndex = -1;
    const place = () => {
      const anchor = document.querySelector(".composer-inner") || document.querySelector(".composer");
      if (!anchor) {
        node.style.left = "50%";
        node.style.width = "min(706px, calc(100vw - 32px))";
        node.style.bottom = "12px";
        node.style.transform = "translateX(-50%)";
        return;
      }
      const r = anchor.getBoundingClientRect();
      node.style.transform = "none";
      node.style.left = Math.max(8, Math.round(r.left)) + "px";
      node.style.width = Math.max(280, Math.round(r.width)) + "px";
      // 置底覆盖输入框，而不是浮在输入框上方
      node.style.bottom = "12px";
    };
    place();
    window.addEventListener("resize", place);
    node.focus({ preventScroll: true });
    return () => {
      window.removeEventListener("resize", place);
      node.remove();
    };
  }

  function askApproval(data) {
    const tool = data.tool || "工具";
    const args = data.arguments || {};
    const detail = safe(describeArgs(args));
    const target = args.path || args.command || args.query || args.url || "";
    const targetChip = target
      ? '<span class="bridge-chip">' + sheetIcon("file") + '<span>' + safe(String(target).split(/[\\/]/).pop() || target).slice(0, 48) + '</span></span>'
      : '<span class="bridge-chip">' + sheetIcon("terminal") + '<span>' + safe(tool) + '</span></span>';

    const node = document.createElement("div");
    node.className = "bridge-sheet";
    node.setAttribute("role", "dialog");
    node.setAttribute("aria-label", "需要权限");
    node.innerHTML =
      '<div class="bridge-head"><span class="bridge-kicker plain">需要权限</span>' +
      '<button type="button" class="bridge-close" data-act="close" aria-label="关闭">' + sheetIcon("x") + '</button></div>' +
      '<div class="bridge-tool">' + sheetIcon("edit") + '<span>等待确认</span>' +
      '<strong>' + safe(tool) + '</strong>' + targetChip + '</div>' +
      '<div class="bridge-detail">' + detail.split("\n").map(line => {
        const cut = line.indexOf("：");
        return cut > 0
          ? '<span><b>' + safe(line.slice(0, cut)) + '：</b><code>' + safe(line.slice(cut + 1)) + '</code></span>'
          : '<span>' + safe(line) + '</span>';
      }).join("") + '</div>' +
      '<ul class="bridge-options" role="listbox">' +
      [["允许", "仅允许这一次"],
       ["始终允许本项目", "后续相同工具不再询问"],
       ["允许，并切换为完全权限", "本会话不再逐次确认"],
       ["拒绝", "这次先拒绝"]].map((item, i) =>
        '<li class="bridge-option' + (i === 0 ? " selected" : "") + '" role="option" data-i="' + i + '">' +
        '<span class="bridge-num">' + (i + 1) + '</span>' +
        '<span class="bridge-opt-text"><strong>' + item[0] + '</strong><small>' + item[1] + '</small></span></li>').join("") +
      '<li class="bridge-option custom" data-i="4"><span class="bridge-num">5</span>' +
      '<input type="text" placeholder="告诉模型接下来应该怎么做..." aria-label="自定义指示"></li>' +
      '</ul>' +
      '<div class="bridge-foot"><span class="bridge-hint">' + sheetIcon("chat") +
      '<span>使用 Tab / 上下键选择，回车确认</span></span>' +
      '<div class="bridge-actions"><button type="button" class="bridge-btn solid" data-act="confirm">确认</button></div></div>';

    const unmount = mountSheet(node);
    const options = Array.from(node.querySelectorAll(".bridge-option"));
    const customInput = node.querySelector(".bridge-option.custom input");
    let selected = 0;
    let settled = false;

    const paint = () => {
      options.forEach((el, i) => el.classList.toggle("selected", i === selected));
    };
    const finish = result => {
      if (settled) return;
      settled = true;
      unmount();
      resolve(result);
    };
    let resolve;
    const promise = new Promise(r => { resolve = r; });

    const activate = index => {
      if (index === 4) {
        const text = customInput.value.trim();
        if (!text) { customInput.focus(); return; }
        finish({ decision: "deny", note: text });
        return;
      }
      if (index === 2) A.permission = "full";
      finish({
        decision: index === 0 ? "allow" : index === 1 ? "allow_always" : "deny",
        switchedToFull: index === 2,
      });
    };

    options.forEach((el, i) => {
      el.addEventListener("click", event => {
        if (el.classList.contains("custom") && event.target === customInput) { selected = 4; paint(); return; }
        if (el.classList.contains("custom") && event.target.closest("input")) return;
        selected = i;
        paint();
        activate(i);
      });
      el.addEventListener("mouseenter", () => { selected = i; paint(); });
    });
    customInput.addEventListener("focus", () => { selected = 4; paint(); });
    customInput.addEventListener("keydown", event => {
      if (event.key === "Enter") { event.preventDefault(); activate(4); }
    });
    node.querySelector('[data-act="close"]').onclick = () => finish(null);
    node.querySelector('[data-act="confirm"]').onclick = () => activate(selected);
    node.addEventListener("keydown", event => {
      if (event.target === customInput) {
        if (event.key === "Escape") { event.preventDefault(); finish(null); }
        return;
      }
      if (event.key === "Escape") { event.preventDefault(); finish(null); }
      else if (event.key === "ArrowDown" || (event.key === "Tab" && !event.shiftKey)) {
        event.preventDefault(); selected = (selected + 1) % options.length; paint();
      } else if (event.key === "ArrowUp" || (event.key === "Tab" && event.shiftKey)) {
        event.preventDefault(); selected = (selected + options.length - 1) % options.length; paint();
      } else if (/^[1-5]$/.test(event.key)) {
        event.preventDefault(); selected = Number(event.key) - 1; paint();
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault(); activate(selected);
      }
    });
    return promise;
  }

  function askQuestions(payload) {
    const questions = Array.isArray(payload.questions) ? payload.questions : [];
    if (!questions.length) return Promise.resolve([]);

    const node = document.createElement("div");
    node.className = "bridge-sheet";
    node.setAttribute("role", "dialog");
    node.setAttribute("aria-label", "需要你的选择");
    const unmount = mountSheet(node);

    const answers = [];
    let page = 0;
    let selected = 0;
    let settled = false;
    let resolve;

    const finish = list => {
      if (settled) return;
      settled = true;
      unmount();
      resolve(list);
    };

    const render = () => {
      const question = questions[page] || {};
      const options = Array.isArray(question.options) ? question.options : [];
      selected = 0;
      const existing = answers.find(item => item.question_id === question.id);

      node.innerHTML =
        '<div class="bridge-head"><span class="bridge-kicker">下一步</span>' +
        '<span class="bridge-qtext">' + safe(question.question || "需要你的选择") + '</span>' +
        (questions.length > 1
          ? '<span class="bridge-pager">' +
            '<button type="button" data-page="prev" aria-label="上一题"' + (page === 0 ? " disabled" : "") + '>' + sheetIcon("chevron") + '</button>' +
            '<span>' + (page + 1) + " / " + questions.length + '</span>' +
            '<button type="button" data-page="next" aria-label="下一题"' + (page === questions.length - 1 ? " disabled" : "") + '>' + sheetIcon("chevron") + '</button></span>'
          : '<button type="button" class="bridge-close" data-act="close" aria-label="关闭">' + sheetIcon("x") + '</button>') +
        '</div>' +
        '<ul class="bridge-options" role="listbox">' +
        options.map((option, i) => {
          const label = option && option.label ? option.label : "";
          const description = option && option.description ? option.description : "";
          const chosen = existing && existing.choice === label;
          return '<li class="bridge-option' + (chosen ? " selected" : "") + '" role="option" data-i="' + i + '">' +
            '<span class="bridge-num">' + (i + 1) + '</span>' +
            '<span class="bridge-opt-text"><strong>' + safe(label) + '</strong>' +
            (description ? '<small>' + safe(description) + '</small>' : "") + '</span></li>';
        }).join("") +
        (question.allow_custom
          ? '<li class="bridge-option custom" data-i="' + options.length + '"><span class="bridge-num">' + (options.length + 1) + '</span>' +
            '<input type="text" placeholder="输入你的回答..." aria-label="自定义回答" value="' + safe(existing && existing.custom_text || "") + '"></li>'
          : "") +
        '</ul>' +
        '<div class="bridge-foot"><span class="bridge-hint">' + sheetIcon("chat") +
        '<span>使用 Tab / 上下键选择，回车确认</span></span>' +
        '<div class="bridge-actions">' +
        '<button type="button" class="bridge-btn ghost" data-act="skip">忽略</button>' +
        '<button type="button" class="bridge-btn solid" data-act="submit">' + (page === questions.length - 1 ? "提交" : "下一步") + '</button>' +
        '</div></div>';

      const rows = Array.from(node.querySelectorAll(".bridge-option"));
      const customInput = node.querySelector(".bridge-option.custom input");
      const paint = () => rows.forEach((el, i) => el.classList.toggle("selected", i === selected));

      const choose = index => {
        selected = index;
        paint();
      };
      const commit = () => {
        const questionId = question.id;
        if (!questionId) { next(); return; }
        const customText = customInput ? customInput.value.trim() : "";
        const option = options[selected];
        const answerIndex = answers.findIndex(item => item.question_id === questionId);
        let answer = null;
        if (option && customText && !options.some(item => item.label === customText)) {
          answer = { question_id: questionId, choice: "", custom_text: customText };
        } else if (option) {
          answer = { question_id: questionId, choice: option.label || "" };
        } else if (customText && question.allow_custom) {
          answer = { question_id: questionId, choice: "", custom_text: customText };
        }
        if (!answer) { if (customInput) customInput.focus(); return; }
        if (answerIndex >= 0) answers[answerIndex] = answer;
        else answers.push(answer);
        next();
      };
      const next = () => {
        if (page < questions.length - 1) { page += 1; render(); }
        else finish(answers.slice());
      };

      rows.forEach((el, i) => {
        el.addEventListener("click", event => {
          if (el.classList.contains("custom")) {
            if (event.target === customInput) { choose(i); return; }
            if (event.target.closest("input")) return;
          }
          choose(i);
        });
        el.addEventListener("mouseenter", () => choose(i));
      });
      if (customInput) {
        customInput.addEventListener("focus", () => choose(rows.length - 1));
        customInput.addEventListener("keydown", event => {
          if (event.key === "Enter") { event.preventDefault(); commit(); }
        });
      }
      node.querySelector('[data-act="skip"]').onclick = () => finish([]);
      node.querySelector('[data-act="submit"]').onclick = () => commit();
      const close = node.querySelector('[data-act="close"]');
      if (close) close.onclick = () => finish([]);
      ["prev", "next"].forEach(dir => {
        const button = node.querySelector('[data-page="' + dir + '"]');
        if (!button) return;
        button.onclick = () => {
          if (dir === "prev" && page > 0) { page -= 1; render(); }
          else if (dir === "next" && page < questions.length - 1) { page += 1; render(); }
        };
      });
      node.addEventListener("keydown", event => {
        if (event.target === customInput) {
          if (event.key === "Escape") { event.preventDefault(); finish([]); }
          return;
        }
        if (event.key === "Escape") { event.preventDefault(); finish([]); }
        else if (event.key === "ArrowDown") { event.preventDefault(); choose((selected + 1) % rows.length); }
        else if (event.key === "ArrowUp") { event.preventDefault(); choose((selected + rows.length - 1) % rows.length); }
        else if (event.key === "Tab") { event.preventDefault(); choose(event.shiftKey ? (selected + rows.length - 1) % rows.length : (selected + 1) % rows.length); }
        else if (/^[1-9]$/.test(event.key) && Number(event.key) <= rows.length) { event.preventDefault(); choose(Number(event.key) - 1); }
        else if (event.key === "Enter") { event.preventDefault(); commit(); }
      });
      node.focus({ preventScroll: true });
    };

    render();
    return new Promise(r => { resolve = r; });
  }

  async function handleApproval(sid, data) {
    const approvalId = data.approval_id;
    if (!approvalId || bridge.handledApprovals.has(approvalId)) return;

    const live = await api("/api/approvals?session_id=" + encodeURIComponent(sid));
    if (!live.ok || !live.data || !Array.isArray(live.data.approvals)) return;
    if (!live.data.approvals.some(item => item && item.approval_id === approvalId)) return; // 回放中的过期审批

    bridge.handledApprovals.add(approvalId);
    const answer = await askApproval(data);
    if (!answer) {
      say("已忽略审批");
      return;
    }
    const decision = answer.decision;

    let result;
    try {
      result = await api("/api/approvals/" + encodeURIComponent(approvalId), {
        method: "POST",
        body: { decision: decision, remember: decision === "allow_always" }
      });
    } catch (e) {
      say("审批失败：网络错误");
      return;
    }
    if (!result.ok) {
      say(result.status === 404 ? "审批已过期" : ("审批失败：" + errText(result)));
      return;
    }
    if (answer.switchedToFull) say("已允许本次，并切换为完全权限");
    else if (decision === "deny") say("已拒绝工具");
    else if (decision === "allow_always") say("已允许并记住该工具");
    else say("已允许本次");
    if (answer.note) {
      const promptEl = document.getElementById("prompt");
      if (promptEl) {
        promptEl.value = answer.note;
        try { await sendImpl(); } catch (e) { warn("send note", e); }
      }
    }
    scheduleRender(20);
  }

  async function handleQuestion(sid, data) {
    const questionId = data.question_id;
    if (!questionId || bridge.handledQuestions.has(questionId)) return;

    const live = await api("/api/questions?session_id=" + encodeURIComponent(sid));
    if (!live.ok || !live.data || !Array.isArray(live.data.questions)) return;
    const payload = live.data.questions.find(item => item && item.question_id === questionId);
    if (!payload) return;

    bridge.handledQuestions.add(questionId);
    const answers = await askQuestions(payload);
    if (!answers.length) {
      say("已跳过问题");
      return;
    }

    let result;
    try {
      result = await api("/api/questions/" + encodeURIComponent(questionId) + "/answer", {
        method: "POST",
        body: { answers: answers }
      });
    } catch (e) {
      say("回答提交失败：网络错误");
      return;
    }
    if (!result.ok) {
      say(result.status === 404 ? "问题已过期" : ("回答提交失败：" + errText(result)));
      return;
    }
    const delivery = result.data && result.data.delivery;
    say(delivery === "woken" ? "回答已提交，代理继续工作" : "回答已提交，将在下一轮注入");
    scheduleRender(20);
  }

  /* ------------------------------------------------------------------ *
   * 供应商 / 模型目录 / 额度（后端为唯一数据源）
   *
   * app.js 的 providers/modelConfigs/model/providerIndex 都是脚本级
   * let/const，不是 window 属性；这里原地更新它们，让设置页与模型
   * 选择器继续使用原有渲染逻辑。
   * ------------------------------------------------------------------ */

  const PROTOCOL_TO_UI = {
    "openai-chat": "OpenAI Chat",
    "chat-completions": "OpenAI Chat",
    "openai-responses": "OpenAI Responses",
    "responses": "OpenAI Responses",
    "anthropic-messages": "Anthropic Messages",
    "messages": "Anthropic Messages"
  };

  const PROTOCOL_TO_BACKEND = {
    "OpenAI Chat": "openai-chat",
    "OpenAI Responses": "openai-responses",
    "Anthropic Messages": "anthropic-messages"
  };

  function modelConfigsRef() {
    try { return typeof modelConfigs === "undefined" ? null : modelConfigs; } catch (_) { return null; }
  }

  function providersRef() {
    const list = A.providers;
    return Array.isArray(list) ? list : null;
  }

  function providerById(id) {
    const list = providersRef();
    if (!list || !id) return null;
    return list.find(provider => provider && provider.id === id) || null;
  }

  function activeProvider() {
    const list = providersRef();
    if (!list || !list.length) return null;
    const index = Number(A.providerIndex) || 0;
    return list[index] || list[0] || null;
  }

  function mapProvider(raw) {
    if (!raw || typeof raw !== "object") return null;
    const id = String(raw.id || "");
    if (!id) return null;
    const rawModels = Array.isArray(raw.models) ? raw.models.filter(item => item && item.id) : [];
    const first = rawModels[0] || {};
    const provider = {
      id: id,
      name: String(raw.name || id),
      url: String(raw.base_url || ""),
      protocol: PROTOCOL_TO_UI[String(raw.protocol || "")] || "OpenAI Chat",
      models: rawModels.map(item => String(item.id)),
      context: Number(first.context) > 0 ? Number(first.context) : 1000000,
      image: Boolean(first.image),
      search: Boolean(first.native_search),
      key: raw.api_key_configured || /opencode/i.test(String(raw.id || "")) ? "server-configured" : ""
    };
    if (raw.enabled === false) provider.disabled = true;
    if (id === "opencode-go" || /^opencode[\s-]*go$/i.test(provider.name)) provider.preset = "opencode-go";

    bridge.providerProtocols.set(id, String(raw.protocol || "openai-chat"));
    rawModels.forEach(model => {
      const modelId = String(model.id);
      bridge.modelMeta.set(id + "/" + modelId, {
        name: String(model.name || modelId),
        context: Number(model.context) > 0 ? Number(model.context) : Number(provider.context),
        image: Boolean(model.image),
        native_search: Boolean(model.native_search),
        efforts: Array.isArray(model.efforts) && model.efforts.length ? model.efforts.map(String) : [],
        protocol: model.protocol ? String(model.protocol) : null
      });
    });
    return provider;
  }

  function writeModelConfigs(provider) {
    const configs = modelConfigsRef();
    if (!configs || !provider) return;
    (provider.models || []).forEach(modelId => {
      const meta = bridge.modelMeta.get(provider.id + "/" + modelId) || {};
      configs[provider.id + "/" + modelId] = {
        context: Number(meta.context) > 0 ? Number(meta.context) : 1000000,
        image: Boolean(meta.image),
        search: Boolean(meta.native_search),
        efforts: Array.isArray(meta.efforts) && meta.efforts.length ? meta.efforts.slice() : ["low", "high", "max"]
      };
    });
  }

  function refreshEffortsFromConfig() {
    const modelName = String(A.model || "");
    const configFn = A.configFor;
    if (!modelName || !configFn) return;
    let config = null;
    try { config = configFn(modelName); } catch (e) { warn("configFor", e); }
    const levels = config && Array.isArray(config.efforts) ? config.efforts.slice() : [];
    if (!levels.length) return;
    A.efforts = levels;
    const current = A.effort;
    if (!levels.includes(current)) A.effort = levels[levels.length - 1];
  }

  function renderStripDirect() {
    try { if (typeof window.renderStrip === "function") window.renderStrip(); } catch (e) { warn("renderStrip", e); }
  }

  function renderSettingsIfOpen() {
    try {
      const page = document.getElementById("settingsPage");
      if (!page || page.hidden) return;
      if (typeof window.renderSettings === "function") window.renderSettings();
    } catch (e) { warn("renderSettings", e); }
  }

  function applyBackendProviders(rawProviders) {
    try {
      const list = (Array.isArray(rawProviders) ? rawProviders : []).map(mapProvider).filter(Boolean);
      if (!list.length) {
        warn("backend returned no providers; keeping local catalog");
        return false;
      }
      const target = providersRef();
      if (!target) {
        warn("providers array unavailable; keeping local catalog");
        return false;
      }

      target.length = 0;
      list.forEach(provider => {
        target.push(provider);
        bridge.providerIds.add(provider.id);
        writeModelConfigs(provider);
      });

      const currentModel = String(A.model || "");
      let index = list.findIndex(provider => !provider.disabled && provider.models.includes(currentModel));
      if (index < 0) index = list.findIndex(provider => provider.models.includes(currentModel));
      if (index < 0) index = list.findIndex(provider => !provider.disabled);
      if (index < 0) index = 0;
      A.providerIndex = index;

      const chosen = list[index];
      if (chosen && !chosen.models.includes(currentModel)) A.model = chosen.models[0] || "";
      refreshEffortsFromConfig();

      renderStripDirect();
      renderSettingsIfOpen();
      return true;
    } catch (e) {
      warn("apply providers failed", e);
      return false;
    }
  }

  /* ---------------- 设置页 -> 后端同步 ---------------- */

  function applyModelCatalog(rawModels, source) {
    const models = Array.isArray(rawModels) ? rawModels.filter(item => item && item.id) : [];
    if (!models.length) return;
    const target = providersRef();
    const configs = modelConfigsRef();
    if (!Array.isArray(target) || !configs) return;

    target.forEach(provider => {
      const matches = models.filter(item => String(item.provider || "") === String(provider.id || ""));
      if (!matches.length) return;
      const ids = [...new Set(matches.map(item => String(item.id)))];
      provider.models = ids;
      matches.forEach(item => {
        const key = String(provider.id) + "/" + String(item.id);
        const config = {
          context: Number(item.context) > 0 ? Number(item.context) : 1000000,
          image: Array.isArray(item.input_modalities) && item.input_modalities.includes("image"),
          search: Boolean(item.native_search),
          efforts: Array.isArray(item.efforts) && item.efforts.length ? item.efforts.map(String) : ["high"],
        };
        configs[key] = Object.assign({}, configs[key], config);
        bridge.modelMeta.set(key, {
          name: String(item.name || item.id),
          context: config.context,
          image: config.image,
          native_search: config.search,
          efforts: config.efforts.slice(),
          protocol: item.protocol ? String(item.protocol) : null,
        });
      });
    });

    // /api/models 是后端当前供应商的真实目录。app.js 的默认供应商/模型
    // （deepseek-flash）可能不在目录里；此时切到真正拥有目录的供应商，
    // 否则模型选择器会显示后端并不提供的模型，额度面板也不会出现。
    const ownsCatalog = provider => models.some(item => String(item.provider || "") === String(provider && provider.id || ""));
    const currentProvider = target[A.providerIndex];
    if (!currentProvider || !ownsCatalog(currentProvider)) {
      const index = target.findIndex(provider => !provider.disabled && ownsCatalog(provider));
      if (index >= 0) A.providerIndex = index;
    }

    const current = A.providers && A.providers[A.providerIndex];
    if (current) {
      if (!current.models.includes(A.model)) A.model = current.models[0] || "";
      const config = A.model ? A.configFor && A.configFor(A.model) : null;
      if (config) {
        A.efforts = config.efforts.slice();
        if (!A.efforts.includes(A.effort)) A.effort = A.efforts[A.efforts.length - 1] || "";
      }
    }
    try { if (typeof renderStrip === "function") renderStrip(); } catch (_) { /* noop */ }
  }

  function buildProviderBody(provider, apiKey) {
    const id = String(provider && provider.id || "");
    const configs = modelConfigsRef() || {};
    const models = (Array.isArray(provider && provider.models) ? provider.models : []).filter(Boolean).map(modelId => {
      const key = id + "/" + String(modelId);
      const config = configs[key] || {};
      const meta = bridge.modelMeta.get(key) || {};
      const efforts = Array.isArray(config.efforts) && config.efforts.length
        ? config.efforts.map(String)
        : (Array.isArray(meta.efforts) && meta.efforts.length ? meta.efforts.slice() : ["high"]);
      const context = Number(config.context) > 0 ? Number(config.context)
        : (Number(meta.context) > 0 ? Number(meta.context) : 1000000);
      return {
        id: String(modelId),
        name: String(meta.name || modelId),
        context: context,
        output: null,
        image: config.image !== undefined ? Boolean(config.image) : Boolean(meta.image),
        native_search: config.search !== undefined ? Boolean(config.search) : Boolean(meta.native_search),
        efforts: efforts,
        default_effort: String(efforts[efforts.length - 1] || "high"),
        protocol: null
      };
    });

    const protocol = PROTOCOL_TO_BACKEND[String(provider && provider.protocol || "")]
      || bridge.providerProtocols.get(id)
      || "openai-chat";
    const body = {
      name: String(provider && provider.name || ""),
      protocol: protocol,
      base_url: String(provider && provider.url || ""),
      enabled: !(provider && provider.disabled),
      models: models
    };
    if (typeof apiKey === "string" && apiKey) body.api_key = apiKey;
    return body;
  }

  function rememberProviderPayload(id, payload, body) {
    try {
      const source = payload && Array.isArray(payload.models) ? payload : null;
      bridge.providerProtocols.set(id, String((source && source.protocol) || body.protocol || "openai-chat"));
      const models = source ? source.models : (body.models || []);
      models.forEach(model => {
        if (!model || !model.id) return;
        bridge.modelMeta.set(id + "/" + model.id, {
          name: String(model.name || model.id),
          context: Number(model.context) > 0 ? Number(model.context) : 1000000,
          image: Boolean(model.image),
          native_search: Boolean(model.native_search),
          efforts: Array.isArray(model.efforts) ? model.efforts.map(String) : [],
          protocol: model.protocol ? String(model.protocol) : null
        });
      });
    } catch (e) {
      warn("remember provider", e);
    }
  }

  async function syncProviderNow(providerId, apiKey, allowCreate) {
    if (!bridge.ready || !providerId) return;
    const provider = providerById(providerId);
    if (!provider) return;
    // 待保存的预设供应商还没进过后端；只有明确“保存供应商”的表单才创建
    if (!allowCreate && !bridge.providerIds.has(providerId)) return;
    const body = buildProviderBody(provider, apiKey);
    let result;
    try {
      result = await api("/api/providers/" + encodeURIComponent(providerId), { method: "PUT", body: body });
    } catch (e) {
      warn("provider PUT", e);
      say("供应商已保存在本地，但后端同步失败：网络错误");
      return;
    }
    if (!result.ok) {
      say("供应商已保存在本地，但后端同步失败：" + errText(result));
      return;
    }
    bridge.providerIds.add(providerId);
    if (apiKey) provider.key = "server-configured";
    rememberProviderPayload(providerId, result.data, body);
  }

  async function patchProviderEnabled(providerId, enabled) {
    let result;
    try {
      result = await api("/api/providers/" + encodeURIComponent(providerId) + "/enabled", {
        method: "PATCH",
        body: { enabled: Boolean(enabled) }
      });
    } catch (e) {
      warn("provider PATCH", e);
      say("后端同步失败：网络错误");
      return;
    }
    if (!result.ok) say("后端同步失败：" + errText(result));
  }

  async function deleteProviderOnBackend(providerId) {
    let result;
    try {
      result = await api("/api/providers/" + encodeURIComponent(providerId), { method: "DELETE" });
    } catch (e) {
      warn("provider DELETE", e);
      say("后端删除失败：网络错误");
      return;
    }
    if (result.ok || result.status === 404) {
      bridge.providerIds.delete(providerId);
      return;
    }
    say("后端删除失败：" + errText(result));
  }

  async function reconcileProviderAction(providerId, action, beforeDisabled) {
    if (!bridge.ready || !providerId) return;
    const provider = providerById(providerId);

    if (action === "delete-provider") {
      if (provider) {
        // app.js 在只剩一个供应商时改成了“关闭”而不是删除
        if (Boolean(provider.disabled) !== beforeDisabled) await patchProviderEnabled(providerId, !provider.disabled);
        return;
      }
      // 只删除后端确实存在、且这次由用户移除的供应商；待保存的新预设不会误删
      if (!bridge.providerIds.has(providerId)) return;
      await deleteProviderOnBackend(providerId);
      return;
    }

    if (action === "toggle-provider") {
      if (!provider) return;
      if (!bridge.providerIds.has(providerId)) return;
      if (Boolean(provider.disabled) === beforeDisabled) return;
      await patchProviderEnabled(providerId, !provider.disabled);
    }
  }

  function formFieldValue(form, name) {
    try {
      const data = new FormData(form);
      const value = data.get(name);
      return value === null || value === undefined ? "" : String(value);
    } catch (e) {
      warn("read form field", e);
      return "";
    }
  }

  // capture 阶段先记下当前供应商与 Key，等原逻辑更新完本地状态后再同步后端。
  document.addEventListener("submit", event => {
    try {
      const form = event.target;
      if (!form || !bridge.ready) return;
      const id = form.id;
      if (id !== "providerForm" && id !== "modelForm" && id !== "apiSetupForm") return;
      const provider = activeProvider();
      if (!provider) return;
      const providerId = String(provider.id || "");
      if (!providerId) return;

      let apiKey = "";
      if (id === "providerForm" || id === "apiSetupForm") {
        const typed = formFieldValue(form, "key");
        // 设置页会把 provider.key 回填到输入框；占位值不能当成新 Key 再写回后端
        if (typed && typed !== "server-configured" && (id === "apiSetupForm" || typed !== String(provider.key || ""))) {
          apiKey = typed;
        }
      }
      const allowCreate = id === "providerForm" || id === "apiSetupForm";
      const beforeModels = id === "modelForm" ? (provider.models || []).join("\u0000") : null;
      setTimeout(() => {
        if (beforeModels !== null) {
          const current = providerById(providerId);
          // settings-page.js 的模型表单只改草稿；模型列表未落到 providers 时不必 PUT
          if (!current || (current.models || []).join("\u0000") === beforeModels) return;
        }
        syncProviderNow(providerId, apiKey, allowCreate).catch(e => warn("provider sync", e));
      }, 0);
    } catch (e) {
      warn("provider submit hook", e);
    }
  }, true);

  document.addEventListener("click", event => {
    try {
      if (!bridge.ready) return;
      const target = event.target && event.target.closest
        ? event.target.closest('[data-do="delete-provider"], [data-do="toggle-provider"]')
        : null;
      if (!target) return;
      const action = target.dataset.do;
      const provider = activeProvider();
      if (!provider) return;
      const providerId = String(provider.id || "");
      if (!providerId) return;
      const beforeDisabled = Boolean(provider.disabled);
      setTimeout(() => {
        reconcileProviderAction(providerId, action, beforeDisabled).catch(e => warn("provider reconcile", e));
      }, 0);
    } catch (e) {
      warn("provider click hook", e);
    }
  }, true);

  /* ---------------- OpenCode Go 额度：改为走本机后端 ---------------- */

  function quotaMap() {
    try { return typeof quotaCache === "undefined" ? null : quotaCache; } catch (_) { return null; }
  }

  function renderQuotaSafe(provider) {
    try { if (typeof renderQuota === "function") renderQuota(provider); } catch (e) { warn("renderQuota", e); }
  }

  function usageErrorMessage(result) {
    if (!result) return "暂时无法连接额度接口";
    if (result.status === 409) return "后端未启用 OpenCode Go 额度接口";
    if (result.status === 401 || result.status === 403) return "额度接口鉴权失败，请检查 Key";
    if (result.status === 404 || result.status === 405) return "当前后端不提供额度接口";
    return errText(result);
  }

  function installUsageOverride() {
    if (bridge.usageInstalled) return;
    const cache = quotaMap();
    if (!cache) {
      warn("quotaCache unavailable; usage override skipped");
      return;
    }
    bridge.usageInstalled = true;

    const usageRefresh = async function bridgeRefreshGoUsage(provider, force) {
      try {
        if (!provider || !provider.id) return;
        const id = String(provider.id);
        const cached = cache.get(id);
        if (!provider.key) return;
        if (!force && cached && cached.key === "server" &&
          (cached.status === "loading" || (cached.updatedAt && Date.now() - cached.updatedAt < 60000))) return;

        cache.set(id, Object.assign({}, cached, { provider: id, status: "loading", key: "server" }));
        renderQuotaSafe(provider);

        let result = null;
        try {
          result = await api("/api/usage");
        } catch (e) {
          warn("usage request", e);
        }

        if (result && result.ok && result.data) {
          const payload = result.data;
          const usage = payload.usage && typeof payload.usage === "object" ? payload.usage : payload;
          cache.set(id, { provider: id, status: "ready", usage: usage, updatedAt: Date.now(), key: "server" });
        } else {
          cache.set(id, {
            provider: id,
            status: "error",
            message: usageErrorMessage(result),
            usage: cached && cached.key === "server" ? cached.usage : undefined,
            updatedAt: Date.now(),
            key: "server"
          });
        }
        renderQuotaSafe(provider);
      } catch (e) {
        warn("refreshGoUsage", e);
        try {
          if (provider && provider.id) {
            cache.set(String(provider.id), { provider: String(provider.id), status: "error", message: "暂时无法连接额度接口", updatedAt: Date.now(), key: "server" });
            renderQuotaSafe(provider);
          }
        } catch (_) { /* noop */ }
      }
    };

    try { window.refreshGoUsage = usageRefresh; } catch (e) { warn("assign window.refreshGoUsage", e); }
    try { refreshGoUsage = usageRefresh; } catch (_) { /* 全局函数绑定不存在时只保留 window 赋值 */ }
  }

  /* ---------------- 图片文件预览：走 /api/files ---------------- */

  const IMAGE_FILE = /\.(png|jpe?g|gif|webp)$/i;

  function isImagePath(path) {
    return IMAGE_FILE.test(String(path || "").split(/[?#]/)[0]);
  }

  function showFilePreview(path) {
    try {
      if (typeof window.openInspector === "function") window.openInspector("files");
      const body = document.getElementById("inspectorBody");
      if (!body) return;
      body.innerHTML = '<div class="file-image-preview" style="display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;padding:16px;min-height:220px">' +
        '<img alt="' + safe(path) + '" src="/api/files?path=' + encodeURIComponent(path) + '" style="max-width:100%;max-height:calc(100vh - 220px);height:auto;border-radius:10px;background:var(--surface-2,#f4f4f5)">' +
        '<p class="quiet" data-image-error hidden style="text-align:center;margin:0">无法加载图片：' + safe(path) + '</p>' +
        '</div>';
      const img = body.querySelector("img");
      const note = body.querySelector("[data-image-error]");
      if (img) {
        img.addEventListener("error", () => {
          img.hidden = true;
          if (note) note.hidden = false;
        }, { once: true });
      }
    } catch (e) {
      warn("show file preview", e);
    }
  }

  document.addEventListener("click", event => {
    try {
      if (!bridge.ready) return;
      const target = event.target && event.target.closest
        ? event.target.closest('[data-do="file"], [data-do="open-side-diff"]')
        : null;
      if (!target) return;
      const path = target.dataset ? target.dataset.value : "";
      if (!path) return;
      // app.js 的文件面板用相对路径作 data-value；预览优先用 file.changed 里的绝对路径，
      // 否则 /api/files 会按后端进程目录解析，找不到工作区里的图片。
      const entry = A.files && typeof A.files === "object" ? A.files[path] : null;
      const full = entry && entry.path ? String(entry.path) : String(path);
      if (!isImagePath(path) && !isImagePath(full)) return;
      event.preventDefault();
      event.stopPropagation();
      if (typeof event.stopImmediatePropagation === "function") event.stopImmediatePropagation();
      showFilePreview(full);
    } catch (e) {
      warn("image preview hook", e);
    }
  }, true);

  /* 调试/验证入口：不参与 UI，仅暴露纯函数与只读引用。 */
  try {
    window.__budianApiBridgeDebug = {
      mapProvider: mapProvider,
      applyBackendProviders: applyBackendProviders,
      buildProviderBody: buildProviderBody,
      syncProviderNow: syncProviderNow,
      reconcileProviderAction: reconcileProviderAction,
      installUsageOverride: installUsageOverride,
      isImagePath: isImagePath,
      providerIds: bridge.providerIds,
      modelMeta: bridge.modelMeta,
      state: {
        get providers() { return providersRef(); },
        get providerIndex() { return A.providerIndex; },
        get model() { return A.model; },
        get effort() { return A.effort; },
        get efforts() { return A.efforts; },
        get modelConfigs() { return modelConfigsRef(); }
      }
    };
  } catch (e) {
    warn("debug api", e);
  }

  /* ------------------------------------------------------------------ *
   * 页面生命周期
   * ------------------------------------------------------------------ */

  // 页面卸载时不要触发重连
  window.addEventListener("beforeunload", () => {
    bridge.ready = false;
    closeWS();
    if (bridge.watcher) {
      clearInterval(bridge.watcher);
      bridge.watcher = null;
    }
  });

  // model-picker.js 也是 defer，且在 api-bridge.js 之后执行。
  // defer 期间 readyState 已是 interactive，直接安装会被后加载的函数声明覆盖，
  // 因此再在 DOMContentLoaded / load 后强制重装一次。
  function startBridge() {
    try { installUsageOverride(); } catch (e) { warn("install usage override", e); }
    const reinstallUsage = () => {
      bridge.usageInstalled = false;
      try { installUsageOverride(); } catch (e) { warn("reinstall usage override", e); }
    };
    if (document.readyState !== "complete") {
      window.addEventListener("load", reinstallUsage, { once: true });
    }
    boot();
  }

  /* 图片附件：上传到 /api/uploads，发送时带 images 路径。 */
  document.addEventListener("change", (event) => {
    const input = event.target;
    if (!input || input.id !== "attachment" || !input.files) return;
    const files = Array.from(input.files).filter(file => /^image\//i.test(file.type || ""));
    if (!files.length) return;
    // app.js 的 change 监听会把附件名写进 refs，发送时再拼成 "@文件名"。
    // 图片已经通过 images 路径发送，不应重复变成文本引用。
    const names = new Set(files.map(file => file.name));
    setTimeout(() => {
      try {
        const refs = A.refs;
        if (!Array.isArray(refs)) return;
        let changed = false;
        for (let index = refs.length - 1; index >= 0; index -= 1) {
          if (names.has(refs[index])) {
            refs.splice(index, 1);
            changed = true;
          }
        }
        if (changed && typeof window.renderReferences === "function") window.renderReferences();
      } catch (e) { warn("drop image refs", e); }
    }, 0);
    files.forEach(async (file) => {
      try {
        if (file.size > 10_000_000) {
          if (typeof toast === "function") toast("图片超过 10MB");
          return;
        }
        const form = new FormData();
        form.append("file", file, file.name || "image.png");
        const response = await fetch("/api/uploads", { method: "POST", body: form });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok || !payload.path) throw new Error(payload.detail || response.statusText);
        bridge.pendingImages.push(String(payload.path));
        if (typeof toast === "function") toast("已附加图片");
      } catch (e) {
        warn("upload image", e);
        if (typeof toast === "function") toast("图片上传失败");
      }
    });
  }, true);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { startBridge(); }, { once: true });
  } else {
    startBridge();
  }
})();

/* PRD P16: remote control is experimental; show a clear placeholder instead of a dead control. */
document.addEventListener('click', (event) => {
  const trigger = event.target?.closest?.('[data-do="remote"]');
  if (!trigger) return;
  event.preventDefault();
  event.stopImmediatePropagation();
  if (typeof toast === 'function') toast('此功能开发中');
}, true);
