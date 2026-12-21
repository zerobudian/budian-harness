"use strict";
/* usage-page.js · 2026-12-15
 * 全局用量统计页。计数口径与设置页「共消耗 Tokens」卡片共用同一后端口径：
 * 每个 (run_id, step) 只算一次，排除 mock 用量，缓存命中包含在输入中。
 */

i18nRegister({
  '用量统计': 'Usage statistics',
  '返回设置': 'Back to settings',
  '查看用量统计': 'View usage statistics',
  '按本地日期汇总本地保留的模型步骤；不含模拟运行，也不是供应商额度。缓存命中已包含在输入中。': 'Groups locally retained model steps by local date; excludes mock runs and is not provider quota. Cache hits are included in input.',
  '用量概览': 'Usage overview',
  '输入 Tokens': 'Input tokens',
  '输出 Tokens': 'Output tokens',
  '缓存命中': 'Cache hits',
  '共消耗 Tokens': 'Total tokens',
  '含缓存 {tokens}': 'Incl. {tokens} cached',
  '已计入总消耗': 'Included in total',
  '{count} 步': '{count} steps',
  '缓存 {tokens}': '{tokens} cached',
  '每日用量': 'Daily usage',
  '最近一年': 'Last year',
  '{start} 至 {end}': '{start} – {end}',
  '{days} 天有记录': '{days} days with usage',
  '共 {tokens} tokens': '{tokens} tokens total',
  '每日用量日历，{days} 天有记录': 'Daily usage calendar, {days} days with usage',
  '按模型': 'By model',
  '按 Token 排序': 'Sorted by tokens',
  '未知模型': 'Unknown model',
  '输入 {input} · 输出 {output} · 缓存 {cached} ({rate})': 'Input {input} · Output {output} · Cached {cached} ({rate})',
  '暂无用量数据': 'No usage data yet',
  '正在读取用量…': 'Loading usage…',
  '读取用量失败': 'Failed to read usage',
  '请确认后端正在运行，然后再试一次。': 'Make sure the backend is running, then try again.',
  '重试': 'Retry',
  '少': 'Less',
  '多': 'More',
  '一': 'M',
  '三': 'W',
  '五': 'F',
});

let usagePageData = null;
let usagePageLoading = false;
let usagePageError = false;
let usagePageRequest = 0;

function usageLocale() {
  return window.budianLang && window.budianLang() === 'en' ? 'en-US' : 'zh-CN';
}

function usageNumber(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString(usageLocale()) : '—';
}

function usagePercent(value) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? (parsed * 100).toFixed(1) + '%' : '—';
}

function usageCompact(value) {
  return typeof formatTokenCount === 'function' ? formatTokenCount(Number(value)) : usageNumber(value);
}

function usageIsoDate(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return year + '-' + month + '-' + day;
}

function usageStartOfDay(date) {
  const copy = new Date(date);
  copy.setHours(0, 0, 0, 0);
  return copy;
}

function usageAddDays(date, count) {
  const copy = new Date(date);
  copy.setDate(copy.getDate() + count);
  return copy;
}

function usageDateLabel(date) {
  try {
    return new Intl.DateTimeFormat(usageLocale(), {
      year: 'numeric', month: 'short', day: 'numeric',
    }).format(date);
  } catch (_) {
    return usageIsoDate(date);
  }
}

function usageMonthLabel(date) {
  try {
    return new Intl.DateTimeFormat(usageLocale(), {month: 'short'}).format(date);
  } catch (_) {
    return String(date.getMonth() + 1);
  }
}

function usageThresholds(values) {
  if (!values.length) return [0, 0, 0];
  const last = values.length - 1;
  return [0.25, 0.5, 0.75].map(share => values[Math.floor(last * share)]);
}

function usageHeatLevel(total, thresholds) {
  if (!(total > 0)) return 0;
  if (total <= thresholds[0]) return 1;
  if (total <= thresholds[1]) return 2;
  return 3;
}

function buildUsageCalendar(daily) {
  const totals = new Map();
  for (const item of Array.isArray(daily) ? daily : []) {
    if (!item || typeof item.date !== 'string') continue;
    totals.set(item.date, {total: Number(item.total_tokens) || 0});
  }

  const end = usageStartOfDay(new Date());
  let start = usageAddDays(end, -364);
  // 从周一开始铺满整周，与 GitHub contribution 的列对齐。
  start = usageAddDays(start, -((start.getDay() + 6) % 7));
  const totalDays = Math.round((end - start) / 86400000) + 1;
  const weekCount = Math.ceil(totalDays / 7);
  const weeks = [];
  const positiveTotals = [];
  let rangeTotal = 0;
  let daysWithUsage = 0;

  for (let index = 0; index < weekCount; index++) {
    const days = [];
    for (let offset = 0; offset < 7; offset++) {
      const date = usageAddDays(start, index * 7 + offset);
      const iso = usageIsoDate(date);
      const future = date.getTime() > end.getTime();
      const total = future ? 0 : (totals.get(iso)?.total || 0);
      if (!future) {
        rangeTotal += total;
        if (total > 0) {
          daysWithUsage += 1;
          positiveTotals.push(total);
        }
      }
      days.push({date, iso, total, future, level: 0});
    }
    weeks.push(days);
  }

  positiveTotals.sort((left, right) => left - right);
  const thresholds = usageThresholds(positiveTotals);
  for (const days of weeks) {
    for (const day of days) {
      day.level = day.future ? 0 : usageHeatLevel(day.total, thresholds);
    }
  }
  return {start, end, weeks, rangeTotal, daysWithUsage};
}

function usageMonthLabels(start, weeks) {
  const labels = [];
  for (let index = 0; index < weeks.length; index++) {
    const first = weeks[index].find(day => !day.future && day.date.getDate() === 1);
    if (first) labels.push({week: index, text: usageMonthLabel(first.date)});
  }
  labels.sort((left, right) => left.week - right.week);
  // 起始月离下一个月份边界太近时省略起始标签，优先保留完整月份。
  if (!labels.some(label => label.week === 0) && (!labels[0] || labels[0].week >= 4)) {
    labels.unshift({week: 0, text: usageMonthLabel(start)});
  }

  // 相邻月份标签至少隔四周，避免窄屏上挤在一起。
  const filtered = [];
  for (const label of labels) {
    if (filtered.length && label.week - filtered[filtered.length - 1].week < 4) continue;
    filtered.push(label);
  }
  return filtered;
}

function usageHeatLegendMarkup() {
  return '<div class="usage-heat-legend" aria-hidden="true">' +
    '<span>' + t('少') + '</span>' +
    [0, 1, 2, 3].map(level => '<i class="usage-heat-cell heat-' + level + '"></i>').join('') +
    '<span>' + t('多') + '</span>' +
  '</div>';
}

function usageHeatmapMarkup(data) {
  const calendar = buildUsageCalendar(data && data.daily);
  const weeks = calendar.weeks;
  const monthLabels = usageMonthLabels(calendar.start, weeks).map(label => {
    const span = Math.min(4, weeks.length - label.week);
    return '<span style="grid-column:' + (label.week + 1) + ' / span ' + span + '">' +
      escapeHTML(label.text) + '</span>';
  }).join('');
  const weekdayNames = ['一', '', '三', '', '五', '', ''];
  const weekdayLabels = weekdayNames.map(name => '<span>' + (name ? t(name) : '') + '</span>').join('');

  const cells = weeks.map(week => week.map(day => {
    const title = day.future ? '' : ' title="' + escapeHTML(
      usageDateLabel(day.date) + ' · ' + t('{tokens} tokens', {tokens: usageNumber(day.total)})
    ) + '"';
    return '<span class="usage-heat-cell heat-' + day.level + (day.future ? ' is-future' : '') +
      '"' + title + ' aria-hidden="true"></span>';
  }).join('')).join('');

  const gridLabel = t('每日用量日历，{days} 天有记录', {days: usageNumber(calendar.daysWithUsage)});
  const rangeText = t('{start} 至 {end}', {
    start: usageDateLabel(calendar.start),
    end: usageDateLabel(calendar.end),
  });
  const summaryText = t('{days} 天有记录', {days: usageNumber(calendar.daysWithUsage)}) +
    ' · ' + t('共 {tokens} tokens', {tokens: usageCompact(calendar.rangeTotal)});

  return '<section class="usage-panel usage-heatmap-panel" aria-labelledby="usageHeatmapTitle">' +
    '<div class="usage-panel-head">' +
      '<div><h2 class="usage-panel-title" id="usageHeatmapTitle">' + t('每日用量') + '</h2>' +
      '<p class="usage-panel-sub">' + t('最近一年') + '</p></div>' +
      usageHeatLegendMarkup() +
    '</div>' +
    '<p class="usage-heatmap-note"><span>' + escapeHTML(rangeText) + '</span><span>' + escapeHTML(summaryText) + '</span></p>' +
    '<div class="usage-heatmap" style="--weeks:' + weeks.length + '">' +
      '<div class="usage-heatmap-months" aria-hidden="true">' + monthLabels + '</div>' +
      '<div class="usage-heatmap-body">' +
        '<div class="usage-heatmap-weekdays" aria-hidden="true">' + weekdayLabels + '</div>' +
        '<div class="usage-heatmap-grid" role="img" aria-label="' + escapeHTML(gridLabel) + '">' +
          cells +
        '</div>' +
      '</div>' +
    '</div>' +
  '</section>';
}

function usageModelList(models) {
  if (!Array.isArray(models)) return [];
  const count = (value) => {
    const n = Number(value);
    return Number.isFinite(n) ? n : 0;
  };
  return models
    .filter(item => item && typeof item === 'object' && !Array.isArray(item))
    .map(item => ({
      model: typeof item.model === 'string' ? item.model : '',
      total_tokens: count(item.total_tokens),
      input_tokens: count(item.input_tokens),
      output_tokens: count(item.output_tokens),
      cached_tokens: count(item.cached_tokens),
      cache_hit_rate: count(item.cache_hit_rate),
    }));
}

function usageModelsMarkup(data) {
  const models = usageModelList(data && data.models);
  const total = Number(data && data.total_tokens) || 0;
  const head = '<div class="usage-panel-head">' +
    '<div><h2 class="usage-panel-title" id="usageModelsTitle">' + t('按模型') + '</h2>' +
    '<p class="usage-panel-sub">' + t('按 Token 排序') + '</p></div>' +
  '</div>';

  if (!models.length) {
    return '<section class="usage-panel usage-models-panel" aria-labelledby="usageModelsTitle">' +
      head + '<p class="usage-empty">' + t('暂无用量数据') + '</p></section>';
  }

  const rows = models.map(item => {
    const name = item.model || t('未知模型');
    const share = total > 0 ? (Number(item.total_tokens) || 0) / total : 0;
    const bar = Math.max(0, Math.min(100, share * 100));
    const meta = t('输入 {input} · 输出 {output} · 缓存 {cached} ({rate})', {
      input: usageCompact(item.input_tokens),
      output: usageCompact(item.output_tokens),
      cached: usageCompact(item.cached_tokens),
      rate: usagePercent(item.cache_hit_rate),
    });
    return '<div class="usage-model-row">' +
      '<div class="usage-model-top">' +
        '<strong>' + escapeHTML(name) + '</strong>' +
        '<span>' + usageCompact(item.total_tokens) + ' <small>' + usagePercent(share) + '</small></span>' +
      '</div>' +
      '<div class="usage-model-bar" aria-hidden="true"><i style="width:' + bar.toFixed(2) + '%"></i></div>' +
      '<p class="usage-model-meta">' + escapeHTML(meta) + '</p>' +
    '</div>';
  }).join('');

  return '<section class="usage-panel usage-models-panel" aria-labelledby="usageModelsTitle">' +
    head + '<div class="usage-models">' + rows + '</div></section>';
}

function usageSummaryMarkup(data) {
  const source = data && typeof data === 'object' ? data : {};
  const total = Number(source.total_tokens) || 0;
  const input = Number(source.input_tokens) || 0;
  const output = Number(source.output_tokens) || 0;
  const cached = Number(source.cached_tokens) || 0;
  const rate = Number(source.cache_hit_rate) || 0;
  const steps = Number(source.counted_steps) || 0;
  const metrics = [
    {label: t('输入 Tokens'), value: usageNumber(input), meta: t('含缓存 {tokens}', {tokens: usageCompact(cached)})},
    {label: t('输出 Tokens'), value: usageNumber(output), meta: t('已计入总消耗')},
    {label: t('缓存命中'), value: usagePercent(rate), meta: t('缓存 {tokens}', {tokens: usageCompact(cached)})},
    {label: t('共消耗 Tokens'), value: usageNumber(total), meta: t('{count} 步', {count: usageNumber(steps)})},
  ];
  return '<section class="usage-summary" aria-label="' + escapeHTML(t('用量概览')) + '">' +
    metrics.map(metric => '<div class="usage-metric">' +
      '<span>' + metric.label + '</span><strong>' + metric.value + '</strong><small>' + metric.meta + '</small>' +
    '</div>').join('') +
  '</section>';
}

function usageErrorMarkup() {
  return '<div class="usage-state usage-error" role="alert">' +
    '<strong>' + t('读取用量失败') + '</strong>' +
    '<p>' + t('请确认后端正在运行，然后再试一次。') + '</p>' +
    '<button type="button" class="primary" data-do="usage-retry">' + t('重试') + '</button>' +
  '</div>';
}

function usagePageContent(data) {
  return '<p class="usage-intro">' +
    t('按本地日期汇总本地保留的模型步骤；不含模拟运行，也不是供应商额度。缓存命中已包含在输入中。') +
  '</p>' +
    usageSummaryMarkup(data) +
    usageHeatmapMarkup(data) +
    usageModelsMarkup(data);
}

function renderUsagePage() {
  const body = $('usagePageBody');
  if (!body) return;
  body.setAttribute('aria-busy', usagePageLoading ? 'true' : 'false');
  if (usagePageLoading) {
    body.innerHTML = '<div class="usage-state" role="status">' +
      '<span class="usage-spinner" aria-hidden="true"></span><span>' + t('正在读取用量…') + '</span>' +
    '</div>';
    return;
  }
  if (usagePageError || !usagePageData) {
    body.innerHTML = usageErrorMarkup();
    return;
  }
  try {
    body.innerHTML = usagePageContent(usagePageData);
  } catch (_) {
    usagePageData = null;
    usagePageError = true;
    body.setAttribute('aria-busy', 'false');
    body.innerHTML = usageErrorMarkup();
  }
}

async function loadUsagePage() {
  const request = ++usagePageRequest;
  usagePageData = null;
  usagePageLoading = true;
  usagePageError = false;
  renderUsagePage();
  try {
    if (typeof providerApi !== 'function') throw new Error('providerApi unavailable');
    const offset = -new Date().getTimezoneOffset();
    const result = await providerApi('/api/settings/token-usage-details?tz_offset=' + encodeURIComponent(String(offset)));
    if (request !== usagePageRequest) return;
    if (!result || !result.ok || !result.data ||
      !Array.isArray(result.data.daily) || !Array.isArray(result.data.models)) {
      throw new Error('invalid usage payload');
    }
    usagePageData = Object.assign({}, result.data, { models: usageModelList(result.data.models) });
    usagePageLoading = false;
  } catch (_) {
    if (request !== usagePageRequest) return;
    usagePageLoading = false;
    usagePageError = true;
  }
  if (request === usagePageRequest && !$('usagePage').hidden) renderUsagePage();
}

function retryUsagePage() {
  if (typeof loadUsagePage === 'function') loadUsagePage();
}

function openUsagePage(options = {}) {
  const page = $('usagePage');
  if (!page || !page.hidden) return;
  // 设置页可能还停留在未保存的供应商草稿上，跳转前先保留文本字段。
  if (typeof stashProviderForm === 'function') stashProviderForm();
  if (typeof closeMenu === 'function') closeMenu();
  if ($('dialog')?.open) closeDialog();
  $('settingsPage').hidden = true;
  $('app').hidden = true;
  page.hidden = false;
  page.scrollTop = 0;
  const router = window.BudianRouter;
  if (options.history !== false && location.hash !== '#usage') {
    if (router && typeof router.push === 'function') router.push('#usage');
    else history.pushState({page: 'usage'}, '', '#usage');
  }
  loadUsagePage();
}

function hideUsagePage() {
  const page = $('usagePage');
  if (!page || page.hidden) return false;
  page.hidden = true;
  const body = $('usagePageBody');
  if (body) {
    body.innerHTML = '';
    body.removeAttribute('aria-busy');
  }
  usagePageRequest += 1;
  usagePageData = null;
  usagePageLoading = false;
  usagePageError = false;
  return true;
}

function closeUsageFallback(router) {
  hideUsagePage();
  if (router && typeof router.replace === 'function') router.replace('#settings');
  else if (typeof location !== 'undefined' && location.hash === '#usage') {
    try { history.replaceState({page: 'settings'}, '', '#settings'); } catch (_) {}
  }
  if (typeof renderSettings === 'function') renderSettings();
}

function closeUsagePage() {
  const router = window.BudianRouter;
  const historyState = router ? router.state() : (typeof history !== 'undefined' && history ? history.state : null);
  if (historyState && historyState.page === 'usage' && historyState.fromApp === true) {
    let backed = false;
    if (router && typeof router.back === 'function') {
      try { backed = router.back() !== false; } catch (_) { backed = false; }
    } else if (typeof history !== 'undefined' && history && typeof history.back === 'function') {
      try { history.back(); backed = true; } catch (_) { backed = false; }
    }
    if (!backed) {
      closeUsageFallback(router);
      return;
    }
    const stillOnUsage = () => {
      const page = $('usagePage');
      if (!page || page.hidden) return false;
      if (router && typeof router.current === 'function') {
        const route = router.current();
        if (route && route.page && route.page !== 'usage') return false;
      }
      const state = router && typeof router.state === 'function'
        ? router.state()
        : (typeof history !== 'undefined' && history ? history.state : null);
      if (state && state.page && state.page !== 'usage') return false;
      return true;
    };
    let timer = 0;
    const onPop = () => {
      if (stillOnUsage()) return;
      clearTimeout(timer);
      if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
        window.removeEventListener('popstate', onPop);
      }
    };
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('popstate', onPop);
    }
    timer = setTimeout(() => {
      if (typeof window !== 'undefined' && typeof window.removeEventListener === 'function') {
        window.removeEventListener('popstate', onPop);
      }
      if (stillOnUsage()) closeUsageFallback(router);
    }, 0);
    return;
  }
  if (historyState && historyState.page === 'usage') {
    closeUsageFallback(router);
    return;
  }
  hideUsagePage();
  if (location.hash === '#usage') {
    if (router && typeof router.replace === 'function') router.replace('#settings');
    else {
      try { history.replaceState({page: 'settings'}, '', '#settings'); } catch (_) {}
    }
  }
  if (typeof renderSettings === 'function') renderSettings();
}

if (window.BudianRouter ? window.BudianRouter.current().page === 'usage' : location.hash === '#usage') openUsagePage({history: false});
