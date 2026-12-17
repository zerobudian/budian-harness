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
  function savePosition(pos) {
    if (!Array.isArray(pos) || pos.length < 2) return;
    const x = Number(pos[0]);
    const y = Number(pos[1]);
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    try {
      const stored = JSON.parse(localStorage.getItem(KEY) || '{}');
      stored.x = x;
      stored.y = y;
      localStorage.setItem(KEY, JSON.stringify(stored));
    } catch (_) {}
  }
  function syncPosition() {
    invoke('xiaolan_position').then(savePosition).catch(() => {});
  }
  window.xiaolanShell = {
    onCommand() { /* 同源窗口走 BroadcastChannel/postMessage */ },
    ready() { syncPosition(); },
    reportHit() { /* 当前桌面窗口直接接收鼠标事件，无需命中穿透 */ },
    dragStart() { dragging = false; },
    dragMove() {
      if (dragging) return;
      dragging = true;
      invoke('xiaolan_drag_start').catch(() => {}).then(() => { dragging = false; syncPosition(); });
    },
    dragEnd() { dragging = false; syncPosition(); },
    openMenu() { /* 右键菜单/托盘非本轮范围；设置在主窗口 */ },
    setSize(size) { invoke('xiaolan_set_size', { size: Number(size) }).catch(() => {}); }
  };
  window.setInterval(syncPosition, 1000);
})();
