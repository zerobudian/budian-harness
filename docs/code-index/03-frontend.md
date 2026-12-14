# 前端代码索引（dist/ · 零构建静态文件）

> 范围：`dist/` 下 8 个 JS + 3 个 CSS + `index.html`（共 12 个文件，约 12.7k 行）。无打包、无模块系统，全部是 classic script（`defer`），
> 靠**全局词法绑定 + 函数声明挂 window** 互相通信。所有行号来自 2026-12-14 工作树（未提交改动已包含）。

## 0. 加载顺序与壳层（index.html，101 行）

| 关键位置 | 内容 |
|---|---|
| `index.html:9-11` | 三个 CSS：ui.css（`?v=20261214g`）/ model-picker.css（`?v=20261214u`）/ session-stats.css（`?v=20261214c`）——三者各自独立版本号，改哪个 bump 哪个 |
| `index.html:12-20` | **defer 顺序即依赖顺序**：i18n → slash-commands → session-stats → app.js → api-bridge → model-picker → greeting → settings-page → xiaolan-ui |
| `index.html:23-88` | `.app`：侧栏(24)、顶栏(38)、stage/feed(49-50)、home(51-53)、composer-area(54-77)、右栏 inspector(80-86)、scrim(87) |
| `index.html:89-92` | `#settingsPage` 整页视图（与 `.app` 互斥隐藏） |
| `index.html:93` / `94-95` / `96` / `98` | onboarding、`#attachment`、`#folder`(webkitdirectory)、`#popover`、`#dialog` |

顺序敏感点：`app.js` 先定义 `send/newSession/renderStrip/configFor`，`api-bridge.js`（742-763）与 `model-picker.js`（165-179）
**重新赋值**这些全局函数绑定来劫持行为；`settings-page.js` 虽最后加载，但其 `handleSettingsPageAction` 由 app.js 在点击时
`typeof` 探测（app.js:2172-2173），因此跨文件调用是「加载后仍安全」的。

## 1. i18n.js（139 行）

- **职责**：运行时翻译 + 整页语言切换 + 输入框草稿跨 reload 恢复。
- **window 暴露**：`budianLang`(29)、`i18nRegister`(31)、`t`(51)、`setBudianLang`(65)、`__budianI18nDictSize`(78)。
- **初始化副作用**：读 `localStorage['budian-lang']`(13) → 立即 `applyDocumentLang()`(27)；`restoreDraft()`(136) 从
  `sessionStorage['budian-draft']` 回填 `#prompt`；`DOMContentLoaded` → `applyStaticI18n()`(138)，仅在 en 时替换
  `data-i18n / -text / -placeholder / -aria / -title / -content` 六类属性(87-124)。
- **规则**：先注册者优先（37），所以 app.js 的基础文案不会被后加载的 bridge 覆盖；`t()` 任何异常都回退原文(59-62)。
- 已知限制：静态替换只跑一次（reload 语义，75），所有动态节点必须自己调 `t()`。

## 2. slash-commands.js（60 行）

- 纯数据：5 条命令 `/plan /goal /compact /model /context`(16-52)，字段 `{name,hint,hintEn,usage,acceptsArgument}`，深度 `Object.freeze`(54-57)。
- **window 暴露**：`BudianSlashCommands`(59)。无监听器、无 fetch。
- 消费方：app.js:145 `slashCommandEntries()`，缺失时用 `FALLBACK_SLASH_COMMANDS`(app.js:137-143) 兜底同 5 条。

## 3. greeting.js（80 行）

- **职责**：首页 `#greeting` 的分时段文案（中文定稿 + 英文版），带 10% 概率彩蛋。
- **window 暴露**：仅函数声明 `greetingForTime`(27)、`refreshGreeting`(50)（`greetingTokens` 是 `let`，不挂 window）。
- **初始化副作用**：`refreshGreeting()` 立即执行(75)；`setInterval(…,60000)` 每小时整点换文案(77-80)；
  三个 document 监听：`budian:usage`(61)、`click[data-do=new|home]`(68)、`budian:language`(74)。
- **死代码警告**：全仓库没有任何地方派发 `budian:usage` / `budian:language`（grep 只命中这两个监听）→
  token 阈值彩蛋与语言彩蛋永不触发，见风险 1。

## 4. session-stats.js（282 行）

- **职责**：对话统计卡（右栏 tab 与浮窗共用），自带 REST 读取，不依赖 app.js 私有变量。
- **window 暴露**：`BudianSessionStats = {mount, formatTokens, formatDuration}`(277-281)。
- **mount(153)**：`shellMarkup()`(113) 一次性 innerHTML → 收集 `[data-stat]` 槽位(169) → `load()`(237) →
  返回 `{element, refresh, close, destroy}`(274)。`close()` 派发 `budian:session-stats-close`(258)。
- **副作用**：仅 mount 时 `fetch /api/sessions/{id}/stats`(150)；**自身没有定时器**，轮询由 app.js:1825 驱动。
- 兼容层：`normalizePayload`(88) 同时吃 JSON / Response / `{ok,data}`；`percentOf`(63) 兼容 0-1 与 0-100。
- 小瑕疵：`setText('files',…)` 重复写两遍(202-203)。

## 5. model-picker.js（403 行）

- **职责**：模型/供应商弹层、思考强度滑杆（含 Ultra 动效）、OpenCode Go 额度条、模型条文案。
- **window 暴露**：无。全部通过**覆盖 app.js 的函数绑定**生效：`renderAppStrip=renderStrip` 后重定义(165-179)；
  `openModelPicker`(235)、`openPickerProviders`(250)、`renderQuota`(314)、`requestGoUsage`(319)、
  `handleModelPickerAction`(334)、`isGoProvider`(96)、`nativeSearchAllowed`(102)、`pickerProviders`(112)。
- **模块状态**：`providerData{mode,catalog,configured,hasKey,source,request}`(28)、`quotaCache`(29，**只有 'opencode-go' 一个键**)、
  `pickerAnchor/pickerProviderId`(30-31)。
- **初始化副作用**：`loadProviderData()` 立即执行(354) → `/api/health` → `/api/models` + `/api/providers`；
  document 级 `input`/`keydown`/`pointerdown`(356-402)；`window.resize` 关闭弹层(374)。
- 滑杆几何：`EFFORT_THUMB=32`，两端各留半档保证圆点/标签对齐(41-47)；指针拖拽手写跟踪(379-402)。

## 6. settings-page.js（725 行）

- **职责**：设置页四分类（基础/模型/Agents/关于）+ 首次 API 引导 + 供应商/模型 CRUD。
- **window 暴露**：无显式赋值，但函数声明（`renderSettings`274、`mountSettingsPage`283、`closeSettingsPage`302、
  `showApiSetup`659、`handleSettingsPageAction`510、`handleSettingsPageSubmit`581）都是 window 属性，供 app.js 调用。
- **模块状态**：`settingsDraft`/`settingsSelectedProviderId`/`settingsBusy`/`modelEditLevels`/`draggedSettingLevel`(112-118)、
  `tokenUsage`(119)、`cachePrewarm`(213)、`providerPresetDefinitions`(120)。
- **初始化副作用**：写回 `basicSettings.language`(110)；`location.hash==='#settings'` 时直接渲染(636)；
  `matchMedia` 主题监听(641-644)；**window capture 的 submit 拦截**(606)（并 `stopImmediatePropagation`）；
  `DOMContentLoaded` + 立即 `loadBasicSettingsFromBackend()`(724-725) → `/api/settings/basic`。
- 关键校验：每供应商 ≤5 模型、上下文/档位校验、`ultra` 档只存在于 UI 不落库(597-598)。
- **预设供应商**：`providerPresetDefinitions`(120) 里 deepseek / opencode-go / GLM / MiniMax / 自定义；GLM 与 MiniMax 各带
  `sites`（国内站 / 国外站），点预设后先选站，`startProviderPresetDraft` 只把站点换成 base_url，模型列表共用。
- **与 bridge 重叠**：api-bridge 也在 document capture 同步 `providerForm`(2696)，被这里的 window capture 提前终止 →
  providerForm 实际只走本文件的 `saveSettingsProvider`(473)；modelForm 才是桥的路径。

## 7. app.js（2639 行，主 UI）

### 7.1 职责与全局命名空间

- **职责**：整个静态界面：会话列表、对话渲染、输入区、右栏、菜单/弹层、demo 运行模拟。
- **显式 window 赋值**：`window.fetch` 包装(179，仅观察 `POST /api/sessions/*/messages` 回包抓 run_id)、
  `answerInnerHTML`(1031)、`applyModelSelection`(2114)、`openStatsFloat`(1900)、`openInspector`(1908)、
  `refreshSessionStats`(1909)。
- **函数声明**（自动成为 window 属性）= 跨文件 API：`renderFeed`(1084)、`renderStrip`(1295)、`toast`(392)、
  `menu`(1911)、`dialog`(403)、`send`(2119)、`newSession`(337)、`configFor`(328)、`renderQueue`(367)、
  `renderReferences`(2364)、`updateSendControl`(1253)、`startRunClock`(1171)、`stopRunClock`(1175)…
- **`let/const` 顶层绑定**（**不是** window 属性，只能按标识符访问）：`sessions`(120)、`files`(114)、`active`(133)、
  `providers`(389)、`model/effort/efforts`(134,390)、`queue/refs`(133)、`busy`(133)、`tasks`(190)、`goalText/goalActive`(191-192)。
  api-bridge 的 `A` 访问器正是靠 `typeof sessions` 这种保护的 getter/setter 读写它们。
- **初始化副作用**：主题（localStorage / `prefers-color-scheme`，3-5）；`#prompt` 的 input/keydown(2512,2527)；
  document 级 click(2170)/toggle(2333,2605)/submit(2370)/change(2458)/keydown(2531)/drag\*(2563-2604)/resize×2(2630-2631)/
  visibilitychange(2621)；两侧拖拽手柄 pointerdown 循环(2590-2600)；末尾 `icons();renderFeed();updateDrawers();`(2636) +
  `startApplication()`(2639)（1.5s/180ms 后进入引导或主界面，2059-2073）。

### 7.2 状态模型（谁写 / 谁读）

| 结构 | 字段 | 写 | 读 |
|---|---|---|---|
| `sessions[]` | `id,name,workspace,workspaceShort,pin,archived,messages[],demo?,agents[],goal?,plan?,hasPlan?,contextTokens,contextDetails,backend?` | app.js `newSession`(337)、bridge `toLocalSession`(403)/`applySessions`(446)/各事件 case | `renderSessions`(422)、`renderFeed`(1084)、`current()`(391) |
| `messages[]` user | `role,text,ts,id?,seq?,synthetic?,injection?,goalContinuation?,commandResult?` | app.js `send`(2163)、`appendLocalCommandReceipt`(2117)、bridge `sendImpl`(916-917) | `renderMessageTurns`(1045) |
| `messages[]` assistant | `role,text,tools[],streaming?,id?,seq?,runId?,runStatus?,runDurationMs?,usage?,reasoning?,reasoning_tokens?,finishReason?,model?,agents[]` | bridge `ensureAssistant`(1179)、`run.status`(1471)、`assistant.message`(1561)、`markLastTurnFinished`(1347) | 渲染同上 + `changedFileStats`(1370) |
| `steps[]` = `message.tools` | tool：`type:'tool',id,callId?,kind(read/modify/shell/tool),label,status(running/done/stopped/error),file?,command?,runId?,diff{path,plus,minus}?,durationMs?,output?,shellOutput?,exitCode?,background{status,shellId,error,outputLoading}?,open?`；thinking：`type:'thinking',id,seconds,active,reasoning?,startedAt?` | bridge `upsertCallStep`(1138)、`tool.result`(1614)、`file.changed`(1629)、`startThinking`(1218)；app.js `backgroundShell`(553) | `renderRunTrace`(632)、`traceStats`(604)、`findToolStep`(463) |
| `agents[]` | `id,agent_id,name,status,description,permission,started_at,ended_at,messages[]`；`msg.agents` 为同构镜像 | bridge `agent.spawned`(1766)、`agent.completed/failed/killed`(1811) | `collectCurrentAgents`(284)、`turnAgentCards`(264)、`agentsContents`(1785) |
| `files{name}` | `path,plus,minus,lines[]`（或 `patch`，或 `absolutePath`） | bridge `file.changed`(1636)；demo 常量(114-119) | `renderFileDiff`(762)、`diffForStepFile`(1360)、`changedFileStats`(1370) |
| 其它 | `tasks[]`(190)、`contextTokens`(193)、`sessionRunContext` Map(161)、`agentThreads` Map(1543)、`renderedTraceState` Map(152) | — | — |

### 7.3 渲染管线

`renderFeed()`(1084) →
① 视图判定 `sameView/follow`(1086-1087)，切换会话时清空 `cotExpandedStep/cotCollapsedSteps/agentOverview`(1090)；
② 快照 `readTraceView`(791)（展开态 + 每个滚动容器位置）与焦点 key `traceFocusKey`(823)(1092)；
③ 组装：demo 固定内容(1102-1106) + `renderMessageTurns()`(1045)；
④ `conversation.innerHTML=html`(1110) → `restoreTraceView`(803)(1111) → `syncAgentClock`(303)(1112) → 焦点还原(1113) →
   `renderTimeline`(1135) → 绑定 `$('feed').onmouseup` 选区引用(1116) → `updateSendControl`(1253) →
   `renderSessions`(422)/`renderStrip`(1295)/`renderInspector`(1601) → 滚动到底(1126)。

`renderMessageTurns()`(1045)：按 `role==='user'` 切 turn，非 user 归上一 turn →
user 三态（`commandResult` 胶囊 1059 / `synthetic|injection` 系统行 1060 / 普通气泡 1063）→
assistant 段把本 turn 所有 `tools` 合并成一条轨迹：`renderRunTrace({...},traceKey)`(1071) →
`answerMarkup`(1026)+`finishReasonNote`(1015) 逐条答案(1072-1075) → 交付物卡 `deliverableCards`(新增)：从本 turn 各 step 的 `step.deliverables` 汇总，插在答案与运行状态之间，卡片整行是 `<a download>`，指向 `GET /api/sessions/{id}/deliverables/{item}`；大小格式由 `formatFileSize` 处理（B/KB/MB/GB）。
→ 子代理卡 `mergeTurnAgents`(251)+`turnAgentCards`(264)。

`renderRunTrace()`(632)：逐 step 渲染 —— thinking 块（可展开 `reasoning`，自动展开受 `cotCollapsedSteps` 抑制，641-660）/
tool 行（`toolLabelParts`(735) 拆路径、状态四态 `失败·已停止·等待结果·完成`(657)、`deltaMarkup`(599)、
shell 卡 `renderShellBackground`(503)、运行中 shell 首次自动展开(673)）→ 汇总摘要（思考秒/思考 token、
写入/Shell/读取/搜索/工具计数，680-717）→ `<details class="trace" open>`(721-722)。
`renderToolDetails()`(749)：diff(`renderFileDiff` 762) + 命令 + 后台按钮 + shell 元信息 + 输出(`traceCode` 746) → 空态文案(760)。

### 7.4 answerInnerHTML 的 Markdown 子集与转义顺序（979）

1. 先按围栏正则 `split(/(?:^|\n)```lang\n…\n```/)`(983) 切块，产物交替为 `[text,lang,code,text,…]`；
2. 每个文本段 **先 `escapeHTML`**(994)，绝不对原文拼标签；
3. `mdBlockLines`(936)：GFM 表格（需下一行是 `| --- |` 分隔，`mdTableSeparator` 921；`mdTableMarkup` 930 生成
   `<div class="md-table-wrap"><table>`）→ `#`~`####` 标题(954) → `-/*/•` 列表(956) → `1. / 1、 / 1)` 有序列表(958) → 其余逐行 `mdInline`；
4. `mdInline`(911)：行内 code 先用 `\u0000N\u0000` 占位(913) → `**粗**` → `*斜*` → `[t](http(s)://…)`
   （只放行 http/https + `rel="noopener noreferrer"`）→ 还原为 `<code class="md-code-inline">`；
5. 之后才做 `@文件` 替换(998-999)：`(^|[\s(（【])@([\w./\-]+\.[A-Za-z0-9]{1,10})`(981) → `<strong class="file-reference">`；
6. 围栏语言为 `budian-harness-visualui` 时走 `vuiUiBlock`(901)/`vuiRender`(838) 的**第二套渲染器**：
   `stack/row/text/metric/callout/steps/compare/chart(bar|hbar|line|donut)`，全部字符串过 `vuiEscape`(835)、数字 `vuiNum`(836)；
7. 段落按 `\n{2,}` 切分成 `<span class="answer-p">`(994,998)；代码块 `codeBlockMarkup`(971) 带语言标签 + 复制按钮。

### 7.5 关键交互入口

| 交互 | 入口（app.js:行号） |
|---|---|
| 斜杠命令 | `#prompt` input(2512) → `slash` case(2327) → `send`(2119)：`/model`(2126,`resolveSlashModelArgument` 2083)、`/context`(2139)、`/goal`(2148→`goalDialog` 2035)、`/plan`(2149 本地写 plan.md + 审批卡)、`/compact|/压缩`(2160→`compressContext` 382) |
| @引用 | input(2512) 匹配 `@(\S*)$` → `renderReferenceSuggestions`(2495) → `reference` case(2328) push `refs` → `renderReferences`(2364) |
| 上传 | `attach`(2292)/`attach-local`(2293) → `#attachment` change(2476) → `budian-files` → bridge(2937)；拖拽 2563-2604 |
| 审批 | `permission`(2274)、`approval-demo` 监听(2369)、`approve-tool/reject-tool`(2324-2325)；真实审批在 bridge `renderApproval`(2117) |
| 队列 | `send` 忙时 push(2120) → `renderQueue`(367) → `edit-queue/remove-queue`(2202-2203) → bridge 拦截(694) |
| Goal | `goalContents`(1446)、`postGoalAction`(1430)、`patchSession`(1416)、`bridgeGoalSid`(1396)、`ensureGoalTicker`(1272)、`goalForm` submit(2404) |
| 子代理卡 | `turnAgentCards`(264)、`agentLaunches`(208)、`agentsContents`(1785)、`loadAgentOverview`(1726)、`loadAgentThread`(1553)、`kill-agent`(2253)、`agentForm`(2428) |
| 统计浮窗 | `stats-open`(2234)/`inspector-tab`(2233) → `openStatsFloat`(1861)、`positionStatsFloat`(1874)、`closeStatsFloat`(1856)、`syncSessionStats`(1833)、轮询 `startSessionStatsPolling`(1825) |

## 8. api-bridge.js（2971 行，后端接缝）

### 8.1 职责 / 全局 / 初始化

- **职责**：把冻结的静态原型接到 REST + WebSocket；**只覆盖 `window.send`/`window.newSession` 并原地改 app.js 脚本级状态**。
- **window 暴露**：`__budianApiBridge`(149)、`send`(742)、`newSession`(753)、`refreshGoUsage`(2824)、
  `__budianApiBridgeDebug`(2883，含纯函数 + 只读 state)、`t` 兜底(147)。
- **桥状态 `bridge`**(190-228)：`sessions: Map<sid,meta>`、`queueIds`、`pendingUsers`、`pendingImages`、`thinkingSteps`、
  `models/defaultModel`、`providerIds/providerProtocols/modelMeta`、`ws/wsSessionId/reconnectTimer/reconnectDelay`、
  `renderTimer/paintTimer/paintMessage`、`interactionSheet/interactionResume`。
- **A 访问器**(161-188)：全部 `try/catch` 的 getter/setter，读不到时返回 null/undefined 并回退原 UI。
- **启动副作用 `boot()`(471)**：`/api/health` → `Promise.all([/api/models,/api/sessions,/api/providers])` →
  `applyBackendProviders`(2443)+`applyModelCatalog`(2485) → `applySessions`(446) → `installOverrides`(741) →
  强制 `isHome=true`(532) → `connectWS`(598) → `refreshQueue`(674) →
  **`setInterval(…,400)` watcher**(537-551：跟随 `active` 切会话 + 检测可见交互会话)。
  也在加载时清掉遗留 `localStorage['budian-api-token']`(151)。
- **WS**：`/ws/sessions/{id}?after=lastSeq`(608)；断线指数退避 1.2s→×1.6→封顶 10s(588-596)；4401/4404 不重连(626-629)。
- **节流**：`scheduleRender`(338, 50ms 合并)、`paintStream`(1299, 70ms)、`scheduleRunFinished`(1335, 320ms)、
  `scheduleQueueRefresh`(683, 50ms)。

### 8.2 handleEvent 事件流（1383；seq 去重仅认 number，1386-1392）

| 事件（case 行号） | 写入的内存结构 | 触发渲染 |
|---|---|---|
| `session.created`(1397) | `session.name` | `scheduleRender(30)` |
| `user.message`(1404) | `pendingUsers` 配对→`msg.id/seq`(1417-1423) 或新 `messages[]`；`commandResult` 时调 `applyRunModel`、`openInspector('stats')` | `scheduleRender(30)`、`scheduleQueueRefresh` |
| `run.started`(1459) | `meta.activeRunId`；`applyRunModel(model,effort)` | `setBusy(true)`、`startClock`、`scheduleRender(20)` |
| `run.status`(1471) | 建/取 assistant msg、`meta.lastAssistant/lastThinkingMessage`、`startThinking` | `scheduleRender(20)` |
| `assistant.reasoning.delta`(1495) | `message.tools[think-*].reasoning` 追加 | 已展开则原地 `textContent`+滚底，否则 `scheduleRender(60)` |
| `assistant.delta`(1530) | `meta.stream`、`message.text` 追加、`finishThinking` | `setBusy(true)`、`paintStream`(1299) |
| `assistant.message`(1561) | `message.text/usage/reasoning/_tokens/finishReason`、`tool_calls`→`upsertCallStep`、`meta.stream.delete` | `scheduleRender(20)` |
| `tool.call`(1604) | `ensureAssistant`(1179) + `upsertCallStep`(1138)，`stepIndex` 索引 | `scheduleRender(20)` |
| `tool.result`(1614) | `step.status/durationMs/output`（截断 20000 字符） | `scheduleRender(20)` |
| `deliverables.presented`(1641) | `step.deliverables`（按 `tool_call_id` 挂到步骤）+ `session.deliverables` | `scheduleRender(20)` |
| `file.changed`(1629) | `files[path]={path,plus,minus,lines}`；`step.kind='modify'+diff` 或补一条 modify step | `scheduleRender(20)` |
| `context.updated`(1679) | `contextTokens`、`session.contextTokens/contextDetails` | `renderStripSafe`(353) |
| `context.compacted`(1694) | — | `renderStripSafe` + toast |
| `approval.requested`(1702) | `refreshInteractions(sid,'approval')` | `renderInteractions` |
| `approval.resolved`(1707) | `forgetInteraction` | `scheduleRender(30)` |
| `question.asked`(1714) | `refreshInteractions(sid,'question')` | `renderInteractions` |
| `question.answered` / `question.timeout`(1719-1720) | `forgetInteraction` | `scheduleRender(30)` |
| `plan.updated`(1726) | `tasks[]`、`session.hasPlan/plan` | `scheduleRender(30)` |
| `goal.updated`(1742) | `goalText/goalActive/goalPaused`、`session.goal` | `renderStripSafe` + `scheduleRender(30)` |
| `goal.continued`(1756) | — | `scheduleRender(30)` |
| `goal.continuation.stopped`(1761) | — | toast |
| `agent.spawned`(1766) | `session.agents[]` + `msg.agents[]`（`attachedAgentEntry` 防重复挂卡 1804） | `scheduleRender(30)` |
| `agent.completed/failed/killed`(1811-1813) | `agents[]` 状态/`ended_at`，并同步所有 `msg.agents` | toast + `scheduleRender(30)` |
| `run.completed` / `run.interrupted`(1855-1856) | `activeRunId=null`、`finishAllThinking`、`markLastTurnFinished`(1347)、`finalizeStreams`(1367) | `setBusy(false)`、`stopClock`、`scheduleRunFinished` |
| `run.failed`(1875) | 同上（不 mark 完成状态） | 错误 toast + `scheduleRunFinished` |
| `run.cancelled`(1890) | 同上 + `refreshInteractions` | toast + `scheduleRunFinished` |
| `default`(1907) | — | — |

### 8.3 审批 / 提问（只能走 REST）

`visibleInteractionSession`(1979) → `refreshInteractions`(1986，拉 `/api/approvals|/questions?session_id=`，带 dirty 重入保护) →
`renderInteractions`(2039) 把 `.bridge-sheet` 插在 `#composer` 之前（Esc/× = `deferInteraction` 2048，保留「返回待处理」按钮）→
`renderApproval`(2117，动作白名单 `allow/allow_always/deny` 1914-1918)、`renderQuestion`(2161，分页 `state.page/furthest/drafts`、
自定义输入、跳过语义 2229-2241) → `submitInteraction`(2247) `POST /api/approvals/{id}` 或 `/questions/{id}/answer`。
样式由 `ensureSheetStyle`(1923) 在首次使用时注入一次 `<style id="bridge-sheet-style">`。

### 8.4 供应商 / 模型 / 额度

`mapProvider`(2329) → `writeModelConfigs`(2364) → `refreshEffortsFromConfig`(2378) → `applyRunModel`(2397，优先转交
`window.applyModelSelection`) → `applyBackendProviders`(2443) / `applyModelCatalog`(2485，给 `max` 追加 UI-only `ultra`) →
`buildProviderBody`(2544，落库前过滤 `ultra`) → `syncProviderNow`(2600) / `patchProviderEnabled`(2628) /
`deleteProviderOnBackend`(2640) / `reconcileProviderAction`(2654)；订阅钩子：submit capture(2696)、click capture(2730)。
额度：`installUsageOverride`(2769) 覆盖 `window.refreshGoUsage`，`GET /api/usage` 写入 `quotaCache`。

### 8.5 上传与文件预览

`budian-files` 监听(2937)：每个 chip 自带 `item.promise`（>10MB 抛错，`POST /api/uploads`，非图片带 `kind=attachment`）。
图片直出：click capture(2858) 命中 `data-do=file|open-side-diff` 且扩展名为图片 → `showFilePreview`(2836) 用
`<img src="/api/files?path=…">` 覆盖 `#inspectorBody`。
生命周期：`beforeunload`(2911) 关 WS + 清 watcher；`startBridge`(2923) 先装额度覆盖，`load` 后再装一次(2925-2931)，
然后 `boot()`；`readyState==='loading'` 时等 DOMContentLoaded(2957)。

## 9. CSS 分层索引（只做结构，不逐行罗列）

| 文件 | 行数 | 管什么 | 主要「收口层」行号段 |
|---|---|---|---|
| **ui.css** | 2118 | 设计 token、三栏壳层、首页、输入框、对话/轨迹、Markdown、VisualUI、深色、手机端 | 1219-1346（首页构图/44px 触达/16px 输入/发送键/圆角/工具行字号/浏览器表面）；**1347-1660**（1-9 节整编：token·壳层·首页·输入框·排队·对话·深色·手机·焦点）；1661-1690（引导）；**1691-1926**（紧凑化 1-8 节 + 移动端底栏 1823-1925：模型名收缩、短档位、设置页细节）；**1926-2007**（阅读栏/时间戳/Markdown 字阶/链接对比度/块间距/可视化字号/空会话）；2008-2118（正文行高、长代码换行、输入框降边框、手机顶栏、代码块复制、截断提示） |
| **model-picker.css** | 2878 | **名字最误导**：除模型选择器外还承载权限菜单、上下文弹层、参考面板、轨迹/工具卡/CoT、右栏 tabs、状态胶囊、内容区、动效 | 1-265（引导/setup）；266-570（picker/权限/菜单）；571-1626（轨迹、工具卡、右栏、弹窗、思考动效）；1633-2085（picker 视觉 + 设置页供应商/档位/配额）；2101-2215（品牌蓝/流星光效）；**2216-2631**（品牌蓝收口、标签避让、节约模式、窄屏轨迹头、深色胶囊、360 及以下摘要字号）；**2632-2705**（系统行、命令回显、5 tab、统计入口）；**2706-2878**（视觉审计 26 条收口：侧栏/段落节奏/spinner/底栏渐隐/暗色右栏/输入框聚焦/权限色/tab 条/发送键/输入框边界） |
| **session-stats.css** | 311 | 统计卡：卡片、两列折行、窄屏、浮窗变体、紧凑浮窗、触屏命中 | 72-195（两列/四列切换）；196-217（窄屏两列）；**218-311**（浮窗 218-270、紧凑 271-302、数字不省略 303-307、关闭键 40px 308-311） |

**为什么会有这么多覆盖层**：零构建 + 不允许改 HTML 结构（bridge 承诺「不改 app.js / ui.css」）→ 每轮视觉修订与
审计修复都只能在文件尾部追加**同特异性或更高特异性**规则，用「加特异性 + 重置」代替改原规则；且 ui.css 与
model-picker.css 的历史职责是串的（多数主界面样式在 model-picker.css 里），所以真正的收口必须落在文件末尾。
修改样式时的正确姿势：先确认目标规则在哪个文件、哪一层，再在**最后一层**追加，否则会被后面的收口层反向覆盖。

## 10. 风险与陷阱（按严重度）

1. **死事件 + 永不清理的定时器**：`budian:usage`(greeting.js:61) 与 `budian:language`(greeting.js:74) 全仓库**没有任何派发方**，
   token 阈值彩蛋与语言彩蛋是死代码；`setInterval(…,60000)`(greeting.js:77) 永不 `clearInterval`。
2. **静态资源版本号漏更（缓存串号）**：`index.html:9-11` 三个 CSS 统一 `20261214c`，但 `index.html:12`(i18n `20261205a`)、
   `:17`(model-picker `20261206e`)、`:18`(greeting `20261127c`)、`:19`(settings-page `20261206c`) 仍是旧值，
   而这 4 个文件的 mtime 已到 12-12/12-13（settings-page.js 为 12-13 23:50）→ 老客户端会继续用旧 JS。
   上一个提交自称「统一版本号」，实际漏了这 4 个。
3. **额度缓存 key 不一致**：bridge `installUsageOverride`(2779-2786) 以 `provider.id` 写 `quotaCache`（app.js 默认
   `providers[1].id === 'opencode'`，app.js:389），而 model-picker 的 `quotaMarkup`(301)/`requestGoUsage`(321) 硬编码读
   `'opencode-go'` → 只要后端返回的 provider id 不是 `opencode-go`，额度条永远停在「正在读取 Go 额度…」。
   同时存在两套 `/api/usage` 实现（bridge 2779、model-picker 319）。
4. **流式渲染在同 turn 第 2 条消息后失效**：`paintStreamNow`(1310) 用 `msg + session.messages.indexOf(message)` 找 DOM，
   但 turn 容器 id 是 `msg + 首个 assistant 的 index`（`renderMessageTurns` 1045）。运行时每个 step 都会新建一条
   assistant 消息 → 第 2 条起找不到节点，每次 delta 退化为 `scheduleRender` 全量重渲（66ms 级 `innerHTML` 重建）。
5. **定时器叠加**：runClock 1s(1171)、goalTick 1s(1272)、agentClock 1s(303)、`bridge.watcher` 400ms(537)、
   agentOverview 2.5s(1743)、session-stats 3s(1825)、greeting 60s(77)。其中 watcher 只靠 `beforeunload` 停，
   greeting 完全不停；`stopRunClock` 还会误清一个从未被赋值的 `liveDiffTimer`(1162)。
6. **死变量 / 死代码**：`liveDiffTimer`(1162) 只 clear 从不赋值；`filePreviews`(158)、`agentDetail`(154) 从未使用；
   `ensureGoalTicker`(1272) 每次 `renderStrip` 都会调(1325)，靠自身幂等才没有泄漏。
7. **浮窗统计不刷新**：`openStatsFloat`(1861) 只 mount 一次；`startSessionStatsPolling`(1825) 只由 `syncSessionStats`
   （要求 `tab==='stats'`）启动 → 浮窗里的数字静止在打开瞬间；关闭浮窗也不停轮询（靠 `sessionStatsVisible` 自检兜底）。
8. **Map 只增不减**：`bridge.sessions`(244) 为每个访问过的会话建 meta（msgIds/stepIndex/stream 引用消息对象），
   会话归档/删除后不清理；`agentThreads`(1543) 只在 kill/发消息后删，切会话不清；`sessionRunContext`(161) 同样不回收。
9. **`files` 键的双重身份 + 跨会话污染**：`file.changed`(1636) 以事件 `path` 为键、把绝对路径存进 `record.path`，
   同一文件可能同时存在相对/绝对两个键 → `changedFileStats`(1370) 计数虚高；`files` 从不按会话清理，
   `collectPreviewFiles`(1511) 的 `excluded` 判断会误伤其它会话的文件。
10. **上传静默丢失**：`sendImpl`(829) `if (bridge.waitingUploads) return;` 直接吞掉这次发送；chip 的
    `promise/error`(2947) 无重试，错误提示（837-838）还是硬编码英文，未走 `t()`。
11. **两套供应商保存逻辑**：settings-page 的 window capture submit(606) 用 `stopImmediatePropagation` 挡掉
    api-bridge 的 document capture(2696) → `providerForm` 只走 `saveSettingsProvider`(473)，`modelForm` 才走桥。
    改任一字段必须同时看两个文件，否则会出现「本地已改、后端未同步」。
12. **innerHTML 契约脆弱（当前无直接可利用注入）**：`answerInnerHTML` 的顺序是安全的（escape → 结构 → 行内，981/994），
    但 `dialog(title, …)`(403) 的 title **不转义**、`menu(anchor, html)`(1911) 是原样 `innerHTML`，要求**每个调用方自己 escape**；
    VisualUI 是第二套渲染器（`vuiEscape` 835，与主 Markdown 规则分开维护），新增节点类型容易漏转义；
    行内 code 占位符用 `\u0000`(913)，模型输出 NUL 字符会错位。
13. **状态双写**：计划勾选（change 2458）只改本地 `session.plan[i].status` 不回写后端，下一次 `plan.updated`
    会把它打回去；`tasks[]`(190) 同时被 demo 与事件写，语义重叠。
14. **seq 去重只认 number**(1386)：WS 若下发字符串 `seq`，整条去重分支被跳过 → 重连重放会重复消息。
15. **隐式接缝依赖加载顺序**：`send`/`newSession`/`renderStrip` 都是「函数声明被后加载脚本重新赋值」。
    `index.html:12-19` 顺序一改，桥接与 picker 的覆盖会**静默失效**（无报错，只是行为退回静态原型）。
