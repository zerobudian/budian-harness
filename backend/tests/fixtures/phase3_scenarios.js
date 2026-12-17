"use strict";
/*
 * M30 场景驱动：每个场景在独立的 Node VM 中加载真实 dist 脚本，返回可观测结果 JSON。
 * Python 测试只负责断言这些可观测行为，不做源码字符串匹配。
 */
const { createHarness } = require("./phase3_harness.js");

function actionTarget(action, value) {
  const target = {
    dataset: { do: action, value: value === undefined ? "" : String(value) },
    classList: { contains() { return false; }, add() {}, remove() {}, toggle() {}, },
    closest(selector) {
      const sel = String(selector || "");
      if (sel.includes("data-do") && sel.includes(action)) return target;
      if (sel === "[data-do]") return target;
      return null;
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getAttribute() { return null; },
    setAttribute() {},
    focus() {},
  };
  return target;
}

async function bootBridge(options = {}) {
  const h = createHarness();
  const sessions = options.sessions || [
    { id: "s1", title: "S1", workspace: "/w" },
    { id: "s2", title: "S2", workspace: "/w" },
  ];
  const queueRows = options.queueRows || [];
  let postHandler = options.postHandler || null;
  let handlerState = { ...(options.handlerState || {}) };

  h.setFetchHandler(async call => {
    if (typeof options.beforeFetch === "function") {
      const custom = await options.beforeFetch(call, h, handlerState);
      if (custom) return custom;
    }
    if (call.url === "/api/health") return h.respondJson({ ok: true, provider: "router", api_key_configured: true });
    if (call.url === "/api/models") return h.respondJson({ models: [{ id: "deepseek-flash", name: "DeepSeek Flash" }], source: "catalog" });
    if (call.url === "/api/sessions" && call.method === "GET") return h.respondJson({ sessions });
    if (call.url === "/api/providers") return h.respondJson({ providers: [] });
    if (call.url.includes("/queue?status=queued")) return h.respondJson({ messages: queueRows });
    if (call.url.includes("/queue/") && call.method === "DELETE") {
      if (typeof options.deleteQueue === "function") return options.deleteQueue(call, h, handlerState);
      return h.respondJson({ ok: true });
    }
    if (call.url.endsWith("/messages") && call.method === "POST") {
      if (postHandler) return await postHandler(call);
      return h.respondJson({ message_id: "m-1" }, 201);
    }
    if (call.url.includes("/compact") && call.method === "POST") {
      if (typeof options.compactHandler === "function") {
        return await options.compactHandler(call, h, handlerState);
      }
      return h.respondJson({ ok: true });
    }
    return h.respondJson({ ok: true });
  });

  for (const name of ["i18n.js", "app.js", "api-bridge.js"]) h.loadScript(name);
  h.bootDocument();
  await h.flushMicrotasks(20);
  return h;
}

async function switchToSessionViaClick(h, sid) {
  const target = actionTarget("session", sid);
  h.fireDocument("click", { target });
  await h.flushMicrotasks(4);
}

async function scenarioSwitchRace() {
  const h = await bootBridge({});
  await switchToSessionViaClick(h, "s2");
  h.getElementById("prompt").value = "hello";
  const sendPromise = h.evalInContext("window.send()");
  await h.flushMicrotasks(20);
  try { await sendPromise; } catch (_) { /* observation below */ }
  await h.flushMicrotasks(10);
  const postCalls = h.fetchCalls.filter(c => c.method === "POST" && c.url.includes("/messages"));
  const state = JSON.parse(h.evalInContext(`JSON.stringify({
    active: active,
    isHome: isHome,
    s1Count: sessions.find(s=>s.id==="s1").messages.filter(m=>m.role==="user").length,
    s2Count: sessions.find(s=>s.id==="s2").messages.filter(m=>m.role==="user").length,
    s2Texts: sessions.find(s=>s.id==="s2").messages.filter(m=>m.role==="user").map(m=>m.text),
  })`));
  return {
    postUrls: postCalls.map(c => c.url),
    state,
  };
}

async function scenarioSwitchRaceCompact() {
  const h = await bootBridge({});
  await switchToSessionViaClick(h, "s2");
  h.getElementById("prompt").value = "/compact";
  const sendPromise = h.evalInContext("window.send()");
  await h.flushMicrotasks(20);
  try { await sendPromise; } catch (_) { /* observation below */ }
  await h.flushMicrotasks(10);
  const compactCalls = h.fetchCalls.filter(c => c.method === "POST" && c.url.includes("/compact"));
  const state = JSON.parse(h.evalInContext("JSON.stringify({active: active, isHome: isHome})"));
  return { compactUrls: compactCalls.map(c => c.url), state };
}

async function scenarioDiffRendering() {
  const h = createHarness();
  for (const name of ["i18n.js", "app.js"]) h.loadScript(name);
  const raw = h.evalInContext(`
    (function(){
      sessions.length = 0;
      sessions.push({
        id: "real", name: "Real", workspace: "/w",
        messages: [{
          role: "assistant", runId: "r1",
          tools: [{
            type: "tool", id: "t1", kind: "modify", file: "src/a.py",
            label: "修改 src/a.py", status: "done", afterText: false,
            diff: { path: "/repo/src/a.py", plus: 2, minus: 1 }
          }]
        }]
      });
      active = "real"; isHome = false;
      files["src/a.py"] = {
        path: "/repo/src/a.py", plus: 2, minus: 1,
        lines: ["@@ -1,3 +1,4 @@", " line1", "-old line", "+new line", "+second new", " line3"]
      };
      const step = current().messages[0].tools[0];
      const inline = renderToolDetails(step, "已完成", false, "");
      const stats = changedFileStats();
      const entries = [...stats.changes.entries()];
      const sidebar = entries.map(([name, diff]) => renderFileDiff(name, "sidebar", diff)).join("");
      return JSON.stringify({ inline, sidebar, names: [...stats.changes.keys()] });
    })()
  `);
  return JSON.parse(raw);
}

async function scenarioConfirmDialog() {
  const h = createHarness();
  for (const name of ["i18n.js", "app.js", "model-picker.js", "settings-page.js"]) h.loadScript(name);
  h.evalInContext(`
    (function(){
      providerData.mode = "router";
      providerData.configured = [{
        id: "p1", name: "Provider X", base_url: "https://old.example/v1",
        protocol: "openai-chat", enabled: true, api_key_configured: true,
        models: [{ id: "m1", name: "m1" }]
      }];
      settingsDraft = {
        id: "p1", name: "Provider X", base_url: "https://new.example/v1",
        protocol: "openai-chat", enabled: true,
        models: [{ id: "m1", name: "m1" }]
      };
      settingsSelectedProviderId = "p1";
      const form = document.getElementById("providerForm");
      form.dataset.providerId = "p1";
      form.elements = {
        name: { value: "Provider X" },
        base_url: { value: "https://new.example/v1" },
        protocol: { value: "openai-chat" },
        key: { value: "" },
        enabled: { checked: true }
      };
      window.__savePromise = saveSettingsProvider(form);
    })()
  `);
  await h.flushMicrotasks(10);
  const beforeDecision = {
    putCalls: h.fetchCalls.filter(c => c.method === "PUT" && c.url.includes("/api/providers/p1")).length,
    dialogBody: h.getElementById("dialogBody").innerHTML,
    dialogOpen: h.getElementById("dialog").open,
  };
  // 点击确认按钮，走 app.js 的真实点击委托 -> handleSettingsPageAction。
  h.fireDocument("click", { target: actionTarget("confirm-provider-rebind", "") });
  await h.flushMicrotasks(20);
  try { await h.evalInContext("window.__savePromise"); } catch (_) {}
  await h.flushMicrotasks(10);
  const afterConfirm = {
    putCalls: h.fetchCalls.filter(c => c.method === "PUT" && c.url.includes("/api/providers/p1")).length,
    body: (h.fetchCalls.find(c => c.method === "PUT" && c.url.includes("/api/providers/p1")) || {}).body || "",
  };

  // 取消路径：同样需要确认，但取消后不得发送 PUT。
  const h2 = createHarness();
  for (const name of ["i18n.js", "app.js", "model-picker.js", "settings-page.js"]) h2.loadScript(name);
  h2.evalInContext(`
    (function(){
      providerData.mode = "router";
      providerData.configured = [{id:"p2",name:"P2",base_url:"https://old2.example/v1",protocol:"openai-chat",enabled:true,api_key_configured:true,models:[{id:"m2",name:"m2"}]}];
      settingsDraft = {id:"p2",name:"P2",base_url:"https://new2.example/v1",protocol:"openai-chat",enabled:true,models:[{id:"m2",name:"m2"}]};
      settingsSelectedProviderId = "p2";
      const form = document.getElementById("providerForm");
      form.dataset.providerId = "p2";
      form.elements = {name:{value:"P2"},base_url:{value:"https://new2.example/v1"},protocol:{value:"openai-chat"},key:{value:""},enabled:{checked:true}};
      window.__savePromise2 = saveSettingsProvider(form);
    })()
  `);
  await h2.flushMicrotasks(10);
  const beforeCancel = h2.fetchCalls.filter(c => c.method === "PUT").length;
  h2.fireDocument("click", { target: actionTarget("cancel-provider-rebind", "") });
  await h2.flushMicrotasks(20);
  try { await h2.evalInContext("window.__savePromise2"); } catch (_) {}
  await h2.flushMicrotasks(10);
  const afterCancel = h2.fetchCalls.filter(c => c.method === "PUT").length;

  return { beforeDecision, afterConfirm, cancelPutBefore: beforeCancel, cancelPutAfter: afterCancel };
}

async function scenarioModelPreference() {
  const providers = [
    {
      id: "p1", name: "P1", base_url: "https://a.example/v1", protocol: "openai-chat",
      enabled: true,
      models: [{ id: "m1", name: "m1", efforts: ["low", "high"], default_effort: "high", effort_field: "reasoning_effort" }],
    },
    {
      id: "p2", name: "P2", base_url: "https://b.example/v1", protocol: "openai-chat",
      enabled: true,
      models: [{ id: "m2", name: "m2", efforts: ["low", "medium", "high"], default_effort: "high", effort_field: "reasoning_effort" }],
    },
  ];
  const configured = JSON.stringify(providers);
  const load = harness => {
    for (const name of ["i18n.js", "app.js", "model-picker.js"]) harness.loadScript(name);
  };

  const h = createHarness();
  load(h);
  const saved = h.evalInContext(`(() => {
    providerData.mode = "router";
    providerData.configured = ${configured};
    providerData.request = null;
    model = "m1"; effort = "high"; pickerProviderId = "p1"; modelPreferenceRestored = false;
    handleModelPickerAction("picker-provider", "p2");
    handleModelPickerAction("picker-model", "m2");
    updatePickerEffort(0, false);
    return localStorage.getItem("budian-model-preference");
  })()`);

  // 重新加载页面：只保留 localStorage，模型目录再次从后端就绪。
  const h2 = createHarness();
  if (saved) h2.localStorage.setItem("budian-model-preference", saved);
  load(h2);
  const restored = JSON.parse(h2.evalInContext(`(() => {
    providerData.mode = "router";
    providerData.configured = ${configured};
    providerData.request = null;
    modelPreferenceRestored = false;
    model = "m1"; effort = "high"; pickerProviderId = "p1";
    renderStrip();
    return JSON.stringify({
      model,
      effort,
      providerId: pickerProviderId,
      label: document.getElementById("modelControl").querySelector(".model-name")?.textContent || "",
    });
  })()`));
  return { saved: saved ? JSON.parse(saved) : null, restored };
}

async function scenarioUltraAfterRunStarted() {
  const h = createHarness();
  for (const name of ["i18n.js", "app.js", "model-picker.js"]) h.loadScript(name);
  return JSON.parse(h.evalInContext(`(() => {
    providerData.mode = "router";
    providerData.configured = [{
      id: "p1", name: "P1", base_url: "https://a.example/v1", protocol: "openai-chat",
      enabled: true,
      models: [{ id: "m1", name: "m1", efforts: ["low", "high", "max"], available_efforts: ["low", "high", "max", "ultra"], default_effort: "high", effort_field: "reasoning_effort" }],
    }];
    providerData.request = null;
    providers.length = 0;
    providers.push({ id: "p1", name: "P1", models: ["m1"] });
    providerIndex = 0;
    modelConfigs["p1/m1"] = {
      context: 1000000, image: true, search: false,
      efforts: ["low", "high", "max"], available_efforts: ["low", "high", "max", "ultra"], effort_field: "reasoning_effort",
    };
    model = "m1"; effort = "ultra"; efforts = ["low", "high", "max", "ultra"];
    modelPreferenceRestored = false;
    // 模拟发送后 run.started 带回同样的模型和 ultra 档位。
    applyModelSelection("m1", "ultra");
    return JSON.stringify({
      model,
      effort,
      levels: efforts,
      label: document.getElementById("modelControl").querySelector(".mono")?.textContent || "",
      pref: localStorage.getItem("budian-model-preference"),
    });
  })()`));
}

async function scenarioPersistentAfterRunStarted() {
  const h = createHarness();
  for (const name of ["i18n.js", "app.js", "model-picker.js"]) h.loadScript(name);
  return JSON.parse(h.evalInContext(`(() => {
    providerData.mode = "router";
    providerData.configured = [{
      id: "p1", name: "P1", base_url: "https://a.example/v1", protocol: "openai-chat",
      enabled: true,
      models: [{ id: "m1", name: "m1", efforts: ["low", "high", "max"], available_efforts: ["low", "high", "max", "ultra", "persistent"], default_effort: "high", effort_field: "reasoning_effort" }],
    }];
    providerData.request = null;
    providers.length = 0;
    providers.push({ id: "p1", name: "P1", models: ["m1"] });
    providerIndex = 0;
    modelConfigs["p1/m1"] = {
      context: 1000000, image: true, search: false,
      efforts: ["low", "high", "max"], available_efforts: ["low", "high", "max", "ultra", "persistent"], effort_field: "reasoning_effort",
    };
    model = "m1"; effort = "persistent"; efforts = ["low", "high", "max", "ultra", "persistent"];
    modelPreferenceRestored = false;
    // 模拟发送后 run.started 带回同样的模型和 persistent 档位。
    applyModelSelection("m1", "persistent");
    return JSON.stringify({
      model,
      effort,
      levels: efforts,
      label: document.getElementById("modelControl").querySelector(".mono")?.textContent || "",
      pref: localStorage.getItem("budian-model-preference"),
    });
  })()`));
}

async function scenario202Race() {
  let resolvePost = null;
  const h = await bootBridge({
    sessions: [{ id: "s1", title: "S1", workspace: "/w" }],
    postHandler: () => new Promise(resolve => { resolvePost = resolve; }),
  });
  // 离开首页进入 s1，让消息可见并走正常发送。
  await switchToSessionViaClick(h, "s1");
  h.getElementById("prompt").value = "hello";
  const sendPromise = h.evalInContext("window.send()");
  for (let i = 0; i < 100 && !resolvePost; i++) await h.flushMicrotasks(1);
  const ws = h.wsInstances[h.wsInstances.length - 1];
  if (!ws) throw new Error("no websocket connected");
  // WS user.message 先于 POST 的 202 回执到达：本地气泡被确认成正式消息。
  ws.message({
    type: "user.message", seq: 1,
    data: { message_id: "m-1", text: "hello", created_at: new Date().toISOString() },
  });
  await h.flushMicrotasks(5);
  if (!resolvePost) throw new Error("send did not issue POST /messages");
  resolvePost(h.respondJson({ queued: true }, 202));
  try { await sendPromise; } catch (_) {}
  await h.flushMicrotasks(20);
  const state = JSON.parse(h.evalInContext(`JSON.stringify({
    messages: sessions.find(s=>s.id==="s1").messages.filter(m=>m.role==="user").map(m=>({id:m.id,text:m.text})),
    pendingCount: 0
  })`));
  return { state };
}

async function scenarioQueueWithdrawFailure() {
  const h = await bootBridge({
    sessions: [{ id: "s1", title: "S1", workspace: "/w" }],
    queueRows: [{ id: "q1", text: "待撤回消息", status: "queued" }],
    deleteQueue: () => h.respondJson({ detail: "backend failure" }, 500),
  });
  // 进入 s1，并让一次事件触发 scheduleQueueRefresh -> refreshQueue 填充队列。
  await switchToSessionViaClick(h, "s1");
  await h.advance(420);
  const seedWs = h.wsInstances[h.wsInstances.length - 1];
  seedWs.message({ type: "user.message", seq: 1, data: { message_id: "seed-1", text: "seed", created_at: new Date().toISOString() } });
  await h.advance(80);
  await h.flushMicrotasks(20);
  const before = JSON.parse(h.evalInContext("JSON.stringify({queue: queue.slice(), boxHtml: document.getElementById('queue').innerHTML})"));
  h.fireDocument("click", { target: actionTarget("remove-queue", 0) });
  await h.flushMicrotasks(5);
  await h.advance(50);
  await h.flushMicrotasks(20);
  const after = JSON.parse(h.evalInContext(`JSON.stringify({
    queue: queue.slice(),
    toast: document.getElementById("toast").textContent,
    toastHidden: document.getElementById("toast").hidden
  })`));
  const deletes = h.fetchCalls.filter(c => c.method === "DELETE" && c.url.includes("/queue/q1")).length;
  const queueGets = h.fetchCalls.filter(c => c.method === "GET" && c.url.includes("/queue?status=queued")).length;
  return { before, after, deletes, queueGets };
}

function readCompactionState(h, sid) {
  return JSON.parse(h.evalInContext(`JSON.stringify({
    compactions: (sessions.find(s=>s.id===${JSON.stringify(sid)})?.messages||[])
      .filter(m=>m&&m.compaction)
      .map(m=>({compaction:m.compaction,text:m.text,eventId:m.compactionEventId,ts:m.ts})),
    toast: document.getElementById("toast").textContent,
    toastHidden: document.getElementById("toast").hidden,
  })`));
}

async function scenarioCompactionMarkers() {
  const handlerState = {};
  const h = await bootBridge({
    sessions: [{ id: "s1", title: "S1", workspace: "/w" }],
    compactHandler: () => new Promise(resolve => { handlerState.resolveCompact = resolve; }),
  });
  await switchToSessionViaClick(h, "s1");
  const ws = h.wsInstances[h.wsInstances.length - 1];
  if (!ws) throw new Error("no websocket connected");

  h.getElementById("prompt").value = "/compact";
  const sendPromise = h.evalInContext("window.send()");
  for (let i = 0; i < 100 && !handlerState.resolveCompact; i++) await h.flushMicrotasks(1);
  if (!handlerState.resolveCompact) throw new Error("compact did not start");
  await h.flushMicrotasks(10);
  const pending = readCompactionState(h, "s1");

  const event = {
    type: "context.compacted", id: "evt-c1", seq: 1,
    created_at: "2026-12-17T01:00:00Z",
    data: {
      manual: true, before_tokens: 3000, after_tokens: 600,
      summary_mode: "model",
    },
  };
  ws.message(event);
  await h.flushMicrotasks(10);
  const afterEvent = readCompactionState(h, "s1");

  handlerState.resolveCompact(h.respondJson({
    ok: true, triggered: true, before_tokens: 3000, after_tokens: 600,
    event_id: "evt-c1", event: event.data,
  }));
  try { await sendPromise; } catch (_) {}
  await h.flushMicrotasks(20);
  const afterResponse = readCompactionState(h, "s1");

  // 重启/刷新：新页面只重放持久事件，不应出现进行中标记或重复标记。
  const h2 = await bootBridge({
    sessions: [{ id: "s1", title: "S1", workspace: "/w" }],
  });
  await switchToSessionViaClick(h2, "s1");
  const ws2 = h2.wsInstances[h2.wsInstances.length - 1];
  ws2.message(event);
  await h2.flushMicrotasks(10);
  const replay = readCompactionState(h2, "s1");

  // 自动压缩：确定性压缩先落库，随后模型重写开始；重写不可用时应回到“已压缩”，
  // 仍只有一条标记，不会卡在“正在压缩”。
  const autoEvent = {
    type: "context.compacted", id: "evt-det-1", seq: 3,
    created_at: "2026-12-17T01:01:00Z",
    data: { manual: false, before_tokens: 2000, after_tokens: 500, summary: "digest" },
  };
  ws.message(autoEvent);
  await h.flushMicrotasks(10);
  ws.message({
    type: "context.compacting", transient: true, anchor_seq: 3,
    created_at: "2026-12-17T01:01:01Z",
    data: { manual: false, model: "deepseek-flash", event_id: "evt-det-1", before_tokens: 2000 },
  });
  await h.flushMicrotasks(10);
  const autoRunning = readCompactionState(h, "s1");
  ws.message({
    type: "context.compaction_finished", transient: true, anchor_seq: 3,
    created_at: "2026-12-17T01:01:02Z",
    data: {
      ok: true, fallback: true, manual: false, reason: "model_unavailable",
      event_id: "evt-det-1", before_tokens: 2000, after_tokens: 500,
    },
  });
  await h.flushMicrotasks(10);
  const autoFinished = readCompactionState(h, "s1");

  // 手动无增益：请求回执清除进行中标记，不留下“已压缩”。
  const h3 = await bootBridge({
    sessions: [{ id: "s1", title: "S1", workspace: "/w" }],
    compactHandler: () => h3.respondJson({
      ok: true, triggered: false, before_tokens: 20, after_tokens: 20,
    }),
  });
  await switchToSessionViaClick(h3, "s1");
  h3.getElementById("prompt").value = "/compact";
  await h3.evalInContext("window.send()");
  await h3.flushMicrotasks(20);
  const noGain = readCompactionState(h3, "s1");

  return { pending, afterEvent, afterResponse, replay, autoRunning, autoFinished, noGain };
}

async function scenarioReconnect() {
  // 1) 瞬断（1006）按退避重连。
  const h = await bootBridge({ sessions: [{ id: "s1", title: "S1", workspace: "/w" }] });
  await switchToSessionViaClick(h, "s1");
  await h.advance(420);
  const beforeCount = h.wsInstances.length;
  const first = h.wsInstances[h.wsInstances.length - 1];
  first.fail(1006);
  await h.flushMicrotasks(5);
  await h.advance(1300);
  await h.flushMicrotasks(10);
  const transient = { beforeCount, afterCount: h.wsInstances.length, urls: h.wsInstances.map(w => w.url) };

  // 2) 应用层 4401 停止重连并提示。
  const h2 = await bootBridge({ sessions: [{ id: "s1", title: "S1", workspace: "/w" }] });
  await switchToSessionViaClick(h2, "s1");
  await h2.advance(420);
  const ws2 = h2.wsInstances[h2.wsInstances.length - 1];
  ws2.fail(4401);
  await h2.flushMicrotasks(5);
  const immediate4401Toast = h2.getElementById("toast").textContent;
  await h2.advance(20000);
  const blocked4401 = {
    count: h2.wsInstances.length,
    toast: immediate4401Toast,
    toastHidden: h2.getElementById("toast").hidden,
  };

  // 3) 握手被 HTTP 401/403 拒绝时，浏览器只看到 1006；前端不能无限重连。
  const h3 = await bootBridge({
    sessions: [{ id: "s1", title: "S1", workspace: "/w" }],
    beforeFetch: async (call, hh) => {
      if (hh.context.__rejectFetches && call.method === "GET" && call.url.startsWith("/api/")) {
        return hh.respondJson({ detail: "forbidden" }, 403);
      }
      return null;
    },
  });
  await switchToSessionViaClick(h3, "s1");
  await h3.advance(420);
  const ws3 = h3.wsInstances[h3.wsInstances.length - 1];
  // 翻转 mock 状态需要访问闭包里的 state；用 fetch handler 的另一种方式：直接再设置？
  // bootBridge 的 handlerState 未暴露，改为通过 context.__rejectFetches 标志控制。
  h3.context.__rejectFetches = true;
  ws3.fail(1006);
  for (let i = 0; i < 8; i++) {
    await h3.flushMicrotasks(5);
    const latest = h3.wsInstances[h3.wsInstances.length - 1];
    if (h3.wsInstances.length > 1 && latest && latest.readyState !== 3) {
      latest.fail(1006);
    }
    await h3.advance(11000);
  }
  const forbidden = {
    count: h3.wsInstances.length,
    toast: h3.getElementById("toast").textContent,
    toastHidden: h3.getElementById("toast").hidden,
  };
  // 注意：若实现只在第一次 403 探测时提示，toast 可能在 advance(11000) 后被自动隐藏，
  // 因此下面的 Python 断言主要看连接次数是否受限。
  return { transient, blocked4401, forbidden };
}

const SCENARIOS = {
  switch_race: scenarioSwitchRace,
  switch_race_compact: scenarioSwitchRaceCompact,
  diff_rendering: scenarioDiffRendering,
  confirm_dialog: scenarioConfirmDialog,
  model_preference: scenarioModelPreference,
  ultra_after_run_started: scenarioUltraAfterRunStarted,
  persistent_after_run_started: scenarioPersistentAfterRunStarted,
  send_202_race: scenario202Race,
  queue_withdraw_failure: scenarioQueueWithdrawFailure,
  reconnect: scenarioReconnect,
  compaction_markers: scenarioCompactionMarkers,
};

async function main() {
  const name = process.argv[2];
  if (!name || !SCENARIOS[name]) {
    process.stderr.write("unknown scenario: " + name + "\n");
    process.exit(2);
  }
  const result = await SCENARIOS[name]();
  process.stdout.write(JSON.stringify(result));
}

main().catch(err => {
  process.stderr.write((err && err.stack) || String(err));
  process.exit(1);
});
