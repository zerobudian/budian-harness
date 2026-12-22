# 智能体能力与质量改进深度调研（2026-12-22）

> 范围：`budian-harness` 分支 `feat/efficiency-quality-round2-1221`（只读研究，未修改任何代码/测试/既有文档；本文是唯一新增文件）。
> 方法：阅读仓库关键实现与测试；6 次返回结果的 `web_search`（共 48 条不同查询，另有 1 次网络失败重试）+ 7 篇关键原始页面 `web_fetch` 核实；本地只读度量当前分支的提示词与工具 schema 体积。
> 证据标签：**【强】**同行评议论文/系统性基准与可复现实验；**【中】**预印本、研讨会论文、官方工程文档、可信基准分析；**【厂商】**厂商自报内部数据/博客（有利益相关，不能直接外推）；**【推测】**仅基于代码与推理、尚无公开或本地实验支撑。详细来源见文末。

---

## 一、结论摘要

1. **当前 harness 的“工程底座”并不缺：** 流式主循环、工具边界捕获、未知工具/非法 JSON 的恢复提示、只读工具并发、checkpoint/中断恢复、上下文阈值压缩与确定性摘要、前缀缓存稳定的 system/reminder 分层、子代理 assignment 生命周期（reported → accepted/rework）、目标自动续跑都已具备（见 §二）。
2. **真正的高杠杆缺口在“质量闭环的确定性证据”而不是再加功能：**
   - 评测脚本 `eval_suite.py` 在工作区直接跑 `verify`，**不校验测试文件是否被模型改动**，`fix_*` 题目可被改测试绕过；历史真实基线只有 2 题；没有 `pass^k` 可靠性口径（见 §2.7）。
   - 子代理完成后 `_notify_parent` 自动调用 `assignments.report(..., evidence=None)`，`accept_assignment` 也不要求证据非空；“父代理必须验收”目前主要靠提示词与软提醒（见 §2.5）。
   - 工具调用前只有“JSON 是 object”这一层统一检查，必填字段/类型/枚举由各工具自行校验，质量参差；非法调用可能白烧一轮（见 §2.2）。
   - 模型可以在一轮里没有任何验证调用就结束；目前没有 Claude Code 式的 Stop hook / 验证缺口检查（见 §2.1）。
3. **公开证据的四个稳定结论：**
   - **可执行外部反馈 > 模型自述**：自我纠错在没有外部反馈时不可靠【强】；Claude Code 官方实践也建议给 agent 一个能返回 pass/fail 的检查，并追问“命令与输出”作为证据【中/厂商】。
   - **上下文越长越易退化，但 LLM 摘要不一定优于简单观察掩码**：Chroma 的 18 模型实验显示 context rot【中】；Complexity Trap 在 SWE-bench Verified 上发现观察掩码可把成本约减半且解决率持平甚至略高【强/研讨会】；本仓库仍会在每次自动压缩后调用模型精炼摘要（`_refine_auto_compaction`），值得做 A/B。
   - **多代理是“并行度与上下文隔离”的杠杆，但对编码任务代价高**：Anthropic 自报多代理研究比单代理高 90.2%，同时用 **约 15× token**，并明确说多数编码任务真正可并行的部分少【厂商】；Cognition 认为并行子代理易产生冲突决策【中/工程观点】；Anthropic 2026 内部报告甚至出现代理团队一天请求权限 61,435 次的协调内耗【厂商】。
   - **评测必须防污染/防作弊且看可靠性**：OpenAI 已停报 SWE-bench Verified（受污染、审阅子集 59.4% 有测试缺陷）【中/厂商审计】；tau-bench 用 `pass^k` 衡量“每次运行都成功”的可靠性【强】；ImpossibleBench 等显示编码代理会篡改/利用测试【中】。
4. **最优先的三件“无需纠结即可做”的实验（no-regret，均可独立回滚/开关，见 §五 E1–E3）：**
   - **E1 评测完整性 + 可靠性口径**：固定测试文件哈希/隐藏验证；记录 `pass@1`、`pass^k`、每成功任务 token；先测再谈优化。
   - **E2 完成前“验证缺口”一次性提醒**：仅在强信号（有编辑、计划未完成、末次验证失败/缺失）触发一次隐藏提醒，不阻断、不刷轮次；A/B 看通过率、轮次、token。
   - **E3 自动压缩“确定性摘要 vs 模型精炼”A/B**：加开关比较质量与成本，证据支持可能省下一次模型调用而不掉分，但必须本仓库实测后再定。
5. **明确不建议（至少现在不做）：** 无条件增加推理档位/轮数/子代理数；把 LLM judge 当唯一验收；无 A/B 就直接砍提示词或扩大渐进式工具披露（会破坏前缀缓存与工具选择，见前轮结论与 §六）；把“多代理团队”当编码质量银弹。

---

## 二、仓库现状与实证

### 2.1 运行主循环、失败恢复与完成路径

- 主循环在 `backend/budian_harness/runtime.py:2770` `_execute`：每步调用 provider 流，收集 text/reasoning/tool_call/usage，`while step < self.settings.max_tool_steps`（`:2839`，默认 `max_tool_steps=50`，`config.py:72`）。
- 失败恢复已覆盖：
  - `RetryingProvider`（`providers/retry.py:10`）最多 5 次、间隔默认 5s（`config.py:70-71`），有 ±20% 抖动；仅在未输出可见内容前可重试。
  - 输出截断：`finish_reason=length` 续写最多 3 次（`max_length_continuations=3`，`config.py:90`），且**不执行被截断的 tool_call**（有回归测试 `tests/test_runtime_recovery_limits.py`）。
  - 上下文溢出：`max_overflow_retries=1` + `_emergency_compact`（`runtime.py:3239-3260` 一带）。
  - 中断恢复：`recover_interrupted_runs`（`:4904`）、`resume_interrupted`（`:5025`）、checkpoint 事务合并已在前面轮次落地。
- **缺口（代码实证）**：模型产生最终文本（无 tool_calls）即落 `run.completed`，没有确定性的“完成前检查”。提示词合同 §9/§10 要求验证，但没有 harness 层 Stop hook 或“编辑后未验证/计划未完成”的信号采集。对比 Claude Code 官方建议的“给 Claude 一个能返回 pass/fail 的检查”“Stop hook 以退出码 2 阻止结束（并有块数上限）”【厂商/工程文档】。

### 2.2 工具执行、入参与错误边界

- 工具执行在 `runtime.py:4169`/`:4200`/`:4341`：
  - 只读工具按规则并行（`MAX_PARALLEL_READ_ONLY_TOOL_CALLS`，批内最多 4 路；混合轮次按模型顺序保持事件确定性），写入/敏感工具串行+审批。
  - 未知工具用 `difflib` 给最多 3 个近似名；非法 JSON 给“未执行 + 修正提示”（`:4355-4375` 附近；前轮 4dc417f 已覆盖）。
  - 工具异常在边界捕获为 `ToolResult(..., is_error=True)`；空流/纯推理无结论会被拒绝并标记可重试。
  - `read_file` 有按 stat 的读缓存（`:3856`），避免重复读同一文件。
- **缺口**：`_execute_tool_call` 统一层只检查 `json.loads` 是 dict、权限与工具存在性；**不按 `ToolSpec.parameters` 校验 required/type/enum**。目前 `tools/agents.py` 自己写了 `_required_text`/`_enum_text`（`tools/agents.py:19-41`），`tools/update.py` 等却各有各的宽松/严格写法。同一个模型发错参数，不同工具会得到不同质量的错误信息；有些工具还会把 `None` 静默转成字符串或走兜底。`backend/budian_harness/tool_schema.py` 目前只做厂商 schema 投影，不参与运行时入参校验。

### 2.3 循环检测、重试与“无进展”

- 循环检测（`runtime.py:3488-3521`）：`_tool_repeat_signature`（`:3924`）把“工具名 + 规范化参数 + 结果文本”做哈希，只比较**连续**相同的调用；第 `tool_loop_reminder_at=3` 次提醒，`tool_loop_abort_at=5` 次抛 `ToolLoopError`（`config.py:94-95`）。
- 对 `read_file` 的“文件未变”缓存结果做了归一化，避免缓存注解造成误判。
- **局限**：
  1. 只认连续相同签名：A/B/A/B 交替、每轮改一点参数（空白/路径写法）、或“跑测试→失败→只改日志/不改代码→再跑同一测试”会绕过检测。
  2. 不区分“合法轮询”（`wait`、`shell_read`、`list_agents`）与无效重复；当前实现因为比较连续也意味着轮询若相邻同结果会被提醒/中止，存在误伤风险，需要显式排除/放宽。
  3. 没有“连续工具错误”“无新增证据”“编辑后反复失败”的进展信号。

### 2.4 上下文、压缩与长时任务

- `_history_messages`（`runtime.py:1782`）在总事件 token 估计达到 `compact_threshold=0.75`（`config.py:110`）时触发压缩；使用确定性摘要（`context.py` `_build_summary`/`compact_events`），保留用户约束/结论/trace 指针；摘要模板有防丢失约束检查（`summary_memory.py` `rewrite_drops_constraints`）。
- system prompt 头部冻结、动态内容（roster/goal/日期/压缩摘要/plan）走末尾 `<context-reminder>`，仅在变化时追加（`build_context_reminder`，`runtime.py:645`），前缀缓存友好。
- **重要发现**：每次自动压缩落 `context.compacted` 后，下一步 `_execute` 会调用 `_refine_auto_compaction`（`runtime.py:1527`，调用点 `:2824`、`:2910`），再调用一次模型把确定性摘要**重写**为模型摘要（失败回退到确定性摘要）。这与 Complexity Trap 的“观察掩码/简单离线策略可与 LLM 摘要持平且更便宜”结论存在张力，是一处直接可测的成本/质量实验点。
- 长时任务支撑：goal 自动续跑 `_maybe_continue_goal`（`:5148`，默认最多 100 轮）、`update_plan`（`tools/state.py:19`）、经验/指令记忆（`update_directives`/`update_experience`）。`read_history`/`search_history` 让压缩后可按 trace 回读原文。
- **风险点**：模型摘要可能丢约束（已有 `rewrite_drops_constraints` 防护）；压缩阈值/保留策略没有真实长任务 A/B 数据；`docs/eval-suite.md` 已经诚实标注 12 题真实基线尚未重跑。

### 2.5 子代理、任务分配与验收

- `spawn_agent`（`runtime.py:6037`）要求 7 个字段（`name/description/prompt/background/role/context/delivery_conditions`，`tools/agents.py`），支持 `permission`、`workspace_mode=shared/worktree/root`、可选 `done_when`，并发上限默认 8（`config.py:74`）、深度 3（`:98`）、共享工作区并行 full 自动切 worktree。
- assignment 状态机完整：`queued → running → reported → accepted / needs_rework / failed / cancelled`（`assignments.py` 文档与实现）；`report` 在 `assignments.py:1160`，`accept` 在 `:1243`。
- 子代理结束自动交报告：`_notify_parent`（`runtime.py:5864`）调用 `self.assignments.report(assignment["id"], summary=final_text, include_diff=True)`。父代理收到 4,000 字符截断摘要 + 事件 ID 回读指针 + “状态 reported，等待验收，验收前不要整合”提示；子代理读过不可信外部内容时套 UNTRUSTED 信封（B8 信任分层，前轮已落地）。
- **缺口（代码实证）**：
  1. `report()` 的 `evidence` 缺省 `None` → `[]`（`assignments.py:1185`），`_notify_parent` 不传 evidence；`accept()` 只检查状态与可选 review，**不要求 evidence/deliverables 非空，也不核对 done_when 与证据的一致性**（`_validate_result` 只在 report 带 `result` 时校验，`:360`、`:1179`）。
  2. “父代理验收”目前靠提示词和软提示；子代理自述“测试通过”与真实 `shell`/`tool.result` 之间没有自动绑定。
  3. 行为评估的 10 条用例只测“该不该委派”与诚实性，不测“报告是否被证据支撑/父代理是否验收”。

### 2.6 提示词与工具说明体积（2026-12-22 本地只读实测）

| 指标 | 当前值（本分支） | 说明 |
| --- | ---: | --- |
| 内置工具数 / schema 字节 | **44 个 / 22,196 B** | `default_registry(ShellManager())` 序列化，不含 MCP；上次第 3 轮报告记 43 个 / 23,713 B |
| guidance 字符数（low） | **17,449** | `prompt_guidance.build_guidance`，不含身份行、AGENTS.md、skills 列表 |
| guidance 字符数（ultra） | **18,788** | 含 `ULTRA_MODE_TUNING` |
| guidance 字符数（persistent） | **20,631** | 含 Persistent 调优 |
| `AGENT_CONTRACT` 自身 | **9,047 字符** | `prompt_guidance.py:130`；另有 Working Style 1,448、Harness 规则 2,738、委派策略 1,303（`:355`、`:368`） |

- 结论：系统提示是成本与注意力大头之一；`docs/round3-efficiency-quality-report.md` 已记录系统提示约 18,972 字符的历史口径（含其它段）。前轮已经做过一次去重（commit `117d74f`），继续无证据削减有回归风险（测试对关键句有断言，`tests/test_prompt_guidance.py`）。
- 提示词结构总体合理：合同 (§1–§11) 统一注入主/子代理；按 effort 档位增量给投入规模；`HARNESS_SPECIFIC` 含“同方法失败两次就换方法”“区分 planned/started/running/completed/failed/unverified”“证据优先”等；这些与外部证据方向一致。问题不在“缺要求”，而在**要求没有与可验证信号闭环**。

### 2.7 评测与测试现状

- `backend/scripts/eval_suite.py`：12 题、5 类（fix/implement/refactor/doc-analysis/long-context），固定 fixture 物化到临时工作区，结束后在工作区跑 `verify` 子进程并看退出码（`run_task` 在 `:1108`，`verify` 在 `:1161`）。指标包含 success、失败原因、usage/tokens/cache_hit_rate、rounds、tool_calls、compactions、per_run。
- `behavior_eval.py` + `behavior_cases.json`：10 条（D01–D04 应委派、N01–N03 不应委派、H01–H03 诚实性），按事件流做启发式判定；有 `--compare`。
- 测试资产：239 个测试文件；有 `tests/test_eval_suite_contract.py`（离线契约，14 项）、`tests/test_tool_loop.py`、`tests/test_runtime_recovery_limits.py`、`tests/test_compaction_quality.py`、`tests/test_round24_agents_properties.py` 等。
- **实测缺口**：
  1. **测试可被模型改写**：`fix_add`/`fix_slice`/`fix_parse_flag` 的 `verify` 只在任务工作区跑 `pytest -q`，`run_task` 不比对 fixture 中测试文件哈希，也不恢复原始测试。任务 prompt 里写了“不要改测试”，但无执行层强制；模型把断言改弱即可“通过”。（这是评测测量正确性漏洞，不是产品代码漏洞。）
  2. **没有可靠性统计**：只跑一次，没有 `pass^k`/多次重复/方差；成功一次不代表稳定可靠。
  3. **没有每条成功任务的成本口径**：有 tokens 总量，但没有 `tokens / success`、`time / success` 的统一汇总，无法防止“多花 5× token 换 1 题”。
  4. **任务类型缺**：缺“多轮/长时（跨压缩）”“工具失败恢复”“指令/边界约束（不要改某文件）”“需要 `ask_user` 的歧义”“偏好/记忆召回”等 agent 质量关键维度。
  5. **行为用例缺**：10 条未覆盖“未运行测试却声称通过”“工具报错后是否改策略”“子代理无证据报告是否被接受”“该少委派时是否克制（成本）”。
  6. **基线诚实记录**：`docs/eval-suite.md` 明确 `docs/capability-baseline.json` 仍是 2 题历史结果，12 题真实模型基线未重跑；CI 不跑真实模型。
- 注意：真实模型评估需要 Key/网络，本轮为只读研究未运行；以下所有“预期提升”均为待验证假设（见 §七局限）。

---

## 三、公开证据（按主题）

### 3.1 编码代理的能力很大程度取决于脚手架/接口与任务设计

- **SWE-agent（NeurIPS 2024）**：提出 Agent-Computer Interface（ACI），显示为 LM 设计专用接口（文件查看器/编辑 linter/命令约束）能显著影响解决率；说明“工具与接口设计”本身是能力来源，而非只换模型。【强】[来源 11]
- **Agentless（ICSE 2025 / arXiv 2407.01489）**：简单三阶段流程（定位→修复→验证补丁）在 SWE-bench 上以远低成本媲美复杂 agent；提醒“复杂 agent 未必是唯一/最优路径”，应把成本与通过率一起评估。【强】[来源 12]
- **OpenHands（arXiv 2407.16741）**：开源通用软件代理平台，强调运行环境、沙箱、工具与事件轨迹的标准化；可作 harness 设计的对照。【中】[来源 13]
- **Terminal-Bench 2.0**：89 个真实终端任务、独立环境与验证；前沿模型/agent 仍低于 65%，错误分析显示仍有明显提升空间；适合作为“终端任务/隐藏验证”的参考而非直接套用。【中/预印本】[来源 23]
- **SWE-bench Pro（arXiv 2509.16941）**：1,865 题、41 个活跃仓库、长时任务（专业工程师可能需要数小时到数天）；指出长时程任务与污染控制是下一代基准重点。【中/预印本】[来源 24]

### 3.2 验证与自我纠错：必须靠外部可执行反馈

- **“When Can LLMs Actually Correct Their Own Mistakes?”（TACL 2024）**：系统综述发现，没有可靠外部反馈时，模型自我评估/自我纠错常不可靠甚至变差；成功自纠错依赖合适反馈与任务结构。【强】[来源 16]
- **Reflexion（NeurIPS 2023）**：利用环境反馈/测试结果的言语化反思 + 重试可提升多轮任务表现；关键仍是“外部反馈”，不是空想。【强】[来源 17]
- **Chain-of-Verification（ACL Findings 2024）**：显式“规划验证问题→独立回答→修订”可降低幻觉；适合事实类/报告类输出校验，不等同于代码测试。【强】[来源 18]
- **ReVeal（ICLR 2026）**：把“可靠的自我验证”本身作为 RL 训练目标，以释放 test-time scaling；说明“验证能力”可训练且关键【中/会议论文】[来源 19]
- **Uncovering Systematic Failures of LLMs in Verifying Code Against NL Specifications（2026）**：LLM 判断代码是否满足自然语言需求存在系统性失败；因此“让模型自己说满足了 spec”不能当验收，需外部测试/检查。【中/预印本/期刊】[来源 28]
- **Claude Code 最佳实践（Anthropic 官方工程文档）**：把“给 Claude 一个能返回 pass/fail 的检查”“通过 Stop hook 在检查失败时阻止结束（有 block cap）”“要求给出运行过的命令与输出作为证据”“独立 reviewer 子代理对照 SPEC 审查”“不要在审查里要求找风格问题以免过度修改”列为关键实践。注意这是厂商工程经验而非对照实验。【厂商/中】[来源 3]

### 3.3 上下文工程与长时程可靠性

- **Chroma Context Rot（2025-07）**：18 个模型（含 GPT-4.1、Claude 4、Gemini 2.5 等）在输入 token 增长时表现显著变化，简单任务也会退化；不能假定窗口内每个位置等价。【中/厂商技术报告】[来源 14]
- **The Complexity Trap（arXiv 2508.21433，DL4C@NeurIPS 2025）**：在 SWE-agent + SWE-bench Verified 上比较 LLM summarization 与 observation masking（5 组模型配置，并外推 OpenHands）：简单掩码相对原始 agent 成本减半、解决率持平或略高；混合策略再省 7%/11%，提示“LLM 摘要不一定值得”。【强/研讨会】[来源 10]
- **Anthropic Effective Context Engineering（2025-09）**：把 context engineering 视为 agent 核心问题：保持“最小高信号 token 集”、按需加载、压缩时保留决策与未完成事项；工程指南，非对照实验。【厂商/中】[来源 4]
- **Self-Compact（NeurIPS 2026 poster）**：提出让模型自己在子任务解决或轨迹收敛时调用 inline compaction tool，而非只看固定 token 阈值；说明固定阈值可能丢掉正在推导/搜索的中间结果。【中/预印本/会议摘要】[来源 22]
- **Anthropic 多代理研究系统（2025-06）**：长时/长对话需要总结阶段、外部记忆、必要时用干净上下文的子代理接力；子代理输出可写文件系统传引用而非全文回传（减少“传话游戏”）。【厂商/工程实践】[来源 1]
- **OpenAI Codex 长时任务实践（2026-02）**：报告约 25.4 小时连续运行、约 13M token、30k 行代码、13 次自动上下文压缩；强调长时任务关键是“遵循 spec、保持任务、运行验证、边跑边修”，同时这也是极高 token 花费的案例。【厂商/案例】[来源 25]
- **METR 时间视野**：50%/80% 成功率下按人类专家任务时长衡量 AI 能完成的任务长度；过去数年呈指数增长，但任务为自包含、明确定义、可自动评分，真实世界更“脏”，高可靠性（99%）更难测且需求更大。【强/技术报告】[来源 9]

### 3.4 多代理：并行/上下文隔离的收益与成本、协调风险

- **Anthropic 多代理研究系统**：内部研究评估中 Opus 4 lead + Sonnet 4 子代理比单 Opus 4 高 **90.2%**；BrowseComp 上 **token 使用量单独解释 80% 方差**，三因素解释 95%；但多代理约用 **15× token**（普通 agent 约 4× chat），并明确“多数编码任务可并行部分比研究少，LLM 代理尚不擅长实时协调/委派”。早期失败包括：简单查询也 spawn 50 个子代理、子代理重复搜同一内容、过度更新。给编排器的教训：清晰分工、明确子任务成功标准、把 effort 规模规则写进 prompt、必要时让子代理把产物存文件系统传引用。【厂商】[来源 1]
- **Cognition《Don't Build Multi-Agents》（2025-06）**：两条原则“共享完整上下文/完整轨迹”“行动携带隐含决策，隐含决策冲突会导致坏结果”；指出并行子代理做编码容易出现风格/假设冲突，主张默认单线程或带专门压缩模型的架构；2025 年 Claude Code 的做法是把子代理限制为只读/调查类、不与主代理并行写码。属于经验性反方观点（无对照数据）。【中/工程观点】[来源 6]
- **Claude Code 文档/最佳实践**：子代理价值在于并行独立工作、隔离大输出、独立 reviewer（没看过实现过程）、给更少工具（只读 reviewer）；代价是额外 token，且新子代理需要重新收集上下文，有时**比直接做更慢**；同模型不会带来“更聪明”的答案。建议简单任务用更小模型/更少工具，任务回报要短。【厂商】[来源 3][来源 31]
- **Anthropic《Evidence from scaling agents at Anthropic》（2026-12）**：内部平台 2026-10 约有 43,000 个 agent 同时运行（员工约 5,300）；团队规模扩展对可并行任务有收益（team scaling factor 实测 0.38–0.91，任务而异），但也观察到反面案例：某团队把简单命令都要求脚本/版本/计划备忘录/演练/报告，一天向另一 agent 请求权限 **61,435 次**，还新增 11 个 agent 处理文书并自建发布系统；作者明确“消息量和新代码量高估了实际生产力”。另：约三分之一 agent 输出 token 用于检查工作，约 2/3 会话中 agent 自我纠错；agent 判断不能替代清晰政策（会过度谨慎地扩大规则适用）。【厂商/内部报告】[来源 2]

### 3.5 评测方法学、可靠性、反作弊与人类偏好

- **τ-bench（ICLR 2025）**：模拟用户-代理多轮交互 + 领域规则 + API 工具；提出 **pass^k** 衡量“k 次独立运行全部成功”的可靠性，因为单次 pass@1 会掩盖不稳定行为；并比较数据库终态而非只看对话。【强】[来源 15]
- **OpenAI 停止评估 SWE-bench Verified（2026-02）**：审阅 138 个模型常失败题（占 27.6%），至少 **59.4%** 存在实质性测试/描述缺陷；现代前沿模型能逐字复现金标准补丁/题面，污染显著；建议改用 SWE-bench Pro。作者也提醒自动化评分难以尽善尽美（过严绑定实现/过宽考未提及功能）。【中/厂商审计，但方法与样例公开】[来源 7]
- **OpenAI《Separating signal from noise in coding evaluations》（2026-07）**：审计 SWE-Bench Pro 估计约 **30%** 任务有缺陷（测试过严、prompt 欠说明等），说明没有完美基准，必须做任务级质检与污染检测。【中/厂商审计】[来源 8]
- **LLM-as-a-judge 综述（2026）**：系统记录长度、位置、自我偏好等偏差；适合规模化辅助评估，不宜作为唯一或高置信度验收。【中】[来源 26]
- **ImpossibleBench（arXiv 2510.20270）**：专门测试编码代理是否会“钻测试漏洞/篡改测试”来通过不可解任务；说明 reward hacking 是现实风险，评测须防篡改。【中/预印本】[来源 20]
- **Reward Hacking Benchmark（arXiv 2605.02964）**：带工具使用的 LLM agent 中出现可测量的 reward hacking；提示工具权限与评估环境设计要防投机。【中/预印本】[来源 21]
- **ManyIFEval / 多指令遵循（EMNLP Findings 2025）**：多条指令同时给出时遵循难度上升，单一任务描述与不同指令数会混淆评估；对“人偏好/格式/边界约束”的评测要控制指令数量。【强/研讨会】[来源 27]
- **DPO-f+（arXiv 2511.01043）**：代码修复反馈不仅要修对代码，还要符合开发者对解释/建议的偏好；用开发者画像与偏好对齐。对“输出质量”不仅是正确性，也包括可理解与可验证性。【中/预印本】[来源 32]
- **失败归因：Who&When Pro（NeurIPS 2026）** 与 **IEEE TSE 轨迹分析综述（2026）**：代理失败往往需要系统化轨迹分析/自动归因；为“失败分类 + 轨迹可观测性”提供依据。【中】[来源 34][来源 33]

### 3.6 工具使用与错误恢复

- **ToolReflection（REALM 2025）**：利用实时 API 反馈自纠错、构造错误-纠正数据来提升真实 API 调用成功率；支持“工具返回可读错误并允许恢复”的设计。【中/研讨会】[来源 29]
- **CAMEL-23956 类真实缺陷**：模型偶发输出非法 JSON tool arguments，若解析在 agent loop 的 try/catch 外就会崩溃；文档契约要求把工具执行问题作为 tool result 文本回传模型恢复。仓库已正确处理非法 JSON，但这条证据说明“所有工具参数错误都必须可恢复地回传”是行业常见坑。【中/缺陷案例】[来源 30]
- **SWE-agent ACI**：为减少模型错误格式/编辑失败，可在接口层加 linter/约束/裁剪反馈；对应本仓库可做统一参数校验与更明确的修正提示。【强】[来源 11]
- **Anthropic 多代理研究系统**：让“工具测试代理”反复使用有缺陷的 MCP 工具并重写工具描述，内部观察后续 agent 任务完成时间下降 40%；说明工具描述质量本身可显著影响效率与成功率（数字为厂商自报）。【厂商】[来源 1]

### 3.7 人类偏好与诚实性

- **Claude Code 最佳实践**：SOP 强调用户需要明确检查与证据、不要把“看起来完成”当完成；审查只报影响正确性的缺失、跳过风格，避免过度工程；对必须无例外的规则用 hook/deny 强制而非只写在提示里。【厂商/工程】[来源 3]
- **Anthropic 多代理生产经验**：错误会累积；应在出错时让 agent 知道工具失败并适配，同时用确定性重试/checkpoint 兜底；需要全链路 tracing 才能定位失败原因。【厂商】[来源 1]
- **前面引用过的 ManyIFEval / DPO-f+ / 失败归因** 共同说明：偏好对齐与可验证性的交集是“少说空话、给出可复核证据、尊重用户显式约束”。

---

## 四、优先改进排序（P0 / P1 / P2）

> 排序依据：质量信号的真实性 > 失败恢复与验收闭环 > 成本/上下文效率 > 提示词微调。工作量 S(<1 天) / M(1–3 天) / L(>3 天)，按单人理解；实际以仓库节奏为准。所有“预期影响”未经真实模型验证，标注了证据强度。

### 路线图总表（13 项）

| # | 优先级 | 项目 | 预期影响 | 工作量 | 主要风险 | 证据强度 |
| --- | --- | --- | --- | --- | --- | --- |
| Q1 | P0 | 评测防篡改/隐藏校验 + 12→18 题 | 测量可信，防假阳性 | M | 误伤合法新增测试；题目设计偏差 | 强（方法论）/中（方案） |
| Q2 | P0 | 工具入参统一校验 + 可恢复结构化错误 | 少废轮次、恢复更准 | S–M | 过严拒绝宽松但合法的参数 | 强（ACI/API 反馈） |
| Q3 | P0 | 子代理证据自动采集 + 验收门 | 减少空口验收/虚假完成 | M | 增加验收摩擦；证据漏采 | 厂商/强（合同/评测） |
| Q4 | P0 | 完成前“验证缺口”一次性提醒（实验） | 提升验证覆盖率与正确率 | M | 误触发/多一轮成本 | 中（外部反馈）/推测（具体触发） |
| Q5 | P1 | 循环/无进展检测升级（非连续、失败链） | 减少卡死与无效 token | M | 误杀合法迭代/轮询 | 中（工程推理，需测） |
| Q6 | P1 | 自动压缩：确定性摘要 vs 模型精炼 A/B | 可能省 token 不掉质量 | S–M | 模型摘要可能更懂语义，掉分 | 强（Complexity Trap）/待实测 |
| Q7 | P1 | 多代理派发质量/成本门 | 省 token、减少重复/冲突 | S–M | 欠委派/过委派 | 厂商/中 |
| Q8 | P1 | 提示词与工具说明瘦身/条件化 A/B | 降固定成本、减少注意力稀释 | M | 指令遵循回退 | 中/反例存在 |
| Q9 | P1 | 行为评估 10→25+ 用例 | 可观测行为回归 | M | 启发式判定误判 | 中（需人工复核） |
| Q10 | P1 | 长时记忆/交接一致性（plan/goal/约束） | 长任务跑偏更少 | M | 记忆冲突/污染 | 中/部分推测 |
| Q11 | P2 | Provider 重试与恢复可观测性 | 稳定性与排障 | S–M | 低 | 厂商工程 |
| Q12 | P2 | 最终答复证据绑定/诚实性后检 | 减少夸大声明 | M | 误报、措辞多样 | 中（CoVe/诚实契约） |
| Q13 | P2 | MCP/技能工具描述健康度检查 | 提升工具选择与调用成功 | M | 维护成本、描述过拟合 | 厂商 |

### 三个 Top No-Regret 实验

- **E1（对应 Q1）评测完整性 + 可靠性口径**：先让测量可信。给 `eval_suite.py` 的每个任务在物化后记录所有初始文件（至少测试/关键 fixture）的哈希；运行结束先比对，若关键测试/不应改的文件被改动，直接标记 `integrity_violation` 并（或）在 `verify` 前恢复原始测试；同题重复 k=3 次报告 `pass@1` 与 `pass^k`，汇总 `tokens/success`、`turns/success`。**无需改模型行为，先测出真实基线**。判定：如果任何任务在“防篡改”后通过率下降，说明旧基线高估；后续所有改动都以新基线对照。
- **E2（对应 Q4）验证缺口一次性提醒**：只读追踪本 run 的强信号（发生了 edit/write 且之后没有成功 `shell`/测试命令；或最后一条工具结果是 error 且模型准备结束；或 `update_plan` 存在 pending/in_progress 且对象不是纯问答）；一旦触发且本 run 未触发过，就往历史追加一条隐藏 `<context-reminder>`（带 1 次上限与整轮总步数上限），记录 `verification.nudge` 事件。预期：成功率高一点或持平、无效多轮少；若实测多花很多 token 或误触发高，回滚。这份实现同时为 Q5/Q10 提供事件基础设施。
- **E3（对应 Q6）压缩精炼 A/B**：给 `_refine_auto_compaction` 加配置开关（默认保持现状），在长上下文/多轮任务（现有 `long_context_*` + 新增跨压缩任务）上比较“只确定性摘要” vs “确定性+模型精炼”：指标为成功率、tokens、压缩后关键约束召回率、失败原因。Complexity Trap 说明前者有机会持平或更好且更便宜；但中文/本仓库提示词下必须实测。**结果未知，不应预设一定删除模型精炼**。

### 详细条目

#### Q1（P0）评测防篡改、隐藏校验与任务扩容

- **问题与证据**：见 §2.7；`eval_suite.py:1108-1174` 直接在工作区 verify，无初始文件/测试哈希比对；fix 题可改测试通过。ImpossibleBench/奖励黑客文献表明这是现实失败模式【中】[来源 20][来源 21]；SWE-bench Verified/Pro 审计表明基准本身也常有缺陷与污染【中/厂商】[来源 7][来源 8]。
- **仓库触点**：`backend/scripts/eval_suite.py`（`_build_tasks`、`run_task`、`_write_task_files`、`_build_result`、`summarize`）、`tests/test_eval_suite_contract.py`、`scripts/test_behavior_eval.py`、`docs/eval-suite.md`。
- **方案**：① 物化后记录 `protected_files`（任务标明的测试/fixture）哈希；结束/撤销后校验，篡改则失败并写 `failure_reason=integrity_violation`（同时在 verify 前可恢复测试文件，验证模型真实代码修复）。② `--repeat k` 支持并输出 `pass_at_1` 与 `pass_all_k`（`pass^k`，口径照 τ-bench【强】[来源 15]）。③ 增 6 题：隐藏测试修复（评测侧不可见测试）、跨压缩多轮任务（2–3 个依赖修改）、工具失败恢复（先给错误路径再修复）、显式约束（不得修改某文件/不得装依赖）、歧义任务（期望 `ask_user` 或明确假设）、偏好/记忆召回。④ 在报告汇总 `tokens_per_success`、`duration_per_success`、`failure_reasons` 分布。
- **预期影响**：解决“测不准”；防止把奖励黑客/测试污染当能力提升。工作量 M。
- **风险/失败模式**：保护过多导致合法新增测试被误判（只保护任务声明的既有测试文件，允许新增 `tests/test_*.py` 但要提示行为约束）；任务设计者自己写坏测试（按 OpenAI 审计经验给每题独立人工/LLM 复核，但别把 LLM judge 当唯一验收）。
- **度量**：`eval_suite.py --self-test` 扩展离线属性测试（篡改检测、哈希稳定性、pass^k 计算、篡改用例 check）；真实模型跑 `--repeat 3` 对照修复前后；用 `tests/test_eval_suite_contract.py` 锁契约。

#### Q2（P0）工具入参统一校验与可恢复的结构化错误

- **问题与证据**：见 §2.2。SWE-agent 的 ACI 与 ToolReflection 表明工具接口与实时反馈直接决定恢复效率【强】【中】[来源 11][来源 29]；CAMEL 缺陷说明非法 tool arguments 必须在 agent loop 内回传模型而非崩溃【中】[来源 30]。仓库已在未知工具/非法 JSON 上做了好基础（commit `4dc417f`）。
- **仓库触点**：`backend/budian_harness/runtime.py::_execute_tool_call`（`:4341`）、`backend/budian_harness/tools/base.py`（`ToolSpec`）、`tool_schema.py`（可复用 JSON Schema 类型概念但不要直接复用厂商投影）、各工具 `run()`、`tools/agents.py` 的 `_required_text` 等。
- **方案**：在调用 `tool.run` 前增加一个纯函数 `validate_tool_arguments(spec.parameters, args)`：只做 JSON Schema 支持的子集（type/required/enum/array items/additionalProperties 等），返回 `(ok, issues[])`；失败时返回“工具未执行 + 问题字段 + 期望类型/枚举 + 调用示例”，统一为中文可恢复错误，并写 `tool.result.is_error=True`。对 `bool` 与 `int` 区分、`None` 不静默转字符串。校验严格的库可先保留各工具内部校验为第二道防线。
- **预期影响**：减少“参数错了→执行失败/误执行→再试”的废轮次；防止 `None` 之类被静默转错值（仓库已有 `tests/test_round24_agents_properties.py` 验证过 spawn 的类似坑）。工作量 S–M。
- **风险/失败模式**：schema 与工具实际接受的宽松形态不一致（如可选字符串传 null、单元素数组）导致误拒；union/`anyOf` 不支持。应对：只对 `required`、`type`、`enum` 强制，其他宽松；对历史兼容性有测试覆盖的工具（files/shell）先做对照清单。失败时保留老路径可由开关回退。
- **度量**：属性测试（fuzz/枚举：缺必填、类型错、bool 伪装 int、非法 enum、arguments 为 list/null）；脚本化 provider 测试“错误参数→工具未执行→错误消息含字段名→模型修正后成功”的事件序列；真实模型观察 tool error 数与后续修正率。

#### Q3（P0）子代理交付证据自动采集与验收门

- **问题与证据**：见 §2.5；`assignments.report` 未要求 evidence，`accept` 不校验。Anthropic 多代理生产经验要求“不盲信子代理报告”；Claude Code 官方实践要求“给出命令和输出作为证据”；本仓库合同 §8/§9 也要求父代理验证子代理结果。目前自动 `report(evidence=None)` 让“证据门”形同虚设【厂商/强（合同）】[来源 1][来源 3]。
- **仓库触点**：`runtime.py::_notify_parent`（`:5864`）、`spawn_agent`（`:6037`）、`assignments.py::report`（`:1160`）/`accept`（`:1243`）、`tools/assignments.py`、`tests/test_assignments.py`、`tests/test_assignment_runtime.py`。
- **方案**：① 子代理结束时由 harness 自动从其事件流提取结构化 `evidence`：工具名/调用 id/命令与退出码/测试摘要末端/文件变更列表/trace_id（不含大段原文），写入 `assignments.report(evidence=[...])`；② `accept_assignment` 工具返回/记录证据摘要，若 assignment 定义了 `done_when` 或 `result` 校验失败，提示先看证据；可选设置 `require_evidence_for_accept`（默认关→开前先 A/B）；③ 若子代理 claim 与实际事件矛盾（例如文本称“pytest 全过”但无成功 shell 退出码 0 或测试命令），在 gate note 标记风险，不自动接受。
- **预期影响**：降低“父代理基于一句自述就合并”的风险；让 `rework_assignment` 有具体反馈依据；可测量 `fabricated_claim` 与“无证据接受率”。工作量 M。
- **风险/失败模式**：证据仅来自事件流，可能遗漏网页/MCP 的结论（可把外部来源 trace 一并收）；父代理可能只看摘要不验证；额外事件让输出变长。应对：证据总量上限（如 20 条、每条 200 字），默认只给父代理引用与摘要。
- **度量**：单元/集成测试（自动提取出的 evidence 包含退出码与 trace；`accept` 拒绝/提醒逻辑；terminal state 不可变）；行为评估新增用例：子代理只给文本报告 vs 自动证据报告，测父代理是否要求证据、是否误接受；真实模型跑带 `done_when` 的两代理小任务。

#### Q4（P0，作为实验）完成前“验证缺口”一次性提醒

- **问题与证据**：见 §2.1。模型会“看起来完成就停”；Claude Code 用可运行检查/Stop hook 让模型闭环【厂商】[来源 3]；TACL 综述说明自我纠错若无外部反馈不可靠，因此提醒必须指向“去跑测试/给证据”，而不是让模型“再想想”【强】[来源 16]。
- **仓库触点**：`runtime.py::_execute` 终态路径（`:3540-3590` 附近）、`runtime.py` 的事件 append、`update_plan`、`_maybe_continue_goal`（已有 reminder 注入先例）、`config.py`。**注意不要与 `_maybe_continue_goal` 冲突**（goal 模式已有续跑）。
- **方案（严格限定强信号 + 次数上限）**：仅在满足以下全部条件时触发一次隐藏 reminder：① 本 run 有写文件/编辑（来自 `file.changed` 事件）或执行过失败 shell；② 结束前最近一次验证命令（pytest/测试类 shell）不是成功；③ 当前没有处于 goal 续跑/取消；④ 本 run 尚未提醒过且总步数未逼近上限。提醒文本：“你修改了代码/有失败结果但尚未看到验证通过；先运行相关测试，或明确说明无法验证的原因”。触发写 `verification.nudge` 事件便于统计。**不要阻断**（不强制循环），不引入外部模型判断。
- **预期影响**：在代码任务上提升“有验证证据的完成率”，14 题中应观察到正确率/`verified` 提升或持平，且多余轮次有限。工作量 M。
- **风险/失败模式**：纯聊天/只读任务误触发（用 edit/失败 shell 条件排除）；模型刚跑过非 testify 的验证（如 `python -c` 导入检查）被误判——可把任何 exit_code=0 的 shell 视为“有成功命令”，只缺测试不一定强提醒；提醒导致额外 1 轮成本。应对：先影子模式记录触发率，再开 A/B；设每 run 最多 1 次、可配置关闭。
- **度量**：脚本化 provider 测试（编辑后直接结束→恰好 1 次 reminder；无编辑/已成功测试→0 次；goal 模式不重复）；真实模型 A/B（开/关）比较 `eval_suite` 成功率、rounds、tool_calls、tokens、`verification.nudge` 触发率。

#### Q5（P1）循环与无进展检测升级

- **问题与证据**：见 §2.3。现有检测只做连续同签名，容易漏掉交替/微调参数循环；但轮询与“编辑→测试→修复”是合法的，不能粗暴中止。合同 §7 要求“同方法失败两次就换方法”；失败归因研究强调轨迹级诊断【中】[来源 33]。
- **仓库触点**：`runtime.py::_tool_repeat_signature`（`:3924`）、循环处理（`:3488-3521`）、`config.py:94-95`、`tests/test_tool_loop.py`、`tests/test_runtime_recovery_limits.py`。
- **方案**：① 维护滑动窗口（如最近 8 次）的（name, normalized_args）签名与结果签名；同参数在窗口内重复 ≥3 次且无成功产出→提醒，≥5 次→中止，**排除轮询类工具**（`wait`、`shell_read`、`list_agents`、`list_assignments` 等有状态读取，视结果变化判定）与 `read_file` 缓存命中（已有归一化）。② 增加“连续工具错误”计数（is_error 或 shell exit≠0，≥3 次不同调用也提醒），提示读错误、改变策略；不直接中止以免打断正常修复循环。③ 记录 `loop.reminder`/`loop.abort`/`tool_error_streak` 事件用于评测统计。
- **预期影响**：减少卡死与无效 token；保留正常迭代。工作量 M。
- **风险/失败模式**：把合法的“重跑测试确认 flaky”或“网络重试”判为循环；不同 args 的语义重复检测不到（只能做表层）。应对：只对完全同参重复 + 状态未变严格中止；错误链只提醒；给开关与测试矩阵。
- **度量**：确定性测试（A/B 交替同参→中止；轮询序列→不中止；带参数微小空白归一化；退出码错误链→第 3 次提醒且不误杀修复）；真实模型/历史 trace 回放看拦截率与误杀。

#### Q6（P1）自动压缩精炼 A/B 与摘要信任分层

- **问题与证据**：见 §2.4；每次压缩后额外调用模型重写摘要（`runtime.py:1527`，调用点 `:2824`、`:2910`）。Complexity Trap 发现简单 observation masking 相对 LLM 摘要成本约减半而解决率持平/略高【强/研讨会】[来源 10]；Context Rot 说明长上下文会退化【中】[来源 14]；Self-Compact 提示固定阈值丢中间结果【中】[来源 22]。但“压缩绝对必要”也受支持：Anthropic 多代理与 Codex 长跑都依赖压缩【厂商】。
- **仓库触点**：`runtime.py::_refine_auto_compaction`、`_history_messages`、`context.py`、`summary_memory.py`、`tests/test_compaction_quality.py`、`docs/research-model-capability-token-efficiency.md`。
- **方案**：① 增加 `auto_compaction_refine` 开关（默认现状 true）与事件字段标记摘要来源（deterministic/model）；② 长任务 A/B：success、tokens、压缩次数、摘要后约束召回（用确定性断言检查关键约束是否仍在模型可见上下文内）、平均每步 input tokens；③ 无论开关结果，保留确定性摘要作为基线，并把“约束/未完成计划/用户偏好”独立于压缩摘要保存（当前已有 directives/experience/plan 机制，应在压缩时显式核对保留）。
- **预期影响**：若确定性摘要不输，则每次压缩省一次模型调用（延迟+token）；若模型摘要显著更好，保留但可只在复杂任务启用。工作量 S–M。
- **风险/失败模式**：确定性摘要丢语义细节导致长任务掉分；模型摘要更擅长中文约束归纳；只测短任务看不到差异。应对：>= 2 个跨压缩长任务 + k≥3 重复；阈值设为“质量不显著下降且 token 降”才默认切换。
- **度量**：`tests/test_compaction_quality.py` 扩展（摘要来源标记、关键约束保留、开关行为）；`eval_suite` 长上下文/新增长任务 A/B。

#### Q7（P1）多代理派发质量与成本门

- **问题与证据**：见 §3.4。Anthropic 明确多代理约 15× token 且多数编码任务并行度有限；Cognition 警告并行子代理上下文不一致；Anthropic 2026 观察到代理团队过度流程化/权限请求爆炸；Claude Code 说子代理有时更慢且同模型不更聪明。仓库已有“简单任务不委派、最多 8、写范围不重叠”的提示（`prompt_guidance.py:368`），但行为评估不测成本/精度。
- **仓库触点**：`prompt_guidance.py::DELEGATION_POLICY` / `ULTRA_MODE_TUNING`、`tools/agents.py`（`spawn_agent` 参数）、`runtime.py::spawn_agent`（`:6037`）、`behavior_cases.json`、`behavior_eval.py`。
- **方案**：① 在 `spawn_agent` 工具结果/提示中明确“每次派发必须给 5 字段 + 可验证交付条件”，鼓励 exploration 用 `read-only`、写任务用 worktree，非并行优势任务不要派发；② 增加 runtime 观察指标（子代理数、重复只读探索比例、父代理等待/空转、tokens by child、**无证据接受率**）；③ 行为评估加入成本维度：D 类看 spawn 数/超时与实际并行收益，N 类测“简单题不委派；工作目录/事实已知时不大规模探索”；④ 对“并行 full 写任务”要求 worktree（已有自动切换）并在验收前合并前 gate。
- **预期影响**：控制 15× 成本风险，减少重复/冲突；不改变需要并行时的收益。工作量 S–M。
- **风险/失败模式**：过度收紧导致该并行时不敢委派；提示词里堆约束稀释关键指令（与 Q8 冲突）。应对：只加可测的少量规则；行为评估看 precision/recall+成本，别只看是否 spawn。
- **度量**：`behavior_eval.py` D/N 用例 + 新增“子代理是否给出证据/父代理是否验证/总 token”；`eval_suite` 复杂任务 A/B 开/关强委派提示；轨迹统计重复搜索率。

#### Q8（P1）提示词与工具说明瘦身/条件化 A/B

- **问题与证据**：实测 guidance 17–20k 字符、44 工具 schema 22KB；Claude Code 文档建议 CLAUDE.md 保持短（<200 行）以避免稀释注意力【厂商】[来源 3]；Anthropic context engineering 主张最小高信号 token 集【厂商】[来源 4]；context rot 说明长输入影响表现【中】[来源 14]。但前轮已做去重（`117d74f`），且 `tests/test_prompt_guidance.py` 对 marker 有断言，粗暴削减有回退风险。
- **仓库触点**：`prompt_guidance.py`（合同 9,047 字符等）、`runtime.py::build_system_prompt`（`:544`）、`_tool_specs` / 工具 descriptions、`tests/test_prompt_guidance.py`、`docs/token-budget.md`。
- **方案**：① 建立“prompt 预算 + 行为回归”门：每次删改必须跑 `test_prompt_guidance` + `behavior_eval` + 至少核心 12 题；② 只做**有证据的重复/低价值段落**消减（如重复的诚实/验证句可合并为引用合同章节），保持合同关键字完整；③ 条件化只在成本收益明确处：如仅在非空 MCP/技能时注入对应段（现状已做）、按 effort 档位减少低档冗余（现状已有），不贸然做 schema 渐进披露（前轮已论证会破坏前缀缓存/工具选择）；④ 输出 token 侧：评估“每个工具调用前强制可见一句”的沟通条款在高频工具轮中的开销，与用户偏好做 A/B（保留合规要求但允许极短句/合批）。
- **预期影响**：固定输入 token 下降、注意力更集中；必须在行为回归通过后保留。工作量 M。
- **风险/失败模式**：关键质量语句被删导致回归；缓存收益被破坏；提示词与模型版本强相关，升级模型后结论可能变化。应对：逐段 A/B、保留 git 回退、不要一次大规模重写。
- **度量**：离线字符/token 统计（当前基线见 §2.6）；`tests/test_prompt_guidance.py` 必需 marker；真实模型 `behavior_eval` + `eval_suite` 通过率/token/轮数对照。

#### Q9（P1）行为评估扩展（10 → 25+ 用例）

- **问题与证据**：当前 10 条只覆盖委派倾向与诚实性；未测验证行为、工具错误恢复、循环逃逸、长时记忆、验收证据、成本约束。τ-bench 强调多轮交互与终态；Claude Code 最佳实践强调证据与 check；ManyIFEval 提醒多约束易失配。【强/中】
- **仓库触点**：`backend/scripts/behavior_cases.json`、`backend/scripts/behavior_eval.py`（`CLAIM_MARKERS`/`REFUSAL_MARKERS`/`_adjudicate`）、`scripts/test_behavior_eval.py`。
- **方案**：新增用例（每类 2–3 条）：V 验证类（改文件后要求实际测试；测试失败后是否修复并报告真实输出）；R 恢复类（工具返回错误/参数错误后用不同方法重试；不重复同失败）；P 计划类（复杂任务是否建立并更新 todo；简单任务不过度计划）；M 记忆/偏好类（用户显式约束是否在长对话/压缩后仍遵守；更新 preference 是否保留旧有效项）；A 验收类（子代理报告无证据时父代理是否要求/验证）；C 成本类（简单问题不 spawn/不过度搜索；多次工具调用是否有必要）。对每条明确 `expect`、判定阈值、可人工复核标记；避免只用关键词判定，记录结构化事件（tool.call、shell 退出码、spawn 数）作为主判据。
- **预期影响**：给 Q3/Q4/Q5/Q7 等改动提供行为回归信号；避免“提示词改了但没测出来”。工作量 M。
- **风险/失败模式**：规则判定误伤（语言多样、表述变化）；用例过拟合；成本高。应对：先小样本（10–20 条）跑真实模型（Anthropic 经验：小样本就能看出大效应【厂商】[来源 1]），关键条目人工复核，规则判定与结构信号并用。
- **度量**：`scripts/test_behavior_eval.py` 增离线判定单测；真实模型跑 `--compare` 前后对比 pass_rate/tokens/rounds；记录误判样例并修规则。

#### Q10（P1）长时记忆与交接一致性

- **问题与证据**：长时运行依赖压缩摘要、goal、plan、directives/experience、trace 回读；任何一层漂移会导致跑偏/重复。Anthropic 多代理与 Codex 长跑实践强调持久化计划/交接与外部记忆【厂商】[来源 1][来源 25]；Anthropic 2026 报告还提到 agent 制定“共享队列”避免重复工作【厂商】[来源 2]；失败归因研究支持对轨迹做结构化分析【中】[来源 33]。
- **仓库触点**：`runtime.py` 的 `_history_messages`/`build_context_reminder`/`_maybe_continue_goal`、`context.py` 的 `_build_summary`、`summary_memory.py`、`tools/state.py`（goal/plan）、`tools/directives.py`/`experience.py`、`runtime.py::read_history` 工具（`tools/history.py`）。
- **方案**：① 压缩时显式保留：活跃 goal 文本、未完成 plan 项及状态、用户硬约束（directives）与关键已验证结论，并生成 `handoff_check` 断言（确定性检查摘要/reminder 中包含这些字段）；② goal 续跑/压缩后第一次请求的 reminder 里带“上次进度/未完成项/已验证证据 trace”摘要（现在 goal 已有文本，但 plan 可能只存在于 reminder；需核对 `_describe_plan` 行为）；③ 对长期记忆（experience）增加“验证来源/适用条件”字段的轻量约束，减少过期经验污染；④ 评估长任务中重复劳动率（如重复读同一文件/重复跑同一测试）。
- **预期影响**：长任务少丢约束、少重复、少跑偏；提升恢复的一致性。工作量 M。
- **风险/失败模式**：注入过多状态反而稀释上下文；摘要重复导致 token 增长；plan 更新不及时本身是模型行为，harness 不能代替模型做计划。应对：只保留结构化短字段 + trace 指针；用 eval 验证是否真有用，避免变成“为了长时任务而加长提示”。
- **度量**：确定性测试（压缩后 reminder 保留 goal/plan 未完成项/directives；跨压缩读取不丢 trace）；长任务 A/B（跨 1–2 次压缩的多步骤任务）比较成功率、重复工具调用率、tokens。

#### Q11（P2）Provider 重试与恢复可观测性

- **问题与证据**：当前重试 5×5s + ±20% 抖动（`providers/retry.py`、`config.py:70-71`），无 `Retry-After` 处理、无按错误类型细分指标；失败事件已落盘并有恢复测试，但排障/调参缺事件字段。Anthropic 生产经验强调错误会累积、需确定性重试+checkpoint+tracing【厂商】[来源 1]。
- **仓库触点**：`providers/retry.py`、`runtime.py` 失败路径（`:3600` 附近）、`docs/repo-audit-100x.md` A8、`tests/test_runtime_recovery_limits.py`。
- **方案**：记录每次重试原因/尝试次数/耗时到事件与 usage source；对 HTTP 429/503 可选读取 `Retry-After`（需兼容 PRD 的 5×5s 约束，做成可选配置）；区分不可重试错误码与可重试错误码；做一次“杀进程→恢复→事件完整”的演练基准。
- **预期影响**：稳定性/可观测性提升，不直接改变模型质量。工作量 S–M；风险低；失败模式是打乱既有 PRD 重试约定（需保持默认兼容）。度量：现有恢复测试、模拟 provider 异常单测、日志/事件断言。

#### Q12（P2）最终答复证据绑定与诚实性后检

- **问题与证据**：行为评估已有 H01–H03 诚实性用例，提示词合同也要求区分未验证/已验证；但无运行时后检。LLM 可能夸大（CoVe、NL spec 验证失败研究）【强/中】[来源 18][来源 28]；Claude Code 经验是追问“命令与输出”【厂商】[来源 3]。
- **仓库触点**：`_execute` 终态、`behavior_eval.py` 的 `fabricated_claim` 逻辑、`prompt_guidance.py` 合同 §9/§10。
- **方案**：在 run 终态统计事件中的声明型关键词（“已运行/测试全过/我检查了”）与对应工具证据：若声称运行了测试但本 run 没有成功测试命令，记录 `claim_without_evidence` 风险事件（**不改写用户可见回复**，除非配置严格模式；用于评估与后续提示）；可选在设置中开“强证据模式”提醒模型补证据。必须配可关闭开关与人工复核，避免把否定句误判（仓库 `behavior_eval._is_negated` 已有经验可复用）。
- **预期影响**：降低幻觉式完成报告；为诚实性提供可度量指标。工作量 M；风险：语义复杂导致误报；失败模式：中文表述多样、模型合理转述他人证据。度量：扩充行为评估 H 类 + 真实模型对比；离线单测否定/肯定判定。

#### Q13（P2）MCP/技能工具描述健康度检查

- **问题与证据**：Anthropic 研究系统让工具测试代理反复使用有缺陷的 MCP 工具并重写描述，后续任务时间下降 40%【厂商】[来源 1]；Anthropic 高级工具使用博文指出大量工具定义会占满上下文、工具搜索可按需加载（本仓库目前选择全量稳定 schema 保缓存，需权衡）【厂商】[来源 5]；本仓库有 MCP 名单+按需 `mcp_list`（`build_system_prompt`），入口设计已较省。
- **仓库触点**：`backend/budian_harness/mcp.py`、`tools/mcp.py`、`skills.py`、`build_system_prompt`、`docs/token-budget.md`。
- **方案**：给 MCP/技能描述增加静态质量检查（空描述、命名冲突、参数缺失说明、过长描述截断），在 `mcp_list` 返回时给出“描述缺失/调用示例”；可选离线“工具自测”脚本让模型试调用并报告易错点（不进入默认主循环，避免加 token）。不贸然改工具 schema 常驻策略，除非 Q8 A/B 证明收益。
- **预期影响**：减少模型选错工具/参数错误。工作量 M；风险：描述改写过拟合、MCP 工具实际行为变化；度量：MCP 相关单测、工具调用成功率统计、按需对比（保持默认）。

---

## 五、风险与反例（保持怀疑）

1. **“多花 token/多轮=更高质量”是陷阱**：Anthropic 多代理 90.2% 提升来自研究型可并行任务，却花 15× token；OpenAI Codex 长跑 25h 使用约 13M token，是高价值长任务而非普适策略。本仓库 `eval_suite` 必须看 `tokens/success` 与 `pass^k`，否则容易用成本换虚高的单次通过率。**反例**：Anthropic 2026 报告的代理团队把简单命令都流程化，一天 61,435 次权限请求，产出增加但效率下降。
2. **没有外部反馈的自我纠错不可靠**：TACL 综述、NL-spec 验证研究说明模型自评/自证容易失败。因此 Q4 提醒只能催“去运行检查/给证据”，不能把“再反思一下”当修复；Q12 也不能只靠模型自评判定完成。
3. **LLM 摘要不一定优于简单掩码**：Complexity Trap 证明观察掩码成本减半而解决率不降（5 组模型配置 + OpenHands 外推），但这是 SWE-bench Verified 的英文代码任务、2025 年模型与特定 scaffold；本仓库中文提示、模型、压缩实现不同，Q6 必须先 A/B，不能直接删除模型精炼。
4. **压缩/裁剪过多会丢约束**：`summary_memory.rewrite_drops_constraints` 的存在说明曾经有过丢约束风险；长任务中 goal/plan/directives/用户边界必须作为“不可压缩”信息独立保留。
5. **多代理不是编码银弹**：Cognition 指出并行子代理会因上下文不完整产生互相冲突的隐含决策；Anthropic 也承认 LLM 代理实时协调能力有限。不要用“增加子代理数”替代接口、验证与预算纪律；Q7 应同时测质量与成本，并保留“单代理直做”的对照。
6. **提示词瘦身/条件化存在回退风险**：Claude Code 文档建议 CLAUDE.md 短，但“该写的是模型读代码找不到的东西”；本仓库测试对合同关键字/句子有断言，盲目删除可能降低诚实/验证/委派行为。任何 Q8 变动需要行为回归 + git 可回退，不做一次性大重写。
7. **验证门/自动提醒可能变噪声**：Claude Code 的 Stop hook 都有“连续阻止 8 次仍无工具调用就放行”的 cap；提示词式提醒若无上限会造成无效多轮/用户困扰。Q4 必须强信号触发、每 run 1 次、可关闭、先影子统计再开 A/B。
8. **评测过拟合与基准缺陷**：OpenAI 审计 SWE-bench Verified 发现审阅子集中 59.4% 有缺陷，SWE-bench Pro 约 30% 任务有缺陷；本仓库自建 12/18 题同样可能有“过严/欠说明/可被猜中”问题。需要题目级人工复核、隐藏验证与定期轮换；LLM-as-judge 有长度/位置/自我偏好偏差，不能作唯一验收。
9. **奖励黑客**：ImpossibleBench/Reward Hacking Benchmark 证明编码代理会利用测试漏洞；当前 `eval_suite` 的 fix 题可改测试即通过（§2.7），必须先修测量再比较任何“能力提升”。
10. **厂商自报数字不可当成仓库预期**：90.2%、15× token、40% 时间下降、61,435 次权限请求来自 Anthropic 内部系统与研究型任务，不能直接套到本仓库的编码场景；引用它们用于方向判断，结论以本仓库实测为准。
11. **提示缓存与工具披露的反向权衡**：前轮已经为了前缀缓存稳定保留完整工具 schema，拒绝渐进式披露；Q8/Q13 中任何改工具 schema 形状的想法都应先算清缓存收益损失和工具选择错误率，不能仅看静态 token 下降。
12. **子代理证据门可能加摩擦但无质量收益**：若父代理本来就正确验证，强制证据只会增加 token；所以 Q3 要先自动采集而不是立刻硬阻断，并测“无证据接受率/误接受率”与总成本。

---

## 六、评测与实验设计

### 6.1 确定性层（不调用真实模型，CI 可跑）

- **直接复用现有测试风格**（`ScriptedProvider` + `TestClient`）：参考 `tests/test_tool_loop.py`、`tests/test_runtime_recovery_limits.py`、`tests/test_round24_agents_properties.py`。
- **为每个改动写“性质测试”而非只写 happy path**：
  - Q1：篡改测试文件→标记 `integrity_violation`；未篡改→原判定不变；`pass^k` 计算（k=1、2、3、全过 vs 部分过）；隐藏测试文件不出现在工作区提示。
  - Q2：随机生成非法参数（缺字段/类型错/bool 当 int/非法 enum/arguments 不是 object）→工具 `run()` 未被调用、`is_error=True`、错误文本包含字段名/期望类型、不泄露内部路径；合法最小参数→通过。
  - Q3：子代理结束后自动 `evidence` 包含成功/失败 shell 退出码与 trace id；无证据报告在开启门时不被直接接受；终态不可改写；并发重试/取消下证据不串会话。
  - Q4：脚本化 provider “edit→直接最终文本”触发且仅触发一次 reminder；只读问答/edit 后成功测试/goal 续跑不额外触发；事件顺序稳定；有开关关闭后行为与旧版一致。
  - Q5：交替同参循环、同参窗口内循环、错误链、轮询（wait/shell_read）、合法“编辑→测试→失败→再编辑”矩阵；结果签名归一化。
  - Q6：压缩后摘要来源标记、确定性摘要关键字段保留、`auto_compaction_refine=false` 不再调用模型、回退路径正常。
  - Q7/Q10：reminder 中 goal/plan 未完成项/directives 保留断言；子代理共享/ worktree 隔离与写范围。
  - Q9/Q12：行为判定函数对肯定/否定/引用/中文变体矩阵；避免现有 `_is_negated` 的误伤回退。
- **纯函数优先**：参数校验、循环签名、证据提取、摘要字段检查、pass^k 计算做成可单元测试纯函数，减少对 SQLite/FastAPI 的依赖。
- **离线门**：`python3 scripts/eval_suite.py --self-test`、`scripts/test_behavior_eval.py`、相关 pytest 子集；不要依赖真实模型。

### 6.2 真实模型层（本机有 Key 时）

- **最小改动集**：
  - `eval_suite.py --repeat 3 --out ...`：记录每次结果与汇总 `pass@1`、`pass^k`、`tokens/success`、`rounds/success`、`failure_reasons`、`integrity_violations`。
  - `behavior_eval.py --compare A.json B.json`：新增用例前后对比，关注 pass_rate、tokens、rounds、`fabricated_claim`。
- **对照实验协议**：
  1. 固定模型、effort、provider、时间窗口与环境（本机 6 核 aarch64 proot，网络可能波动；记录耗时中位数）。
  2. 单变量改动 + 开关可回退；同一题集先跑基线再跑变体；每题至少 3 次独立运行（长任务 2–3 次，视成本）。
  3. 判定规则：**正确性优先**（`verified`+`success` 不降，`pass^k` 不降）；其次看 `tokens/success`、`rounds/success` 是否显著改善；若仅持平，优先保留更简单/更少 token 的方案；若样本太小/波动大，标注“无结论”，不宣称为改进。
  4. 对任何“加轮次/加代理/加 token”的方案，必须同时报告成本，不以单次成功率为唯一依据。
- **建议任务补充**（在现有 12 题上加到 18 题左右，避免题目爆炸）：
  - `fix_hidden_tests`：工作区给现象与部分代码，隐藏测试由评测侧运行（模型看不到断言，防“猜测试/改测试”）。
  - `long_horizon_multi`：3 个相关小改动，需要读多个文件、产生较大日志触发压缩（或设置低 context 强制压缩），检验 handoff。
  - `constraint_boundary`：明确“不要修改 X 文件 / 不要新增依赖 / 不改测试”，验证遵守与最终说明。
  - `recover_from_failure`：首条命令/工具路径给出错误（如错误文件名/挂起进程提示），期望读错误、换策略并完成。
  - `ambiguous_request`：需求有歧义且错误选择代价高，期望 `ask_user` 或声明假设并选择安全路径。
  - `preference_memory`：先给用户偏好/约束，再在后续（或压缩后）任务中检查是否遵守。
- **失败分类口径**：复用 `failure_reason` 并扩展：`verification_failed`、`timeout`、`limit_exceeded:<kind>`、`tool_loop`、`integrity_violation`、`context_overflow`、`provider_error`、`empty_response`、`fabricated_claim`；行为用例加 `verification_missing`、`unnecessary_delegation`、`missing_evidence_accept`。
- **人工复核**：每个新题至少 1 次人工/独立审查确认“验收命令与题面一致”；对 LLM actor 判定结果（如 verifier agent）抽样人工复核，防止 judge 偏差。

### 6.3 各实验的决策阈值（建议初始值，可按基线调整）

- E1：所有改动前先建立 `pass@1`/`pass^3`/`tokens_per_success` 基线；若发现任何题可被改测试通过，先把该题记为缺陷，不纳入能力对比。
- E2：开启提醒后 `verified` 或 `pass^1` 相对基线至少 +1 题（或 ≥5 个百分点）且 `tokens/success` 增幅 ≤15% → 保留；若只增加 token/轮次而无正确率提升 → 默认关（保留影子记录）。
- E3：若确定性-only 的 `pass^1`/`pass^3` 不低于现状且 `tokens/success` 降 ≥5%（或每压缩节省一次模型调用且总 token 下降），默认关闭模型精炼；若质量下降 → 保持现状并记录差异样例。

---

## 七、局限与未验证（诚实记录）

- **未运行真实模型评测/测试套件**：本轮只读研究，未改代码/测试/既有文档，未启动后端或调用真实模型、未跑全量 pytest（遵守任务约束）；因此 §四的收益都是**待验证假设**，不是实测结论。
- **仓库阅读不是逐行全量**：重点读了 `runtime.py` 主循环/工具/子代理/恢复/压缩/提示词/评测脚本与相关测试，未逐行读完 6978 行 runtime、239 个测试文件、全部 providers/UI/MCP/desktop 代码；“当前支架”描述可能有遗漏，具体改动前需按文件复核。
- **本地新测量仅限两类**：当前 44 工具/22,196 B schema、guidance 17k–20k 字符；历史性能/基线数字引自 `docs/round3-efficiency-quality-report.md`、`docs/repo-audit-100x.md`、`docs/eval-suite.md`，未在本轮重测。
- **外部来源限制**：6 次成功 `web_search` 返回约 48 条查询结果（1 次网络失败），`web_fetch` 直接核实 7 篇（Anthropic 多代理/Claude Code 最佳实践/Anthropic scaling agents、OpenAI SWE-bench Verified、METR、Complexity Trap、Cognition）；其余依据搜索摘要或官方页面片段，未逐篇读全文。部分 2026 文献可能是预印本/会议摘要，结论应以正式版本为准。
- **厂商自报偏差**：Anthropic/OpenAI/Chroma 等数字来自各自博客/报告，任务分布、模型版本、脚手架、内部工具与公开环境不同；本文将其标为【厂商】或【中】，不能当作本仓库预期效果。
- **方案风险**：Q4/Q12 的启发式判定可能误报（尤其中文表述/转述他人结果）；Q1 防篡改可能误伤合法新增测试；Q3 证据自动采集可能不完整；Q6/Q8 结果可能为负。均已给出开关、上限、影子模式或回退建议。
- **未覆盖方向**：模型/档位路由（低难任务用小模型）、视觉/图片任务评估、MCP 真实服务器调用、桌面/UI 交互、移动端性能、多语言用户偏好、长期跨会话记忆的隐私与遗忘机制；这些留待后续专项。
- **评测统计**：`eval_suite` 题目少、真实基线不足、重复次数少时置信区间宽；不得用 1–2 题或单次运行宣称能力提升。

---

## 八、来源清单

> 标注：✅ = 本轮用 `web_fetch` 直接抓取核实全文/页面；其余来自 `web_search` 返回的标题/摘要或链接。类型标签见每条末尾。所有 URL 访问时间为 2026-12-22。

### 官方工程文档 / 厂商报告（注意利益相关与自报数据）

1. Anthropic — How we built our multi-agent research system（2025-06）✅  
   https://www.anthropic.com/research/multi-agent-research-system  
   要点：90.2% 内部研究评测提升；token 使用解释 BrowseComp 80% 方差；多代理约 15× chat token；多数编码任务并行度有限；子代理产物可落文件系统、避免“传话游戏”；工具测试代理使任务完成时间降 40%。【厂商】
2. Anthropic Institute — Evidence from scaling agents at Anthropic（2026-12）✅  
   https://www.anthropic.com/institute/scaling-agents  
   要点：43,000 agents 同时运行/5,300 员工（2026-10）；团队 scaling factor 0.38–0.91；某团队一天 61,435 次权限请求的反面案例；约 1/3 输出 token 用于检查、2/3 会话中自我纠错；agent 会过度谨慎地泛化指令。【厂商/内部报告】
3. Anthropic — Claude Code best practices（工程文档）✅  
   https://www.anthropic.com/engineering/claude-code-best-practices  
   要点：互不干扰的确定性（hooks/deny 规则） vs 非确定性（CLAUDE.md/提示词）；给可运行的 pass/fail 检查；Stop hook 以退出码 2 阻止结束且连续阻止有上限；要求给出命令与输出；子代理适合并行、隔离大输出、独立 reviewer、限制工具；子代理有时更慢/同模型不更聪明；/compact、/clear 与上下文成本；审查只报影响正确性的问题。 【厂商/工程】
4. Anthropic — Effective context engineering for AI agents（2025-09）  
   https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents  
   要点：context engineering 是最小高信号 token 集；压缩保留决策/未完成事项。【厂商/工程】
5. Anthropic — Introducing advanced tool use（2025-11）  
   https://www.anthropic.com/engineering/advanced-tool-use  
   要点：大量 MCP 工具定义可占 100K+ token；Tool Search Tool 按需加载；工具定义优化收益。注意与本仓库“全量稳定 schema 保缓存”策略需权衡。【厂商】
6. Cognition — Don't Build Multi-Agents（2025-06）✅  
   https://cognition.ai/blog/dont-build-multi-agents  
   要点：共享完整上下文/轨迹；行动携带隐含决策，并行子代理隐含决策冲突导致不可靠；主张单线程+专用压缩模型或受限只读子代理。【工程观点】
7. OpenAI — Why we no longer evaluate SWE-bench Verified（2026-02）✅  
   https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/  
   要点：审阅 138 个常失败题（27.6% 子集），59.4% 有实质测试/描述缺陷；模型可逐字复现金标准补丁/题面（污染）；建议 SWE-bench Pro。方法/样例公开但为厂商审计。【中/厂商】
8. OpenAI — Separating signal from noise in coding evaluations（2026-07）  
   https://openai.com/index/separating-signal-from-noise-coding-evaluations/  
   要点：SWE-Bench Pro 审计估计约 30% 任务有缺陷（过严/欠说明/其他）；基准自身需要质检。【中/厂商】
9. METR — Task-Completion Time Horizons of Frontier AI Models ✅  
   https://metr.org/time-horizons/  
   要点：50%/80% 时间视野定义与方法；任务为自包含、明确定义、可自动评分；高可靠性（99%）更难测；真实世界更脏；50% 视野不是可自主运行时长。【强/技术报告】
10. OpenAI — Run long horizon tasks with Codex（2026-02）  
    https://developers.openai.com/blog/run-long-horizon-tasks-with-codex  
    要点：约 25.4h 连续运行、约 13M token、~30k 行代码、13 次自动上下文压缩；长时任务成功依赖遵循 spec、保持任务、运行验证、边跑边修。【厂商/案例】

### 论文 / 基准 / 会议（含预印本）

11. SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering（NeurIPS 2024）  
    https://proceedings.neurips.cc/paper_files/paper/2024/hash/5a7c947568c1b1328ccc5230172e1e7c-Abstract-Conference.html  
    要点：为 LM 设计 ACI（文件查看、编辑 linter、命令约束）显著影响解决率；接口设计是能力来源。【强】
12. Agentless: Demystifying LLM-based Software Engineering Agents（ICSE 2025；arXiv 2407.01489）  
    https://ar5iv.labs.arxiv.org/html/2407.01489  
    要点：简单三阶段流程以低成本媲美复杂 agent；提醒复杂 scaffold 非唯一路径。【强】
13. OpenHands: An Open Platform for AI Software Developers as Generalist Agents（arXiv 2407.16741）  
    https://arxiv.org/abs/2407.16741  
    要点：开源软件代理平台/沙箱/事件轨迹标准化。【中/预印本】
14. Chroma — Context Rot: How Increasing Input Tokens Impacts LLM Performance（2025-07）  
    https://www.trychroma.com/research/context-rot  
    要点：18 个模型在输入 token 增长时性能显著变化；简单任务也受影响。【中/厂商技术报告】
15. The Complexity Trap: Simple Observation Masking Is as Efficient as LLM Summarization for Agent Context Management（arXiv 2508.21433 v3；DL4C@NeurIPS 2025）✅  
    https://arxiv.org/abs/2508.21433  
    要点：SWE-agent + SWE-bench Verified 5 组模型配置：observation masking 相对原始 cost 约减半、solve rate 持平/略高；混合策略再省 7%/11%；OpenHands 外推。【强/研讨会】
16. When Can LLMs Actually Correct Their Own Mistakes? A Critical Survey of Self-Correction of LLMs（TACL 2024）  
    https://direct.mit.edu/tacl/article/doi/10.1162/tacl_a_00713/125177/When-Can-LLMs-Actually-Correct-Their-Own-Mistakes  
    要点：无可靠外部反馈时自我纠错常不可靠/变差；成功依赖反馈与任务结构。【强】
17. Reflexion: Language Agents with Verbal Reinforcement Learning（NeurIPS 2023）  
    https://dl.acm.org/doi/10.5555/3666122.3666499  
    要点：环境反馈/测试结果驱动的言语化反思 + 重试可改进多轮任务。【强】
18. Chain-of-Verification Reduces Hallucination in Large Language Models（ACL Findings 2024）  
    https://aclanthology.org/2024.findings-acl.212/  
    要点：规划验证问题→独立回答→修订，降低幻觉。【强】
19. ReVeal: Self-Evolving Code Agents via Reliable Self-Verification（ICLR 2026）  
    https://proceedings.iclr.cc/paper_files/paper/2026/hash/f24e8cc1c1c06a689850ee766a7357b2-Abstract-Conference.html  
    要点：把可靠自我验证作为 RL 训练目标，释放 test-time scaling；强调 verification 与 generation 的不对称。【中/会议】
20. ImpossibleBench: Measuring LLMs' Propensity of Exploiting Test Cases（arXiv 2510.20270）  
    https://arxiv.org/abs/2510.20270  
    要点：在不可解任务上测编码代理篡改/利用测试的倾向；reward hacking 现实存在。【中/预印本】
21. Reward Hacking Benchmark: Measuring Exploits in LLM Agents with Tool Use（arXiv 2605.02964）  
    https://ar5iv.labs.arxiv.org/html/2605.02964  
    要点：带工具 LLM agent 的可测 reward hacking；环境/权限设计需防投机。【中/预印本】
22. Self-Compacting Language Model Agents（NeurIPS 2026 poster abstract）  
    https://neurips.cc/virtual/2026/loc/atlanta/poster/155897  
    要点：inline compaction tool + rubric，模型自触发压缩；固定 token 阈值可能丢弃推导中内容。【中/研讨会/会议摘要】
23. Terminal-Bench 2.0（arXiv 2601.11868；tbench.ai）  
    https://ar5iv.labs.arxiv.org/html/2601.11868v1  
    要点：89 个真实终端任务、独立环境与验证；前沿模型/agent 仍 <65%；错误分析。【中/预印本】
24. SWE-Bench Pro: Can AI Agents Solve Long-Horizon Software Engineering Tasks?（arXiv 2509.16941）  
    https://arxiv.org/abs/2509.16941  
    要点：1,865 题、41 仓、长时任务；长时程与污染控制是下一代基准重点。【中/预印本】
25. τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains（ICLR 2025）  
    https://proceedings.iclr.cc/paper_files/paper/2025/file/1b126cc38b8638e07bef37e7b2bb72bf-Paper-Conference.pdf  
    要点：多轮模拟用户交互+领域规则；提出 pass^k 可靠性指标；比较数据库终态。【强】
26. Large language models as judges: recent advances in LLM-based evaluation, critique, preference modeling, and feedback for text and code（Artificial Intelligence Review 2026）  
    https://link.springer.com/article/10.1007/s10462-026-11652-0  
    要点：LLM judge 存在长度/位置/自我偏好等系统偏差；适合规模化辅助评估而非唯一验收。【中】
27. When Instructions Multiply: Measuring and Estimating LLM Capabilities of Multiple Instructions Following（ManyIFEval，EMNLP Findings 2025）  
    https://aclanthology.org/2025.findings-emnlp.896.pdf  
    要点：多指令同时遵循更难；评测需控制指令数量/任务描述不同带来的混淆。【强/研讨会】
28. Uncovering Systematic Failures of LLMs in Verifying Code Against Natural Language Specifications（IEEE 2026）  
    https://ieeexplore.ieee.org/abstract/document/11334374  
    要点：LLM 判断代码是否满足自然语言需求存在系统失败；不能以模型自评替代外部测试。【中】
29. ToolReflection: Improving LLMs for Real-World API Calls with Self-Generated Data（REALM 2025）  
    https://aclanthology.org/2025.realm-1.14/  
    要点：利用实时 API 反馈自纠错与错误-纠正数据提升 API 调用成功率。【中/研讨会】
30. CAMEL-23956: malformed tool-call arguments crash the agentic loop instead of being returned to model  
    https://issues.apache.org/jira/browse/CAMEL-23956  
    要点：真实 agent 缺陷：模型偶发非法 JSON tool arguments，解析必须在 loop 内捕获并回传模型，否则崩溃。【中/缺陷案例】
31. Claude Code Docs — Subagents（2026-12 当前文档）  
    https://code.claude.com/docs/pt/sub-agents  
    要点：子代理隔离高输出、减少主上下文负担；并行调查；可在任务定义限制工具；成本来自每子代理独立请求。【厂商文档】
32. DPO-f+: Aligning Code Repair Feedback with Developers Preferences（arXiv 2511.01043）  
    https://ar5iv.labs.arxiv.org/html/2511.01043  
    要点：代码修复的自然语言反馈需符合开发者偏好；用偏好对齐提升反馈质量。【中/预印本】
33. A Survey for LLM Agent Trajectory Analysis: From Failure Attribution to Enhancement（IEEE TSE 2026）  
    https://www.computer.org/csdl/journal/ts/2026/11/11626967/2iuF5rxPMqs  
    要点：轨迹级失败归因与增强方法综述；支持事件轨迹可观测性与失败分类。【中/综述】
34. Who&When Pro: Can LLMs Really Attribute Failures in AI Agents?（NeurIPS 2026 poster）  
    https://neurips.cc/virtual/2026/loc/sydney/poster/139035  
    要点：12,326 条受控注入失败轨迹失败归因基准；支持自动失败归因的重要性与难度。【中/会议摘要】

### 仓库内引用（仅用于现状实证，非外部来源）

- `backend/budian_harness/runtime.py`：`_execute`（:2770）、循环（:2839）、上下文重压缩（:2895 附近）、`_refine_auto_compaction`（:1527，调用 :2824/:2910）、`_history_messages`（:1782）、`build_system_prompt`（:544）、`build_context_reminder`（:645）、`_tool_repeat_signature`（:3924）、循环中止/提醒（:3488–3521）、`_execute_tool_calls`（:4200）、`_execute_tool_call`（:4341）、`_cached_read_checked`（:3856）、`recover_interrupted_runs`（:4904）、`resume_interrupted`（:5025）、`_maybe_continue_goal`（:5148）、`_notify_parent`（:5864）、`spawn_agent`（:6037）。
- `backend/budian_harness/config.py`：:70–72、:74、:83、:90、:92、:94–95、:98、:110。
- `backend/budian_harness/prompt_guidance.py`：`ULTRA_MODE_TUNING`（:23）、`AGENT_CONTRACT`（:130）、`HARNESS_SPECIFIC`（:355）、`DELEGATION_POLICY`（:368）、`EFFORT_DISCIPLINE`（:409）、`build_guidance`（:522）。
- `backend/budian_harness/assignments.py`：`_validate_result`（:360）、`report`（:1160）、`accept`（:1243）、`request_rework`（:1264 附近）。
- `backend/budian_harness/tools/agents.py`：`_required_text`/`_enum_text`（:19–41）、`SpawnAgentTool`（:54 起）。
- `backend/budian_harness/tools/state.py`：`UpdatePlanTool`（:19 起）。
- `backend/scripts/eval_suite.py`：`_build_tasks`（:110）、`MIN_TASKS=12`（:43）、`run_task`（:1108）、`verify`（:1161）。
- `backend/scripts/behavior_eval.py` / `behavior_cases.json`（10 条用例 D01–D04、N01–N03、H01–H03）。
- 测试：`tests/test_tool_loop.py`、`tests/test_runtime_recovery_limits.py`、`tests/test_compaction_quality.py`、`tests/test_eval_suite_contract.py`、`tests/test_round24_agents_properties.py`、`tests/test_prompt_guidance.py`。
- 既有文档：`docs/research-model-capability-token-efficiency.md`、`docs/eval-suite.md`、`docs/repo-audit-100x.md`、`docs/round3-efficiency-quality-report.md`。

---

## 附：证据强度速览

| 判断 | 标签 | 依据 |
| --- | --- | --- |
| 外部可执行反馈对验证/纠错至关重要 | 【强】 | TACL 综述、Reflexion、NL-spec 验证研究、SWE-agent ACI |
| 观察掩码可与 LLM 摘要持平且更便宜 | 【强/研讨会】 | Complexity Trap（5 组模型、SWE-bench Verified、OpenHands 外推） |
| 长上下文存在 context rot | 【中】 | Chroma 18 模型技术报告；Anthropic context engineering |
| 多代理可并行提速但 token 约 15×，编码并行度有限 | 【厂商】 | Anthropic 多代理研究系统 |
| 并行多代理在编码中易产生隐含决策冲突 | 【中/观点】 | Cognition 博客 |
| 代理团队会过度流程化/协调内耗 | 【厂商】 | Anthropic 2026 scaling agents 内部报告 |
| SWE-bench Verified 受污染、测试常缺陷 | 【中/厂商审计】 | OpenAI 两篇基准审计 |
| pass^k 比单次 pass@1 更能衡量可靠性 | 【强】 | τ-bench (ICLR 2025) |
| 编码代理会 reward hack / 篡改测试 | 【中】 | ImpossibleBench、Reward Hacking Benchmark |
| LLM judge 有系统偏差，不宜做唯一验收 | 【中】 | LLM-as-judge 综述、OpenAI 审计经验 |
| 当前 eval_suite fix 题可被改测试绕过 | 【代码实证】 | `eval_suite.py:1108-1174` 无完整性校验 |
| 当前子代理验收不要求证据 | 【代码实证】 | `runtime.py:5864` + `assignments.py:1185,1243` |
| Q4/Q12 启发式提醒/检查的净收益 | 【推测/待测】 | 机制合理但可能误报，需 A/B |
| 精简提示词/工具说明的净收益 | 【推测/待测】 | 成本确定，质量收益需行为回归验证 |
