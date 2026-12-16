"""Phase 3 app.js regressions (H18/H19/M15/M16/M17/L13/L14/L15).

Behavior checks load the real ``dist/app.js`` in the project's Node VM harness.
Only app.js-owned behavior is asserted here; bridge/session-stats side contracts
are covered by their owning agents.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
HARNESS = ROOT / "backend" / "tests" / "fixtures" / "phase3_harness.js"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _node_script(script: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, "-e", "(async()=>{\n" + script + "\n})().catch(err=>{console.error(err);process.exit(1);});"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    lines = [
        line for line in completed.stdout.splitlines() if line.startswith("__RESULT__")
    ]
    assert lines, completed.stdout + completed.stderr
    return json.loads(lines[-1][len("__RESULT__") :])


_PREAMBLE = f"""
const {{createHarness}} = require({json.dumps(str(HARNESS))});
const h = createHarness();
Object.defineProperty(h.FakeElement.prototype, "isConnected", {{
  configurable: true,
  get() {{
    let node = this;
    while (node) {{
      if (node === h.document.body || node === h.document.documentElement) return true;
      node = node.parentNode;
    }}
    return false;
  }},
}});
function loadApp() {{
  for (const name of ["i18n.js", "app.js"]) h.loadScript(name);
}}
function clickTarget(action, value) {{
  const target = {{
    dataset: {{ do: action, value: value === undefined ? "" : String(value) }},
    classList: {{ contains() {{ return false; }}, add() {{}}, remove() {{}}, toggle() {{}} }},
    closest(selector) {{
      const sel = String(selector || "");
      if (sel.includes("data-do") && sel.includes(action)) return target;
      if (sel === "[data-do]") return target;
      return null;
    }},
    querySelector() {{ return null; }},
    querySelectorAll() {{ return []; }},
    getAttribute() {{ return null; }},
    setAttribute() {{}},
    focus() {{}},
  }};
  return target;
}}
"""


# ---------------------------------------------------------------------------
# H18: sparse file.changed diff falls back to files[path] for stats + details
# ---------------------------------------------------------------------------


def test_h18_file_changed_uses_complete_diff_for_stats_and_rendering():
    source = _read("app.js")
    assert "function resolveStepDiff(step)" in source
    assert "resolveStepDiff(step)||step.diff,demo?'':step.id" in source
    assert "const diff=ownDiff?resolveStepDiff(step):diffForStepFile(path);" in source
    assert "openSideDiff(path,{file:path,diff:resolveStepDiff(found)||found.diff});" in source

    script = _PREAMBLE + r"""
loadApp();
const out = JSON.parse(h.evalInContext(`(function(){
  sessions.length = 0;
  sessions.push({
    id: "real", name: "Real", workspace: "/w",
    messages: [{
      role: "assistant", runId: "r1",
      tools: [{
        type: "tool", id: "t1", kind: "modify", file: "src/a.py",
        label: "修改 src/a.py", status: "done", afterText: false,
        diff: { path: "/repo/src/a.py", plus: 2, minus: 1 }
      }]
    }]
  });
  active = "real"; isHome = false;
  files["src/a.py"] = {
    path: "/repo/src/a.py", plus: 2, minus: 1,
    lines: ["@@ -1,3 +1,4 @@", " line1", "-old line", "+new line", "+second new", " line3"]
  };
  const step = current().messages[0].tools[0];
  const inline = renderToolDetails(step, "已完成", false, "");
  const stats = changedFileStats();
  const entries = [...stats.changes.entries()];
  const sidebar = entries.map(([name, diff]) => renderFileDiff(name, "sidebar", diff)).join("");
  const resolved = resolveStepDiff(step);
  return JSON.stringify({
    inline, sidebar,
    names: [...stats.changes.keys()],
    count: stats.count, added: stats.added, removed: stats.removed,
    resolvedHasLines: Array.isArray(resolved.lines) && resolved.lines.length === 6,
  });
})()`));
console.log("__RESULT__" + JSON.stringify(out));
"""
    data = _node_script(script)
    assert data["names"] == ["src/a.py"]
    assert data["count"] == 1
    assert data["added"] == 2
    assert data["removed"] == 1
    assert data["resolvedHasLines"] is True
    assert "diff-row add" in data["inline"]
    assert "new line" in data["inline"]
    assert "diff-row del" in data["inline"]
    assert "diff-row add" in data["sidebar"]
    assert "new line" in data["sidebar"]
    assert "未收到差异内容" not in data["inline"]


# ---------------------------------------------------------------------------
# H19: active/isHome changes notify bridge; busy refusal does not; visible
# session helper follows the visible conversation
# ---------------------------------------------------------------------------


def test_h19_active_session_events_only_after_state_changes():
    script = _PREAMBLE + r"""
loadApp();
h.evalInContext(`
  window.__activeEvents = [];
  document.addEventListener("budian:active-session", e => window.__activeEvents.push({
    id: e.detail.id, isHome: e.detail.isHome
  }));
  sessions.length = 0;
  sessions.push({id:"s1",name:"S1",workspace:"/w",messages:[]});
  sessions.push({id:"s2",name:"S2",workspace:"/w",messages:[]});
  active = "s1"; isHome = false; busy = false; renderedConversation = "s1";
`);
h.fireDocument("click", { target: clickTarget("session", "s2") });
const switched = JSON.parse(h.evalInContext(`JSON.stringify({
  active, isHome, visible: window.zdVisibleSession(), events: window.__activeEvents
})`));

h.evalInContext(`busy = true; active = "s2"; isHome = false; window.__activeEvents.length = 0;`);
h.fireDocument("click", { target: clickTarget("session", "s1") });
const refused = JSON.parse(h.evalInContext(`JSON.stringify({
  active, busy, events: window.__activeEvents
})`));

h.evalInContext(`busy = false; active = "s2"; isHome = false; window.__activeEvents.length = 0;`);
h.fireDocument("click", { target: clickTarget("home") });
const home = JSON.parse(h.evalInContext(`JSON.stringify({
  isHome, visible: window.zdVisibleSession(), events: window.__activeEvents
})`));

h.evalInContext(`isHome = false; active = "s2"; window.__activeEvents.length = 0; newSession(false);`);
const created = JSON.parse(h.evalInContext(`JSON.stringify({
  active, events: window.__activeEvents,
  visible: window.zdVisibleSession(),
  isVisible: window.zdSessionIsVisible(active)
})`));
console.log("__RESULT__" + JSON.stringify({ switched, refused, home, created }));
"""
    data = _node_script(script)
    assert data["switched"]["active"] == "s2"
    assert data["switched"]["isHome"] is False
    assert data["switched"]["visible"] == "s2"
    assert {"id": "s2", "isHome": False} in data["switched"]["events"]
    assert data["refused"]["active"] == "s2"
    assert data["refused"]["events"] == []
    assert data["home"]["isHome"] is True
    assert data["home"]["visible"] is None
    assert data["home"]["events"][-1] == {"id": "s2", "isHome": True}
    assert data["created"]["active"].startswith("session-")
    assert data["created"]["events"][-1] == {
        "id": data["created"]["active"],
        "isHome": False,
    }
    assert data["created"]["visible"] == data["created"]["active"]
    assert data["created"]["isVisible"] is True


# ---------------------------------------------------------------------------
# M15: empty-body assistant messages still surface finishReason notes
# ---------------------------------------------------------------------------


def test_m15_empty_body_finish_reason_note_rendered_and_synced():
    source = _read("app.js")
    assert "const note=finishReasonNote(message.finishReason);\n  if(!text&&!message.streaming&&!note)return '';" in source
    assert "if(!text&&!message.streaming&&!finishReasonNote(message.finishReason))continue;" in source

    script = _PREAMBLE + r"""
loadApp();
const out = JSON.parse(h.evalInContext(`(function(){
  const lengthHtml = answerSlotHtml({index:1,message:{id:"a1",text:"",streaming:false,finishReason:"length"}});
  const filterHtml = answerSlotHtml({index:1,message:{id:"a2",text:"",streaming:false,finishReason:"content_filter"}});
  const emptyHtml = answerSlotHtml({index:1,message:{id:"a3",text:"",streaming:false}});
  const turn = {
    userIndex: 1, user: {text:"hi"},
    assistants: [{index:2,message:{id:"a1",text:"",streaming:false,finishReason:"length",tools:[]}}]
  };
  const flow = assistantFlowState(turn);
  const markup = turnAssistantMarkup(turn);
  return JSON.stringify({
    lengthHtml, filterHtml, emptyHtml,
    flowKinds: flow.blocks.map(b => b.kind),
    markup,
  });
})()`));
console.log("__RESULT__" + JSON.stringify(out));
"""
    data = _node_script(script)
    assert "answer-slot" in data["lengthHtml"]
    assert "输出达到长度上限" in data["lengthHtml"]
    assert "内容策略" in data["filterHtml"]
    assert data["emptyHtml"] == ""
    assert "answer" in data["flowKinds"]
    assert "输出达到长度上限" in data["markup"]


# ---------------------------------------------------------------------------
# M16: trace/COT expansion choices survive run.started and are isolated by run
# ---------------------------------------------------------------------------


def test_m16_trace_cot_choices_are_run_scoped_and_not_globally_cleared():
    source = _read("app.js")
    start = source.index("window.zdConversationRunStarted=function(){")
    end = source.index("};", start) + 2
    run_started_body = source[start:end]
    assert "resetConversationOverrides" not in run_started_body
    assert "resetConversationOverrides();" not in source[
        source.index("function runMockToolSequence"):source.index("function runMockToolSequence") + 300
    ]
    assert "String(chosen.runId||'')===String(runId||'')" in source
    assert "const chosen=cotOpenChoice.get(step.id);" in source

    script = _PREAMBLE + r"""
loadApp();
const out = JSON.parse(h.evalInContext(`(function(){
  traceOpenChoice.set("k1", {open:true, runId:"r1"});
  cotOpenChoice.set("think-m1-0", true);
  window.zdConversationRunStarted();
  const oldTrace = resolveTraceOpen("k1", "r1", false);
  const newTrace = resolveTraceOpen("k2", "r2", false);
  const oldCot = resolveCotOpen({id:"think-m1-0", active:false}, false);
  const newCot = resolveCotOpen({id:"think-m2-0", active:false}, false);
  const wrongRunTrace = resolveTraceOpen("k1", "r2", false);
  const oldTraceAfterMismatch = resolveTraceOpen("k1", "r1", false);
  traceOpenChoice.set("k3", {open:true, runId:"r3"});
  window.zdConversationResetOverrides();
  return JSON.stringify({
    oldTrace, newTrace, oldCot, newCot, wrongRunTrace, oldTraceAfterMismatch,
    clearedTrace: resolveTraceOpen("k3", "r3", false),
    clearedCot: resolveCotOpen({id:"think-m1-0", active:false}, true),
  });
})()`));
console.log("__RESULT__" + JSON.stringify(out));
"""
    data = _node_script(script)
    assert data["oldTrace"] is True
    assert data["newTrace"] is False
    assert data["oldCot"] is True
    assert data["newCot"] is False
    assert data["wrongRunTrace"] is False
    assert data["oldTraceAfterMismatch"] is False
    assert data["clearedTrace"] is False
    assert data["clearedCot"] is False


# ---------------------------------------------------------------------------
# M17 + L13: stats float refreshes every 3s, same-session click refreshes,
# floating X clears state and the next click mounts again
# ---------------------------------------------------------------------------


def test_m17_l13_stats_float_polling_refresh_and_close_state():
    script = _PREAMBLE + r"""
loadApp();
h.evalInContext(`
  document.querySelector = function(selector) {
    if (selector === ".stats-float-host") {
      return document.body.children.find(c => c.classList && c.classList.contains("stats-float-host")) || null;
    }
    return null;
  };
  sessions.length = 0;
  sessions.push({id:"s1", name:"S1", workspace:"/w", messages:[]});
  active = "s1"; isHome = false; tab = "task";
  window.__statsMounts = 0;
  window.__statsRefreshes = 0;
  window.__statsDestroys = 0;
  window.BudianSessionStats = {
    mount(host, id, fetchJson, opts) {
      window.__statsMounts++;
      const card = document.createElement("section");
      card.classList.add("session-stats-card");
      if (opts && opts.variant === "floating") card.classList.add("is-floating");
      host.appendChild(card);
      return {
        element: card,
        refresh() { window.__statsRefreshes++; },
        destroy() { window.__statsDestroys++; if (card.parentNode) card.remove(); },
        close() {}
      };
    }
  };
  openStatsFloat();
`);
const opened = JSON.parse(h.evalInContext(`JSON.stringify({
  mounts: window.__statsMounts, hosts: document.body.children.filter(c => c.classList && c.classList.contains("stats-float-host")).length,
  hasView: Boolean(statsFloat), hasTimer: Boolean(statsFloatTimer)
})`));
await h.advance(3100);
const polled = JSON.parse(h.evalInContext(`JSON.stringify({
  refreshes: window.__statsRefreshes, hasView: Boolean(statsFloat)
})`));
await h.advance(3000);
const polledAgain = JSON.parse(h.evalInContext(`JSON.stringify({refreshes: window.__statsRefreshes})`));
h.evalInContext(`
  window.__statsRefreshes = 0;
  window.__panelDestroyed = false;
  sessionStatsView = {element: document.createElement("div"), destroy(){ window.__panelDestroyed = true; }};
  sessionStatsSession = "s1";
  openStatsFloat();
`);
const sameSessionClick = JSON.parse(h.evalInContext(`JSON.stringify({
  mounts: window.__statsMounts, refreshes: window.__statsRefreshes,
  hasView: Boolean(statsFloat), hasTimer: Boolean(statsFloatTimer)
})`));

h.fireDocument("budian:session-stats-close", {
  target: h.document.body,
  detail: { sessionId: "s1", variant: "floating" }
});
const closed = JSON.parse(h.evalInContext(`JSON.stringify({
  hasView: Boolean(statsFloat), session: statsFloatSession, hasTimer: Boolean(statsFloatTimer),
  panelDestroyed: window.__panelDestroyed, panelKept: Boolean(sessionStatsView), tab
})`));

h.evalInContext(`sessionStatsView = null; sessionStatsSession = null; openStatsFloat();`);
const reopened = JSON.parse(h.evalInContext(`JSON.stringify({
  mounts: window.__statsMounts, hasView: Boolean(statsFloat),
  connected: Boolean(statsFloat && statsFloat.element && statsFloat.element.isConnected)
})`));

h.evalInContext(`statsFloat.element.remove();`);
const staleBefore = JSON.parse(h.evalInContext(`JSON.stringify({
  hasView: Boolean(statsFloat), connected: Boolean(statsFloat && statsFloat.element && statsFloat.element.isConnected)
})`));
h.evalInContext(`openStatsFloat();`);
const remounted = JSON.parse(h.evalInContext(`JSON.stringify({
  mounts: window.__statsMounts, hasView: Boolean(statsFloat),
  connected: Boolean(statsFloat && statsFloat.element && statsFloat.element.isConnected)
})`));
console.log("__RESULT__" + JSON.stringify({
  opened, polled, polledAgain, sameSessionClick, closed, reopened, staleBefore, remounted
}));
"""
    data = _node_script(script)
    assert data["opened"]["mounts"] == 1
    assert data["opened"]["hosts"] == 1
    assert data["opened"]["hasView"] is True
    assert data["opened"]["hasTimer"] is True
    assert data["polled"]["refreshes"] >= 1
    assert data["polledAgain"]["refreshes"] >= 2
    assert data["sameSessionClick"]["mounts"] == 1
    assert data["sameSessionClick"]["refreshes"] >= 1
    assert data["sameSessionClick"]["hasView"] is True
    assert data["closed"]["hasView"] is False
    assert data["closed"]["session"] is None
    assert data["closed"]["hasTimer"] is False
    assert data["closed"]["panelDestroyed"] is False
    assert data["closed"]["panelKept"] is True
    assert data["closed"]["tab"] == "task"
    assert data["reopened"]["mounts"] == 2
    assert data["reopened"]["hasView"] is True
    assert data["reopened"]["connected"] is True
    assert data["staleBefore"]["hasView"] is True
    assert data["staleBefore"]["connected"] is False
    assert data["remounted"]["mounts"] == 3
    assert data["remounted"]["hasView"] is True
    assert data["remounted"]["connected"] is True


# ---------------------------------------------------------------------------
# L14: session/workspace switches clear textPreview
# ---------------------------------------------------------------------------


def test_l14_text_preview_cleared_on_session_and_workspace_switch():
    source = _read("app.js")
    feed_start = source.index("function renderFeed() {")
    feed_head = source[feed_start : feed_start + 900]
    assert "textPreview=null" in feed_head
    assert "function addWorkspaceName(name)" in source
    assert "textPreview=null" in source[source.index("function addWorkspaceName(name)") : source.index("function chooseWorkspaceFolder")]

    script = _PREAMBLE + r"""
loadApp();
const out = {};
out.session = JSON.parse(h.evalInContext(`(function(){
  sessions.length = 0;
  sessions.push({id:"s1",name:"S1",workspace:"/w",messages:[]});
  sessions.push({id:"s2",name:"S2",workspace:"/w",messages:[]});
  active = "s1"; isHome = false; renderedConversation = "s1"; tab = "files";
  textPreview = {file:"a.py", path:"/w/a.py", status:"ready", lines:["secret"]};
  active = "s2"; isHome = false;
  renderFeed();
  return JSON.stringify({textPreview});
})()`));
h.evalInContext(`
  textPreview = {file:"a.py", path:"/w/a.py", status:"ready", lines:["secret"]};
  tab = "task"; homeWorkspace = "/w"; workspaceNames = ["/w", "/other"];
`);
h.fireDocument("click", { target: clickTarget("pick-workspace", "/other") });
out.workspace = JSON.parse(h.evalInContext(`JSON.stringify({
  textPreview, homeWorkspace
})`));
console.log("__RESULT__" + JSON.stringify(out));
"""
    data = _node_script(script)
    assert data["session"]["textPreview"] is None
    assert data["workspace"]["textPreview"] is None
    assert data["workspace"]["homeWorkspace"] == "/other"


# ---------------------------------------------------------------------------
# L15: queue-send has an app-side handler in no-bridge/demo mode
# ---------------------------------------------------------------------------


def test_l15_queue_send_handled_without_bridge():
    source = _read("app.js")
    assert "case 'queue-send': {" in source

    script = _PREAMBLE + r"""
loadApp();
h.evalInContext(`
  sessions.length = 0;
  sessions.push({id:"demo",name:"Demo",workspace:"/w",messages:[],demo:true});
  active = "demo"; isHome = false; busy = false; queue = ["queued-1"];
  window.__sent = [];
  window.send = function(text) { window.__sent.push(String(text)); };
  renderQueue();
`);
const markup = h.evalInContext(`document.getElementById("queue").innerHTML`);
h.fireDocument("click", { target: clickTarget("queue-send", "0") });
const result = JSON.parse(h.evalInContext(`JSON.stringify({
  queue, sent: window.__sent, queueHidden: document.getElementById("queue").hidden
})`));
console.log("__RESULT__" + JSON.stringify({markup, result}));
"""
    data = _node_script(script)
    assert 'data-do="queue-send"' in data["markup"]
    assert data["result"]["queue"] == []
    assert data["result"]["sent"] == ["queued-1"]
    assert data["result"]["queueHidden"] is True
