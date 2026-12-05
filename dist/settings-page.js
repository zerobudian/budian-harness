"use strict";

let settingsDraft=null;
let settingsReturnFocus=null;
let pendingProviderId=null;
let settingsProviderId=null;
const providerPresetDefinitions={
  deepseek:{name:'DeepSeek',preset:'deepseek',url:'https://api.deepseek.com',models:['deepseek-flash']},
  'opencode-go':{name:'OpenCode Go',preset:'opencode-go',url:'https://opencode.ai/inference/go',protocol:'按模型自动',models:[...openCodeGoPresetModels]},
  custom:{name:'自定义供应商',preset:'custom',url:'',models:[]}
};
function discardPendingProvider(){
  if(!pendingProviderId)return;
  const index=providers.findIndex(provider=>provider.id===pendingProviderId);
  if(index>=0)providers.splice(index,1);
  settingsProviderId=null;
  pendingProviderId=null;
  settingsDraft=null;
}
function compactProviderControls(selectedId){
  const options=providers.map(provider=>{
    const selected=provider.id===selectedId?' selected':'';
    const label=provider.name+(provider.disabled?' · 已关闭':'');
    return '<option value="'+escapeHTML(provider.id)+'"'+selected+'>'+escapeHTML(label)+'</option>';
  }).join('');
  return '<div class="compact-providers"><label for="compactProvider">供应商</label><div class="compact-provider-row">'+
    '<select id="compactProvider">'+options+'</select>'+
    '<button type="button" class="icon-btn" data-do="provider-options" aria-label="当前供应商操作">'+icon('more')+'</button>'+
    '<button type="button" class="icon-btn" data-do="add-provider" aria-label="添加供应商">'+icon('plus')+'</button></div></div>';
}
function openProviderPresetMenu(anchor){
  menu(anchor,'<div class="provider-preset-menu"><div class="preset-caption">添加供应商</div>'+[['deepseek','DeepSeek','预设'],['opencode-go','OpenCode Go','预设'],['custom','自定义供应商','']].map(([id,name,tag])=>button('choose-preset','<span>'+name+'</span><small>'+tag+'</small>',id,'preset-option')).join('')+'</div>');
}
function beginProviderPreset(kind){
  const preset=providerPresetDefinitions[kind];
  if(!preset)return;
  discardPendingProvider();

  pendingProviderId='provider-'+crypto.randomUUID();
  providers.push({...preset,id:pendingProviderId,models:[...preset.models],protocol:preset.protocol||'OpenAI Chat',context:1000000,image:kind!=='custom',search:kind!=='custom'});
  settingsProviderId=pendingProviderId;
  settingsDraft=null;
  closeMenu();renderSettings();
  $('providerForm').elements[kind==='custom'?'name':'key'].focus();
}
function getSettingsProvider() {
  const original=providers.find(provider=>provider.id===settingsProviderId)||providers[providerIndex];
  if(!settingsDraft||settingsDraft.id!==original.id){
    settingsDraft={id:original.id,provider:JSON.parse(JSON.stringify(original)),configs:Object.create(null)};
  }
  return settingsDraft.provider;
}
function settingsModelConfig(name) {
  getSettingsProvider();
  if(!settingsDraft.configs[name])settingsDraft.configs[name]=JSON.parse(JSON.stringify(name?configFor(name,getSettingsProvider()):{context:1000000,image:false,search:false,efforts:['low','high','max']}));
  return settingsDraft.configs[name];
}
function stashProviderForm() {
  const form=$('providerForm');
  if(!form)return;
  const draft=getSettingsProvider();
  for(const key of ['name','url','protocol','key'])draft[key]=form.elements[key].value;
}
function mountSettingsPage(content) {
  closeMenu();
  if($('dialog').open)closeDialog();
  $('dialogBody').innerHTML='';
  const page=$('settingsPage');
  const opening=page.hidden;
  const previousTab=page.dataset.tab;
  const focused=document.activeElement?.closest('[data-do]');
  if(opening)settingsReturnFocus=focused||document.activeElement;
  $('app').hidden=true;
  if(onboardingStep==='provider')$('onboarding').hidden=true;
  $('settingsPage').hidden=false;
  $('settingsPageBody').innerHTML=content;
  if(location.hash!=='#settings')history.pushState({page:'settings'},'','#settings');
  page.dataset.tab=settingsTab;
  page.querySelector('.settings-nav .selected')?.setAttribute('aria-current','page');
  if(opening||previousTab!==settingsTab)page.scrollTop=0;
  const target=opening?page.querySelector('.settings-return'):
    [...page.querySelectorAll('[data-do]')].find(el=>el.getClientRects().length&&el.dataset.do===focused?.dataset.do&&el.dataset.value===focused?.dataset.value);
  target?.focus({preventScroll:true});
}
function closeSettingsPage() {
  closeMenu();
  if($('dialog').open)closeDialog();
  $('settingsPage').hidden=true;
  $('settingsPageBody').innerHTML='';
  $('app').hidden=false;
  if(onboardingStep==='provider')$('onboarding').hidden=false;
  discardPendingProvider();
  settingsProviderId=null;
  settingsDraft=null;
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
  return '<h3>基础设置</h3><div class="basic-section"><div class="basic-label">界面语言</div>'+button('language-menu','<span>'+escapeHTML(basicSettings.language)+'</span>'+icon('down'),undefined,'language-trigger')+'</div><div class="basic-section"><div class="basic-label">主题</div><div class="theme-choices" role="group" aria-label="选择主题">'+[['system','跟随系统'],['light','浅色'],['dark','深色']].map(([value,label])=>themePreview(value,label,value===chosen)).join('')+'</div></div><label class="field">自定义指令<textarea id="instruction" rows="4" placeholder="告诉 budian 你的工作偏好…">'+escapeHTML(basicSettings.instruction)+'</textarea></label>'+button('onboarding','重新查看首次引导',undefined,'secondary');
}
const agentPreferences=(()=>{
  const defaults={enabled:true,maxConcurrent:8};
  try{const saved=JSON.parse(localStorage.getItem('budian-agent-preferences')||'{}');return {enabled:typeof saved.enabled==='boolean'?saved.enabled:true,maxConcurrent:Math.max(1,Math.min(8,Number(saved.maxConcurrent)||8))};}catch{return defaults;}
})();
function saveAgentPreferences(){try{localStorage.setItem('budian-agent-preferences',JSON.stringify(agentPreferences));}catch{}}
function renderAgentSettings(){
  return '<h3>Agents</h3><div class="agent-setting-group"><label class="agent-setting-row agent-team-row"><span><strong>Ultra Agents Team</strong><small>按任务需要协作，主代理负责安排子代理</small></span><input id="agentTeamEnabled" type="checkbox" role="switch" '+(agentPreferences.enabled?'checked':'')+'><span class="agent-switch" aria-hidden="true"></span></label><label class="agent-setting-row agent-limit"><span><strong>最大并发子代理数</strong><small>同时运行的子代理数量上限</small></span><input id="agentMaxConcurrent" type="number" min="1" max="8" value="'+agentPreferences.maxConcurrent+'" aria-label="最大并发子代理数"></label></div><section class="agent-skills-section" aria-labelledby="agentSkillsHeading"><div class="agent-skills-heading"><div><h4 id="agentSkillsHeading">Skills</h4><p>为主代理和子代理提供共享 Skill 能力</p></div><button type="button" class="secondary agent-install-skill" data-do="agent-install-skill">'+icon('plus')+'安装 Skill</button></div><div class="agent-skill-empty"><span class="agent-skill-mark">'+icon('spark')+'</span><div><strong>Skill 导入待开发</strong><p>计划支持主代理与子代理共同使用已导入的 Skill。</p></div></div></section><div class="agent-info-heading">协作与运行环境</div><div class="agent-info-list"><div><strong>子代理权限</strong><p>由启动它的主代理按任务选择。</p></div><div><strong>工作区</strong><p>代理共享当前工作区，便于协作与交接。</p></div><div><strong>系统环境</strong><p>运行时可继承系统环境与可用工具。</p></div><div><strong>CLI 登录态</strong><p>运行时可使用当前环境中已有的 CLI 登录态。</p></div><div><strong>代理通信</strong><p>运行中的代理可向主代理或其他代理发送消息。</p></div></div>';
}
function renderAboutSettings(){
  return '<div class="about-header"><span class="budian about-mascot" aria-hidden="true"></span><div><h3>budian harness</h3><p>让想法，开始构建。</p></div></div><div class="about-links"><button type="button" class="about-row about-link-button" data-do="about-agreement"><span><strong>用户协议</strong><small>使用条款与约定 · 草案</small></span>'+icon('chevron')+'</button><a class="about-row" href="https://github.com/zerobudian/budian-harness" target="_blank" rel="noopener noreferrer"><span><strong>GitHub 仓库</strong><small>github.com/zerobudian/budian-harness</small></span><span class="about-address" aria-hidden="true">↗</span></a></div><div class="about-feedback"><div class="agent-info-heading">联系我们</div><a href="mailto:zerobudian@gmail.com?subject=%E4%BD%BF%E7%94%A8%E4%BD%93%E9%AA%8C%E5%8F%8D%E9%A6%88" class="about-row"><span><strong>使用体验与建议</strong><small>分享你对产品的想法</small></span><span class="about-address">zerobudian@gmail.com</span></a><a href="mailto:zerobudian@gmail.com?subject=Bug%20%E5%8F%8D%E9%A6%88" class="about-row"><span><strong>Bug 反馈</strong><small>告诉我们遇到的问题</small></span><span class="about-address">zerobudian@gmail.com</span></a></div><div class="about-footer"><a class="about-row" href="https://www.youtube.com/watch?v=dQw4w9WgXcQ" target="_blank" rel="noopener noreferrer"><span><strong>音乐彩蛋</strong><small>在 YouTube 上播放</small></span><span class="about-address" aria-hidden="true">↗</span></a></div>';
}
function handleSettingsPageAction(action,value,element) {
  if(action==='choose-preset'){beginProviderPreset(value);return true;}
  if(action==='settings-provider'||action==='provider-row-menu'){
    const selected=providers[Number(value)];
    if(!selected)return true;
    stashProviderForm();
    if(selected.id!==pendingProviderId)discardPendingProvider();
    settingsProviderId=selected.id;
    renderSettings();
    if(action==='provider-row-menu'){
      const target=document.querySelectorAll('.provider-more')[providers.indexOf(selected)];
      menu(target,button('toggle-provider',selected.disabled?'启用供应商':'关闭供应商')+button('delete-provider','删除供应商'));
    }
    return true;
  }
  // @opencode: Implement validation, import and registration for selected SKILL.md/.zip files here; only describe installation as available after this backend flow works for the main agent and subagents.
  if(action==='agent-install-skill'){dialog('安装 Skill','<section class="skill-install-dialog"><div class="skill-install-intro"><span class="skill-install-icon">'+icon('spark')+'</span><div><h4>主代理与子代理共用</h4><p>选择本地 Skill 文件；导入和注册功能待开发。</p></div></div><div class="skill-install-file"><div class="skill-source-copy"><strong>从文件选择</strong><small>选择 SKILL.md 或 .zip 文件</small></div><input id="skillFilePicker" type="file" accept=".md,.zip" hidden><button type="button" class="secondary skill-file-button" data-do="pick-skill-file">选择文件</button></div><p class="skill-install-note" id="skillInstallStatus" aria-live="polite">文件导入与注册功能待开发。</p><div class="skill-install-actions">'+button('close-dialog','知道了',undefined,'secondary')+'</div></section>');const title=document.querySelector('dialog[open] .dialog-head h2');title?.setAttribute('tabindex','-1');title?.focus({preventScroll:true});return true;}
  if(action==='pick-skill-file'){document.getElementById('skillFilePicker')?.click();return true;}
  if(action==='about-agreement'){dialog('用户协议 · 草案','<div class="agreement-copy"><p>本协议为 budian harness 的草案，正式发布前将进一步完善。</p><h3>使用与责任</h3><p>请合法使用本产品，并遵守适用的法律法规及第三方服务条款。你需要确认自己有权访问和处理所选择的文件、工作区与账号。</p><h3>代理与工具</h3><p>代理可能读取或修改文件、执行命令和访问网络。请根据任务选择权限，并检查重要操作及生成结果；你应对自己授权的操作负责。</p><h3>模型与第三方服务</h3><p>你可以连接自己的模型供应商。相关服务、使用额度和数据处理受对应供应商的条款约束；请妥善管理 API Key 与登录凭据。</p><h3>适用法律与用户权利</h3><p>本产品的使用应遵守你所在地适用的法律法规。若本协议与适用法律中的强制性规定冲突，以该规定为准；本协议不排除或限制法律赋予你的消费者、隐私及其他不可放弃的权利。</p><h3>免责声明与责任限制</h3><p>在法律允许的最大范围内，本产品按“现状”和“可用状态”提供，不保证模型输出准确完整、工具执行持续可用或适合特定用途。对于模型生成内容、你授权的文件与命令操作、第三方服务、网络或系统故障及不可抗力造成的损失，我们在法律允许免责的范围内概不负责；依法不得免除或限制的责任除外。</p><h3>反馈与联系</h3><p>如有使用体验建议、问题或疑问，可通过关于页面提供的邮箱联系我们。</p></div>');return true;}
  if(action==='language-menu'){
    menu(element,'<div class="language-menu">'+button('choose-language','<span>简体中文</span>'+icon('check'),'简体中文','language-option')+'<button type="button" class="language-option" disabled>English <small>暂未提供</small></button></div>');
    return true;
  }
  if(action==='choose-language'){closeMenu();document.querySelector('.language-trigger')?.focus();return true;}
  if(action==='choose-theme'){basicSettings.instruction=$('instruction')?.value||'';applyThemePreference(value);renderSettings();return true;}
  if(action==='close-settings'){closeSettingsPage();return true;}
  if($('settingsPage').hidden)return false;
  if(action==='settings-tab')stashProviderForm();
  if(action==='provider-options'){
    stashProviderForm();
    menu(element,button('toggle-provider',getSettingsProvider().disabled?'开启':'关闭')+button('delete-provider','删除'));
    return true;
  }
  if(action==='toggle-provider'){
    const draft=getSettingsProvider();
    const provider=providers.find(item=>item.id===draft.id);
    const replacement=providers.find(item=>item!==provider&&!item.disabled&&item.id!==pendingProviderId);
    if(!draft.disabled&&!replacement){closeMenu();toast('请至少保留一个启用的供应商');return true;}
    provider.disabled=draft.disabled=!draft.disabled;
    if(provider===providers[providerIndex]&&provider.disabled){providerIndex=providers.indexOf(replacement);pickerModel();renderStrip();}
    renderSettings();return true;
  }
  if(action==='delete-provider'){
    const active=providers[providerIndex];
    const selected=getSettingsProvider();
    if(selected.id===pendingProviderId){discardPendingProvider();renderSettings();return true;}
    const replacement=providers.find(item=>item.id!==selected.id&&!item.disabled);
    if(!replacement){closeMenu();toast('请至少保留一个启用的供应商');return true;}
    providers.splice(providers.findIndex(item=>item.id===selected.id),1);
    providerIndex=providers.indexOf(active.id===selected.id?replacement:active);
    settingsProviderId=null;settingsDraft=null;
    pickerModel();renderStrip();renderSettings();return true;
  }
  if(action==='delete-model'){
    stashProviderForm();getSettingsProvider().models.splice(Number(value),1);renderSettings();return true;
  }
  if(action==='add-provider'){
    stashProviderForm();openProviderPresetMenu(element);return true;
  }
  if(action==='close-dialog'&&$('modelForm')){renderSettings();return true;}
  return false;
}
function handleSettingsPageSubmit(form,data) {
  if(form.id==='modelForm'){
    const draft=getSettingsProvider();
    const index=Number(form.dataset.index),name=String(data.get('name')).trim();
    if(!name){toast('请输入模型名称');return true;}
    if(draft.models.some((item,other)=>item===name&&other!==index)){toast('此供应商已配置同名模型');return true;}
    if(index===-1&&draft.models.length>=5){toast('每个供应商最多配置 5 个模型');return true;}
    if(index===-1)draft.models.push(name);else draft.models[index]=name;
    settingsDraft.configs[name]={context:Number(data.get('context')),image:data.has('image'),search:data.has('search'),efforts:[...editingEfforts]};
    renderSettings();toast('模型已加入草稿，保存供应商后生效');return true;
  }
  if(form.id==='providerForm'){
    stashProviderForm();
    const draft=getSettingsProvider();
    if(!draft.name.trim()){toast('请输入供应商名称');return true;}
    Object.assign(providers.find(item=>item.id===draft.id),JSON.parse(JSON.stringify(draft)));
    for(const [name,config] of Object.entries(settingsDraft.configs))modelConfigs[draft.id+'/'+name]=JSON.parse(JSON.stringify(config));
    pendingProviderId=null;
    settingsDraft=null;
    pickerModel();
    renderStrip();
    if(onboardingStep==='provider'){
      closeSettingsPage();$('onboarding').hidden=true;$('app').inert=false;onboardingStep='';
      try{localStorage.setItem('budian-onboarded','true');}catch{}
    }else renderSettings();
    toast('供应商配置已保存');return true;
  }
  return false;
}
window.addEventListener('popstate',()=>{
  if(location.hash==='#settings')renderSettings();else if(!$('settingsPage').hidden)closeSettingsPage();
});
document.addEventListener('change',event=>{
  if(event.target.id==='compactProvider'){
    const selected=providers.findIndex(provider=>provider.id===event.target.value);
    if(selected>=0){
      handleSettingsPageAction('settings-provider',selected,event.target);
      $('compactProvider').focus({preventScroll:true});
    }
  }
  if(event.target.id==='skillFilePicker'){const file=event.target.files?.[0],status=document.getElementById('skillInstallStatus');if(file&&status)status.textContent='已选择 '+file.name+'；文件导入与注册功能待开发。';}
  if(event.target.id==='agentTeamEnabled'){agentPreferences.enabled=event.target.checked;saveAgentPreferences();}
  if(event.target.id==='agentMaxConcurrent'){const input=event.target;agentPreferences.maxConcurrent=Math.max(1,Math.min(8,Math.round(Number(input.value)||1)));input.value=agentPreferences.maxConcurrent;saveAgentPreferences();}
  if(event.target.id==='newProviderPreset')beginProviderPreset(event.target.value);

});


// Startup always follows the OS, independently of the workspace preference.
const startupSystemTheme=matchMedia('(prefers-color-scheme: dark)');
function updateStartupTheme(){
  $('onboarding').dataset.systemTheme=startupSystemTheme.matches?'dark':'light';
}
updateStartupTheme();
startupSystemTheme.addEventListener?.('change',()=>{updateStartupTheme();if(selectedThemePreference()==='system')document.documentElement.dataset.theme=startupSystemTheme.matches?'dark':'light';});

let setupChoice=null;
let setupModels=[];
function showApiSetup(){
  $('onboarding').hidden=false;
  $('onboardingContent').classList.add('api-setup-content');
  $('onboardingContent').innerHTML='<div class="api-setup"><header class="api-setup-head"><span class="budian api-logo" aria-hidden="true"></span><div><h2>配置模型供应商</h2><p>填写 API 信息，或稍后在设置中添加。</p></div></header><div class="api-choice-label">供应商</div><div class="setup-picker"><button type="button" class="setup-picker-trigger" id="setupPickerTrigger" aria-controls="setupPickerMenu" aria-expanded="false"><span>选择供应商</span>'+icon('down')+'</button><div class="setup-picker-menu" id="setupPickerMenu" hidden>'+[['deepseek','DeepSeek','预设'],['opencode-go','OpenCode Go','预设'],['custom','自定义供应商','']].map(([id,name,tag])=>'<button type="button" data-setup-choice="'+id+'"><span>'+name+'</span><small>'+tag+'</small></button>').join('')+'</div></div><form id="apiSetupForm" hidden><label class="field" id="setupNameField" hidden>供应商名称<input name="name" placeholder="输入供应商名称"></label><label class="field">Base URL<input name="url" type="url" placeholder="https://api.example.com" required></label><label class="field">API Key<input name="key" type="password" autocomplete="off" placeholder="输入 API Key" required></label><div class="setup-model-heading"><span>模型</span><span id="setupModelCount"></span></div><div id="setupModels"></div><div class="setup-add-model"><input id="setupModelInput" aria-label="模型名称" placeholder="输入模型名称"><button type="button" id="setupAddModel">添加模型</button></div><p class="setup-model-hint">最多添加 5 个模型，可稍后在设置中调整。</p><button class="api-start">保存配置</button></form><button type="button" id="setupSkip" class="setup-skip">先逛逛，稍后设置</button></div>';
  setupChoice=null;setupModels=[];
  $('setupPickerTrigger').focus({preventScroll:true});
}
function renderSetupModels(){
  $('setupModels').innerHTML=setupModels.map((name,index)=>'<div class="setup-model-row"><span>'+escapeHTML(name)+'</span><button type="button" data-remove-setup-model="'+index+'" aria-label="移除 '+escapeHTML(name)+'">'+icon('x')+'</button></div>').join('');
  $('setupModelCount').textContent=setupModels.length+' / 5';
  $('setupAddModel').disabled=setupModels.length>=5;
  $('setupModelInput').disabled=setupModels.length>=5;
}
function completeApiSetup(){
  onboardingStep='';
  $('onboarding').hidden=true;
  $('app').inert=false;
  $('onboardingContent').classList.remove('api-setup-content');
  $('onboardingContent').replaceChildren();
  try{localStorage.setItem('budian-onboarded','true');}catch{}
  if(location.hash==='#settings')renderSettings();
}
document.addEventListener('click',event=>{
  if($('onboarding').hidden)return;
  if(event.target.closest('#setupSkip')){completeApiSetup();return;}
  const trigger=event.target.closest('#setupPickerTrigger');
  if(trigger){const open=$('setupPickerMenu').hidden;$('setupPickerMenu').hidden=!open;trigger.setAttribute('aria-expanded',String(open));return;}
  const option=event.target.closest('[data-setup-choice]');
  if(option){
    $('setupPickerMenu').hidden=true;$('setupPickerTrigger').setAttribute('aria-expanded','false');
    $('setupPickerTrigger').focus({preventScroll:true});
    if(option.dataset.setupChoice===setupChoice)return;
    setupChoice=option.dataset.setupChoice;const preset=providerPresetDefinitions[setupChoice];
    $('setupPickerTrigger').innerHTML='<span>'+escapeHTML(preset.name)+'</span>'+icon('down');
    $('apiSetupForm').hidden=false;$('apiSetupForm').elements.url.value=preset.url;
    $('apiSetupForm').elements.key.value='';$('apiSetupForm').elements.name.value=setupChoice==='custom'?'':preset.name;
    $('setupNameField').hidden=setupChoice!=='custom';$('apiSetupForm').elements.name.required=setupChoice==='custom';
    $('setupModelInput').value='';
    setupModels=[...preset.models];renderSetupModels();return;
  }
  const remove=event.target.closest('[data-remove-setup-model]');
  if(remove){setupModels.splice(Number(remove.dataset.removeSetupModel),1);renderSetupModels();return;}
  if(event.target.closest('#setupAddModel')){
    const input=$('setupModelInput'),name=input.value.trim();
    if(!name){input.focus();return;}
    if(setupModels.includes(name)){toast('此模型已添加');return;}
    if(setupModels.length>=5){toast('每个供应商最多配置 5 个模型');return;}
    setupModels.push(name);input.value='';renderSetupModels();input.focus();return;
  }
  if(!event.target.closest('.setup-picker')&&$('setupPickerMenu')){$('setupPickerMenu').hidden=true;$('setupPickerTrigger').setAttribute('aria-expanded','false');}
});
document.addEventListener('keydown',event=>{
  if(event.key==='Enter'&&!event.isComposing&&event.target.id==='setupModelInput'){
    event.preventDefault();$('setupAddModel').click();return;
  }
  if(event.key==='Escape'&&$('setupPickerMenu')&&!$('setupPickerMenu').hidden){$('setupPickerMenu').hidden=true;$('setupPickerTrigger').setAttribute('aria-expanded','false');$('setupPickerTrigger').focus();}
});
document.addEventListener('submit',event=>{
  if(event.target.id!=='apiSetupForm')return;
  if(!setupChoice)return;
  if(!setupModels.length){toast('请至少添加一个模型');$('setupModelInput').focus();return;}
  const preset=providerPresetDefinitions[setupChoice],form=event.target;
  let index=providers.findIndex(p=>p.preset===preset.preset||p.id===preset.preset||p.name===preset.name);
  if(setupChoice==='custom')index=-1;
  if(index<0){providers.push({...preset,id:'provider-'+crypto.randomUUID(),models:[...setupModels],protocol:preset.protocol||'OpenAI Chat'});index=providers.length-1;}
  providerIndex=index;Object.assign(providers[index],{name:form.elements.name.value.trim(),url:form.elements.url.value,key:form.elements.key.value,models:[...setupModels],disabled:false});
  model=providers[index].models[0]||'';pickerModel();renderStrip();
  completeApiSetup();
});
