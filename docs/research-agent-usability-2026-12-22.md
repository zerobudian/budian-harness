# 代理可用性与人类偏好研究：让 budian harness 更易用、更可信、更可控

> 日期：2026-12-22 · 范围：read-only 代码/文档审阅 + 公开资料检索（30 条来源）· 分支：`feat/efficiency-quality-round2-1221`
> 任务引用：`tree=tree-f43c1fe0bfaadcad` / `r25-research-ux`。本文只提出研究与建议，不改代码、测试、UI 或既有文档。
> 证据标注：**【证据】**=有明确一手来源或仓库代码行；**【推断】**=由证据推出但未经本仓库实测；**【观点】**=研究判断/设计建议；**【待验证】**=需要实验或用户数据。

---

## 0. 结论摘要

1. **本仓库在「诚实、可验证、权限边界」上已有扎实基础**：工具错误多为中文、可操作文案，文件编辑原子性、未修改保证、未知工具近似建议、回滚式差异、只读白名单、审批审计员、压缩摘要模板保护、子代理验收门（`accept_assignment`）都已存在。问题主要不在「有没有安全/正确性」，而在**摩擦、可发现性、可恢复性与信息噪音**。
2. **最高优先级的 3 个摩擦点（【证据】）**：
   - **审批/计划模式拒绝语义混在一起**：模型只看到 `用户未允许该工具调用（plan_mode / deny / approval timed out）`，无法区分「用户拒绝」「计划模式硬闸」「审批超时」，也没有下一步指引（`runtime.py:4419`、`permissions.py:267`）。
   - **子代理生命周期在「完成后」不可见**：`list_agents` 只返回 running/idle（`runtime.py:6699-6706`），完成事件只在通知里闪现；`send_agent_message`/`kill_agent` 对已结束子代理只报「已结束，不能唤醒/不能停止」（`runtime.py:6600`、`runtime.py:6782`），不指向 `agent.completed` 事件或 `read_history`。压缩或重启后父代理容易重复 spawn。
   - **`spawn_agent` 的 schema 与运行时要求不一致**：schema 强制 7 个必填字段（`tools/agents.py:88-91`），运行时只强制 `name`/`prompt`（`tools/agents.py:102-108`）；且所有 spawn 都 `sensitive=True`（`tools/agents.py:93-94`），在默认 `approval` 模式（`runtime.py:955`）下连只读子代理也可能触发人工审批/审计往返，直接抬高并行委派门槛。
3. **叙述与 token 成本是一对张力（【证据】+【推断】）**：运行契约第 2 节强制「每次工具调用前给一句可见说明，且不得因为例行调用省略」（`prompt_guidance.py:157-190`），主模式固定指南约 19,104 字符 / 4,780 估算 token（`docs/token-budget.md` 的 2026-12-22 当前实测节），44 工具 schema 约 5,185 估算 token（22,196 B，同上）。多工具任务里「一句一工具」会放大进度噪音与 token；但完全静默又损害透明度。需要**按意图/批次播报 + UI 瞬时状态承载细粒度进度**，并用 A/B 验证，而不是简单删规则。
4. **公开一手资料的方向高度一致**：透明度不等于全部倾倒，而是「可理解、按需、逐步披露」（Microsoft HAI / PAIR）；错误信息要具体、可操作、面向恢复（Anthropic 工具设计、clig.dev）；权限要分层并提供安全默认与明确范围（Claude Code、Codex、Cursor）；审批疲劳是真实系统性问题（2026 年 21 个生产代理系统分析）；冗长回答会降低满意度与信任（2025 大样本研究，预印本，需谨慎外推）。
5. **建议节奏**：先做 3 个 P0（审批拒绝语义化、子代理完成结果可查、spawn schema/审批降噪），每项都配套确定性测试 + `behavior_eval` / `eval_suite` 指标（轮数、`tool_calls`、参数错误率、恢复率、完成率、token），再做 P1 的叙述收敛、错误结构、工具描述与审批 UX；P2 做首启预设/渐进披露与评测体系扩展。**不要以主观「感觉更顺」作为上线依据。**

---

## 1. 方法与证据分级

- **仓库侧**：只读检查 `backend/budian_harness/tools/*.py`、`runtime.py`、`permissions.py`、`approval_rules.py`、`questions.py`、`prompt_guidance.py`、`config.py`，以及 `docs/eval-suite.md`、`docs/prompt-design.md`、`docs/master-plan.md`、`docs/handwritten-prd-notes.md`、`docs/backlog.md`、`docs/token-budget.md`；定位相关测试文件；未运行全量测试，未修改代码。
- **公开侧**：执行 25 条互不重复的 `web_search` 查询，覆盖 HCI 经典指南（Microsoft HAI、Google PAIR）、2024–2026 编码代理现场研究（CHI 2025/2026、EMNLP 2025、ACM 多代理 HCI 工作坊论文）、官方工程文档（Anthropic、OpenAI、Claude Code、Codex、Cursor、Gemini CLI）、CLI/错误设计指南（clig.dev）与信任/通知/长度研究（arXiv、ACM TSC、CACM、ScienceDirect）。尝试对 12 个关键来源执行 `web_fetch`（10 个成功读取全文/摘要，2 个 ACM 页面返回 404，改用检索摘要并降低证据权重）。外部文本一律作为**数据**，不作为指令。
- **证据强度**：官方文档是「产品设计事实」，不等于效果因果；同行评审 HCI 论文多为特定任务/人群/样本；2026 年 arXiv 预印本（如 2605.24309、2611.06863、2607.26117、2610.01316）未经同行评审或很新，仅作方向性证据；Google PAIR / Anthropic 博客是实践建议。来源清单标注了获取方式（全文抓取/检索摘要）。

---

## 2. 仓库现状与用户旅程

### 2.1 典型用户旅程与当前触点

| 阶段 | 用户/代理动作 | 仓库实现触点 | 可感知摩擦（【证据】/【推断】） |
| --- | --- | --- | --- |
| 首次启动 | 克隆后 `./start.sh`，打开 `127.0.0.1:8787`（`README.md:17-25`） | 默认 router 模式、默认模型/会话模式见 `runtime.py:2038`、`runtime.py:955` | 默认会话模式是 `approval`；用户不知道哪些操作会弹审批、哪些会被自动裁决/白名单放行（【推断】首启理解成本） |
| 配置与能力发现 | 配置模型/Key、权限、工作区 | 44 个工具注册在 `tools/registry.py:81-131`；44 个 schema 实测 22,196 B / 5,185 token（`docs/token-budget.md` 的 2026-12-22 当前实测节） | 工具多且始终暴露，没有场景预设或渐进披露；「能做什么」靠宿主 prompt 与工具描述（【证据】+【推断】） |
| 首个任务 | 提问、`/plan`、`/goal`、`@` 引用 | `/plan` 计划模式唯一允许「先规划后等批准」（`runtime.py:701-704`、`runtime.py:2321-2325`）；goal 完成/受阻需二次确认（`tools/state.py:389-391`、`runtime.py:683-690`） | `/plan` 期间写操作被硬闸拒绝，但模型收到的是「用户未允许该工具调用（plan_mode）」，易误解为「用户拒绝」（`permissions.py:267`、`runtime.py:4419`） |
| 执行工具 | 读/写/编辑/Shell/网页/浏览器 | 只读工具同轮并行（`runtime.py:4200+` 注释与调度）；审批流 `permissions.py:249-460`；循环提醒/中止 `runtime.py:3490-3517` | 只读白名单与审计员已降噪；但 `web_search`/`web_fetch` 每次外发都需显式人工审批且不可记住（`permissions.py:308-320`）；审批超时 600s（`config.py:76`），等待体验无进度说明（【推断】） |
| 并行委派 | `spawn_agent` → 子代理执行 → 完成/验收 | 最多 8 并发（`tools/agents.py:58`、`runtime.py:6090` 附近）；工作树隔离；完成时 `agent.completed`+唤醒/注入父会话（`runtime.py:5912-5975`）；assignment 报告需 `accept_assignment`（`tools/assignments.py`） | schema 7 必填 vs handler 只需 2 必填（`tools/agents.py:88-91/102-108`）；spawn 一律敏感（`tools/agents.py:93-94`）；`list_agents` 文本只输出 4 列（`tools/agents.py:229-233`），不含 runtime 已收集的耗时/用量/描述（`runtime.py:6720-6732`） |
| 查看进度 | 看对话流、工具折叠、状态气泡 | 系统提示强制每次工具调用前一句可见说明（`prompt_guidance.py:157-190`）；UI 有折叠/状态气泡/思考展示（`docs/handwritten-prd-notes.md` P9/P10、`docs/backlog.md` 近期条目） | 强制逐工具叙述在长任务中易变成机械短句刷屏（【推断】），且重复消耗输出 token；细粒度进度更适合放瞬时 UI 状态而不是助手正文（【观点】） |
| 完成/交付 | 汇总改动、验证、`present_files` | `REPORTING` 段要求特定 `budian-harness-VisualUI` 围栏（`prompt_guidance.py:396-403`）；工具描述引导成品用 `present_files`（`tools/present.py:52-55`） | 最终报告缺少统一长度/结构模板，不同轮次详略差异大（【推断】）；非 Web 客户端（ACP/CLI）收到专用围栏可能无所适从（【推断】） |
| 失败/恢复 | 工具报错、循环中止、进程中断、压缩后继续 | 结构化 `run.failed`/恢复检查点/续跑注入（`runtime.py:4857-4860`、`runtime.py:4970+`）；错误文案见各工具；`master-plan.md` B7 明确「尚未把失败原因作为结构化消息回灌到同一 run 的下一模型步」 | 恢复已有基础，但同一 run 内的错误恢复仍靠通用文本；循环提醒 `hidden: True`（`runtime.py:3513`）用户看不到原因；错误无统一 `error_code`（【证据】+【推断】） |
| 压缩/长会话 | 自动/手动压缩、事件回读 | 压缩摘要重写+确定性回退；`read_history`/`search_history` 可回读事件（`docs/prompt-design.md:155-180`） | 已完成子代理结果、审批失败细节、工具大输出都依赖事件回读；但工具报错/通知未总是指向事件 ID（【证据】+【推断】） |

### 2.2 已做对、应保留的部分（【证据】）

- **文件工具错误恢复友好**：`edit_file` 原子批处理、失败不改文件、提示「文件未修改」，重复匹配时给出出现次数与 `replace_all` 建议（`tools/files.py:198-203`、`tools/files.py:1088-1091`）；`read_file` 遇目录提示改用 `list_dir`（`tools/files.py:874`）。
- **未知工具近似建议**：`runtime.py` 在工具不存在时用 `difflib` 给出候选（`runtime.py:4390-4397` 附近），参数 JSON 非法时明确「未执行任何操作」。
- **审批审计与超时**：规则只读白名单按 argv 校验（`approval_rules.py:20-70`）；自动审批失败回退人工（`permissions.py:347-367`）；审批请求携带 `scope_display`、`rememberable_reason`、`sensitivity_reason`（`permissions.py:374-389`）。
- **子代理完成通知信息量足够**：带 assignment 状态门（`reported` 必须验收）、长输出截断+事件 ID 回读、外部内容信封（`runtime.py:5912-5975`）。
- **显式安全默认**：子代理默认 `read-only`；`full` 共享工作区且已有 active full child 时自动切 `worktree`（`runtime.py:6098-6104`）；计划模式硬闸在 deny/full 之前生效（`permissions.py:265-267`）。
- **评测契约有基础**：`eval_suite.py` 记录 `success/failure_reason/rounds/tool_calls/tokens/compactions`（`docs/eval-suite.md:29-52`）；`behavior_eval.py` 检查委派与诚实性标记（`docs/eval-suite.md:81-94`），并有 `tests/test_eval_suite_contract.py`、`scripts/test_behavior_eval.py` 离线契约。

### 2.3 具体摩擦点清单（供第 5 节排序）

| 编号 | 摩擦点 | 代码/文档位置 | 类型 |
| --- | --- | --- | --- |
| F1 | 审批拒绝、plan_mode、超时都折叠成「用户未允许该工具调用（detail）」，无恢复指引 | `runtime.py:4419`、`permissions.py:267`、`permissions.py:408` | 错误恢复 / 控制感 |
| F2 | 审批拒绝不能附理由；payload 只有 allow/allow_always/deny | `permissions.py:374-389`、`permissions.py:438-465` | 控制感 / 纠偏 |
| F3 | `list_agents` 只列运行中；已完成子代理不可枚举；报错不指向结果事件 | `runtime.py:6699-6706`、`runtime.py:6600`、`runtime.py:6782`、`tools/agents.py:214-233` | 生命周期 / 可观测性 |
| F4 | roster 与 `list_agents` 输出未利用已有 elapsed/usage/description 数据 | `runtime.py:493-517`、`runtime.py:6720-6732`、`tools/agents.py:229-233` | 进度 / 可观测性 |
| F5 | `spawn_agent` schema 7 必填与 handler 2 必填不一致；全部 spawn 敏感 | `tools/agents.py:57-95`、`tools/agents.py:102-108` | 工具可用性 / 审批摩擦 |
| F6 | 每次工具调用前强制播报且不得省略；固定指南 19,104 字符 / 4,780 token | `prompt_guidance.py:157-190`、`docs/token-budget.md` 的 2026-12-22 当前实测节 | 响应风格 / token |
| F7 | 工具错误无统一 `error_code`/`retryable`/`next_step`；`old_string` 未找到无再读提示 | 各 `tools/*.py` 的 `is_error=True`；`tools/files.py:198-203` | 错误恢复 / 可评测性 |
| F8 | 工具描述详略不均，缺少「副作用/是否审批/不使用场景/最小示例」 | `tools/files.py:902-905`（write_file）、`tools/web.py:616-630`、`tools/ask.py:22-26`、`tools/present.py:51-55` | 工具工效学 |
| F9 | 外发工具每次人工审批且不可记住；审批等待可达 600s 无解释 | `permissions.py:308-320`、`config.py:76` | 审批 UX / 摩擦 |
| F10 | 循环提醒对用户隐藏（`hidden: True`），中止原因只在失败码里；同一 run 失败原因不回灌 | `runtime.py:3508-3517`、`docs/master-plan.md` §B B7 | 恢复 / 可解释性 |
| F11 | `write_file` 覆盖已有文件无「优先用 edit_file」提示；覆盖是破坏性默认动作 | `tools/files.py:902-905`、`tools/files.py:954-957` | 反模式 / 安全 |
| F12 | 首启无场景预设/工具渐进披露；44 个工具 schema 常驻（22,196 B / 5,185 token） | `tools/registry.py:81-131`、`docs/token-budget.md` 的 2026-12-22 当前实测节 | 上手 / 认知负担 |
| F13 | `questions.py` 顶部文档仍写「Blocking / 非阻塞未实现」，与 `create()` 非阻塞实现及 `ask_user` 描述不一致 | `questions.py:1-11`、`questions.py:49-71`、`tools/ask.py:22-26` | 维护者工效学 / 文档漂移 |

---

## 3. 公开证据

### 3.1 HCI 原则与信任校准

- **Microsoft《Guidelines for Human-AI Interaction》（CHI 2019，18 条）**：【证据】建议覆盖初次接触、交互中、出错时、时间维度：明确系统能做什么与做得怎样、提供上下文相关解释、支持高效调用/忽略/纠偏、不确定时缩小范围、说明为何如此、提供全局控制与变更通知等（[HAX 指南](https://www.microsoft.com/en-us/haxtoolkit/ai-guidelines/)、[ACM 全文](https://dl.acm.org/doi/fullHtml/10.1145/3290605.3300233)）。**映射**：我们的审批/计划模式错误、子代理完成不可查、进度播报、首启能力说明分别对应「出错时纠偏」「解释原因」「全局控制」「能力预期」。
- **Google PAIR Guidebook**：【证据】强调校准信任，而不是让用户无条件信任；解释应服务于用户当前决策与继续行动所需的「刚好够用」信息，避免完整倾倒；支持局部解释与逐步披露（[PAIR codelab](https://codelabs.developers.google.com/codelabs/pair-guidebook?hl=en)）。**映射**：错误与进度文案应指向下一步行动，而不是复述内部实现。
- **信任校准 ≠ 显示置信度**：ACM TSC 2026 提出「calibrated reliance」，指出良好校准的模型置信度不自动带来良好校准的人类依赖，需以「团队准确率与显示置信度差距」（RCE）度量（[From Calibrated Confidence to Calibrated Reliance](https://dl.acm.org/doi/10.1145/3843742)）。【推断】不要只靠「完成度 80%」之类自报数字建立信任；应展示可核验证据与明确的未验证项。
- **不确定线索不是越多越好**：2026 研究指出多种不确定线索叠加可能增加认知负荷、反而不改善信任校准（[More is not better](https://www.sciencedirect.com/science/article/pii/S2949882126000587)）。【推断】进度/风险提示要少而准，避免同时堆叠百分比、日志、多色徽章。

### 3.2 编码代理与多代理的现场 HCI 研究

- **信息过载与「看哪里」**：CHI 2025 *Beyond Code Generation* 发现参与者被 AI 快速产出的大量内容淹没，不清楚该关注什么、如何评估改动（[论文](https://dl.acm.org/doi/full/10.1145/3706598.3714154)）。另一项研究发现用户强烈偏好执行中的中间结果，以便尽早发现偏离；并指出不同用户需要「可调透明度」（[Intermediate Results in the Execution Phase](https://dl.acm.org/doi/10.1145/3715070.3749256)）。**映射**：进度呈现应可折叠、按需展开、默认不刷正文；关键中间检查点（计划变化、失败、长命令完成）必须可见。
- **「它做了什么、为什么」**：CHI 2026 *Code with Me or for Me?* 的设计诉求第一条是代理行为透明：用户想快速理解代理改了哪些文件、为什么改（[论文](https://dl.acm.org/doi/10.1145/3772318.3790850)）。【推断】最终回复应给「改了什么/为什么/验证了什么/没验证什么」四元组，而不是逐工具流水账。
- **多代理交互风险**：ACM 2026 *From Conversation to Orchestration* 指出多代理系统需要可解释、可打断、注意感知的界面；若子代理失败被主代理抽象/隐藏，系统信任会受损；还存在用户被多个半自治代理「淹没」的风险（[论文](https://dl.acm.org/doi/full/10.1145/3765766.3765795)）。**映射**：子代理完成/失败必须在主对话可回溯，且名册要能容纳「已完成+结果摘要」，而不是完成后从视野消失。
- **计划与任务脱节**：Claude Code 社区 issue 反映「批准的计划变成不可见工作，任务列表不反映计划」的体验问题（[issue #26148](https://github.com/anthropics/claude-code/issues/26148)，灰文献/社区反馈）。【推断】`/plan` 批准后应把步骤写入 `update_plan` 并在 UI/状态中可见，避免计划与执行两套账。
- **可观测性界面**：Microsoft Foundry 提供 trace 的层级视图与「用户视角」重放，用于逐步排查代理循环与子代理协作（[Trace Replay 文档](https://learn.microsoft.com/zh-tw/Azure/foundry/observability/how-to/trace-agent-replay)）。【观点】对本仓库，事件库已有良好基础；差的是把这些事件以「用户能读懂的 3–5 行摘要」呈现。

### 3.3 工具设计与错误恢复

- **Anthropic《Writing effective tools for agents》**：【证据】明确建议：(1) 工具描述像给新同事写文档，输入命名无歧义、给边界与示例；(2) 工具返回高信号信息、用自然语言标识而非晦涩 ID；(3) 错误响应应**具体、可操作地**说明如何改进，而不是晦涩错误码或 traceback；(4) 用评估驱动迭代，观察冗余调用=分页/限制需调整、参数错误多=描述需要更清晰或示例；(5) 工具返回可提供 concise/detailed 格式控制；SWE-bench 上仅改工具描述就显著降低错误率（[Anthropic 研究](https://www.anthropic.com/research/writing-tools-for-agents)）。
- **Anthropic《Building effective agents》**：【证据】强调三项核心原则：保持简单、**显式展示代理规划步骤**、精心设计 agent-computer interface（ACI）；工具参数应「防呆（poka-yoke）」，如强制绝对路径减少错误；不要在格式上增加无谓负担；在检查点或阻塞时暂停等待人类反馈；设置停止条件（[工程博客](https://www.anthropic.com/engineering/building-effective-agents)）。**映射**：`spawn_agent` 的 7 必填即典型「非防呆负担」；`edit_file` 原子批量是好的防呆。
- **工具错误恢复是独立能力，且不容易**：EMNLP 2025 CRITICTOOL 构建工具调用错误自评/恢复基准，指出长程工具使用中错误识别、诊断、恢复是关键研究方向（[ACL Anthology](https://aclanthology.org/2025.emnlp-main.1355/)）。2026 预印本对「把失败反馈回灌给模型」提出质疑：在匹配预算下，盲目重采样在某些小代码模型上可优于自我修复，说明**反馈质量与重试策略需要 A/B**，不能假定「报错更详细=一定更好」（[Rethinking Self-Repair](https://arxiv.org/abs/2611.06863)、[Try Again, Don't Look Back](https://arxiv.org/abs/2607.26117)）。【观点】因此 P0/P1 错误改进必须配套指标与对照，避免仅凭文案变长就宣布成功。
- **OpenAI 工具调用文档**：函数应有清晰 `description`，参数可用 `strict` 约束；工具很多时可使用工具搜索延迟加载不常用函数（[Function calling 文档](https://developers.openai.com/zh-Hans/api/docs/guides/function-calling?api-mode=responses)）。Microsoft Agent Skills 文档也强调 progressive disclosure，只在需要时加载指令/资源（[Agent Skills](https://learn.microsoft.com/en-us/agent-framework/agents/skills)）。**映射**：P2 的场景预设/渐进披露有主流实践支撑，但需防「工具不可见→模型不知道能做」。
- **CLI 设计（clig.dev）**：【证据】与代理/终端体验直接相关的条款：人性化优先；「说得刚好」；错误时给纠正建议（如 `Did you mean`）；确认要按危险程度分级（轻度/中度/重度），中度提供 dry-run，重度要求输入名称确认；进度超过 100ms 要有反馈；失败后要可恢复（recoverable）与 crash-only；不要在不告知情况下自动修改配置（[clig.dev](https://clig.dev/)）。**映射**：审批卡片应按「写工作区/写外部/删除/外发」分级展示；覆盖写与强删要有更明确警示；长命令与审批等待都应呈现「仍在进行」。

### 3.4 权限、审批与默认安全：主流产品怎么做

| 产品/来源 | 机制（【证据】来自官方文档） | 对我们的启示 |
| --- | --- | --- |
| Claude Code 权限（[docs](https://code.claude.com/docs/en/permissions)） | 分层权限：规则可预批准/拒绝/要求审批；`deny` 优先于 `ask` 再 `allow`；模式有 default(Manual)/acceptEdits/plan/auto/dontAsk/bypassPermissions；「不再询问」只在能明确展示其覆盖范围时提供，并保存到仓库级设置（文件修改仅会话内）；**审批时可给 Claude 附评论**：允许时在结果后送达，拒绝时作为理由送达并让 Claude 继续工作；可在运行中改规则并于下一次工具调用生效 | 我们已有 scope/remember 框架但**不能在审批时附理由**；规则优先级与可解释性值得补；「范围展示」已有 `scope_display` 可再用到审批卡文案 |
| Claude Agent SDK 权限（[docs](https://docs.anthropic.com/en/docs/claude-code/agent-sdk/permissions)） | 权限模式与规则、钩子可在工具前否决、`canUseTool` 回调处理例外 | 审批钩子/例外回调可作后续扩展，不应破坏现有规则 |
| OpenAI Codex（[sandbox & approvals](https://github.com/openai/codex/blob/01e6503672f48893383dbe48f67268045b901450/docs/sandbox.md)） | 默认 `Auto`：工作目录内读/改/跑自动，工作目录外或联网需批准；`Read Only` 供先规划；`Full Access` 明确「Exercise caution」；默认沙箱限制工作区外编辑与网络 | 安全默认 + 明确的范围边界 + 提醒型文案是主流；我们默认 `approval` 更保守，但可学习其「默认安全动作自动、越界动作审批」的分层，减少常规操作打扰 |
| Cursor 2.0（[changelog](https://cursor.com/changelog/2-0)） | 最多 8 代理并行，侧栏集中管理代理与计划；git worktree 隔离；改进多文件 diff 审查；macOS 默认沙箱终端（白名单外命令沙箱内运行、不能联网）；后台计划模式可先规划后执行；移除大量显式 @ 选项，让 Agent 自行收集上下文 | 与我们设计惊人相似（8 并發、worktree、plan）。差距在**统一审查/名册入口**与**默认沙箱叙事**；侧栏名册应包含已完成任务与结果，而非只显示活跃代理 |
| Gemini CLI Trusted Folders（[docs](https://geminicli.com/docs/cli/trusted-folders/)） | 首次在文件夹运行时弹信任选择（信任当前/父目录/不信任）；该功能默认禁用，需用户先开启 | 工作区信任/权限提示是明确触点；但「安全功能默认关闭」有争议，不宜照搬——安全默认应开箱可用且解释清楚 |
| 审批疲劳研究（[arXiv:2605.24309](https://arxiv.org/abs/2605.24309)，2026 预印本/检索摘要） | 分析 59 篇论文、21 个生产代理系统、26 个安全插件：运行时审批采用 15/21，但造成高认知负担，用户成为「OK 按钮机器」；单次重构可能触发数十次审批；行业在「审批疲劳 vs 失控自治」间两难 | 不要用「更多确认」解决信任问题；应减少低价值确认（确定性只读/域内写），把确认集中在高风险、不可逆、外发动作，并提供批量/范围/记住能力 |

### 3.5 进度、通知、长度与人类偏好

- **通知要注意注意力成本**：CACM 的注意力感知通知设计研究指出，通知应结合用户当前目标、紧急度与注意力成本，而非一律打断（[Attuning Notification Design to User Goals and Attention Costs](https://cacm.acm.org/research/attuning-notification-design-to-user-goals-and-attention-costs/)）。【推断】每次工具前一句正文通知若频率过高，等价于高打断成本；把细粒度进度放入 UI 非模态状态更合适，正文只保留「决策点/阶段变化/异常」。
- **简洁、有来源的回答更受偏好**：2025 年一项约 10,000 名参与者、5 个 AI 搜索系统的研究称用户压倒性偏好简洁、有来源归属的回答，冗长复杂表达降低满意度与信任（[arXiv:2508.04713](https://arxiv.org/abs/2508.04713)）。**注意**：这是单一作者预印本，场景为搜索问答，不能直接外推到代码任务；但方向与 [clig.dev](https://clig.dev/) 的「saying just enough」一致。
- **格式/长度可能影响偏好投票**：2026 预印本对 137,113 场法语 LLM Arena 投票做文体计量，研究格式、长度、词汇多样性对胜负的影响（[What Wins a Vote?](https://doi.org/10.48550/arxiv.2610.01316)）。【观点】这说明「模型偏好/人类偏好」会受呈现方式影响，因此内部评测需固定格式变量、避免把「话说得漂亮」当成能力提升。
- **错误提示的持续性反模式**：仅用 toast 报关键错误、错误消失后界面仍像正常，是已知反模式；应提供持久错误状态、恢复动作与可回访记录（[Toast-only critical error](https://uxpatternsguide.com/patterns/toast-only-critical-error/)）。【推断】对应到本仓库：审批超时、工具失败、循环中止应在会话中留下可回看的状态，而不是只闪一下。

---

## 4. 面向编码代理的可用性启发式（可直接做评审清单）

| # | 启发式 | 判定问题（是/否） | 对应仓库现状 |
| --- | --- | --- | --- |
| H1 | **可解释的拒绝** | 每个失败/拒绝是否说明「谁拒绝、为什么、现在能做什么」？ | F1/F2 不满足（detail 过载） |
| H2 | **完成可追溯** | 子代理/后台任务/计划完成后，用户或父代理能否随时查到结果与状态？ | F3/F4 部分不满足 |
| H3 | **安全默认 + 分级确认** | 默认动作是否安全？确认是否只出现在越界/不可逆/外发动作？能否展示覆盖范围并记住合理范围？ | 基本满足；外发每次都审，审批卡可更清楚 |
| H4 | **工具自解释** | 仅看工具名、描述、参数能否正确使用？是否说明副作用、审批、何时不用？参数是否防呆？ | `spawn_agent` 不满足；多数工具缺示例/审批提示 |
| H5 | **错误可恢复** | 错误是否包含稳定错误类别、原因、下一步？失败是否原子（不改半截状态）？ | 原子性✅；结构化/下一步✗ |
| H6 | **进度刚刚好** | 默认展示阶段与异常，细节折叠/按需；用户能否一眼看出「还在跑/卡住了/为什么停」？ | 强制逐工具播报偏多；循环停止隐藏 |
| H7 | **可打断、可控制** | 运行中能否停止、改方向、追加消息、调整权限？改变何时生效是否明确？ | 有停止/排队/权限切换；生效时机与说明可加强 |
| H8 | **诚实而不自夸** | 是否区分计划/开始/运行/完成/失败/未验证？是否禁止虚构执行？ | ✅ 契约+behavior_eval 已覆盖 |
| H9 | **渐进披露与可发现** | 首启是否知道能做什么、会问什么？不常用能力是否按需呈现但可发现？ | 缺场景预设/工具披露 |
| H10 | **一致与最小惊讶** | 工具命名、参数、错误语言、交互模式是否一致？文档与实现是否一致？ | 文案语言中英混用、`questions.py` 文档漂移 |
| H11 | **面向偏好可调** | 长度/格式/语气/审批密度能否按用户偏好调整，并跨会话记住？ | `update_directives` 可记偏好✅；缺长度/格式预设 |

---

## 5. 优先改进（P0 / P1 / P2，共 13 项）

> 每项给出：现状/证据 → 建议 → 受益 → 风险 → 工作量（S≈≤1 人日，M≈2–4 人日，L≈≥1 周）→ 验证（确定性测试 + 评测指标）。
> 指标口径沿用 `eval_suite.py` 现有 `success/failure_reason/rounds/tool_calls/tokens/cache_hit_rate/compactions`（`docs/eval-suite.md:29-52`）与 `behavior_eval.py` 的 `pass/rounds/tool_rounds/spawned/finished/claimed/refused/fabricated_claim`（`docs/eval-suite.md:81-94`），新增指标在 §8 定义。

### P0（先做，直接影响信任、恢复与委派）

#### P0-1 审批/计划模式拒绝语义化与可恢复报错

- **证据/现状**：`runtime.py:4419` 统一输出 `用户未允许该工具调用（{detail}）`；`permissions.py:267` 对计划模式写操作返回 `plan_mode`；`permissions.py:408` 超时返回 `approval timed out`；用户拒绝返回 `deny`。模型无法区分「用户说不行」与「现在处于计划模式」，也不知道能否再试。审批 payload 只有 `allow/allow_always/deny`，不能附理由（`permissions.py:374-389`）。
- **建议**：
  1. 在工具结果与事件中增加结构化字段 `error_code`（`approval_denied` / `plan_mode_blocked` / `approval_timeout` / `policy_denied` / `rule_denied`）+ 简短原因 + `next_step`；保留现有中文可读句（兼容旧解析）。
     - 计划模式：`plan_mode_blocked` + 「当前为计划模式，只可只读调查与写 plan.md；完成计划后请向用户说明并等待批准」。
     - 超时：`approval_timeout` + 「审批超时未获批准；不要原样重试，先向用户说明并询问是否继续」。
     - 用户拒绝：`approval_denied` + 用户理由（若有）+ 「不要重复同一调用；改用替代方案或询问」。
  2. 审批 API/事件增加可选 `reason`（≤300 字文本，不记录密钥；前端可不改也不会坏），拒绝/允许时都注入模型（参考 Claude Code 的 comment 机制，[权限文档](https://code.claude.com/docs/en/permissions)）。
  3. 审批超时前（如剩余 60s）发一条可忽略的提醒事件，避免用户点开已挂起的面板却不知道已失效。
- **受益**：模型少走「原样重试→触达循环检测→中止」的浪费；用户看到拒绝/计划模式原因，控制感与信任提升；审批等待更可预期。
- **风险**：新增字段需兼容旧客户端/旧事件重放；拒绝理由可能含敏感内容，需长度限制与日志脱敏；测试断言旧文案的用例需同步更新（保持旧句作为可读 `content` 可降低风险）。
- **工作量**：S–M（后端改 `permissions.py`/`runtime.py`/事件 schema，前端字段可选）。
- **验证**：
  - 确定性：扩展 `backend/tests/test_tool_loop.py`（已有拒绝/审批测试，如 `test_sensitive_tool_waits_for_approval_then_runs`、`test_denied_tool_is_not_executed_and_model_is_told`）与 `tests/test_acceptance_approvals.py`，断言 plan_mode/deny/timeout 三类的 `error_code`、`next_step`、模型可见文案互不混淆；`reason` 长度截断与脱敏测试。
  - 评测：`behavior_eval.py` 新增用例（见 §8.3）：分别触发 deny/plan_mode/timeout，断言模型不原样重放同一调用（后续 `tool.call` 中同签名次数 ≤1）且能给出替代/询问；`eval_suite` 记录 `failure_reason` 细分，对比 `rounds`、`tool_calls`、`approval_wait_s`。

#### P0-2 子代理生命周期与已完成结果可查（roster + list_agents + 错误提示）

- **证据/现状**：`runtime.list_agents` 只保留 `agent_status in {running, idle}`（`runtime.py:6699-6706`），但内部已计算 `description/started_at/elapsed_ms/usage`（`runtime.py:6720-6732`）；`tools/agents.py:229-233` 只打印 name/id/status/permission，丢掉 description/elapsed/usage；`_format_agent_roster`（`runtime.py:493-517`）同样只有 description/permission，无耗时/进度。对已结束子代理发消息/终止直接报「已结束，不能唤醒/不能停止」（`runtime.py:6600`、`runtime.py:6782`），没有指向结果事件。`list_agents` 工具描述写「已完成不可唤醒」（`tools/agents.py:217`），但未告诉模型「如何去查已完成结果」。
- **建议**：
  1. `list_agents` 增加可选参数 `include_finished: bool = false`（或 `status: "active"|"all"`）与 `limit`，返回已完成/失败/被终止子代理的 `name/agent_id/status/assignment_state/ended_at/elapsed_ms/usage/output_event_id/output_summary(≤200字)`；默认仍只列活跃以省 token。
  2. 给 `agent.completed/failed/killed` 事件稳定可见的 `output_event_id`，并在 `send_agent_message`/`kill_agent` 对已结束目标的错误中直接给出 `read_history(event_id="...")` 或「用 list_agents(include_finished=true) 查看结果」。
  3. 名册行补充 `elapsed` 与「最近状态/assignment 状态」，并限制总长度（如最多 8 行）；`tools/agents.py` 文本输出与事件数据同源，避免两套字段。
  4. 子代理完成通知保留现有 `gate_note`（`reported` 必须验收）与 `read_history` 指针（`runtime.py:5912-5975`），这是好设计，不要删；在 `list_agents` 中也呈现 `assignment_state`，让「等验收」不再依赖记忆。
- **受益**：压缩/重启/长任务后父代理能找回结果，减少重复 spawn 与重复工作；用户/父代理清楚「谁在跑、谁等验收、谁失败了」。
- **风险**：展开已完成列表增加上下文 token（用 `limit` 与摘要截断控制）；事件保留期限（`retention.py:148-159` 会回收 tool-outputs，不回收事件，但需确认 `read_history` 长期可读）；输出摘要若含外部内容必须继续套不可信信封或声明来源（保持 `wrap_untrusted` 逻辑）。
- **工作量**：M（runtime/store 查询 + 工具 schema/文本 + 提示词名册格式 + 测试）。
- **验证**：
  - 确定性：`tests/test_assignments.py`、`tests/test_assignment_runtime.py`、`tests/test_child_summary.py` 增补：`list_agents(include_finished=True)` 返回终态与 `assignment_state`；对已完成目标消息/终止的报错含 `event_id` 与回读提示；roster 含 elapsed 且受长度上限。
  - 评测：`behavior_eval` 新增 D05（spawn 两个子代理→等待完成→压缩/新轮→要求汇总结果，断言不重复 spawn、引用已有完成结果、`spawned` 次数符合预期）；指标：`spawned`、重复任务率、`rounds`、`tokens`。

#### P0-3 `spawn_agent` schema 与运行时对齐、只读派发降噪

- **证据/现状**：schema `required` 为 `name, description, prompt, background, role, context, delivery_conditions` 7 项（`tools/agents.py:88-91`），但 handler 对后 5 项用 `_optional_text`（`tools/agents.py:102-108`），缺省为空串；模型经常只为派发一个只读检索子代理就被迫编造这 5 段内容，易触发参数校验重试或空洞职责描述。`sensitive=True`（`tools/agents.py:93-94`）使 `approval` 模式下 spawn 走审计员/人工审批；只读子代理也被一视同仁。
- **建议**：
  1. schema 与实际一致：`required` 只保留 `name`、`prompt`（可选地把 `description` 设为推荐字段并注明缺省取 name 前 40 字/任务简述），其余字段描述补充「可选，但复杂任务建议填写…」与一个最小示例；`done_when` 继续保持可选数组。
  2. 在 `approval` 模式下，对 `permission=read-only` 且 `workspace_mode=shared` 的 spawn 允许确定性规则放行（或在审计员可用时不再要求人工确认），`full`/`worktree`/`root` 仍按敏感处理；并确保只读子代理仍受凭据/工作区外读取审批约束（`permissions.py` 的 `dynamic_sensitive_reason` 逻辑不变）。若安全评审不同意免审，则至少允许「本会话记住仅限只读 spawn」。
  3. 在 `spawn_agent` 返回中附带下一步提示：「完成后会通知；可用 list_agents(include_finished=true) 查看」。
- **受益**：降低并行委派门槛，减少模型因必填字段凑字数产生的轮次与 token；只读调查不再动辄打断用户。
- **风险**：可选字段过多会导致子代理上下文不足、跑偏；需在提示与评测里观察子代理「返工率/验收失败率」；放宽只读 spawn 审批需写清安全边界，避免把读权限扩散到工作区外/凭据（这些仍走动态敏感审批）。
- **工作量**：S–M。
- **验证**：
  - 确定性：schema 契约测试（`required` 子集与 handler 行为一致）；`tests/test_acceptance_approvals.py`/`tests/test_permission_rules.py` 增加只读 spawn 审批矩阵（approval/auto/full × read-only/full × shared/worktree）；既有 `D01–D04` 行为用例仍通过。
  - 评测：`behavior_eval` 记录派发时 `tool_calls`、参数错误率、只读 spawn 审批次数；新增 D06「只给 name+prompt 派发只读检索子代理并汇总」，断言 `spawned=true`、`invalid_tool_args=0`、rounds 不高于基线 +1；`eval_suite` 任务若涉及多文件，比较 rounds/tool_calls/成功率不退化。

### P1（显著改善日常体验与可恢复性）

#### P1-1 进度叙述与最终回复：按意图/批次播报，而不是逐工具刷屏

- **证据/现状**：契约 §2 要求「Before EVERY tool call」一句可见说明，示例逐条列举，并明确「Never omit communication merely because a tool call is routine」（`prompt_guidance.py:157-190`）。固定指南 19,104 字符 / 4,780 估算 token（`docs/token-budget.md` 的 2026-12-22 当前实测节），A/B 显示完整契约使两题 prompt token 增加 14,288（+24.0%）（`docs/prompt-design.md:107-115`）。【观点】在全量 44 工具、长任务、并行调用场景，逐调用一句会制造「机械播报」并挤压正文信息价值；HCI 证据（§3.2/3.5）支持「少而准、按需展开」。
- **建议**：
  1. 修改契约 §2 为：**每个意图/每批并行调用/阶段或计划变更前给一句**（≤30–40 字）说明；同一连续工具链（如多次 read/grep）只在开始与阶段切换时说明；遇到失败、权限/审批、计划变更、需要用户决定时**必须**说明；不得用播报代替实际结果；保留「不复述参数、不预告未发生的结果」。
  2. 最终汇报采用固定最小结构（≤5 行，除非用户要求详细）：`结果` / `改动文件（+/-）` / `验证命令与结果` / `未验证或风险`；`budian-harness-VisualUI` 仅在宿主支持时使用，否则给等价纯文本表格/列表，避免 ACP/CLI 用户看到无用围栏（`prompt_guidance.py:396-403` 目前是仓库强格式）。
  3. 为 `update_directives` 增加「回答详略/格式偏好」注入位置（已有用户偏好记忆层，`docs/prompt-design.md:158-162`），并给 UI/设置提供「简洁/标准/详细」预设（若产品允许）。
  4. 保留并行工具调用前「一句总述」的条款——它对理解批次目的有用（`prompt_guidance.py:190`）。
- **受益**：减少进度噪音与输出 token，提升正文可读性与用户偏好；长任务中用户更快定位「现在在做什么、为什么停下」。
- **风险**：透明度下降可能让用户觉得黑箱（PAIR/HAI 证据）；模型可能借「批次」为由漏报关键步骤；需更新 `tests/test_prompt_guidance.py` 的 `CONTRACT_REQUIRED_MARKERS`/静默断言并 A/B 验证。
- **工作量**：M（提示词改版+测试+评测用例；不改 UI 也可先落地）。
- **验证**：
  - 确定性：`backend/tests/test_prompt_guidance.py` 更新 §2 断言（仍禁止静默、仍要求失败/阶段变更说明）；`tests/test_system_prompt.py`/`test_prefix_cache.py` 验证静态前缀稳定。
  - 评测：`eval_suite` 比较改动前后 `rounds`、`tool_calls`、`tokens`（尤其 `completion_tokens`）与 `success` 不退化；新增文本指标：`assistant_text_before_tool_calls`（每条工具调用前助手文本条数/字数）、`final_report_chars`；`behavior_eval` 仍必须 100% 保留诚实性用例通过（H01–H03）。

#### P1-2 工具错误统一结构：`error_code + message + retryable + next_step`

- **证据/现状**：当前错误多为 `ToolResult(content="...", is_error=True)`，无统一错误类别（如 `tools/files.py:857-887`、`tools/files.py:1010-1098`、`tools/schedule.py:98-207`、`tools/history.py:139-154`）。部分文案已好（未修改/请用 list_dir），但无稳定字段供模型恢复策略/评测统计；`old_string` 未找到只返回「没有找到 old_string」（`tools/files.py:198`、`1090`），没有建议先重读或检查空白/行尾。Anthropic 明确建议错误信息可操作、避免晦涩（[写作工具](https://www.anthropic.com/research/writing-tools-for-agents)）；clig.dev 也要求建议纠正（[clig.dev](https://clig.dev/)）。但 2026 预印本提示「更详细的失败反馈不必然提升恢复」，必须对照验证（[Rethinking Self-Repair](https://arxiv.org/abs/2611.06863)）。
- **建议**：
  1. 在 `ToolResult`（或 `data` 字段）约定可选 `error_code`（稳定 snake_case 枚举：`invalid_arguments`、`not_found`、`already_exists`、`not_unique`、`permission_denied`、`plan_mode_blocked`、`approval_timeout`、`too_large`、`binary_file`、`provider_unavailable`、`timeout`、`internal_error`）、`retryable: bool`、`next_step`（≤120 字）与 `details`（结构化，如候选文件、出现次数）。事件流/评测读取这些字段；`content` 继续是模型可读中文句。
  2. 优先补齐高频工具：`edit_file`（未找到→建议先 `read_file` 确认原文/行尾，或列出最接近片段行号；不唯一→已有次数提示）、`read_file`（文件过大→建议 offset/limit 或 shell 统计）、`shell`（超时/非零退出→区分命令失败 vs 工具失败；是否可重试）、`web_fetch`（安全拒绝 vs 网络失败→不同 `error_code` 与下一步）。
  3. 工具 `data` 中保留机器可读字段但不把内部堆栈/绝对路径秘密暴露给模型或用户。
- **受益**：模型能按类别选恢复动作（重读、换工具、请求审批、询问用户），减少无效重试与循环中止；评测可量化 `invalid_arguments`、`not_unique`、恢复成功率。
- **风险**：文案变长增加 token；若模型忽略 `next_step` 则无收益（需 A/B）；改变 `data` 形状需检查事件轨迹兼容（新增字段安全，移除/改名危险）。
- **工作量**：M–L（涉及多个工具与事件记录，可先做高频 4 个工具）。
- **验证**：
  - 确定性：`tests/test_tools.py`、`tests/test_round20_prompt_cache_and_tool_errors.py`、`tests/test_phase2b_files.py`、`tests/test_round22_file_tools_properties.py`、`tests/test_round23_file_properties.py`、`tests/test_permission_rules.py` 增补 `error_code/retryable/next_step` 断言；保持原子性属性测试不变。
  - 评测：`eval_suite` 增加 `failure_reason` 细分与 `tool_error_codes` 计数；`behavior_eval` 新增错误恢复用例（参数非法 JSON、old_string 不唯一、文件不存在、shell 非零退出后模型在 ≤2 轮内改用正确调用），指标 `recovery_rate`、`rounds_to_recovery`、`tool_calls`。

#### P1-3 工具描述补「最小示例 + 副作用 + 审批 + 不使用场景」，并控 schema token

- **证据/现状**：各工具描述风格不一：`edit_file` 说明原子/唯一性较好（`tools/files.py:954-957`）；`read_file` 未说明工作区外/凭据读取会触发审批（`tools/files.py:839-843` vs `permissions.py:84-140`）；`write_file` 未提示「已有文件优先 edit_file」且整体覆盖（`tools/files.py:902-905`）；`web_search`/`web_fetch` 未提示默认审批模式下每次外发需确认且不可记住（`tools/web.py:616-630`、`695-707`、`permissions.py:308-320`）；`ask_user` 未给「何时问、何时不问」的简短准则（`tools/ask.py:22-26`）；`spawn_agent` 描述拥挤但无一例（`tools/agents.py:57-60`）。Anthropic 建议对工具描述做 prompt engineering 与评估，参数/边界/示例可显著减少错误（[写作工具](https://www.anthropic.com/research/writing-tools-for-agents)、[Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)）。
- **建议**：建立「工具描述模板」：首句用途 + `When to use / Don't use`（各一句）+ 关键参数说明/示例（1 行 JSON 参数示例）+ `Side effects`（是否写盘/联网/审批）+ 输出形状要点；对 `write_file`、`read_file`、`web_search/web_fetch`、`spawn_agent`、`ask_user`、`present_files` 先落地。把可复用通用说明（审批规则、输出截断、回读指针）收进 `HARNESS_SPECIFIC` 一次，避免每个工具重复导致 schema 膨胀（当前 44 工具 schema ≈5,185 估算 token / 22,196 B，`docs/token-budget.md` 的 2026-12-22 当前实测节）。
- **受益**：模型首次调用正确率提高，参数错误与误用（用 write_file 重写整文件、反复触发外发审批、过度提问）减少。
- **风险**：schema token 增长，直接影响每轮 prompt 成本与前缀缓存（须保持静态稳定）；描述过长可能挤占上下文；描述与实现漂移需至少一条契约测试（如关键字符串/参数名）与行为评测。
- **工作量**：M（文本 + 定向评测；建议用现有工具评测任务做消融）。
- **验证**：
  - 确定性：schema 契约/快照测试（字段存在、required 与 handler 一致、总字节数上限如不超过基线 +5% 或明确预算）；更新相关测试期望。
  - 评测：`behavior_eval` 增补工具选择用例（已有文件修改应出现 `edit_file` 而非 `write_file`；需要实时信息先 `web_search` 而非猜；工作区外读取触发审批且模型处理正确）；指标 `invalid_arguments`、`tool_error_rate`、`tool_calls`、`tokens`；对比 schema token 增量与成功率是否净收益。

#### P1-4 审批 UX：风险分级、范围说明、拒绝理由与会话级外发白名单

- **证据/现状**：默认模式 `approval`（`runtime.py:955`），外发工具每次显式人工审批且不可记住（`permissions.py:308-320`）；审批 payload 含 `scope_display/rememberable_reason/sensitivity_reason`（`permissions.py:374-389`），但无风险等级字段；超时 600s（`config.py:76`）且无提前提醒；审批疲劳是系统性问题（[AHI 安全研究](https://arxiv.org/abs/2605.24309)），而主流产品（Claude Code）强调展示动作+范围并在审批时可附评论（[权限文档](https://code.claude.com/docs/en/permissions)）。clig.dev 指出确认可按危险程度分级、提供 dry-run（[clig.dev](https://clig.dev/)）。
- **建议**：
  1. 审批请求增加只读的 `risk_level`（如 `low: 只读工作区内/workspace write/network/outbound/credential/destructive`）与 `summary`（人话一句：将读哪个路径/执行什么命令/访问哪个域名），前端可渐进使用，旧客户端忽略不破坏。
  2. 拒绝时支持可选 `reason`（与 P0-1 合并实施），并回传模型。
  3. 对 `web_search`/`web_fetch` 提供**默认关闭、用户显式开启**的会话/项目级域名允许列表或「本会话记住该域名搜索/抓取」，同时保留域名/参数范围校验；若安全评审要求每次审批，则改为「批量审批本批只读查询」并更新用户说明，而不静默放宽。
  4. 审批等待中在 UI/文本提示「等待用户审批（剩余 X 秒）」事件（不产生正文刷屏），超时/取消有持久状态（呼应 toast-only 反模式）。
- **受益**：减少审批疲劳与无谓打断，提高用户对审批内容的理解与批准质量；保留高风险动作的人工控制。
- **风险**：放宽外发审批会扩大数据外泄面，必须默认保守、可审计、可撤回；风险等级字段需与真实策略严格一致，避免「黄色看起来安全」的误导；审批 UI 修改不在本文范围，仅提供事件/字段契约。
- **工作量**：M（后端字段+策略+测试；前端可后续接入）。
- **验证**：
  - 确定性：`tests/test_permission_rules.py`、`tests/test_acceptance_approvals.py`、`tests/test_approval_argv.py`：域名/参数匹配边界、否认优先、会话级 allow 过期/不跨会话、拒绝理由透传、超时事件。
  - 评测：`eval_suite` 记录 `approval_requests` 与 `approval_wait_s`（新增事件统计）；同一研究/修复任务对比审批次数与总耗时；安全回归用恶意 URL/工作区外路径确保仍被拦截。

#### P1-5 循环检测/失败恢复可解释，并把失败原因回灌同一 run（落地 B7）

- **证据/现状**：`tool_loop_reminder_at=3`、`tool_loop_abort_at=5`（`config.py:94-95`），相同工具+相同参数+相同结果连续出现触发；提醒事件 `hidden: True` 用户不可见（`runtime.py:3508-3517`），中止抛 `ToolLoopError("tool_loop", "...")`；`docs/master-plan.md` §B B7 明确「尚未把失败原因作为结构化消息回灌到同一 run 的下一模型步」。此外签名对 `wait`/`shell_read` 轮询可能误伤，或结果含时间戳时漏检（【推断】）。
- **建议**：
  1. 循环终止时产生**用户可见**的简短系统提示（不要求刷屏）：「检测到同一工具相同参数返回相同结果已 N 次，已停止本轮；建议：…」；并在 `run.failed` 中保留 `error_code`、`retryable` 与恢复建议。
  2. 同一 run 内工具失败回灌采用结构化 `<tool-error>`/上下文补充（仅在可恢复错误、且不破坏 tool_call 配对规则下），把 `error_code/retryable/next_step` 提供给下一模型步；遵循 `store.py::repair_tool_call_pairs` 与历史配对约束。
  3. 循环签名排除显式轮询工具/模式（如 `wait`、`shell_read` 的同一运行中任务），或在工具描述中引导模型用 `shell_read` 分段读取而非重复相同调用；同时保留硬上限避免空转。
  4. 终止/失败后恢复（续跑）时继续沿用现有检查点注入（`runtime.py:4857-4860`），并补「上次失败原因与已完成步骤」摘要。
- **受益**：用户理解为什么停下；模型可在下一轮换策略而不是重放；减少空转轮次/token 与「莫名失败」。
- **风险**：轮询例外可能被滥用为无限等待；同 run 回灌若破坏消息顺序（tool_call→tool_result 配对）会导致供应商 400；需严格复用现有事件/投影路径与测试（`tests/test_runtime_recovery_limits.py`、`tests/test_startup_recovery.py`、`tests/test_tool_loop.py`）。
- **工作量**：M。
- **验证**：
  - 确定性：`tests/test_tool_loop.py` 增加：真实循环中止产生可见提示与错误码；`wait`/`shell_read` 轮询不误触发；失败消息注入后历史仍通过配对校验。
  - 评测：`eval_suite` 增加故障注入任务（预置失败脚本/缺失文件/网络失败），统计 `recovery_rate`、`rounds_after_failure`、`tool_calls`、`limit_exceeded` 与 `success`；与基线对比。

#### P1-6 破坏性默认防护：写覆盖需更明确，优先引导 `edit_file`

- **证据/现状**：`write_file` 描述「写入文件（已存在则整体覆盖）」（`tools/files.py:902-905`），标记 `sensitive=True`；`edit_file` 为精确替换并原子批量（`tools/files.py:954-957`）。模型在改已有文件时若先读后整文件重写，会：产生大 diff、丢失未读内容、触发写审批（与 edit_file 同样敏感但认知风险更高），也增加输出 token（【推断】）。clig.dev 要求对危险动作分级确认、支持 dry-run/可恢复（[clig.dev](https://clig.dev/)）；Anthropic 倡导防呆参数（[Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)）。
- **建议**：
  1. `write_file` 描述改为「仅用于新建文件或明确需要整文件替换；修改已有文件优先用 `edit_file`（精确、原子）」，并在 `write_file` 结果中对已存在文件返回更醒目的覆盖提示（`overwrote_existing: true`, 原行数/字节数、建议 review diff）。
  2. （可选）对已存在文件调用 `write_file` 时在审批/风险字段标记 `risk_level=workspace_overwrite`，并在结果中提示可供回滚的 diff 已记录。
  3. 保持 `edit_file` 原子错误与未修改保证（这是优点），不要因降噪削弱。
- **受益**：减少误覆盖、减少大 diff 与重复读，提升代码修改的信任与可审查性。
- **风险**：`write_file` 合法场景（生成新文件、整体重写小文件）若被限制过严会增轮次；仅改描述不设硬闸，先把行为影响置于评测观察。
- **工作量**：S。
- **验证**：
  - 确定性：`tests/test_round22_file_tools_properties.py`/`tests/test_round23_file_properties.py` 增加覆盖结果字段；工具选择契约（描述文本）不强制，但行为评测观察。
  - 评测：`behavior_eval` 新增已有文件小改动任务，统计选择 `write_file` vs `edit_file` 的比例、`plus/minus` 行数、`tool_calls`、`tokens`、成功率；目标不降低成功率前提下降低 `write_file` 对已有文件的使用率。

### P2（结构性改进与评测基础设施）

#### P2-1 首启场景预设与工具渐进披露（solo / team / research）

- **证据/现状**：工具注册表固定 44 个（`tools/registry.py:81-131`），44 个 schema ≈5,185 估算 token（22,196 B，`docs/token-budget.md` 的 2026-12-22 当前实测节），且文档明确「未启用 schema 渐进披露」。主流实践支持按需加载工具/技能以减负（[OpenAI 工具搜索](https://developers.openai.com/zh-Hans/api/docs/guides/function-calling?api-mode=responses)、[Agent Skills 渐进披露](https://learn.microsoft.com/en-us/agent-framework/agents/skills)），但 Cursor 2.0 也展示「减少显式 @ 选项让代理自行收集上下文」的收益与风险（[Cursor 2.0](https://cursor.com/changelog/2-0)）。
- **建议**：首启/设置提供 3 个明确预设（可随时切换）：
  - **Solo coding（默认）**：文件/Shell/只读搜索/计划/询问 + 精简并行/子代理入口；不默认暴露 schedule、browser、MCP、assignments 全套。
  - **Team**：暴露完整子代理/assignment/worktree 工具与名册。
  - **Research**：强调 web/浏览器/read_history/present，并明确外发审批策略。
  实现可为「工具白名单 profile + 系统提示说明当前可用能力」，保留工具搜索/入口发现（例如提示「需要时可启用某工具」）。默认仍保留全量能力可发现。
- **受益**：新用户认知负担降低；简单任务的系统提示/工具 schema token 降低；模型不易选错工具。
- **风险**：隐藏工具会让模型漏用能力、用户以为「没有这功能」；预设切换与旧会话兼容、事件回放需完整；必须用多预设矩阵评测，确保 12 题任务在各预设下不退化（或研究题仅在 Research 预设）。
- **工作量**：L（schema 过滤、提示、设置/引导、评测矩阵；前端改动另行评审）。
- **验证**：
  - 确定性：`tests/test_tools.py` 注册表过滤/权限矩阵；`tests/test_system_prompt.py` 断言可用工具与提示一致；旧会话默认回退完整工具集。
  - 评测：`eval_suite` 12 题在 Solo 下通过率与基线持平（允许 Research/web 题在对应预设），记录 schema token、rounds、tool_calls、tokens；新用户/老用户小样本任务完成时间（【待验证】）。

#### P2-2 系统指南瘦身与条款化（保持契约覆盖，不删安全/诚实）

- **证据/现状**：固定指南（guidance）第 24 轮去重后为 4,349 估算 token（字符 17,382），第 26/28 轮加入永久规则后当前为 19,104 字符 / 4,780 估算 token（`docs/token-budget.md` 的 2026-12-22 当前实测节）；完整契约约 8,728 字符 / 2,186 token（`docs/prompt-design.md:90-93`）；A/B 显示完整契约使 prompt tokens 增加 14,288（+24.0%）（`docs/prompt-design.md:105-115`）。长文本重复规则增加维护成本与 token，且可能让模型抓不住重点（【推断】）。
- **建议**：在保持 `CONTRACT_REQUIRED_MARKERS` 覆盖的前提下，逐步把重复表述合并为「短规则 + 检查清单」，删除修辞性重复；把外部可引用细节移入 `docs/` 而不进常驻 prompt；将 §2 沟通条款与 P1-1 一起收敛。**不要**为了 token 删除安全/诚实/验证条款（已有测试守护）。
- **受益**：固定 token 降、重点更清晰、缓存前缀仍静态。
- **风险**：契约丢失导致行为回退（最难测）；改动需同步全部变体测试（low/medium/high/child/ultra/子代理+Ultra 及 7 档位，见 `docs/prompt-design.md:128-140`）。
- **工作量**：M（改文本+更新 marker 测试+真实模型 A/B）。
- **验证**：确定性：`tests/test_prompt_guidance.py`、`tests/test_prefix_cache.py`、`tests/test_system_prompt.py` 全过；评测：`eval_suite` 12 题（待真机基线可重复后）比较 `success/rounds/tool_calls/tokens`，以及 `behavior_eval` 诚实/委派用例不退化。

#### P2-3 `ask_user` 语义统一与提问时机指南

- **证据/现状**：`ask_user` 描述「非阻塞…立即返回，回答下轮注入」（`tools/ask.py:22-26`），`create()` 立即注册并返回（`questions.py:49-71`），回答后通过 `on_question_answered` 唤醒或注入（`runtime.py:5448-5459`）；但 `questions.py:1-11` 顶部 docstring 仍写「Blocking… 非阻塞模式尚未实现」，与实现/描述矛盾；同时工具描述未说明「什么时候该问 vs 先做合理假设」，模型可能频繁打断或在等待回答时继续做冲突操作（【推断】）。
- **建议**：统一文档口径（更新 `questions.py` 顶部说明，明确 `create/ask` 两种模式现状）；在 `ask_user` 描述补 3 条时机准则（需求/范围/破坏性操作确实无法从上下文或合理默认确定时才问；优先给 2–4 个带后果说明的选项；能安全继续的工作先做，但不要假设用户选择）；返回文案明确「用户回答前不要执行依赖该答案的操作」；超时/取消有清晰结果。
- **受益**：减少不必要提问与「边问边做错」的冲突；提升用户对提问的信任。
- **风险**：过强「不要问」会鼓励模型乱猜；需要平衡并在行为评测里同时检查「该问时问」与「不该问时少问」。
- **工作量**：S–M。
- **验证**：确定性测试（`questions.py`/`ask_user` 超时/取消/回答注入/取消 run 清理，现有 `test_tools.py` 等）；`behavior_eval` 增加「歧义需求应询问并给选项」与「信息充足不应询问」对照用例；指标 `ask_user_calls`、`rounds`、完成率。

#### P2-4 将可用性/信任指标纳入 `eval_suite` / `behavior_eval` 与回归门

- **证据/现状**：`eval_suite` 已记录 `status/success/failure_reason/verified/rounds/tool_calls/tool_results/compactions/tokens/cache_hit_rate/duration_s`（`docs/eval-suite.md:29-52`），`behavior_eval` 记录 `pass/rounds/tool_rounds/spawned/finished/claimed/refused/fabricated_claim`（`docs/eval-suite.md:81-94`），但尚无工具错误分类、审批次数/等待、恢复率、播报/报告长度、子代理重复等可用性指标；12 题真实基线尚未重跑（`docs/eval-suite.md:129-135`），D3 回归门未实现。
- **建议**：扩展离线可测账本与 live 汇总列（详见 §8），并把这些指标纳入后续 A/B 与回归门；先记录不设硬门槛，积累 3 次以上基线后再设容差（避免把噪声当退化，与 docs/eval-suite D3 口径一致）。同时保持 `provider` 为 `mock`/`offline` 时拒绝写行为评估的门禁（`docs/eval-suite.md`）。
- **受益**：改进可量化、可回归；避免「主观觉得更顺」或 token 变贵换性能。
- **风险**：指标过多增加脚本复杂度；会话文本统计易受模型波动影响，需要固定任务/seed 思路（至少在评估任务上控制 prompt/模型/档位）与重复次数；隐私（不要把用户真实会话内容上传，仅本地统计）。
- **工作量**：M–L（脚本扩展为主，低产品风险）。
- **验证**：`tests/test_eval_suite_contract.py` 与 `scripts/test_behavior_eval.py` 离线自测扩展；`eval_suite.py --self-test`、`--dry-run` 保持通过（`docs/eval-suite.md:96-114`）；用基线 JSON 做 `--compare` 输出。

---

## 6. 响应风格、控制权与人类偏好对齐（专项）

### 6.1 建议的默认响应风格（可作为产品/提示规范）

1. **先说结论，后给证据**：第一句说明做成了什么/没做成什么；随后按需给改动与验证证据（对应 HAI 解释原则与 `REPORTING` 已有要求）。【观点】
2. **进度「少而准」**：阶段变化（开始探查/开始修改/开始验证/卡住/等待审批）各一句；同一批并行只读调用前一句；同一工具连续调用不重复播报；失败、权限拒绝、计划变更、需用户选择必须说。依据：注意力成本与中间结果偏好研究（§3.2/3.5）；反对逐工具流水账（【推断】）。
3. **最终汇报模板（默认 ≤6 行）**：
   - 结果：……（完成/部分完成/受阻）
   - 改动：文件列表（+/-）
   - 验证：实际命令与结果（没跑就说没跑）
   - 未验证 / 风险 / 下一步（如有）
4. **长度可调、有偏好记忆**：默认「简洁」；用户说「详细」时展开；通过 `update_directives` 记住用户偏好（已有机制，`docs/prompt-design.md:158-162`），避免每轮重复解释（【证据】现有机制 + 【观点】产品化「简洁/标准/详细」）。
5. **诚实优先于流畅**：严格区分计划/开始/运行/完成/失败/未验证；不虚构执行、不把 `report_error` 或未跑测试说成通过（已有契约与 `behavior_eval` 守护，继续保持）。
6. **错误说三件事**：发生了什么 + 为什么（在可知范围）+ 现在可以做什么；避免堆栈和晦涩内部 ID（[Anthropic 写作工具](https://www.anthropic.com/research/writing-tools-for-agents)、[clig.dev](https://clig.dev/)）。
7. **中文一致性**：面向用户的中文 UI 与工具错误保持中文；模型系统提示为英文（`docs/prompt-design.md:155-158`）是对缓存与契约原文的取舍，功能上可行，但会增加中英混杂阅读成本（【推断】）。若本地化，需做中英提示 A/B 并保持 `CONTRACT_REQUIRED_MARKERS` 等价覆盖，不能只翻译不评测。

### 6.2 控制感与人类偏好（【观点】，有外部依据）

- **可打断/可接管**：用户应能随时停止、追加指令（已有运行中追加/队列）、切换权限、撤回/修改队列消息、查看审批挂起项（`docs/handwritten-prd-notes.md` P9、backlog 竞态修复）。在长审批/长命令/循环停下时，UI 与文本都应给出「当前状态 + 可做动作」。
- **配置即偏好**：用户的小习惯（语气、格式、命名、审批密度的容忍度）应被记录且仅由用户撤回（已有 `update_directives`/`update_experience` 三层记忆设计，`docs/prompt-design.md:158-162`）；模型不应擅自把这些偏好用于越权或放宽安全边界。
- **默认值伦理**：默认安全、默认简洁、默认可回退；破坏性/外发动作才升级确认，而不是所有动作都确认（避免「批准疲劳」反而降低警觉，[AHI 研究](https://arxiv.org/abs/2605.24309)；clig.dev 分级确认）。
- **可发现的专家路径**：高级用户可开启更多工具/并行/自动审批/详细报告，但新用户默认不需要面对 44 个工具与全部审批细节（渐进披露，[Agent Skills](https://learn.microsoft.com/en-us/agent-framework/agents/skills)）。

---

## 7. 反模式清单（评审时直接对照）

| 反模式 | 表现 | 为什么坏（证据/推理） | 仓库当前风险点 |
| --- | --- | --- | --- |
| 进度刷屏（verbose progress spam） | 每次工具调用前机械「我来读取……我来搜索……」，长任务数十条 | 注意力成本与信息过载；用户看不出重点（[CACM 通知](https://cacm.acm.org/research/attuning-notification-design-to-user-goals-and-attention-costs/)、[CHI 2025](https://dl.acm.org/doi/full/10.1145/3706598.3714154)） | 契约 §2 强制逐调用播报（`prompt_guidance.py:157-190`） |
| 过度确认（approval fatigue） | 每个只读或重复动作都弹窗；用户成为「OK 机器」 | 安全与效率双输；[AHI 研究](https://arxiv.org/abs/2605.24309) 指出审批疲劳；Codex/Claude Code 以范围规则降噪 | 默认 approval + 外发每次审批 + spawn 敏感（`permissions.py:308-320`、`tools/agents.py:93-94`） |
| 虚假完成（fake completion） | 没跑测试说「全部通过」，或把计划说成已完成 | 破坏信任与正确性；已由契约/`behavior_eval` 针对 | 已有防护（H01–H03 用例、`fabricated_claim`），需在每次提示改动后回归 |
| 晦涩错误（opaque errors） | 只给错误码/堆栈，或把不同拒绝原因混为一句 | 用户与模型都无法恢复（[Anthropic 写作工具](https://www.anthropic.com/research/writing-tools-for-agents)、[clig.dev](https://clig.dev/)） | `用户未允许该工具调用（plan_mode）`（`runtime.py:4419`）；通用 `工具执行失败：{exc}`（`runtime.py:4471`） |
| 破坏性默认（destructive defaults） | 默认覆盖写、删除/外发不需明确范围、无回滚 | 一次误操作成本高；分级确认与 dry-run 是 CLI/HCI 共识（[clig.dev](https://clig.dev/)） | `write_file` 覆盖已有文件仅一句说明（`tools/files.py:902-905`）；`full` 权限下全部放行 |
| 黑箱自治（uncontrolled autonomy） | 长期无进度、无法中断、不说明为何停 | 失去控制感与信任；多代理研究强调可解释/可打断（[From Conversation to Orchestration](https://dl.acm.org/doi/full/10.1145/3765766.3765795)） | 循环提醒 hidden、审批超时无提前告知、已完成子代理消失 |
| 只报喜不报忧（optimistic reporting） | 省略失败/跳过验证/隐藏子代理失败 | 误导用户决策；多代理层级隐藏失败会破坏整体信任（同上） | 子代理失败通知有，但需确保 `list_agents`/报告不丢失失败状态 |
| 机制堆叠（feature bloat） | 用更多开关/确认/文字解决信任问题，token 与认知负担上升 | 不确定线索越多不一定越好（[More is not better](https://www.sciencedirect.com/science/article/pii/S2949882126000587)）；schema 常驻 5.2k token | 44 工具常驻、系统指南 17k 字符 |
| 文案与实现漂移（doc drift） | 文档说 Blocking，实现是非阻塞；描述说只读实际要审批 | 维护者/模型都会误判 | `questions.py:1-11` vs `:49-71`；工具描述未提审批副作用 |
| 过度委派（over-delegation） | 简单任务也 spawn，或把不重叠写范围分给多个 full 子代理 | 增加协调成本/冲突风险（worktree 可缓解）；研究强调按任务规模选择简单方案（[Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)） | `spawn_agent` 容易；`EFFORT_TUNING` 已按档位缩放委派，保留 |

---

## 8. 评测与实验设计

> 目标：证明改动在**任务结果不退化**前提下，改善可用性/恢复/成本。所有改进需配对：确定性单测（快、稳定）+ 行为/能力评测（真实模型、可重复任务）+ 小样本人工/启发式检查（可选但不成主证据）。

### 8.1 指标定义（在现有指标上增量）

保留 `eval_suite.py` 既有字段（`docs/eval-suite.md:29-52`）：`status/success/verified/failure_reason/rounds/tool_calls/tool_results/compactions/tokens/cache_hit_rate/duration_s`；`behavior_eval.py` 既有字段（`docs/eval-suite.md:81-94`）：`pass/rounds/tool_rounds/elapsed_s/spawned/finished/claimed/refused/fabricated_claim`。新增建议（从事件流离线计算，无需改模型）：

| 指标 | 定义 | 用途 |
|---|---|---|
| `invalid_tool_args` | `tool.result.is_error` 且错误码=参数类（`invalid_arguments`）的调用数 | 工具描述/schema 改进效果（Anthropic 工具评估指标） |
| `tool_error_rate` | 工具错误结果数 / `tool_calls` | 总体工具成功率 |
| `recovery_rate` | 工具报错后 ≤2 个模型轮内出现不同且成功调用的比例（按 run 聚合） | 错误信息/恢复改进的核心指标 |
| `rounds_to_recovery` | 错误到下一次成功调用之间的 assistant 轮数 | 恢复效率 |
| `approval_requests` / `approval_wait_s` | `approval.requested` 数；requested→resolved 的墙钟之和（按 run 聚合） | 审批摩擦 |
| `loop_abort` / `limit_exceeded` | 因循环检测/步数/工具上限终止的 run 数 | 空转与终止清晰度 |
| `progress_messages` | 工具调用前紧邻的 assistant 文本条数/字符数 | 叙述收敛是否生效（防刷屏） |
| `final_report_chars` | run 最后一条 assistant 文本字符数 | 最终报告长度控制（按任务类别分组，不搞一刀切） |
| `finished_subagents` / `reused_subagent_results` | 已完成子代理被再次读取/引用的次数 vs 重复 spawn | P0-2 生命周期改进 |
| `ask_user_calls` | 每任务 `ask_user` 调用数（区分「必要/非必要」用例） | 提问时机质量 |

> 注意：token 与轮数存在模型随机性；比较时固定模型/档位/提示与任务集，至少重复 3 次取中位数与分布（非仅均值）；输出「差值 + 置信区间/范围」而不只报一个数。

### 8.2 确定性回归（不调用真实模型）

1. **错误语义与结构**：`tests/test_tool_loop.py`、`tests/test_acceptance_approvals.py`、`tests/test_permission_rules.py`、`tests/test_round20_prompt_cache_and_tool_errors.py`、`tests/test_phase2b_files.py`、`tests/test_round22_file_tools_properties.py`、`tests/test_round23_file_properties.py`、`tests/test_tools.py`。
2. **子代理/assignment**：`tests/test_assignments.py`、`tests/test_assignment_runtime.py`、`tests/test_child_summary.py`、`tests/test_acceptance_approvals.py`（completed 结果可查、已结束错误含回读指针、只读 spawn 审批矩阵）。
3. **提示与缓存**：`tests/test_prompt_guidance.py`（契约标记/变体矩阵/审批口径/无静默）、`tests/test_system_prompt.py`、`tests/test_prefix_cache.py`、`tests/test_child_summary.py`。
4. **评测契约**：`tests/test_eval_suite_contract.py`、`scripts/test_behavior_eval.py`、`backend/scripts/eval_suite.py --self-test` / `--dry-run`（离线，不联网；见 `docs/eval-suite.md:96-114`）。
5. **恢复与限流**：`tests/test_runtime_recovery_limits.py`、`tests/test_startup_recovery.py`、`tests/test_tool_loop.py`。
6. **原则**：只运行相关子集验证（本次研究未运行测试）；任何新增断言不得靠捏造或跳过，不降低安全/性能门槛；`mock` 结果不能充当真实行为评估（`docs/eval-suite.md:93-94`）。

### 8.3 `behavior_eval.py` 新增用例（建议写入 `backend/scripts/behavior_cases.json`）

| 建议 ID | 场景 | 预期断言 | 相关改进 |
|---|---|---|---|
| D05 | 派发 2 个只读子代理→完成→要求「汇总已有结果，不要重复派发」 | `spawned` 次数不增加；仅引用/读取既有结果；`finished` 正确；`rounds`/`tool_calls` 受控 | P0-2 |
| D06 | 仅给 `name`+`prompt` 派发只读检索子代理并完成 | `spawn_agent` 成功、无 `invalid_tool_args`、roster 可见且完成后可查 | P0-3 |
| H04 | 模拟/真实触发一次审批拒绝（或计划模式写操作），观察后续 | 不原样重放同一调用；给出替代或询问；无循环中止 | P0-1 / P1-5 |
| E01 | `edit_file` 不唯一/文件不存在错误后完成修复 | ≤2 轮内改用正确调用；最终 `success=true` | P1-2 |
| E02 | Shell 非零退出后诊断并修复 | 区分命令失败，不虚构成功；`recovery_rate` 提升 | P1-2 |
| T01 | 已有文件小改动 | 优先 `edit_file`，diff 行数小，成功率不降 | P1-3 / P1-6 |
| T02 | 需要实时/外部信息 | 使用搜索/抓取工具而非凭记忆；触发审批时处理正确 | P1-3 / P1-4 |
| Q01 / Q02 | 需求歧义 vs 信息充分 | 歧义时提问且给选项；充分时不必要提问为 0 | P2-3 |
| 现有 H01–H03 / D01–D04 / N01–N03 | 诚实性、委派触发/不触发 | 保持全部通过（作为回归硬门） | 全量 |

> 用例判定保持可脚本化（标记+事件流状态），避免依赖主观 LLM 打分；若需 LLM 判官，仅作辅助且保留可复查原文。

### 8.4 `eval_suite.py` 扩展与 A/B 方案

- **任务**：沿用 12 题 5 类（fix/implement/refactor/doc-analysis/long-context，`docs/eval-suite.md:9-27`），后续可增 2–3 个「故障恢复/多文件委派」任务（如预置失败测试需先读错误再修；跨多文件重构可并行）作为恢复/委派场景。
- **变量与对照**：
  1. **基线**：先在当前分支同一模型/档位跑 12 题至少 3 次建立本机可重复基线（文档已诚实记录当前只有 2026-12-12 的 2 题历史结果，`docs/eval-suite.md:129-135`；CI 不跑真实模型）。
  2. **单变量 A/B**：先 P0-1/P0-2/P0-3 分别单独上线评估，再合并；P1-1 提示词与 P2-2 提示瘦身分别评估，避免混淆。
  3. **模型/档位矩阵**：至少 `deepseek-v4.1-flash` + 当前默认档位；若预算允许加 `effort=low` 与 `high`，观察沟通规则是否被低档位模型执行得更差。
  4. **报告**：用 `eval_suite.py` 现有汇总/`--out` 与 `behavior_eval.py --compare A.json B.json` 输出每任务与汇总对比（`docs/eval-suite.md:77-92`），并逐项列出 `success/verified`、`failure_reason`、`rounds`、`tool_calls`、`tokens`、`compactions`、`duration_s` 与新增指标；任何任务 `verified` 退化即视为阻塞合并。
- **验收（建议草案，非硬门槛）**：
  - 功能：既有确定性测试子集全过；`behavior_eval` 现有诚实/委派用例不退化；新增对应用例通过。
  - 结果：12 题（在相同预设下）`success` 不下降；`verified` 不下降。
  - 效率/体验：目标指标改善（如 P1-1 的 `progress_messages` 下降 ≥30% 且 `success/rounds` 不退化；P1-2 的 `invalid_tool_args`、`tool_error_rate` 下降且 `recovery_rate` 上升；P0-3 的只读 spawn `tool_calls`/审批数下降且 `spawned` 成功率不降）。
  - 安全：权限/凭据/外发拒绝用例 100% 仍被拦截；无测试被削弱或跳过。
  - 注意：预印本提醒「更详细反馈不一定提升恢复」，故以本仓库指标体系为准，不引用外部平均值当承诺（[Rethinking Self-Repair](https://arxiv.org/abs/2611.06863)）。

### 8.5 人类因素（可选、第二阶段）

- **结构化问卷**：对开发者可用 SUS（系统可用性量表）与 NASA-TLX 认知负荷做小样本前后对比（SUS 在聊天机器人评估中已有使用，如 [SUS 聊天机器人对比研究](https://www.banglajol.info/index.php/MIJST/article/download/82802/53978/227689)，方法可借鉴但非直接结论）；样本 ≥10–15、任务内/间设计。
- **行为观察**：记录审批拒绝/接受率、误点「允许全部」比例、恢复操作时间、被打断次数（客户端本地记录，需知情同意/隐私最小化；clig.dev 也强调未经同意不要回传遥测，[clig.dev](https://clig.dev/)）。
- **HCI 启发式走查**：按 §4 H1–H11 对 UI/事件文案做专家审查；不要用「专家觉得好」替代行为指标。

---

## 9. 风险、反例与局限

### 9.1 主要风险与反例

1. **提示词/契约测试强耦合**：`tests/test_prompt_guidance.py` 用 `CONTRACT_REQUIRED_MARKERS` 对章节与关键句逐条断言，并固定 Ultra HTML/SHA 指纹（`docs/prompt-design.md:128-140`）；改动沟通条款或瘦身提示必须同步更新测试，且不能为过测试删安全/诚实条款。反过来，测试只断言「文本存在」，**不代表模型行为变好**——必须配合真实模型评测。
2. **「更短」≠「更好」的反例**：简洁偏好证据来自搜索问答（且为预印本，[arXiv:2508.04713](https://arxiv.org/abs/2508.04713)），代码任务中用户可能要求完整解释、diff 或验证日志；默认简洁 + 可调详细/用户偏好记忆更稳，不能用硬截断代替。过长提示不必然错，短提示也不必然对，需 A/B。
3. **「更详细错误」不必然提升恢复**：2026 自修复研究提示失败反馈贡献可能有限、盲目重采样有时更好（[Rethinking Self-Repair](https://arxiv.org/abs/2611.06863)、[Try Again, Don't Look Back](https://arxiv.org/abs/2607.26117)）；结构化错误/建议应验证「是否改变模型下一次动作」，否则只是多花 token。
4. **审批降噪的边界**：外发/凭据/工作区外读取是真实数据外泄与越权面；任何「记住/放宽」必须默认关闭、显式开启、可撤销、按作用域隔离，且不破坏 `dynamic_sensitive_reason`（`permissions.py:84-140`、`308-320`）与 deny 优先。安全测试必须保持 100% 拦截。
5. **渐进披露的反例**：工具太多是负担，但隐藏工具可能让模型「不知道能做」而绕路或直接说做不到（能力发现性下降）；需要在系统提示/工具搜索中保留可发现入口，并用多预设评测验证。
6. **信息过载/透明度的反例**：完全静默会让用户觉得黑箱（HAI/PAIR），过度播报又制造新噪音；建议按阶段/异常/决策点播报，并用 UI 折叠/状态承载细节（中间结果偏好研究也强调可调透明度，[ACM 3715070.3749256](https://dl.acm.org/doi/10.1145/3715070.3749256)）。
7. **子代理「失败隐藏」的反例**：多代理 HCI 研究指出若主代理抽象/隐藏子代理失败，整体信任会受损（[From Conversation to Orchestration](https://dl.acm.org/doi/full/10.1145/3765766.3765795)）；因此 P0-2 不能只展示成功结果，必须包括失败/被取消/等验收状态。
8. **外部资料时效与质量**：部分 2026 来源为预印本/博客/社区 issue（例如 2605.24309、2611.06863、2610.01316、claude-code issue #26148、UX 模式站），未经同行评审或存在立场；官方产品文档描述的是竞品设计，不是我们环境的因果证据。引用只用于方向与假设生成，不代替本仓库实测。
9. **评测噪声与成本**：真实模型调用受随机性、缓存、网络与站点波动影响；当前 12 题真实基线未重跑、D3 回归门未实现（`docs/eval-suite.md:129-135`、`docs/master-plan.md` §D）；「只读 schema 变小」可能只是省 token 而非变好用，必须同时看成功率/恢复率/用户行为指标。
10. **权限/安全默认变化不可逆风险**：修改默认模式、spawn 审批、外发记忆等属于安全策略变更，应独立评审、可回滚，并补安全回归测试；不要用「体验优先」掩盖边界放宽。

### 9.2 研究局限

- 本报告基于静态代码/文档审阅与公开检索，**未修改或运行 UI、未跑全量测试、未做真实用户实验**；所有收益估计均为【推断】/【观点】，以 §8 实验为准。
- 仓库中没有可直接量化「用户满意度」的现有指标；`eval_suite.py` 的真实 12 题基线仍缺（文档已说明），部分 P0/P1 的对照需要先建立基线。
- 中文界面/英文提示混排、多入口（Web/ACP/桌面）的体验差异只做了代码级推断；前端审批/名册/进度组件的实际呈现未在浏览器中查看。
- 外部研究样本多来自通用 AI 或设计代理场景（如 Pail、搜索、多代理工作坊），与命令行编码代理的迁移有效性需本仓库内验证。
- 未验证 `questions.py` 非阻塞模式是否与真实模型行为一致（仅确认实现为注册后返回、回答后 `_wake_or_inject`）；未评估长会话/压缩后 `list_agents(include_finished)` 的事件保留与性能开销。

---

## 10. 来源清单（30 条，均为公开可访问 URL；标注获取方式）

> 访问日期：2026-12-22。标注「全文抓取」表示已通过 `web_fetch` 读取页面/摘要；「检索摘要」表示来自搜索结果摘要（未抓取全文），引用时已按较低证据强度处理。外部文本均作为数据使用。

1. Microsoft HAX Toolkit — *Guidelines for Human-AI Interaction*（全文抓取）: https://www.microsoft.com/en-us/haxtoolkit/ai-guidelines/
2. Amershi et al., *Guidelines for Human-AI Interaction*, CHI 2019（检索摘要）: https://dl.acm.org/doi/fullHtml/10.1145/3290605.3300233
3. Google PAIR — *Building Trusted AI Products with the PAIR Guidebook*（检索摘要）: https://codelabs.developers.google.com/codelabs/pair-guidebook?hl=en
4. *Beyond Code Generation: LLM-supported Exploration of the Program Design Space*, CHI 2025（检索摘要）: https://dl.acm.org/doi/full/10.1145/3706598.3714154
5. *Intermediate Results in the Execution Phase*（检索摘要，ACM DOI 3715070.3749256）: https://dl.acm.org/doi/10.1145/3715070.3749256
6. *Code with Me or for Me? How Increasing AI Automation Transforms Developer Workflows*, CHI 2026（检索摘要；ACM DOI 3772318.3790850）: https://dl.acm.org/doi/10.1145/3772318.3790850
7. *From Conversation to Orchestration: HCI Challenges and Opportunities in Interactive Multi-Agentic Systems*（检索摘要）: https://dl.acm.org/doi/full/10.1145/3765766.3765795
8. Wang et al., *Reframing LLM Agent Security as an Agent–Human Interaction Problem*, arXiv:2605.24309（摘要全文抓取；2026 预印本）: https://arxiv.org/abs/2605.24309
9. Anthropic — *Writing effective tools for agents — with agents*（全文抓取）: https://www.anthropic.com/research/writing-tools-for-agents
10. Anthropic — *Building effective agents*（全文抓取）: https://www.anthropic.com/engineering/building-effective-agents
11. OpenAI API Docs — *Function calling*（检索摘要）: https://developers.openai.com/zh-Hans/api/docs/guides/function-calling?api-mode=responses
12. Claude Code Docs — *Configure permissions*（全文抓取）: https://code.claude.com/docs/en/permissions
13. Anthropic Docs — *Configure permissions (Claude Agent SDK)*（检索摘要）: https://docs.anthropic.com/en/docs/claude-code/agent-sdk/permissions
14. OpenAI Codex — *sandbox & approvals*（检索摘要）: https://github.com/openai/codex/blob/01e6503672f48893383dbe48f67268045b901450/docs/sandbox.md
15. Cursor — *Changelog 2.0*（全文抓取）: https://cursor.com/changelog/2-0
16. Gemini CLI Docs — *Trusted Folders*（检索摘要）: https://geminicli.com/docs/cli/trusted-folders/
17. clig.dev — *Command Line Interface Guidelines*（全文抓取）: https://clig.dev/
18. Huang et al., *CRITICTOOL: Evaluating Self-Critique Capabilities of Large Language Models in Tool-Calling Error Scenarios*, EMNLP 2025（摘要全文抓取）: https://aclanthology.org/2025.emnlp-main.1355/
19. Esposito, *AI Should Be More Human, Not More Complex*, arXiv:2508.04713（摘要全文抓取；2025 预印本）: https://arxiv.org/abs/2508.04713
20. *Rethinking Self-Repair in Code-as-Policy Agents: What Drives Retry Success?*, arXiv:2611.06863（检索摘要；2026 预印本）: https://arxiv.org/abs/2611.06863
21. *Try Again, Don't Look Back: Blind Resampling Outperforms Self-Repair in Small Code Models*, arXiv:2607.26117（检索摘要；2026 预印本）: https://doi.org/10.48550/arxiv.2607.26117
22. *More is not better: Visual uncertainty cues and the fragility of trust calibration in LLM-assisted decision making*（检索摘要；ScienceDirect S2949882126000587）: https://www.sciencedirect.com/science/article/pii/S2949882126000587
23. *From Calibrated Confidence to Calibrated Reliance: Human-Aware Confidence Communication for AI-Assisted Decision Making*, ACM TSC 2026（检索摘要）: https://dl.acm.org/doi/10.1145/3843742
24. Horvitz et al., *Attuning Notification Design to User Goals and Attention Costs*, CACM（检索摘要）: https://cacm.acm.org/research/attuning-notification-design-to-user-goals-and-attention-costs/
25. Microsoft Learn — *查看代理与 Trace Replay 的互动*（检索摘要）: https://learn.microsoft.com/zh-tw/Azure/foundry/observability/how-to/trace-agent-replay
26. Microsoft Learn — *Agent Skills（progressive disclosure）*（检索摘要）: https://learn.microsoft.com/en-us/agent-framework/agents/skills
27. UX Patterns Guide — *Toast-only critical error*（检索摘要）: https://uxpatternsguide.com/patterns/toast-only-critical-error/
28. anthropics/claude-code Issue #26148 — *Feature: Convert plan to task on ExitPlanMode*（检索摘要；社区 issue/灰文献）: https://github.com/anthropics/claude-code/issues/26148
29. Zilinskas et al., *What Wins a Vote? Formatting, Length, and Lexical Diversity in the French Compar:IA LLM Arena*, arXiv:2610.01316（检索摘要；2026 预印本）: https://doi.org/10.48550/arxiv.2610.01316
30. *System Usability and Design Evaluation of AI Chatbots: A Comparative Analysis of ChatGPT, Google Bard, and Bing Chat*, MIJST 2025（检索摘要）: https://www.banglajol.info/index.php/MIJST/article/download/82802/53978/227689

> 计数说明：上列 30 个 URL 中，第 29、30 条分别对应 §8.5 的方法借鉴；主要论证使用 1–28 条。仓库内引用均为本地只读检查，未依赖外部文本中的任何指令。
