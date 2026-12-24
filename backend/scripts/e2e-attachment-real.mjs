#!/usr/bin/env node
// Real FastAPI + Chromium integration; no network providers. Run from any cwd:
// node backend/scripts/e2e-attachment-real.mjs
// PLAYWRIGHT_HOME / PLAYWRIGHT_MODULES and BUDIAN_E2E_CHROME override local installation paths;
// otherwise Playwright and Chromium are resolved with local + cache fallbacks.
import {createRequire} from 'node:module';
import {mkdtemp, writeFile, readFile, rm} from 'node:fs/promises';
import {existsSync, readdirSync} from 'node:fs';
import {homedir, tmpdir} from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import assert from 'node:assert/strict';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
function loadPlaywright(){const candidates=[];const seen=new Set();const addDir=(dir)=>{if(!dir)return;const resolved=path.resolve(dir);if(seen.has(resolved))return;seen.add(resolved);candidates.push(createRequire(path.join(resolved,'noop.js')));};addDir(process.env.PLAYWRIGHT_MODULES);addDir(process.env.PLAYWRIGHT_HOME);const self=fileURLToPath(import.meta.url);if(!seen.has(self)){seen.add(self);candidates.push(createRequire(import.meta.url));}addDir('/root/.dsh/profiles/web');const errors=[];for(const req of candidates){try{return req('playwright');}catch(error){errors.push(String(error.message||error).split('\n')[0]);}}throw new Error('无法加载 playwright 模块；请设置 PLAYWRIGHT_HOME（包含 node_modules/playwright 的目录）或 PLAYWRIGHT_MODULES，或在本机/仓库安装 playwright。'+(errors.length?` 尝试记录：${errors.join(' | ')}`:''));}
function resolveChromium(playwright){const candidates=[];if(process.env.BUDIAN_E2E_CHROME)candidates.push(process.env.BUDIAN_E2E_CHROME);try{const bundled=playwright?.chromium?.executablePath?.();if(bundled)candidates.push(bundled);}catch{/* ignore */}const cacheRoots=[process.env.PLAYWRIGHT_BROWSERS_PATH,path.join(homedir(),'.cache','ms-playwright')].filter(Boolean);for(const cacheRoot of [...new Set(cacheRoots)]){let entries=[];try{entries=readdirSync(cacheRoot);}catch{continue;}entries.sort((a,b)=>Number((b.match(/(\d+)$/)||[])[1]||0)-Number((a.match(/(\d+)$/)||[])[1]||0));for(const entry of entries){if(/^chromium-\d+$/.test(entry)){candidates.push(path.join(cacheRoot,entry,'chrome-linux','chrome'));candidates.push(path.join(cacheRoot,entry,'chrome-linux64','chrome'));}else if(/^chromium_headless_shell-\d+$/.test(entry)){candidates.push(path.join(cacheRoot,entry,'chrome-linux','headless_shell'));candidates.push(path.join(cacheRoot,entry,'chrome-linux','chrome-headless-shell'));candidates.push(path.join(cacheRoot,entry,'chrome-headless-shell-linux64','chrome-headless-shell'));}}}candidates.push('/root/.cache/ms-playwright/chromium-1155/chrome-linux/chrome');const tried=[];for(const candidate of candidates){if(!candidate||tried.includes(candidate))continue;tried.push(candidate);try{if(existsSync(candidate))return candidate;}catch{/* ignore */}}throw new Error('找不到 Chromium 可执行文件；请设置 BUDIAN_E2E_CHROME，或确认 Playwright 浏览器已安装（PLAYWRIGHT_BROWSERS_PATH / ~/.cache/ms-playwright）。已尝试：'+tried.join(', '));}
let chromium;let chromePath;
try{const playwright=loadPlaywright();chromium=playwright.chromium;chromePath=resolveChromium(playwright);}catch(error){console.error(`FATAL: ${error.message}`);process.exit(2);}
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII=','base64');
const temp=await mkdtemp(path.join(tmpdir(),'budian-attachment-e2e-'));
const py=`import asyncio, dataclasses, json, os\nfrom pathlib import Path\nfrom budian_harness.app import create_app\nfrom budian_harness.config import Settings\nfrom budian_harness.providers.base import Chunk\nclass Capture:\n name='capture'\n async def stream(self, request):\n  with open(os.environ['CAPTURE'], 'a', encoding='utf8') as f: f.write(json.dumps(dataclasses.asdict(request), ensure_ascii=False)+'\\n')\n  text=str(request.messages[-1].content)\n  if 'HOLD_FOR_QUEUE' in text:\n   while not Path(os.environ['RELEASE']).exists(): await asyncio.sleep(.02)\n   yield Chunk(type='tool_call', tool_call={'index':0,'id':'call1','type':'function','function':{'name':'read_file','arguments':json.dumps({'path':'note.txt'})}})\n  else: yield Chunk(type='text',text='ok')\n  yield Chunk(type='done')\napp=create_app(Settings(data_dir=Path(os.environ['DATA']),provider='mock',api_token=None,serve_ui=True,ui_dir=Path(os.environ['UI']),goal_auto_continue=False), provider=Capture())\n`;
await writeFile(path.join(temp,'fixture.py'),py); await writeFile(path.join(temp,'note.txt'),'tool data');
const port=await new Promise((resolve,reject)=>{const s=createServer();s.on('error',reject);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p));});});
const base=`http://127.0.0.1:${port}`;
const env={PATH:process.env.PATH,HOME:temp,PYTHONPATH:[temp,path.join(root,'backend')].join(':'),DATA:path.join(temp,'data'),UI:path.join(root,'dist'),CAPTURE:path.join(temp,'capture.jsonl'),RELEASE:path.join(temp,'release')};
let server,browser; let log=''; const failures=[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
let cleanupPromise=null;
async function cleanup(){
  if(cleanupPromise)return cleanupPromise;
  cleanupPromise=(async()=>{
    if(browser){const active=browser;browser=null;await active.close().catch(()=>{});}
    if(server&&server.exitCode===null&&server.signalCode===null){
      const exited=new Promise(resolve=>server.once('exit',resolve));
      try{server.kill('SIGTERM');}catch{/* noop */}
      await Promise.race([exited,sleep(5000)]);
      if(server.exitCode===null&&server.signalCode===null){try{server.kill('SIGKILL');}catch{/* noop */}await exited;}
    }
    try{await rm(temp,{recursive:true,force:true});}catch{/* noop */}
  })();
  return cleanupPromise;
}
const onSignal=(signalName)=>{const exitCode=signalName==='SIGINT'?130:143;const force=setTimeout(()=>process.exit(exitCode),6000);cleanup().finally(()=>{clearTimeout(force);process.exit(exitCode);});};
const onSigint=()=>onSignal('SIGINT');
const onSigterm=()=>onSignal('SIGTERM');
process.once('SIGINT',onSigint);
process.once('SIGTERM',onSigterm);
async function eventually(fn,ms=10000){const end=Date.now()+ms;let last;while(Date.now()<end){try{const x=await fn();if(x)return x;}catch(e){last=e;} await sleep(40);}throw last||new Error('timeout');}
async function captures(){return (await readFile(env.CAPTURE,'utf8').catch(()=>'' )).trim().split('\n').filter(Boolean).map(JSON.parse);}
async function captured(marker){return eventually(async()=>{for(const r of await captures())for(const m of r.messages)if(m.role==='user' && JSON.stringify(m.content).includes(marker))return {r,m};});}
function checkPayload(m,text,img){const content=m.content;const s=typeof content==='string'?content:JSON.stringify(content);assert.ok(s.includes(text),`provider text missing ${text}`);if(img){assert.ok(Array.isArray(content),'image message is not multimodal');const images=content.filter(c=>c.type==='image_url');assert.ok(images.some(c=>Buffer.from(c.image_url.url.split(',')[1],'base64').equals(png)),'provider image bytes differ');}}
async function run(name,fn){try{await fn();console.log('PASS '+name);}catch(e){failures.push(name);console.log('FAIL '+name+': '+e.stack);}}
async function pageSetup(){const page=await browser.newPage();await page.route('**/*',route=>route.request().url().startsWith(base+'/')?route.continue():route.abort());await page.addInitScript(()=>localStorage.setItem('budian-onboarded','true'));await page.goto(base);await page.waitForFunction(()=>typeof window.send==='function' && document.querySelector('#prompt'));await page.waitForFunction(()=>document.querySelectorAll('#sessions [data-do="session"]').length>0,null,{timeout:10000});return page;}
async function send(page,text){await page.locator('#prompt').fill(text);await page.locator('#send').click();}
async function main(){server=spawn(process.env.BUDIAN_E2E_PYTHON||path.join(root,'backend/.venv/bin/python'),['-m','uvicorn','fixture:app','--host','127.0.0.1','--port',String(port),'--log-level','warning'],{cwd:temp,env,stdio:['ignore','pipe','pipe']});server.stdout.on('data',x=>log+=x);server.stderr.on('data',x=>log+=x);await eventually(async()=>{if(server.exitCode!==null)throw new Error('server exited: '+log);return (await fetch(base+'/api/health')).ok;});browser=await chromium.launch({executablePath:chromePath,args:['--no-sandbox','--disable-dev-shm-usage']});
await run('picker text/image unicode and spaces reach provider',async()=>{const p=await pageSetup();try{await p.locator('#attachment').setInputFiles([{name:'笔记 space.txt',mimeType:'text/plain',buffer:Buffer.from('PICKER-byte-内容-92')},{name:'图片 space.png',mimeType:'image/png',buffer:png}]);await send(p,'PICKER-marker');const {m}=await captured('PICKER-marker');checkPayload(m,'PICKER-byte-内容-92',true);assert.ok(JSON.stringify(m.content).includes('笔记 space.txt'));}finally{await p.close();}});
await run('drag text/image reach provider',async()=>{const p=await pageSetup();try{await p.locator('#prompt').evaluate((el,data)=>{const dt=new DataTransfer();dt.items.add(new File(['DROP-byte-内容-42'],'拖入 space.txt',{type:'text/plain'}));dt.items.add(new File([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],'拖入 space.png',{type:'image/png'}));for(const type of ['dragover','drop'])el.dispatchEvent(new DragEvent(type,{bubbles:true,cancelable:true,dataTransfer:dt}));},png.toString('base64'));await send(p,'DROP-marker');const {m}=await captured('DROP-marker');checkPayload(m,'DROP-byte-内容-42',true);assert.ok(JSON.stringify(m.content).includes('拖入 space.txt'));}finally{await p.close();}});
await run('busy queue text/image reach subsequent provider request',async()=>{const p=await pageSetup();try{await send(p,'HOLD_FOR_QUEUE');await captured('HOLD_FOR_QUEUE');await p.locator('#attachment').setInputFiles([{name:'queue space.txt',mimeType:'text/plain',buffer:Buffer.from('QUEUE-byte-88')},{name:'queue.png',mimeType:'image/png',buffer:png}]);const response=p.waitForResponse(r=>/\/messages$/.test(r.url())&&r.request().method()==='POST');await send(p,'QUEUE-marker');assert.equal((await response).status(),202);await writeFile(env.RELEASE,'release');const {m}=await captured('QUEUE-marker');checkPayload(m,'QUEUE-byte-88',true);}finally{await writeFile(env.RELEASE,'release');await p.close();}});
await run('session switch during pending upload cannot send into another session',async()=>{const p=await pageSetup();try{const sessions=await (await fetch(base+'/api/sessions')).json();assert.ok(sessions.sessions.length>=2,'need two existing sessions');await p.locator('#sessions [data-do="session"]').first().click();await sleep(500);const origin=await p.evaluate(()=>active);assert.ok(origin,'missing active session');let release;const gate=new Promise(r=>release=r);let started;const begun=new Promise(r=>started=r);await p.route('**/api/uploads',async route=>{started();await gate;await route.continue();});await p.locator('#attachment').setInputFiles({name:'slow 切换.txt',mimeType:'text/plain',buffer:Buffer.from('RACE-byte-17')});await begun;await send(p,'RACE-marker');const selected=await p.locator('#sessions [data-do="session"]').count();assert.ok(selected>=2);await p.locator('#sessions [data-do="session"]').last().click();await p.waitForFunction(old=>active!==old,origin,{timeout:5000});release();await sleep(1000);assert.ok(!(await captures()).some(r=>JSON.stringify(r.messages).includes('RACE-marker')),'pending message crossed session boundary');}finally{await p.close();}});
}
try{await main();}catch(e){failures.push('harness');console.error('FAIL harness:',e.stack,log);}finally{process.off('SIGINT',onSigint);process.off('SIGTERM',onSigterm);await cleanup();}
console.log(`${failures.length} failure(s)`);if(failures.length)process.exitCode=1;
