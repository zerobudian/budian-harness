/* api-bridge.js · 2026-11-28
 *
 * 把冻结的静态原型（dist/）接到 budian-harness 后端的 REST + WebSocket。
 * 不改 app.js / ui.css：只替换 window.send 与 window.newSession，
 * 并原地更新 app.js 的脚本级状态，保留现有 DOM 与视觉。
 *
 * 说明：app.js 用 script 顶层的 let/const 保存 sessions/active/files 等，
 * 这些是全局词法绑定，不是 window 属性；同页后续经典脚本可以直接读写，
 * 因此这里用带保护的 getter/setter 访问，失败时回退原 UI。
 */
(function () {
  "use strict";

  // 局域网浏览器与本机浏览器使用同一套前端。局域网会话失效时不能只提示后
  // 无限重连，必须整页重载到配对页（或共享关闭提示页）；本机浏览器保持原逻辑。
  var lanReloading = false;
  function isLocalBrowserHost() {
    var hostname = String(location.hostname || "").toLowerCase();
    if (!hostname) {
      // 兼容缺少 hostname 的旧测试桩；真实浏览器始终提供 location.hostname。
      hostname = String(location.host || "").toLowerCase().replace(/:\d+$/, "");
    }
    hostname = hostname.replace(/^\[|\]$/g, "");
    return hostname === "localhost" || hostname === "::1" || hostname === "0.0.0.0" || /^127\./.test(hostname);
  }
  function reloadLanPage() {
    if (isLocalBrowserHost() || lanReloading) return;
    if (typeof location.reload !== "function") return;
    lanReloading = true;
    location.reload();
  }

  /* i18n：本文件全部用户可见文案的英文词典（key 为中文原文；
   * zh 为默认语言时 t() 原样返回，中文断言不受影响）。 */
  if (typeof i18nRegister === "function") i18nRegister({
    "无法创建会话：{detail}": "Could not create session: {detail}",
    "后端要求 API Token，实时事件不可用": "The backend requires an API token; live events are unavailable",
    "会话不存在或已归档": "Session missing or archived",
    "插话已立即发送": "Interjection sent immediately",
    "立即发送暂不可用；消息仍保留在队列中。": "Send now is temporarily unavailable; the message remains queued.",
    "立即发送失败：{detail}": "Send now failed: {detail}",
    "当前运行尚未停止，消息将在下一步发送": "The current run hasn't stopped yet; it will be sent after the current tool round",
    "已发送": "Sent",
    "已加入队列": "Queued for the current run",
    "发送失败：{detail}": "Send failed: {detail}",
    "发送失败：网络错误": "Send failed: network error",
    "当前模型没有可用的 API Key，请先在供应商设置中配置后再发送。": "No API key is available for the current model. Configure one in provider settings before sending.",
    "已撤回排队消息": "Queued message withdrawn",
    "消息已开始执行或已被撤回": "The message already started or was withdrawn",
    "撤回失败：网络错误": "Withdraw failed: network error",
    "撤回失败：{detail}": "Withdraw failed: {detail}",
    "连接后端出错": "Failed to reach the backend",
    "网络中断，运行仍在继续": "Connection lost; the run is still going",
    "运行中，已加入队列": "A run is in progress; message queued",
    "队列已满，请等待当前任务完成": "Queue is full; wait for the current run to finish",
    "会话不存在，请新建对话": "Session missing; start a new chat",
    "网络错误，发送状态未知，请先检查队列": "Network error; delivery unclear. Check the queue first",
    "请先选择会话": "Please select a session first",
    "压缩失败：网络错误": "Compaction failed: network error",
    "压缩失败：{detail}": "Compaction failed: {detail}",
    "当前上下文未达到压缩阈值": "Context is below the compaction threshold",
    "正在压缩上下文": "Compacting context",
    "已压缩上下文": "Context compacted",
    "当前没有正在运行的任务": "No run in progress",
    "停止失败：网络错误": "Stop failed: network error",
    "停止失败：{detail}": "Stop failed: {detail}",
    "已请求停止运行": "Stop requested",
    "运行已结束": "The run already ended",
    "审批超时，工具未执行": "Approval timed out; the tool was not run",
    "已停止目标自动续跑": "Stopped automatic goal continuation",
    "子代理「{name}」已完成": "Sub-agent “{name}” finished",
    "子代理「{name}」失败": "Sub-agent “{name}” failed",
    "未知错误": "Unknown error",
    "运行失败：{detail}": "Run failed: {detail}",
    "运行因进程重启被中断": "Run interrupted by a process restart",
    "回复已完成": "Reply finished",
    "已停止运行": "Run stopped",
    "未提交回答，问题仍待回答": "Answer not submitted; the question is still pending",
    "审批失败：{detail}": "Approval failed: {detail}",
    "回答提交失败：{detail}": "Answer submission failed: {detail}",
    "网络错误": "Network error",
    "审批已失效": "The approval is no longer valid",
    "问题已失效": "The question is no longer valid",
    "回答已提交，代理继续工作": "Answer submitted; the agent continues",
    "回答已提交，将在下一轮注入": "Answer submitted; it will be injected next round",
    "已拒绝本次工具调用": "Tool call denied",
    "已允许并在本会话记住该工具": "Allowed and remembered for this session",
    "已允许本次工具调用": "Tool call allowed",
    "已允许本次工具调用（未记住规则）": "Tool call allowed (rule not remembered)",
    "未能记住规则：{detail}": "Could not remember rule: {detail}",
    "本次调用不能保存为始终允许规则": "This call cannot be saved as an always-allow rule",
    "供应商已保存在本地，但后端同步失败：网络错误": "Provider saved locally, but backend sync failed: network error",
    "供应商已保存在本地，但后端同步失败：{detail}": "Provider saved locally, but backend sync failed: {detail}",
    "后端同步失败：网络错误": "Backend sync failed: network error",
    "后端同步失败：{detail}": "Backend sync failed: {detail}",
    "后端删除失败：网络错误": "Backend delete failed: network error",
    "后端删除失败：{detail}": "Backend delete failed: {detail}",
    "操作失败：{detail}": "Action failed: {detail}",
    "连接被拒绝：来源不受信任": "Connection refused: untrusted origin",
    "图片超过 10MB": "Image exceeds 10MB",
    "已附加图片": "Image attached",
    "图片上传失败": "Image upload failed",
    "此功能开发中": "Under development",
    "暂时无法连接额度接口": "Cannot reach the usage endpoint right now",
    "后端未启用 OpenCode Go 额度接口": "The backend has not enabled the OpenCode Go usage endpoint",
    "额度接口鉴权失败，请检查 Key": "Usage endpoint rejected the key; please check it",
    "当前后端不提供额度接口": "This backend does not provide a usage endpoint",
    "读取 {path}": "Read {path}",
    "写入 {path}": "Write {path}",
    "修改 {path}": "Edit {path}",
    "浏览 {path}": "Browse {path}",
    "搜索文本 {pattern}": "Search text {pattern}",
    "查找文件 {pattern}": "Find files {pattern}",
    "文件": "File",
    "目录": "directory",
    "命令": "Command",
    "读取 Shell 输出": "Read shell output",
    "停止 Shell": "Stop shell",
    "后台 Shell · {command}": "Background shell · {command}",
    "更新计划": "Update plan",
    "询问用户": "Ask user",
    "启动子代理 {name}": "Launch sub-agent {name}",
    "发消息给子代理": "Message the sub-agent",
    "广播给子代理": "Broadcast to sub-agents",
    "停止子代理": "Stop sub-agent",
    "查看子代理": "List sub-agents",
    "设定目标": "Set goal",
    "修改目标": "Edit goal",
    "完成目标": "Complete goal",
    "阻塞目标": "Block goal",
    "搜索 {query}": "Search {query}",
    "读取网页 {url}": "Fetch page {url}",
    "读取 Skill {name}": "Read skill {name}",
    "子代理": "Sub-agent",
    "路径：{v}": "Path: {v}",
    "命令：{v}": "Command: {v}",
    "查询：{v}": "Query: {v}",
    "URL：{v}": "URL: {v}",
    "内容：{v}": "Content: {v}",
    "（无参数）": "(no arguments)",
    "需要审批": "Approval needed",
    "稍后审批": "Approve later",
    "工具：": "Tool: ",
    "工具": "Tool",
    " · 调用参数": " · arguments",
    "审批决定": "Approval decision",
    "选择后确认": "Choose an option, then confirm",
    "后端未提供可用的审批动作": "The backend offers no approval actions",
    "确认": "Confirm",
    "允许本次": "Allow once",
    "仅执行当前这一次工具调用": "Run only this one tool call",
    "允许并不再询问": "Allow and don't ask again",
    "本会话内该工具的后续调用不再询问": "Don't ask again for this tool in this session",
    "不允许（单次）": "Deny (once)",
    "不执行当前这次工具调用": "Do not run this tool call",
    "需要你的回答": "Your answer needed",
    "上一题": "Previous question",
    "下一题": "Next question",
    "稍后回答": "Answer later",
    "问题不可用": "Question unavailable",
    "自定义": "Custom",
    "自定义回答": "Custom answer",
    "输入回答…": "Type your answer…",
    "忽略此题": "Skip this question",
    "提交": "Submit",
    "下一步": "Next",
    "此题将省略，提交其余答案": "This question will be skipped; submitting the rest",
    "选择后提交": "Choose an option, then submit",
    "可跳过此题": "You can skip this question",
    "返回待处理审批": "Return to pending approval",
    "返回待回答问题": "Return to pending question",
    "无法加载图片：": "Failed to load image: ",
    "新建对话": "New chat"
  });
  // 兜底：i18n.js 缺失时 t() 退化为直通，桥接逻辑不受影响。
  if (typeof window.t !== "function") window.t = function (str) { return str; };

  if (window.__budianApiBridge) return;
  window.__budianApiBridge = true;

  // Remove the legacy browser-stored API token after upgrading.
  try { localStorage.removeItem("budian-api-token"); } catch (_) { /* storage may be unavailable */ }

  const warn = (...args) => {
    try { console.warn("[api-bridge]", ...args); } catch (_) { /* noop */ }
  };

  /* ------------------------------------------------------------------ *
   * app.js 状态访问（带存在性保护）
   * ------------------------------------------------------------------ */

  const clientStore = window.BudianClientStore || null;
  const legacyA = {
    get sessions() { try { return typeof sessions === "undefined" ? null : sessions; } catch (_) { return null; } },
    get files() { try { return typeof files === "undefined" ? null : files; } catch (_) { return null; } },
    get tasks() { try { return typeof tasks === "undefined" ? null : tasks; } catch (_) { return null; } },
    get queue() { try { return typeof queue === "undefined" ? null : queue; } catch (_) { return null; } },
    get refs() { try { return typeof refs === "undefined" ? null : refs; } catch (_) { return null; } },
    get workspaceNames() { try { return typeof workspaceNames === "undefined" ? null : workspaceNames; } catch (_) { return null; } },
    get homeWorkspace() { try { return typeof homeWorkspace === "undefined" ? undefined : homeWorkspace; } catch (_) { return undefined; } },
    set homeWorkspace(v) { try { homeWorkspace = v; } catch (e) { warn("assign homeWorkspace", e); } },
    get active() { try { return typeof active === "undefined" ? undefined : active; } catch (_) { return undefined; } },
    set active(v) { try { active = v; } catch (e) { warn("assign active", e); } },
    get isHome() { try { return typeof isHome === "undefined" ? undefined : isHome; } catch (_) { return undefined; } },
    set isHome(v) { try { isHome = v; } catch (e) { warn("assign isHome", e); } },
    get busy() { try { return typeof busy === "undefined" ? undefined : busy; } catch (_) { return undefined; } },
    set busy(v) { try { busy = v; } catch (e) { warn("assign busy", e); } },
    get model() { try { return typeof model === "undefined" ? undefined : model; } catch (_) { return undefined; } },
    set model(v) { try { model = v; } catch (e) { warn("assign model", e); } },
    get effort() { try { return typeof effort === "undefined" ? undefined : effort; } catch (_) { return undefined; } },
    set effort(v) { try { effort = v; } catch (e) { warn("assign effort", e); } },
    get efforts() { try { return typeof efforts === "undefined" ? null : efforts; } catch (_) { return null; } },
    set efforts(v) { try { efforts = v; } catch (e) { warn("assign efforts", e); } },
    get providers() { try { return typeof providers === "undefined" ? null : providers; } catch (_) { return null; } },
    get providerIndex() { try { return typeof providerIndex === "undefined" ? 0 : providerIndex; } catch (_) { return 0; } },
    set providerIndex(v) { try { providerIndex = v; } catch (e) { warn("assign providerIndex", e); } },
    get configFor() { try { return typeof configFor === "function" ? configFor : null; } catch (_) { return null; } },
    get permission() { try { return typeof permission === "undefined" ? undefined : permission; } catch (_) { return undefined; } },
    get goalText() { try { return typeof goalText === "undefined" ? "" : goalText; } catch (_) { return ""; } },
    set goalText(v) { try { goalText = v; } catch (e) { warn("assign goalText", e); } },
    get goalActive() { try { return typeof goalActive === "undefined" ? false : goalActive; } catch (_) { return false; } },
    set goalActive(v) { try { goalActive = v; } catch (e) { warn("assign goalActive", e); } },
    get goalPaused() { try { return typeof goalPaused === "undefined" ? false : goalPaused; } catch (_) { return false; } },
    set goalPaused(v) { try { goalPaused = v; } catch (e) { warn("assign goalPaused", e); } },
    get contextTokens() { try { return typeof contextTokens === "undefined" ? 0 : contextTokens; } catch (_) { return 0; } },
    set contextTokens(v) { try { contextTokens = v; } catch (e) { warn("assign contextTokens", e); } },
    get runStartedAt() { try { return typeof runStartedAt === "undefined" ? null : runStartedAt; } catch (_) { return null; } },
    set runStartedAt(v) { try { runStartedAt = v; } catch (e) { warn("assign runStartedAt", e); } },
    get activeRunMessage() { try { return typeof activeRunMessage === "undefined" ? null : activeRunMessage; } catch (_) { return null; } },
    set activeRunMessage(v) { try { activeRunMessage = v; } catch (e) { warn("assign activeRunMessage", e); } },
    get current() { try { return typeof current === "function" ? current : null; } catch (_) { return null; } }
  };
  const A = clientStore ? new Proxy({}, {
    get(_target, key) {
      if (key === "configFor") {
        try { return typeof configFor === "function" ? configFor : null; } catch (_) { return null; }
      }
      if (key === "current") {
        try { return typeof current === "function" ? current : null; } catch (_) { return null; }
      }
      return clientStore.get(key);
    },
    set(_target, key, value) {
      clientStore.set(key, value);
      return true;
    }
  }) : legacyA;

  const bridge = {
    queueIds: [],
    installed: false,
    ready: false,
    sessionId: null,
    ws: null,
    wsSessionId: null,
    reconnectTimer: null,
    reconnectDelay: 1200,
    watcher: null,
    renderTimer: null,
    serverClockOffset: null,
    replaying: false,
    replayIdleTimer: null,
    paintTimer: null,
    paintMessage: null,
    models: [],
    defaultModel: null,
    pendingUsers: [],
    pendingImages: [],
    interactionSessionId: null,
    interactionSheet: null,
    interactionResume: null,
    thinkingSteps: new Set(),
    thinkingTimer: null,
    originalSend: window.send,
    originalNewSession: window.newSession,
    snapshot: null,
    sessions: new Map(),
    providerIds: new Set(),
    providerProtocols: new Map(),
    modelMeta: new Map(),
    usageInstalled: false,
    lastGreetingUsageTotal: null,
    creatingSession: false,
    reconnectBlockedSession: null,
    withdrawContext: null,
    queueNeedsRefresh: false
  };

  /* ------------------------------------------------------------------ *
   * 小工具
   * ------------------------------------------------------------------ */

  function say(text) {
    try {
      if (typeof window.toast === "function") window.toast(String(text));
    } catch (e) { warn("toast", e); }
  }

  // 事件是不是「刚刚发生」的：重放历史时 created_at 是旧的，就不该播报给读屏。
  function isFreshEvent(event) {
    const at = event && (event.created_at || (event.data && event.data.created_at));
    if (!at) return !bridge.replaying;
    const ts = typeof at === "number" ? at : Date.parse(String(at));
    if (!Number.isFinite(ts)) return !bridge.replaying;
    const offset = bridge.serverClockOffset;
    const now = typeof offset === "number" && Number.isFinite(offset)
      ? Date.now() + offset
      : Date.now();
    return Math.abs(now - ts) < 10000;
  }

  // 只给读屏用：写进视觉隐藏的 live region，不弹可见提示。
  function announce(text) {
    try {
      const el = document.getElementById("liveNote");
      if (el) el.textContent = String(text);
    } catch (e) { warn("announce", e); }
  }

  function sessionMeta(id) {
    let meta = bridge.sessions.get(id);
    if (!meta) {
      meta = {
        lastSeq: 0,
        msgIds: new Map(),
        stepIndex: new Map(),
        stream: new Map(),
        reasoningPrompted: new Set(),
        activeRunId: null,
        activeRunStartedAt: null,
        activeRunMessage: null,
        // 每处理一个 run 终态自增；发送请求等异步回执用它判断期间是否已有更新的终态。
        terminalEpoch: 0,
        lastAssistant: null,
        interactions: new Map(),
        interactionLoads: {}
      };
      bridge.sessions.set(id, meta);
    }
    return meta;
  }

  function localSession(id) {
    if (!id) return null;
    const list = A.sessions;
    if (!Array.isArray(list)) return null;
    return list.find(item => item && item.id === id) || null;
  }

  // 当前界面实际可见的会话：以 app.js 的 A.active 为准，首页时没有可见会话。
  function visibleSession() {
    if (A.isHome) return null;
    const id = A.active;
    return typeof id === "string" && localSession(id) ? id : null;
  }

  // 切换会话后 app.js 只改 A.active；每次操作前把 bridge 会话立即对齐，
  // 避免发送/压缩或 WS 事件仍落在旧会话（H19）。
  function syncVisibleSession() {
    const id = visibleSession();
    if (!id) return null;
    if (bridge.sessionId !== id) switchTo(id);
    return id;
  }

  function currentLocal() {
    const fn = A.current;
    if (!fn) return null;
    try { return fn() || null; } catch (e) { warn("current()", e); return null; }
  }

  function isVisibleSession(sid) {
    return Boolean(sid && sid === bridge.sessionId && sid === visibleSession());
  }

  function api(path, options) {
    const init = Object.assign({ method: "GET" }, options || {});
    if (String(init.method).toUpperCase() === "GET") init.cache = "no-store";
    init.headers = Object.assign({ Accept: "application/json" }, init.headers || {});
    if (init.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      if (typeof init.body !== "string") init.body = JSON.stringify(init.body);
    }
    return fetch(path, init).then(async response => {
      let data = null;
      try { data = await response.json(); } catch (_) { data = null; }
      if (response.status === 401) reloadLanPage();
      try {
        const rawDate = response.headers && typeof response.headers.get === "function"
          ? response.headers.get("date")
          : null;
        const serverTime = rawDate ? Date.parse(rawDate) : NaN;
        if (Number.isFinite(serverTime)) bridge.serverClockOffset = serverTime - Date.now();
      } catch (_) { /* Date header unavailable: keep local clock fallback */ }
      return { ok: response.ok, status: response.status, data: data };
    });
  }

  function errText(result) {
    if (!result || !result.data) return "HTTP " + (result ? result.status : "?");
    const detail = result.data.detail;
    if (typeof detail === "string" && detail) return detail;
    if (detail) {
      try { return JSON.stringify(detail).slice(0, 200); } catch (_) { /* noop */ }
    }
    return "HTTP " + result.status;
  }

  function shortWorkspace(path) {
    const value = String(path || "").replace(/[\\/]+$/, "");
    if (!value) return "";
    const parts = value.split(/[\\/]/).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : value;
  }

  function modeForSend() {
    return A.permission === "full" ? "full" : "approval";
  }

  function resolveModel() {
    const chosen = A.model;
    const models = bridge.models || [];
    const usable = models.filter(item => item && item.id);
    if (chosen === "deepseek-flash" || !chosen) {
      return bridge.defaultModel || (usable[0] && usable[0].id) || chosen || null;
    }
    return chosen;
  }

  function setBusy(value) {
    A.busy = Boolean(value);
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (e) { warn("updateSendControl", e); }
  }

  function startClock() {
    try { if (typeof window.startRunClock === "function") window.startRunClock(); } catch (e) { warn("startRunClock", e); }
  }

  function stopClock() {
    try { if (typeof window.stopRunClock === "function") window.stopRunClock(); } catch (e) { warn("stopRunClock", e); }
  }

  // 程序化清空/恢复草稿后同步重算输入框高度，避免残留多行高度或截断。
  function resizePromptAfterProgrammaticChange() {
    try {
      if (typeof window.resizePrompt === "function") { window.resizePrompt(); return; }
      if (typeof resizePrompt === "function") resizePrompt();
    } catch (e) { warn("resizePrompt", e); }
  }

  function setPromptValue(promptEl, value) {
    if (!promptEl) return;
    promptEl.value = value;
    resizePromptAfterProgrammaticChange();
  }

  function scheduleRender(delay) {
    if (bridge.renderTimer) return;
    // 回填期间合批：历史事件是连续灌进来的，按 20ms 一次全表重绘会让 DOM 越大越慢
    // （12k 事件实测 93 个长任务、最长 906ms）。回填时统一拉到 140ms 批一次。
    let wait = delay === undefined ? 50 : delay;
    if (bridge.replaying) wait = Math.max(wait, 140);
    bridge.renderTimer = setTimeout(() => {
      bridge.renderTimer = null;
      renderNow();
    }, wait);
  }

  function renderNow() {
    if (!bridge.ready) return;
    try {
      if (typeof window.renderFeed === "function") window.renderFeed();
    } catch (e) { warn("renderFeed", e); }
  }

  function renderStripSafe() {
    if (!bridge.ready) return;
    try {
      if (typeof window.renderStrip === "function") window.renderStrip();
    } catch (e) { warn("renderStrip", e); }
  }

  function maybeScroll() {
    try {
      const feed = document.getElementById("feed");
      if (!feed) return;
      // 用户手动上滑后不要再被拽回底部；只在接近底部时保持自动跟随。
      if (feed.scrollHeight - feed.clientHeight - feed.scrollTop > 48) return;
      feed.scrollTop = feed.scrollHeight;
    } catch (_) { /* noop */ }
  }

  /* ------------------------------------------------------------------ *
   * 启动
   * ------------------------------------------------------------------ */

  function hasAppState() {
    return Boolean(A.sessions && A.files && A.current && Array.isArray(A.sessions));
  }

  function takeSnapshot() {
    const list = A.sessions;
    return {
      sessions: Array.isArray(list) ? list.slice() : [],
      active: A.active,
      isHome: A.isHome
    };
  }

  function restore(snapshot) {
    try {
      if (!snapshot) return;
      const list = A.sessions;
      if (Array.isArray(list)) {
        list.length = 0;
        snapshot.sessions.forEach(item => list.push(item));
      }
      if (snapshot.active !== undefined) A.active = snapshot.active;
      if (snapshot.isHome !== undefined) A.isHome = snapshot.isHome;
      setBusy(false);
      if (!bridge.installed) {
        window.send = bridge.originalSend;
        window.newSession = bridge.originalNewSession;
      }
      if (typeof window.renderFeed === "function") window.renderFeed();
    } catch (e) { warn("restore failed", e); }
  }

  /* ------------------------------------------------------------------ *
   * 页面路由（刷新后恢复当前页面）
   * ------------------------------------------------------------------ */

  function routeHash() {
    if (window.BudianRouter) {
      const route = window.BudianRouter.current();
      return route.page === "home" ? "" : route.hash;
    }
    try { return typeof location !== "undefined" && location && typeof location.hash === "string" ? location.hash : ""; }
    catch (_) { return ""; }
  }

  function sessionRoute(id) {
    if (window.BudianRouter) return window.BudianRouter.sessionHash(id);
    return "#session/" + encodeURIComponent(String(id || ""));
  }

  function sessionIdFromRoute(hash) {
    if (window.BudianRouter) return window.BudianRouter.sessionIdFromHash(hash);
    if (typeof hash !== "string" || !hash.startsWith("#session/")) return null;
    try { return decodeURIComponent(hash.slice("#session/".length)); }
    catch (_) { return null; }
  }

  function routeBase() {
    try { return (location.pathname || "/") + (location.search || ""); }
    catch (_) { return "/"; }
  }

  function writeRoute(hash, push) {
    if (window.BudianRouter) return window.BudianRouter.navigate(hash || "", { push: Boolean(push) });
    try {
      if (typeof history === "undefined" || !history || typeof history.replaceState !== "function") return;
      const target = hash ? routeBase() + hash : routeBase();
      const state = hash && hash.startsWith("#session/")
        ? { page: "session", id: sessionIdFromRoute(hash) }
        : { page: "home" };
      if (push && typeof history.pushState === "function") history.pushState(state, "", target);
      else history.replaceState(state, "", target);
    } catch (_) { /* history may be unavailable (tests / embedded views) */ }
  }

  function syncSessionRoute() {
    const hash = routeHash();
    const route = window.BudianRouter ? window.BudianRouter.current() : null;
    // 设置页、用量页拥有自己的 hash 与返回栈，不在这里覆盖。
    if (route ? (route.page === "settings" || route.page === "usage") : (hash === "#settings" || hash === "#usage")) return;
    const id = visibleSession();
    const target = id ? sessionRoute(id) : "";
    if (hash === target) return;
    writeRoute(target, true);
  }

  function applySessionRoute(hash) {
    const route = window.BudianRouter ? window.BudianRouter.parseHash(hash) : null;
    const id = route ? (route.page === "session" ? route.id : null) : sessionIdFromRoute(hash);
    if (id && localSession(id)) {
      const sessionChanged = bridge.sessionId !== id;
      if (typeof switchReferenceDraft === "function") switchReferenceDraft(id);
      A.active = id;
      A.isHome = false;
      A.activeRunMessage = null;
      bridge.sessionId = id;
      if (sessionChanged) clearQueueForSessionChange();
      connectWS(id);
      refreshQueue(id);
      scheduleRender(0);
      notifyActiveSessionChange();
      return true;
    }
    if (id) writeRoute("", false);
    if (typeof switchReferenceDraft === "function") switchReferenceDraft("home");
    A.isHome = true;
    notifyActiveSessionChange();
    renderNow();
    return false;
  }

  function restorePageRoute(page, attempt) {
    if (page !== "settings" && page !== "usage") return;
    let onboarded = false;
    try { onboarded = localStorage.getItem("budian-onboarded") === "true"; }
    catch (_) { onboarded = true; }
    if (!onboarded) return;
    const ready = page === "settings"
      ? typeof window.renderSettings === "function"
      : typeof window.openUsagePage === "function";
    if (!ready) {
      if ((attempt || 0) < 40) setTimeout(() => restorePageRoute(page, (attempt || 0) + 1), 50);
      return;
    }
    try {
      if (page === "settings") window.renderSettings();
      else window.openUsagePage({ history: false });
    } catch (e) { warn("restore page route", e); }
  }

  function notifyActiveSessionChange() {
    try {
      if (typeof notifyActiveSession === "function") {
        notifyActiveSession();
        return;
      }
      if (typeof document !== "undefined" && document &&
          typeof document.dispatchEvent === "function" && typeof CustomEvent === "function") {
        document.dispatchEvent(new CustomEvent("budian:active-session", {
          detail: { id: visibleSession(), isHome: Boolean(A.isHome) }
        }));
      }
    } catch (_) { /* host event listeners must not break navigation */ }
  }

  function toLocalSession(raw) {
    // 分组键保留后端返回的完整 workspace 路径，同名目录不会并成一组；
    // workspaceShort 供 UI 显示短名，app.js 可防御性读取。
    const rawWorkspace = raw.workspace ? String(raw.workspace) : "";
    const workspace = rawWorkspace || String(A.homeWorkspace || "不点 AI");
    const short = shortWorkspace(workspace) || workspace;
    return {
      id: raw.id,
      name: raw.title || t("新建对话"),
      workspace: workspace,
      workspaceShort: short,
      messages: [],
      pin: Boolean(raw.pinned),
      archived: Boolean(raw.archived),
      backend: raw
    };
  }

  async function createSession(options) {
    const title = (options && options.title) || "";
    const body = { title: title, mode: modeForSend() };
    // 工作区透传：app.js 把用户选择的绝对路径写到 window.budianWorkspacePath。
    // 非法路径由后端校验返回 400，走下方 errText 提示。
    const workspace = typeof window.budianWorkspacePath === "string" ? window.budianWorkspacePath.trim() : "";
    if (workspace) body.workspace = workspace;
    const chosen = resolveModel();
    if (chosen) body.model = chosen;
    const effort = A.effort;
    if (effort) body.effort = effort;

    let result;
    try {
      result = await api("/api/sessions", { method: "POST", body: body });
    } catch (error) {
      warn("create session network error", error);
      say(t("无法创建会话：{detail}", { detail: (error && error.message) || t("网络错误") }));
      return null;
    }
    if (!result.ok) {
      warn("create session failed", result.status, result.data);
      say(t("无法创建会话：{detail}", { detail: errText(result) }));
      return null;
    }
    const mapped = toLocalSession(result.data || {});
    const list = A.sessions;
    if (!Array.isArray(list)) return null;
    list.unshift(mapped);
    // 新会话刚建好，本次会话的首条事件就是 session.created（seq=1）；从 after=1 订阅
    // 而不是 after=0，避免历史上「after=0 但没有 replay.completed」被当成永远回填中。
    const meta = sessionMeta(mapped.id);
    const createdSeq = Number(result.data && result.data.event_seq);
    if (!(Number(meta.lastSeq) > 0)) meta.lastSeq = Number.isFinite(createdSeq) && createdSeq > 0 ? createdSeq : 1;
    return mapped;
  }

  function applySessions(mapped, extraWorkspaces) {
    const list = A.sessions;
    if (!Array.isArray(list)) throw new Error("sessions array unavailable");
    list.length = 0;
    mapped.forEach(item => list.push(item));

    const names = [];
    (Array.isArray(extraWorkspaces) ? extraWorkspaces : []).forEach(name => {
      if (typeof name === "string" && name.trim() && !names.includes(name)) names.push(name);
    });
    mapped.forEach(item => { if (item.workspace && !names.includes(item.workspace)) names.push(item.workspace); });
    const previous = Array.isArray(A.workspaceNames) ? A.workspaceNames.slice() : [];
    previous.forEach(name => {
      if (typeof name === "string" && name.trim() && !names.includes(name)) names.push(name);
    });
    const workspaceNames = A.workspaceNames;
    if (Array.isArray(workspaceNames)) {
      workspaceNames.length = 0;
      names.forEach(name => workspaceNames.push(name));
    }
    if (!A.homeWorkspace && names.length) A.homeWorkspace = names[0];

    const snapshotActive = bridge.snapshot ? bridge.snapshot.active : undefined;
    const pick = mapped.some(item => item.id === snapshotActive) ? snapshotActive : mapped[0].id;
    A.active = pick;
    A.isHome = false;
    A.activeRunMessage = null;
    setBusy(false);
    bridge.sessionId = pick;
    return pick;
  }

  async function boot() {
    if (!hasAppState()) {
      warn("app.js state unavailable; keeping original UI");
      return;
    }

    let health;
    try {
      health = await api("/api/health");
    } catch (e) {
      return; // 后端不存在：静默保留原 UI
    }
    if (!health.ok || !health.data || health.data.ok !== true) return;

    bridge.snapshot = takeSnapshot();
    try {
      const results = await Promise.all([
        api("/api/models"),
        api("/api/sessions"),
        api("/api/providers"),
        api("/api/workspaces")
      ]);
      const modelsResult = results[0];
      const sessionsResult = results[1];
      const providersResult = results[2];
      const workspacesResult = results[3];

      if (modelsResult.ok && modelsResult.data && Array.isArray(modelsResult.data.models)) {
        bridge.models = modelsResult.data.models;
        const first = bridge.models.find(item => item && item.id);
        bridge.defaultModel = first ? first.id : null;
      }

      // 后端供应商列表是设置页与模型选择器的数据源；失败时保留原 UI 数据。
      if (providersResult && providersResult.ok && providersResult.data &&
        Array.isArray(providersResult.data.providers)) {
        applyBackendProviders(providersResult.data.providers);
        try {
          applyModelCatalog(modelsResult.data.models, modelsResult.data.source);
        } catch (e) { warn("apply model catalog", e); }
      } else if (providersResult && !providersResult.ok) {
        warn("providers endpoint unavailable", providersResult.status);
      }

      if (!sessionsResult.ok) {
        warn("sessions endpoint unavailable", sessionsResult.status);
        return;
      }

      const rawSessions = (sessionsResult.data && sessionsResult.data.sessions) || [];
      let mapped = rawSessions.filter(item => item && !item.parent_session_id).map(toLocalSession);
      if (!mapped.length) {
        const created = await createSession({ title: t("新建对话") });
        if (created) mapped = [created];
      }
      if (!mapped.length) return;

      const sharedWorkspaces = workspacesResult && workspacesResult.ok && workspacesResult.data &&
        Array.isArray(workspacesResult.data.workspaces)
        ? workspacesResult.data.workspaces
        : [];
      applySessions(mapped, sharedWorkspaces);
      installOverrides();
      bridge.installed = true;
      bridge.ready = true;

      // 无路由 hash 时保持原行为（启动落在首页）；#session/<id> 则恢复该会话，
      // 刷新设置页/用量页时 history.state 里还记录着底层会话，返回时一并恢复。
      const router = window.BudianRouter || null;
      const rawHash = routeHash();
      const route = router ? router.current() : {
        page: rawHash === "#settings" ? "settings" : rawHash === "#usage" ? "usage" : (sessionIdFromRoute(rawHash) ? "session" : "home"),
        id: sessionIdFromRoute(rawHash),
        hash: rawHash
      };
      let deepSession = route.page === "session" ? route.id : (router ? router.underlyingSession(route.hash) : null);
      if (!deepSession && !router && (rawHash === "#settings" || rawHash === "#usage")) {
        let historyState = null;
        try { historyState = typeof history !== "undefined" && history ? history.state : null; }
        catch (_) { historyState = null; }
        deepSession = sessionIdFromRoute(historyState && historyState.returnHash);
      }
      if (deepSession && localSession(deepSession)) {
        if (typeof switchReferenceDraft === "function") switchReferenceDraft(deepSession);
        switchTo(deepSession);
      } else {
        if (route.page === "session") writeRoute("", false);
        A.isHome = true;
        renderNow();
        connectWS(bridge.sessionId);
        refreshQueue(bridge.sessionId);
      }
      notifyActiveSessionChange();
      restorePageRoute(route.page);

      if (!bridge.watcher) {
        bridge.watcher = setInterval(() => {
          if (!bridge.ready) return;
          const next = visibleSession();
          if (next && next !== bridge.sessionId) switchTo(next);
          syncSessionRoute();
          const sid = visibleInteractionSession();
          if (sid !== bridge.interactionSessionId) {
            bridge.interactionSessionId = sid;
            renderInteractions();
            if (sid) refreshInteractions(sid);
          }
        }, 400);
      }
    } catch (e) {
      warn("bridge init failed", e);
      restore(bridge.snapshot);
    }
  }
  /* ------------------------------------------------------------------ *
   * 会话切换与实时连接
   * ------------------------------------------------------------------ */

  function switchTo(id) {
    if (!localSession(id)) return;
    if (bridge.reconnectBlockedSession === id) bridge.reconnectBlockedSession = null;
    bridge.sessionId = id;
    A.active = id;
    if (A.isHome !== false) A.isHome = false;
    A.activeRunMessage = null;
    clearQueueForSessionChange();
    connectWS(id);
    refreshQueue(id);
    scheduleRender(10);
  }

  function clearQueueForSessionChange() {
    bridge.queueRequestSeq = (bridge.queueRequestSeq || 0) + 1;
    const queue = A.queue;
    if (Array.isArray(queue) && queue.length) {
      queue.length = 0;
      try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
    }
    if (Array.isArray(bridge.queueIds)) bridge.queueIds.length = 0;
    else bridge.queueIds = [];
  }

  function closeWS() {
    clearTimeout(bridge.reconnectTimer);
    bridge.reconnectTimer = null;
    if (bridge.replayIdleTimer) {
      clearTimeout(bridge.replayIdleTimer);
      bridge.replayIdleTimer = null;
    }
    bridge.replaying = false;
    const ws = bridge.ws;
    bridge.ws = null;
    bridge.wsSessionId = null;
    if (ws) {
      try {
        ws.onclose = null;
        ws.onmessage = null;
        ws.close();
      } catch (e) { warn("close ws", e); }
    }
  }

  function scheduleReconnect(id) {
    if (bridge.reconnectBlockedSession === id) return;
    clearTimeout(bridge.reconnectTimer);
    const delay = bridge.reconnectDelay;
    bridge.reconnectTimer = setTimeout(() => {
      bridge.reconnectTimer = null;
      if (bridge.sessionId === id) connectWS(id);
    }, delay);
    bridge.reconnectDelay = Math.min(10000, Math.round(delay * 1.6));
  }

  function blockReconnect(id, message) {
    clearTimeout(bridge.reconnectTimer);
    bridge.reconnectTimer = null;
    bridge.reconnectBlockedSession = id;
    if (message) say(message);
  }

  // 浏览器对握手阶段 HTTP 401/403 只报告 1006，拿不到状态码；异常断线时用
  // REST 探测一次：认证失效/会话归档就停止无限重连，否则按原退避重连（M23）。
  function probeSocketAccess(id) {
    if (bridge.reconnectBlockedSession === id || bridge.sessionId !== id) return;
    api("/api/sessions/" + encodeURIComponent(id)).then(result => {
      if (bridge.sessionId !== id) return;
      if (result.status === 401 || result.status === 403) {
        if (!isLocalBrowserHost()) {
          reloadLanPage();
          return;
        }
        blockReconnect(id, t("后端要求 API Token，实时事件不可用"));
        return;
      }
      if (result.status === 404 || (result.ok && result.data && result.data.archived)) {
        blockReconnect(id, t("会话不存在或已归档"));
        return;
      }
      scheduleReconnect(id);
    }).catch(() => {
      if (bridge.sessionId === id) scheduleReconnect(id);
    });
  }

  function connectWS(id) {
    if (!id || typeof WebSocket !== "function") return;
    closeWS();
    const meta = sessionMeta(id);
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const url = scheme + "//" + location.host + "/ws/sessions/" + encodeURIComponent(id) + "?after=" + encodeURIComponent(meta.lastSeq);
    let ws;
    try {
      ws = new WebSocket(url);
    } catch (e) {
      warn("open ws", e);
      scheduleReconnect(id);
      return;
    }
    bridge.ws = ws;
    bridge.wsSessionId = id;

    ws.onopen = function () {
      if (bridge.ws !== ws) return;
      bridge.reconnectDelay = 1200;
      if (bridge.replayIdleTimer) {
        clearTimeout(bridge.replayIdleTimer);
        bridge.replayIdleTimer = null;
      }
      // after=0 表示整段回填；回填事件会连续到达，先进入合批模式。
      bridge.replaying = /[?&]after=0(&|$)/.test(url);
      refreshInteractions(id);
    };
    ws.onmessage = function (event) {
      if (bridge.ws !== ws) return;
      let payload;
      try { payload = JSON.parse(event.data); } catch (_) { return; }
      if (!payload || typeof payload !== "object" || payload.type === "pong") return;
      if (payload.type === "replay.completed") {
        // 服务端只在回填超过一页时发这帧；收到即回填结束，补一次完整渲染。
        bridge.replaying = false;
        clearTimeout(bridge.replayIdleTimer);
        bridge.replayIdleTimer = null;
        try { if (typeof window.xiaolanHostReplayEnd === "function") window.xiaolanHostReplayEnd(); } catch (_) { /* 桌宠同步失败不影响主界面 */ }
        scheduleRender(0);
        return;
      }
      if (bridge.replaying) {
        // 小会话没有 replay.completed：连续 500ms 没有新事件就认为回填结束。
        clearTimeout(bridge.replayIdleTimer);
        bridge.replayIdleTimer = setTimeout(function () {
          bridge.replayIdleTimer = null;
          if (bridge.ws !== ws || !bridge.replaying) return;
          bridge.replaying = false;
          try { if (typeof window.xiaolanHostReplayEnd === "function") window.xiaolanHostReplayEnd(); } catch (_) { /* 桌宠同步失败不影响主界面 */ }
          scheduleRender(0);
        }, 500);
      }
      handleEvent(id, payload);
    };
    ws.onclose = function (event) {
      if (bridge.ws !== ws) return;
      bridge.ws = null;
      bridge.wsSessionId = null;
      if (bridge.replayIdleTimer) {
        clearTimeout(bridge.replayIdleTimer);
        bridge.replayIdleTimer = null;
      }
      bridge.replaying = false;
      const code = event && event.code;
      if (code === 4401 || code === 4404) {
        // 认证过期/会话归档：后端 accept 后以应用层关闭码告知；停止重连并提示（M23）。
        if (code === 4401 && !isLocalBrowserHost()) {
          reloadLanPage();
          return;
        }
        blockReconnect(id, code === 4401 ? t("后端要求 API Token，实时事件不可用") : t("会话不存在或已归档"));
        return;
      }
      if (code === 4403 && !isLocalBrowserHost()) {
        reloadLanPage();
        return;
      }
      if (bridge.sessionId !== id) return;
      if (code === 1008) {
        // 策略违规关闭（Host/Origin 不受信任）：属于终止性失败，继续重连只会无限退避。
        blockReconnect(id, t("连接被拒绝：来源不受信任"));
        return;
      }
      if (code === 1006) probeSocketAccess(id);
      else scheduleReconnect(id);
    };
    ws.onerror = function () { /* onclose 会处理重连 */ };
  }

  function renderConversation() {
    try { if (typeof window.renderFeed === "function") window.renderFeed(); } catch (e) { warn("renderFeed", e); }
  }

  async function refreshQueue(sid) {
    if (!sid) return;
    const request = (bridge.queueRequestSeq = (bridge.queueRequestSeq || 0) + 1);
    try {
      const result = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue?status=queued");
      if (request !== bridge.queueRequestSeq) return;
      if (!result.ok || !result.data) return;
      if (!isVisibleSession(sid)) return;
      const queue = A.queue;
      if (!Array.isArray(queue)) return;
      const rows = result.data.messages || [];
      // 队列渲染用文本数组（app.js 契约不变），另存一份 id，让「立即发送」按
      // 队列 id 精确操作 —— 以前按文本匹配，重复文本会选错、也会丢附件。
      bridge.queueIds = rows.map(item => String(item.id || ""));
      const texts = rows.map(item => String(item.text == null ? "" : item.text));
      queue.length = 0;
      texts.forEach(text => queue.push(text));
      try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
      try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
      renderConversation();
    } catch (e) { warn("refresh queue", e); }
  }

  async function sendQueuedNow(sid, queueId) {
    // 队列“立即发送”（promote）也是真实发送路径：缺 Key 时拦截并引导，不提升队列项。
    if (blockSendForMissingProviderKey()) return;
    // 原子提升：后端用 CAS 把队列项抢占为 sent 再起运行；失败会自动回滚，
    // 所以这里绝不做"先删本地、再取消、再重发文本"那种会丢消息的动作。
    const result = await api(
      "/api/sessions/" + encodeURIComponent(sid) + "/queue/" + encodeURIComponent(queueId) + "/promote",
      { method: "POST" },
    );
    if (result.ok) {
      say(t("插话已立即发送"));
    } else if (result.status === 409) {
      say(t("立即发送失败：{detail}", { detail: errText(result) }));
    } else if (result.status === 404) {
      say(t("消息已不在队列中"));
    } else {
      say(t("立即发送失败：{detail}", { detail: errText(result) }));
    }
    refreshQueue(sid);
    renderConversation();
  }

  function scheduleQueueRefresh(sid) {
    if (!isVisibleSession(sid)) return;
    const meta = sessionMeta(sid);
    if (meta.queueRefreshTimer) return;
    meta.queueRefreshTimer = setTimeout(() => {
      meta.queueRefreshTimer = null;
      refreshQueue(sid);
    }, 50);
  }

  // 现有 UI 的“撤回 / 编辑排队消息”只改本地数组；这里补一次后端 DELETE。
  document.addEventListener("click", event => {
    if (!bridge.ready) return;
    const target = event.target && event.target.closest ? event.target.closest('[data-do="remove-queue"], [data-do="edit-queue"], [data-do="queue-send"]') : null;
    if (!target) return;
    const sid = syncVisibleSession();
    if (!sid || !isVisibleSession(sid)) {
      event.preventDefault();
      event.stopPropagation();
      return;
    }
    if (target.dataset.do === "queue-send") {
      event.preventDefault();
      event.stopPropagation();
      const index = Number(target.dataset.value);
      const id = Array.isArray(bridge.queueIds) ? bridge.queueIds[index] : null;
      if (!id) { say(t("立即发送暂不可用；消息仍保留在队列中。")); return; }
      sendQueuedNow(sid, id).catch(e => warn("send now", e));
      return;
    }
    if (target.dataset.do === "edit-queue") {
      // app.js 在输入框有草稿时会拒绝“编辑排队消息”，此时不要撤回后端消息
      const promptEl = document.getElementById("prompt");
      if (promptEl && promptEl.value.trim()) return;
    }
    const queue = A.queue;
    if (!Array.isArray(queue)) return;
    const index = Number(target.dataset.value);
    const text = queue[index];
    if (!text) return;
    const queueBefore = queue.slice();
    // 队列的权威 id 在 bridge.queueIds；app.js 只按索引 splice 本地文本数组，
    // 所以这里同一个索引也 splice 掉 id，后续索引才不会错位。
    const queueId = Array.isArray(bridge.queueIds) ? bridge.queueIds[index] : null;
    if (Array.isArray(bridge.queueIds) && index >= 0 && index < bridge.queueIds.length) bridge.queueIds.splice(index, 1);
    setTimeout(() => {
      // app.js 的委托处理器在事件冒泡阶段移除本地项；记录它是否真的移除了，
      // 以便 DELETE 失败时按需恢复本地队列项（M24）。
      const removed = { index: index, queueId: queueId, text: text, localRemoved: queue.length === queueBefore.length - 1 };
      bridge.withdrawContext = removed;
      withdrawQueued(sid, queueId, text).catch(e => {
        warn("withdraw queue", e);
        say(t("撤回失败：{detail}", { detail: e && e.message ? e.message : t("网络错误") }));
        restoreLocalQueue(sid, removed);
      });
    }, 0);
  }, true);

  // 首页没有可见会话：清掉当前会话的运行 UI（忙碌、时钟、队列），但保留 WS
  // 对旧会话数据的更新；返回会话时再按该会话的 activeRunId 恢复，避免首页
  // 残留运行态，也避免旧 run 事件重新点亮首页。
  function resetHomeRunUi() {
    setBusy(false);
    stopClock();
    A.activeRunMessage = null;
    clearQueueForSessionChange();
    bridge.queueNeedsRefresh = true;
  }

  function restoreVisibleRunUi(id) {
    const meta = sessionMeta(id);
    if (meta.activeRunId) {
      setBusy(true);
      startClock();
      if (Number.isFinite(meta.activeRunStartedAt)) A.runStartedAt = meta.activeRunStartedAt;
      A.activeRunMessage = meta.activeRunMessage;
    } else {
      setBusy(false);
      stopClock();
      A.activeRunMessage = null;
    }
    if (bridge.queueNeedsRefresh) {
      bridge.queueNeedsRefresh = false;
      refreshQueue(id);
    }
  }

  // c-app 在所有 active/isHome 变化处派发；切换后立即同步 bridge 会话，不等 400ms watcher。
  document.addEventListener("budian:active-session", () => {
    if (!bridge.ready) return;
    const id = syncVisibleSession();
    if (!id) resetHomeRunUi();
    else restoreVisibleRunUi(id);
    syncSessionRoute();
  });

  function restoreLocalQueue(sid, removed) {
    if (!removed || !removed.localRemoved || !isVisibleSession(sid)) return;
    const queue = A.queue;
    if (!Array.isArray(queue)) return;
    const index = Number(removed.index);
    const at = Number.isFinite(index) && index >= 0 && index <= queue.length ? index : queue.length;
    queue.splice(at, 0, removed.text);
    if (Array.isArray(bridge.queueIds) && removed.queueId) {
      const idAt = Math.min(at, bridge.queueIds.length);
      bridge.queueIds.splice(idAt, 0, removed.queueId);
    }
    try { if (typeof window.renderQueue === "function") window.renderQueue(); } catch (e) { warn("renderQueue", e); }
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (_) { /* noop */ }
    renderConversation();
  }

  async function withdrawQueued(sid, queueId, text) {
    if (!sid) return;
    const removed = bridge.withdrawContext;
    bridge.withdrawContext = null;
    try {
      let id = queueId;
      if (!id) {
        // 没有 id（比如队列是本地乐观插入的）才退回文本匹配。
        const list = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue?status=queued");
        if (!list.ok || !list.data) {
          say(t("撤回失败：{detail}", { detail: errText(list) }));
          restoreLocalQueue(sid, removed);
          await refreshQueue(sid);
          renderConversation();
          return;
        }
        const item = (list.data.messages || []).find(message => message && String(message.text) === text);
        if (!item) {
          await refreshQueue(sid);
          renderConversation();
          return;
        }
        id = item.id;
      }
      const result = await api("/api/sessions/" + encodeURIComponent(sid) + "/queue/" + encodeURIComponent(id), { method: "DELETE" });
      if (result.ok) say(t("已撤回排队消息"));
      else if (result.status === 404) say(t("消息已开始执行或已被撤回"));
      else {
        say(t("撤回失败：{detail}", { detail: errText(result) }));
        restoreLocalQueue(sid, removed);
      }
      await refreshQueue(sid);
      renderConversation();
    } catch (e) {
      say(t("撤回失败：网络错误"));
      restoreLocalQueue(sid, removed);
      await refreshQueue(sid);
      renderConversation();
      warn("withdraw queue", e);
    }
  }

  /* ------------------------------------------------------------------ *
   * 发送 / 新建 / 压缩 / 停止
   * ------------------------------------------------------------------ */

  /* ------------------------------------------------------------------ *
   * 发送前供应商 Key 预检（2026-12-20）
   *
   * 真实 router 模式下，用户配置了供应商但没有任何已启用的 Key 时，后端会在运行阶段
   * 报「无法解析模型供应商」。这里在创建会话 / POST /messages 之前拦截，保留输入框
   * 草稿、不进入忙碌态，并打开供应商设置引导。
   * 规则（与后端“优先带 Key 的同模型供应商”一致）：
   *   - 选中模型可运行 ⇔ 任一「已启用 + 含该模型 + api_key_configured===true」的供应商；
   *     Key 副本排在无 Key 默认项之后也照样放行。
   *   - 选中模型没有任何带 Key 的供应商，或所有已启用供应商都没有 Key → 拦截。
   *   - providerData 未加载 / 非 router（loading/preview/mock/deepseek/opencode）→ 放行。
   * ------------------------------------------------------------------ */

  function currentProviderData() {
    try {
      if (typeof providerData === "undefined" || !providerData) return null;
      if (providerData.mode !== "router" || !Array.isArray(providerData.configured)) return null;
      return providerData;
    } catch (_) { return null; }
  }

  function providerServesModel(provider, modelId) {
    if (!provider || provider.enabled === false || !modelId || !Array.isArray(provider.models)) return false;
    return provider.models.some(item => item === modelId || (item && typeof item === "object" && String(item.id || item.model || "") === modelId));
  }

  // 返回 null 表示放行；否则返回 { model, providerId, reason } 说明拦截原因。
  function providerKeyBlock() {
    const data = currentProviderData();
    if (!data) return null;
    const enabled = data.configured.filter(provider => provider && provider.enabled !== false);
    const keyed = enabled.filter(provider => provider.api_key_configured === true);
    const selected = String(A.model || "").trim();
    const effective = String(resolveModel() || "").trim();
    let target = effective || selected;
    if (!target) return keyed.length ? null : { model: "", providerId: "", reason: "no-key" };
    let serving = enabled.filter(provider => providerServesModel(provider, target));
    // /api/models 首项（bridge.defaultModel）与当前可见模型不同步时：请求实际携带的模型若
    // 不在任何已配置供应商里，再按可见选择核对，避免默认模型缓存差异造成误拦截。
    if (!serving.length && selected && effective && selected !== effective) {
      const fallback = enabled.filter(provider => providerServesModel(provider, selected));
      if (fallback.length) { target = selected; serving = fallback; }
    }
    if (serving.some(provider => provider.api_key_configured === true)) return null;
    if (serving.length) return { model: target, providerId: serving[0].id || "", reason: "provider-no-key" };
    return { model: target, providerId: "", reason: keyed.length ? "model-no-keyed-provider" : "no-key" };
  }

  function elementById(id) {
    try {
      if (typeof document === "undefined" || typeof document.getElementById !== "function") return null;
      return document.getElementById(id) || null;
    } catch (_) { return null; }
  }

  // 打开供应商配置入口：优先 onboarding 供应商步骤；已在该步骤时不重渲染（保住正在输入的 Key），
  // 设置页已打开时保持用户当前位置；onboarding 不可用时退回设置页的供应商/模型页。
  function openProviderSetupForMissingKey() {
    let providerStep = false;
    try { providerStep = typeof onboardingStep !== "undefined" && onboardingStep === "provider"; } catch (_) { /* ignore */ }
    if (providerStep) {
      const onboardingEl = elementById("onboarding");
      if (!onboardingEl || onboardingEl.hidden === false) return true;
    }
    if (!providerStep) {
      const settingsEl = elementById("settingsPage");
      if (settingsEl && settingsEl.hidden === false) return true;
    }
    try {
      if (typeof showApiSetup === "function") {
        if (typeof onboardingStep !== "undefined") onboardingStep = "provider";
        showApiSetup();
        return true;
      }
    } catch (e) { warn("show provider setup", e); }
    try {
      if (typeof settingsTab !== "undefined") settingsTab = "模型";
      if (typeof renderSettings === "function") { renderSettings(); return true; }
      if (typeof window.renderSettings === "function") { window.renderSettings(); return true; }
    } catch (e) { warn("open provider settings", e); }
    return false;
  }

  // 拦截本次真实发送：不创建会话、不 POST、不清空 #prompt、不置忙碌；提示并打开配置引导。
  function blockSendForMissingProviderKey() {
    const block = providerKeyBlock();
    if (!block) return false;
    // 已忙碌说明有运行在进行：不清掉运行态；空闲时确保发送控件不停在加载态。
    if (!A.busy) { try { setBusy(false); stopClock(); } catch (e) { warn("reset send state", e); } }
    say(t("当前模型没有可用的 API Key，请先在供应商设置中配置后再发送。"));
    openProviderSetupForMissingKey();
    try { if (typeof window.updateSendControl === "function") window.updateSendControl(); } catch (e) { warn("updateSendControl", e); }
    return true;
  }

  function isStopIntent() {
    if (!A.busy) return false;
    const promptEl = elementById("prompt");
    if (promptEl && typeof promptEl.value === "string" && promptEl.value.trim()) return false;
    const refs = A.refs;
    return !(Array.isArray(refs) && refs.some(item => item && item.attachment));
  }

  function installOverrides() {
    window.send = async function bridgeSend(queuedText) {
      // 真实 router 模式下缺 Key：在创建会话/发送前拦截并引导（保留 prompt 草稿）。
      // 运行中空草稿点发送键是停止/取消运行，不是真实发送，不能拿缺 Key 拦下。
      if (!isStopIntent()) {
        if (blockSendForMissingProviderKey()) return;
      }
      const origin = draftContext();
      try {
        return await sendImpl(queuedText);
      } catch (e) {
        warn("send failed", e);
        say(t("发送失败：{detail}", { detail: e && e.message ? e.message : t("连接后端出错") }));
        if (sameDraftContext(origin)) { setBusy(false); stopClock(); }
        renderNow();
      }
    };
    window.newSession = async function bridgeNewSession(preserveReferences) {
      try {
        return await newSessionImpl(preserveReferences);
      } catch (e) {
        warn("newSession failed", e);
        // 后端拒绝/失败时不回退本地 demo 会话（M25）：demo 会话发送必 404。
        return undefined;
      }
    };
  }

  function draftContext() {
    return { revision: referenceDraftRevision, key: referenceDraftKey, active: A.active, home: A.isHome };
  }

  function sameDraftContext(context) {
    return context.revision === referenceDraftRevision && context.key === referenceDraftKey &&
      context.active === A.active && context.home === A.isHome;
  }

  async function newSessionImpl(preserveReferences) {
    if (bridge.creatingSession) return undefined;
    const origin = draftContext();
    bridge.creatingSession = true;
    let created;
    try {
      created = await createSession({ title: "" });
    } finally {
      bridge.creatingSession = false;
    }
    if (!sameDraftContext(origin)) {
      if (created) renderNow();
      return undefined;
    }
    if (!created) return undefined;
    bridge.sessionId = created.id;
    A.active = created.id;
    A.isHome = false;
    A.activeRunMessage = null;
    if (preserveReferences && typeof adoptReferenceDraft === "function") adoptReferenceDraft(created.id);
    else if (typeof switchReferenceDraft === "function") switchReferenceDraft(created.id);
    if (!preserveReferences) {
      const refs = A.refs;
      if (Array.isArray(refs)) refs.length = 0;
      try { if (typeof window.renderReferences === "function") window.renderReferences(); } catch (e) { warn("renderReferences", e); }
    }
    clearQueueForSessionChange();
    connectWS(created.id);
    renderNow();
    notifyActiveSessionChange();
    syncSessionRoute();
    return created.id;
  }

  function messageBody(text, selected = []) {
    const body = { text: text, mode: modeForSend() };
    const chosen = resolveModel();
    if (chosen) body.model = chosen;
    const effort = A.effort;
    if (effort) body.effort = effort;
    const files = selected.filter(item => item && item.attachment);
    const images = files.filter(item => item.image).map(item => item.path);
    const attachments = files.filter(item => !item.image).map(item => ({path:item.path, name:item.name}));
    if (images.length) body.images = images;
    if (attachments.length) body.attachments = attachments;
    // 显式发送当前语言，避免同一会话从英语切回中文后仍沿用旧设置。
    try { if (typeof budianLang === "function") body.language = budianLang() === "en" ? "en" : "zh"; } catch (e) {}
    return body;
  }

  async function sendImpl(queuedText) {
    const promptEl = document.getElementById("prompt");
    const originalDraft = promptEl ? promptEl.value : "";
    const draft = originalDraft.trim();
    // 发送前以可见 A.active 为准同步 bridge 会话，避免消息落进旧会话（H19）。
    syncVisibleSession();
    const isBusy = Boolean(A.busy);
    const refs = A.refs;
    const selected = Array.isArray(refs) ? refs.slice() : [];
    const files = selected.filter(item => item && item.attachment);
    if (files.length) {
      if (bridge.waitingUploads) return;
      bridge.waitingUploads = true;
      const origin = A.isHome ? null : visibleSession();
      await Promise.all(files.map(item => item.promise));
      bridge.waitingUploads = false;
      if ((A.isHome ? null : visibleSession()) !== origin || A.refs !== refs) return;
      for (let i = selected.length - 1; i >= 1; i--) { if (!refs.includes(selected[i])) selected.splice(i, 1); }
      if (selected[0] && !refs.includes(selected[0])) selected.splice(0, 1);
      const failedUpload = selected.find(item => item && item.attachment && (item.error || !item.path));
      if (failedUpload) {
        const detail = failedUpload.error ? uploadErrorDetail(failedUpload.error, "未知错误") : "";
        say(detail ? t("附件上传失败，请移除后重试。{detail}", { detail }) : t("附件上传失败，请移除后重试。"));
        return;
      }
      if (selected.filter(item => item && item.attachment && item.image).length > 8 || selected.filter(item => item && item.attachment && !item.image).length > 8) { say(t("附件过多（每类最多 8 个）。")); return; }
    }
    const withRefs = value => value + (selected.some(item => typeof item === "string") ? "\n" + selected.filter(item => typeof item === "string").map(item => "@" + item).join(" ") : "");
    const clearSelected = () => {
      if (!Array.isArray(refs)) return;
      for (const item of selected) { const index = refs.indexOf(item); if (index >= 0) refs.splice(index, 1); }
      if (A.refs === refs && typeof window.renderReferences === "function") window.renderReferences();
    };

    const messageDraft = draft || (selected.some(item => item && item.attachment) ? "Please review the attached files." : "");
    if (isBusy) {
      if (messageDraft) {
        const sid = syncVisibleSession();
        if (!sid || !isVisibleSession(sid)) return;
        if (promptEl && promptEl.value === originalDraft) setPromptValue(promptEl, "");
        const accepted = await enqueueMessage(sid, withRefs(messageDraft), selected);
        if (accepted) clearSelected();
        if (!accepted && isVisibleSession(sid) && promptEl && !promptEl.value) {
          setPromptValue(promptEl, originalDraft);
          if (typeof window.updateSendControl === "function") window.updateSendControl();
        }
        return;
      }
      await cancelRun();
      return;
    }

    let text = queuedText !== undefined ? String(queuedText) : messageDraft;
    text = text.trim();
    if (!text) return;

    if (text === "/compact" || text === "/压缩") {
      if (promptEl) setPromptValue(promptEl, "");
      await compactSession();
      return;
    }
    if (/^\/goal\s*$/.test(text)) {
      if (promptEl) setPromptValue(promptEl, "");
      try { if (typeof window.openInspector === "function") window.openInspector("goal"); } catch (e) { warn("openInspector", e); }
      return;
    }
    if (/^\/plan\s*$/.test(text)) {
      if (promptEl) {
        setPromptValue(promptEl, "/plan ");
        promptEl.focus();
      }
      return;
    }

    let sid = syncVisibleSession();
    let session = localSession(sid);
    let backgroundCreation = false;
    if (A.isHome === true) {
      if (bridge.creatingSession) return;
      bridge.creatingSession = true;
      try {
        const origin = draftContext();
        const created = await createSession({ title: text.replace(/^\/(plan|goal)\s+/, "").slice(0, 18) });
        if (!created) return;
        session = created;
        sid = created.id;
        backgroundCreation = !sameDraftContext(origin);
        if (!backgroundCreation) {
          bridge.sessionId = sid;
          A.active = sid;
          A.isHome = false;
          if (typeof adoptReferenceDraft === "function") adoptReferenceDraft(sid);
          connectWS(sid);
          notifyActiveSessionChange();
          syncSessionRoute();
        }
      } finally {
        bridge.creatingSession = false;
      }
    } else if (!sid || !session) {
      // 可见会话不存在/未同步时中止，不把消息发往旧 bridge.sessionId。
      say(t("请先选择会话"));
      return;
    }

    const bodyText = withRefs(text);

    if (session.name === t("新建对话")) {
      const name = text.replace(/^\/(plan|goal)\s+/, "").slice(0, 18);
      if (name) {
        session.name = name;
        api("/api/sessions/" + encodeURIComponent(sid), { method: "PATCH", body: { title: name } }).catch(() => {});
      }
    }

    const pendingImages = selected
      .filter(item => item && item.attachment && item.image && item.path)
      .map(item => item.path);
    const pendingReferences = selected
      .filter(item => item && item.attachment && !item.image && item.path)
      .map(item => ({ name: String(item.name || String(item.path).split(/[\\/]/).filter(Boolean).pop() || ""), path: String(item.path) }))
      .filter(item => item.name);
    const msg = { role: "user", text: bodyText, local: true, ts: Date.now(), images: pendingImages };
    if (pendingReferences.length) msg.references = pendingReferences;
    session.messages.push(msg);
    bridge.pendingUsers.push({ sid, text: bodyText, msg: msg });
    if (!backgroundCreation && isVisibleSession(sid)) {
      setBusy(true);
      startClock();
      if (promptEl && queuedText === undefined && promptEl.value === originalDraft) setPromptValue(promptEl, "");
      const suggestions = document.getElementById("suggestions");
      if (suggestions) suggestions.hidden = true;
    }
    renderNow();
    maybeScroll();

    const meta = sessionMeta(sid);
    // 发送请求在途期间若已有终态事件到达，迟到的 202/409 回执不能把 busy 重新点亮。
    const requestTerminalEpoch = meta.terminalEpoch;
    let result;
    try {
      result = await api("/api/sessions/" + encodeURIComponent(sid) + "/messages", { method: "POST", body: messageBody(bodyText, selected) });
    } catch (e) {
      const nowMeta = sessionMeta(sid);
      if (nowMeta.activeRunId) {
        // 请求可能已到达后端：气泡和 pending 都要留着，等 user.message 回来时
        // 按 pending 对账（以前这里先删了 pending，回执一到就认不出来，同一条
        // 用户消息会被再 push 一次）。
        say(t("网络中断，运行仍在继续"));
      } else {
        removePendingByMsg(msg);
        if (!msg.id) dropMessage(session, msg);
        if (isVisibleSession(sid) && promptEl && !promptEl.value && queuedText === undefined) setPromptValue(promptEl, originalDraft);
        if (isVisibleSession(sid)) { setBusy(false); stopClock(); }
        say(t("发送失败：网络错误"));
        renderNow();
      }
      return;
    }

    if (result.status === 202) {
      // WS user.message 可能先于 202 回执到达并把本地气泡对账为正式消息；
      // 已被确认的消息不能在这里删除，否则刷新前都不显示（M21）。
      if (!msg.id) dropMessage(session, msg);
      removePendingByMsg(msg);
      clearSelected();
      refreshQueue(sid);
      if (isVisibleSession(sid) && meta.terminalEpoch === requestTerminalEpoch) setBusy(true);
      say(t("运行中，已加入队列"));
      renderNow();
      return;
    }

    if (!result.ok) {
      dropMessage(session, msg);
      removePendingByMsg(msg);
      if (isVisibleSession(sid) && promptEl && !promptEl.value && queuedText === undefined) setPromptValue(promptEl, originalDraft);
      if (result.status === 409) {
        // 服务端已有运行：保持忙碌态，只提示队列已满
        say(t("队列已满，请等待当前任务完成"));
        if (isVisibleSession(sid) && meta.terminalEpoch === requestTerminalEpoch) setBusy(true);
      } else {
        if (result.status === 404) say(t("会话不存在，请新建对话"));
        else say(t("发送失败：{detail}", { detail: errText(result) }));
        if (isVisibleSession(sid)) { setBusy(false); stopClock(); }
      }
      renderNow();
      return;
    }

    const messageId = result.data && result.data.message_id;
    const rawCommand = result.data && (result.data.command || result.data.command_result);
    const commandResult = rawCommand ? String(rawCommand).replace(/^\//, "") : "";
    if (messageId) {
      const existing = session.messages.find(item => item !== msg && item.id === messageId);
      if (existing) {
        dropMessage(session, msg);
      } else if (commandResult) {
        // 本地斜杠命令会同步返回可见的系统回执；HTTP 先到时用回执替换乐观气泡，
        // 后续同 message_id 的 WS user.message 会被 msgIds 去重，副作用在本地补一次。
        dropMessage(session, msg);
        const receipt = {
          role: "user",
          text: String(result.data.text == null ? "" : result.data.text),
          images: [],
          id: messageId,
          seq: result.data.event_seq,
          ts: Date.now(),
          synthetic: true,
          commandResult,
        };
        session.messages.push(receipt);
        meta.msgIds.set(messageId, receipt);
        applyCommandResultSideEffects(receipt, isVisibleSession(sid));
      } else {
        msg.id = messageId;
        meta.msgIds.set(messageId, msg);
      }
    }
    removePendingByMsg(msg);
    clearSelected();
    // 200 时不覆盖 busy：极快的运行可能已经通过 WS 结束，避免把状态又设回忙碌
    renderNow();
  }

  async function enqueueMessage(sid, text, selected = []) {
    // 忙碌时追加消息（POST 入队）同样走 Key 预检，避免绕过引导。
    if (blockSendForMissingProviderKey()) return false;
    let result;
    try {
      result = await api("/api/sessions/" + encodeURIComponent(sid) + "/messages", { method: "POST", body: messageBody(text, selected) });
    } catch (e) {
      say(t("网络错误，发送状态未知，请先检查队列"));
      refreshQueue(sid);
      return false;
    }
    if (result.status === 202) {
      bridge.pendingImages.length = 0;
      refreshQueue(sid);
      say(t("已加入队列"));
      return true;
    }
    if (result.ok) {
      bridge.pendingImages.length = 0;
      say(t("已发送"));
      return true;
    }
    if (result.status === 409) say(t("队列已满，请等待当前任务完成"));
    else say(t("发送失败：{detail}", { detail: errText(result) }));
    return false;
  }

  function beginCompactionMarker(sid, data, event) {
    const session = localSession(sid);
    if (!session) return null;
    if (!Array.isArray(session.messages)) session.messages = [];
    const eventId = String((data && data.event_id) || (event && event.id) || "");
    let marker = null;
    if (eventId) {
      marker = session.messages.find(item => item && item.compaction && item.compactionEventId === eventId) || null;
    }
    if (!marker) marker = session.messages.find(item => item && item.compaction === "running") || null;
    if (!marker) {
      marker = {
        role: "user",
        synthetic: true,
        compaction: "running",
        compactionEventId: eventId,
        ts: (event && event.created_at) || Date.now(),
        text: t("正在压缩上下文"),
      };
      session.messages.push(marker);
    } else {
      marker.compaction = "running";
      if (eventId) marker.compactionEventId = eventId;
      marker.text = t("正在压缩上下文");
      if (event && event.created_at) marker.ts = event.created_at;
    }
    if (data && typeof data.manual === "boolean") marker.compactionManual = data.manual;
    return marker;
  }

  function finishCompactionMarker(sid, data, event) {
    const session = localSession(sid);
    if (!session) return null;
    if (!Array.isArray(session.messages)) session.messages = [];
    const eventId = String((event && event.id) || (data && data.event_id) || "");
    const refinedFrom = String((data && data.refined_from) || "");
    let marker = null;
    if (refinedFrom) {
      marker = session.messages.find(item =>
        item && item.compaction &&
        (item.compactionEventId === refinedFrom || item.compactionRefinedFrom === refinedFrom)
      ) || null;
    }
    if (!marker && eventId) {
      marker = session.messages.find(item => item && item.compaction && item.compactionEventId === eventId) || null;
    }
    if (!marker) marker = session.messages.find(item => item && item.compaction === "running") || null;
    if (!marker) {
      marker = {
        role: "user",
        synthetic: true,
        compaction: "done",
        compactionEventId: eventId,
        compactionRefinedFrom: refinedFrom,
        ts: (event && event.created_at) || Date.now(),
        text: t("已压缩上下文"),
      };
      session.messages.push(marker);
    } else {
      marker.compaction = "done";
      marker.compactionEventId = eventId || marker.compactionEventId || "";
      marker.compactionRefinedFrom = refinedFrom;
      marker.text = t("已压缩上下文");
      if (event && event.created_at) marker.ts = event.created_at;
    }
    return marker;
  }

  function clearCompactionRunning(sid, eventId) {
    const session = localSession(sid);
    if (!session || !Array.isArray(session.messages)) return;
    const wanted = String(eventId || "");
    for (let index = session.messages.length - 1; index >= 0; index -= 1) {
      const item = session.messages[index];
      if (!item || item.compaction !== "running") continue;
      if (wanted && item.compactionEventId && item.compactionEventId !== wanted) continue;
      session.messages.splice(index, 1);
    }
  }

  async function compactSession() {
    const sid = syncVisibleSession();
    if (!sid) {
      say(t("请先选择会话"));
      return;
    }
    const chosen = resolveModel();
    const query = chosen ? "?model=" + encodeURIComponent(chosen) : "";
    beginCompactionMarker(sid, null, null);
    if (isVisibleSession(sid)) scheduleRender(0);
    let result;
    try {
      result = await api("/api/sessions/" + encodeURIComponent(sid) + "/compact" + query, { method: "POST" });
    } catch (e) {
      clearCompactionRunning(sid);
      if (isVisibleSession(sid)) scheduleRender(0);
      say(t("压缩失败：网络错误"));
      return;
    }
    if (!result.ok) {
      clearCompactionRunning(sid);
      if (isVisibleSession(sid)) scheduleRender(0);
      say(t("压缩失败：{detail}", { detail: errText(result) }));
      return;
    }
    const data = result.data || {};
    const after = Number(data.after_tokens) || 0;
    const session = localSession(sid);
    if (session) session.contextTokens = after;
    if (isVisibleSession(sid)) A.contextTokens = after;
    if (data.triggered) {
      finishCompactionMarker(sid, data, null);
    } else {
      clearCompactionRunning(sid);
      say(t("当前上下文未达到压缩阈值"));
    }
    if (isVisibleSession(sid)) {
      renderStripSafe();
      scheduleRender(0);
    }
  }

  async function cancelRun() {
    const sid = bridge.sessionId;
    const meta = sessionMeta(sid || "");
    const runId = meta.activeRunId;
    if (!runId) {
      say(t("当前没有正在运行的任务"));
      setBusy(false);
      renderNow();
      return;
    }
    let result;
    try {
      result = await api("/api/runs/" + encodeURIComponent(runId) + "/cancel", { method: "POST" });
    } catch (e) {
      say(t("停止失败：网络错误"));
      return;
    }
    const finishEnded = () => {
      // 取消回执确认 run 已终态（或已不存在）时，终态事件可能丢失/迟到；
      // 以接口回执收尾，避免页面永久停在停止键。若期间已有新 run 开始则不能清。
      if (meta.activeRunId !== runId) return;
      meta.activeRunId = null;
      meta.activeRunStartedAt = null;
      meta.activeRunMessage = null;
      meta.terminalEpoch += 1;
      finishAllThinking();
      finalizeStreams(sid);
      if (isVisibleSession(sid)) {
        setBusy(false);
        stopClock();
        A.activeRunMessage = null;
        renderNow();
        refreshQueue(sid);
      }
    };
    if (result.ok) {
      const payload = result.data || {};
      const run = payload.run && typeof payload.run === "object" ? payload.run : null;
      const status = String((run && run.status) || "");
      if (payload.cancelled === false && ["completed", "failed", "cancelled", "interrupted"].includes(status)) {
        finishEnded();
        say(t("运行已结束"));
      } else {
        say(t("已请求停止运行"));
      }
    } else if (result.status === 404) {
      say(t("运行已结束"));
      finishEnded();
    } else say(t("停止失败：{detail}", { detail: errText(result) }));
  }

  function removePendingByMsg(msg) {
    const index = bridge.pendingUsers.findIndex(item => item.msg === msg);
    if (index >= 0) bridge.pendingUsers.splice(index, 1);
  }

  const FILE_REFERENCE_PREFIX = "[File reference] ";

  // 后端把非图片附件以 `\n[File reference] + JSON` 追加到消息正文；界面只展示
  // 用户输入与文件名胶囊，不把原始 JSON/绝对路径当成消息气泡文字。
  function parseMessageReferences(raw) {
    const source = String(raw == null ? "" : raw);
    if (source.indexOf(FILE_REFERENCE_PREFIX) < 0) return { text: source, references: [] };
    const kept = [];
    const references = [];
    for (const line of source.split(/\r?\n/)) {
      if (line.startsWith(FILE_REFERENCE_PREFIX)) {
        try {
          const item = JSON.parse(line.slice(FILE_REFERENCE_PREFIX.length));
          if (item && typeof item.name === "string" && item.name && typeof item.path === "string" && item.path) {
            references.push({ name: item.name, path: item.path });
            continue;
          }
        } catch (_) { /* 不是合法引用行，按普通文本保留 */ }
      }
      kept.push(line);
    }
    if (!references.length) return { text: source, references: [] };
    return { text: kept.join("\n").replace(/[\r\n]+$/, ""), references };
  }

  function applyCommandResultSideEffects(message, active) {
    if (!message || !active) return;
    if (message.commandResult === "model") {
      const target = modelFromCommandText(String(message.text || ""));
      if (target) applyRunModel(target, "");
    } else if (message.commandResult === "context") {
      // /context 回执到达后直接打开右栏统计 tab；已在统计页时补一次刷新。
      const hadStats = Boolean(document.querySelector(".session-stats-card"));
      try { if (typeof window.openInspector === "function") window.openInspector("stats"); }
      catch (e) { warn("openInspector(stats)", e); }
      try { if (hadStats && typeof window.refreshSessionStats === "function") window.refreshSessionStats(); }
      catch (e) { warn("refreshSessionStats", e); }
    }
  }

  function dropMessage(session, msg) {
    if (!session || !Array.isArray(session.messages)) return;
    const index = session.messages.indexOf(msg);
    if (index >= 0) session.messages.splice(index, 1);
  }

  /* ------------------------------------------------------------------ *
   * 工具步骤与文件
   * ------------------------------------------------------------------ */

  function toolKind(name) {
    if (name === "write_file" || name === "edit_file") return "modify";
    if (name === "shell" || name === "shell_start" || name === "shell_read" || name === "shell_stop") return "shell";
    if (name === "read_file" || name === "list_dir" || name === "glob" || name === "grep" || name === "read_skill" || name === "read_history" ||
      name === "search_history" || name === "web_fetch" || name === "web_search") return "read";
    return "tool";
  }

  function argsObject(args) {
    if (args && typeof args === "object") return args;
    if (typeof args === "string" && args) {
      try { return JSON.parse(args); } catch (_) { return {}; }
    }
    return {};
  }

  function fileFromArgs(args) {
    const data = argsObject(args);
    const path = data.path || data.file || data.filename;
    return path ? String(path) : "";
  }

  function toolLabel(name, args) {
    const data = argsObject(args);
    const path = fileFromArgs(args);
    const command = data.command ? String(data.command).slice(0, 80) : "";
    switch (name) {
      case "read_file": return t("读取 {path}", { path: path || t("文件") });
      case "write_file": return t("写入 {path}", { path: path || t("文件") });
      case "edit_file": return t("修改 {path}", { path: path || t("文件") });
      case "list_dir": return t("浏览 {path}", { path: path || t("目录") });
      case "grep": return t("搜索文本 {pattern}", { pattern: data.pattern ? String(data.pattern).slice(0, 80) : "" });
      case "glob": return t("查找文件 {pattern}", { pattern: data.pattern ? String(data.pattern).slice(0, 80) : "" });
      case "shell": return "Shell · " + (command || t("命令"));
      case "shell_start": return t("后台 Shell · {command}", { command: command || t("命令") });
      case "shell_read": return t("读取 Shell 输出");
      case "shell_stop": return t("停止 Shell");
      case "update_plan": return t("更新计划");
      case "ask_user": return t("询问用户");
      case "spawn_agent": return t("启动子代理 {name}", { name: data.name ? String(data.name) : "" });
      case "send_agent_message": return t("发消息给子代理");
      case "broadcast_agent_message": return t("广播给子代理");
      case "kill_agent": return t("停止子代理");
      case "list_agents": return t("查看子代理");
      case "set_goal": return t("设定目标");
      case "edit_goal": return t("修改目标");
      case "complete_goal": return t("完成目标");
      case "block_goal": return t("阻塞目标");
      case "web_search": return t("搜索 {query}", { query: data.query ? String(data.query).slice(0, 60) : "" });
      case "web_fetch": return t("读取网页 {url}", { url: data.url ? String(data.url).slice(0, 60) : "" });
      case "read_skill": return t("读取 Skill {name}", { name: data.name ? String(data.name) : "" });
      default: return name + (path ? " · " + path : "");
    }
  }

  function upsertCallStep(meta, message, call, seq, afterText) {
    if (!call) return null;
    const callId = call.id || call.tool_call_id || ("call-" + Math.random().toString(36).slice(2, 9));
    const fn = call.function || {};
    const name = fn.name || call.name || "tool";
    const args = fn.arguments !== undefined ? fn.arguments : call.arguments;

    let record = meta.stepIndex.get(callId);
    if (!record) {
      if (!Array.isArray(message.tools)) message.tools = [];
      const step = {
        type: "tool",
        id: "step-" + callId,
        callId: callId,
        kind: toolKind(name),
        label: toolLabel(name, args),
        status: "running",
        // 该工具调用出现在本消息正文之前(false)还是之后(true)。过程分段以此为准：
        // 模型一开始说话，之前的思考/工具过程即结束，之后的新步骤另起过程段。
        afterText: typeof afterText === "boolean" ? afterText : Boolean(message && message.text)
      };
      const file = (name === "grep" || name === "glob") ? "" : fileFromArgs(args);
      if (file) step.file = file;
      const data = argsObject(args);
      if (typeof data.command === "string" && data.command) step.command = data.command;
      if (typeof call.run_id === "string" && call.run_id) step.runId = call.run_id;
      // 记住 tool.call 的 seq：重开会话后要回到这个位置找 tool.result，
      // 不能从「当前尾巴」往后找（见 app.js fetchShellOutput）。
      if (typeof seq === "number") step.eventSeq = seq;
      message.tools.push(step);
      record = { msg: message, step: step };
      meta.stepIndex.set(callId, record);
    } else {
      record.msg = message;
      const step = record.step;
      step.kind = toolKind(name);
      step.label = toolLabel(name, args);
      const file = (name === "grep" || name === "glob") ? "" : fileFromArgs(args);
      if (file) step.file = file;
      const data = argsObject(args);
      if (typeof data.command === "string" && data.command) step.command = data.command;
      if (typeof call.run_id === "string" && call.run_id) step.runId = call.run_id;
      if (typeof afterText === "boolean") step.afterText = afterText;
      if (typeof seq === "number") step.eventSeq = seq;
      step.status = "running";
    }
    return record;
  }

  function ensureAssistant(session, meta) {
    let message = meta.lastAssistant;
    if (message && Array.isArray(session.messages) && session.messages.indexOf(message) >= 0) return message;
    message = { role: "assistant", text: "", tools: [] };
    if (!Array.isArray(session.messages)) session.messages = [];
    session.messages.push(message);
    meta.lastAssistant = message;
    return message;
  }

  /* 子代理卡片：找当前父回合的 assistant 消息（挂 msg.agents 的落点）。
   * 优先 meta.lastAssistant / A.activeRunMessage，都没有则回退到
   * 会话最后一条 assistant 消息；找不到返回 null（只记 session.agents）。 */
  function parentRunMessage(session, meta) {
    if (!session || !Array.isArray(session.messages)) return null;
    const preferred = meta.lastAssistant;
    if (preferred && session.messages.indexOf(preferred) >= 0) return preferred;
    const active = A.activeRunMessage;
    if (active && session.messages.indexOf(active) >= 0) return active;
    for (let i = session.messages.length - 1; i >= 0; i--) {
      const item = session.messages[i];
      if (item && item.role === "assistant") return item;
    }
    return null;
  }

  /* 该 agent_id 是否已挂到本会话任意消息上（避免跨回合重复挂卡）。 */
  function attachedAgentEntry(session, agentId) {
    if (!session || !Array.isArray(session.messages) || !agentId) return null;
    for (const msg of session.messages) {
      if (msg && Array.isArray(msg.agents)) {
        const hit = msg.agents.find(item => item && item.agent_id === agentId);
        if (hit) return hit;
      }
    }
    return null;
  }

  /* 思考状态：原型里的“思考中 N 秒”。只展示耗时，不展示隐藏 CoT。 */
  function startThinking(message, messageId, step) {
    if (!message) return;
    if (!Array.isArray(message.tools)) message.tools = [];
    const id = "think-" + messageId + "-" + (step == null ? 0 : step);
    if (message.tools.some(item => item && item.id === id)) return;
    const thought = { type: "thinking", id: id, seconds: 1, active: true, startedAt: Date.now(), afterText: Boolean(message && message.text) };
    message.tools.push(thought);
    bridge.thinkingSteps.add(thought);
    startThinkingTicker();
  }

  function finishThinking(message) {
    if (!message || !Array.isArray(message.tools)) return false;
    let changed = false;
    const now = Date.now();
    message.tools.forEach(item => {
      if (item && item.type === "thinking" && item.active) {
        item.active = false;
        item.seconds = Math.max(1, Math.round((now - (item.startedAt || now)) / 1000));
        bridge.thinkingSteps.delete(item);
        changed = true;
      }
    });
    return changed;
  }

  function finishAllThinking() {
    const now = Date.now();
    bridge.thinkingSteps.forEach(item => {
      if (!item || !item.active) return;
      item.seconds = Math.max(1, Math.round((now - (item.startedAt || now)) / 1000));
      item.active = false;
    });
    if (A.activeRunMessage) finishThinking(A.activeRunMessage);
    bridge.thinkingSteps.clear();
  }

  function startThinkingTicker() {
    if (bridge.thinkingTimer) return;
    bridge.thinkingTimer = setInterval(() => {
      if (!bridge.thinkingSteps.size) {
        clearInterval(bridge.thinkingTimer);
        bridge.thinkingTimer = null;
        return;
      }
      const now = Date.now();
      bridge.thinkingSteps.forEach(item => {
        item.seconds = Math.max(1, Math.round((now - item.startedAt) / 1000));
      });
      document.querySelectorAll(".thinking-seconds").forEach(el => {
        const step = [...bridge.thinkingSteps].find(item => item.id === el.dataset.step);
        if (step) el.textContent = String(step.seconds);
      });
    }, 1000);
  }

  function linesFromPatch(patch) {
    if (typeof patch !== "string" || !patch) return [];
    const lines = [];
    const parts = patch.split("\n");
    for (const line of parts) {
      if (!line) continue;
      if (line.startsWith("---") || line.startsWith("+++") || line.startsWith("@@") ||
        line.startsWith("diff ") || line.startsWith("index ")) continue;
      if (line.startsWith("+") || line.startsWith("-") || line.startsWith(" ")) lines.push(line);
      if (lines.length >= 400) break;
    }
    return lines;
  }

  function describeArgs(args) {
    if (args && typeof args === "object") {
      const parts = [];
      if (args.path) parts.push(t("路径：{v}", { v: args.path }));
      if (args.command) parts.push(t("命令：{v}", { v: String(args.command).slice(0, 160) }));
      if (args.query) parts.push(t("查询：{v}", { v: String(args.query).slice(0, 120) }));
      if (args.url) parts.push(t("URL：{v}", { v: String(args.url).slice(0, 160) }));
      if (args.content) parts.push(t("内容：{v}", { v: String(args.content).slice(0, 120) }));
      if (!parts.length) {
        try {
          const text = JSON.stringify(args);
          if (text && text !== "{}") parts.push(text.slice(0, 200));
        } catch (_) { /* noop */ }
      }
      return parts.join("\n") || t("（无参数）");
    }
    return String(args || "").slice(0, 200) || t("（无参数）");
  }

  function paintStream(message) {
    bridge.paintMessage = message;
    if (bridge.paintTimer) return;
    bridge.paintTimer = setTimeout(() => {
      bridge.paintTimer = null;
      const latest = bridge.paintMessage;
      bridge.paintMessage = null;
      paintStreamNow(latest);
    }, 70);
  }

  function paintStreamNow(message) {
    try {
      if (!message || !isVisibleSession(bridge.sessionId)) return;
      const session = localSession(bridge.sessionId);
      if (!session) return;
      const index = session.messages.indexOf(message);
      if (index < 0) return;
      // 一条 turn 的 DOM id 是「首个 assistant 的下标」，第 2 条起 index 对不上，
      // 旧写法会退化成每次 delta 全量重渲（长任务时代码区闪烁）。按 message id 找节点。
      const messageId = message.id || ("msg" + index);
      let answer = document.querySelector('[data-msg-id="' + messageId + '"]');
      if (!answer) {
        const turn = document.getElementById("msg" + index);
        answer = turn && turn.querySelector(".answer");
      }
      if (answer) {
        if (typeof window.zdUpdateAnswerElement === "function") window.zdUpdateAnswerElement(answer, message.text);
        else if (typeof window.answerInnerHTML === "function") answer.innerHTML = window.answerInnerHTML(message.text);
        else answer.textContent = message.text;
        // 光标动画已移除，答案只按块增量更新。
        if (message.streaming) answer.setAttribute("data-stream-answer", "true");
        else answer.removeAttribute("data-stream-answer");
      } else {
        scheduleRender(60);
      }
    } catch (e) {
      warn("paint stream", e);
      scheduleRender(80);
    }
  }

  function scheduleRunFinished(sid) {
    const meta = sessionMeta(sid);
    clearTimeout(meta.finishTimer);
    meta.finishTimer = setTimeout(() => {
      meta.finishTimer = null;
      if (!isVisibleSession(sid)) return;
      renderNow();
      maybeScroll();
      refreshQueue(sid);
    }, 320);
  }

  function markLastTurnFinished(sid, status, data) {
    try {
      const session = localSession(sid);
      const messages = session && Array.isArray(session.messages) ? session.messages : null;
      if (!messages || !messages.length) return;
      const duration = Number(data && data.duration_ms);
      let target = null;
      const messageId = data && data.message_id;
      if (messageId) target = messages.find(item => item && (item.id === messageId || item.message_id === messageId)) || null;
      if (!target) {
        for (let i = messages.length - 1; i >= 0; i -= 1) {
          if (messages[i] && messages[i].role === 'assistant') { target = messages[i]; break; }
        }
      }
      if (!target) return;
      target.runStatus = status;
      if (Number.isFinite(duration) && duration >= 0) target.runDurationMs = duration;
    } catch (e) { warn("markLastTurnFinished", e); }
  }

  function finalizeStreams(sid) {
    const meta = sessionMeta(sid);
    meta.stream.forEach(entry => {
      if (entry && entry.msg) entry.msg.streaming = false;
    });
    meta.stream.clear();
    const session = localSession(sid);
    if (session && Array.isArray(session.messages)) {
      session.messages.forEach(item => { if (item && item.streaming) item.streaming = false; });
    }
  }

  /* ------------------------------------------------------------------ *
   * 事件处理
   * ------------------------------------------------------------------ */

  function handleEvent(sid, event) {
    const type = event.type;
    const data = event.data || {};
    const meta = sessionMeta(sid);
    // 处理失败要把 lastSeq 退回去，否则这个事件永久丢失（重连也不会再补）。
    const prevSeq = meta.lastSeq;
    try {
      if (event.seq !== undefined && event.seq !== null) {
        if (typeof event.seq === "number") {
          if (event.seq <= meta.lastSeq) return;
          meta.lastSeq = event.seq;
        }
      }
      // transient 不带 seq（如 assistant.delta / run.status）。服务端用 anchor_seq
      // 标出发布时已落库的最大序号；重连回放时，回放期间排队的旧 transient 可能
      // 在 run.completed 之后才补发，若落后于已处理序号就丢弃，避免重新点亮 busy/streaming。
      if (event.transient && typeof event.anchor_seq === "number" && event.anchor_seq < meta.lastSeq) return;
      // 只有 WS 会话与当前可见会话一致时才更新界面，避免切换窗口内应用到错误界面（H19）。
      const isCurrent = sid === bridge.sessionId && sid === visibleSession();
      try {
        if (typeof window.xiaolanHostEvent === "function") {
          window.xiaolanHostEvent(sid, event, { replaying: !!bridge.replaying });
        }
      } catch (_) { /* 桌宠同步失败不影响主界面 */ }

      switch (type) {
        case "session.created": {
          const session = localSession(sid);
          if (session && typeof data.title === "string" && data.title) session.name = data.title;
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "user.message": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id;
          const rawText = String(data.text == null ? "" : data.text);
          const parsed = parseMessageReferences(rawText);
          const text = parsed.text;
          if (messageId && meta.msgIds.has(messageId)) return;

          let pending = null;
          if (!data.synthetic && messageId) {
            pending = bridge.pendingUsers.find(item => item.sid === sid && item.text === text && !item.messageId) || null;
          }
          if (pending) {
            pending.messageId = messageId;
            pending.msg.id = messageId;
            pending.msg.seq = event.seq;
            pending.msg.text = text;
            if (parsed.references.length) pending.msg.references = parsed.references;
            if (Array.isArray(data.images) && data.images.length) pending.msg.images = data.images.slice();
            meta.msgIds.set(messageId, pending.msg);
            removePendingByMsg(pending.msg);
            scheduleQueueRefresh(sid);
            if (isCurrent) scheduleRender(30);
            return;
          }

          const message = {
            role: "user",
            text: text,
            images: Array.isArray(data.images) ? data.images.slice() : [],
            id: messageId || undefined,
            seq: event.seq,
            // 事件信封带 created_at；本地刚发出时已有 ts，回放时用它显示同一套时间戳。
            ts: data.created_at || event.created_at || Date.now(),
            synthetic: Boolean(data.synthetic || data.command_result),
            injection: Boolean(data.injection),
            goalContinuation: Boolean(data.goal_continuation),
            // 斜杠命令回执（/model、/context）：渲染层据此显示系统提示行，
            // 而不是用户气泡；它也不会进入模型历史。
            commandResult: data.command_result ? String(data.command_result) : ""
          };
          if (parsed.references.length) message.references = parsed.references;
          session.messages.push(message);
          if (messageId) meta.msgIds.set(messageId, message);
          if (!data.synthetic && !message.commandResult) scheduleQueueRefresh(sid);
          if (isCurrent) scheduleRender(30);
          applyCommandResultSideEffects(message, isCurrent);
          break;
        }

        case "run.started": {
          meta.activeRunId = data.run_id || null;
          const startedRaw = data.started_at != null ? data.started_at
            : (event.created_at != null ? event.created_at : data.created_at);
          const startedAt = typeof startedRaw === "number" ? startedRaw : Date.parse(String(startedRaw || ""));
          meta.activeRunStartedAt = Number.isFinite(startedAt) ? startedAt : Date.now();
          meta.activeRunMessage = null;
          // /model 切换在 run.started 里回传实际采用的模型；普通运行同步一次也无副作用。
          if (isCurrent && data.model) applyRunModel(data.model, data.effort);
          if (isCurrent) {
            // M16：把 run_id 交给 app.js；由 app.js 按 runId/消息隔离，不再全局清空
            // traceOpenChoice/cotOpenChoice。
            if (typeof window.zdConversationRunStarted === "function") window.zdConversationRunStarted(data.run_id || "");
            setBusy(true);
            startClock();
            scheduleRender(20);
          }
          break;
        }

        case "run.status": {
          if (data.status !== "running") break;
          const session = localSession(sid);
          if (!session) break;
          const messageId = data.message_id || ("run:" + (data.run_id || ""));
          let message = meta.msgIds.get(messageId) || null;
          if (!message) {
            message = { role: "assistant", text: "", tools: [], id: messageId, streaming: true, seq: event.seq };
            session.messages.push(message);
          }
          if (!Array.isArray(message.tools)) message.tools = [];
          message.streaming = true;
          meta.msgIds.set(messageId, message);
          meta.lastAssistant = message;
          if (meta.lastThinkingMessage && meta.lastThinkingMessage !== message) finishThinking(meta.lastThinkingMessage);
          meta.lastThinkingMessage = message;
          startThinking(message, messageId, data.step);
          meta.activeRunMessage = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            scheduleRender(20);
          }
          break;
        }

        case "assistant.reasoning.delta": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id || ("run:" + (data.run_id || ""));
          let message = meta.msgIds.get(messageId) || null;
          if (!message) {
            message = { role: "assistant", text: "", tools: [], id: messageId, streaming: true, seq: event.seq };
            session.messages.push(message);
            meta.msgIds.set(messageId, message);
          }
          if (!Array.isArray(message.tools)) message.tools = [];
          startThinking(message, messageId, data.step);
          const stepId = "think-" + messageId + "-" + (data.step == null ? 0 : data.step);
          const step = message.tools.find(item => item && item.id === stepId);
          if (step) {
            // run.status 会先建一个空思考步骤；若正文先到、推理内容后到，需要把
            // 这个思考步骤移到正文之后，才能和刷新后按 assistant.message 回放一致。
            if (!step.reasoning && message.text) step.afterText = true;
            step.reasoning = (step.reasoning || "") + String(data.text == null ? "" : data.text);
          }
          meta.lastAssistant = message;
          meta.lastThinkingMessage = message;
          meta.activeRunMessage = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            // 已展开：原位追加；用户/自动收起：只更新内存，不做渲染。
            // 首次展开但节点还没建立时只请求一次渲染，避免每个 delta 都排一次。
            const expanded = typeof window.zdReasoningExpanded === "function"
              ? window.zdReasoningExpanded(stepId)
              : true;
            const node = [...document.querySelectorAll("[data-reasoning-step]")]
              .find(el => el.dataset.reasoningStep === stepId);
            if (node && step && expanded) {
              node.textContent = step.reasoning;
              node.scrollTop = node.scrollHeight;
              node.scrollLeft = 0;
            } else if (step && expanded && !meta.reasoningPrompted.has(stepId)) {
              meta.reasoningPrompted.add(stepId);
              scheduleRender(60);
            }
          }
          break;
        }

        case "assistant.delta": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id || ("run:" + (data.run_id || ""));
          let entry = meta.stream.get(messageId);
          let message = entry && entry.msg;
          if (!message) {
            message = meta.msgIds.get(messageId) || null;
            if (!message) {
              message = { role: "assistant", text: "", tools: [], id: messageId, seq: event.seq, streaming: true };
              session.messages.push(message);
            }
            meta.msgIds.set(messageId, message);
            entry = { msg: message };
            meta.stream.set(messageId, entry);
          }
          if (!Array.isArray(message.tools)) message.tools = [];
          message.streaming = true;
          const thinkingEnded = finishThinking(meta.lastThinkingMessage || message);
          message.text = (message.text || "") + String(data.text == null ? "" : data.text);
          if (data.model) message.model = data.model;
          meta.lastAssistant = message;
          meta.activeRunMessage = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            if (!A.runStartedAt) startClock();
            setBusy(true);
            paintStream(message);
            // 文本开始输出时思考块应收起；只在这一个状态切换时重绘，
            // 后续每个 delta 仍走 paintStream 原地更新，不闪。
            if (thinkingEnded) scheduleRender(60);
          }
          break;
        }

        case "assistant.message": {
          const session = localSession(sid);
          if (!session) return;
          const messageId = data.message_id || ("evt-" + event.seq);
          let message = meta.msgIds.get(messageId) || null;
          if (!message) {
            message = { role: "assistant", text: "", tools: [], id: messageId, seq: event.seq };
            session.messages.push(message);
          }
          if (typeof data.text === "string") message.text = data.text;
          message.streaming = false;
          finishThinking(message);
          if (data.thinking_ms != null && Number.isFinite(Number(data.thinking_ms)) && Number(data.thinking_ms) > 0) {
            message.thinkingMs = Number(data.thinking_ms);
          }
          if (data.model) message.model = data.model;
          if (data.usage) message.usage = data.usage;
          if (typeof data.reasoning === "string" && data.reasoning) {
            // 历史回放/刷新时没有 reasoning.delta，assistant.message 里的完整
            // reasoning 是唯一来源。此前只在思考步骤已存在时才挂正文，刷新后步骤
            // 不存在，导致「思考」永远无法展开；这里按需重建思考步骤（ZCode 的
            // ReasoningRow 也是从行数据直接渲染，不依赖实时 delta）。
            const stepId = "think-" + messageId + "-" + (data.step == null ? 0 : data.step);
            if (!Array.isArray(message.tools)) message.tools = [];
            let thought = message.tools.find(item => item && item.id === stepId);
            if (!thought) {
              thought = { type: "thinking", id: stepId, seconds: null, active: false };
              // 历史回放时思考只存在于 assistant.message；顺序以运行时记录的
              // 「推理是否晚于正文」为准，旧数据缺少该字段时保持思考在前。
              thought.afterText = Boolean(data.reasoning_after_text);
              message.tools.push(thought);
            } else if (typeof data.reasoning_after_text === "boolean") {
              thought.afterText = data.reasoning_after_text;
            }
            thought.reasoning = thought.reasoning || data.reasoning;
            if (data.thinking_ms != null && Number.isFinite(Number(data.thinking_ms)) && Number(data.thinking_ms) > 0) {
              thought.seconds = Math.max(1, Math.round(Number(data.thinking_ms) / 1000));
            }
            message.reasoning = data.reasoning;
          }
          if (Number.isFinite(Number(data.reasoning_tokens))) {
            message.reasoning_tokens = Number(data.reasoning_tokens);
          }
          // finish_reason：length/内容过滤时前端要明确告诉用户被截断，而不是当作正常完成。
          if (data.finish_reason) message.finishReason = String(data.finish_reason);
          if (!Array.isArray(message.tools)) message.tools = [];
          meta.stream.delete(messageId);
          if (Array.isArray(data.tool_calls)) {
            data.tool_calls.forEach((call, index) => {
              const afterText = Array.isArray(data.tool_calls_after_text) &&
                typeof data.tool_calls_after_text[index] === "boolean"
                ? data.tool_calls_after_text[index]
                : undefined;
              upsertCallStep(meta, message, call, undefined, afterText);
            });
          }
          meta.msgIds.set(messageId, message);
          meta.lastAssistant = message;
          meta.activeRunMessage = message;
          if (isCurrent) {
            A.activeRunMessage = message;
            if (typeof window.zdUpdateAnswerContent === "function") window.zdUpdateAnswerContent(message);
            scheduleRender(20);
          }
          break;
        }

        case "tool.call": {
          const session = localSession(sid);
          if (!session) return;
          const message = ensureAssistant(session, meta);
          meta.activeRunMessage = message;
          finishThinking(message);
          upsertCallStep(meta, message, data, event.seq);
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "tool.result": {
          const record = meta.stepIndex.get(data.tool_call_id);
          if (!record) break;
          record.step.status = data.is_error ? "stopped" : "done";
          if (typeof data.duration_ms === "number") record.step.durationMs = data.duration_ms;
          if (typeof data.content === "string" && data.content) {
            const cap = 20000;
            record.step.output = data.content.length > cap
              ? data.content.slice(0, cap) + "\n…[已截断]"
              : data.content;
          }
          // 重开会话时恢复「已转入后台」状态：事件里带的是有界标记，不是输出。
          // 有了它，展开卡片才会按 eventSeq 回查 shell.completed 取全文。
          const bg = data.background;
          if (bg && typeof bg === "object" && bg.status === "backgrounded") {
            record.step.background = {
              status: "done",
              shellId: String(bg.shell_id || "")
            };
          }
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "deliverables.presented": {
          // 交付物挂在 present_files 那次工具调用上：重开会话时事件顺序仍是
          // tool.call → tool.result → deliverables.presented，stepIndex 已经建好。
          const items = Array.isArray(data.items) ? data.items : [];
          if (!items.length) break;
          const record = data.tool_call_id ? meta.stepIndex.get(data.tool_call_id) : null;
          if (record) record.step.deliverables = items;
          const session = localSession(sid);
          if (session) session.deliverables = items;
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "file.changed": {
          const path = data.path || data.absolute_path;
          if (!path) break;
          const hasPatch = typeof data.patch === "string";
          const diffPatch = hasPatch ? data.patch : "";
          const diffLines = Array.isArray(data.lines) ? data.lines.slice() : linesFromPatch(diffPatch);
          const makeDiff = () => {
            const diff = {
              path: data.absolute_path || path,
              plus: Number(data.plus) || 0,
              minus: Number(data.minus) || 0,
              lines: diffLines
            };
            if (hasPatch) diff.patch = diffPatch;
            return diff;
          };
          const files = A.files;
          if (files && typeof files === "object") {
            const entry = {
              path: data.absolute_path || path,
              plus: Number(data.plus) || 0,
              minus: Number(data.minus) || 0,
              lines: diffLines
            };
            if (hasPatch) entry.patch = diffPatch;
            files[path] = entry;
          }
          const record = data.tool_call_id ? meta.stepIndex.get(data.tool_call_id) : null;
          if (record) {
            record.step.kind = "modify";
            record.step.label = t("修改 {path}", { path: path });
            record.step.file = path;
            // isFileChange 需要 step.diff；右栏文件列表/上下文条 chip/轨迹统计全靠它
            // H18：一并写入完整 lines/patch，app.js 内联/右栏差异才有内容可渲染。
            record.step.diff = makeDiff();
          } else {
            const session = localSession(sid);
            if (session) {
              const message = ensureAssistant(session, meta);
              if (!Array.isArray(message.tools)) message.tools = [];
              const exists = message.tools.some(item => item && item.type === "tool" && item.kind === "modify" && item.file === path);
              if (!exists) {
                message.tools.push({
                  type: "tool",
                  id: "file-" + path,
                  kind: "modify",
                  label: t("修改 {path}", { path: path }),
                  file: path,
                  status: "done",
                  afterText: Boolean(message.text),
                  diff: makeDiff()
                });
              }
            }
          }
          if (isCurrent) scheduleRender(20);
          break;
        }

        case "context.updated": {
          const used = Number(data.used_tokens) || 0;
          if (isCurrent) A.contextTokens = used;
          const session = localSession(sid);
          if (session) {
            session.contextTokens = used;
            // 完整上下文详情（used_tokens/context_limit/percent/threshold/cache_hit_rate/
            // tokens_per_second/reasoning_tokens/cost），app.js 防御性读取；
            // contextTokens 继续保留给旧渲染路径兼容。
            session.contextDetails = data && typeof data === "object" ? data : null;
          }
          if (isCurrent) renderStripSafe();
          break;
        }

        case "context.compacting": {
          if (localSession(sid)) {
            beginCompactionMarker(sid, data, event);
            if (isCurrent) scheduleRender(20);
          }
          break;
        }

        case "context.compaction_finished": {
          if (localSession(sid)) {
            if (data && data.ok && data.fallback) finishCompactionMarker(sid, data, event);
            else clearCompactionRunning(sid, data && data.event_id);
            if (isCurrent) scheduleRender(20);
          }
          break;
        }

        case "context.compacted": {
          if (localSession(sid)) {
            finishCompactionMarker(sid, data, event);
            if (isCurrent) scheduleRender(20);
          }
          if (isCurrent) renderStripSafe();
          break;
        }

        case "approval.requested": {
          if (isCurrent) refreshInteractions(sid, "approval");
          break;
        }

        case "approval.resolved": {
          forgetInteraction(sid, "approval", data.approval_id);
          if (isCurrent && isFreshEvent(event)) {
            if (data.decision === "timeout") say(t("审批超时，工具未执行"));
            else if (data.decision === "allow_always") {
              if (data.remembered === true) say(t("已允许并在本会话记住该工具"));
              else if (data.remember_error) say(t("未能记住规则：{detail}", { detail: String(data.remember_error) }));
              else if (data.remembered === false) say(t("已允许本次工具调用（未记住规则）"));
            }
          }
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "question.asked": {
          if (isCurrent) refreshInteractions(sid, "question");
          break;
        }

        case "question.answered":
        case "question.timeout": {
          forgetInteraction(sid, "question", data.question_id);
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "plan.updated": {
          const items = Array.isArray(data.items) ? data.items : [];
          const tasks = A.tasks;
          if (Array.isArray(tasks) && items.length) {
            tasks.length = 0;
            items.forEach(item => tasks.push(Boolean(item && item.status === "completed")));
          }
          const session = localSession(sid);
          if (session) {
            session.hasPlan = true;
            session.plan = items;
          }
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "goal.updated": {
          if (typeof data.text === "string" && data.text.trim()) A.goalText = data.text;
          const status = data.status || "active";
          A.goalActive = status === "active" || status === "draft" || status === "blocked";
          A.goalPaused = false;
          const session = localSession(sid);
          if (session) session.goal = data;
          if (isCurrent) {
            renderStripSafe();
            scheduleRender(30);
          }
          break;
        }

        case "goal.continued": {
          if (isCurrent) scheduleRender(30);
          break;
        }

        case "goal.continuation.stopped": {
          if (isCurrent && isFreshEvent(event)) say(t("已停止目标自动续跑"));
          break;
        }

        case "agent.spawned": {
          const session = localSession(sid);
          if (!session) break;
          if (!Array.isArray(session.agents)) session.agents = [];
          // 回放时 Date.now() 会把“打开页面”当成开始时间；优先事件自带的 started_at，
          // 其次事件信封的 created_at，最后才退回当前时间。
          const startedAt = data.started_at || event.created_at || Date.now();
          const existing = session.agents.find(item => item && item.id === data.agent_id);
          if (existing) {
            existing.name = data.name || existing.name;
            existing.status = "running";
            existing.started_at = startedAt;
          } else {
            session.agents.push({
              id: data.agent_id,
              name: data.name || t("子代理"),
              status: "running",
              description: data.description || "",
              permission: data.permission || "",
              started_at: startedAt,
              messages: []
            });
          }
          // 同步挂到当前父回合的消息上（msg.agents），供 app.js 渲染卡片；
          // 已在任意消息上挂过的 agent_id 不重复挂。
          if (data.agent_id && !attachedAgentEntry(session, data.agent_id)) {
            const message = parentRunMessage(session, meta);
            if (message) {
              if (!Array.isArray(message.agents)) message.agents = [];
              message.agents.push({
                agent_id: data.agent_id,
                name: data.name || t("子代理"),
                description: data.description || "",
                permission: data.permission || "",
                status: "running",
                started_at: startedAt
              });
            }
          }
          if (isCurrent) {
            scheduleRender(30);
          }
          break;
        }

        case "agent.completed":
        case "agent.failed":
        case "agent.killed": {
          const session = localSession(sid);
          if (!session) break;
          const status = type === "agent.completed" ? "completed" : type === "agent.failed" ? "failed" : "killed";
          // 回放时优先事件自带结束时间与事件信封时间，避免把打开页面时间当成结束时间。
          const endedAt = data.ended_at || event.created_at || Date.now();
          if (!Array.isArray(session.agents)) session.agents = [];
          const agent = session.agents.find(item => item && item.id === data.agent_id);
          if (agent) {
            agent.status = status;
            agent.ended_at = endedAt;
            if (data.name) agent.name = data.name;
          } else if (data.agent_id) {
            session.agents.push({
              id: data.agent_id,
              name: data.name || t("子代理"),
              status: status,
              started_at: data.started_at || null,
              ended_at: endedAt,
              messages: []
            });
          }
          // 同步更新所有消息上挂的同 agent_id 条目
          if (data.agent_id && Array.isArray(session.messages)) {
            session.messages.forEach(msg => {
              if (!msg || !Array.isArray(msg.agents)) return;
              msg.agents.forEach(item => {
                if (item && item.agent_id === data.agent_id) {
                  item.status = status;
                  item.ended_at = endedAt;
                  if (data.name) item.name = data.name;
                }
              });
            });
          }
          if (isCurrent) {
            if (isFreshEvent(event)) {
              if (type === "agent.completed") say(t("子代理「{name}」已完成", { name: data.name || "agent" }));
              else if (type === "agent.failed") say(t("子代理「{name}」失败", { name: data.name || "agent" }));
            }
            scheduleRender(30);
          }
          break;
        }

        case "run.completed":
        case "run.interrupted": {
          // 启动恢复会把孤儿 run 收尾为 interrupted；它和 completed 一样是终态，
          // 必须走同一套收尾（否则页面停在 busy=true，新输入被吞、会话切不走）。
          const interrupted = type === "run.interrupted";
          meta.activeRunId = null;
          meta.activeRunStartedAt = null;
          meta.activeRunMessage = null;
          meta.terminalEpoch += 1;
          finishAllThinking();
          markLastTurnFinished(sid, interrupted ? "interrupted" : "completed", data);
          finalizeStreams(sid);
          if (isCurrent) {
            if (interrupted) refreshInteractions(sid);
            setBusy(false);
            stopClock();
            A.activeRunMessage = null;
            if (interrupted) {
              if (isFreshEvent(event)) {
                say(t("运行因进程重启被中断"));
                announce(t("运行因进程重启被中断"));
              }
            }
            else if (isFreshEvent(event)) announce(t("回复已完成"));
            scheduleRunFinished(sid);
          }
          break;
        }

        case "run.failed": {
          meta.activeRunId = null;
          meta.activeRunStartedAt = null;
          meta.activeRunMessage = null;
          meta.terminalEpoch += 1;
          finishAllThinking();
          finalizeStreams(sid);
          if (isCurrent) {
            refreshInteractions(sid);
            setBusy(false);
            stopClock();
            A.activeRunMessage = null;
            const error = data.error ? String(data.error) : t("未知错误");
            if (isFreshEvent(event)) say(t("运行失败：{detail}", { detail: error.slice(0, 140) }));
            scheduleRunFinished(sid);
          }
          break;
        }

        case "run.cancelled": {
          meta.activeRunId = null;
          meta.activeRunStartedAt = null;
          meta.activeRunMessage = null;
          meta.terminalEpoch += 1;
          finishAllThinking();
          finalizeStreams(sid);
          if (isCurrent) {
            refreshInteractions(sid);
            setBusy(false);
            stopClock();
            A.activeRunMessage = null;
            if (isFreshEvent(event)) say(t("已停止运行"));
            scheduleRunFinished(sid);
          }
          break;
        }

        default:
          break;
      }
    } catch (e) {
      meta.lastSeq = prevSeq;
      warn("event " + type, e);
    }
  }

  /* ------------------------------------------------------------------ *
   * 审批 / 提问（只能走 REST）
   * ------------------------------------------------------------------ */

  function safe(text) {
    return typeof escapeHTML === "function"
      ? escapeHTML(String(text ?? ""))
      : String(text ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }

  function ensureSheetStyle() {
    if (document.getElementById("bridge-sheet-style")) return;
    const style = document.createElement("style");
    style.id = "bridge-sheet-style";
    style.textContent = `
/* PRD:240 提问卡「原输入框大小」：高度收敛到输入框同量级，内容内滚。 */
.bridge-sheet{display:flex;flex-direction:column;gap:6px;max-height:min(62dvh,460px);min-height:132px;overflow:hidden;padding:10px 12px;position:absolute;left:0;right:0;bottom:0;z-index:5;border:1px solid var(--line);border-radius:20px;background:var(--panel);color:var(--ink);box-shadow:0 8px 24px #10102412;font:13px/1.45 var(--font);outline:none}
/* 手写 P12「直接盖在输入框上方、原输入框大小」：composer 保留占位做尺寸锚点（visibility 隐藏），
   卡片绝对定位盖在其上；composer-foot 仍从布局移除。 */
.bridge-sheet ~ #composer{visibility:hidden}
.bridge-sheet ~ .composer-foot{display:none}
.bridge-head{display:flex;flex:none;align-items:center;gap:8px}
.bridge-head h2{margin:0;font-size:14px;font-weight:600}
.bridge-head > .bridge-close{margin-left:auto}
.bridge-head > .bridge-pager + .bridge-close{margin-left:0}
.bridge-body{min-height:0;overflow:auto;overscroll-behavior:contain;scroll-padding:4px}
.bridge-qtext{margin:0 3px 6px;font-size:15px;font-weight:600;overflow-wrap:anywhere}
.bridge-close{width:30px;height:30px;flex:none;display:grid;place-items:center;border-radius:8px;color:var(--hint)}
.bridge-close:hover{background:var(--hover);color:var(--ink)}
.bridge-detail{margin:0 0 6px;padding:5px 8px;border-radius:8px;background:var(--soft);color:var(--ink);font-size:12px;overflow-wrap:anywhere}
.bridge-detail summary{cursor:pointer;color:var(--muted)}
.bridge-detail pre{margin:4px 0 0;max-height:100px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font-family:var(--mono)}
.bridge-options{display:flex;flex-direction:column;gap:2px;flex:none}
.bridge-option,.bridge-option > label{display:flex;align-items:center;gap:7px;min-width:0}
.bridge-option{min-height:32px;padding:5px 8px;border-radius:9px;cursor:pointer}
.bridge-option:hover,.bridge-option:has(input[type=radio]:checked){background:var(--soft)}
.bridge-option:has(input[type=radio]:checked){box-shadow:inset 0 0 0 1px var(--line)}
.bridge-option input[type=radio]{flex:none;accent-color:var(--accent);margin:0}
.bridge-option span{min-width:0;overflow-wrap:anywhere}
.bridge-option small{color:var(--muted);margin-left:8px;font-size:12px}
.bridge-option input[type=text]{flex:1;min-width:0;background:transparent;color:var(--ink);border:1px solid var(--line);border-radius:6px;padding:4px 6px}
.bridge-pager{margin-left:auto;display:flex;align-items:center;gap:2px;color:var(--hint);font-size:13px;flex:none}
.bridge-pager button{width:26px;height:26px;display:grid;place-items:center;border-radius:7px;color:var(--muted)}
.bridge-pager button:hover:not(:disabled){background:var(--hover);color:var(--ink)}
.bridge-pager button:disabled{opacity:.35}
.bridge-foot{display:flex;flex:none;align-items:center;justify-content:space-between;gap:6px;padding-top:6px;border-top:1px solid var(--line)}
.bridge-hint{min-width:0;color:var(--muted);font-size:12px}
.bridge-actions{display:flex;gap:5px;flex:none;margin-left:auto}
.bridge-btn{min-height:32px;padding:0 10px;border-radius:8px;font-size:13px;font-weight:600;border:1px solid transparent}
.bridge-btn.ghost{background:var(--panel);border-color:var(--line);color:var(--ink)}
.bridge-btn.ghost:hover{background:var(--soft)}
.bridge-btn.solid{background:var(--ink);color:var(--panel)}
.bridge-btn.solid:hover:not(:disabled){opacity:.88}
.bridge-btn:disabled{opacity:.45;cursor:default}
.bridge-resume{display:flex;justify-content:flex-end;margin-bottom:5px}
@media(max-height:480px){.bridge-sheet{max-height:55dvh;padding:6px 8px}}
`;
    document.head.appendChild(style);
  }

  const approvalActions = [
    ["allow", t("允许本次"), t("仅执行当前这一次工具调用")],
    ["allow_always", t("允许并不再询问"), t("本会话内该工具的后续调用不再询问")],
    ["deny", t("不允许（单次）"), t("不执行当前这次工具调用")]
  ];

  function visibleInteractionSession() {
    return isVisibleSession(bridge.sessionId) ? bridge.sessionId : null;
  }

  function interactionKey(kind, id) { return kind + ":" + id; }

  async function refreshInteractions(sid, kind) {
    if (!sid || sid !== visibleInteractionSession()) return;
    if (!kind) {
      await Promise.all([refreshInteractions(sid, "approval"), refreshInteractions(sid, "question")]);
      return;
    }
    const meta = sessionMeta(sid);
    if (meta.interactionLoads[kind]) {
      meta.interactionLoads[kind].dirty = true;
      return;
    }
    const load = { dirty: false };
    meta.interactionLoads[kind] = load;
    try {
      do {
        load.dirty = false;
        const plural = kind + "s";
        const live = await api("/api/" + plural + "?session_id=" + encodeURIComponent(sid));
        if (load.dirty || sid !== visibleInteractionSession()) continue;
        const payloads = live.ok && live.data && live.data[plural];
        if (!Array.isArray(payloads)) break;
        // Use the live list rather than replayed WS arguments or old pending requests.
        const keys = new Set();
        for (const payload of payloads) {
          const id = payload && payload[kind + "_id"];
          if (!id || payload.session_id !== sid) continue;
          const key = interactionKey(kind, id);
          keys.add(key);
          if (!meta.interactions.has(key)) {
            meta.interactions.set(key, { id, key, kind, sid, payload });
          }
        }
        for (const [key, item] of meta.interactions) {
          if (item.kind === kind && !item.sending && !keys.has(key)) meta.interactions.delete(key);
        }
        renderInteractions();
      } while (load.dirty && sid === visibleInteractionSession());
    } catch (e) {
      warn("refresh " + kind, e);
    } finally {
      delete meta.interactionLoads[kind];
    }
  }

  function forgetInteraction(sid, kind, id) {
    if (!id) return;
    const meta = sessionMeta(sid);
    // A snapshot started before resolution must not put the old card back.
    if (meta.interactionLoads[kind]) meta.interactionLoads[kind].dirty = true;
    if (meta.interactions.delete(interactionKey(kind, id)) && sid === visibleInteractionSession()) {
      renderInteractions();
    }
  }

  function renderInteractions() {
    const sid = visibleInteractionSession();
    const composer = document.getElementById("composer");
    const pending = sid ? Array.from(sessionMeta(sid).interactions.values()) : [];
    const sheet = bridge.interactionSheet;
    if (composer && sheet && pending.includes(sheet.item) && !sheet.item.deferred) return;
    const restoreFocus = sheet && sheet.item.sid === sid && sheet.node.contains(document.activeElement);
    if (sheet) sheet.node.remove();
    bridge.interactionSheet = null;

    const item = pending.find(entry => !entry.deferred);
    const resume = pending.find(entry => entry.deferred);
    const oldResume = bridge.interactionResume;
    if (composer && !item && resume && oldResume && oldResume.item === resume) return;
    if (oldResume) oldResume.node.remove();
    bridge.interactionResume = null;
    if (!composer || !composer.parentElement) return;
    if (item) {
      ensureSheetStyle();
      const node = document.createElement("section");
      node.className = "bridge-sheet";
      node.tabIndex = -1;
      node.setAttribute("role", "dialog");
      node.setAttribute("aria-labelledby", "bridge-sheet-title");
      const render = () => {
        if (item.kind === "approval") renderApproval(node, item);
        else renderQuestion(node, item, render);
      };
      bridge.interactionSheet = { node, item, render };
      node.addEventListener("keydown", event => {
        if (event.key === "Escape" && !event.isComposing && !item.sending) {
          event.preventDefault();
          deferInteraction(item);
        }
      });
      render();
      composer.before(node);
      node.focus({ preventScroll: true });
    } else if (resume) {
      const node = document.createElement("div");
      node.className = "bridge-resume";
      node.innerHTML = '<button type="button" class="bridge-btn ghost">' +
        (resume.kind === "approval" ? t("返回待处理审批") : t("返回待回答问题")) + '</button>';
      const button = node.querySelector("button");
      button.onclick = () => {
        if (resume.sid !== visibleInteractionSession()) return;
        resume.deferred = false;
        renderInteractions();
      };
      bridge.interactionResume = { node, item: resume };
      composer.before(node);
      if (restoreFocus) button.focus({ preventScroll: true });
    } else if (restoreFocus) {
      document.getElementById("prompt")?.focus({ preventScroll: true });
    }
  }

  function deferInteraction(item) {
    if (item.sending || item.sid !== visibleInteractionSession()) return;
    item.deferred = true;
    renderInteractions();
  }

  function closeSheetButton(label) {
    return '<button type="button" class="bridge-close" data-act="close" aria-label="' + label + '" title="' + label + '">×</button>';
  }

  function sheetOption(index, selected, label, description) {
    return '<label class="bridge-option"><input type="radio" name="bridge-choice" value="' + index + '"' +
      (index === selected ? " checked" : "") + '><span><strong>' + safe(label) + '</strong>' +
      (description ? '<small>' + safe(description) + '</small>' : "") + '</span></label>';
  }

  function lockSheet(node) {
    node.setAttribute("aria-busy", "true");
    node.querySelectorAll("button,input").forEach(control => { control.disabled = true; });
  }

  function renderApproval(node, item) {
    const payload = item.payload;
    const offered = Array.isArray(payload.options) ? payload.options : [];
    const rememberable = payload.rememberable !== false;
    const actions = approvalActions.filter(([decision]) => offered.includes(decision) && (rememberable || decision !== "allow_always"));
    if (item.decision && !actions.some(([decision]) => decision === item.decision)) item.decision = null;
    const selected = actions.findIndex(([decision]) => decision === item.decision);
    const rememberReason = typeof payload.rememberable_reason === "string" && payload.rememberable_reason
      ? payload.rememberable_reason
      : t("本次调用不能保存为始终允许规则");
    const rememberNotice = rememberable ? "" : '<p class="bridge-note">' + safe(rememberReason) + '</p>';
    node.innerHTML =
      '<div class="bridge-head"><h2 id="bridge-sheet-title">' + t("需要审批") + '</h2>' + closeSheetButton(t("稍后审批")) + '</div>' +
      '<div class="bridge-body">' +
      '<details open class="bridge-detail"><summary>' + t("工具：") + safe(payload.tool || t("工具")) + t(" · 调用参数") + '</summary>' +
      '<pre>' + safe(JSON.stringify(payload.arguments ?? {}, null, 2)) + '</pre></details>' +
      '<div class="bridge-options" role="radiogroup" aria-label="' + t("审批决定") + '">' +
      actions.map(([, label, description], i) => sheetOption(i, selected, label, description)).join("") +
      '</div>' + rememberNotice + '</div>' +
      '<div class="bridge-foot"><span class="bridge-hint">' + (actions.length ? t("选择后确认") : t("后端未提供可用的审批动作")) + '</span>' +
      '<div class="bridge-actions"><button type="button" class="bridge-btn solid" data-act="confirm" disabled>' + t("确认") + '</button></div></div>';
    const confirm = node.querySelector('[data-act="confirm"]');
    confirm.disabled = selected < 0;
    node.querySelectorAll('input[type="radio"]').forEach((radio, i) => {
      radio.onchange = () => {
        if (!radio.checked) return;
        item.decision = actions[i][0];
        confirm.disabled = false;
      };
    });
    node.querySelector('[data-act="close"]').onclick = () => deferInteraction(item);
    confirm.onclick = () => {
      const decision = item.decision;
      if (actions.some(action => action[0] === decision)) {
        submitInteraction(item, { decision, remember: decision === "allow_always" });
      }
    };
    if (item.sending) lockSheet(node);
  }

  function questionAnswer(question, draft) {
    if (!question || !question.id || !draft || draft.skipped) return null;
    const text = draft.customText.trim();
    if (draft.selected === "custom" && question.allow_custom && text) {
      return { question_id: question.id, choice: "", custom_text: text };
    }
    const option = typeof draft.selected === "number" && (question.options || [])[draft.selected];
    return option ? { question_id: question.id, choice: option.label } : null;
  }

  function renderQuestion(node, item, render) {
    const questions = Array.isArray(item.payload.questions) ? item.payload.questions : [];
    const state = item.questionState || (item.questionState = { page: 0, furthest: 0, drafts: [] });
    const page = state.page;
    const question = questions[page] || {};
    const options = Array.isArray(question.options) ? question.options : [];
    const draft = state.drafts[page] || (state.drafts[page] = { selected: null, customText: "", skipped: false });
    const last = page === questions.length - 1;
    const answers = () => questions.map((q, i) => questionAnswer(q, state.drafts[i])).filter(Boolean);
    node.innerHTML =
      '<div class="bridge-head"><h2 id="bridge-sheet-title">' + t("需要你的回答") + '</h2>' +
      (questions.length > 1 ? '<span class="bridge-pager">' +
        '<button type="button" data-page="prev" aria-label="' + t("上一题") + '">‹</button><span>' + (page + 1) + ' / ' + questions.length + '</span>' +
        '<button type="button" data-page="next" aria-label="' + t("下一题") + '">›</button></span>' : '') +
      closeSheetButton(t("稍后回答")) + '</div>' +
      '<div class="bridge-body"><p class="bridge-qtext" id="bridge-question-text">' + safe(question.question || t("问题不可用")) + '</p>' +
      '<div class="bridge-options" role="radiogroup" aria-labelledby="bridge-question-text">' +
      options.map((option, i) => sheetOption(i, draft.selected, option.label, option.description)).join("") +
      (question.allow_custom ? '<div class="bridge-option"><label><input type="radio" name="bridge-choice" value="custom"' +
        (draft.selected === "custom" ? " checked" : "") + '>' + t("自定义") + '</label>' +
        '<input type="text" aria-label="' + t("自定义回答") + '" placeholder="' + t("输入回答…") + '" value="' + safe(draft.customText) + '"></div>' : '') +
      '</div></div><div class="bridge-foot"><span class="bridge-hint" aria-live="polite"></span>' +
      '<div class="bridge-actions"><button type="button" class="bridge-btn ghost" data-act="skip">' + t("忽略此题") + '</button>' +
      '<button type="button" class="bridge-btn solid" data-act="submit">' + (last ? t("提交") : t("下一步")) + '</button></div></div>';

    const submit = node.querySelector('[data-act="submit"]');
    const skip = node.querySelector('[data-act="skip"]');
    const prev = node.querySelector('[data-page="prev"]');
    const next = node.querySelector('[data-page="next"]');
    const custom = node.querySelector('input[type="text"]');
    const hint = node.querySelector(".bridge-hint");
    const paint = () => {
      const hasAnswer = Boolean(questionAnswer(question, draft));
      submit.disabled = !hasAnswer && !(last && draft.skipped && answers().length);
      skip.disabled = !question.id || (last && draft.skipped);
      if (prev) prev.disabled = page === 0;
      if (next) next.disabled = last || page === state.furthest || (!hasAnswer && !draft.skipped);
      hint.textContent = last && draft.skipped ? t("此题将省略，提交其余答案") : (last ? t("选择后提交") : t("可跳过此题"));
    };
    const go = nextPage => {
      if (item.sending) return;
      state.page = nextPage;
      state.furthest = Math.max(state.furthest, nextPage);
      render();
      node.focus({ preventScroll: true });
    };
    const choose = value => {
      draft.selected = value;
      draft.skipped = false;
      paint();
    };
    node.querySelectorAll('input[type="radio"]').forEach(radio => {
      radio.onchange = () => {
        if (radio.checked) choose(radio.value === "custom" ? "custom" : Number(radio.value));
      };
    });
    if (custom) custom.oninput = () => {
      draft.customText = custom.value;
      node.querySelector('input[value="custom"]').checked = true;
      choose("custom");
    };
    if (prev) prev.onclick = () => go(page - 1);
    if (next) next.onclick = () => go(page + 1);
    node.querySelector('[data-act="close"]').onclick = () => deferInteraction(item);
    skip.onclick = () => {
      if (item.sending) return;
      draft.selected = null;
      draft.skipped = true;
      if (!last) go(page + 1);
      else if (answers().length) render();
      else {
        // No empty submission / dismiss route: the request remains pending on the server.
        item.questionState = null;
        deferInteraction(item);
        say(t("未提交回答，问题仍待回答"));
      }
    };
    submit.onclick = () => {
      if (submit.disabled || item.sending) return;
      if (!last) go(page + 1);
      else submitInteraction(item, { answers: answers() });
    };
    paint();
    if (item.sending) lockSheet(node);
  }

  async function submitInteraction(item, body) {
    const sheet = bridge.interactionSheet;
    if (!sheet || sheet.item !== item || item.sending || item.sid !== visibleInteractionSession()) return;
    const approval = item.kind === "approval";
    if (!approval && !body.answers.length) return;
    item.sending = true;
    lockSheet(sheet.node);
    const path = "/api/" + item.kind + "s/" + encodeURIComponent(item.id) + (approval ? "" : "/answer");
    let result;
    try {
      result = await api(path, { method: "POST", body });
    } catch (e) {
      warn("submit " + item.kind, e);
    }
    item.sending = false;
    const isCurrent = item.sid === visibleInteractionSession();
    if (!result || (!result.ok && result.status !== 404)) {
      const current = bridge.interactionSheet;
      if (current && current.item === item) {
        current.node.removeAttribute("aria-busy");
        current.render();
        current.node.focus({ preventScroll: true });
      }
      if (isCurrent) say(t(approval ? "审批失败：{detail}" : "回答提交失败：{detail}", { detail: result ? errText(result) : t("网络错误") }));
      return;
    }
    forgetInteraction(item.sid, item.kind, item.id);
    if (!isCurrent) return;
    if (result.status === 404) say(approval ? t("审批已失效") : t("问题已失效"));
    else if (!approval) {
      say(result.data?.delivery === "woken" ? t("回答已提交，代理继续工作") : t("回答已提交，将在下一轮注入"));
    } else if (body.decision === "deny") say(t("已拒绝本次工具调用"));
    else if (body.decision === "allow_always") say(t("已允许本次工具调用"));
    else say(t("已允许本次工具调用"));
    scheduleRender(20);
  }

  /* ------------------------------------------------------------------ *
   * 供应商 / 模型目录 / 额度（后端为唯一数据源）
   *
   * app.js 的 providers/modelConfigs/model/providerIndex 都是脚本级
   * let/const，不是 window 属性；这里原地更新它们，让设置页与模型
   * 选择器继续使用原有渲染逻辑。
   * ------------------------------------------------------------------ */

  const PROTOCOL_TO_UI = {
    "openai-chat": "OpenAI Chat",
    "chat-completions": "OpenAI Chat",
    "openai-responses": "OpenAI Responses",
    "responses": "OpenAI Responses",
    "anthropic-messages": "Anthropic Messages",
    "messages": "Anthropic Messages"
  };

  const PROTOCOL_TO_BACKEND = {
    "OpenAI Chat": "openai-chat",
    "OpenAI Responses": "openai-responses",
    "Anthropic Messages": "anthropic-messages"
  };

  function modelConfigsRef() {
    try { return typeof modelConfigs === "undefined" ? null : modelConfigs; } catch (_) { return null; }
  }

  function providersRef() {
    const list = A.providers;
    return Array.isArray(list) ? list : null;
  }

  function providerById(id) {
    const list = providersRef();
    if (!list || !id) return null;
    return list.find(provider => provider && provider.id === id) || null;
  }

  function activeProvider() {
    const list = providersRef();
    if (!list || !list.length) return null;
    const index = Number(A.providerIndex) || 0;
    return list[index] || list[0] || null;
  }

  function mapProvider(raw) {
    if (!raw || typeof raw !== "object") return null;
    const id = String(raw.id || "");
    if (!id) return null;
    const rawModels = Array.isArray(raw.models) ? raw.models.filter(item => item && item.id) : [];
    const first = rawModels[0] || {};
    const provider = {
      id: id,
      name: String(raw.name || id),
      url: String(raw.base_url || ""),
      protocol: PROTOCOL_TO_UI[String(raw.protocol || "")] || "OpenAI Chat",
      models: rawModels.map(item => String(item.id)),
      context: Number(first.context) > 0 ? Number(first.context) : 1000000,
      image: Boolean(first.image),
      search: Boolean(first.native_search),
      key: raw.api_key_configured || /opencode/i.test(String(raw.id || "")) ? "server-configured" : ""
    };
    if (raw.enabled === false) provider.disabled = true;
    if (id === "opencode-go" || /^opencode[\s-]*go$/i.test(provider.name)) provider.preset = "opencode-go";

    bridge.providerProtocols.set(id, String(raw.protocol || "openai-chat"));
    rawModels.forEach(model => {
      const modelId = String(model.id);
      bridge.modelMeta.set(id + "/" + modelId, {
        name: String(model.name || modelId),
        context: Number(model.context) > 0 ? Number(model.context) : Number(provider.context),
        image: Boolean(model.image),
        native_search: Boolean(model.native_search),
        efforts: Array.isArray(model.efforts) && model.efforts.length ? model.efforts.map(String) : [],
        native_efforts: Array.isArray(model.native_efforts) ? model.native_efforts.map(String) : null,
        available_efforts: Array.isArray(model.available_efforts) ? model.available_efforts.map(String) : null,
        effort_tiers: model.effort_tiers && typeof model.effort_tiers === "object" ? model.effort_tiers : null,
        protocol: model.protocol ? String(model.protocol) : null
      });
    });
    return provider;
  }

  function writeModelConfigs(provider) {
    const configs = modelConfigsRef();
    if (!configs || !provider) return;
    (provider.models || []).forEach(modelId => {
      const meta = bridge.modelMeta.get(provider.id + "/" + modelId) || {};
      configs[provider.id + "/" + modelId] = {
        context: Number(meta.context) > 0 ? Number(meta.context) : 1000000,
        image: Boolean(meta.image),
        search: Boolean(meta.native_search),
        efforts: Array.isArray(meta.native_efforts) && meta.native_efforts.length
          ? meta.native_efforts.slice()
          : (Array.isArray(meta.efforts) && meta.efforts.length ? meta.efforts.slice() : ["low", "high", "max"]),
        available_efforts: Array.isArray(meta.available_efforts) && meta.available_efforts.length
          ? meta.available_efforts.slice()
          : (Array.isArray(meta.efforts) && meta.efforts.length ? meta.efforts.slice() : ["low", "high", "max"]),
        effort_tiers: meta.effort_tiers || null
      };
    });
  }

  function bridgeEffortLevels(config) {
    const source = config && Array.isArray(config.available_efforts) && config.available_efforts.length
      ? config.available_efforts
      : (config && Array.isArray(config.efforts) ? config.efforts : []);
    return [...new Set(source.map(String).filter(Boolean))];
  }

  function refreshEffortsFromConfig() {
    const modelName = String(A.model || "");
    const configFn = A.configFor;
    if (!modelName || !configFn) return;
    let config = null;
    try { config = configFn(modelName); } catch (e) { warn("configFor", e); }
    const levels = bridgeEffortLevels(config);
    if (!levels.length) return;
    A.efforts = levels;
    const current = A.effort;
    if (!levels.includes(current)) A.effort = levels[levels.length - 1];
  }

  function renderStripDirect() {
    try { if (typeof window.renderStrip === "function") window.renderStrip(); } catch (e) { warn("renderStrip", e); }
  }

  // /model 的 run.started 带回后端最终采用的 model/effort。这里原地更新
  // app.js 的脚本级 let，否则下一条消息会继续发送切换前的旧模型。
  function applyRunModel(modelId, effortId) {
    const id = String(modelId || "").trim();
    if (!id) return false;
    // app.js 的 applyModelSelection 是唯一状态入口（providerIndex/model/efforts/effort
    // + renderStrip）；bridge 只负责把后端回传的最终选择交给它。
    try {
      if (typeof window.applyModelSelection === "function") return window.applyModelSelection(id, effortId);
    } catch (e) { warn("applyModelSelection", e); }
    const list = providersRef();
    let index = -1;
    if (Array.isArray(list)) {
      index = list.findIndex(provider => provider && !provider.disabled && Array.isArray(provider.models) && provider.models.includes(id));
      if (index < 0) index = list.findIndex(provider => provider && Array.isArray(provider.models) && provider.models.includes(id));
    }
    if (index >= 0) A.providerIndex = index;
    const changed = String(A.model || "") !== id;
    A.model = id;
    refreshEffortsFromConfig();
    if (effortId) {
      const levels = A.efforts;
      if (Array.isArray(levels) && levels.includes(String(effortId))) A.effort = String(effortId);
    }
    if (changed) {
      renderStripDirect();
      renderSettingsIfOpen();
    }
    return true;
  }

  // 回执文本兜底：run.started 丢失时仍能从“→ new”或“已经是 new”提取模型。
  function modelFromCommandText(text) {
    const raw = String(text || "");
    const switched = raw.match(/→\s*([^\s。，,；;]+)/);
    if (switched) return switched[1];
    const already = raw.match(/已经是\s*([^\s。，,；;]+)/);
    return already ? already[1] : "";
  }

  function renderSettingsIfOpen() {
    try {
      const page = document.getElementById("settingsPage");
      if (!page || page.hidden) return;
      if (typeof window.renderSettings === "function") window.renderSettings();
    } catch (e) { warn("renderSettings", e); }
  }

  function applyBackendProviders(rawProviders) {
    try {
      const list = (Array.isArray(rawProviders) ? rawProviders : []).map(mapProvider).filter(Boolean);
      if (!list.length) {
        warn("backend returned no providers; keeping local catalog");
        return false;
      }
      const target = providersRef();
      if (!target) {
        warn("providers array unavailable; keeping local catalog");
        return false;
      }

      target.length = 0;
      list.forEach(provider => {
        target.push(provider);
        bridge.providerIds.add(provider.id);
        writeModelConfigs(provider);
      });

      const currentModel = String(A.model || "");
      let index = list.findIndex(provider => !provider.disabled && provider.models.includes(currentModel));
      if (index < 0) index = list.findIndex(provider => provider.models.includes(currentModel));
      if (index < 0) index = list.findIndex(provider => !provider.disabled);
      if (index < 0) index = 0;
      A.providerIndex = index;

      const chosen = list[index];
      if (chosen && !chosen.models.includes(currentModel)) A.model = chosen.models[0] || "";
      refreshEffortsFromConfig();

      renderStripDirect();
      renderSettingsIfOpen();
      return true;
    } catch (e) {
      warn("apply providers failed", e);
      return false;
    }
  }

  /* ---------------- 设置页 -> 后端同步 ---------------- */

  function applyModelCatalog(rawModels, source) {
    const models = Array.isArray(rawModels) ? rawModels.filter(item => item && item.id) : [];
    if (!models.length) return;
    const target = providersRef();
    const configs = modelConfigsRef();
    if (!Array.isArray(target) || !configs) return;

    target.forEach(provider => {
      const matches = models.filter(item => String(item.provider || "") === String(provider.id || ""));
      if (!matches.length) return;
      const ids = [...new Set(matches.map(item => String(item.id)))];
      provider.models = ids;
      matches.forEach(item => {
        const key = String(provider.id) + "/" + String(item.id);
        const config = {
          context: Number(item.context) > 0 ? Number(item.context) : 1000000,
          image: Array.isArray(item.input_modalities) && item.input_modalities.some(type => type === "image" || (typeof type === "string" && type.startsWith("image/"))),
          search: Boolean(item.native_search),
          efforts: Array.isArray(item.efforts) && item.efforts.length ? item.efforts.map(String) : ["high"],
          native_efforts: Array.isArray(item.native_efforts) ? item.native_efforts.map(String) : null,
          available_efforts: Array.isArray(item.available_efforts) ? item.available_efforts.map(String) : null,
          effort_tiers: item.effort_tiers && typeof item.effort_tiers === "object" ? item.effort_tiers : null,
        };
        configs[key] = Object.assign({}, configs[key], config);
        bridge.modelMeta.set(key, {
          name: String(item.name || item.id),
          context: config.context,
          image: config.image,
          native_search: config.search,
          efforts: config.efforts.slice(),
          native_efforts: config.native_efforts ? config.native_efforts.slice() : null,
          available_efforts: config.available_efforts ? config.available_efforts.slice() : null,
          effort_tiers: config.effort_tiers,
          protocol: item.protocol ? String(item.protocol) : null,
        });
      });
    });

    // /api/models 是后端当前供应商的真实目录。app.js 的默认供应商/模型
    // （deepseek-flash）可能不在目录里；此时切到真正拥有目录的供应商，
    // 否则模型选择器会显示后端并不提供的模型，额度面板也不会出现。
    const ownsCatalog = provider => models.some(item => String(item.provider || "") === String(provider && provider.id || ""));
    const currentProvider = target[A.providerIndex];
    if (!currentProvider || !ownsCatalog(currentProvider)) {
      const index = target.findIndex(provider => !provider.disabled && ownsCatalog(provider));
      if (index >= 0) A.providerIndex = index;
    }

    const current = A.providers && A.providers[A.providerIndex];
    if (current) {
      if (!current.models.includes(A.model)) A.model = current.models[0] || "";
      const config = A.model ? A.configFor && A.configFor(A.model) : null;
      if (config) {
        A.efforts = bridgeEffortLevels(config);
        if (!A.efforts.includes(A.effort)) A.effort = A.efforts[A.efforts.length - 1] || "";
      }
    }
    try { if (typeof renderStrip === "function") renderStrip(); } catch (_) { /* noop */ }
  }

  function buildProviderBody(provider, apiKey) {
    const id = String(provider && provider.id || "");
    const configs = modelConfigsRef() || {};
    const models = (Array.isArray(provider && provider.models) ? provider.models : []).filter(Boolean).map(modelId => {
      const key = id + "/" + String(modelId);
      const config = configs[key] || {};
      const meta = bridge.modelMeta.get(key) || {};
      const efforts = (Array.isArray(config.native_efforts) && config.native_efforts.length
        ? config.native_efforts.map(String)
        : (Array.isArray(meta.native_efforts) && meta.native_efforts.length
          ? meta.native_efforts.map(String)
          : (Array.isArray(config.efforts) && config.efforts.length
            ? config.efforts.map(String)
            : (Array.isArray(meta.efforts) && meta.efforts.length ? meta.efforts.slice() : ["high"]))));
      const context = Number(config.context) > 0 ? Number(config.context)
        : (Number(meta.context) > 0 ? Number(meta.context) : 1000000);
      return {
        id: String(modelId),
        name: String(meta.name || modelId),
        context: context,
        output: null,
        image: config.image !== undefined ? Boolean(config.image) : Boolean(meta.image),
        native_search: config.search !== undefined ? Boolean(config.search) : Boolean(meta.native_search),
        efforts: efforts,
        default_effort: String(efforts[efforts.length - 1] || "high"),
        protocol: null
      };
    });

    const protocol = PROTOCOL_TO_BACKEND[String(provider && provider.protocol || "")]
      || bridge.providerProtocols.get(id)
      || "openai-chat";
    const body = {
      name: String(provider && provider.name || ""),
      protocol: protocol,
      base_url: String(provider && provider.url || ""),
      enabled: !(provider && provider.disabled),
      models: models
    };
    if (typeof apiKey === "string" && apiKey) body.api_key = apiKey;
    return body;
  }

  function rememberProviderPayload(id, payload, body) {
    try {
      const source = payload && Array.isArray(payload.models) ? payload : null;
      bridge.providerProtocols.set(id, String((source && source.protocol) || body.protocol || "openai-chat"));
      const models = source ? source.models : (body.models || []);
      models.forEach(model => {
        if (!model || !model.id) return;
        bridge.modelMeta.set(id + "/" + model.id, {
          name: String(model.name || model.id),
          context: Number(model.context) > 0 ? Number(model.context) : 1000000,
          image: Boolean(model.image),
          native_search: Boolean(model.native_search),
          efforts: Array.isArray(model.efforts) ? model.efforts.map(String) : [],
          protocol: model.protocol ? String(model.protocol) : null
        });
      });
    } catch (e) {
      warn("remember provider", e);
    }
  }

  async function syncProviderNow(providerId, apiKey, allowCreate) {
    if (!bridge.ready || !providerId) return;
    const provider = providerById(providerId);
    if (!provider) return;
    // 待保存的预设供应商还没进过后端；只有明确“保存供应商”的表单才创建
    if (!allowCreate && !bridge.providerIds.has(providerId)) return;
    const body = buildProviderBody(provider, apiKey);
    let result;
    try {
      result = await api("/api/providers/" + encodeURIComponent(providerId), { method: "PUT", body: body });
    } catch (e) {
      warn("provider PUT", e);
      say(t("供应商已保存在本地，但后端同步失败：网络错误"));
      return;
    }
    if (!result.ok) {
      say(t("供应商已保存在本地，但后端同步失败：{detail}", { detail: errText(result) }));
      return;
    }
    bridge.providerIds.add(providerId);
    if (apiKey) provider.key = "server-configured";
    rememberProviderPayload(providerId, result.data, body);
  }

  async function patchProviderEnabled(providerId, enabled) {
    let result;
    try {
      result = await api("/api/providers/" + encodeURIComponent(providerId) + "/enabled", {
        method: "PATCH",
        body: { enabled: Boolean(enabled) }
      });
    } catch (e) {
      warn("provider PATCH", e);
      say(t("后端同步失败：网络错误"));
      return;
    }
    if (!result.ok) say(t("后端同步失败：{detail}", { detail: errText(result) }));
  }

  async function deleteProviderOnBackend(providerId) {
    let result;
    try {
      result = await api("/api/providers/" + encodeURIComponent(providerId), { method: "DELETE" });
    } catch (e) {
      warn("provider DELETE", e);
      say(t("后端删除失败：网络错误"));
      return;
    }
    if (result.ok || result.status === 404) {
      bridge.providerIds.delete(providerId);
      return;
    }
    say(t("后端删除失败：{detail}", { detail: errText(result) }));
  }

  async function reconcileProviderAction(providerId, action, beforeDisabled) {
    if (!bridge.ready || !providerId) return;
    const provider = providerById(providerId);

    if (action === "delete-provider") {
      if (provider) {
        // app.js 在只剩一个供应商时改成了“关闭”而不是删除
        if (Boolean(provider.disabled) !== beforeDisabled) await patchProviderEnabled(providerId, !provider.disabled);
        return;
      }
      // 只删除后端确实存在、且这次由用户移除的供应商；待保存的新预设不会误删
      if (!bridge.providerIds.has(providerId)) return;
      await deleteProviderOnBackend(providerId);
      return;
    }

    if (action === "toggle-provider") {
      if (!provider) return;
      if (!bridge.providerIds.has(providerId)) return;
      if (Boolean(provider.disabled) === beforeDisabled) return;
      await patchProviderEnabled(providerId, !provider.disabled);
    }
  }

  function formFieldValue(form, name) {
    try {
      const data = new FormData(form);
      const value = data.get(name);
      return value === null || value === undefined ? "" : String(value);
    } catch (e) {
      warn("read form field", e);
      return "";
    }
  }

  // capture 阶段先记下当前供应商与 Key，等原逻辑更新完本地状态后再同步后端。
  document.addEventListener("submit", event => {
    try {
      const form = event.target;
      if (!form || !bridge.ready) return;
      const id = form.id;
      if (id !== "providerForm" && id !== "modelForm") return;
      const provider = activeProvider();
      if (!provider) return;
      const providerId = String(provider.id || "");
      if (!providerId) return;

      let apiKey = "";
      if (id === "providerForm") {
        const typed = formFieldValue(form, "key");
        // 设置页会把 provider.key 回填到输入框；占位值不能当成新 Key 再写回后端
        if (typed && typed !== "server-configured" && typed !== String(provider.key || "")) {
          apiKey = typed;
        }
      }
      const allowCreate = id === "providerForm";
      const beforeModels = id === "modelForm" ? (provider.models || []).join("\u0000") : null;
      setTimeout(() => {
        if (beforeModels !== null) {
          const current = providerById(providerId);
          // settings-page.js 的模型表单只改草稿；模型列表未落到 providers 时不必 PUT
          if (!current || (current.models || []).join("\u0000") === beforeModels) return;
        }
        syncProviderNow(providerId, apiKey, allowCreate).catch(e => warn("provider sync", e));
      }, 0);
    } catch (e) {
      warn("provider submit hook", e);
    }
  }, true);

  document.addEventListener("click", event => {
    try {
      if (!bridge.ready) return;
      const target = event.target && event.target.closest
        ? event.target.closest('[data-do="delete-provider"], [data-do="toggle-provider"]')
        : null;
      if (!target) return;
      const action = target.dataset.do;
      const provider = activeProvider();
      if (!provider) return;
      const providerId = String(provider.id || "");
      if (!providerId) return;
      const beforeDisabled = Boolean(provider.disabled);
      setTimeout(() => {
        reconcileProviderAction(providerId, action, beforeDisabled).catch(e => warn("provider reconcile", e));
      }, 0);
    } catch (e) {
      warn("provider click hook", e);
    }
  }, true);

  /* ---------------- OpenCode Go 额度：改为走本机后端 ---------------- */

  function quotaMap() {
    try { return typeof quotaCache === "undefined" ? null : quotaCache; } catch (_) { return null; }
  }

  function renderQuotaSafe(provider) {
    try { if (typeof renderQuota === "function") renderQuota(provider); } catch (e) { warn("renderQuota", e); }
  }

  function usageErrorMessage(result) {
    if (!result) return t("暂时无法连接额度接口");
    if (result.status === 409) return t("后端未启用 OpenCode Go 额度接口");
    if (result.status === 401 || result.status === 403) return t("额度接口鉴权失败，请检查 Key");
    if (result.status === 404 || result.status === 405) return t("当前后端不提供额度接口");
    return errText(result);
  }

  // greeting.js 只监听 budian:usage，不直接请求接口；这里在真实用量读取点
  // （设置页 / 用量页）拿到安全非负整数 total_tokens 后派发，并按值去重。
  function isGreetingTokenUsagePath(path) {
    const value = String(path || "");
    const queryAt = value.indexOf("?");
    const pathname = queryAt >= 0 ? value.slice(0, queryAt) : value;
    return pathname === "/api/settings/token-usage" || pathname === "/api/settings/token-usage-details";
  }

  function greetingUsageTotal(result) {
    if (!result || result.ok !== true || !result.data) return null;
    const total = result.data.total_tokens;
    if (typeof total !== "number" || !Number.isSafeInteger(total) || total < 0) return null;
    return total;
  }

  function announceGreetingUsage(result) {
    const total = greetingUsageTotal(result);
    if (total === null || bridge.lastGreetingUsageTotal === total) return;
    bridge.lastGreetingUsageTotal = total;
    try {
      document.dispatchEvent(new CustomEvent("budian:usage", { detail: { totalTokens: total } }));
    } catch (e) { warn("budian:usage", e); }
  }

  function installGreetingUsageProducer() {
    const current = window.providerApi;
    if (typeof current !== "function" || current.__budianGreetingUsage) return;
    const wrapped = async function budianUsageAwareProviderApi(path, options) {
      const result = await current(path, options);
      try {
        if (isGreetingTokenUsagePath(path)) announceGreetingUsage(result);
      } catch (e) { warn("greeting usage event", e); }
      return result;
    };
    wrapped.__budianGreetingUsage = true;
    window.providerApi = wrapped;
  }

  function installUsageOverride() {
    if (bridge.usageInstalled) return;
    const cache = quotaMap();
    if (!cache) {
      // 后端未启用 Go 额度缓存属正常路径，不打 warning。
      try { console.debug("[api-bridge] quotaCache unavailable; usage override skipped"); } catch (_) {}
      return;
    }
    bridge.usageInstalled = true;

    const usageRefresh = async function bridgeRefreshGoUsage(provider, force) {
      try {
        if (!provider || !provider.id) return;
        const id = String(provider.id);
        const cached = cache.get(id);
        if (!provider.key) return;
        if (!force && cached && cached.key === "server" &&
          (cached.status === "loading" || (cached.updatedAt && Date.now() - cached.updatedAt < 60000))) return;

        cache.set(id, Object.assign({}, cached, { provider: id, status: "loading", key: "server" }));
        renderQuotaSafe(provider);

        let result = null;
        try {
          result = await api("/api/usage");
        } catch (e) {
          warn("usage request", e);
        }

        if (result && result.ok && result.data) {
          const payload = result.data;
          const usage = payload.usage && typeof payload.usage === "object" ? payload.usage : payload;
          cache.set(id, { provider: id, status: "ready", usage: usage, updatedAt: Date.now(), key: "server" });
        } else {
          cache.set(id, {
            provider: id,
            status: "error",
            message: usageErrorMessage(result),
            usage: cached && cached.key === "server" ? cached.usage : undefined,
            updatedAt: Date.now(),
            key: "server"
          });
        }
        renderQuotaSafe(provider);
      } catch (e) {
        warn("refreshGoUsage", e);
        try {
          if (provider && provider.id) {
            cache.set(String(provider.id), { provider: String(provider.id), status: "error", message: t("暂时无法连接额度接口"), updatedAt: Date.now(), key: "server" });
            renderQuotaSafe(provider);
          }
        } catch (_) { /* noop */ }
      }
    };

    try { window.refreshGoUsage = usageRefresh; } catch (e) { warn("assign window.refreshGoUsage", e); }
    try { refreshGoUsage = usageRefresh; } catch (_) { /* 全局函数绑定不存在时只保留 window 赋值 */ }
  }

  /* ---------------- 图片文件预览：走 /api/files ---------------- */

  const IMAGE_FILE = /\.(png|jpe?g|gif|webp)$/i;

  function isImagePath(path) {
    return IMAGE_FILE.test(String(path || "").split(/[?#]/)[0]);
  }

  function showFilePreview(path) {
    try {
      if (typeof window.openInspector === "function") window.openInspector("files");
      const body = document.getElementById("inspectorBody");
      if (!body) return;
      body.innerHTML = '<div class="file-image-preview" style="display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;padding:16px;min-height:220px">' +
        '<img alt="' + safe(path) + '" src="/api/files?path=' + encodeURIComponent(path) + '" style="max-width:100%;max-height:calc(100vh - 220px);height:auto;border-radius:10px;background:var(--surface-2,#f4f4f5)">' +
        '<p class="quiet" data-image-error hidden style="text-align:center;margin:0">' + t("无法加载图片：") + safe(path) + '</p>' +
        '</div>';
      const img = body.querySelector("img");
      const note = body.querySelector("[data-image-error]");
      if (img) {
        img.addEventListener("error", () => {
          img.hidden = true;
          if (note) note.hidden = false;
        }, { once: true });
      }
    } catch (e) {
      warn("show file preview", e);
    }
  }

  /* 图片灯箱与 user-image 事件由 app.js 的 window.zdOpenImage 共享实现，
   * 不再受 bridge.ready 门控，也不在这里重复绑定。 */

  document.addEventListener("click", event => {
    try {
      if (!bridge.ready) return;
      const target = event.target && event.target.closest
        ? event.target.closest('[data-do="file"], [data-do="open-side-diff"]')
        : null;
      if (!target) return;
      const path = target.dataset ? target.dataset.value : "";
      if (!path) return;
      // app.js 的文件面板用相对路径作 data-value；预览优先用 file.changed 里的绝对路径，
      // 否则 /api/files 会按后端进程目录解析，找不到工作区里的图片。
      const entry = A.files && typeof A.files === "object" ? A.files[path] : null;
      const full = entry && entry.path ? String(entry.path) : String(path);
      if (!isImagePath(path) && !isImagePath(full)) return;
      event.preventDefault();
      event.stopPropagation();
      if (typeof event.stopImmediatePropagation === "function") event.stopImmediatePropagation();
      showFilePreview(full);
    } catch (e) {
      warn("image preview hook", e);
    }
  }, true);

  /* 调试/验证入口：不参与 UI，仅暴露纯函数与只读引用。 */
  try {
    window.__budianApiBridgeDebug = {
      mapProvider: mapProvider,
      applyBackendProviders: applyBackendProviders,
      buildProviderBody: buildProviderBody,
      syncProviderNow: syncProviderNow,
      reconcileProviderAction: reconcileProviderAction,
      installUsageOverride: installUsageOverride,
      isImagePath: isImagePath,
      providerIds: bridge.providerIds,
      modelMeta: bridge.modelMeta,
      state: {
        get providers() { return providersRef(); },
        get providerIndex() { return A.providerIndex; },
        get model() { return A.model; },
        get effort() { return A.effort; },
        get efforts() { return A.efforts; },
        get modelConfigs() { return modelConfigsRef(); },
        get replaying() { return bridge.replaying === true; }
      }
    };
  } catch (e) {
    warn("debug api", e);
  }

  /* ------------------------------------------------------------------ *
   * 页面生命周期
   * ------------------------------------------------------------------ */

  // 页面卸载时不要触发重连
  window.addEventListener("beforeunload", () => {
    bridge.ready = false;
    closeWS();
    if (bridge.watcher) {
      clearInterval(bridge.watcher);
      bridge.watcher = null;
    }
  });

  // 浏览器前进/后退由统一 router 分发；这里只处理会话与首页。
  if (window.BudianRouter && typeof window.BudianRouter.onRoute === "function") {
    window.BudianRouter.onRoute((route) => {
      if (!bridge.ready) return;
      if (route.page !== "session" && route.page !== "home") return;
      applySessionRoute(route.hash || "");
    });
  } else {
    window.addEventListener("popstate", () => {
      if (!bridge.ready) return;
      const hash = routeHash();
      if (hash === "#settings" || hash === "#usage") return;
      applySessionRoute(hash);
    });
  }

  // model-picker.js 也是 defer，且在 api-bridge.js 之后执行。
  // defer 期间 readyState 已是 interactive，直接安装会被后加载的函数声明覆盖，
  // 因此再在 DOMContentLoaded / load 后强制重装一次。
  function startBridge() {
    try { installGreetingUsageProducer(); } catch (e) { warn("install greeting usage producer", e); }
    try { installUsageOverride(); } catch (e) { warn("install usage override", e); }
    const reinstallUsage = () => {
      bridge.usageInstalled = false;
      try { installUsageOverride(); } catch (e) { warn("reinstall usage override", e); }
    };
    if (document.readyState !== "complete") {
      window.addEventListener("load", reinstallUsage, { once: true });
    }
    boot();
  }

  // providerApi 定义在之后加载的 model-picker.js；defer 期间 readyState 可能已是
  // interactive，因此始终注册 DOMContentLoaded，并在 load 时再补一次包装。
  try { installGreetingUsageProducer(); } catch (e) { warn("install greeting usage producer", e); }
  if (typeof document !== "undefined" && document && typeof document.addEventListener === "function") {
    document.addEventListener("DOMContentLoaded", () => {
      try { installGreetingUsageProducer(); } catch (e) { warn("install greeting usage producer", e); }
    }, { once: true });
  }
  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("load", () => {
      try { installGreetingUsageProducer(); } catch (e) { warn("install greeting usage producer", e); }
    }, { once: true });
  }

  // Each chip owns its upload state and promise. Retrying reuses the original
  // File without moving an in-flight upload into a different message.
  // 保留 10MB 上限/后端 detail 等具体原因；只展示单行有限长度文案，不带响应其他字段。
  function uploadErrorDetail(error, fallback) {
    var raw = error && error.message ? String(error.message) : "";
    raw = raw.replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim();
    if (raw.length > 240) raw = raw.slice(0, 240) + "…";
    if (!raw) raw = fallback ? String(fallback) : "未知错误";
    try { return t(raw); } catch (_) { return raw; }
  }
  function beginAttachmentUpload(item, file) {
    if (!item || !file) return;
    item.file = file;
    item.error = null;
    item.path = "";
    item.state = "uploading";
    item.promise = (async () => {
      if (file.size > 10_000_000) throw new Error(t("文件超过 10MB 上限"));
      const form = new FormData();
      form.append("file", file, file.name || "file");
      if (!item.image) form.append("kind", "attachment");
      const response = await fetch("/api/uploads", { method: "POST", body: form });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok || !payload.path) throw new Error(payload.detail || response.statusText);
      item.path = String(payload.path);
      item.state = "ready";
      if (item.objectUrl) {
        try { URL.revokeObjectURL(item.objectUrl); } catch (_) { /* ignore */ }
        item.objectUrl = null;
      }
    })().catch(error => {
      item.error = error;
      item.state = "error";
      warn("upload", error);
      const detail = uploadErrorDetail(error, "未知错误");
      say(t(item.image ? "图片上传失败：{detail}" : "附件上传失败：{detail}", { detail }));
    }).finally(() => {
      if (typeof window.renderReferences === "function") window.renderReferences();
    });
    item.retry = () => {
      if (!item.file) return;
      if (item.objectUrl == null) {
        try { item.objectUrl = URL.createObjectURL(item.file); } catch (_) { /* ignore */ }
      }
      beginAttachmentUpload(item, item.file);
      if (typeof window.renderReferences === "function") window.renderReferences();
    };
  }

  document.addEventListener("budian-files", (event) => {
    const refs = A.refs;
    if (!Array.isArray(refs)) return;
    for (const file of event.detail || []) {
      const item = { name: file.name, image: /\.(png|jpe?g|gif|webp)$/i.test(file.name) && (/^image\/(png|jpeg|gif|webp)$/i.test(file.type || "") || !file.type), attachment: true, state: "uploading", file, path: "", error: null, objectUrl: null };
      if (item.image) {
        try { item.objectUrl = URL.createObjectURL(file); } catch (_) { /* ignore */ }
      }
      refs.push(item);
      beginAttachmentUpload(item, file);
    }
    if (typeof window.renderReferences === "function") window.renderReferences();
  });

  /* ---------------- 定时任务面板 ---------------- */
  let schedulePanel = null;
  let schedulePanelAnchor = null;
  let scheduleListRequest = 0;
  let scheduleFormOpen = false;

  function closeSchedulePanel(restoreFocus) {
    const anchor = schedulePanelAnchor;
    scheduleListRequest += 1;
    scheduleFormOpen = false;
    if (schedulePanel) { schedulePanel.remove(); schedulePanel = null; }
    schedulePanelAnchor = null;
    if (restoreFocus && anchor && typeof anchor.focus === "function") {
      anchor.focus({ preventScroll: true });
    }
  }

  function positionSchedulePanel() {
    if (!schedulePanel) return;
    const margin = 8;
    const anchor = schedulePanelAnchor;
    const rect = anchor && anchor.getBoundingClientRect
      ? anchor.getBoundingClientRect()
      : { left: margin, top: window.innerHeight - 48, bottom: window.innerHeight - 28 };
    const width = schedulePanel.offsetWidth || 260;
    const height = schedulePanel.offsetHeight || 180;
    const left = Math.max(margin, Math.min(rect.left, window.innerWidth - width - margin));
    let top = rect.bottom + 6;
    if (top + height > window.innerHeight - margin) {
      const above = rect.top - height - 6;
      top = above >= margin ? above : Math.max(margin, window.innerHeight - height - margin);
    }
    schedulePanel.style.left = Math.round(left) + "px";
    schedulePanel.style.top = Math.round(top) + "px";
  }

  function scheduleCadence(row) {
    if (row.kind === "hourly") {
      const hours = Number(row.interval_hours) || 1;
      const minute = Number(row.at_minute) || 0;
      return t("每 {n} 小时（{time}）", { n: hours, time: ":" + String(minute).padStart(2, "0") });
    }
    if (row.kind === "interval") {
      const seconds = Number(row.interval_seconds) || 0;
      if (seconds % 86400 === 0) return t("每 {n} 天", { n: seconds / 86400 });
      if (seconds % 3600 === 0) return t("每 {n} 小时", { n: seconds / 3600 });
      return t("每 {n} 分钟", { n: Math.max(1, Math.round(seconds / 60)) });
    }
    const at = String(row.at_time || "");
    if (!row.days) return t("每天 {at}", { at });
    const names = { "1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "日" };
    const days = String(row.days).split(",").map((part) => names[part] || part).join("、");
    return t("每周{days} {at}", { days, at });
  }

  function scheduleTimeText(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return String(iso || "");
    const now = new Date();
    const sameDay = date.toDateString() === now.toDateString();
    const time = String(date.getHours()).padStart(2, "0") + ":" + String(date.getMinutes()).padStart(2, "0");
    return sameDay ? time : (date.getMonth() + 1) + "/" + date.getDate() + " " + time;
  }

  function scheduleRowNode(row) {
    const enabled = Number(row.enabled) === 1;
    const item = document.createElement("div");
    item.className = "schedule-row" + (enabled ? "" : " paused");
    const info = document.createElement("div");
    info.className = "schedule-info";
    const title = document.createElement("strong");
    title.textContent = String(row.title || t("未命名"));
    const meta = document.createElement("span");
    meta.textContent = scheduleCadence(row) + " · "
      + (enabled ? t("下次 {time}", { time: scheduleTimeText(row.next_run_at) }) : t("已暂停"));
    info.append(title, meta);
    const actions = document.createElement("div");
    actions.className = "schedule-actions";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.dataset.schedule = "toggle";
    toggle.dataset.id = String(row.id || "");
    toggle.dataset.enabled = enabled ? "1" : "0";
    toggle.textContent = enabled ? t("暂停") : t("恢复");
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "danger";
    remove.dataset.schedule = "delete";
    remove.dataset.id = String(row.id || "");
    remove.textContent = t("删除");
    actions.append(toggle, remove);
    item.append(info, actions);
    return item;
  }

  function scheduleFormField(labelText, control) {
    const field = document.createElement("label");
    field.className = "schedule-field";
    const label = document.createElement("span");
    label.textContent = labelText;
    field.append(label, control);
    return field;
  }

  function scheduleInput(name, type, placeholder) {
    const input = document.createElement("input");
    input.name = name;
    input.type = type;
    input.autocomplete = "off";
    if (placeholder) input.placeholder = placeholder;
    return input;
  }

  function showScheduleFormError(form, text) {
    const error = form.querySelector(".schedule-form-error");
    if (!error) return;
    error.textContent = text || "";
    error.hidden = !text;
  }

  function syncScheduleForm(form) {
    const mode = form.elements.frequency.value;
    form.querySelectorAll("[data-schedule-mode]").forEach((node) => {
      const modes = String(node.dataset.scheduleMode || "").split(/\s+/);
      node.hidden = !modes.includes(mode);
    });
  }

  function readScheduleForm(form) {
    const values = new FormData(form);
    const title = String(values.get("title") || "").trim();
    const prompt = String(values.get("prompt") || "").trim();
    const mode = String(values.get("frequency") || "daily");
    if (!title) return { error: t("请填写名称") };
    if (!prompt) return { error: t("请填写内容") };
    const payload = { title, prompt };
    if (mode === "interval") {
      const every = String(values.get("every") || "").trim().toLowerCase();
      const match = /^(\d+)\s*([smhd])$/.exec(every);
      if (!match) return { error: t("间隔要写成 30m / 2h / 1d") };
      const seconds = Number(match[1]) * { s: 1, m: 60, h: 3600, d: 86400 }[match[2]];
      if (seconds < 60) return { error: t("间隔不能小于 1 分钟") };
      if (seconds > 366 * 86400) return { error: t("间隔不能超过一年") };
      payload.every = match[1] + match[2];
    } else if (mode === "hourly") {
      const hours = Number(values.get("every_hours"));
      const minute = Number(values.get("minute"));
      if (!Number.isInteger(hours) || hours < 1 || hours > 24) {
        return { error: t("每几小时要写成 1–24 的整数") };
      }
      if (!Number.isInteger(minute) || minute < 0 || minute > 59) {
        return { error: t("分钟要写成 0–59") };
      }
      payload.every_hours = hours;
      payload.minute = minute;
    } else {
      const at = String(values.get("at") || "").trim();
      if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(at)) return { error: t("时间要写成 HH:MM") };
      payload.at = at;
      if (mode === "weekly") {
        const days = values.getAll("days")
          .map((day) => Number(day))
          .filter((day) => Number.isInteger(day) && day >= 1 && day <= 7);
        if (!days.length) return { error: t("至少选一个星期") };
        payload.days = days;
      }
    }
    return { payload };
  }

  async function submitScheduleForm(form) {
    const panel = schedulePanel;
    const stillCurrent = () => schedulePanel === panel && Boolean(form && form.isConnected);
    const parsed = readScheduleForm(form);
    if (parsed.error) { showScheduleFormError(form, parsed.error); return; }
    const submit = form.querySelector('button[type="submit"]');
    if (submit) { submit.disabled = true; submit.textContent = t("创建中…"); }
    showScheduleFormError(form, "");
    try {
      const result = await api("/api/schedules", { method: "POST", body: parsed.payload });
      if (!result.ok) {
        if (stillCurrent()) {
          showScheduleFormError(form, t("创建失败：{detail}", { detail: errText(result) }));
        }
        return;
      }
      say(t("定时任务已创建"));
      if (stillCurrent()) showScheduleList();
    } catch (error) {
      if (stillCurrent()) {
        showScheduleFormError(
          form,
          t("创建失败：{detail}", {
            detail: error && error.message ? error.message : t("网络错误"),
          }),
        );
      }
    } finally {
      if (submit && submit.isConnected) {
        submit.disabled = false;
        submit.textContent = t("创建");
      }
    }
  }

  function renderScheduleForm() {
    if (!schedulePanel) return;
    scheduleListRequest += 1;
    scheduleFormOpen = true;
    const body = schedulePanel.querySelector(".schedule-body");
    const add = schedulePanel.querySelector('[data-schedule="new"]');
    if (add) add.hidden = true;
    body.textContent = "";
    body.scrollTop = 0;

    const form = document.createElement("form");
    form.className = "schedule-form";
    form.noValidate = true;
    form.tabIndex = -1;

    const title = scheduleInput("title", "text", t("例如：每日晨报"));
    title.maxLength = 200;
    title.required = true;
    form.appendChild(scheduleFormField(t("名称"), title));

    const prompt = document.createElement("textarea");
    prompt.name = "prompt";
    prompt.rows = 2;
    prompt.maxLength = 20000;
    prompt.required = true;
    prompt.placeholder = t("到点后发给代理的内容");
    form.appendChild(scheduleFormField(t("内容"), prompt));

    const frequency = document.createElement("select");
    frequency.name = "frequency";
    [
      ["daily", t("每天")],
      ["weekly", t("每周")],
      ["interval", t("按间隔")],
      ["hourly", t("每几小时")],
    ].forEach(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      frequency.appendChild(option);
    });
    form.appendChild(scheduleFormField(t("频率"), frequency));

    const at = scheduleInput("at", "time", "");
    at.value = "09:00";
    at.step = "60";
    const atField = scheduleFormField(t("时间"), at);
    atField.dataset.scheduleMode = "daily weekly";
    form.appendChild(atField);

    const weekdays = document.createElement("div");
    weekdays.className = "schedule-field schedule-weekdays";
    weekdays.dataset.scheduleMode = "weekly";
    const weekdayLabel = document.createElement("span");
    weekdayLabel.textContent = t("星期");
    const weekdayList = document.createElement("div");
    weekdayList.className = "schedule-weekday-list";
    ["一", "二", "三", "四", "五", "六", "日"].forEach((name, index) => {
      const item = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.name = "days";
      box.value = String(index + 1);
      const text = document.createElement("span");
      text.textContent = t(name);
      item.append(box, text);
      weekdayList.appendChild(item);
    });
    weekdays.append(weekdayLabel, weekdayList);
    form.appendChild(weekdays);

    const every = scheduleInput("every", "text", t("30m / 2h / 1d"));
    every.value = "1h";
    const everyField = scheduleFormField(t("间隔"), every);
    everyField.dataset.scheduleMode = "interval";
    form.appendChild(everyField);

    const hourly = document.createElement("div");
    hourly.className = "schedule-pair";
    hourly.dataset.scheduleMode = "hourly";
    const hours = scheduleInput("every_hours", "number", "");
    hours.min = "1";
    hours.max = "24";
    hours.value = "1";
    hours.inputMode = "numeric";
    const minutes = scheduleInput("minute", "number", "");
    minutes.min = "0";
    minutes.max = "59";
    minutes.value = "0";
    minutes.inputMode = "numeric";
    hourly.append(scheduleFormField(t("每几小时"), hours), scheduleFormField(t("分钟"), minutes));
    form.appendChild(hourly);

    const error = document.createElement("p");
    error.className = "schedule-form-error";
    error.setAttribute("role", "alert");
    error.hidden = true;
    form.appendChild(error);

    const actions = document.createElement("div");
    actions.className = "schedule-form-actions";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "schedule-cancel";
    cancel.dataset.schedule = "cancel";
    cancel.textContent = t("取消");
    const create = document.createElement("button");
    create.type = "submit";
    create.className = "schedule-submit";
    create.textContent = t("创建");
    actions.append(cancel, create);
    form.appendChild(actions);

    body.appendChild(form);
    syncScheduleForm(form);
    form.focus({ preventScroll: true });
    form.addEventListener("change", (event) => {
      if (event.target !== frequency) return;
      syncScheduleForm(form);
      positionSchedulePanel();
    });
    positionSchedulePanel();
  }

  function showScheduleList() {
    if (!schedulePanel) return;
    const body = schedulePanel.querySelector(".schedule-body");
    scheduleFormOpen = false;
    const request = ++scheduleListRequest;
    const add = schedulePanel.querySelector('[data-schedule="new"]');
    if (add) add.hidden = false;
    body.textContent = "";
    const loading = document.createElement("p");
    loading.className = "schedule-empty";
    loading.textContent = t("正在读取…");
    body.appendChild(loading);
    if (add && !add.hidden) add.focus({ preventScroll: true });
    positionSchedulePanel();
    loadSchedules(request);
  }

  async function loadSchedules(request) {
    if (!schedulePanel || scheduleFormOpen) return;
    const body = schedulePanel.querySelector(".schedule-body");
    if (!body) return;
    const token = request === undefined ? ++scheduleListRequest : request;
    let result;
    try {
      result = await api("/api/schedules");
    } catch (error) {
      warn("load schedules", error);
      result = { ok: false, status: 0, data: null };
    }
    if (!schedulePanel || !body || token !== scheduleListRequest || scheduleFormOpen) return;
    body.textContent = "";
    if (!result || !result.ok || !result.data) {
      const failed = document.createElement("p");
      failed.className = "schedule-empty";
      failed.textContent = t("读取失败，请稍后重试");
      body.appendChild(failed);
      positionSchedulePanel();
      return;
    }
    const rows = Array.isArray(result.data.schedules) ? result.data.schedules : [];
    if (!rows.length) {
      const empty = document.createElement("p");
      empty.className = "schedule-empty";
      empty.textContent = t("还没有定时任务");
      body.appendChild(empty);
      positionSchedulePanel();
      return;
    }
    rows.forEach((row) => body.appendChild(scheduleRowNode(row)));
    positionSchedulePanel();
  }

  async function openSchedulePanel(anchor) {
    if (schedulePanel) { closeSchedulePanel(false); return; }
    schedulePanelAnchor = anchor || null;
    const panel = document.createElement("div");
    panel.className = "popover schedule-popover";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", t("定时任务"));
    panel.tabIndex = -1;
    const head = document.createElement("div");
    head.className = "schedule-head";
    const label = document.createElement("strong");
    label.textContent = t("定时任务");
    const tools = document.createElement("div");
    tools.className = "schedule-head-actions";
    const add = document.createElement("button");
    add.type = "button";
    add.className = "icon-btn schedule-add";
    add.dataset.schedule = "new";
    add.setAttribute("aria-label", t("新建定时任务"));
    add.title = t("新建定时任务");
    add.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';
    const close = document.createElement("button");
    close.type = "button";
    close.className = "icon-btn";
    close.dataset.schedule = "close";
    close.setAttribute("aria-label", t("关闭"));
    close.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
    tools.append(add, close);
    head.append(label, tools);
    const body = document.createElement("div");
    body.className = "schedule-body";
    panel.append(head, body);
    document.body.appendChild(panel);
    schedulePanel = panel;
    positionSchedulePanel();
    panel.addEventListener("click", async (event) => {
      const button = event.target && event.target.closest ? event.target.closest("[data-schedule]") : null;
      if (!button) return;
      const action = button.dataset.schedule;
      if (action === "close") { closeSchedulePanel(true); return; }
      if (action === "new") { renderScheduleForm(); return; }
      if (action === "cancel") { showScheduleList(); return; }
      const id = button.dataset.id;
      if (!id) return;
      if (action !== "toggle" && action !== "delete") return;
      let result;
      try {
        if (action === "toggle") {
          result = await api("/api/schedules/" + encodeURIComponent(id), {
            method: "PATCH",
            body: JSON.stringify({ enabled: button.dataset.enabled !== "1" }),
          });
        } else {
          result = await api("/api/schedules/" + encodeURIComponent(id), { method: "DELETE" });
        }
      } catch (error) {
        warn("schedule action", error);
        say(t("操作失败：{detail}", { detail: error && error.message ? error.message : t("网络错误") }));
        if (schedulePanel === panel) await loadSchedules();
        return;
      }
      if (!result || !result.ok) {
        say(t("操作失败：{detail}", { detail: errText(result) }));
      }
      if (schedulePanel === panel) await loadSchedules();
    });
    panel.addEventListener("submit", (event) => {
      const form = event.target.closest(".schedule-form");
      if (!form) return;
      event.preventDefault();
      submitScheduleForm(form);
    });
    showScheduleList();
    panel.focus({ preventScroll: true });
  }

  window.openSchedulePanel = openSchedulePanel;
  document.addEventListener("click", (event) => {
    if (schedulePanel && !event.target.closest(".schedule-popover") && !event.target.closest('[data-do="schedules"]')) {
      closeSchedulePanel();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (!schedulePanel || event.key !== "Escape" || event.isComposing) return;
    event.preventDefault();
    event.stopPropagation();
    closeSchedulePanel(true);
  }, true);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { startBridge(); }, { once: true });
  } else {
    startBridge();
  }
})();
