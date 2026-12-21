#!/usr/bin/env node
// Frontend regressions for the second audit:
// 1. settings-page auto update check runs hourly while the page stays open,
//    without duplicate startup calls, overlapping requests or stacked dialogs.
// 2. api-bridge attachment errors keep the specific 10MB/backend detail and
//    are localized (including the send-time attachment messages).
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { createHarness } = require("../tests/fixtures/phase3_harness.js");

let passed = 0;
const failures = [];

async function test(name, fn) {
  try {
    await fn();
    passed += 1;
    process.stdout.write("ok - " + name + "\n");
  } catch (error) {
    failures.push({ name, error });
    process.stdout.write("not ok - " + name + "\n" + ((error && error.stack) || error) + "\n");
  }
}

function bootSettings(updateHandler) {
  const h = createHarness();
  const updateCalls = [];
  h.setFetchHandler(async call => {
    if (call.url === "/api/update/check") {
      updateCalls.push(call);
      if (typeof updateHandler === "function") return updateHandler(call, h, updateCalls.length);
      return h.respondJson({ checked: true, update_available: false, skipped: false, should_prompt: false });
    }
    return h.respondJson({ ok: true });
  });
  for (const name of ["i18n.js", "app.js", "model-picker.js", "settings-page.js"]) h.loadScript(name);
  return { h, updateCalls };
}

function deferred() {
  let resolve;
  const promise = new Promise(res => { resolve = res; });
  return { promise, resolve };
}

function updateCheckBody(call) {
  return JSON.parse(String(call.body || "{}"));
}

// ---------------------------------------------------------------------------
// 1. Hourly auto update check
// ---------------------------------------------------------------------------

await test("auto update check schedules an hourly timer and does not double-run startup", async () => {
  const { h, updateCalls } = bootSettings();
  assert.equal(typeof h.evalInContext("window.maybeAutoCheckUpdates"), "function");

  await h.evalInContext("window.maybeAutoCheckUpdates()");
  assert.equal(updateCalls.length, 1, "startup should issue one auto check");
  assert.equal(updateCalls[0].method, "POST");
  assert.equal(updateCheckBody(updateCalls[0]).force, false, "auto check must use force:false");

  const hourly = h.pendingTimers().filter(timer => timer.interval === 3600000);
  assert.equal(hourly.length, 1, "expected exactly one 3600s interval timer");

  await h.evalInContext("window.maybeAutoCheckUpdates()");
  await h.flushMicrotasks(20);
  assert.equal(updateCalls.length, 1, "repeated calls must not issue another startup check");

  await h.advance(3599999);
  assert.equal(updateCalls.length, 1, "must not check before one hour elapsed");
  await h.advance(1);
  assert.equal(updateCalls.length, 2, "hourly timer should issue the next auto check");
  assert.equal(updateCheckBody(updateCalls[1]).force, false, "hourly check must use force:false");

  await h.advance(3600000);
  assert.equal(updateCalls.length, 3, "tick should continue hourly while page stays open");
});

await test("hourly auto check does not overlap an in-flight check", async () => {
  const gate = deferred();
  const { h, updateCalls } = bootSettings(async () => {
    await gate.promise;
    return h.respondJson({ checked: true, update_available: false, skipped: false, should_prompt: false });
  });
  const pending = h.evalInContext("window.maybeAutoCheckUpdates()");
  await h.flushMicrotasks(10);
  assert.equal(updateCalls.length, 1);

  await h.advance(3600000);
  assert.equal(updateCalls.length, 1, "timer tick must wait while an auto check is still pending");

  gate.resolve();
  await pending;
  await h.flushMicrotasks(20);
  await h.advance(3600000);
  assert.equal(updateCalls.length, 2, "checking resumes on the next hourly tick");
});

await test("hourly auto check respects skip/prompt semantics and never stacks dialogs", async () => {
  let response = {
    checked: true,
    update_available: true,
    skipped: false,
    should_prompt: true,
    can_apply: true,
    latest: { version: "9.9.9", released_at: "2026-12-20", changelog: [{ version: "9.9.9", changes: ["test"] }] },
  };
  const { h, updateCalls } = bootSettings((call, harness) => harness.respondJson(response));

  await h.evalInContext("window.maybeAutoCheckUpdates()");
  const dialog = h.getElementById("dialog");
  const dialogBody = h.getElementById("dialogBody");
  assert.equal(dialog.open, true, "first auto prompt should open the update dialog");
  assert.ok(dialogBody.innerHTML.includes("9.9.9"), "update dialog should show the new version");

  dialogBody.innerHTML = "SENTINEL";
  await h.advance(3600000);
  assert.equal(updateCalls.length, 2, "hourly check still runs with dialog open");
  assert.equal(dialog.open, true);
  assert.equal(dialogBody.innerHTML, "SENTINEL", "an already-open dialog must not be replaced/stacked");

  h.evalInContext("closeDialog()");
  response = { checked: true, update_available: true, skipped: true, should_prompt: false, latest: response.latest };
  await h.advance(3600000);
  assert.equal(updateCalls.length, 3);
  assert.equal(dialog.open, false, "skipped version must not prompt");

  response = { checked: false, update_available: true, skipped: false, should_prompt: false, latest: response.latest };
  await h.advance(3600000);
  assert.equal(updateCalls.length, 4);
  assert.equal(dialog.open, false, "should_prompt:false must not prompt");
});

// ---------------------------------------------------------------------------
// 2/3. Upload error localization, detail propagation and send-time messages
// ---------------------------------------------------------------------------

async function bootBridge(lang, onUpload) {
  const h = createHarness();
  if (lang === "en") h.localStorage.setItem("budian-lang", "en");
  // The shared harness FormData lacks append(); uploads need a minimal one.
  h.context.FormData = class FakeFormData {
    constructor() { this.fields = new Map(); }
    append(name, value, filename) { this.fields.set(name, { value, filename }); }
    get(name) { return this.fields.has(name) ? this.fields.get(name).value : undefined; }
  };
  h.setFetchHandler(async call => {
    if (call.url === "/api/health") return h.respondJson({ ok: true, provider: "preview", api_key_configured: true });
    if (call.url === "/api/models") return h.respondJson({ models: [], source: "catalog" });
    if (call.url === "/api/sessions" && call.method === "GET") return h.respondJson({ sessions: [{ id: "s1", title: "S1", workspace: "/w" }] });
    if (call.url === "/api/providers") return h.respondJson({ providers: [] });
    if (call.url === "/api/uploads") {
      if (typeof onUpload === "function") return onUpload(call, h);
      return h.respondJson({ path: "/tmp/upload.bin", mime: "application/octet-stream", bytes: 1 });
    }
    return h.respondJson({ ok: true });
  });
  for (const name of ["i18n.js", "app.js", "api-bridge.js"]) h.loadScript(name);
  h.bootDocument();
  await h.flushMicrotasks(40);
  return h;
}

function toastText(h) {
  const el = h.getElementById("toast");
  return el ? String(el.textContent || "") : "";
}

function clearToast(h) {
  const el = h.getElementById("toast");
  if (el) el.textContent = "";
}

async function dispatchFiles(h, files) {
  h.fireDocument("budian-files", { detail: files });
  await h.flushMicrotasks(30);
}

await test("10MB upload failure shows the specific limit in Chinese and English", async () => {
  for (const [lang, expected] of [
    ["zh", "附件上传失败：文件超过 10MB 上限"],
    ["en", "Attachment upload failed: File exceeds 10MB"],
  ]) {
    const h = await bootBridge(lang, () => h.respondJson({ path: "/tmp/never.bin" }));
    await dispatchFiles(h, [{ name: "big.bin", type: "application/octet-stream", size: 10_000_001 }]);
    assert.equal(toastText(h), expected, `${lang} upload toast should include the 10MB reason`);
    const errorMessage = h.evalInContext("refs[0] && refs[0].error && refs[0].error.message");
    assert.ok(String(errorMessage).includes("10MB"), "item.error.message should preserve the reason");

    clearToast(h);
    h.getElementById("prompt").value = "please review";
    await h.evalInContext("window.send()");
    await h.flushMicrotasks(20);
    const sendText = toastText(h);
    assert.ok(sendText.includes(lang === "en" ? "Attachment upload failed; remove it and retry." : "附件上传失败，请移除后重试。"),
      `${lang} send toast should be localized: ${sendText}`);
    assert.ok(sendText.includes(lang === "en" ? "File exceeds 10MB" : "文件超过 10MB 上限"),
      `${lang} send toast should keep the specific detail: ${sendText}`);
  }
});

await test("backend upload detail is shown and unrelated secrets are not leaked", async () => {
  const detail = "图片数据损坏，无法解码";
  const h = await bootBridge("zh", (call, harness) =>
    harness.respondJson({ detail, secret: "sk-should-not-leak", token: "tok-hidden" }, 400));
  await dispatchFiles(h, [{ name: "broken.png", type: "image/png", size: 128 }]);
  const text = toastText(h);
  assert.equal(text, "图片上传失败：" + detail, "backend detail must reach the user");
  assert.ok(!text.includes("sk-should-not-leak") && !text.includes("tok-hidden"), "toast must not leak other fields");
  assert.equal(h.evalInContext("refs[0] && refs[0].error && refs[0].error.message"), detail);

  const known = await bootBridge("en", (call, harness) =>
    harness.respondJson({ detail: "文件超过 10MB 上限", token: "tok-hidden" }, 413));
  await dispatchFiles(known, [{ name: "small.bin", type: "application/octet-stream", size: 128 }]);
  assert.equal(toastText(known), "Attachment upload failed: File exceeds 10MB",
    "known backend detail should be localized in English");
  assert.ok(!toastText(known).includes("tok-hidden"));
});

await test("too many attachments message is localized", async () => {
  for (const [lang, expected] of [
    ["zh", "附件过多（每类最多 8 个）。"],
    ["en", "Too many attachments (maximum 8 per type)."],
  ]) {
    const h = await bootBridge(lang);
    h.evalInContext(`
      refs.length = 0;
      for (let i = 0; i < 9; i += 1) {
        refs.push({ name: "a" + i + ".bin", image: false, attachment: true, state: "ready", path: "/tmp/a" + i, error: null, promise: Promise.resolve() });
      }
    `);
    h.getElementById("prompt").value = "check attachments";
    await h.evalInContext("window.send()");
    await h.flushMicrotasks(20);
    assert.equal(toastText(h), expected, `${lang} attachment-count toast should be localized`);
  }
});

await test("send-time upload failure without a detail uses the localized base message", async () => {
  for (const [lang, expected] of [
    ["zh", "附件上传失败，请移除后重试。"],
    ["en", "Attachment upload failed; remove it and retry."],
  ]) {
    const h = await bootBridge(lang);
    h.evalInContext(`
      refs.length = 0;
      refs.push({ name: "missing.bin", image: false, attachment: true, state: "error", path: "", error: null, promise: Promise.resolve() });
    `);
    h.getElementById("prompt").value = "check attachment";
    await h.evalInContext("window.send()");
    await h.flushMicrotasks(20);
    assert.equal(toastText(h), expected, `${lang} base upload failure toast should be localized`);
  }
});

if (failures.length) {
  console.error(`\n${failures.length} failed, ${passed} passed`);
  process.exit(1);
}
console.log(`\n${passed} passed`);
