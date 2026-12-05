"use strict";
try {
  const savedTheme=localStorage.getItem('budian-theme');
  if(savedTheme==='light'||savedTheme==='dark')document.documentElement.dataset.theme=savedTheme;
  else document.documentElement.dataset.theme=matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
} catch {}
const $ = id => document.getElementById(id);
const escapeHTML = value => String(value).replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
const paths = {
  spark:'M12 3l1.8 5.4L19 10l-5.2 1.6L12 17l-1.8-5.4L5 10l5.2-1.6zM19 15v4M17 17h4', menu:'M4 6h16M4 12h16M4 18h16', compose:'M14 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-9M10 14l1-4 8-8 3 3-8 8-4 1z',
  plus:'M12 5v14M5 12h14', x:'m6 6 12 12M6 18 18 6', panel:'M9 3v18M3 3h18v18H3z', right:'M14.5 4v16M6 4h12a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z',
  folder:'M3 7V5h6l2 2h10v13H3z', settings:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M10 3h4l1 3 3 1 3 3v4l-3 1-1 3-3 3h-4l-1-3-3-1-3-3v-4l3-1 1-3z',
  remote:'M3 4h18v13H3zM8 21h8M12 17v4', list:'M8 6h13M8 12h13M8 18h13M3 6h1M3 12h1M3 18h1', branch:'M6 3v13a3 3 0 0 0 6 0V9l6-3M6 3h0M18 3v6',
  send:'M12 18V6m-5 5 5-5 5 5', stop:'M6 6h12v12H6z', chevron:'m9 5 7 7-7 7', down:'m6 9 6 6 6-6', file:'M6 3h8l4 4v14H6zM14 3v5h4',
  shield:'m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z', shieldAlert:'m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z M12 8v5 M12 16h.01', chat:'M4 4h16v13H9l-5 4z', check:'m5 12 4 4L19 6', terminal:'m5 7 5 5-5 5M13 17h6',
  robot:'M5 7h14v13H5zM12 3v4M9 11v3M15 11v3', target:'M21 12a9 9 0 1 1-9-9M12 7a5 5 0 1 0 5 5M12 12l9-9', clock:'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  more:'M5 12h.1M12 12h.1M19 12h.1', pin:'m8 3 8 0-1 7 3 4H6l3-4zM12 14v7', search:'M17 17l4 4M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0', copy:'M8 8h13v13H8zM3 16V3h13',
  eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  sun:'M12 3v2M12 19v2M3 12h2M19 12h2M6 6l1 1M17 17l1 1M6 18l1-1M17 7l1-1M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  edit:'M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z', play:'m8 5 12 7-12 7z',
  pause:'M8 5v14M16 5v14', trash:'M3 6h18M8 6V4h8v2m-11 0 1 15h12l1-15M10 11v6M14 11v6'
};
function icon(name) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+(paths[name] || paths.file)+'"/></svg>'; }
function icons() { document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML=icon(el.dataset.icon); }); }
const button = (action, text, value, cls) => '<button type="button" class="'+(cls || 'menu-row')+'" data-do="'+action+'"'+(value === undefined ? '' : ' data-value="'+escapeHTML(value)+'"')+'>'+text+'</button>';
const files = {
  'App.py': { path:'src/App.py', plus:29, minus:3, lines:['from harness import Workspace','', 'workspace = Workspace("harness-web")', '-workspace.layout = "single"', '+workspace.layout = "three-column"', '+workspace.sidebar.collapsible = True', '+workspace.inspector.tabs = ["task", "files", "agents"]', '', '+workspace.composer.permissions = "full"', '+workspace.composer.slash_commands = True', '+workspace.render()'] },
  'ui.css': {path:'web/ui.css',plus:18,minus:2,lines:[':root {','  --background: #ffffff;','+  --foreground: #202020;','+  --sidebar-width: 216px;','}', '.workspace {','-  display: block;','+  display: grid;','+  grid-template-columns: 216px 1fr 310px;','}']},
  'plan.md': {path:'plan.md',plus:12,minus:0,lines:['# 工作区首页实施计划','','- [x] 阅读手写 PRD 与工作区约定','- [x] 搭建三栏布局与输入框','- [ ] 完成任务与文件预览','- [ ] 检查窄屏交互和键盘操作']},
  'AGENTS.md': {path:'AGENTS.md',plus:0,minus:0,lines:['# Workspace instructions','','- 使用中文与用户交流','- 保持组件简单、清晰','- 工具结果默认折叠','- 展开后最多显示五行，支持滚动'] }
};
let sessions = [
  {id:'demo',name:'项目开发',workspace:'不点 AI',pin:true,messages:[],demo:true,agents:[
    {id:'agent-a1',name:'梳理项目结构',status:'completed',messages:[]},
    {id:'agent-a2',name:'实现输入区',status:'running',messages:[]},
    {id:'agent-a3',name:'验证交互细节',status:'running',messages:[]}
  ]},
  {id:'review',name:'UI 原型',workspace:'不点 AI',messages:[]},
  {id:'notes',name:'Runtime 开发',workspace:'不点 AI',messages:[]},
  {id:'audit',name:'代码审计',workspace:'不点 AI',messages:[]}
];
let workspaceNames=[...new Set(sessions.map(session=>session.workspace))];
try{const saved=JSON.parse(localStorage.getItem('budian-workspaces')||'[]');if(Array.isArray(saved))workspaceNames=[...new Set([...workspaceNames,...saved.filter(name=>typeof name==='string'&&name.trim())])];}catch{}
let homeWorkspace=workspaceNames[0];
let active='demo', isHome=true, tab='task', selectedFile='App.py', openFiles=['App.py'], busy=false, timer, queue=[], refs=[], statusPreviewOpen=false, statusHoverTimer;
let permission='full', model='deepseek-flash', effort='max', goalPaused=false;
let runStartedAt=null,runClock=null,thinkingTimer=null,toolTimer=null,streamTimer=null,activeRunMessage=null,cotExpandedStep=null,runToken=0;
let renderedConversation=null,renderedTraceState=new Map(),selectedTraceDiff=null;
// P16-1/P11：子代理卡片计时器、子代理详情缓存、文件文本预览缓存。
let agentClock=null,agentDetail=null;
const filePreviews=new Map();
let tasks=[true,true,false,false];
let goalText='完成工作区首页原型';
let goalActive=true;
let contextTokens=0;
let questionIndex=0;
let selectedAgent=null;
let onboardingStep='';
let pendingRun=null;
let basicSettings={language:'简体中文',instruction:''};
function selectedAgentRecord() {
  const session=current();
  if(!session)return null;
  const roster=Array.isArray(session.agents)?session.agents:[];
  const direct=roster.find(agent=>agent&&(String(agent.id)===String(selectedAgent)||String(agent.agent_id||'')===String(selectedAgent)));
  if(direct)return direct;
  // 兜底：名册未覆盖时读回合消息 msg.agents 合并记录（详情面板只读展示用）。
  return collectCurrentAgents().find(agent=>String(agent.id)===String(selectedAgent))||null;
}
function agentLaunches(agents, runningOnly=false) {
  const visibleAgents=runningOnly?agents.filter(agent=>agent.status==='running'):agents;
  return visibleAgents.map(agent=>{
    const status={running:'运行中',completed:'已完成',stopped:'已结束',failed:'已失败',killed:'已终止'}[agent.status]||agent.status;
    return button('agent','<span class="budian" aria-hidden="true"></span><span class="agent-kind">子智能体</span><span class="agent-name">'+escapeHTML(agent.name)+'</span><span class="agent-state '+(agent.status==='running'?'running':'')+'">'+escapeHTML(status)+'</span>',agent.id||agent.agent_id,'agent-launch');
  }).join('');
}
const AGENT_STATUS_LABELS={running:'运行中',completed:'已完成',failed:'已失败',killed:'已终止'};
function normalizeAgentStatus(status) {
  const raw=String(status||'').toLowerCase();
  if(raw==='running'||raw==='active')return 'running';
  if(raw==='completed'||raw==='complete')return 'completed';
  if(raw==='failed'||raw==='error')return 'failed';
  if(raw==='killed'||raw==='stopped'||raw==='cancelled')return 'killed';
  return raw||'completed';
}
// started_at/ended_at 兼容 epoch 毫秒/秒与 ISO 字符串（后端 created_at 为 ISO）。
function parseAgentTime(value) {
  if(typeof value==='number'&&Number.isFinite(value))return value>=1e12?value:value*1000;
  if(typeof value==='string'&&value){
    const parsed=Date.parse(value);
    if(Number.isFinite(parsed))return parsed;
    const numeric=Number(value);
    if(Number.isFinite(numeric)&&numeric>0)return numeric>=1e12?numeric:numeric*1000;
  }
  return null;
}
function agentRecordDuration(record) {
  const started=parseAgentTime(record.started_at),ended=parseAgentTime(record.ended_at);
  if(started===null||ended===null||ended<started)return '';
  return formatRunDuration(ended-started);
}
function agentStateMarkup(record) {
  const status=normalizeAgentStatus(record.status);
  const label=AGENT_STATUS_LABELS[status]||'子代理';
  if(status==='running'){
    const started=parseAgentTime(record.started_at);
    return '<span class="agent-state-running"><span class="spinner" aria-hidden="true"></span>'+label+(started!==null?' <span data-agent-clock="'+started+'">'+escapeHTML(formatRunDuration(Math.max(0,Date.now()-started)))+'</span>':'')+'</span>';
  }
  const duration=agentRecordDuration(record);
  return '<span>'+label+(duration?' · '+escapeHTML(duration):'')+'</span>';
}
// P16-1 父回合卡片：合并本回合各消息 msg.agents（后一条记录覆盖前一条，状态以最新为准）。
function mergeTurnAgents(entries) {
  const merged=new Map();
  for(const entry of entries){
    const list=Array.isArray(entry.message&&entry.message.agents)?entry.message.agents:[];
    for(const record of list){
      if(!record||typeof record!=='object')continue;
      const id=String(record.agent_id??record.id??'');
      if(!id)continue;
      merged.set(id,{...merged.get(id),...record,agent_id:id});
    }
  }
  return [...merged.values()];
}
function turnAgentCards(agents) {
  const cards=agents.map(record=>{
    const id=String(record.agent_id??record.id??'');
    if(!id)return '';
    const status=normalizeAgentStatus(record.status);
    const description=String(record.description||'').trim();
    const title=description||String(record.name||'子代理');
    // P16 原稿：主对话里逐行显示「子智能体 + 主代理起的名字 + 状态/时长」，多个子代理并列。
    return '<button type="button" class="agent-card" data-do="agent" data-value="'+escapeHTML(id)+'" role="listitem" title="'+escapeHTML(title)+'">'+
      '<span class="budian agent-card-mark" aria-hidden="true"></span>'+
      '<span class="agent-kind">子智能体</span>'+
      '<span class="agent-card-name">'+escapeHTML(String(record.name||'子代理'))+'</span>'+
      '<span class="agent-card-state '+status+'">'+agentStateMarkup(record)+'</span></button>';
  }).join('');
  return cards?'<div class="turn-agents" role="list" aria-label="本轮子代理">'+cards+'</div>':'';
}
// 名册：bridge 维护的 session.agents 优先，回合消息 msg.agents 兜底；状态归一为 running|completed|failed|killed。
function collectCurrentAgents() {
  const session=current();
  if(!session)return [];
  const merged=new Map();
  const absorb=record=>{
    if(!record||typeof record!=='object')return;
    const id=String(record.agent_id??record.id??'');
    if(!id)return;
    const next={...merged.get(id),...record,agent_id:id,id};
    next.status=normalizeAgentStatus(next.status);
    merged.set(id,next);
  };
  (Array.isArray(session.agents)?session.agents:[]).forEach(absorb);
  (session.messages||[]).forEach(message=>{
    if(Array.isArray(message&&message.agents))message.agents.forEach(absorb);
  });
  return [...merged.values()];
}
// 运行中的子代理卡片计时：与 runClock 同思路，渲染后按 data-agent-clock 每秒刷新。
function syncAgentClock(){
  if(agentClock&&!document.querySelector('[data-agent-clock]')){clearInterval(agentClock);agentClock=null;return;}
  if(!agentClock&&document.querySelector('[data-agent-clock]')){
    agentClock=setInterval(()=>{
      const nodes=document.querySelectorAll('[data-agent-clock]');
      if(!nodes.length){clearInterval(agentClock);agentClock=null;return;}
      for(const node of nodes){
        const started=Number(node.dataset.agentClock);
        if(Number.isFinite(started))node.textContent=formatRunDuration(Math.max(0,Date.now()-started));
      }
    },1000);
  }
}
// UI starter set transcribed from IMG_9800 in the uploaded PRD ZIP and matched
// to the current OpenCode Go catalog. Runtime integrations must refresh metadata.
const opencodeGoModelMetadata={
  'deepseek-v4.1-flash':{context:1000000,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat'},
  'glm-5.3':{context:1000000,image:false,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat'},
  'kimi-k3.1-pro':{context:1048576,image:true,search:false,efforts:['low','high','max'],protocol:'OpenAI Chat'},
  'claude-haiku-5-5':{context:1000000,image:true,search:false,efforts:['low','medium','high','xhigh','max'],protocol:'Anthropic Messages'},
  'gpt-6-luna':{context:1050000,image:true,search:true,efforts:['none','low','medium','high','xhigh','max'],protocol:'OpenAI Responses'}
};
const openCodeGoPresetModels=Object.keys(opencodeGoModelMetadata);
const openCodeGoEffortModels=new Set(['deepseek-v4.1-flash','glm-5.3','kimi-k3.1-pro']);
const modelConfigs={};
function configFor(name) {
  const provider=providers[providerIndex];
  const key=String(provider.id)+'/'+name;
  if (!modelConfigs[key]) {
    const catalog=provider.id==='opencode'||provider.preset==='opencode-go'?opencodeGoModelMetadata[name]:null;
    modelConfigs[key]=catalog?JSON.parse(JSON.stringify(catalog)):{context:1000000,image:name!=='glm-5.3',search:true,efforts:openCodeGoEffortModels.has(name)||name==='deepseek-flash'?['low','high','max']:['low','medium','high','max']};
  }
  return modelConfigs[key];
}
function newSession(preserveReferences=false) {
  const session={id:'session-'+Date.now(),name:'新建对话',workspace:isHome?homeWorkspace:current().workspace,messages:[]};
  const attachments=preserveReferences?[...refs]:[];
  sessions.push(session);
  active=session.id;
  refs=attachments;
  renderReferences();
  queue=[];
  renderQueue();
}
function renderQueue() {
  $('queue').hidden=true;
  $('queue').innerHTML='';
}
function compressContext() {
  current().contextTokens=0;
  contextTokens=0;
  renderStrip();
  toast('上下文已压缩');
}

let providers=[{id:'deepseek',name:'DeepSeek',url:'https://api.deepseek.com',protocol:'OpenAI Chat',models:['deepseek-flash'],context:1000000,image:true,search:true},{id:'opencode',name:'OpenCode Go',preset:'opencode-go',url:'https://opencode.ai/inference/go',protocol:'按模型自动',models:[...openCodeGoPresetModels],context:1000000,image:true,search:true}];
let providerIndex=0, settingsTab='基础', efforts=['low','high','max'];
const current=()=>sessions.find(s=>s.id===active);
function toast(text) { $('toast').textContent=text; $('toast').hidden=false; clearTimeout(toast.timer); toast.timer=setTimeout(()=>$('toast').hidden=true,2600); }
function closeMenu() {
  const pop=$('popover');
  if(!pop.hidden&&(pop.classList.contains('model-popover')||pop.classList.contains('permission-popover'))&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
    const ghost=pop.cloneNode(true);ghost.removeAttribute('id');ghost.querySelectorAll('[id]').forEach(el=>el.removeAttribute('id'));ghost.setAttribute('aria-hidden','true');ghost.inert=true;ghost.classList.add('popover-exit');pop.parentElement.append(ghost);setTimeout(()=>ghost.remove(),160);
  }
  $('popover').hidden=true;
  $('popover').classList.remove('model-popover');
  $('modelControl').setAttribute('aria-expanded','false');
  if($('popover').parentElement!==document.body)document.body.append($('popover'));
}
function dialog(title, content, wide=false) {
  closeMenu(); $('dialog').classList.toggle('wide',wide);
  $('dialogBody').innerHTML='<div class="dialog-head"><h2>'+title+'</h2>'+button('close-dialog',icon('x'),undefined,'icon-btn')+'</div>'+content;
  if(!$('dialog').open) $('dialog').showModal();
}
function closeDialog() { $('dialog').close(); }
function updateDrawers() {
  const small=matchMedia('(max-width:910px)').matches;
  $('scrim').hidden=!(small && !$('app').classList.contains('hide-right') || matchMedia('(max-width:650px)').matches && !$('app').classList.contains('hide-left'));
  document.querySelector('.top-task')?.setAttribute('aria-expanded',String(statusPreviewOpen));
  const closeLeft=document.querySelector('.brand-row [data-do="sidebar"]');
  if(closeLeft){
    const mobile=matchMedia('(max-width:650px)').matches;
    const label=mobile?'关闭会话栏':'收起会话栏';
    closeLeft.innerHTML=icon(mobile?'x':'panel');
    closeLeft.setAttribute('aria-label',label);
    closeLeft.title=label;
  }
}
function renderSessions() {
  const row=session=>'<div class="session '+(session.id===active&&!isHome?'active':'')+'">'+button('session','<span>'+escapeHTML(session.name)+'</span>',session.id,'')+button('session-menu',icon('more'),session.id,'icon-btn')+'</div>';
  const workspaces=[...new Set([...workspaceNames,...sessions.map(session=>session.workspace)])];
  $('sessions').innerHTML='<div class="nav-group"><div class="nav-label">置顶</div>'+sessions.filter(session=>session.pin&&!session.archived).map(row).join('')+'</div>'+
    workspaces.map(workspace=>'<details class="nav-group workspace-group" open><summary class="nav-label" title="'+escapeHTML(workspace)+'">'+icon('folder')+escapeHTML(workspaceLabel(workspace))+icon('down')+'</summary>'+sessions.filter(session=>!session.pin&&!session.archived&&session.workspace===workspace).map(row).join('')+'</details>').join('');
}

const demoTools=[
  {kind:'read',label:'读取 AGENTS.md',output:files['AGENTS.md'].lines.join('\n')},
  {kind:'modify',label:'修改 App.py',file:'App.py',diff:files['App.py']},
  {kind:'modify',label:'修改 ui.css',file:'ui.css',diff:files['ui.css']},
  {kind:'modify',label:'修改 plan.md',file:'plan.md',diff:files['plan.md']},
  {kind:'shell',label:'Shell',command:'python3 check_layout.py',shellOutput:'Checking layout... OK\nDone.',durationMs:3000}
];
function toolTrace(key) {
  const tools=[];
  for(const operation of demoTools) {
    tools.push({type:'thinking',id:key+'-thought-'+tools.length,seconds:5,active:false});
    tools.push({type:'tool',id:key+'-tool-'+tools.length,...operation,status:'done'});
  }
  return renderRunTrace({tools,demo:true},key);
}
const isFileChange=step=>step.type==='tool'&&step.diff&&typeof (step.file||step.diff.path)==='string';
const lineCount=value=>Number.isFinite(value)?value:0;
const deltaMarkup=diff=>'<span class="add">+'+lineCount(diff.plus)+'</span><span class="del">−'+lineCount(diff.minus)+'</span>';
function traceStats(steps) {
  const changes=steps.filter(isFileChange);
  return {
    count:new Set(changes.map(step=>step.file||step.diff.path)).size,
    added:changes.reduce((sum,step)=>sum+lineCount(step.diff.plus),0),
    removed:changes.reduce((sum,step)=>sum+lineCount(step.diff.minus),0)
  };
}
function isLiveTrace(message) {
  if(message.runStatus&&message.runStatus!=='running')return false;
  if(!busy||!activeRunMessage)return false;
  return message===activeRunMessage||Boolean(message.runId&&message.runId===activeRunMessage.runId);
}
function hasPublicReasoning(step) {
  return typeof step.reasoning==='string'&&Boolean(step.reasoning.trim());
}
function isNearScrollEnd(node,threshold=32) {
  return node.scrollHeight-node.clientHeight-node.scrollTop<=threshold;
}
function updatePublicReasoning(step) {
  if(!hasPublicReasoning(step))return false;
  const node=document.querySelector('[data-cot-placeholder]');
  if(!node||node.dataset.reasoningStep!==step.id)return false;
  const follow=isNearScrollEnd(node,12);
  node.textContent=step.reasoning;
  if(follow)node.scrollTop=node.scrollHeight;
  return true;
}
function renderRunTrace(message,key,extraLive=false) {
  const steps=Array.isArray(message.tools)?message.tools:[];
  if(!steps.length)return '';
  const previous=renderedTraceState.get(key);
  const live=extraLive||isLiveTrace(message)||Boolean(!message.runId&&!message.runStatus&&busy&&previous?.live);
  const justFinished=previous?.live&&!live&&(message.runStatus||!busy);
  const view=justFinished?null:previous;
  if(justFinished&&steps.some(step=>step.id===cotExpandedStep))cotExpandedStep=null;
  const rows=steps.map((step,index)=>{
    if(step.type==='thinking'){
      const canExpand=hasPublicReasoning(step);
      const expanded=canExpand&&cotExpandedStep===step.id;
      const id=escapeHTML(step.id);
      const time='<span class="thinking-orb" aria-hidden="true"></span><span>'+(step.active?'思考中':'思考了')+' <span class="thinking-seconds" data-step="'+id+'">'+lineCount(step.seconds)+'</span> 秒</span>';
      return '<div class="thinking-step '+(step.active?'is-active':'')+'">'+(canExpand?
        '<button type="button" class="thinking-toggle" data-do="toggle-cot" data-value="'+id+'" aria-expanded="'+expanded+'" aria-label="'+(expanded?'收起':'展开')+'公开思考过程">'+time+'<span class="thinking-chevron">'+icon('down')+'</span></button>':
        '<span class="thinking-time">'+time+'</span>')+
        (expanded?'<div class="public-reasoning trace-scroll" data-cot-placeholder data-reasoning-step="'+id+'" data-trace-scroll="reasoning" tabindex="0" aria-label="公开思考过程">'+escapeHTML(step.reasoning)+'</div>':'')+'</div>';
    }
    const stepId=escapeHTML(step.id||('tool-'+index));
    const running=step.status==='running';
    const failed=step.status==='error'||step.status==='failed'||step.isError===true;
    const stopped=step.status==='stopped'||step.status==='cancelled';
    const status=failed?'失败':stopped?'已停止':running?(message.runStatus&&message.runStatus!=='running'?'未完成':'等待结果'):'完成';
    const iconName=step.kind==='shell'?'terminal':'file';
    const rawLabel=String(step.label||step.name||'工具');
    // 路径在末段目录处拆分：窄屏时只压缩前段，文件名始终可见（中段省略）。
    const label='<span class="trace-tool-label" title="'+escapeHTML(rawLabel)+'">'+toolLabelParts(rawLabel)+'</span>';
    const count=isFileChange(step)?'<span class="diff-count">'+deltaMarkup(step.diff)+'</span>':'';
    const duration=Number.isFinite(step.durationMs)?'<span class="trace-duration">'+formatToolDuration(step.durationMs)+'</span>':'';
    const end='<span class="end trace-tool-status '+(running&&live?'tool-running':failed||stopped?'tool-stopped':'')+'">'+(running&&live?'<span class="spinner" aria-hidden="true"></span>':'')+status+'</span>';
    return '<details class="tool-detail run-tool" data-step-id="'+stepId+'" '+(view?.tools.has(step.id||('tool-'+index))?'open':'')+'><summary>'+icon('chevron')+icon(iconName)+label+count+'<span class="trace-tool-meta">'+duration+end+'</span></summary><div class="tool-info">'+renderToolDetails(step,status,message.demo)+'</div></details>';
  }).join('');
  const {count,added,removed}=traceStats(steps);
  const thoughts=steps.filter(step=>step.type==='thinking');
  const summary=[];
  if(thoughts.length){
    const thought=thoughts.find(step=>step.active);
    const seconds=thought?'<span class="thinking-seconds" data-step="'+escapeHTML(thought.id)+'">'+lineCount(thought.seconds)+'</span>':String(thoughts.reduce((sum,step)=>sum+lineCount(step.seconds),0));
    summary.push((thought?'思考中 ':'思考 ')+seconds+' 秒');
  }
  const toolCount=steps.length-thoughts.length;
  if(toolCount){
    // PRD:196-200：按类型拆分「写入/修改/Shell」次数，而不是笼统的「工具 N 次」。
    const writes=new Set(steps.filter(step=>step.type==='tool'&&step.kind==='modify'&&/写入/.test(String(step.label||''))).map(step=>step.file||'')).size;
    const edits=new Set(steps.filter(step=>step.type==='tool'&&step.kind==='modify'&&!/写入/.test(String(step.label||''))).map(step=>step.file||'')).size;
    const shells=steps.filter(step=>step.type==='tool'&&step.kind==='shell').length;
    const detail=[];
    if(writes)detail.push('写入 '+writes+' 个文件');
    if(edits)detail.push('修改 '+edits+' 个文件');
    if(shells)detail.push('Shell '+shells+' 次');
    summary.push(detail.length?detail.join('，'):'工具 '+toolCount+' 次');
  }
  const stats=count?'<span class="run-trace-stats"><span>修改 '+count+' 个文件</span><span class="run-trace-delta"><b>+'+added+'</b><b>−'+removed+'</b></span></span>':'';
  return '<details class="trace run-trace" data-trace-key="'+escapeHTML(key)+'" data-trace-live="'+live+'" '+(view?.open?'open':'')+'><summary class="run-trace-heading"><span class="run-trace-mark"><span class="budian" aria-hidden="true"></span></span><strong>本轮进展</strong><span class="run-trace-overview">'+summary.join(' · ')+'</span>'+stats+'<span class="run-trace-chevron">'+icon('chevron')+'</span></summary><div class="run-trace-steps">'+rows+'</div></details>';
}
function formatToolDuration(ms) {
  if(ms===0)return '0 毫秒';
  if(ms<1000)return ms+' 毫秒';
  return formatRunDuration(ms);
}
// 工具标签里出现路径时，把最后一段（文件名）单独保留，前段可省略号截断。
function toolLabelParts(text) {
  const value=String(text||'').trim();
  const slash=Math.max(value.lastIndexOf('/'),value.lastIndexOf('\\'));
  if(slash>0&&slash<value.length-1){
    return '<span class="trace-label-lead">'+escapeHTML(value.slice(0,slash+1))+'</span><span class="trace-label-tail">'+escapeHTML(value.slice(slash+1))+'</span>';
  }
  return '<span class="trace-label-lead">'+escapeHTML(value)+'</span>';
}
function traceCode(text,label) {
  return '<pre class="code trace-scroll trace-output" data-trace-scroll="'+label+'" tabindex="0" aria-label="'+label+'">'+escapeHTML(text)+'</pre>';
}
function renderToolDetails(step,status,demo) {
  const change=isFileChange(step);
  const diff=change?renderFileDiff(step.file||step.diff.path,'conversation',step.diff,demo?'':step.id):'';
  const command=typeof step.command==='string'&&step.command?'<div class="trace-field"><span>命令</span>'+traceCode(step.command,'命令')+'</div>':'';
  const output=typeof step.shellOutput==='string'?step.shellOutput:step.output;
  const shellMeta=[step.shellStatus,Number.isInteger(step.exitCode)?'退出码 '+step.exitCode:''].filter(Boolean).join(' · ');
  const metadata=shellMeta?'<div class="trace-field"><span>'+escapeHTML(shellMeta)+'</span></div>':'';
  const outputLabel=step.kind==='shell'?'输出':'工具结果';
  const outputView=typeof output==='string'?(output?traceCode(output,outputLabel):'<p class="quiet">没有输出</p>'):'';
  return diff+command+metadata+(outputView?'<div class="trace-field"><span>'+outputLabel+'</span>'+outputView+'</div>':'')||
    '<p class="trace-no-detail">'+(status==='等待结果'?'等待工具结果':status==='未完成'?'工具未完成':'未收到工具详情')+'</p>';
}
function renderFileDiff(name,origin='conversation',file=files[name],stepId='') {
  if(!file)return '';
  let oldLine=1,newLine=1;
  const patch=typeof file.patch==='string';
  const lines=patch?file.patch.split('\n'):(file.lines||[]);
  let inHunk=!patch;
  const rows=lines.map(line=>{
    if(patch){
      const header=line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
      if(header){
        inHunk=true;oldLine=Number(header[1]);newLine=Number(header[2]);return '';
      }
      if(!inHunk||!/^[-+ ]/.test(line))return '';
    }
    const kind=line.startsWith('+')?'add':line.startsWith('-')?'del':'context';
    const content=kind==='context'&&!patch?line:line.slice(1);
    const oldNumber=kind==='add'?'':oldLine++;
    const newNumber=kind==='del'?'':newLine++;
    return '<div class="diff-row '+kind+'"><span class="diff-line-number">'+(oldNumber||'')+'</span><span class="diff-line-number">'+(newNumber||'')+'</span><span class="diff-sign" aria-hidden="true">'+(kind==='add'?'+':kind==='del'?'−':'')+'</span><code>'+escapeHTML(content||' ')+'</code></div>';
  }).join('');
  const safeName=escapeHTML(name);
  const opener=origin==='sidebar'?'<strong>'+safeName+'</strong>':'<button type="button" data-do="'+(stepId?'open-trace-diff':'open-side-diff')+'" data-value="'+escapeHTML(stepId||name)+'" aria-label="在右侧打开 '+safeName+' 差异">'+safeName+'</button>';
  return '<div class="diff-panel '+(origin==='sidebar'?'sidebar-diff':'inline-diff')+'" data-file-panel="'+safeName+'"><div class="diff-toolbar"><div class="diff-file-title"><span class="diff-file-mark">'+icon('file')+'</span><span>'+opener+'<small>'+escapeHTML(file.absolutePath||file.path||name)+'</small></span></div><div class="diff-total">'+deltaMarkup(file)+'</div></div>'+
    (rows?'<div class="diff-code trace-scroll" data-trace-scroll="diff" role="region" tabindex="0" aria-label="'+safeName+' 差异">'+rows+'</div>':'<p class="trace-no-detail">'+(patch&&!file.patch?'内容未发生变化':'未收到差异内容')+'</p>')+'</div>';
}
function traceScrollKey(node) {
  const parent=node.closest('[data-step-id]');
  return (parent?.dataset.stepId||node.dataset.reasoningStep||'')+'|'+node.dataset.traceScroll;
}
function readTraceView(conversation) {
  return new Map([...conversation.querySelectorAll('[data-trace-key]')].map(trace=>[
    trace.dataset.traceKey,{
      open:trace.open,
      live:trace.dataset.traceLive==='true',
      tools:new Set([...trace.querySelectorAll('.run-tool[open]')].map(tool=>tool.dataset.stepId)),
      scroll:new Map([...trace.querySelectorAll('[data-trace-scroll]')].map(node=>[
        traceScrollKey(node),{top:node.scrollTop,left:node.scrollLeft,follow:node.hasAttribute('data-cot-placeholder')&&node.clientHeight>0&&isNearScrollEnd(node,12)}
      ]))
    }
  ]));
}
function restoreTraceView(conversation) {
  for(const trace of conversation.querySelectorAll('[data-trace-key][open]')){
    const view=renderedTraceState.get(trace.dataset.traceKey);
    if(!view)continue;
    for(const node of trace.querySelectorAll('[data-trace-scroll]')){
      const scroll=view.scroll.get(traceScrollKey(node));
      if(!scroll)continue;
      node.scrollTop=scroll.follow?node.scrollHeight:scroll.top;
      node.scrollLeft=scroll.left;
    }
  }
}
function renderRunStatus(message) {
  if(busy&&message===activeRunMessage&&runStartedAt){
    return '<div class="active-line" role="status"><span class="budian" aria-hidden="true"></span><strong>工作中</strong><span id="runElapsed">'+formatRunDuration(Date.now()-runStartedAt)+'</span></div>';
  }
  if(!message.runStatus||message.runStatus==='running'||!Number.isFinite(message.runDurationMs))return '';
  const status={completed:'已完成',cancelled:'已停止',failed:'运行失败'}[message.runStatus];
  return status?'<div class="active-line run-finished"><span class="budian" aria-hidden="true"></span><strong>'+status+'</strong><span>'+formatRunDuration(message.runDurationMs)+'</span></div>':'';
}
function traceFocusKey(node) {
  const trace=node?.closest('[data-trace-key]');
  if(!trace)return '';
  const tool=node.closest('[data-step-id]');
  return JSON.stringify([trace.dataset.traceKey,tool?.dataset.stepId,node.tagName,node.dataset.do,node.dataset.value,node.dataset.traceScroll]);
}
// runtime 每个 step 会产生一条带 tools 的 assistant 消息；同一用户回合合并为一条轨迹：
// 只显示一个“本轮进展”摘要头（P10 默认折叠），展开后查看各步骤。
// 答案按空行切段，用可控段距代替 pre-wrap 的整行空白（行间距过大）。
/* budian-harness-VisualUI 可视化回答（budian 自有组件，展示类子集）：
   模型在回复中输出 ```budian-harness-VisualUI 围栏 JSON，前端渲染为原生卡片。
   防御性渲染：只取白名单字段，所有字符串经 escapeHTML，数字强转。 */
function vuiEscape(value){ return escapeHTML(String(value??'')); }
function vuiNum(value){ const n=Number(value); return Number.isFinite(n)?n:0; }
function vuiToneClass(tone){ return ['good','warn','bad'].includes(tone)?' tone-'+tone:''; }
function vuiRender(node){
  if(!node||typeof node!=='object'||typeof node.type!=='string')return '';
  switch(node.type){
    case 'stack': case 'row': {
      const kids=Array.isArray(node.children)?node.children.map(vuiRender).join(''):'';
      const title=typeof node.title==='string'?'<div class="vui-title">'+vuiEscape(node.title)+'</div>':'';
      return '<div class="vui-stack '+node.type+'">'+title+kids+'</div>';
    }
    case 'text':
      return '<div class="vui-text">'+vuiEscape(node.text)+'</div>';
    case 'metric':
      return '<div class="vui-metric'+vuiToneClass(node.tone)+'"><span class="vui-label">'+vuiEscape(node.label)+'</span><strong class="vui-value">'+vuiEscape(node.value)+'</strong>'+(node.caption?'<small>'+vuiEscape(node.caption)+'</small>':'')+'</div>';
    case 'callout':
      return '<div class="vui-callout'+vuiToneClass(node.tone)+'">'+vuiEscape(node.text)+'</div>';
    case 'steps': {
      const items=Array.isArray(node.items)?node.items:[];
      return '<div class="vui-steps">'+items.map(item=>{
        if(!item||typeof item!=='object')return '';
        const st=['done','current','todo','failed'].includes(item.status)?item.status:'todo';
        return '<div class="vui-step is-'+st+'"><span class="vui-step-dot"></span><div><strong>'+vuiEscape(item.label)+'</strong>'+(item.detail?'<small>'+vuiEscape(item.detail)+'</small>':'')+'</div></div>';
      }).join('')+'</div>';
    }
    case 'compare': {
      const items=Array.isArray(node.items)?node.items:[];
      return '<div class="vui-compare">'+items.map(item=>{
        if(!item||typeof item!=='object')return '';
        const rows=Array.isArray(item.rows)?item.rows:[];
        return '<div class="vui-compare-item"><div class="vui-compare-head"><strong>'+vuiEscape(item.title)+'</strong>'+(item.badge?'<span class="vui-badge">'+vuiEscape(item.badge)+'</span>':'')+'</div>'
          +rows.map(row=>Array.isArray(row)&&row.length>=2?'<div class="vui-compare-row"><span>'+vuiEscape(row[0])+'</span><b>'+vuiEscape(row[1])+'</b></div>':'').join('')+'</div>';
      }).join('')+'</div>';
    }
    case 'chart': {
      const cats=Array.isArray(node.categories)?node.categories.map(vuiEscape):[];
      const kind=['bar','hbar','line','donut'].includes(node.kind)?node.kind:'bar';
      const series=Array.isArray(node.series)&&node.series.length?node.series:[{values:cats.map(()=>0)}];
      if(kind==='donut'){
        const vals=series[0]&&Array.isArray(series[0].values)?series[0].values.map(vuiNum):[];
        const total=vals.reduce((a,b)=>a+b,0)||1;
        let acc=0;const segs=vals.map(v=>{const from=acc/total*100;acc+=v;return vuiEscape((v/total*100).toFixed(1))+'% '+from.toFixed(1)+'%';});
        const colors=['var(--accent)','#48b478','#e0a13c','#c75d63','#7a6fd0','#4aa3c0'];
        const gradient=segs.map((seg,i)=>colors[i%colors.length]+' '+seg).join(',');
        return '<div class="vui-chart vui-donut"><div class="vui-donut-ring" style="background:conic-gradient('+gradient+')"><span>'+vuiEscape((total?Math.round(vals.reduce((a,b)=>a+b,0)):0))+'</span></div>'
          +'<div class="vui-legend">'+cats.map((c,i)=>'<span><i style="background:'+(colors[i%colors.length])+'"></i>'+c+' <b>'+vuiNum(vals[i])+'</b></span>').join('')+'</div>'
          +(node.caption?'<small class="vui-caption">'+vuiEscape(node.caption)+'</small>':'')+'</div>';
      }
      if(kind==='line'){
        const vals=series[0]&&Array.isArray(series[0].values)?series[0].values.map(vuiNum):[];
        const max=Math.max(1,...vals),min=Math.min(...vals,0);
        const points=vals.map((v,i)=>((i/Math.max(1,vals.length-1))*100).toFixed(2)+','+(100-((v-min)/Math.max(1e-9,max-min))*100).toFixed(2)).join(' ');
        return '<div class="vui-chart vui-line"><svg viewBox="0 0 100 100" preserveAspectRatio="none"><polyline points="'+points+'" fill="none" stroke="var(--accent)" stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg>'
          +'<div class="vui-axis">'+cats.map(c=>'<span>'+c+'</span>').join('')+'</div>'
          +(node.caption?'<small class="vui-caption">'+vuiEscape(node.caption)+'</small>':'')+'</div>';
      }
      const vals=series[0]&&Array.isArray(series[0].values)?series[0].values.map(vuiNum):[];
      const max=Math.max(1,...vals);
      return '<div class="vui-chart vui-'+kind+'">'+cats.map((c,i)=>{
        const pct=(vals[i]/max*100).toFixed(1);
        return '<div class="vui-bar-col"><div class="vui-bar-track"><div class="vui-bar-fill" style="'+(kind==='bar'?'height:':'width:')+pct+'%"></div></div><span>'+c+'</span><b>'+vuiEscape(vals[i])+(node.unit?vuiEscape(node.unit):'')+'</b></div>';
      }).join('')+(node.caption?'<small class="vui-caption">'+vuiEscape(node.caption)+'</small>':'')+'</div>';
    }
    default: return '';
  }
}
function vuiUiBlock(jsonText){
  try{
    const spec=JSON.parse(jsonText);
    const html=typeof spec==='object'?vuiRender(spec):'';
    return html?'<div class="vui-root">'+html+'</div>':'';
  }catch(_){ return ''; }
}

// 微型 Markdown 渲染（模型回复常见子集，先转义再插标签，无第三方依赖）：
// 围栏代码块 / 行内 code / 粗斜体 / 标题 / 列表 / 链接（仅 http(s)）/ @文件粗体。
function mdInline(escaped){
  const codes=[];
  let out=escaped.replace(/`([^`\n]+)`/g,(m,code)=>{codes.push(code);return '\u0000'+(codes.length-1)+'\u0000';});
  out=out.replace(/\*\*([^*\n]+)\*\*/g,'<strong>$1</strong>')
         .replace(/(^|[^*])\*([^*\n]+)\*(?![*])/g,'$1<em>$2</em>')
         .replace(/\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  out=out.replace(/\u0000(\d+)\u0000/g,(m,i)=>'<code class="md-code-inline">'+codes[Number(i)]+'</code>');
  return out;
}
function mdBlockLines(escaped){
  return escaped.split('\n').map(line=>{
    const heading=line.match(/^(#{1,4})\s+(.*)$/);
    if(heading)return '<span class="md-h md-h'+heading[1].length+'">'+mdInline(heading[2])+'</span>';
    const bullet=line.match(/^\s*[-*•]\s+(.*)$/);
    if(bullet)return '<span class="md-li">'+mdInline(bullet[1])+'</span>';
    const ordered=line.match(/^\s*(\d+)[.、)]\s+(.*)$/);
    if(ordered)return '<span class="md-li md-ol"><small>'+ordered[1]+'</small>'+mdInline(ordered[2])+'</span>';
    return mdInline(line);
  }).join('<br>');
}
function answerInnerHTML(text){
  const raw=String(text??'');
  const mention=/(^|[\s(（【])@([\w./\-]+\.[A-Za-z0-9]{1,10})/g;
  const blocks=raw.split(/(?:^|\n)```[ \t]*([\w-]*)[ \t]*\n([\s\S]*?)\n```(?:\n|$)/);
  // split 产物交替为 [text, lang, code, text, ...]
  let html='';
  for(let i=0;i<blocks.length;i+=1){
    // split 产物交替为 [text, lang, code, text, ...]；code 段处理后让 for 的 i+=1 落到下一个 text。
    if(i%3===1){
      if(String(blocks[i]).toLowerCase()==='budian-harness-visualui'){
        const card=vuiUiBlock(blocks[i+1]||'');
        if(card){html+=card;i+=1;continue;}
      }
      html+='<pre class="code md-code'+(blocks[i]?' lang-'+escapeHTML(blocks[i]):'')+'">'+escapeHTML(blocks[i+1]||'')+'</pre>';i+=1;continue;
    }
    const parts=blocks[i].split(/\n{2,}/);
    html+=parts.map(part=>{
      if(!part.trim())return '';
      const escaped=escapeHTML(part);
      return '<span class="answer-p">'+mdBlockLines(escaped)
        .replace(mention,(m,lead,path)=>lead+'<strong class="file-reference">@'+path+'</strong>')+'</span>';
    }).join('');
  }
  return html||'<span class="answer-p"></span>';
}
function answerMarkup(text,streaming){
  return '<p class="answer '+(streaming?'streaming-answer':'')+'" '+(streaming?'data-stream-answer="true"':'')+'>'+answerInnerHTML(text)+'</p>';
}
window.answerInnerHTML=answerInnerHTML;
function renderMessageTurns(){
  const messages=current().messages||[];
  const turns=[];
  messages.forEach((message,index)=>{
    if(message.role==='user'||!turns.length)turns.push({user:message.role==='user'?message:null,userIndex:index,assistants:[]});
    if(message.role!=='user')turns.at(-1).assistants.push({message,index});
  });
  return turns.map(turn=>{
    let html='';
    if(turn.user){
      if(turn.user.synthetic||turn.user.injection){
        html+='<div class="turn note-turn" id="msg'+turn.userIndex+'"><div class="system-note">'+escapeHTML(turn.user.text)+'</div></div>';
      }else{
        html+='<div class="turn user-turn" id="msg'+turn.userIndex+'"><div class="turn-meta">你</div><div class="user-message">'+escapeHTML(turn.user.text)+'</div></div>';
      }
    }
    if(!turn.assistants.length)return html;
    const tools=turn.assistants.flatMap(entry=>Array.isArray(entry.message.tools)?entry.message.tools:[]);
    const anyLive=turn.assistants.some(entry=>isLiveTrace(entry.message));
    const first=turn.assistants[0],last=turn.assistants.at(-1);
    const traceKey=first.message.id||('msg'+first.index);
    const trace=tools.length?renderRunTrace({tools,demo:false,runId:last.message.runId,runStatus:anyLive?'running':last.message.runStatus},traceKey,anyLive):'';
    const answers=turn.assistants.map(entry=>{
      const text=String(entry.message.text??'');
      if(!text&&!entry.message.streaming)return '';
      return answerMarkup(text,entry.message.streaming);
    }).join('');
    // P16-1 父回合子代理卡片：合并本回合各消息 msg.agents；无真实 agents 不渲染空块。
    const turnAgents=mergeTurnAgents(turn.assistants);
    const agentCards=turnAgents.length?turnAgentCards(turnAgents):'';
    return html+'<div class="turn" id="msg'+first.index+'">'+trace+answers+renderRunStatus(last.message)+agentCards+'</div>';
  }).join('');
}
function renderFeed() {
  const conversation=$('conversation'),feed=$('feed');
  const viewId=isHome?null:active;
  const sameView=viewId===renderedConversation;
  const follow=!sameView||isNearScrollEnd(feed,48);
  const scrollTop=feed.scrollTop;
  if(!sameView){cotExpandedStep=null;selectedTraceDiff=null;}
  renderedTraceState=sameView?readTraceView(conversation):new Map();
  const focusKey=sameView?traceFocusKey(document.activeElement):'';
  renderedConversation=viewId;
  $('app').classList.toggle('home-mode',isHome); $('app').classList.toggle('chat-mode',!isHome); $('home').hidden=!isHome; $('feed').hidden=isHome;
  $('crumbTitle').textContent=isHome?'新建对话':current().name;
  // chat 模式解除 hidden，让顶栏显示当前会话标题；home 模式保持隐藏。
  $('crumbTitle').hidden=isHome;
  $('prompt').placeholder='输入提示… / 命令 · @ 引用';
  document.querySelector('.reveal-left').innerHTML=icon(isHome?'menu':'panel');

  let html='';
  if(current().demo) html=
    '<div class="turn user-turn" id="turn0"><div class="turn-meta">你 <span>今天 09:41</span></div><div class="user-message">按手写 PRD 整理工作区首页。保持界面简洁，任务、文件和子代理都可以随时查看。</div></div>'+
    '<div class="turn" id="turn1">'+toolTrace('demo')+'<p class="answer">好的。我先读取工作区约定，再整理三栏布局和输入框交互。</p>'+
    '<p class="answer">首页结构已搭好，当前的改动在 <button class="inline-file" data-do="file" data-value="App.py">App.py</button> 和 <span class="file-reference"><button class="inline-file" data-do="file" data-value="ui.css">ui.css</button>。</span>\n我会按任务需要安排子代理，接着完成任务面板和文件差异预览。</p>'+
    '<div class="agent-links">'+agentLaunches(current().agents||[])+'</div></div>';
  html+=renderMessageTurns();
  html+=queue.map((text,index)=>'<div class="turn user-turn pending-turn" id="queued'+index+'"><div class="turn-meta">你</div><div class="user-message">'+escapeHTML(text)+'</div><div class="interject-row"><span class="interject-label">'+icon('branch')+'下一步时发出</span><button type="button" class="interject-action" data-do="queue-send" data-value="'+index+'">立即发送</button><button type="button" class="interject-action muted" data-do="remove-queue" data-value="'+index+'">撤回</button></div></div>').join('');
  conversation.innerHTML=html;
  restoreTraceView(conversation);
  syncAgentClock();
  if(focusKey)[...conversation.querySelectorAll('.run-trace summary,.run-trace button,[data-trace-scroll]')].find(node=>traceFocusKey(node)===focusKey)?.focus({preventScroll:true});
  $('timeline').hidden=isHome;
  renderTimeline();
  $('feed').onmouseup=()=>{
    const selection=window.getSelection();
    const answer=selection?.anchorNode?.parentElement?.closest('.answer');
    if(answer&&answer.contains(selection.focusNode)&&selection.toString().trim()) {
      $('references').hidden=false;
      $('references').innerHTML=button('quote',icon('copy')+'引用',selection.toString(),'chip');
    }
  };
  updateSendControl();
  renderSessions(); renderStrip(); renderInspector();
  if(!isHome)feed.scrollTop=follow?feed.scrollHeight:scrollTop;
}
// 快速索引预览取第一句：按句末标点截断，无标点时取整段（换行折叠为空格）。
function firstSentence(text){
  const raw=String(text||'').replace(/\s+/g,' ').trim();
  if(!raw)return '';
  const match=raw.match(/^[^。！？!?…]*[。！？!?…]/);
  return (match?match[0]:raw).trim();
}
function renderTimeline(){
  const turns=[...$('conversation').querySelectorAll('.turn')];
  const pairs=[];
  for(const turn of turns){
    if(turn.classList.contains('pending-turn'))continue;
    if(turn.classList.contains('user-turn'))pairs.push({id:turn.id,user:firstSentence(turn.querySelector('.user-message')?.textContent),assistant:''});
    else if(pairs.length&&!pairs.at(-1).assistant)pairs.at(-1).assistant=firstSentence(turn.querySelector('.answer')?.textContent);
  }
  $('timeline').innerHTML=pairs.map((pair,index)=>'<button type="button" class="jump-mark" data-do="jump" data-value="'+escapeHTML(pair.id)+'" aria-label="定位第 '+(index+1)+' 轮对话" aria-expanded="false"><span class="jump-preview"><span><b>你</b>'+escapeHTML(pair.user)+'</span><span><b>模型</b>'+escapeHTML(pair.assistant||'等待回复')+'</span></span></button>').join('');
}
function formatRunDuration(milliseconds){
  const seconds=Math.max(0,Math.floor(milliseconds/1000));
  const hours=Math.floor(seconds/3600),minutes=Math.floor(seconds%3600/60),remaining=seconds%60;
  if(hours)return hours+' 小时 '+minutes+' 分 '+remaining+' 秒';
  if(minutes)return minutes+' 分 '+remaining+' 秒';
  return remaining+' 秒';
}
// PRD §9：写入/修改的代码差异实时刷新（每秒）。后端在工具完成时发 file.changed；
// 这里每秒重算并刷新统计/差异面板，保证运行期间 UI 与最新数据同步（无数据时无副作用）。
let liveDiffTimer=null;
function refreshLiveDiffStats(){
  if(!busy)return;
  const tools=Array.isArray(activeRunMessage?.tools)?activeRunMessage.tools:[];
  const editing=tools.some(step=>step.type==='tool'&&(step.kind==='modify'||step.kind==='write'||step.kind==='edit'));
  if(!editing)return;
  try{renderStrip();}catch{}
  try{if(tab==='files')renderInspector();}catch{}
}
function startRunClock(){
  clearInterval(runClock);runStartedAt=Date.now();
  runClock=setInterval(()=>{const target=$('runElapsed');if(busy&&target)target.textContent=formatRunDuration(Date.now()-runStartedAt);if(statusPreviewOpen)renderStatusPreview(tab);refreshLiveDiffStats();},1000);
}
function stopRunClock(){clearInterval(runClock);runClock=null;runStartedAt=null;clearInterval(liveDiffTimer);liveDiffTimer=null;}
function clearRunTimers(){clearTimeout(timer);clearTimeout(thinkingTimer);clearTimeout(toolTimer);clearTimeout(streamTimer);}
function finishMockRun(message,text,token){
  if(token!==runToken||!busy)return;
  const characters=Array.from('修改已完成，代码差异已整理；本轮改动共 3 个文件。');
  message.streaming=true;renderFeed();
  let cursor=0;
  const stream=()=>{
    if(token!==runToken||!busy)return;
    message.text+=characters.slice(cursor,cursor+2).join('');cursor+=2;
    const answer=document.querySelector('#conversation .streaming-answer');
    if(answer)answer.textContent=message.text;
    if(cursor<characters.length){streamTimer=setTimeout(stream,44);return;}
    message.streaming=false;message.runStatus='completed';message.runDurationMs=Date.now()-runStartedAt;
    busy=false;activeRunMessage=null;cotExpandedStep=null;stopRunClock();renderFeed();
    if(/提问|选择|选项/.test(text)){questionIndex=0;questionAnswers=[];question();}
    if(queue.length){const next=queue.shift();renderQueue();send(next);}
  };
  streamTimer=setTimeout(stream,100);
}
function runMockToolSequence(session,text){
  const token=++runToken;
  activeRunMessage={role:'assistant',text:'',tools:[],streaming:true,demo:true};
  session.messages.push(activeRunMessage);
  const message=activeRunMessage;
  const operations=demoTools;
  const runOperation=index=>{
    if(token!==runToken||!busy)return;
    if(index>=operations.length){finishMockRun(message,text,token);return;}
    const thought={type:'thinking',id:'thought-'+token+'-'+index,seconds:1,active:true};
    message.tools.push(thought);renderFeed();
    let seconds=1;
    const think=()=>{
      if(token!==runToken||!busy)return;
      if(seconds>=5){
        thought.active=false;
        const operation=operations[index];
        const tool={type:'tool',id:'tool-'+token+'-'+index,kind:operation.kind,label:operation.label,command:operation.command,status:'running'};
        message.tools.push(tool);renderFeed();
        toolTimer=setTimeout(()=>{
          if(token!==runToken||!busy)return;
          Object.assign(tool,operation,{status:'done'});renderFeed();
          runOperation(index+1);
        },700);
        return;
      }
      seconds++;thought.seconds=seconds;
      document.querySelectorAll('.thinking-seconds[data-step="'+thought.id+'"]').forEach(counter=>{counter.textContent=String(seconds);});
      thinkingTimer=setTimeout(think,1000);
    };
    thinkingTimer=setTimeout(think,1000);
  };
  renderFeed();
  const intro=Array.from('我先按目标检查工作区，再逐项完成修改。');
  let introIndex=0;
  const streamIntro=()=>{
    if(token!==runToken||!busy)return;
    message.text+=intro.slice(introIndex,introIndex+2).join('');introIndex+=2;
    const answer=document.querySelector('#conversation .streaming-answer');
    if(answer)answer.textContent=message.text;
    if(introIndex<intro.length){streamTimer=setTimeout(streamIntro,48);return;}
    message.streaming=false;renderFeed();
  };
  streamTimer=setTimeout(streamIntro,80);
  runOperation(0);
}
function stopMockRun(){
  ++runToken;clearRunTimers();
  if(activeRunMessage){
    activeRunMessage.streaming=false;
    activeRunMessage.runStatus='cancelled';
    activeRunMessage.runDurationMs=Date.now()-runStartedAt;
    const last=activeRunMessage.tools?.at(-1);
    if(last?.type==='thinking')last.active=false;
    if(last?.type==='tool'&&last.status==='running')last.status='stopped';
  }
  activeRunMessage=null;pendingRun=null;busy=false;stopRunClock();
}
function updateSendControl(){
  const queued=busy&&Boolean($('prompt').value.trim());
  $('send').innerHTML=icon(busy&&!queued?'stop':'send');
  $('send').setAttribute('aria-label',busy?(queued?'追加消息':'停止运行'):'发送消息');
  $('send').title=busy?(queued?'追加消息':'停止运行'):'发送消息';
}
// 兼容 bridge 存的 epoch ms 与后端 ISO 字符串两种 started_at
function goalStartMs(goal){
  const raw=goal&&goal.started_at;
  if(typeof raw==='number'&&Number.isFinite(raw)&&raw>0)return raw;
  if(typeof raw==='string'){const parsed=Date.parse(raw);if(Number.isFinite(parsed))return parsed;}
  return NaN;
}
let goalTick=null;
function ensureGoalTicker(){
  const need=!isHome&&bridgeGoalSid()&&(()=>{const goal=currentGoalRecord();return goal&&String(goal.status||'active')==='active'&&Number.isFinite(goalStartMs(goal));})();
  if(need&&!goalTick)goalTick=setInterval(()=>{
    const chip=document.querySelector('.context-chip.goal-chip small');
    const ms=goalStartMs(currentGoalRecord());
    if(chip&&Number.isFinite(ms))chip.textContent=formatRunDuration(Date.now()-ms);
  },1000);
  else if((!need)&&goalTick){clearInterval(goalTick);goalTick=null;}
}
function renderStrip() {
  $('permission').innerHTML=icon(permission==='full'?'shieldAlert':'shield')+(permission==='full'?'完全权限':'替我审批')+icon('down');
  $('permission').classList.toggle('danger',permission==='full');
  const effortLabelForStrip=effort==='ultra'?'Ultra':(effort?effort.charAt(0).toUpperCase()+effort.slice(1):'');
  $('modelControl').innerHTML='<span class="model-name">'+escapeHTML(model)+'</span> <span class="mono">'+escapeHTML(effortLabelForStrip)+'</span>'+icon('down');
  contextTokens=isHome?0:(current().contextTokens??(current().demo?256000:0));
  // 上下文 gauge：首页隐藏；真实会话 0 也可见，百分比优先读 bridge 写入的 contextDetails。
  let usedPercent=0;
  if(!isHome){
    if(current().demo)usedPercent=contextTokens/10000;
    else{
      const details=current().contextDetails;
      const percent=Number(details?.percent);
      if(Number.isFinite(percent))usedPercent=percent;
      else{
        const used=Number(details?.used_tokens??current().contextTokens??0),limit=Number(details?.context_limit);
        usedPercent=Number.isFinite(used)&&Number.isFinite(limit)&&limit>0?used/limit*100:0;
      }
    }
  }
  // PRD:176：加号/权限/上下文/模型/发送五项常驻——首页也显示上下文 gauge。
  $('context').hidden=false;
  $('context').innerHTML='<span class="ring" style="--used:'+Math.max(0,Math.min(100,Math.round(usedPercent*10)/10))+'%"></span>';
  const stats=changedFileStats(true);
  let goalChip='';
  if(!isHome){
    if(bridgeGoalSid()){
      const goal=currentGoalRecord(),status=goal?String(goal.status||'active'):'none';
      const label={active:'目标进行中',draft:'目标待开始',paused:'已暂停的目标',blocked:'目标已阻塞'}[status];
      const started=goalStartMs(goal);
      const elapsed=(status==='active'&&Number.isFinite(started))?'<small>'+formatRunDuration(Date.now()-started)+'</small>':'';
      if(label)goalChip=button('inspector',icon('target')+'<span>'+label+'</span>'+elapsed,'goal','context-chip goal-chip');
      ensureGoalTicker();
    }else if(current().demo&&goalActive)goalChip=button('inspector',icon('target')+'<span>'+(goalPaused?'已暂停的目标':'目标进行中')+'</span>'+(goalPaused?'':'<small>3h 14m 35s</small>'),'goal','context-chip goal-chip');
  }
  $('contextStrip').innerHTML=isHome?button('workspace',icon('folder')+escapeHTML(workspaceLabel(homeWorkspace))+icon('down'),undefined,'chip'):
    (stats.count?button('file','<span>'+stats.count+' 个文件</span><span class="change-add">+'+stats.added+'</span><span class="change-del">−'+stats.removed+'</span>',stats.names[0],'context-chip change-chip'):'')+goalChip;
}

// 真实 modify 步骤不带 diff：从 bridge 写入的 files（file.changed）里找差异，
// 键可能 是相对路径而步骤是绝对路径，按 record.path 再匹配一次。
function diffForStepFile(path){
  if(typeof path!=='string'||!path)return null;
  const direct=files[path];
  if(direct)return direct;
  for(const name in files){
    const record=files[name];
    if(record&&typeof record==='object'&&String(record.path||'')===path)return record;
  }
  return null;
}
function changedFileStats(latestRun=false){
  const session=current();
  const messages=(session.messages||[]).filter(message=>message.role==='assistant');
  const latest=messages.at(-1);
  const changes=new Map();
  const steps=[];
  if(session.demo&&(!latestRun||!latest))steps.push(...demoTools.filter(step=>step.diff).map(step=>({type:'tool',...step})));
  for(const message of messages){
    if(latestRun&&(latest.runId?message.runId!==latest.runId:message!==latest))continue;
    if(!Array.isArray(message.tools))continue;
    for(const step of message.tools){
      if(!step||step.type!=='tool')continue;
      // 真实会话的 modify 步骤不带 diff，差异由 bridge 从 file.changed 写入 files[path]；按需合并。
      const ownDiff=step.diff&&typeof (step.file||step.diff.path)==='string'?step.diff:null;
      const joinedDiff=ownDiff?null:diffForStepFile(step.file);
      if(!ownDiff&&!joinedDiff)continue;
      steps.push({type:'tool',file:String(ownDiff?(step.file||step.diff.path):step.file),diff:ownDiff||joinedDiff});
    }
  }
  for(const step of steps){
    changes.set(step.file,step.diff);
  }
  const summary=traceStats(latestRun?steps:[...changes].map(([file,diff])=>({type:'tool',file,diff})));
  return {...summary,changes,names:[...changes.keys()]};
}
// Goal REST 接线：bridge 接管 send 后，当前非 demo 会话即可调 POST /api/sessions/{sid}/goal。
function bridgeGoalSid(){
  const session=current();
  if(isHome||!session||session.demo)return null;
  if(!(window.__budianApiBridge&&typeof window.send==='function'&&String(window.send).includes('bridgeSend')))return null;
  return session.id||null;
}
// 顶栏/浮窗的目标状态标签：真实会话读 session.goal.status，demo 沿用全局演示状态。
function goalStatusLabel(){
  const session=current();
  if(!session||session.demo) return goalActive?(goalPaused?'目标已暂停':'目标进行中'):'目标已结束';
  const goal=currentGoalRecord();
  const status=goal?String(goal.status||'active'):'none';
  return {active:'目标进行中',draft:'目标待开始',paused:'目标已暂停',blocked:'目标已阻塞',completed:'目标已完成',deleted:'目标已结束'}[status]||'尚未设定目标';
}
function currentGoalRecord(){
  const session=current();
  if(!session||session.demo)return null;
  const goal=session.goal;
  return goal&&typeof goal==='object'?goal:null;
}
async function patchSession(id,body){
  if(!id)return false;
  try{
    const headers={'Content-Type':'application/json'};
    const res=await fetch('/api/sessions/'+encodeURIComponent(id),{method:'PATCH',headers,body:JSON.stringify(body)});
    if(!res.ok){const payload=await res.json().catch(()=>({}));toast(payload.detail||('保存失败（HTTP '+res.status+'）'));return false;}
    return true;
  }catch(error){toast('保存失败：无法连接后端');return false;}
}
async function postGoalAction(action,text){
  const sid=bridgeGoalSid();
  if(!sid){toast('当前会话未连接后端，目标操作不可用');return null;}
  const body=text===undefined?{action}:{action,text};
  try{
    const headers={'Content-Type':'application/json'};
    const response=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/goal',{method:'POST',headers,body:JSON.stringify(body)});
    let payload=null;
    try{payload=await response.json();}catch{}
    if(!response.ok){
      const detail=payload&&typeof payload.detail==='string'&&payload.detail?payload.detail:'目标操作失败（HTTP '+response.status+'）';
      toast(detail);
      return null;
    }
    // 不本地置位假状态：chip / 面板 / 浮窗刷新以 goal.updated 事件为准（bridge 已处理重渲染）。
    return payload;
  }catch(error){
    toast('目标操作失败：无法连接后端');
    return null;
  }
}
function goalContents(){
  const session=current();
  if(bridgeGoalSid()||!session?.demo){
    const goal=currentGoalRecord();
    if(!goal)return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator"></span><span>当前目标</span><strong>尚未设定</strong></div><p class="goal-panel-text goal-panel-empty">还没有设定目标。设定后，代理会围绕目标持续工作。</p><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="设定目标">'+icon('edit')+'<span>设定目标</span></button></div></section>';
    const status=String(goal.status||'active');
    const stateLabels={active:'运行中',draft:'待开始',paused:'已暂停',completed:'已完成',blocked:'已阻塞',deleted:'已删除'};
    const stateClass=status==='active'?'running':status==='paused'?'paused':'ended';
    const text=goal?String(goal.text||''):'';
    const canEdit=status==='active'||status==='draft';
    const meta=status==='active'?'目标自动续跑进行中':status==='paused'?'暂停中，可随时继续':goal?'目标'+(stateLabels[status]||status)+'（'+status+'）':'还没有设定目标，点击“设定目标”开始。';
    return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator '+stateClass+'"></span><span>当前目标</span><strong>'+(status==='none'?'尚未设定':stateLabels[status]||status)+'</strong></div><p class="goal-panel-text">'+escapeHTML(text||'')+'</p><div class="goal-panel-meta">'+icon('clock')+'<span>'+escapeHTML(meta)+'</span></div><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="修改目标">'+icon('edit')+'<span>'+(canEdit?'修改':'设定目标')+'</span></button>'+(status==='active'?'<button type="button" data-do="pause-goal" aria-label="暂停目标">'+icon('pause')+'<span>暂停</span></button>':'')+(status==='paused'?'<button type="button" data-do="pause-goal" aria-label="继续目标">'+icon('play')+'<span>继续</span></button>':'')+(goal&&status!=='deleted'&&status!=='completed'?'<button type="button" class="goal-remove-action" data-do="stop-goal" aria-label="结束目标">'+icon('x')+'<span>结束</span></button>':'')+'</div></section>';
  }
  const state=goalActive?(goalPaused?'已暂停':'运行中'):'已结束';
  const stateClass=goalActive?(goalPaused?'paused':'running'):'ended';
  return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator '+stateClass+'"></span><span>当前目标</span><strong>'+state+'</strong></div><p class="goal-panel-text">'+escapeHTML(goalText)+'</p><div class="goal-panel-meta">'+icon('clock')+'<span>'+(goalActive?(goalPaused?'已暂停':'运行 3h 14m 35s'):'已从当前会话移除')+'</span></div><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="修改目标">'+icon('edit')+'<span>'+(goalActive?'修改':'设定目标')+'</span></button>'+(goalActive?'<button type="button" data-do="pause-goal" aria-label="'+(goalPaused?'继续目标':'暂停目标')+'">'+icon(goalPaused?'play':'pause')+'<span>'+(goalPaused?'继续':'暂停')+'</span></button>':'')+(goalActive?'<button type="button" class="goal-remove-action" data-do="stop-goal" aria-label="结束目标">'+icon('x')+'<span>结束</span></button>':'')+'</div></section>';
}
function openSideDiff(name,step=null) {
  if(tab==='files'&&selectedFile===name&&selectedTraceDiff===step&&!$('app').classList.contains('hide-right')){
    $('app').classList.add('hide-right');updateDrawers();return;
  }
  selectedTraceDiff=step;selectedFile=name;textPreview=null;
  if(!openFiles.includes(name))openFiles.push(name);
  tab='files';$('app').classList.remove('hide-right');renderInspector();updateDrawers();
}
// 纯文本文件预览：GET /api/files（P5/P11 文档全文预览，不高亮）
let textPreview=null;
function openTextPreview(name,rawPath){
  const workspace=String(current()?.workspace||homeWorkspace||'');
  const sessionId=String(current()?.id||'');
  let target=String(rawPath||name||'');
  if(!target.startsWith('/')&&workspace.startsWith('/'))target=workspace.replace(/\/+$/,'')+'/'+target.replace(/^\/+/,'');
  selectedFile=name;selectedTraceDiff=null;
  const request={file:name,path:target,status:'loading',content:''};
  textPreview=request;
  tab='files';$('app').classList.remove('hide-right');
  renderInspector();updateDrawers();
  (async()=>{
    try{
      const headers={};
      const res=await fetch('/api/files?path='+encodeURIComponent(target),{headers});
      if(!res.ok)throw new Error('HTTP '+res.status);
      const text=await res.text();
      if(textPreview!==request||String(current()?.id||'')!==sessionId)return;
      // ≤400 行截断（P11）：超长文件只展示前 400 行并给出提示。
      const allLines=text===''?[]:text.split('\n');
      textPreview={file:name,path:target,status:'ready',lines:allLines.slice(0,400),totalLines:allLines.length,truncated:allLines.length>400};
    }catch(error){
      if(textPreview!==request||String(current()?.id||'')!==sessionId)return;
      textPreview={file:name,path:target,status:'error',content:''};
    }
    renderInspector();
  })();
}
function textPreviewHTML(){
  if(!textPreview)return '';
  const head='<div class="file-preview-head"><span class="diff-file-mark">'+icon('file')+'</span><span><strong>'+escapeHTML(textPreview.file)+'</strong><small>'+escapeHTML(textPreview.path)+'</small></span></div>';
  if(textPreview.status==='loading')return '<div class="file-preview">'+head+'<p class="quiet">正在读取文件…</p></div>';
  if(textPreview.status==='error')return '<div class="file-preview">'+head+'<p class="quiet">无法读取该文件（可能已删除或不在工作区内）。</p></div>';
  return '<div class="file-preview">'+head+'<pre class="file-preview-body">'+escapeHTML(Array.isArray(textPreview.lines)?textPreview.lines.join('\n'):'')+'</pre>'+(textPreview.truncated?'<p class="quiet">文件共 '+textPreview.totalLines+' 行，仅显示前 400 行。</p>':'')+'</div>';
}
// P11 文件面板的“读取过的文件”列表：真实会话工具步骤里带路径、又没有差异的文件。
// 图片扩展名与 bridge 的图片预览一致（bridge 截获 data-do="file" 走 /api/files 直出）。
const IMAGE_FILE_PATTERN=/\.(png|jpe?g|gif|webp)$/i;
function isImageFilePath(path){return IMAGE_FILE_PATTERN.test(String(path||'').split(/[?#]/)[0]);}
function collectPreviewFiles(excludeNames){
  const session=current();
  const excluded=excludeNames instanceof Set?excludeNames:new Set();
  if(!session||session.demo)return [];
  const seen=new Set();
  const out=[];
  for(const message of session.messages||[]){
    if(!Array.isArray(message&&message.tools))continue;
    for(const step of message.tools){
      if(!step||step.type!=='tool'||typeof step.file!=='string'||!step.file)continue;
      if(step.kind==='shell')continue;
      const label=String(step.label||'');
      if(label.startsWith('浏览 '))continue; // list_dir 是目录，不做文本预览
      if(seen.has(step.file)||excluded.has(step.file))continue;
      seen.add(step.file);
      if(!files[step.file])out.push(step.file);
    }
  }
  return out;
}
function filePreviewRow(path){
  const display=String(path).split('/').filter(Boolean).pop()||String(path);
  return button('file',icon('file')+'<span class="panel-name" title="'+escapeHTML(path)+'">'+escapeHTML(display)+'</span><span class="file-kind-hint">'+(isImageFilePath(path)?'图片':'文本')+'</span>',path,'panel-row file-preview-row');
}
// 真实子代理线程：从子会话事件拉取（P11 右栏子代理回复/工具轨迹）
const agentThreads=new Map();
// 同源 REST 使用浏览器会话 cookie。
function apiFetchHeaders(extra){
  const headers={...(extra||{})};
  return headers;
}
// 活跃 run 推断：最后一个 run.started 未被同 run_id 的 completed/failed/cancelled 收尾。
function threadActiveRun(events){
  let active=null;
  for(const event of Array.isArray(events)?events:[]){
    const data=event&&typeof event.data==='object'&&event.data?event.data:{};
    const runId=typeof data.run_id==='string'?data.run_id:'';
    if(event.type==='run.started'&&runId)active={runId,startedAt:parseAgentTime(event.created_at)};
    else if(active&&runId&&active.runId===runId&&(event.type==='run.completed'||event.type==='run.failed'||event.type==='run.cancelled'))active=null;
  }
  return active;
}
function loadAgentThread(agentId,force=false){
  if(!agentId||String(agentId).indexOf('ses_')!==0)return;
  const previous=agentThreads.get(agentId);
  if(previous&&previous.status==='loading')return;
  if(previous&&!force)return;
  // force 时保留已显示内容，拉取完成整体替换，避免闪烁。
  agentThreads.set(agentId,{status:previous?'ready':'loading',messages:previous?previous.messages:[],activeRun:previous?previous.activeRun:null,refreshing:true,refreshedAt:Date.now()});
  (async()=>{
    let record;
    try{
      const headers=apiFetchHeaders({Accept:'application/json'});
      const res=await fetch('/api/sessions/'+encodeURIComponent(agentId)+'/events?limit=200',{headers});
      const payload=await res.json().catch(()=>({}));
      if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
      const rows=[];
      const events=Array.isArray(payload.events)?payload.events:[];
      for(const event of events){
        const data=event&&typeof event.data==='object'&&event.data?event.data:{};
        if(event.type==='user.message'&&data.text)rows.push({role:'user',text:String(data.text)});
        else if(event.type==='assistant.message'&&data.text)rows.push({role:'assistant',text:String(data.text)});
        else if(event.type==='tool.call')rows.push({role:'tool',text:'调用工具 '+String(data.name||'工具')});
      }
      record={status:'ready',messages:rows,activeRun:threadActiveRun(events),refreshedAt:Date.now()};
    }catch(error){
      record={status:'error',messages:(previous&&previous.messages)||[],activeRun:null,error:String((error&&error.message)||''),refreshedAt:Date.now()};
    }
    agentThreads.set(agentId,record);
    if(selectedAgent===agentId&&tab==='agent')renderInspector();
  })();
}
function agentThreadHTML(agent){
  const agentId=agent.id||agent.agent_id;
  loadAgentThread(agentId);
  const thread=agentThreads.get(agentId)||{status:'loading',messages:[]};
  const statusLabel={running:'工作中',completed:'已完成',stopped:'已结束',failed:'已失败',killed:'已终止'}[agent.status]||agent.status;
  // 名册已收尾但事件里 run 未收尾（拉取早于完成）：冷却 15s 静默刷新一次。
  if(thread.status==='ready'&&thread.activeRun&&agent.status&&agent.status!=='running'&&!thread.refreshing&&Date.now()-(thread.refreshedAt||0)>15000)
    loadAgentThread(agentId,true);
  const rows=thread.messages.map(message=>
    message.role==='assistant'?'<p class="answer">'+answerInnerHTML(message.text)+'</p>'
    :message.role==='tool'?'<p class="quiet">'+escapeHTML(message.text)+'</p>'
    :'<div class="user-message">'+escapeHTML(message.text)+'</div>').join('');
  return '<p class="quiet">'+escapeHTML(statusLabel)+(agent.description?' · '+escapeHTML(agent.description):'')+'</p>'+
    (thread.activeRun&&agent.status==='running'?'<p class="quiet agent-run-line"><span class="spinner" aria-hidden="true"></span>运行中'+(thread.activeRun.startedAt!==null?' <span data-agent-clock="'+thread.activeRun.startedAt+'">'+escapeHTML(formatRunDuration(Math.max(0,Date.now()-thread.activeRun.startedAt)))+'</span>':'')+'</p>':'')+
    (thread.status==='loading'?'<p class="quiet">正在读取子代理记录…</p>'
    :thread.status==='error'?'<p class="quiet">无法读取子代理记录'+(thread.error?'（'+escapeHTML(thread.error)+'）':'')+'。</p>'
    :rows||'<p class="quiet">子代理还没有消息。</p>');
}
function renderInspector() {
  const planItems=sessionPlanItems(),count=planItems.filter(item=>item.status==='completed').length;
  const session=current(),agents=collectCurrentAgents(),runningAgents=agents.filter(agent=>agent.status==='running').length;
  const statusTab=tab==='agent'?'agents':tab;
  const statusByTab={
    task:{icon:'list',label:'To Do '+count+'/'+planItems.length},
    goal:{icon:'target',label:goalStatusLabel()},
    agents:{icon:'robot',label:runningAgents?'子代理 '+runningAgents+' 运行中':'子代理 '+agents.length},
    files:{icon:'file',label:changedFileStats().count?'修改 '+changedFileStats().count+' 个文件':'文件'}
  };
  const statusButton=document.querySelector('.top-task');
  statusButton.dataset.value=statusTab;
  const triggerLabel=statusTab==='task'?'任务 '+count+'/'+planItems.length:statusTab==='goal'?goalStatusLabel():statusTab==='agents'?'子代理 '+runningAgents+' 运行中':statusByTab[statusTab]?.label||'当前工作';
  statusButton.querySelector('.top-task-label').textContent=triggerLabel;
  statusButton.classList.toggle('is-running',busy||runningAgents>0||(Boolean(current()?.demo)&&goalActive&&!goalPaused));
  statusButton.setAttribute('aria-label','查看当前工作状态：'+triggerLabel);
  statusButton.setAttribute('aria-expanded',String(statusPreviewOpen));
  statusButton.title='查看当前工作状态';
  statusButton.hidden=isHome;
  renderStatusPreview(statusTab);
  const agent=selectedAgentRecord();
  if(tab==='agent'&&!agent)tab='agents';
  $('rightTitle').textContent='工作区';
  const tabNames=[['task','list','To Do'],['goal','target','目标'],['agents','robot','子代理'],['files','file','文件']];
  $('inspectorTabs').hidden=false;
  $('inspectorTabs').setAttribute('role','tablist');
  $('inspectorTabs').setAttribute('aria-label','工作区面板');
  $('inspectorTabs').innerHTML=tabNames.map(([id,symbol,label])=>'<button type="button" class="inspector-tab" role="tab" id="panel-tab-'+id+'" data-do="inspector-tab" data-value="'+id+'" aria-controls="inspectorBody" aria-selected="'+(statusTab===id)+'" tabindex="'+(statusTab===id?'0':'-1')+'">'+icon(symbol)+'<span>'+label+'</span>'+(id==='agents'&&runningAgentCount()?'<small>'+runningAgentCount()+'</small>':'')+'</button>').join('');
  $('inspectorBody').setAttribute('role','tabpanel');
  $('inspectorBody').setAttribute('aria-labelledby','panel-tab-'+(statusTab==='agent'?'agents':statusTab));
  let html='';
  if(tab==='task') html=taskContents();
  if(tab==='files') {
    const stats=changedFileStats();
    const entries=selectedTraceDiff?[[selectedTraceDiff.file||selectedTraceDiff.diff.path,selectedTraceDiff.diff]]:[...stats.changes];
    const listedNames=new Set(entries.map(([name])=>String(name)));
    // P11：读取过、无差异的文件列在差异之后，点开走文本/图片预览。
    const previewPaths=collectPreviewFiles(listedNames);
    const previewRows=previewPaths.length?'<div class="files-preview-list"><div class="nav-label">读取过的文件</div>'+previewPaths.map(filePreviewRow).join('')+'</div>':'';
    if(textPreview&&!selectedTraceDiff) html=textPreviewHTML()+previewRows;
    else html=(entries.length?'<div class="files-diff-list">'+entries.map(([name,diff])=>renderFileDiff(name,'sidebar',diff)).join('')+'</div>':'')+previewRows;
    if(!html)html='<div class="panel-empty">'+icon('file')+'<strong>还没有文件改动</strong><span>文件差异会在任务执行后出现在这里。</span></div>';
  }
  if(tab==='goal') html=goalContents();
  const runningAgentsCount=runningAgentCount();
  if(tab==='agents') html=runningAgentsCount?'<div class="inspector-agent-list">'+agentRows()+'</div>':'<div class="panel-empty">'+icon('robot')+'<strong>没有运行中的子代理</strong><span>子代理启动后会出现在这里；已结束的子代理仍在主对话的启动行里可点开查看。</span></div>';
  if(tab==='agent') html='<div class="agent-thread"><button type="button" class="agent-back" data-do="inspector-tab" data-value="agents">'+icon('chevron')+'全部子代理</button>'+
    (session.demo?toolTrace('demo-agent')+'<p class="answer">好的，我来解决。</p>':agentThreadHTML(agent))+'</div>'+(session.demo?'<form id="agentForm" '+(agent.status==='running'?'':'hidden')+' class="agent-composer"><textarea name="message" aria-label="向子代理发送消息" placeholder="输入提示…" required></textarea><div class="composer-toolbar">'+button('kill-agent','停止',undefined,'text-btn')+'<button class="send" aria-label="发送给子代理">'+icon('send')+'</button></div></form>':agent.status==='running'?'<form id="agentForm" class="agent-composer"><textarea name="message" aria-label="向子代理发送消息" placeholder="输入提示…" required></textarea><div class="composer-toolbar">'+button('kill-agent','停止',undefined,'text-btn')+'<button class="send" aria-label="发送给子代理">'+icon('send')+'</button></div></form>':'');
  $('inspectorBody').innerHTML=html;
  syncAgentClock();
}
function renderStatusPreview(selected='task'){
  const panel=$('statusPreview');if(!panel)return;
  const planItems=sessionPlanItems(),completed=planItems.filter(item=>item.status==='completed').length,session=current(),agents=collectCurrentAgents();
  const running=agents.filter(agent=>agent.status==='running');
  const stats=changedFileStats();
  const liveGoal=Boolean(bridgeGoalSid());
  const demoGoal=Boolean(session?.demo);
  const elapsed=busy&&runStartedAt?formatRunDuration(Date.now()-runStartedAt):(demoGoal&&goalActive&&!goalPaused?'3 小时 14 分 35 秒':'已就绪');
  const nextPending=planItems.find(item=>item.status!=='completed');
  let goalValue,goalDetail;
  if(liveGoal){
    const goal=currentGoalRecord(),status=goal?String(goal.status||'active'):'none';
    goalValue={active:'正在推进',draft:'待开始',paused:'已暂停',blocked:'已阻塞'}[status]||'尚未设定';
    goalDetail=goal?String(goal.text||''):'';
  }else if(demoGoal){goalValue=goalActive?(goalPaused?'已暂停':'正在推进'):'尚未设定';goalDetail=goalText;}
  else{goalValue='尚未设定';goalDetail='设定目标后，代理会围绕目标持续推进';}
  const rows=[
    ['task','list','To Do 计划',planItems.length?completed+' / '+planItems.length+' 项完成':'暂无计划',planItems.length?(nextPending&&nextPending.text?nextPending.text:'所有计划项已完成'):'输入 /plan 描述步骤，即可建立本轮任务清单',],
    ['goal','target','当前目标',goalValue,goalDetail],
    ['agents','robot','子代理',running.length?running.length+' 个运行中':agents.length?agents.length+' 个已完成':'暂无子代理',running.map(agent=>agent.name).slice(0,2).join(' · ')||'需要并行处理时会显示在这里']
  ];
  panel.innerHTML='<div class="status-preview-head"><span class="budian" aria-hidden="true"></span><span class="status-preview-title"><strong>'+(busy?'工作中':'本轮状态')+'</strong><small>'+(busy?'正在处理当前请求':'点击状态项打开右侧工作区')+'</small></span><span class="status-preview-time">'+elapsed+'</span></div><div class="status-preview-list">'+rows.map(([id,symbol,title,value,detail])=>'<button type="button" class="status-preview-row '+(selected===id?'selected':'')+'" data-do="status-open" data-value="'+id+'"><span class="status-preview-icon">'+icon(symbol)+'</span><span class="status-preview-copy"><strong>'+title+'<small>'+escapeHTML(value)+'</small></strong><span>'+escapeHTML(detail)+'</span></span><span class="status-preview-arrow">'+icon('chevron')+'</span></button>').join('')+'</div>'+(stats.count?'<div class="status-preview-files"><span>'+icon('file')+' '+stats.count+' 个文件</span><span><b>+'+stats.added+'</b> <i>−'+stats.removed+'</i> 行</span></div>':'')+'<button type="button" class="status-preview-open" data-do="status-open" data-value="'+(selected==='agent'?'agents':selected)+'">打开右侧栏'+icon('chevron')+'</button>';
  panel.hidden=!statusPreviewOpen;
}
function closeStatusPreview(){statusPreviewOpen=false;clearTimeout(statusHoverTimer);renderStatusPreview();document.querySelector('.top-task')?.setAttribute('aria-expanded','false');}
const demoPlanTexts=['阅读工作区约定','搭建会话与输入框','完成任务与文件预览','检查交互'];
// 任务清单以当前会话为准：demo 会话沿用演示数据；真实会话读 bridge 写入的 session.plan（{id,text,status}）。
function sessionPlanItems() {
  const session=current();
  if(session?.demo)return demoPlanTexts.map((text,index)=>({id:'demo-'+index,text,status:tasks[index]?'completed':'pending'}));
  const plan=Array.isArray(session?.plan)?session.plan:[];
  return plan.map((item,index)=>({id:String(item?.id??index),text:String(item?.text??''),status:item?.status==='completed'?'completed':'pending'}));
}
function taskContents() {
  const items=sessionPlanItems();
  if(!items.length)return '<div class="panel-empty">'+icon('list')+'<strong>当前没有 To Do 计划</strong><span>输入 /plan 描述步骤，即可建立本轮任务清单。</span>'+button('revise-plan','创建计划',undefined,'panel-empty-action')+'</div>';
  const completed=items.filter(item=>item.status==='completed').length,total=items.length;
  return '<section class="todo-panel"><div class="todo-summary"><div><span>本轮计划</span><strong>To Do</strong></div><span class="todo-count">'+completed+' / '+total+'</span></div><div class="todo-progress" role="progressbar" aria-label="计划完成度" aria-valuemin="0" aria-valuemax="'+total+'" aria-valuenow="'+completed+'"><span style="width:'+Math.round(completed/total*100)+'%"></span></div><div class="checklist">'+items.map((item,index)=>'<label><input type="checkbox" data-task="'+index+'" '+(item.status==='completed'?'checked':'')+'><span>'+escapeHTML(item.text||'未命名计划项')+'</span></label>').join('')+'</div><div class="todo-plan-link">'+button('file',icon('file')+'<span>打开 plan.md</span>'+icon('chevron'),'plan.md','panel-row')+'</div></section>';
}

function fileRow(name) { const f=files[name];return button('file',icon('file')+'<span class="panel-name">'+escapeHTML(name)+'</span><span class="diff-count"><span class="add">+'+f.plus+'</span><span class="del">−'+f.minus+'</span></span>',name,'panel-row'); }
function agentRows() {
  // P04/§7：右栏列表只显示运行中的子代理；已完成的仍保留在主对话的启动行里可点开查看。
  const running=collectCurrentAgents().filter(agent=>normalizeAgentStatus(agent.status)==='running');
  return agentLaunches(running);
}
function runningAgentCount() {
  return collectCurrentAgents().filter(agent=>normalizeAgentStatus(agent.status)==='running').length;
}
function openInspector(which) { tab=which||tab; $('app').classList.remove('hide-right'); renderInspector();updateDrawers(); }
function menu(anchor, html) {
  document.querySelectorAll('.popover-exit').forEach(node=>node.remove());
  const composerHost=anchor.closest('.composer');
  const host=anchor.closest('dialog')||composerHost||document.body;
  host.append($('popover'));
  $('popover').classList.toggle('composer-popover',Boolean(composerHost));
  $('popover').classList.toggle('model-popover',html.includes('class="model-picker'));
  $('popover').classList.toggle('context-popover',anchor.id==='context');
  $('popover').classList.toggle('permission-popover',anchor.id==='permission');
  $('popover').classList.toggle('workspace-popover',anchor.dataset.do==='workspace');
  $('popover').classList.toggle('language-popover',anchor.dataset.do==='language-menu');
  $('popover').classList.toggle('session-popover',anchor.dataset.do==='session-menu');
  $('popover').style.maxHeight='';
  $('popover').innerHTML=html; $('popover').hidden=false;
  const rect=anchor.getBoundingClientRect(), pop=$('popover');
  if(composerHost){
    const container=host.getBoundingClientRect();
    const desired=anchor.id==='permission'?rect.left-container.left:anchor.id==='context'?rect.left-container.left+rect.width/2-pop.offsetWidth/2:rect.right-container.left-pop.offsetWidth;
    pop.style.left=Math.max(4,Math.min(desired,container.width-pop.offsetWidth-4))+'px';
    if(pop.classList.contains('model-popover')){
      const viewportHeight=window.visualViewport?.height||innerHeight;
      const above=rect.top-16,below=viewportHeight-rect.bottom-16;
      const naturalHeight=Math.max(pop.scrollHeight,pop.offsetHeight);
      const fittingHeight=Math.min(viewportHeight-16,naturalHeight);
      if(above>=fittingHeight){
        pop.style.maxHeight=fittingHeight+'px';
        pop.style.top='auto';
        pop.style.bottom=Math.max(4,container.bottom-rect.top+6)+'px';
      }else if(below>=fittingHeight){
        pop.style.maxHeight=fittingHeight+'px';
        pop.style.bottom='auto';
        pop.style.top=Math.max(4,rect.bottom-container.top+6)+'px';
      }else{
        pop.style.maxHeight=fittingHeight+'px';
        pop.style.bottom='auto';
        pop.style.top=(8-container.top)+'px';
      }
    }else{
      pop.style.top='auto';
      pop.style.bottom=Math.max(4,container.bottom-rect.top+6)+'px';
    }
  }else{
    pop.style.bottom='auto';
    pop.style.left=Math.max(8,Math.min(anchor.dataset.do==='workspace'?rect.left:rect.right-pop.offsetWidth,innerWidth-pop.offsetWidth-8))+'px';
    pop.style.top=Math.max(8,Math.min(rect.top-pop.offsetHeight-8,innerHeight-pop.offsetHeight-8))+'px';
  }
}
function formatTokenCount(value){
  if(!Number.isFinite(value))return '—';
  if(value>=1e6)return (Math.round(value/1e4)/100)+'M';
  if(value>=1e3)return Math.round(value/1e3)+'K';
  return String(Math.round(value));
}
// 上下文弹窗：demo 会话保留演示值；真实会话防御性读 bridge 写入的 session.contextDetails，无数据显示“暂无数据”。
function contextMetricBox(){
  const session=current();
  if(session?.demo)return '<div class="metric-box"><strong>上下文详情</strong><dl><dt>已使用</dt><dd>'+(contextTokens>0?Math.round(contextTokens/1000)+'K / 1M · '+(contextTokens/10000).toFixed(1)+'%':'暂无数据')+'</dd></dl>'+(contextTokens>0?'<div class="progress-bar" role="progressbar" aria-label="上下文已使用" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+(contextTokens/10000)+'"><span style="width:'+contextTokens/10000+'%"></span></div><dl><dt>平均缓存命中率</dt><dd>98%</dd><dt>平均生成速度</dt><dd>162 tok/s</dd></dl>':'')+'</div>';
  const raw=session&&!session.demo&&session.contextDetails&&typeof session.contextDetails==='object'?session.contextDetails:null;
  const used=Number(raw?raw.used_tokens:NaN);
  const limit=Number(raw?raw.context_limit:NaN);
  const percentField=Number(raw&&raw.percent!==undefined?raw.percent:NaN);
  const percent=Number.isFinite(percentField)?percentField:(Number.isFinite(used)&&Number.isFinite(limit)&&limit>0?used/limit*100:NaN);
  const cache=Number(raw?raw.cache_hit_rate:NaN);
  const speed=Number(raw?raw.tokens_per_second:NaN);
  const cost=Number(raw?raw.cost:NaN);
  if(!raw||(!Number.isFinite(used)&&!Number.isFinite(percent)&&!Number.isFinite(cache)&&!Number.isFinite(speed)&&!Number.isFinite(cost)))
    return '<div class="metric-box"><strong>上下文详情</strong><p class="quiet">暂无数据</p></div>';
  let html='<div class="metric-box"><strong>上下文详情</strong>';
  if(Number.isFinite(used)||Number.isFinite(percent)){
    const width=Number.isFinite(percent)?Math.max(0,Math.min(100,percent)):0;
    html+='<dl><dt>已使用</dt><dd>'+(Number.isFinite(used)?formatTokenCount(used)+(Number.isFinite(limit)?' / '+formatTokenCount(limit):''):'—')+' · '+(Number.isFinite(percent)?(Math.round(percent*10)/10)+'%':'—')+'</dd></dl>'+
      '<div class="progress-bar" role="progressbar" aria-label="上下文已使用" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+Math.round(width)+'"><span style="width:'+width+'%"></span></div>';
  }
  html+='<dl>';
  if(Number.isFinite(cache))html+='<dt>平均缓存命中率</dt><dd>'+(Math.round(cache*1000)/10)+'%</dd>';
  if(Number.isFinite(speed))html+='<dt>平均生成速度</dt><dd>'+(Math.round(speed*10)/10)+' tok/s</dd>';
  if(Number.isFinite(cost))html+='<dt>累计成本</dt><dd>$'+(Math.round(cost*10000)/10000)+'</dd>';
  html+='</dl></div>';
  return html;
}
function openMenu(kind,anchor) {
  if(kind==='permission') menu(anchor,'<div class="permission-menu" role="group" aria-label="执行权限">'+[['ask','shield','替我审批','仅在部分敏感工具时审批'],['full','shieldAlert','完全权限','允许代理执行工具并联网，无需逐次确认']].map(([value,symbol,title,description])=>'<button type="button" aria-label="'+title+'，'+description+'" class="permission-option '+(value==='full'?'permission-full':'')+'" data-do="permission" data-value="'+value+'" aria-pressed="'+(permission===value)+'">'+icon(symbol)+'<span class="permission-copy"><strong>'+title+'</strong><small>'+description+'</small></span>'+(permission===value?icon('check'):'')+'</button>').join('')+'</div>');
  if(kind==='model') openModelPicker(anchor);
  if(kind==='context') menu(anchor,contextMetricBox());
}
function goalDialog(proposedGoal) {
  if(proposedGoal===undefined){const goal=currentGoalRecord();if(goal&&goal.text)proposedGoal=String(goal.text);}
  if(proposedGoal===undefined)proposedGoal=goalText;
  dialog('修改目标','<form id="goalForm" class="goal-edit-dialog"><label for="goalText">调整目标内容</label><textarea id="goalText" name="goal" required rows="8">'+escapeHTML(proposedGoal)+'</textarea><div class="goal-edit-foot"><span>保存后目标立即生效；暂停只停自动续跑，不影响正在进行的回复。</span><button class="goal-send" type="submit">保存 '+icon('check')+'</button></div></form>',true);
}
const questionItems=[
  {title:'你希望优先实现哪一部分？',options:['首页与输入区（推荐）','会话与消息','设置与模型']},
  {title:'你更喜欢哪种界面密度？',options:['简洁舒展（推荐）','紧凑高效','跟随屏幕调整']},
  {title:'工作过程需要展示多少细节？',options:['默认折叠，按需展开（推荐）','始终展示摘要','尽量展示完整过程']},
  {title:'完成后希望如何查看结果？',options:['在当前对话查看（推荐）','优先打开文件预览','先展示任务摘要']}
];
let questionAnswers=[];
function question(){
  const item=questionItems[questionIndex],saved=questionAnswers[questionIndex]||{};
  const customOpen=Boolean(saved.customMode);
  $('interaction').innerHTML='<form id="questionForm" class="interaction question-card"><div class="question-head"><div><span class="question-kicker">需要你的选择</span><h3>'+escapeHTML(item.title)+'</h3></div><div class="question-nav">'+button('previous-question','‹',undefined,'question-prev')+'<span>'+(questionIndex+1)+' / '+questionItems.length+'</span></div></div><div class="choice-list">'+item.options.map((text,index)=>'<label class="question-choice"><input type="radio" name="answer" value="'+index+'" '+((saved.answer??'0')===String(index)?'checked':'')+'><span class="choice-letter">'+String.fromCharCode(65+index)+'</span><span>'+escapeHTML(text)+'</span></label>').join('')+'</div><div class="question-custom-area '+(customOpen?'is-open':'')+'">'+button('question-custom',(customOpen?icon('send')+'提交补充':icon('edit')+'用户补充'),undefined,'question-custom-toggle')+'<textarea id="customAnswer" name="custom" aria-label="补充说明" placeholder="输入你的补充…" '+(customOpen?'':'hidden')+'>'+escapeHTML(saved.custom||'')+'</textarea>'+(customOpen?button('question-custom-save','保存',undefined,'question-custom-save'):'')+'</div><div class="question-actions">'+button('skip-question','忽略',undefined,'question-skip')+'<button class="question-next">'+(questionIndex===questionItems.length-1?'提交':'下一个')+'</button></div></form>';
  const prev=$('interaction').querySelector('[data-do=previous-question]');prev.disabled=questionIndex===0;
  requestAnimationFrame(positionQuestionOverlay);
}
function positionQuestionOverlay(){const host=$('interaction'),inner=host?.parentElement,composer=$('composer');if(!host?.querySelector('#questionForm')||!inner||!composer)return;const innerRect=inner.getBoundingClientRect(),composerRect=composer.getBoundingClientRect();host.style.setProperty('--question-overlay-width',Math.round(composerRect.width)+'px');host.style.setProperty('--question-overlay-bottom',Math.max(0,Math.round(innerRect.bottom-composerRect.bottom))+'px');}
function saveQuestionAnswer(){const form=$('questionForm');if(!form)return;const data=new FormData(form),custom=String(data.get('custom')||'').trim(),customOpen=!$('customAnswer').hidden;if(customOpen&&custom){questionAnswers[questionIndex]={type:'custom',custom,customMode:true};return;}const previous=questionAnswers[questionIndex]||{};questionAnswers[questionIndex]={...previous,answer:String(data.get('answer')||previous.answer||'0'),custom,customMode:customOpen};}
function advanceQuestion(){questionIndex++;if(questionIndex<questionItems.length)question();else{$('interaction').innerHTML='';questionIndex=0;questionAnswers=[];toast('已提交');}}
function submitCustomAnswer(){const input=$('customAnswer'),custom=String(input?.value||'').trim();if(!custom){input?.focus();return;}questionAnswers[questionIndex]={type:'custom',custom,customMode:true};advanceQuestion();}

function renderSettings() {
  const p=getSettingsProvider();
  let body='';
  if(settingsTab==='基础') body=renderBasicSettings();
  if(settingsTab==='Agents') body=renderAgentSettings();
  if(settingsTab==='关于') body=renderAboutSettings();
  if(settingsTab==='模型') body='<h3>供应商与模型</h3><p class="quiet settings-intro">在这里管理预设供应商与自定义 API。</p><div class="provider-workspace"><aside class="provider-sidebar"><div class="provider-list-heading">供应商</div>'+providers.map((provider,index)=>'<div class="provider-list-row '+(index===providerIndex?'active':'')+'">'+button('settings-provider','<span class="provider-avatar">'+(provider.id==='deepseek'?'<img src="assets/dsh.svg" alt="">':provider.id==='opencode'||provider.preset==='opencode-go'?'<img src="assets/opencode.svg" alt="">':escapeHTML(provider.name.slice(0,1)))+'</span><span class="provider-list-name">'+escapeHTML(provider.name)+'</span>'+(provider.disabled?'<small>已关闭</small>':''),index,'provider-switch')+button('provider-row-menu',icon('more'),index,'provider-more')+'</div>').join('')+button('add-provider',icon('plus')+'添加供应商',undefined,'provider-add')+'</aside><div class="provider-editor">'+
    '<form id="providerForm"><div class="field-pair"><label class="field">供应商名称<input name="name" required value="'+escapeHTML(p.name)+'"></label><label class="field">协议<select name="protocol"><option>按模型自动</option><option>OpenAI Chat</option><option>OpenAI Responses</option><option>Anthropic Messages</option></select></label></div><label class="field">Base URL<input name="url" type="url" value="'+escapeHTML(p.url)+'" placeholder="https://api.example.com"></label><label class="field">API Key<div class="secret-row"><input type="password" name="key" autocomplete="off" value="'+escapeHTML(p.key||'')+'" placeholder="输入 API Key">'+button('show-key',icon('eye'),undefined,'icon-btn')+'</div></label><div class="panel-title">模型 · '+p.models.length+'/5</div>'+p.models.map((m,i)=>'<div class="model-settings-row"><strong>'+escapeHTML(m)+'</strong>'+button('edit-model','设置',i,'secondary')+button('delete-model',icon('x'),i,'icon-btn')+'</div>').join('')+button('add-model',icon('plus')+'添加模型',undefined,'text-btn')+'<div class="actions">'+button('close-settings','取消',undefined,'secondary')+'<button class="primary">保存</button></div></form></div></div>';
  mountSettingsPage('<div class="settings-layout"><nav class="settings-nav" aria-label="设置分类">'+['基础','模型','Agents','关于'].map(s=>button('settings-tab',s,s,s===settingsTab?'selected':'')).join('')+'</nav><div class="settings-content">'+body+'</div></div>');
  if($('providerForm')) {
    $('providerForm').elements.protocol.value=p.protocol;

  }
}
function modelDialog(index) {
  stashProviderForm();
  const provider=getSettingsProvider();
  if(index===-1&&provider.models.length>=5){toast('每个供应商最多配置 5 个模型');return;}
  const name=index===-1?'':provider.models[index];
  const p=settingsModelConfig(name);
  efforts=[...p.efforts];
  dialog(index===-1?'添加模型':'模型设置','<form id="modelForm" class="dialog-content" data-index="'+index+'"><label class="field">Model name<input name="name" required value="'+escapeHTML(name)+'"></label><label class="field">上下文窗口<input name="context" type="number" min="1" required value="'+p.context+'"></label><div class="checks"><label><input name="image" type="checkbox" '+(p.image?'checked':'')+'>图片理解</label><label><input name="search" type="checkbox" '+(p.search?'checked':'')+'>原生搜索</label></div><details><summary>高级配置</summary><p class="quiet" style="margin:8px 0">思考等级可拖动排序，点击 × 删除。</p><div id="efforts" class="efforts">'+efforts.map(e=>'<span class="effort" draggable="true" data-effort="'+escapeHTML(e)+'">'+escapeHTML(e)+button('delete-effort','×',e,'')+'</span>').join('')+'</div><div class="effort-row"><input class="field-control" id="newEffort" placeholder="自定义等级">'+button('add-effort','添加',undefined,'secondary')+'</div></details><div class="actions">'+button('settings','取消',undefined,'secondary')+'<button class="primary">保存模型</button></div></form>');
}
function showStartupLoading(onReady) {
  if(typeof closeSettingsPage==='function')closeSettingsPage();
  $('onboarding').hidden=false;
  onboardingStep='loading';
  $('onboardingContent').innerHTML='<div class="startup-loading"><span class="budian startup-mascot" aria-hidden="true"></span><div class="startup-name">BUDIAN HARNESS</div><div class="startup-status" role="status"><span class="spinner" aria-hidden="true"></span><span>loading</span></div></div>';
  // OpenCode: keep the startup loading screen fixed at 1.5s for the launch ritual.
  setTimeout(onReady,1500);
}
function showOnboardingWelcome() {
  onboardingStep='welcome';
  $('onboardingContent').innerHTML='<span class="budian hero-mark"></span><h2 class="typed">Hi! I\'m Budian.</h2><label class="agreement"><input type="checkbox" id="agreement">我已阅读并同意《用户协议》</label>'+button('start','开始使用',undefined,'secondary');
  document.querySelector('[data-do="start"]').disabled=true;
}
function startOnboarding() { showStartupLoading(showOnboardingWelcome); }
function startApplication() {
  let needsOnboarding=true;
  try { needsOnboarding=localStorage.getItem('budian-onboarded')!=='true'; } catch {}
  showStartupLoading(()=>{
    if(needsOnboarding)showOnboardingWelcome();
    else { $('onboarding').hidden=true; onboardingStep=''; }
  });
}
function send(queuedText) {
  if(busy&&$('prompt').value.trim()){queue.push($('prompt').value.trim());$('prompt').value='';renderQueue();updateSendControl();return;}
  if(busy) { stopMockRun();$('interaction').innerHTML='';renderFeed();toast('已停止运行，输入框中的草稿已保留');return; }
  const text=queuedText??$('prompt').value.trim();if(!text)return;
  $('suggestions').hidden=true;
  if(text.startsWith('/goal')) { const proposed=text.slice(5).trim();$('prompt').value='';if(proposed)goalDialog(proposed);else openInspector('goal');return; }
  if(text.startsWith('/plan')) {
    if(isHome){newSession(true);isHome=false;}
    current().hasPlan=true;
    files['plan.md'].lines.push('',text.slice(5).trim()||'补充实施计划');
    selectedFile='plan.md';
    if(!openFiles.includes('plan.md'))openFiles.push('plan.md');
    renderFeed();
    $('interaction').innerHTML='<div class="interaction"><h3><button type="button" class="inline-file" data-do="file" data-value="plan.md">plan.md</button></h3><p>计划已写入，等待批准。</p><div class="actions">'+button('revise-plan','修改计划',undefined,'secondary')+button('approve-plan','批准并执行',undefined,'primary')+'</div></div>';
    $('prompt').value='';
    return;
  }
  if(text.startsWith('/压缩')||text.startsWith('/compact')) { $('prompt').value='';compressContext();return; }
  if(isHome) newSession(true);
  if(current().name==='新建对话')current().name=text.slice(0,18);
  current().messages.push({role:'user',text:text+(refs.length?'\n'+refs.map(r=>'@'+r).join(' '):'')});refs=[];$('references').hidden=true;
  isHome=false;busy=true;startRunClock();if(queuedText===undefined)$('prompt').value='';renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
  const session=current();
  pendingRun=()=>runMockToolSequence(session,text);
  if(permission==='ask')document.dispatchEvent(new CustomEvent('approval-demo'));
  else {const start=pendingRun;pendingRun=null;start();}
}
document.addEventListener('click', event=>{
  const el=event.target.closest('[data-do]');
  if(!event.target.closest('.top-actions'))closeStatusPreview();
  if(!event.target.closest('#suggestions')&&!event.target.closest('[data-do=attach]')&&!event.target.closest('#prompt')){$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');}
  if(!el) { if(!event.target.closest('#popover'))closeMenu();return; }
  const action=el.dataset.do,value=el.dataset.value;
  if(action==='file'&&el.closest('.tool-detail summary'))event.preventDefault();
  if(typeof handleModelPickerAction==='function'&&handleModelPickerAction(action,value,el))return;
  if(typeof handleSettingsPageAction==='function'&&handleSettingsPageAction(action,value,el))return;
  if(action!=='menu'&&action!=='session-menu') closeMenu();
  switch(action) {
    case 'revise-plan': $('prompt').value='/plan ';$('prompt').focus();break;
    case 'approve-plan':$('interaction').innerHTML='';$('prompt').value='按 plan.md 执行';send();break;
    case 'setup-provider': showApiSetup();break;
    case 'provider-menu': menu(el,providers.map((provider,index)=>provider.disabled?'':button('pick-provider',escapeHTML(provider.name),index)).join(''));break;
    case 'pick-provider': providerIndex=Number(value);openMenu('model',$('modelControl'));break;
    case 'jump': if(matchMedia('(hover: none)').matches&&!el.classList.contains('preview-open')){document.querySelectorAll('.jump-mark.preview-open').forEach(mark=>{mark.classList.remove('preview-open');mark.setAttribute('aria-expanded','false');});el.classList.add('preview-open');el.setAttribute('aria-expanded','true');}else{el.classList.remove('preview-open');el.setAttribute('aria-expanded','false');$(value)?.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});}break;
    case 'toggle-cot': cotExpandedStep=cotExpandedStep===value?null:value;renderFeed();break;
    case 'skip-question': questionAnswers[questionIndex]={skipped:true};advanceQuestion();break;
    case 'previous-question': saveQuestionAnswer();questionIndex=Math.max(0,questionIndex-1);question();break;
    case 'question-custom': {
      if(!$('customAnswer').hidden){submitCustomAnswer();break;}
      saveQuestionAnswer();questionAnswers[questionIndex]={...(questionAnswers[questionIndex]||{}),customMode:true};question();requestAnimationFrame(()=>$('customAnswer')?.focus());break;
    }
    case 'question-custom-save': submitCustomAnswer();break;
    case 'edit-queue': if($('prompt').value.trim()){toast('请先处理输入框中的草稿');break;}$('prompt').value=queue.splice(Number(value),1)[0];renderQueue();updateSendControl();$('prompt').focus();break;
    case 'remove-queue': queue.splice(Number(value),1);renderQueue();break;
    case 'home': isHome=true;$('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');renderFeed();updateDrawers();break;
    case 'new': {
      if(busy){toast('请先停止当前运行，再新建会话');break;}
      isHome=true;refs=[];queue=[];renderReferences();renderQueue();$('interaction').innerHTML='';$('prompt').value='';$('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');renderFeed();updateDrawers();$('prompt').focus();break;
    }
    case 'session': if(busy){toast('请先停止当前运行，再切换会话');break;}active=value;isHome=false;$('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');renderFeed();updateDrawers();break;
    case 'sidebar': $('app').classList.toggle('hide-left');updateDrawers();break;
        case 'close-inspector': $('app').classList.add('hide-right');updateDrawers();break;
    case 'close-drawers': $('app').classList.add('hide-right');if(innerWidth<=650)$('app').classList.add('hide-left');updateDrawers();break;
    case 'status-preview': statusPreviewOpen=event.pointerType==='touch'?!statusPreviewOpen:true;renderStatusPreview(tab);el.setAttribute('aria-expanded',String(statusPreviewOpen));break;
    case 'status-open': closeStatusPreview();openInspector(value||tab);break;
    case 'inspector': openInspector(value||tab);break;
    case 'inspector-tab': tab=value;renderInspector();break;
    case 'file': if(files[value]||isImageFilePath(value))openSideDiff(value);else openTextPreview(value);break;
    case 'open-side-diff': openSideDiff(value);break;
    case 'open-trace-diff': {
      const stepId=String(value||'');
      let found=null;
      for(const message of current()?.messages||[]){
        for(const item of Array.isArray(message.tools)?message.tools:[]){
          if(item&&item.id===stepId){found=item;break;}
        }
        if(found)break;
      }
      if(found&&found.diff)openSideDiff(found.file||found.diff.path,{file:found.file||found.diff.path,diff:found.diff});
      else openSideDiff(stepId);
      break;
    }
    case 'close-file': openFiles=openFiles.filter(f=>f!==value);if(!openFiles.length)openFiles=['App.py'];selectedFile=openFiles.at(-1);renderInspector();break;
    case 'agent': selectedAgent=value;if(selectedAgentRecord())openInspector('agent');break;
    case 'kill-agent': {
      const agent=selectedAgentRecord();
      if(!agent)break;
      if(current().demo){agent.status='stopped';renderFeed();$('app').classList.add('hide-right');updateDrawers();toast('子代理已停止 · 主代理已收到通知');break;}
      const sid=bridgeGoalSid(),agentId=agent.id||agent.agent_id;
      if(!sid||!agentId){toast('当前会话未连接后端');break;}
      (async()=>{
        try{
          const headers={};
          const res=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/agents/'+encodeURIComponent(agentId)+'/kill',{method:'POST',headers});
          const payload=await res.json().catch(()=>({}));
          if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
          toast('子代理已停止');
          // 立刻失效本地线程缓存，面板重拉真实事件（run.cancelled / agent.killed）。
          agentThreads.delete(String(agentId));
          if(selectedAgent===String(agentId)&&tab==='agent')renderInspector();
        }catch(error){toast('停止失败：'+error.message);}
      })();
      break;
    }
    case 'menu': openMenu(value,el);break;
    case 'permission': permission=value;renderStrip();if(value==='ask')document.querySelector('[data-do="approval"]')?.click();toast(value==='full'?'已切换为完全权限':'已切换为替我审批');break;
    case 'model': { const [p,m]=value.split('|');model=m;providerIndex=Math.max(0,providers.findIndex(v=>v.name===p));efforts=[...configFor(m).efforts];if(!efforts.includes(effort))effort=efforts.at(-1);renderStrip();break; }
    case 'effort': effort=value;renderStrip();break;
    case 'compress': compressContext();break;
    case 'goal': openInspector('goal');break;
    case 'edit-goal': goalDialog();$('goalForm')?.elements.goal.focus();break;
    case 'pause-goal': {
      if(bridgeGoalSid()){
        const goal=currentGoalRecord(),action=goal&&goal.status==='paused'?'resume':'pause';
        postGoalAction(action).then(payload=>{if(payload&&action==='pause'&&payload.active_run_id)toast('目标已暂停，运行仍在进行');});
        break;
      }
      goalPaused=!goalPaused;renderStrip();renderInspector();break;
    }
    case 'stop-goal': {
      if(bridgeGoalSid()){postGoalAction('delete');break;}
      goalActive=false;goalPaused=false;renderStrip();renderInspector();break;
    }
    case 'attach': {const panel=$('suggestions');if(!panel.hidden&&panel.dataset.mode==='plus'){panel.hidden=true;el.setAttribute('aria-expanded','false');}else{renderReferenceSuggestions('',false);panel.dataset.mode='plus';panel.hidden=false;el.setAttribute('aria-expanded','true');}break;}
    case 'attach-local': $('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('attachment').click();break;
    case 'quote': refs.push(value);renderReferences();$('prompt').focus();break;
    case 'remove-ref': refs.splice(Number(value),1);renderReferences();break;
    case 'workspace': {
      const rows=workspaceNames.map(name=>'<button type="button" class="workspace-option" data-do="pick-workspace" data-value="'+escapeHTML(name)+'" title="'+escapeHTML(name)+'">'+icon('folder')+'<span>'+escapeHTML(workspaceLabel(name))+'</span>'+(name===homeWorkspace?icon('check'):'')+'</button>').join('');
      menu(el,'<div class="workspace-menu"><div class="workspace-menu-title">工作区</div>'+rows+button('choose-folder',icon('plus')+'<span>添加工作区</span>',undefined,'workspace-add')+button('create-folder',icon('folder')+'<span>新建文件夹</span>',undefined,'workspace-add')+'</div>');break;
    }
    case 'pick-workspace': homeWorkspace=value;window.budianWorkspacePath=String(value).startsWith('/')?value:'';renderStrip();renderSessions();break;
    case 'choose-folder': chooseWorkspaceFolder();break;
    case 'create-folder': dialog('新建工作区文件夹','<form id="workspaceCreateForm" class="dialog-content"><label class="field">目录绝对路径<input name="path" required placeholder="/root/workspace/new-project" value=""></label><p class="quiet" style="margin:6px 2px 10px">目录不存在时会自动创建（含父目录）；已存在则直接使用。</p><div class="actions">'+button('close-dialog','取消',undefined,'secondary')+'<button class="primary">创建并使用</button></div></form>');$('workspaceCreateForm')?.elements.path.focus();break;
    case 'session-menu': menu(el,'<div class="popup-title">会话操作</div>'+button('rename-session','重命名',value)+button('pin-session','置顶 / 取消置顶',value)+button('archive-session','归档',value));break;
    case 'rename-session': dialog('重命名会话','<form id="renameForm" class="dialog-content" data-id="'+value+'"><label class="field">会话名称<input name="name" required value="'+escapeHTML(sessions.find(s=>s.id===value).name)+'"></label><div class="actions"><button class="primary">保存</button></div></form>');break;
    case 'pin-session': {const target=sessions.find(s=>s.id===value);target.pin=!target.pin;renderSessions();if(!current()?.demo)patchSession(value,{pinned:Boolean(target.pin)});break;}
    case 'archive-session': {const target=sessions.find(s=>s.id===value);target.archived=true;if(value===active){isHome=true;renderFeed();}renderSessions();if(!current()?.demo)patchSession(value,{archived:true});toast('会话已归档');break;}
    case 'settings': renderSettings();break;
    case 'settings-tab': settingsTab=value;renderSettings();break;
    case 'provider': providerIndex=Number(value);renderSettings();break;
    case 'add-provider': openProviderPresetMenu(el);break;
    case 'provider-options': menu(el,button('toggle-provider',providers[providerIndex].disabled?'开启':'关闭',undefined)+button('delete-provider','删除',undefined));break;
    case 'toggle-provider': providers[providerIndex].disabled=!providers[providerIndex].disabled;renderSettings();break;
    case 'delete-provider': if(providers.length===1){providers[0].disabled=true;}else{providers.splice(providerIndex,1);providerIndex=0;}renderSettings();break;
    case 'add-model': modelDialog(-1);break;
    case 'edit-model': modelDialog(Number(value));break;
    case 'delete-model': providers[providerIndex].models.splice(Number(value),1);renderSettings();break;
    case 'show-key': { const input=el.previousElementSibling;input.type=input.type==='password'?'text':'password';break; }
    case 'add-effort': { const name=$('newEffort').value.trim();if(name&&!efforts.includes(name)){efforts.push(name);$('efforts').insertAdjacentHTML('beforeend','<span class="effort" draggable="true" data-effort="'+escapeHTML(name)+'">'+escapeHTML(name)+button('delete-effort','×',name,'')+'</span>');$('newEffort').value='';}break; }
    case 'delete-effort': if(efforts.length>1){efforts=efforts.filter(e=>e!==value);el.parentElement.remove();}break;
    case 'close-dialog': closeDialog();break;
    case 'remote': dialog('远程控制 · 实验性','<div class="dialog-content"><p class="quiet">此功能开发中。</p><div class="actions">'+button('close-dialog','知道了',undefined,'primary')+'</div></div>');break;
    case 'question': questionIndex=0;questionAnswers=[];question();break;
    case 'approval': $('interaction').innerHTML='<div class="interaction"><h3>允许执行 Shell？</h3><p>python3 check_layout.py · 检查工作区布局</p><div class="actions">'+button('reject-tool','拒绝',undefined,'secondary')+button('approve-tool','允许本次',undefined,'primary')+'</div></div>';break;
    case 'approve-tool': $('interaction').innerHTML='';if(pendingRun){const finish=pendingRun;pendingRun=null;finish();}toast('工具已获准');break;
    case 'reject-tool': $('interaction').innerHTML='';stopMockRun();renderFeed();toast('工具请求已拒绝');break;
    case 'answer': {const answer=document.querySelector('input[name="answer"]:checked');if(answer?.value==='1')document.documentElement.dataset.theme='dark';$('interaction').innerHTML='';toast('已提交选择，代理继续工作');break;}
    case 'slash': {const text=$('prompt').value;const remainder=text.startsWith('/')?text.replace(/^\/[^\s]*(?:\s+|$)/,''):text;$('prompt').value=value+' '+remainder;$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('prompt').focus();if(value==='/goal')goalDialog();break;}
    case 'reference': refs.push(value);renderReferences();if($('suggestions').dataset.mode==='mention')$('prompt').value=$('prompt').value.replace(/@[^\s]*$/,'');$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('prompt').focus();break;
    case 'onboarding': closeDialog();startOnboarding();break;
    case 'start': if(!$('agreement').checked)return;onboardingStep='provider';showApiSetup();break;
  }
});
document.addEventListener('toggle',event=>{
  const details=event.target;
  if(!(details instanceof HTMLDetailsElement)||!details.matches('.run-tool'))return;
  const stepId=details.dataset.stepId;
  for(const message of current().messages||[]){
    if(!Array.isArray(message.tools))continue;
    const step=message.tools.find(item=>item.id===stepId);
    if(step){step.open=details.open;break;}
  }
},true);
function workspaceLabel(name){
  const raw=String(name||'');
  if(raw.startsWith('/')){const base=raw.split('/').filter(Boolean).pop();return base||raw;}
  return raw;
}
function openWorkspaceDialog(){
  const currentPath=String(homeWorkspace||'');
  dialog('添加工作区','<form id="workspacePathForm" class="dialog-content"><label class="field">工作区绝对路径<input id="workspacePath" name="path" type="text" required placeholder="/Users/you/project" value="'+escapeHTML(currentPath)+'" autocomplete="off" spellcheck="false"></label><p class="quiet">会话将在该目录下运行；路径需已存在。</p><div class="actions"><button class="primary" type="submit">使用此工作区</button></div></form>');
  setTimeout(()=>{const field=$('workspacePath');if(field){field.focus();field.select();}},30);
}
function addWorkspaceName(name) {
  if(!name)return;
  if(!workspaceNames.includes(name))workspaceNames.push(name);
  homeWorkspace=name;
  try{localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));}catch{}
  renderFeed();toast('工作区已添加');
}
function chooseWorkspaceFolder() {
  // 浏览器只能拿到目录名，拿不到绝对路径；改为显式路径输入，交给后端校验。
  openWorkspaceDialog();
}
function renderReferences() {
  $('references').hidden=!refs.length;
  $('references').innerHTML=refs.map((r,i)=>'<span class="chip">'+icon('file')+escapeHTML(r.slice(0,45))+button('remove-ref','×',i,'')+'</span>').join('');
}
document.addEventListener('approval-demo',()=>{ $('interaction').innerHTML='<div class="interaction"><h3>允许执行 Shell？</h3><p>python3 check_layout.py</p><div class="actions">'+button('reject-tool','拒绝',undefined,'secondary')+button('approve-tool','允许本次',undefined,'primary')+'</div></div>'; });
document.addEventListener('submit',event=>{
  event.preventDefault();
  const form=event.target,data=new FormData(form);
  if(typeof handleSettingsPageSubmit==='function'&&handleSettingsPageSubmit(form,data))return;
  switch(form.id) {
    case 'composer':send();break;
    case 'providerForm': Object.assign(providers[providerIndex],{name:data.get('name'),url:data.get('url'),protocol:data.get('protocol'),key:data.get('key')});renderSettings();if(onboardingStep==='provider'){closeDialog();$('onboarding').hidden=true;onboardingStep='';try{localStorage.setItem('budian-onboarded','true');}catch{}}toast('已保存');break;
    case 'modelForm': {const p=providers[providerIndex],index=Number(form.dataset.index),name=data.get('name');if(index===-1)p.models.push(name);else p.models[index]=name;Object.assign(configFor(name),{context:Number(data.get('context')),image:data.has('image'),search:data.has('search'),efforts:[...efforts]});renderSettings();toast('模型配置已保存');break;}
    case 'workspacePathForm': {
      const raw=String(data.get('path')||'').trim();
      if(!raw.startsWith('/')){toast('请输入绝对路径');$('workspacePath')?.focus();break;}
      if(!workspaceNames.includes(raw))workspaceNames.push(raw);
      homeWorkspace=raw;
      window.budianWorkspacePath=raw;
      try{localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));}catch{}
      closeDialog();renderStrip();renderSessions();renderFeed();toast('工作区已切换');break;
    }
    case 'workspaceForm': current().workspace=data.get('name');$('workspaceStatus').textContent=data.get('name');closeDialog();renderFeed();break;
    case 'workspaceCreateForm': {
      const rawPath=String(data.get('path')||'').trim();
      if(!rawPath)break;
      fetch('/api/workspaces',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:rawPath,create:true})})
        .then(response=>response.json().then(body=>({ok:response.ok,body})))
        .then(({ok,body})=>{
          if(!ok){toast('创建失败：'+(body.detail||'未知错误'));return;}
          addWorkspaceName(body.path||rawPath);
          homeWorkspace=body.path||rawPath;
          window.budianWorkspacePath=body.path||rawPath;
          closeDialog();renderStrip();renderSessions();toast((body.created?'已创建：':'已选择：')+homeWorkspace);
        })
        .catch(()=>toast('创建失败：无法连接后端'));
      break;
    }
    case 'renameForm': {const target=sessions.find(s=>s.id===form.dataset.id);target.name=String(data.get('name')||target.name);closeDialog();renderFeed();renderSessions();if(!current()?.demo)patchSession(target.id,{title:target.name});break;}
    case 'goalForm': {
      const nextGoal=String(data.get('goal')||'').trim();
      if(!nextGoal){$('goalText')?.focus();break;}
      const bridgeLive=Boolean(window.__budianApiBridge&&typeof window.send==='function'&&String(window.send).includes('bridgeSend'))&&!current()?.demo;
      if(bridgeLive){
        // REST 语义：draft/active 目标 → edit；无目标 / 暂停 / 完成 / 删除 → start 新建并激活。
        (async()=>{
          if(isHome){
            try{await newSession();}
            catch(error){toast('无法创建会话以设定目标');return;}
          }
          if(!bridgeGoalSid()){toast('当前会话未连接后端，目标操作不可用');return;}
          const goal=currentGoalRecord();
          const payload=await postGoalAction(goal&&(goal.status==='draft'||goal.status==='active')?'edit':'start',nextGoal);
          if(payload)closeDialog();
        })();
        break;
      }
      goalActive=true;goalPaused=false;goalText=nextGoal;closeDialog();renderStrip();renderInspector();$('prompt').value='请按这个新目标继续：\n'+nextGoal;send();break;
    }
    case 'questionForm': {
      saveQuestionAnswer();advanceQuestion();
      break;
    }
    case 'agentForm': {
      const agent=selectedAgentRecord();
      const text=String(data.get('message')||'').trim();
      if(!agent||!text)break;
      if(current().demo){
        if(agent.status!=='running')break;
        if(!agent.messages)agent.messages=[];
        agent.messages.push(text);
        renderInspector();
        break;
      }
      const sid=bridgeGoalSid();
      const agentId=agent.id||agent.agent_id;
      if(!sid||!agentId){toast('当前会话未连接后端');break;}
      (async()=>{
        try{
          const headers={'Content-Type':'application/json'};
          const res=await fetch('/api/sessions/'+encodeURIComponent(sid)+'/agents/'+encodeURIComponent(agentId)+'/message',{method:'POST',headers,body:JSON.stringify({text})});
          const payload=await res.json().catch(()=>({}));
          if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
          toast(payload.status==='queued'?'消息已排队，子代理下一轮收到':'子代理已被唤醒');
          // 消息会进入子会话（排队注入或新 run），失效缓存让面板重拉真实事件。
          agentThreads.delete(String(agentId));
          if(selectedAgent===String(agentId)&&tab==='agent')renderInspector();
        }catch(error){toast('发送失败：'+error.message);}
      })();
      break;
    }
  }
});
document.addEventListener('change',event=>{
  const el=event.target;
  if(el.dataset.task!==undefined){
    const session=current(),index=Number(el.dataset.task);
    if(session?.demo)tasks[index]=el.checked;
    else if(Array.isArray(session?.plan)&&session.plan[index])session.plan[index].status=el.checked?'completed':'pending';
    renderInspector();
  }
  if(el.id==='language')basicSettings.language=el.value;
  if(el.id==='instruction')basicSettings.instruction=el.value;
  if(el.id==='providerSelect'){providerIndex=Number(el.value);renderSettings();}
  if(el.name==='answer')$('customAnswer').hidden=el.value!=='3';
  if(el.id==='effortRange')updatePickerEffort(el.value);
  if(el.id==='agreement')document.querySelector('[data-do="start"]').disabled=!el.checked;
  if(el.id==='theme'){
    document.documentElement.dataset.theme=el.value;
    try{localStorage.setItem('budian-theme',el.value);}catch{}
  }
  if(el.id==='attachment'){refs.push(...Array.from(el.files).map(f=>f.name));renderReferences();el.value='';}
  if(el.id==='folder'&&el.files.length){const name=el.files[0].webkitRelativePath.split('/')[0];addWorkspaceName(name);el.value='';}
});
let installedSkills=null;
function loadInstalledSkills(){
  if(installedSkills)return;
  installedSkills=[];
  (async()=>{
    try{
      const headers={Accept:'application/json'};
      const res=await fetch('/api/skills',{headers});
      const payload=await res.json().catch(()=>({}));
      if(res.ok&&Array.isArray(payload.skills))installedSkills=payload.skills.map(skill=>skill&&skill.name).filter(Boolean);
    }catch{}
    if(!$('suggestions').hidden)renderReferenceSuggestions(String($('prompt').value.match(/@([^\s@]*)$/)?.[1]||''),false);
  })();
}
function renderReferenceSuggestions(query='',includeAgents=false) {
  const term=query.toLowerCase();
  const match=name=>name.toLowerCase().includes(term);
  const demo=Boolean(current()?.demo);
  if(!demo)loadInstalledSkills();
  const fileNames=(demo?Object.keys(files):[...new Set((current().messages||[]).flatMap(message=>(Array.isArray(message.tools)?message.tools:[]).map(step=>step.file).filter(Boolean)))]).filter(match);
  const skillNames=(demo?['frontend-design','code-review']:(installedSkills||[])).filter(match);
  const agents=includeAgents?['all',...(current().agents||[]).filter(agent=>agent.status==='running').map(agent=>agent.name)].filter(match):[];
  const group=(title,items,render)=>items.length?'<div class="reference-group-label">'+title+'</div>'+items.map(render).join(''):'';
  $('suggestions').classList.add('reference-suggestions');
  $('suggestions').innerHTML=group('文件',fileNames,name=>button('reference',icon('file')+'<span>'+escapeHTML(name)+'</span>',name,'reference-option'))+
    (!query?button('attach-local',icon('plus')+'<span>添加本地文件</span>',undefined,'reference-option reference-local'):'')+
    group('Skill',skillNames,name=>button('reference',icon('spark')+'<span>'+escapeHTML(name)+'</span>',name,'reference-option'))+
    group('代理',agents,name=>button('reference',icon('robot')+'<span>@'+escapeHTML(name)+'</span>',name,'reference-option'))+
    ((!fileNames.length&&!skillNames.length&&!agents.length&&query)?'<div class="reference-empty">没有找到匹配项</div>':'');
}
$('prompt').addEventListener('input',()=>{
  const text=$('prompt').value;
  const slashMatch=text.match(/^\/([^\s]*)$/);
  const mentionMatch=text.match(/@([^\s]*)$/);
  $('suggestions').hidden=!(slashMatch||mentionMatch);
  if(slashMatch){
    const term=slashMatch[1].toLowerCase();
    const commands=[['/plan','先整理任务与实施步骤，确认后再开始执行'],['/goal','设定持续目标，让代理围绕目标推进任务'],['/compact','整理当前上下文，保留可回查的历史记录']].filter(([command])=>command.slice(1).toLowerCase().includes(term));
    $('suggestions').classList.add('reference-suggestions');$('suggestions').dataset.mode='slash';
    $('suggestions').innerHTML='<div class="reference-group-label">快捷命令</div>'+(commands.length?commands.map(([command,description])=>button('slash','<span class="command-copy"><span class="reference-command">'+command+'</span><span class="reference-description">'+description+'</span></span>',command,'reference-option command-option')).join(''):'<div class="reference-empty">没有找到匹配命令</div>');
  } else if(mentionMatch){ $('suggestions').dataset.mode='mention';renderReferenceSuggestions(mentionMatch[1],true); }
  document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');
  updateSendControl();
  $('prompt').style.height='auto';$('prompt').style.height=Math.min(120,$('prompt').scrollHeight)+'px';
});
$('prompt').addEventListener('keydown',event=>{
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();if($('prompt').value.trim())send();}
  if(event.key==='Escape')$('suggestions').hidden=true;
});
document.addEventListener('keydown',event=>{
  if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){event.preventDefault();document.querySelector('[data-do="new"]').click();}
  const panelTab=event.target.closest?.('.inspector-tab');
  if(panelTab&&(event.key==='ArrowRight'||event.key==='ArrowLeft')){
    event.preventDefault();
    const tabs=[...document.querySelectorAll('.inspector-tab')];
    const index=tabs.indexOf(panelTab),direction=event.key==='ArrowRight'?1:-1;
    const next=tabs[(index+direction+tabs.length)%tabs.length];next?.focus();next?.click();
  }
  const diff=event.target.closest?.('.diff-code[data-do="open-side-diff"]');
  if(diff&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openSideDiff(diff.dataset.value);}
  if(event.key==='Escape'){
    closeStatusPreview();
    const modelOpen=!$('popover').hidden&&$('popover').classList.contains('model-popover');
    closeMenu();
    if(modelOpen)$('modelControl').focus();
  }
});
const statusHost=document.querySelector('.top-actions');
statusHost?.addEventListener('pointerenter',event=>{
  if(event.pointerType==='touch')return;
  clearTimeout(statusHoverTimer);
  statusHoverTimer=setTimeout(()=>{statusPreviewOpen=true;renderStatusPreview(tab);document.querySelector('.top-task')?.setAttribute('aria-expanded','true');},170);
});
statusHost?.addEventListener('pointerleave',()=>{
  clearTimeout(statusHoverTimer);
  statusHoverTimer=setTimeout(()=>{if(!statusHost.matches(':hover')&&!statusHost.contains(document.activeElement))closeStatusPreview();},220);
});
statusHost?.addEventListener('focusin',event=>{
  if(event.target.closest('.top-task')){statusPreviewOpen=true;renderStatusPreview(tab);document.querySelector('.top-task')?.setAttribute('aria-expanded','true');}
});
let draggedEffort;
document.addEventListener('dragstart',event=>{draggedEffort=event.target.dataset.effort;});
document.addEventListener('dragover',event=>{
  const effortTarget=event.target.closest('[data-effort]');
  if(effortTarget){event.preventDefault();return;}
  const dropZone=event.target.closest('#feed,#conversation,#prompt,#composerArea');
  if(dropZone&&event.dataTransfer&&Array.from(event.dataTransfer.types||[]).includes('Files')){
    event.preventDefault();
    event.dataTransfer.dropEffect='copy';
    document.documentElement.dataset.fileDrop='true';
  }
});
document.addEventListener('dragleave',event=>{
  if(event.target.closest('#feed,#conversation,#prompt,#composerArea')&&event.relatedTarget===null)delete document.documentElement.dataset.fileDrop;
});
document.addEventListener('drop',event=>{
  const effortDrop=event.target.closest('[data-effort]');
  if(effortDrop)return; // 交给下面的档位拖拽逻辑
  const dropZone=event.target.closest('#feed,#conversation,#prompt,#composerArea');
  const files=event.dataTransfer&&event.dataTransfer.files?Array.from(event.dataTransfer.files):[];
  if(!dropZone||!files.length)return;
  event.preventDefault();
  delete document.documentElement.dataset.fileDrop;
  const input=$('prompt');
  const names=files.map(file=>file.name).filter(Boolean);
  if(!names.length)return;
  const prefix=input.value&&!/\s$/.test(input.value)?' ':'';
  input.value+=prefix+names.map(name=>'@'+name).join(' ')+' ';
  input.dispatchEvent(new Event('input',{bubbles:true}));
  input.focus();
  toast('已引用 '+names.length+' 个文件');
});
document.addEventListener('drop',event=>{
  const target=event.target.closest('[data-effort]');if(!target||!draggedEffort)return;
  event.preventDefault();const to=efforts.indexOf(target.dataset.effort);efforts.splice(efforts.indexOf(draggedEffort),1);efforts.splice(to,0,draggedEffort);
  const nodes=Array.from($('efforts').children);efforts.forEach(e=>$('efforts').append(nodes.find(n=>n.dataset.effort===e)));
});
for(const [id,property,min,max,reverse] of [['leftGrip','--left',180,360,false],['rightGrip','--right',260,500,true]]) {
  $(id).addEventListener('pointerdown',event=>{
    event.preventDefault();$(id).setPointerCapture(event.pointerId);
    const start=event.clientX,width=parseInt(getComputedStyle(document.documentElement).getPropertyValue(property));
    const move=e=>document.documentElement.style.setProperty(property,Math.max(min,Math.min(max,width+(e.clientX-start)*(reverse?-1:1)))+'px');
    $(id).addEventListener('pointermove',move);
    $(id).addEventListener('pointerup',()=>$(id).removeEventListener('pointermove',move),{once:true});
  });
}
$('app').classList.add('hide-right');
if(innerWidth<=650)$('app').classList.add('hide-left');
window.addEventListener('resize',updateDrawers);
window.addEventListener('resize',positionQuestionOverlay);
icons();renderFeed();updateDrawers();
document.documentElement.dataset.motionReady="true";

startApplication();
