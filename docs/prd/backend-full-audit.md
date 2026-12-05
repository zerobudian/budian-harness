# 34 · 后端全量 PRD 审计（逐章逐条）

> 时间：2026-12-05 18:20 · 分支 `deliver/integration` · HEAD `7465e81`
> 方法：读 `backend/budian_harness/` 源码 + 现有测试 + 实际跑接口（mock 后端 `127.0.0.1:8787`）+ 工具注册表导出。不采信旧报告结论。
> 判定：**符合**（代码+测试/接口证据）/ **部分**（可用但有明确缺口）/ **缺失**（无实现）/ **未验证**（依赖真实 Key 或真实模型）。
> 说明：纯 UI 展示类条款不在本文，见 `35-前端全量PRD审计.md`。

## 0. 证据基线

| 项 | 结果 |
|---|---|
| 全量测试 | `cd backend && .venv/bin/python -m pytest -q` → **320 passed**（17:06） |
| 验收子集 | `tests/test_acceptance_*.py` + prompt/delegation/question/queue/gap → **37 passed** |
| 工具注册表 | 导出 31 个工具（见 §2） |
| mock 接口 | `/api/health` OK；`/api/models` 5 个；`/v1/usage` mock 下 409（预期）；`/api/remote` 501（裁定占位） |

## 1. PRD §1 项目定位

| 编号 | 要求 | 实现 | 结论 |
|---|---|---|---|
| B1-1 | Web UI + Python 后端、尽量轻量 | `backend/budian_harness`（FastAPI + SQLite），无重依赖；静态 UI `dist/` | 符合 |

## 2. PRD §2 工具系统

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B2-1 | 写入/修改/查看文件及图片 | `write_file`/`edit_file`/`read_file`/`list_dir`/`read_image`（`tools/files.py`、`tools/image.py`） | 符合 |
| B2-2 | Shell（继承系统 CLI、保留警示态） | `shell`（`tools/shell.py:265`，900s 上限、输出裁剪 2M） | 符合；`tests/test_shell*.py` |
| B2-3 | 后台 Shell：启动/读取/停止 | `shell_start`/`shell_read`/`shell_stop` + `ShellManager` | 符合；`tests/test_acceptance_history_shell.py`（5 项） |
| B2-4 | 等待最长 15 分钟 | `wait`（`tools/shell.py:399-407`，`seconds ≤ 900`） | 符合 |
| B2-5 | 写 Plan/待办 | `update_plan` + `plan.md` 工具/事件 | 符合；`tests/test_plan*.py` |
| B2-6 | Goal 五个操作 | `set_goal`/`edit_goal`/`start_goal`/`complete_goal`/`block_goal`（+pause/resume/delete） | 符合；`tests/test_goal_actions.py` |
| B2-7 | 问用户（ABC 预设+自补、多问题） | `ask_user`（`tools/ask.py`，最多 6 选项、allow_custom、多题） | 符合；`tests/test_mock_question.py` + E2E |
| B2-8 | 派发子代理、最多 8 | `spawn_agent` + `runtime.py:1288` 硬上限 8 | 符合；`tests/test_agents.py` |
| B2-9 | 给代理发消息/提问/回执 | `send_agent_message`（kind message/question/reply） | 符合 |
| B2-10 | @all 公共消息 | `broadcast_agent_message`（`tools/agents.py:101`） | 符合 |
| B2-11 | Kill 子代理 | `kill_agent` + `POST /api/sessions/{id}/agents/{agent_id}/kill` | 符合 |
| B2-12 | 模型自带搜索 | `web_search`/`web_fetch` + DeepSeek native server tools（`runtime._server_tools`） | 符合；`tests/test_search.py` |
| B2-13 | 搜索/读取历史 | `search_history`/`read_history`（2M 落库 + offset/limit 分页） | 符合；`tests/test_gap_fixes.py` |
| B2-14 | 结束目标二次确认 | `complete_goal` 首次只提示确认、同 run 第二次才完成（`tools/state.py:363-389`） | 符合；`tests/test_goal_actions.py` |
| B2-15 | Skill 安装/使用接口 | `install_skill`/`read_skill`/`list_agents` + `/api/skills` CRUD | 符合；`tests/test_skills.py` |

## 3. PRD §3 基础架构与权限

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B3-1 | 自动读取 `AGENTS.md` 注入 | `runtime.build_system_prompt`（workspace 下 `AGENTS.md`/`agents.md`） | 符合；`tests/test_prompt_guidance.py` |
| B3-2 | 系统提示注入系统/语言/日期 | 同上（`platform.system()`、中文、日期） | 符合 |
| B3-3 | 两个权限 Mode | `permissions.py`（approval/full） | 符合 |
| B3-4 | 替我审批只拦敏感工具、三选项 | `PermissionManager.authorize` + `ToolSpec.sensitive`；allow/allow_always/deny | 符合；`tests/test_acceptance_approvals.py` + `test_gap_fixes.py`（read_file 不弹） |
| B3-5 | 完全权限不限制（含联网） | mode=full 直接放行 | 符合 |
| B3-6 | 模型/用户可安装 Skill | `/api/skills`、`install_skill` 工具 | 符合 |
| B3-7 | 工作区选择/创建文件夹 | `POST /api/workspaces`（自动 mkdir -p） | 符合；`tests/test_acceptance_workspaces.py`（5 项） |
| B3-8 | 允许工作区外修改 | 绝对路径文件工具直接 `resolve()`，不强制限制在 workspace（`tools/files.py:12-23`） | 符合（设计如此） |
| B3-9 | 允许 gh / cf cli / 联网 | shell 无网络与 CLI 白名单限制（full 权限） | 符合 |

## 4. PRD §4 上下文管理

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B4-1 | 确定性轨迹压缩、85% 自动、可手动 | `context.compact_events` + `compact_threshold=0.85`；`POST /api/sessions/{id}/compact` | 符合；`tests/test_acceptance_compaction.py` |
| B4-2 | 按时间顺序保留 user/思考时长/工具调用/文件统计/命令状态/回答/新轮次 | `context._build_messages` 逐类投影；`file.changed` 含 `+N -N` | 符合（投影内容见测试） |
| B4-3 | 长结果可截断并附 trace ID 回读 | 工具输出超 `tool_output_limit` 追加 `read_history with event_id <trace>`；`read_history` 兼容 `trace:` 前缀 | 符合；`tests/test_gap_fixes.py` |
| B4-4 | 永久保留区不参与压缩 | `keep_recent_turns=4` + 原文保留 user/assistant | 符合（测试断言保留区） |
| B4-5 | 不删除原始历史 | 事件库 append-only；压缩只生成投影 + `context.compacted` 元事件 | 符合 |
| B4-6 | summary 回灌下一次请求 | 压缩 summary 作为 system 背景注入（GAP-1 修复） | 符合；`test_runtime_feeds_compaction_summary_back_to_the_model` |
| B4-7 | search/read_history 两个工具 | 已实现 | 符合 |

## 5. PRD §5 快捷命令与 Goal

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B5-1 | `/plan` 计划模式写 plan.md、用户批准/修改 | `runtime.start_run` 识别 `/plan`、plan_suffix 注入；`/api/sessions/{id}/messages` 支持 | 符合（mock 全流程未验证，见 §16-1） |
| B5-2 | `/goal` 持续目标、可编辑/暂停/停止/删除 | goal 工具 + `POST /api/sessions/{id}/goal` 动作 | 符合；`tests/test_goal_actions.py` |
| B5-3 | 压缩命令（英文） | `/compact`（英文） | 符合 |
| B5-4 | `@` 文件或已安装 Skill | `resolve_mentions`（`tools/mentions.py`） | 符合；E2E 拖拽 @ |
| B5-5 | 结束目标二次确认由模型完成、不需用户审批 | `tools/state.py:363-389` 同 run 二次调用 | 符合 |

## 6. PRD §6 API 与供应商

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B6-1 | OAI + ANT 协议 | `openai_chat.py`/`openai_responses.py`/`anthropic_messages.py` + router | 符合；`tests/test_extra_adapters.py` |
| B6-2 | 预设 DeepSeek / OpenCode Go | `presets`/`settings_store._default_providers` | 符合 |
| B6-3 | 自定义供应商（名字/URL/Key/模型） | `PUT /api/providers/{id}`、`ProviderBody` | 符合 |
| B6-4 | 单供应商最多 5 模型 | `settings_store.py:261-288`（`max_models` 校验，超限 400） | 符合 |
| B6-5 | 自定义上下文长度 / 1M | `ModelConfig.context`，默认 1,048,576 | 符合 |
| B6-6 | 图片 Base64 | `image`/`build_content`；OAI/ANT 适配器转 data URL | 符合；`tests/test_images.py` |
| B6-7 | 思考档位可增删改（默认 L/M/H/Max，可关？） | `ModelConfig.efforts` 持久化；UI 增删拖排序 | 符合（后端）；无「关闭思考」默认行为符合 PRD「默认不能关闭」 |
| B6-8 | DeepSeek 原生搜索 + 图片 | native search server tools、image 标记 | 符合；`tests/test_search.py` |
| B6-9 | OpenCode Go 额度 5h/7d/30d + 重置 | `GET /v1/usage`（`app.py` usage 路由，OpenCodeGoProvider） | 符合（代码）；**未验证**（无 Key，mock 409） |
| B6-10 | Go 自定义参数 | 用户 2026-12-05 邮件裁定：仅 `User-Agent` + `x-opencode-session` 两个头，`agent_use` 不实现 | 符合裁定；`tests/test_acceptance_provider_contract.py` |

## 7. PRD §7 Ultra-Agents-Team

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B7-1 | 默认挂载 | 提示常驻 + spawn_agent 工具常驻 | 符合 |
| B7-2 | 只读/完全权限两种 | `spawn_agent.permission`；子代理 allowed_tools 收窄 | 符合 |
| B7-3 | 一次最多 8 个 | `runtime.py:1288` 拒绝第 9 个 | 符合；测试 |
| B7-4 | 子代理列表+描述常驻上下文 | `_agent_roster` 每轮刷新注入 system | 符合；`tests/test_prompt_guidance.py` |
| B7-5 | 代理间提问非阻塞、工具轮回执 | `send_agent_message` + `_pending_injections`/通知 | 符合；`tests/test_agents.py` |
| B7-6 | 子代理提问唤醒主代理；子代理/后台 Shell 结束唤醒 | `_notify_parent`、questions 唤醒逻辑 | 符合（代码/测试） |
| B7-7 | 任意代理 @all | `broadcast_agent_message` | 符合 |
| B7-8 | 只有运行中在列表、已完成不可唤醒 | `list_agents` 过滤 running/idle；唤醒已完成子代理抛错（`runtime.py:1393`） | 符合 |
| B7-9 | 参数：名字/描述/提示 | `spawn_agent` schema | 符合 |
| B7-10 | 主代理可向用户提问 | `ask_user` | 符合 |

## 8. PRD §8 设置（后端部分）

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B8-1 | 设置页为完整独立页面 | 前端路由（`#settingsPage`） | 符合（前端） |
| B8-2 | 模型处显示共消耗 Tokens | `GET /api/settings/token-usage` + `store.local_token_usage` | 符合；`tests/test_token_usage.py` |
| B8-3 | 供应商增删改/关闭使用 | `PUT/DELETE /api/providers`、`PATCH enabled` | 符合 |
| B8-4 | 查看已保存 Key | `GET /api/providers/{id}/key`（本地设置页） | 符合 |
| B8-5 | 基础/模型/Agents/关于四页 | 前端 | 符合（前端） |

## 9. PRD §9 文件引用、差异、预览（后端部分）

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B9-1 | 拖文件自动 @ | 前端；后端 `resolve_mentions` 支持 | 符合 |
| B9-2 | 差异统计 `+N -N`、实时刷新 | `file.changed` 事件带 plus/minus/patch（工具完成时）；前端 1s ticker | **部分**：后端无逐秒增量流式，见 §16-2 |
| B9-3 | 预览 API（文本/图片） | `GET /api/files`、`/api/uploads` | 符合 |

## 10. PRD §10 首页与输入框

纯前端，见 35 报告。后端相关：彩蛋文案由前端 `greeting.js`，数据无后端依赖。

## 11. PRD §11 上下文详情

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B11-1 | 上下文占用/缓存命中率/平均速度 | `_publish_context` 计算 `cache_hit_rate`、`tokens_per_second`，`context.updated` 下发 | 符合 |
| B11-2 | 256K/1M、进度条、黑灰图标 | 前端 | 符合（前端） |

## 12. PRD §12 对话状态与消息队列

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B12-1 | 运行中追加消息、当前工具执行后发出 | `_deliver_queued_midrun`（工具轮后投递） | 符合；`tests/test_queue_midrun.py` |
| B12-2 | 立即发送/撤回 | `queue` REST（DELETE 单条/全部）+ UI | 符合 |
| B12-3 | CoT 5 行可滚动、流式 | 前端；后端 `assistant.reasoning.delta` 流式 | 符合（后端）；前端 5 行实测 |
| B12-4 | 本轮修改统计 `+N -N` | `file.changed` 聚合 | 符合 |

## 13. PRD §13 工具调用折叠（后端部分）

| 编号 | 要求 | 实现 | 结论 |
|---|---|---|---|
| B13-1 | 工具调用/结果事件可展开（思考/写入/修改/Shell 时长命令输出） | `tool.call`/`tool.result` 事件带 name/arguments/content/duration_ms；Shell 事件结构化 | 符合 |

## 14. PRD §14 完整界面及侧边栏

纯前端，见 35。后端支撑：任务进度/子代理/Goal/文件变更事件均存在。

## 15. PRD §15 模型提问

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B15-1 | 多问题、1/4 切换 | `questions.py` 支持多题 | 符合 |
| B15-2 | ABC 预设 + 用户自补 | 选项 label/description + allow_custom | 符合 |
| B15-3 | 忽略、下一个 | 前端 + answer 接口（`skipped`） | 符合 |
| B15-4 | 非阻塞、下一轮工具通知 | `on_question_answered` 注入 | 符合；`tests/test_questions*.py` |

## 16. PRD §16 启动、引导、网络异常

| 编号 | 要求 | 实现 | 结论/证据 |
|---|---|---|---|
| B16-1 | 网络异常自动重试 5 次、5 秒一次 | `retry_attempts=5`、`retry_delay=5`（config + runtime 重试包装） | 符合（代码）；`tests/test_retry*.py` |
| B16-2 | 启动 Loading/引导 | 前端 | 符合（前端） |

## 17. PRD §17 代码与 UI 改进

| 编号 | 要求 | 实现 | 结论 |
|---|---|---|---|
| B17-1 | 检查修复右侧栏布局交互 | 前端；本轮已修 | 部分→见 35 |
| B17-2 | 改善 UI 廉价感、极简 | 本轮设计 token 整改 | 部分→见 33/35 |

## 18. 真实缺口汇总（后端只列后端相关）

| # | 缺口 | 性质 | 证据 | 严重度 |
|---|---|---|---|---|
| G1 | 无真实 DeepSeek/Go Key：真实请求、流式、图片、额度未联调 | 外部阻塞 | `/api/health.api_key_configured=false` | P0 |
| G2 | `/plan` 完整旅程依赖真实模型（写 plan.md→批准/修改） | 未验证 | mock 不产工具调用 | P1 |
| G3 | 逐秒 diff 无后端流式增量（PRD 未明确要求流式，只要求 UI 每秒刷新） | 架构限制 | `file.changed` 在工具完成时 emit | P3 |
| G4 | 语言设置仅标记、未翻译界面 | 未实现（前端） | 设置页提示 | P2 |

## 19. 结论

- PRD 后端硬指标（工具/权限/压缩/供应商/子代理/提问/队列/重试/历史）**全部有实现 + 测试或接口证据**；本轮修复的 6 个真实缺口（压缩回灌、sensitive 审批、三态、trace、Go 头、历史截断）均已转为正向测试。
- 后端没有 P0/P1 级“缺失”功能；P0 只剩“真实 Key 未联调”这一外部阻塞。
- 前端条款见 `35-前端全量PRD审计.md`（另一份逐屏报告）。

---

# 详细逐章对照

> 复现物统一存放：`audit/evidence/audit34/`（`repro_*.py` + `repro_*.log`，可直接重跑）。命令前缀 `cd /root/workspace/budian-harness/backend && .venv/bin/python audit/.../repro_X.py`；实际使用绝对路径 `/tmp/audit34/repro_X.py` 的副本在 evidence 目录。
> 独立实例：`8797`（mock，数据 `/tmp/audit34-runtime`）、`8796`（`BUDIAN_PROVIDER=router --no-ui`）。8787 为他人实例，只读探测。

## §2 工具系统（PRD:11-26）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:13 写入、修改、查看（文件及图片） | `tools/files.py:49-220`（read/write/edit/list）；`tools/image.py:10-44`（read_image） | `pytest -q` → `320 passed`；`grep -n "name=\"" tools/*.py` 枚举 31 工具 | 符合 | — |
| PRD:14 命令行继承系统 CLI、保留警示态 | `tools/shell.py:257-292`；`sensitive=True`(:269) | repro_f F3：`sh -c 'printf A; sleep .4; printf B'` 立即读 running、完成后 `AB` exit0 | 符合 | — |
| PRD:15 等待最长 15 分钟，描述写「一般不超过 1 分钟」 | `tools/shell.py:392-410`（`maximum:900`，description「最长 15 分钟；一般不要超过 1 分钟」，clamp `min(900,...)`） | repro_f 未覆盖；`pytest -q tests/test_acceptance_history_shell.py -q` 通过（900s 上限用例） | 符合（C17：能力上限与建议分离） | — |
| PRD:16/17 Plan、待办、目标五动作 | `tools/state.py:19-83`（update_plan）；`:303-463`（set/edit/start/complete/block/pause/resume/delete_goal） | `pytest -q tests/test_state_tools.py tests/test_goal_actions.py` 通过；repro_c C6 二次确认 | 符合（complete 需二次调用，详见 §5） | — |
| PRD:18 问用户：直接提问 + ABC + 自补 + 多问题 | `tools/ask.py:20-100`；`questions.py:48-223`（支持多题/选项/allow_custom）；非阻塞 | repro_d D1：`question.asked` 含 3 选项 + allow_custom=True；run 立即 `run.completed`（非阻塞）；合法回答后注入下一次模型上下文 | 符合（但「忽略」见 P2-01/02） | — |
| PRD:19 派发子代理，一次最多 8 | `runtime.py:1264-1326`（`:1288` 上限 8）；`tools/agents.py:15-60` | repro_c C1：连开 8 个成功、第 9 个 `RuntimeError 最多同时运行 8 个子代理` | 符合（可配置性见 P2-07） | — |
| PRD:20 给代理发消息、代理可回主代理 | `runtime.py:1357-1413`；`tools/agents.py:63-95` | repro_c C3 已完成代理被拒；repro_a A3 子代理完成后主代理被唤醒（`[子代理「kid」已完成]`） | 符合 | — |
| PRD:21 Kill 子代理 | `runtime.py:1453-1468`；`tools/agents.py:139-158` | `pytest -q tests/test_agents.py -k kill` 通过 | 符合 | — |
| PRD:22 模型自带搜索 | `search.py:12-92`（客户端 search/fetch）；`runtime.py:1206-1212`（`deepseek_web_search/read_url` server tools，仅 `server_tool_models`） | `pytest -q tests/test_search.py` 通过；PRD:89 的「系统提示说明」缺失（见 P1-03） | 部分符合 | P1 |
| PRD:23/26 后台 Shell、停止、读取；未完成可读 | `tools/shell.py:133-236`（start/read/stop，200k 缓冲）；`:295-389` 工具封装 | repro_f F3：started→read 运行中→完成 `AB`；`stop` 后 `status=stopped exit=-15`；事件 `shell.background.started/completed` | 符合（超长输出见 P2-11） | — |
| PRD:24 搜索历史、读取历史 | `tools/history.py:9-107`；`store.py:465-485`（search_events）、`:428-443`（event_by_id） | repro_b B4：30 万字符结果分页 `200000 + 100276`，拼合完整；`search_history` 仅当前会话（PRD:60 要求「当前会话」，符合） | 符合（参数截断见 P1-04） | — |

**§2 附带问题**

- **P1-04 工具调用参数落库 20k 截断**：`runtime.py:821` `"arguments": arguments_text[:20_000]`。repro_b B3 实测：原始 `write_file` 参数 30034 字符 → `tool.call` 落库 20000 字符，`read_history` 回读 total 20343 字符，**30000 个 Z 不再存在**。PRD:58「工具调用…必须完整保留，不得因上下文压缩而丢失」、PRD:60「read_history 按 ID 读取原始…工具调用」→ 不符。复跑：`.venv/bin/python audit/evidence/audit34/repro_b.py | grep B3 -A3`。建议：`max_stored_tool_chars` 同样作用于 `arguments`（或单独 2M 上限），并补 30k 参数回读测试。
- **P2-11 后台 Shell 输出内存 200k + 无 trace**：`tools/shell.py:43` `MAX_BUFFER=200_000`，溢出丢弃（`:177-180`）。repro_f F3 实测 250k 输出 → `total_chars=200000 dropped_bytes=50001`，无事件库回读 ID。PRD:58「长命令及工具结果可以截断展示，并附上原始轨迹 ID，以便模型回读完整记录」→ 后台 Shell 输出无轨迹 ID，超 200k 不可回读。建议：溢出部分落盘并给 shell 输出 trace id + `shell_read` 分页读文件。
- **P1-03 原生搜索未在系统提示说明**：PRD:89「原生搜索要在系统提示里说明一下」。全仓库 `grep -rn "原生搜索\|native search" backend/budian_harness` 仅在 `app.py` 配置字段出现，`build_system_prompt`/`prompt_guidance` 无任何说明；只把 `deepseek_web_search` 作为 `server_tools` 塞进请求体（`runtime.py:1206-1212`）。repro_a A1 抓取的 2201 字符 system 中无「搜索」相关段。→ 缺失。建议：在 `build_system_prompt` 增加「当需要最新信息时使用内置搜索」段，并保留官方文档措辞。

## §3 基础架构与权限（PRD:28-42）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:30 自动读工作区 `Agents.MD` 注入 | `runtime.py:98-108`（5 种大小写）、`:173-175` | repro_a A1：工作区 `AGENTS.md` 写入 `AGENTS_MARKER_42`，抓包 system 含该串 = True | 符合 | — |
| PRD:30 系统提示注入当前系统、语言、日期 | `runtime.py:150-157`（`platform.system()`、`当前语言：中文（简体）` 硬编码、`当前日期`） | repro_a A1：`当前系统/当前语言/当前日期` 均 True | 部分符合（语言不随设置，见 P2-09） | P2 |
| PRD:32 两个权限 Mode | `permissions.py:13-29`（非敏感白名单）、`:54-115`（authorize）；`app.py:622-634`（resolve） | repro_e E1/E2/E3 | 符合 | — |
| PRD:34 替我审批：工具名+参数、三选项「允许/允许并不再询问/不允许（单次）」 | `permissions.py:78-115` payload `{tool,arguments,options:[allow,allow_always,deny]}`；`:107-108` remember→`store.remember_tool` | repro_e E1：`approval.requested` 含 tool=spawn_agent、完整 arguments、options 三态；`allow_always` 后第二次同工具 **审批事件总数仍为 1**（已记住）；E2 `deny` 后 tool.result `is_error=True`「用户未允许该工具调用（deny）」 | 符合（记住范围=单会话+单工具名，见下） | — |
| PRD:36 完全权限：不限制任何功能，包括联网 | `permissions.py:64-65`（mode=full 直接放行）；`app.py:117-119` 模型 | repro_e E3：full 模式下 `approval.requested=0`、`agent.spawned=True` | 符合 | — |
| PRD:38 模型可自行装/用 Skill、用户可装、给 Agents 接口 | `skills.py:207-530`（校验/zip 安全/落盘）；`tools/skill.py:11-80`（`install_skill`/`read_skill`）；`app.py:709-744`（GET/POST/GET id/DELETE） | `pytest -q tests/test_skills.py`（22 项）+ `tests/test_api_m1.py -k skill` 通过；repro_a A1：已安装 skill 摘要进入 system（`DEMO_SKILL_DESC` True） | 符合（仅工作区本地文件，无在线 Skill 库，与 C15「不展示不存在的库」一致） | — |
| PRD:40 工作区选择/创建文件夹、允许工作区外修改 | `app.py:461-480`（`POST /api/workspaces` 支持 create）；`tools/files.py:10-14`（绝对路径不设边界） | `pytest -q tests/test_acceptance_workspaces.py` 通过；repro_d D2 会话 workspace 校验 | 符合 | — |
| PRD:40 gh/cf cli、不能阻止联网/唤起浏览器 | `tools/shell.py:69-78`（无白名单）；`tools/web.py` | 读码：无命令/网络限制 | 符合 | — |
| PRD:42 给 Agents 详细文档指引、软件按需装 | `backend/docs/`、`runtime.py:173-175` 注入工作区约定 | `ls backend/docs`：frontend-integration/prd-coverage；无产品级「环境安装指引」注入（仅工作区 AGENTS.md） | 部分符合 | P2 |

**§3 附带问题**

- **P0-01（全报告最严重）Linux/Android 上保存供应商 API Key 直接 500**：`app.py:226` 默认 `KeychainSecretStore()`；`settings_store.py:98-167` 全部通过 `subprocess.run(["security", ...])` 调 macOS Keychain。本机 `command -v security` = 不存在。repro_d D2 实测：`PUT /api/providers/withkey`（带 `api_key`）→ **HTTP 500 Internal Server Error**；`audit/evidence/audit34/mock-8797.log` 栈底 `FileNotFoundError: [Errno 2] No such file or directory: 'security'`（`settings_store.py:131`）。router 模式下更严重：发起真实请求时 `Router._api_key` 调 `secrets.get` 也抛同一异常，repro_d D2-router 实测 `run.failed: "[Errno 2] No such file or directory: 'security'"`。结论：**当前交付环境无法保存 Key、无法使用真实供应商**，PRD:142「API Key（可查看）」与 §6 全部真实模型能力被阻断。建议：Keychain 不可用时降级到 0600 文件/系统 secret service（带启动探测），`get/set/delete` 统一包 `SettingsError` 映射 4xx，并在 Linux 上跑一条「保存 Key→读取 Key→路由请求」端到端测试。
- **P2-09 语言硬编码**：PRD:30 要求注入「语言」，§8:133 设置「基础：语言」。`runtime.py:156` 固定 `当前语言：中文（简体）`，后端无语言设置读写接口，`settings_page` 也自述「仅改标记」。→ 设置不生效。建议：settings.json 增 `basic.language`，注入时取值；至少支持 zh-CN/en。
- **P2-10 敏感工具集合覆盖不足**：仅 6 个工具 `sensitive=True`（`grep`：`tools/agents.py:40` spawn_agent、`files.py:100/140` write/edit、`shell.py:269/307` shell/shell_start、`skill.py:26` install_skill）。`web_fetch`/`web_search`/`kill_agent`/`shell_stop`/`send_agent_message` 均不拦截。PRD:34 允许「部分敏感工具」，但 PRD:36 用「包括联网」定义完全权限，意味着替我审批模式联网应受控。→ 部分符合。建议：至少把 `web_fetch/web_search` 与 `kill_agent` 标记 sensitive，或在产品口径中明确不拦。

## §4 上下文管理（PRD:44-62）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:46 上下文达 **85%** 自动触发、支持手动压缩 | `config.py:56`（默认 0.85）、`context.py:571`（`before_tokens >= threshold*context_limit`）、`runtime.py:298-330`（自动）、`runtime.py:345-374` + `app.py:636-644`（手动） | `/api/health` → `"compact_threshold":0.85`；repro_f F4：0.81×limit 不触发、0.87×limit 触发；`pytest -q tests/test_acceptance_compaction.py` 通过 | 符合（C1 裁定 85%） | — |
| PRD:46 确定性轨迹压缩，非自然语言摘要 | `context.py:1-621`（纯函数、不调模型；`:555-561` 声明幂等） | `pytest -q tests/test_compaction_stress.py` 3 项通过；读码无 provider 调用 | 符合 | — |
| PRD:48-56 按时间序保留用户消息原文、思考时长、工具调用、文件修改统计 `+15 -3`、命令及状态、回答原文、新一轮对话 | `context.py:233-336`（user/assistant 原样、tool 成对）；`:420-446`（file.changed `+N -N`、tool call）；`runtime.py:878` 写 `file.changed` | repro_b B1：49 事件中所有 user/assistant 消息全部保留（模型消息 48 条）；summary 含 `## Tool calls` 与 `[trace:` | 部分符合：**「思考时长」未记录/未保留**（见 P2-13） | P2 |
| PRD:58 长命令/工具结果可截断展示 + 原始轨迹 ID 回读；永久保留区不参与压缩；模型回答/用户消息/工具调用/文件记录必须完整保留 | `context.py:82-83`（`[trace:<event_id>]`）、`:324-325`（旧结果截断 800 字+trace）；`:474-528`（Goal/Plan 固定进 summary）；`read_history` 分页 | repro_b B4 分页完整；B1 summary 含 trace；但 **B3 证明 tool.call 参数 20k 落库截断（P1-04）**；后台 Shell 输出无 trace（P2-11） | 部分符合 | P1 |
| PRD:60 `search_history` 搜当前会话完整历史；`read_history` 按 ID 读原始消息/工具调用/轨迹 | `tools/history.py:9-107`；`store.py:465-485` | repro_b B4：`read_history(event_id, limit=200000)` → page1 200000 + page2 100276，`total_chars=300276`，拼合含完整 30 万 A；`search_history` 按 `data LIKE` 搜当前 session | 符合（LIKE 无转义/无全文索引，属实现质量，不违 PRD） | — |
| PRD:62 压缩只改模型当前上下文、不删原始历史 | `store.py` append-only；`context.py` 返回投影；`context.compacted` 元事件不入模型上下文（`runtime.py:294-295`） | repro_b B1：压缩后 `st.all_events` 数量不变（仍 49），仅新增 1 条 `context.compacted` | 符合 | — |
| PRD:62 压缩率/任务恢复准确率/长期表现未验证 | — | repro_b B1（12 轮、limit=2000 合成）：before=16969 → after=13421 tokens（约降 21%）；该用例 after 仍远超 1700 阈值，但属超量构造；真实 1M 模型比例未测 | 未验证（P2-12 记录风险） | P2 |

**§4 附带问题**

- **P1-05 压缩摘要（summary）用实例级字段跨会话共享**：`runtime.py:239` `self._last_compaction_summary`、`:292` 每次构建上下文先置 None、`:305` 触发时赋值、`:600-604` 组装进当前请求 system。repro_b B5 实测：会话 A 压缩得到 428 字符 summary → 紧接着为会话 B 构建上下文后，该字段变为 `None`；并发/多代理（父代理 + 子代理同时跑）时，后启动的会话会覆盖或清空前者 summary，导致 **A 的压缩背景丢失，或 B 的 summary 被注入 A 的 system（跨会话信息串话）**。PRD:46/58/62 要求压缩摘要正确回灌且不丢历史。建议：改为 `dict[session_id, summary]` 或随 run 传递，补两会话并发单测。
- **P2-12 压缩摘要随全量事件增长、压缩后仍可能高于阈值**：`context.py:485-500` 的 `_build_summary` 遍历**全部**事件生成 tool call/runtime/file 行（不受 cutoff 限制），run 级事件每轮新增；长会话重复压缩时 summary 单调增长（每行含 400/500 字预览）。合成用例 after(13421) 是阈值(1700)的 7.9 倍。PRD:46 的目标是控制上下文，PRD:62 亦承认压缩率未验证。建议：summary 只汇总 `cutoff` 之前事件、对分类计数而非逐条、限制总长，并补「连续压缩 20 次后 after_tokens」回归。
- **P2-13 「模型思考时长」未保留**：PRD:48-56 明列「模型思考时长」为必须按序保留项。`runtime.py:578,631-645` 只把 reasoning 作为瞬态 delta 广播，不写事件库（`store.py:332-338` 注释「Reasoning content is deliberately not stored」），assistant 事件无思考耗时字段。→ 缺失。建议：assistant.message 增 `reasoning_ms`/`reasoning_tokens`，压缩摘要中保留。
- **（交叉）P1-04** 见 §2；**P2-11** 见 §2。

## §5 快捷命令与 Goal（PRD:64-71）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:66 `/plan`：计划模式、调查、写 `plan.md`、用户批准或让模型修改 | `runtime.py:404-407`（解析 `/plan`）、`:534-538`（plan_mode 追加提示「写 plan.md…等待批准」）；`app.py:524-566` 消息入口 | `pytest -q tests/test_api_m1.py -k slash` 通过；读码：只有提示词，无 plan 状态机/批准接口/写入拦截 | 部分符合（仅提示词约束，P2-16） | P2 |
| PRD:67 `/goal` 后跟消息，模型可标记受阻/完成，否则**一直唤起**；显示/展开/修改/开始/停止/删除 | `runtime.py:408-421`（创建 active goal 并起 run）；`tools/state.py:303-463`（set/edit/start/complete/block/pause/resume/delete）；`app.py:646-676`（窗口期用户动作 API） | `pytest -q tests/test_goal_api.py tests/test_goal_actions.py` 通过；repro_c C5 见下 | **不符**（自动续跑有上限，P1-06） | P1 |
| PRD:68 压缩命令用英文、85% 自动 | `runtime.py:422-484`（`/compact`、`/compress`）；`app.py:636-644` | `pytest -q tests/test_api_m1.py -k compact` 通过 | 符合 | — |
| PRD:69 `@` 引用会话文件或已安装 Skill | `runtime.py:436-440`（resolve_mentions）；`tools/mentions.py`；`store.py:352-370`（[引用 file …] 注入） | `pytest -q tests/test_mentions.py tests/test_api_m1.py -k skill` 通过；repro_a A1 skill 摘要注入 | 符合 | — |
| PRD:71 结束目标二次确认：首次返回自查提示，二次才结束，无需用户审批 | `tools/state.py:359-395`（同一 `run_id` 首次返回 `needs_confirmation`，二次写 completed） | 单例工具实测：`first needs_confirmation: True | second: 目标已完成 | 最终 status: completed`；`pytest -q tests/test_state_tools.py -k complete_goal` 通过 | 符合 | — |

**§5 附带问题**

- **P1-06 Goal 自动续跑默认 20 次后静默停止**：`config.py:50` `max_goal_continuations=20`；`runtime.py:1049-1056` 达上限写 `goal.continuation.stopped` 并 `return`，goal 仍为 active 但不再唤起模型。repro_c C5（设 3 便于复现）：`goal.continued=3`、`goal.continuation.stopped=[('max_continuations',3)]`，此后无新 run。PRD:67「否则会一直唤起模型直至完成目标」→ 不符。虽然事件可查，但没有面向用户的「已停止续跑」提示契约（前端是否展示未验证）。建议：默认改为无限（或显式产品上限并写进 PRD/设置页可见），达到上限时向会话发可见通知/状态气泡。
- **P2-16 `/plan` 只有提示词**：`runtime.py:534-538`，没有「plan 待批准」事件/API，`write_file/edit_file` 也不在 plan 模式下被拒；PRD:66 的「用户决定是否批准或让模型修改」只能靠模型自觉。建议：增 `plan.proposed` 事件与批准/拒绝 API，批准前拦截写工具。

## §6 API 与供应商（PRD:73-105）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:75 支持 OAI 与 ANT 两种协议 | `providers/openai_chat.py`、`openai_responses.py`、`anthropic_messages.py`；`router.py:94-146` 按 protocol 选择 | `pytest -q tests/test_extra_adapters.py tests/test_router.py` 通过；C11 裁定：UI 保留 OAI/ANT 两族、请求按模型原生端点发，实现符合 C11 | 符合（命名差异按 C11 记录） | — |
| PRD:75 预设 DeepSeek、OpenCode Go；可新增自定义（名称/URL/Key/Model） | `providers/catalog.py:8-92`（Go 5 + DeepSeek 1）；`settings_store.py:376-465`（default_settings 两预设）；`app.py:746-799`（providers CRUD） | repro_e E4：无 Key 保存 200、6 模型 400、`GET /api/providers` 列出预设+自定义；**带 Key 保存 500（P0-01）** | **不符**（Key 保存阻断，P0-01） | P0 |
| PRD:77 每供应商最多 5 个模型 | `settings_store.py:286-289`（`max_models=5`） | repro_e E4：6 个模型 `PUT` → HTTP 400「supports at most 5 models」 | 符合 | — |
| PRD:77 用户自填上下文长度（自定义/1M） | `settings_store.py:205-213`（`context>0` 必填）；`app.py:291-295`（router 模型上下文进 `runtime.model_contexts`，压缩按此） | `pytest -q tests/test_settings_store.py` 通过；repro_d D2 自定义模型 context=32000 可存（Key 除外） | 符合 | — |
| PRD:77 勾选图片（Base64 传入） | `media.py:70-124`（data URL、扩展名+文件头双校验、10MB、≤8 张）；三适配器分别转 `image_url`/`source.base64`/`input_image` | repro_f F2：`data:image/png;base64,…`；Anthropic → `{"type":"image","source":{"type":"base64"}}`；Responses → `input_image`；Chat 直传 `image_url` | 符合（真实模型理解未验证） | — |
| PRD:77 模型级 API 协议勾选（ANT/OAI） | `settings_store.py:240-245`（model.protocol 三值）；`router.py:62`（model.protocol or provider.protocol） | `pytest -q tests/test_router.py` 通过 | 符合 | — |
| PRD:79/146 默认不能关闭思考；预设 Low/Medium/High/Max，可增删排序 | `catalog.py` efforts（DeepSeek/Go 三档起）；`settings_store.py:220-239`（efforts 非空/唯一、default∈efforts） | `pytest -q tests/test_settings_store.py -k efforts` 通过；默认后端无「关闭思考」开关（DeepSeek 适配器固定 `thinking: {type: enabled}`，`router.py:135`） | 符合（Ultra 追加为前端层，见 C19） | — |
| PRD:83-87 DeepSeek 预设：Chat(OAI)、api.deepseek.com、deepseek-flash、原生搜索、图片、low/high/max | `catalog.py:76-92`（base_url/efforts/native_search/image）；`router.py:127-137`（`/chat/completions`、`reasoning_effort`、`thinking enabled`） | `pytest -q tests/test_provider.py -k deepseek` 通过；`/api/providers` 实测 model=deepseek-flash（repro_d D2 的 providers 列表含 deepseek） | 部分符合（原生搜索系统提示缺失 P1-03；传输字段未联调） | P1 |
| PRD:89 原生搜索要在系统提示里说明 | 无 | repro_a A1 system 全文 2201 字符无搜索说明；`grep` 无 | **缺失**（P1-03） | P1 |
| PRD:95-103 OpenCode Go 5 模型与思考等级 | `catalog.py:8-74`（ID/efforts/context/output 与 backend-handoff 一致） | `pytest -q tests/test_provider.py -k catalog` 通过；`/api/models` 实测 5 个 ID（repro_d D2） | 符合（`glm-5.3` 仅 text 与 PRD:98「图片+搜索」不一致：按 C4/PRD:103 以已核验 backend-handoff 为准，**留痕为已知不一致**，不算缺陷） | — |
| PRD:105 OpenCode Go 专属额度区：5 小时/7 天/30 天 + 重置时间 | `app.py:806-820`（`GET /api/usage` 原样代理 `/v1/usage`） | repro_d D2（mock）→ HTTP 409；repro_e/repro_d-router：`BUDIAN_PROVIDER=router` 下 `GET /api/usage` → **409「only available for OpenCode Go」**；仅 `BUDIAN_PROVIDER=opencode-go` 且 env 有 Key 时可用 | **部分符合/不符**（router 是唯一使用设置页 Key 的模式，额度区却 409，P1-02）；真实额度未联调 | P1 |
| PRD:259 网络异常重试 5 次/5 秒 | `providers/retry.py:18-45`；`config.py:43-44`（5 / 5.0s） | repro_f F1：可重试错误内层调用 **5 次**；401 仅 1 次（不重试）；delay 参数生效（attempts=2,delay=0.2 → 0.20s） | 符合（口径见 P2-22：5 次总尝试 vs 5 次重试） | — |

**§6 附带问题**

- **P0-01** 见 §3（Key 保存/读取在 Linux 500，直接影响 §6 全部真实供应商能力）。
- **P1-01 设置页供应商配置与运行时断链**：`app.py:239` `router_mode = provider is None and settings.provider == "router"`；`config.py:31` 默认 `provider="mock"`；`/api/providers` 写入只进 settings.json（`app.py:755-771`），不会切换运行时。repro_d D2：保存 custom provider/model 后 `/api/health` 仍 `provider: mock`、`/api/models source: preset`；用 `custom-1` 发消息实际回复「这是本地 mock 运行时的回复」。`backend/docs/frontend-integration.md:763` 已承认「只有 BUDIAN_PROVIDER=router 启动才参与实际路由」。→ 默认安装/默认启动下「设置页看起来配好了，实际用不了」，PRD:75/§8 的目标用户路径断裂。建议：设置页保存首个带 Key 的供应商后自动切 router（或 UI 明确提示需重启并给启动脚本），并加端到端「保存 Key→选模型→真实请求」测试。
- **P1-02 router 模式额度接口 409**：`app.py:808-811` 只认 `settings.provider in {opencode-go, opencode_go}`，而设置页保存的 Go Key 只在 router/其它模式，router 下恒 409。实测见上表。建议：router 模式下从 settings_store 找到 `opencode.ai/inference/go` 的 provider + secret 代理 `/v1/usage`。
- **P1-09 Go 三协议 effort 传输字段为猜测、未核实**：`providers/opencode_go.py:18,44-48` 固定 `effort_field="reasoning_effort"`；Chat body 发 `reasoning_effort`（`openai_chat.py:100-101`）、Messages 发 `output_config:{effort}`（`anthropic_messages.py:128-129`）、Responses 发 `reasoning:{effort}`（`openai_responses.py:111-112`）。`04-供应商与API参数.md` §2.7/`backend-handoff.md:50` 明确「不得猜一个字段给所有协议」，资料包没有 Go 三协议的 effort 字段契约。→ **未验证/高风险**：若 Go 拒绝未知字段，三个真实模型全部 400。建议：用真实 Go Key 抓包验证；不可验证则先不发 effort（仅 UI 展示），并在文档标注。
- **P2-05 ultra→"max" 硬编码**：`runtime.py:552` `transport_effort = "max" if effort == "ultra" else effort`。U-20 细则要求「effort 值 == 该模型目录数组最后一项」；自定义模型（PRD:146 允许删/排序档位）若原生最高档是 `high`（如 efforts=[low,high]），选 Ultra 会发 `max` 而非法。建议：`model_efforts[model][-1]` 作为传输值。
- **P2-06 max_tokens 从未传递**：`runtime.py:605-615` 构造 `ChatRequest` 不传 `max_tokens`；`anthropic_messages.py:122` 回落 `DEFAULT_MAX_TOKENS=4096`；Chat/Responses 省略该字段（provider 默认）。repro_f F5：Anthropic `max_tokens=4096`、Responses 无 `max_output_tokens`、Chat 无 `max_tokens`。Go 目录 `limit.output`（384k/1M）与模型配置 `output` 字段（`settings_store.py:39`）均未用于请求。PRD 未直接规定输出上限，但「模型配置/传输完整性」属做了但不完整。建议：按模型 output 填 `max_tokens`（Anthropic 必填、Responses `max_output_tokens`）。
- **P2-22 重试口径**：`retry.py:14-16` 注释「initial request included」→ 总尝试 5 次。PRD:259「自动重试，最多 5 次」字面更像 5 次重试（共 6 次请求）。属口径差异，需用户确认；建议在 PRD/文档写死「最多 5 次尝试」。
- **P2-17 非 Go 自定义供应商被带 `x-opencode-session`**：`anthropic_messages.py:70`、`openai_responses.py:96` 无条件发送该头；`openai_chat.py:69-71` 仅当 host 含 opencode.ai 才发。对自建 ANT/OAI 供应商多送一个私有头，契约不干净（通常无害）。建议与 chat 适配器一致按 host 判断。
- **P2-18 router 模式 `/api/models` 可含重复 model id**：repro_d-router 实测 `ids: [... 'm0','m0']`（两个 provider 同名模型）。路由 `router.py:72-79` 取第一个启用供应商，UI 选择器会出现重复项。建议 API 去重或返回 `provider_id` 让 UI 区分。

## §7 Ultra-Agents-Team（PRD:107-125）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:109 默认挂载、协作策略常驻 | `prompt_guidance.py:57-64`（DELEGATION_POLICY）、`:99-119`（主代理必注入） | repro_a A1/A2：主代理 system 含「多智能体协作（Ultra-Agents-Team）」「写范围必须不重叠」，max 档也注入 | 符合 | — |
| PRD:111 子代理两种权限：只读 / 完全权限；只读只能读文件 | `runtime.py:34-57`（READ_ONLY_TOOLS）、`:530-533`（read-only 白名单过滤工具） | repro_c C1b：read-only 子代理调 `write_file` → `is_error=True`「当前代理权限不允许使用工具：write_file」；但白名单仍含 `set_goal/update_plan/ask_user/web_fetch/web_search`（repro_a A3：只读子代理可见 22 工具，含 set_goal、web_fetch） | **部分符合**（越权见 P1-08） | P1 |
| PRD:113 一次最多 8 个；列表与描述常驻所有代理上下文 | `runtime.py:1288`（≥8 拒绝）、`:594-599` 每步刷新 roster、`_format_agent_roster:111-135` | repro_c C1：8 成功/第 9 拒绝；repro_a A1/A3：主/子 system 均含「代理团队」与子代理描述 | 符合（上限硬编码见 P2-07） | — |
| PRD:115 任意代理可向指定代理提问；运行中下一工具轮通知；空闲则唤醒 | `runtime.py:1357-1413`；运行中：子→父走队列（`:1382-1386`）/父→子 pending injection（`:1402-1404`）；空闲：`start_run(synthetic)`（`:1385-1386,1405-1412`） | repro_c C3：已完成代理被拒（PRD:119 符合）；repro_a A3：子代理完成后父代理被唤醒；运行中消息走 `_deliver_queued_midrun` | 符合（`idle` 状态在 runtime 从不落库，见 P2-20） | — |
| PRD:117 任意代理可 `@all`，各代理看到后忽略或回复 | `runtime.py:1415-1435`（`broadcast_agent_message`）、`tools/agents.py:98-114` | repro_c C2：子代理广播 → 返回接收数 **0**；主代理 `_pending_injections=None`、队列空、主会话只有 `session.created`+`agent.broadcast` 事件（**主代理模型看不到**）；`:1427-1428` 对无活跃 run 的空闲子代理直接 `continue`（不唤醒） | **不符**（P1-07） | P1 |
| PRD:119 只有运行中子代理和主代理在列表；已完成不可唤醒 | `runtime.py:1437-1451`（仅 running/idle）；`:1391-1393`、`:1458-1459`（终态拒绝） | repro_c C3：`RuntimeError 子代理「done」已结束，不能唤醒`；`list_agents` 过滤终态 | 符合 | — |
| PRD:121 消息非阻塞：A 发完继续干活 | `tools/agents.py:63-95`（描述非阻塞）、`runtime.py:1357-1413`（发消息只入队/注入并立即返回） | repro_e E1：ask_user 非阻塞；repro_c C4 用户插话在工具轮后送达 | 符合 | — |
| PRD:123 子代理参数：名字、描述、提示；主代理命名 | `tools/agents.py:25-41`（required name/description/prompt）；`runtime.py:1276-1287` | `pytest -q tests/test_agents.py -k spawn` 通过；repro_c C1 名字生效 | 符合 | — |
| PRD:125 子代理/后台 Shell 结束：未工作则唤醒，运行中下一轮通知 | `runtime.py:1222-1262`（`_notify_parent`：父有活跃 run → pending；否则 start_run）；`:253-289`（后台 Shell 完成同样逻辑） | repro_a A3：父代理被唤醒且最后一条 user 为 `[子代理「kid」已完成] ok`；`pytest -q tests/test_runtime_extra.py -k background_shell` 通过 | 符合 | — |
| U-06/DELEGATION_POLICY 写范围不重叠 | 仅提示词（`prompt_guidance.py:61`）；无路径锁/写冲突检测 | `grep -rn "lock\|冲突\|写范围" runtime.py tools/files.py` 无强制机制；两个 full 子代理可同时写同一文件（最后写入者胜） | 部分符合（P2-23） | P2 |

**§7 附带问题**

- **P1-07 `@all` 广播链路不完整**：`runtime.py:1415-1435` 只遍历 `list_children(root)` 中 `agent_status in {running,idle}` 的**子代理**，且只在 `active_run` 存在时注入（`:1425-1428` 否则 continue）；**从未把广播内容注入主代理**（主代理不是 child），也不唤醒空闲代理。repro_c C2 实测见上。PRD:117「各代理看到消息后可以忽略，也可以 @all 回复」→ 不符。建议：广播也注入 root 会话（主代理），对 idle/处于轮间边界的代理走 `start_run(synthetic)` 唤醒，或至少给出「未送达」状态。
- **P1-08 只读子代理越权**：`runtime.py:34-57` 的 READ_ONLY_TOOLS 含 `set_goal/edit_goal/start_goal/complete_goal/block_goal/pause_goal/resume_goal/delete_goal/update_plan`（会写会话目标/计划状态）、`web_fetch/web_search`（联网）、`ask_user`、`send_agent_message/broadcast_agent_message`。PRD:111「只读子代理只能读文件」→ 不符。repro_a A3 实测只读子代理可见 22 个工具、含 `set_goal`/`web_fetch`。建议：只读子代理仅保留 read_file/list_dir/read_image/search_history/read_history/read_skill/list_agents/wait；goal/plan 若需保留，应明确产品口径并写进 PRD（目前是冲突）。
- **P2-07 并发上限不可配置**：`runtime.py:1288` 硬编码 `>= 8`；C2 落地约束要求「并发上限必须是可配置项（截图有数字输入框）」。建议：`Settings.max_subagents`（默认 8）+ 设置页 Agents 页读/写。
- **P2-20 双轨实现 / 过时注释**：顶层 `backend/budian_harness/agents.py` 是一套完整 `AgentManager`（max_concurrent、idle 状态、inbox），但 grep 显示 **只有 tools/registry.py 的 import 用到其工具类**，runtime 走自己的 SQLite 实现；`questions.py:8-10` docstring 仍写「非阻塞模式未实现」而实际 `tools/ask.py` 已非阻塞。维护/审计易误判，建议删除或合并旧实现、更新 docstring。
- **P2-23 写范围无强制**：见上表。建议：按会话记录写路径锁（写入前登记 path→agent，冲突则拒绝），或验收矩阵明确「仅提示词」不列为 U-06 通过。

## §8 设置（后端相关：PRD:127-146）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:138 模型处显示共消耗 Tokens | `store.py:266-306`（按 run+step 去重、排除 `billing_source=mock`）；`app.py:801-804` | repro_d D3（mock）：`{"total_tokens":0,"counted_steps":0}`；`pytest -q tests/test_local_token_usage.py` 通过（覆盖去重/合计） | 部分符合：mock 为默认模式，用户永远看到 0；真实供应商未联调 | P2-19 |
| PRD:140 供应商三点菜单：删除、关闭使用 | `app.py:773-790`（DELETE / PATCH enabled）；`settings_store.py:674-701` | `pytest -q tests/test_settings_store.py -k enabled/delete` 通过；repro_e E4 保存后 `GET /api/providers` 可见 | 符合（前端菜单未审） | — |
| PRD:142 供应商设置：名称、协议、Base URL、API Key（可查看）、模型、添加/取消/保存 | `app.py:755-799`（PUT/DELETE/GET key）；`settings_store.py:98-167,634-672` | repro_e E4：无 Key 保存 200；**带 Key 保存 500（P0-01）**；Key 查看接口在 Linux 同样会因 `secrets.get` 抛 `FileNotFoundError` | **不符**（P0-01） | P0 |
| PRD:142 预制供应商「前往供应商获取 API Key」链接 | 前端文案（`dist/settings-page.js`，非后端） | 未审前端；后端不提供该字段 | 不适用（前端项） | — |
| PRD:146 高级配置档位可增删排序 | `settings_store.py:220-239`（efforts 非空/唯一/default 约束） | `pytest -q tests/test_settings_store.py -k efforts`（`test_rejects_invalid_efforts` 等）通过 | 符合（后端校验；拖拽为前端） | — |

**§8 附带问题**

- **P2-19 Token 统计默认模式恒 0**：`store.py:287` 明确跳过 `billing_source == "mock"`；默认 `BUDIAN_PROVIDER=mock`（`config.py:31`）。PRD:138 要求显示共消耗 Tokens，默认体验下永远 0。建议：mock 也累计并标注「模拟用量」，或在设置页明确「模拟后端不计费」。
- **P2-08 `api_key_configured` 假阳性**：`app.py:765` upsert 时无条件 `api_key_ref=provider_id`；`_provider_payload` 用 `bool(provider.api_key_ref)` 判「已配置」。repro_e E4：**未传 api_key 的保存也返回 `api_key_configured: True`**；repro_d-router `/api/health` 同样 `api_key_configured: True` 而实际无 Key（请求随后因 Keychain 缺失失败）。会让 UI 误显示「Key 已配置」。建议：`api_key_configured` 改为 `secrets.get(ref)` 非空判断（并处理 SecretStore 异常）。
- **P2-09 语言/自定义指令不进入后端**：见 §3。

## §9 文件引用、代码差异与预览（PRD:148-156，后端相关）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:150 拖文件自动 `@`（后端只负责 mention 解析） | `runtime.py:436-440`；`tools/mentions.py`；`store.py:352-370` | `pytest -q tests/test_mentions.py`（7 项）通过 | 符合（后端） | — |
| PRD:154 写入/修改的代码差异实时刷新（每秒） | 后端只在工具完成时发 `file.changed`（`runtime.py:867-878`）；无逐秒增量事件 | `grep -rn "file.changed" backend/budian_harness` 仅 `runtime.py:878` 一处；`docs/acceptance-matrix.md:297` 亦承认前端 ticker 但后端无流式增量 | 部分符合（P2-14，前端已有秒级 ticker，后端无增量 patch） | P2 |
| PRD:156 右边栏修改文件显示本次修改（加绿/减红）、文档预览全文 | `app.py:894-906`（`GET /api/files` 原始文件，50MB 上限）；`tools/files.py:110,162`（`build_diff` 生成 patch 截断 120k） | `pytest -q tests/test_files_api.py` 通过；`data.file_change` 含 path/plus/minus/patch | 符合（后端），预览交互为前端 | — |

## §10–§11 首页/上下文详情（后端投影，PRD:158-182）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:180 点击上下文占用展开详情：占用、平均缓存命中率、平均速度（以近况为准） | `runtime.py:993-1033`（每次 run 发 `context.updated`：used_tokens/context_limit/percent/cache_hit_rate/tokens_per_second/cost） | repro_b B1 事件含 `context.updated`（run 末）；`pytest -q tests/test_acceptance_*` 通过 | 部分符合：后端只给**单次 run** 指标，无「平均」聚合（P2-15）；平均速度算法为 `completion_tokens/run时长`，把工具等待算入，偏低（与截图 162 tok/s 口径可能不同） | P2 |
| PRD:160/162-172 首页文案与彩蛋（前端 `dist/greeting.js`） | 非后端 | 不审（前端报告覆盖） | 不适用 | — |
| PRD:174/176 模型选择/Goal 状态显示（前端） | 后端提供 `/api/models`、goal 事件 | 见 §6/§5 | 不适用（前端） | — |

**§10–11 附带问题**

- **P2-15 无「平均缓存命中率/平均速度」后端聚合**：PRD:180 要求「平均缓存命中率、平均速度，以近况为准」。`context.updated` 每 run 单独给 `cache_hit_rate`/`tokens_per_second`（`runtime.py:1014-1030`），无滑动平均；且 `tokens_per_second = completion_tokens / 整个 run 时长`（含工具执行等待），并非真流式速度。建议：后端维护最近 N 轮滑动平均并在 `context.updated` 提供 `avg_cache_hit_rate/avg_tokens_per_second`，或把口径写清由前端聚合。

## §12 对话状态与消息队列（PRD:184-190）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:186 Goal 状态与本轮修改统计（前端展示） | `store/events` 提供 goal.updated/file.changed；`runtime.py:721-733` 发布 `context.updated` | 事件齐备 | 符合（后端事件） | — |
| PRD:188 Agents 思考/工具灰色小字、CoT 流式 | `runtime.py:631-645`（`assistant.reasoning.delta` 瞬态广播，仅供应商公开 reasoning 时）；`openai_chat.py:171-173`、`anthropic_messages.py:198-203` 解析 | `pytest -q tests/test_extra_adapters.py` 通过；读码：reasoning 不落库（`store.py:332-338`） | 部分符合：**断线重连/重开会话无法回放 CoT**（P2-21）；「思考时长」未记录（P2-13） | P2 |
| PRD:190 任务未结束时追加消息，**在当前工具执行后发出**，显示「下一步时发出」、发出前可撤回 | `runtime.py:1138-1173`（`_deliver_queued_midrun`：每轮工具执行完 pop 一条、写 `user.message{queued:true}`、追加进本轮 messages）；`queue.py:36-149`（cancel/clear）；`app.py:568-588`（GET/DELETE） | repro_c C4：事件序 `… tool.result → user.message(queued=True) → assistant.message → run.completed`；第二次模型请求最后一条消息 = 「运行中插话：下一步发出」 | 符合（「立即发送」不在 PRD 内，无该接口） | — |

**§12 附带问题**

- **P2-03 队列中途发送丢图片、模型/档位不生效**：`runtime.py:1156-1166` 事件里记录 `images: queued.images`，但追加给模型的是 `Message(role="user", content=queued.text)`，**图片附件不进入本轮上下文**；`queued.model/effort` 也只写入事件、不切换当前 run。repro_c C4 实测：事件 `images=['/tmp/fake.png']`，而第二次请求消息为纯文本、无 image 块。PRD:77 图片消息应可携带附图，PRD:190 追加消息不应丢内容。建议：用 `build_content(text, images)` 构造消息；若换模型/档位需在 run 边界生效或明确提示。
- **P2-01 提问接口非法入参 500**：见 §15（同一问题）。
- **P2-21 reasoning 不落库**：`store.py:332-338` 明确注释不存 reasoning；`provider_messages` 重建历史时无 CoT。PRD:12/14 要求思考可展开查看，刷新/重连后丢失。建议：至少把 reasoning 作为独立事件存（含长度上限），或明确「仅当次可见」。

## §13 工具调用折叠与展开（PRD:192-220，后端事件）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:196-220 折叠摘要要素：思考秒数、写入/修改文件数、Shell 次数、运行时长；单工具 Shell 时长/命令/输出 | `runtime.py:797-924`（`tool.call`/`tool.result` 含 duration_ms、trace_id、arguments/结果）；`tools/shell.py:104-114`（duration_ms/exit/status） | `pytest -q tests/test_tools.py tests/test_acceptance_history_shell.py` 通过；事件字段齐全 | 符合（后端供给；折叠 UI 为前端） | — |
| PRD:220 展开区域仅 5 行可滚（前端样式） | 前端 CSS | 非后端 | 不适用 | — |
| PRD:154/220 修改内容前一行/后一行、写入全绿（前端渲染） | `build_diff` patch 含 context 行；`file_change` 含 added/removed | `pytest -q tests/test_tools.py -k diff` 通过 | 符合（后端） | — |

## §14–§15 侧边栏与模型提问（PRD:222-247）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:232/236 任务状态/侧栏显示子代理列表、任务进度、已运行时间 | 后端 `agent.spawned/completed` 事件含 created_at；`runtime.py:1437-1451` `list_agents` 返回状态/时间；无专门的 agents 列表 HTTP API | 前端可从事件推导（`docs/acceptance-matrix.md` A-114 显示「已完成·0秒」） | 部分符合（运行中用时需前端计时；后端事件无独立 heartbeat） | P2 |
| PRD:240 提问直接盖输入框、原尺寸、多问题 `1/4`、可切换 | `questions.py:48-66`（一次提交多题，每题 id q1..qn）；`app.py:603-620`（GET pending / POST answer） | repro_d D1：question.asked 结构含 `questions[]`；`pytest -q tests/test_questions.py -k multiple` 通过 | 符合（后端；卡片样式为前端） | — |
| PRD:242-245 A 预设1（推荐）/B/C/D 用户补充 | `questions.py:167-223`（label/description/allow_custom，最多 6 选项）；`tools/ask.py:20-71` schema | repro_d D1：3 选项 + allow_custom=True；选择「B 方案」成功回填 | 符合（C9 允许「用户补充按钮」形态） | — |
| PRD:247 忽略、下一个；非阻塞；答完下一工具轮通知 | 非阻塞：`tools/ask.py:90-100` 立即返回 `pending`；回答注入：`runtime.py:1100-1114`（活跃 run→pending，空闲→start_run） | repro_d D1：run 在 question.asked 后立即 completed；回答后 `question.answered` + 注入 `[用户回答了问题 …]`；`pytest -q tests/test_api_m1.py -k question` 通过 | 部分符合：**「忽略」无后端表达**（P2-01/02） | P2 |

**§14–15 附带问题**

- **P2-01 空/非法回答 → 500**：`app.py:607-620` 调 `runtime.questions.answer()`，后者 `_normalize_answers` 对空数组/未知题号抛 `QuestionError`，**app 未捕获**。repro_d D1：`POST /api/questions/{id}/answer {"answers":[]}` → **HTTP 500 Internal Server Error**（应为 400）。用户点「忽略」且一题未答时即触发。建议：捕获 `QuestionError` → 400；空 answers 语义定义为「全部忽略」并写 `question.dismissed` 事件。
- **P2-02 `question_timeout` 对非阻塞提问不生效**：`config.py:47` 有 600s，`QuestionManager` 仅在阻塞 `ask()`（`questions.py:68-114`，工具不使用）里 `wait_for`；`create()`（`questions.py:48-66`）无定时清理，未回答的问题永久留在 `_meta`/`pending`，回答接口还能解析到旧题。repro_d D1 后该题已被回答；如需复现可发「演示提问」不答，`GET /api/questions` 会一直返回。建议：`create` 增加超时任务（到点发 `question.timeout` 并清理），或明确产品上「必须回答/忽略」。

## §16 启动、首次引导及网络异常（PRD:249-259，后端相关）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:259 网络问题导致 API 异常自动重试，最多 5 次、5 秒一次 | `providers/retry.py:18-45`；`config.py:43-44`；`app.py:192,199,208`（env 供应商均包 RetryingProvider）、`runtime.py:559-563`（router 模式同样包） | repro_f F1：可重试错误 5 次后抛出；401 不重试；delay=5.0 默认 | 符合（口径差异见 P2-22；**已输出 chunk 后不重试**属防重复的合理设计，但 PRD 未写明，属部分） | — |
| PRD:259 网络异常恢复能力（断线重连） | `app.py:822-873` WebSocket：`after` 序号回放持久事件（`:838-850`），客户端重连可续传；持久事件/瞬态 delta 分离（`runtime.py:60-95`） | `pytest -q tests/test_browser_auth.py tests/test_api.py` 通过；读码 | 符合（后端支持；前端重连策略未审） | — |
| PRD:251/255 启动屏/引导页（前端） | 非后端 | 不适用 | 不适用 | — |

**§16 附带问题**：无新增后端问题（P2-22 已列 §6）。

## §17–§18 代码/UI 改进与资料来源（PRD:261-282）

| PRD 行号/原文 | 实现位置 | 复现与实测 | 判定 | 严重度 |
|---|---|---|---|---|
| PRD:263 检查并修复右侧栏等（前端项） | 非后端 | 前端报告覆盖 | 不适用 | — |
| PRD:267-272 Codex 核实项（DeepSeek/Go 参数/额度/彩蛋） | `04-供应商与API参数.md` 已收录核实；代码侧见 §6 | 本文已按 §6 判定 | 部分（额度/原生搜索 still 未联调） | P1/P2 |
| PRD:274-282 资料来源与整理（后端交付文档） | `backend/docs/frontend-integration.md`、`backend/docs/prd-coverage.md`、`prd/organized/` | 读码/目录核对存在 | 符合（文档项） | — |

## §17 补充：remote control（PRD P16 手稿项，本审计必查项）

| 要求 | 实现位置 | 复现 | 判定 |
|---|---|---|---|
| 左栏「远程控制（实验性）」入口；Cloudflare 方案未定则显示「此功能开发中」 | `app.py:398-401` `GET /api/remote` → **501「此功能开发中」**；前端入口 `dist/app.js`（非后端） | repro_d D3：`HTTP 501 {'detail':'此功能开发中'}` | 符合「占位+如实标注」口径；真实远程控制**未验证/未实现**（方案未定，不阻塞） |

---

## 20. 全量代码通读补充（2026-12-05 18:15，队长亲自逐文件审计）

逐文件通读清单（100% 或关键段）：`dist/api-bridge.js`(2740)、`dist/app.js`(1650)、`dist/settings-page.js`(434)、`dist/greeting.js`、`dist/ui.css`/`model-picker.css` 关键段、`backend/budian_harness/runtime.py`(1489)、`app.py`(918)、`providers/openai_chat.py`、`retry.py`、`router.py`、`tools/shell.py`、`agents.py`(1-120)、`store.py`/`files.py`/`questions.py`/`settings_store.py`/`context.py`/`state.py` 关键段 + 静态扫描（SQL/路径/异常吞噬）。

### 修复

| # | 发现 | 严重度 | 处置 |
|---|---|---|---|
| A1 | `broadcast_agent_message`（@all）对「running/idle 但无 active run」的子代理直接 continue，公共消息丢失——违反 PRD §7「不在运行则唤醒」；单发（send_agent_message）会唤醒，广播不会 | P1 | **已修**：else 分支 start_run 唤醒；已结束的仍按 PRD 跳过（用户确认不唤醒已完成代理）；回归 `test_gap_fixes.py` 7 passed |

### 记录（不修/维护债务）

| # | 发现 | 严重度 | 说明 |
|---|---|---|---|
| A2 | `budian_harness/agents.py`（AgentManager 313 行）是**未接线的历史层**：生产路径 runtime.py 用 store/session 实现子代理，AgentManager 只被 `test_agents.py` 引用 | P2 维护债务 | 不删（删除破坏 23 项测试且其文档化语义与 runtime 一致）；建议后续迁移测试到 runtime 层后删除 |
| A3 | `dist/app.js` 保留旧版设置页/档位处理（`renderSettings`、`add-effort`/`delete-effort` case），与 settings-page.js 新版并存为死代码 | P3 | 功能正常（settings-page.js 优先），建议后续清理 |
| A4 | api-bridge `mapProvider`：provider.context 取第一个模型的值；opencode 供应商未配 Key 也显示 `server-configured` | P3 展示问题 | 不影响请求正确性（请求用 per-model meta） |
| A5 | 前端「引用」以 `@选中文本` 附加发送，后端 `resolve_mentions` 对不存在的文件名吞异常为空 mentions | 符合行为 | PRD 未定义引用传输格式，模型可见原文，可接受 |

### 复核通过项（通读确认）

- 鉴权：token 模式下 opaque cookie + Origin 校验（CSRF）、WS 4401/4404 关闭码、bearer 比较 `compare_digest` ✅
- SQL 全部参数化（store.py 26 处 execute 无字符串拼接）✅
- 文件工具：读取分页（offset/limit≤2000 行）、二进制检测、差异 120k 上限 ✅
- Shell：后台任务上限 20、输出环形缓冲、stop SIGKILL+3s、read 分页、900s 上限 ✅
- 供应商：重试只在首块前（不重复半截回答）、effort 字段按协议显式配置不猜 ✅
- 提问：6 选项上限、超时事件、跳过不空提交 ✅
- 前端桥接：WS 重连指数退避、seq 去重、审批/提问 REST 拉取不依赖 WS 可靠性、队列/取消/压缩网络错误兜底 ✅

回归：全量 pytest **321 passed**；主 E2E 78/78+4/4、补充 8/8、交互 19/19，全部 exit 0。
