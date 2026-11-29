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
    get effort() { try { return typeof effort === "undefined" ? undefined : effort; } catch (_) { return undefined; } },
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
    handledApprovals: new Set(),
    handledQuestions: new Set(),
    originalSend: window.send,
    originalNewSession: window.newSession,
    snapshot: null,
    sessions: new Map()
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
      const results = await Promise.all([api("/api/models"), api("/api/sessions")]);
      const modelsResult = results[0];
      const sessionsResult = results[1];

      if (!sessionsResult.ok) {
        warn("sessions endpoint unavailable", sessionsResult.status);
        return;
      }

      if (modelsResult.ok && modelsResult.data && Array.isArray(modelsResult.data.models)) {
        bridge.models = modelsResult.data.models;
        const first = bridge.models.find(item => item && item.id);
        bridge.defaultModel = first ? first.id : null;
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
    } catch (e) { warn("refresh queue", e); }
  }

  function pushQueued(text) {
    const queue = A.queue;
    if (Array.isArray(queue) && !queue.includes(text)) queue.push(text);
    try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
  }

  function removeQueuedText(text) {
    const queue = A.queue;
    if (!Array.isArray(queue)) return;
    const index = queue.indexOf(text);
    if (index < 0) return;
    queue.splice(index, 1);
    try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
  }

  // 现有 UI 的“撤回 / 编辑排队消息”只改本地数组；这里补一次后端 DELETE。
  document.addEventListener("click", event => {
    if (!bridge.ready) return;
    const target = event.target && event.target.closest ? event.target.closest('[data-do="remove-queue"], [data-do="edit-queue"]') : null;
    if (!target) return;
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
    if (!list.ok || !list.data) return;
    const item = (list.data.messages || []).find(message => message && String(message.text) === text);
    if (!item) return;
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
      pushQueued(text);
      say("已加入队列");
      return;
    }
    if (result.ok) {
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

  function openStyledDialog(title, html) {
    if (typeof dialog !== "function" || !document.getElementById("dialog")) return null;
    try {
      dialog(title, html, true);
      return document.getElementById("dialog");
    } catch (e) {
      warn("dialog", e);
      return null;
    }
  }

  function askApproval(data) {
    const tool = data.tool || "工具";
    const detail = safe(describeArgs(data.arguments));
    const root = openStyledDialog(
      "需要审批",
      '<div class="approval-dialog"><p>代理请求执行 <strong>' + safe(tool) + '</strong></p>' +
      '<pre class="code" style="max-height:220px;overflow:auto;white-space:pre-wrap">' + detail + '</pre>' +
      '<div class="actions" style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px">' +
      '<button type="button" class="text-btn" id="bridge-approval-deny">不允许</button>' +
      '<button type="button" class="secondary" id="bridge-approval-always">允许并不再询问</button>' +
      '<button type="button" class="primary" id="bridge-approval-allow">允许</button>' +
      '</div></div>'
    );
    if (!root) {
      const allowed = window.confirm("允许执行 " + tool + "？\n\n" + describeArgs(data.arguments));
      return Promise.resolve(allowed ? "allow" : "deny");
    }
    return new Promise(resolve => {
      let settled = false;
      const finish = decision => {
        if (settled) return;
        settled = true;
        root.removeEventListener("close", onClose);
        if (typeof closeDialog === "function") closeDialog();
        resolve(decision);
      };
      const onClose = () => {
        if (settled) return;
        settled = true;
        resolve(null);
      };
      root.addEventListener("close", onClose);
      root.querySelector("#bridge-approval-allow").onclick = () => finish("allow");
      root.querySelector("#bridge-approval-always").onclick = () => finish("allow_always");
      root.querySelector("#bridge-approval-deny").onclick = () => finish("deny");
    });
  }

  function askQuestions(payload) {
    const questions = Array.isArray(payload.questions) ? payload.questions : [];
    let html = '<form id="bridge-question-form" class="question-card"><div class="choice-list">';
    questions.forEach((question, index) => {
      html += '<div class="question-block" style="margin-bottom:12px">';
      html += '<h3 style="margin:0 0 8px">' + safe(question.question || "需要你的选择") + '</h3>';
      (question.options || []).forEach((option, optionIndex) => {
        const label = option && option.label ? option.label : "";
        const letter = String.fromCharCode(65 + optionIndex);
        html += '<label class="question-choice"><input type="radio" name="bridge-q-' + index + '" value="' + safe(label) + '">' +
          '<span class="choice-letter">' + letter + '</span><span>' + safe(label) +
          (option && option.description ? ' <small class="quiet">' + safe(option.description) + '</small>' : '') +
          '</span></label>';
      });
      if (question.allow_custom) {
        html += '<textarea data-custom="' + index + '" placeholder="自定义回答" rows="2" style="width:100%;margin-top:6px"></textarea>';
      }
      html += '</div>';
    });
    html += '</div><div class="actions" style="display:flex;gap:8px;justify-content:flex-end">' +
      '<button type="button" class="secondary" id="bridge-question-skip">忽略</button>' +
      '<button type="button" class="primary" id="bridge-question-submit">提交</button></div></form>';
    const root = openStyledDialog("需要你的选择", html);
    if (!root) return Promise.resolve([]);
    return new Promise(resolve => {
      let settled = false;
      const finish = answers => {
        if (settled) return;
        settled = true;
        root.removeEventListener("close", onClose);
        if (typeof closeDialog === "function") closeDialog();
        resolve(answers);
      };
      const onClose = () => {
        if (settled) return;
        settled = true;
        resolve([]);
      };
      root.addEventListener("close", onClose);
      root.querySelector("#bridge-question-skip").onclick = () => finish([]);
      root.querySelector("#bridge-question-submit").onclick = () => {
        const answers = [];
        questions.forEach((question, index) => {
          if (!question || !question.id) return;
          const selected = root.querySelector('input[name="bridge-q-' + index + '"]:checked');
          const custom = root.querySelector('textarea[data-custom="' + index + '"]');
          const customText = custom ? custom.value.trim() : "";
          if (selected && selected.value) answers.push({ question_id: question.id, choice: selected.value });
          else if (customText && question.allow_custom) answers.push({ question_id: question.id, choice: "", custom_text: customText });
        });
        finish(answers);
      };
    });
  }

  async function handleApproval(sid, data) {
    const approvalId = data.approval_id;
    if (!approvalId || bridge.handledApprovals.has(approvalId)) return;

    const live = await api("/api/approvals?session_id=" + encodeURIComponent(sid));
    if (!live.ok || !live.data || !Array.isArray(live.data.approvals)) return;
    if (!live.data.approvals.some(item => item && item.approval_id === approvalId)) return; // 回放中的过期审批

    bridge.handledApprovals.add(approvalId);
    const decision = await askApproval(data);
    if (!decision) {
      say("已忽略审批");
      return;
    }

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
    if (decision === "deny") say("已拒绝工具");
    else if (decision === "allow_always") say("已允许并记住该工具");
    else say("已允许本次");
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

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { boot(); }, { once: true });
  } else {
    boot();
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
