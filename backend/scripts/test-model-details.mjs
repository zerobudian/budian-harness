// Browser-free contracts for the compact picker and its effort slider.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';
const file=path=>fs.readFileSync(fileURLToPath(new URL(path,import.meta.url)),'utf8');
const source=file('../../dist/model-picker.js');
const css=file('../../dist/model-picker.css');
const app=file('../../dist/app.js');
const names=app.slice(app.indexOf('const MODEL_SHORT_NAMES='),app.indexOf('\nfunction renderStrip()'));
const styles={};
const slider={style:{setProperty:(key,value)=>styles[key]=value},classList:{toggle(){}},setAttribute(){},querySelectorAll:()=>[]};
const nodes={effortLabel:{},effortRange:{setAttribute(){}}};
let openedSettings=false;
const ctx={t:s=>s,i18nRegister(){},renderStrip(){},escapeHTML:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),
 icon:()=>'',button:(action,label)=>`<button data-do="${action}">${label}</button>`,
 model:'deepseek-flash',effort:'max',efforts:['low','high','max','ultra'],providers:[],providerIndex:0,
 document:{querySelector:selector=>selector==='.thinking-slider'?slider:null},$:id=>nodes[id],settingsTab:'',renderSettings(){openedSettings=true;},window:{}};
vm.createContext(ctx);
const end=source.lastIndexOf('\nloadProviderData();');assert.ok(end>0);
vm.runInContext(names+'\n'+source.slice(0,end)+'\nthis.api={pickerContents,updatePickerEffort,handleModelPickerAction,providerData,shortModelName};',ctx);
const {pickerContents,updatePickerEffort,handleModelPickerAction,providerData,shortModelName}=ctx.api;
assert.equal(shortModelName('deepseek-flash'),'DeepSeek Flash');
assert.equal(shortModelName('deepseek-v4.1-flash'),'DeepSeek V4.1 Flash');
assert.equal(shortModelName('unknown-model-7'),'unknown-model-7');
providerData.mode='router';providerData.configured=[];
let html=pickerContents({id:'custom',name:'Custom',models:[{id:'deepseek-flash',image:true}]});
assert.ok(html.includes('DeepSeek Flash'));assert.ok(html.includes('data-do="picker-settings"'));assert.ok(!html.includes('picker-details'));
assert.ok(html.includes('--progress:calc(66.66666666666666% - '));
assert.ok(html.includes('--particle-duration:3.33s'));
assert.equal(handleModelPickerAction('picker-settings'),true);assert.equal(openedSettings,true);
providerData.request={}; // Do not replace the fixture selection during strip rendering.
updatePickerEffort(0);assert.equal(styles['--progress'],'calc(0% + 14px)');assert.equal(styles['--particle-duration'],'6.00s');assert.equal(styles['--nebula-hue'],'165.0');
updatePickerEffort(2);assert.match(styles['--progress'],/^calc\(66\.666/);assert.equal(styles['--particle-duration'],'3.33s');assert.equal(styles['--nebula-hue'],'238.3');
updatePickerEffort(3);assert.equal(styles['--progress'],'calc(100% - 14px)');assert.equal(styles['--particle-duration'],'2.00s');assert.equal(styles['--nebula-hue'],'275.0');
assert.match(css,/clip-path:inset\(0 calc\(100% - max\(var\(--progress\),14%\)\) 0 0 round 30px\)/);
assert.match(css,/\.thinking-fill \{ height:100%;width:var\(--progress\);background:#3479e3;/);
assert.match(css,/\.thinking-slider\.is-maximum \.thinking-fill \{ width:100%;background:linear-gradient/);
assert.match(css,/prefers-reduced-motion:reduce/);
console.log('model picker contracts: PASS');
