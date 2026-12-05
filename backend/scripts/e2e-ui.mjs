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
 * 用法：
 *   cd /root/.dsh/profiles/web/node_modules && node /root/workspace/budian-harness/backend/scripts/e2e-ui.mjs
 *   或任意目录：node backend/scripts/e2e-ui.mjs   （脚本自带 playwright 解析路径）
 *
 * 环境变量：
 *   BUDIAN_E2E_URL        默认 http://127.0.0.1:8787
 *   BUDIAN_E2E_EVIDENCE   默认 /root/workspace/audit/evidence
 *   BUDIAN_E2E_HEADED=1   有头运行（调试用）
 *   BUDIAN_E2E_CHROME     Chromium 可执行文件路径
 *
 * 退出码：0 = 全部通过；1 = 存在断言失败；2 = 环境/启动致命错误（后端不可达等）。
 * 副作用：每次运行会在后端新建 1 个会话并发送 1 条测试消息（后端无删除会话接口）。
 * 不修改 dist/ 与后端代码。
 */

import { createRequire } from 'node:module';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '..', '..');
const BASE_URL = (process.env.BUDIAN_E2E_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
const EVIDENCE_DIR = process.env.BUDIAN_E2E_EVIDENCE || '/root/workspace/audit/evidence';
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
  if (process.env.PLAYWRIGHT_MODULES) candidates.push(createRequire(path.join(process.env.PLAYWRIGHT_MODULES, 'noop.js')));
  candidates.push(createRequire('/root/.dsh/profiles/web/node_modules/'));
  candidates.push(createRequire(import.meta.url));
  for (const req of new Set(candidates)) {
    try {
      return req('playwright');
    } catch {
      /* try next */
    }
  }
  throw new Error('无法加载 playwright：请在 /root/.dsh/profiles/web/node_modules 下运行，或设置 PLAYWRIGHT_MODULES');
}

function resolveChromium(playwright) {
  const candidates = [process.env.BUDIAN_E2E_CHROME, DEFAULT_CHROME].filter(Boolean);
  for (const p of candidates) if (p && existsSync(p)) return p;
  try {
    const bundled = playwright.chromium.executablePath();
    if (bundled && existsSync(bundled)) return bundled;
  } catch {
    /* ignore */
  }
  throw new Error(`找不到 Chromium 可执行文件，候选：${candidates.join(', ')}`);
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

  const playwright = loadPlaywright();
  let playwrightVersion = 'unknown';
  try {
    const req = createRequire('/root/.dsh/profiles/web/node_modules/');
    playwrightVersion = req('playwright/package.json').version;
  } catch {
    /* ignore */
  }
  const chromiumPath = resolveChromium(playwright);
  const browser = await playwright.chromium.launch({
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
      check('模型选择器已就绪（非加载态）', /deepseek|模型|选择/i.test(info.modelControl), info.modelControl);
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
      await page.click('[data-do="new"]');
      await page.waitForFunction(() => document.getElementById('home')?.hidden === false, { timeout: 8000 });
      await sleep(300);
      const homeVisible = await page.evaluate(() => document.getElementById('home')?.hidden === false);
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

      await page.fill('#prompt', marker);
      const filled = await page.inputValue('#prompt');
      check('输入框可输入消息', filled === marker, `filled=${filled}`);
      await page.press('#prompt', 'Enter');

      const sessionResp = await sessionRespPromise;
      let sid = null;
      try {
        sid = (await sessionResp.json())?.id ?? null;
      } catch {
        sid = null;
      }
      check('发送前自动创建会话（POST /api/sessions 200）', sessionResp.status() === 200 && Boolean(sid), `status=${sessionResp.status()} id=${sid}`);
      run.createdSessionId = sid;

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

      await mobilePage.fill('#prompt', '移动端输入检查');
      const typed = await mobilePage.inputValue('#prompt');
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
      if (await mobilePage.locator('#scrim').isVisible()) {
        await mobilePage.click('#scrim');
        await sleep(400);
      }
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
      await mobilePage.fill('#prompt', '移动端首页输入检查');
      const typedHome = await mobilePage.inputValue('#prompt');
      check('移动端首页输入框可输入文字', typedHome === '移动端首页输入检查', `value=${typedHome}`);
      await shot(mobilePage, step, '21-e2e-08-mobile-home.png');

      const errs = run.consoleErrors.filter((e) => e.scope === 'mobile');
      const pageErrs = run.pageErrors.filter((e) => e.scope === 'mobile');
      check('移动端无 console error', errs.length === 0, errs.map((e) => e.text).join(' ; ') || '0 条');
      check('移动端无 pageerror', pageErrs.length === 0, pageErrs.map((e) => e.message).join(' ; ') || '0 条');
    });

    await mobileCtx.close();
  } finally {
    await browser.close();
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
  };

  const artifact = path.join(EVIDENCE_DIR, '21-e2e-ui-result.json');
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
  console.log(`created session: ${run.createdSessionId || '(none)'}`);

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
