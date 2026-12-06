// Check send/stop/queue state without launching a browser.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {fileURLToPath} from 'node:url';
const source=fs.readFileSync(fileURLToPath(new URL('../../dist/app.js',import.meta.url)),'utf8');
const body=source.slice(source.indexOf('function updateSendControl(){'),source.indexOf('// 兼容 bridge 存的 epoch'));
const classes=new Set();
const send={classList:{toggle:(name,on)=>on?classes.add(name):classes.delete(name)},setAttribute:(k,v)=>send[k]=v};
const prompt={value:''};
const context={busy:false,refs:[],t:s=>s,icon:s=>s,$:id=>id==='send'?send:prompt};
vm.createContext(context);vm.runInContext(body,context);
context.updateSendControl();assert.equal(send.innerHTML,'send');assert.equal(send['aria-label'],'发送消息');assert.ok(!classes.has('is-stop'));
context.busy=true;context.updateSendControl();assert.equal(send.innerHTML,'stop');assert.equal(send['aria-label'],'停止运行');assert.ok(classes.has('is-stop'));
prompt.value='next';context.updateSendControl();assert.equal(send.innerHTML,'send');assert.equal(send['aria-label'],'追加消息');assert.ok(!classes.has('is-stop'));
prompt.value='';context.refs=[{attachment:true}];context.updateSendControl();assert.equal(send.innerHTML,'send');assert.ok(!classes.has('is-stop'));
console.log('send control states: PASS');
