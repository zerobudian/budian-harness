#!/usr/bin/env node
/**
 * 补充 E2E：PRD 核心旅程中主脚本未覆盖的两条
 *   h) 模型提问：发「演示提问」→ 问题 sheet（A/B/C 选项 + 自定义 + 提交）→ 选择 → 回答注入下一轮
 *   i) Goal：/goal 创建 → 输入框上方出现 Goal 状态条（Goal + 计时）
 *
 * 依赖：后端 mock 运行在 http://127.0.0.1:8787；Chromium 见 DEFAULT_CHROME。
 * 用法：node backend/scripts/e2e-extra.mjs
 * 退出码：0 全过；1 断言失败；2 环境错误。
 * 副作用：会在后端新建 1 个会话（无删除接口）。
 */

import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const require = createRequire(path.join(process.env.PLAYWRIGHT_HOME || '/root/.dsh/profiles/web', 'noop.js'));
const { chromium } = require('playwright');

const BASE = (process.env.BUDIAN_E2E_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
const EVIDENCE = process.env.BUDIAN_E2E_EVIDENCE || path.join(os.tmpdir(), 'budian-e2e-evidence');
const CHROME = process.env.BUDIAN_E2E_CHROME || '/root/.cache/ms-playwright/chromium-1155/chrome-linux/chrome';

const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? '[PASS]' : '[FAIL]'} ${name}${detail ? ' :: ' + detail : ''}`);
}

async function main() {
  mkdirSync(EVIDENCE, { recursive: true });
  const browser = await chromium.launch({ executablePath: CHROME, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 960 } });
  await page.addInitScript(() => { try { localStorage.setItem('budian-onboarded', 'true'); } catch (e) {} });
  const errors = [];
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });

  await page.goto(BASE + '/', { waitUntil: 'networkidle' });
  await page.waitForTimeout(1800);
  check('后端 mock 可达', true, BASE);

  // ---------- h) 模型提问 ----------
  await page.click('[data-do="new"]');
  await page.waitForTimeout(400);
  await page.fill('#prompt', '演示提问');
  await page.press('#prompt', 'Enter');
  await page.waitForSelector('.bridge-sheet .bridge-qtext', { timeout: 10000 });
  const q = await page.evaluate(() => ({
    text: document.querySelector('.bridge-sheet .bridge-qtext')?.textContent?.trim(),
    options: [...document.querySelectorAll('.bridge-sheet label.bridge-option')].map((e) => e.textContent.trim()),
    submit: document.querySelector('.bridge-sheet [data-act="submit"]')?.textContent?.trim(),
  }));
  check('问题 sheet 出现', Boolean(q.text), q.text);
  check('选项为 A/B/C 三个', JSON.stringify(q.options) === JSON.stringify(['A 方案', 'B 方案', 'C 方案']), JSON.stringify(q.options));
  check('提交按钮存在', q.submit === '提交', q.submit);
  await page.locator('.bridge-sheet label.bridge-option', { hasText: 'B 方案' }).first().click();
  await page.locator('.bridge-sheet [data-act="submit"]').click();
  let answer = '';
  for (let i = 0; i < 60; i += 1) {
    await page.waitForTimeout(400);
    const busy = await page.evaluate(() => (typeof busy !== 'undefined' ? busy : null));
    answer = await page.evaluate(() => [...document.querySelectorAll('#conversation .answer')].map((e) => e.textContent).filter(Boolean).slice(-1)[0] || '');
    if (!busy && answer.includes('B 方案')) break;
  }
  check('回答注入下一轮', answer.includes('B 方案'), answer.slice(-60));
  await page.screenshot({ path: path.join(EVIDENCE, '22-question-sheet.png') });

  // ---------- i) Goal ----------
  await page.click('[data-do="new"]');
  await page.waitForTimeout(400);
  await page.fill('#prompt', '/goal 完成验收测试');
  await page.press('#prompt', 'Enter');
  await page.waitForTimeout(600);
  const dialogOpen = await page.evaluate(() => document.querySelector('#dialog')?.open === true);
  if (dialogOpen) {
    const input = page.locator('#dialog input').first();
    if (await input.count()) await input.fill('完成验收测试');
    const primary = page.locator('#dialog button.primary').first();
    if (await primary.count()) await primary.click();
    await page.waitForTimeout(1200);
  }
  const goal = await page.evaluate(() => ({
    chip: document.querySelector('.goal-chip')?.textContent?.trim() || null,
    active: typeof goalActive !== 'undefined' ? goalActive : null,
    text: typeof goalText !== 'undefined' ? goalText : null,
  }));
  check('Goal 状态条出现', Boolean(goal.chip) && goal.chip.includes('Goal'), goal.chip || 'null');
  check('Goal 文案已保存', goal.text === '完成验收测试', String(goal.text));
  await page.screenshot({ path: path.join(EVIDENCE, '22-goal-chip.png') });

  check('全程无 console/page error', errors.length === 0, errors.slice(0, 3).join(' | '));
  writeFileSync(path.join(EVIDENCE, '22-e2e-extra-result.json'), JSON.stringify({ checks, errors }, null, 2));
  await browser.close();

  const failed = checks.filter((c) => !c.ok).length;
  console.log(`\nassertions: ${checks.length - failed}/${checks.length}`);
  console.log('errors:', errors.length ? errors.slice(0, 5) : 'none');
  process.exit(failed ? 1 : 0);
}

main().catch((err) => { console.error('FATAL', err); process.exit(2); });
