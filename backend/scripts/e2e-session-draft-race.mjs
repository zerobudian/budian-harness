#!/usr/bin/env node
// Isolated browser regression; mock API gates session creation explicitly.
import { createRequire } from 'node:module';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { existsSync, readdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');

function loadPlaywright() {
  const candidates = [];
  const seen = new Set();
  const addDir = (dir) => {
    if (!dir) return;
    const resolved = path.resolve(dir);
    if (seen.has(resolved)) return;
    seen.add(resolved);
    candidates.push(createRequire(path.join(resolved, 'noop.js')));
  };
  addDir(process.env.PLAYWRIGHT_MODULES);
  addDir(process.env.PLAYWRIGHT_HOME);
  const self = fileURLToPath(import.meta.url);
  if (!seen.has(self)) {
    seen.add(self);
    candidates.push(createRequire(import.meta.url));
  }
  addDir('/root/.dsh/profiles/web');
  const errors = [];
  for (const req of candidates) {
    try {
      return req('playwright');
    } catch (error) {
      errors.push(String(error.message || error).split('\n')[0]);
    }
  }
  throw new Error(
    '无法加载 playwright 模块；请设置 PLAYWRIGHT_HOME（包含 node_modules/playwright 的目录）或 PLAYWRIGHT_MODULES，或在本机/仓库安装 playwright。' +
    (errors.length ? ` 尝试记录：${errors.join(' | ')}` : '')
  );
}

function resolveChromium(playwright) {
  const candidates = [];
  if (process.env.BUDIAN_E2E_CHROME) candidates.push(process.env.BUDIAN_E2E_CHROME);
  try {
    const bundled = playwright?.chromium?.executablePath?.();
    if (bundled) candidates.push(bundled);
  } catch { /* ignore */ }
  const cacheRoots = [process.env.PLAYWRIGHT_BROWSERS_PATH, path.join(os.homedir(), '.cache', 'ms-playwright')].filter(Boolean);
  for (const cacheRoot of [...new Set(cacheRoots)]) {
    let entries = [];
    try { entries = readdirSync(cacheRoot); } catch { continue; }
    entries.sort((a, b) => {
      const na = Number((a.match(/(\d+)$/) || [])[1] || 0);
      const nb = Number((b.match(/(\d+)$/) || [])[1] || 0);
      return nb - na;
    });
    for (const entry of entries) {
      if (/^chromium-\d+$/.test(entry)) {
        candidates.push(path.join(cacheRoot, entry, 'chrome-linux', 'chrome'));
        candidates.push(path.join(cacheRoot, entry, 'chrome-linux64', 'chrome'));
      } else if (/^chromium_headless_shell-\d+$/.test(entry)) {
        candidates.push(path.join(cacheRoot, entry, 'chrome-linux', 'headless_shell'));
        candidates.push(path.join(cacheRoot, entry, 'chrome-linux', 'chrome-headless-shell'));
        candidates.push(path.join(cacheRoot, entry, 'chrome-headless-shell-linux64', 'chrome-headless-shell'));
      }
    }
  }
  candidates.push('/root/.cache/ms-playwright/chromium-1155/chrome-linux/chrome');
  const tried = [];
  for (const candidate of candidates) {
    if (!candidate || tried.includes(candidate)) continue;
    tried.push(candidate);
    try { if (existsSync(candidate)) return candidate; } catch { /* ignore */ }
  }
  throw new Error(
    '找不到 Chromium 可执行文件；请设置 BUDIAN_E2E_CHROME，或确认 Playwright 浏览器已安装（PLAYWRIGHT_BROWSERS_PATH / ~/.cache/ms-playwright）。已尝试：' +
    tried.join(', ')
  );
}

let chromium;
let chrome;
try {
  const playwright = loadPlaywright();
  chromium = playwright.chromium;
  chrome = resolveChromium(playwright);
} catch (error) {
  console.error(`FATAL: ${error.message}`);
  process.exit(2);
}
const mime = { '.html':'text/html', '.js':'text/javascript', '.css':'text/css', '.svg':'image/svg+xml' };
let gate, gateSeen, release, seen, nextId = 0;
const messages = [], uploads = [];
function arm() {
  gate = new Promise(resolve => { release = resolve; });
  gateSeen = new Promise(resolve => { seen = resolve; });
}
const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://localhost');
    const parts = []; for await (const part of req) parts.push(part);
    const raw = Buffer.concat(parts);
    const json = data => { res.writeHead(200, {'content-type':'application/json'}); res.end(JSON.stringify(data)); };
    if (url.pathname.startsWith('/api/')) {
      if (url.pathname === '/api/health') return json({ok:true});
      if (url.pathname === '/api/models') return json({models:[]});
      if (url.pathname === '/api/providers') return json({providers:[]});
      if (url.pathname === '/api/sessions' && req.method === 'GET') return json({sessions:[{id:'existing',title:'Existing',mode:'agent'}]});
      if (url.pathname === '/api/sessions' && req.method === 'POST') {
        const id = `created-${++nextId}`; seen(); await gate;
        return json({id,title:JSON.parse(raw).title || 'New',mode:'agent'});
      }
      if (url.pathname === '/api/uploads') { const upload = {raw,path:`/upload/${uploads.length + 1}`}; uploads.push(upload); return json({path:upload.path}); }
      if (/^\/api\/sessions\/[^/]+\/messages$/.test(url.pathname) && req.method === 'POST') {
        messages.push({url:url.pathname,body:JSON.parse(raw)}); return json({message_id:'message-1'});
      }
      if (url.pathname.endsWith('/queue')) return json({messages:[]});
      return json({});
    }
    const name = url.pathname === '/' ? '/index.html' : url.pathname;
    const file = path.resolve(root,'dist','.'+name);
    if (!file.startsWith(path.join(root,'dist')+path.sep)) { res.writeHead(403).end(); return; }
    const data = await readFile(file); res.writeHead(200,{'content-type':mime[path.extname(file)] || 'application/octet-stream'}); res.end(data);
  } catch (error) { res.writeHead(500).end(String(error)); }
});
server.on('upgrade', (_req,socket) => socket.destroy());
let browser;
let cleanupPromise = null;
async function cleanup() {
  if (cleanupPromise) return cleanupPromise;
  cleanupPromise = (async () => {
    if (browser) {
      const active = browser;
      browser = null;
      await active.close().catch(() => {});
    }
    await new Promise((resolve) => server.close(() => resolve()));
  })();
  return cleanupPromise;
}
const onSignal = (signalName) => {
  const exitCode = signalName === 'SIGINT' ? 130 : 143;
  const force = setTimeout(() => process.exit(exitCode), 6000);
  cleanup().finally(() => {
    clearTimeout(force);
    process.exit(exitCode);
  });
};
const onSigint = () => onSignal('SIGINT');
const onSigterm = () => onSignal('SIGTERM');
process.once('SIGINT', onSigint);
process.once('SIGTERM', onSigterm);
try {
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({executablePath:chrome,args:['--no-sandbox','--disable-dev-shm-usage']});
  async function setup() {
    const page = await browser.newPage();
    await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
    await page.addInitScript(() => localStorage.setItem('budian-onboarded','true'));
    await page.goto(base);
    await page.waitForFunction(() => String(window.send).includes('bridgeSend') && document.querySelector('[data-do="session"][data-value="existing"]'));
    return page;
  }
  async function attach(page, name, content) {
    await page.locator('#attachment').setInputFiles({name,mimeType:'text/plain',buffer:Buffer.from(content)});
    await page.waitForFunction(name => window.eval('refs').some(r => r.name === name && r.path), name);
  }
  async function switchExisting(page) {
    await page.locator('[data-do="session"][data-value="existing"]').first().click();
    await page.waitForFunction(() => window.eval('active === "existing" && !isHome'));
  }
  async function state(page) {
    return page.evaluate(() => ({active:window.eval('active'),home:window.eval('isHome'),prompt:document.querySelector('#prompt').value,refs:window.eval('refs').map(r => r.name || r)}));
  }
  arm();
  const first = await setup();
  await attach(first,'home.txt','HOME-CONTENT');
  await first.locator('#prompt').fill('home message');
  await first.locator('#send').click();
  await gateSeen;
  await switchExisting(first);
  await first.locator('#prompt').fill('other draft');
  await attach(first,'other.txt','OTHER-CONTENT');
  release();
  await first.waitForFunction(() => performance.getEntriesByType('resource').some(e => /\/created-1\/messages$/.test(e.name)));
  assert.deepEqual(await state(first),{active:'existing',home:false,prompt:'other draft',refs:['other.txt']});
  assert.equal(messages.length,1);
  assert.equal(messages[0].url,'/api/sessions/created-1/messages');
  assert.equal(messages[0].body.text,'home message');
  assert.equal(messages[0].body.attachments[0].name,'home.txt');
  assert.ok(uploads.find(u => u.path === messages[0].body.attachments[0].path).raw.includes(Buffer.from('HOME-CONTENT')));
  console.log('PASS gated home send preserves switched draft and sends original attachment');
  await first.close();

  arm();
  const second = await setup();
  await attach(second,'home-new.txt','HOME-NEW');
  await second.locator('#prompt').fill('home new draft');
  await second.evaluate(() => { window.raceNewSession = window.newSession(true); });
  await gateSeen;
  await switchExisting(second);
  await second.locator('#prompt').fill('other new draft');
  await attach(second,'other-new.txt','OTHER-NEW');
  release();
  await second.evaluate(() => window.raceNewSession);
  assert.deepEqual(await state(second),{active:'existing',home:false,prompt:'other new draft',refs:['other-new.txt']});
  await second.locator('[data-do="home"]').first().click();
  assert.deepEqual(await state(second),{active:'existing',home:true,prompt:'home new draft',refs:['home-new.txt']});
  console.log('PASS gated new session preserves both drafts');
  await second.close();
} catch (error) { console.error(error); process.exitCode = 1; }
finally {
  if (release) release();
  process.off('SIGINT', onSigint);
  process.off('SIGTERM', onSigterm);
  await cleanup();
}
