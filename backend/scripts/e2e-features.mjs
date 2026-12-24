#!/usr/bin/env node
/**
 * 功能核查 E2E（用户 2026-12-05 点名清单）：
 *   a) 斜杠命令：输入 / 出现 /plan /goal /compact，点选 /compact 回填输入框
 *   b) 加号面板：+ 弹出引用建议（含“添加本地文件”）
 *   c) 本地文件选择：#attachment 选文件 → 引用 chip
 *   d) @ 引用：会话内输入 @ 出现代理/文件建议面板（含 @all 与 添加本地文件）
 *   e) 拖拽文件：把文件拖到对话区 → 输入框自动 @ 该文件 + toast（PRD §9）
 *   f) 选择工作区：工作区菜单 → 添加工作区（真实 REST /api/workspaces）
 *   g) 新建文件夹：POST create:true 创建目录并切换
 *   h) /compact 命令端到端：发送 /compact → 模型摘要写入 context.compacted(manual)
 *   i) Agent 长循环（常驻目标 UI 面）：REST 设定 goal → 输入框上方 chip
 *      “Goal” + 计时器跳动（续跑循环本体由 pytest test_goal_actions.py 覆盖）
 *
 * 依赖后端 http://127.0.0.1:8787（router/mock 均可；脚本会通过 UI/REST 触发运行与压缩）。
 * 异常/信号退出会尽力停目标、取消运行、归档本轮新建会话并清理临时目录；现有 API
 * 没有删除会话/共享工作区的端点，因此共享工作区列表里的临时条目可能仍为残余。
 * 拖拽样例文件放在本轮私有 mkdtemp 目录（budian-e2e-drag-*），结束后删除，并发运行互不影响。
 * Playwright/Chromium 自动解析，可用 PLAYWRIGHT_HOME / PLAYWRIGHT_MODULES / BUDIAN_E2E_CHROME 覆盖。
 * 用法：node backend/scripts/e2e-features.mjs
 */
import { createRequire } from 'node:module';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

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
  const cacheRoots = [process.env.PLAYWRIGHT_BROWSERS_PATH, path.join(homedir(), '.cache', 'ms-playwright')].filter(Boolean);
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

const BASE = (process.env.BUDIAN_E2E_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
const EVIDENCE = process.env.BUDIAN_E2E_EVIDENCE || path.join(tmpdir(), 'budian-e2e-evidence');
const TEARDOWN_TIMEOUT_MS = 3000;

const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? '[PASS]' : '[FAIL]'} ${name}${detail ? ' :: ' + detail : ''}`);
}

async function rest(method, p, body, timeoutMs = 10000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(BASE + p, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    let data = null;
    try { data = await res.json(); } catch {}
    return { status: res.status, data };
  } finally {
    clearTimeout(timer);
  }
}

async function activeRunIds(sid, timeoutMs = TEARDOWN_TIMEOUT_MS) {
  const response = await rest('GET', `/api/sessions/${sid}/events?limit=2000`, undefined, timeoutMs);
  const events = Array.isArray(response.data?.events) ? response.data.events : [];
  const started = new Set();
  const terminal = new Set();
  for (const event of events) {
    const runId = event?.data?.run_id;
    if (!runId) continue;
    if (event.type === 'run.started') started.add(runId);
    if (['run.completed', 'run.failed', 'run.cancelled'].includes(event.type)) terminal.add(runId);
  }
  return [...started].filter((runId) => !terminal.has(runId));
}

async function stopGoalSession(sid, knownRunIds = []) {
  if (!sid) return;
  try {
    await rest('POST', `/api/sessions/${sid}/goal`, { action: 'delete' }, TEARDOWN_TIMEOUT_MS);
  } catch {
    /* best-effort cleanup */
  }
  const ids = new Set(knownRunIds.filter(Boolean));
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      for (const runId of await activeRunIds(sid)) ids.add(runId);
    } catch {
      /* best-effort cleanup */
    }
    for (const runId of ids) {
      try {
        await rest('POST', `/api/runs/${runId}/cancel`, undefined, TEARDOWN_TIMEOUT_MS);
      } catch {
        /* best-effort cleanup */
      }
    }
    let pending = [];
    try {
      pending = await activeRunIds(sid);
    } catch {
      pending = [];
    }
    if (!pending.length) break;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
}

function safeRemoveTemp(target) {
  if (!target) return;
  const resolved = path.resolve(target);
  const root = path.resolve(tmpdir()) + path.sep;
  if (!resolved.startsWith(root)) return;
  const name = path.basename(resolved);
  if (!name.startsWith('budian-e2e-ws-') && !name.startsWith('budian-e2e-drag-')) return;
  try {
    rmSync(resolved, { recursive: true, force: true });
  } catch {
    /* best-effort cleanup */
  }
}

async function main() {
  mkdirSync(EVIDENCE, { recursive: true });
  const playwright = loadPlaywright();
  const chromium = playwright.chromium;
  const chromePath = resolveChromium(playwright);
  let dragDir = null;
  let tempFile = null;
  let browser = null;
  let page = null;
  let goalSid = null;
  let wsDir = null;
  let initialWorkspace = null;
  let compactSid = null;
  const goalRunIds = new Set();
  const createdSessionIds = new Set();
  let preexistingSessionIds = new Set();
  let cleanupPromise = null;
  const cleanup = () => {
    if (cleanupPromise) return cleanupPromise;
    cleanupPromise = (async () => {
      await stopGoalSession(goalSid, [...goalRunIds]).catch(() => {});
      for (const sessionId of createdSessionIds) {
        if (!sessionId || preexistingSessionIds.has(sessionId)) continue;
        // 现有 HTTP API 没有删除会话端点；用 PATCH archived 归档本轮创建的会话
        //（与后端 ACP session/delete 的归档语义一致），不触碰已有会话。
        await rest('PATCH', `/api/sessions/${sessionId}`, { archived: true }, TEARDOWN_TIMEOUT_MS).catch(() => {});
      }
      if (page && initialWorkspace) {
        await page.evaluate((original) => {
          try {
            if (Array.isArray(original.names) && typeof workspaceNames !== 'undefined') {
              workspaceNames.length = 0;
              original.names.forEach((name) => workspaceNames.push(name));
            }
            if (original.stored === null) localStorage.removeItem('budian-workspaces');
            else if (typeof original.stored === 'string') localStorage.setItem('budian-workspaces', original.stored);
            if (typeof original.home === 'string') homeWorkspace = original.home;
            window.budianWorkspacePath = original.path || '';
            if (typeof notifyActiveSession === 'function') notifyActiveSession();
            if (typeof renderStrip === 'function') renderStrip();
            if (typeof renderSessions === 'function') renderSessions();
          } catch {
            /* best-effort restoration */
          }
        }, initialWorkspace).catch(() => {});
      }
      if (browser) await browser.close().catch(() => {});
      if (wsDir) {
        safeRemoveTemp(wsDir);
        safeRemoveTemp(wsDir + '-created');
      }
      safeRemoveTemp(dragDir);
    })();
    return cleanupPromise;
  };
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
  dragDir = mkdtempSync(path.join(tmpdir(), 'budian-e2e-drag-'));
  tempFile = path.join(dragDir, 'budian-e2e-drag.txt');
  writeFileSync(tempFile, 'e2e drag sample\n');
  browser = await chromium.launch({ executablePath: chromePath, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(() => { try { localStorage.setItem('budian-onboarded', 'true'); } catch (e) {} });
  const errors = [];
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  // 404 资源定位：把失败请求的 URL 记进错误列表，便于判断是产品缺陷还是测试自身请求。
  page.on('response', (r) => { if (r.status() >= 400) errors.push('http ' + r.status() + ': ' + r.url()); });
  await page.goto(BASE + '/', { waitUntil: 'networkidle' });
  await page.waitForTimeout(1800);
  initialWorkspace = await page.evaluate(() => ({
    path: typeof window.budianWorkspacePath === 'string' ? window.budianWorkspacePath : '',
    home: typeof homeWorkspace === 'string' ? homeWorkspace : '',
    names: typeof workspaceNames !== 'undefined' && Array.isArray(workspaceNames) ? [...workspaceNames] : null,
    stored: localStorage.getItem('budian-workspaces'),
  }));
  try {
    const listed = await rest('GET', '/api/sessions', undefined, TEARDOWN_TIMEOUT_MS);
    if (listed.status === 200 && Array.isArray(listed.data?.sessions)) {
      preexistingSessionIds = new Set(listed.data.sessions.map((s) => s?.id).filter(Boolean));
    }
  } catch {
    /* baseline snapshot is best-effort */
  }
  const health = await rest('GET', '/api/health', undefined, TEARDOWN_TIMEOUT_MS).catch(() => ({ status: 0, data: null }));
  check('后端可达', health.status === 200 && health.data?.ok === true, `${BASE} status=${health.status}`);

  // ---------- a) 斜杠命令 ----------
  await page.fill('#prompt', '/');
  await page.waitForTimeout(300);
  const slash = await page.evaluate(() => ({
    visible: !document.getElementById('suggestions').hidden,
    mode: document.getElementById('suggestions').dataset.mode,
    text: document.getElementById('suggestions').textContent || '',
  }));
  check('输入 / 弹出快捷命令面板', slash.visible && slash.mode === 'slash', `mode=${slash.mode}`);
  check('命令含 /plan /goal /compact',
    slash.text.includes('/plan') && slash.text.includes('/goal') && slash.text.includes('/compact'),
    slash.text.slice(0, 60));
  check('命令带描述文案', slash.text.includes('先整理任务与实施步骤') && slash.text.includes('设定持续目标'), '');
  await page.locator('#suggestions .command-option[data-value="/compact"]').first().click();
  await page.waitForTimeout(250);
  const promptAfterSlash = await page.evaluate(() => document.getElementById('prompt').value);
  check('点选 /compact 回填输入框', promptAfterSlash.startsWith('/compact'), promptAfterSlash);
  await page.fill('#prompt', '');

  // ---------- b) 加号面板 ----------
  await page.locator('[data-do="attach"]').first().click();
  await page.waitForTimeout(300);
  const plus = await page.evaluate(() => ({
    visible: !document.getElementById('suggestions').hidden,
    mode: document.getElementById('suggestions').dataset.mode,
    text: document.getElementById('suggestions').textContent || '',
  }));
  check('+ 面板可见且含“添加本地文件”', plus.visible && plus.mode === 'plus' && plus.text.includes('添加本地文件'), plus.text.slice(0, 50));
  await page.keyboard.press('Escape');
  await page.waitForTimeout(200);

  // ---------- c) 本地文件选择 → 引用 chip ----------
  await page.setInputFiles('#attachment', tempFile);
  await page.waitForTimeout(300);
  const refsAfterPick = await page.evaluate(() => ({
    hidden: document.getElementById('references').hidden,
    text: document.getElementById('references').textContent || '',
  }));
  check('选择本地文件出现引用 chip', !refsAfterPick.hidden && refsAfterPick.text.includes('budian-e2e-drag.txt'), refsAfterPick.text.trim().slice(0, 40));

  // ---------- 建立会话视图（REST，不触发模型） ----------
  const created = await rest('POST', '/api/sessions', { title: 'e2e-features' });
  check('REST 创建会话', created.status === 200 && created.data?.id, String(created.status));
  const sid = created.data?.id;
  if (sid) {
    goalSid = sid;
    if (!preexistingSessionIds.has(sid)) createdSessionIds.add(sid);
  }
  await page.reload({ waitUntil: 'networkidle' });
  await page.waitForTimeout(1800);
  const row = page.locator('#sessions .session [data-do="session"][data-value="' + sid + '"]').first();
  await row.click();
  await page.waitForTimeout(400);
  const inSession = await page.evaluate(() => !document.getElementById('feed').hidden && typeof current === 'function' && String(current()?.id || '') !== '');
  check('可进入 REST 创建的会话视图', inSession, '');

  // ---------- d) @ 引用面板 ----------
  await page.fill('#prompt', '@');
  await page.waitForTimeout(300);
  const mention = await page.evaluate(() => ({
    visible: !document.getElementById('suggestions').hidden,
    mode: document.getElementById('suggestions').dataset.mode,
    text: document.getElementById('suggestions').textContent || '',
    hasAll: Boolean([...document.querySelectorAll('#suggestions [data-do="reference"]')].some((b) => (b.dataset.value || '') === 'all')),
  }));
  check('输入 @ 弹出引用建议面板', mention.visible && mention.mode === 'mention', `mode=${mention.mode}`);
  check('@ 面板含 @all 公共消息项', mention.hasAll, mention.text.slice(0, 60));
  check('@ 面板含“添加本地文件”', mention.text.includes('添加本地文件'), '');
  await page.fill('#prompt', '');

  // ---------- e) 拖拽文件 → 真实上传引用（PRD §9，2026-12-05 新契约：字节上传而非 @文件名） ----------
  const dropped = await page.evaluate(async (fileName) => {
    const feed = document.getElementById('feed');
    const dt = new DataTransfer();
    dt.items.add(new File(['hello-bytes'], fileName, { type: 'text/plain' }));
    feed.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
    const hoverMark = document.documentElement.dataset.fileDrop === 'true';
    feed.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
    await new Promise((resolve) => setTimeout(resolve, 1500));
    const refsBox = document.getElementById('references');
    return {
      hoverMark,
      refsVisible: !refsBox.hidden,
      refsText: refsBox.textContent || '',
      prompt: document.getElementById('prompt').value,
      uploaded: typeof refs !== 'undefined' && refs.some((r) => r && r.name === fileName && r.path && !r.error),
      uploadError: typeof refs !== 'undefined' && (refs.find((r) => r && r.name === fileName) || {}).error,
      dropCleared: document.documentElement.dataset.fileDrop === undefined,
    };
  }, 'drop-me.txt');
  check('拖拽悬停出现投放高亮标记', dropped.hoverMark, 'data-fileDrop');
  check('松手后出现文件引用 chip', dropped.refsVisible && dropped.refsText.includes('drop-me.txt'), dropped.refsText.trim().slice(0, 40));
  check('拖拽文件完成真实上传（服务端路径已回填）', dropped.uploaded, String(dropped.uploadError || '').slice(0, 60));
  check('输入框不再插入 @文件名 文本', !dropped.prompt.includes('@drop-me.txt'), dropped.prompt);
  check('投放后高亮标记清除', dropped.dropCleared, '');
  await page.evaluate(() => { if (typeof refs !== 'undefined') refs.length = 0; if (typeof renderReferences === 'function') renderReferences(); });

  // ---------- i) REST 设定 goal → 常驻目标 chip（Agent 长循环 UI 面） ----------
  const goal = await rest('POST', `/api/sessions/${sid}/goal`, { action: 'start', text: 'e2e 常驻目标核验' });
  if (goal.data?.active_run_id) goalRunIds.add(goal.data.active_run_id);
  check('REST 启动目标', goal.status === 200 && goal.data?.goal?.status === 'active', JSON.stringify(goal.data?.goal?.status || goal.status));
  await page.waitForFunction(() => (document.querySelector('.context-chip.goal-chip')?.textContent || '').includes('Goal'), { timeout: 8000 }).catch(() => {});
  const chip1 = await page.evaluate(() => document.querySelector('.context-chip.goal-chip')?.textContent || '');
  check('输入框上方出现 Goal chip', chip1.includes('Goal'), chip1.trim().slice(0, 30));
  await page.waitForTimeout(2300);
  const chip2 = await page.evaluate(() => document.querySelector('.context-chip.goal-chip')?.textContent || '');
  const t1 = (chip1.match(/(\d+)\s*(秒|分)/g) || []).join('');
  const t2 = (chip2.match(/(\d+)\s*(秒|分)/g) || []).join('');
  check('目标 chip 计时器在跳动', t1 && t2 && t1 !== t2, `${t1} -> ${t2}`);

  // 空闲唤醒会真实启动一轮运行：模型可能调用工具并触发审批卡（approval 模式会话）。
  // 拒批 + 停跑，避免遮挡输入框和继续花费，随后输入框恢复可见。
  for (let round = 0; round < 3; round += 1) {
    const dismissed = await page.evaluate(() => {
      const sheet = document.querySelector('.bridge-sheet');
      if (!sheet) return false;
      const deny = [...sheet.querySelectorAll('label.bridge-option')]
        .find((label) => (label.textContent || '').includes('不允许') || (label.textContent || '').includes('Deny'));
      if (deny) deny.click();
      const confirm = sheet.querySelector('[data-act="confirm"]');
      if (confirm) confirm.click();
      return true;
    });
    const runId = goal.data?.active_run_id;
    if (runId) {
      goalRunIds.add(runId);
      await rest('POST', `/api/runs/${runId}/cancel`).catch(() => {});
    }
    if (!dismissed && !runId) break;
    await page.waitForTimeout(600);
  }
  await page.locator('#prompt').waitFor({ state: 'visible', timeout: 15000 });

  // ---------- h) /compact 命令端到端（bridge → POST /compact，模型摘要写 manual 标记） ----------
  // 空会话或无收益压缩不会写 context.compacted；另开干净会话并产生几轮历史。
  await page.locator('[data-do="new"]').first().click();
  await page.waitForTimeout(400);
  for (const [index, text] of ['压缩测试第一轮', '压缩测试第二轮', '压缩测试第三轮'].entries()) {
    await page.fill('#prompt', text);
    await page.press('#prompt', 'Enter');
    await page.waitForFunction(
      (expected) => document.querySelectorAll('#feed .answer').length >= expected
        && (typeof busy !== 'undefined' ? !busy : true),
      index + 1,
      { timeout: 15000 },
    );
    await page.waitForTimeout(300);
    const uiSid = await page.evaluate(() => (typeof current === 'function' ? current()?.id : '') || '');
    if (uiSid && !preexistingSessionIds.has(uiSid)) createdSessionIds.add(uiSid);
  }
  compactSid = await page.evaluate(() => (typeof current === 'function' ? current()?.id : '') || '');
  if (compactSid && !preexistingSessionIds.has(compactSid)) createdSessionIds.add(compactSid);
  await page.fill('#prompt', '/compact');
  await page.press('#prompt', 'Enter');
  await page.waitForTimeout(800);
  let compactEvent = null;
  for (let i = 0; i < 20; i += 1) {
    const ev = await rest('GET', `/api/sessions/${compactSid}/events?limit=200`);
    compactEvent = (ev.data?.events || []).find((e) => e.type === 'context.compacted' && e.data?.manual === true);
    if (compactEvent) break;
    await page.waitForTimeout(500);
  }
  check('/compact 触发后端手动压缩事件', Boolean(compactEvent),
    compactEvent ? `manual compact ok, source=${compactEvent.data.summary_source}` : 'context.compacted(manual) 未找到');

  // ---------- f) 选择工作区 ----------
  await page.locator('[data-do="home"]').first().click();
  await page.waitForTimeout(400);
  await page.locator('#toolbarLeft [data-do="workspace"], #homeWorkspaceBtn').first().click();
  await page.waitForTimeout(300);
  const wsMenu = await page.evaluate(() => document.getElementById('popover').textContent || '');
  check('工作区菜单含“添加工作区/新建文件夹”', wsMenu.includes('添加工作区') && wsMenu.includes('新建文件夹'), wsMenu.slice(0, 60));
  await page.locator('#popover [data-do="choose-folder"]').first().click();
  await page.waitForSelector('#workspacePathForm', { timeout: 5000 });
  await page.fill('#workspacePath', '/tmp');
  await page.locator('#workspacePathForm button.primary').first().click();
  await page.waitForTimeout(600);
  const wsPicked = await page.evaluate(() => ({
    toast: document.getElementById('toast').hidden ? '' : document.getElementById('toast').textContent,
    chip: (document.querySelector('#homeWorkspaceBtn, #toolbarLeft [data-do="workspace"]')?.textContent || ''),
    path: typeof budianWorkspacePath !== 'undefined' ? String(budianWorkspacePath) : '',
  }));
  check('选择已存在工作区 /tmp 成功', wsPicked.toast.includes('工作区已切换') && wsPicked.chip.includes('tmp') && wsPicked.path === '/tmp',
    `toast=${wsPicked.toast} chip=${wsPicked.chip.trim().slice(0, 30)}`);

  // ---------- g) 新建文件夹 ----------
  wsDir = await mkdtempSync(path.join(tmpdir(), 'budian-e2e-ws-'));
  const fresh = wsDir + '-created';
  await page.locator('#toolbarLeft [data-do="workspace"], #homeWorkspaceBtn').first().click();
  await page.waitForTimeout(300);
  await page.locator('#popover [data-do="create-folder"]').first().click();
  await page.waitForSelector('#workspaceCreateForm', { timeout: 5000 });
  await page.fill('#workspaceCreateForm input[name="path"]', fresh);
  await page.locator('#workspaceCreateForm button.primary').first().click();
  await page.waitForTimeout(800);
  const wsCreated = await page.evaluate(() => ({
    toast: document.getElementById('toast').hidden ? '' : document.getElementById('toast').textContent,
    chip: (document.querySelector('#homeWorkspaceBtn, #toolbarLeft [data-do="workspace"]')?.textContent || ''),
  }));
  check('新建工作区目录并切换', wsCreated.toast.includes('已创建') && wsCreated.chip.includes(path.basename(fresh)), wsCreated.toast);

  check('全程无 console/page error', errors.length === 0, errors.slice(0, 3).join(' | '));
  await page.screenshot({ path: path.join(EVIDENCE, '24-e2e-features.png') });
  writeFileSync(path.join(EVIDENCE, '24-e2e-features-result.json'), JSON.stringify({ checks, errors }, null, 2));
  const failed = checks.filter((c) => !c.ok).length;
  console.log(`\nassertions: ${checks.length - failed}/${checks.length}`);
  process.exitCode = failed ? 1 : 0;
  } finally {
    try {
      await cleanup();
    } finally {
      process.off('SIGINT', onSigint);
      process.off('SIGTERM', onSigterm);
    }
  }
}

main().catch((err) => { console.error('FATAL', err); process.exit(2); });
