// Browser-free contracts for the app UI audit fixes in dist/app.js.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';

const app = fs.readFileSync(fileURLToPath(new URL('../../dist/app.js', import.meta.url)), 'utf8');
const i18n = fs.readFileSync(fileURLToPath(new URL('../../dist/i18n.js', import.meta.url)), 'utf8');
const jsonResponse = (payload, ok = true) => ({ok, status: ok ? 200 : 500, json: async () => payload});
const flush = async () => { for (let i = 0; i < 5; i++) await new Promise(resolve => setImmediate(resolve)); };
let passed = 0;
const failures = [];
async function check(name, fn) {
  try { await fn(); passed++; console.log('ok - ' + name); }
  catch (error) { failures.push({name, error}); console.error('not ok - ' + name + '\n  ' + (error && error.message || error)); }
}

// ---------- i18n dictionary and locale-sensitive labels ----------
const dictStart = app.indexOf('i18nRegister({');
const dictEnd = app.indexOf('\n});', dictStart) + 4;
const dictBlock = app.slice(dictStart, dictEnd);
const dictInner = app.slice(dictStart + 'i18nRegister('.length, dictEnd - 2);
const appDict = new Function('return (' + dictInner + ');')();

await check('i18n: missing app strings and duplicate conflicts fixed', () => {
  const expected = {
    '选择工作区': 'Choose workspace',
    '代理读写文件后会出现在这里': 'Files the agent reads or writes will appear here',
    '统计组件未加载': 'Stats component not loaded',
    '明显恶意时拦截，其余自动放行': 'Block clearly malicious commands; allow the rest automatically',
    '用法：/model <id 或序号>': 'Usage: /model <id or index>',
    '模型已切换：{from} → {to}。': 'Model switched: {from} → {to}.',
    '当前会话模型已经是 {model}，无需切换。': 'This session already uses {model}; no switch needed.',
    '重新读取': 'Retry', '重新加载': 'Reload', '禁用': 'Disable', '关闭': 'Close',
    '统计': 'Stats', 'To Do': 'To Do'
  };
  for (const [key, value] of Object.entries(expected)) assert.equal(appDict[key], value, key);
  const pairs = new Map();
  for (const match of dictBlock.matchAll(/'((?:\\.|[^'\\])+)'\s*:\s*'((?:\\.|[^'\\])*)'/g)) {
    const key = match[1], value = match[2];
    if (pairs.has(key)) assert.equal(pairs.get(key), value, 'conflicting duplicate key ' + key);
    pairs.set(key, value);
  }
  // Image/attachment translations live in i18n.js; app.js keys must still be added.
  assert.ok(i18n.includes('"图片附件": "Image attachments"'));
});

await check('i18n: reload and provider-disable labels are context-sensitive', () => {
  const start = app.indexOf('function reloadLabel(){');
  const end = app.indexOf('function memoryContents(){', start);
  assert.ok(start >= 0 && end > start);
  let lang = 'en';
  const ctx = {
    t: key => lang === 'en' ? (appDict[key] || key) : key,
    window: {budianLang: () => lang}
  };
  vm.createContext(ctx);
  vm.runInContext(app.slice(start, end) + '\nthis.api={reloadLabel,providerDisableLabel};', ctx);
  assert.equal(ctx.api.reloadLabel(), 'Reload');
  assert.equal(ctx.api.providerDisableLabel(), 'Disable');
  lang = 'zh';
  assert.equal(ctx.api.reloadLabel(), '重新读取');
  assert.equal(ctx.api.providerDisableLabel(), '关闭');
  assert.ok(app.includes("button('memory-refresh',reloadLabel()"));
  assert.ok(app.includes('data-do="memory-refresh">\'+reloadLabel()'));
  assert.ok(app.includes("providers[providerIndex].disabled?t('开启'):providerDisableLabel()"));
});

// ---------- background shell output scanning and polling ----------
const shellStart = app.indexOf('const SHELL_EVENT_PAGE_LIMIT=');
const shellEnd = app.indexOf('async function backgroundShell(', shellStart);
const shellCode = app.slice(shellStart, shellEnd);
assert.ok(shellStart >= 0 && shellEnd > shellStart);

function createShellCtx(fetchImpl, session) {
  const timers = [];
  let nextTimerId = 1;
  const ctx = {
    fetch: (...args) => fetchImpl(...args),
    encodeURIComponent,
    __session: session,
    current: () => ctx.__session,
    sessionRunContext: new Map(),
    latestEventSeq: () => ctx.__latestSeq || 0,
    renderFeed: () => { ctx.__renders++; },
    __renders: 0,
    setTimeout: (fn, delay) => { const id = nextTimerId++; timers.push({id, fn, delay}); return id; },
    clearTimeout: id => { const i = timers.findIndex(timer => timer.id === id); if (i >= 0) timers.splice(i, 1); },
    console
  };
  vm.createContext(ctx);
  vm.runInContext(shellCode + '\nthis.api={scanShellOutputRange,scanShellOutput,fetchShellOutput,shellOutputScanStart,backgroundOutputRefreshDelay,refreshBackgroundOutput};', ctx);
  ctx.timers = timers;
  return ctx;
}

function serverFetch(events) {
  const calls = [];
  const fetchImpl = async url => {
    const parsed = new URL(url, 'http://local');
    const after = Number(parsed.searchParams.get('after') || 0);
    const limit = Number(parsed.searchParams.get('limit') || 200);
    calls.push({after, limit});
    const list = events.filter(event => event.seq > after).sort((a, b) => a.seq - b.seq).slice(0, limit);
    const lastSeq = events.reduce((max, event) => Math.max(max, event.seq), 0);
    return jsonResponse({events: list, last_seq: lastSeq});
  };
  return {fetchImpl, calls};
}

await check('shell: paginates events and only accepts shell.completed as final output', async () => {
  const events = [
    {seq: 12, type: 'tool.result', data: {tool_call_id: 'call1', content: 'receipt only'}},
    {seq: 800, type: 'shell.completed', data: {tool_call_id: 'call1', output: 'FULL OUTPUT'}}
  ];
  for (let seq = 1; seq <= 800; seq++) {
    if (seq !== 12 && seq !== 800) events.push({seq, type: 'user.message', data: {text: 'x'}});
  }
  events.sort((a, b) => a.seq - b.seq);
  const {fetchImpl, calls} = serverFetch(events);
  const ctx = createShellCtx(fetchImpl, {id: 's1', demo: false});
  const step = {eventSeq: 11, output: 'receipt only', background: {status: 'done', shellId: 'sh1'}};
  const state = await ctx.api.scanShellOutput('s1', step, 'call1');
  assert.equal(state.output, 'FULL OUTPUT');
  assert.equal(state.terminal, true);
  assert.equal(state.complete, true);
  assert.equal(state.receipt, 'receipt only');
  assert.deepEqual(calls.map(call => call.after), [10, 510]);
  assert.equal(calls[0].limit, 500);
  const wrapped = await ctx.api.fetchShellOutput('s1', step, 'call1');
  assert.equal(wrapped, 'FULL OUTPUT');
});

await check('shell: failed page does not advance cursor and range retries from same place', async () => {
  let fail = true;
  const calls = [];
  const fetchImpl = async url => {
    const parsed = new URL(url, 'http://local');
    calls.push(Number(parsed.searchParams.get('after') || 0));
    if (fail) return jsonResponse({detail: 'offline'}, false);
    return jsonResponse({events: [{seq: 20, type: 'shell.completed', data: {tool_call_id: 'call1', output: 'ok'}}], last_seq: 20});
  };
  const ctx = createShellCtx(fetchImpl, {id: 's1', demo: false});
  const first = await ctx.api.scanShellOutputRange('s1', 10, 'call1', 'sh1');
  assert.equal(first.ok, false);
  assert.equal(first.after, 10);
  fail = false;
  const second = await ctx.api.scanShellOutputRange('s1', 10, 'call1', 'sh1');
  assert.equal(second.ok, true);
  assert.equal(second.output, 'ok');
  assert.equal(second.after, 20);
  assert.deepEqual(calls, [10, 10]);
});

await check('shell: no-progress page ends range instead of looping forever', async () => {
  let fetches = 0;
  const ctx = createShellCtx(async () => {
    fetches++;
    return jsonResponse({events: [{seq: 11, type: 'user.message', data: {}}]});
  }, {id: 's1', demo: false});
  const state = await ctx.api.scanShellOutputRange('s1', 10, 'call1', 'sh1');
  assert.equal(state.ok, true);
  assert.equal(state.complete, true);
  assert.equal(state.after, 11);
  assert.ok(fetches <= 2, 'stops once cursor no longer advances');
});

await check('shell: background polling uses cursor, backoff, stale-object guard and terminal stop', async () => {
  let deliver = 'unrelated';
  const calls = [];
  const fetchImpl = async url => {
    const parsed = new URL(url, 'http://local');
    const after = Number(parsed.searchParams.get('after') || 0);
    calls.push(after);
    if (deliver === 'unrelated') return jsonResponse({events: [{seq: 20, type: 'user.message', data: {}}], last_seq: 20});
    if (deliver === 'output') return jsonResponse({events: [{seq: 25, type: 'shell.completed', data: {tool_call_id: 'call1', output: 'FINAL'}}], last_seq: 25});
    return jsonResponse({events: [{seq: 25, type: 'shell.background.completed', data: {shell_id: 'sh1'}}], last_seq: 25});
  };
  const ctx = createShellCtx(fetchImpl, {id: 's1', demo: false});
  assert.deepEqual([0, 1, 2, 3, 4, 5, 6, 7].map(ctx.api.backgroundOutputRefreshDelay), [400, 1200, 2000, 4000, 8000, 15000, 30000, 30000]);
  const step = {eventSeq: 10, output: 'receipt', background: {status: 'done', shellId: 'sh1'}};
  ctx.api.refreshBackgroundOutput('s1', step, 'call1', 0);
  assert.equal(ctx.timers.length, 1);
  assert.equal(ctx.timers[0].delay, 400);
  ctx.timers.shift().fn();
  await flush();
  assert.deepEqual(calls, [10]);
  assert.equal(step.background.scanAfter, 20);
  assert.equal(step.background.outputFetched, undefined);
  assert.equal(step.output, 'receipt');
  assert.equal(ctx.timers.length, 1);
  assert.equal(ctx.timers[0].delay, 1200);
  deliver = 'output';
  ctx.timers.shift().fn();
  await flush();
  assert.deepEqual(calls, [10, 20]);
  assert.equal(step.output, 'FINAL');
  assert.equal(step.background.scanAfter, 25);
  assert.equal(step.background.outputFetched, true);
  assert.equal(ctx.__renders, 1);
  assert.equal(ctx.timers.length, 0);

  // Replacing the background object invalidates the old timer.
  const staleStep = {eventSeq: 10, output: '', background: {status: 'done', shellId: 'shOld'}};
  let staleFetches = 0;
  const staleCtx = createShellCtx(async () => { staleFetches++; return jsonResponse({events: [], last_seq: 0}); }, {id: 's1', demo: false});
  staleCtx.api.refreshBackgroundOutput('s1', staleStep, 'call1', 0);
  const oldTimer = staleCtx.timers.shift();
  staleStep.background = {status: 'done', shellId: 'shNew'};
  oldTimer.fn();
  await flush();
  assert.equal(staleFetches, 0);
  assert.equal(staleCtx.__renders, 0);

  // shell.background.completed has no output; it still terminates polling.
  const termStep = {eventSeq: 10, output: 'receipt', background: {status: 'done', shellId: 'sh1'}};
  const termCtx = createShellCtx(async () => jsonResponse({events: [{seq: 25, type: 'shell.background.completed', data: {shell_id: 'sh1'}}], last_seq: 25}), {id: 's1', demo: false});
  termCtx.api.refreshBackgroundOutput('s1', termStep, 'call1', 0);
  termCtx.timers.shift().fn();
  await flush();
  assert.equal(termStep.background.outputFetched, true);
  assert.equal(termStep.output, 'receipt');
  assert.equal(termStep.background.scanAfter, 25);
  assert.equal(termCtx.__renders, 0);
  assert.equal(termCtx.timers.length, 0);
});

await check('shell: expand action reuses scanShellOutput and accepts shorter final output', () => {
  assert.ok(app.includes('scanShellOutput(session.id,entry.step,toolCallId(entry.step)).then(state=>{'));
  assert.ok(app.includes('if(entry.step.output!==state.output){'));
  assert.ok(app.includes("if(state.terminal)bg.outputFetched=true;"));
  assert.ok(!app.includes('output.length>(typeof entry.step.output'));
  assert.ok(app.includes('const state=await scanShellOutput(sid,step,callId);'));
});

// ---------- subagent thread refresh, retry, debounce, answer wrapper ----------
const agentStart = app.indexOf('const AGENT_THREAD_POLL_MS=');
const agentEnd = app.indexOf('function renderInspector()', agentStart);
const agentCode = app.slice(agentStart, agentEnd);
assert.ok(agentStart >= 0 && agentEnd > agentStart);

function createAgentCtx(options = {}) {
  const agentThreads = new Map();
  let now = options.now ?? 100000;
  let interval = null;
  let inspectorBody = null;
  const ctx = {
    agentThreads,
    apiFetchHeaders: headers => ({...headers}),
    encodeURIComponent,
    fetch: (...args) => options.fetchImpl(...args),
    t: (key, params) => key === '调用工具 {name}' ? 'Call tool ' + params.name : key,
    threadActiveRun: events => {
      let active = null;
      for (const event of events) {
        if (event.type === 'run.started') active = {runId: String(event.data && event.data.run_id || 'run'), startedAt: Number.isFinite(event.data && event.data.started_at) ? event.data.started_at : Number(event.created_at) || 0};
        if (['run.completed', 'run.failed', 'run.cancelled', 'run.interrupted'].includes(event.type)) active = null;
      }
      return active;
    },
    selectedAgent: 'ses_a',
    tab: options.tab || 'agent',
    isHome: false,
    document: {visibilityState: 'visible', activeElement: null},
    $: id => id === 'app' ? {classList: {contains: () => Boolean(options.hidden)}} : id === 'inspectorBody' ? inspectorBody : null,
    current: () => options.session || {id: 'main', demo: false},
    selectedAgentRecord: () => options.agent || null,
    renderInspector: () => {
      ctx.__renders++;
      if (ctx.tab === 'agent') {
        const agent = ctx.selectedAgentRecord();
        if (agent) ctx.api.agentThreadHTML(agent);
      }
    },
    answerInnerHTML: text => String(text),
    escapeHTML: value => String(value),
    formatRunDuration: ms => Math.round(ms / 1000) + 's',
    setInterval: (fn, ms) => { interval = {fn, ms}; return 1; },
    clearInterval: () => { interval = null; },
    setTimeout, clearTimeout,
    Date: {now: () => now},
    window: {},
    __renders: 0,
    __inspectorBody: body => { inspectorBody = body; },
    __setNow: value => { now = value; },
    __advance: ms => { now += ms; },
    __interval: () => interval
  };
  ctx.self = ctx;
  vm.createContext(ctx);
  vm.runInContext(agentCode + '\nthis.api={agentThreadRetryDelay,agentThreadSignature,agentThreadViewSignature,fetchAgentThreadEvents,loadAgentThread,agentThreadHTML,agentThreadPollTarget,stopAgentThreadPolling,agentThreadPollingNeeded,syncAgentThreadPolling,pollAgentThreadDetail,captureAgentInspectorView,restoreAgentInspectorView};', ctx);
  return ctx;
}

await check('agent: detail paginates, auto-refreshes without DOM churn, retries errors and stops polling', async () => {
  const events = [];
  for (let seq = 1; seq <= 200; seq++) events.push({seq, type: 'user.message', data: {text: 'u' + seq}, created_at: 1000 + seq});
  events.push({seq: 201, type: 'assistant.message', data: {text: 'late'}, created_at: 1300});
  events.push({seq: 202, type: 'tool.call', data: {name: 'read'}, created_at: 1301});
  let fail = false;
  let fetches = 0;
  const fetchImpl = async url => {
    const parsed = new URL(url, 'http://local');
    fetches++;
    if (fail) throw new Error('offline');
    const after = Number(parsed.searchParams.get('after') || 0);
    const limit = Number(parsed.searchParams.get('limit') || 200);
    const page = events.filter(event => event.seq > after).sort((a, b) => a.seq - b.seq).slice(0, limit);
    return jsonResponse({events: page, last_seq: events.reduce((max, event) => Math.max(max, event.seq), 0)});
  };
  const agent = {id: 'ses_a', name: 'Helper', description: 'worker', status: 'running'};
  const ctx = createAgentCtx({fetchImpl, agent, session: {id: 'main', demo: false}});
  await ctx.api.fetchAgentThreadEvents('ses_a', {});
  assert.equal(fetches, 1, 'small history is fetched in one bounded page');
  fetches = 0;

  // Fresh load with 202 events returns every message in one bounded page and wraps assistant in a div.
  await ctx.api.loadAgentThread('ses_a');
  await flush();
  assert.equal(fetches, 1, 'fresh load fetches small history in one page');
  const record = ctx.agentThreads.get('ses_a');
  assert.equal(record.status, 'ready');
  assert.equal(record.messages.length, 202);
  assert.ok(ctx.api.agentThreadHTML(agent).includes('<div class="answer">late</div>'));
  assert.ok(!ctx.api.agentThreadHTML(agent).includes('<p class="answer">'));
  assert.ok(ctx.api.agentThreadHTML(agent).includes('u200'), 'late page remains present');

  // Multi-page refresh with no changes must not rerender the inspector.
  const rendersBefore = ctx.__renders;
  ctx.api.pollAgentThreadDetail();
  await flush();
  assert.equal(ctx.__renders, rendersBefore, 'unchanged refresh did not rerender');

  // New assistant message rerenders and appears.
  events.push({seq: 203, type: 'assistant.message', data: {text: 'fresh answer'}, created_at: 1400});
  ctx.api.pollAgentThreadDetail();
  await flush();
  assert.equal(ctx.__renders, rendersBefore + 1);
  assert.ok(ctx.api.agentThreadHTML(agent).includes('fresh answer'));

  // Error is cached as error with backoff, not as a permanent empty success.
  fail = true;
  ctx.api.pollAgentThreadDetail();
  await flush();
  const failed = ctx.agentThreads.get('ses_a');
  assert.equal(failed.status, 'error');
  assert.equal(failed.failures, 1);
  assert.equal(failed.error, 'offline');
  assert.ok(failed.retryAt > 100000);
  const fetchesAfterFailure = fetches;
  ctx.api.pollAgentThreadDetail();
  await flush();
  assert.equal(fetches, fetchesAfterFailure, 'backoff suppresses immediate retry');
  fail = false;
  ctx.__advance(3000);
  ctx.api.pollAgentThreadDetail();
  await flush();
  const recovered = ctx.agentThreads.get('ses_a');
  assert.equal(recovered.status, 'ready');
  assert.equal(recovered.failures, 0);
  assert.ok(fetches > fetchesAfterFailure);

  // Running status drives a persistent poll; completed status stops it once activeRun clears.
  ctx.api.syncAgentThreadPolling();
  assert.ok(ctx.__interval(), 'timer active while running');
  assert.equal(ctx.__interval().ms, 2500);
  agent.status = 'completed';
  events.push({seq: 204, type: 'run.completed', data: {run_id: 'r1'}, created_at: 1500});
  ctx.api.pollAgentThreadDetail();
  await flush();
  ctx.api.pollAgentThreadDetail();
  await flush();
  assert.equal(ctx.agentThreads.get('ses_a').activeRun, null);
  assert.equal(ctx.__interval(), null, 'polling stops after completion without active run');
});

await check('agent: long thread uses bounded tail window and terminal clears stale active run', async () => {
  const events = [
    {seq: 1, type: 'user.message', data: {text: 'old-user'}, created_at: 100},
    {seq: 2, type: 'run.started', data: {run_id: 'r-old', started_at: 100}, created_at: 101}
  ];
  for (let seq = 3; seq <= 2596; seq++) events.push({seq, type: 'progress', data: {}, created_at: 100 + seq});
  events.push({seq: 2597, type: 'user.message', data: {text: 'within-tail'}, created_at: 2500});
  events.push({seq: 2598, type: 'progress', data: {}, created_at: 2698});
  events.push({seq: 2599, type: 'run.completed', data: {run_id: 'r-old'}, created_at: 2700});
  events.push({seq: 2600, type: 'assistant.message', data: {text: 'latest-tail'}, created_at: 2701});
  const requests = [];
  let fetches = 0;
  const fetchImpl = async url => {
    const parsed = new URL(url, 'http://local');
    fetches++;
    const after = Number(parsed.searchParams.get('after') || 0);
    const limit = Number(parsed.searchParams.get('limit') || 2000);
    requests.push({after, limit});
    const page = events.filter(event => event.seq > after).slice(0, limit);
    return jsonResponse({events: page, last_seq: events.reduce((max, event) => Math.max(max, event.seq), 0)});
  };
  const agent = {id: 'ses_long', name: 'Long', description: 'worker', status: 'completed'};
  const ctx = createAgentCtx({fetchImpl, agent, session: {id: 'main', demo: false}});
  ctx.selectedAgent = 'ses_long';
  const fetched = await ctx.api.fetchAgentThreadEvents('ses_long', {});
  assert.equal(fetches, 2, 'probe + one tail page');
  assert.deepEqual(requests, [{after: 0, limit: 2000}, {after: 600, limit: 2000}]);
  assert.equal(fetched.length, 2000);
  assert.equal(fetched[0].seq, 601);
  assert.equal(fetched[fetched.length - 1].seq, 2600);

  fetches = 0;
  await ctx.api.loadAgentThread('ses_long');
  await flush();
  const record = ctx.agentThreads.get('ses_long');
  assert.equal(record.status, 'ready');
  assert.equal(record.activeRun, null, 'terminal event in real tail clears old run.started');
  assert.ok(record.messages.some(message => message.text === 'latest-tail'));
  assert.ok(record.messages.some(message => message.text === 'within-tail'));
  assert.ok(!record.messages.some(message => message.text === 'old-user'), 'only bounded tail is rendered');
  assert.equal(ctx.__interval(), null, 'long completed thread does not keep polling');
  assert.equal(fetches, 2);
});

await check('agent: scroll, focus and draft are preserved around inspector rerender', () => {
  const calls = [];
  const thread = {scrollTop: 44, scrollLeft: 3};
  const input = {
    value: 'draft text', selectionStart: 2, selectionEnd: 5,
    focus: options => calls.push(['input-focus', options]),
    setSelectionRange: (start, end) => calls.push(['select', start, end])
  };
  const makeBody = () => ({
    scrollTop: 100, scrollLeft: 5,
    querySelector: selector => selector === '.agent-thread' ? thread : selector === '#agentForm [name="message"]' ? input : null,
    contains: () => true
  });
  const ctx = createAgentCtx({fetchImpl: async () => jsonResponse({events: [], last_seq: 0}), agent: null});
  let body = makeBody();
  ctx.__inspectorBody(body);
  ctx.document.activeElement = input;
  const view = ctx.api.captureAgentInspectorView();
  assert.equal(view.bodyTop, 100);
  body.scrollTop = 0; body.scrollLeft = 0; thread.scrollTop = 0; thread.scrollLeft = 0; input.value = '';
  body = makeBody();
  // Restore the captured scroll positions by simulating the rerendered nodes.
  body.scrollTop = 0; body.scrollLeft = 0;
  ctx.__inspectorBody(body);
  ctx.api.restoreAgentInspectorView(view);
  assert.equal(body.scrollTop, 100);
  assert.equal(body.scrollLeft, 5);
  assert.equal(thread.scrollTop, 44);
  assert.equal(thread.scrollLeft, 3);
  assert.equal(input.value, 'draft text');
  assert.equal(JSON.stringify(calls), JSON.stringify([['input-focus', {preventScroll: true}], ['select', 2, 5]]));
});

// ---------- demo App.py file-tab isolation ----------
await check('files: real sessions reset demo App.py tabs and close-file does not resurrect it', () => {
  const start = app.indexOf('function resetSessionFileTabs(');
  const end = app.indexOf('function renderFeed()', start);
  assert.ok(start >= 0 && end > start);
  const ctx = {
    files: {'App.py': {}, 'real.js': {}},
    openFiles: ['App.py', 'real.js'],
    selectedFile: 'real.js',
    selectedTraceDiff: {id: 'diff'},
    textPreview: {name: 'real.js'}
  };
  vm.createContext(ctx);
  vm.runInContext(app.slice(start, end) + '\nthis.api={resetSessionFileTabs};', ctx);
  ctx.api.resetSessionFileTabs({id: 'real-1', demo: false});
  assert.deepEqual([...ctx.openFiles], []);
  assert.equal(ctx.selectedFile, null);
  assert.equal(ctx.selectedTraceDiff, null);
  assert.equal(ctx.textPreview, null);
  ctx.api.resetSessionFileTabs({id: 'demo-1', demo: true});
  assert.deepEqual([...ctx.openFiles], ['App.py']);
  assert.equal(ctx.selectedFile, 'App.py');
  assert.ok(app.includes('resetSessionFileTabs(current())'));
  assert.ok(app.includes("if(!openFiles.length&&current()?.demo&&files['App.py'])openFiles=['App.py'];"));
  assert.ok(!app.includes("if(!openFiles.length)openFiles=['App.py'];"));
});

// ---------- /model providerIndex preservation ----------
const modelStart = app.indexOf('function resolveSlashModelArgument(');
const modelEnd = app.indexOf('window.applyModelSelection=applyModelSelection;', modelStart) + 'window.applyModelSelection=applyModelSelection;'.length;
const modelCode = app.slice(modelStart, modelEnd);
assert.ok(modelStart >= 0 && modelEnd > modelStart);

function createModelCtx() {
  let now = 100000;
  let session = {id: 's1', demo: false};
  const saveCalls = [];
  const ctx = {
    providers: [
      {id: 'p0', name: 'P0', models: ['Alpha', 'MiniMax-M4']},
      {id: 'p1', name: 'P1', models: ['MiniMax-M4', 'Beta']}
    ],
    providerIndex: 0,
    model: 'Alpha',
    efforts: ['low'],
    effort: 'low',
    pendingModelSelection: null,
    configFor: id => ({efforts: id === 'MiniMax-M4' ? ['low', 'high'] : ['low']}),
    renderStrip: () => { ctx.__renders++; },
    $: () => ({hidden: true}),
    window: {saveModelPreference: () => { saveCalls.push(1); }},
    current: () => session,
    isHome: false,
    Date: {now: () => now},
    __renders: 0, __saveCalls: saveCalls,
    __setNow: value => { now = value; },
    __setSession: value => { session = value; },
    __setHome: value => { ctx.isHome = value; }
  };
  vm.createContext(ctx);
  vm.runInContext(modelCode + '\nthis.api={resolveSlashModelArgument,noteSlashModelSelection,reconcilePendingModelSelection,applyModelSelection,applyModelSelectionWithProvider};', ctx);
  return ctx;
}

await check('model: /model providerIndex survives duplicate ids and pending lifecycle', () => {
  const ctx = createModelCtx();
  const api = ctx.api;
  const parsed = api.resolveSlashModelArgument('3');
  assert.deepEqual({id: parsed.id, providerIndex: parsed.providerIndex}, {id: 'MiniMax-M4', providerIndex: 1});
  const prefix = api.resolveSlashModelArgument('minimax-m4');
  assert.deepEqual({id: prefix.id, providerIndex: prefix.providerIndex}, {id: 'MiniMax-M4', providerIndex: 0});

  assert.equal(api.applyModelSelectionWithProvider('MiniMax-M4', undefined, 1), true);
  assert.equal(ctx.providerIndex, 1);
  // Invalid preferred index falls back to first provider containing the id.
  ctx.providerIndex = 1; ctx.model = 'Alpha';
  api.applyModelSelectionWithProvider('MiniMax-M4', undefined, 99);
  assert.equal(ctx.providerIndex, 0);
  ctx.providerIndex = 1;
  api.applyModelSelectionWithProvider('Alpha', undefined, 1);
  assert.equal(ctx.providerIndex, 0);

  // Pending selection survives an older queued run and a long wall-clock wait.
  ctx.providerIndex = 0; ctx.model = 'Alpha'; ctx.pendingModelSelection = null;
  ctx.__setSession({id: 's1', demo: false}); ctx.__setHome(false); ctx.__setNow(100000);
  api.noteSlashModelSelection('/model 3');
  assert.equal(ctx.pendingModelSelection.providerIndex, 1);
  assert.equal(ctx.pendingModelSelection.sessionId, 's1');
  assert.equal(ctx.pendingModelSelection.command, '/model 3');
  // A different model callback leaves the pending /model target intact.
  api.applyModelSelection('Alpha');
  assert.equal(ctx.providerIndex, 0);
  assert.ok(ctx.pendingModelSelection, 'mismatched model did not consume pending');
  // More than the former 15s TTL while a queued /model waits to be dispatched/promoted.
  ctx.__setNow(100000 + 120000);
  api.applyModelSelection('MiniMax-M4');
  assert.equal(ctx.providerIndex, 1);
  assert.equal(ctx.pendingModelSelection, null, 'applying the pending selection clears it');
  // Bridge may sync both run.started and the command receipt for the same model.
  api.applyModelSelection('MiniMax-M4', '');
  assert.equal(ctx.providerIndex, 1, 'duplicate model callbacks keep the chosen provider');
  api.applyModelSelection('MiniMax-M4', 'low');
  assert.equal(ctx.providerIndex, 1, 'normal runs keep the active duplicate-model provider');
  // Manual picker clears pending (handler clears before delegate) -> deterministic fallback.
  ctx.pendingModelSelection = null;
  ctx.providerIndex = 0; ctx.model = 'Alpha';
  api.applyModelSelection('MiniMax-M4');
  assert.equal(ctx.providerIndex, 0);

  // Session mismatch clears through reconcile/apply.
  ctx.pendingModelSelection = null; ctx.providerIndex = 0; ctx.model = 'Alpha';
  ctx.__setNow(200000); ctx.__setSession({id: 's1', demo: false});
  api.noteSlashModelSelection('/model 3');
  ctx.__setSession({id: 's2', demo: false});
  api.reconcilePendingModelSelection(ctx.current());
  assert.equal(ctx.pendingModelSelection, null);
  api.applyModelSelection('MiniMax-M4');
  assert.equal(ctx.providerIndex, 0);

  // Switching sessions without explicit reconcile still rejects by sessionId.
  ctx.pendingModelSelection = null; ctx.providerIndex = 0; ctx.model = 'Alpha';
  ctx.__setNow(250000); ctx.__setSession({id: 's1', demo: false});
  api.noteSlashModelSelection('/model 3');
  ctx.__setSession({id: 's2', demo: false});
  api.applyModelSelection('MiniMax-M4');
  assert.equal(ctx.providerIndex, 0);
  assert.equal(ctx.pendingModelSelection, null);

  // Home composer pending selection survives renderFeed on the newly created session and re-anchors.
  ctx.pendingModelSelection = null; ctx.providerIndex = 0; ctx.model = 'Alpha';
  ctx.__setNow(300000); ctx.__setHome(true);
  ctx.__setSession({id: 'home-placeholder', demo: false});
  api.noteSlashModelSelection('/model 3');
  assert.equal(ctx.pendingModelSelection.sessionId, '');
  ctx.__setHome(false); ctx.__setSession({id: 's9', demo: false});
  api.reconcilePendingModelSelection(ctx.current());
  assert.ok(ctx.pendingModelSelection, 'newly created session must not drop home pending selection');
  assert.equal(ctx.pendingModelSelection.sessionId, 's9');
  ctx.__setNow(300000 + 90000);
  api.applyModelSelection('MiniMax-M4');
  assert.equal(ctx.providerIndex, 1);
  assert.equal(ctx.pendingModelSelection, null);
  assert.ok(app.includes('reconcilePendingModelSelection(current())'));
  assert.ok(!app.includes('resetSessionFileTabs(current());pendingModelSelection=null;'));
});

await check('model: queued /model survives TTL until promote run.started applies it', () => {
  const ctx = createModelCtx();
  const api = ctx.api;
  ctx.__setSession({id: 's-queue', demo: false}); ctx.__setHome(false); ctx.__setNow(500000);
  ctx.providerIndex = 0; ctx.model = 'Alpha'; ctx.pendingModelSelection = null;
  // Captured when the user submitted while busy; backend/bridge promote happens much later.
  api.noteSlashModelSelection('/model 3');
  ctx.__setNow(500000 + 300000);
  // Bridge run.started handler forwards the backend-selected model id.
  api.applyModelSelection('MiniMax-M4', undefined);
  assert.equal(ctx.providerIndex, 1);
  assert.equal(ctx.pendingModelSelection, null);
  // Delayed command receipt uses the same id; keep the chosen duplicate-model provider.
  api.applyModelSelection('MiniMax-M4', '');
  assert.equal(ctx.providerIndex, 1);
});

await check('model: send entry points capture /model and demo forwards providerIndex', () => {
  assert.ok(app.includes("noteSlashModelSelection($('prompt').value);send();"));
  assert.ok(app.includes("{noteSlashModelSelection($('prompt').value);send();}"));
  assert.ok(app.includes('noteSlashModelSelection(text);\n      send(text);'));
  assert.ok(app.includes('noteSlashModelSelection(next);send(next)'));
  assert.ok(app.includes("if((action==='picker-model'||action==='picker-provider')&&pendingModelSelection)pendingModelSelection=null;"));
  assert.ok(app.includes("case 'model': { pendingModelSelection=null;"));
  assert.ok(app.includes("if(pendingModelSelection&&String(text||'').trim()===pendingModelSelection.command)pendingModelSelection=null;"));
  assert.ok(app.includes('applyModelSelectionWithProvider(target.id,undefined,target.providerIndex)'));
});

// ---------- installed skills retry and cache ----------
const skillsStart = app.indexOf('let installedSkills=null;');
const skillsEnd = app.indexOf('function renderReferenceSuggestions(', skillsStart);
const skillsCode = app.slice(skillsStart, skillsEnd);
assert.ok(skillsStart >= 0 && skillsEnd > skillsStart);

function createSkillsCtx(fetchImpl) {
  let now = 100000;
  const timers = [];
  let timerId = 1;
  const suggestions = {hidden: false, dataset: {mode: 'plus'}};
  const ctx = {
    fetch: (...args) => fetchImpl(...args),
    $: id => id === 'suggestions' ? suggestions : id === 'prompt' ? {value: '@al'} : null,
    Date: {now: () => now},
    renderReferenceSuggestions: () => {
      ctx.__renders++;
      // Simulates the real renderer calling loadInstalledSkills again on failure rerender.
      if (ctx.__autoLoadOnRender) ctx.api.loadInstalledSkills();
    },
    __renders: 0,
    __autoLoadOnRender: true,
    setTimeout: (fn, delay) => { const id = timerId++; timers.push({id, fn, delay, at: now + delay}); return id; },
    clearTimeout: id => { const i = timers.findIndex(timer => timer.id === id); if (i >= 0) timers.splice(i, 1); }
  };
  vm.createContext(ctx);
  vm.runInContext(skillsCode + '\nthis.api={loadInstalledSkills,installedSkillsState:()=>({installedSkills,installedSkillsLoaded,installedSkillsLoading,installedSkillsFailures,installedSkillsRetryAt,installedSkillsRetryTimer})};', ctx);
  ctx.timers = timers;
  ctx.__setNow = value => { now = value; };
  ctx.suggestions = suggestions;
  return ctx;
}

await check('skills: failure stays retryable with exponential backoff; success caches including empty', async () => {
  let mode = 'fail';
  let fetches = 0;
  const ctx = createSkillsCtx(async () => {
    fetches++;
    if (mode === 'fail') return jsonResponse({detail: 'offline'}, false);
    if (mode === 'alpha') return jsonResponse({skills: [{name: 'alpha'}]});
    if (mode === 'empty') return jsonResponse({skills: []});
    throw new Error('network down');
  });
  const api = ctx.api;
  api.loadInstalledSkills();
  await flush();
  let state = ctx.api.installedSkillsState();
  assert.equal(fetches, 1);
  assert.equal(state.installedSkills, null);
  assert.equal(state.installedSkillsLoaded, false);
  assert.equal(state.installedSkillsFailures, 1);
  assert.equal(state.installedSkillsRetryAt - 100000, 1000);
  assert.equal(ctx.timers.length, 1);
  assert.equal(ctx.timers[0].delay, 1000);
  assert.equal(ctx.__renders, 1, 'failure rerender still updates suggestion empty state');
  api.loadInstalledSkills();
  await flush();
  assert.equal(fetches, 1, 'immediate repeated call is suppressed while backoff pending');

  // First timer fires -> second failure -> 2s backoff (single timer).
  mode = 'throw';
  ctx.timers.shift().fn();
  await flush();
  state = ctx.api.installedSkillsState();
  assert.equal(fetches, 2);
  assert.equal(state.installedSkillsLoaded, false);
  assert.equal(state.installedSkillsFailures, 2);
  assert.equal(ctx.timers.length, 1);
  assert.equal(ctx.timers[0].delay, 2000);

  // Second timer fires -> success -> cached, timer cleared.
  mode = 'alpha';
  ctx.timers.shift().fn();
  await flush();
  state = ctx.api.installedSkillsState();
  assert.equal(fetches, 3);
  assert.deepEqual([...state.installedSkills], ['alpha']);
  assert.equal(state.installedSkillsLoaded, true);
  assert.equal(state.installedSkillsFailures, 0);
  assert.equal(state.installedSkillsLoading, false);
  assert.equal(state.installedSkillsRetryTimer, null);
  assert.equal(ctx.timers.length, 0);
  api.loadInstalledSkills();
  await flush();
  assert.equal(fetches, 3, 'successful cache prevents refetch');

  // A valid empty list is a successful cache too.
  const emptyCtx = createSkillsCtx(async () => { fetches++; return jsonResponse({skills: []}); });
  const baseFetches = fetches;
  emptyCtx.api.loadInstalledSkills();
  await flush();
  const emptyState = emptyCtx.api.installedSkillsState();
  assert.equal(fetches, baseFetches + 1);
  assert.equal(emptyState.installedSkillsLoaded, true);
  assert.deepEqual([...emptyState.installedSkills], []);
  assert.equal(emptyCtx.timers.length, 0);
  emptyCtx.api.loadInstalledSkills();
  await flush();
  assert.equal(fetches, baseFetches + 1, 'empty list is cached as loaded');
});

console.log(`\n${passed} passed, ${failures.length} failed`);
if (failures.length) process.exitCode = 1;
