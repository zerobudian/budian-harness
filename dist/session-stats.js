/*
 * 对话统计面板（右下详情 / 检查器）
 *
 * 用法（由 app.js 接线，本文件不依赖 app.js 的私有变量）：
 *   BudianSessionStats.mount(container, sessionId, fetchJson)
 *
 * - container: DOM 元素或选择器字符串
 * - sessionId: 后端会话 id
 * - fetchJson: 可选；接受 (url) => Promise<JSON | Response | {ok,data}>
 *              省略时使用原生 fetch。
 *
 * 返回 { element, refresh, close }；关闭按钮会移除卡片并派发
 * `budian:session-stats-close` 事件（bubbles）。
 */
(function (global) {
  'use strict';

  var API_PREFIX = '/api/sessions/';

  function resolveElement(container) {
    if (typeof container === 'string') return document.querySelector(container);
    return container || null;
  }

  function formatNumber(value, digits) {
    var number = Number(value);
    if (!isFinite(number)) return '0';
    var fixed = number.toFixed(digits);
    return fixed.replace(/\.0+$|(\.\d*[1-9])0+$/, '$1');
  }

  function formatTokens(value) {
    var number = Math.max(0, Math.round(Number(value) || 0));
    var units = [[1e9, 'B'], [1e6, 'M'], [1e3, 'K']];
    for (var i = 0; i < units.length; i += 1) {
      var divisor = units[i][0];
      var suffix = units[i][1];
      if (number < divisor) continue;
      var scaled = Math.round((number / divisor) * 100) / 100;
      if (scaled >= 1000 && i > 0) {
        divisor = units[i - 1][0];
        suffix = units[i - 1][1];
        scaled = Math.round((number / divisor) * 100) / 100;
      }
      return formatNumber(scaled, 2) + suffix;
    }
    return String(number);
  }

  function formatDuration(value) {
    var milliseconds = Math.max(0, Number(value) || 0);
    var totalSeconds = Math.floor(milliseconds / 1000);
    var hours = Math.floor(totalSeconds / 3600);
    var minutes = Math.floor((totalSeconds % 3600) / 60);
    var seconds = totalSeconds % 60;
    function pad(n) { return n < 10 ? '0' + n : String(n); }
    if (hours > 0) return hours + ':' + pad(minutes) + ':' + pad(seconds);
    return minutes + ':' + pad(seconds);
  }

  // Backend percent is a 0..1 fraction (same as context.updated); tolerate a
  // legacy 0..100 value without ever overflowing the bar.
  function percentOf(value) {
    var number = Number(value);
    if (!isFinite(number) || number <= 0) return 0;
    if (number <= 1) number *= 100;
    return Math.min(100, Math.max(0, Math.round(number)));
  }

  function rateText(value) {
    var number = Number(value);
    if (!isFinite(number) || number <= 0) return '0';
    return formatNumber(Math.round(number * 100) / 100, 2);
  }

  function defaultFetchJson(url) {
    return fetch(url, { headers: { Accept: 'application/json' } }).then(function (response) {
      if (!response.ok) {
        var error = new Error('HTTP ' + response.status);
        error.status = response.status;
        throw error;
      }
      return response.json();
    });
  }

  // Accept native JSON, a Response, or the bridge's {ok,status,data} envelope.
  function normalizePayload(raw) {
    if (raw && typeof raw.json === 'function' && typeof raw.ok === 'boolean') {
      if (!raw.ok) {
        var error = new Error('HTTP ' + raw.status);
        error.status = raw.status;
        throw error;
      }
      return raw.json();
    }
    if (raw && raw.ok === false && (raw.status || raw.error)) {
      var failure = new Error(String(raw.detail || raw.error || ('HTTP ' + raw.status)));
      failure.status = raw.status;
      throw failure;
    }
    if (raw && raw.ok === true && raw.data && typeof raw.data === 'object') return raw.data;
    return raw;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function shellMarkup() {
    return [
      '<header class="session-stats-head">',
      '  <span class="session-stats-title">统计</span>',
      '  <span class="session-stats-model" data-stat="model"></span>',
      '  <button type="button" class="session-stats-close" aria-label="关闭统计" title="关闭统计">×</button>',
      '</header>',
      '<div class="session-stats-main">',
      '  <div class="session-stats-cell"><span class="session-stats-value" data-stat="duration">—</span><span class="session-stats-label">用时</span></div>',
      '  <div class="session-stats-cell"><span class="session-stats-value" data-stat="steps">—</span><span class="session-stats-label">步骤</span></div>',
      '  <div class="session-stats-cell"><span class="session-stats-value" data-stat="files">—</span><span class="session-stats-label">改动文件</span></div>',
      '</div>',
      '<div class="session-stats-detail">',
      '  <span>总 <strong data-stat="total">—</strong></span>',
      '  <span>输入 <strong data-stat="input">—</strong></span>',
      '  <span>输出 <strong data-stat="output">—</strong></span>',
      '  <span>思考 <strong data-stat="reasoning">—</strong></span>',
      '  <span>缓存 <strong data-stat="cached">—</strong></span>',
      '</div>',
      '<div class="session-stats-context">',
      '  <div class="session-stats-context-head">',
      '    <span class="session-stats-context-label">上下文</span>',
      '    <span class="session-stats-context-numbers"><strong data-stat="percent">0%</strong><span data-stat="context">0 / —</span></span>',
      '  </div>',
      '  <div class="session-stats-bar" role="progressbar" aria-label="上下文用量" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><span data-stat="bar"></span></div>',
      '</div>',
      '<footer class="session-stats-foot">',
      '  <span>tokens/秒 <strong data-stat="rate">—</strong></span>',
      '  <span>命中 <strong data-stat="hit">0%</strong></span>',
      '  <span>轮次 <strong data-stat="runs">0</strong></span>',
      '  <span>压缩 <strong data-stat="compactions">0</strong></span>',
      '</footer>',
      '<div class="session-stats-status" data-stat="status" hidden></div>'
    ].join('');
  }

  function statsUrl(sessionId) {
    return API_PREFIX + encodeURIComponent(String(sessionId)) + '/stats';
  }

  function mount(container, sessionId, fetchJson, options) {
    var host = resolveElement(container);
    if (!host) throw new Error('BudianSessionStats.mount: container not found');
    if (sessionId === undefined || sessionId === null || sessionId === '') {
      throw new Error('BudianSessionStats.mount: sessionId is required');
    }

    var request = typeof fetchJson === 'function' ? fetchJson : defaultFetchJson;
    var opts = options && typeof options === 'object' ? options : {};
    var card = el('section', 'session-stats-card' + (opts.variant === 'floating' ? ' is-floating' : ''));
    card.setAttribute('role', 'region');
    card.setAttribute('aria-label', '对话统计');
    card.setAttribute('aria-busy', 'true');
    card.innerHTML = shellMarkup();

    var slots = {};
    Array.prototype.forEach.call(card.querySelectorAll('[data-stat]'), function (node) {
      slots[node.getAttribute('data-stat')] = node;
    });

    var status = slots.status;
    var closed = false;
    var disposed = false;

    function setStatus(message) {
      if (!status) return;
      status.hidden = !message;
      status.textContent = message || '';
    }

    function setText(name, value) {
      if (slots[name]) slots[name].textContent = String(value);
    }

    function render(stats) {
      if (closed || disposed) return;
      var data = stats && typeof stats === 'object' ? stats : {};
      var context = data.context && typeof data.context === 'object' ? data.context : {};
      var used = Number(context.used_tokens) || 0;
      var limit = Number(context.limit) || 0;
      var percent = percentOf(context.percent);
      var input = Number(data.input_tokens) || 0;
      var output = Number(data.output_tokens) || 0;
      var total = Number(data.total_tokens);
      if (!isFinite(total) || total <= 0) total = input + output;
      var hit = percentOf(data.cache_hit_rate);

      setText('duration', formatDuration(data.duration_ms));
      setText('steps', Math.max(0, Math.round(Number(data.steps) || 0)));
      setText('files', Math.max(0, Math.round(Number(data.files_changed) || 0)));
      setText('files', Math.max(0, Math.round(Number(data.files_changed) || 0)));
      setText('rate', rateText(data.tokens_per_second));
      setText('percent', percent + '%');
      setText('context', formatTokens(used) + ' / ' + (limit > 0 ? formatTokens(limit) : '—'));
      setText('total', formatTokens(total));
      setText('input', formatTokens(input));
      setText('output', formatTokens(output));
      setText('reasoning', formatTokens(Number(data.reasoning_tokens) || 0));
      setText('hit', hit + '%');
      setText('cached', formatTokens(Number(data.cached_tokens) || 0));
      setText('runs', Math.max(0, Math.round(Number(data.runs) || 0)));
      setText('compactions', Math.max(0, Math.round(Number(data.compactions) || 0)));
      var threshold = percentOf(data.compact_threshold);
      setText('threshold', (threshold > 0 ? threshold : 85) + '%');
      if (slots.model) {
        var modelName = String(data.model || '');
        slots.model.textContent = modelName ? modelName.replace(/^.*\//, '') : '';
        slots.model.title = modelName;
      }
      if (slots.total) slots.total.title = total.toLocaleString() + ' tokens';

      if (slots.bar) slots.bar.style.width = percent + '%';
      var bar = card.querySelector('.session-stats-bar');
      if (bar) bar.setAttribute('aria-valuenow', String(percent));
      setStatus('');
      card.setAttribute('aria-busy', 'false');
    }

    function renderError(error) {
      if (closed || disposed) return;
      card.setAttribute('aria-busy', 'false');
      setStatus('统计读取失败' + (error && error.message ? '：' + error.message : ''));
    }

    function load() {
      if (closed || disposed) return Promise.resolve(null);
      card.setAttribute('aria-busy', 'true');
      setStatus('读取统计中…');
      return Promise.resolve()
        .then(function () { return request(statsUrl(sessionId)); })
        .then(normalizePayload)
        .then(function (payload) {
          render(payload);
          return payload;
        })
        .catch(function (error) {
          renderError(error);
          return null;
        });
    }

    function close() {
      if (closed) return;
      closed = true;
      if (card.parentNode) card.parentNode.removeChild(card);
      host.dispatchEvent(new CustomEvent('budian:session-stats-close', {
        bubbles: true,
        detail: { sessionId: sessionId }
      }));
    }

    function destroy() {
      disposed = true;
      if (card.parentNode) card.parentNode.removeChild(card);
    }

    card.querySelector('.session-stats-close').addEventListener('click', close);
    host.innerHTML = '';
    host.appendChild(card);
    load();

    return { element: card, refresh: load, close: close, destroy: destroy };
  }

  global.BudianSessionStats = {
    mount: mount,
    formatTokens: formatTokens,
    formatDuration: formatDuration
  };
})(typeof window !== 'undefined' ? window : this);
