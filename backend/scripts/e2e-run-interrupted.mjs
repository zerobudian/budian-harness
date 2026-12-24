#!/usr/bin/env node
/**
 * Fix-3 回归：启动恢复写入的 run.interrupted 必须把前端从 busy 里放出来。
 *
 * 场景（与真实故障一致）：
 *   1. 数据库里留下一个 status='running' 的孤儿 run（模拟进程被杀）；
 *   2. 启动 mock 后端 → lifespan reconciliation 追加 run.interrupted；
 *   3. 浏览器连上 WS，回放 run.started → run.interrupted；
 *   4. 页面必须清掉 busy：发送键不再是「停止」，会话可以切换，新消息能 POST。
 *
 * 自托管：临时 data-dir + 端口 8862（可用 BUDIAN_E2E_INTERRUPTED_PORT 覆盖），
 * 不碰用户的 8787，也不调用真实模型。
 *
 * 用法：
 *   node backend/scripts/e2e-run-interrupted.mjs
 * 环境变量：
 *   BUDIAN_E2E_INTERRUPTED_PORT  默认 8862
 *   BUDIAN_E2E_PYTHON            默认 backend/.venv/bin/python
 *   BUDIAN_E2E_CHROME            Chromium 路径（否则自动探测）
 *   PLAYWRIGHT_HOME / PLAYWRIGHT_MODULES  Playwright 模块目录（否则本地/兜底解析）
 *   BUDIAN_E2E_EVIDENCE          截图/结果目录（默认 <系统临时目录>/budian-e2e-evidence）
 * 退出码：0 全部通过；1 断言失败；2 环境/启动失败。
 */
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, mkdirSync, readdirSync, writeFileSync, openSync, closeSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const BACKEND = path.join(REPO, 'backend');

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

const PORT = Number(process.env.BUDIAN_E2E_INTERRUPTED_PORT || 8862);
const BASE = `http://127.0.0.1:${PORT}`;
const PY = process.env.BUDIAN_E2E_PYTHON || path.join(BACKEND, '.venv', 'bin', 'python');
const CLI = path.join(BACKEND, '.venv', 'bin', 'budian-harness');
const EVIDENCE = process.env.BUDIAN_E2E_EVIDENCE || path.join(os.tmpdir(), 'budian-e2e-evidence');
const SESSION_TITLE = 'restart-recovered';

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail: String(detail || '') });
  console.log(`${ok ? '[PASS]' : '[FAIL]'} ${name}${detail ? ' :: ' + detail : ''}`);
}

function health() {
  return fetch(BASE + '/api/health', { signal: AbortSignal.timeout(1000) })
    .then((response) => (response.ok ? response.json() : null))
    .catch(() => null);
}

const SEED = `
import json, sys
from pathlib import Path
from budian_harness.store import EventStore

db, workspace = Path(sys.argv[1]), sys.argv[2]
store = EventStore(db)
session = store.create_session(title=${JSON.stringify(SESSION_TITLE)}, workspace=workspace, mode="full")
run = store.create_run(session["id"], model="mock-model", effort="high")
store.append_event(session["id"], "run.started", {
    "run_id": run["id"],
    "model": "mock-model",
    "effort": "high",
    "mode": "full",
    "user_message_id": None,
    "command": None,
    "plan_mode": False,
})
print(json.dumps({"session_id": session["id"], "run_id": run["id"]}))
`;

let server = null;
let browser = null;
let tmpRoot = null;
let cleanupPromise = null;

async function cleanup() {
  if (cleanupPromise) return cleanupPromise;
  cleanupPromise = (async () => {
    if (browser) {
      const active = browser;
      browser = null;
      try { await active.close(); } catch (_) { /* noop */ }
    }
    if (server && server.exitCode === null && server.signalCode === null) {
      try { server.kill('SIGTERM'); } catch (_) { /* noop */ }
      const exited = await Promise.race([
        new Promise((resolve) => server.once('exit', () => resolve(true))),
        sleep(3000).then(() => false),
      ]);
      if (!exited) {
        try { server.kill('SIGKILL'); } catch (_) { /* noop */ }
      }
    }
    if (tmpRoot) {
      try { rmSync(tmpRoot, { recursive: true, force: true }); } catch (_) { /* noop */ }
      tmpRoot = null;
    }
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
const removeSignals = () => {
  process.off('SIGINT', onSigint);
  process.off('SIGTERM', onSigterm);
};

async function main() {
  mkdirSync(EVIDENCE, { recursive: true });
  if (await health()) {
    throw new Error(`port ${PORT} is already serving a backend; set BUDIAN_E2E_INTERRUPTED_PORT`);
  }
  tmpRoot = mkdtempSync(path.join(os.tmpdir(), 'budian-e2e-interrupted-'));
  const dataDir = path.join(tmpRoot, 'data');
  const workspace = path.join(tmpRoot, 'workspace');
  mkdirSync(workspace, { recursive: true });
  const dbPath = path.join(dataDir, 'harness.sqlite3');
  mkdirSync(dataDir, { recursive: true });

  const seeded = JSON.parse(execFileSync(
    PY,
    ['-c', SEED, dbPath, workspace],
    { cwd: BACKEND, encoding: 'utf8' },
  ).trim().split('\n').pop());
  console.log(`[NOTE] seeded orphan run ${seeded.run_id} in session ${seeded.session_id}`);

  const logPath = path.join(EVIDENCE, '24-run-interrupted-backend.log');
  const logFd = openSync(logPath, 'a');
  server = spawn(CLI, ['--mock', '--data-dir', dataDir, '--port', String(PORT)], {
    cwd: BACKEND,
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', logFd, logFd],
  });
  closeSync(logFd);

  const deadline = Date.now() + 30000;
  let alive = null;
  while (Date.now() < deadline) {
    alive = await health();
    if (alive && alive.ok === true) break;
    if (server.exitCode !== null) throw new Error(`backend exited early (${server.exitCode}); see ${logPath}`);
    await sleep(120);
  }
  if (!alive || alive.ok !== true) throw new Error(`backend did not become healthy; see ${logPath}`);
  check('mock 后端启动于 8862', Boolean(alive) && alive.ok === true, BASE);

  const replay = await fetch(
    `${BASE}/api/sessions/${seeded.session_id}/events?after=0&limit=50`,
  ).then((response) => response.json());
  const types = (replay.events || []).map((event) => event.type);
  check(
    '启动恢复已写入 run.interrupted（run.started 在前）',
    types.includes('run.started') && types.indexOf('run.interrupted') > types.indexOf('run.started'),
    types.join(','),
  );

  const playwright = loadPlaywright();
  const chromium = playwright.chromium;
  const chromePath = resolveChromium(playwright);
  browser = await chromium.launch({
    executablePath: chromePath,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(() => { try { localStorage.setItem('budian-onboarded', 'true'); } catch (e) {} });

  const pageErrors = [];
  const consoleErrors = [];
  const wsFrames = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
  page.on('console', (message) => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  page.on('websocket', (ws) => {
    ws.on('framereceived', (frame) => {
      const text = typeof frame.payload === 'string' ? frame.payload : String(frame.payload);
      wsFrames.push(text);
    });
  });

  await page.goto(BASE + '/', { waitUntil: 'networkidle' });
  await page.waitForTimeout(1200);

  // WS 回放必须在页面进程内被处理；等 run.interrupted 帧到达。
  const frameDeadline = Date.now() + 8000;
  let interruptedFrame = null;
  while (Date.now() < frameDeadline) {
    interruptedFrame = wsFrames
      .map((text) => { try { return JSON.parse(text); } catch (_) { return null; } })
      .find((payload) => payload && payload.type === 'run.interrupted');
    if (interruptedFrame) break;
    await page.waitForTimeout(100);
  }
  check(
    'WS 已收到 run.interrupted 事件',
    Boolean(interruptedFrame) && interruptedFrame.data?.run_id === seeded.run_id,
    interruptedFrame ? interruptedFrame.data?.run_id : `frames=${wsFrames.length}`,
  );

  // 终态处理后发送键必须是「发送」而不是「停止运行」。
  const composer = await page.evaluate(() => {
    const send = document.getElementById('send');
    const prompt = document.getElementById('prompt');
    return {
      sendLabel: send ? send.getAttribute('aria-label') : null,
      sendPath: send && send.querySelector('path') ? send.querySelector('path').getAttribute('d') : null,
      promptDisabled: prompt ? Boolean(prompt.disabled) || prompt.readOnly : null,
    };
  });
  check('发送键已退出「停止运行」态', composer.sendLabel === '发送消息', composer.sendLabel);
  check('发送键图标为 send 而非 stop', composer.sendPath !== 'M6 6h12v12H6z', composer.sendPath);
  check('输入框可用（未 disabled/readonly）', composer.promptDisabled === false, String(composer.promptDisabled));

  // 会话切换以前被 busy 拦截（toast 请先停止当前运行）；这里必须能切进去。
  const row = page.locator(`.session [data-do="session"]`, { hasText: SESSION_TITLE }).first();
  check('侧栏存在被恢复的会话', (await row.count()) === 1, String(await row.count()));
  await row.click();
  await page.waitForTimeout(900);
  const activeTitle = await page.evaluate(() => {
    const activeRow = document.querySelector('.session.active');
    return activeRow ? activeRow.textContent.trim() : null;
  });
  check('会话切换未被 busy 拦截', activeTitle === SESSION_TITLE, String(activeTitle));

  // 新消息必须真的 POST 成功（busy 时点击会走 stop 而不是发送）。
  await page.fill('#prompt', '恢复后继续干活');
  const [response] = await Promise.all([
    page.waitForResponse(
      (resp) => resp.url().includes('/messages') && resp.request().method() === 'POST',
      { timeout: 8000 },
    ).catch(() => null),
    page.click('#send'),
  ]);
  check('新消息 POST /messages 返回 200', Boolean(response) && response.status() === 200, response ? String(response.status()) : 'no request');
  await page.waitForTimeout(800);
  const sent = await page.evaluate(() => document.getElementById('feed').textContent.includes('恢复后继续干活'));
  check('新消息已进入对话', sent);
  check('全程无 pageerror', pageErrors.length === 0, pageErrors.slice(0, 3).join(' | '));
  check('全程无 console error', consoleErrors.length === 0, consoleErrors.slice(0, 3).join(' | '));

  await page.screenshot({ path: path.join(EVIDENCE, '24-run-interrupted.png') });
  writeFileSync(
    path.join(EVIDENCE, '24-run-interrupted-result.json'),
    JSON.stringify({ checks, wsFrames: wsFrames.length, pageErrors, consoleErrors, seeded }, null, 2),
  );
}

main()
  .then(async () => {
    await cleanup();
    removeSignals();
    const failed = checks.filter((item) => !item.ok).length;
    console.log(`\nassertions: ${checks.length - failed}/${checks.length}`);
    process.exit(failed ? 1 : 0);
  })
  .catch(async (error) => {
    console.error('FATAL', error && error.message ? error.message : error);
    try {
      mkdirSync(EVIDENCE, { recursive: true });
      writeFileSync(
        path.join(EVIDENCE, '24-run-interrupted-result.json'),
        JSON.stringify({ checks, fatal: String(error && (error.stack || error.message) || error) }, null, 2),
      );
    } catch {
      /* best-effort evidence */
    }
    await cleanup();
    removeSignals();
    process.exit(2);
  });
