"""1.2.5-1221 UI experience regressions.

Covers configured-provider picker filtering, completed-turn process collapse
and summary stats, tighter process styling, desktop splash welcome rotation,
and thinking_ms persistence in the bridge.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
HARNESS = ROOT / "backend" / "tests" / "fixtures" / "phase3_harness.js"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _node_script(script: str, timeout: int = 45) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, "-e", "(async()=>{\n" + script + "\n})().catch(err=>{console.error(err);process.exit(1);});"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    lines = [line for line in completed.stdout.splitlines() if line.startswith("__RESULT__")]
    assert lines, completed.stdout + completed.stderr
    return json.loads(lines[-1][len("__RESULT__") :])


def test_router_picker_lists_only_configured_enabled_providers():
    source = _read("model-picker.js")
    start = source.index("function pickerProviders()")
    end = source.index("\n// GLM / MiniMax", start)
    fn = source[start:end]
    assert "p&&p.enabled!==false&&p.api_key_configured===true" in fn

    script = f"""
const fn = {json.dumps(fn)};
const run = new Function("providerData", "providers", "providerModes", fn + "; return pickerProviders();");
const configured = [
  {{id:"a",name:"A",base_url:"https://a.example",protocol:"openai-chat",enabled:true,api_key_configured:true,models:[{{id:"m1"}}]}},
  {{id:"b",name:"B",base_url:"https://b.example",protocol:"openai-chat",enabled:true,api_key_configured:false,models:[{{id:"m2"}}]}},
  {{id:"c",name:"C",base_url:"https://c.example",protocol:"openai-chat",enabled:false,api_key_configured:true,models:[{{id:"m3"}}]}},
  {{id:"d",name:"D",base_url:"https://d.example",protocol:"openai-chat",enabled:true,api_key_configured:true,models:[]}},
  {{id:"e",name:"E",base_url:"https://e.example",protocol:"openai-chat",enabled:true,api_key_configured:true,models:[{{id:"m4"}},{{id:"m1"}}]}}
];
const result = run({{mode:"router",configured}}, [], {{}});
console.log("__RESULT__" + JSON.stringify(result));
"""
    data = _node_script(script)
    assert [p["id"] for p in data] == ["a", "e"]
    assert [m["id"] for m in data[0]["models"]] == ["m1"]
    assert [m["id"] for m in data[1]["models"]] == ["m4"]
    assert data[0]["models"][0]["protocol"] == "openai-chat"


_APP_PREAMBLE = f"""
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
for (const name of ["i18n.js", "app.js"]) h.loadScript(name);
"""


def test_completed_turn_collapses_with_summary_and_accumulated_thinking():
    script = _APP_PREAMBLE + r"""
const out = JSON.parse(h.evalInContext(`(function(){
  busy=false; activeRunMessage=null;
  const turn={userIndex:0,user:{text:"go"},assistants:[
    {index:1,message:{id:"m1",runId:"r1",runStatus:"completed",runDurationMs:335000,thinkingMs:12000,streaming:false,text:"中间回答",tools:[
      {id:"th1",type:"thinking",seconds:12,reasoning:"先看看"},
      {id:"e1",type:"tool",kind:"edit",label:"编辑 a.py",diff:{path:"a.py",plus:3,minus:1}},
      {id:"sh1",type:"tool",kind:"shell",label:"shell",command:"pytest"}
    ]}},
    {index:2,message:{id:"m2",runId:"r1",runStatus:"completed",runDurationMs:335000,thinkingMs:9000,streaming:false,text:"最终回答",tools:[
      {id:"th2",type:"thinking",seconds:9,reasoning:"再检查"},
      {id:"e2",type:"tool",kind:"write",label:"写入 b.py",diff:{path:"b.py",plus:2,minus:0}}
    ]}}
  ]};
  const state=assistantFlowState(turn);
  const stats=turnFoldStats(turn,state);
  const markup=turnAssistantMarkup(turn);
  const hiddenTurn={userIndex:0,user:{text:"go"},assistants:[
    {index:3,message:{id:"m3",runId:"r2",runStatus:"completed",runDurationMs:8000,thinkingMs:5000,streaming:false,text:"答案",tools:[
      {id:"s1",type:"tool",kind:"shell",label:"shell"}
    ]}}
  ]};
  const hiddenStats=turnFoldStats(hiddenTurn,assistantFlowState(hiddenTurn));
  const liveTurn={userIndex:0,user:{text:"go"},assistants:[
    {index:4,message:{id:"m4",runId:"r3",runStatus:"running",streaming:true,text:"进行中",tools:[
      {id:"th4",type:"thinking",seconds:2,reasoning:"思考",active:true}
    ]}}
  ]};
  const liveMarkup=turnAssistantMarkup(liveTurn);
  turnFoldOpenChoice.set(turnFoldKey(turn),{open:true,runId:turnFoldRunId(turn)});
  const expandedMarkup=turnAssistantMarkup(turn);
  resetConversationOverrides();
  const resetMarkup=turnAssistantMarkup(turn);
  return JSON.stringify({stats,markup,hiddenStats,liveMarkup,expandedMarkup,resetMarkup});
})()`));
console.log("__RESULT__" + JSON.stringify(out));
"""
    data = _node_script(script)
    stats = data["stats"]
    assert stats["elapsed"] == 335000
    assert stats["thinkingMs"] == 21000
    assert stats["toolCounts"] == {
        "write": 2,
        "shell": 1,
        "read": 0,
        "search": 0,
        "tool": 0,
    }
    assert stats["count"] == 2
    assert data["hiddenStats"]["thinkingMs"] == 5000

    markup = data["markup"]
    assert 'data-turn-process="collapsed"' in markup
    assert "turn-fold-summary" in markup
    assert 'aria-expanded="false"' in markup
    assert "5 分 35 秒" in markup
    assert "思考 21 秒" in markup
    assert "编辑 2 次" in markup
    assert "Shell 1 次" in markup
    assert markup.count("is-final-answer") == 1
    assert markup.index("turn-fold-summary") < markup.index("中间回答")
    assert "最终回答" in markup

    assert 'data-turn-process="live"' in data["liveMarkup"]
    assert "turn-fold-summary" not in data["liveMarkup"]
    assert 'data-turn-process="expanded"' in data["expandedMarkup"]
    assert 'aria-expanded="true"' in data["expandedMarkup"]
    assert 'data-turn-process="collapsed"' in data["resetMarkup"]


def test_bridge_keeps_thinking_ms_even_without_public_reasoning():
    bridge = _read("api-bridge.js")
    message_case = bridge.split('case "assistant.message":', 1)[1].split(
        'case "assistant.delta":', 1
    )[0]
    assert "message.thinkingMs = Number(data.thinking_ms);" in message_case
    assert message_case.index("message.thinkingMs = Number(data.thinking_ms);") < message_case.index(
        'if (typeof data.reasoning === "string" && data.reasoning)'
    )


def test_desktop_splash_rotates_many_welcome_lines_with_fade_and_stops_when_ready():
    html = _read("desktop-splash.html")
    pool = html.split("const WELCOME_LINES = [", 1)[1].split("];", 1)[0]
    lines = re.findall(r"'([^']+)'", pool)
    assert len(lines) >= 12
    for phrase in (
        "请坐和放宽",
        "有朋自远方来",
        "请耐心等待片刻",
        "首次启动需要较长时间",
        "我们正在为您准备 budian harness",
    ):
        assert any(phrase in line for line in lines), phrase
    assert "transition: opacity .55s ease, transform .55s ease;" in html
    assert ".startup-welcome.is-visible" in html
    assert "welcomeTimer = setTimeout(rotateWelcome, 4200);" in html
    assert "copy[0] === welcomeCurrent" in html
    assert "sameHex(proof, sha256Hex(token + ':' + nonce))" in html
    assert "if (outcome === 'verified')" in html
    ready_branch = html.split("if (ok) {", 1)[1].split("return;", 1)[0]
    assert "stopWelcome();" in ready_branch
    assert "location.replace(BACKEND + '/');" in ready_branch
    assert "首次启动约需 1 分钟" in html
    assert "后台服务仍未就绪" in html

    inline = html.split("<script>", 1)[1].split("</script>", 1)[0]
    script = f"""
const vm = require("node:vm");
const script = {json.dumps(inline)};
const timers = new Map();
let nextId = 1, now = 0, replaced = false;
const note = {{hidden:true,textContent:""}};
const makeClassList = () => {{
  const set = new Set();
  return {{add(n){{set.add(n);}},remove(n){{set.delete(n);}},contains(n){{return set.has(n);}}}};
}};
const welcome = {{textContent:"",classList:makeClassList()}};
let randomValues = [0.13,0.71,0.42,0.96,0.27,0.64,0.08,0.83,0.35,0.57,0.91,0.19,0.74,0.31,0.88,0.05,0.49];
let ri = 0;
const fakeMath = Object.create(Math);
fakeMath.random = () => randomValues[(ri++) % randomValues.length];
const sandbox = {{
  Math: fakeMath,
  Date: {{now: () => now}},
  console,
  fetch: () => new Promise(() => {{}}),
  setTimeout(fn, ms) {{ const id=nextId++; timers.set(id,{{fn,due:now+(Number(ms)||0)}}); return id; }},
  clearTimeout(id) {{ timers.delete(id); }},
  requestAnimationFrame(fn) {{ fn(); return 1; }},
  document: {{getElementById(id) {{ return id === "welcome" ? welcome : id === "note" ? note : null; }}}},
  location: {{replace() {{ replaced = true; }}}},
}};
vm.runInNewContext(script, sandbox, {{filename:"desktop-splash-inline.js"}});
const seen = [];
let fadeSeen = false;
const record = () => {{
  if (welcome.textContent && seen[seen.length-1] !== welcome.textContent) {{
    seen.push(welcome.textContent);
    if (!welcome.classList.contains("is-visible")) throw new Error("new welcome line is not visible");
  }}
}};
record();
let guard = 0;
while (seen.length < 6 && guard++ < 100) {{
  let best = null;
  for (const [id, timer] of timers) {{
    if (!best || timer.due < best.timer.due) best = {{id,timer}};
  }}
  if (!best) break;
  timers.delete(best.id);
  now = best.timer.due;
  best.timer.fn();
  if (!welcome.classList.contains("is-visible") && welcome.textContent) fadeSeen = true;
  record();
}}
console.log("__RESULT__" + JSON.stringify({{seen, replaced, fadeSeen, poolSize: {len(lines)}}}));
"""
    data = _node_script(script)
    assert data["poolSize"] >= 12
    assert len(data["seen"]) == 6
    assert all(line in lines for line in data["seen"])
    assert all(data["seen"][i] != data["seen"][i - 1] for i in range(1, len(data["seen"])))
    assert data["fadeSeen"] is True
    assert data["replaced"] is False

    # 后端就绪分支必须真正执行：停止欢迎轮播、清掉计时器并跳转一次。
    ready_script = f"""
const vm = require("node:vm");
const script = {json.dumps(inline)};
const timers = new Map();
let nextId = 1, now = 0, replaced = null;
const note = {{hidden:true,textContent:""}};
const makeClassList = () => {{
  const set = new Set();
  return {{add(n){{set.add(n);}},remove(n){{set.delete(n);}},contains(n){{return set.has(n);}}}};
}};
const welcome = {{textContent:"",classList:makeClassList()}};
const sandbox = {{
  Math,
  Date: {{now: () => now}},
  console,
  fetch: () => Promise.resolve({{ok:true,status:200}}),
  setTimeout(fn, ms) {{ const id=nextId++; timers.set(id,{{fn,due:now+(Number(ms)||0)}}); return id; }},
  clearTimeout(id) {{ timers.delete(id); }},
  requestAnimationFrame(fn) {{ fn(); return 1; }},
  document: {{getElementById(id) {{ return id === "welcome" ? welcome : id === "note" ? note : null; }}}},
  location: {{replace(url) {{ replaced = url; }}}},
}};
vm.runInNewContext(script, sandbox, {{filename:"desktop-splash-ready.js"}});
setTimeout(() => {{
  console.log("__RESULT__" + JSON.stringify({{
    replaced, visible: welcome.classList.contains("is-visible"),
    timers: timers.size, text: welcome.textContent,
  }}));
}}, 20);
"""
    ready = _node_script(ready_script)
    assert ready["replaced"] == "http://127.0.0.1:8787/"
    assert ready["visible"] is False
    assert ready["timers"] == 0


def test_process_spacing_and_fold_styles():
    css = _read("zd-conversation.css")
    slots = css.split("#conversation > .turn.assistant-turn > .turn-slot + .turn-slot", 1)[1].split("}", 1)[0]
    assert "margin-top: 6px;" in slots
    final = css.split(
        "#conversation > .turn.assistant-turn > .turn-slot.answers-slot.is-final-answer", 1
    )[1].split("}", 1)[0]
    assert "margin-top: 12px;" in final
    steps = css.split("#conversation .run-trace-steps {", 1)[1].split("}", 1)[0]
    assert "gap: 4px;" in steps and "margin: 6px 0 0;" in steps
    assert '.assistant-turn[data-turn-process="collapsed"] > .trace-slot' in css
    assert '.assistant-turn[data-turn-process="collapsed"] > .answers-slot:not(.is-final-answer)' in css
    assert "#conversation .turn-fold-summary {" in css


def test_prompt_height_resets_when_text_is_cleared_programmatically():
    source = _read("app.js")
    assert "function resizePrompt(){" in source
    assert "prompt.style.height='auto';" in source
    assert "if(queuedText===undefined){$('prompt').value='';resizePrompt();}" in source
    assert "$('prompt').value='';resizePrompt();" in source
    # Draft switching and queued-message editing must reset the inline height too.
    assert "$('prompt').value=queue.splice(Number(value),1)[0];resizePrompt();" in source
    assert "$('prompt').value=typeof window.BudianClientStore?.getDraft==='function'?window.BudianClientStore.getDraft(key):(promptDrafts.get(key)||'');\n  resizePrompt();" in source

    start = source.index("function resizePrompt(){")
    end = source.index("\n}\n$('prompt').addEventListener('input'", start) + 2
    fn = source[start:end]
    script = f"""
const fn = {json.dumps(fn)};
const prompt = {{value:"", scrollHeight:40, style:{{height:"160px"}}}};
Object.defineProperty(prompt, "scrollHeight", {{get() {{ return prompt.value ? 160 : 40; }}}});
const run = new Function("$", "getComputedStyle", fn + "; return resizePrompt;");
const resize = run(() => prompt, () => ({{lineHeight:"21px"}}));
resize();
const cleared = prompt.style.height;
prompt.value = "很多行很多行";
prompt.style.height = "160px";
resize();
const grown = prompt.style.height;
prompt.value = "";
resize();
const restored = prompt.style.height;
console.log("__RESULT__" + JSON.stringify({{cleared, grown, restored}}));
"""
    data = _node_script(script)
    assert data["cleared"] == "40px"
    assert data["grown"] == "160px"
    assert data["restored"] == "40px"


def test_context_capsule_previews_show_their_own_live_data():
    source = _read("app.js")
    assert "function statusPreviewForChip(chip)" in source
    assert "statusHost?.addEventListener('pointerover'" in source
    assert "const target=statusPreviewForChip(chip);" in source
    assert "renderStatusPreview(target)" in source
    assert "statusPreviewClock=setInterval" in source
    assert "renderStatusPreview(statusPreviewTarget)" in source
    assert "panel.dataset.preview=target;" in source
    assert "el.closest('#contextStrip')&&statusPreviewOpen)renderStatusPreview(statusPreviewForChip(el))" in source

    script = _APP_PREAMBLE + r"""
function readPreview(){
  return h.evalInContext(`JSON.stringify({
    preview: $('statusPreview').dataset.preview,
    html: $('statusPreview').innerHTML,
    hidden: $('statusPreview').hidden,
    clock: Boolean(statusPreviewClock)
  })`);
}
const mapping = JSON.parse(h.evalInContext(`JSON.stringify([
  {classList:{contains:c=>['context-chip','goal-chip'].includes(c)}},
  {classList:{contains:c=>['context-chip','change-chip'].includes(c)}},
  {classList:{contains:c=>['context-chip','activity-chip'].includes(c)}},
  {classList:{contains:c=>c==='context-chip'}}
].map(chip=>statusPreviewForChip(chip)))`));
h.evalInContext(`(function(){
  const now=Date.now();
  sessions=[{id:'real-1',name:'Real',workspace:'/workspace',demo:false,messages:[
    {role:'user',text:'做点事'},
    {role:'assistant',runId:'run-1',runStatus:'completed',streaming:false,text:'完成',tools:[
      {id:'e1',type:'tool',kind:'edit',file:'src/a.py',diff:{path:'src/a.py',plus:4,minus:2}}
    ]}
  ],goal:{text:'把真实目标做完',status:'active',started_at:now-125000}}];
  active='real-1';isHome=false;busy=false;activeRunMessage=null;runStartedAt=null;tab='task';
  window.__budianApiBridge={};window.send=function bridgeSend(){};
  agentOverview={agents:[
    {agent_id:'ag-1',name:'调研子代理',status:'running',started_at:now-65000,description:'核对实时数据'}
  ],background:[
    {id:'bg-1',command:'sleep 30',cwd:'/workspace',started_at:now-30000}
  ],at:now};
  statusPreviewOpen=true;
  renderStatusPreview('goal');
})()`);
const goal = JSON.parse(readPreview());
h.evalInContext(`renderStatusPreview('file')`);
const file = JSON.parse(readPreview());
h.evalInContext(`renderStatusPreview('agents')`);
const agents = JSON.parse(readPreview());
h.evalInContext(`renderStatusPreview('task')`);
const task = JSON.parse(readPreview());
h.evalInContext(`renderStatusPreview('agents')`);
h.evalInContext(`agentOverview.background[0].command='sleep 99'; 1`);
await h.advance(1000);
const refreshed = JSON.parse(readPreview());
h.evalInContext(`statusPreviewOpen=false; renderStatusPreview(); 1`);
const closed = JSON.parse(readPreview());
console.log("__RESULT__" + JSON.stringify({mapping,goal,file,agents,task,refreshed,closed}));
"""
    data = _node_script(script)
    assert data["mapping"] == ["goal", "file", "agents", "task"]

    goal = data["goal"]
    assert goal["preview"] == "goal" and goal["hidden"] is False and goal["clock"] is True
    assert "把真实目标做完" in goal["html"]
    assert "正在推进" in goal["html"] and "打开目标" in goal["html"]
    assert "2 分" in goal["html"]
    assert "To Do 计划" not in goal["html"]

    file = data["file"]
    assert file["preview"] == "file"
    assert "src/a.py" in file["html"] and "a.py" in file["html"]
    assert "+4" in file["html"] and "−2" in file["html"]
    assert "打开文件" in file["html"] and 'data-do="file"' in file["html"]

    agents = data["agents"]
    assert agents["preview"] == "agents"
    assert "调研子代理" in agents["html"] and "核对实时数据" in agents["html"]
    assert "sleep 30" in agents["html"] and "后台任务" in agents["html"]
    assert "运行中" in agents["html"] and "打开子代理" in agents["html"]
    assert "To Do 计划" not in agents["html"]

    task = data["task"]
    assert task["preview"] == "task"
    assert "To Do 计划" in task["html"] and "当前目标" in task["html"]
    assert "打开右侧栏" in task["html"]

    assert "sleep 99" in data["refreshed"]["html"]
    assert "sleep 30" not in data["refreshed"]["html"]
    assert data["closed"]["clock"] is False


def test_desktop_sidebar_resize_and_collapse_controls():
    css = _read("zd-home-shell.css")
    html = _read("index.html")
    app = _read("app.js")

    assert "clamp(0px, var(--left, var(--zd-sidebar-width, 264px)), calc(100vw - 24px))" in css
    sidebar = css.split("#app > .sidebar {", 1)[1].split("}", 1)[0]
    assert "width: 100%;" in sidebar and "z-index: 2;" in sidebar
    brand_row = css.split("#app > .sidebar .brand-row {", 1)[1].split("}", 1)[0]
    assert "display: flex;" in brand_row and "position: absolute;" in brand_row
    assert "right: 8px;" in brand_row and "z-index: 4;" in brand_row
    resize = css.split("#app > .sidebar .resize-left {", 1)[1].split("}", 1)[0]
    assert "width: 10px;" in resize and "right: 0;" in resize
    assert "#app > .sidebar .resize-left::after {" in css
    assert "body.resizing-panel" in css
    assert "display: none;" in css.split("@media (hover: none) and (pointer: coarse) {", 1)[1]

    assert 'class="resize resize-left" id="leftGrip"' in html
    assert 'data-do="sidebar"' in html
    assert "SIDEBAR_WIDTH_KEY='budian-sidebar-width'" in app
    assert "SIDEBAR_COLLAPSE_WIDTH=88,SIDEBAR_VIEWPORT_GUTTER=24" in app
    assert "function sidebarWidthBounds()" in app
    assert "if(current<SIDEBAR_COLLAPSE_WIDTH)" in app
    assert "$('app').classList.add('hide-left');" in app
    assert "if(id==='leftGrip'&&(innerWidth<=650||matchMedia('(pointer: coarse)').matches))return;" in app
    assert "document.body.classList.add('resizing-panel')" in app
    assert "localStorage.setItem(SIDEBAR_WIDTH_KEY,String(current))" in app
    assert "case 'sidebar': $('app').classList.toggle('hide-left');updateDrawers();break;" in app

    # Width bounds follow the viewport; dragging below the threshold collapses.
    script = _APP_PREAMBLE + r"""
const drag = JSON.parse(h.evalInContext(`(function(){
  window.__style={};
  document.documentElement.style.setProperty=(name,value)=>{window.__style[name]=value;};
  const sidebar=document.querySelector('.sidebar');
  sidebar.getBoundingClientRect=()=>({width:300,height:500,left:0,top:0,right:300,bottom:500});
  const grip=$('leftGrip');
  const fire=(type,x)=>grip.dispatchEvent({type,button:0,pointerId:1,clientX:x,preventDefault(){}});
  fire('pointerdown',300); fire('pointermove',200);
  const narrowed=window.__style['--left'];
  fire('pointermove',1260);
  const widened=window.__style['--left'];
  fire('pointermove',-500);
  const minimum=window.__style['--left'];
  fire('pointerup',-500);
  const collapsed={
    left:window.__style['--left'],
    hidden:$('app').classList.contains('hide-left'),
    stored:localStorage.getItem('budian-sidebar-width')
  };
  $('app').classList.remove('hide-left');
  fire('pointerdown',300); fire('pointermove',400); fire('pointerup',400);
  const persisted={
    left:window.__style['--left'],
    hidden:$('app').classList.contains('hide-left'),
    stored:localStorage.getItem('budian-sidebar-width')
  };
  return JSON.stringify({narrowed,widened,minimum,collapsed,persisted});
})()`));
console.log("__RESULT__" + JSON.stringify({
  bounds: JSON.parse(h.evalInContext(`JSON.stringify(sidebarWidthBounds())`)),
  widths: JSON.parse(h.evalInContext(`JSON.stringify([
    clampWidth(0, ...sidebarWidthBounds()),
    clampWidth(300, ...sidebarWidthBounds()),
    clampWidth(9999, ...sidebarWidthBounds()),
    clampWidth(NaN, ...sidebarWidthBounds())
  ])`)),
  drag,
}));
"""
    data = _node_script(script)
    assert data["bounds"] == [24, 1256]
    assert data["widths"] == [24, 300, 1256, 24]
    drag = data["drag"]
    assert drag["narrowed"] == "200px"
    assert drag["widened"] == "1256px"
    assert drag["minimum"] == "24px"
    assert drag["collapsed"] == {"left": "300px", "hidden": True, "stored": None}
    assert drag["persisted"] == {"left": "400px", "hidden": False, "stored": "400"}


def test_timeline_wave_rail_is_prominent_with_idle_motion():
    css = _read("zd-home-shell.css")
    app = _read("app.js")
    timeline = css.split("#app.chat-mode > .main > .stage .timeline {", 1)[1].split("}", 1)[0]
    assert "width: 36px;" in timeline
    assert "border: 1px solid var(--zd-border);" in timeline
    assert "border-radius: 999px;" in timeline
    assert "backdrop-filter" not in css
    mark = css.split("#app.chat-mode > .main > .stage .timeline .jump-mark::before {", 1)[1].split("}", 1)[0]
    assert "width: 26px;" in mark and "height: 4px;" in mark
    assert "animation: zd-timeline-wave 2.6s ease-in-out infinite;" in mark
    assert "animation-delay: calc(var(--timeline-index, 0) * -0.18s);" in mark
    assert "will-change: transform;" in mark
    keyframes = css.split("@keyframes zd-timeline-wave {", 1)[1].split("@media", 1)[0]
    for phase in ("scaleX(0.28)", "scaleX(0.95)", "scaleX(0.5)", "scaleX(0.78)"):
        assert phase in keyframes
    hover = css.split(
        "#app.chat-mode > .main > .stage .timeline .jump-mark[aria-expanded=\"true\"]::before {",
        1,
    )[1].split("}", 1)[0]
    assert "animation: none;" in hover
    assert "@container conversation (min-width: 600px)" in css
    assert "padding-left: 54px;" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert 'style="--timeline-index:\'+index+\'"' in app
