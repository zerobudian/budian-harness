// First-run logic contract; no browser or network required.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';
const source=fs.readFileSync(fileURLToPath(new URL('../../dist/settings-page.js',import.meta.url)),'utf8');
const nodes={onboarding:{hidden:true},onboardingContent:{innerHTML:'',classList:{add(){},remove(){}}},settingsPage:{hidden:true},providerKey:null,providerForm:null};
let settingsOpened=false;
let menuHtml='';
const context={
  t:(s,p)=>String(s).replace(/\{(\w+)\}/g,(_,k)=>p?.[k]??''), i18nRegister(){},
  escapeHTML:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
  button:(action,text,value)=>`<button data-do="${action}"${value===undefined?'':` data-value="${value}"`}>${text}</button>`,
  icon:()=>'', $:id=>nodes[id]??null, openCodeGoPresetModels:[],
  providerData:{mode:'router',request:null,configured:[{id:'go',name:'Go <test>',enabled:true,api_key_configured:true,models:[{id:'m'}]}]},
  onboardingStep:'provider', localStorage:{setItem(){},removeItem(){}}, crypto:{randomUUID:()=> 'unique-id'},
  presetModelCapability:()=>({}), isGoProvider:()=>false,providerHostname:()=>'',
  isDeepSeek1214Model:()=>false, deepSeek1214Note:()=>'',
  closeMenu(){}, menu(anchor,html){menuHtml=html;}, renderStrip(){}, mountSettingsPage(){settingsOpened=true;},
  document:{querySelector:()=>null},
  window:{}, URL,
};
vm.createContext(context);
const top=source.slice(0,source.indexOf('// Handle these forms before'));
const setup=source.slice(source.indexOf('function renderSetupProvider(){'),source.indexOf('/* 2026-12-05：自定义指令'));
vm.runInContext(top+'\n'+setup+'\nthis.test={showApiSetup,handleSettingsPageAction,renderSettings};',context);
context.test.showApiSetup();
assert.match(nodes.onboardingContent.innerHTML,/Go &lt;test&gt;/);
assert.match(nodes.onboardingContent.innerHTML,/继续使用/);
assert.match(nodes.onboardingContent.innerHTML,/添加其他供应商/);
context.test.handleSettingsPageAction('configure-api-setup');
assert.match(nodes.onboardingContent.innerHTML,/选择供应商/);
assert.match(nodes.onboardingContent.innerHTML,/OpenCode Go/);
assert.equal(settingsOpened,false);
context.test.handleSettingsPageAction('setup-back');
assert.match(nodes.onboardingContent.innerHTML,/继续使用/);
context.providerData.configured=[];
context.test.showApiSetup();
assert.match(nodes.onboardingContent.innerHTML,/添加供应商/);
assert.match(nodes.onboardingContent.innerHTML,/跳过/);
context.test.handleSettingsPageAction('configure-api-setup');
assert.match(nodes.onboardingContent.innerHTML,/data-value="glm"/);
assert.match(nodes.onboardingContent.innerHTML,/data-value="minimax"/);
assert.match(nodes.onboardingContent.innerHTML,/data-value="minimax-mplan"/);
nodes.providerForm={dataset:{providerId:'provider-unique-id'},elements:{key:{focus(){}}}};
context.test.handleSettingsPageAction('setup-preset','opencode-go');
assert.match(nodes.onboardingContent.innerHTML,/id="providerForm"/);
assert.match(nodes.onboardingContent.innerHTML,/https:\/\/opencode\.ai\/inference\/go/);
assert.equal(settingsOpened,false);
// GLM / MiniMax / M Plan 带国内/国外站点：先弹出选站菜单，再生成对应 base_url 的表单。
nodes.providerForm={dataset:{providerId:'other-provider'},elements:{key:{focus(){}}}};
context.test.handleSettingsPageAction('setup-preset','glm');
assert.match(menuHtml,/选择站点/);
assert.match(menuHtml,/data-value="glm:cn"/);
assert.match(menuHtml,/data-value="glm:global"/);
assert.match(menuHtml,/open\.bigmodel\.cn/);
assert.match(menuHtml,/api\.z\.ai/);
context.test.handleSettingsPageAction('choose-preset-site','glm:global');
assert.match(nodes.onboardingContent.innerHTML,/id="providerForm"/);
assert.match(nodes.onboardingContent.innerHTML,/https:\/\/api\.z\.ai\/api\/paas\/v4/);
assert.equal(settingsOpened,false);
context.test.handleSettingsPageAction('setup-back');
context.providerData.configured=null;context.test.showApiSetup();
assert.match(nodes.onboardingContent.innerHTML,/无法读取后端供应商配置/);
assert.match(nodes.onboardingContent.innerHTML,/重新读取/);
assert.doesNotMatch(nodes.onboardingContent.innerHTML,/data-do="configure-api-setup"/);
console.log('onboarding contracts: PASS');
