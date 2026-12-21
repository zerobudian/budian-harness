"""Phase 3 bridge regression tests (H18, H19, M16, M21-M25).

Runs the real ``dist/api-bridge.js`` inside a Node ``vm`` sandbox with a
minimal DOM/fetch/WebSocket stub, plus a few source-contract checks.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
BRIDGE = DIST / "api-bridge.js"


def _read_bridge() -> str:
    return BRIDGE.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Source contracts
# ---------------------------------------------------------------------------


def test_h18_bridge_writes_full_diff_into_step_and_files():
    bridge = _read_bridge()
    assert "const diffLines = Array.isArray(data.lines) ? data.lines.slice() : linesFromPatch(diffPatch);" in bridge
    assert "record.step.diff = makeDiff();" in bridge
    assert "diff: makeDiff()" in bridge
    assert "if (hasPatch) entry.patch = diffPatch;" in bridge


def test_h19_visible_session_is_source_of_truth():
    bridge = _read_bridge()
    assert "function visibleSession()" in bridge
    assert "function syncVisibleSession()" in bridge
    assert "syncVisibleSession();" in bridge
    assert "const isCurrent = sid === bridge.sessionId && sid === visibleSession();" in bridge
    assert "const sid = syncVisibleSession();" in bridge
    assert "budian:active-session" in bridge


def test_m16_run_started_does_not_clear_trace_choices():
    bridge = _read_bridge()
    # bridge 不再自己维护或清空选择；只把 run_id 交给 app.js 做按轮次隔离。
    assert 'window.zdConversationRunStarted(data.run_id || "")' in bridge
    assert "traceOpenChoice.clear()" not in bridge
    assert "cotOpenChoice.clear()" not in bridge


def test_m23_terminal_ws_close_stops_reconnect_and_prompts():
    bridge = _read_bridge()
    assert "if (code === 4401 || code === 4404)" in bridge
    assert "bridge.reconnectBlockedSession = id;" in bridge
    assert "if (bridge.reconnectBlockedSession === id) return;" in bridge


def test_m24_withdraw_failure_not_swallowed():
    bridge = _read_bridge()
    assert "撤回失败：网络错误" in bridge
    assert "撤回失败：{detail}" in bridge
    assert "restoreLocalQueue(sid, removed);" in bridge
    assert "withdrawQueued(sid, queueId, text).catch(() => {})" not in bridge


def test_m25_no_local_demo_fallback_on_session_rejection():
    bridge = _read_bridge()
    assert "bridge.originalNewSession ? bridge.originalNewSession(preserveReferences)" not in bridge
    assert "return undefined;" in bridge


# ---------------------------------------------------------------------------
# Node VM behavioral harness
# ---------------------------------------------------------------------------

HARNESS = r"""
const fs = require('fs');
const vm = require('vm');

const bridgePath = process.argv[2];
const scenario = process.argv[3];
const bridgeCode = fs.readFileSync(bridgePath, 'utf8');

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function waitFor(fn, timeout = 2000, label = 'condition') {
  const start = Date.now();
  while (!fn()) {
    if (Date.now() - start > timeout) throw new Error('timeout waiting for ' + label);
    await sleep(5);
  }
}

function makeElement(id) {
  const attrs = {};
  return {
    id: id || '',
    value: '',
    hidden: false,
    textContent: '',
    innerHTML: '',
    dataset: {},
    style: {},
    scrollTop: 0,
    scrollHeight: 100,
    clientHeight: 100,
    parentElement: null,
    children: [],
    attributes: attrs,
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return attrs[k] === undefined ? null : attrs[k]; },
    addEventListener() {},
    removeEventListener() {},
    appendChild(child) { this.children.push(child); return child; },
    append(...items) { this.children.push(...items); },
    before() {},
    after() {},
    remove() {},
    focus() {},
    select() {},
    contains() { return false; },
    closest() { return null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    setSelectionRange() {},
  };
}

function response(status, payload) {
  return {
    ok: status >= 200 && status < 300,
    status: status,
    json: async () => payload,
  };
}

const requests = [];
const toasts = [];
const wsInstances = [];
const elements = new Map();
const docListeners = {};

const doc = {
  readyState: 'complete',
  head: makeElement('head'),
  body: makeElement('body'),
  activeElement: null,
  visibilityState: 'visible',
  addEventListener(type, fn) {
    if (!docListeners[type]) docListeners[type] = [];
    docListeners[type].push(fn);
  },
  removeEventListener() {},
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
  },
  querySelector() { return null; },
  querySelectorAll() { return []; },
  createElement(tag) { return makeElement(tag); },
  createTextNode(text) { return { textContent: String(text) }; },
  _fire(type, event) {
    for (const fn of (docListeners[type] || [])) fn(event || {});
  },
};
elements.set('prompt', makeElement('prompt'));
elements.set('feed', makeElement('feed'));
elements.set('suggestions', makeElement('suggestions'));

const state = { fetchHandler: null, queueServer: [] };

function defaultResponse(req) {
  const url = req.url;
  if (url === '/api/health') return response(200, { ok: true });
  if (url === '/api/models' && req.method === 'GET') {
    return response(200, { models: [{ id: 'm1', provider: 'p1', name: 'M1', context: 1000, efforts: ['high'] }] });
  }
  if (url === '/api/sessions' && req.method === 'GET') {
    return response(200, {
      sessions: [
        { id: 's1', title: 'S1', workspace: '/w' },
        { id: 's2', title: 'S2', workspace: '/w' },
      ],
    });
  }
  if (url === '/api/providers' && req.method === 'GET') {
    return response(200, {
      providers: [{
        id: 'p1', name: 'P1', protocol: 'openai-chat', base_url: 'http://x', enabled: true,
        models: [{ id: 'm1', name: 'M1', context: 1000 }], api_key_configured: true,
      }],
    });
  }
  if (req.method === 'GET' && url.includes('/queue')) return response(200, { messages: state.queueServer });
  if (req.method === 'GET' && url.startsWith('/api/approvals')) return response(200, { approvals: [] });
  if (req.method === 'GET' && url.startsWith('/api/questions')) return response(200, { questions: [] });
  if (req.method === 'POST' && url === '/api/sessions') return response(400, { detail: 'rejected' });
  if (req.method === 'POST' && /\/messages$/.test(url)) return response(200, { message_id: 'default-mid' });
  if (req.method === 'POST' && /\/compact/.test(url)) {
    return response(200, { triggered: true, before_tokens: 10, after_tokens: 5 });
  }
  if (req.method === 'PATCH' && url.startsWith('/api/sessions/')) return response(200, {});
  if (req.method === 'DELETE' && url.includes('/queue/')) return response(200, { removed: true });
  return response(200, {});
}

async function fetchMock(url, init) {
  const method = ((init && init.method) || 'GET').toUpperCase();
  let body = null;
  if (init && init.body !== undefined) {
    try { body = typeof init.body === 'string' ? JSON.parse(init.body) : init.body; } catch (_) { body = init.body; }
  }
  const req = { url: String(url), method: method, body: body };
  requests.push(req);
  if (state.fetchHandler) {
    const handled = await state.fetchHandler(req);
    if (handled !== undefined) return handled;
  }
  return defaultResponse(req);
}

function MockWebSocket(url) {
  this.url = String(url);
  this.readyState = 1;
  this.onopen = null;
  this.onmessage = null;
  this.onclose = null;
  this.onerror = null;
  wsInstances.push(this);
}
MockWebSocket.prototype.close = function () {};
MockWebSocket.prototype.send = function () {};

const windowListeners = {};
const ctx = {
  console: console,
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  setInterval: setInterval,
  clearInterval: clearInterval,
  fetch: fetchMock,
  WebSocket: MockWebSocket,
  document: doc,
  location: { protocol: 'http:', host: 'localhost:8000' },
  localStorage: { removeItem() {}, getItem() { return null; }, setItem() {} },
  navigator: {},
  innerWidth: 1200,
  innerHeight: 800,
  addEventListener: function (type, fn) {
    if (!windowListeners[type]) windowListeners[type] = [];
    windowListeners[type].push(fn);
  },
  removeEventListener: function () {},
  requests: requests,
  toasts: toasts,
  wsInstances: wsInstances,
  elements: elements,
  sessions: [
    { id: 's1', name: 'S1', workspace: '/w', workspaceShort: 'w', messages: [], backend: {} },
    { id: 's2', name: 'S2', workspace: '/w', workspaceShort: 'w', messages: [], backend: {} },
  ],
  files: {},
  tasks: [],
  queue: [],
  refs: [],
  workspaceNames: [],
  homeWorkspace: '/w',
  active: 's1',
  isHome: false,
  referenceDraftKey: 'home',
  referenceDraftRevision: 0,
  adoptReferenceDraft: function () { ctx.referenceDraftRevision += 1; },
  switchReferenceDraft: function () { ctx.referenceDraftRevision += 1; },
  busy: false,
  model: 'm1',
  effort: 'high',
  efforts: ['high'],
  providers: [],
  providerIndex: 0,
  configFor: function () { return null; },
  permission: 'approval',
  goalText: '',
  goalActive: false,
  goalPaused: false,
  contextTokens: 0,
  runStartedAt: null,
  activeRunMessage: null,
  modelConfigs: {},
  quotaCache: null,
  t: function (text, vars) {
    return String(text).replace(/\{(\w+)\}/g, (match, key) =>
      vars && Object.prototype.hasOwnProperty.call(vars, key) ? String(vars[key]) : match);
  },
  toast: function (message) { toasts.push(String(message)); },
  renderFeed: function () {},
  renderStrip: function () {},
  renderQueue: function () {},
  updateSendControl: function () {},
  renderReferences: function () {},
  startRunClock: function () {},
  stopRunClock: function () {},
  openInspector: function () {},
  refreshSessionStats: function () {},
  answerInnerHTML: function (text) { return String(text); },
};
ctx.current = function () { return ctx.sessions.find(item => item.id === ctx.active) || null; };

const context = vm.createContext(ctx);
ctx.window = context;
ctx.globalThis = context;

async function boot() {
  vm.runInContext(bridgeCode, context, { filename: 'api-bridge.js' });
  await waitFor(
    () => typeof ctx.window.send === 'function' && String(ctx.window.send).includes('bridgeSend'),
    2500,
    'bridge boot',
  );
  await sleep(15);
}

function enter(id, home) {
  ctx.isHome = Boolean(home);
  if (id) ctx.active = id;
  doc._fire('budian:active-session', { detail: { id: ctx.active, isHome: ctx.isHome } });
}

async function main() {
  let result;

  if (scenario === 'h19_send_sync') {
    await boot();
    ctx.isHome = false;
    ctx.active = 's2';
    const applied = [];
    ctx.applyModelSelection = function (id, effort) { applied.push([id, effort]); return true; };
    const oldWs = wsInstances[wsInstances.length - 1];
    oldWs.onmessage && oldWs.onmessage({
      data: JSON.stringify({ type: 'run.started', seq: 1, data: { run_id: 'r-old', model: 'old-model' } }),
    });
    await sleep(10);
    const appliedBeforeSend = applied.slice();
    elements.get('prompt').value = 'hello s2';
    await ctx.window.send();
    await sleep(20);
    const posts = requests.filter(r => r.method === 'POST' && /\/api\/sessions\/[^/]+\/messages$/.test(r.url));
    result = {
      appliedBeforeSend: appliedBeforeSend,
      postUrls: posts.map(r => r.url),
      postBodies: posts.map(r => r.body),
      wsUrls: wsInstances.map(w => w.url),
      active: ctx.active,
    };
  } else if (scenario === 'h19_active_event_sync') {
    await boot();
    ctx.isHome = false;
    ctx.active = 's2';
    doc._fire('budian:active-session', { detail: { id: 's2', isHome: false } });
    await sleep(20);
    result = {
      wsUrls: wsInstances.map(w => w.url),
      queueS2: requests.filter(r => r.url.includes('/queue') && r.url.includes('/s2')).length,
    };
  } else if (scenario === 'ws_replay_batch') {
    await boot();
    enter('s1', false);
    await sleep(20);
    const ws = wsInstances[wsInstances.length - 1];
    const hostEvents = [];
    ctx.window.xiaolanHostEvent = function (sid, event) { hostEvents.push([sid, event.seq]); };
    ctx.sessions[0].messages = [];
    if (ws.onopen) ws.onopen();
    ws.onmessage({ data: JSON.stringify({
      type: 'replay.batch', transient: true,
      data: { events: [
        { type: 'user.message', seq: 1, data: { message_id: 'm1', text: 'one', synthetic: false } },
        { type: 'assistant.message', seq: 2, data: { message_id: 'a1', text: 'two' } },
      ] },
    }) });
    ws.onmessage({ data: JSON.stringify({
      type: 'replay.batch', transient: true,
      data: { events: [
        { type: 'assistant.message', seq: 2, data: { message_id: 'a1', text: 'duplicate' } },
        { type: 'assistant.message', seq: 3, data: { message_id: 'a2', text: 'three' } },
      ] },
    }) });
    await sleep(20);
    result = {
      wsUrls: wsInstances.map(w => w.url),
      messages: ctx.sessions[0].messages.map(m => [m.role, m.text]),
      hostEvents: hostEvents,
    };
  } else if (scenario === 'h18_file_changed') {
    await boot();
    enter('s1', false);
    await sleep(10);
    const ws = wsInstances[wsInstances.length - 1];
    ws.onmessage({ data: JSON.stringify({
      type: 'tool.call', seq: 1,
      data: { tool_call_id: 'tc1', name: 'edit_file', arguments: JSON.stringify({ path: 'a.py' }) },
    }) });
    const patch = '--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new';
    ws.onmessage({ data: JSON.stringify({
      type: 'file.changed', seq: 2,
      data: { path: 'a.py', absolute_path: '/w/a.py', tool_call_id: 'tc1', plus: 1, minus: 1, patch: patch },
    }) });
    await sleep(10);
    const diffs = [];
    for (const session of ctx.sessions) {
      for (const message of (session.messages || [])) {
        for (const tool of (message.tools || [])) {
          if (tool && tool.diff) diffs.push(tool.diff);
        }
      }
    }
    result = { fileEntry: ctx.files['a.py'] || null, diffs: diffs };
  } else if (scenario === 'm16_run_started') {
    await boot();
    enter('s1', false);
    await sleep(5);
    const resetCalls = [];
    ctx.zdConversationRunStarted = function (runId) { resetCalls.push(runId); };
    const ws = wsInstances[wsInstances.length - 1];
    ws.onmessage({ data: JSON.stringify({ type: 'run.started', seq: 1, data: { run_id: 'r1' } }) });
    await sleep(10);
    result = { resetCalls: resetCalls };
  } else if (scenario === 'm21_202_keeps_confirmed') {
    let releaseMessage = null;
    state.fetchHandler = async req => {
      if (req.method === 'POST' && req.url === '/api/sessions/s1/messages') {
        return await new Promise(resolve => {
          releaseMessage = () => resolve(response(202, { message_id: 'mid1' }));
        });
      }
      return undefined;
    };
    await boot();
    enter('s1', false);
    await sleep(5);
    elements.get('prompt').value = 'hi';
    const pendingSend = ctx.window.send();
    await waitFor(
      () => requests.some(r => r.method === 'POST' && r.url === '/api/sessions/s1/messages'),
      1000,
      'message POST',
    );
    const ws = wsInstances[wsInstances.length - 1];
    ws.onmessage({ data: JSON.stringify({
      type: 'user.message', seq: 1, data: { message_id: 'mid1', text: 'hi' },
    }) });
    await sleep(10);
    const snapshot = () => ctx.sessions.find(s => s.id === 's1').messages
      .filter(m => m.role === 'user' && m.text === 'hi')
      .map(m => ({ id: m.id || null, text: m.text }));
    const beforeReceipt = snapshot();
    releaseMessage();
    await pendingSend;
    await sleep(15);
    result = { beforeReceipt: beforeReceipt, afterReceipt: snapshot(), toasts: ctx.toasts.slice() };
  } else if (scenario === 'm22_create_lock') {
    let releaseCreate = null;
    state.fetchHandler = async req => {
      if (req.method === 'POST' && req.url === '/api/sessions') {
        return await new Promise(resolve => {
          releaseCreate = () => resolve(response(200, { id: 's3', title: 'new', workspace: '/w' }));
        });
      }
      return undefined;
    };
    await boot();
    ctx.isHome = true;
    ctx.active = 's1';
    elements.get('prompt').value = 'first';
    const p1 = ctx.window.send();
    const p2 = ctx.window.send();
    await waitFor(() => typeof releaseCreate === 'function', 1000, 'create request');
    const createsPending = requests.filter(r => r.method === 'POST' && r.url === '/api/sessions').length;
    releaseCreate();
    await Promise.all([p1, p2]);
    await sleep(20);
    result = {
      createsPending: createsPending,
      creates: requests.filter(r => r.method === 'POST' && r.url === '/api/sessions').length,
      messages: requests.filter(r => r.method === 'POST' && /\/messages$/.test(r.url)).map(r => r.url),
      sessionIds: ctx.sessions.map(s => s.id),
    };
  } else if (scenario === 'm23_terminal_close') {
    const code = Number(process.argv[4] || 4401);
    await boot();
    enter('s1', false);
    await sleep(5);
    const wsCountBefore = wsInstances.length;
    const ws = wsInstances[wsInstances.length - 1];
    ws.onclose({ code: code });
    const toastsAfterClose = ctx.toasts.slice();
    await sleep(1350);
    result = {
      code: code,
      wsCountBefore: wsCountBefore,
      wsCountAfter: wsInstances.length,
      toastsAfterClose: toastsAfterClose,
    };
  } else if (scenario === 'm24_withdraw_failure') {
    let deleteMode = '500';
    state.queueServer = [{ id: 'q1', text: 'queued' }];
    state.fetchHandler = async req => {
      if (req.method === 'DELETE' && req.url === '/api/sessions/s1/queue/q1') {
        if (deleteMode === 'throw') throw new Error('offline');
        return response(500, { detail: 'boom' });
      }
      return undefined;
    };
    await boot();
    enter('s2', false);
    await sleep(15);
    enter('s1', false);
    await waitFor(() => ctx.queue.length === 1, 1000, 'queue refresh');
    const clickRemove = () => {
      const target = {
        dataset: { do: 'remove-queue', value: '0' },
        closest(selector) { return String(selector).includes('remove-queue') ? target : null; },
      };
      const event = { target: target, preventDefault() {}, stopPropagation() {} };
      doc._fire('click', event);
      // app.js 的冒泡阶段处理器会移除本地队列文本；这里同步模拟。
      ctx.queue.splice(0, 1);
    };
    const beforeFirst = requests.length;
    clickRemove();
    await sleep(40);
    const firstRequests = requests.slice(beforeFirst).map(r => ({ method: r.method, url: r.url }));
    const firstToasts = ctx.toasts.slice();
    const queueAfterFirst = ctx.queue.slice();
    ctx.toasts.length = 0;
    deleteMode = 'throw';
    const beforeSecond = requests.length;
    clickRemove();
    await sleep(40);
    const secondRequests = requests.slice(beforeSecond).map(r => ({ method: r.method, url: r.url }));
    result = {
      firstToasts: firstToasts,
      firstRequests: firstRequests,
      queueAfterFirst: queueAfterFirst,
      secondToasts: ctx.toasts.slice(),
      secondRequests: secondRequests,
      queueAfterSecond: ctx.queue.slice(),
    };
  } else if (scenario === 'm25_no_demo_fallback') {
    let demoCalls = 0;
    ctx.newSession = function () { demoCalls += 1; return 'demo'; };
    await boot();
    const first = await ctx.window.newSession(true);
    state.fetchHandler = async req => {
      if (req.method === 'POST' && req.url === '/api/sessions') throw new Error('offline');
      return undefined;
    };
    const second = await ctx.window.newSession(false);
    await sleep(10);
    result = {
      first: first === undefined ? null : first,
      second: second === undefined ? null : second,
      demoCalls: demoCalls,
      postSessions: requests.filter(r => r.method === 'POST' && r.url === '/api/sessions').length,
      sessionIds: ctx.sessions.map(s => s.id),
      toasts: ctx.toasts.slice(),
    };
  } else {
    throw new Error('unknown scenario ' + scenario);
  }

  process.stdout.write('__RESULT__' + JSON.stringify(result) + '\n');
  process.exit(0);
}

main().catch(err => {
  process.stderr.write(String(err && err.stack || err) + '\n');
  process.exit(1);
});
"""


@pytest.fixture(scope="module")
def harness(tmp_path_factory) -> Path:
    directory = tmp_path_factory.mktemp("bridge-harness")
    script = directory / "harness.js"
    script.write_text(HARNESS, encoding="utf-8")
    return script


def _run(harness: Path, scenario: str, extra: str | None = None) -> dict:
    args = ["node", str(harness), str(BRIDGE), scenario]
    if extra is not None:
        args.append(extra)
    proc = subprocess.run(args, capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, f"node harness failed:\nstdout:{proc.stdout}\nstderr:{proc.stderr}"
    marker = "__RESULT__"
    line = next((item for item in proc.stdout.splitlines() if item.startswith(marker)), None)
    assert line, f"missing result marker:\n{proc.stdout}\n{proc.stderr}"
    return json.loads(line[len(marker):])


def test_h19_send_after_switch_goes_to_visible_session(harness):
    result = _run(harness, "h19_send_sync")
    assert result["appliedBeforeSend"] == [], "旧会话 WS 事件不应应用到新可见界面"
    assert result["postUrls"] == ["/api/sessions/s2/messages"]
    assert result["postBodies"][0]["text"] == "hello s2"
    assert any("/ws/sessions/s2?" in url for url in result["wsUrls"])


def test_h19_active_session_event_syncs_immediately(harness):
    result = _run(harness, "h19_active_event_sync")
    assert any(url.endswith("/ws/sessions/s2?after=0&batch=1") for url in result["wsUrls"])
    assert result["queueS2"] >= 1


def test_ws_replay_batch_frames_apply_in_order_and_skip_duplicates(harness):
    result = _run(harness, "ws_replay_batch")
    assert any(url.endswith("/ws/sessions/s1?after=0&batch=1") for url in result["wsUrls"])
    assert result["messages"] == [["user", "one"], ["assistant", "two"], ["assistant", "three"]]
    assert result["hostEvents"] == [["s1", 1], ["s1", 2], ["s1", 3]]


def test_h18_file_changed_contains_complete_diff(harness):
    patched = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new"
    result = _run(harness, "h18_file_changed")
    entry = result["fileEntry"]
    assert entry and entry["lines"] == ["-old", "+new"]
    assert entry.get("patch") == patched
    assert result["diffs"], "修改步骤必须带 diff"
    diff = result["diffs"][0]
    assert diff["lines"] == ["-old", "+new"]
    assert diff.get("patch") == patched


def test_m16_run_started_does_not_clear_cot_choices(harness):
    result = _run(harness, "m16_run_started")
    # run_id 传给 app.js，由其按 runId/消息隔离；bridge 自身不触碰选择集合。
    assert result["resetCalls"] == ["r1"]


def test_m21_202_does_not_drop_ws_confirmed_message(harness):
    result = _run(harness, "m21_202_keeps_confirmed")
    assert result["beforeReceipt"] == [{"id": "mid1", "text": "hi"}]
    assert result["afterReceipt"] == [{"id": "mid1", "text": "hi"}]


def test_m22_home_create_inflight_lock(harness):
    result = _run(harness, "m22_create_lock")
    assert result["createsPending"] == 1
    assert result["creates"] == 1
    assert result["messages"] == ["/api/sessions/s3/messages"]
    assert result["sessionIds"].count("s3") == 1


@pytest.mark.parametrize(
    ("code", "expected_text"),
    [
        ("4401", "后端要求 API Token，实时事件不可用"),
        ("4404", "会话不存在或已归档"),
    ],
)
def test_m23_terminal_ws_close_stops_reconnecting(harness, code, expected_text):
    result = _run(harness, "m23_terminal_close", code)
    assert expected_text in result["toastsAfterClose"]
    assert result["wsCountAfter"] == result["wsCountBefore"]


def test_m24_withdraw_failure_toasts_refreshes_and_restores_local_item(harness):
    result = _run(harness, "m24_withdraw_failure")
    assert any("撤回失败" in message and "boom" in message for message in result["firstToasts"])
    methods = [item["method"] for item in result["firstRequests"]]
    assert "DELETE" in methods
    assert sum(1 for item in result["firstRequests"]
               if item["method"] == "GET" and "/queue" in item["url"]) >= 1
    assert result["queueAfterFirst"] == ["queued"]
    assert any("撤回失败：网络错误" in message for message in result["secondToasts"])
    assert result["queueAfterSecond"] == ["queued"]


def test_m25_rejected_session_does_not_fall_back_to_demo(harness):
    result = _run(harness, "m25_no_demo_fallback")
    assert result["first"] is None
    assert result["second"] is None
    assert result["demoCalls"] == 0
    assert result["postSessions"] == 2
    assert result["sessionIds"] == ["s1", "s2"]
