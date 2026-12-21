#!/usr/bin/env node
// Browser regression against the real bridge and an isolated, in-memory API.
import { createRequire } from 'node:module';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const require = createRequire(path.join(process.env.PLAYWRIGHT_HOME || '/root/.dsh/profiles/web', 'noop.js'));
const { chromium } = require('playwright');
const chrome = process.env.BUDIAN_E2E_CHROME || '/root/.cache/ms-playwright/chromium-1155/chrome-linux/chrome';
const mime = { '.html':'text/html', '.js':'text/javascript', '.css':'text/css', '.svg':'image/svg+xml' };
const requests = [];
let queued = [{ id:'queued-1', text:'A queued message', status:'queued' }];
let promoteStatus = null;
let promoteBody = null;
let promotedId = null;
const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://localhost');
    if (url.pathname.startsWith('/api/')) {
      requests.push({ method:req.method, path:url.pathname });
      const json = data => { res.writeHead(200, {'content-type':'application/json'}); res.end(JSON.stringify(data)); };
      if (url.pathname === '/api/health') return json({ok:true});
      if (url.pathname === '/api/models') return json({models:[]});
      if (url.pathname === '/api/providers') return json({providers:[]});
      if (url.pathname === '/api/sessions' && req.method === 'GET') return json({sessions:[{id:'initial',title:'Initial',mode:'agent'},{id:'existing',title:'Existing',mode:'agent'}]});
      if (url.pathname === '/api/sessions/existing/queue' && req.method === 'GET') return json({messages:queued});
      if (/^\/api\/sessions\/existing\/queue\/[^/]+\/promote$/.test(url.pathname) && req.method === 'POST') {
        // 模拟原子提升成功：该条从队列移除（真实后端会标记 sent 并起运行）
        promotedId = url.pathname.split('/')[5] || null;
        queued = queued.filter(item => !url.pathname.includes(item.id));
        promoteStatus = 200;
        promoteBody = {ok:true, promoted:true, queue_id:'queued-1', status:'sent'};
        return json(promoteBody);
      }
      // Mutations must never occur in this test. Return a response so a faulty
      // implementation can finish, while retaining the evidence in requests.
      return json({});
    }
    const name = url.pathname === '/' ? '/index.html' : url.pathname;
    const file = path.resolve(root, 'dist', '.' + name);
    if (!file.startsWith(path.join(root, 'dist') + path.sep)) { res.writeHead(403).end(); return; }
    const data = await readFile(file);
    res.writeHead(200, {'content-type':mime[path.extname(file)] || 'application/octet-stream'}).end(data);
  } catch (error) { res.writeHead(500).end(String(error)); }
});
server.on('upgrade', (_req, socket) => socket.destroy());
let browser;
try {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({executablePath:chrome,args:['--no-sandbox','--disable-dev-shm-usage']});
  for (const [lang, expected] of [
    ['zh', '立即发送暂不可用；消息仍保留在队列中。'],
    ['en', 'Send now is temporarily unavailable; the message remains queued.'],
  ]) {
    // 每轮语言独立状态：上一轮 promote 已消费 queued，不重置会让 en 轮 GET 为空并超时。
    queued = [{ id:'queued-1', text:'A queued message', status:'queued' }];
    promoteStatus = null;
    promoteBody = null;
    promotedId = null;
    requests.length = 0;
    const page = await browser.newPage();
    await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
    await page.addInitScript(language => {
      localStorage.setItem('budian-onboarded','true');
      localStorage.setItem('budian-lang', language);
      // A local fake stream lets the real bridge receive an active-run event.
      window.testSockets = [];
      window.WebSocket = class {
        constructor(url) { this.url = url; window.testSockets.push(this); }
        close() {}
        send() {}
      };
    }, lang);
    await page.goto(base);
    await page.waitForFunction(() => String(window.send).includes('bridgeSend') && document.querySelector('[data-do="session"][data-value="existing"]'));
    await page.locator('[data-do="session"][data-value="existing"]').first().click();
    const message = page.locator('.queue-item').filter({hasText:'A queued message'});
    await message.waitFor();
    assert.equal(await message.count(), 1, 'one authoritative queued message is rendered');
    await page.evaluate(() => {
      const socket = window.testSockets.findLast(s => s.url.includes('/ws/sessions/existing?'));
      if (!socket || !socket.onmessage) throw new Error('real bridge did not connect to the mocked stream');
      socket.onmessage({data:JSON.stringify({type:'run.started',seq:1,data:{run_id:'run-1'}})});
    });
    await page.waitForFunction(() => window.eval('busy === true'));
    const start = requests.length;
    await message.locator('[data-do="queue-send"]').click();
    // 「立即发送」现在走原子提升端点：只允许一次 POST /queue/{id}/promote，
    // 绝不允许 DELETE 队列项、取消运行或重发消息文本（那会丢附件/丢消息）。
    await page.waitForTimeout(1200);
    const after = requests.slice(start);
    const promote = after.filter(r => r.method === 'POST' && /\/queue\/[^/]+\/promote$/.test(r.path));
    assert.equal(promote.length, 1, `expected exactly one promote POST, got ${JSON.stringify(after)}`);
    assert.equal(promote[0].path, '/api/sessions/existing/queue/queued-1/promote',
      `promote must target the queue id, got ${promote[0].path}`);
    assert.deepEqual(
      after.filter(r => r.method === 'DELETE' || /\/cancel(?:\/|$)/.test(r.path) || (r.method === 'POST' && /\/messages$/.test(r.path))),
      [],
      'Send now must not delete, cancel a run, or re-post the message',
    );
    assert.equal(promoteStatus, 200, `promote must succeed (status=${promoteStatus})`);
    assert.equal(promoteBody?.ok, true, `promote response must report ok: ${JSON.stringify(promoteBody)}`);
    assert.equal(promoteBody?.promoted, true, `promote response must report promoted: ${JSON.stringify(promoteBody)}`);
    assert.equal(promotedId, 'queued-1', `promote must target queued-1, got ${promotedId}`);
    assert.deepEqual(queued, [], 'server-side queued message must be consumed by promote');
    await page.waitForFunction(() => !document.querySelector('.queue-item'), null, { timeout: 3000 });
    await page.waitForFunction(
      () => /插话已立即发送|Interjection sent immediately/.test(document.querySelector('#toast')?.textContent || ''),
      null,
      { timeout: 3000 },
    );
    console.log(`PASS ${lang}: single atomic promote by queue id; no DELETE, cancel, or re-post`);
    await page.close();
  }
} catch (error) { console.error(error); process.exitCode = 1; }
finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
