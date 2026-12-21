"""Phase 3 UI audit regressions (M18-M20, L10-L13).

Static source contracts + Node VM behavior checks for the settings page,
provider marks, session-stats panel and theme label contrast.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "dist"


def _read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def _node(code: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    completed = subprocess.run(
        [node, "-e", code], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(completed.stdout.strip().splitlines()[-1])


def _relative_luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(foreground: str, background: str) -> float:
    a = _relative_luminance(foreground)
    b = _relative_luminance(background)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _root_tokens(css: str) -> dict[bool, dict[str, str]]:
    """按声明顺序解析 :root 与 :root[data-theme="dark"] 的最终有效 token。"""
    themes: dict[bool, dict[str, str]] = {False: {}, True: {}}
    for match in re.finditer(
        r'(?m)^:root(\[data-theme="dark"\])?\s*\{([^}]*)\}', css
    ):
        dark = bool(match.group(1))
        for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", match.group(2)):
            themes[dark][name] = value.strip()
    return themes


# ---------------------------------------------------------------------------
# M18: cache prewarm failure must not cause a request/render storm
# ---------------------------------------------------------------------------


def test_cache_prewarm_failure_is_bounded_and_recoverable():
    source = _read("settings-page.js")
    start = source.index("const cachePrewarm=")
    end = source.index("function renderModelSettings(){", start)
    block = source[start:end]
    assert "cachePrewarmInFlight" in block
    assert "cachePrewarm.error" in block
    assert "if(cachePrewarm.enabled===null)loadCachePrewarm();" not in source
    assert "loadAndRenderCachePrewarm" in source

    script = f"""
const settingsTab='模型';
const settingsPageHost={{hidden:false}};
function $(id){{ return id==='settingsPage'?settingsPageHost:null; }}
let renderCalls=0;
function renderSettings(){{renderCalls++;}}
function toast(){{}}
function button(doName,label){{return '<button data-do="'+doName+'">'+label+'</button>';}}
function t(s,p){{return s;}}
let fetches=0, fail=true;
function providerApi(url,options){{
  fetches++;
  return Promise.resolve(fail?{{ok:false,status:500,data:null}}:{{ok:true,status:200,data:{{enabled:true}}}});
}}
{block}
(async()=>{{
  loadAndRenderCachePrewarm();
  for(let i=0;i<25;i++){{cachePrewarmMarkup(); await Promise.resolve();}}
  await new Promise(r=>setTimeout(r,15));
  const first={{fetches,error:cachePrewarm.error,loading:cachePrewarm.loading,enabled:cachePrewarm.enabled,renderCalls}};
  for(let i=0;i<20;i++){{cachePrewarmMarkup();}}
  await new Promise(r=>setTimeout(r,15));
  const afterMarkup={{fetches,renderCalls}};
  fail=false;
  loadAndRenderCachePrewarm(true);
  await new Promise(r=>setTimeout(r,15));
  const recovered={{fetches,error:cachePrewarm.error,loading:cachePrewarm.loading,enabled:cachePrewarm.enabled,renderCalls}};
  console.log(JSON.stringify({{first,afterMarkup,recovered}}));
}})();
"""
    data = _node(script)
    assert data["first"]["fetches"] == 1
    assert data["first"]["error"] is True
    assert data["first"]["loading"] is False
    assert data["first"]["enabled"] is None
    assert data["first"]["renderCalls"] <= 1
    # Re-rendering the failed card must not issue more GETs.
    assert data["afterMarkup"]["fetches"] == 1
    assert data["afterMarkup"]["renderCalls"] <= 1
    # Explicit retry recovers and disables the automatic path afterwards.
    assert data["recovered"]["fetches"] == 2
    assert data["recovered"]["error"] is False
    assert data["recovered"]["enabled"] is True


def test_cache_prewarm_markup_exposes_retry_and_never_loops():
    source = _read("settings-page.js")
    assert "if(action==='retry-cache-prewarm'){loadAndRenderCachePrewarm(true);return true;}" in source
    assert "if(cachePrewarm.enabled===null&&!cachePrewarm.loading&&!cachePrewarm.error)loadAndRenderCachePrewarm();" in source
    assert "button('retry-cache-prewarm',t('重新读取'),undefined,'secondary')" in source
    # On failure the card stays mounted and no unconditional render loop is scheduled.
    assert "catch(error){toast(t('保存失败：{detail}',{detail:error.message}));}" in source
    assert "async function loadCachePrewarm()" not in source


# ---------------------------------------------------------------------------
# M19: crypto.randomUUID() fallback for insecure LAN HTTP
# ---------------------------------------------------------------------------


def test_random_uuid_falls_back_when_random_uuid_unavailable():
    source = _read("settings-page.js")
    assert "'provider-'+crypto.randomUUID()" not in source
    assert "'provider-'+randomUUID()" in source
    fn = source[
        source.index("function randomUUID()") : source.index("function startProviderPresetDraft")
    ]
    script = f"""
const vm=require('vm');
const fnSource={json.dumps(fn)};
function run(cryptoValue){{
  const sandbox={{}};
  if(cryptoValue!==undefined)sandbox.crypto=cryptoValue;
  vm.createContext(sandbox);
  return vm.runInContext(fnSource+'\\nrandomUUID()', sandbox);
}}
const fixed={{getRandomValues(arr){{for(let i=0;i<arr.length;i++)arr[i]=i; return arr;}}}};
const throwing={{randomUUID(){{throw new Error('insecure');}},getRandomValues(){{throw new Error('nope');}}}};
const out={{
  missing: run(undefined),
  getRandom: run(fixed),
  disabled: run(throwing),
  unique: Array.from({{length:30}},()=>run(undefined)),
}};
console.log(JSON.stringify(out));
"""
    data = _node(script)
    pattern = re.compile(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
    )
    for key in ("missing", "getRandom", "disabled"):
        assert pattern.match(data[key]), (key, data[key])
    assert data["getRandom"].startswith("00010203-0405-46")
    assert len(set(data["unique"])) >= 29


# ---------------------------------------------------------------------------
# M20: unsaved provider Name / Base URL / protocol drafts survive re-renders
# ---------------------------------------------------------------------------


def test_provider_drafts_survive_rerenders_and_provider_switches():
    source = _read("settings-page.js")
    # Every render starts by stashing the mounted form into the draft/cache.
    assert (
        "function renderSettings() {\n"
        "  if(onboardingStep==='provider'&&setupProviderEditing){renderSetupProvider();return;}\n"
        "  stashProviderForm();" in source
    )
    # Switching providers stashes first; successful save / delete / close clear cache.
    assert "if(action==='settings-provider'){if(!settingsBusy&&settingsSelectedProviderId!==value){stashProviderForm();selectSettingsProvider(value);renderSettings();}return true;}" in source
    assert "if(settingsSelectedProviderId!==value){stashProviderForm();selectSettingsProvider(value);renderSettings();}" in source
    assert "providerDraftCache.delete(p.id);" in source
    assert "providerDraftCache.clear();" in source

    start = source.index("function selectSettingsProvider(id){")
    end = source.index("function formatContextWindow", start)
    block = source[start:end]
    script = f"""
let settingsSelectedProviderId=null, settingsDraft=null;
const providerDraftCache=new Map();
function modelEffortLevels(m){{return [...(m.efforts||[])];}}
const providerData={{configured:[
  {{id:'p1',name:'P1',base_url:'https://p1.example',protocol:'openai-chat',enabled:true,api_key_configured:true,models:[{{id:'m1'}}]}},
  {{id:'p2',name:'P2',base_url:'https://p2.example',protocol:'openai-chat',enabled:true,api_key_configured:true,models:[{{id:'m2'}}]}}
]}};
const form={{dataset:{{providerId:'p1'}},elements:{{name:{{value:'Draft P1'}},base_url:{{value:'https://draft.example'}},protocol:{{value:'anthropic'}}}}}};
function $(id){{return id==='providerForm'?form:null;}}
{block}
selectSettingsProvider('p1');
stashProviderForm();
const cached={{...providerDraftCache.get('p1')}};
selectSettingsProvider('p2');
const p2={{name:settingsDraft.name,base_url:settingsDraft.base_url}};
const formBefore=form.dataset.providerId;
selectSettingsProvider('p1');
const restored={{name:settingsDraft.name,base_url:settingsDraft.base_url,protocol:settingsDraft.protocol}};
// A stale form belonging to another provider must never overwrite the active draft.
form.dataset.providerId='p2';
form.elements.name.value='STALE';
form.elements.base_url.value='https://stale.example';
stashProviderForm();
const afterStale={{name:settingsDraft.name,base_url:settingsDraft.base_url,protocol:settingsDraft.protocol,cache:{{...providerDraftCache.get('p1')}}}};
console.log(JSON.stringify({{cached,p2,formBefore,restored,afterStale}}));
"""
    data = _node(script)
    assert data["cached"] == {
        "name": "Draft P1",
        "base_url": "https://draft.example",
        "protocol": "anthropic",
    }
    assert data["p2"] == {"name": "P2", "base_url": "https://p2.example"}
    assert data["restored"] == {
        "name": "Draft P1",
        "base_url": "https://draft.example",
        "protocol": "anthropic",
    }
    assert data["afterStale"]["name"] == "Draft P1"
    assert data["afterStale"]["base_url"] == "https://draft.example"
    assert data["afterStale"]["cache"]["name"] == "Draft P1"


# ---------------------------------------------------------------------------
# L10: English i18n coverage
# ---------------------------------------------------------------------------


def test_settings_page_missing_english_keys_are_present():
    source = _read("settings-page.js")
    for pair in (
        "'保存失败：{detail}':'Save failed: {detail}'",
        "'添加一个 API 以使用':'Add an API to get started'",
        "'跳过':'Skip'",
        "'无法读取缓存预热状态。':'Cannot read cache prewarm status.'",
    ):
        assert pair in source, pair


def test_session_stats_labels_are_localized():
    source = _read("session-stats.js")
    for key in (
        "统计", "关闭统计", "用时", "步骤", "改动文件", "总", "输入", "缓存",
        "上下文", "上下文用量", "tokens/秒", "命中", "轮次", "压缩",
        "对话统计", "统计读取失败", "统计读取失败：{detail}", "读取统计中…",
    ):
        assert f"tr('{key}')" in source or f"tr('{key}'," in source, key
    # Bare hard-coded markup labels should not remain.
    for literal in (">统计<", "aria-label=\"关闭统计\"", ">用时<", ">改动文件<", ">上下文用量<"):
        assert literal not in source, literal
    # Existing app.js translations cover the shared base words left to app.js.
    app = _read("app.js")
    assert "'输出':'Output'" in app
    assert "'思考':'Thought'" in app

    script = f"""
const vm=require('vm');
const registered={{}};
const sandbox={{window:{{i18nRegister:o=>Object.assign(registered,o),fetch:()=>{{}}}}}};
vm.runInNewContext({json.dumps(source)}, sandbox);
const required=['统计','关闭统计','用时','步骤','改动文件','总','输入','缓存','上下文','上下文用量','tokens/秒','命中','轮次','压缩','对话统计','统计读取失败','统计读取失败：{{detail}}','读取统计中…'];
const missing=required.filter(k=>!registered[k]||registered[k]===k||/[\u4e00-\u9fff]/.test(registered[k]));
console.log(JSON.stringify({{registered,missing}}));
"""
    data = _node(script)
    assert data["missing"] == []


# ---------------------------------------------------------------------------
# L11: light-theme enabled / pressed labels reach readable contrast
# ---------------------------------------------------------------------------


def test_settings_theme_labels_use_readable_contrast():
    css = _read("model-picker.css")
    ui = _read("ui.css")
    tokens = _root_tokens(ui)
    for dark in (False, True):
        theme = tokens[dark]
        for name in ("--accent-text", "--accent-bg", "--hint", "--soft"):
            assert re.fullmatch(r"#[0-9a-fA-F]{6}", theme.get(name, "")), (
                name,
                theme.get(name),
            )
        ratio = _contrast(theme["--accent-text"], theme["--accent-bg"])
        assert ratio >= 4.5, f"theme dark={dark} accent-text/accent-bg {ratio:.2f}:1"
        hint_ratio = _contrast(theme["--hint"], theme["--soft"])
        assert hint_ratio >= 4.5, f"theme dark={dark} hint/soft {hint_ratio:.2f}:1"

    enabled = re.search(
        r"\.settings-page \.model-enabled-state\s*\{([^}]*)\}", css, re.S
    )
    pressed = re.search(
        r'\.settings-page \.model-economy-toggle\[aria-pressed="true"\]\s*\{([^}]*)\}',
        css,
        re.S,
    )
    off = re.search(
        r"\.settings-page \.model-enabled-state\.off\s*\{([^}]*)\}", css, re.S
    )
    assert enabled and pressed and off
    enabled_body = re.sub(r"\s+", "", enabled.group(1))
    pressed_body = re.sub(r"\s+", "", pressed.group(1))
    off_body = re.sub(r"\s+", "", off.group(1))
    assert "color:var(--accent-text,var(--accent))" in enabled_body
    assert "background:var(--accent-bg)" in enabled_body
    assert "font-size:var(--fs-11)" in enabled_body
    assert "color:var(--accent-text,var(--accent))" in pressed_body
    assert "background:var(--accent-bg)" in pressed_body
    assert "color:var(--hint)" in off_body
    assert "background:var(--soft)" in off_body


# ---------------------------------------------------------------------------
# L12: saved DeepSeek preset keeps the dsh icon after its id becomes random
# ---------------------------------------------------------------------------


def test_provider_mark_detects_deepseek_by_host():
    source = _read("model-picker.js")
    mark = source[
        source.index("function providerMark(provider,hideInitial)") : source.index(
            "function pickerNotice()"
        )
    ]
    assert "providerHostname(provider.url||provider.base_url)==='api.deepseek.com'" in mark
    helpers = source[
        source.index("function providerHostname(url)") : source.index(
            "function isDeepSeek1214Model("
        )
    ]
    script = f"""
function escapeHTML(value){{return String(value);}}
{helpers}
{mark}
const result={{
  savedDeepSeek: providerMark({{id:'provider-random-id',name:'DeepSeek',base_url:'https://api.deepseek.com/v1',protocol:'openai-chat'}},true),
  custom: providerMark({{id:'provider-other',name:'Custom',base_url:'https://example.com/v1'}},true),
  go: providerMark({{id:'provider-go',name:'OpenCode Go',base_url:'https://opencode.ai/inference/go'}},true),
  glm: providerMark({{id:'provider-glm',name:'GLM',base_url:'https://open.bigmodel.cn/api/paas/v4'}},true),
}};
console.log(JSON.stringify(result));
"""
    data = _node(script)
    assert "assets/dsh.svg" in data["savedDeepSeek"]
    assert data["custom"] == ""
    assert "assets/opencode.svg" in data["go"]
    assert "assets/glm.svg" in data["glm"]


# ---------------------------------------------------------------------------
# L13: floating stats close event carries variant and removes empty host
# ---------------------------------------------------------------------------


def test_session_stats_close_dispatches_variant_and_cleans_floating_host():
    source = _read("session-stats.js")
    script = f"""
const vm=require('vm');
const registered={{}};
class FakeEvent{{constructor(type,opts){{this.type=type;Object.assign(this,opts||{{}});}}}}
class FakeNode {{
  constructor(tag){{this.tag=tag;this.attributes={{}};this.childNodes=[];this.parentNode=null;this.listeners={{}};this.className='';this._innerHTML='';this.style={{}};}}
  setAttribute(k,v){{this.attributes[k]=String(v);}}
  getAttribute(k){{return Object.prototype.hasOwnProperty.call(this.attributes,k)?this.attributes[k]:null;}}
  set innerHTML(v){{this._innerHTML=String(v);}}
  get innerHTML(){{return this._innerHTML;}}
  appendChild(n){{n.parentNode=this;this.childNodes.push(n);return n;}}
  removeChild(n){{const i=this.childNodes.indexOf(n);if(i>=0)this.childNodes.splice(i,1);n.parentNode=null;return n;}}
  addEventListener(type,fn){{(this.listeners[type]=this.listeners[type]||[]).push(fn);}}
  dispatchEvent(ev){{events.push({{type:ev.type,detail:ev.detail,hostAttached:Boolean(this.parentNode),bubbles:ev.bubbles}});return true;}}
  querySelector(sel){{
    if(sel==='.session-stats-close'){{
      if(!this._closeBtn){{this._closeBtn=new FakeNode('button');this._closeBtn.listeners={{}};}}
      return this._closeBtn;
    }}
    return null;
  }}
  querySelectorAll(){{return [];}}
}}
const events=[];
const document={{createElement:tag=>new FakeNode(tag)}};
const appDict={{'输出':'Output','思考':'Thought'}};
function t(s,p){{
  let v=registered[s];
  if(v===undefined)v=appDict[s];
  if(v===undefined)v=s;
  return String(v).replace(/\\{{(\\w+)\\}}/g,(m,k)=>p&&Object.prototype.hasOwnProperty.call(p,k)?String(p[k]):m);
}}
const sandbox={{window:{{i18nRegister:o=>Object.assign(registered,o),t:typeof t==='function'?t:undefined}},document,Event:FakeEvent,CustomEvent:FakeEvent,Uint8Array,Math,Number,isFinite,Array,String,Promise}};
// Expose global t on the script's global object (the IIFE receives window).
sandbox.window.t=t;
sandbox.window.document=document;
vm.createContext(sandbox);
vm.runInNewContext({json.dumps(source)}, sandbox);
const Stats=sandbox.window.BudianSessionStats;
const body=new FakeNode('body');
const floatHost=new FakeNode('div');body.appendChild(floatHost);
const floating=Stats.mount(floatHost,'sess-1',()=>Promise.resolve({{steps:1}}),{{variant:'floating'}});
const floatingHtml=floating.element.innerHTML;
floating.element.querySelector('.session-stats-close').listeners.click[0]();
const floatingRemoved=floatHost.parentNode===null;
const panelHost=new FakeNode('div');body.appendChild(panelHost);
const panel=Stats.mount(panelHost,'sess-2',()=>Promise.resolve({{steps:2}}),{{}});
panel.element.querySelector('.session-stats-close').listeners.click[0]();
const panelKept=panelHost.parentNode===body && panelHost.childNodes.length===0;
console.log(JSON.stringify({{
  variant:floating.element.getAttribute('data-variant'),
  ariaLabel:floating.element.getAttribute('aria-label'),
  events,
  floatingRemoved,
  panelKept,
  html:floatingHtml,
}},));
"""
    data = _node(script)
    assert data["variant"] == "floating"
    assert data["ariaLabel"] == "Conversation stats"
    assert data["floatingRemoved"] is True
    assert data["panelKept"] is True
    assert len(data["events"]) == 2
    first, second = data["events"]
    assert first["type"] == "budian:session-stats-close"
    assert first["bubbles"] is True
    assert first["detail"] == {"sessionId": "sess-1", "variant": "floating"}
    assert first["hostAttached"] is True, "event must bubble before the host is detached"
    assert second["detail"] == {"sessionId": "sess-2", "variant": "panel"}
    # English panel copy when the shared dictionary is active.
    for english in (
        "Stats", "Duration", "Steps", "Files changed", "Total", "Input", "Output",
        "Thought", "Cached", "Context", "Context usage", "tokens/s", "Cache hit",
        "Runs", "Compactions",
    ):
        assert english in data["html"], english
    for chinese in ("统计", "用时", "改动文件", "上下文", "轮次", "压缩"):
        assert chinese not in data["html"], chinese
