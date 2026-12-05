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
let permission='full', model='deepseek-flash', effort='max';
let runStartedAt=null,runClock=null,thinkingTimer=null,toolTimer=null,streamTimer=null,cotPlaceholderTimer=null,cotPlaceholderWords=0,activeRunMessage=null,cotExpandedStep=null,runToken=0;
sessions[0].plan=files['plan.md'].lines.slice(2).map(line=>({
  text:line.slice(6),done:line.startsWith('- [x]')
}));
sessions[0].goal={text:'完成工作区首页原型',paused:false};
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
  if(!visibleAgents.length)return '';
  return '<span class="agent-list-title">子代理</span>'+visibleAgents.map(agent=>{
    const status={running:'运行中',completed:'已完成',stopped:'已结束'}[agent.status]||agent.status;
    return button('agent','<span class="budian" aria-hidden="true"></span><span class="agent-name">'+escapeHTML(agent.name)+'</span><span class="agent-state '+(agent.status==='running'?'running':'')+'">'+escapeHTML(status)+'</span>',agent.id,'agent-launch');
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
function configFor(name, provider=providers[providerIndex]) {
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
  if(isHome)composerDrafts.delete('home');
  sessions.push(session);
  active=session.id;
  refs=attachments;
  renderReferences();
  queue=[];
  renderQueue();
}
function sizePrompt() {
  const prompt=$('prompt');
  prompt.style.removeProperty('height');
  if(prompt.value)prompt.style.height=Math.min(120,prompt.scrollHeight)+'px';
}
function setPrompt(text) {
  $('prompt').value=text;
  sizePrompt();
  updateSendControl();
}
const composerDrafts=new Map();
function openConversation(id, fresh=false) {
  if(busy){toast('请先停止当前运行，再切换会话');return;}
  const previous=isHome?'home':active;
  const next=id||'home';
  if(previous!==next||fresh){
    composerDrafts.set(previous,{
      text:$('prompt').value,refs,queue,
      interaction:Array.from($('interaction').childNodes),questionIndex,questionAnswers,
      scroll:$('feed').scrollTop
    });
    if(fresh)composerDrafts.delete('home');
    const draft=composerDrafts.get(next);
    isHome=!id;
    if(id)active=id;
    refs=draft?.refs||[];
    queue=draft?.queue||[];
    questionIndex=draft?.questionIndex||0;
    questionAnswers=draft?.questionAnswers||[];
    $('interaction').replaceChildren(...(draft?.interaction||[]));
    $('suggestions').hidden=true;
    renderReferences();
    renderQueue();
    renderFeed();
    setPrompt(draft?.text||'');
    $('feed').scrollTop=draft?.scroll??$('feed').scrollHeight;
  }
  $('app').classList.add('hide-right');
  if(mobileSidebar.matches)$('app').classList.add('hide-left');
  updateDrawers();
  if(fresh)$('prompt').focus({preventScroll:true});
  else if(id){$('feed').tabIndex=-1;$('feed').focus({preventScroll:true});}
}
function renderQueue() {
  $('queue').hidden=!queue.length;
  $('queue').innerHTML=queue.map((entry,index)=>'<div class="queue-item"><span>'+escapeHTML(entry.text)+'</span><button type="button" class="icon-btn" data-do="edit-queue" data-value="'+index+'" aria-label="编辑排队消息">'+icon('edit')+'</button><button type="button" class="icon-btn" data-do="remove-queue" data-value="'+index+'" aria-label="移除排队消息">'+icon('x')+'</button></div>').join('');
}
function compressContext() {
  current().contextTokens=0;
  contextTokens=0;
  renderStrip();
  toast('上下文已压缩');
}

let providers=[{id:'deepseek',name:'DeepSeek',url:'https://api.deepseek.com',protocol:'OpenAI Chat',models:['deepseek-flash'],context:1000000,image:true,search:true},{id:'opencode',name:'OpenCode Go',preset:'opencode-go',url:'https://opencode.ai/inference/go',protocol:'按模型自动',models:[...openCodeGoPresetModels],context:1000000,image:true,search:true}];
let providerIndex=0, settingsTab='基础', efforts=['low','high','max'];
let editingEfforts=[];
const current=()=>sessions.find(s=>s.id===active);
function toast(text) { $('toast').textContent=text; $('toast').hidden=false; clearTimeout(toast.timer); toast.timer=setTimeout(()=>$('toast').hidden=true,2600); }
let menuAnchor = null;
function closeMenu() {
  const pop=$('popover');
  if(!pop.hidden&&(pop.classList.contains('model-popover')||pop.classList.contains('permission-popover'))&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
    const ghost=pop.cloneNode(true);ghost.removeAttribute('id');ghost.querySelectorAll('[id]').forEach(el=>el.removeAttribute('id'));ghost.setAttribute('aria-hidden','true');ghost.inert=true;ghost.classList.add('popover-exit');pop.parentElement.append(ghost);setTimeout(()=>ghost.remove(),160);
  }
  if(menuAnchor){
    menuAnchor.setAttribute('aria-expanded','false');
    if(pop.contains(document.activeElement))menuAnchor.focus({preventScroll:true});
    menuAnchor=null;
  }
  pop.hidden=true;
  pop.classList.remove('model-popover');
  if(pop.parentElement!==document.body)document.body.append(pop);
}
function dialog(title, content, wide=false) {
  closeMenu(); $('dialog').classList.toggle('wide',wide);
  $('dialogBody').innerHTML='<div class="dialog-head"><h2 id="dialogTitle">'+title+'</h2><button type="button" class="icon-btn" data-do="close-dialog" aria-label="关闭对话框">'+icon('x')+'</button></div>'+content;
  $('dialog').setAttribute('aria-labelledby','dialogTitle');
  if(!$('dialog').open) $('dialog').showModal();
}
function closeDialog() { $('dialog').close(); }
const mobileSidebar = matchMedia('(max-width:650px), (max-width:910px) and (max-height:460px)');
const overlayInspector = matchMedia('(max-width:910px)');
function updateDrawers() {
  const sidebarOpen = !$('app').classList.contains('hide-left');
  const inspectorOpen = !$('app').classList.contains('hide-right');
  const modalSidebar = mobileSidebar.matches && sidebarOpen;
  const modalInspector = overlayInspector.matches && inspectorOpen;
  $('scrim').hidden = !(modalSidebar || modalInspector);
  document.querySelector('.main').inert = !$('scrim').hidden;
  $('sidebar').inert = !sidebarOpen || modalInspector;
  $('inspector').inert = !inspectorOpen || modalSidebar;
  document.querySelector('.top-task')?.setAttribute('aria-expanded',String(statusPreviewOpen));
  for (const toggle of document.querySelectorAll('[data-do="sidebar"]')) {
    const label = sidebarOpen ? (mobileSidebar.matches ? '关闭会话栏' : '收起会话栏') : '展开会话栏';
    toggle.setAttribute('aria-label', label);
    toggle.setAttribute('aria-controls', 'sidebar');
    toggle.setAttribute('aria-expanded', String(sidebarOpen));
    toggle.title = label;
  }
  document.querySelector('.brand-row [data-do="sidebar"]').innerHTML=icon(mobileSidebar.matches?'x':'panel');
}
function renderSessions() {
  const closedWorkspaces = new Set([...$('sessions').querySelectorAll('details:not([open])')].map(group => group.dataset.workspace));
  const row = session => {
    const name = escapeHTML(session.name);
    const selected = session.id===active && !isHome;
    return '<div class="session '+(selected?'active':'')+'"><button type="button" data-do="session" data-value="'+escapeHTML(session.id)+'"'+(selected?' aria-current="true"':'')+' title="'+name+'"><span>'+name+'</span></button>'+
      '<button type="button" data-do="session-menu" data-value="'+escapeHTML(session.id)+'" class="icon-btn" aria-label="'+name+'的会话选项">'+icon('more')+'</button></div>';
  };
  const pinned = sessions.filter(session=>session.pin&&!session.archived);
  const workspaces = [...new Set([...workspaceNames,...sessions.map(session=>session.workspace)])];
  const markup = (pinned.length ? '<div class="nav-group"><div class="nav-label">置顶</div>'+pinned.map(row).join('')+'</div>' : '')+
    workspaces.map(workspace=>{
      const name=escapeHTML(workspace);
      return '<details class="nav-group workspace-group" data-workspace="'+name+'"'+(closedWorkspaces.has(workspace)?'':' open')+'><summary class="nav-label" title="'+name+'">'+icon('folder')+'<span>'+name+'</span>'+icon('down')+'</summary>'+
        sessions.filter(session=>!session.pin&&!session.archived&&session.workspace===workspace).map(row).join('')+'</details>';
    }).join('');
  if(markup!==renderSessions.previousMarkup){
    $('sessions').innerHTML=markup;
    renderSessions.previousMarkup=markup;
  }
}

const traceDisclosure=new Map();
function toolTrace(key='sample') {
  const tools=[];
  for(const operation of [
    {kind:'read',label:'读取 AGENTS.md'},
    {kind:'modify',label:'修改 App.py',file:'App.py'},
    {kind:'modify',label:'修改 ui.css',file:'ui.css'},
    {kind:'modify',label:'修改 plan.md',file:'plan.md'},
    {kind:'shell',label:'Shell · 3 秒'}
  ]) {
    tools.push({type:'thinking',id:key+'-thought-'+tools.length,seconds:5,active:false});
    tools.push({type:'tool',...operation,status:'done'});
  }
  return renderRunTrace({tools},key);
}
function renderRunTrace(message,key) {
  const steps=Array.isArray(message.tools)?message.tools:[];
  if(!steps.length)return '';
  const rows=steps.map(step=>{
    if(step.type==='thinking'){
      const expanded=cotExpandedStep===step.id;
      return '<div class="thinking-step '+(step.active?'is-active':'')+'"><button type="button" class="thinking-toggle" data-do="toggle-cot" data-value="'+escapeHTML(step.id)+'" aria-expanded="'+expanded+'" aria-label="'+(expanded?'收起':'展开')+'思考过程示例"><span class="thinking-orb" aria-hidden="true"></span><span>'+(step.active?'思考中':'已思考')+' <span class="thinking-seconds" data-step="'+escapeHTML(step.id)+'">'+step.seconds+'</span> 秒</span><span class="thinking-chevron">'+icon('down')+'</span></button>'+(expanded?'<div class="cot-placeholder" data-cot-placeholder aria-label="思考过程示例"></div>':'')+'</div>';
    }
    const running=step.status==='running';
    const stopped=step.status==='stopped';
    const file=step.file&&files[step.file];
    const iconName=step.kind==='shell'?'terminal':'file';
    const label='<span>'+escapeHTML(step.kind==='read'?step.label.replace(/^读取\s*/,'' ):step.label)+'</span>';
    const count=file&&step.kind==='modify'?'<span class="diff-count"><span class="add">+'+file.plus+'</span><span class="del">−'+file.minus+'</span></span>':'';
    const end=step.kind==='modify'?count:step.kind==='read'?'<span class="tool-action-read">READ</span>':'<span class="end '+(running?'tool-running':stopped?'tool-stopped':'add')+'">'+(running?'<span class="spinner" aria-hidden="true"></span>运行中':stopped?'已停止':'完成')+'</span>';
    const details=file?renderFileDiff(step.file,'conversation'):step.kind==='shell'?'<pre class="code short-code">$ python3 check_layout.py\nChecking layout... '+(running?'运行中':stopped?'已停止':'OK\nDone.')+'</pre>':'<pre class="code short-code">使用中文交流。\n保持界面简洁。\n工具默认折叠。\n支持键盘导航。</pre>';
    return '<details class="tool-detail run-tool" data-step-id="'+escapeHTML(step.id||step.label)+'" '+((running||step.open)?'open':'')+'><summary>'+icon('chevron')+icon(iconName)+label+end+'</summary><div class="tool-info">'+details+'</div></details>';
  }).join('');
  const edits=steps.filter(step=>step.type==='tool'&&step.kind==='modify'&&step.file);
  const changed=[...new Set(edits.map(step=>step.file))];
  const added=changed.reduce((sum,name)=>sum+(files[name]?.plus||0),0);
  const removed=changed.reduce((sum,name)=>sum+(files[name]?.minus||0),0);
  const stats=changed.length?'<span class="run-trace-stats"><span>修改 '+changed.length+' 个文件</span><span>共 '+(added+removed)+' 行</span><span class="run-trace-delta"><b>+'+added+'</b><b>−'+removed+'</b></span></span>':'';
  const traceKey=current().id+'/'+key;
  const open=traceDisclosure.get(traceKey)??(message===activeRunMessage);
  return '<details class="trace run-trace" '+(open?'open':'')+'><summary class="run-trace-heading" data-trace-key="'+escapeHTML(traceKey)+'">'+
    '<span class="trace-disclosure" aria-hidden="true">'+icon('chevron')+'</span><strong>本轮进展</strong>'+stats+'</summary><div class="run-steps">'+rows+'</div></details>';
}
function renderFileDiff(name,origin='conversation') {
  const file=files[name]||files['App.py'];
  const lines=name==='plan.md'&&current().plan?['# 实施计划','',...current().plan.map(item=>'  - ['+(item.done?'x':' ')+'] '+item.text)]:file.lines;
  let oldLine=1,newLine=1;
  const rows=lines.map(line=>{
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
  $('crumbTitle').hidden=isHome;
  $('prompt').placeholder='输入提示… / 命令 · @ 引用';
  document.querySelector('.reveal-left').innerHTML=icon(isHome?'menu':'panel');

  let html='';
  if(current().demo) html=
    '<div class="turn user-turn" id="turn0"><div class="turn-meta">你 <span>今天 09:41</span></div><div class="user-message">按手写 PRD 整理工作区首页。保持界面简洁，任务、文件和子代理都可以随时查看。</div></div>'+
    '<div class="turn" id="turn1"><p class="answer">好的。我先读取工作区约定，再整理三栏布局和输入框交互。</p>'+toolTrace()+
    '<p class="answer">首页结构已搭好，当前的改动在 <button class="inline-file" data-do="file" data-value="App.py">App.py</button> 和 <span class="file-reference"><button class="inline-file" data-do="file" data-value="ui.css">ui.css</button>。</span>\n我会按任务需要安排子代理，接着完成任务面板和文件差异预览。</p>'+
    '<div class="agent-links">'+agentLaunches(current().agents||[])+'</div></div>';
  html+=current().messages.map((m,i)=>'<div class="turn '+(m.role==='user'?'user-turn':'')+'" id="msg'+i+'">'+(m.role==='user'?'<div class="turn-meta">你</div><div class="user-message">'+escapeHTML(m.text)+'</div>':'<p class="answer '+(m.streaming?'streaming-answer':'')+'" '+(m.streaming?'data-stream-answer="true"':'')+'>'+escapeHTML(m.text)+'</p>'+(Array.isArray(m.tools)?renderRunTrace(m,'message-'+i):m.tools?toolTrace('message-'+i):'')+(busy&&m===activeRunMessage?'<div class="active-line" role="status"><span class="budian" aria-hidden="true"></span><strong>工作中</strong><span id="runElapsed">'+formatRunDuration(Date.now()-runStartedAt)+'</span></div>':'')+'<div class="agent-links">'+agentLaunches(m.agents||[])+'</div>')+'</div>').join('');
  $('conversation').innerHTML=html||(!isHome?'<div class="conversation-empty"><strong>还没有消息</strong><p>在下方输入第一条消息。</p></div>':'');
  streamCotPlaceholder();
  $('timeline').hidden=isHome;
  renderTimeline();
  $('feed').onmouseup=()=>{
    const selection=window.getSelection();
    renderReferences();
    if(selection?.toString().trim()&&$('feed').contains(selection.anchorNode)){
      $('references').hidden=false;
      $('references').insertAdjacentHTML('beforeend',button('quote',icon('copy')+'引用所选文字',selection.toString(),'chip'));
    }
  };
  updateSendControl();
  renderSessions(); renderStrip(); renderInspector();
}
function streamCotPlaceholder(){
  clearTimeout(cotPlaceholderTimer);
  const node=document.querySelector('[data-cot-placeholder]');
  if(!node){cotPlaceholderWords=0;return;}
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
function refreshRunFeed(){
  const feed=$('feed');
  const atBottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<40;
  renderFeed();
  if(atBottom)feed.scrollTop=feed.scrollHeight;
}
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
    message.streaming=false;busy=false;activeRunMessage=null;cotExpandedStep=null;stopRunClock();refreshRunFeed();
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
    message.tools.push(thought);refreshRunFeed();
    let seconds=1;
    const think=()=>{
      if(token!==runToken||!busy)return;
      if(seconds>=5){
        thought.active=false;
        const operation=operations[index];
        const tool={type:'tool',id:'tool-'+token+'-'+index,...operation,status:'running'};
        message.tools.push(tool);refreshRunFeed();
        toolTimer=setTimeout(()=>{
          if(token!==runToken||!busy)return;
          tool.status='done';refreshRunFeed();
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
  refreshRunFeed();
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
  const hasText=Boolean($('prompt').value.trim());
  const queued=busy&&hasText;
  $('send').disabled=!busy&&!hasText;
  $('send').innerHTML=icon(busy&&!queued?'stop':'send');
  $('send').setAttribute('aria-label',busy?(queued?'追加消息':'停止运行'):'发送消息');
  $('send').title=busy?(queued?'追加消息':'停止运行'):'发送消息';
}
function renderStrip() {
  const permissionLabel=permission==='full'?'完全权限':'持续审批';
  $('permission').innerHTML=icon(permission==='full'?'shieldAlert':'shield')+'<span class="permission-label">'+permissionLabel+'</span>'+icon('down');
  $('permission').setAttribute('aria-label','执行权限，'+permissionLabel);
  $('permission').title=permissionLabel;
  $('permission').classList.toggle('danger',permission==='full');
  $('modelControl').innerHTML='<span class="model-name">'+escapeHTML(model||'选择模型')+'</span>'+(effort?' <span class="mono">'+(isHome?effort.charAt(0).toUpperCase()+effort.slice(1):effort.toUpperCase())+'</span>':'')+icon('down');
  const modelLabel=model?'模型 '+model+(effort?'，思考强度 '+(typeof effortLabels==='undefined'?effort:effortLabels[effort]||effort):''):'选择模型';
  $('modelControl').setAttribute('aria-label',modelLabel);
  $('modelControl').title=modelLabel;
  contextTokens=isHome?0:(current().contextTokens??(current().demo?256000:0));
  $('context').hidden=contextTokens<=0;
  $('context').innerHTML='<span class="ring" style="--used:'+contextTokens/10000+'%"></span>';
  const stats=changedFileStats();
  $('contextStrip').innerHTML=isHome?button('workspace',icon('folder')+'<span>'+escapeHTML(homeWorkspace)+'</span>'+icon('down'),undefined,'chip'):
    (stats.count?button('file','<span>'+stats.count+' 个文件</span><span class="change-add">+'+stats.added+'</span><span class="change-del">−'+stats.removed+'</span>',stats.names[0],'context-chip change-chip'):'')+
    (current().goal?button('inspector',icon('target')+'<span>'+(current().goal.paused?'已暂停的目标':'目标进行中')+'</span>','goal','context-chip goal-chip'):'');
}

function changedFileStats(){
  const names=[];
  if(current().demo)names.push('App.py','ui.css','plan.md');
  else if(current().plan?.length)names.push('plan.md');
  for(const message of current().messages||[]){
    if(!Array.isArray(message.tools))continue;
    for(const step of message.tools)if(step.type==='tool'&&step.kind==='modify'&&step.file)names.push(step.file);
  }
  const unique=[...new Set(names)].filter(name=>files[name]);
  return {names:unique,count:unique.length,added:unique.reduce((sum,name)=>sum+files[name].plus,0),removed:unique.reduce((sum,name)=>sum+files[name].minus,0)};
}

function goalContents(){
  const goal=isHome?null:current().goal;
  if(!goal)return '<div class="panel-empty">'+icon('target')+'<strong>当前没有目标</strong>'+button('edit-goal','设定目标',undefined,'panel-empty-action')+'</div>';
  return '<section class="goal-panel"><div class="goal-panel-state"><span class="goal-state-indicator '+(goal.paused?'paused':'running')+'"></span><span>当前目标</span><strong>'+(goal.paused?'已暂停':'运行中')+'</strong></div><p class="goal-panel-text">'+escapeHTML(goal.text)+'</p><div class="goal-panel-actions">'+
    button('edit-goal',icon('edit')+'修改',undefined,'goal-edit-action')+button('pause-goal',icon(goal.paused?'play':'pause')+(goal.paused?'继续':'暂停'),undefined,'goal-pause-action')+button('stop-goal',icon('x')+'结束',undefined,'goal-remove-action')+'</div></section>';
}
function openSideDiff(name) {
  if(tab==='files'&&selectedFile===name&&!$('app').classList.contains('hide-right')){
    $('app').classList.add('hide-right');updateDrawers();return;
  }
  selectedFile=name;
  if(!openFiles.includes(name))openFiles.push(name);
  tab='files';$('app').classList.remove('hide-right');renderInspector();updateDrawers();
  const target=$('inspectorBody').querySelector('[data-file-panel="'+CSS.escape(name)+'"]');
  if(!target)return;
  $('inspectorBody').scrollTop=0;
  target.querySelector('.diff-file-title button')?.focus({preventScroll:true});
}
function renderInspector() {
  const plan=current().plan||[],goal=current().goal;
  const count=plan.filter(item=>item.done).length;
  const session=current(),agents=session.agents||[],runningAgents=agents.filter(agent=>agent.status==='running').length;
  const statusTab=tab==='agent'?'agents':tab;
  const statusLabels={
    task:plan.length?'任务 '+count+'/'+plan.length:'任务',
    goal:goal?(goal.paused?'目标已暂停':'目标进行中'):'目标',
    agents:runningAgents?'子代理 '+runningAgents+' 运行中':'子代理',
    files:changedFileStats().count?'修改 '+changedFileStats().count+' 个文件':'文件'
  };
  const statusButton=document.querySelector('.top-task');
  statusButton.dataset.value=statusTab;
  const triggerLabel=statusLabels[statusTab];
  statusButton.querySelector('.top-task-label').textContent=triggerLabel;
  statusButton.classList.toggle('is-running',busy||runningAgents>0||Boolean(goal&&!goal.paused));
  statusButton.setAttribute('aria-label','查看当前工作状态：'+triggerLabel);
  statusButton.setAttribute('aria-expanded',String(statusPreviewOpen));
  statusButton.title='查看当前工作状态';
  statusButton.hidden=isHome;
  renderStatusPreview(statusTab);
  const agent=selectedAgentRecord();
  if(tab==='agent'&&!agent)tab='agents';
  $('rightTitle').textContent='工作区';
  const tabNames=[['task','list','任务'],['goal','target','目标'],['agents','robot','子代理'],['files','file','文件']];
  $('inspectorTabs').hidden=false;
  $('inspectorTabs').setAttribute('role','tablist');
  $('inspectorTabs').setAttribute('aria-label','工作区面板');
  const tabMarkup=tabNames.map(([id,symbol,label])=>'<button type="button" class="inspector-tab" role="tab" id="panel-tab-'+id+'" data-do="inspector-tab" data-value="'+id+'" aria-controls="inspectorBody" aria-selected="'+(statusTab===id)+'" tabindex="'+(statusTab===id?'0':'-1')+'">'+icon(symbol)+'<span>'+label+'</span>'+(id==='agents'&&agents.length?'<small>'+agents.length+'</small>':'')+'</button>').join('');
  if($('inspectorTabs')._markup!==tabMarkup){$('inspectorTabs').innerHTML=tabMarkup;$('inspectorTabs')._markup=tabMarkup;}
  $('inspectorBody').setAttribute('role','tabpanel');
  $('inspectorBody').setAttribute('aria-labelledby','panel-tab-'+(statusTab==='agent'?'agents':statusTab));
  let html='';
  if(tab==='task') html=taskContents();
  if(tab==='files') {
    const stats=changedFileStats();
    const names=stats.names.includes(selectedFile)
      ? [selectedFile,...stats.names.filter(name=>name!==selectedFile)]
      : stats.names;
    html=stats.count?'<div class="files-diff-list">'+names.map(name=>renderFileDiff(name,'sidebar')).join('')+'</div>':'<div class="panel-empty">'+icon('file')+'<strong>还没有文件改动</strong><span>文件差异会在任务执行后出现在这里。</span></div>';
  }
  if(tab==='goal') html=goalContents();
  if(tab==='agents') html=agents.length?'<div class="inspector-agent-list">'+agentRows()+'</div>':'<div class="panel-empty">'+icon('robot')+'<strong>还没有子代理</strong><span>需要并行处理任务时，代理会显示在这里。</span></div>';
  if(tab==='agent') html='<div class="agent-thread"><button type="button" class="agent-back" data-do="inspector-tab" data-value="agents">'+icon('chevron')+'全部子代理</button><p class="answer">好的，我来解决。</p>'+toolTrace('agent-'+agent.id)+'<p class="quiet">'+(agent.status==='running'?'工作中':agent.status==='stopped'?'已结束':'已完成')+'</p>'+
    (agent.messages||[]).map(message=>'<div class="user-message">'+escapeHTML(message)+'</div>').join('')+'</div><form id="agentForm" '+(agent.status==='running'?'':'hidden')+' class="agent-composer"><textarea name="message" aria-label="向子代理发送消息" placeholder="输入提示…" required></textarea><div class="composer-toolbar">'+button('kill-agent','停止',undefined,'text-btn')+'<button class="send" aria-label="发送给子代理">'+icon('send')+'</button></div></form>';
  if($('inspectorBody').dataset.session!==session.id||$('inspectorBody')._markup!==html){
    $('inspectorBody').innerHTML=html;
    $('inspectorBody').dataset.session=session.id;
    $('inspectorBody')._markup=html;
  }
}
function renderStatusPreview(selected='task'){
  const panel=$('statusPreview');if(!panel)return;
  const session=current(),plan=session.plan||[],goal=session.goal,agents=session.agents||[];
  const completed=plan.filter(item=>item.done).length;
  const running=agents.filter(agent=>agent.status==='running');
  const stats=changedFileStats();
  const elapsed=busy&&runStartedAt?formatRunDuration(Date.now()-runStartedAt):'';
  const rows=[
    ['task','list','任务计划',plan.length?completed+' / '+plan.length+' 项完成':'暂无计划',plan.find(item=>!item.done)?.text||(plan.length?'所有计划项已完成':'')],
    ['goal','target','当前目标',goal?(goal.paused?'已暂停':'正在推进'):'尚未设定',goal?.text||''],
    ['agents','robot','子代理',running.length?running.length+' 个运行中':agents.length?agents.length+' 个已完成':'暂无子代理',running.map(agent=>agent.name).slice(0,2).join(' · ')||'需要并行处理时会显示在这里']
  ];
  panel.innerHTML='<div class="status-preview-head"><span class="budian" aria-hidden="true"></span><span class="status-preview-title"><strong>'+(busy?'工作中':'本轮状态')+'</strong><small>'+(busy?'正在处理当前请求':'点击状态项打开右侧工作区')+'</small></span><span class="status-preview-time">'+elapsed+'</span></div><div class="status-preview-list">'+rows.map(([id,symbol,title,value,detail])=>'<button type="button" class="status-preview-row '+(selected===id?'selected':'')+'" data-do="status-open" data-value="'+id+'"><span class="status-preview-icon">'+icon(symbol)+'</span><span class="status-preview-copy"><strong>'+title+'<small>'+escapeHTML(value)+'</small></strong><span>'+escapeHTML(detail)+'</span></span><span class="status-preview-arrow">'+icon('chevron')+'</span></button>').join('')+'</div>'+(stats.count?'<div class="status-preview-files"><span>'+icon('file')+' '+stats.count+' 个文件</span><span><b>+'+stats.added+'</b> <i>−'+stats.removed+'</i> 行</span></div>':'')+'<button type="button" class="status-preview-open" data-do="status-open" data-value="'+(selected==='agent'?'agents':selected)+'">打开右侧栏'+icon('chevron')+'</button>';
  panel.hidden=!statusPreviewOpen;
}
function closeStatusPreview(){statusPreviewOpen=false;clearTimeout(statusHoverTimer);renderStatusPreview();document.querySelector('.top-task')?.setAttribute('aria-expanded','false');}
function taskContents() {
  const session=current();
  const plan=session.plan||[];
  if(!plan.length)return '<div class="panel-empty">'+icon('list')+'<strong>当前没有 To Do 计划</strong><span>输入 /plan 描述步骤，即可建立本轮任务清单。</span>'+button('revise-plan','创建计划',undefined,'panel-empty-action')+'</div>';
  const completed=plan.filter(item=>item.done).length,total=plan.length;
  return '<section class="todo-panel"><div class="todo-summary"><strong>本轮计划</strong><span class="todo-count">'+completed+' / '+total+'</span></div><div class="todo-progress" role="progressbar" aria-label="计划完成度" aria-valuemin="0" aria-valuemax="'+total+'" aria-valuenow="'+completed+'"><span style="width:'+Math.round(completed/total*100)+'%"></span></div><div class="checklist">'+plan.map((item,index)=>'<label><input type="checkbox" data-task="'+index+'" '+(item.done?'checked':'')+'><span>'+escapeHTML(item.text)+'</span></label>').join('')+'</div><div class="todo-plan-link">'+button('file',icon('file')+'<span>打开 plan.md</span>'+icon('chevron'),'plan.md','panel-row')+'</div></section>';
}

function fileRow(name) { const f=files[name];return button('file',icon('file')+'<span class="panel-name">'+escapeHTML(name)+'</span><span class="diff-count"><span class="add">+'+f.plus+'</span><span class="del">−'+f.minus+'</span></span>',name,'panel-row'); }
function agentRows() {
  return agentLaunches(current().agents||[]);
}
function openInspector(which) {
  tab=which||tab;
  if(mobileSidebar.matches)$('app').classList.add('hide-left');
  $('app').classList.remove('hide-right');
  renderInspector();
  updateDrawers();
  if(overlayInspector.matches)document.querySelector('[data-do="close-inspector"]').focus({preventScroll:true});
}
function positionMenu() {
  const pop=$('popover');
  if(pop.hidden||!menuAnchor)return;
  const rect=menuAnchor.getBoundingClientRect();
  const viewport=window.visualViewport;
  const left=(viewport?.offsetLeft||0)+8;
  const top=(viewport?.offsetTop||0)+8;
  const right=left+(viewport?.width||innerWidth)-16;
  const bottom=top+(viewport?.height||innerHeight)-16;
  if(!menuAnchor.isConnected||rect.bottom<=top||rect.top>=bottom){
    closeMenu();
    return;
  }

  const above=rect.top-top-6, below=bottom-rect.bottom-6;
  const naturalHeight=pop.scrollHeight+pop.offsetHeight-pop.clientHeight;
  const preferAbove=Boolean(menuAnchor.closest('.composer-area, .side-footer'));
  const placeAbove=preferAbove ? above>=naturalHeight || (below<naturalHeight && above>below)
                               : below<naturalHeight && above>below;
  pop.style.maxHeight=Math.max(0,placeAbove?above:below)+'px';
  const alignLeft=menuAnchor.id==='permission'||menuAnchor.dataset.do==='workspace';
  const x=alignLeft?rect.left:rect.right-pop.offsetWidth;
  pop.style.left=Math.max(left,Math.min(x,right-pop.offsetWidth))+'px';
  pop.style.top=Math.max(top,placeAbove?rect.top-6-pop.offsetHeight:rect.bottom+6)+'px';
}
window.addEventListener('resize',positionMenu);
window.visualViewport?.addEventListener('resize',positionMenu);
document.addEventListener('scroll',event=>{
  if(menuAnchor&&!$('popover').contains(event.target))positionMenu();
},true);

function menu(anchor, html) {
  document.querySelectorAll('.popover-exit').forEach(node=>node.remove());
  const pop=$('popover');
  if(menuAnchor&&menuAnchor!==anchor)menuAnchor.setAttribute('aria-expanded','false');
  menuAnchor=anchor;
  anchor.setAttribute('aria-controls','popover');
  anchor.setAttribute('aria-expanded','true');
  (anchor.closest('dialog')||document.body).append(pop);
  pop.classList.toggle('model-popover',html.includes('class="model-picker'));
  pop.classList.toggle('context-popover',anchor.id==='context');
  pop.classList.toggle('permission-popover',anchor.id==='permission');
  pop.classList.toggle('workspace-popover',anchor.dataset.do==='workspace');
  pop.classList.toggle('language-popover',anchor.dataset.do==='language-menu');
  pop.classList.toggle('session-popover',anchor.dataset.do==='session-menu');
  pop.style.maxHeight='';
  pop.innerHTML=html;
  pop.hidden=false;
  positionMenu();
  if(!pop.classList.contains('model-popover')){
    const option=pop.querySelector('[aria-pressed="true"],button:not(:disabled)');
    option?.focus({preventScroll:true});
  }
}
function openMenu(kind,anchor) {
  if(kind==='permission') menu(anchor,'<div class="permission-menu" role="group" aria-label="执行权限">'+[['ask','shield','持续审批','执行需要授权的操作前，先向你请求确认'],['full','shieldAlert','完全权限','允许代理执行工具并联网，无需逐次确认']].map(([value,symbol,title,description])=>'<button type="button" aria-label="'+title+'，'+description+'" class="permission-option '+(value==='full'?'permission-full':'')+'" data-do="permission" data-value="'+value+'" aria-pressed="'+(permission===value)+'">'+icon(symbol)+'<span class="permission-copy"><strong>'+title+'</strong><small>'+description+'</small></span>'+(permission===value?icon('check'):'')+'</button>').join('')+'</div>');
  if(kind==='model') openModelPicker(anchor);
  if(kind==='context'&&contextTokens>0) menu(anchor,'<div class="metric-box"><strong>上下文详情</strong><dl><dt>已使用</dt><dd>'+Math.round(contextTokens/1000)+'K / 1M · '+(contextTokens/10000).toFixed(1)+'%</dd></dl><div class="progress-bar" role="progressbar" aria-label="上下文已使用" aria-valuemin="0" aria-valuemax="100" aria-valuenow="'+(contextTokens/10000)+'"><span style="width:'+contextTokens/10000+'%"></span></div></div>');
}
function goalDialog(proposedGoal=isHome?'':current().goal?.text||'') {
  dialog(!isHome&&current().goal?'修改目标':'设定目标','<form id="goalForm" class="goal-edit-dialog"><label for="goalText">调整目标内容</label><textarea id="goalText" name="goal" required rows="8">'+escapeHTML(proposedGoal)+'</textarea><div class="goal-edit-foot"><span>发送后会作为新的目标修正消息进入当前对话。</span><button class="goal-send" type="submit">发送 '+icon('send')+'</button></div></form>',true);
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
  const options=item.options.map((text,index)=>'<label class="question-choice"><input type="radio" name="answer" value="'+index+'" '+((saved.answer??'0')===String(index)?'checked':'')+'><span class="choice-letter">'+String.fromCharCode(65+index)+'</span><span>'+escapeHTML(text)+'</span></label>').join('');
  $('interaction').innerHTML='<form id="questionForm" class="interaction question-card" aria-labelledby="questionTitle">'+
    '<div class="question-head"><h3 id="questionTitle" tabindex="-1">'+escapeHTML(item.title)+'</h3><div class="question-nav"><button type="button" data-do="previous-question" class="question-prev" aria-label="上一题" '+(questionIndex?'':'disabled')+'>‹</button><span>'+(questionIndex+1)+' / '+questionItems.length+'</span></div></div>'+
    '<div class="choice-list">'+options+'</div><div class="question-custom-area"><button type="button" data-do="question-custom" class="question-custom-toggle" aria-controls="customAnswer" aria-expanded="'+customOpen+'">'+icon('edit')+'补充说明</button>'+
    '<textarea id="customAnswer" name="custom" aria-label="补充说明" placeholder="输入补充说明…" '+(customOpen?'':'hidden')+'>'+escapeHTML(saved.custom||'')+'</textarea></div>'+
    '<div class="question-actions">'+button('skip-question','跳过',undefined,'question-skip')+'<button class="question-next">'+(questionIndex===questionItems.length-1?'提交':'下一题')+'</button></div></form>';
  $('questionTitle').focus({preventScroll:true});
}
function saveQuestionAnswer(){
  const data=new FormData($('questionForm'));
  questionAnswers[questionIndex]={answer:data.get('answer'),custom:String(data.get('custom')||'').trim(),customMode:!$('customAnswer').hidden};
}
function advanceQuestion(){
  if(++questionIndex<questionItems.length){question();return;}
  const answers=questionAnswers.flatMap((answer,index)=>{
    if(answer.skipped)return [];
    const item=questionItems[index];
    const note=answer.customMode&&answer.custom?'（'+answer.custom+'）':'';
    return [item.title+' '+item.options[Number(answer.answer)]+note];
  });
  if(answers.length)current().messages.push({role:'user',text:answers.join('\n')});
  $('interaction').replaceChildren();questionIndex=0;questionAnswers=[];
  renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
  $('prompt').focus();toast(answers.length?'已提交':'已跳过');
}

function renderSettings() {
  const p=getSettingsProvider();
  let body='';
  if(settingsTab==='基础') body=renderBasicSettings();
  if(settingsTab==='Agents') body=renderAgentSettings();
  if(settingsTab==='关于') body=renderAboutSettings();
  if(settingsTab==='模型') body='<h3>供应商与模型</h3><div class="provider-workspace">'+compactProviderControls(p.id)+'<aside class="provider-sidebar"><div class="provider-list-heading">供应商</div>'+providers.map((provider,index)=>'<div class="provider-list-row '+(provider.id===p.id?'active':'')+'">'+button('settings-provider','<span class="provider-avatar">'+(provider.id==='deepseek'?'<img src="assets/dsh.svg" alt="">':provider.id==='opencode'||provider.preset==='opencode-go'?'<img src="assets/opencode.svg" alt="">':escapeHTML(provider.name.slice(0,1)))+'</span><span class="provider-list-name">'+escapeHTML(provider.name)+'</span>'+(provider.disabled?'<small>已关闭</small>':''),index,'provider-switch')+button('provider-row-menu',icon('more'),index,'provider-more')+'</div>').join('')+button('add-provider',icon('plus')+'添加供应商',undefined,'provider-add')+'</aside><div class="provider-editor">'+
    '<form id="providerForm"><div class="field-pair"><label class="field">供应商名称<input name="name" required value="'+escapeHTML(p.name)+'"></label><label class="field">协议<select name="protocol"><option>按模型自动</option><option>OpenAI Chat</option><option>OpenAI Responses</option><option>Anthropic Messages</option></select></label></div><label class="field">Base URL<input name="url" type="url" value="'+escapeHTML(p.url)+'" placeholder="https://api.example.com"></label><label class="field">API Key<div class="secret-row"><input type="password" name="key" autocomplete="off" value="'+escapeHTML(p.key||'')+'" placeholder="输入 API Key">'+button('show-key',icon('eye'),undefined,'icon-btn')+'</div></label><div class="panel-title">模型 · '+p.models.length+'/5</div>'+p.models.map((m,i)=>'<div class="model-settings-row"><strong>'+escapeHTML(m)+'</strong>'+button('edit-model','设置',i,'secondary')+button('delete-model',icon('x'),i,'icon-btn')+'</div>').join('')+button('add-model',icon('plus')+'添加模型',undefined,'text-btn')+'<div class="actions">'+button('close-settings','取消',undefined,'secondary')+'<button class="primary">保存</button></div></form></div></div>';
  mountSettingsPage('<div class="settings-layout"><nav class="settings-nav" aria-label="设置分类">'+['基础','模型','Agents','关于'].map(s=>button('settings-tab',s,s,s===settingsTab?'selected':'')).join('')+'</nav><div class="settings-content">'+body+'</div></div>');
  if($('providerForm')) {
    $('providerForm').elements.protocol.value=p.protocol;
    document.querySelectorAll('.provider-more').forEach((button,index)=>{
      button.setAttribute('aria-label',providers[index].name+' 操作');
    });
    document.querySelectorAll('[data-do="delete-model"]').forEach((button,index)=>{
      button.setAttribute('aria-label','移除模型 '+p.models[index]);
    });
    document.querySelector('[data-do="show-key"]').setAttribute('aria-label','显示 API Key');
  }
}
function effortChip(name) {
  const label=escapeHTML(name);
  return '<span class="effort" draggable="true" data-effort="'+label+'"><span class="effort-name" title="'+label+'">'+label+'</span>'+
    '<button type="button" data-do="delete-effort" data-value="'+label+'" aria-label="移除思考等级 '+label+'">'+icon('x')+'</button></span>';
}
function modelDialog(index) {
  stashProviderForm();
  const provider=getSettingsProvider();
  if(index===-1&&provider.models.length>=5){toast('每个供应商最多配置 5 个模型');return;}
  const name=index===-1?'':provider.models[index];
  const p=settingsModelConfig(name);
  editingEfforts=[...p.efforts];
  dialog(index===-1?'添加模型':'模型设置','<form id="modelForm" class="dialog-content" data-index="'+index+'"><label class="field">模型名称<input name="name" required value="'+escapeHTML(name)+'"></label><label class="field">上下文窗口<input name="context" type="number" min="1" required value="'+p.context+'"></label><div class="checks"><label><input name="image" type="checkbox" '+(p.image?'checked':'')+'>图片理解</label><label><input name="search" type="checkbox" '+(p.search?'checked':'')+'>原生搜索</label></div><details class="model-advanced"><summary>高级配置'+icon('down')+'</summary><p class="quiet" style="margin:8px 0">思考等级可拖动排序，点击 × 删除。</p><div id="efforts" class="efforts">' +editingEfforts.map(effortChip).join('')+'</div><div class="effort-row"><input class="field-control" id="newEffort" aria-label="自定义思考等级" placeholder="自定义等级">'+button('add-effort','添加',undefined,'secondary')+'</div></details><div class="actions">'+button('settings','取消',undefined,'secondary')+'<button class="primary">保存模型</button></div></form>');
}
function showStartupLoading(onReady) {
  if(!$('settingsPage').hidden)closeSettingsPage();
  $('onboarding').hidden=false;
  $('app').inert=true;
  onboardingStep='loading';
  $('onboardingContent').innerHTML='<div class="startup-loading"><span class="budian startup-mascot" aria-hidden="true"></span><div class="startup-name">BUDIAN HARNESS</div><div class="startup-status" role="status"><span class="spinner" aria-hidden="true"></span><span>loading</span></div></div>';
  // OpenCode: keep the startup loading screen fixed at 1.5s for the launch ritual.
  setTimeout(onReady,1500);
}
function showOnboardingWelcome() {
  onboardingStep='welcome';
  $('onboardingContent').innerHTML='<span class="budian hero-mark" aria-hidden="true"></span><h2 class="typed">Hi! I’m Budian.</h2><div class="agreement"><label><input type="checkbox" id="agreement">我已阅读并同意</label><button type="button" data-do="about-agreement">《用户协议》</button></div>'+button('start','开始使用',undefined,'secondary');
  document.querySelector('[data-do="start"]').disabled=true;
  $('agreement').focus({preventScroll:true});
}
function startOnboarding() { showStartupLoading(showOnboardingWelcome); }
function startApplication() {
  let needsOnboarding=true;
  try { needsOnboarding=localStorage.getItem('budian-onboarded')!=='true'; } catch {}
  showStartupLoading(()=>{
    if(needsOnboarding)showOnboardingWelcome();
    else {
      $('onboarding').hidden=true;$('app').inert=false;onboardingStep='';
      if(location.hash==='#settings')renderSettings();
    }
  });
}
function send(queued) {
  if(busy&&$('prompt').value.trim()){queue.push({text:$('prompt').value.trim(),refs});refs=[];renderReferences();setPrompt('');$('suggestions').hidden=true;renderQueue();return;}
  if(busy) { stopMockRun();$('interaction').innerHTML='';renderFeed();toast('已停止运行，输入框中的草稿已保留');return; }
  const text=queued?.text??$('prompt').value.trim();if(!text)return;
  $('suggestions').hidden=true;
  if(/^\/goal(?:\s|$)/.test(text)) { const proposed=text.slice(5).trim();if(!queued)setPrompt('');if(proposed)goalDialog(proposed);else openInspector('goal');return; }
  if(/^\/plan(?:\s|$)/.test(text)) {
    if(isHome){newSession(true);isHome=false;}
    const description=text.slice(5).trim()||'补充实施计划';
    (current().plan??=[]).push({text:description,done:false});
    selectedFile='plan.md';
    if(!openFiles.includes('plan.md'))openFiles.push('plan.md');
    renderFeed();
    $('interaction').innerHTML='<div class="interaction"><h3><button type="button" class="inline-file" data-do="file" data-value="plan.md">plan.md</button></h3><p>计划已写入，等待批准。</p><div class="actions">'+button('revise-plan','修改计划',undefined,'secondary')+button('approve-plan','批准并执行',undefined,'primary')+'</div></div>';
    if(!queued)setPrompt('');
    return;
  }
  if(/^\/(压缩|compact)(?:\s|$)/.test(text)) { if(!queued)setPrompt('');compressContext();return; }
  if(isHome) newSession(true);
  if(current().name==='新建对话')current().name=text.slice(0,18);
  const sentRefs=queued?.refs??refs;
  current().messages.push({role:'user',text:text+(sentRefs.length?'\n'+sentRefs.map(r=>'@'+r).join(' '):'')});
  if(!queued){refs=[];renderReferences();}
  isHome=false;busy=true;startRunClock();if(!queued)setPrompt('');renderFeed();$('feed').scrollTop=$('feed').scrollHeight;
  const session=current();
  pendingRun=()=>runMockToolSequence(session,text);
  if(permission==='ask')document.dispatchEvent(new CustomEvent('approval-demo'));
  else {const start=pendingRun;pendingRun=null;start();}
}
document.addEventListener('click', event=>{
  const traceSummary=event.target.closest('summary[data-trace-key]');
  if(traceSummary)traceDisclosure.set(traceSummary.dataset.traceKey,!traceSummary.parentElement.open);
  const el=event.target.closest('[data-do]');
  if(!event.target.closest('.top-actions'))closeStatusPreview();
  if(!event.target.closest('#suggestions')&&!event.target.closest('[data-do=attach]')&&!event.target.closest('#prompt')){$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');}
  if(!el) { if(!event.target.closest('#popover'))closeMenu();return; }
  const action=el.dataset.do,value=el.dataset.value;
  if(el===menuAnchor){closeMenu();return;}
  if(action==='file'&&el.closest('.tool-detail summary'))event.preventDefault();
  if(typeof handleModelPickerAction==='function'&&handleModelPickerAction(action,value,el))return;
  if(typeof handleSettingsPageAction==='function'&&handleSettingsPageAction(action,value,el))return;
  if(action!=='menu'&&action!=='session-menu') closeMenu();
  switch(action) {
    case 'revise-plan': setPrompt('/plan ');$('prompt').focus();break;
    case 'approve-plan':$('interaction').innerHTML='';$('prompt').value='按 plan.md 执行';send();break;
    case 'setup-provider': showApiSetup();break;
    case 'provider-menu': menu(el,providers.map((provider,index)=>provider.disabled?'':button('pick-provider',escapeHTML(provider.name),index)).join(''));break;
    case 'pick-provider': providerIndex=Number(value);openMenu('model',$('modelControl'));break;
    case 'jump': if(matchMedia('(hover: none)').matches&&!el.classList.contains('preview-open')){document.querySelectorAll('.jump-mark.preview-open').forEach(mark=>{mark.classList.remove('preview-open');mark.setAttribute('aria-expanded','false');});el.classList.add('preview-open');el.setAttribute('aria-expanded','true');}else{el.classList.remove('preview-open');el.setAttribute('aria-expanded','false');$(value)?.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth'});}break;
    case 'toggle-cot': cotExpandedStep=cotExpandedStep===value?null:value;renderFeed();break;
    case 'skip-question': questionAnswers[questionIndex]={skipped:true};advanceQuestion();break;
    case 'previous-question': saveQuestionAnswer();questionIndex=Math.max(0,questionIndex-1);question();break;
    case 'question-custom': {
      const input=$('customAnswer');input.hidden=!input.hidden;
      el.setAttribute('aria-expanded',String(!input.hidden));
      if(!input.hidden)input.focus();
      break;
    }
    case 'edit-queue': {
      if($('prompt').value.trim()||refs.length){toast('请先处理输入框中的草稿');break;}
      const entry=queue.splice(Number(value),1)[0];
      refs=entry.refs;setPrompt(entry.text);renderReferences();renderQueue();$('prompt').focus();break;
    }
    case 'remove-queue': queue.splice(Number(value),1);renderQueue();break;
    case 'home': openConversation(null);break;
    case 'new': openConversation(null,true);break;
    case 'session': openConversation(value);break;
    case 'sidebar': {
      const closing=$('app').classList.toggle('hide-left');
      if(!mobileSidebar.matches)desktopSidebarClosed=closing;
      if(mobileSidebar.matches&&!closing)$('app').classList.add('hide-right');
      updateDrawers();
      if(mobileSidebar.matches)(closing?document.querySelector('.reveal-left'):document.querySelector('.brand-row button')).focus({preventScroll:true});
      break;
    }
    case 'close-inspector': $('app').classList.add('hide-right');updateDrawers();$('prompt').focus({preventScroll:true});break;
    case 'close-drawers': {
      const closingSidebar=mobileSidebar.matches&&!$('app').classList.contains('hide-left');
      $('app').classList.add('hide-right');
      if(mobileSidebar.matches)$('app').classList.add('hide-left');
      updateDrawers();
      (closingSidebar?document.querySelector('.reveal-left'):$('prompt')).focus({preventScroll:true});
      break;
    }
    case 'status-preview': statusPreviewOpen=event.pointerType==='touch'?!statusPreviewOpen:true;renderStatusPreview(tab);el.setAttribute('aria-expanded',String(statusPreviewOpen));break;
    case 'status-open': closeStatusPreview();openInspector(value||tab);break;
    case 'inspector': openInspector(value||tab);break;
    case 'inspector-tab': tab=value;renderInspector();$('panel-tab-'+value).focus({preventScroll:true});break;
    case 'file': openSideDiff(value);break;
    case 'open-side-diff': openSideDiff(value);break;
    case 'close-file': openFiles=openFiles.filter(f=>f!==value);if(!openFiles.length)openFiles=['App.py'];selectedFile=openFiles.at(-1);renderInspector();break;
    case 'agent': selectedAgent=value;if(selectedAgentRecord())openInspector('agent');break;
    case 'kill-agent': if(selectedAgentRecord())selectedAgentRecord().status='stopped';renderFeed();$('app').classList.add('hide-right');updateDrawers();toast('子代理已停止 · 主代理已收到通知');break;
    case 'menu': openMenu(value,el);break;
    case 'permission': permission=value;renderStrip();toast(value==='full'?'已切换为完全权限':'已切换为持续审批');break;
    case 'model': { const [p,m]=value.split('|');model=m;providerIndex=Math.max(0,providers.findIndex(v=>v.name===p));efforts=[...configFor(m).efforts];if(!efforts.includes(effort))effort=efforts.at(-1);renderStrip();break; }
    case 'effort': effort=value;renderStrip();break;
    case 'compress': compressContext();break;
    case 'goal': openInspector('goal');break;
    case 'edit-goal': goalDialog();$('goalForm')?.elements.goal.focus();break;
    case 'pause-goal': if(current().goal)current().goal.paused=!current().goal.paused;renderStrip();renderInspector();break;
    case 'stop-goal': delete current().goal;renderStrip();renderInspector();break;
    case 'attach': {const panel=$('suggestions');if(!panel.hidden&&panel.dataset.mode==='plus'){panel.hidden=true;el.setAttribute('aria-expanded','false');}else{renderReferenceSuggestions('',false);panel.dataset.mode='plus';panel.hidden=false;el.setAttribute('aria-expanded','true');positionComposerSuggestions();}break;}
    case 'attach-local': $('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('attachment').click();break;
    case 'quote': refs.push(value);renderReferences();$('prompt').focus();break;
    case 'remove-ref': refs.splice(Number(value),1);renderReferences();break;
    case 'workspace': {
      const rows=workspaceNames.map(name=>'<button type="button" class="workspace-option" data-do="pick-workspace" data-value="'+escapeHTML(name)+'" title="'+escapeHTML(name)+'">'+icon('folder')+'<span>'+escapeHTML(name)+'</span>'+(name===homeWorkspace?icon('check'):'')+'</button>').join('');
      menu(el,'<div class="workspace-menu"><div class="workspace-menu-title">工作区</div>'+rows+button('choose-folder',icon('plus')+'<span>添加工作区</span>',undefined,'workspace-add')+'</div>');break;
    }
    case 'pick-workspace': homeWorkspace=value;renderStrip();break;
    case 'choose-folder': chooseWorkspaceFolder();break;
    case 'session-menu': menu(el,'<div class="popup-title">会话操作</div>'+button('rename-session','重命名',value)+button('pin-session',sessions.find(session=>session.id===value).pin?'取消置顶':'置顶',value)+button('archive-session','归档',value));break;
    case 'rename-session': dialog('重命名会话','<form id="renameForm" class="dialog-content" data-id="'+value+'"><label class="field">会话名称<input name="name" required value="'+escapeHTML(sessions.find(s=>s.id===value).name)+'"></label><div class="actions"><button class="primary">保存</button></div></form>');break;
    case 'pin-session': sessions.find(s=>s.id===value).pin=!sessions.find(s=>s.id===value).pin;renderSessions();break;
    case 'archive-session': {
      if(value===active&&busy){toast('请先停止当前运行，再归档会话');break;}
      sessions.find(session=>session.id===value).archived=true;
      if(value===active&&!isHome)openConversation(null);
      composerDrafts.delete(value);
      renderSessions();toast('会话已归档');break;
    }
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
    case 'show-key': { const input=el.previousElementSibling;input.type=input.type==='password'?'text':'password';el.setAttribute('aria-label',input.type==='password'?'显示 API Key':'隐藏 API Key');break; }
    case 'add-effort': {
      const input=$('newEffort');
      const name=input.value.trim();
      if(!name){input.focus();break;}
      if(editingEfforts.includes(name)){toast('这个思考等级已存在');input.focus();break;}
      editingEfforts.push(name);
      $('efforts').insertAdjacentHTML('beforeend',effortChip(name));
      input.value='';input.focus();
      break;
    }
    case 'delete-effort': {
      if(editingEfforts.length===1){toast('请至少保留一个思考等级');break;}
      editingEfforts=editingEfforts.filter(e=>e!==value);
      el.parentElement.remove();
      if(event.detail===0)$('newEffort').focus({preventScroll:true});
      break;
    }
    case 'close-dialog': closeDialog();break;
    case 'remote': dialog('远程控制 · 实验性','<div class="dialog-content"><p class="quiet">此功能开发中。</p><div class="actions">'+button('close-dialog','知道了',undefined,'primary')+'</div></div>');break;
    case 'question': questionIndex=0;questionAnswers=[];question();break;
    case 'approval': $('interaction').innerHTML='<div class="interaction"><h3>允许执行 Shell？</h3><p>python3 check_layout.py · 检查工作区布局</p><div class="actions">'+button('reject-tool','拒绝',undefined,'secondary')+button('approve-tool','允许本次',undefined,'primary')+'</div></div>';break;
    case 'approve-tool': $('interaction').innerHTML='';if(pendingRun){const finish=pendingRun;pendingRun=null;finish();}toast('工具已获准');break;
    case 'reject-tool': $('interaction').innerHTML='';stopMockRun();renderFeed();toast('工具请求已拒绝');break;
    case 'answer': {const answer=document.querySelector('input[name="answer"]:checked');if(answer?.value==='1')document.documentElement.dataset.theme='dark';$('interaction').innerHTML='';toast('已提交选择，代理继续工作');break;}
    case 'slash': {const text=$('prompt').value;const remainder=text.startsWith('/')?text.replace(/^\/[^\s]*(?:\s+|$)/,''):text;setPrompt(value+' '+remainder);$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('prompt').focus();if(value==='/goal')goalDialog();break;}
    case 'reference': refs.push(value);renderReferences();if($('suggestions').dataset.mode==='mention')setPrompt($('prompt').value.replace(/@[^\s]*$/,''));$('suggestions').hidden=true;document.querySelector('[data-do=attach]').setAttribute('aria-expanded','false');$('prompt').focus();break;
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
  $('references').innerHTML=refs.map((name,index)=>'<span class="chip">'+icon('file')+'<span class="reference-name" title="'+escapeHTML(name)+'">'+escapeHTML(name)+'</span><button type="button" data-do="remove-ref" data-value="'+index+'" aria-label="移除引用 '+escapeHTML(name)+'">'+icon('x')+'</button></span>').join('');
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
    case 'goalForm': {const nextGoal=String(data.get('goal')||'').trim();if(!nextGoal){$('goalText')?.focus();break;}if(isHome){newSession(true);isHome=false;}current().goal={text:nextGoal,paused:false};closeDialog();renderStrip();renderInspector();$('prompt').value='请按这个新目标继续：\n'+nextGoal;send();break;}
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
  if(el.dataset.task!==undefined){current().plan[Number(el.dataset.task)].done=el.checked;renderInspector();$('inspectorBody').querySelector('[data-task="'+el.dataset.task+'"]')?.focus({preventScroll:true});}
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
function positionComposerSuggestions() {
  const suggestions=$('suggestions');
  if(suggestions.hidden)return;
  const viewport=window.visualViewport;
  const stage=$('stage').getBoundingClientRect();
  const composer=$('composer').getBoundingClientRect();
  const top=Math.max(stage.top,viewport?.offsetTop||0);
  const bottom=Math.min(stage.bottom,(viewport?.offsetTop||0)+(viewport?.height||innerHeight));
  const above=composer.top-top-8;
  const below=bottom-composer.bottom-8;
  const height=suggestions.scrollHeight+2;
  const showBelow=above<height&&below>above;
  suggestions.classList.toggle('suggestions-below',showBelow);
  suggestions.style.setProperty('--suggestion-room',Math.max(0,showBelow?below:above)+'px');
}
window.addEventListener('resize',positionComposerSuggestions);
window.visualViewport?.addEventListener('resize',positionComposerSuggestions);
$('stage').addEventListener('scroll',positionComposerSuggestions);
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
  sizePrompt();
  positionComposerSuggestions();
});
$('suggestions').addEventListener('keydown',event=>{
  const options=Array.from($('suggestions').querySelectorAll('button'));
  const index=options.indexOf(event.target);
  if(index<0)return;
  if(event.key==='Escape'){
    $('suggestions').hidden=true;
    document.querySelector('[data-do="attach"]').setAttribute('aria-expanded','false');
    $('prompt').focus();
  }else if(event.key==='ArrowUp'||event.key==='ArrowDown'){
    event.preventDefault();
    options[(index+(event.key==='ArrowUp'?-1:1)+options.length)%options.length].focus();
  }
});
$('prompt').addEventListener('keydown',event=>{
  if(!event.isComposing&&!$('suggestions').hidden&&['ArrowDown','ArrowUp'].includes(event.key)){
    const options=$('suggestions').querySelectorAll('button');
    if(options.length){
      event.preventDefault();
      options[event.key==='ArrowDown'?0:options.length-1].focus();
      return;
    }
  }
  if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();if($('prompt').value.trim())send();}
  if(event.key==='Escape')$('suggestions').hidden=true;
});
document.addEventListener('keydown',event=>{
  if(event.target.id==='newEffort'&&event.key==='Enter'&&!event.isComposing){
    event.preventDefault();
    $('modelForm').querySelector('[data-do="add-effort"]').click();
    return;
  }
  if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'&&$('settingsPage').hidden&&$('onboarding').hidden&&!$('dialog').open){event.preventDefault();document.querySelector('[data-do="new"]').click();}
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
    if(!$('scrim').hidden && $('popover').hidden && !$('dialog').open && $('settingsPage').hidden && $('onboarding').hidden)$('scrim').click();
    closeStatusPreview();
    if(menuAnchor){event.preventDefault();closeMenu();}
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
  event.preventDefault();const to=editingEfforts.indexOf(target.dataset.effort);editingEfforts.splice(editingEfforts.indexOf(draggedEffort),1);editingEfforts.splice(to,0,draggedEffort);
  const nodes=Array.from($('efforts').children);editingEfforts.forEach(e=>$('efforts').append(nodes.find(n=>n.dataset.effort===e)));
});
for(const [id,property,min,max,reverse] of [['leftGrip','--left',180,360,false],['rightGrip','--right',260,500,true]]) {
  $(id).addEventListener('pointerdown',event=>{
    event.preventDefault();$(id).setPointerCapture(event.pointerId);
    const start=event.clientX,width=$(id).parentElement.getBoundingClientRect().width;
    const move=e=>$('app').style.setProperty(property,Math.max(min,Math.min(max,width+(e.clientX-start)*(reverse?-1:1)))+'px');
    $(id).addEventListener('pointermove',move);
    $(id).addEventListener('lostpointercapture',()=>$(id).removeEventListener('pointermove',move),{once:true});
  });
}
$('app').classList.add('hide-right');
let desktopSidebarClosed=false;
$('app').classList.toggle('hide-left',mobileSidebar.matches);
mobileSidebar.addEventListener('change',()=>{
  $('app').classList.toggle('hide-left',mobileSidebar.matches||desktopSidebarClosed);
  updateDrawers();
});
overlayInspector.addEventListener('change',()=>{
  if(overlayInspector.matches)$('app').classList.add('hide-right');
  updateDrawers();
});
icons();renderFeed();updateDrawers();
document.documentElement.dataset.motionReady="true";

startApplication();
