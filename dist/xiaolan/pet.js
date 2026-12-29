(() => {
  'use strict';

  /* ================================================================
     0. 基础
     ================================================================ */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
  const rand = (min, max) => min + Math.random() * (max - min);
  const pick = (list) => list[Math.floor(Math.random() * list.length)];

  /* 宿主写入默认位置时用 x/y:null；空字符串与布尔值也不算有效坐标，但 0 和负数要保留。 */
  function readPositionCoord(value) {
    if (value === null || value === undefined) return null;
    if (typeof value === 'string' && !value.trim()) return null;
    if (typeof value === 'boolean') return null;
    const num = Number(value);
    return Number.isFinite(num) ? num : null;
  }

  const reduceQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  const params = new URLSearchParams(location.search);
  const hostMode = String(window.__XIAOLAN_MODE__ || '');
  const requestShell = params.get('shell') === '1' || hostMode === 'shell';
  const bridge = window.xiaolanShell || null;
  const SHELL_MODE = requestShell && !!bridge;
  const WEB_EMBED = params.get('web') === '1' && window.parent !== window;
  const HOSTED_MODE = SHELL_MODE || WEB_EMBED;

  function postWebHost(message) {
    if (!WEB_EMBED) return;
    try { window.parent.postMessage(message, location.origin); } catch (_) {}
  }

  /* 命令只接受同源窗口（含 file:// 的 opaque origin）与本应用桌面壳来源。 */
  const TRUSTED_MESSAGE_ORIGINS = new Set([
    'http://127.0.0.1:8787',
    'http://localhost:8787',
    'tauri://localhost',
    'http://tauri.localhost',
    'https://tauri.localhost'
  ]);
  function isTrustedMessageOrigin(origin) {
    if (typeof origin !== 'string') return false;
    if (origin === location.origin) return true;
    if (origin === 'null' && location.protocol === 'file:') return true;
    return TRUSTED_MESSAGE_ORIGINS.has(origin);
  }

  const STORE_KEY = 'budian.xiaolanPet.v1';
  const defaultSettings = () => ({
    size: 48, bubble: true, reduce: reduceQuery.matches, sleepAfter: 180000, x: null, y: null
  });
  let reduceOverride = null;
  let settings = defaultSettings();

  function readStore() {
    try {
      const data = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
      return data && typeof data === 'object' ? data : {};
    } catch (_) { return {}; }
  }

  function loadProductSettings() {
    const stored = readStore();
    if (Object.prototype.hasOwnProperty.call(stored, 'reduceMotion')) {
      reduceOverride = stored.reduceMotion === null ? null : !!stored.reduceMotion;
    }
    settings.size = clamp(Math.round((Number(stored.size) || 48) / 4) * 4, 48, 72);
    settings.bubble = stored.bubble !== false;
    settings.sleepAfter = [0, 60000, 180000, 300000].includes(Number(stored.sleepAfter)) ? Number(stored.sleepAfter) : 180000;
    settings.x = readPositionCoord(stored.x);
    settings.y = readPositionCoord(stored.y);
    settings.reduce = reduceOverride === null ? reduceQuery.matches : reduceOverride;
  }
  loadProductSettings();
  if (HOSTED_MODE) {
    const fromShell = Number(params.get('size'));
    if (Number.isFinite(fromShell) && fromShell > 0) settings.size = clamp(Math.round(fromShell / 4) * 4, 48, 72);
    settings.x = null;
    settings.y = null;
  }

  /* ================================================================
     1. 状态词表
     ================================================================ */
  const BASE_NAMES = ['idle', 'thinking', 'coding', 'tool', 'ask', 'error'];
  const LEFT_PRIORITY = ['done', 'dispatch', 'message', 'waking'];

  const LABELS = {
    idle: '待机', thinking: '思考中', coding: '写代码', tool: '工具执行', ask: '询问用户', error: '出错了',
    done: '完成', dispatch: '派发子代理', message: '给子代理传话',
    sleeping: '休息中', waking: '惊醒', dragging: '被拎起来了', daze: '发呆', stretch: '伸懒腰', hop: '东张西望'
  };
  const LIVE_COLORS = {
    idle: '#93A4B8', thinking: '#3479E3', coding: '#2B6CDB', tool: '#3479E3', ask: '#DFA100', error: '#E5484D',
    done: '#1FA971', dispatch: '#3479E3', message: '#3479E3', sleeping: '#44608F', waking: '#DFA100',
    dragging: '#8798AD', daze: '#9AA8BA', stretch: '#9AA8BA', hop: '#9AA8BA'
  };
  const DURATION = { done: 2600, dispatch: 1400, message: 1600, waking: 820, daze: 2200, stretch: 1700, hop: 1500 };
  const ASK_LINES = ['等你拍板', '要你确认一下', '这里等你回话'];
  const DONE_LINES = ['搞定啦', '收工 ✨', '办好了'];
  const ERROR_LINES = ['出了点问题', '这里卡住了', '要你看一眼'];

  /* 小蓝 1.2 的眼神令牌（dist/assets/xiaolan-tokens.json） */
  const POINTS = [[37, 0], [-37, 0], [28, 33], [-28, 33], [27, -25], [-27, -25], [0, 38], [0, -26], [0, 0]];
  const EYE_CENTER = { x: 95, y: 74.5 };
  const MINI_SLOTS = [{ x: 1.18, y: .06 }, { x: 1.56, y: .42 }, { x: 1.08, y: .64 }];
  const MINI_RATIO = .4;

  /* ================================================================
     2. DOM
     ================================================================ */
  const root = document.documentElement;
  const stage = $('#petStage');
  const anchor = $('#petAnchor');
  const sprite = $('#petSprite');
  const petBody = $('#petBody');
  const eyesGroup = $('#eyes');
  const fx = $('#fx');
  const bubbleEl = $('#bubble');
  const minisLayer = $('#minis');
  const minisMore = $('#minisMore');
  const liveState = $('#liveState');
  const liveText = $('#liveText');
  const ctxMenu = $('#ctxMenu');

  /* ================================================================
     3. 运行态
     ================================================================ */
  let base = 'idle';
  let baseSetAt = performance.now();
  let transient = null;          // { name, start, until } 一次性演出
  let mood = null;               // { name, start, until } 待机小动作
  let sleeping = false;
  let dragging = false;
  let dragSession = null;
  let lastActivity = performance.now();
  let nextMoodAt = performance.now() + rand(6000, 12000);
  let visual = 'idle';
  let visualSince = performance.now();
  const gaze = {
    x: 0, y: 0, tx: 0, ty: 0, speed: .035, index: 8,
    nextGaze: performance.now() + 500, lastPointer: -1e9, px: 0, py: 0,
    nextBlink: performance.now() + 2300, blinkStart: -1e9
  };
  let stageLeft = 0;
  let stageTop = 0;
  const minis = [];
  let miniSeq = 0;
  let miniExtras = 0;
  let messageIndex = 0;
  let bubbleTimer = 0;
  let pokedTimer = 0;
  let lastBubbleAt = -1e9;
  let lastHitsJson = '';
  let previousFrame = 0;

  const MINI_MARKUP = '<div class="mini-sprite"><svg viewBox="0 0 190 190" aria-hidden="true">' +
    '<rect width="190" height="190" rx="45.6" fill="#3479E3"/>' +
    '<g class="mini-eyes" fill="#fff"><rect x="64" y="47.5" width="23" height="54" rx="11.5"/><rect x="103" y="47.5" width="23" height="54" rx="11.5"/></g>' +
    '<g class="mini-santa-hat" aria-hidden="true" transform="rotate(-5 106 36)">' +
      '<path d="M71 32 C76 13 92 5 111 7 C130 9 142 22 151 36 L137 33 Z" fill="#D9434F"/>' +
      '<path d="M85 29 C88 17 98 10 111 10" fill="none" stroke="#FF8B92" stroke-width="4.5" stroke-linecap="round" opacity=".55"/>' +
      '<rect x="62" y="29" width="85" height="13" rx="6.5" fill="#FFF7EA" stroke="#E8DAC1" stroke-width="1.5"/>' +
      '<circle cx="153" cy="38" r="9" fill="#FFF7EA" stroke="#E8DAC1" stroke-width="1.5"/>' +
    '</g>' +
    '<g class="mini-newyear-crown" aria-hidden="true">' +
      '<path d="M69 34 L63 8 L85 22 L95 3 L105 22 L127 8 L121 34 Z" fill="#F4C542" stroke="#D89B1E" stroke-width="2" stroke-linejoin="round"/>' +
      '<rect x="68" y="30" width="54" height="9" rx="4.5" fill="#E7A91E"/>' +
      '<circle cx="95" cy="14" r="3.6" fill="#E0525D"/>' +
      '<circle cx="76" cy="27" r="2.4" fill="#FFF7EA"/>' +
      '<circle cx="114" cy="27" r="2.4" fill="#FFF7EA"/>' +
    '</g></svg></div>';

  /* ================================================================
     4. 状态切换
     ================================================================ */
  function setBase(name) {
    if (!BASE_NAMES.includes(name)) return;
    const now = performance.now();
    const changed = base !== name;
    if (sleeping) {
      sleeping = false;
      transient = { name: 'waking', start: now, until: now + DURATION.waking };
      mood = null;
      gaze.nextBlink = now + 900;
    } else if (transient && transient.name !== 'waking') {
      transient = null;       // 新的后台状态打断完成 / 派发这类一次性演出
    }
    mood = null;
    base = name;
    baseSetAt = now;
    lastActivity = now;
    nextMoodAt = now + rand(6000, 12000);
    if (changed && (name === 'thinking' || name === 'coding' || name === 'tool')) say(LABELS[name]);
    if (changed && name === 'ask') say(pick(ASK_LINES));
    if (changed && name === 'error') say(pick(ERROR_LINES));
    syncUi();
    reportHitsSoon();
  }

  function play(name, ms) {
    const now = performance.now();
    if (name !== 'waking' && sleeping) sleeping = false;
    transient = { name, start: now, until: now + ms };
    mood = null;
    lastActivity = now;
    syncUi();
  }

  function wake() {
    if (!sleeping) return;
    const now = performance.now();
    sleeping = false;
    transient = { name: 'waking', start: now, until: now + DURATION.waking };
    mood = null;
    lastActivity = now;
    gaze.nextBlink = now + 900;
    syncUi();
  }

  function triggerMood(name) {
    if (!['daze', 'stretch', 'hop'].includes(name)) return;
    if (settings.reduce) return;
    if (sleeping || base !== 'idle' || transient) return;
    const now = performance.now();
    mood = { name, start: now, until: now + DURATION[name] };
    lastActivity = now;
    syncUi();
  }

  function goSleep() {
    if (sleeping) return;
    const now = performance.now();
    sleeping = true;
    transient = null;
    mood = null;
    lastActivity = now;
    hideBubble();
    syncUi();
  }

  function sleepNow() {
    if (sleeping) return;
    base = 'idle';
    baseSetAt = performance.now();
    goSleep();
    syncUi();
  }

  function forceSleep() {
    if (sleeping) {
      wake();
      return;
    }
    sleepNow();
  }

  function autoSleepCheck(now) {
    if (sleeping) return;
    if (base !== 'idle' || transient || mood || dragging) return;
    if (minis.length || miniExtras) return;
    if (!settings.sleepAfter) return;
    if (now - lastActivity >= settings.sleepAfter) goSleep();
  }

  function celebrate() {
    const now = performance.now();
    if (sleeping) sleeping = false;
    base = 'idle';
    baseSetAt = now;
    play('done', DURATION.done);
    say(pick(DONE_LINES));
    spawnBurst();
    spawnConfetti();
    updateBaseButtons();
  }

  function dispatch() {
    addMini({ animate: true });
    play('dispatch', DURATION.dispatch);
    reportHitsSoon();
  }

  function message() {
    if (!minis.length) addMini({ animate: false });
    if (!minis.length) return;
    const target = minis[messageIndex % minis.length];
    messageIndex += 1;
    play('message', DURATION.message);
    flyEnvelope(target);
    window.setTimeout(() => {
      if (!target.el || !target.el.isConnected) return;
      bounceMini(target.el);
      widenMiniEyes(target.el);
    }, 900);
  }

  /* ================================================================
     5. 子代理小蓝
     ================================================================ */
  function layoutMinis() {
    const S = settings.size;
    minis.forEach((mini, index) => {
      if (!mini.el) return;
      const slot = MINI_SLOTS[index] || MINI_SLOTS[MINI_SLOTS.length - 1];
      mini.el.style.left = (slot.x * S) + 'px';
      mini.el.style.top = (slot.y * S) + 'px';
      mini.el.style.width = (MINI_RATIO * S) + 'px';
      mini.el.style.height = (MINI_RATIO * S) + 'px';
    });
    if (miniExtras > 0) {
      const slot = MINI_SLOTS[MINI_SLOTS.length - 1];
      minisMore.style.left = ((slot.x + MINI_RATIO + .02) * S) + 'px';
      minisMore.style.top = ((slot.y + .02) * S) + 'px';
      minisMore.style.fontSize = Math.max(9, Math.round(S * .12)) + 'px';
      minisMore.textContent = '+' + miniExtras;
      minisMore.classList.add('show');
    } else {
      minisMore.classList.remove('show');
    }
  }

  function addMini({ animate = true } = {}) {
    lastActivity = performance.now();
    if (minis.length >= MINI_SLOTS.length) {
      miniExtras += 1;
      layoutMinis();
      reportHitsSoon();
      return null;
    }
    const mini = { id: ++miniSeq, el: null };
    const el = document.createElement('div');
    el.className = 'mini';
    el.innerHTML = MINI_MARKUP;
    mini.el = el;
    const eyes = $('.mini-eyes', el);
    if (eyes) eyes.style.animationDelay = (-rand(0, 5.6)).toFixed(2) + 's';
    const bodyEl = $('.mini-sprite', el);
    if (bodyEl) bodyEl.style.animationDelay = (-rand(0, 3.4)).toFixed(2) + 's';
    minisLayer.appendChild(el);
    minis.push(mini);
    layoutMinis();
    if (animate && !settings.reduce) {
      const S = settings.size;
      el.animate([
        { transform: `translate(${-S * .55}px, ${-S * .04}px) scale(.22)`, opacity: 0 },
        { transform: 'translate(0,0) scale(1.06)', opacity: 1, offset: .72 },
        { transform: 'translate(0,0) scale(1)', opacity: 1 }
      ], { duration: 540, easing: 'cubic-bezier(.2,.85,.25,1)' });
    }
    reportHitsSoon();
    return mini;
  }

  function refillMinis() {
    if (miniExtras > 0 && minis.length < MINI_SLOTS.length) {
      miniExtras -= 1;
      addMini({ animate: true });
    }
    layoutMinis();
    reportHitsSoon();
  }

  function finishMini() {
    if (!minis.length) return;
    const mini = minis.shift();
    const el = mini.el;
    if (!el) return;
    const check = document.createElement('div');
    check.className = 'mini-check';
    check.innerHTML = '<svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="43" fill="#1FA971" stroke="#fff" stroke-width="6"/><path d="M29 52l14 14 28-32" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    el.appendChild(check);
    layoutMinis();
    lastActivity = performance.now();
    if (settings.reduce) {
      el.remove();
      refillMinis();
      return;
    }
    const anim = el.animate([
      { opacity: 1, transform: 'translateY(0) scale(1)' },
      { opacity: 1, transform: 'translateY(-5px) scale(1.06)', offset: .35 },
      { opacity: 0, transform: 'translateY(4px) scale(.68)' }
    ], { duration: 900, easing: 'ease-out', fill: 'forwards' });
    anim.onfinish = () => {
      el.remove();
      refillMinis();
    };
    reportHitsSoon();
  }

  function bounceMini(el) {
    if (settings.reduce) return;
    el.animate([
      { transform: 'translateY(0) scale(1)' },
      { transform: 'translateY(-12%) scale(1.1)', offset: .4 },
      { transform: 'translateY(0) scale(1)' }
    ], { duration: 420, easing: 'cubic-bezier(.3,.8,.4,1)' });
  }

  function widenMiniEyes(el) {
    const eyes = $('.mini-eyes', el);
    if (!eyes) return;
    eyes.style.transform = 'scale(1.15)';
    window.setTimeout(() => {
      if (eyes.isConnected) eyes.style.transform = '';
    }, 460);
  }

  function flyEnvelope(target) {
    if (settings.reduce) return;
    const index = minis.indexOf(target);
    if (index < 0) return;
    const S = settings.size;
    const slot = MINI_SLOTS[index];
    const el = document.createElement('div');
    el.className = 'envelope';
    el.innerHTML = '<svg viewBox="0 0 64 46" aria-hidden="true"><rect x="2" y="3" width="60" height="40" rx="10" fill="#fff"/><path d="M8 11l24 17 24-17" fill="none" stroke="#3479E3" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    fx.appendChild(el);
    const fromX = S * .46;
    const fromY = S * .34;
    const toX = slot.x * S + MINI_RATIO * S * .5;
    const toY = slot.y * S + MINI_RATIO * S * .42;
    const anim = el.animate([
      { transform: `translate(${fromX}px, ${fromY}px) scale(.4) rotate(-12deg)`, opacity: 0 },
      { transform: `translate(${fromX}px, ${fromY - S * .08}px) scale(1) rotate(0deg)`, opacity: 1, offset: .12 },
      { transform: `translate(${(fromX + toX) / 2}px, ${Math.min(fromY, toY) - S * .34}px) scale(1.06) rotate(10deg)`, opacity: 1, offset: .55 },
      { transform: `translate(${toX - S * .15}px, ${toY - S * .15}px) scale(.86) rotate(0deg)`, opacity: 1, offset: .82 },
      { transform: `translate(${toX - S * .15}px, ${toY - S * .15}px) scale(.45) rotate(0deg)`, opacity: 0 }
    ], { duration: 1320, easing: 'cubic-bezier(.25,.6,.3,1)' });
    anim.onfinish = () => el.remove();
  }

  /* ================================================================
     6. 粒子 / 气泡 / 点击
     ================================================================ */
  function spawnHeart(count) {
    const S = settings.size;
    for (let i = 0; i < count; i++) {
      const el = document.createElement('span');
      el.className = 'heart';
      el.textContent = '♥';
      el.style.fontSize = (S * rand(.27, .4)).toFixed(1) + 'px';
      el.style.left = (S * rand(.28, .66)).toFixed(1) + 'px';
      el.style.top = (S * rand(-.04, .1)).toFixed(1) + 'px';
      fx.appendChild(el);
      const dx = rand(-.2, .28) * S;
      const dy = -rand(.42, .68) * S;
      const rot = rand(-24, 24);
      const anim = settings.reduce
        ? el.animate([{ opacity: 0 }, { opacity: 1, offset: .2 }, { opacity: 1, offset: .7 }, { opacity: 0 }],
            { duration: 1000, delay: i * 90, fill: 'forwards' })
        : el.animate([
            { transform: 'translate(0,0) scale(.3) rotate(0deg)', opacity: 0 },
            { transform: 'translate(0,0) scale(1.05) rotate(0deg)', opacity: 1, offset: .16 },
            { transform: `translate(${dx}px, ${dy * .6}px) scale(1) rotate(${rot * .5}deg)`, opacity: 1, offset: .55 },
            { transform: `translate(${dx}px, ${dy}px) scale(.8) rotate(${rot}deg)`, opacity: 0 }
          ], { duration: 1250, delay: i * 90, easing: 'cubic-bezier(.2,.7,.3,1)', fill: 'forwards' });
      anim.onfinish = () => el.remove();
    }
  }

  function spawnBurst() {
    if (settings.reduce) return;
    const S = settings.size;
    const glow = document.createElement('div');
    glow.className = 'burst-glow';
    glow.style.left = '50%';
    glow.style.top = '50%';
    glow.style.width = glow.style.height = (S * 1.1) + 'px';
    glow.style.marginLeft = glow.style.marginTop = (-S * .55) + 'px';
    fx.appendChild(glow);
    glow.animate([
      { opacity: 0, transform: 'scale(.55)' },
      { opacity: .95, offset: .18, transform: 'scale(.92)' },
      { opacity: 0, transform: 'scale(1.08)' }
    ], { duration: 720, easing: 'ease-out', fill: 'forwards' }).onfinish = () => glow.remove();

    const ring = document.createElement('div');
    ring.className = 'burst-ring';
    ring.style.left = '50%';
    ring.style.top = '50%';
    ring.style.width = ring.style.height = (S * .72) + 'px';
    ring.style.marginLeft = ring.style.marginTop = (-S * .36) + 'px';
    fx.appendChild(ring);
    ring.animate([
      { transform: 'scale(.55)', opacity: .95 },
      { transform: 'scale(1.15)', opacity: .55, offset: .45 },
      { transform: 'scale(1.45)', opacity: 0 }
    ], { duration: 780, easing: 'cubic-bezier(.16,.7,.3,1)', fill: 'forwards' }).onfinish = () => ring.remove();
  }

  function spawnConfetti() {
    if (settings.reduce) return;
    const S = settings.size;
    const colors = ['#FFFFFF', '#FFD25E', '#FF8FA3', '#8FB9F5', '#FFB84D', '#7FE0B8', '#FFFFFF', '#FFE9A6'];
    const total = 46;
    for (let i = 0; i < total; i++) {
      const el = document.createElement('i');
      el.className = 'confetti';
      const kind = i % 5;
      if (kind === 3) {
        const d = rand(.055, .095) * S;
        el.style.width = d.toFixed(1) + 'px';
        el.style.height = d.toFixed(1) + 'px';
        el.style.borderRadius = '50%';
      } else if (kind === 4) {
        el.style.width = (rand(.022, .034) * S).toFixed(1) + 'px';
        el.style.height = (rand(.17, .26) * S).toFixed(1) + 'px';
        el.style.borderRadius = '999px';
      } else {
        el.style.width = (rand(.045, .08) * S).toFixed(1) + 'px';
        el.style.height = (rand(.09, .17) * S).toFixed(1) + 'px';
      }
      el.style.background = colors[i % colors.length];
      el.style.left = (S * (.5 + rand(-.12, .12))).toFixed(1) + 'px';
      el.style.top = (S * (.24 + rand(-.07, .07))).toFixed(1) + 'px';
      fx.appendChild(el);

      const dx = rand(-.22, .98) * S;
      const up = -rand(.35, 1.0) * S;
      const fall = rand(.85, 1.45) * S;
      const spin = rand(260, 820) * (Math.random() < .5 ? -1 : 1);
      const anim = el.animate([
        { transform: 'translate(0,0) rotate(0deg) scale(.35)', opacity: 0 },
        { transform: `translate(${dx * .32}px, ${up}px) rotate(${spin * .3}deg) scale(1)`, opacity: 1, offset: .2 },
        { transform: `translate(${dx * .7}px, ${up * .82 - fall * .12}px) rotate(${spin * .65}deg) scale(1)`, opacity: 1, offset: .62 },
        { transform: `translate(${dx}px, ${up + fall}px) rotate(${spin}deg) scale(.9)`, opacity: 0 }
      ], { duration: rand(1400, 2200), delay: rand(0, 90), easing: 'cubic-bezier(.15,.6,.3,1)', fill: 'forwards' });
      anim.onfinish = () => el.remove();
    }
  }

  function say(text) {
    if (!text || !settings.bubble) return;
    const now = performance.now();
    if (now - lastBubbleAt < 700 && bubbleEl.classList.contains('show')) return;
    lastBubbleAt = now;
    bubbleEl.textContent = text;
    bubbleEl.classList.add('show');
    clearTimeout(bubbleTimer);
    bubbleTimer = window.setTimeout(() => bubbleEl.classList.remove('show'), 2600);
  }

  function hideBubble() {
    clearTimeout(bubbleTimer);
    bubbleEl.classList.remove('show');
  }

  function poke() {
    const now = performance.now();
    if (sleeping) wake();
    lastActivity = now;
    stage.classList.add('poked');
    clearTimeout(pokedTimer);
    pokedTimer = window.setTimeout(() => stage.classList.remove('poked'), 620);
    spawnHeart(Math.random() < .45 ? 3 : 2);
    if (!settings.reduce) {
      petBody.animate([
        { transform: 'scale(1,1)' },
        { transform: 'scale(1.07,.92)', offset: .3 },
        { transform: 'scale(.97,1.03)', offset: .65 },
        { transform: 'scale(1,1)' }
      ], { duration: 420, easing: 'ease-out' });
    }
  }

  /* ================================================================
     7. 眼神 / 姿态
     ================================================================ */
  function pointerGaze() {
    const rect = anchor.getBoundingClientRect();
    const S = settings.size;
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height * .3915789474;
    return {
      x: clamp((gaze.px - cx) / S * 115, -38, 38),
      y: clamp((gaze.py - cy) / S * 110, -26, 38)
    };
  }

  function gazeFor(state, now) {
    switch (state) {
      case 'thinking': return { x: 20 + 7 * Math.sin(now * .0012), y: -18 + 4 * Math.sin(now * .001 + 1), speed: .034 };
      case 'coding': return { x: 16 * Math.sin(now * .0017), y: 24 + 3 * Math.sin(now * .002), speed: .05 };
      case 'tool': return { x: 27 + 4 * Math.sin(now * .0014), y: -20 + 3 * Math.sin(now * .0011), speed: .04 };
      case 'ask': return { x: 8 * Math.sin(now * .0009), y: 4 * Math.sin(now * .0011), speed: .045 };
      case 'error': return { x: -10, y: 18, speed: .035 };
      case 'done': return { x: 0, y: -6, speed: .05 };
      case 'dispatch': return { x: 36, y: 0, speed: .06 };
      case 'message': return { x: 34, y: 6, speed: .06 };
      case 'waking': return { x: 0, y: -4, speed: .08 };
      case 'sleeping': return { x: 0, y: 0, speed: .05 };
      case 'daze': return { x: 0, y: 12, speed: .02 };
      case 'stretch': return { x: 0, y: -2, speed: .05 };
      case 'hop': return { x: 30 * Math.sin(now * .0042), y: 2, speed: .065 };
      case 'dragging': return { x: 0, y: -16, speed: .05 };
      default: return null;
    }
  }

  function poseFor(state, now) {
    let bob = 0, rot = 0, sx = 1, sy = 1;
    const t = now;
    switch (state) {
      case 'idle': {
        const b = Math.sin(t * .0021);
        sy = 1 + .018 * b;
        sx = 1 - .012 * b;
        bob = .009 * Math.sin(t * .0024);
        rot = 1.3 * Math.sin(t * .0012);
        break;
      }
      case 'thinking':
        sy = 1 + .016 * Math.sin(t * .0028);
        sx = 1 - .01 * Math.sin(t * .0028);
        bob = .012 * Math.sin(t * .0017);
        rot = -2 + 1.2 * Math.sin(t * .0013);
        break;
      case 'coding': {
        const beat = Math.abs(Math.sin(t * .0052));
        bob = -.02 * beat;
        sy = 1 - .03 * beat;
        sx = 1 + .022 * beat;
        break;
      }
      case 'tool':
        bob = .016 * Math.sin(t * .0026);
        sy = 1 + .012 * Math.sin(t * .0026);
        break;
      case 'ask': {
        const pulse = Math.abs(Math.sin(t * .0031));
        bob = -.018 * pulse;
        sy = 1 + .018 * Math.sin(t * .005);
        rot = 1.4 * Math.sin(t * .0014);
        break;
      }
      case 'error': {
        const age = now - visualSince;
        const shake = Math.exp(-age / 700) * Math.sin(age * .04);
        rot = -4 + 2.2 * shake + .5 * Math.sin(t * .018);
        sy = .985;
        break;
      }
      case 'done': {
        const p = clamp((now - visualSince) / DURATION.done, 0, 1);
        const hop = Math.abs(Math.sin(p * Math.PI * 2));
        bob = -.075 * hop;
        sy = 1 + .05 * (1 - hop) * Math.sin(p * Math.PI * 4);
        rot = 3 * Math.sin(p * Math.PI * 2);
        break;
      }
      case 'dispatch':
        rot = 4 + 2.5 * Math.sin(t * .011);
        bob = -.022 * Math.abs(Math.sin(t * .008));
        sy = 1 + .01 * Math.sin(t * .01);
        break;
      case 'message':
        rot = 3 * Math.sin(t * .004);
        bob = -.012 * Math.abs(Math.sin(t * .006));
        break;
      case 'sleeping':
        sy = 1 + .024 * Math.sin(t * .0012);
        sx = 1 - .014 * Math.sin(t * .0012);
        rot = -4 + .8 * Math.sin(t * .001);
        bob = .006 * Math.sin(t * .0012);
        break;
      case 'waking': {
        const age = now - visualSince;
        const decay = Math.exp(-age / 260);
        rot = 5 * Math.sin(age * .045) * decay + 2 * Math.sin(age * .02) * decay;
        bob = -.035 * Math.abs(Math.sin(age * .012)) * decay;
        sy = 1 + .03 * decay;
        sx = 1 - .02 * decay;
        break;
      }
      case 'daze':
        rot = -3;
        sy = .985;
        break;
      case 'stretch': {
        const p = clamp((now - visualSince) / DURATION.stretch, 0, 1);
        const stretch = Math.sin(p * Math.PI);
        sy = 1 + .11 * stretch;
        sx = 1 - .055 * stretch;
        bob = -.045 * stretch;
        rot = 2.4 * Math.sin(p * Math.PI * 2) * stretch;
        break;
      }
      case 'hop': {
        const p = clamp((now - visualSince) / DURATION.hop, 0, 1);
        const hop = Math.abs(Math.sin(p * Math.PI * 2));
        bob = -.07 * hop;
        rot = 3.4 * Math.sin(p * Math.PI * 4);
        sy = 1 + .02 * (1 - hop);
        break;
      }
      case 'dragging':
        sx = 1.06;
        sy = .93;
        rot = 2 * Math.sin(t * .004);
        break;
      default:
        break;
    }
    if (settings.reduce) { bob = 0; rot = 0; sx = 1; sy = 1; }
    return { bob: bob * settings.size, rot, sx, sy };
  }

  /* ================================================================
     8. 主循环
     ================================================================ */
  function setVisual(next, now) {
    if (next === visual) return;
    visual = next;
    visualSince = now;
    stage.dataset.state = next;
    paintLive(next);
  }

  function paintLive(state) {
    if (!liveText || !liveState) return;
    liveText.textContent = LABELS[state] || state;
    liveState.dataset.state = state;
    const dot = liveState.querySelector('i');
    if (dot) dot.style.background = LIVE_COLORS[state] || '#93A4B8';
  }

  function tick(now) {
    const dt = previousFrame ? Math.min(50, Math.max(0, now - previousFrame)) : 16.7;
    previousFrame = now;

    autoSleepCheck(now);

    if (base === 'error' && now - baseSetAt > 8000) setBase('idle');

    const pointerRecent = (now - gaze.lastPointer) < 2200;

    if (!settings.reduce && !sleeping && base === 'idle' && !transient && !mood && !dragging && !pointerRecent && now > nextMoodAt) {
      nextMoodAt = now + rand(6000, 12000);
      if (Math.random() < .72) {
        const name = pick(['daze', 'stretch', 'hop']);
        mood = { name, start: now, until: now + DURATION[name] };
      }
    }

    let next;
    if (dragging) {
      next = 'dragging';
    } else {
      if (transient && now >= transient.until) transient = null;
      if (mood && now >= mood.until) mood = null;
      if (transient) next = transient.name;
      else if (mood && base === 'idle' && !sleeping) next = mood.name;
      else if (sleeping) next = 'sleeping';
      else next = base;
    }
    setVisual(next, now);

    /* 眼神目标 */
    let tx = 0, ty = 0, speed = .05;
    if (visual === 'idle') {
      if (settings.reduce) {
        tx = 0; ty = 0; speed = .045;
      } else if (!pointerRecent && now > gaze.nextGaze) {
        gaze.index = (gaze.index + 1 + Math.floor(Math.random() * 8)) % POINTS.length;
        const point = POINTS[gaze.index];
        tx = point[0]; ty = point[1];
        gaze.speed = rand(.023, .045);
        speed = gaze.speed;
        gaze.nextGaze = now + rand(2000, 3600);
        if (Math.random() < .18) {
          tx = 0; ty = 0;
          gaze.nextGaze = now + rand(2600, 4200);
        }
      } else if (!pointerRecent) {
        tx = gaze.tx; ty = gaze.ty; speed = gaze.speed;
      }
    } else {
      const target = gazeFor(visual, now);
      if (target) { tx = target.x; ty = target.y; speed = target.speed; }
      if (settings.reduce) { tx = 0; ty = 0; speed = .05; }
    }
    if (pointerRecent && visual !== 'sleeping') {
      const pg = pointerGaze();
      tx = pg.x; ty = pg.y;
      speed = visual === 'ask' ? .075 : .055;
    }
    gaze.tx = tx; gaze.ty = ty;
    const smoothing = 1 - Math.pow(1 - clamp(speed, .01, .2), dt / 16.67);
    gaze.x += (tx - gaze.x) * smoothing;
    gaze.y += (ty - gaze.y) * smoothing;

    /* 眨眼 */
    const canBlink = !settings.reduce && !['sleeping', 'stretch', 'waking', 'done'].includes(visual);
    if (canBlink && now > gaze.nextBlink) {
      gaze.blinkStart = now;
      gaze.nextBlink = now + rand(2800, 6500);
    }
    let blinkAmount = 0;
    if (canBlink) blinkAmount = Math.max(0, 1 - Math.abs(now - gaze.blinkStart - 140) / 140);

    /* 眼睑 */
    let eyeX = 1, eyeY = 1;
    switch (visual) {
      case 'thinking': eyeY = .94; break;
      case 'coding': eyeY = .82; break;
      case 'tool': eyeY = .88; break;
      case 'ask': eyeX = 1.1; eyeY = 1.1; break;
      case 'error': eyeX = .98; eyeY = .68; break;
      case 'done': eyeY = 1; break;
      case 'dispatch': eyeX = 1.02; eyeY = .96; break;
      case 'message': eyeY = .96; break;
      case 'waking': eyeX = 1.14; eyeY = 1.18; break;
      case 'sleeping': eyeY = 1; break;
      case 'daze': eyeY = .55; break;
      case 'stretch': eyeY = 1; break;
      case 'dragging': eyeX = 1.02; eyeY = .9; break;
      default: break;
    }
    if (canBlink && blinkAmount > 0) eyeY *= 1 - .94 * blinkAmount;

    eyesGroup.setAttribute(
      'transform',
      'translate(' + gaze.x.toFixed(2) + ' ' + gaze.y.toFixed(2) + ') ' +
      'translate(' + EYE_CENTER.x + ' ' + EYE_CENTER.y + ') ' +
      'scale(' + eyeX.toFixed(3) + ' ' + eyeY.toFixed(3) + ') ' +
      'translate(' + (-EYE_CENTER.x) + ' ' + (-EYE_CENTER.y) + ')'
    );

    const pose = poseFor(visual, now);
    sprite.style.transform = 'translate3d(0,' + pose.bob.toFixed(2) + 'px,0) rotate(' +
      pose.rot.toFixed(2) + 'deg) scale(' + pose.sx.toFixed(3) + ',' + pose.sy.toFixed(3) + ')';

    requestAnimationFrame(tick);
  }

  /* ================================================================
     9. 尺寸 / 位置 / 设置
     ================================================================ */
  function stageDims() {
    const S = settings.size;
    return { w: S * 2.5, h: S * 2.3 };
  }

  function defaultPosition() {
    const dims = stageDims();
    const margin = innerWidth <= 720 ? 12 : 20;
    return {
      x: Math.max(0, innerWidth - dims.w - margin),
      y: Math.max(0, innerHeight - dims.h - (innerWidth <= 720 ? 16 : 46))
    };
  }

  function hasSavedPosition() {
    return Number.isFinite(settings.x) && Number.isFinite(settings.y);
  }

  function applyPosition() {
    stage.style.left = stageLeft + 'px';
    stage.style.top = stageTop + 'px';
  }

  function clampPosition() {
    const dims = stageDims();
    stageLeft = clamp(stageLeft, 0, Math.max(0, innerWidth - dims.w));
    stageTop = clamp(stageTop, 0, Math.max(0, innerHeight - dims.h));
  }

  function applySize() {
    root.style.setProperty('--s', settings.size + 'px');
    const sizeRange = $('#sizeRange');
    if (sizeRange) sizeRange.value = String(settings.size);
    const sizeOut = $('#sizeOut');
    if (sizeOut) sizeOut.textContent = String(settings.size);
    layoutMinis();
    reportHitsSoon();
  }

  function setSize(nextSize) {
    const size = clamp(Math.round(Number(nextSize) / 4) * 4, 48, 72);
    if (!Number.isFinite(size) || size === settings.size) return;
    const old = settings.size;
    if (!HOSTED_MODE) {
      const cx = stageLeft + .62 * old;
      const cy = stageTop + 1.32 * old;
      settings.size = size;
      stageLeft = cx - .62 * size;
      stageTop = cy - 1.32 * size;
      applySize();
      clampPosition();
      applyPosition();
      settings.x = stageLeft;
      settings.y = stageTop;
    } else {
      settings.size = size;
      applySize();
    }
    persistSettings();
    syncUi();
    updateCtxMenu();
    reportHitsSoon();
    if (SHELL_MODE && bridge && typeof bridge.setSize === 'function') bridge.setSize(size);
    else if (WEB_EMBED) postWebHost({ type: 'xiaolan:web-size', size });
  }

  function persistSettings() {
    const data = Object.assign(readStore(), {
      size: settings.size,
      bubble: settings.bubble,
      reduceMotion: reduceOverride,
      sleepAfter: settings.sleepAfter
    });
    if (!HOSTED_MODE) {
      const hasPos = hasSavedPosition();
      data.x = hasPos ? settings.x : null;
      data.y = hasPos ? settings.y : null;
    }
    try { localStorage.setItem(STORE_KEY, JSON.stringify(data)); } catch (_) {}
  }

  function resetPosition() {
    if (SHELL_MODE) return;
    if (WEB_EMBED) {
      postWebHost({ type: 'xiaolan:web-reset-position' });
      closeCtxMenu();
      return;
    }
    const pos = defaultPosition();
    stageLeft = pos.x;
    stageTop = pos.y;
    settings.x = null;
    settings.y = null;
    applyPosition();
    persistSettings();
    closeCtxMenu();
  }

  function resetAll() {
    settings = defaultSettings();
    reduceOverride = null;
    if (HOSTED_MODE) {
      const fromShell = Number(params.get('size'));
      if (Number.isFinite(fromShell) && fromShell > 0) settings.size = clamp(Math.round(fromShell / 4) * 4, 48, 72);
    }
    base = 'idle';
    baseSetAt = performance.now();
    transient = null;
    mood = null;
    sleeping = false;
    dragging = false;
    dragSession = null;
    minis.forEach((mini) => { if (mini.el) mini.el.remove(); });
    minis.length = 0;
    miniSeq = 0;
    miniExtras = 0;
    messageIndex = 0;
    applySize();
    if (!HOSTED_MODE) {
      const pos = defaultPosition();
      stageLeft = pos.x;
      stageTop = pos.y;
      settings.x = null;
      settings.y = null;
      applyPosition();
    }
    hideBubble();
    stage.classList.remove('poked');
    clearTimeout(pokedTimer);
    gaze.x = 0; gaze.y = 0; gaze.tx = 0; gaze.ty = 0;
    gaze.nextGaze = performance.now() + 500;
    lastActivity = performance.now();
    nextMoodAt = lastActivity + rand(6000, 12000);
    persistSettings();
    syncUi();
    updateCtxMenu();
    closeCtxMenu();
    reportHitsSoon();
  }

  /* ================================================================
     10. 面板 / 菜单同步
     ================================================================ */
  function updateBaseButtons() {
    $$('.state-btn').forEach((btn) => btn.classList.toggle('active', btn.dataset.base === base));
  }

  function updateSleepButton() {
    const eventSleep = $('#eventSleep');
    if (eventSleep) eventSleep.textContent = sleeping ? '叫醒' : '睡一会';
    const ctxSleep = $('#ctxSleep');
    if (ctxSleep) ctxSleep.textContent = sleeping ? '叫醒' : '睡一会';
  }

  function updateCtxMenu() {
    const ctxBubble = $('#ctxBubble');
    if (ctxBubble) ctxBubble.textContent = '气泡：' + (settings.bubble ? '开' : '关');
    const ctxReduce = $('#ctxReduce');
    if (ctxReduce) ctxReduce.textContent = '减少动态：' + (settings.reduce ? '开' : '关');
    updateSleepButton();
    $$('#ctxMenu [data-size]').forEach((btn) => btn.classList.toggle('active', Number(btn.dataset.size) === settings.size));
  }

  function syncUi() {
    root.dataset.reduce = settings.reduce ? 'on' : 'off';
    const bubbleToggle = $('#bubbleToggle');
    if (bubbleToggle) bubbleToggle.checked = settings.bubble;
    const reduceToggle = $('#reduceToggle');
    if (reduceToggle) reduceToggle.checked = settings.reduce;
    const sleepSelect = $('#sleepSelect');
    if (sleepSelect) sleepSelect.value = String(settings.sleepAfter);
    updateBaseButtons();
    updateCtxMenu();
    paintLive(visual);
    if (!settings.bubble) hideBubble();
    reportHitsSoon();
  }

  function openCtxMenu(x, y) {
    ctxMenu.hidden = false;
    ctxMenu.style.left = '0px';
    ctxMenu.style.top = '0px';
    const rect = ctxMenu.getBoundingClientRect();
    ctxMenu.style.left = clamp(x, 8, Math.max(8, innerWidth - rect.width - 8)) + 'px';
    ctxMenu.style.top = clamp(y, 8, Math.max(8, innerHeight - rect.height - 8)) + 'px';
    updateCtxMenu();
  }

  function closeCtxMenu() {
    ctxMenu.hidden = true;
  }

  /* ================================================================
     11. 交互
     ================================================================ */
  function onGlobalPointerMove(e) {
    const now = performance.now();
    gaze.lastPointer = now;
    gaze.px = e.clientX;
    gaze.py = e.clientY;
    gaze.nextGaze = now + 2600;
    const overPet = e.target === sprite || sprite.contains(e.target);
    if (overPet || (dragSession && dragSession.pointerId === e.pointerId)) {
      lastActivity = now;
      if (sleeping) wake();
    }
  }

  function onPetPointerDown(e) {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    if (dragSession) endDrag(null, true);
    const now = performance.now();
    lastActivity = now;
    if (sleeping) wake();
    closeCtxMenu();
    try { sprite.setPointerCapture(e.pointerId); } catch (_) {}
    dragSession = {
      pointerId: e.pointerId, x: e.clientX, y: e.clientY,
      left: stageLeft, top: stageTop, moved: false
    };
    if (WEB_EMBED) {
      dragSession.screenX = e.screenX;
      dragSession.screenY = e.screenY;
    }
    if (SHELL_MODE && bridge && typeof bridge.dragStart === 'function') bridge.dragStart();
    try { stage.focus({ preventScroll: true }); } catch (_) {}
  }

  function onPetPointerMove(e) {
    if (!dragSession || e.pointerId !== dragSession.pointerId) return;
    const dx = e.clientX - dragSession.x;
    const dy = e.clientY - dragSession.y;
    if (!dragSession.moved && Math.hypot(dx, dy) > 4) {
      dragSession.moved = true;
      dragging = true;
      mood = null;
    }
    if (dragSession.moved) {
      if (SHELL_MODE && bridge && typeof bridge.dragMove === 'function') {
        bridge.dragMove();
      } else if (WEB_EMBED) {
        const stepX = e.screenX - dragSession.screenX;
        const stepY = e.screenY - dragSession.screenY;
        dragSession.screenX = e.screenX;
        dragSession.screenY = e.screenY;
        if (stepX || stepY) postWebHost({ type: 'xiaolan:web-drag', dx: stepX, dy: stepY });
      } else {
        stageLeft = dragSession.left + dx;
        stageTop = dragSession.top + dy;
        applyPosition();
      }
      lastActivity = performance.now();
    }
  }

  function endDrag(e, cancelled) {
    if (!dragSession) return;
    if (e && e.pointerId !== undefined && e.pointerId !== dragSession.pointerId) return;
    const moved = dragSession.moved;
    const pointerId = dragSession.pointerId;
    dragSession = null;
    dragging = false;
    if (moved) {
      if (SHELL_MODE && bridge && typeof bridge.dragEnd === 'function') {
        bridge.dragEnd();
      } else if (WEB_EMBED) {
        postWebHost({ type: 'xiaolan:web-drag-end' });
        if (!settings.reduce) {
          petBody.animate([
            { transform: 'scale(1.04,.95)' },
            { transform: 'scale(.98,1.03)' },
            { transform: 'scale(1,1)' }
          ], { duration: 380, easing: 'ease-out' });
        }
      } else {
        clampPosition();
        applyPosition();
        settings.x = stageLeft;
        settings.y = stageTop;
        persistSettings();
        if (!settings.reduce) {
          petBody.animate([
            { transform: 'scale(1.04,.95)' },
            { transform: 'scale(.98,1.03)' },
            { transform: 'scale(1,1)' }
          ], { duration: 380, easing: 'ease-out' });
        }
      }
    }
    try { sprite.releasePointerCapture(pointerId); } catch (_) {}
    if (!moved && !cancelled) poke();
  }

  function onContextMenu(e) {
    e.preventDefault();
    if (SHELL_MODE && bridge && typeof bridge.openMenu === 'function') {
      bridge.openMenu();
      return;
    }
    openCtxMenu(e.clientX, e.clientY);
  }

  function onStageKeyDown(e) {
    const now = performance.now();
    if (e.key.startsWith('Arrow')) {
      if (HOSTED_MODE) return;
      e.preventDefault();
      if (sleeping) wake();
      const step = 12;
      if (e.key === 'ArrowLeft') stageLeft -= step;
      if (e.key === 'ArrowRight') stageLeft += step;
      if (e.key === 'ArrowUp') stageTop -= step;
      if (e.key === 'ArrowDown') stageTop += step;
      clampPosition();
      applyPosition();
      settings.x = stageLeft;
      settings.y = stageTop;
      persistSettings();
      lastActivity = now;
    } else if (e.key === '+' || e.key === '=') {
      e.preventDefault();
      setSize(settings.size + 8);
    } else if (e.key === '-' || e.key === '_') {
      e.preventDefault();
      setSize(settings.size - 8);
    } else if (e.key === ' ') {
      e.preventDefault();
      poke();
    } else if (e.key === 's' || e.key === 'S') {
      e.preventDefault();
      forceSleep();
    } else if (e.key === 'r' || e.key === 'R') {
      e.preventDefault();
      resetPosition();
    }
  }

  function onCtxClick(e) {
    const btn = e.target.closest('button');
    if (!btn) return;
    if (btn.dataset.size) {
      setSize(Number(btn.dataset.size));
      closeCtxMenu();
      return;
    }
    switch (btn.id) {
      case 'ctxBubble':
        settings.bubble = !settings.bubble;
        if (!settings.bubble) hideBubble();
        persistSettings();
        syncUi();
        break;
      case 'ctxReduce':
        settings.reduce = !settings.reduce;
        reduceOverride = settings.reduce;
        persistSettings();
        syncUi();
        break;
      case 'ctxSleep':
        forceSleep();
        break;
      case 'ctxReset':
        resetPosition();
        break;
      default:
        break;
    }
    closeCtxMenu();
  }

  function onResize() {
    if (HOSTED_MODE) return;
    if (hasSavedPosition()) {
      clampPosition();
    } else {
      const pos = defaultPosition();
      stageLeft = pos.x;
      stageTop = pos.y;
    }
    applyPosition();
  }

  function updateClock() {
    const d = new Date();
    const hh = String(d.getHours()).padStart(2, '0');
    const mm = String(d.getMinutes()).padStart(2, '0');
    const clock = $('#clock');
    if (clock) clock.textContent = hh + ':' + mm;
  }

  /* ================================================================
     12. 宿主窗口桥接（Tauri / 原生壳）
     ================================================================ */
  function reportHits() {
    if (!SHELL_MODE || !bridge || typeof bridge.reportHit !== 'function') return;
    const rect = anchor.getBoundingClientRect();
    const hits = [{ x: rect.left, y: rect.top, w: rect.width, h: rect.height }];
    const json = JSON.stringify(hits);
    if (json === lastHitsJson) return;
    lastHitsJson = json;
    bridge.reportHit(hits);
  }

  function reportHitsSoon() {
    if (!SHELL_MODE) return;
    window.setTimeout(reportHits, 30);
  }

  function wireShell() {
    if (!bridge) return;
    if (typeof bridge.onCommand === 'function') {
      bridge.onCommand(applyCommand);
    }
    if (typeof bridge.ready === 'function') bridge.ready();
    window.setInterval(reportHits, 220);
  }

  function syncMinis(count) {
    const target = clamp(Math.round(Number(count) || 0), 0, 99);
    while (minis.length + miniExtras < target) {
      const before = minis.length + miniExtras;
      addMini({ animate: false });
      if (minis.length + miniExtras === before) break;
    }
    while (minis.length + miniExtras > target) {
      if (miniExtras > 0) {
        miniExtras -= 1;
        layoutMinis();
      } else {
        const mini = minis.pop();
        if (mini && mini.el) mini.el.remove();
      }
    }
    layoutMinis();
    reportHitsSoon();
  }

  /* 宿主（同页 Web、iframe 父页面、Tauri eval/事件适配）统一走这里 */
  function applyCommand(cmd) {
    if (!cmd || !cmd.type) return false;
    if (cmd.type === 'state') {
      if (cmd.value === 'done') celebrate();
      else if (cmd.value === 'dispatch') dispatch();
      else if (cmd.value === 'message') message();
      else if (cmd.value === 'finishMini') finishMini();
      else if (cmd.value === 'sleep') sleepNow();
      else if (cmd.value === 'wake') wake();
      else setBase(cmd.value);
      return true;
    }
    if (cmd.type === 'size') {
      const size = Number(cmd.value);
      if (!Number.isFinite(size)) return false;
      setSize(size);
      return true;
    }
    if (cmd.type === 'minis') {
      syncMinis(cmd.value);
      return true;
    }
    if (cmd.type === 'settings') {
      const next = cmd.value && typeof cmd.value === 'object' ? cmd.value : {};
      if (typeof next.bubble === 'boolean') {
        settings.bubble = next.bubble;
        if (!settings.bubble) hideBubble();
      }
      if (Object.prototype.hasOwnProperty.call(next, 'reduceMotion')) {
        reduceOverride = next.reduceMotion === null ? null : !!next.reduceMotion;
        settings.reduce = reduceOverride === null ? reduceQuery.matches : reduceOverride;
      }
      const sleepAfter = Number(next.sleepAfter);
      if ([0, 60000, 180000, 300000].includes(sleepAfter)) settings.sleepAfter = sleepAfter;
      const nextSize = Number(next.size);
      if (Number.isFinite(nextSize) && nextSize !== settings.size) setSize(nextSize);
      else { applySize(); persistSettings(); }
      syncUi();
      updateCtxMenu();
      reportHitsSoon();
      return true;
    }
    return false;
  }

  window.addEventListener('xiaolan:command', (event) => {
    if (event && event.detail) applyCommand(event.detail);
  });

  /* 同一命令可能同时走 BroadcastChannel 和 postMessage，按 id 短期去重 */
  const seenRemote = new Map();
  function receiveRemote(data) {
    if (!data || data.type !== 'xiaolan:command') return;
    if (data.id) {
      if (seenRemote.has(data.id)) return;
      seenRemote.set(data.id, performance.now());
      if (seenRemote.size > 200) {
        const cutoff = performance.now() - 10000;
        for (const [key, stamp] of seenRemote) {
          if (stamp < cutoff) seenRemote.delete(key);
        }
        if (seenRemote.size > 200) seenRemote.delete(seenRemote.keys().next().value);
      }
    }
    applyCommand(data.command);
  }

  window.addEventListener('message', (event) => {
    if (!event) return;
    if (event.source !== window.parent && event.source !== window.opener) return;
    if (!isTrustedMessageOrigin(event.origin)) return;
    const data = event.data;
    if (!data || data.type !== 'xiaolan:command') return;
    receiveRemote(data);
  });

  /* 同源窗口间：主页面/宿主页广播命令，独立小窗无需各自连后端 */
  let petChannel = null;
  try {
    if ('BroadcastChannel' in window) petChannel = new BroadcastChannel('xiaolan-pet');
  } catch (_) { /* file:// 等环境不支持时退回 window.postMessage */ }
  if (petChannel) {
    petChannel.addEventListener('message', (event) => {
      const data = event.data;
      if (data && data.type === 'xiaolan:command') receiveRemote(data);
    });
  }

  function postCommand(cmd) {
    if (!applyCommand(cmd)) return;
    const message = {
      type: 'xiaolan:command',
      command: cmd,
      id: Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
    };
    try {
      if (petChannel) petChannel.postMessage(message);
    } catch (_) {}
  }

  /* ================================================================
     13. 初始化
     ================================================================ */
  function buildKeyboard() {
    const host = $('#keys');
    if (!host) return;
    const ns = 'http://www.w3.org/2000/svg';
    const rows = [
      { y: 13, n: 10, x: 12, w: 14.5, gap: 2.6 },
      { y: 28, n: 9, x: 18, w: 15.5, gap: 2.6 },
      { y: 43, n: 7, x: 20, w: 18, gap: 3 }
    ];
    rows.forEach((row) => {
      for (let i = 0; i < row.n; i++) {
        const rect = document.createElementNS(ns, 'rect');
        rect.setAttribute('class', 'k');
        rect.setAttribute('x', (row.x + i * (row.w + row.gap)).toFixed(2));
        rect.setAttribute('y', row.y);
        rect.setAttribute('width', row.w);
        rect.setAttribute('height', 10.5);
        rect.setAttribute('rx', 3);
        rect.setAttribute('fill', '#EAF3FF');
        rect.style.animationDelay = (-rand(0, 2)).toFixed(2) + 's';
        host.appendChild(rect);
      }
    });
    const space = document.createElementNS(ns, 'rect');
    space.setAttribute('class', 'k');
    space.setAttribute('x', 52);
    space.setAttribute('y', 56.5);
    space.setAttribute('width', 96);
    space.setAttribute('height', 6.5);
    space.setAttribute('rx', 3);
    space.setAttribute('fill', '#EAF3FF');
    host.appendChild(space);
  }

  function wireUi() {
    sprite.addEventListener('pointerdown', onPetPointerDown);
    sprite.addEventListener('pointermove', onPetPointerMove);
    sprite.addEventListener('pointerup', (e) => endDrag(e, false));
    sprite.addEventListener('pointercancel', (e) => endDrag(e, true));
    sprite.addEventListener('lostpointercapture', (e) => endDrag(e, true));
    window.addEventListener('pointerup', (e) => endDrag(e, false));
    window.addEventListener('pointercancel', (e) => endDrag(e, true));
    window.addEventListener('blur', () => endDrag(null, true));
    window.addEventListener('pointermove', onGlobalPointerMove, { passive: true });
    window.addEventListener('resize', onResize);
    stage.addEventListener('contextmenu', onContextMenu);
    stage.addEventListener('keydown', onStageKeyDown);
    stage.addEventListener('pointerdown', () => closeCtxMenu());
    ctxMenu.addEventListener('click', onCtxClick);
    window.addEventListener('pointerdown', (e) => {
      if (!ctxMenu.hidden && !ctxMenu.contains(e.target)) closeCtxMenu();
    }, true);
    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeCtxMenu();
    });
  }

  function init() {
    document.documentElement.classList.add('shell');
    document.body.classList.add('shell');
    buildKeyboard();

    if (!HOSTED_MODE) {
      if (hasSavedPosition()) {
        stageLeft = settings.x;
        stageTop = settings.y;
      } else {
        const pos = defaultPosition();
        stageLeft = pos.x;
        stageTop = pos.y;
      }
      clampPosition();
      applyPosition();
    }

    applySize();
    syncUi();
    paintLive(visual);
    updateClock();
    window.setInterval(updateClock, 20000);
    wireUi();
    if (SHELL_MODE) wireShell();
    if (petChannel) {
      try { petChannel.postMessage({ type: 'xiaolan:hello' }); } catch (_) {}
    }

    requestAnimationFrame(tick);
  }

  window.xiaolanPet = {
    setBase, dispatch, message, finishMini, celebrate, forceSleep, wake, poke,
    setSize, resetAll, resetPosition, triggerMood,
    command: applyCommand,
    get state() {
      return {
        base, visual, sleeping,
        transient: transient ? transient.name : null,
        mood: mood ? mood.name : null,
        minis: minis.length, extras: miniExtras, size: settings.size,
        dragging
      };
    },
    get settings() { return settings; }
  };

  init();
})();
