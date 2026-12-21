"use strict";

// i18n：模型选择器界面文案的英文词典（key 为中文原文；zh 为默认语言时 t() 原样返回）。
// i18n.js 是首个 defer 脚本，先于本文件执行，这里可直接调用注册。
if (typeof i18nRegister === 'function') i18nRegister({
  '模拟后端':'Mock backend','DeepSeek 直连':'DeepSeek direct','OpenCode Go 直连':'OpenCode Go direct','自定义路由':'Custom routing',
  '正在读取模型…':'Loading models…','模型目录不可用':'Model catalog unavailable','选择模型':'Select model',
  '正在读取模型目录…':'Loading model catalog…','无法连接后端模型目录':'Cannot reach backend model catalog',
  '静态预览 · 不调用真实供应商':'Static preview · no real provider calls','模拟后端 · 不调用真实供应商':'Mock backend · no real provider calls',
  '后端模型目录不可用':'Backend model catalog unavailable','后端供应商配置不可用':'Backend provider configuration unavailable',
  '实时目录不可用，当前为后端预设':'Live catalog unavailable; showing backend presets',
  '后端预设目录，未验证当前账号可用性':'Backend preset catalog; account availability unverified',
  '模型选择器':'Model picker','没有可选模型':'No models available','管理供应商':'Manage providers','重新读取':'Retry',
  '切换供应商':'Switch provider','选择供应商':'Choose provider','供应商':'Providers','模型':'Models','可用模型':'Available models',
  '视觉':'Vision','还没有模型':'No models yet','思考强度':'Thinking intensity',
  '前往设置':'Go to settings',
  '此模型未配置思考强度':'No thinking tiers configured for this model','OpenCode Go 额度':'OpenCode Go quota',
  '此运行模式不提供 Go 额度':'Go quota is not available in this mode','后端未配置 OpenCode Go API Key':'No OpenCode Go API key configured on the backend',
  '5h 窗口':'5h window','周额度':'Weekly','月额度':'Monthly','{name}已用额度':'{name} used quota','已用额度':'used quota',
  '后端未返回用量数据':'Backend returned no usage data','正在读取 Go 额度…':'Loading Go quota…','刷新':'Refresh',
  '即将重置':'Resetting soon','等待更新':'Awaiting update','{d}d {h}h 重置':'resets in {d}d {h}h','{h}h {m}m 重置':'resets in {h}h {m}m',
  '暂时无法读取 Go 额度':'Cannot read Go quota right now',
  '当前后端无法查询 Go 额度，请检查运行模式或凭据配置':'This backend cannot query Go quota; check mode or credentials',
  'Go 额度查询未通过鉴权':'Go quota query failed authentication'
});

// Runtime catalog and editable router configuration are distinct backend data.
const providerData={mode:'loading',catalog:null,configured:null,hasKey:false,source:null,request:null};
const quotaCache = new Map();
let pickerAnchor = null;
let pickerProviderId = null;
// 记住用户选过的模型、思考强度和供应商；只在显式选择时写入，刷新后由 pickerModel 恢复。
const MODEL_PREF_KEY='budian-model-preference';
let modelPreferenceRestored=false;
function readModelPreference(){
  if(window.BudianClientStore&&window.BudianClientStore.preferences&&typeof window.BudianClientStore.preferences.readModel==='function'){
    return window.BudianClientStore.preferences.readModel();
  }
  try{
    const saved=JSON.parse(localStorage.getItem(MODEL_PREF_KEY)||'null');
    if(!saved||typeof saved!=='object')return null;
    const modelId=typeof saved.model==='string'?saved.model.trim():'';
    if(!modelId)return null;
    return {
      model:modelId,
      effort:typeof saved.effort==='string'?saved.effort:'',
      providerId:typeof saved.providerId==='string'?saved.providerId:''
    };
  }catch{return null;}
}
function saveModelPreference(){
  if(!model)return;
  if(window.BudianClientStore&&window.BudianClientStore.preferences&&typeof window.BudianClientStore.preferences.writeModel==='function'){
    window.BudianClientStore.preferences.writeModel({model,effort,providerId:pickerProviderId||''});
  }else{
    try{localStorage.setItem(MODEL_PREF_KEY,JSON.stringify({model,effort,providerId:pickerProviderId||''}));}catch{}
  }
  modelPreferenceRestored=true;
}
window.saveModelPreference=saveModelPreference;
const providerModes={mock:t('模拟后端'),deepseek:t('DeepSeek 直连'),'opencode-go':t('OpenCode Go 直连'),router:t('自定义路由')};
const effortLabels = {none:'None',minimal:'Minimal',low:'Low',medium:'Medium',high:'High',xhigh:'Xhigh',max:'Max',ultra:'Ultra',persistent:'persistent'};
// [x%, y%, 头部直径, 亮度种子, 尾焰长度px]。v6：20 颗火箭里 4 颗是长而亮的主力（最长 82px），
// 其余短而淡；长短/亮度分层，密度够「雨」又不至于像一排白条。
const effortParticleSeeds = [
  [3,22,2.5,.42,24],[8,68,2.5,.56,38],[13,42,2.5,.48,28],[18,78,2.5,.38,18],
  [24,16,5,.74,82],[30,58,2.5,.60,42],[36,34,3.5,.52,32],[42,72,2.5,.44,24],
  [47,24,3.5,.72,72],[52,52,2.5,.58,40],[58,12,2.5,.40,20],[63,66,2.5,.52,34],
  [68,36,5,.70,80],[74,76,2.5,.46,26],[79,26,2.5,.62,46],[84,58,3.5,.54,34],
  [89,16,2.5,.42,24],[93,70,5,.72,76],[97,44,2.5,.50,32],[50,84,2.5,.36,18]
];
// 尾焰里甩出的火星：[y%, 直径px, 纵向漂移px]。纯氛围，不占火箭名额；v6 尺寸放大 0.5px。
const effortSparkSeeds = [
  [5,2.1,-2],[8,2.3,3],[12,2.1,-4],[15,2.5,2],[18,2.2,4],[22,2.5,3],[25,2.1,-3],[28,2.4,5],
  [32,2.1,4],[35,2.6,-2],[38,2.7,2],[41,2.2,-4],[44,2.7,-3],[47,2.1,1],[50,2.5,5],[52,2.3,-3],
  [55,2.1,2],[58,2.4,-4],[60,2.5,-4],[63,2.2,3],[66,2.3,-2],[69,2.3,-5],[72,2.1,2],[74,2.3,-5],
  [77,2.5,4],[79,2.7,2],[82,2.2,-1],[83,2.7,3],[86,2.1,2],[88,2.1,-3],[90,2.4,4],[92,2.1,-2],
  [94,2.6,-3],[96,2.3,2],[97,2.5,3],[99,2.1,-1],[20,2.9,3],[45,2.8,-2],[70,2.9,1],[95,2.8,-3]
];

function effortParticleMarkup(visibleSparks) {
  // --alpha 把种子亮度归一成 0.72–0.96，避免低档太淡/高档过曝齐平；
  // --tempo 是每颗的节奏倍率（0.86–1.31），--delay 错开相位。
  // 火星数量随档位成倍增加：超出当前可见数的先用 hidden 关掉（不参与动画）。
  const showSparks = visibleSparks == null ? effortSparkSeeds.length : visibleSparks;
  const rockets = effortParticleSeeds.map(([x,y,size,opacity,len],index)=>
    '<i style="--x:'+x+'%;--y:'+y+'%;--size:'+size+'px;--opacity:'+opacity+';--len:'+len+'px;--alpha:'+(0.72+(opacity-.4)*0.8).toFixed(2)+';--tempo:'+(0.86+((index*5)%7)*0.075).toFixed(2)+';--delay:-'+(index*.43).toFixed(2)+'s"></i>').join('');
  const sparks = effortSparkSeeds.map(([y,size,drift],index)=>
    '<b'+(index < showSparks ? '' : ' hidden')+' style="--y:'+y+'%;--size:'+size+'px;--drift:'+drift+'px;--spark-tempo:'+(0.5+((index*3)%7)*0.13).toFixed(2)+';--delay:-'+(index*.31).toFixed(2)+'s"></b>').join('');
  return rockets + sparks;
}

// 档位刻度与文字标签：两端各留半个拇指半径，保证圆点/文字与滑块中心对齐。
const EFFORT_THUMB = 28;
function effortStopOffset(index, count) {
  return count < 2 ? 0 : EFFORT_THUMB / 2 - EFFORT_THUMB * index / (count - 1);
}
function effortPosition(percent, offset) {
  return 'calc('+percent+'% '+(offset<0?'-':'+')+' '+Math.abs(offset)+'px)';
}
function effortStopsMarkup(levels, activeIndex) {
  if (!Array.isArray(levels) || levels.length < 2) return '';
  const pos = (index) => effortPosition(index / (levels.length - 1) * 100, effortStopOffset(index, levels.length));
  // ZCode shows only dot stops, no text labels under the track.
  return levels.map((level, index) =>
    '<i class="' + (index === activeIndex ? 'is-active ' : '') + (index <= activeIndex ? 'is-filled' : '') + '" data-index="' + index + '" style="left:' + pos(index) + '"></i>'
  ).join('');
}

async function providerApi(path,options={}) {
  const response=await fetch(path,{...options,cache:'no-store',credentials:'same-origin',redirect:'error',referrerPolicy:'no-referrer'});
  const data=response.ok?await response.json().catch(()=>null):null;
  return {ok:response.ok,status:response.status,data};
}

// 供应商 Key 引导（2026-12-20）：router 模式下如果没有任何「已启用 + 已配置 Key + 有模型」
// 的供应商，真实发送必然失败（无法解析模型供应商）。首页空闲时自动打开供应商设置步骤，
// 让用户先配置再聊天；首次启动流程、设置页、mock/preview 模式不受影响，且每次页面加载只引导一次。
let providerSetupAutoSettled=false;
let providerSetupAutoAttempts=0;
let providerSetupAutoTimer=null;
let providerSetupAutoGuardsInstalled=false;
const PROVIDER_SETUP_AUTO_DELAY=100;
const PROVIDER_SETUP_AUTO_MAX_ATTEMPTS=35;

function providerHasUsableKeyedProvider(){
  if(providerData.mode!=='router'||!Array.isArray(providerData.configured))return false;
  return providerData.configured.some(provider=>provider&&provider.enabled!==false&&provider.api_key_configured===true&&Array.isArray(provider.models)&&provider.models.length>0);
}

function markProviderSetupAutoSettled(){
  providerSetupAutoSettled=true;
  if(providerSetupAutoTimer){clearTimeout(providerSetupAutoTimer);providerSetupAutoTimer=null;}
}

// 用户主动打开设置/完成或跳过引导后，不再自动弹出引导（避免关闭设置后又被“复活”）。
function installProviderSetupAutoSettleGuards(){
  if(providerSetupAutoGuardsInstalled)return;
  if(typeof document==='undefined'||typeof document.addEventListener!=='function')return;
  providerSetupAutoGuardsInstalled=true;
  const selector='[data-do="settings"],[data-do="picker-settings"],[data-do="finish-api-setup"]';
  try{
    document.addEventListener('click',event=>{
      try{
        const target=event&&event.target&&typeof event.target.closest==='function'?event.target.closest(selector):null;
        if(target)markProviderSetupAutoSettled();
      }catch(_){/* ignore */}
    },true);
  }catch(_){/* ignore */}
  try{
    window.addEventListener('hashchange',()=>{
      try{if(location.hash==='#settings')markProviderSetupAutoSettled();}catch(_){/* ignore */}
    });
  }catch(_){/* ignore */}
}

function scheduleProviderSetupAutoRetry(){
  if(providerSetupAutoSettled||providerSetupAutoTimer)return;
  if(providerSetupAutoAttempts>=PROVIDER_SETUP_AUTO_MAX_ATTEMPTS){markProviderSetupAutoSettled();return;}
  providerSetupAutoAttempts+=1;
  providerSetupAutoTimer=setTimeout(()=>{
    providerSetupAutoTimer=null;
    try{attemptAutoOpenProviderSetup();}catch(_){/* ignore */}
  },PROVIDER_SETUP_AUTO_DELAY);
}

function attemptAutoOpenProviderSetup(){
  if(providerSetupAutoSettled)return;
  // 只在真实后端 router 模式引导；mock/preview/unavailable 等模式保持原样。
  if(providerData.mode!=='router'||!Array.isArray(providerData.configured))return;
  if(providerHasUsableKeyedProvider()){markProviderSetupAutoSettled();return;}
  // 最小无头测试沙箱可能缺少 DOM / 应用脚本全局：安静跳过，不报错、不残留定时器。
  const hasDom=typeof document!=='undefined'&&typeof document.getElementById==='function';
  const onboardingEl=hasDom?document.getElementById('onboarding'):null;
  if(!hasDom||!onboardingEl||typeof onboardingStep==='undefined'||typeof showApiSetup!=='function'){
    markProviderSetupAutoSettled();return;
  }
  // 启动加载动画进行中：稍后重试（加载结束会进入 welcome 或清空 onboardingStep）。
  if(onboardingStep==='loading'){scheduleProviderSetupAutoRetry();return;}
  // 设置页已打开：用户已在配置入口，不再弹引导，也不在其关闭后复活。
  const settingsEl=document.getElementById('settingsPage');
  if(settingsEl&&settingsEl.hidden===false){markProviderSetupAutoSettled();return;}
  // 引导已激活（welcome/provider）或 onboarding 可见：交给首次启动/已有引导，不重复弹。
  if(onboardingStep!==''||onboardingEl.hidden===false){markProviderSetupAutoSettled();return;}
  // 仅首页空闲时引导：会话中或运行中不打断用户。
  if(typeof isHome!=='undefined'&&isHome!==true){markProviderSetupAutoSettled();return;}
  if(typeof busy!=='undefined'&&busy===true){markProviderSetupAutoSettled();return;}
  markProviderSetupAutoSettled();
  try{onboardingStep='provider';}catch(_){/* ignore */}
  try{
    showApiSetup();
  }catch(_){
    // onboarding 渲染失败时退回设置页的供应商/模型页。
    try{
      if(typeof settingsTab!=='undefined')settingsTab='模型';
      if(typeof renderSettings==='function')renderSettings();
    }catch(_){/* ignore */}
  }
}

function maybeAutoOpenProviderSetup(){
  if(providerSetupAutoSettled)return;
  if(providerData.mode!=='router'||!Array.isArray(providerData.configured))return;
  if(providerHasUsableKeyedProvider()){markProviderSetupAutoSettled();return;}
  attemptAutoOpenProviderSetup();
}

function loadProviderData(retry=false) {
  if(providerData.request)return providerData.request;
  if(providerData.mode!=='loading'&&!retry)return Promise.resolve();
  providerData.request=(async()=>{
    try{
      const health=location.protocol==='file:'?{status:404}:await providerApi('/api/health');
      if(health.status===404||(health.ok&&!health.data)){providerData.mode='preview';return;}
      if(!health.ok||health.data?.ok!==true){providerData.mode='unavailable';return;}
      const mode=String(health.data.provider||'').replaceAll('_','-');
      providerData.mode=Object.hasOwn(providerModes,mode)?mode:'unavailable';
      providerData.hasKey=health.data.api_key_configured===true;
      if(providerData.mode==='unavailable')return;
      const [catalog,configured]=await Promise.allSettled([
        mode==='router'?null:providerApi('/api/models'),
        providerApi('/api/providers')
      ]);
      if(catalog.value?.ok&&Array.isArray(catalog.value.data?.models)){
        providerData.catalog=catalog.value.data.models;
        providerData.source=catalog.value.data.source;
      }
      if(configured.value?.ok&&Array.isArray(configured.value.data?.providers))providerData.configured=configured.value.data.providers;
    }catch{providerData.mode='unavailable';}
  })().finally(()=>{
    providerData.request=null;
    renderStrip();
    // 数据加载完成后再决定是否引导配置 Key（不阻塞加载，也不抛出到调用方）。
    try{maybeAutoOpenProviderSetup();}catch(_){/* ignore */}
  });
  return providerData.request;
}

function providerHostname(url) {
  try{return new URL(url).hostname.toLowerCase();}catch{return '';}
}

function isGoProvider(provider) {
  const url=provider.url||provider.base_url;
  return provider.id==='opencode'||provider.id==='opencode-go'||provider.preset==='opencode-go'||
    (providerHostname(url)==='opencode.ai'&&/^\/inference\/go(?:\/|$)/.test(new URL(url).pathname));
}

// oc / DeepSeek 官方模型名与 id 不变，仅静默升级；MiniMax 以第三方 id DeepSeek-Flash 自部署。
// 三者都指向 1214，仅在 UI 上给对应模型加“1214”尾标。
function isMiniMaxProvider(provider) {
  if(!provider)return false;
  const host=providerHostname(provider.url||provider.base_url);
  return provider.id==='minimax'||provider.preset==='minimax'||host==='api.minimax.cn'||host==='api.minimax.io';
}

function isGlmProvider(provider) {
  if(!provider)return false;
  const host=providerHostname(provider.url||provider.base_url);
  return provider.id==='glm'||provider.preset==='glm'||host==='open.bigmodel.cn'||host==='api.z.ai'||host==='bigmodel.cn'||host==='z.ai';
}

function isDeepSeek1214Model(provider,id) {
  if(!provider||!id)return false;
  if(isMiniMaxProvider(provider))return id==='DeepSeek-Flash';
  const officialDeepSeek=provider.id==='deepseek'||provider.preset==='deepseek'||
    providerHostname(provider.url||provider.base_url)==='api.deepseek.com';
  return (isGoProvider(provider)||officialDeepSeek)&&
    (id==='deepseek-v4.1-flash'||id==='deepseek-flash');
}

function deepSeek1214Note(provider) {
  if(isMiniMaxProvider(provider))return 'MiniMax 自部署 DeepSeek V4.1 Flash（1214）已上线，官方 API 全量开放；1M 上下文、图文输入、可开关思考；并行工具调用大幅降低端到端（e2e）耗时。';
  return '模型名不变，已静默升级至 DeepSeek-v4.1-1214；1M 上下文、384K 最大输出、128K 思考预算，支持图文输入；并行工具调用大幅降低端到端（e2e）耗时。';
}

function nativeSearchAllowed(provider) {
  return !isGoProvider(provider)&&providerHostname(provider.url||provider.base_url)==='api.deepseek.com';
}

function modelEffortLevels(config) {
  const source=Array.isArray(config?.available_efforts)&&config.available_efforts.length
    ?config.available_efforts
    :(Array.isArray(config?.efforts)?config.efforts:[]);
  return [...new Set(source.filter(level=>typeof level==='string'&&level.trim()))];
}

// Anthropic / Responses carry effort through protocol-defined fields.  A
// generic Chat endpoint must declare its exact field first, otherwise the
// backend intentionally sends no effort at all.
function modelSupportsEffort(config) {
  const protocol=config?.protocol;
  if(protocol==='anthropic-messages'||protocol==='openai-responses'||protocol==='messages'||protocol==='responses')return true;
  return typeof config?.effort_field==='string'&&config.effort_field.trim()!=='';
}

function pickerProviders() {
  if(providerData.mode==='router'){
    const claimed=new Set();
    return (providerData.configured||[]).filter(p=>p&&p.enabled!==false&&p.api_key_configured===true).map(p=>({
      id:p.id,name:p.name,url:p.base_url,models:(p.models||[]).filter(m=>{
        if(m.enabled===false||!m.id||claimed.has(m.id))return false;
        claimed.add(m.id);return true;
      }).map(m=>({...m,protocol:m.protocol||p.protocol}))
    })).filter(p=>p.models.length);
  }
  if(providerData.mode==='preview'){
    return providers.filter(p=>!p.disabled).map(p=>({...p,models:p.models.map(id=>{
      const config=presetModelCapability(p.id==='deepseek'?'deepseek':p.preset,id);
      return {id,...(config||{}),efforts:config?.efforts||[]};
    }).filter(m=>m.enabled!==false)}));
  }
  const mode=providerData.mode;
  if(!providerData.catalog||!Object.hasOwn(providerModes,mode))return [];
  return [{
    id:mode,name:providerModes[mode],models:providerData.catalog.filter(m=>m.id).map(m=>({
      ...m,image:Array.isArray(m.input_modalities)?m.input_modalities.some(type=>type==='image'||(typeof type==='string'&&type.startsWith('image/'))):undefined
    }))
  }];
}

// GLM / MiniMax 的预设能力：上下文与输出按官方文档（2026-12），两家都支持图片输入、
// reasoning_effort 调档；MiniMax 另提供第三方 DeepSeek-Flash（V4.1 Flash 1214）。
const glmPresetMetadata={
  'glm-5.4':{context:1048576,output:131072,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort'},
  'glm-5.3-flash':{context:1048576,output:131072,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort'}
};
const minimaxPresetMetadata={
  'MiniMax-M4':{context:1000000,output:524288,image:true,search:false,efforts:['low','medium','high','xhigh','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort'},
  'DeepSeek-Flash':{context:1000000,output:null,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat',effort_field:'reasoning_effort'}
};

function presetModelCapability(preset,id) {
  if(preset==='deepseek'&&id==='deepseek-flash'){
    return {context:1048576,output:null,image:true,native_search:true,efforts:['low','high','max'],default_effort:'high',protocol:'openai-chat',effort_field:'reasoning_effort'};
  }
  const presetTable=preset==='glm'?glmPresetMetadata:(preset==='minimax'||preset==='minimax-mplan')?minimaxPresetMetadata:
    preset==='opencode-go'?opencodeGoModelMetadata:null;
  const config=presetTable&&Object.hasOwn(presetTable,id)?presetTable[id]:null;
  if(!config)return null;
  const protocol=preset==='minimax-mplan'?'Anthropic Messages':config.protocol;
  return {
    context:config.context,output:config.output??null,image:config.image,native_search:false,efforts:[...config.efforts],default_effort:'high',
    protocol:{'OpenAI Chat':'openai-chat','OpenAI Responses':'openai-responses','Anthropic Messages':'anthropic-messages'}[protocol],
    ...(preset==='minimax-mplan'?{}:{effort_field:config.effort_field||undefined}),
    enabled:config.enabled!==false
  };
}

function pickerModel() {
  const choices=pickerProviders();
  let restoredNow=false;
  if(!modelPreferenceRestored&&!['loading','unavailable'].includes(providerData.mode)){
    const saved=readModelPreference();
    if(saved){
      // 先按供应商 id + 模型恢复；供应商被删/改名时再按模型 id 找当前可用项。
      const provider=choices.find(p=>p.id===saved.providerId&&p.models.some(m=>m.id===saved.model))||
        choices.find(p=>p.models.some(m=>m.id===saved.model));
      if(provider){
        pickerProviderId=provider.id;
        model=saved.model;
        effort=saved.effort||'';
        modelPreferenceRestored=true;
        restoredNow=true;
      }
    }else{
      modelPreferenceRestored=true;
    }
  }
  const provider=choices.find(p=>p.id===pickerProviderId&&p.models.some(m=>m.id===model))||
    choices.find(p=>p.models.some(m=>m.id===model))||choices.find(p=>p.id===pickerProviderId)||choices[0];
  const selected=provider?.models.find(m=>m.id===model)||provider?.models[0];
  model=selected?.id||'';
  efforts=modelSupportsEffort(selected)?modelEffortLevels(selected):[];
  if(!efforts.includes(effort))effort=efforts.includes(selected?.default_effort)?selected.default_effort:efforts[0]||'';
  pickerProviderId=provider?.id||null;
  const legacyIndex=providers.findIndex(p=>p.id===pickerProviderId);
  if(legacyIndex>=0)providerIndex=legacyIndex;
  if(restoredNow)saveModelPreference();
  return provider;
}

// app.js still renders the strip for every feed update; keep its displayed and
// submitted selection consistent with the real capabilities, without HTML for labels.
const renderAppStrip=renderStrip;
renderStrip=function(){
  if(!providerData.request&&!['loading','unavailable'].includes(providerData.mode))pickerModel();
  const selectedEffort=effort;
  try{effort='';renderAppStrip();}finally{effort=selectedEffort;}
  const control=$('modelControl');
  const label=control?.querySelector('.model-name');
  const level=control?.querySelector('.mono');
  // 用短显示名，避免完整 id 在窄工具行被 CSS 截断成 "deepse…"（用户看不到当前模型）；
  // 完整 id 保留在 title 上供悬停查看。shortModelName 由 app.js 提供。
  const shortName=(typeof shortModelName==='function')?shortModelName(model):model;
  if(label){label.textContent=providerData.request||providerData.mode==='loading'?t('正在读取模型…'):providerData.mode==='unavailable'?t('模型目录不可用'):(shortName||t('选择模型'));label.title=model||'';}

  if(level)level.textContent=providerData.request||['loading','unavailable'].includes(providerData.mode)?'':(effortLabels[effort]||(effort?effort.charAt(0).toUpperCase()+effort.slice(1):''));
};

function providerMark(provider,hideInitial) {
  if(provider.id==='deepseek'||provider.preset==='deepseek'||providerHostname(provider.url||provider.base_url)==='api.deepseek.com')return '<img class="provider-mark official-dsh" src="assets/dsh.svg" alt="">';
  if(isGoProvider(provider))return '<img class="provider-mark official-opencode" src="assets/opencode.svg" alt="">';
  if(provider.preset==='glm'||isGlmProvider(provider))return '<img class="provider-mark official-glm" src="assets/glm.svg" alt="">';
  if(provider.preset==='minimax'||provider.preset==='minimax-mplan'||isMiniMaxProvider(provider))return '<img class="provider-mark official-minimax" src="assets/minimax.svg" alt="">';
  // F-P2-7：列表行已显示完整名称，首字母徽标只在名称缺省/弹层单行时使用。
  if(hideInitial)return '';
  return '<span class="provider-initial" aria-hidden="true">'+escapeHTML(provider.name.slice(0,1).toUpperCase())+'</span>';
}

function pickerNotice() {
  if(providerData.request||providerData.mode==='loading')return t('正在读取模型目录…');
  if(providerData.mode==='unavailable')return t('无法连接后端模型目录');
  if(providerData.mode==='preview')return t('静态预览 · 不调用真实供应商');
  if(providerData.mode==='mock')return t('模拟后端 · 不调用真实供应商');
  if(providerData.mode!=='router'&&!providerData.catalog)return t('后端模型目录不可用');
  if(providerData.mode==='router'&&!providerData.configured)return t('后端供应商配置不可用');
  if(providerData.source==='preset-fallback')return t('实时目录不可用，当前为后端预设');
  if(providerData.source==='preset')return t('后端预设目录，未验证当前账号可用性');
  return '';
}


// 火箭雨参数（v6）：速度按档位成倍增长。用户指定 Low 1× / High 5× / Max 10× / Ultra 20× / Persistent 40×；
// Low 的周期 2.0s（含静息段），High 0.4s、Max 0.2s、Ultra 0.1s、Persistent 0.05s；在途时长提高到周期的约 80%。
// 其余档位（medium/xhigh 等）按用户表补齐，没有标签时按位置 1→20× 线性兜底。
// 尾迹色随档位：蓝 #7a9bf5 → 薰衣草 #937ef0 → 玫瑰 #e686aa（浅底上也要读得出）。
const METEOR_BASE_DURATION = 2.0;
const METEOR_SPEEDS = {none:1,minimal:1,low:1,medium:3,high:5,xhigh:7,max:10,ultra:20,persistent:40};
function meteorSpeed(effortName, progress) {
  if (effortName && Object.hasOwn(METEOR_SPEEDS, effortName)) return METEOR_SPEEDS[effortName];
  return 1 + 19 * Math.max(0, Math.min(1, progress));
}
// 火星数量也用同一倍率：40 颗池子按 speed/20 取整，Low 2、High 10、Max 20、Ultra 40；Persistent 封顶 40。
function meteorSparkCount(effortName, progress) {
  return Math.min(effortSparkSeeds.length, Math.max(2, Math.round(effortSparkSeeds.length * meteorSpeed(effortName, progress) / 20)));
}
function applySparkVisibility(effortName, progress) {
  const slider = document.querySelector('.thinking-slider');
  if (!slider) return;
  const count = meteorSparkCount(effortName, progress);
  slider.querySelectorAll('.thinking-particles b').forEach((node, index) => {
    const hide = index >= count;
    if (node.hidden !== hide) node.hidden = hide;
  });
}
// 填充色按档位明确分段（用户：Max 与相邻档没有明显区分）：
// Low 品牌蓝 / High 靛蓝 / Max 紫 / Ultra 靛紫→玫瑰粉 5 段；不引入彩虹。
const METEOR_FILLS = {
  none: ['#3479e3','#5f93ee','#7aa8f2'],
  minimal: ['#3479e3','#5f93ee','#7aa8f2'],
  low: ['#3479e3','#5f93ee','#7aa8f2'],
  medium: ['#406ee2','#6c7ceb','#9489f0'],
  high: ['#3f5fdf','#6763e7','#9c6bdc'],
  xhigh: ['#4f57da','#7a5dde','#b067d0'],
  max: ['#5a4bd2','#8656d8','#bd63c4'],
  ultra: ['#6259c8','#a665ce','#ec7895'],
  persistent: ['#7f1d1d','#f97316','#fde68a']
};
function meteorFill(effortName, progress) {
  if (effortName && Object.hasOwn(METEOR_FILLS, effortName)) return METEOR_FILLS[effortName];
  const p = Math.max(0, Math.min(1, progress));
  const mix = (a, b) => '#' + a.map((v, i) => Math.round(v + (b[i] - v) * p).toString(16).padStart(2, '0')).join('');
  const lo = METEOR_FILLS.low, hi = METEOR_FILLS.ultra;
  return [mix(hex(lo[0]), hex(hi[0])), mix(hex(lo[1]), hex(hi[1])), mix(hex(lo[2]), hex(hi[2]))];
}
function hex(value) {
  return [1,3,5].map(i => parseInt(value.slice(i, i + 2), 16));
}
const METEOR_TINTS = [[122,155,245],[147,126,240],[230,134,170]];
function meteorTint(p) {
  const t = p < .5 ? p / .5 : (p - .5) / .5;
  const [a,b] = p < .5 ? [METEOR_TINTS[0],METEOR_TINTS[1]] : [METEOR_TINTS[1],METEOR_TINTS[2]];
  return 'rgb(' + a.map((v,i)=>Math.round(v + (b[i]-v)*t)).join(',') + ')';
}
function meteorStyle(progress, effortName) {
  const p = Math.max(0, Math.min(1, progress));
  const fill = meteorFill(effortName, p);
  return {
    '--meteor-duration': (METEOR_BASE_DURATION / meteorSpeed(effortName, p)).toFixed(3) + 's',
    '--meteor-strength': (0.68 + 0.30 * p).toFixed(2),
    '--particle-strength': (0.18 + 0.62 * p).toFixed(2),
    '--meteor-tint': meteorTint(p),
    '--fill-a': fill[0],
    '--fill-b': fill[1],
    '--fill-c': fill[2],
    // 填充渐变随档位插值：0 = 品牌蓝，1 = 靛紫→玫瑰粉（Ultra 另有 5 段身份渐变）。
    '--tier': p.toFixed(3),
  };
}
function meteorVars(progress, effortName) {
  return Object.entries(meteorStyle(progress, effortName)).map(([k, v]) => k + ':' + v).join(';');
}

function pickerContents(provider) {
  const notice=pickerNotice();
  const note=notice?'<p class="picker-status" role="status">'+escapeHTML(notice)+'</p>':'';
  const grip='<div class="picker-grip" aria-hidden="true"></div>';
  if(!provider)return '<section class="model-picker" role="dialog" aria-label="'+t('模型选择器')+'">'+grip+'<div class="picker-body">'+(note||'<p class="picker-status">'+t('没有可选模型')+'</p>')+
    (providerData.request?'':button('picker-settings',t('管理供应商'),undefined,'picker-manage')+button('picker-models-retry',t('重新读取'),undefined,'picker-manage'))+'</div></section>';
  const rangeIndex = Math.max(0,efforts.indexOf(effort));
  const percent = efforts.length < 2 ? 100 : rangeIndex/(efforts.length-1)*100;
  const sparkCount = meteorSparkCount(effort, percent/100);
  const sliderClass = effort==='ultra' ? 'is-ultra' : effort==='persistent' ? 'is-persistent' : '';
  const thinkingClass = effort==='ultra' ? ' is-ultra' : effort==='persistent' ? ' is-persistent' : '';
  const progress=effortPosition(percent,effortStopOffset(rangeIndex,efforts.length));
  const speed=(6-4*percent/100).toFixed(2)+'s';
  const hue=(165+110*percent/100).toFixed(1);
  return '<section class="model-picker" role="dialog" aria-label="'+t('模型选择器')+'">'+grip+
    '<div class="picker-head"><button type="button" class="picker-provider" data-do="picker-providers" aria-label="'+t('切换供应商')+'">'+providerMark(provider)+'<span class="picker-provider-name">'+escapeHTML(provider.name)+'</span>'+icon('chevron')+'</button>'+note+'</div>'+
    '<div class="picker-body"><div class="picker-models"><div class="picker-section-head"><div class="picker-section-label">'+t('模型')+'</div>'+button('picker-settings',t('前往设置'),undefined,'picker-settings-link')+'</div><div class="picker-model-list" role="group" aria-label="'+t('可用模型')+'">'+
      (provider.models.length ? provider.models.map(({id,image})=>'<button type="button" class="picker-model" data-do="picker-model" data-value="'+escapeHTML(id)+'" title="'+escapeHTML(id)+'" aria-pressed="'+(model===id)+'"><span>'+escapeHTML(typeof shortModelName==='function'?shortModelName(id):id)+'</span>'+(isDeepSeek1214Model(provider,id)?'<span class="release-tail" title="DeepSeek-v4.1-1214">1214</span>':'')+(image?'<span class="vision-badge">'+t('视觉')+'</span>':'')+(model===id?icon('check'):'')+'</button>').join('') : '<p class="picker-empty">'+t('还没有模型')+'</p>')+
    '</div></div>'+
    (efforts.length?'<div class="picker-thinking'+thinkingClass+'"><div class="thinking-heading"><label for="effortRange">'+t('思考强度')+'</label><output id="effortLabel" for="effortRange">'+escapeHTML(effortLabels[effort]||effort)+'</output></div><div class="thinking-slider '+sliderClass+'" style="--progress:'+progress+';--particle-duration:'+speed+';--nebula-hue:'+hue+';'+meteorVars(percent/100, effort)+'"><div class="thinking-track"><div class="thinking-fill"></div><div class="thinking-particles" aria-hidden="true">'+effortParticleMarkup(sparkCount)+'</div></div><div class="thinking-stops" data-tiers="'+efforts.length+'" aria-hidden="true">'+effortStopsMarkup(efforts,rangeIndex)+'</div><span class="thinking-thumb" aria-hidden="true"></span><input id="effortRange" type="range" min="0" max="'+(efforts.length-1)+'" step="any" value="'+rangeIndex+'" aria-label="'+t('思考强度')+'" aria-valuetext="'+escapeHTML(effortLabels[effort]||effort)+'" '+(efforts.length===1?'disabled':'')+'></div></div>':'<p class="picker-no-thinking">'+t('此模型未配置思考强度')+'</p>')+
    (isGoProvider(provider)&&providerData.mode!=='preview'?'<section class="picker-quota" id="pickerQuota" aria-label="'+t('OpenCode Go 额度')+'" aria-live="polite">'+quotaMarkup()+'</section>':'')+'</div></section>';
}

function openModelPicker(anchor=$('modelControl')) {
  pickerAnchor = anchor;
  if(providerData.mode==='loading'||providerData.request){
    loadProviderData().then(()=>{if(!$('popover').hidden&&document.querySelector('.model-picker'))openModelPicker(anchor);});
    menu(anchor,pickerContents(null));$('modelControl').setAttribute('aria-expanded','true');return;
  }
  const provider = pickerModel();
  renderStrip();
  saveModelPreference();
  menu(anchor,pickerContents(provider));
  $('modelControl').setAttribute('aria-expanded','true');
  $('modelControl').setAttribute('aria-haspopup','dialog');
  document.querySelector('.picker-model[aria-pressed="true"]')?.focus({preventScroll:true});
  if((providerData.mode==='opencode-go'&&providerData.hasKey)||(providerData.mode==='router'&&isGoProvider(provider)))requestGoUsage();
}

function openPickerProviders() {
  const content = '<section class="model-picker provider-picker" aria-label="'+t('选择供应商')+'"><div class="picker-grip" aria-hidden="true"></div><button type="button" class="picker-back" data-do="picker-back">'+icon('chevron')+'<span>'+t('供应商')+'</span></button><div class="picker-body"><div class="provider-list">'+
    pickerProviders().map(provider=>'<button type="button" class="picker-provider-option" data-do="picker-provider" data-value="'+escapeHTML(provider.id)+'" '+(provider.id===pickerProviderId?'aria-current="true"':'')+'>'+providerMark(provider)+'<span>'+escapeHTML(provider.name)+'</span>'+(provider.id===pickerProviderId?icon('check'):'')+'</button>').join('')+'</div>'+button('picker-settings',icon('plus')+t('管理供应商'),undefined,'picker-manage')+'</div></section>';
  menu(pickerAnchor||$('modelControl'),content);
  document.querySelector('.picker-provider-option[aria-current]')?.focus({preventScroll:true});
}

function updatePickerEffort(value,live=false) {
  const raw = Math.min(efforts.length-1,Math.max(0,Number(value)));
  const index = Math.round(raw);
  if(!efforts[index])return;
  effort = efforts[index];
  const slider = document.querySelector('.thinking-slider');
  if(slider){
    const progress=efforts.length<2?1:(live?raw:index)/(efforts.length-1);
    const offset=efforts.length<2?0:EFFORT_THUMB/2-EFFORT_THUMB*progress;
    slider.style.setProperty('--progress',effortPosition(progress*100,offset));
    slider.style.setProperty('--particle-duration',(6-4*progress).toFixed(2)+'s');
    slider.style.setProperty('--nebula-hue',(165+110*progress).toFixed(1));
    for(const [name,value] of Object.entries(meteorStyle(progress, effort))) slider.style.setProperty(name,value);
    applySparkVisibility(effort, progress);
    const isUltra=effort==='ultra';
    const isPersistent=effort==='persistent';
    slider.classList.toggle('is-ultra',isUltra);
    slider.classList.toggle('is-persistent',isPersistent);
    slider.setAttribute('data-effort',effort);
    const thinking=document.querySelector('.picker-thinking');
    if(thinking){
      thinking.classList.toggle('is-ultra',isUltra);
      thinking.classList.toggle('is-persistent',isPersistent);
    }
    slider.querySelectorAll('.thinking-stops i').forEach(node=>{
      const tier=Number(node.getAttribute('data-index'));
      node.classList.toggle('is-active',tier===index);
      node.classList.toggle('is-filled',tier<=index);
    });
    $('effortLabel').textContent=effortLabels[effort]||effort;
    if(!live)$('effortRange').value=String(index);
    $('effortRange').setAttribute('aria-valuetext',effortLabels[effort]||effort);
  }
  renderStrip();
  if(!live)saveModelPreference();
}

function formatQuotaReset(resetAt) {
  const minutes = Math.max(0,Math.ceil((new Date(resetAt).getTime()-Date.now())/60000));
  if(!Number.isFinite(minutes))return t('等待更新');
  if(minutes===0)return t('即将重置');
  if(minutes>=1440)return t('{d}d {h}h 重置',{d:Math.floor(minutes/1440),h:Math.floor(minutes%1440/60)});
  return t('{h}h {m}m 重置',{h:Math.floor(minutes/60),m:minutes%60});
}

function quotaPercent(value) {
  return (typeof value==='number'||(typeof value==='string'&&value.trim()))&&Number.isFinite(Number(value))&&Number(value)>=0&&Number(value)<=100
    ? Number(value):null;
}

// 额度缓存的键：api-bridge 用后端 provider.id 写入（可能是 'opencode' 或自定义 id），
// 这里以前硬编码 'opencode-go'，id 对不上时永远读不到记录（额度条一直「正在读取」）。
function goQuotaKey(){
  const list=providerData.configured||[];
  const hit=list.find(p=>p&&p.enabled!==false&&(/opencode/i.test(String(p.id||''))||p.preset==='opencode-go'));
  const id=hit&&hit.id?String(hit.id):'';
  return id||'opencode-go';
}
function goQuotaRecord(){
  const direct=quotaCache.get(goQuotaKey());
  if(direct)return direct;
  for(const [key,value] of quotaCache){
    if(key==='opencode-go'||/opencode/i.test(String(key)))return value;
  }
  return undefined;
}
function quotaMarkup() {
  if(providerData.mode!=='opencode-go'&&providerData.mode!=='router')return '<div class="quota-footer">'+t('此运行模式不提供 Go 额度')+'</div>';
  const record=goQuotaRecord();
  const noKey=providerData.mode==='opencode-go'&&!providerData.hasKey;
  const windows=[['rolling',t('5h 窗口')],['weekly',t('周额度')],['monthly',t('月额度')]];
  const hasUsage=windows.some(([id])=>quotaPercent(record?.usage?.[id]?.percent)!==null);
  const rows=windows.map(([id,label])=>{
    const meter=record?.usage?.[id],percent=quotaPercent(meter?.percent);
    const tone=percent===null?'':percent>=95?'limited':percent>=75?'warning':'';
    const bar='<span class="quota-bar" '+(percent===null?'aria-hidden="true"':'role="progressbar" aria-label="'+escapeHTML(t('{name}已用额度',{name:label}))+'" aria-valuenow="'+percent+'" aria-valuemin="0" aria-valuemax="100"')+'><span'+(percent===null?'':' style="width:'+percent+'%"')+'></span></span>';
    return '<div class="quota-row '+tone+'"><span class="quota-head"><span class="quota-name">'+label+'</span><span class="quota-reset">'+(meter?.resetsAt?formatQuotaReset(meter.resetsAt):'—')+'</span><span class="quota-percent">'+(percent===null?'—':percent+'%')+'</span></span>'+bar+'</div>';
  }).join('');
  const status=noKey?t('后端未配置 OpenCode Go API Key'):record?.status==='error'?record.message:record?.status==='ready'?(hasUsage?t('已用额度'):t('后端未返回用量数据')):t('正在读取 Go 额度…');
  return rows+'<div class="quota-footer"><span>'+escapeHTML(status)+'</span>'+(record?.status&&record.status!=='loading'&&!noKey?button('picker-quota-refresh',t('刷新'),undefined,'quota-refresh'):'')+'</div>';
}

function renderQuota() {
  const target=$('pickerQuota');
  if(target)target.innerHTML=quotaMarkup();
}

async function requestGoUsage(force=false) {
  if(providerData.mode!=='opencode-go'&&providerData.mode!=='router')return;
  if(providerData.mode==='opencode-go'&&!providerData.hasKey)return;
  const id=goQuotaKey(),cached=quotaCache.get(id);
  if(cached?.status==='loading'||(!force&&Date.now()-cached?.updatedAt<60000))return;
  quotaCache.set(id,{status:'loading'});renderQuota();
  let record={status:'error',message:t('暂时无法读取 Go 额度')};
  try{
    const result=await providerApi('/api/usage');
    if(result.ok&&result.data)record={status:'ready',usage:result.data.usage||result.data};
    else if(result.status===409)record.message=t('当前后端无法查询 Go 额度，请检查运行模式或凭据配置');
    else if(result.status===401||result.status===403)record.message=t('Go 额度查询未通过鉴权');
  }catch{}
  quotaCache.set(id,{...record,updatedAt:Date.now()});renderQuota();
}

function handleModelPickerAction(action,value,element) {
  if(!action.startsWith('picker-'))return false;
  if(action==='picker-providers')openPickerProviders();
  if(action==='picker-back')openModelPicker();
  if(action==='picker-provider'){
    const next=pickerProviders().find(p=>p.id===value);
    if(next){pickerProviderId=next.id;model=next.models[0]?.id||'';effort='';openModelPicker();}
  }
  if(action==='picker-model'){
    if(pickerProviders().find(p=>p.id===pickerProviderId)?.models.some(m=>m.id===value)){
      if(model!==value){model=value;effort='';}
      openModelPicker();
    }
  }
  if(action==='picker-settings'){settingsTab='模型';renderSettings();}
  if(action==='picker-quota-refresh')requestGoUsage(true);
  if(action==='picker-models-retry'){loadProviderData(true);openModelPicker();}
  return true;
}

installProviderSetupAutoSettleGuards();
loadProviderData();

document.addEventListener('input',event=>{
  if(event.target.id==='effortRange')updatePickerEffort(event.target.value,true);
});
document.addEventListener('keydown',event=>{
  if(event.target.id==='effortRange'&&['ArrowLeft','ArrowDown','ArrowRight','ArrowUp','Home','End'].includes(event.key)){
    event.preventDefault();
    const current=efforts.indexOf(effort);
    const next=event.key==='Home'?0:event.key==='End'?efforts.length-1:current+(['ArrowRight','ArrowUp'].includes(event.key)?1:-1);
    updatePickerEffort(Math.max(0,Math.min(efforts.length-1,next)));
    return;
  }
  if(event.ctrlKey&&event.key.toLowerCase()==='t'&&!event.altKey&&!event.metaKey){
    event.preventDefault();
    if(!$('popover').hidden&&document.querySelector('.thinking-slider'))updatePickerEffort((efforts.indexOf(effort)+1)%efforts.length);
    else {openModelPicker();updatePickerEffort((efforts.indexOf(effort)+1)%efforts.length);}
  }
  if(event.key==='Escape'&&!$('popover').hidden&&$('popover').classList.contains('model-popover'))$('modelControl').focus();
});
window.addEventListener('resize',()=>{
  if(!$('popover').hidden&&$('popover').classList.contains('model-popover'))closeMenu();
});

// Track the finger directly, then settle on the nearest configured level.
document.addEventListener('pointerdown',event=>{
  const input=event.target.closest('#effortRange');
  if(!input||input.disabled||event.button!==0)return;
  event.preventDefault();
  const slider=input.closest('.thinking-slider');
  slider.classList.add('is-dragging');
  input.focus({preventScroll:true});
  input.setPointerCapture(event.pointerId);
  const update=e=>{
    const rect=slider.getBoundingClientRect();
    const thumb=parseFloat(getComputedStyle(slider).getPropertyValue('--thumb'))||EFFORT_THUMB;
    const ratio=Math.max(0,Math.min(1,(e.clientX-rect.left-thumb/2)/(rect.width-thumb)));
    updatePickerEffort(ratio*(efforts.length-1),true);
  };
  const move=e=>update(e);
  const finish=e=>{update(e);updatePickerEffort(input.value);slider.classList.remove('is-dragging');input.removeEventListener('pointermove',move);input.removeEventListener('pointerup',finish);input.removeEventListener('pointercancel',cancel);};
  const cancel=()=>{updatePickerEffort(input.value);slider.classList.remove('is-dragging');input.removeEventListener('pointermove',move);input.removeEventListener('pointerup',finish);input.removeEventListener('pointercancel',cancel);};
  // Keep the native value synchronized so releasing settles on the live position.
  const liveMove=e=>{const rect=slider.getBoundingClientRect(),thumb=parseFloat(getComputedStyle(slider).getPropertyValue('--thumb'))||EFFORT_THUMB;input.value=String(Math.max(0,Math.min(1,(e.clientX-rect.left-thumb/2)/(rect.width-thumb)))*(efforts.length-1));move(e);};
  input.addEventListener('pointermove',liveMove);
  const end=e=>{input.removeEventListener('pointermove',liveMove);finish(e);input.removeEventListener('pointerup',end);};
  input.addEventListener('pointerup',end,{once:true});
  input.addEventListener('pointercancel',()=>{input.removeEventListener('pointermove',liveMove);cancel();},{once:true});
  liveMove(event);
});
