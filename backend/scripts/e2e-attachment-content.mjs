#!/usr/bin/env node
/*
 * Isolated attachment regression: node backend/scripts/e2e-attachment-content.mjs
 * Optional PLAYWRIGHT_HOME (directory containing node_modules/playwright) and
 * BUDIAN_E2E_CHROME (Chromium executable). Serves dist on an ephemeral loopback
 * port; all /api calls are local mocks, never a provider or a real backend.
 * Failures mean attachment bytes/content did not reach the message request,
 * not merely that a filename chip appeared. No files are written by this test.
 */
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
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII=', 'base64');
const content = 'attachment-content-SENTINEL-97d1\nsecond line\n';
const requests = [];
const statuses = [];
const uploads = [];
const sessions = [];
const messageCounts = new Map();
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png' };
const server = createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://localhost');
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const raw = Buffer.concat(chunks);
    const json = (data, status = 200) => { res.writeHead(status, { 'content-type': 'application/json' }); res.end(JSON.stringify(data)); };
    if (url.pathname.startsWith('/api/')) {
      if (url.pathname === '/api/health') return json({ ok: true });
      if (url.pathname === '/api/models') return json({ models: [] });
      if (url.pathname === '/api/providers') return json({ providers: [] });
      if (url.pathname === '/api/sessions' && req.method === 'GET') return json({ sessions });
      if (url.pathname === '/api/sessions' && req.method === 'POST') {
        const s = { id: `mock-${sessions.length + 1}`, title: JSON.parse(raw).title || 'Mock', mode: 'agent' };
        sessions.push(s); return json(s);
      }
      if (url.pathname === '/api/uploads' && req.method === 'POST') {
        const upload = { raw, path: `/mock-upload/${uploads.length + 1}.png` };
        uploads.push(upload);
        if (raw.includes(Buffer.from('slow-'))) await new Promise(resolve => setTimeout(resolve, 300));
        return json({ path: upload.path });
      }
      if (/^\/api\/sessions\/[^/]+\/messages$/.test(url.pathname) && req.method === 'POST') {
        const count = (messageCounts.get(url.pathname) || 0) + 1;
        messageCounts.set(url.pathname, count);
        const status = count === 1 ? 200 : 202;
        requests.push(JSON.parse(raw)); statuses.push(status);
        return json({ message_id: `msg-${requests.length}` }, status);
      }
      if (url.pathname.endsWith('/queue')) return json({ messages: [] });
      if (/^\/api\/sessions\/[^/]+$/.test(url.pathname)) return json(sessions.find(s => url.pathname.endsWith('/' + s.id)) || {});
      return json({});
    }
    const name = url.pathname === '/' ? '/index.html' : url.pathname;
    const file = path.resolve(root, 'dist', '.' + name);
    if (!file.startsWith(path.join(root, 'dist') + path.sep)) { res.writeHead(403).end(); return; }
    const data = await readFile(file);
    res.writeHead(200, { 'content-type': mime[path.extname(file)] || 'application/octet-stream' }); res.end(data);
  } catch (error) { res.writeHead(404).end(String(error)); }
});
server.on('upgrade', (_req, socket) => socket.destroy());
const failures = [];
let browser;
function verify(name, fn) {
  try { fn(); console.log(`PASS ${name}`); }
  catch (error) { failures.push(name); console.log(`FAIL ${name}: ${error.message}`); }
}
async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  browser = await chromium.launch({ executablePath: chrome, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  async function setup() {
    const page = await browser.newPage();
    await page.route('**/*', route => route.request().url().startsWith(base + '/') ? route.continue() : route.abort());
    await page.addInitScript(() => localStorage.setItem('budian-onboarded', 'true'));
    await page.goto(base, { waitUntil: 'load' });
    await page.waitForFunction(() => typeof window.send === 'function' && document.querySelector('#prompt'));
    // The health + session boot must finish before interacting with the UI.
    await page.waitForFunction(() => document.querySelectorAll('#sessions [data-do="session"]').length > 0, null, { timeout: 10000 });
    return page;
  }
  async function send(page, text) {
    const before = requests.length;
    if (text !== null) await page.locator('#prompt').fill(text);
    await page.locator('#send').click();
    await page.waitForFunction(n => performance.getEntriesByType('resource').filter(e => /\/messages$/.test(e.name)).length >= n, 1, { timeout: 10000 }).catch(() => {});
    for (let i = 0; i < 100 && requests.length === before; i++) await new Promise(r => setTimeout(r, 50));
    assert.ok(requests.length > before, 'no message POST observed');
    return requests.at(-1);
  }
  function attachedBytes(body, name, expected) {
    const ref = body.attachments?.find(item => item.name === name);
    assert.ok(ref, `missing attachment ${name}: ${JSON.stringify(body)}`);
    const upload = uploads.find(item => item.path === ref.path);
    assert.ok(upload?.raw.includes(expected), `uploaded bytes missing for ${name}`);
  }
  async function run(name, fn) {
    try { await fn(); } catch (error) { failures.push(name + ' setup'); console.log(`FAIL ${name} setup: ${error.message}`); }
  }
  await run('picker text', async () => {
    const page = await setup();
    try {
      await page.locator('#attachment').setInputFiles({ name: 'notes with spaces.txt', mimeType: 'text/plain', buffer: Buffer.from(content) });
      const body = await send(page, 'picker text');
      verify('picker text uploaded bytes match structured reference', () => attachedBytes(body, 'notes with spaces.txt', Buffer.from(content)));
    } finally { await page.close(); }
  });
  await run('picker image and queue', async () => {
    const page = await setup();
    try {
      const before = uploads.length;
      await page.locator('#attachment').setInputFiles({ name: 'tiny image.png', mimeType: 'image/png', buffer: png });
      for (let i = 0; i < 100 && uploads.length === before; i++) await new Promise(r => setTimeout(r, 50));
      await page.waitForTimeout(150); // allow the upload response to populate pendingImages
      const body = await send(page, 'picker image');
      verify('picker image bytes uploaded', () => assert.ok(uploads.at(-1)?.raw.includes(png)));
      verify('picker image upload path reaches message payload', () => assert.ok(body.images?.includes(uploads.at(-1)?.path), `payload: ${JSON.stringify(body)}`));
      const previousUploads = uploads.length;
      await page.locator('#attachment').setInputFiles([
        { name: 'queued notes.txt', mimeType: 'text/plain', buffer: Buffer.from(content) },
        { name: 'queued image.png', mimeType: 'image/png', buffer: png },
      ]);
      for (let i = 0; i < 100 && uploads.length === previousUploads; i++) await new Promise(r => setTimeout(r, 50));
      await page.waitForTimeout(150);
      const queued = await send(page, 'queued message');
      verify('busy queue receives mocked 202 response', () => assert.equal(statuses.at(-1), 202));
      verify('busy queue carries image bytes via uploaded path', () => assert.ok(uploads.length > previousUploads && uploads.at(-1).raw.includes(png) && queued.images?.includes(uploads.at(-1).path), `payload: ${JSON.stringify(queued)}`));
      verify('busy queue carries text upload reference and bytes', () => attachedBytes(queued, 'queued notes.txt', Buffer.from(content)));
    } finally { await page.close(); }
  });
  await run('slow duplicate uploads', async () => {
    const page = await setup();
    try {
      const start = uploads.length;
      await page.locator('#attachment').setInputFiles([
        { name: 'slow-笔记.txt', mimeType: 'text/plain', buffer: Buffer.from('first unique bytes') },
        { name: 'slow-笔记.txt', mimeType: 'text/plain', buffer: Buffer.from('second unique bytes') },
      ]);
      const body = await send(page, 'send immediately');
      verify('send waits for duplicate unicode attachments and preserves both byte streams', () => {
        assert.equal(body.attachments?.length, 2);
        assert.equal(body.attachments[0].name, 'slow-笔记.txt');
        assert.notEqual(body.attachments[0].path, body.attachments[1].path);
        const first = uploads.slice(start).find(u => u.path === body.attachments[0].path);
        const second = uploads.slice(start).find(u => u.path === body.attachments[1].path);
        assert.ok(first?.raw.includes(Buffer.from('first unique bytes')));
        assert.ok(second?.raw.includes(Buffer.from('second unique bytes')));
      });
    } finally { await page.close(); }
  });
  await run('drop text and image', async () => {
    const page = await setup();
    try {
      const before = uploads.length;
      await page.locator('#prompt').fill('drop files ');
      await page.locator('#prompt').evaluate((el, data) => {
        const dt = new DataTransfer();
        dt.items.add(new File([data.text], 'drop with spaces.txt', { type: 'text/plain' }));
        dt.items.add(new File([Uint8Array.from(atob(data.png), c => c.charCodeAt(0))], 'drop tiny.png', { type: 'image/png' }));
        for (const type of ['dragover', 'drop']) el.dispatchEvent(new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: dt }));
      }, { text: content, png: png.toString('base64') });
      await page.waitForTimeout(150);
      const body = await send(page, null);
      verify('drop text uploaded bytes match structured reference', () => attachedBytes(body, 'drop with spaces.txt', Buffer.from(content)));
      verify('drop image bytes uploaded and path reaches message payload', () => assert.ok(uploads.length > before && uploads.at(-1).raw.includes(png) && body.images?.includes(uploads.at(-1).path), `payload: ${JSON.stringify(body)}; uploads=${uploads.length - before}`));
    } finally { await page.close(); }
  });
}
try { await main(); } catch (error) { failures.push('harness'); console.error('FAIL harness:', error); }
finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
console.log(`\n${failures.length} failure(s)`);
if (failures.length) process.exitCode = 1;
