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
let runStartedAt=null,runClock=null,thinkingTimer=null,toolTimer=null,streamTimer=null,cotPlaceholderTimer=null,cotPlaceholderWords=0,activeRunMessage=null,cotExpandedStep=null,runToken=0;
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
  return (current().agents||[]).find(agent=>agent.id===selectedAgent);
}
function agentLaunches(agents, runningOnly=false) {
  const visibleAgents=runningOnly?agents.filter(agent=>agent.status==='running'):agents;
  return visibleAgents.map(agent=>{
    const status={running:'运行中',completed:'已完成',stopped:'已结束'}[agent.status]||agent.status;
    return button('agent','<span class="budian" aria-hidden="true"></span><span class="agent-kind">子智能体</span><span class="agent-name">'+escapeHTML(agent.name)+'</span><span class="agent-state '+(agent.status==='running'?'running':'')+'">'+escapeHTML(status)+'</span>',agent.id,'agent-launch');
  }).join('');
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
  $('queue').hidden=!queue.length;
  $('queue').innerHTML=queue.map((text,index)=>'<span>'+escapeHTML(text)+'</span>'+button('edit-queue',icon('more'),index,'icon-btn')+button('remove-queue',icon('x'),index,'icon-btn')).join('');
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
    workspaces.map(workspace=>'<details class="nav-group workspace-group" open><summary class="nav-label">'+icon('folder')+escapeHTML(workspace)+icon('down')+'</summary>'+sessions.filter(session=>!session.pin&&!session.archived&&session.workspace===workspace).map(row).join('')+'</details>').join('');
}

function toolTrace(working=false) {
  const tools=[];
  for(const operation of [
    {kind:'read',label:'读取 AGENTS.md'},
    {kind:'modify',label:'修改 App.py',file:'App.py'},
    {kind:'modify',label:'修改 ui.css',file:'ui.css'},
    {kind:'modify',label:'修改 plan.md',file:'plan.md'},
    {kind:'shell',label:'Shell · 3 秒'}
  ]) {
    tools.push({type:'thinking',id:'sample-thought-'+tools.length,seconds:5,active:false});
    tools.push({type:'tool',...operation,status:'done'});
  }
  return renderRunTrace({tools,summarySeconds:15});
}
function renderRunTrace(message) {
  const steps=Array.isArray(message.tools)?message.tools:[];
  if(!steps.length)return '';
  const rows=steps.map(step=>{
    if(step.type==='thinking'){
      const expanded=cotExpandedStep===step.id;
      return '<div class="thinking-step '+(step.active?'is-active':'')+'"><button type="button" class="thinking-toggle" data-do="toggle-cot" data-value="'+escapeHTML(step.id)+'" aria-expanded="'+expanded+'" aria-label="'+(expanded?'收起':'展开')+'思考过程"><span class="thinking-orb" aria-hidden="true"></span><span>思考中 <span class="thinking-seconds" data-step="'+escapeHTML(step.id)+'">'+step.seconds+'</span> 秒</span><span class="thinking-chevron">'+icon('down')+'</span></button>'+(expanded?'<div class="cot-placeholder" data-cot-placeholder aria-label="思考过程">'+(step.reasoning?escapeHTML(step.reasoning):'')+'</div>':'')+'</div>';
    }
    const running=step.status==='running';
    const stopped=step.status==='stopped';
    const file=step.file&&files[step.file];
    const iconName=step.kind==='shell'?'terminal':'file';
    const label='<span>'+escapeHTML(step.kind==='read'?step.label.replace(/^读取\s*/,'' ):step.label)+'</span>';
    const count=file&&step.kind==='modify'?'<span class="diff-count"><span class="add">+'+file.plus+'</span><span class="del">−'+file.minus+'</span></span>':'';
    const end=step.kind==='modify'?count:step.kind==='read'?'<span class="tool-action-read">READ</span>':'<span class="end '+(running?'tool-running':stopped?'tool-stopped':'add')+'">'+(running?'<span class="spinner" aria-hidden="true"></span>运行中':stopped?'已停止':'完成')+'</span>';
    const details=file?renderFileDiff(step.file,'conversation'):step.kind==='shell'?'<pre class="code short-code">$ python3 check_layout.py\nChecking layout... '+(running?'运行中':'OK')+'\nDone.</pre>':'<pre class="code short-code">使用中文交流。\n保持界面简洁。\n工具默认折叠。\n支持键盘导航。</pre>';
    return '<details class="tool-detail run-tool" data-step-id="'+escapeHTML(step.id||step.label)+'" '+((running||step.open)?'open':'')+'><summary>'+icon('chevron')+icon(iconName)+label+end+'</summary><div class="tool-info">'+details+'</div></details>';
  }).join('');
  const edits=steps.filter(step=>step.type==='tool'&&step.kind==='modify'&&step.file);
  const changed=[...new Set(edits.map(step=>step.file))];
  const added=changed.reduce((sum,name)=>sum+(files[name]?.plus||0),0);
  const removed=changed.reduce((sum,name)=>sum+(files[name]?.minus||0),0);
  const stats=changed.length?'<span class="run-trace-stats"><span>修改 '+changed.length+' 个文件</span><span>共 '+(added+removed)+' 行</span><span class="run-trace-delta"><b>+'+added+'</b><b>−'+removed+'</b></span></span>':'';
  return '<div class="trace run-trace"><div class="run-trace-heading"><span class="run-trace-mark"><span class="budian" aria-hidden="true"></span></span><strong>本轮进展</strong>'+stats+'</div>'+rows+'</div>';
}
function renderFileDiff(name,origin='conversation') {
  const file=files[name]||files['App.py'];
  let oldLine=1,newLine=1;
  const rows=file.lines.map(line=>{
    const kind=line.startsWith('+')?'add':line.startsWith('-')?'del':'context';
    const content=kind==='context'?line:line.slice(1);
    const oldNumber=kind==='add'?'':oldLine++;
    const newNumber=kind==='del'?'':newLine++;
    return '<div class="diff-row '+kind+'"><span class="diff-line-number">'+(oldNumber||'')+'</span><span class="diff-line-number">'+(newNumber||'')+'</span><span class="diff-sign" aria-hidden="true">'+(kind==='add'?'+':kind==='del'?'−':'')+'</span><code>'+escapeHTML(content||' ')+'</code></div>';
  }).join('');
  return '<div class="diff-panel '+(origin==='sidebar'?'sidebar-diff':'inline-diff')+'" data-file-panel="'+escapeHTML(name)+'"><div class="diff-toolbar"><div class="diff-file-title"><span class="diff-file-mark">'+icon('file')+'</span><span><button type="button" data-do="open-side-diff" data-value="'+escapeHTML(name)+'" aria-label="在右侧打开 '+escapeHTML(name)+' 差异">'+escapeHTML(name)+'</button><small>'+escapeHTML(file.path)+'</small></span></div><div class="diff-total"><span class="add">+'+file.plus+'</span><span class="del">−'+file.minus+'</span></div></div><div class="diff-code" role="button" tabindex="0" data-do="open-side-diff" data-value="'+escapeHTML(name)+'" aria-label="在右侧展开 '+escapeHTML(name)+' 差异">'+rows+'</div></div>';
}
function renderFeed() {
  $('app').classList.toggle('home-mode',isHome); $('app').classList.toggle('chat-mode',!isHome); $('home').hidden=!isHome; $('feed').hidden=isHome;
  $('crumbTitle').textContent=isHome?'新建对话':current().name;
  $('prompt').placeholder='输入提示… / 命令 · @ 引用';
  document.querySelector('.reveal-left').innerHTML=icon(isHome?'menu':'panel');

  let html='';
  if(current().demo) html=
    '<div class="turn user-turn" id="turn0"><div class="turn-meta">你 <span>今天 09:41</span></div><div class="user-message">按手写 PRD 整理工作区首页。保持界面简洁，任务、文件和子代理都可以随时查看。</div></div>'+
    '<div class="turn" id="turn1"><p class="answer">好的。我先读取工作区约定，再整理三栏布局和输入框交互。</p>'+toolTrace()+
    '<p class="answer">首页结构已搭好，当前的改动在 <button class="inline-file" data-do="file" data-value="App.py">App.py</button> 和 <span class="file-reference"><button class="inline-file" data-do="file" data-value="ui.css">ui.css</button>。</span>\n我会按任务需要安排子代理，接着完成任务面板和文件差异预览。</p>'+
    '<div class="agent-links">'+agentLaunches(current().agents||[])+'</div></div>';
  html+=current().messages.map((m,i)=>'<div class="turn '+(m.role==='user'?'user-turn':'')+'" id="msg'+i+'">'+(m.role==='user'?'<div class="turn-meta">你</div><div class="user-message">'+escapeHTML(m.text)+'</div>':'<p class="answer '+(m.streaming?'streaming-answer':'')+'" '+(m.streaming?'data-stream-answer="true"':'')+'>'+escapeHTML(m.text)+'</p>'+(Array.isArray(m.tools)?renderRunTrace(m):m.tools?toolTrace():'')+(busy&&m===activeRunMessage?'<div class="active-line" role="status"><span class="budian" aria-hidden="true"></span><strong>工作中</strong><span id="runElapsed">'+formatRunDuration(Date.now()-runStartedAt)+'</span></div>':'')+'<div class="agent-links">'+agentLaunches(m.agents||[])+'</div>')+'</div>').join('');
  html+=queue.map((text,index)=>'<div class="turn user-turn pending-turn" id="queued'+index+'"><div class="turn-meta">你</div><div class="user-message">'+escapeHTML(text)+'</div><div class="interject-row"><span class="interject-label">'+icon('branch')+'插话 · 下一步生效</span><button type="button" class="interject-action" data-do="queue-send" data-value="'+index+'">立即发送</button><button type="button" class="interject-action muted" data-do="remove-queue" data-value="'+index+'">撤回</button></div></div>').join('');
  $('conversation').innerHTML=html;
  streamCotPlaceholder();
  $('timeline').hidden=isHome;
  renderTimeline();
  $('feed').onmouseup=()=>{
    const selection=window.getSelection();
    if(selection && selection.toString().trim()) {
      $('references').hidden=false;
      $('references').innerHTML=button('quote',icon('copy')+'引用',selection.toString(),'chip');
    }
  };
  updateSendControl();
  renderSessions(); renderStrip(); renderInspector();
}
function streamCotPlaceholder(){
  clearTimeout(cotPlaceholderTimer);
  const node=document.querySelector('[data-cot-placeholder]');
  if(!node||node.textContent.trim()){cotPlaceholderWords=0;return;}
  const draw=()=>{
    const target=document.querySelector('[data-cot-placeholder]');
    if(!target){cotPlaceholderWords=0;return;}
    const width=target.clientWidth||target.parentElement?.clientWidth||240;
    const fontSize=parseFloat(getComputedStyle(target).fontSize)||12;
    const wordsPerLine=Math.max(2,Math.floor(width/(fontSize*4.8)));
    const visibleCapacity=Math.min(36,wordsPerLine*3);
    cotPlaceholderWords=cotPlaceholderWords>=visibleCapacity?1:cotPlaceholderWords+1;
    target.textContent=Array(cotPlaceholderWords).fill('思考过程').join('　');
    cotPlaceholderTimer=setTimeout(draw,460);
  };
  if(cotPlaceholderWords===0)cotPlaceholderWords=1;
  node.textContent=Array(cotPlaceholderWords).fill('思考过程').join('　');
  cotPlaceholderTimer=setTimeout(draw,460);
}
function firstLine(text){return String(text||'').split('\n')[0].trim();}
function renderTimeline(){
  const turns=[...$('conversation').querySelectorAll('.turn')];
  const pairs=[];
  for(const turn of turns){
    if(turn.classList.contains('user-turn'))pairs.push({id:turn.id,user:firstLine(turn.querySelector('.user-message')?.textContent),assistant:''});
    else if(pairs.length&&!pairs.at(-1).assistant)pairs.at(-1).assistant=firstLine(turn.querySelector('.answer')?.textContent);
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
function startRunClock(){
  clearInterval(runClock);runStartedAt=Date.now();
  runClock=setInterval(()=>{const target=$('runElapsed');if(busy&&target)target.textContent=formatRunDuration(Date.now()-runStartedAt);if(statusPreviewOpen)renderStatusPreview(tab);},1000);
}
function stopRunClock(){clearInterval(runClock);runClock=null;runStartedAt=null;}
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
    message.streaming=false;busy=false;activeRunMessage=null;cotExpandedStep=null;stopRunClock();renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
    if(/提问|选择|选项/.test(text)){questionIndex=0;questionAnswers=[];question();}
    if(queue.length){const next=queue.shift();renderQueue();send(next);}
  };
  streamTimer=setTimeout(stream,100);
}
function runMockToolSequence(session,text){
  const token=++runToken;
  activeRunMessage={role:'assistant',text:'',tools:[],streaming:true};
  session.messages.push(activeRunMessage);
  const message=activeRunMessage;
  const operations=[
    {kind:'read',label:'读取 AGENTS.md'},
    {kind:'modify',label:'修改 App.py',file:'App.py'},
    {kind:'modify',label:'修改 ui.css',file:'ui.css'},
    {kind:'modify',label:'修改 plan.md',file:'plan.md'},
    {kind:'shell',label:'Shell · 3 秒'}
  ];
  const runOperation=index=>{
    if(token!==runToken||!busy)return;
    if(index>=operations.length){finishMockRun(message,text,token);return;}
    const thought={type:'thinking',id:'thought-'+token+'-'+index,seconds:1,active:true};
    message.tools.push(thought);renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
    let seconds=1;
    const think=()=>{
      if(token!==runToken||!busy)return;
      if(seconds>=5){
        thought.active=false;
        const operation=operations[index];
        const tool={type:'tool',id:'tool-'+token+'-'+index,...operation,status:'running'};
        message.tools.push(tool);renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
        toolTimer=setTimeout(()=>{
          if(token!==runToken||!busy)return;
          tool.status='done';renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
          runOperation(index+1);
        },700);
        return;
      }
      seconds++;thought.seconds=seconds;
      const counter=document.querySelector('.thinking-seconds[data-step="'+thought.id+'"]');
      if(counter)counter.textContent=String(seconds);
      thinkingTimer=setTimeout(think,1000);
    };
    thinkingTimer=setTimeout(think,1000);
  };
  renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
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
function renderStrip() {
  $('permission').innerHTML=icon(permission==='full'?'shieldAlert':'shield')+(permission==='full'?'完全权限':'持续审批')+icon('down');
  $('permission').classList.toggle('danger',permission==='full');
  $('modelControl').innerHTML='<span class="model-name">'+escapeHTML(model)+'</span> <span class="mono">'+(isHome?effort.charAt(0).toUpperCase()+effort.slice(1):effort.toUpperCase())+'</span>'+icon('down');
  contextTokens=isHome?0:(current().contextTokens??(current().demo?256000:0));
  $('context').hidden=contextTokens<=0;
  $('context').innerHTML='<span class="ring" style="--used:'+contextTokens/10000+'%"></span>';
  const stats=changedFileStats();
  $('contextStrip').innerHTML=isHome?button('workspace',icon('folder')+escapeHTML(homeWorkspace)+icon('down'),undefined,'chip'):
    (stats.count?button('file','<span>'+stats.count+' 个文件</span><span class="change-add">+'+stats.added+'</span><span class="change-del">−'+stats.removed+'</span>',stats.names[0],'context-chip change-chip'):'')+
    (goalActive?button('inspector',icon('target')+'<span>'+(goalPaused?'已暂停的目标':'目标进行中')+'</span>'+(goalPaused?'':'<small>3h 14m 35s</small>'),'goal','context-chip goal-chip'):'');
}

function changedFileStats(){
  const names=[];
  if(current().demo)names.push('App.py','ui.css','plan.md');
  for(const message of current().messages||[]){
    if(!Array.isArray(message.tools))continue;
    for(const step of message.tools)if(step.type==='tool'&&step.kind==='modify'&&step.file)names.push(step.file);
  }
  const unique=[...new Set(names)].filter(name=>files[name]);
  return {names:unique,count:unique.length,added:unique.reduce((sum,name)=>sum+files[name].plus,0),removed:unique.reduce((sum,name)=>sum+files[name].minus,0)};
}

function changedFilesInSession() {
  const names=[];
  if(current().demo)names.push('App.py','ui.css','plan.md');
  for(const message of current().messages||[]){
    if(!Array.isArray(message.tools))continue;
    for(const step of message.tools)if(step.type==='tool'&&step.kind==='modify'&&step.file)names.push(step.file);
  }
  const unique=[...new Set(names)].filter(name=>files[name]);
  return unique.length?unique:[selectedFile];
}
function goalContents(){
  const state=goalActive?(goalPaused?'已暂停':'运行中'):'已结束';
  const stateClass=goalActive?(goalPaused?'paused':'running'):'ended';
  return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator '+stateClass+'"></span><span>当前目标</span><strong>'+state+'</strong></div><p class="goal-panel-text">'+escapeHTML(goalText)+'</p><div class="goal-panel-meta">'+icon('clock')+'<span>'+(goalActive?(goalPaused?'已暂停':'运行 3h 14m 35s'):'已从当前会话移除')+'</span></div><div class="goal-panel-actions"><button type="button" data-do="edit-goal" aria-label="修改目标">'+icon('edit')+'<span>'+(goalActive?'修改':'设定目标')+'</span></button>'+(goalActive?'<button type="button" data-do="pause-goal" aria-label="'+(goalPaused?'继续目标':'暂停目标')+'">'+icon(goalPaused?'play':'pause')+'<span>'+(goalPaused?'继续':'暂停')+'</span></button>':'')+(goalActive?'<button type="button" class="goal-remove-action" data-do="stop-goal" aria-label="结束目标">'+icon('x')+'<span>结束</span></button>':'')+'</div></section>';
}
function openSideDiff(name) {
  if(tab==='files'&&selectedFile===name&&!$('app').classList.contains('hide-right')){
    $('app').classList.add('hide-right');updateDrawers();return;
  }
  selectedFile=name;
  if(!openFiles.includes(name))openFiles.push(name);
  tab='files';$('app').classList.remove('hide-right');renderInspector();updateDrawers();
}
function renderInspector() {
  const count=tasks.filter(Boolean).length;
  const session=current(),agents=session.agents||[],runningAgents=agents.filter(agent=>agent.status==='running').length;
  const statusTab=tab==='agent'?'agents':tab;
  const statusByTab={
    task:{icon:'list',label:'To Do '+count+'/'+tasks.length},
    goal:{icon:'target',label:goalActive?(goalPaused?'目标已暂停':'目标进行中'):'目标已结束'},
    agents:{icon:'robot',label:runningAgents?'子代理 '+runningAgents+' 运行中':'子代理 '+agents.length},
    files:{icon:'file',label:changedFileStats().count?'修改 '+changedFileStats().count+' 个文件':'文件'}
  };
  const statusButton=document.querySelector('.top-task');
  statusButton.dataset.value=statusTab;
  const triggerLabel=statusTab==='task'?'任务 '+count+'/'+tasks.length:statusTab==='goal'?(goalPaused?'目标已暂停':'目标进行中'):statusTab==='agents'?'子代理 '+runningAgents+' 运行中':statusByTab[statusTab]?.label||'当前工作';
  statusButton.querySelector('.top-task-label').textContent=triggerLabel;
  statusButton.classList.toggle('is-running',busy||runningAgents>0||goalActive&&!goalPaused);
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
  $('inspectorTabs').innerHTML=tabNames.map(([id,symbol,label])=>'<button type="button" class="inspector-tab" role="tab" id="panel-tab-'+id+'" data-do="inspector-tab" data-value="'+id+'" aria-controls="inspectorBody" aria-selected="'+(statusTab===id)+'" tabindex="'+(statusTab===id?'0':'-1')+'">'+icon(symbol)+'<span>'+label+'</span>'+(id==='agents'&&agents.length?'<small>'+agents.length+'</small>':'')+'</button>').join('');
  $('inspectorBody').setAttribute('role','tabpanel');
  $('inspectorBody').setAttribute('aria-labelledby','panel-tab-'+(statusTab==='agent'?'agents':statusTab));
  let html='';
  if(tab==='task') html=taskContents();
  if(tab==='files') {
    const stats=changedFileStats();
    html=stats.count?'<div class="files-diff-list">'+stats.names.map(name=>renderFileDiff(name,'sidebar')).join('')+'</div>':'<div class="panel-empty">'+icon('file')+'<strong>还没有文件改动</strong><span>文件差异会在任务执行后出现在这里。</span></div>';
  }
  if(tab==='goal') html=goalContents();
  if(tab==='agents') html=agents.length?'<div class="inspector-agent-list">'+agentRows()+'</div>':'<div class="panel-empty">'+icon('robot')+'<strong>还没有子代理</strong><span>需要并行处理任务时，代理会显示在这里。</span></div>';
  if(tab==='agent') html='<div class="agent-thread"><button type="button" class="agent-back" data-do="inspector-tab" data-value="agents">'+icon('chevron')+'全部子代理</button><p class="answer">好的，我来解决。</p>'+toolTrace()+'<p class="quiet">'+(agent.status==='running'?'工作中 3 分 12 秒':agent.status==='stopped'?'已结束':'已完成')+'</p>'+
    (agent.messages||[]).map(message=>'<div class="user-message">'+escapeHTML(message)+'</div>').join('')+'</div><form id="agentForm" '+(agent.status==='running'?'':'hidden')+' class="agent-composer"><textarea name="message" aria-label="向子代理发送消息" placeholder="输入提示…" required></textarea><div class="composer-toolbar">'+button('kill-agent','停止',undefined,'text-btn')+'<button class="send" aria-label="发送给子代理">'+icon('send')+'</button></div></form>';
  $('inspectorBody').innerHTML=html;
}
function renderStatusPreview(selected='task'){
  const panel=$('statusPreview');if(!panel)return;
  const completed=tasks.filter(Boolean).length,session=current(),agents=session.agents||[];
  const running=agents.filter(agent=>agent.status==='running');
  const stats=changedFileStats();
  const elapsed=busy&&runStartedAt?formatRunDuration(Date.now()-runStartedAt):goalActive&&!goalPaused?'3 小时 14 分 35 秒':'已就绪';
  const rows=[
    ['task','list','To Do 计划',completed+' / '+tasks.length+' 项完成',tasks.findIndex(done=>!done)>=0?['阅读工作区约定','搭建会话与输入框','完成任务与文件预览','检查交互'][tasks.findIndex(done=>!done)]:'所有计划项已完成'],
    ['goal','target','当前目标',goalActive?(goalPaused?'已暂停':'正在推进'):'尚未设定',goalText],
    ['agents','robot','子代理',running.length?running.length+' 个运行中':agents.length?agents.length+' 个已完成':'暂无子代理',running.map(agent=>agent.name).slice(0,2).join(' · ')||'需要并行处理时会显示在这里']
  ];
  panel.innerHTML='<div class="status-preview-head"><span class="budian" aria-hidden="true"></span><span class="status-preview-title"><strong>'+(busy?'工作中':'本轮状态')+'</strong><small>'+(busy?'正在处理当前请求':'点击状态项打开右侧工作区')+'</small></span><span class="status-preview-time">'+elapsed+'</span></div><div class="status-preview-list">'+rows.map(([id,symbol,title,value,detail])=>'<button type="button" class="status-preview-row '+(selected===id?'selected':'')+'" data-do="status-open" data-value="'+id+'"><span class="status-preview-icon">'+icon(symbol)+'</span><span class="status-preview-copy"><strong>'+title+'<small>'+escapeHTML(value)+'</small></strong><span>'+escapeHTML(detail)+'</span></span><span class="status-preview-arrow">'+icon('chevron')+'</span></button>').join('')+'</div>'+(stats.count?'<div class="status-preview-files"><span>'+icon('file')+' '+stats.count+' 个文件</span><span><b>+'+stats.added+'</b> <i>−'+stats.removed+'</i> 行</span></div>':'')+'<button type="button" class="status-preview-open" data-do="status-open" data-value="'+(selected==='agent'?'agents':selected)+'">打开右侧栏'+icon('chevron')+'</button>';
  panel.hidden=!statusPreviewOpen;
}
function closeStatusPreview(){statusPreviewOpen=false;clearTimeout(statusHoverTimer);renderStatusPreview();document.querySelector('.top-task')?.setAttribute('aria-expanded','false');}
function taskContents() {
  const session=current();
  const hasPlan=session.demo||session.hasPlan;
  if(!hasPlan)return '<div class="panel-empty">'+icon('list')+'<strong>当前没有 To Do 计划</strong><span>输入 /plan 描述步骤，即可建立本轮任务清单。</span>'+button('revise-plan','创建计划',undefined,'panel-empty-action')+'</div>';
  const completed=tasks.filter(Boolean).length,total=tasks.length;
  return '<section class="todo-panel"><div class="todo-summary"><div><span>本轮计划</span><strong>To Do</strong></div><span class="todo-count">'+completed+' / '+total+'</span></div><div class="todo-progress" role="progressbar" aria-label="计划完成度" aria-valuemin="0" aria-valuemax="'+total+'" aria-valuenow="'+completed+'"><span style="width:'+Math.round(completed/total*100)+'%"></span></div><div class="checklist">'+['阅读工作区约定','搭建会话与输入框','完成任务与文件预览','检查交互'].map((text,index)=>'<label><input type="checkbox" data-task="'+index+'" '+(tasks[index]?'checked':'')+'><span>'+text+'</span></label>').join('')+'</div><div class="todo-plan-link">'+button('file',icon('file')+'<span>打开 plan.md</span>'+icon('chevron'),'plan.md','panel-row')+'</div></section>';
}

function fileRow(name) { const f=files[name];return button('file',icon('file')+'<span class="panel-name">'+escapeHTML(name)+'</span><span class="diff-count"><span class="add">+'+f.plus+'</span><span class="del">−'+f.minus+'</span></span>',name,'panel-row'); }
function agentRows() {
  return agentLaunches(current().agents||[]);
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
function openMenu(kind,anchor) {
  if(kind==='permission') menu(anchor,'<div class="permission-menu" role="group" aria-label="执行权限">'+[['ask','shield','持续审批','执行需要授权的操作前，先向你请求确认'],['full','shieldAlert','完全权限','允许代理执行工具并联网，无需逐次确认']].map(([value,symbol,title,description])=>'<button type="button" aria-label="'+title+'，'+description+'" class="permission-option '+(value==='full'?'permission-full':'')+'" data-do="permission" data-value="'+value+'" aria-pressed="'+(permission===value)+'">'+icon(symbol)+'<span class="permission-copy"><strong>'+title+'</strong><small>'+description+'</small></span>'+(permission===value?icon('check'):'')+'</button>').join('')+'</div>');
  if(kind==='model') openModelPicker(anchor);
  if(kind==='context'&&contextTokens>0) menu(anchor,'<div class="metric-box"><strong>上下文详情</strong><dl><dt>已使用</dt><dd>'+Math.round(contextTokens/1000)+'K / 1M · '+(contextTokens/10000).toFixed(1)+'%</dd></dl><div class="progress-bar" role="progressbar" aria-label="上下文已使用" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+(contextTokens/10000)+'"><span style="width:'+contextTokens/10000+'%"></span></div><dl><dt>平均缓存命中率</dt><dd>98%</dd><dt>平均生成速度</dt><dd>162 tok/s</dd></dl></div>');
}
function goalDialog(proposedGoal=goalText) {
  dialog('修改目标','<form id="goalForm" class="goal-edit-dialog"><label for="goalText">调整目标内容</label><textarea id="goalText" name="goal" required rows="8">'+escapeHTML(proposedGoal)+'</textarea><div class="goal-edit-foot"><span>发送后会作为新的目标修正消息进入当前对话。</span><button class="goal-send" type="submit">发送 '+icon('send')+'</button></div></form>',true);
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
  $('onboardingContent').innerHTML='<span class="budian hero-mark"></span><h2 class="typed">Hi! I’m Budian.</h2><label class="agreement"><input type="checkbox" id="agreement">我已阅读并同意《用户协议》</label>'+button('start','开始使用',undefined,'secondary');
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
    case 'home': isHome=true;$('app').classList.add('hide-right');renderFeed();break;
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
    case 'file': openSideDiff(value);break;
    case 'open-side-diff': openSideDiff(value);break;
    case 'close-file': openFiles=openFiles.filter(f=>f!==value);if(!openFiles.length)openFiles=['App.py'];selectedFile=openFiles.at(-1);renderInspector();break;
    case 'agent': selectedAgent=value;if(selectedAgentRecord())openInspector('agent');break;
    case 'kill-agent': if(selectedAgentRecord())selectedAgentRecord().status='stopped';renderFeed();$('app').classList.add('hide-right');updateDrawers();toast('子代理已停止 · 主代理已收到通知');break;
    case 'menu': openMenu(value,el);break;
    case 'permission': permission=value;renderStrip();if(value==='ask')document.querySelector('[data-do="approval"]')?.click();toast(value==='full'?'已切换为完全权限':'已切换为持续审批');break;
    case 'model': { const [p,m]=value.split('|');model=m;providerIndex=Math.max(0,providers.findIndex(v=>v.name===p));efforts=[...configFor(m).efforts];if(!efforts.includes(effort))effort=efforts.at(-1);renderStrip();break; }
    case 'effort': effort=value;renderStrip();break;
    case 'compress': compressContext();break;
    case 'goal': openInspector('goal');break;
    case 'edit-goal': goalDialog();$('goalForm')?.elements.goal.focus();break;
    case 'pause-goal': goalPaused=!goalPaused;renderStrip();renderInspector();break;
    case 'stop-goal': goalActive=false;goalPaused=false;renderStrip();renderInspector();break;
    case 'attach': {const panel=$('suggestions');if(!panel.hidden&&panel.dataset.mode==='plus'){panel.hidden=true;el.setAttribute('aria-expanded','false');}else{renderReferenceSuggestions('',false);panel.dataset.mode='plus';panel.hidden=false;el.setAttribute('aria-expanded','true');}break;}
    case 'attach-local': $('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('attachment').click();break;
    case 'quote': refs.push(value);renderReferences();$('prompt').focus();break;
    case 'remove-ref': refs.splice(Number(value),1);renderReferences();break;
    case 'workspace': {
      const rows=workspaceNames.map(name=>'<button type="button" class="workspace-option" data-do="pick-workspace" data-value="'+escapeHTML(name)+'">'+icon('folder')+'<span>'+escapeHTML(name)+'</span>'+(name===homeWorkspace?icon('check'):'')+'</button>').join('');
      menu(el,'<div class="workspace-menu"><div class="workspace-menu-title">工作区</div>'+rows+button('choose-folder',icon('plus')+'<span>添加工作区</span>',undefined,'workspace-add')+'</div>');break;
    }
    case 'pick-workspace': homeWorkspace=value;renderStrip();break;
    case 'choose-folder': chooseWorkspaceFolder();break;
    case 'session-menu': menu(el,'<div class="popup-title">会话操作</div>'+button('rename-session','重命名',value)+button('pin-session','置顶 / 取消置顶',value)+button('archive-session','归档',value));break;
    case 'rename-session': dialog('重命名会话','<form id="renameForm" class="dialog-content" data-id="'+value+'"><label class="field">会话名称<input name="name" required value="'+escapeHTML(sessions.find(s=>s.id===value).name)+'"></label><div class="actions"><button class="primary">保存</button></div></form>');break;
    case 'pin-session': sessions.find(s=>s.id===value).pin=!sessions.find(s=>s.id===value).pin;renderSessions();break;
    case 'archive-session': sessions.find(s=>s.id===value).archived=true;if(value===active){isHome=true;renderFeed();}renderSessions();toast('会话已归档');break;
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
function addWorkspaceName(name) {
  if(!name)return;
  if(!workspaceNames.includes(name))workspaceNames.push(name);
  homeWorkspace=name;
  try{localStorage.setItem('budian-workspaces',JSON.stringify(workspaceNames));}catch{}
  renderFeed();toast('工作区已添加');
}
async function chooseWorkspaceFolder() {
  // 添加工作区调用系统文件夹选择 API；真实路径授权与持久化由后端接入。
  if(typeof window.showDirectoryPicker==='function'){
    try{const folder=await window.showDirectoryPicker({mode:'read'});addWorkspaceName(folder.name);}
    catch(error){if(error.name!=='AbortError')toast('无法打开文件夹选择器');}
  }else $('folder').click();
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
    case 'workspaceForm': current().workspace=data.get('name');$('workspaceStatus').textContent=data.get('name');closeDialog();renderFeed();break;
    case 'renameForm': sessions.find(s=>s.id===form.dataset.id).name=data.get('name');closeDialog();renderFeed();break;
    case 'goalForm': {const nextGoal=String(data.get('goal')||'').trim();if(!nextGoal){$('goalText')?.focus();break;}goalActive=true;goalPaused=false;goalText=nextGoal;closeDialog();renderStrip();renderInspector();$('prompt').value='请按这个新目标继续：\n'+nextGoal;send();break;}
    case 'questionForm': {
      saveQuestionAnswer();advanceQuestion();
      break;
    }
    case 'agentForm': {
      const agent=selectedAgentRecord();
      if(!agent||agent.status!=='running')break;
      if(!agent.messages)agent.messages=[];
      agent.messages.push(String(data.get('message')));
      renderInspector();
      break;
    }
  }
});
document.addEventListener('change',event=>{
  const el=event.target;
  if(el.dataset.task!==undefined){tasks[Number(el.dataset.task)]=el.checked;renderInspector();}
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
function renderReferenceSuggestions(query='',includeAgents=false) {
  const term=query.toLowerCase();
  const match=name=>name.toLowerCase().includes(term);
  const fileNames=Object.keys(files).filter(match);
  const skillNames=['frontend-design','code-review'].filter(match);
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
document.addEventListener('dragover',event=>{if(event.target.closest('[data-effort]'))event.preventDefault();});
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
