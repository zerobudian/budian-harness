#!/usr/bin/env node
/**
 * 真实模型端到端验收（不 mock）：审批 → 工具 → 落盘 → diff 统计 → 回答。
 *
 * 用法：
 *   BASE=http://127.0.0.1:8787 MODEL=deepseek-flash node backend/scripts/e2e-live-approval.mjs
 *   默认使用 os.tmpdir()/budian-e2e-live-* 私有临时工作区并在结束时删除；
 *   若显式设置 WORKSPACE，则不会删除其中既有的 answer.txt（存在即报错拒绝运行），
 *   结束时只清理本轮创建的目标文件。
 *
 * 成本：约 2–4k tokens（一次工具调用 + 一次收尾回答）。断言：
 *  1. 审批模式下 write_file 触发 approval.requested，未批准前不落盘；
 *  2. 批准后 file.changed 带 plus/minus 统计与 patch（PRD §4「+N −N」）；
 *  3. 文件内容与请求一致；4. run.completed 且最终回答非空；5. 全程无 run.failed。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const BASE = process.env.BASE || 'http://127.0.0.1:8787';
const MODEL = process.env.MODEL || 'deepseek-flash';
const EXPLICIT_WORKSPACE = process.env.WORKSPACE ? path.resolve(process.env.WORKSPACE) : null;
const TEMP_WORKSPACE = EXPLICIT_WORKSPACE ? null : fs.mkdtempSync(path.join(os.tmpdir(), 'budian-e2e-live-'));
const WORKSPACE = EXPLICIT_WORKSPACE || TEMP_WORKSPACE;
const TARGET = path.join(WORKSPACE, 'answer.txt');
const EXPECTED = 'BUDIAN-OK';

const assert = (cond, message) => { if (!cond) throw new Error(message); };
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let targetPreexisted = true;
let cleanedUp = false;
function cleanup() {
  if (cleanedUp) return;
  cleanedUp = true;
  try {
    if (TEMP_WORKSPACE) {
      fs.rmSync(TEMP_WORKSPACE, { recursive: true, force: true });
    } else if (!targetPreexisted && fs.existsSync(TARGET)) {
      // 显式 WORKSPACE：只清理本轮创建的 answer.txt，不触碰既有文件。
      fs.unlinkSync(TARGET);
    }
  } catch (error) {
    console.error(`WARN cleanup failed: ${error.message}`);
  }
}
const onSignal = (signalName) => {
  const exitCode = signalName === 'SIGINT' ? 130 : 143;
  const force = setTimeout(() => process.exit(exitCode), 6000);
  try { cleanup(); } finally {
    clearTimeout(force);
    process.exit(exitCode);
  }
};
const onSigint = () => onSignal('SIGINT');
const onSigterm = () => onSignal('SIGTERM');
process.once('SIGINT', onSigint);
process.once('SIGTERM', onSigterm);

async function call(method, url, body) {
  const response = await fetch(BASE + url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text.slice(0, 300) }; }
  if (!response.ok) throw new Error(`${method} ${url} -> ${response.status} ${JSON.stringify(data).slice(0, 300)}`);
  return data;
}

async function main() {
  if (EXPLICIT_WORKSPACE) {
    fs.mkdirSync(WORKSPACE, { recursive: true });
    targetPreexisted = fs.existsSync(TARGET);
    if (targetPreexisted) {
      throw new Error(
        `拒绝运行：显式 WORKSPACE 中已存在 ${TARGET}；脚本不会删除既有文件，请先移走它或改用其它 WORKSPACE`
      );
    }
  }

  const session = await call('POST', '/api/sessions', {
    title: 'live-approval-e2e', workspace: WORKSPACE, model: MODEL, mode: 'approval',
  });
  const sid = session.id;
  console.log(`session ${sid} (mode=approval, model=${MODEL})`);

  await call('POST', `/api/sessions/${sid}/messages`, {
    text: `用 write_file 在工作区创建 answer.txt，内容恰好是 ${EXPECTED} 一行，不要做别的事。完成后一句话说明。`,
    model: MODEL,
  });

  let approved = false;
  const deadline = Date.now() + 240_000;
  let events = [];
  while (Date.now() < deadline) {
    events = (await call('GET', `/api/sessions/${sid}/events?limit=300`)).events;
    const pending = events.filter((event) => event.type === 'approval.requested');
    if (pending.length && !approved) {
      const approval = pending[pending.length - 1].data;
      console.log(`approval requested: ${approval.tool} ${String(approval.arguments || '').slice(0, 80)}`);
      // 未批准前不得落盘
      assert(!fs.existsSync(TARGET), 'file was written before approval');
      await call('POST', `/api/approvals/${approval.approval_id}`, { decision: 'allow' });
      approved = true;
      console.log('approval granted');
    }
    const types = events.map((event) => event.type);
    if (approved && types.some((type) => type === 'run.completed' || type === 'run.failed')) break;
    await sleep(2000);
  }

  const types = events.map((event) => event.type);
  const tools = events.filter((e) => e.type === 'tool.call').map((e) => e.data.name);
  const changes = events.filter((e) => e.type === 'file.changed').map((e) => e.data);
  const answers = events.filter((e) => e.type === 'assistant.message' && e.data.text).map((e) => e.data.text);
  const failures = events.filter((e) => e.type === 'run.failed');

  assert(approved, 'no approval was requested — write_file may not be gated');
  assert(tools.includes('write_file'), `expected write_file, got ${JSON.stringify(tools)}`);
  assert(!failures.length, `run failed: ${JSON.stringify(failures[0]?.data)}`);
  assert(types.includes('run.completed'), 'run did not complete');
  assert(changes.length >= 1, 'no file.changed event');
  const change = changes[changes.length - 1];
  assert(typeof change.plus === 'number' && typeof change.minus === 'number',
    `file.changed lacks +N/-N stats: ${JSON.stringify(change)}`);
  assert(change.plus >= 1, `expected +1 or more, got +${change.plus}`);
  assert(typeof change.patch === 'string' && change.patch.includes('+++'), 'file.changed lacks unified diff patch');
  assert(fs.existsSync(TARGET), 'file was not actually written');
  const content = fs.readFileSync(TARGET, 'utf8');
  assert(content.trim() === EXPECTED, `unexpected content: ${JSON.stringify(content.slice(0, 80))}`);
  assert(answers.length >= 1 && answers[answers.length - 1].trim().length > 0, 'no final answer text');

  console.log(`file.changed: path=${change.path} +${change.plus} -${change.minus} patch=${change.patch.split('\n').length} lines`);
  console.log(`final answer: ${answers[answers.length - 1].slice(0, 100)}`);
  console.log('PASS live e2e: approval -> write_file -> file on disk -> diff stats -> completed answer');
}

main()
  .catch((error) => { console.error('FAIL', error.message); process.exitCode = 1; })
  .finally(() => {
    process.off('SIGINT', onSigint);
    process.off('SIGTERM', onSigterm);
    cleanup();
  });
