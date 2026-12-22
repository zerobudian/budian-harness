# 手写 PRD 16 页覆盖矩阵（后端）

> 2026-11-29 UTC 复验：278 项自动化测试通过，1 条依赖弃用警告；脚本化供应商和带令牌 Chromium 已验证附件、审批、提问、子代理和文件预览。真实服务与长期稳定性未在本环境复测。下方是历史覆盖快照，不是本轮逐项复验。

- 快照时间：2026-11-29 14:30 CST
- 代码基线：`backend/runtime` 工作树（HEAD `ef07308` 之上，含本轮 Goal REST、workspace 校验、累计 Tokens、install_skill、agent roster、UI 桥接与轨迹重构等未提交改动）
- 测试基线：`.venv/bin/python -m pytest -q` → **265 passed**（2026-11-29 实测；后续变化以命令输出为准）
- PRD 来源：`workspace/docs/handwritten-prd-notes.md`（原图 16 页逐页裁定）
- 判定口径：
  - **完成**：后端代码已实现，且有自动化测试或可复现的代码路径。
  - **降级**：有明确缺口、依赖外部条件，或只做到部分能力；已在“缺口/说明”列写明。
  - **阻塞**：当前环境无法完成，需要宿主或人工介入。
  - **前端**：属于 `dist/` 视觉/交互，后端只提供数据契约；**不计入后端完成/降级/阻塞统计**。
- 不夸大原则：没有重新跑真实模型 API；真实联调结论沿用 README 既有记录，本文只以代码与测试为证据。代码已实现但没有专门测试的，会明确写“无专门测试”。

## 总览

| 状态 | 数量 | 占后端项 |
| --- | ---: | ---: |
| 完成 | 58 | 96.7% |
| 降级 | 2 | 3.3% |
| 阻塞 | 0 | 0% |
| **后端项合计** | **60** | 100% |
| 前端（不计入） | 9 | — |

> 统计由下方表格逐行汇总：`P1`–`P16` 中状态为“完成/降级/阻塞”的行共 60 行；状态为“前端”的行单独列出。

> 此统计仅覆盖后端条目，不代表 UI 全部验收通过。浏览器和鉴权复验范围见本文件顶部；Go 三种协议及工具回环已离线验证，真实供应商及长期流量尚未复验。

### 显式降级清单

| 项 | 现状 | 影响 |
| --- | --- | --- |
| Go 三个自定义参数（P6-3） | 已发送自有 `User-Agent` 和稳定 `x-opencode-session`，另支持 `reasoning_effort`；现有官方客户端要求并未标明手写 PRD 中的三个自定义参数分别是什么 | 第三个参数尚不能确认，不能据此宣称完全满足原稿 |
| OpenCode Go 原生搜索（P6-5） | Go 推理 API 未公布原生搜索接口契约。官方 Console Web Search 是 OpenCode 客户端单独启用、计费的工具，不是 Go 模型原生工具 | Budian 不把 Go 标为原生搜索；另配 `BUDIAN_DEEPSEEK_API_KEY` 可使用 `web_search` / `web_fetch` |

### 范围裁定（非缺口）

| 项 | 裁定 |
| --- | --- |
| 流式 CoT（P9-2） | 只展示供应商公开返回的 reasoning；隐藏 CoT 不提取、不落库 |
| `@` 文件/Skill（P2-5） | 文件优先于同名 Skill，20 KB 截断 |

### 环境阻塞

无。早期 agent shell 的 `git fetch` 阻塞（DNS/证书）已消失：2026-11-29 实测 `git ls-remote`、`git fetch`、`git push` 均成功，PR #1 已创建。

## P1 / IMG_9795 — 定位、工具、权限

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P1-1 | 后端 Python + Web UI | FastAPI 应用；REST `/api/*`、WS `/ws/*`；同源挂载 `../dist` | `budian_harness/app.py`、`pyproject.toml`、`docs/frontend-integration.md` | 完成 | 前端仍是静态原型；未改 `dist/` |
| P1-2 | 文件查看/写入/修改/列目录 | `read_file`、`list_dir`、`write_file`、`edit_file`；返回 `+N −M` 与 diff；推送 `file.changed` | `tools/files.py`；`tests/test_tools.py::test_write_edit_read_and_diff_stats` | 完成 | — |
| P1-3 | 图片预览与图片输入 | `GET /api/files` 预览；`POST /api/uploads`；消息 `images` 转 Base64 data URL | `media.py`；`app.py`（`POST /api/uploads`、`GET /api/files`）；`tests/test_media.py`（13）、`tests/test_files_api.py`、`tests/test_api_m1.py::test_image_message_is_encoded_for_the_model` | 完成 | 单张 ≤10 MB、最多 8 张；支持 PNG/JPEG/GIF/WebP |
| P1-4 | 模型主动查看工作区图片 | `read_image` 读取本地图片并附加到下一轮模型上下文；结果带 `image_path` | `tools/image.py`、`runtime.py`（工具结果 `image_path` 注入）、`media.py` | 完成 | `tests/test_runtime_extra.py::test_read_image_adds_multimodal_tool_message` |
| P1-5 | 命令行继承系统 CLI | `create_subprocess_shell`，继承环境；前台/后台；超时、退出码、输出 | `tools/shell.py`；`tests/test_tools.py::test_shell_foreground_and_background` | 完成 | 受宿主环境限制，见 P1-6 |
| P1-6 | agent shell 远程 git | `shell` 继承系统环境；实测 `git fetch`/`git push github backend/runtime` 成功 | 2026-11-29 实测（PR #1） | 完成 | 早期 XPC/证书问题已消失 |
| P1-7 | 等待工具最长 15 分钟 | `wait` 钳制 900s，描述提示一般 <60s | `tools/shell.py`；`tests/test_tools.py::test_wait_tool_clamps` | 完成 | — |
| P1-8 | 写 Plan / 待办 | `update_plan` 整体替换，推送 `plan.updated` | `tools/state.py`；`tests/test_state_tools.py::test_update_plan_emits_normalized_items` | 完成 | — |
| P1-9 | 目标写入/修改/开始/完成/受阻 | `set_goal`/`edit_goal`/`start_goal`/`complete_goal`/`block_goal`；完成需二次确认 | `tools/state.py`；`tests/test_state_tools.py`、`tests/test_goal_loop.py` | 完成 | 暂停/恢复/删除见 P8-2 |
| P1-10 | 问用户（多问题、ABC 预设、自补） | `ask_user`；`question.asked/answered`；回答注入下一工具轮 | `tools/ask.py`、`questions.py`；`tests/test_questions.py`（19） | 完成 | 非阻塞，无后端超时 |
| P1-11 | 派发子代理、发消息、Kill | `spawn_agent`、`send_agent_message`、`broadcast_agent_message`、`list_agents`、`kill_agent` | `tools/agents.py`；`tests/test_agents_runtime.py`、`tests/test_agents_stress.py` | 完成 | 细节见 P4；原 `tests/test_agents.py`（13）随死代码 `budian_harness/agents.py` 清理删除 |
| P1-12 | 模型原生搜索（DeepSeek） | DeepSeek chat 挂 `deepseek_web_search` / `deepseek_read_url`；客户端 `web_search` / `web_fetch` 需 DeepSeek Key | `runtime.py:_server_tools`、`search.py`；`tests/test_search.py::test_native_server_tools_are_added_for_deepseek` | 完成 | 仅 DeepSeek；Go 见 P6-5 |
| P1-13 | 自动读取工作区 AGENTS.md | 读取 `AGENTS.md`/`Agents.md`/`agents.md` 等并注入系统提示 | `runtime.py:build_system_prompt`、`_read_agents_md` | 完成 | 代码实现，无专门测试 |
| P1-14 | 两种权限模式 | `approval` 只拦 `write_file`/`edit_file`/`shell`/`shell_start`；`full` 全放行；`allow_always` 记忆 | `permissions.py`；`tests/test_tool_loop.py::test_sensitive_tool_waits_for_approval_then_runs`、`test_denied_tool_is_not_executed_and_model_is_told` | 完成 | 审批只走 REST，WS 不支持 |
| P1-15 | Skill 使用 | 已安装 Skill 摘要进系统提示；`read_skill` 读全文；主/子代理共用 | `skills.py`、`tools/skill.py`；`tests/test_skills.py`（42）、`tests/test_api_m1.py::test_skill_is_injected_and_readable_by_agent` | 完成 | — |
| P1-16 | 模型自行安装 Skill | 敏感工具 `install_skill` 通过 `SkillManager` 安装工作区内已有的 `.md` 或 `.zip`；用户仍可通过安装 API 上传 | `tools/skill.py`、`tests/test_skills.py` | 完成 | 审批模式须确认；只读子代理不可安装，不下载或执行包内脚本 |

## P2 / IMG_9796 — 上下文、快捷命令、供应商

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P2-1 | 上下文 80% 触发压缩 | 阈值 `0.80`；确定性轨迹压缩；原文不删；`[trace:<id>]` 回读；自动 + 手动 | `config.py`、`context.py`；`tests/test_context.py`、`tests/test_compaction_stress.py::test_runtime_auto_compacts_at_threshold`、`tests/test_api_m1.py::test_manual_compaction_endpoint_keeps_original_history` | 完成 | 长稳仅压力测试，真实流量未长期观察 |
| P2-2 | `/plan` 计划模式 | `command=plan`、`plan_mode=true`；系统提示先调查并写 `plan.md` | `runtime.py`；`tests/test_api_m1.py::test_slash_commands_plan_goal_compact` | 完成 | — |
| P2-3 | `/goal` 持续唤起 | 创建 `active` 目标；每轮完成后续跑 | `runtime.py`；`tests/test_goal_loop.py::test_active_goal_auto_continues_until_completed` | 完成 | 默认上限 20 次 |
| P2-4 | 压缩命令用英文 | `/compact`、`/compress` | `runtime.py`；`tests/test_api_m1.py::test_slash_commands_plan_goal_compact` | 完成 | 原图只要求英文，具体名称定为 compact |
| P2-5 | `@` 引用文件 / Skill | `resolve_mentions` 已接入 runtime：文件优先、Skill 次之、20 KB 截断 | `tools/mentions.py`、`runtime.py`、`store.py`；`tests/test_mentions.py` | 完成 | — |
| P2-6 | OAI / ANT 供应商 + 预设 + 增删改 | OpenAI Chat / Responses / Anthropic Messages；DeepSeek/Go 预设；providers CRUD | `providers/`、`settings_store.py`、`app.py`；`tests/test_router.py`（12）、`tests/test_extra_adapters.py`（6） | 完成 | — |
| P2-7 | 每供应商最多 5 个模型 | 创建/更新时校验 | `settings_store.py`；`tests/test_settings_store.py::test_rejects_more_than_five_models` | 完成 | — |
| P2-8 | 模型级上下文/图片/协议/原生搜索 | 字段存储、路由、模型目录 | `settings_store.py`、`app.py`（`server_tool_models` 构建） | 完成 | 原生搜索勾选仅对 DeepSeek 主机生效（P6-5） |
| P2-9 | 思考档位 low/m/high/max 可编辑 | 每模型有序 `efforts` 数组；非法档位拒绝 | `settings_store.py`；`tests/test_settings_store.py::test_rejects_invalid_efforts` | 完成 | — |
| P2-10 | 子代理只读 / 完全权限 | read-only 工具白名单；full 不能再 `spawn_agent` | `runtime.py`；`tests/test_agents_runtime.py::test_read_only_child_cannot_write` | 完成 | — |

## P3 / IMG_9797 — 系统提示、工作区、设置、后台任务

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P3-1 | 系统提示注入系统/语言/日期 | 注入 OS、中文、当前日期 | `runtime.py:build_system_prompt` | 完成 | 代码实现，无专门测试 |
| P3-2 | 工作区可选、允许工作区外修改 | 创建会话时可传 `workspace`，后端校验必须为存在的绝对目录（否则 400）；文件工具接受绝对路径 | `app.py`、`tests/test_session_workspace_api.py` | 完成 | UI 侧工作区输入为路径字段，浏览器目录选择器拿不到绝对路径 |
| P3-3 | 可用 gh/cf、不阻断联网 | shell 无网络/命令白名单 | `tools/shell.py` | 完成 | 受宿主 DNS/凭据限制（P1-6） |
| P3-4 | 设置四项 + 总 token 消耗 | 供应商走既有 CRUD；`GET /api/settings/token-usage` 聚合本地保留的逐步 usage（按 run+step 去重、排除 mock） | `app.py`、`store.py`、`tests/test_local_token_usage.py` | 完成 | 基础偏好（语言/主题/指令）仍为前端本地；累计为本地已记录值，不是供应商账单 |
| P3-5 | 后台 Shell 启动/读取/停止 | `shell_start`、`shell_read`、`shell_stop`；增量读取 | `tools/shell.py`；`tests/test_tools.py::test_shell_foreground_and_background` | 完成 | 后台完成事件不含输出，需 `shell_read` |
| P3-6 | 后台/子代理结束唤醒 | 空闲则启动合成运行；运行中入 pending 注入 | `runtime.py:_on_shell_completed`、`_notify_parent` | 完成 | 无专门自动化测试；路径已接入 |

## P4 / IMG_9798 — Ultra-Agents-Team

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P4-1 | 默认挂载、主代理最多 8 子代理 | `spawn_agent` 常驻；`max_concurrent=8`；第 9 个拒绝 | `runtime.py`；`tests/test_agents_stress.py::test_eight_concurrent_children_and_ninth_rejected` | 完成 | 上限逻辑由 Runtime 自带 |
| P4-2 | 子代理列表与描述常驻所有代理上下文 | 主、子代理每次请求模型前刷新团队名册；包含主代理和运行中/空闲子代理，保留派工描述 | `runtime.py`、`tests/test_agents_runtime.py`、`tests/test_system_prompt.py` | 完成 | 已结束的代理保留在历史中，不列为可操作对象 |
| P4-3 | 代理间消息/提问/`@all`，非阻塞 | `send_agent_message`、`broadcast_agent_message`；运行中入注入队列 | `tools/agents.py`、`runtime.py` | 完成 | 广播只达活跃代理的原单测在 `tests/test_agents.py`，该死代码测试已删除，暂无替代单测 |
| P4-4 | 只列 running/idle；完成不可唤醒 | 列表过滤；已完成/已停止拒绝消息 | `runtime.py:list_agents`、`send_agent_message` | 完成 | 完成/停止代理拒收消息的原单测在 `tests/test_agents.py`，该死代码测试已删除，暂无替代单测 |
| P4-5 | 子代理参数：名字、描述、提示、权限 | `spawn_agent` 参数校验 | `tools/agents.py`；`tests/test_agents_runtime.py::test_spawn_agent_runs_child_and_notifies_parent`（合法参数端到端） | 完成 | 非法参数拒绝的原单测在 `tests/test_agents.py`，该死代码测试已删除 |

## P5 / IMG_9799 — Ultra code mode、实时差异、右栏

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P5-1 | Ultra code mode（Max 之上，API 仍传 max） | `effort=ultra` 持久化；传输 `max`；注入 Ultra 提示 | `runtime.py`；`tests/test_tool_loop.py::test_ultra_mode_maps_to_max_and_injects_prompt` | 完成 | — |
| P5-2 | 写入/修改差异实时刷新（`+29 −3`） | `file.changed` 带 `path`、`plus`、`minus`、`patch`、`trace_id` | `tools/files.py`、`runtime.py`；`tests/test_tools.py::test_write_edit_read_and_diff_stats` | 完成 | “每秒刷新”是前端职责 |
| P5-3 | 左/右栏、文件预览、快速索引 | 会话/事件数据可支撑 | `dist/*`（冻结） | 前端 | 不计后端；后端无只读工作区文件 REST，只有 `/api/files` 预览 |

## P6 / IMG_9800 — 预设供应商

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P6-1 | DeepSeek 预设 | `deepseek-flash`、`api.deepseek.com`、图片、low/high/max、原生搜索 | `providers/catalog.py`、`settings_store.py`；`tests/test_provider.py::test_deepseek_adapter_sends_thinking_and_reasoning_effort` | 完成 | — |
| P6-2 | OpenCode Go 五个模型 | 预设 5 个 + 实时 `/v1/models` | `providers/catalog.py`；`tests/test_provider.py::test_catalog_presets_match_the_handoff` | 完成 | 模型 ID 以目录为准 |
| P6-3 | Go 三个自定义参数 | 已发送自有 `User-Agent`、稳定会话 ID，并支持下发 `reasoning_effort` | [Go 文档](https://opencode.ai/v2/docs/console/go/)、`providers/openai_chat.py`、`tests/test_provider.py` | 降级 | 官方三条客户端使用要求不等于三个自定义参数；原稿中的第三个参数尚未确认 |
| P6-4 | Go 额度查询 | `GET /api/usage` 原样透传 `/v1/usage` | `app.py`（`GET /api/usage`）；`tests/test_local_token_usage.py`（非 Go 409 守卫） | 完成 | 仅 Go 模式；上游透传成功路径无测试 |
| P6-5 | 模型自带搜索（Go） | Go 无公开的模型原生搜索 API 契约，Budian 不挂载此能力；OpenCode 客户端独立托管搜索不等于 Go 模型原生搜索 | [Console Web Search](https://opencode.ai/docs/console/websearch/)、`tests/test_search.py::test_server_tools_are_not_added_for_mock_or_go` | 降级 | 需 DeepSeek Key 用 `web_search` / `web_fetch` |
| P6-6 | 图片理解（Base64） | data URL；PNG/JPEG/GIF/WebP；≤8 张、单张 ≤10 MB | `media.py`；`tests/test_media.py` | 完成 | — |

## P7 / IMG_9801 — 首页与输入框

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P7-1 | 输入框切换供应商/模型/思考档位 | 消息可覆盖 `model`/`effort`/`mode`；模型目录 API | `app.py`（`POST /api/sessions/{id}/messages`）、`docs/frontend-integration.md` §3.4 | 完成 | 供应商随所选模型路由，无独立的 per-message provider 字段 |
| P7-2 | 首页问候语、彩蛋、左侧栏、输入框布局 | `greeting.js` 按时段返回文案 | `dist/greeting.js`、`dist/app.js` | 前端 | 6:00–8:00 文案原图仍待补，前端用默认值 |

## P8 / IMG_9802 — 上下文详情、Goal、权限常驻

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P8-1 | 上下文详情：占用、缓存命中率、输出速度 | `context.updated` 带 `used_tokens`/`context_limit`/`percent`/`threshold`/`cache_hit_rate`/`cached_tokens`/`input_tokens`/`tokens_per_second`/`generation_ms`/`cost` | `runtime.py:_publish_context`；`tests/test_session_stats.py`；`tests/test_pr4_runtime_fixes.py::test_output_speed_uses_first_to_last_token_and_session_cache_rate` | 完成 | 缓存命中率=当前会话累计 cached_tokens/累计 input_tokens；输出速度=Σ带计时步的输出 token（`completion_tokens`，含 reasoning/thinking）/Σ`generation_ms`，只含首 token→末 token 的生成区间，TTFT/排队/工具执行不计；无计时的旧事件不兜底 |
| P8-2 | Goal 展开/修改/开始/停止/删除 | 模型工具 + 会话级 REST `POST /api/sessions/{sid}/goal`；pause 不取消在途运行；8892 真实页面实测 暂停/继续/结束，chip 与面板状态同步 | `tools/state.py`、`app.py`、`tests/test_goal_api.py` | 完成 | 事件序列：goal.updated active→paused→active→deleted（source=user） |
| P8-3 | 权限常驻、完全权限标红 | 会话 `mode` 字段；PATCH 可切换 | `app.py`（`PATCH /api/sessions/{id}`） | 前端 | 配色/常驻位置属前端 |

## P9 / IMG_9803 — 状态气泡、流式 CoT、消息队列

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P9-1 | Goal 用时、状态气泡、本轮 `+19 −2` | 事件带 `created_at`/`ended_at`、`duration_ms`、`plus`/`minus` | `runtime.py`、`store.py`、`tools/files.py` | 完成 | 计时展示由前端计算 |
| P9-2 | 思考流式展示（灰色小字、5 行、可滚动） | 供应商公开 reasoning 以瞬时事件流式推送；UI “思考中 N 秒”可展开实时文本；不写入事件库；Go 适配器转发 `reasoning_effort`，Gemini 等模型也能返回推理 | `runtime.py`、`dist/app.js`、`dist/api-bridge.js`；真实 Go 浏览器验证 | 完成 | 仅公开推理通道；隐藏 CoT 不返回也不展示 |
| P9-3 | 运行中追加消息、下一步发出、撤回 | 202 入队；FIFO；撤回/清空；成功完成后自动取下一条；UI 以“插话”气泡展示并可立即发送（实测：run.cancelled → user.message → run.started → run.completed） | `queue.py`、`app.py`、`dist/app.js`、`dist/api-bridge.js`；`tests/test_queue.py`（8）、`tests/test_api.py::test_message_sent_while_running_is_queued_and_then_sent` | 完成 | 队列内存态，重启丢失；失败/取消不自动抽取 |

## P10 / IMG_9804 — 工具折叠与展开

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P10-1 | 工具折叠摘要、写入/修改高亮、Shell 展开 | 事件已带 `step`、工具名、`plus`/`minus`、`patch`、`output`、`duration_ms` | `runtime.py` 事件目录、`tools/files.py`、`tools/shell.py` | 前端 | 折叠状态/5 行滚动/配色属前端；后端数据足够 |

## P11 / IMG_9805 — 完整三栏形态

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P11-1 | 左栏会话管理、快速索引、任务 3/8、右栏子代理 | 会话 CRUD/置顶/归档；事件回放；`plan.updated`/`goal.updated`/`agent.*` | `app.py`、`tests/test_api.py`、`tests/test_store.py` | 前端 | 布局、拖动、浮窗属前端；后端提供数据 |

## P12 / IMG_9806 — 模型提问、启动、重试

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P12-1 | 多问题卡片 A/B/C + 用户补充 | `questions[]`；每题 `options` + `allow_custom`；部分作答 | `questions.py`；`tests/test_questions.py::test_multiple_questions_and_custom_answer` | 完成 | 非法 answers 可能 500，前端应先本地校验 |
| P12-2 | 提问非阻塞，答完下一轮通知 | 工具立即返回 `pending`；回答注入下一工具轮或唤醒新运行 | `tools/ask.py`、`runtime.py`；`tests/test_questions.py::test_ask_user_tool_returns_pending_without_blocking`、`tests/test_api_m1.py::test_question_answer_injects_at_next_tool_round` | 完成 | 取消运行时问题静默移除，不发 `question.timeout` |
| P12-3 | 网络异常自动重试 5 次 × 5 秒 | 仅首 chunk 前重试；401/403 不重试 | `providers/retry.py`；`tests/test_provider.py::test_retry_stops_after_first_emitted_chunk` | 完成 | — |

## P13 / IMG_9807 — 供应商与模型配置

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P13-1 | 供应商表单、查看 Key、删除、关闭 | providers CRUD；`GET /api/providers/{id}/key`；enabled 开关 | `app.py`、`settings_store.py`；`tests/test_api_m1.py::test_provider_api_crud_and_secret_isolation` | 完成 | Key 只在 PUT 出现；响应不回显；不写日志 |
| P13-2 | 模型配置：名称、上下文、多模态、原生搜索 | `ModelConfig` 字段与校验 | `settings_store.py`；`tests/test_settings_store.py` | 完成 | `native_search` 对 Go 不生效（P6-5） |
| P13-3 | 高级思考档位增删/排序 | 有序 `efforts` 数组整体保存；非法值拒绝 | `settings_store.py`；`tests/test_settings_store.py::test_rejects_invalid_efforts` | 完成 | 拖动排序是前端交互 |
| P13-4 | “前往供应商获取 API Key” | 预设展示 | `dist/settings-page.js` | 前端 | 不计后端 |

## P14 / IMG_9808 — 模型配置、小蓝、引导、子代理标识

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P14-1 | 模型名与上下文窗口可修改 | 同上，providers PUT 整体更新 | `settings_store.py`、`app.py`（`PUT /api/providers/{id}`） | 完成 | — |
| P14-2 | 小蓝动画、引导页、用户协议 | 静态资源与前端流程 | `dist/app.js`、`dist/assets/` | 前端 | 不计后端 |
| P14-3 | 子代理标识与名字 | `agent.spawned` 带 `name`/`description`/`permission` | `runtime.py`（`agent.spawned` 写入）；`tests/test_agents_runtime.py::test_spawn_agent_runs_child_and_notifies_parent` | 完成 | — |

## P15 / IMG_9809 — 引导顺序

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P15-1 | loading → 协议 → 添加 API → 首页，逐个显示 | 前端 onboarding 状态机；后端 providers API 承接保存 | `dist/app.js`（`onboardingStep`）、`app.py`（`PUT /api/providers/{id}`） | 前端 | 不计后端 |

## P16 / IMG_9810 — 子代理 UI、远程控制

| # | 需求 | 实现 | 证据 | 状态 | 缺口/说明 |
| --- | --- | --- | --- | --- | --- |
| P16-1 | 主对话子代理卡片、运行时长、右栏回复 | `agent.spawned/completed/failed/killed`；子会话事件回放 | `runtime.py`、`app.py`（`/ws/sessions/{id}`） | 前端 | 卡片/时长展示属前端；后端事件齐全 |
| P16-2 | 远程控制（实验性，URL code） | 后续按用户要求改为局域网共享：复用同一 8787 服务，`XXX-XXX` 6 位动态配对码；默认最多 3 台在线，可断开/记住设备/取消免配对；未配对访问配对页面或 API 均被门禁拦截；实现 `/api/remote*`、`/lan-pair` 与共享工作区列表；可选 `--https` 内网 CA | `app.py`、`lan_share.py`、`lan_tls.py`、`tests/test_lan_share.py`、`tests/test_lan_tls.py`、`dist/remote-control.js` | 完成 | 默认 HTTP 并在 UI 警告；启用内网 CA HTTPS 时提示安装/信任 CA；本机专属管理接口对已配对局域网客户端仍为 403 |

## 复验方式

```sh
cd backend
sh scripts/test.sh            # .venv/bin/python -m pytest -q
sh scripts/test.sh -k goal    # 只跑 Goal 相关
sh scripts/run-dev.sh         # 离线 mock，http://127.0.0.1:8787
```

- 测试数：**265 passed**（2026-11-29 实测）。若代码继续变化，以 `sh scripts/test.sh` 输出为准。
- 真实模型联调：DeepSeek / OpenCode Go 的真实文本与工具调用记录见 `README.md`；本文未重新发起付费请求。
- 未验证项：真实生产流量下的长期压缩/并发稳定性；局域网共享在真实多台物理设备上的长期稳定性仍需实机验证。
- UI 验收：审批/提问贴底卡、思考展示、插话、轨迹顺序已在真实浏览器（离线 fixture）逐项实测；真实 OpenCode Go 联调见 README/HANDOFF。
