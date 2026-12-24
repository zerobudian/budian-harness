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

  // i18n：面板文案走全局 t()；i18n.js 先于本文件加载，词典与其他脚本共享。
  // 注意：'输出'/'思考' 等基础词条由后续 app.js 注册，此处不重复占用先到键。
  if (typeof global.i18nRegister === 'function') global.i18nRegister({
    '统计':'Stats','关闭统计':'Close stats','用时':'Duration','步骤':'Steps','改动文件':'Files changed',
    '总':'Total','输入':'Input','缓存':'Cached','上下文':'Context','上下文用量':'Context usage',
    'tokens/秒':'tokens/s','命中':'Cache hit','轮次':'Runs','压缩':'Compactions',
    '对话统计':'Conversation stats','统计读取失败':'Failed to load stats',
    '统计读取失败：{detail}':'Failed to load stats: {detail}','读取统计中…':'Loading stats…'
  });

  function tr(text, params) {
    return typeof global.t === 'function' ? global.t(text, params) : text;
  }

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
      '  <span class="session-stats-title">' + tr('统计') + '</span>',
      '  <span class="session-stats-model" data-stat="model"></span>',
      '  <button type="button" class="session-stats-close" aria-label="' + tr('关闭统计') + '" title="' + tr('关闭统计') + '">×</button>',
      '</header>',
      '<div class="session-stats-main">',
      '  <div class="session-stats-cell"><span class="session-stats-value" data-stat="duration">—</span><span class="session-stats-label">' + tr('用时') + '</span></div>',
      '  <div class="session-stats-cell"><span class="session-stats-value" data-stat="steps">—</span><span class="session-stats-label">' + tr('步骤') + '</span></div>',
      '  <div class="session-stats-cell"><span class="session-stats-value" data-stat="files">—</span><span class="session-stats-label">' + tr('改动文件') + '</span></div>',
      '</div>',
      '<div class="session-stats-detail">',
      '  <span>' + tr('总') + ' <strong data-stat="total">—</strong></span>',
      '  <span>' + tr('输入') + ' <strong data-stat="input">—</strong></span>',
      '  <span>' + tr('输出') + ' <strong data-stat="output">—</strong></span>',
      '  <span>' + tr('思考') + ' <strong data-stat="reasoning">—</strong></span>',
      '  <span>' + tr('缓存') + ' <strong data-stat="cached">—</strong></span>',
      '</div>',
      '<div class="session-stats-context">',
      '  <div class="session-stats-context-head">',
      '    <span class="session-stats-context-label">' + tr('上下文') + '</span>',
      '    <span class="session-stats-context-numbers"><strong data-stat="percent">0%</strong><span data-stat="context">0 / —</span></span>',
      '  </div>',
      '  <div class="session-stats-bar" role="progressbar" aria-label="' + tr('上下文用量') + '" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><span data-stat="bar"></span></div>',
      '</div>',
      '<footer class="session-stats-foot">',
      '  <span>' + tr('tokens/秒') + ' <strong data-stat="rate">—</strong></span>',
      '  <span>' + tr('命中') + ' <strong data-stat="hit">0%</strong></span>',
      '  <span>' + tr('轮次') + ' <strong data-stat="runs">0</strong></span>',
      '  <span>' + tr('压缩') + ' <strong data-stat="compactions">0</strong></span>',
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
    var variant = opts.variant === 'floating' ? 'floating' : 'panel';
    var card = el('section', 'session-stats-card' + (variant === 'floating' ? ' is-floating' : ''));
    card.setAttribute('role', 'region');
    card.setAttribute('data-variant', variant);
    card.setAttribute('aria-label', tr('对话统计'));
    card.setAttribute('aria-busy', 'true');
    card.innerHTML = shellMarkup();

    var slots = {};
    Array.prototype.forEach.call(card.querySelectorAll('[data-stat]'), function (node) {
      slots[node.getAttribute('data-stat')] = node;
    });

    var status = slots.status;
    var closed = false;
    var disposed = false;
    var requestSeq = 0;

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
      var detail = error && error.message ? String(error.message) : '';
      setStatus(detail ? tr('统计读取失败：{detail}', { detail: detail }) : tr('统计读取失败'));
    }

    function load() {
      if (closed || disposed) return Promise.resolve(null);
      var seq = ++requestSeq;
      card.setAttribute('aria-busy', 'true');
      setStatus(tr('读取统计中…'));
      return Promise.resolve()
        .then(function () { return request(statsUrl(sessionId)); })
        .then(normalizePayload)
        .then(function (payload) {
          if (seq !== requestSeq || closed || disposed) return null;
          render(payload);
          return payload;
        })
        .catch(function (error) {
          if (seq !== requestSeq || closed || disposed) return null;
          renderError(error);
          return null;
        });
    }

    function close() {
      if (closed || disposed) return;
      requestSeq += 1;
      closed = true;
      if (card.parentNode) card.parentNode.removeChild(card);
      // 先派发关闭事件再清理浮窗宿主，事件才能在仍挂载的节点上冒泡到 document；
      // app.js 侧据此清空 statsFloat/statsFloatSession，避免下一次点击被旧句柄吞掉。
      host.dispatchEvent(new CustomEvent('budian:session-stats-close', {
        bubbles: true,
        detail: { sessionId: sessionId, variant: variant }
      }));
      if (variant === 'floating' && host.childNodes.length === 0 && host.parentNode) host.parentNode.removeChild(host);
    }

    function destroy() {
      if (disposed) return;
      requestSeq += 1;
      disposed = true;
      closed = true;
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
