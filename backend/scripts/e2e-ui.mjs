#!/usr/bin/env node
/**
 * 不点 AI Harness · 前端 UI E2E（Playwright + Chromium）
 *
 * 覆盖：
 *   a) 首页加载无 console error / pageerror，核心接口 200
 *   b) 模型选择器档位 Low/High/Max/Ultra；真实拖动滑到顶显示 Ultra 且 .thinking-slider 带 is-ultra
 *   c) 新建对话发送消息 → 界面出现回答，并调用 /api/sessions/{id}/messages 验证已落库
 *   d) 设置页可打开，「共消耗 Tokens」区域可见（模型 tab）
 *   e) 移动端视口 390x844 下主界面 / 输入框 / 首页可用
 *
 * 用法：任意目录 node backend/scripts/e2e-ui.mjs
 * 依赖解析：PLAYWRIGHT_MODULES / PLAYWRIGHT_HOME → 脚本/本地 node_modules
 *          → /root/.dsh/profiles/web（最后兜底）
 *
 * 环境变量：
 *   BUDIAN_E2E_URL        默认 http://127.0.0.1:8787
 *   BUDIAN_E2E_EVIDENCE   默认 <系统临时目录>/budian-e2e-evidence
 *   BUDIAN_E2E_HEADED=1   有头运行（调试用）
 *   BUDIAN_E2E_CHROME     Chromium 可执行文件路径
 *   PLAYWRIGHT_HOME / PLAYWRIGHT_MODULES  Playwright 模块目录
 *   PLAYWRIGHT_BROWSERS_PATH  Playwright 浏览器缓存目录
 *
 * 退出码：0 = 全部通过；1 = 存在断言失败；2 = 环境/启动致命错误（后端不可达等）。
 * 副作用：每次运行会在后端新建 2 个会话（Step C 与 Step G）并各发送 1 条测试消息；
 * 结束/异常时对这两个本轮新建会话 PATCH archived:true 归档（不删除历史数据）。
 * 不修改 dist/ 与后端代码。
 */

import { createRequire } from 'node:module';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const BASE_URL = (process.env.BUDIAN_E2E_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
const EVIDENCE_DIR = process.env.BUDIAN_E2E_EVIDENCE || path.join(os.tmpdir(), 'budian-e2e-evidence');
const HEADLESS = process.env.BUDIAN_E2E_HEADED !== '1';
const DEFAULT_CHROME = '/root/.cache/ms-playwright/chromium-1155/chrome-linux/chrome';
const MOBILE_VIEWPORT = { width: 390, height: 844 };
const DESKTOP_VIEWPORT = { width: 1440, height: 900 };

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => String(s || '').replace(/\s+/g, '');

/* ------------------------------------------------------------------ *
 * 结果收集
 * ------------------------------------------------------------------ */
const run = {
  generatedAt: new Date().toISOString(),
  url: BASE_URL,
  preflightChecks: [],
  steps: [],
  consoleErrors: [],
  pageErrors: [],
  warnings: [],
  notes: [],
  api: [],
  createdSessionId: null,
  createdSessionIds: [],
  archivedSessions: [],
};
let currentStepId = 'preflight';

function stepById(id) {
  return run.steps.find((s) => s.id === id);
}

function check(name, ok, detail) {
  const entry = { name, ok: Boolean(ok), detail: detail === undefined ? null : String(detail) };
  const step = stepById(currentStepId);
  if (step) step.assertions.push(entry);
  else run.preflightChecks.push(entry);
  const mark = entry.ok ? 'PASS' : 'FAIL';
  console.log(`[${mark}] ${name}${entry.detail ? ' :: ' + entry.detail : ''}`);
  return entry.ok;
}

function note(text) {
  run.notes.push(text);
  console.log(`[NOTE] ${text}`);
}

function watchPage(page, scope) {
  page.on('console', (msg) => {
    const type = msg.type();
    if (type === 'error') {
      run.consoleErrors.push({ scope, step: currentStepId, type, text: msg.text() });
    } else if (type === 'warning') {
      run.warnings.push({ scope, step: currentStepId, text: msg.text() });
    }
  });
  page.on('pageerror', (err) => {
    run.pageErrors.push({
      scope,
      step: currentStepId,
      message: err.message,
      stack: String(err.stack || '').split('\n').slice(0, 4).join(' | '),
    });
  });
  page.on('response', (resp) => {
    const url = resp.url();
    if (!url.includes('/api/')) return;
    let pathname = url;
    try {
      pathname = new URL(url).pathname;
    } catch {
      /* keep raw */
    }
    run.api.push({
      scope,
      step: currentStepId,
      method: resp.request().method(),
      path: pathname.replace(/ses_[A-Za-z0-9]+/g, '{session_id}'),
      status: resp.status(),
    });
  });
}

async function shot(page, step, name) {
  const file = path.join(EVIDENCE_DIR, name);
  try {
    await page.screenshot({ path: file, fullPage: false });
    step.screenshots.push(file);
    console.log(`[SHOT] ${file}`);
  } catch (e) {
    note(`截图失败 ${name}: ${e.message}`);
  }
}

async function runStep(id, title, page, fn) {
  const step = { id, title, status: 'running', assertions: [], screenshots: [] };
  run.steps.push(step);
  currentStepId = id;
  console.log(`\n=== Step ${id}: ${title} ===`);
  try {
    await fn(step);
  } catch (e) {
    check('步骤执行完成（无异常）', false, `${e.name || 'Error'}: ${e.message}`);
    if (page) await shot(page, step, `21-e2e-fail-${id}.png`);
  }
  step.status = step.assertions.length && step.assertions.every((a) => a.ok) ? 'passed' : 'failed';
  console.log(`--- Step ${id} ${step.status} (${step.assertions.filter((a) => a.ok).length}/${step.assertions.length}) ---`);
  return step;
}

/* ------------------------------------------------------------------ *
 * 环境 / 工具
 * ------------------------------------------------------------------ */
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
      const playwright = req('playwright');
      let version = 'unknown';
      try { version = req('playwright/package.json').version; } catch { /* ignore */ }
      return { playwright, version };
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
  candidates.push(DEFAULT_CHROME);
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

async function apiGet(pathname) {
  try {
    const resp = await fetch(BASE_URL + pathname, { headers: { accept: 'application/json' } });
    const text = await resp.text();
    let body = null;
    try {
      body = JSON.parse(text);
    } catch {
      /* non-json */
    }
    return { ok: resp.ok, status: resp.status, text, body };
  } catch (e) {
    return { ok: false, status: 0, text: '', body: null, error: e.message };
  }
}

function distSnapshot() {
  const dir = path.join(REPO, 'dist');
  const out = {};
  try {
    for (const name of readdirSync(dir).sort()) {
      if (!/\.(js|css|html)$/.test(name)) continue;
      const buf = readFileSync(path.join(dir, name));
      out[name] = createHash('sha256').update(buf).digest('hex').slice(0, 16);
    }
  } catch (e) {
    out.error = e.message;
  }
  return out;
}

function gitInfo() {
  const runGit = (args) => {
    try {
      return execFileSync('git', ['-C', REPO, ...args], { encoding: 'utf8', timeout: 5000 }).trim();
    } catch {
      return '';
    }
  };
  return {
    branch: runGit(['branch', '--show-current']),
    head: runGit(['rev-parse', '--short', 'HEAD']),
    distDirty: Boolean(runGit(['status', '--porcelain', '--', 'dist'])),
  };
}

async function waitUntil(fn, timeoutMs = 10000, intervalMs = 150) {
  const deadline = Date.now() + timeoutMs;
  let lastErr = null;
  while (Date.now() < deadline) {
    try {
      const v = await fn();
      if (v) return v;
    } catch (e) {
      lastErr = e;
    }
    await sleep(intervalMs);
  }
  if (lastErr) throw lastErr;
  return false;
}

async function waitLabel(page, label, timeoutMs = 3000) {
  try {
    await page.waitForFunction(
      (wanted) => document.getElementById('effortLabel')?.textContent === wanted,
      label,
      { timeout: timeoutMs }
    );
    return true;
  } catch {
    return false;
  }
}

async function waitOnboardingGone(page, timeoutMs = 8000) {
  try {
    await waitUntil(() => page.evaluate(() => document.getElementById('onboarding')?.hidden === true), timeoutMs, 150);
  } catch {
    /* 断言处会给出失败明细 */
  }
}

async function dragSlider(page, toRight) {
  const box = await page.locator('.thinking-slider').boundingBox();
  if (!box) throw new Error('无法获取 .thinking-slider 位置');
  const y = box.y + box.height / 2;
  const startX = toRight ? box.x + 16 : box.x + box.width - 16;
  const endX = toRight ? box.x + box.width - 2 : box.x + 2;
  await page.mouse.move(startX, y);
  await page.mouse.down();
  await page.mouse.move(endX, y, { steps: 16 });
  await page.mouse.up();
  await sleep(280);
}

async function ensureComposerIdle(page) {
  // 若有审批/提问浮层，先「稍后处理」，避免遮挡输入区
  const sheetClose = await page.$('.bridge-sheet [data-act="close"]');
  if (sheetClose) {
    await sheetClose.click({ force: true }).catch(() => {});
    await sleep(250);
  }
  // 当前会话若仍在运行，先清空草稿再点停止（避免把消息排进队列）
  const sendLabel = await page.evaluate(() => document.getElementById('send')?.getAttribute('aria-label') || '');
  if (sendLabel === '停止运行') {
    await page.locator('#prompt').fill('').catch(() => {});
    await page.click('#send', { force: true }).catch(() => {});
    await waitUntil(
      async () => (await page.evaluate(() => document.getElementById('send')?.getAttribute('aria-label') || '')) !== '停止运行',
      15000,
      250
    ).catch(() => {});
  }
  await page.keyboard.press('Escape').catch(() => {});
  await sleep(200);
}

async function openNewChat(page) {
  await ensureComposerIdle(page);
  await page.click('[data-do="new"]').catch(async () => {
    await page.click('[data-do="new"]', { force: true }).catch(() => {});
  });
  let ok = await waitUntil(() => page.evaluate(() => document.getElementById('home')?.hidden === false), 6000, 150).catch(() => false);
  if (!ok) {
    await page.click('[data-do="new"]', { force: true }).catch(() => {});
    ok = await waitUntil(() => page.evaluate(() => document.getElementById('home')?.hidden === false), 6000, 150).catch(() => false);
  }
  return Boolean(ok);
}

async function typeInPrompt(page, text) {
  // 先 Escape 关闭可能打开的抽屉/弹层，再强制聚焦输入框，避免被 #sessions 等元素拦截
  await page.keyboard.press('Escape').catch(() => {});
  await sleep(120);
  const prompt = page.locator('#prompt');
  await prompt.click({ force: true }).catch(() => {});
  await prompt.fill(text);
  return prompt.inputValue();
}

async function sliderState(page) {
  return page.evaluate(() => {
    const input = document.getElementById('effortRange');
    const slider = document.querySelector('.thinking-slider');
    const control = document.getElementById('modelControl');
    return {
      label: document.getElementById('effortLabel')?.textContent ?? null,
      ariaValuetext: input?.getAttribute('aria-valuetext') ?? null,
      value: input?.value ?? null,
      sliderClass: slider?.className ?? null,
      isUltra: Boolean(slider?.classList.contains('is-ultra')),
      controlText: (control?.textContent || '').replace(/\s+/g, ' ').trim(),
    };
  });
}

/* ------------------------------------------------------------------ *
 * 主流程
 * ------------------------------------------------------------------ */
async function main() {
  mkdirSync(EVIDENCE_DIR, { recursive: true });

  const distBefore = distSnapshot();
  const git = gitInfo();

  /* 预检：后端可达 */
  console.log('=== Preflight: 后端 API ===');
  const health = await apiGet('/api/health');
  if (!health.ok || !health.body || health.body.ok !== true) {
    console.error(`FATAL: 后端不可达或 health 异常：${BASE_URL}/api/health -> ${health.status} ${health.text.slice(0, 200)}`);
    process.exit(2);
  }
  const models = await apiGet('/api/models');
  const sessionsBefore = await apiGet('/api/sessions');
  const tokenUsage = await apiGet('/api/settings/token-usage');
  check('后端 /api/health 正常', health.body.ok === true, JSON.stringify(health.body));
  check('/api/models 可读取模型目录', models.ok && Array.isArray(models.body?.models), `status=${models.status} models=${models.body?.models?.length}`);
  check('/api/sessions 可读取会话列表', sessionsBefore.ok && Array.isArray(sessionsBefore.body?.sessions), `status=${sessionsBefore.status} sessions=${sessionsBefore.body?.sessions?.length}`);
  check('/api/settings/token-usage 可读取', tokenUsage.ok, `status=${tokenUsage.status} body=${tokenUsage.text.slice(0, 120)}`);
  const provider = String(health.body.provider || '');
  run.preflight = { provider, health: health.body, modelsStatus: models.status, sessionsStatus: sessionsBefore.status };
  const preexistingSessionIds = new Set(
    Array.isArray(sessionsBefore.body?.sessions) ? sessionsBefore.body.sessions.map((s) => s?.id).filter(Boolean) : []
  );

  const loaded = loadPlaywright();
  const playwright = loaded.playwright;
  const playwrightVersion = loaded.version || 'unknown';
  const chromiumPath = resolveChromium(playwright);
  const artifact = path.join(EVIDENCE_DIR, '21-e2e-ui-result.json');
  let browser = null;
  let cleanupPromise = null;
  const writeArtifact = () => {
    try {
      mkdirSync(EVIDENCE_DIR, { recursive: true });
      writeFileSync(artifact, JSON.stringify(run, null, 2), 'utf8');
    } catch {
      /* best-effort evidence */
    }
  };
  const archiveCreatedSessions = async () => {
    for (const sid of run.createdSessionIds) {
      if (!sid || preexistingSessionIds.has(sid)) continue;
      try {
        const response = await fetch(`${BASE_URL}/api/sessions/${encodeURIComponent(sid)}`, {
          method: 'PATCH',
          headers: { 'content-type': 'application/json', accept: 'application/json' },
          body: JSON.stringify({ archived: true }),
          signal: AbortSignal.timeout(5000),
        });
        const text = await response.text().catch(() => '');
        run.archivedSessions.push({ id: sid, status: response.status, ok: response.ok, detail: text.slice(0, 160) });
        if (!response.ok) note(`归档会话 ${sid} 失败：status=${response.status} ${text.slice(0, 120)}`);
      } catch (error) {
        run.archivedSessions.push({ id: sid, status: 0, ok: false, error: error.message });
        note(`归档会话 ${sid} 失败：${error.message}`);
      }
    }
  };
  const cleanup = () => {
    if (cleanupPromise) return cleanupPromise;
    cleanupPromise = (async () => {
      try {
        await archiveCreatedSessions();
      } catch (error) {
        note(`归档会话失败：${error.message}`);
      }
      if (browser) {
        const active = browser;
        browser = null;
        await active.close().catch(() => {});
      }
      writeArtifact();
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
    browser = await playwright.chromium.launch({
      executablePath: chromiumPath,
      headless: HEADLESS,
      args: ['--no-sandbox', '--disable-dev-shm-usage'],
    });
    run.environment = {
      node: process.version,
      playwright: playwrightVersion,
      chromiumPath,
      chromiumVersion: browser.version(),
      headless: HEADLESS,
      git,
      distBefore,
      targetUrl: BASE_URL,
      provider,
    };
  } catch (error) {
    process.off('SIGINT', onSigint);
    process.off('SIGTERM', onSigterm);
    await cleanup();
    throw error;
  }

  try {
    /* ---------------- Step A：桌面首页加载 ---------------- */
    const desktopCtx = await browser.newContext({ viewport: DESKTOP_VIEWPORT, locale: 'zh-CN' });
    await desktopCtx.addInitScript(() => {
      try {
        localStorage.setItem('budian-onboarded', 'true');
      } catch {
        /* ignore */
      }
    });
    const page = await desktopCtx.newPage();
    watchPage(page, 'desktop');

    await runStep('a', '首页加载（桌面 1440x900）无 console/pageerror', page, async (step) => {
      const resp = await page.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 20000 });
      check('首页 HTTP 200', resp && resp.status() === 200, `status=${resp ? resp.status() : 'no-response'}`);

      await page.waitForSelector('#prompt', { state: 'visible', timeout: 15000 });
      await page.waitForFunction(
        () => {
          const t = (document.getElementById('modelControl')?.textContent || '').trim();
          return t.length > 0 && !t.includes('正在读取');
        },
        { timeout: 20000 }
      );
      await waitOnboardingGone(page);
      await sleep(600);

      const info = await page.evaluate(() => {
        const visible = (el) => {
          if (!el) return false;
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        };
        return {
          title: document.title,
          appVisible: visible(document.getElementById('app')),
          promptVisible: visible(document.getElementById('prompt')),
          composerVisible: visible(document.getElementById('composer')),
          modelControl: (document.getElementById('modelControl')?.textContent || '').replace(/\s+/g, ' ').trim(),
          onboardingHidden: document.getElementById('onboarding')?.hidden === true,
          feedVisible: visible(document.getElementById('feed')),
          homeVisible: visible(document.getElementById('home')),
          sessions: document.querySelectorAll('#sessions .session').length,
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
          innerHeight: window.innerHeight,
        };
      });

      check('页面标题为 budian harness', /budian harness/i.test(info.title), info.title);
      check('应用主界面可见', info.appVisible);
      check('输入框 #prompt 可见可用', info.promptVisible && info.composerVisible);
      check('模型选择器已就绪（非加载态）', /deepseek|模型|选择|flash|glm|kimi|haiku|luna/i.test(info.modelControl), info.modelControl);
      check('首次引导层已跳过', info.onboardingHidden, `視口 ${info.innerWidth}x${info.innerHeight}`);
      check('会话列表或首页区域可见', info.feedVisible || info.homeVisible, `feed=${info.feedVisible} home=${info.homeVisible} sessions=${info.sessions}`);
      check('桌面视口无横向溢出', info.scrollWidth <= info.innerWidth + 1, `scrollWidth=${info.scrollWidth} innerWidth=${info.innerWidth}`);

      const apiStatuses = run.api.filter((r) => r.scope === 'desktop' && r.step === 'a');
      const statusOf = (p) => apiStatuses.filter((r) => r.path === p).map((r) => r.status);
      const healthOk = statusOf('/api/health').includes(200);
      const modelsOk = statusOf('/api/models').includes(200);
      const sessionsOk = statusOf('/api/sessions').includes(200);
      check('加载阶段核心接口返回 200', healthOk && modelsOk && sessionsOk, `health=${statusOf('/api/health')} models=${statusOf('/api/models')} sessions=${statusOf('/api/sessions')}`);

      const errs = run.consoleErrors.filter((e) => e.scope === 'desktop' && e.step === 'a');
      const pageErrs = run.pageErrors.filter((e) => e.scope === 'desktop' && e.step === 'a');
      check('加载阶段无 console error', errs.length === 0, errs.map((e) => e.text).join(' ; ') || '0 条');
      check('加载阶段无 pageerror', pageErrs.length === 0, pageErrs.map((e) => e.message).join(' ; ') || '0 条');

      await shot(page, step, '21-e2e-01-home-desktop.png');
    });

    /* ---------------- Step B：模型选择器 + 档位 + Ultra ---------------- */
    await runStep('b', '模型选择器档位 Low/High/Max/Ultra 与滑到顶 Ultra', page, async (step) => {
      await page.click('#modelControl');
      await page.waitForSelector('.model-picker', { state: 'visible', timeout: 10000 });
      await page.waitForSelector('#effortRange', { state: 'attached', timeout: 10000 });
      await sleep(400);

      const meta = await page.evaluate(() => {
        const input = document.getElementById('effortRange');
        const models = [...document.querySelectorAll('.picker-model')].map((b) => ({
          id: b.getAttribute('data-value'),
          pressed: b.getAttribute('aria-pressed') === 'true',
        }));
        return {
          pickerOpen: Boolean(document.querySelector('.model-picker')),
          rangeMax: input?.max ?? null,
          rangeMin: input?.min ?? null,
          stops: document.querySelectorAll('.thinking-stops i').length,
          models,
          pressed: models.find((m) => m.pressed)?.id ?? null,
          initial: {
            label: document.getElementById('effortLabel')?.textContent ?? null,
            class: document.querySelector('.thinking-slider')?.className ?? null,
          },
        };
      });
      check('模型选择器已打开', meta.pickerOpen);
      check('模型列表包含当前选中模型', Boolean(meta.pressed), `pressed=${meta.pressed}`);
      check('思考档位有 4 档（range 0..3）', meta.rangeMax === '3' && meta.rangeMin === '0', `min=${meta.rangeMin} max=${meta.rangeMax} stops=${meta.stops}`);
      check('滑杆有 4 个档位刻度点', meta.stops === 4, `stops=${meta.stops}`);
      await shot(page, step, '21-e2e-02-model-picker.png');

      // 逐档验证标签
      const labels = [];
      for (let i = 0; i <= 3; i += 1) {
        await page.evaluate((idx) => {
          const input = document.getElementById('effortRange');
          input.value = String(idx);
          input.dispatchEvent(new Event('input', { bubbles: true }));
        }, i);
        await sleep(180);
        const st = await sliderState(page);
        labels.push(st.label);
      }
      check('档位标签顺序为 Low/High/Max/Ultra', labels.join('/') === 'Low/High/Max/Ultra', labels.join('/'));

      // 真实指针拖动：先拖到左端，再滑到顶
      await dragSlider(page, false);
      await waitLabel(page, 'Low');
      const low = await sliderState(page);
      check('拖动到最左显示 Low', low.label === 'Low', `label=${low.label} value=${low.value}`);

      await dragSlider(page, true);
      await waitLabel(page, 'Ultra');
      const ultra = await sliderState(page);
      check('拖动滑到顶显示 Ultra', ultra.label === 'Ultra', `label=${ultra.label} value=${ultra.value}`);
      check('滑到顶 .thinking-slider 带 is-ultra 类', ultra.isUltra && /\bis-ultra\b/.test(ultra.sliderClass || ''), `class="${ultra.sliderClass}"`);
      check('滑到顶 aria-valuetext=Ultra', ultra.ariaValuetext === 'Ultra', `aria-valuetext=${ultra.ariaValuetext}`);
      check('模型控件档位显示 ULTRA', /ultra/i.test(ultra.controlText), ultra.controlText);
      await shot(page, step, '21-e2e-03-effort-ultra.png');

      // 关闭选择器，恢复界面
      await page.keyboard.press('Escape');
      await sleep(350);
      const closed = await page.evaluate(() => document.getElementById('popover')?.hidden === true);
      check('Escape 可关闭模型选择器', closed);
    });

    /* ---------------- Step C：发送消息 + 落库校验 ---------------- */
    await runStep('c', '发送消息收到回答并落库', page, async (step) => {
      const homeVisible = await openNewChat(page);
      await sleep(300);
      check('新建对话进入首页', homeVisible);

      const marker = `E2E落库校验-${Date.now()}`;
      const sessionRespPromise = page.waitForResponse(
        (r) => {
          try {
            return r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/sessions';
          } catch {
            return false;
          }
        },
        { timeout: 20000 }
      );
      const messageRespPromise = page.waitForResponse(
        (r) => {
          try {
            return r.request().method() === 'POST' && /^\/api\/sessions\/[^/]+\/messages$/.test(new URL(r.url()).pathname);
          } catch {
            return false;
          }
        },
        { timeout: 20000 }
      );

      const filled = await typeInPrompt(page, marker);
      check('输入框可输入消息', filled === marker, `filled=${filled}`);
      await page.locator('#prompt').press('Enter');

      const sessionResp = await sessionRespPromise;
      let sid = null;
      try {
        sid = (await sessionResp.json())?.id ?? null;
      } catch {
        sid = null;
      }
      check('发送前自动创建会话（POST /api/sessions 200）', sessionResp.status() === 200 && Boolean(sid), `status=${sessionResp.status()} id=${sid}`);
      if (sessionResp.status() === 200 && sid && !preexistingSessionIds.has(sid)) {
        run.createdSessionId = sid;
        if (!run.createdSessionIds.includes(sid)) run.createdSessionIds.push(sid);
      }

      const messageResp = await messageRespPromise;
      const messageUrl = messageResp.url();
      check(
        '消息提交成功（POST /api/sessions/{id}/messages）',
        [200, 202].includes(messageResp.status()) && Boolean(sid) && messageUrl.includes(`/api/sessions/${sid}/messages`),
        `status=${messageResp.status()} url=${messageUrl}`
      );

      // 等待界面回答
      let uiAnswerText = '';
      try {
        await page.waitForFunction(
          () => [...document.querySelectorAll('#conversation .answer')].some((a) => (a.textContent || '').trim().length > 0),
          { timeout: 20000 }
        );
        uiAnswerText = await page.evaluate(() => {
          const answers = [...document.querySelectorAll('#conversation .answer')];
          return (answers[answers.length - 1]?.textContent || '').trim();
        });
      } catch {
        uiAnswerText = '';
      }
      check('界面出现回答气泡', uiAnswerText.length > 0, `length=${uiAnswerText.length}`);
      if (provider === 'mock') {
        check('回答与本次输入对应（mock 回显标记）', uiAnswerText.includes(marker), uiAnswerText.slice(0, 90));
      } else {
        note(`provider=${provider}，跳过 mock 回显断言，仅验证回答非空`);
      }

      // 后端落库校验
      let stored = null;
      try {
        stored = await waitUntil(async () => {
          const r = await apiGet(`/api/sessions/${encodeURIComponent(sid)}/messages`);
          if (r.status !== 200 || !Array.isArray(r.body?.messages)) return false;
          const messages = r.body.messages;
          const userIdx = messages.findIndex((m) => m.role === 'user' && String(m.content || '').includes(marker));
          if (userIdx < 0) return false;
          const assistant = messages.slice(userIdx + 1).find((m) => m.role === 'assistant' && String(m.content || '').trim());
          return assistant ? { messages, assistant } : false;
        }, 8000, 300);
      } catch {
        stored = null;
      }
      check('后端已落库本次 user 消息', Boolean(stored), `session=${sid}`);
      check('后端已落库 assistant 回答', Boolean(stored?.assistant), stored?.assistant ? String(stored.assistant.content).slice(0, 90) : '未查到 assistant 消息');
      if (stored?.assistant && uiAnswerText) {
        const a = norm(uiAnswerText);
        const b = norm(stored.assistant.content);
        const consistent = a === b || b.includes(a) || a.includes(b);
        check('界面回答与后端落库内容一致', consistent, `ui=${a.slice(0, 60)} db=${b.slice(0, 60)}`);
      }

      await shot(page, step, '21-e2e-04-message-answer.png');
    });

    /* ---------------- Step D：设置页 + Tokens ---------------- */
    await runStep('d', '设置页可打开并显示「共消耗 Tokens」区域', page, async (step) => {
      await page.click('[data-do="settings"]');
      await page.waitForFunction(() => document.getElementById('settingsPage')?.hidden === false, { timeout: 10000 });
      await sleep(500);
      const opened = await page.evaluate(() => {
        const visible = (el) => {
          if (!el) return false;
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        };
        return {
          pageVisible: visible(document.getElementById('settingsPage')),
          bodyVisible: visible(document.getElementById('settingsPageBody')),
          bodyText: (document.getElementById('settingsPageBody')?.innerText || '').slice(0, 120),
          basicHasUsage: Boolean(document.querySelector('#settingsPageBody .settings-usage')),
        };
      });
      check('设置页可打开', opened.pageVisible);
      check('设置页主体 #settingsPageBody 可见', opened.bodyVisible, opened.bodyText.replace(/\n/g, ' | '));
      if (!opened.basicHasUsage) {
        note('「共消耗 Tokens」区域不在默认「基础」tab，需切换到「模型」tab（信息架构观察项，不计失败）');
      }
      await shot(page, step, '21-e2e-05-settings.png');

      const modelTab = await page.$('[data-do="settings-tab"][data-value="模型"]');
      check('设置页存在「模型」tab', Boolean(modelTab));
      if (modelTab) {
        await modelTab.click();
        await page.waitForSelector('#settingsTokenUsage', { state: 'attached', timeout: 10000 });
        await waitUntil(async () => {
          const t = await page.evaluate(() => document.getElementById('settingsTokenUsage')?.textContent?.trim() || '');
          return t.length > 0 && !t.includes('正在读取');
        }, 8000, 200).catch(() => {});
        const usage = await page.evaluate(() => {
          const visible = (el) => {
          if (!el) return false;
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        };
          const section = document.querySelector('#settingsPageBody .settings-usage');
          return {
            sectionVisible: visible(section),
            sectionText: (section?.innerText || '').replace(/\s+/g, ' ').trim(),
            tokenText: (document.getElementById('settingsTokenUsage')?.textContent || '').trim(),
          };
        });
        check('「共消耗 Tokens」区域可见', usage.sectionVisible && /共消耗\s*Tokens/.test(usage.sectionText), usage.sectionText.slice(0, 140));
        check('Tokens 数值/状态已渲染', usage.tokenText.length > 0, usage.tokenText);
        const usageApi = run.api.filter((r) => r.path === '/api/settings/token-usage');
        check('用量接口 /api/settings/token-usage 返回 200', usageApi.some((r) => r.status === 200), usageApi.map((r) => r.status).join(',') || '未捕获');
        await shot(page, step, '21-e2e-06-settings-tokens.png');
      }

      // 关闭设置页，回到工作区（后续旅程依赖）
      const closeBtn = await page.$('[data-do="close-settings"]');
      check('设置页可返回工作区（关闭按钮存在）', Boolean(closeBtn));
      if (closeBtn) {
        await closeBtn.click();
        await sleep(500);
      }
      const backToApp = await page.evaluate(() => document.getElementById('settingsPage')?.hidden === true);
      check('设置页关闭后回到工作区', backToApp);
    });

    /* ---------------- Step G：子代理协作 + 审批联调 ---------------- */
    await runStep('g', '子代理协作 + 审批（允许本次 → 调研子代理）', page, async (step) => {
      await ensureComposerIdle(page);

      // 切到「替我审批」模式（UI 当前文案为「持续审批」）
      await page.click('#permission');
      await page.waitForSelector('.permission-option[data-value="ask"]', { state: 'visible', timeout: 8000 });
      const permissionOptions = await page.evaluate(() =>
        [...document.querySelectorAll('.permission-option')].map((b) => (b.innerText || '').replace(/\s+/g, ' ').trim())
      );
      await page.click('.permission-option[data-value="ask"]');
      await sleep(400);
      const permissionUi = await page.evaluate(() => ({
        buttonText: (document.getElementById('permission')?.innerText || '').replace(/\s+/g, ' ').trim(),
        popoverHidden: document.getElementById('popover')?.hidden === true,
      }));
      check(
        '可切换到审批（替我审批）权限模式',
        /审批/.test(permissionUi.buttonText) && permissionUi.popoverHidden,
        `button="${permissionUi.buttonText}" options=${permissionOptions.join(' | ')}`
      );
      if (!/替我审批/.test(permissionOptions.join(' '))) {
        note('权限模式 UI 文案为「持续审批」，与需求/PRD 中的「替我审批」不一致（文案口径差异）');
      }

      const homeVisible = await openNewChat(page);
      check('审批旅程新建对话进入首页', homeVisible);

      const sessionRespPromise = page.waitForResponse(
        (r) => {
          try {
            return r.request().method() === 'POST' && new URL(r.url()).pathname === '/api/sessions';
          } catch {
            return false;
          }
        },
        { timeout: 20000 }
      );
      const messageRespPromise = page.waitForResponse(
        (r) => {
          try {
            return r.request().method() === 'POST' && /^\/api\/sessions\/[^/]+\/messages$/.test(new URL(r.url()).pathname);
          } catch {
            return false;
          }
        },
        { timeout: 20000 }
      );

      const filled = await typeInPrompt(page, '请演示子代理协作');
      check('审批旅程输入框可输入', filled === '请演示子代理协作', `filled=${filled}`);
      await page.locator('#prompt').press('Enter');

      const sessionResp = await sessionRespPromise;
      let sid = null;
      try {
        sid = (await sessionResp.json())?.id ?? null;
      } catch {
        sid = null;
      }
      check('审批旅程自动创建会话', sessionResp.status() === 200 && Boolean(sid), `status=${sessionResp.status()} id=${sid}`);
      if (sessionResp.status() === 200 && sid && !preexistingSessionIds.has(sid) && !run.createdSessionIds.includes(sid)) {
        run.createdSessionIds.push(sid);
      }
      const messageResp = await messageRespPromise;
      check('审批旅程消息已提交', [200, 202].includes(messageResp.status()), `status=${messageResp.status()}`);

      // 等审批卡出现
      let sheetInfo = null;
      try {
        await page.waitForSelector('.bridge-sheet', { state: 'visible', timeout: 25000 });
        sheetInfo = await page.evaluate(() => {
          const sheet = document.querySelector('.bridge-sheet');
          return {
            title: sheet.querySelector('#bridge-sheet-title')?.textContent || '',
            tool: sheet.querySelector('.bridge-detail summary')?.textContent || '',
            options: [...sheet.querySelectorAll('.bridge-option strong')].map((n) => (n.textContent || '').trim()),
            radioCount: sheet.querySelectorAll('.bridge-option input[type="radio"]').length,
            confirmText: (sheet.querySelector('[data-act="confirm"]')?.textContent || '').trim(),
            confirmDisabled: Boolean(sheet.querySelector('[data-act="confirm"]')?.disabled),
          };
        });
      } catch (e) {
        note(`等待审批卡失败：${e.message}`);
      }
      check('审批卡出现', Boolean(sheetInfo), sheetInfo ? `${sheetInfo.title} / ${sheetInfo.tool}` : '未出现 .bridge-sheet');
      check(
        '审批卡含三个决定选项（允许本次/允许并不再询问/不允许（单次））',
        Boolean(sheetInfo) &&
          sheetInfo.radioCount === 3 &&
          ['允许本次', '允许并不再询问', '不允许（单次）'].every((label) => sheetInfo.options.includes(label)),
        sheetInfo ? sheetInfo.options.join(' | ') : '无'
      );
      check(
        '审批卡默认不可直接确认（需先选择）',
        Boolean(sheetInfo) && sheetInfo.confirmDisabled === true && sheetInfo.confirmText === '确认',
        sheetInfo ? `confirmDisabled=${sheetInfo.confirmDisabled} confirmText=${sheetInfo.confirmText}` : '无'
      );
      await shot(page, step, '21-e2e-09-approval-card.png');

      // 选择「允许本次」并确认
      const allowOnceOption = page.locator('.bridge-sheet .bridge-option').filter({
        has: page.locator('strong', { hasText: /^允许本次$/ }),
      });
      await allowOnceOption.locator('input[type="radio"]').check();
      await sleep(200);
      const choiceState = await page.evaluate(() => {
        const b = document.querySelector('.bridge-sheet [data-act="confirm"]');
        const checked = document.querySelector('.bridge-sheet .bridge-option input[type="radio"]:checked');
        const label = (checked?.closest('.bridge-option')?.querySelector('strong')?.textContent || '').trim();
        return { confirmEnabled: Boolean(b) && !b.disabled, label };
      });
      check(
        '选择「允许本次」后确认按钮可用',
        choiceState.confirmEnabled && choiceState.label === '允许本次',
        `confirmEnabled=${choiceState.confirmEnabled} selected=${choiceState.label}`,
      );
      const approvalRespPromise = page.waitForResponse(
        (r) => {
          try {
            return r.request().method() === 'POST' && /^\/api\/approvals\/[^/]+$/.test(new URL(r.url()).pathname);
          } catch {
            return false;
          }
        },
        { timeout: 15000 }
      );
      await page.click('.bridge-sheet [data-act="confirm"]');
      const approvalResp = await approvalRespPromise;
      let approvalBody = null;
      try {
        approvalBody = await approvalResp.json();
      } catch {
        approvalBody = null;
      }
      check(
        '点击确认后审批提交成功（decision=allow）',
        approvalResp.status() === 200 && approvalBody?.decision === 'allow',
        `status=${approvalResp.status()} body=${JSON.stringify(approvalBody)}`
      );

      // 等子代理出现在界面
      try {
        await page.waitForFunction(() => document.body.innerText.includes('调研子代理'), { timeout: 30000 });
      } catch {
        /* 断言处记录失败 */
      }
      const rosterSeen = await page.evaluate(() => document.body.innerText.includes('调研子代理'));
      check('界面出现「调研子代理」', rosterSeen);

      // 允许后右侧面板是否自动打开（记录事实，不直接判失败）
      const autoOpen = await page.evaluate(() => {
        const hidden = document.getElementById('app')?.classList.contains('hide-right');
        const text = document.getElementById('inspectorBody')?.innerText || '';
        return { hidden, hasAgent: text.includes('调研子代理'), text: text.slice(0, 80) };
      });
      if (!autoOpen.hidden) note(`审批允许后右侧面板已自动展开（含子代理：${autoOpen.hasAgent}）`);
      else note('审批允许后右侧子代理面板未自动展开，需要点顶栏「子代理」状态后再打开右侧栏（交互发现项）');

      // 打开右侧子代理面板：顶栏状态 → 子代理 → 打开右侧栏
      if (autoOpen.hidden) {
        await page.click('.top-task');
        await sleep(500);
        const previewVisible = await page.evaluate(() => document.getElementById('statusPreview')?.hidden === false);
        check('顶栏状态面板可打开', previewVisible);
        const agentsRow = await page.$('[data-do="status-open"][data-value="agents"]');
        check('状态面板含「子代理」入口', Boolean(agentsRow));
        if (agentsRow) {
          await agentsRow.click();
          await sleep(700);
        }
      }
      const inspector = await page.evaluate(() => {
        const visible = (el) => {
          if (!el) return false;
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        };
        return {
          panelVisible: !document.getElementById('app')?.classList.contains('hide-right'),
          bodyVisible: visible(document.getElementById('inspectorBody')),
          bodyText: (document.getElementById('inspectorBody')?.innerText || '').replace(/\s+/g, ' ').trim(),
          rows: [...document.querySelectorAll('#inspectorBody .agent-launch')].map((b) => (b.innerText || '').replace(/\s+/g, ' ').trim()),
          selectedTab: document.querySelector('.inspector-tab[aria-selected="true"]')?.getAttribute('data-value') || null,
        };
      });
      check('右侧子代理面板可见', inspector.panelVisible && inspector.bodyVisible, `selectedTab=${inspector.selectedTab}`);
      // P16：主对话里保留子智能体启动行（标识 + 子智能体 + 名字 + 状态/时长）
      const launch = await page.evaluate(() =>
        [...document.querySelectorAll('#feed [data-do="agent"]')].map((b) => (b.innerText || '').replace(/\s+/g, ' ').trim())
      );
      check('主对话出现子智能体启动行', launch.some((row) => row.includes('子智能体') && row.includes('调研子代理')), launch.join(' | ') || '无');
      await shot(page, step, '21-e2e-10-agents-panel.png');

      // 等子代理完成并回传
      let finalText = '';
      try {
        finalText = await waitUntil(
          async () => {
            const text = await page.evaluate(() =>
              [...document.querySelectorAll('#conversation .answer')].map((a) => a.textContent || '').join('\n')
            );
            return text.includes('子代理') && text.includes('已完成') ? text : false;
          },
          30000,
          300
        );
      } catch {
        finalText = '';
      }
      check('主代理最终回复包含子代理结果', Boolean(finalText) && /子代理/.test(String(finalText)), String(finalText || '').replace(/\s+/g, ' ').slice(0, 160));
      // P04/§7：右侧列表只显示运行中的子代理，已完成的不能留在列表里
      const panelAfterDone = await page.evaluate(() => {
        const tab = document.querySelector('.inspector-tab[data-value="agents"]');
        tab?.click();
        const body = document.getElementById('inspectorBody');
        return { text: (body?.innerText || '').replace(/\s+/g, ' ').trim(), rows: [...(body?.querySelectorAll('.agent-launch') || [])].map((b) => b.innerText) };
      });
      check('已结束子代理不在右栏列表（只列运行中）', !panelAfterDone.rows.some((row) => row.includes('调研子代理')), panelAfterDone.text.slice(0, 80));
      await shot(page, step, '21-e2e-11-delegation-done.png');

      // 后端事件校验
      if (sid) {
        let events = null;
        try {
          events = await waitUntil(
            async () => {
              const r = await apiGet(`/api/sessions/${encodeURIComponent(sid)}/events`);
              if (r.status !== 200 || !Array.isArray(r.body?.events)) return false;
              const spawned = r.body.events.find((e) => e.type === 'agent.spawned');
              const completed = r.body.events.find((e) => e.type === 'agent.completed');
              return spawned && completed ? { spawned, completed } : false;
            },
            15000,
            300
          );
        } catch {
          events = null;
        }
        check(
          '后端事件含 agent.spawned（调研子代理）',
          Boolean(events?.spawned) && events.spawned.data?.name === '调研子代理',
          events?.spawned ? JSON.stringify(events.spawned.data).slice(0, 140) : '未捕获'
        );
        check(
          '后端事件含 agent.completed 且有输出',
          Boolean(events?.completed) && Boolean(events.completed.data?.output),
          events?.completed ? String(events.completed.data.output).slice(0, 120) : '未捕获'
        );
      }
    });

    /* ---------------- 桌面错误汇总 ---------------- */
    await runStep('f', '桌面运行期 console/pageerror 汇总', page, async () => {
      const errs = run.consoleErrors.filter((e) => e.scope === 'desktop');
      const pageErrs = run.pageErrors.filter((e) => e.scope === 'desktop');
      check('桌面全流程无 console error', errs.length === 0, errs.map((e) => `[${e.step}] ${e.text}`).join(' ; ') || '0 条');
      check('桌面全流程无 pageerror', pageErrs.length === 0, pageErrs.map((e) => `[${e.step}] ${e.message}`).join(' ; ') || '0 条');
      const warnings = [...new Set(run.warnings.filter((w) => w.scope === 'desktop').map((w) => w.text))];
      if (warnings.length) note(`桌面存在 console warning（非 error）：${warnings.join(' ; ')}`);
    });

    await desktopCtx.close();

    /* ---------------- Step E：移动端 ---------------- */
    const mobileCtx = await browser.newContext({
      viewport: MOBILE_VIEWPORT,
      isMobile: true,
      hasTouch: true,
      deviceScaleFactor: 2,
      locale: 'zh-CN',
    });
    await mobileCtx.addInitScript(() => {
      try {
        localStorage.setItem('budian-onboarded', 'true');
      } catch {
        /* ignore */
      }
    });
    const mobilePage = await mobileCtx.newPage();
    watchPage(mobilePage, 'mobile');

    await runStep('e', '移动端 390x844 首页与输入框可用', mobilePage, async (step) => {
      const resp = await mobilePage.goto(BASE_URL + '/', { waitUntil: 'domcontentloaded', timeout: 20000 });
      check('移动端首页 HTTP 200', resp && resp.status() === 200, `status=${resp ? resp.status() : 'no-response'}`);
      await mobilePage.waitForSelector('#prompt', { state: 'visible', timeout: 15000 });
      await waitUntil(async () => {
        const t = await mobilePage.evaluate(() => (document.getElementById('modelControl')?.textContent || '').trim());
        return t.length > 0 && !t.includes('正在读取');
      }, 20000, 250);
      await waitOnboardingGone(mobilePage);
      await sleep(500);

      const info = await mobilePage.evaluate(() => {
        const visible = (el) => {
          if (!el) return false;
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        };
        const box = (el) => {
          const r = el?.getBoundingClientRect();
          return r ? { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) } : null;
        };
        return {
          inner: [window.innerWidth, window.innerHeight],
          scrollWidth: document.documentElement.scrollWidth,
          appClass: document.getElementById('app')?.className || '',
          appVisible: visible(document.getElementById('app')),
          promptVisible: visible(document.getElementById('prompt')),
          promptBox: box(document.getElementById('prompt')),
          sendVisible: visible(document.getElementById('send')),
          modelControl: (document.getElementById('modelControl')?.textContent || '').replace(/\s+/g, ' ').trim(),
          onboardingHidden: document.getElementById('onboarding')?.hidden === true,
        };
      });

      check('移动端视口为 390x844', info.inner[0] === 390 && info.inner[1] === 844, `inner=${info.inner.join('x')}`);
      check('移动端主界面可见', info.appVisible && info.promptVisible);
      check('移动端无横向溢出', info.scrollWidth <= info.inner[0] + 1, `scrollWidth=${info.scrollWidth} innerWidth=${info.inner[0]}`);
      check('输入框尺寸可用', Boolean(info.promptBox) && info.promptBox.w >= 280 && info.promptBox.h >= 30, JSON.stringify(info.promptBox));
      check('发送按钮可见', info.sendVisible);
      check('移动端模型控件已就绪', info.modelControl.length > 0 && !info.modelControl.includes('正在读取'), info.modelControl);
      check('移动端引导层已跳过', info.onboardingHidden);

      const typed = await typeInPrompt(mobilePage, '移动端输入检查');
      check('移动端输入框可输入文字', typed === '移动端输入检查', `value=${typed}`);
      await shot(mobilePage, step, '21-e2e-07-mobile-chat.png');
      await mobilePage.fill('#prompt', '');

      // 打开抽屉 → 首页
      await mobilePage.click('.reveal-left');
      await sleep(600);
      const drawer = await mobilePage.evaluate(() => ({
        scrimVisible: document.getElementById('scrim')?.hidden === false,
        homeButtonVisible: Boolean(document.querySelector('.brand[data-do="home"]')?.getClientRects().length),
      }));
      check('移动端可打开会话抽屉', drawer.scrimVisible && drawer.homeButtonVisible);
      await mobilePage.click('[data-do="home"]');
      await sleep(500);
      const drawerAfterHome = await mobilePage.evaluate(() => ({
        open: !document.getElementById('app')?.classList.contains('hide-left'),
        scrimHidden: document.getElementById('scrim')?.hidden !== false,
        sidebarWidth: Math.round(document.querySelector('.sidebar')?.getBoundingClientRect().width || 0),
        innerWidth: window.innerWidth,
      }));
      if (drawerAfterHome.open) {
        note(`移动端从抽屉点「budian harness」回首页后抽屉未自动关闭（sidebarWidth=${drawerAfterHome.sidebarWidth}），需手动点遮罩关闭（交互发现项）`);
        if (!drawerAfterHome.scrimHidden) {
          // 遮罩被侧栏压住，点侧栏右侧的空白区域关闭
          const clickX = Math.min(
            drawerAfterHome.innerWidth - 8,
            Math.max(drawerAfterHome.sidebarWidth + 24, Math.round(drawerAfterHome.innerWidth * 0.92))
          );
          await mobilePage.mouse.click(clickX, 420);
          await sleep(500);
        }
      }
      const drawerClosed = await mobilePage.evaluate(() => document.getElementById('app')?.classList.contains('hide-left') === true);
      check('点击遮罩可关闭移动端抽屉', drawerClosed);
      const home = await mobilePage.evaluate(() => {
        const visible = (el) => {
          if (!el) return false;
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0;
        };
        return {
          homeVisible: visible(document.getElementById('home')),
          homeHidden: document.getElementById('home')?.hidden,
          feedHidden: document.getElementById('feed')?.hidden,
          greeting: (document.getElementById('greeting')?.textContent || '').trim(),
          promptVisible: visible(document.getElementById('prompt')),
          scrollWidth: document.documentElement.scrollWidth,
          innerWidth: window.innerWidth,
        };
      });
      check('移动端可进入首页', home.homeVisible && home.feedHidden === true);
      check('首页问候语可见', home.greeting.length > 0, home.greeting);
      check('移动端首页输入框仍可用', home.promptVisible);
      check('移动端首页无横向溢出', home.scrollWidth <= home.innerWidth + 1, `scrollWidth=${home.scrollWidth}`);
      const typedHome = await typeInPrompt(mobilePage, '移动端首页输入检查');
      check('移动端首页输入框可输入文字', typedHome === '移动端首页输入检查', `value=${typedHome}`);
      await shot(mobilePage, step, '21-e2e-08-mobile-home.png');

      const errs = run.consoleErrors.filter((e) => e.scope === 'mobile');
      const pageErrs = run.pageErrors.filter((e) => e.scope === 'mobile');
      check('移动端无 console error', errs.length === 0, errs.map((e) => e.text).join(' ; ') || '0 条');
      check('移动端无 pageerror', pageErrs.length === 0, pageErrs.map((e) => e.message).join(' ; ') || '0 条');
    });

    await mobileCtx.close();
  } finally {
    process.off('SIGINT', onSigint);
    process.off('SIGTERM', onSigterm);
    await cleanup();
  }

  /* ---------------- 汇总 ---------------- */
  run.finishedAt = new Date().toISOString();
  run.distAfter = distSnapshot();
  run.distChangedDuringRun = JSON.stringify(distBefore) !== JSON.stringify(run.distAfter);
  if (run.distChangedDuringRun) note('运行期间 dist/ 文件发生变化（队长可能正在改前端），本次结果对应当次快照');
  run.summary = {
    passed: run.steps.filter((s) => s.status === 'passed').length,
    failed: run.steps.filter((s) => s.status === 'failed').length,
    assertions: run.steps.reduce((n, s) => n + s.assertions.length, 0),
    failedAssertions: run.steps.reduce((n, s) => n + s.assertions.filter((a) => !a.ok).length, 0),
    preflightAssertions: run.preflightChecks.length,
    failedPreflightAssertions: run.preflightChecks.filter((a) => !a.ok).length,
    consoleErrors: run.consoleErrors.length,
    pageErrors: run.pageErrors.length,
    createdSessions: run.createdSessionIds.length,
    archivedSessions: run.archivedSessions.filter((item) => item.ok).length,
  };

  writeFileSync(artifact, JSON.stringify(run, null, 2), 'utf8');

  console.log('\n=== Summary ===');
  if (run.preflightChecks.length) {
    const failedPre = run.preflightChecks.filter((a) => !a.ok);
    console.log(`${failedPre.length ? 'FAIL' : 'PASS'}  Preflight 后端预检 (${run.preflightChecks.length - failedPre.length}/${run.preflightChecks.length})`);
    for (const f of failedPre) console.log(`        FAIL: ${f.name} — ${f.detail ?? ''}`);
  }
  for (const s of run.steps) {
    const failed = s.assertions.filter((a) => !a.ok);
    console.log(`${s.status === 'passed' ? 'PASS' : 'FAIL'}  Step ${s.id} ${s.title} (${s.assertions.length - failed.length}/${s.assertions.length})`);
    for (const f of failed) console.log(`        FAIL: ${f.name} — ${f.detail ?? ''}`);
  }
  console.log(`assertions: ${run.summary.assertions - run.summary.failedAssertions}/${run.summary.assertions} (preflight ${run.summary.preflightAssertions - run.summary.failedPreflightAssertions}/${run.summary.preflightAssertions})`);
  console.log(`console errors: ${run.summary.consoleErrors}; pageerrors: ${run.summary.pageErrors}`);
  console.log(`artifact: ${artifact}`);
  console.log(`created sessions (${run.createdSessionIds.length}): ${run.createdSessionIds.length ? run.createdSessionIds.join(', ') : '(none)'}`);
  if (run.archivedSessions.length) {
    console.log(`archived sessions: ${run.archivedSessions.filter((item) => item.ok).length}/${run.archivedSessions.length}`);
  }

  const failedTotal = run.summary.failedAssertions + run.summary.failedPreflightAssertions + run.summary.consoleErrors + run.summary.pageErrors;
  process.exit(failedTotal === 0 ? 0 : 1);
}

main().catch((e) => {
  console.error('FATAL:', e && (e.stack || e.message) || e);
  try {
    mkdirSync(EVIDENCE_DIR, { recursive: true });
    writeFileSync(
      path.join(EVIDENCE_DIR, '21-e2e-ui-result.json'),
      JSON.stringify({ ...run, fatal: String(e && (e.stack || e.message) || e) }, null, 2),
      'utf8'
    );
  } catch {
    /* ignore */
  }
  process.exit(2);
});
