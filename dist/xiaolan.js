/* 小蓝桌宠宿主：与桌宠窗口共享 localStorage 偏好，负责事件→状态、窗口创建/关闭与初始快照。 */
(() => {
  'use strict';

  const STORE_KEY = 'budian.xiaolanPet.v1';
  const DEFAULTS = { enabled: false, size: 48, bubble: true, reduceMotion: null, sleepAfter: 180000, x: null, y: null };
  const SLEEP_VALUES = [0, 60000, 180000, 300000];
  const listeners = new Set();
  let channel = null;
  let activeSessionId = null;
  let eventVersion = 0;
  let errorTimer = 0;
  let sizeSyncInFlight = false;
  let pendingPetSize = null;
  let snapshotActive = null;
  let snapshotPending = false;
  let snapshotRequest = 0;
  const WEB_PET_ID = 'xiaolanWebPet';
  const WEB_PET_MARGIN = 24;
  const WEB_PET_PAGE = '/xiaolan/index.html?web=1&v=20261224a';
  let webPetWrap = null;
  let webPetFrame = null;
  let webPetPos = null;

  const runtime = {
    base: 'idle',
    activeRun: false,
    pendingApprovals: 0,
    pendingQuestions: 0,
    agents: 0,
    background: 0
  };

  function clamp(value, min, max) { return Math.min(max, Math.max(min, value)); }

  /* 与桌宠页面一致：只接受同源、file:// 与本应用桌面壳的消息。 */
  const TRUSTED_PET_ORIGINS = new Set([
    'http://127.0.0.1:8787',
    'http://localhost:8787',
    'tauri://localhost',
    'http://tauri.localhost',
    'https://tauri.localhost'
  ]);
  function isTrustedWebPetOrigin(origin) {
    if (typeof origin !== 'string') return false;
    if (origin === location.origin) return true;
    if (origin === 'null' && location.protocol === 'file:') return true;
    return TRUSTED_PET_ORIGINS.has(origin);
  }

  function tauriInvoke() {
    try {
      const internals = window.__TAURI_INTERNALS__;
      if (internals && typeof internals.invoke === 'function') {
        return (cmd, args) => internals.invoke(cmd, args);
      }
      const legacy = window.__TAURI__ && window.__TAURI__.core;
      if (legacy && typeof legacy.invoke === 'function') {
        return (cmd, args) => legacy.invoke(cmd, args);
      }
    } catch (_) {}
    return null;
  }

  function isDesktop() { return typeof tauriInvoke() === 'function'; }

  function petDims(size) {
    const s = clamp(Number(size) || DEFAULTS.size, 48, 72);
    return { width: Math.round(s * 2.5), height: Math.round(s * 2.3) };
  }

  function clampWebPoint(x, y, size) {
    const dims = petDims(size);
    const maxX = Math.max(0, (Number(window.innerWidth) || dims.width) - dims.width);
    const maxY = Math.max(0, (Number(window.innerHeight) || dims.height) - dims.height);
    return { x: clamp(Number(x) || 0, 0, maxX), y: clamp(Number(y) || 0, 0, maxY) };
  }

  function defaultWebPosition(size) {
    const dims = petDims(size);
    const vw = Number(window.innerWidth) || dims.width + WEB_PET_MARGIN * 2;
    const vh = Number(window.innerHeight) || dims.height + WEB_PET_MARGIN * 2;
    return clampWebPoint(vw - dims.width - WEB_PET_MARGIN, vh - dims.height - WEB_PET_MARGIN, size);
  }

  function setWebPetPosition(x, y, size) {
    if (!webPetWrap) return null;
    const pos = clampWebPoint(x, y, size);
    webPetPos = pos;
    webPetWrap.style.left = pos.x + 'px';
    webPetWrap.style.top = pos.y + 'px';
    return pos;
  }

  function setWebPetSize(settings) {
    if (!webPetWrap) return;
    const dims = petDims(settings.size);
    webPetWrap.style.width = dims.width + 'px';
    webPetWrap.style.height = dims.height + 'px';
    const pos = webPetPos || defaultWebPosition(settings.size);
    setWebPetPosition(pos.x, pos.y, settings.size);
  }

  function openWebPet() {
    if (webPetWrap) return;
    const settings = readSettings();
    const wrap = document.createElement('div');
    wrap.id = WEB_PET_ID;
    wrap.className = 'xiaolan-web-pet';
    wrap.setAttribute('aria-label', '小蓝桌宠');
    const frame = document.createElement('iframe');
    frame.className = 'xiaolan-web-pet-frame';
    frame.title = '小蓝桌宠';
    frame.setAttribute('allowtransparency', 'true');
    frame.setAttribute('tabindex', '-1');
    frame.src = WEB_PET_PAGE + '&size=' + encodeURIComponent(String(settings.size));
    wrap.appendChild(frame);
    const dims = petDims(settings.size);
    wrap.style.width = dims.width + 'px';
    wrap.style.height = dims.height + 'px';
    webPetWrap = wrap;
    webPetFrame = frame;
    const pos = Number.isFinite(settings.x) && Number.isFinite(settings.y)
      ? clampWebPoint(settings.x, settings.y, settings.size)
      : defaultWebPosition(settings.size);
    setWebPetPosition(pos.x, pos.y, settings.size);
    document.body.appendChild(wrap);
    frame.addEventListener('load', () => {
      if (webPetFrame === frame) sendSnapshot();
    });
  }

  function closeWebPet() {
    const wrap = webPetWrap;
    webPetWrap = null;
    webPetFrame = null;
    webPetPos = null;
    if (!wrap) return;
    if (wrap.parentNode) wrap.parentNode.removeChild(wrap);
    else if (typeof wrap.remove === 'function') wrap.remove();
  }

  function sanitize(raw) {
    const value = raw && typeof raw === 'object' ? raw : {};
    const num = Number(value.size);
    const size = Number.isFinite(num) ? clamp(Math.round(num / 4) * 4, 48, 72) : DEFAULTS.size;
    const sleep = Number(value.sleepAfter);
    const x = value.x === null || value.x === undefined || value.x === '' ? null : Number(value.x);
    const y = value.y === null || value.y === undefined || value.y === '' ? null : Number(value.y);
    return {
      enabled: value.enabled === true,
      size,
      bubble: value.bubble !== false,
      reduceMotion: value.reduceMotion === null || value.reduceMotion === undefined ? null : Boolean(value.reduceMotion),
      sleepAfter: SLEEP_VALUES.includes(sleep) ? sleep : DEFAULTS.sleepAfter,
      x: Number.isFinite(x) ? x : null,
      y: Number.isFinite(y) ? y : null
    };
  }

  function readSettings() {
    try {
      const prefs = window.BudianClientStore && window.BudianClientStore.preferences;
      const raw = prefs && typeof prefs.readJson === 'function' ? prefs.readJson(STORE_KEY, null) : JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
      return sanitize(raw);
    } catch (_) {
      return sanitize(null);
    }
  }

  function emit() {
    const settings = readSettings();
    listeners.forEach((fn) => {
      try { fn(settings); } catch (_) {}
    });
  }

  function postCommand(command) {
    const message = {
      type: 'xiaolan:command',
      command,
      id: 'host-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8)
    };
    if (channel) {
      try { channel.postMessage(message); } catch (_) {}
      return;
    }
    if (!webPetFrame || !webPetFrame.contentWindow) return;
    try {
      webPetFrame.contentWindow.postMessage(message, window.location.origin);
    } catch (_) {}
  }

  function sendSnapshot() {
    if (!readSettings().enabled) return;
    if (!isDesktop() && !webPetWrap) return;
    postCommand({ type: 'settings', value: readSettings() });
    if (nativeBase() === 'ask' || runtime.base === 'ask') postCommand({ type: 'state', value: 'ask' });
    else if (runtime.base === 'error') postCommand({ type: 'state', value: 'error' });
    else postCommand({ type: 'state', value: runtime.base || 'idle' });
    postCommand({ type: 'minis', value: runtime.agents });
  }

  function nativeBase() {
    if (runtime.pendingApprovals > 0 || runtime.pendingQuestions > 0) return 'ask';
    return runtime.base;
  }

  function pushBase(value, options) {
    const force = !!(options && options.force);
    const next = value || 'idle';
    const prev = runtime.base;
    runtime.base = next;
    if (force || prev !== next) postCommand({ type: 'state', value: next });
  }

  function scheduleErrorClear() {
    clearTimeout(errorTimer);
    errorTimer = window.setTimeout(() => {
      if (runtime.base !== 'error') return;
      runtime.base = 'idle';
      postCommand({ type: 'state', value: 'idle' });
    }, 8000);
  }

  function resetRuntime() {
    clearTimeout(errorTimer);
    errorTimer = 0;
    runtime.base = 'idle';
    runtime.activeRun = false;
    runtime.pendingApprovals = 0;
    runtime.pendingQuestions = 0;
    runtime.agents = 0;
    runtime.background = 0;
  }

  function openPet() {
    const invoke = tauriInvoke();
    if (!invoke) {
      openWebPet();
      return;
    }
    const settings = readSettings();
    const x = Number.isFinite(settings.x) ? settings.x : null;
    const y = Number.isFinite(settings.y) ? settings.y : null;
    invoke('xiaolan_open', { size: settings.size, x, y }).then(() => {
      window.setTimeout(() => sendSnapshot(), 350);
    }).catch(() => {});
  }

  function closePet() {
    const invoke = tauriInvoke();
    if (!invoke) {
      closeWebPet();
      return;
    }
    invoke('xiaolan_close').catch(() => {});
  }

  function applyChange(prev, next) {
    const invoke = tauriInvoke();
    if (next.enabled !== prev.enabled) {
      if (next.enabled) {
        openPet();
        if (activeSessionId) refreshSnapshot(activeSessionId);
      }
      else closePet();
      return;
    }
    if (!next.enabled) return;
    if (next.size !== prev.size) {
      if (!invoke) {
        setWebPetSize(next);
        return;
      }
      syncNativePetSize(next.size);
    }
  }

  function syncNativePetSize(size) {
    const invoke = tauriInvoke();
    if (!invoke) return;
    if (sizeSyncInFlight) {
      pendingPetSize = size;
      return;
    }
    sizeSyncInFlight = true;
    invoke('xiaolan_set_size', { size }).catch(() => {}).then(() => {
      sizeSyncInFlight = false;
      const queued = pendingPetSize;
      pendingPetSize = null;
      const latest = readSettings();
      if (!latest.enabled) return;
      const desired = latest.size !== size ? latest.size : (queued !== null ? queued : size);
      if (desired !== size) syncNativePetSize(desired);
    });
  }

  function writeSettings(patch, options) {
    const opts = options || {};
    const prev = readSettings();
    const incoming = Object.assign({}, prev, patch || {});
    const next = sanitize(incoming);
    const prefs = window.BudianClientStore && window.BudianClientStore.preferences;
    if (prefs && typeof prefs.writeJson === 'function') prefs.writeJson(STORE_KEY, next);
    else try { localStorage.setItem(STORE_KEY, JSON.stringify(next)); } catch (_) {}
    if (!opts.positionOnly) applyChange(prev, next);
    if (!opts.silent) emit();
    if (opts.broadcast !== false && !opts.positionOnly) postCommand({ type: 'settings', value: next });
  }

  function writePosition(x, y) {
    const prev = readSettings();
    const next = sanitize(Object.assign({}, prev, { x, y }));
    const prefs = window.BudianClientStore && window.BudianClientStore.preferences;
    if (prefs && typeof prefs.writeJson === 'function') prefs.writeJson(STORE_KEY, next);
    else try { localStorage.setItem(STORE_KEY, JSON.stringify(next)); } catch (_) {}
    emit();
  }

  function affectsSnapshot(type) {
    switch (type) {
      case 'run.started':
      case 'run.completed':
      case 'run.failed':
      case 'run.interrupted':
      case 'run.cancelled':
      case 'question.asked':
      case 'question.answered':
      case 'question.timeout':
      case 'approval.requested':
      case 'approval.resolved':
      case 'agent.spawned':
      case 'agent.completed':
      case 'agent.failed':
      case 'agent.killed':
      case 'user.message':
      case 'shell.background.started':
      case 'shell.background.completed':
        return true;
      default:
        return false;
    }
  }

  async function refreshSnapshot(sid) {
    if (!sid || sid !== activeSessionId) return;
    const version = eventVersion;
    if (snapshotActive && snapshotActive.sid === sid) {
      if (snapshotActive.version === version) return;
      snapshotPending = true;
      return;
    }
    snapshotPending = false;
    const token = ++snapshotRequest;
    snapshotActive = { sid, version, token };
    let retry = false;
    try {
      const response = await fetch('/api/sessions/' + encodeURIComponent(sid) + '/pet-state', {
        headers: { Accept: 'application/json' },
        cache: 'no-store'
      });
      if (!response.ok || sid !== activeSessionId) return;
      if (version !== eventVersion) { retry = true; return; }
      const data = await response.json();
      if (sid !== activeSessionId) return;
      if (version !== eventVersion) { retry = true; return; }
      runtime.activeRun = Boolean(data.active_run_id);
      runtime.pendingApprovals = Number(data.pending_approvals) || 0;
      runtime.pendingQuestions = Number(data.pending_questions) || 0;
      runtime.agents = Number(data.agents) || 0;
      runtime.background = Number(data.background) || 0;
      runtime.base = data.state === 'ask' ? 'ask' : (data.state === 'thinking' ? 'thinking' : 'idle');
      sendSnapshot();
    } catch (_) { /* 后端不可用时保留事件状态 */ }
    finally {
      if (snapshotActive && snapshotActive.token === token) {
        snapshotActive = null;
        if (sid === activeSessionId && (retry || snapshotPending)) {
          snapshotPending = false;
          refreshSnapshot(sid);
        }
      }
    }
  }

  function selectSession(sid) {
    const next = typeof sid === 'string' && sid ? sid : null;
    if (next === activeSessionId) return;
    activeSessionId = next;
    resetRuntime();
    if (!next) {
      sendSnapshot();
      return;
    }
    sendSnapshot();
    refreshSnapshot(next);
  }

  function trackPending(kind, id, delta) {
    if (kind === 'approval') runtime.pendingApprovals = Math.max(0, runtime.pendingApprovals + delta);
    else runtime.pendingQuestions = Math.max(0, runtime.pendingQuestions + delta);
    if (runtime.pendingApprovals > 0 || runtime.pendingQuestions > 0) {
      pushBase('ask');
    } else {
      pushBase(runtime.activeRun ? 'thinking' : 'idle');
    }
  }

  function onHostEvent(sid, event, meta) {
    if (!sid || sid !== activeSessionId || !event || !event.type) return;
    const replaying = !!(meta && meta.replaying);
    const type = event.type;
    const data = event.data || {};
    if (affectsSnapshot(type)) eventVersion += 1;
    const active = readSettings().enabled;
    if (!active || replaying) {
      // 回放期间只累积内部状态；replay.completed 后由宿主发一次静态快照，绝不重放撒花/爱心/临时态。
      trackReplayState(type, data);
      return;
    }

    switch (type) {
      case 'user.message':
        if (data.command_result) break;
        pushBase('thinking');
        break;
      case 'run.started':
        runtime.activeRun = true;
        pushBase('thinking');
        break;
      case 'assistant.reasoning.delta':
        if (runtime.base !== 'ask') pushBase('thinking');
        break;
      case 'assistant.delta':
        if (runtime.base !== 'ask') pushBase('coding');
        break;
      case 'tool.call':
        if (runtime.base !== 'ask') pushBase('tool');
        break;
      case 'tool.result':
        if (runtime.base !== 'ask') pushBase('thinking');
        break;
      case 'shell.background.started':
        if (runtime.base !== 'ask') pushBase('tool');
        break;
      case 'shell.background.completed':
        if (runtime.base !== 'ask') pushBase('thinking');
        break;
      case 'agent.spawned':
        runtime.agents += 1;
        postCommand({ type: 'state', value: 'dispatch' });
        break;
      case 'agent.message':
      case 'agent.broadcast':
        postCommand({ type: 'state', value: 'message' });
        break;
      case 'agent.completed':
      case 'agent.failed':
      case 'agent.killed':
        runtime.agents = Math.max(0, runtime.agents - 1);
        postCommand({ type: 'state', value: 'finishMini' });
        break;
      case 'question.asked':
        trackPending('question', data.question_id, 1);
        break;
      case 'question.answered':
      case 'question.timeout':
        trackPending('question', data.question_id, -1);
        break;
      case 'approval.requested':
        trackPending('approval', data.approval_id, 1);
        break;
      case 'approval.resolved':
        trackPending('approval', data.approval_id, -1);
        break;
      case 'run.completed':
        runtime.activeRun = false;
        clearTimeout(errorTimer);
        if (runtime.pendingApprovals > 0 || runtime.pendingQuestions > 0) pushBase('ask');
        else { runtime.base = 'idle'; postCommand({ type: 'state', value: 'done' }); }
        break;
      case 'run.failed':
        runtime.activeRun = false;
        pushBase('error');
        scheduleErrorClear();
        break;
      case 'run.interrupted':
      case 'run.cancelled':
        runtime.activeRun = false;
        pushBase(runtime.pendingApprovals + runtime.pendingQuestions > 0 ? 'ask' : 'idle');
        break;
      default:
        break;
    }
  }

  // 回放只更新聚合计数/状态，不向窗口发任何瞬时命令。
  function trackReplayState(type, data) {
    switch (type) {
      case 'run.started':
        runtime.activeRun = true;
        if (runtime.base !== 'ask') runtime.base = 'thinking';
        break;
      case 'user.message':
        if (!data.command_result && runtime.base !== 'ask') runtime.base = 'thinking';
        break;
      case 'tool.call':
      case 'shell.background.started':
        if (runtime.base !== 'ask') runtime.base = 'tool';
        break;
      case 'assistant.delta':
        if (runtime.base !== 'ask') runtime.base = 'coding';
        break;
      case 'assistant.reasoning.delta':
        if (runtime.base !== 'ask') runtime.base = 'thinking';
        break;
      case 'agent.spawned':
        runtime.agents += 1;
        break;
      case 'agent.completed':
      case 'agent.failed':
      case 'agent.killed':
        runtime.agents = Math.max(0, runtime.agents - 1);
        break;
      case 'question.asked':
        trackPendingReplay('question', 1);
        break;
      case 'question.answered':
      case 'question.timeout':
        trackPendingReplay('question', -1);
        break;
      case 'approval.requested':
        trackPendingReplay('approval', 1);
        break;
      case 'approval.resolved':
        trackPendingReplay('approval', -1);
        break;
      case 'run.completed':
        runtime.activeRun = false;
        runtime.base = runtime.pendingApprovals + runtime.pendingQuestions > 0 ? 'ask' : 'idle';
        break;
      case 'run.failed':
      case 'run.interrupted':
      case 'run.cancelled':
        runtime.activeRun = false;
        runtime.base = runtime.pendingApprovals + runtime.pendingQuestions > 0 ? 'ask' : 'idle';
        break;
      case 'shell.background.completed':
        if (runtime.base !== 'ask') runtime.base = 'thinking';
        break;
      case 'tool.result':
        if (runtime.base !== 'ask') runtime.base = 'thinking';
        break;
      default:
        break;
    }
  }

  function trackPendingReplay(kind, delta) {
    if (kind === 'approval') runtime.pendingApprovals = Math.max(0, runtime.pendingApprovals + delta);
    else runtime.pendingQuestions = Math.max(0, runtime.pendingQuestions + delta);
    if (runtime.pendingApprovals > 0 || runtime.pendingQuestions > 0) runtime.base = 'ask';
    else if (runtime.base === 'ask') runtime.base = runtime.activeRun ? 'thinking' : 'idle';
  }

  window.xiaolanHostEvent = onHostEvent;
  window.xiaolanHostReplayEnd = function () {
    if (!activeSessionId) return;
    sendSnapshot();
    refreshSnapshot(activeSessionId);
  };

  function handleActiveSession(event) {
    const detail = event && event.detail;
    if (detail && detail.isHome) selectSession(null);
    else selectSession(detail && detail.id);
  }
  // app.js 在 document 上派发（不冒泡）；旧测试桩/其他宿主可能发在 window，两处都接。
  if (typeof document !== "undefined" && document && typeof document.addEventListener === "function") {
    document.addEventListener("budian:active-session", handleActiveSession);
  }
  window.addEventListener("budian:active-session", handleActiveSession);

  function syncWebPetFromStorage() {
    if (isDesktop()) return;
    const settings = readSettings();
    if (!settings.enabled) {
      closeWebPet();
      return;
    }
    if (!webPetWrap) {
      openWebPet();
      return;
    }
    setWebPetSize(settings);
    if (Number.isFinite(settings.x) && Number.isFinite(settings.y)) {
      setWebPetPosition(settings.x, settings.y, settings.size);
    }
  }

  window.addEventListener('storage', (event) => {
    if (event && event.key === STORE_KEY) {
      syncWebPetFromStorage();
      if (webPetWrap) {
        const settings = readSettings();
        if (settings.enabled) postCommand({ type: 'settings', value: settings });
      }
      emit();
    }
  });

  window.addEventListener('resize', () => {
    if (!webPetWrap) return;
    const settings = readSettings();
    const pos = webPetPos || defaultWebPosition(settings.size);
    setWebPetPosition(pos.x, pos.y, settings.size);
  });

  window.addEventListener('message', (event) => {
    const frame = webPetFrame;
    if (!frame || !event || event.source !== frame.contentWindow) return;
    if (event.origin !== undefined && !isTrustedWebPetOrigin(event.origin)) return;
    const data = event.data;
    if (!data || typeof data !== 'object') return;
    if (data.type === 'xiaolan:web-drag') {
      const settings = readSettings();
      const current = webPetPos || defaultWebPosition(settings.size);
      const dx = Number(data.dx) || 0;
      const dy = Number(data.dy) || 0;
      setWebPetPosition(current.x + dx, current.y + dy, settings.size);
    } else if (data.type === 'xiaolan:web-drag-end') {
      if (webPetPos) writePosition(webPetPos.x, webPetPos.y);
    } else if (data.type === 'xiaolan:web-size') {
      const size = Number(data.size);
      if (Number.isFinite(size)) writeSettings({ size });
    } else if (data.type === 'xiaolan:web-reset-position') {
      resetPosition();
    }
  });

  try {
    if ('BroadcastChannel' in window) channel = new BroadcastChannel('xiaolan-pet');
  } catch (_) { channel = null; }
  if (channel) {
    channel.addEventListener('message', (event) => {
      const data = event.data;
      if (!data || typeof data !== 'object') return;
      if (data.type === 'xiaolan:hello') {
        sendSnapshot();
        if (activeSessionId) refreshSnapshot(activeSessionId);
      }
    });
  }

  function resetPosition() {
    if (!isDesktop()) {
      const settings = readSettings();
      const pos = defaultWebPosition(settings.size);
      writePosition(null, null);
      if (webPetWrap) setWebPetPosition(pos.x, pos.y, settings.size);
      return Promise.resolve([pos.x, pos.y]);
    }
    const invoke = tauriInvoke();
    if (!invoke) return Promise.resolve(null);
    return invoke('xiaolan_reset_position').then((pos) => {
      if (Array.isArray(pos) && pos.length >= 2) {
        writePosition(Number(pos[0]), Number(pos[1]));
        postCommand({ type: 'settings', value: readSettings() });
        return [Number(pos[0]), Number(pos[1])];
      }
      return null;
    }).catch(() => null);
  }

  let initialized = false;
  function init() {
    if (initialized) return;
    initialized = true;
    const settings = readSettings();
    if (settings.enabled) openPet();
  }

  window.xiaolanPetHost = {
    storeKey: STORE_KEY,
    defaults: Object.assign({}, DEFAULTS),
    isDesktop,
    getSettings: readSettings,
    setSettings(patch) { writeSettings(patch); return readSettings(); },
    resetDefaults() {
      writeSettings({ size: DEFAULTS.size, bubble: DEFAULTS.bubble, reduceMotion: DEFAULTS.reduceMotion, sleepAfter: DEFAULTS.sleepAfter });
      return readSettings();
    },
    resetPosition,
    subscribe(fn) {
      if (typeof fn !== 'function') return () => {};
      listeners.add(fn);
      return () => listeners.delete(fn);
    }
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
