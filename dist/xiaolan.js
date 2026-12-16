/* 小蓝桌宠宿主：与桌宠窗口共享 localStorage 偏好，负责事件→状态、窗口创建/关闭与初始快照。 */
(() => {
  'use strict';

  const STORE_KEY = 'budian.xiaolanPet.v1';
  const DEFAULTS = { enabled: false, size: 96, bubble: true, reduceMotion: null, sleepAfter: 180000, x: null, y: null };
  const SLEEP_VALUES = [0, 60000, 180000, 300000];
  const listeners = new Set();
  let channel = null;
  let activeSessionId = null;
  let eventVersion = 0;
  let errorTimer = 0;
  let dragOrSizePending = false;

  const runtime = {
    base: 'idle',
    activeRun: false,
    pendingApprovals: 0,
    pendingQuestions: 0,
    agents: 0,
    background: 0
  };

  function clamp(value, min, max) { return Math.min(max, Math.max(min, value)); }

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

  function sanitize(raw) {
    const value = raw && typeof raw === 'object' ? raw : {};
    const num = Number(value.size);
    const size = Number.isFinite(num) ? clamp(Math.round(num / 4) * 4, 64, 144) : DEFAULTS.size;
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
      return sanitize(JSON.parse(localStorage.getItem(STORE_KEY) || 'null'));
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
    if (!channel) return;
    try {
      channel.postMessage({
        type: 'xiaolan:command',
        command,
        id: 'host-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8)
      });
    } catch (_) {}
  }

  function sendSnapshot() {
    if (!readSettings().enabled || !isDesktop()) return;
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
    if (!invoke) return;
    const settings = readSettings();
    const x = Number.isFinite(settings.x) ? settings.x : null;
    const y = Number.isFinite(settings.y) ? settings.y : null;
    invoke('xiaolan_open', { size: settings.size, x, y }).then(() => {
      window.setTimeout(() => sendSnapshot(), 350);
    }).catch(() => {});
  }

  function closePet() {
    const invoke = tauriInvoke();
    if (!invoke) return;
    invoke('xiaolan_close').catch(() => {});
  }

  function applyChange(prev, next) {
    const invoke = tauriInvoke();
    if (next.enabled !== prev.enabled) {
      if (next.enabled) openPet();
      else closePet();
      return;
    }
    if (!next.enabled || !invoke) return;
    if (next.size !== prev.size && !dragOrSizePending) {
      dragOrSizePending = true;
      invoke('xiaolan_set_size', { size: next.size }).catch(() => {}).then(() => { dragOrSizePending = false; });
    }
  }

  function writeSettings(patch, options) {
    const opts = options || {};
    const prev = readSettings();
    const incoming = Object.assign({}, prev, patch || {});
    if (incoming.enabled && !isDesktop()) incoming.enabled = false;
    const next = sanitize(incoming);
    try { localStorage.setItem(STORE_KEY, JSON.stringify(next)); } catch (_) {}
    if (!opts.positionOnly) applyChange(prev, next);
    if (!opts.silent) emit();
    if (opts.broadcast !== false && !opts.positionOnly) postCommand({ type: 'settings', value: next });
  }

  function writePosition(x, y) {
    const prev = readSettings();
    const next = sanitize(Object.assign({}, prev, { x, y }));
    try { localStorage.setItem(STORE_KEY, JSON.stringify(next)); } catch (_) {}
    emit();
  }

  async function refreshSnapshot(sid) {
    if (!sid || sid !== activeSessionId) return;
    const version = eventVersion;
    try {
      const response = await fetch('/api/sessions/' + encodeURIComponent(sid) + '/pet-state', {
        headers: { Accept: 'application/json' },
        cache: 'no-store'
      });
      if (!response.ok || sid !== activeSessionId || version !== eventVersion) return;
      const data = await response.json();
      runtime.activeRun = Boolean(data.active_run_id);
      runtime.pendingApprovals = Number(data.pending_approvals) || 0;
      runtime.pendingQuestions = Number(data.pending_questions) || 0;
      runtime.agents = Number(data.agents) || 0;
      runtime.background = Number(data.background) || 0;
      runtime.base = data.state === 'ask' ? 'ask' : (data.state === 'thinking' ? 'thinking' : 'idle');
      sendSnapshot();
    } catch (_) { /* 后端不可用时保留事件状态 */ }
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
    if (!replaying) eventVersion += 1;
    const type = event.type;
    const data = event.data || {};
    const active = readSettings().enabled && isDesktop();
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

  window.addEventListener('budian:active-session', (event) => {
    const detail = event && event.detail;
    selectSession(detail && detail.id);
  });

  window.addEventListener('storage', (event) => {
    if (event && event.key === STORE_KEY) emit();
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
    if (settings.enabled && isDesktop()) openPet();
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
