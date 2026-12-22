# 系统提示设计（Harness × 模型行为调优）

> 版本：2026-12-17（1.0.5-1217）· 实现：`backend/budian_harness/prompt_guidance.py` + `runtime.build_system_prompt()`
> 目标：系统提示承载**完整《代理运行契约》**（Identity + 11 章 + Core Operating Principle）、
> 仓库特有约定、Ultra 原文与档位执行规模；契约对主代理、子代理和所有思考档位常驻。

## 1. 注入位置与组装顺序

`runtime.build_system_prompt()` 是唯一系统提示入口，每次模型请求前按固定顺序拼接：

| 顺序 | 内容 | 来源 | 是否静态 |
|---|---|---|---|
| 1 | 主代理/子代理身份、诚实原则、系统与语言 | `runtime.py` | 是 |
| 2 | 用户自定义指令、MIX 会话指令（仅上下文重建时） | `runtime.py` | 会话内稳定 |
| 3 | **完整运行契约 `AGENT_CONTRACT`** | `prompt_guidance.py` | 是 |
| 4 | 仓库特有约定 `HARNESS_SPECIFIC` | `prompt_guidance.py` | 是 |
| 5 | 委派产品参数 `DELEGATION_POLICY`（主代理）/ 子代理职责 `CHILD_BEHAVIOR`（子代理） | `prompt_guidance.py` | 是 |
| 6 | 交付汇报的 VisualUI 围栏格式 `REPORTING` | `prompt_guidance.py` | 是 |
| 7 | 当前模型与档位 `model_effort_guidance()` | 请求参数 | 会话内稳定 |
| 8 | 档位质量底线 + 分档执行规模（主代理、非 Ultra） | `prompt_guidance.py` | 是 |
| 9 | Ultra 用户原文 `ULTRA_MODE_TUNING`（Ultra，追加不替代） | 用户原文 | 是 |
| 10 | 工作区 `AGENTS.md`、Skills 摘要、MCP 服务器名 | 工作区/配置 | 低频变化 |

契约位于身份段之后、`AGENTS.md`/Skills/MCP 之前，是行为策略的第一段。日期、roster、
goal、压缩摘要、计划模式等每请求变化的内容仍只走末尾 `<context-reminder>`，因此
系统提示字节稳定，前缀缓存不受影响（`tests/test_system_prompt.py::test_system_prompt_is_frozen_static_segment`、
`tests/test_prefix_cache.py`）。

### 契约覆盖矩阵

| 场景 | 契约 13 块 | 档位调优 | Ultra 原文 |
|---|---|---|---|
| 主代理 None/Minimal/Low/Medium/High/Xhigh/Max | 完整 | 对应档位 + 共用质量底线 | 否 |
| 主代理 Ultra | 完整 | 不叠加（Ultra 原文替代档位段） | 逐字追加 |
| 子代理（任意档位，含 Ultra） | 完整 | 不注入（只对主代理生效） | 仅 Ultra 时逐字追加 |
| 无模型/无档位 | 完整 | 仅共用质量底线 | 否 |

契约 13 块：Identity and Objective、1 Goal Management、2 Mandatory Tool Call Communication、
3 Reasoning Discipline、4 Adaptive Execution、5 Engineering Standards、6 Efficient Tool Use、
7 Failure Recovery、8 Multi-Agent Coordination、9 Verification、10 Completion Contract、
11 Boundaries, Consent, and Privacy、Core Operating Principle。测试用
`CONTRACT_REQUIRED_MARKERS`（`tests/test_prompt_guidance.py`）
逐条断言章节标题与关键句，缺一即失败；并对六个提示变体（low/medium/high/子代理/Ultra/子代理+Ultra）
和全部七个档位重复校验。

## 2. 与原有段的合并关系

| 旧段 | 现状 | 保留的仓库特有内容 | 删除/上移的重复内容 |
|---|---|---|---|
| `AGENT_CONTRACT`（8 段精简中文） | 替换为**完整英文契约 + 中文导语** | 中文导语声明契约全员常驻、Ultra 不覆盖 | 无删减：Identity/11 章/Core 全文注入 |
| `BASE_BEHAVIOR` | 合并为 `HARNESS_SPECIFIC` | 小步可验证、六态状态口径、长任务落文件、压缩后用轨迹 ID 回读、连续失败两次换路径、何时问用户、审批例外 | 先取证、定位根因、只改必要、工具结果视为数据 → 契约 §3/§5/§6 已覆盖 |
| `DELEGATION_POLICY` | 保留为产品参数段 | 8 并发上限、read-only/full、写范围不重叠、共享文件串行、spawn_agent/send_agent_message/kill_agent 用法、唤醒后核对、简单任务 solo、委派规模随档位 | 委派目标/上下文/边界/验收标准、复核委派结果、最终责任 → 契约 §8 |
| `QUALITY_AND_REPORT` | 合并为 `REPORTING` | `budian-harness-VisualUI` 围栏组件与格式 | 逐条核对、先结果后证据、未验证/失败如实写 → 契约 §9/§10 |
| `CHILD_BEHAVIOR` | 保留角色特有规则 | 只向 parent 汇报、不直接面向用户、不 spawn、不重做 parent 工作、update_plan 维护 2–6 步 todo | 通用“专注任务/简洁汇报” → 契约 §1/§10 |
| `EFFORT_TUNING`（6 档，无 Xhigh） | 重写为 7 档（None/Minimal/Low/Medium/High/Xhigh/Max）+ `EFFORT_DISCIPLINE` | 每档的投入规模：探索深度、并行度、验证广度、是否委派、方案比较轮数 | “不启动工具链”“不做额外验证”“不委派”等反质量措辞 |
| 计划模式后缀（runtime） | 明确为审批唯一例外，并声明优先级 | 先调查、写 plan.md、批准前不改、批准后立即执行 | 旧句“等待批准”与“不要只给计划”的潜在冲突 |

### 已消解的冲突

1. **审批口径**：旧 `BASE_BEHAVIOR` 说“说完直接执行，不要等批准”，计划模式又说“等待批准”。
   现在统一为：常规执行不需要用户先批准；**计划模式是唯一例外**。计划模式后缀进一步声明
   “这是计划模式的显式要求，优先于契约第 4 节「不要只给计划」；批准后按契约立即执行”。
   旧绝对句“不要等批准”“必须先批准”不再出现。
2. **沟通与静默**：契约 §2 要求每次工具调用前有一句可见说明；提示中不再出现“不必说明/无需说明”
   或允许静默的表述，`test_tool_call_communication_is_never_silent` 断言。
3. **档位 vs 质量**：旧 None 说“不启动工具链”、Minimal 说“不做额外验证”、Low 曾用“不委派”，
   等于鼓励牺牲质量。现在所有档位共享 `EFFORT_DISCIPLINE`：档位只调投入规模，任何档位都不得
   以速度为借口牺牲质量、不得跳过必要工具调用、不得跳过与结论直接相关的验证、不得把“没验证”
   说成“已验证”、不得删减需求或降低验收标准；工具链在所有档位都允许使用。
4. **委派全局策略 vs 低档不派**：`DELEGATION_POLICY` 增加“委派规模随档位缩放”，Low 及以下
   默认串行（不是禁止），Medium 可派只读信息代理，High/Max 主动拆分并行；不再出现绝对的
   “任何档位都不委派”。
5. **子代理 vs 契约委派章**：`CHILD_BEHAVIOR` 明确“你的角色没有 spawn_agent 权限，契约第 8 节
   的委派条款不适用于你的角色，其余契约照常生效”，与工具层权限一致，不构成矛盾。

## 3. 尺寸（`estimate_tokens`，空工作区）

测量条件：`build_system_prompt(Path("/tmp/sizeprobe"), model="deepseek-v4.1-flash", effort=...)`，
工作区无 `AGENTS.md`、无 Skills、无 MCP；字符数含身份/系统/语言/模型档位说明。

| 提示 | 字符（前） | 字符（后） | token（前） | token（后） | 行数（后） |
|---|---:|---:|---:|---:|---:|
| 主代理 Low | 3,016 | **15,473** | 1,529 | **3,876** | 247 |
| 主代理 Medium | 3,048 | **15,388** | 1,543 | **3,854** | 246 |
| 主代理 High | 3,050 | **15,557** | 1,547 | **3,897** | 247 |
| 主代理 Max | 3,068 | **15,545** | 1,556 | **3,894** | 247 |
| 子代理 | 2,668 | **13,294** | 1,331 | **3,332** | 224 |
| Ultra | 3,757 | **16,723** | 1,940 | **4,188** | 269 |

分项：完整契约 `AGENT_CONTRACT` 8,728 字符 / 2,186 token（191 行）；Ultra 原文
`ULTRA_MODE_TUNING` 1,998 字符 / 503 token；`EFFORT_TUNING` 与 `EFFORT_DISCIPLINE`
合计约 3.2k 字符 / 824 token。主代理 High 的 guidance 块 14,797 字符 / 3,703 token；
Ultra guidance 15,963 字符 / 3,994 token；子代理 guidance 12,785 字符 / 3,200 token。

代价：主代理系统提示约增加 **12.4k–12.5k 字符 / 约 2.3k token**，Ultra 约增加
13.0k 字符 / 2.2k token。
所有内容都是静态常量，不引入每请求变化，缓存前缀仍稳定。

## 4. 能力 A/B（真实后端）

- 环境：`cd backend && BUDIAN_PROVIDER=router python3 -m budian_harness --data-dir .runtime --host 127.0.0.1 --port 8798`，任务结束杀服务。
- 模型/努力：`deepseek-v4.1-flash`、`effort=low`；`python3 scripts/eval_suite.py --base http://127.0.0.1:8798 --model deepseek-v4.1-flash --effort low --out ...`。
- 两个任务：`fix_add`（修 `calc.py` 让测试通过）、`implement_parse`（实现 `parse_kv` 并自测）。

| 任务 | 改动前 verified | 改动前 prompt_tokens | 改动前轮数 | 改动前耗时 | 改动后 verified | 改动后 prompt_tokens | 改动后轮数 | 改动后耗时 |
|---|---|---:|---:|---:|---|---:|---:|---:|
| fix_add | ✅ | 25,760 | 4 | 22.3 s | ✅ | 32,999 | 5 | 28.4 s |
| implement_parse | ✅ | 33,860 | 5 | 37.0 s | ✅ | 40,909 | 6 | 29.2 s |
| 合计 | **2/2** | 59,620 | 9 | 59.3 s | **2/2** | 73,908 | 11 | 57.6 s |

轮数 = 该会话 `assistant.message` 事件数；prompt_tokens 为供应商返回的会话累计值
（可能含缓存计费口径）。改动后两个任务仍 2/2 verified；prompt token 增加 14,288（+24.0%），主要来自
完整契约的常驻注入；总耗时 57.6 s（略低于改动前），未观察到任务能力回退。
改动后共复测两次（另一次 fix_add 34,729 / implement_parse 35,907），两次都 2/2；
prompt token 随缓存命中与模型轮次有波动，以上为最终代码的最后一次运行。

## 5. 验证

```bash
cd backend
python3 -m pytest -q tests/test_prompt_guidance.py tests/test_prefix_cache.py \
  tests/test_system_prompt.py tests/test_goal_actions.py
# 67 passed
```

重点断言：

- `CONTRACT_REQUIRED_MARKERS`：13 块齐全，主代理 low/medium/high、子代理、Ultra、
  子代理+Ultra 六种提示逐条断言；七个档位（None/Minimal/Low/Medium/High/Xhigh/Max）亦逐条断言。
- `test_ultra_contract_is_complete_and_ultra_text_is_appended`：契约在前、Ultra 全文在后；
  `ULTRA_SHA256` 固定原文指纹，改写/漏行即失败。
- `test_repo_sections_do_not_repeat_contract`：旧 `## 工作原则`、`## 交付与汇报`、
  “定位根因，再修改”“子代理的结论不等于事实”不再残留；契约第 8 节复核句只出现一次。
- `test_approval_wording_is_unified`：常规不等批准 + 计划模式唯一例外成对出现；
  “不要等批准”“必须先批准”不存在；计划模式提醒声明优先于契约第 4 节。
- `test_each_tier_forbids_speed_over_quality` / `test_old_quality_sacrificing_wording_is_gone`：
  每档都有质量底线，旧反质量措辞消失。
- 运行时链路：`test_system_prompt_reaches_model_request_with_delegation_policy` 与
  `test_ultra_effort_request_carries_full_ultra_tuning_and_high_transport` 捕获真实
  `ChatRequest.messages[0]`，确认契约与 Ultra 原文确实进入模型请求。

## 6. 风险与限制

- 契约保留英文原文（产品契约的逐字来源），中文界面下为英文段；模型中英混排可理解，
  但人工审阅需对照英文条款。若后续要做中文逐条等价改写，必须同步更新 `CONTRACT_REQUIRED_MARKERS`，
  并保持“不得删减条款”的覆盖。
- 系统提示增加约 1k token；对百万上下文模型可忽略，对极小上下文模型需重新评估，
  必要时按档位裁剪仓库段（不能裁剪契约条款）。
- A/B 只覆盖 2 个低难度任务、单次运行，不能证明模型行为质量全面提升；它只证明改动后
  真实链路仍可完成任务，且契约确实进入请求。
- 委派是否真的发生仍取决于模型判断；提示给出触发场景与档位规模，但未做大规模后验统计。
- 子代理不注入档位调优是产品设计（避免与 parent 的规模参数冲突），其进度靠
  `update_plan`；若未来子代理也需要档位语义，应新增独立段而不是复用主代理 `EFFORT_TUNING`。

## 7. 1.0.5-1217 补充（2026-12-17）

- **语言口径**：系统提示、注入提醒、差异通知统一使用英文；仅语言本地化行根据用户语言输出中文或英文。提示结构与字母契约保持稳定，仍不引入每请求变化，前缀缓存不受影响。
- **三层记忆分离**：
  1. 用户指令（`directives.py`，模型用工具维护）在对话中持续存在；
  2. 经验记忆（`experience.py`，模型用 `update_experience` 维护，最多 12 条 / 1200 字符）记录可复用教训、已验证事实和重复失败模式，不写进度或任务状态；
  3. 压缩摘要（`summary_memory.py`）只在压缩时由模型重写，输入为旧摘要与受长度限制的新轨迹摘要，要求合并、去重、更新结论并保留有效 `[trace:<id>]`，禁止把用户指令和经验层复制进摘要。
- **摘要重写与回退**：模型调用失败或返回空时使用确定性摘要；当前活跃用户消息以 `active_user_event_id` 单独保留并原话重放。压缩后历史只重放压缩点之后的事件，避免旧工具结果和摘要叠加。
- **反馈与状态**：压缩进度只通过瞬态 `context.compacting` / `context.compaction_finished` 推送；成功后持久 `context.compacted` 生成对话流内的“已压缩上下文”小字标记（随对话滚动、重启回放保留），进行中显示“正在压缩上下文”。压缩成功不再使用 toast。
- **验证**：定向测试覆盖摘要重写、压缩回退、经验记忆、提示契约、压缩标记实时/回放/去重与资源版本契约；未跑全量回归。

## 8. 第三轮效率/质量收口（2026-12-21）

- **提示与记忆**：`update_directives` / `update_experience` 的描述继续强调保留用户小习惯/偏好、
  仅在用户明确撤回或覆盖时删除、不复述原话、不记进度/待办；`prompt_guidance.py` 强化
  “匹配仓库风格、修改前先读、完成后如实汇报验证”等通用质量要求。
- **压缩摘要**：确定性摘要在重建历史中只输出事件 trace、状态和必要元数据，不再倾倒
  用户/助手/工具原文；原文只留在事件库供 `read_history` 回读。模型重写读取
  “旧摘要 + 上次压缩点之后的新轨迹 delta”，而不是重复摄入整段历史；自动/手动/紧急/
  二次精炼路径使用相同边界。重写失败或抛错时用确定性合并保留旧摘要中的长期记忆。
- **模板保护**：摘要截断、合并和 fallback 都保留 `# Session handoff` 等 preamble 与
  固定五章节标题；已有 `Constraints and pitfalls` 在无撤回线索时被候选清空会拒绝改写。
- **提醒 append-only**：历史投影中的 `<context-reminder>` 只追加、不原地替换或删除旧提醒；
  状态变化产生新 reminder 时追加一条，最后一条为当前状态的权威版本（旧提醒留在已缓存
  前缀中，避免截断前缀缓存）。压缩/重建历史时才自然清理旧提醒；状态未变时不重复追加，
  rebuild 后 directives/experience 已冻结进 system 时，尾部 reminder 不再重复其全文。
- **固定工具成本**：43 工具 schema 实测 22,747 B / 5,272 估算 token（2026-12-21 口径；
  2026-12-22 当前 44 工具为 22,196 B / 5,185 估算 token，详见
  `docs/token-budget.md` 的 2026-12-22 当前实测节）；未启用 schema 渐进披露。
