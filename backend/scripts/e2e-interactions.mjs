#!/usr/bin/env node
/**
 * 交互 E2E（PRD §8/§12/§13/§14）：
 *   a) 右栏开合 + 收起按钮 + 宽度拖动限位
 *   b) 右栏标签切换（任务/目标/子代理/文件）
 *   c) 思考档位：自定义添加、拖动排序、删除（高级配置）
 *   d) 选中模型输出 → 引用 chip
 *   e) 快速索引悬停预览
 *   f) 子代理列表 → 单击进入子代理详情
 *
 * 依赖 mock 后端 http://127.0.0.1:8787；Playwright Chromium 自动解析
 * （PLAYWRIGHT_HOME / PLAYWRIGHT_MODULES / BUDIAN_E2E_CHROME 可覆盖）。
 * 用法：node backend/scripts/e2e-interactions.mjs
 * 异常/信号退出会关闭 Chromium 并写出已有证据。
 */
import { createRequire } from 'node:module';
import { existsSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs';
import os from 'node:os';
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

const BASE = (process.env.BUDIAN_E2E_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
const EVIDENCE = process.env.BUDIAN_E2E_EVIDENCE || path.join(os.tmpdir(), 'budian-e2e-evidence');

const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? '[PASS]' : '[FAIL]'} ${name}${detail ? ' :: ' + detail : ''}`);
}

async function main() {
  mkdirSync(EVIDENCE, { recursive: true });
  const playwright = loadPlaywright();
  const chromium = playwright.chromium;
  const chromePath = resolveChromium(playwright);
  const errors = [];
  let browser = null;
  let fatal = null;
  let cleanupPromise = null;
  const flushResult = () => {
    try {
      mkdirSync(EVIDENCE, { recursive: true });
      writeFileSync(
        path.join(EVIDENCE, '23-e2e-interactions-result.json'),
        JSON.stringify({ checks, errors, fatal: fatal ? String(fatal.stack || fatal.message || fatal) : null }, null, 2),
      );
    } catch {
      /* best-effort evidence */
    }
  };
  const cleanup = () => {
    if (cleanupPromise) return cleanupPromise;
    cleanupPromise = (async () => {
      if (browser) {
        const active = browser;
        browser = null;
        await active.close().catch(() => {});
      }
      flushResult();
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
    browser = await chromium.launch({ executablePath: chromePath, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.addInitScript(() => { try { localStorage.setItem('budian-onboarded', 'true'); } catch (e) {} });
    page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
    page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
    await page.goto(BASE + '/', { waitUntil: 'networkidle' });
    await page.waitForTimeout(1800);
    let health = { ok: false, status: 0, body: null };
    try {
      const response = await fetch(BASE + '/api/health', { signal: AbortSignal.timeout(5000) });
      let body = null;
      try { body = await response.json(); } catch { /* non-json */ }
      health = { ok: response.ok, status: response.status, body };
    } catch (error) {
      health.error = error.message;
    }
    check('后端 mock 可达', health.ok && health.body?.ok === true, `${BASE} status=${health.status}`);

    // ---------- a) 右栏开合 + 拖动限位 ----------
  await page.evaluate(() => window.openInspector('task'));
  await page.waitForTimeout(300);
  check('右栏可打开', !(await page.evaluate(() => document.getElementById('app').classList.contains('hide-right'))));
  await page.locator('[data-do="close-inspector"]').click();
  await page.waitForTimeout(250);
  check('收起按钮可关右栏', await page.evaluate(() => document.getElementById('app').classList.contains('hide-right')));

  await page.evaluate(() => window.openInspector('task'));
  await page.waitForTimeout(250);
  const before = await page.evaluate(() => parseInt(getComputedStyle(document.documentElement).getPropertyValue('--right')));
  const grip = await page.locator('#rightGrip').boundingBox();
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(grip.x - 160, grip.y + grip.height / 2, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(250);
  const after = await page.evaluate(() => parseInt(getComputedStyle(document.documentElement).getPropertyValue('--right')));
  check('右栏可拖宽', after > before, `${before} -> ${after}`);
  check('右栏宽度有限位(260-500)', after >= 260 && after <= 500, String(after));

  // ---------- b) 右栏标签切换 ----------
  for (const tab of ['goal', 'agents', 'files', 'task']) {
    await page.locator(`#inspectorTabs .inspector-tab[data-value="${tab}"]`).click();
    await page.waitForTimeout(200);
    const selected = await page.evaluate((value) => document.querySelector(`#inspectorTabs .inspector-tab[data-value="${value}"]`)?.getAttribute('aria-selected'), tab);
    check(`右栏标签「${tab}」可切换`, selected === 'true', selected);
  }

  // ---------- c) 思考档位自定义/拖动/删除 ----------
  await page.locator('#settingsBtn, [data-do="settings"]').first().click();
  await page.waitForTimeout(500);
  await page.locator('[data-do="settings-tab"]', { hasText: '模型' }).first().click();
  await page.waitForTimeout(400);
  const editBtn = page.locator('[data-do="edit-model"]').first();
  if (await editBtn.count()) {
    await editBtn.click();
    await page.waitForSelector('#modelForm', { timeout: 5000 });
    await page.locator('#modelForm summary', { hasText: '高级配置' }).first().click();
    await page.waitForTimeout(300);
    const order0 = await page.evaluate(() => [...document.querySelectorAll('#efforts .effort')].map((e) => e.getAttribute('data-settings-effort')));
    // 用「向后移动」按钮验证排序
    const moveDown = page.locator('#efforts [data-do="move-setting-effort"][data-value$=":1"]').first();
    const moveValue = await moveDown.getAttribute('data-value');
    const moveFrom = Number(String(moveValue || '').split(':')[0]);
    const expectedMoved = [...order0];
    if (Number.isInteger(moveFrom) && moveFrom >= 0 && moveFrom + 1 < expectedMoved.length) {
      [expectedMoved[moveFrom], expectedMoved[moveFrom + 1]] = [expectedMoved[moveFrom + 1], expectedMoved[moveFrom]];
    }
    await moveDown.click();
    await page.waitForTimeout(250);
    const order1 = await page.evaluate(() => [...document.querySelectorAll('#efforts .effort')].map((e) => e.getAttribute('data-settings-effort')));
    check(
      '思考档可移动排序',
      Number.isInteger(moveFrom) && moveFrom + 1 < order0.length && JSON.stringify(order1) === JSON.stringify(expectedMoved),
      `${order0.join(',')} -> ${order1.join(',')} (expected ${expectedMoved.join(',')})`,
    );

    // 自定义添加
    await page.fill('#newEffort', '自定义档');
    await page.locator('[data-do="add-effort"]').first().click();
    await page.waitForTimeout(250);
    const afterAdd = await page.evaluate(() => [...document.querySelectorAll('#efforts .effort')].map((e) => e.getAttribute('data-settings-effort')));
    check('自定义思考档可添加', afterAdd.includes('自定义档'), afterAdd.join(','));

    // 拖动：最后一个拖到第一个
    const afterDrag = await page.evaluate(() => {
      const items = [...document.querySelectorAll('#efforts .effort')];
      const from = items[items.length - 1];
      const to = items[0];
      const data = new DataTransfer();
      from.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: data }));
      to.dispatchEvent(new DragEvent('dragover', { bubbles: true, dataTransfer: data }));
      to.dispatchEvent(new DragEvent('drop', { bubbles: true, dataTransfer: data }));
      return [...document.querySelectorAll('#efforts .effort')].map((e) => e.getAttribute('data-settings-effort'));
    });
    const expectedDrag = [afterAdd[afterAdd.length - 1], ...afterAdd.slice(0, -1)];
    check(
      '思考档可拖动排序',
      afterAdd.length >= 2 && JSON.stringify(afterDrag) === JSON.stringify(expectedDrag),
      `${afterAdd.join(',')} -> ${afterDrag.join(',')} (expected ${expectedDrag.join(',')})`,
    );

    // 删除
    const countBefore = afterDrag.length;
    await page.locator('#efforts [data-do="delete-effort"]').first().click();
    await page.waitForTimeout(250);
    const countAfter = await page.evaluate(() => document.querySelectorAll('#efforts .effort').length);
    check('思考档可删除', countAfter === countBefore - 1, `${countBefore} -> ${countAfter}`);
    await page.keyboard.press('Escape');
    await page.waitForTimeout(200);
  } else {
    check('设置页模型列表可见', false, 'edit-model not found');
  }
  await page.evaluate(() => {
    try { window.closeSettingsPage?.(); } catch (e) {}
    const dialog = document.querySelector('#dialog');
    if (dialog?.open) dialog.close();
    const page = document.querySelector('#settingsPage');
    if (page) page.hidden = true;
  });
  await page.waitForTimeout(400);

  // ---------- d) 选中输出 → 引用 ----------
  // 先在真实会话里产生一条模型回复
  await page.locator('[data-do="new"]').first().click();
  await page.waitForTimeout(300);
  await page.fill('#prompt', '你好，用一句话介绍你自己');
  await page.press('#prompt', 'Enter');
  await page.waitForFunction(() => document.querySelectorAll('#feed .answer').length > 0, { timeout: 15000 });
  await page.waitForFunction(() => (typeof busy !== 'undefined' ? !busy : true), { timeout: 15000 });
  await page.waitForTimeout(400);
  const selected = await page.evaluate(() => {
    const answers = [...document.querySelectorAll('#feed .answer')].filter((node) => (node.textContent || '').trim().length > 4);
    const answer = answers[answers.length - 1];
    if (!answer) return false;
    const walker = document.createTreeWalker(answer, NodeFilter.SHOW_TEXT);
    let textNode = walker.nextNode();
    while (textNode && !(textNode.textContent || '').trim()) textNode = walker.nextNode();
    if (!textNode || !(textNode.textContent || '').trim()) return false;
    const range = document.createRange();
    range.setStart(textNode, 0);
    range.setEnd(textNode, Math.min(10, textNode.textContent.length));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    document.getElementById('feed').dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
    return true;
  });
  await page.waitForFunction(() => document.querySelector('#references .chip')?.textContent?.includes('引用'), { timeout: 5000 }).catch(() => {});
  const refChip = await page.evaluate(() => document.querySelector('#references .chip')?.textContent || '');
  check('选中输出出现引用 chip', Boolean(selected) && refChip.includes('引用'), refChip);

  // ---------- e) 快速索引悬停预览 ----------
  // 按当前设计，只有 ≥2 轮对话才显示时间线索引；再产生一轮。
  await page.fill('#prompt', '第二问：再确认一次。');
  await page.press('#prompt', 'Enter');
  await page.waitForFunction(
    () => document.querySelectorAll('#feed .answer').length > 1
      && (typeof busy !== 'undefined' ? !busy : true),
    { timeout: 15000 },
  );
  await page.waitForTimeout(400);
  const mark = page.locator('#timeline .jump-mark').first();
  if (await mark.count()) {
    await mark.hover();
    await page.waitForTimeout(250);
    const expanded = await mark.getAttribute('aria-expanded');
    const previewVisible = await page.evaluate(() => {
      const preview = document.querySelector('#timeline .jump-mark .jump-preview');
      return preview ? getComputedStyle(preview).visibility !== 'hidden' && preview.getBoundingClientRect().height > 0 : false;
    });
    check('快速索引悬停预览', expanded === 'true' || previewVisible, `expanded=${expanded}`);
  } else {
    check('快速索引存在', false, 'no jump-mark');
  }

  // ---------- f) 子代理详情 ----------
  await page.locator('[data-do="new"]').first().click();
  await page.waitForTimeout(400);
  // 切到「替我审批」，确保 spawn_agent 会弹审批
  await page.locator('#permission').click();
  await page.waitForTimeout(250);
  await page.locator('[data-do="permission"][data-value="ask"]').click();
  await page.waitForTimeout(300);
  await page.fill('#prompt', '演示子代理');
  await page.press('#prompt', 'Enter');
  await page.waitForSelector('.bridge-sheet', { timeout: 10000 });
  await page.locator('.bridge-sheet label.bridge-option', { hasText: '允许本次' }).first().click().catch(async () => {
    await page.locator('.bridge-sheet label.bridge-option').first().click();
  });
  await page.locator('.bridge-sheet [data-act="confirm"]').click();
  // 等子代理完成
  for (let i = 0; i < 60; i += 1) {
    await page.waitForTimeout(400);
    const done = await page.evaluate(() => [...document.querySelectorAll('[data-do="agent"]')].some((b) => /已完成/.test(b.textContent || '')));
    if (done) break;
  }
  // P16：主对话里保留「子智能体 + 名字 + 状态/时长」启动行；P04/§7：右栏列表只显示运行中的子代理。
  const launchRow = page.locator('#feed [data-do="agent"]').first();
  const launchText = (await launchRow.count()) ? (await launchRow.textContent()) || '' : '';
  check('主对话出现子智能体启动行', launchText.includes('子智能体') && launchText.includes('调研子代理'), launchText.trim().slice(0, 40));
  await page.evaluate(() => window.openInspector('agents'));
  await page.waitForTimeout(300);
  const panelEmpty = await page.evaluate(() => document.querySelector('#inspectorBody .panel-empty')?.textContent || '');
  check('已结束子代理不在右栏列表（只列运行中）', panelEmpty.includes('没有运行中的子代理'), panelEmpty.trim().slice(0, 30));
  if (await launchRow.count()) {
    await launchRow.click();
    await page.waitForTimeout(500);
    const detail = await page.evaluate(() => ({
      thread: Boolean(document.querySelector('#inspectorBody .agent-thread')),
      back: Boolean(document.querySelector('#inspectorBody .agent-back')),
      hasAgentsTab: Boolean(document.querySelector('#inspectorTabs .inspector-tab[data-value="agents"]')),
    }));
    check('子代理详情可打开', detail.thread && detail.back, JSON.stringify(detail));
    await page.screenshot({ path: path.join(EVIDENCE, '23-agent-detail.png') });
  }

    check('全程无 console/page error', errors.length === 0, errors.slice(0, 3).join(' | '));
  } catch (error) {
    fatal = error;
    console.error('FATAL', error);
    process.exitCode = 2;
  } finally {
    process.off('SIGINT', onSigint);
    process.off('SIGTERM', onSigterm);
    await cleanup();
  }

  if (fatal) return;
  const failed = checks.filter((c) => !c.ok).length;
  console.log(`\nassertions: ${checks.length - failed}/${checks.length}`);
  process.exitCode = failed ? 1 : 0;
}

main().catch((err) => { console.error('FATAL', err); process.exitCode = 2; });
