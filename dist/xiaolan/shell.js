/* 桌宠窗口内桥接 Tauri 原生能力；网页内嵌模式没有原生桥，会自动跳过。 */
(() => {
  'use strict';
  const internals = window.__TAURI_INTERNALS__;
  const legacy = window.__TAURI__ && window.__TAURI__.core;
  const invoke = (internals && typeof internals.invoke === 'function')
    ? (cmd, args) => internals.invoke(cmd, args)
    : (legacy && typeof legacy.invoke === 'function' ? (cmd, args) => legacy.invoke(cmd, args) : null);
  if (!invoke) return;
  const KEY = 'budian.xiaolanPet.v1';
  let dragging = false;
  let dragActive = false;
  let dragFailures = 0;
  let dragRetryAt = 0;
  let dragStopped = false;
  let dragToken = 0;
  const MAX_DRAG_FAILURES = 3;
  const DRAG_RETRY_BASE_MS = 100;
  const DRAG_RETRY_MAX_MS = 800;

  function savePosition(pos) {
    if (!Array.isArray(pos) || pos.length < 2) return false;
    const x = Number(pos[0]);
    const y = Number(pos[1]);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return false;
    try {
      const raw = localStorage.getItem(KEY);
      const stored = JSON.parse(raw || '{}');
      if (!stored || typeof stored !== 'object' || Array.isArray(stored)) return false;
      stored.x = x;
      stored.y = y;
      const next = JSON.stringify(stored);
      if (raw === next) return false;
      localStorage.setItem(KEY, next);
      return true;
    } catch (_) { return false; }
  }
  function syncPosition() {
    invoke('xiaolan_position').then(savePosition).catch(() => {});
  }
  function resetDragState() {
    dragActive = false;
    dragging = false;
    dragFailures = 0;
    dragRetryAt = 0;
    dragStopped = false;
    dragToken += 1;
  }
  function beginDragGesture() {
    resetDragState();
    dragActive = true;
  }
  function requestDragMove() {
    if (!dragActive || dragging || dragStopped) return;
    const now = Date.now();
    if (now < dragRetryAt) return;
    dragging = true;
    const token = dragToken;
    const settle = (ok) => {
      if (token !== dragToken) return;
      dragging = false;
      if (ok) {
        dragFailures = 0;
        dragRetryAt = 0;
        syncPosition();
        return;
      }
      dragFailures += 1;
      if (dragFailures >= MAX_DRAG_FAILURES) {
        dragStopped = true;
        return;
      }
      dragRetryAt = Date.now() + Math.min(
        DRAG_RETRY_BASE_MS * Math.pow(2, dragFailures - 1),
        DRAG_RETRY_MAX_MS
      );
    };
    let pending;
    try { pending = invoke('xiaolan_drag_start'); }
    catch (err) { pending = Promise.reject(err); }
    Promise.resolve(pending).then(() => settle(true), () => settle(false));
  }
  window.xiaolanShell = {
    onCommand() { /* 同源窗口走 BroadcastChannel/postMessage */ },
    ready() { syncPosition(); },
    reportHit() { /* 当前桌面窗口直接接收鼠标事件，无需命中穿透 */ },
    dragStart() { beginDragGesture(); },
    dragMove() {
      if (!dragActive) beginDragGesture();
      requestDragMove();
    },
    dragEnd() {
      resetDragState();
      syncPosition();
    },
    openMenu() { /* 右键菜单/托盘非本轮范围；设置在主窗口 */ },
    setSize(size) { invoke('xiaolan_set_size', { size: Number(size) }).catch(() => {}); }
  };
  window.setInterval(syncPosition, 1000);
})();
