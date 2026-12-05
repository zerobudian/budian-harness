"use strict";

let settingsDraft=null;
let settingsSelectedProviderId=null;
let settingsReturnFocus=null;
let settingsBusy=false;
let modelEditLevels=[];
let draggedSettingLevel=null;
let tokenUsage={state:'unavailable'};
const providerPresetDefinitions={
  deepseek:{name:'DeepSeek',base_url:'https://api.deepseek.com',models:['deepseek-flash'],keyUrl:'https://platform.deepseek.com/api_keys'},
  'opencode-go':{name:'OpenCode Go',base_url:'https://opencode.ai/inference/go',models:[...openCodeGoPresetModels],keyUrl:'https://opencode.ai/go'},
  custom:{name:'',base_url:'',models:[]}
};
const settingsProtocols={'openai-chat':'OpenAI Chat','openai-responses':'OpenAI Responses','anthropic-messages':'Anthropic Messages'};

function openProviderPresetMenu(anchor){
  menu(anchor,'<div class="provider-preset-menu"><div class="preset-caption">添加供应商</div>'+[['deepseek','DeepSeek','预设'],['opencode-go','OpenCode Go','预设'],['custom','自定义供应商','']].map(([id,name,tag])=>button('choose-preset','<span>'+name+'</span><small>'+tag+'</small>',id,'preset-option')).join('')+'</div>');
}
function beginProviderPreset(kind){
  if(!Object.hasOwn(providerPresetDefinitions,kind)||!providerData.configured||settingsBusy)return;
  const preset=providerPresetDefinitions[kind],id='provider-'+crypto.randomUUID();
  settingsSelectedProviderId=id;
  settingsDraft={id,preset:kind,name:preset.name,base_url:preset.base_url,protocol:'openai-chat',enabled:true,
    models:preset.models.map(id=>({id,name:id,...presetModelCapability(kind,id)}))};
  closeMenu();renderSettings();
  $('providerForm').elements[kind==='custom'?'name':'key'].focus();
}

function selectSettingsProvider(id){
  const provider=providerData.configured?.find(p=>p.id===id);
  settingsSelectedProviderId=provider?.id||null;
  settingsDraft=provider?{
    id:provider.id,name:provider.name,base_url:provider.base_url,protocol:provider.protocol,
    enabled:provider.enabled!==false,api_key_configured:provider.api_key_configured===true,
    models:provider.models.map(m=>({...m,efforts:modelEffortLevels(m)}))
  }:null;
}

function stashProviderForm() {
  const form=$('providerForm');
  if(!form||!settingsDraft)return;
  for(const name of ['name','base_url','protocol'])settingsDraft[name]=form.elements[name].value;
}

function formatContextWindow(value) {
  const v=Number(value);
  if(!Number.isFinite(v)||v<=0)return '';
  if(v>=1_000_000){const m=v/1_000_000;return (Number.isInteger(m)?m.toFixed(0):m.toFixed(1))+'M';}
  if(v>=1_000)return Math.round(v/1_000)+'K';
  return String(v);
}

function tokenUsageText() {
  if(tokenUsage.state==='loading')return '正在读取…';
  if(tokenUsage.state!=='ready')return '不可用';
  if(!tokenUsage.counted_steps)return '暂无可统计记录';
  return tokenUsage.total_tokens.toLocaleString('zh-CN')+' Tokens';
}

async function refreshTokenUsage() {
  tokenUsage={state:'loading'};
  try{
    const result=await providerApi('/api/settings/token-usage');
    const {total_tokens,counted_steps}=result.data||{};
    if(!result.ok||![total_tokens,counted_steps].every(n=>Number.isSafeInteger(n)&&n>=0)||(!counted_steps&&total_tokens)){
      tokenUsage={state:'unavailable'};
    }else tokenUsage={state:'ready',total_tokens,counted_steps};
  }catch{tokenUsage={state:'unavailable'};}
  if($('settingsTokenUsage'))$('settingsTokenUsage').textContent=tokenUsageText();
}

function renderModelSettings(){
  const intro='<h3>供应商与模型</h3><section class="settings-usage"><span>共消耗 Tokens</span><strong id="settingsTokenUsage" aria-live="polite">'+tokenUsageText()+'</strong><small>仅统计本地保留、具备用量数据的模型步骤；不含模拟运行，也不是供应商额度。</small></section>';
  if(providerData.request||providerData.mode==='loading')return intro+'<p class="quiet" role="status">正在读取后端配置…</p>';
  if(providerData.mode==='preview')return intro+'<p class="quiet">静态预览不连接供应商，也不会接收或保存 API Key。</p>';
  if(!providerData.configured)return intro+'<p class="quiet" role="status">无法读取后端供应商配置。</p>'+button('settings-retry-providers','重新读取',undefined,'secondary');
  if(!settingsSelectedProviderId)selectSettingsProvider(providerData.configured[0]?.id);
  const draft=settingsDraft;
  const rows=providerData.configured.map(p=>({id:p.id,name:p.name,base_url:p.base_url,enabled:p.enabled}));
  if(draft&&!rows.some(p=>p.id===draft.id))rows.push({...draft,name:draft.name||'新供应商'});
  const isRouter=providerData.mode==='router';
  const status=isRouter?'当前后端使用此处的供应商配置。保存并不验证供应商连通性；部分运行设置可能需重启后端。':
    '当前使用'+providerModes[providerData.mode]+'模式。此处保存的供应商及 Key 仅在以 router 模式启动时参与路由，不会更改当前运行配置。';
  return intro+'<p class="quiet settings-intro">'+status+'</p><div class="provider-workspace"><aside class="provider-sidebar"><div class="provider-list-heading">供应商</div>'+
    rows.map(p=>'<div class="provider-list-row '+(p.id===settingsSelectedProviderId?'active':'')+'">'+button('settings-provider',providerMark(p,true)+'<span class="provider-list-name">'+escapeHTML(p.name)+'</span>'+(p.enabled===false?'<small>已关闭</small>':''),escapeHTML(p.id),'provider-switch')+
    (providerData.configured.some(saved=>saved.id===p.id)?button('provider-row-menu',icon('more'),escapeHTML(p.id),'provider-more'):'')+'</div>').join('')+
    button('add-provider',icon('plus')+'添加供应商',undefined,'provider-add')+'</aside><div class="provider-editor">'+(draft?providerFormMarkup(draft):'<p class="quiet">尚未配置供应商。</p>')+'</div></div>';
}

function protocolOptions(selected,inherit=false){
  return (inherit?'<option value="">继承供应商协议</option>':'')+Object.entries(settingsProtocols).map(([id,label])=>
    '<option value="'+id+'" '+(id===selected?'selected':'')+'>'+label+'</option>').join('');
}

function providerFormMarkup(p){
  const preset=p.preset||(isGoProvider(p)?'opencode-go':p.id==='deepseek'||providerHostname(p.base_url)==='api.deepseek.com'?'deepseek':null);
  const keyUrl=providerPresetDefinitions[preset]?.keyUrl;
  const exists=providerData.configured.some(provider=>provider.id===p.id);
  return '<form id="providerForm" data-provider-id="'+escapeHTML(p.id)+'" autocomplete="off" method="post"><div class="field-pair"><label class="field">供应商名称<input name="name" required value="'+escapeHTML(p.name)+'"></label><label class="field">默认协议<select name="protocol">'+protocolOptions(p.protocol)+'</select></label></div>'+
    '<label class="field">Base URL<input name="base_url" type="url" required value="'+escapeHTML(p.base_url)+'" placeholder="https://api.example.com"></label>'+
    '<div class="field"><label for="providerKey">API Key</label><div class="secret-row"><input id="providerKey" type="password" name="key" autocomplete="new-password" spellcheck="false" placeholder="'+(exists?'留空保留后端现有 Key':'输入 API Key')+'">'+
    '<button type="button" class="icon-btn" data-do="show-key" aria-label="显示输入的 API Key" aria-pressed="false">'+icon('eye')+'</button></div>'+
    '<div class="provider-key-actions">'+(p.api_key_configured?button('settings-reveal-key','查看已保存 Key',undefined,'text-btn'):'')+
    (keyUrl?'<a href="'+keyUrl+'" target="_blank" rel="noopener noreferrer">前往供应商获取 API Key ↗</a>':'')+'</div></div>'+
    '<div class="panel-title">模型 · '+p.models.length+'/5</div>'+p.models.map((m,i)=>'<div class="model-settings-row"><strong>'+escapeHTML(m.id)+'</strong>'+(m.context?'<small class="model-context" title="上下文窗口">'+formatContextWindow(m.context)+' 上下文</small>':'')+button('edit-model','设置',i,'secondary')+button('delete-model',icon('x'),i,'icon-btn')+'</div>').join('')+
    button('add-model',icon('plus')+'添加模型',undefined,'text-btn')+'<div class="actions">'+button('close-settings','取消',undefined,'secondary')+'<button type="submit" class="primary" '+(settingsBusy?'disabled':'')+'>保存</button></div></form>';
}

function renderSettings() {
  const renderers={基础:renderBasicSettings,模型:renderModelSettings,Agents:renderAgentSettings,关于:renderAboutSettings};
  if(settingsTab==='模型'&&!$('settingsTokenUsage'))refreshTokenUsage();
  mountSettingsPage('<div class="settings-layout"><nav class="settings-nav" aria-label="设置分类">'+Object.keys(renderers).map(tab=>button('settings-tab',tab,tab,tab===settingsTab?'selected':'')).join('')+'</nav><div class="settings-content">'+renderers[settingsTab]()+'</div></div>');
  if(providerData.request)providerData.request.then(()=>{
    if(!$('settingsPage').hidden&&settingsTab==='模型')renderSettings();
  });
}
function mountSettingsPage(content) {
  closeMenu();
  if($('dialog').open)closeDialog();
  $('dialogBody').innerHTML='';
  if($('settingsPage').hidden)settingsReturnFocus=document.activeElement;
  $('app').hidden=true;
  if(onboardingStep==='provider')$('onboarding').hidden=true;
  $('settingsPage').hidden=false;
  const previousKey=$('providerKey'),previousProvider=$('providerForm')?.dataset.providerId;
  $('settingsPageBody').innerHTML=content;
  if(previousKey){
    if(previousProvider===$('providerForm')?.dataset.providerId&&$('providerKey')){
      previousKey.type='password';
      $('providerKey').replaceWith(previousKey);
    }else previousKey.value='';
  }
  if(location.hash!=='#settings')history.pushState({page:'settings'},'','#settings');
  $('settingsPage').scrollTop=0;
}
function closeSettingsPage() {
  closeMenu();
  if($('dialog').open)closeDialog();
  $('settingsPage').hidden=true;
  const key=$('providerKey');
  if(key)key.value='';
  $('settingsPageBody').innerHTML='';
  $('app').hidden=false;
  if(onboardingStep==='provider')$('onboarding').hidden=false;
  settingsDraft=null;
  settingsSelectedProviderId=null;
  if(location.hash==='#settings')history.replaceState({},'',location.pathname+location.search);
  renderStrip();
  settingsReturnFocus?.focus?.();
}
function selectedThemePreference(){
  try{const value=localStorage.getItem('budian-theme');return ['light','dark','system'].includes(value)?value:'system';}catch{return 'system';}
}
function applyThemePreference(value){
  const resolved=value==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):value;
  document.documentElement.dataset.theme=resolved;
  try{localStorage.setItem('budian-theme',value);}catch{}
}
function themePreview(kind,label,active){
  return '<button type="button" class="theme-choice '+(active?'selected':'')+'" data-do="choose-theme" data-value="'+kind+'" aria-pressed="'+active+'"><span class="theme-thumbnail theme-'+kind+'"><span class="theme-mini-nav"><i></i><i></i><i></i></span><span class="theme-mini-main"><span class="theme-mini-title"></span><span class="theme-mini-composer"><i></i></span></span></span><span class="theme-choice-label">'+label+(active?icon('check'):'')+'</span></button>';
}
function renderBasicSettings(){
  const chosen=selectedThemePreference();
  return '<h3>基础设置</h3><div class="basic-section"><div class="basic-label">界面语言</div>'+button('language-menu','<span>'+escapeHTML(basicSettings.language)+'</span>'+icon('down'),undefined,'language-trigger')+'<small class="settings-note">仅更改页面语言标记，界面译文尚未接入。</small></div><div class="basic-section"><div class="basic-label">主题</div><div class="theme-choices" role="group" aria-label="选择主题">'+[['system','跟随系统'],['light','浅色'],['dark','深色']].map(([value,label])=>themePreview(value,label,value===chosen)).join('')+'</div></div><label class="field">自定义指令<textarea id="instruction" rows="4" aria-describedby="instructionNote" placeholder="记录你的工作偏好…">'+escapeHTML(basicSettings.instruction)+'</textarea><small id="instructionNote" class="settings-note">仅在本页会话中保留草稿，不会传入后端系统提示。</small></label>'+button('onboarding','重新查看首次引导',undefined,'secondary');
}
async function uploadSkillFile(input){
  const file=input.files&&input.files[0];
  if(!file)return;
  const form=new FormData();
  form.append('file',file,file.name||'SKILL.md');
  try{
    const res=await fetch('/api/skills',{method:'POST',body:form});
    const payload=await res.json().catch(()=>({}));
    if(!res.ok)throw new Error(payload.detail||('HTTP '+res.status));
    toast('Skill 已安装：'+(payload.skill&&payload.skill.name||file.name));
    refreshSkillList();
  }catch(error){toast('安装失败：'+error.message);}
  finally{input.value='';}
}
async function refreshSkillList(){
  try{
    const res=await fetch('/api/skills',{headers:{Accept:'application/json'}});
    const payload=await res.json().catch(()=>({}));
    const list=Array.isArray(payload.skills)?payload.skills:[];
    const host=document.getElementById('agentSkillsList');
    if(host)host.innerHTML=list.length?list.map(skill=>'<div class="agent-skill-row"><strong>'+escapeHTML(skill.name||'')+'</strong><small>'+escapeHTML(String(skill.description||'').slice(0,80))+'</small></div>').join(''):'<p class="quiet">尚未安装 Skill。</p>';
  }catch{}
}
function renderAgentSettings(){
  setTimeout(refreshSkillList,0);
  return '<h3>Agents</h3><div class="agent-setting-group"><div class="agent-setting-row"><span><strong>Ultra Agents Team</strong><small>由后端管理，设置页不能开启或关闭协作。</small></span></div><div class="agent-setting-row"><span><strong>子代理并发上限</strong><small>后端默认每个主会话最多 8 个活动子代理，此处不可修改。</small></span></div></div><section class="agent-skills-section" aria-labelledby="agentSkillsHeading"><div class="agent-skills-heading"><div><h4 id="agentSkillsHeading">Skills</h4><p>安装 SKILL.md 或 .zip；模型与用户都可使用已安装的 Skill。</p></div><button type="button" class="secondary" data-do="install-skill">安装 Skill</button></div><input id="skillFile" type="file" accept=".md,.zip" hidden><div id="agentSkillsList" class="agent-skill-list"><p class="quiet">正在读取已安装 Skill…</p></div></section><div class="agent-info-heading">协作与运行环境</div><div class="agent-info-list"><div><strong>子代理权限</strong><p>由启动它的主代理按任务选择。</p></div><div><strong>工作区</strong><p>代理共享当前工作区，便于协作与交接。</p></div><div><strong>系统环境</strong><p>可用命令与既有 CLI 登录态取决于后端运行环境。</p></div><div><strong>代理通信</strong><p>运行中的代理可向主代理或其他代理发送消息。</p></div></div>';
}
function renderAboutSettings(){
  return '<div class="about-header"><span class="budian about-mascot" aria-hidden="true"></span><div><h3>budian harness</h3><p>让想法，开始构建。</p></div></div><div class="about-links"><button type="button" class="about-row about-link-button" data-do="about-agreement"><span><strong>用户协议</strong><small>使用条款与约定 · 草案</small></span>'+icon('chevron')+'</button><a class="about-row" href="https://github.com/zerobudian/budian-harness" target="_blank" rel="noopener noreferrer"><span><strong>GitHub 仓库</strong><small>github.com/zerobudian/budian-harness</small></span><span class="about-address" aria-hidden="true">↗</span></a></div><div class="about-feedback"><div class="agent-info-heading">联系我们</div><a href="mailto:zerobudian@gmail.com?subject=%E4%BD%BF%E7%94%A8%E4%BD%93%E9%AA%8C%E5%8F%8D%E9%A6%88" class="about-row"><span><strong>使用体验与建议</strong><small>分享你对产品的想法</small></span><span class="about-address">zerobudian@gmail.com</span></a><a href="mailto:zerobudian@gmail.com?subject=Bug%20%E5%8F%8D%E9%A6%88" class="about-row"><span><strong>Bug 反馈</strong><small>告诉我们遇到的问题</small></span><span class="about-address">zerobudian@gmail.com</span></a></div><div class="about-footer"><a class="about-row" href="https://www.youtube.com/watch?v=dQw4w9WgXcQ" target="_blank" rel="noopener noreferrer"><span><strong>项目官网</strong><small>访问 budian harness 官方网站</small></span><span class="about-address" aria-hidden="true">↗</span></a></div>';
}

function renderModelEditLevels(){
  $('efforts').innerHTML=modelEditLevels.map((level,i)=>'<span class="effort" draggable="true" data-settings-effort="'+escapeHTML(level)+'"><span>'+escapeHTML(level)+'</span>'+
    '<button type="button" data-do="move-setting-effort" data-value="'+i+':-1" aria-label="向前移动 '+escapeHTML(level)+'" '+(i===0?'disabled':'')+'>↑</button>'+
    '<button type="button" data-do="move-setting-effort" data-value="'+i+':1" aria-label="向后移动 '+escapeHTML(level)+'" '+(i===modelEditLevels.length-1?'disabled':'')+'>↓</button>'+
    '<button type="button" data-do="delete-effort" data-value="'+i+'" aria-label="删除 '+escapeHTML(level)+'">×</button></span>').join('');
}

function modelDialog(index){
  if(!settingsDraft||settingsBusy)return;
  stashProviderForm();
  if(index===-1&&settingsDraft.models.length>=5){toast('每个供应商最多配置 5 个模型');return;}
  const config=settingsDraft.models[index];
  modelEditLevels=modelEffortLevels(config);
  const searchAllowed=nativeSearchAllowed(settingsDraft);
  const searchNotice=isGoProvider(settingsDraft)?'OpenCode Go 不提供原生搜索。网页搜索工具需要后端单独配置 DeepSeek Key。':
    !searchAllowed?'仅 DeepSeek 官方 API 主机支持原生搜索。':'原生搜索使用 DeepSeek 官方 API。';
  dialog(index===-1?'添加模型':'模型设置','<form id="modelForm" class="dialog-content" data-index="'+index+'"><label class="field">Model name<input name="name" required value="'+escapeHTML(config?.id||'')+'"></label>'+
    '<label class="field">上下文窗口<input name="context" type="number" min="1" required value="'+escapeHTML(String(config?.context||''))+'" placeholder="填写供应商公布的 Token 上限"></label>'+
    '<label class="field">模型协议<select name="protocol">'+protocolOptions(config?.protocol,true)+'</select></label>'+
    '<div class="checks"><label><input name="image" type="checkbox" '+(config?.image?'checked':'')+'>图片理解</label>'+
    '<label><input name="search" type="checkbox" '+(!searchAllowed?'disabled':config?.native_search?'checked':'')+'>原生搜索</label></div><p class="quiet">'+searchNotice+'</p>'+
    '<details '+(!modelEditLevels.length?'open':'')+'><summary>高级配置</summary><p class="quiet">按供应商支持的顺序填写思考档位，至少保留一档。可拖动或用箭头调整顺序。</p><div id="efforts" class="efforts"></div>'+
    '<div class="effort-row"><input class="field-control" id="newEffort" aria-label="思考档位" placeholder="填写供应商支持的档位">'+button('add-effort','添加',undefined,'secondary')+'</div></details>'+
    '<div class="actions">'+button('close-dialog','取消',undefined,'secondary')+'<button class="primary">保存模型</button></div></form>');
  renderModelEditLevels();
}

function moveSettingsEffort(from,to){
  if(from===to||!Number.isInteger(from)||!Number.isInteger(to)||from<0||to<0||from>=modelEditLevels.length||to>=modelEditLevels.length)return;
  const [level]=modelEditLevels.splice(from,1);
  modelEditLevels.splice(to,0,level);
  renderModelEditLevels();
}

function clearRevealedKey(){
  const revealed=$('revealedProviderKey');
  if(revealed){revealed.value='';revealed.remove();}
}

async function revealSettingsKey(){
  const form=$('providerForm'),id=settingsDraft?.id;
  if(!form||!id||!settingsDraft.api_key_configured)return;
  const path='/api/providers/'+encodeURIComponent(id)+'/key';
  try{
    const result=await providerApi(path);
    if($('providerForm')!==form||settingsDraft?.id!==id)return;
    if(result.ok&&result.data?.provider_id===id&&typeof result.data.api_key==='string'&&result.data.api_key){
      dialog('已保存的 API Key','<div class="dialog-content"><label class="field">API Key<input id="revealedProviderKey" type="text" readonly autocomplete="off" spellcheck="false"></label><p class="quiet">仅在此窗口临时显示；关闭后清除。</p><div class="actions">'+button('close-dialog','关闭',undefined,'secondary')+'</div></div>');
      $('revealedProviderKey').value=result.data.api_key;
    }else toast(result.ok||result.status===404?'后端没有可查看的已保存 Key':'无法读取已保存 Key');
  }catch{if($('providerForm')===form)toast('无法读取已保存 Key');}
}

function updateConfiguredProvider(record){
  const index=providerData.configured.findIndex(p=>p.id===record.id);
  if(index===-1)providerData.configured.push(record);else providerData.configured[index]=record;
  renderStrip();
}

async function changeConfiguredProvider(action){
  if(settingsBusy||!settingsDraft)return;
  const p=providerData.configured?.find(provider=>provider.id===settingsDraft.id);
  if(!p)return;
  closeMenu();
  settingsBusy=true;
  const path='/api/providers/'+encodeURIComponent(p.id);
  const remove=action==='delete-provider';
  const options=remove?{method:'DELETE'}:{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:p.enabled===false})};
  try{
    const result=await providerApi(path+(remove?'':'/enabled'),options);
    if(!result.ok)throw new Error();
    if(remove){
      providerData.configured=providerData.configured.filter(provider=>provider.id!==p.id);
      renderStrip();
    }else if(result.data?.id===p.id)updateConfiguredProvider(result.data);
    else throw new Error();
    if(settingsSelectedProviderId===p.id)selectSettingsProvider(remove?providerData.configured[0]?.id:p.id);
    if(!$('settingsPage').hidden&&settingsTab==='模型')renderSettings();
    toast(remove?'已删除后端供应商配置':p.enabled===false?'已启用后端供应商配置':'已关闭后端供应商配置');
  }catch{toast(remove?'无法删除后端供应商配置':'无法更新后端供应商状态');}
  finally{settingsBusy=false;if($('providerForm'))$('providerForm').querySelector('button[type=submit]')?.removeAttribute('disabled');}
}

async function saveSettingsProvider(form){
  if(settingsBusy||!settingsDraft||!providerData.configured)return;
  stashProviderForm();
  const p=settingsDraft,name=p.name.trim();
  if(!name){toast('请输入供应商名称');return;}
  try{if(!['http:','https:'].includes(new URL(p.base_url).protocol))throw new Error();}catch{toast('请输入有效的 HTTP(S) Base URL');return;}
  const body={name,protocol:p.protocol,base_url:p.base_url,enabled:p.enabled,models:p.models.map(m=>({
    ...m,native_search:nativeSearchAllowed(p)&&m.native_search===true
  }))};
  const keyField=form.elements.key;
  if(keyField.value)body.api_key=keyField.value;
  keyField.value='';keyField.type='password';
  const revealButton=form.querySelector('[data-do="show-key"]');
  revealButton?.setAttribute('aria-pressed','false');revealButton?.setAttribute('aria-label','显示输入的 API Key');
  settingsBusy=true;
  const submit=form.querySelector('button[type=submit]');
  if(submit)submit.disabled=true;
  try{
    const options={method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
    delete body.api_key;
    const result=await providerApi('/api/providers/'+encodeURIComponent(p.id),options);
    if(!result.ok||result.data?.id!==p.id){
      toast(result.status===400||result.status===422?'后端拒绝配置，请检查供应商与模型字段':'后端保存失败，请重试');
      return;
    }
    updateConfiguredProvider(result.data);
    if(settingsDraft===p)selectSettingsProvider(p.id);
    if(!$('settingsPage').hidden&&settingsTab==='模型'){
      if(onboardingStep==='provider'){finishApiSetup();closeSettingsPage();}
      else renderSettings();
    }
    toast('供应商配置已保存到后端');
  }catch{toast('后端保存失败，请重试');}
  finally{
    delete body.api_key;settingsBusy=false;
    $('providerForm')?.querySelector('button[type=submit]')?.removeAttribute('disabled');
  }
}

function handleSettingsPageAction(action,value,element) {
  if(action==='install-skill'){const input=$('skillFile');if(input)input.click();return true;}
  if(action==='choose-preset'){beginProviderPreset(value);return true;}
  if(action==='settings-provider'){if(!settingsBusy&&settingsSelectedProviderId!==value){selectSettingsProvider(value);renderSettings();}return true;}
  if(action==='provider-row-menu'){
    if(settingsBusy)return true;
    if(settingsSelectedProviderId!==value){selectSettingsProvider(value);renderSettings();}
    if(!settingsDraft)return true;
    const target=Array.from(document.querySelectorAll('.provider-more')).find(el=>el.dataset.value===value);
    if(target)menu(target,button('settings-toggle-provider',settingsDraft.enabled?'关闭供应商':'启用供应商')+button('settings-delete-provider','删除供应商'));
    return true;
  }
  if(action==='settings-retry-providers'){loadProviderData(true);renderSettings();return true;}
  if(action==='settings-toggle-provider'||action==='settings-delete-provider'){changeConfiguredProvider(action.slice(9));return true;}
  if(action==='settings-reveal-key'){revealSettingsKey();return true;}
  if(action==='show-key'&&$('providerKey')){
    const input=$('providerKey'),visible=input.type==='password';
    input.type=visible?'text':'password';
    element.setAttribute('aria-pressed',String(visible));
    element.setAttribute('aria-label',(visible?'隐藏':'显示')+'输入的 API Key');
    return true;
  }
  if(action==='add-effort'&&$('modelForm')){
    const input=$('newEffort'),level=input.value.trim();
    if(level&&!modelEditLevels.includes(level)){modelEditLevels.push(level);renderModelEditLevels();input.value='';}
    input.focus();return true;
  }
  if(action==='delete-effort'&&$('modelForm')){modelEditLevels.splice(Number(value),1);renderModelEditLevels();return true;}
  if(action==='move-setting-effort'&&$('modelForm')){
    const [from,step]=value.split(':').map(Number);
    moveSettingsEffort(from,from+step);
    $('efforts').children[from+step]?.querySelector('button:not(:disabled)')?.focus();return true;
  }
  if(action==='finish-api-setup'){finishApiSetup(true);return true;}
  if(action==='configure-api-setup'&&providerData.mode==='router'){
    settingsTab='模型';renderSettings();return true;
  }
  if(action==='about-agreement'){dialog('用户协议 · 草案','<div class="agreement-copy"><p>本协议为 budian harness 的草案，正式发布前将进一步完善。</p><h3>使用与责任</h3><p>请合法使用本产品，并遵守适用的法律法规及第三方服务条款。你需要确认自己有权访问和处理所选择的文件、工作区与账号。</p><h3>代理与工具</h3><p>代理可能读取或修改文件、执行命令和访问网络。请根据任务选择权限，并检查重要操作及生成结果；你应对自己授权的操作负责。</p><h3>模型与第三方服务</h3><p>你可以连接自己的模型供应商。相关服务、使用额度和数据处理受对应供应商的条款约束；请妥善管理 API Key 与登录凭据。</p><h3>适用法律与用户权利</h3><p>本产品的使用应遵守你所在地适用的法律法规。若本协议与适用法律中的强制性规定冲突，以该规定为准；本协议不排除或限制法律赋予你的消费者、隐私及其他不可放弃的权利。</p><h3>免责声明与责任限制</h3><p>在法律允许的最大范围内，本产品按“现状”和“可用状态”提供，不保证模型输出准确完整、工具执行持续可用或适合特定用途。对于模型生成内容、你授权的文件与命令操作、第三方服务、网络或系统故障及不可抗力造成的损失，我们在法律允许免责的范围内概不负责；依法不得免除或限制的责任除外。</p><h3>反馈与联系</h3><p>如有使用体验建议、问题或疑问，可通过关于页面提供的邮箱联系我们。</p></div>');return true;}
  if(action==='language-menu'){menu(element,'<div class="language-menu">'+['简体中文','English'].map(name=>button('choose-language','<span>'+escapeHTML(name)+'</span>'+(name===basicSettings.language?icon('check'):''),name,'language-option')).join('')+'</div>');return true;}
  if(action==='choose-language'){basicSettings.instruction=$('instruction')?.value||'';basicSettings.language=value;document.documentElement.lang=value==='English'?'en':'zh-CN';renderSettings();return true;}
  if(action==='choose-theme'){basicSettings.instruction=$('instruction')?.value||'';applyThemePreference(value);renderSettings();return true;}
  if(action==='close-settings'){closeSettingsPage();return true;}
  if($('settingsPage').hidden)return false;
  if(action==='settings-tab')stashProviderForm();
  if(action==='delete-model'){
    if(!settingsBusy&&settingsDraft){stashProviderForm();settingsDraft.models.splice(Number(value),1);renderSettings();}
    return true;
  }
  if(action==='add-provider'){
    if(!settingsBusy&&providerData.configured){stashProviderForm();openProviderPresetMenu(element);}
    return true;
  }
  if(action==='close-dialog'&&$('revealedProviderKey')){clearRevealedKey();closeDialog();return true;}
  if(action==='close-dialog'&&$('modelForm')){closeDialog();return true;}
  return false;
}
function handleSettingsPageSubmit(form,data) {
  if(form.id==='modelForm'){
    if(!settingsDraft||settingsBusy)return true;
    const index=Number(form.dataset.index),id=String(data.get('name')||'').trim(),context=Number(data.get('context'));
    if(!id){toast('请输入模型名称');return true;}
    if(!Number.isSafeInteger(context)||context<=0){toast('请输入有效的上下文窗口');return true;}
    if(!modelEditLevels.length){toast('请按模型能力至少配置一个思考档位');return true;}
    if(settingsDraft.models.some((item,other)=>item.id===id&&other!==index)){toast('此供应商已配置同名模型');return true;}
    if(index===-1&&settingsDraft.models.length>=5){toast('每个供应商最多配置 5 个模型');return true;}
    const previous=settingsDraft.models[index];
    const config={id,name:previous?.id===id?previous.name:id,context,output:previous?.output??null,
      image:data.has('image'),native_search:nativeSearchAllowed(settingsDraft)&&data.has('search'),
      // ultra 是 UI 专属档（传输时降为 max），不能写进供应商配置。
      efforts:[...modelEditLevels].filter(level=>level!=='ultra'),default_effort:(()=>{const kept=modelEditLevels.filter(level=>level!=='ultra');return kept.includes(previous?.default_effort)?previous.default_effort:kept[0]||'high';})(),
      protocol:data.get('protocol')||null};
    if(index===-1)settingsDraft.models.push(config);else settingsDraft.models[index]=config;
    renderSettings();toast('模型已加入草稿，保存供应商后生效');return true;
  }
  if(form.id==='providerForm'){
    saveSettingsProvider(form);return true;
  }
  return false;
}

// Handle these forms before the legacy bridge's document-capture synchronization.
window.addEventListener('submit',event=>{
  const form=event.target;
  if(form.id!=='providerForm'&&form.id!=='modelForm')return;
  event.preventDefault();event.stopImmediatePropagation();
  handleSettingsPageSubmit(form,form.id==='modelForm'?new FormData(form):null);
},true);

window.addEventListener('popstate',()=>{
  if(location.hash==='#settings')renderSettings();else if(!$('settingsPage').hidden)closeSettingsPage();
});
$('dialog').addEventListener('close',()=>{if(!$('dialog').open)clearRevealedKey();});
window.addEventListener('pagehide',()=>{
  clearRevealedKey();if($('providerKey'))$('providerKey').value='';
});
document.addEventListener('dragstart',event=>{
  const chip=event.target.closest('[data-settings-effort]');
  if(chip){draggedSettingLevel=chip.dataset.settingsEffort;event.dataTransfer?.setData('text/plain',draggedSettingLevel);}
});
document.addEventListener('dragover',event=>{if(event.target.closest('[data-settings-effort]'))event.preventDefault();});
document.addEventListener('drop',event=>{
  const chip=event.target.closest('[data-settings-effort]');
  if(!chip||draggedSettingLevel===null)return;
  event.preventDefault();
  moveSettingsEffort(modelEditLevels.indexOf(draggedSettingLevel),modelEditLevels.indexOf(chip.dataset.settingsEffort));
  draggedSettingLevel=null;
});
document.addEventListener('dragend',()=>{draggedSettingLevel=null;});
document.addEventListener('change',event=>{
  if(event.target&&event.target.id==='skillFile')uploadSkillFile(event.target);
});
if(location.hash==='#settings'&&$('onboarding').hidden)renderSettings();

// Startup always follows the OS, independently of the workspace preference.
const startupSystemTheme=matchMedia('(prefers-color-scheme: dark)');
function updateStartupTheme(){
  $('onboarding').dataset.systemTheme=startupSystemTheme.matches?'dark':'light';
}
updateStartupTheme();
startupSystemTheme.addEventListener?.('change',()=>{updateStartupTheme();if(selectedThemePreference()==='system')document.documentElement.dataset.theme=startupSystemTheme.matches?'dark':'light';});

function showApiSetup(){
  $('onboarding').hidden=false;
  $('onboardingContent').classList.add('api-setup-content');
  const mode=providerData.mode,loading=Boolean(providerData.request),router=mode==='router'&&!loading;
  const status=loading?'正在确认后端运行模式…':router?'在供应商设置中添加你的 API 和模型；保存配置不会验证连接。':
    mode==='preview'?'当前为静态预览，不接收 API Key 或调用真实供应商。':
    mode==='mock'?'当前使用模拟后端，不需要 API Key，也不调用真实供应商。':
    mode==='deepseek'||mode==='opencode-go'?(providerData.hasKey?'后端已配置凭据；不需要在此输入。':'后端尚未配置凭据，请在后端启动环境中配置。'):
    '无法确认后端运行模式，请检查后端后再配置供应商。';
  $('onboardingContent').innerHTML='<div class="api-setup"><span class="budian api-logo" aria-hidden="true"></span><div class="api-step">开始使用 · 1 / 1</div><h2>'+(router?'配置供应商与模型':'开始使用 Budian')+'</h2><p role="status">'+status+'</p>'+
    (router?button('configure-api-setup','打开供应商设置',undefined,'api-start'):'')+button('finish-api-setup',router?'先逛逛，稍后设置':'进入工作区',undefined,router?'setup-skip':'api-start')+'</div>';
  if(loading)providerData.request.then(()=>{if(onboardingStep==='provider'&&!$('onboarding').hidden)showApiSetup();});
}

function finishApiSetup(skipped){
  onboardingStep='';$('onboarding').hidden=true;$('onboardingContent').classList.remove('api-setup-content');
  try{
    localStorage.setItem('budian-onboarded','true');
    // 跳过与配置完成共用 budian-onboarded 防止向导重现；独立标记区分“未配置浏览”。
    if(skipped)localStorage.setItem('budian-onboard-skip','true');
    else localStorage.removeItem('budian-onboard-skip');
  }catch{}
}
