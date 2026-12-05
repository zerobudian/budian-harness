# 系统提示设计（Harness × 模型行为调优）

> 版本：2026-12-05 · 实现：`backend/budian_harness/prompt_guidance.py` + `runtime.build_system_prompt()`
> 目标：系统提示除了工具约束、定义描述和状态描述之外，还要承载**行为策略**（怎么工作、何时主动组队、如何汇报）与 **Ultra 模式调优**；这部分决定「模型会不会主动用 Ultra-Agents-Team」。

## 1. 改造前的现状

旧提示只有：身份（主代理/子代理）、诚实要求、平台/语言/日期、Ultra 单句（"Ultra code mode 下尽可能用子代理…"）、`AGENTS.md`、Skills、子代理名册。

缺口：
- 没有「何时拆任务、何时派子代理、派发后主代理做什么」的策略，模型容易全部串行做。
- 没有权限选择、写范围不重叠、结论复核要求，团队容易互相覆盖或盲信结果。
- Ultra 只有一句口号，没有用户提供的完整调优文本。
- 没有「模型 × 思考档位」的语义（ultra 是 UI 档、传输仍是 max）。

## 2. 设计原则

1. **行为层与工具层分离**：提示只写"怎么工作/何时协作"，工具 schema 与参数留在工具描述里，避免重复和漂移。
2. **可执行、可验收**：每条规则都能对应到可观察行为（是否派子代理、是否复核、是否声明未验证）。
3. **短**：常驻层约 1.1k 字符（normal），Ultra 模式约 2.0k 字符（含逐字调优），不挤占任务上下文。
4. **Ultra 原文逐字**：用户提供的调优文本作为产品级 prompt 原样注入，测试断言关键句。
5. **子代理分支收窄**：子代理不注入组队策略、不允许再派子代理，只保留任务职责与向 parent 汇报。

## 3. 分层结构（`build_guidance()` 组装）

| 层 | 内容 | 生效范围 |
|---|---|---|
| L0 身份与诚实 | 主代理/子代理身份、不虚报工具执行、不伪造结果 | 全部 |
| L1 环境与状态 | 当前系统、语言、日期、`AGENTS.md`、Skills、子代理名册 | 全部（名册每次请求前刷新） |
| L2 工作原则 | 先取证后结论、小步可验证、只改必要部分、区分已计划/已执行/未验证、长任务落文件、压缩后按轨迹 ID 回读 | 全部 |
| L3 多智能体协作 | 主动派子代理的典型场景、8 并发上限、权限选择、写范围不重叠、非阻塞沟通、主代理复核、简单任务 solo | 仅主代理 |
| L4 交付与汇报 | 逐条核对、先结果后证据、未验证/失败如实写、不改验收口径 | 全部 |
| L5 模型×档位 | 当前模型、当前 effort、`ultra → 传输 max`、Ultra=最高投入而非新字段 | 全部 |
| L6 Ultra 调优全文 | 用户 2026-12-05 提供的 Ultra Mode 文本（主动多智能体/深度推理/主代理职责/质量控制/终止条件） | 主代理且 effort=ultra |
| L7 子代理职责 | 专注任务、向 parent 汇报、不自行 spawn、不重复主代理工作 | 仅子代理 |
| L8 动态注入 | 活跃子代理名册（每轮刷新）、计划模式后缀 | 运行时拼接 |

注入点：`runtime.py` 在每次模型请求前调用 `build_system_prompt(...)`，再拼接实时名册与计划模式后缀；`ChatRequest.messages[0]` 即系统提示。`effort == "ultra"` 触发 L6；子代理走 `parent_session_id` 分支。

## 4. 与 PRD / 用户裁定的对应

| 需求 | 来源 | 落点 |
|---|---|---|
| 注入当前系统/语言/日期、读取 `AGENTS.md` | PRD §3（P01/P03） | L1（原有，保留） |
| Ultra-Agents-Team：8 子代理、只读/完全权限、非阻塞消息、结束唤醒、主代理看子代理回复 | PRD §7（P04） | L3 + 名册 + `spawn_agent` 工具描述 |
| Ultra 模式调优（主动多智能体、深度推理、主代理职责、质量控制、终止条件） | 用户 2026-12-05 原文 | L6（逐字注入，仅 ultra） |
| Ultra 档位：滑块最顶、显示 Ultra、请求传 max | 用户 2026-12-05 | L5 + 前端 `is-ultra` |
| 问用户非阻塞、子代理提问唤醒 | PRD §15 / §7 | L3 + 工具描述 |
| 诚实与交付质量（不得以部分实现/未验证声明代替） | PRD §17 / 用户目标 | L2 + L4 |

## 5. 工具描述协同

`spawn_agent` 的描述从"启动子代理"扩展为"主动使用时机"：代码库探索、方案研究、独立模块实现、问题诊断、测试、代码审计、资料检索；并写明权限选择、写范围不重叠、派发后主代理继续推进。模型看到的是"何时用"，而不是只有参数。

## 6. 实现与验证证据

| 证据 | 内容 |
|---|---|
| `backend/budian_harness/prompt_guidance.py` | L0–L7 文本与 `build_guidance()`；Ultra 原文常量 `ULTRA_MODE_TUNING` |
| `backend/budian_harness/runtime.py` | `build_system_prompt(model/effort...)`、调用点传参、每轮名册刷新 |
| `backend/tests/test_prompt_guidance.py`（7 项，全过） | 默认提示含主动派发策略；Ultra 含逐字调优与 `实际传输值：max`；子代理不注入组队策略；运行时捕获模型请求，断言 system 内容真的进入 `ChatRequest` |
| `backend/tests/test_tool_loop.py::test_ultra_mode_maps_to_max_and_injects_prompt` | ultra 请求 `effort == "max"`，系统提示含 Ultra 调优关键段 |
| `backend/tests/test_mock_delegation.py`（2 项，全过） | 离线 mock 完整跑通：用户消息 → `spawn_agent` 工具调用 → 审批 → 子代理执行 → `agent.completed` → 主代理收到汇报 |
| 实测（HTTP，mock 模式） | 同一会话两次「演示子代理协作」：`agent.spawned=2`、`approval.requested=1`（allow_always 记住后不再问）、`agent.completed=2` |

尺寸：normal 主代理提示 1134 字符 / 37 行；Ultra 模式 1973 字符 / 70 行；子代理 893 字符。

## 7. 已知限制

- 未用真实供应商验证模型是否遵循（本环境无 Go/DeepSeek Key）；mock 只证明机制，不代表模型行为质量。
- 提示长度固定但未按模型上下文预算动态裁剪；极小上下文模型需再评估。
- 子代理并发上限由 runtime 强制（第 9 个 spawn 被拒），不依赖提示自觉。
- 「主动派发」是否触发取决于模型判断；提示给出触发场景，但未做后验统计（需要真实模型流量）。
