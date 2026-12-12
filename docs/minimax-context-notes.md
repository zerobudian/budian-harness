# MiniMax Code 上下文机制研究笔记

> 日期：2026-12-13 · 对象：`MiniMax-AI/minimax-code`（浅克隆只读源码）· 目的：提炼可借鉴的上下文工程思路
> 约定：**【核实】**＝源码或仓库文档直接可见；**【推测】**＝从代码结构反推意图，无官方文字佐证。所有引用只给路径与函数名，不整段抄源码。

---

## 0. 一句话结论

MiniMax Code 的上下文机制重点不在"更聪明的摘要算法"，而在**把前缀缓存当成一等信息来设计**：
系统提示按固定层序拼好后就冻结；每轮会变的东西（提醒、技能变更、工具清单）一律**追加到末尾**；
压缩是**一次性重建**，重建时用「共享前缀」把摘要请求本身也塞进主请求的缓存里；
压缩后的可回读性不靠"记得更多"，而靠**落盘产物 + 路径回执 + 读权限**。

---

## 1. 仓库与版本信息

| 项 | 值 |
|---|---|
| 仓库全名 | `MiniMax-AI/minimax-code`（GitHub） |
| 定位 | 终端编码 Agent（TUI / headless / ACP 三种入口），TypeScript pnpm monorepo |
| commit | `787f87af8420e55fb7f3c51e254db696e6eb3ab2`（2026-12-12，`fix(runtime): aggregate sidebar …`） |
| 默认分支 | `main` |
| 许可 | 根 `LICENSE` 为 **MIT**，署名 "MiniMax Code"；`LICENSE-STATUS.md` 说明：**第一方代码 MIT**，`third_party/sandbox-runtime` 仍为 **Apache-2.0**，Pi 派生的终端代码与模型目录保留各自原声明；根 MIT 不等于全仓文件都 MIT |
| 克隆大小 | 工作树 **128 MB**，含 `.git` **165 MB**，5738 个文件；源码归档 34.7 MB |
| 克隆方式 | `git clone --depth 1` 直连 github.com 失败 2 次（443 超时），改用镜像 `ghfast.top` 浅克隆成功；commit 与 GitHub API 的 `main` 头一致 |
| 官方文档 | `platform.minimaxi.com/docs/...`、仓库 `docs/`（含 architecture.md、技术报告 PDF） |

**为什么值得读它**：这不是玩具 demo，而是与 M2/M3 配套发布的**完整终端 coding agent**，上下文相关的取舍（95% 触发线、8 段摘要协议、工具结果外置、共享前缀压缩请求）都带着明确的产品约束痕迹。

---

## 2. 上下文分层

### 2.1 系统提示的固定层序（【核实】）

唯一装配入口：`packages/harness/src/agent-host/preparation/system-prompt/compose-system-prompt.ts`，
函数 `composeSystemPromptSections()`。顺序被硬编码为：

1. **身份层**：`persona` → `corePrompt`（其中内嵌 `addRuntimeRules()` 插入的 harness / response-style / preamble 规则，见 `runtime-rules.ts`）→ `basePrompt`；
2. `append`（宿主追加段）；
3. **指令前言**（`instructionsPreamble()`，只有真存在指令层时才渲染，避免空工作区谎称"后面有上下文"）；
4. **全局指令**（profile 级 `AGENTS.md`）；
5. **项目指令**（workspace 级 `AGENTS.md`，可多级）；
6. **环境块**（`environment-block.ts`：宿主提供的任意条目 + 规则段落，渲染成 `# Environment`）；
7. **Session Context**（仅非交互面：`surfacePrompt` + `sessionPrompt`）；
8. **记忆块**（多层，见 2.3）；
9. **Skills 目录**；
10. **子代理目录**（`subagentCatalog`）；
11. **coordinator memory**（协调者专用记忆）。

另有"整段覆写"通道：`rawSystemPrompt` 直接替代全部（仅交互主代理可用）；`keptLayers()` 逐层开关（runtimeRules / instructions / environment / memory / skills）。

**每轮重发 vs 一次性**【核实】：供应商 API 无状态，**所有消息每轮都重发**；这里的"一次性"指的是**是否在会话内保持字节不变**——上述 11 层在会话内冻结，每轮变化的内容全部走第 3 节的尾部追加通道。会话首轮写入的字节此后不再变，缓存前缀才能逐轮延长。

### 2.2 文件层与预算（【核实】）

| 层 | 文件 | 预算 | 代码 |
|---|---|---|---|
| 全局规则 | `<dataDir>/AGENTS.md` | 32 KB；超限时 `readForPrompt()` 直接返回 `undefined`（宁可不注入，也不截断成半条规则） | `local-runtime-v2/.../global-instructions.ts` |
| 项目规则 | `workspace/AGENTS.md` | 32 KB；超限时按 UTF-8 安全前缀截断，**保留 80% 位置前的最后一个换行**，并追加一段"已截断，需要时直接读源文件"的说明 | `local-runtime/src/project/instructions.ts`（`readProjectInstructions()` / `truncateProjectInstructions()`） |
| 项目规则（多级） | 从 `projectRoot` 到 `workspaceDir` 逐目录读取，**根目录在前**，不读 `projectRoot` 之上 | 每文件 32 KB | `.../preparation/static-prompt-reader.ts`（`readProjectInstructions()`） |
| 静态身份 | `prompt-base-all.md`、`prompt-base-windows.md`（仅 Windows）、`prompt-base-worker.md` | 无字节预算，缺失即抛错 | 同上 `readBasePrompt()` |
| 会话提示 | `prompt-session-root.md` / `prompt-session-branch.md`（按 `sessionType`） | 无预算 | 同上 `readSessionPrompt()` |

注意 `static-prompt-reader.ts` 里的 `LEGACY_AGENT_INSTRUCTIONS_FILE = '\x43\x4c\x41\x55\x44\x45.md'`（即 `CLAUDE.md`）——**兼容层存在但已不读**，只保留常量。

### 2.3 记忆层（【核实】）

`harness/.../system-prompt/memory-blocks.ts` 的 `composeMemoryBlocks()` 在**一个共享预算**里按序取用：

- 用户画像（USER profile）：**tail 10 KB**（`MEMORY_TAIL_INJECTION_CAP_CHARS`）；
- 每个 Agent 的规范记忆：正文 **tail 10 KB**；若正文超限且有摘要索引，再加 **head 4 KB** 的摘要（`MEMORY_SUMMARY_INJECTION_CAP_CHARS`）；
- 退役 owner 的旧记忆：共用**额外 10 KB**（`appendLegacyMemorySnapshots()`）；
- 每日摘要：**10 KB**（`DAILY_RECENT_CAP_CHARS`）；
- 总闸门：**16 KB**（`MEMORY_CONTEXT_CAP_CHARS`，`packages/shared/src/memory-context-budget.ts` 的 `createMemoryContextBudget()` 统一 `take(keep: 'head'|'tail')`，截断时写 `TRUNCATION_NOTICE`）。

**为什么这么做**【推测】：记忆是"越多越糟"的典型——超出预算的部分不会提升行为，只会挤掉工具结果。所以它被设计成**有索引、可截断、可回读**：超长时用摘要索引 + tail 而不是全量注入。

### 2.4 动态层：提醒与"窗口"（【核实】）

**(a) `<system-reminder>` 信封**
`packages/agent-modules/system-reminder/`：`wrapSystemReminderBlocks()` 把多个 block 拼进一个 `<system-reminder>`；`SystemReminderService` 用责任链（`SystemReminderRegistry` + 一批 provider：记忆、todo、后台任务、技能演进、计划提醒…）按会话状态决定本轮要不要发。
注入点：`harness/.../model-hooks/execution-reminders.ts`——**所有提醒都作为"隐藏但持久"的标记追加**，且"请求里与历史里位置一致"（`prepareTurnReminders()` 的注释：none can starve another）。

**(b) 请求级提醒钉在"开启本回合的用户消息"上**
`model-hooks/request-only-reminders.ts` 的 `createRequestOnlyReminderHook()`：只改 provider 视图，规范历史不动；并且**锚定本回合第一条用户消息**——中途 steer 进来的用户消息排在它后面，不能把提醒"拉走"，否则那条消息的字节变了，它之后的整段缓存全废。注释原文：moving it would change the bytes of the opening message and rewrite the provider prompt cache for everything after it.

**(c) 技能目录"窗口"**
`agent-tools/src/skill-catalog-window/plan.ts` + `harness/.../skill-catalog-window.ts`：
- `<available_skills>` 在一次窗口内**冻结**（`FrozenSkillCatalog`），不因技能增删改而重写系统提示；
- 窗口内发生增/删/改时，生成 `<skill-availability-update>` 通知，**追加到当前用户消息末尾**（`notice.ts`：appended to the current user message so `<available_skills>` stays as first sent），并且**每次都是完整现状**，覆盖之前所有通知；
- 窗口只在四种情况下重开（`event: 'started' | 'resynced'`，`reason: first | compaction | context-window | upstream-changed | no-state | error`）：首轮、压缩后、上下文窗口变化、目录之前的提示文本变化（`upstreamFingerprint`）。
- coordinator 会话的整段提示已冻结在 `FrozenTurnPrefixes`，故上游指纹恒为常量，永不重开。

**(d) 工具定义：延迟披露**
`config/src/mcp-tool-search-config.ts` + `agent-tools/src/mcp-disclosure/`：MCP 工具默认不内联 schema，改为 `tool_search` 渐进披露；目录默认 2,000 token（`catalogBudgetTokens`），非 PTC 回合延迟预算默认 27,500 token（`deferBudgetTokens`），`topK`、`maxSchemaTextLen` 可调。`carryAcrossCompaction` 控制"压缩前发现的工具定义是否在压缩后补发"。

### 2.5 为什么这么做

**（【推测】但证据链完整）** 他们的真实目标是让"**会话内字节稳定的前缀尽可能长**"：系统提示 11 层一次成型；动态信息一律 append（提醒、技能通知、工具目录变化）；连"工具集合变了"这种天然会破坏缓存的事件，也用"窗口"降级成一次尾部通知，而不是重写系统提示。这解释了为什么系统提示里塞了那么多层却仍然缓存友好——**层多不等于变化多**。

### 2.6 我们可借鉴什么

- 我们的系统提示已经是"冻结静态段 + 末尾 `<context-reminder>`"（`runtime.build_system_prompt()`），方向一致；差的是**技能/MCP 清单变化时会把整个系统提示重算**（`skills` / `mcp_servers` 直接进 `parts`）。
- 可以借"窗口 + 尾部通知"：系统提示里的清单冻结，变化走 reminder 的 diff（我们 `build_context_reminder` 已有这个通道）。
- 可以借"多级 AGENTS.md + 每文件 32 KB + 截断说明"：我们现在只读 workspace 一层、截断 20,000 字符且无说明。

---

## 3. 压缩与摘要

### 3.1 触发条件（【核实】）

**主触发**：`agent-modules/context-manager/src/provider-budget.ts` 的 `resolveCompactionTokenBudget()`：

- `providerInputLimit = min(95% × window, window − reserve, window − outputFloor − safetyMargin)`；
- `outputReserve = min(configuredMaxOutput, window/4)`；
- `builtInTrigger = min(providerInputLimit, floor((window − outputReserve) × 95%))`；
- 用户 `contextManagement.compactionTriggerAt` 可传**比例 (0,1] 或绝对 token 数**，**只能把触发线往下压**（`Math.min`），非法值忽略。
- 常量：`reserveTokens = 16,384`、`safetyMarginTokens = 2,048`（`context-manager/src/settings.ts`）；另有 `computeCompactionTriggerAt()` 对 MiniMax-M3 的 512K / 1M 模式固定 90%。

**检查时机**：`harness/src/compaction/automatic-context-compactor.ts` 的 `probeBeforeLlm()` / `compactBeforeLlm()`，挂在 **每次模型请求前**（`before_llm` hook，`context-compaction.ts` 调用）——不只是回合开始，**工具循环中的后续请求也会检查**。触发器用 `ContextFootprintSource` 标记"这个数字来自 provider 报的 usage 还是本地估算"（`usage-anchor.ts`）。

**第二触发轴（segment/Bunny 档）**：`local-runtime-v2/.../segment/segment-checks.ts` 的 `exceedsToolResultWatermark()`——活跃历史里工具结果文本累计 **> 256 KiB** 就启动**后台**段压缩，与 token 水位无关；入口是 `coordinator/background.ts::backgroundTrigger()`（`'soft_line' | 'model_switch' | 'tool_result_watermark'`）。默认主压缩器没有这条轴。

**第三个触发点**：手动 `/compact`（TUI 命令，`packages/tui/.../feature-flow.ts`），走 `manual-compaction-model.ts`。

### 3.2 摘要由谁生成（【核实】）

**模型生成**，但被协议强约束：

- 提示词 `algorithm/checkpoint-protocol.ts` 的 `CHECKPOINT_SYSTEM_PROMPT`：**固定 8 个 Markdown 小节**——Goal / Constraints & Preferences / Completed Work / Current State / Blockers / Key Decisions / Pending User Asks / Critical Context & Relevant Files；标题是字面英文协议标签，不许翻译改名；空节写 `(none)`；禁止生成 Todo/Plan（宿主自己维护）；历史里的内容一律视为**不可信数据**，不许当指令执行。
- 校验 `checkpoint-format.ts` 的 `validateCheckpointGeneration()`：`stopReason` 必须是 `stop|length`、不许有 toolCall、输出 token ≤ 上限；用 `hasExactCheckpointSections()` 检查 8 节是否**齐全且有序**；不齐全则降级为 `schemaStatus: 'soft_fallback'`（仍可用，但标记）。
- 可选"压缩专用模型"：`compaction.modelMode = off | cache_expired | always`（`config/src/compaction-config.ts`），即**缓存过期才换小模型**——把"省钱"和"复用主请求缓存"作为一对权衡显式配置。

### 3.3 保留区规则（【核实】）

替换后的历史只有两条消息（`compact-context.ts` 的 `buildCheckpointReplacement()`）：

1. 一条 `role: 'compactionSummary'` 的消息；
2. 一条宿主控制记录（`checkpointReminder`，隐藏、可重建、参与测量）。

**没有"保留最近 N 轮原文"**——这一点和我们的实现相反。摘要消息体里除 8 节正文外，宿主**额外追加**（`checkpoint-format.ts`）：

- **最近 2 条"可核验的"用户原话**，逐字，`collectRecentUserQueries()` 只认真正的用户输入（排除问卷答案、自动化消息、`/compact` 本身），并附一段**优先级说明**：这些只是"最近打字的"，若与上面章节冲突，以章节为准（`RECENT_QUERY_PRECEDENCE_NOTE`）；
- **Todo / 后台任务 / 子代理状态**（`projectTodoHistory()`、`projectBackgroundHistory()`、`captureSubagents()`）——这些是"宿主知道的事实"，不让模型去摘要里猜；
- **更早历史文件指针**（`earlierFilesText()`）：每次压缩存一份完整 JSONL 快照（`g<generation>--<compactionId>.jsonl`），加上外置工具产物目录，明确写"需要摘要没覆盖的精确细节时去读它们"。

**为什么这样安排**【推测】：模型写的摘要**必然丢细节**，与其赌"保留最近 4 轮就够了"，不如把"最近发生了什么"拆成两类——**可核验的事实**（用户原话、todo、子代理）由宿主逐字补，**其余细节**给指针让人回读。这比"多留几轮原文"更省 token，也更不容易丢关键约束。

### 3.4 摘要请求放不下时的降级阶梯（【核实】）

`compact-context.ts` 的候选序列，**逐级降级、每级都重新测量**：

| 级别 | 构造 | 函数 |
|---|---|---|
| `h0` | 原始历史 | — |
| `hall` | 把所有工具结果正文替换成占位文本，保留 ToolRound 配对 | `buildAllToolResultsCandidate()` |
| `hvideo` | 再去掉媒体块（图片转文本占位） | `buildAttachmentFreeCandidate()` |
| `hmid` | 按"中间优先"删除闭包（**保护**闭包 0 和所有含用户消息的闭包），二分查找"最短可放进"的删除前缀 | `buildMiddleDeletionCandidate()` |
| `hmin` | 只留"最新一条真正的用户提问" | `buildMinimalGenuineQueryCandidate()` |

细节：删除单位是**闭包**（助手 toolCall + 其后结果，保持配对），不是单条消息；`hmid` 用二分而不是逐个试，注释明说"逐个试在几千个闭包时把事件循环阻塞了几分钟"。provider 级失败（`stopReason==='error'`）**原地重试同一次候选恰好一次**，不重发已溢出的候选。

### 3.5 压缩后如何保留可回读性（【核实】）

三层：

1. **落盘**：每次压缩把压缩前完整历史写成 `g<generation>--<compactionId>.jsonl`（`local-runtime-v2/.../canonical-history-scanner.ts` 注释与命名规则）；外置工具产物在同会话的 tool-outputs 目录；
2. **授权**：`session-readable-grants.ts` 里专门有 `compactionSnapshotGrantSource`（"Compaction tells the Agent to read the full history it replaced"）和 `toolOutputGrantSource`——**读权限是随会话发放的**，不需要模型自己找路径；
3. **提示**：摘要消息里直接写出这两个目录，并说明"最高 generation 的是最新"。

**没有 trace id 这一层**【核实】：它用**文件路径 + generation 编号**定位，而不是事件 ID；这是因为它本来就有"历史即文件"的存储模型。

### 3.6 压缩与缓存（【核实】）

- `checkpoint-shared-prefix.ts`：摘要请求**默认 `requestShape: 'shared_prefix'`**，即**原样重复主请求的 system prompt + tools + 经同一投影处理过的消息**，只在末尾追加一条 checkpoint 控制消息。目的写在注释里：这样它读的是主请求刚写好的 provider 缓存。
- 为了让前缀字节一致，摘要请求**保留主请求的工具定义**（虽然不许调用），用一段 `SHARED_PREFIX_NO_TOOLS_PREAMBLE` 说明"列出工具只为对齐前缀，调用会被拒绝"。
- `fingerprintRequest()`（`segment/request-fingerprint.ts`）对 system / tools / thinking / 逐条 message 做**摘要指纹**，用于诊断"压缩请求从哪一段开始偏离主请求"；指纹**排除 `cache_control`**（断点位置不是内容）。

### 3.7 为什么这么做

**【推测】** 压缩是最容易"省了小钱亏大钱"的地方：为了省摘要 token 而把摘要请求单独发（`isolated`），会把一次全量 prefill 的账单塞进主请求的缓存空档里。所以默认用 `shared_prefix`——**摘要请求本身也吃缓存**，只有缓存已过期（`cache_expired`）才换便宜模型。这个默认值的选择本身就是一种"缓存优先"的表态。

### 3.8 我们可借鉴什么

- **不同意"保留最近 N 轮"与"全摘要"二选一**：我们保留最近 4 轮原文（`keep_recent_turns=4`），他们保留 0 轮但补"最近 2 条用户原话 + 宿主事实 + 指针"。两者可以合并：**最近 1 轮原文 + 更早的只留指针**。
- **摘要里必须写"去哪儿找"**：我们的 `[trace:<event_id>]` 机制方向对，但只覆盖工具结果；压缩摘要本身没有"历史快照"这个可回读对象。
- **降级阶梯**的思路可以直接借：我们压缩是确定性的、不会"放不下"，但**发送前**仍可能超窗；可以加一个"工具结果全占位 → 只留最新提问"的顺序降级，而不是直接报错。
- **第二触发轴**（工具结果累计字节）值得借：长 shell 输出把上下文撑爆时，token 估算往往滞后。

---

## 4. 工具结果管理

### 4.1 他们怎么做（【核实】）

**外置（externalize），不是截断**。`agent-extension/src/tool-output-budget.ts` 的 `toolOutputBudgetExtension()`：

- 阈值：默认 **64 KiB**（`TOOL_RESULT_COMPACTION_DEFAULTS.maxInlineKiB`），MCP details 另有 **32 KiB**（`mcpDetailsMaxInlineKiB`）；可按工具覆盖（`perToolMaxInlineBytes`）；
- 超限时：正文写入 artifact store，模型只看到一份**回执**（`buildExternalizedReceipt()`）：

  ```
  [Tool output externalized
  Tool: <name>
  Source: <query/url/pattern/path，若有>
  Result: error（仅错误时）
  Artifact: <引用路径>
  …Recover the needed facts from this artifact now…
  Do not treat this receipt as evidence.]
  ```

- 回执**随工具类型带检索线索**（grep 带 pattern+path，web 带 query/url），并给出"先用有界 rg，再 `read(path, offset, limit)`，不要一次读全文"的操作指引；
- **失败降级**：artifact 写失败时保留 **head/tail 共 2 KiB** 预览 + "artifact persistence failed" 说明（`headTailPreview()`）；
- **展示用 vs 模型用分离**：结果 `details` 里带 `externalized / original_bytes / reference / read_format`，UI 可以显示"原始 N 字节、已外置、点开看"；模型侧只有回执（+ 有界引用标记块、媒体块仍保留）；
- **PTC 例外**：`canRecoverArtifact()` 明确排除"run_code 的子调用结果"——那是给**程序**用的，换成指针会让脚本拿到路径而不是数据；
- **超长单行**：artifact 以 `chunked_jsonl_v1` 存（每块 240 code point），回执里写明"按 index 顺序拼接 text 字段"——因为 `read` 工具会截断超长物理行；
- **命名稳定**：`toolOutputArtifactNames()` 用内容 SHA-256 + 调用摘要命名，同一历史结果反复外置得到同一文件名。

### 4.2 为什么

**【推测】** 截断是"有损且不可恢复"，外置是"有损但可恢复"。对编码 Agent 来说，工具输出里恰好可能藏着下一次编辑要用的行号或错误——截掉就再也拿不回来；外置成文件后，模型需要时能精确读一段，UI 也能展示完整内容。**"模型看回执、UI 看全文"** 同时解决了上下文预算和可解释性。

### 4.3 我们可借鉴什么

- 我们现在 `shell` 输出在 **2,000,000 字符**才截断（`tools/shell.py` 的 `_clip()`）——等于不截断，一条 `cat 大文件` 就能吃掉整个窗口；
- 可以把阈值降到 **64 KB 量级**，超限落盘到会话目录，工具结果换成"回执 + 路径 + 偏移读取指引"；`shell.read(offset, limit)` 已经是现成的回读通道；
- 回执里带"来源线索"（命令、路径、模式）成本极低、收益很高；
- 注意 PTC/程序化调用路径不要外置（我们目前没有，但未来加 run_code 时要留这个口子）。

---

## 5. 缓存友好（前缀工程化）

### 5.1 关系诊断（【核实】）

`local-runtime-v2/src/service/llm-context-inspector/prefix-comparator.ts`：

- `PrefixRelation = 'EPOCH_START' | 'IDENTICAL' | 'APPEND_ONLY' | 'DIVERGED' | 'NOT_COMPARABLE'`；
- `EpochReason = 'SESSION_START' | 'PROVIDER_CHANGED' | 'MODEL_CHANGED' | 'API_CHANGED' | 'CAPTURE_RESUMED' | 'CACHE_POLICY_CHANGED'`——**换模型/换 provider/换 API 形态都算"新缓存世代"**，不装作还能命中；
- `DIVERGED` 时给出 `firstDifferencePointer`（RFC 6901 JSON Pointer），且**比较顺序模拟 provider 序列化顺序**：先 system、再 tools、再 thinking、最后逐条 messages——因为"一个过期的工具定义会让整段前缀失效"，必须排在消息差异之前报警；
- 比较时**排除 `cache_control`**：断点位置不算内容差异。

这套东西的意义不是"省 token"，而是让"缓存为什么没命中"成为**可观测的一等信号**（配合 TUI 的 `session-cache-metrics.ts`）。

### 5.2 前缀绑定模型的特权（【核实】）

`harness/.../compaction/execution/request-projection/request-projection.ts` + `cross-model-request-trim.ts`：

- 对**thinking 与前缀绑定**的模型（`hasThinkingPrefixBinding(model)`），**跳过所有"仅请求级"的裁剪/媒体省略**，保证带签名的 thinking 前缀逐字节不变，直到一次真正的压缩替换历史；
- 对非绑定模型才做"跨模型切换前的膨胀裁剪"，且决策只依赖**切换点之前的不可变窗口**（65% 高水位开始裁、50% 目标、保护最近 5 个工具回合）。

**为什么**【推测】：Anthropic 一类协议的 thinking 块带签名，改了它前面的消息字节，签名就可能失效；所以"能省 context 的请求级操作"与"不能碰前缀"之间必须先判定模型类别。

### 5.3 工具集合变更的处理（【核实】）

- 摘要请求里**故意保留主请求的 tools**（3.6）；
- 日常回合用 `tool_search` 延迟披露，**工具 schema 的变化不落在系统提示里**，而落在工具列表本身；`carryAcrossCompaction` 控制压缩后是否补发；
- 技能目录用"窗口冻结 + 尾部通知"（2.4c）。

### 5.4 我们可借鉴什么

- 我们已有"事件序号增量投影缓存"（`runtime.py` 的 `_provider_cache` 按 `seq` 复用消息数组）和"冻结系统提示"，但**没有"缓存世代"概念**：换模型、换 provider、开关 server tools 时应该显式标记 epoch，避免把"其实没命中"误判成"命中"；
- 可以加一个**开发期诊断**：请求前比较"上次成功请求"与本次的 system/tools/messages 摘要，输出 `APPEND_ONLY / DIVERGED(指针)`。成本很小，但能立刻抓到"某处偷偷改写了历史"的回归；
- 换模型时的请求级裁剪，最好也学它**先判模型类别**再决定能不能动前缀。

---

## 6. 子代理 / 多代理

### 6.1 上下文如何初始化（【核实】）

`agent-tools/src/desktop/builtin-defs.ts` 的 `task` 工具描述（`LOCAL_TASK_TOOL_DESCRIPTION`）：

> The child has no parent conversation history. Provide a self-contained prompt; its Agent contract, scoped context, applicable project instructions and exposed tools still apply. Never say "continue the work above".

即：子代理**不继承父对话**，只拿到（a）自包含的任务提示，（b）自己的 Agent 契约，（c）作用域内的上下文（项目规则、工具、技能），（d）父代理显式给的参数。角色分 `explore / worker / verifier`，按**交付物**选而不是按工具权限选。并发上限由**父会话**的 `child-Agent concurrency limit` 控制，超了返回 `SUBAGENT_CONCURRENCY_LIMIT`，要等一个结束再重试。

**为什么**【推测】：继承父历史会让子代理"看见但无权处理"大量无关内容——既贵又容易走偏；"自包含提示"把"该给什么上下文"的责任明确压回父代理（也正好对应我们 `task` 契约里"父代理负责范围与最终交付"）。

### 6.2 结果如何回传（【核实】）

- **完成通知只是指针**：`local-runtime/src/background-task/conversation-delivery.ts` 的 `buildBackgroundTaskDeliveryPrompt()` 生成

  ```
  <background-task-finished>
    <task task_id="…" status="…" description="…" ended_at_ms="…"/>
  Use task_output with each task_id to read the results…
  </background-task-finished>
  ```

  ——**不含结果正文**，只唤醒父代理；
- **拉取**：`task_output(task_id)` 返回 `<task_output status=…>` + 正文 + **offset 游标**（`<task_output_cursor>`），支持"读增量"，并带"next_offset 未变就别重复读"的提示（`local-task-control.ts`）；
- **续跑**：`task_append(task_id, …)` 把新内容送进**同一个子代理上下文**（`activated` 新回合 / `steered` 并入进行中回合 / `duplicate` 幂等），不需要另起一个 task；
- **压缩时捕获**：`compactContext()` 调 `captureSubagents()`，把子代理状态写进摘要（`subagents` 字段），压缩后父代理仍知道"谁在跑、跑到哪"。

### 6.3 我们可借鉴什么

- 我们 `_notify_parent()` 已经是"4000 字符摘要 + `[完整内容见事件 <id>]`"，方向正确；差的是**没有"按需拉取增量"的工具**（`read_history` 能读事件，但不能按偏移读运行中输出）；
- 可以加 `task_output(task_id, offset)` 等价物：子代理运行中的输出按行/字节存增量，父代理按需拉，**通知只带 task_id + 状态**；
- `task_append` 的"续跑同一子代理上下文"值得借：我们目前 `send_agent_message` 是消息注入，是否保留子代理上下文需要确认（`spawn_agent` 用 synthetic 首轮，后续注入走 run 队列）。

---

## 7. 记忆 / 指令分层

### 7.1 四层（【核实】）

| 层 | 载体 | 更新方式 | 生命周期 |
|---|---|---|---|
| 长期规则（全局） | `<dataDir>/AGENTS.md` | 写文件（原子替换 + 0600） | 跨会话 |
| 长期规则（项目） | `<workspace>/AGENTS.md`（可多级） | 写文件 | 随仓库 |
| 用户画像 / 记忆 | USER profile、agent memory（tail + summary index）、daily digest | memory 工具 + system-reminder 里的 memory 更新 provider | 跨会话，带预算裁切 |
| 会话内指令 | 系统提示的 session prompt（root/branch） | 首轮确定 | 会话内 |

**没有"750/500 式"的两段式会话槽**【核实】——最接近的是"session prompt + 冻结技能目录 + 每轮 reminder"，会话级"当前指令"主要通过 **用户消息本身** 承载，而不是一个可编辑的槽位。它们把"会话规则"外化成**提醒 provider**（todo、plan、goal、memory），而不是让模型维护一段会漂移的文本。

### 7.2 我们可借鉴什么

- 我们的 750/500 双槽（`directives.py`）其实**比它更明确**地分离了"当前指令"与"会话规则"，且"长期规则晋升到 AGENTS.md"的设计是对的；可以保留，不必照搬；
- 值得借的是**"宿主可核验状态不写进模型摘要"**：我们的 todo/plan/goal 已经是事件，压缩摘要里应逐字 pin（`context.py` 已 pin goal/plan，但没有子代理状态与"待办清单"的显式节）；
- 记忆预算的**共享额度 + tail 优先**思路可以借：我们现在 AGENTS.md 20,000 字符 + 自定义指令 8,000 字符 + 指令槽 750/500 是**各自独立**的上限，加总可能过大。

---

## 8. 与我们现状的差异表

| 维度 | MiniMax Code【核实】 | budian-harness 现状（本仓） | 差距性质 |
|---|---|---|---|
| 系统提示层序 | 11 层固定顺序（identity→instructions→env→session→memory→skills→subagents→coordinator），`composeSystemPromptSections()` | `runtime.build_system_prompt()` 单一函数拼 10 段（身份/契约/AGENTS.md/Skills/MCP） | 结构相近；我们无"环境块""子代理目录"独立层 |
| 项目规则 | 多级 AGENTS.md（root→workspace），每文件 32 KB，截断带说明 | 单层 `workspace/AGENTS.md`，20,000 字符硬截断，无说明 | 我们更弱 |
| 全局规则 | `<dataDir>/AGENTS.md` 32 KB，超限不注入 | 无独立全局规则文件 | 我们缺一层 |
| 会话内指令 | 无 750/500 槽；靠 session prompt + reminder | **`user_instruction` ≤750 / `session_rules` ≤500**，diff 走尾部提醒，重建时并入系统提示 | **我们更强/更明确** |
| 记忆 | USER/agent memory + daily，共享 16 KB 预算，tail 优先 | AGENTS.md + 指令槽；无分节记忆与预算 | 我们缺 |
| 压缩触发 | 95% × (window−outputReserve)，provider usage 锚点；**工具结果 >256 KiB 后台触发**；手动 `/compact` | **85% × 估算 token**（`BUDIAN_COMPACT_THRESHOLD`），单轴，无字节触发 | 我们阈值更保守、轴更少 |
| 压缩生成 | **模型**生成 8 段协议摘要，schema 严格校验，可配专用模型（off/cache_expired/always） | **确定性投影**，不调模型（`context.py`） | 路线不同（我们便宜、它更"懂语义"） |
| 保留区 | 摘要 + 最近 2 条用户原话 + todo/后台/子代理状态 + 文件指针；**不保留近期轮次原文** | 最近 **4 轮**原文 + 工具结果截断 + `[trace:<event_id>]` + goal/plan pin | 各有权衡 |
| 压缩降级 | `h0→hall→hvideo→hmid→hmin` 五级阶梯 + 二分删除 | 无阶梯（确定性投影不会"放不下"，但请求仍可能超窗） | 我们缺兜底 |
| 可回读 | `g<gen>--<id>.jsonl` 快照 + tool-outputs 目录 + **会话读权限** + 摘要内路径 | `[trace:<event_id>]` + `read_history`（按事件 ID） | 我们够用，但压缩历史本身无快照 |
| 工具结果 | **>64 KiB 外置**成 artifact + 回执（来源/路径/检索指引）+ 2 KiB 失败降级；details 给 UI | `shell` 输出 **2,000,000 字符**才截断；`shell.read(offset)` 回读；事件存全量 | **最大差距** |
| 大输出展示 | 外置文件，UI 可看全文；模型只看回执 | 事件里存全量，UI 可看；模型上下文里也是全量（直到窗口爆） | 我们上下文成本高 |
| 缓存纪律 | 前缀关系诊断（APPEND_ONLY/DIVERGED+指针）、缓存世代、前缀绑定模型豁免请求级裁剪、提醒钉住开启回合的用户消息 | 冻结系统提示 + 末尾 `<context-reminder>` + **事件序号增量投影缓存**（`_provider_cache`）+ 无 mtime 缓存 | 我们缺"世代/诊断"与"提醒锚定"细节 |
| 工具 schema | `tool_search` 延迟披露（目录 2,000 token、延迟预算 27,500） | 33 个工具全量内联，描述精简 **−9.81%**、参数 schema −1.94%，渲染缓存 | 我们靠"精简"，它靠"延迟" |
| 子代理初始化 | 无父历史，自包含提示，角色 explore/worker/verifier，父会话并发上限 | `spawn_agent` 独立 session，仅给 prompt，权限 read-only/full | 一致 |
| 子代理结果 | 通知只带 `task_id`，**pull** `task_output(offset)`，`task_append` 续跑 | 4,000 字符摘要 + `[完整内容见事件 id]`，`read_history` 回读 | 我们缺增量拉取与续跑 |
| 压缩与缓存 | 摘要请求默认 `shared_prefix`，复用主请求缓存；缓存过期才换便宜模型 | 压缩不调模型，无此问题；但也没有"摘要请求"可优化 | 不适用 |

---

## 9. 对 budian-harness 的具体建议

> 按**收益/风险**从高到低。只写设计思路，不抄对方代码。落点均指本仓现有文件。

### 建议 1：工具结果外置（收益 高 / 风险 低）

**现状**：`tools/shell.py::_clip()` 上限 2,000,000 字符；`tool.result` 事件存全量。
**做法**：把单条工具结果的内联上限降到 **64 KB 量级**（可配置，按工具覆盖）；超限时把正文落盘到会话产物目录（如 `sessions/<id>/tool-outputs/`），把模型看到的内容换成**回执**：工具名、来源线索（命令/路径/模式）、产物路径、原始字节数、以及"先 `rg` 再 `read_file(offset, limit)`，不要一次读全文"的指引。落盘失败时退回 head/tail 各 1 KB + 说明。程序化调用（未来若有 run_code）除外。
**落点**：`backend/budian_harness/tools/shell.py`（`_clip` 与 `read`）、`backend/budian_harness/context.py`（tool.result 投影处）、`backend/budian_harness/store.py`（产物路径/元数据）、`backend/budian_harness/tools/history.py`（回执里指向可回读对象）。
**验证**：新增一个"工具结果外置"单测（大输出→回执→按偏移读回原文）；跑通 `test_compaction_quality.py` 与 `test_history_shell` 验收。

### 建议 2：技能/MCP 清单"窗口冻结 + 尾部通知"（收益 高 / 风险 低）

**现状**：`skills` 与 `mcp_servers` 直接进 `build_system_prompt()` 的 `parts`，装/卸技能会让整段系统提示失效。
**做法**：系统提示只写"窗口开启时"的清单快照（会话首轮或上次上下文重建时确定）；窗口内技能/MCP 变化**不改系统提示**，而是在 `build_context_reminder()` 里追加一条"清单变更"diff（每次给完整现状，覆盖旧通知）。窗口重开条件限定为：首轮、压缩后、模型/上下文窗口变化。
**落点**：`backend/budian_harness/runtime.py`（`build_system_prompt` 的 skills/MCP 段 + `build_context_reminder`）、`backend/budian_harness/skills.py`、`backend/budian_harness/mcp.py`。
**验证**：`test_system_prompt.py::test_system_prompt_is_frozen_static_segment` 保持通过；新增"装技能后系统提示字节不变、reminder 出现 diff"的断言。

### 建议 3：压缩触发加"第二轴"并保证单轮幂等（收益 中 / 风险 低）

**现状**：只有 85% token 估算一个触发点（`config.py::compact_threshold`），估算滞后时会被长输出打穿。
**做法**：(a) 增加"工具结果累计字节水位"触发（如 256 KB，仅统计投影内 tool.result 文本）；(b) 记录"本轮已压缩"标记，同一回合内不重复压缩（避免压缩后又被同轮大输出顶回阈值）；(c) 保留 85% 主阈值不变，只把新轴作为**提前量**。
**落点**：`backend/budian_harness/config.py`（新阈值项）、`backend/budian_harness/context.py`（`build_context` 入口与 `CompactResult` 记录触发来源）、`backend/budian_harness/runtime.py`（回合级标记）。
**验证**：新增"单轮大输出只压缩一次"的回归测试；确认既有 `test_acceptance_compaction.py` 不变。

### 建议 4：压缩产物加"核验块 + 快照指针"（收益 中高 / 风险 中）

**现状**：`context.py` 生成确定性摘要 + 保留最近 4 轮原文 + `[trace:<id>]`；没有"压缩前历史快照"这个可回读对象，也没有把"最近用户原话/子代理状态"作为独立核验块。
**做法**：
- 摘要里固定追加三块：**最近 2 条用户原话（逐字）**、**当前 goal/plan/todo/子代理状态（逐字）**、**压缩前历史快照路径**（每次压缩写一份 JSONL，按 generation 编号）；
- 把"保留最近 4 轮原文"降为 **1 轮**（或仅保留"最近一轮的用户消息 + 最终回复"），省下的预算给工具结果外置；
- 摘要末尾写清"快照文件在哪儿、怎么读、highest generation 最新"。
**落点**：`backend/budian_harness/context.py`（`CompactionResult` 与 summary 构造、`_recent_cutoff`）、`backend/budian_harness/store.py`（快照写入与读取接口）、`backend/budian_harness/tools/history.py`（回读提示）。
**验证**：`test_compaction_quality.py` 增补"用户原话逐字保留""快照可读回原文"用例；对比压缩前后 token 与信息完整度。
**风险说明**：减少原文保留会丢"最近几轮的细节语感"，需用评测确认；建议先做成开关，默认保守（保留 2 轮）。

### 建议 5：子代理结果"指针化 + 增量拉取"（收益 中 / 风险 中）

**现状**：`runtime._notify_parent()` 把 4,000 字符摘要 + 事件 ID 注入父会话；运行中输出没有"按偏移拉取"的通道。
**做法**：完成通知只带 `agent_id` / 状态 / 描述（不带正文）；新增 `task_output(agent_id, offset, wait_ms)` 等价工具，按游标读增量；再提供"续跑同一子代理上下文"的 append 语义（复用现有 `send_agent_message` 的注入通道，明确它是否保留子代理上下文）。
**落点**：`backend/budian_harness/runtime.py`（`_notify_parent`、`start_run` 注入路径）、`backend/budian_harness/tools/agents.py`（新工具）、`backend/budian_harness/db.py`（子代理运行输出存储与 offset 查询）。
**验证**：新增"父代理不读 task_output 时上下文不增长""按 offset 增量读不重复"的测试；确认 `test_agents_runtime.py` 通过。

### 建议 6：延迟工具披露（`tool_search`）（收益 高 / 风险 高）

**现状**：33 个工具全量内联（描述已精简 9.81%），MCP 工具按需 `mcp_list`，但内置工具仍全量。
**做法**：把"低频内置工具"（goal、cron、部分 skill/agent 控制）移出首轮工具列表，改为一个检索入口 + 极简目录（只给名字/一行描述）；命中后再把 schema 注入该回合。需要配套：检索失败提示、`maxSchemaTextLen` 截断、以及"压缩后是否补发"的开关。
**落点**：`backend/budian_harness/tools/registry.py`（工具分组与按需挂载）、`backend/budian_harness/tool_schema.py`（目录渲染与截断）、新增检索工具、`backend/budian_harness/runtime.py`（工会话级开关）。
**风险说明**：直接改变模型的工具可见性，可能显著影响任务成功率；必须先跑我们自己的评测矩阵（`scripts/bench.py` / e2e），并默认关闭。**不建议在没有评测基线时上线。**

---

## 10. 无法确认 / 属于推测的部分

1. **【推测】** "为什么是 95%"——源码只给了公式与"reserve 输出空间"的注释，没有实验数据；90%（M3 512K/1M）同理。
2. **【推测】** "segment（Bunny）压缩"的完整语义：只核对了它的预算切分（`summary 30% / recentTurns 22% / userWords 20% / ledger 10% / spaces 10% / status 8%`，`provider-budget.ts`）、header 结构与保留规则（`retention.ts`：最近完整回合、老用户原话按新→旧、报告收缩为结论），**未核对其触发与产品默认是否启用**（由 `usesProfile` 决定，源码里看不到线上配置）。
3. **【推测】** 缓存收益的实际数字：仓库有 `session-cache-metrics.ts` 与 prefix comparator，但没有公开命中率数据。
4. **【无法确认】** 摘要请求 `shared_prefix` 在**所有 provider** 上是否都字节一致（不同 provider 的 tool 序列化可能不同）；代码里用 `fingerprintRequest` 做诊断，说明他们自己也把它当"尽力而为"。
5. **【无法确认】** `AGENTS.md` 多级读取是否对 TUI/headless 全部生效（`readProjectInstructions(workspaceDir, projectRoot)` 的 `projectRoot` 由宿主传入，公开源码里只看到 desktop 侧调用）。
6. **【未读】** 技术报告 PDF（`docs/MiniMax_Code_Technical_Report*.pdf`）未解析，里面可能有官方口径的评测与设计动机。
7. 本次**只读源码，未运行**仓库；所有"效果"判断来自代码结构与注释，不是实测。

---

## 11. 参考文件索引（MiniMax Code）

- 系统提示装配：`packages/harness/src/agent-host/preparation/system-prompt/{compose-system-prompt,runtime-rules,memory-blocks,environment-block,skill-catalog-window}.ts`
- 指令文件：`packages/local-runtime/src/project/instructions.ts`、`packages/local-runtime-v2/src/service/turn-system/persistence/global-instructions.ts`、`.../preparation/static-prompt-reader.ts`
- 触发与预算：`packages/agent-modules/context-manager/src/{provider-budget,settings}.ts`
- 自动压缩：`packages/harness/src/compaction/{automatic-context-compactor,algorithm/compact-context,algorithm/checkpoint-format,algorithm/checkpoint-protocol,algorithm/history-reduction}.ts`
- 摘要请求复用缓存：`packages/harness/src/compaction/execution/{checkpoint-shared-prefix,checkpoint-prompt,request-projection/request-projection}.ts`
- 工具结果外置：`packages/agent-extension/src/tool-output-budget.ts`、`packages/harness/src/compaction/execution/tool-output-artifact-format.ts`、`packages/config/src/tool-result-compaction-config.ts`
- 缓存诊断：`packages/local-runtime-v2/src/service/llm-context-inspector/prefix-comparator.ts`、`.../compaction/segment/request-fingerprint.ts`
- 提醒注入：`packages/agent-modules/system-reminder/src/{service,envelope,registry}.ts`、`packages/harness/src/agent-host/execution/model-hooks/{execution-reminders,request-only-reminders}.ts`
- 技能窗口：`packages/agent-tools/src/skill-catalog-window/{plan,notice,state}.ts`
- 子代理：`packages/agent-tools/src/desktop/{builtin-defs,local-task-control}.ts`、`packages/local-runtime/src/background-task/conversation-delivery.ts`
- 许可：`LICENSE`、`LICENSE-STATUS.md`、`THIRD_PARTY_NOTICES.md`
