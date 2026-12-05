# BuDian Harness 交付验收矩阵

> 验收对象：`/root/workspace/budian-harness` 分支 `deliver/integration`，HEAD `b953d57`（2026-12-05 16:20，工作树干净）。
> 需求基线：`prd/budian-prd-2026-12-05/PRD.md`（18 章 / 282 行）、`original_prd/` 16 页手写原稿（IMG_9795–IMG_9810 = P01–P16）、用户 2026-12-05 裁定（`prd/organized/03-冲突与裁定.md`、`16-PRD勘误与执行口径.md`）。
> 验收时间：2026-12-05 16:05–16:25（Asia/Shanghai）。
> 纪律：本文只写实测/读码可核验的事实；未验证写「未验证」，不以审计结论或「预计已完成」充当证据。

## 0. 验收基线与方法

| 项 | 事实 |
|---|---|
| 后端测试 | `cd backend && .venv/bin/python -m pytest -q -p no:cacheprovider` → **306 passed, 1 xfailed, 2 warnings in 31.78s**（2026-12-05 16:22 实测） |
| 后端实测 | mock 运行时 `budian-harness --mock --data-dir docs/_acc/runtime --port 8798/8799`；`GET /api/health` → `{"ok":true,"provider":"mock","compact_threshold":0.85}`；`GET /api/models` → 5 个 Go 模型 |
| UI 实测 A | 自写 Playwright 探针 `docs/_acc/e2e1.js`–`e2e4.js`（Chromium 133），截图 `docs/evidence/01-31*.png`、原始断言 `docs/_acc/e2e*.json` |
| UI 实测 B | 仓库脚本 `backend/scripts/e2e-ui.mjs`（Playwright）→ **49/50 断言通过，5/6 步骤 PASS**；失败步骤为移动端 390×844（scrim 被侧栏拦截）；证据 `docs/evidence/e2e-ui/`（JSON + 7 图） |
| 静态核对 | 对 backend/`dist` 逐项 grep/read，行号见各条「实现位置」 |
| 未覆盖 | 无真实 DeepSeek/OpenCode Go Key：真实请求、图片、工具调用、额度接口均未联调；视觉审美与「做精做好」类主观项无法自动判定 |

## 1. 状态判定

- **通过**：有测试或实测证据，行为/文案符合 PRD 或用户裁定。
- **部分**：主路径可用，但存在明确偏差（缺字段、文案不符、只覆盖部分场景、仅代码可用而 UI 未接）。
- **未实现**：代码中无对应实现，或实现为占位。
- **未验证**：有实现但缺乏有效端到端证据（如真实供应商、需人工操作/观感）。

## 2. PRD 第 1–6 章

| 编号 | 需求（PRD 行号） | 实现位置 | 验证方式 | 状态 | 证据 |
|---|---|---|---|---|---|
| A-01 | §1 作为 DScode 直接替代品、极简主义（PRD:9） | `dist/index.html:1-88`、`dist/ui.css` | 浏览器实测首页/对话/设置 | 通过 | 截图 `evidence/04-home.png`、`15-home-page.png`；页面无多余装饰，三栏+composer |
| A-02 | §1 尽可能轻量但不砍功能（PRD:9） | 后端 31 个工具（实测枚举）、`dist/*.js` 共约 7.8k 行 | 运行 `default_registry` 枚举 | 通过 | 31 tools：`ask_user,block_goal,broadcast_agent_message,complete_goal,delete_goal,edit_file,edit_goal,install_skill,kill_agent,list_agents,list_dir,pause_goal,read_file,read_history,read_image,read_skill,resume_goal,search_history,send_agent_message,set_goal,shell,shell_read,shell_start,shell_stop,spawn_agent,start_goal,update_plan,wait,web_fetch,web_search,write_file` |
| A-03 | §2 写/改/查看文件与图片（PRD:13） | `backend/budian_harness/tools/files.py:1-220`、`tools/image.py` | `pytest`；API 实测 | 通过 | `test_tools.py::test_write_edit_read_and_diff_stats`、`test_files_api.py::test_file_preview_serves_images_and_text`、`test_runtime_extra.py::test_read_image_adds_multimodal_tool_message` |
| A-04 | §2 Shell 直接继承系统 CLI、保留警示态（PRD:14） | `tools/shell.py:59-129,255-300` | `pytest`；读码 | 通过 | `test_tools.py::test_shell_foreground_and_background`；`sensitive=True`（shell.py:269,307）触发审批 |
| A-05 | §2 等待工具最长 15 分钟、描述写「一般不超过 1 分钟」（PRD:15） | `tools/shell.py:394-410`（`minimum 0/maximum 900`，description「最长 15 分钟；一般不要超过 1 分钟」） | `pytest` | 通过 | `test_acceptance_history_shell.py::test_wait_and_shell_timeout_caps_are_900_seconds`、`test_tools.py::test_wait_tool_clamps` |
| A-06 | §2 写 Plan、待办（PRD:16） | `tools/state.py`（`update_plan`）、`dist/app.js:1005-1030` | `pytest`；截图 | 通过 | `test_state_tools.py::test_update_plan_emits_normalized_items`；截图 `19-status-preview.png`（To Do 面板） |
| A-07 | §2 写入/修改/开始/结束/受阻 目标（PRD:17） | `tools/state.py`、`app.py:600-640`、`dist/app.js:733-800` | `pytest`；API 实测 | 通过 | `test_goal_api.py`(11 项)、`test_goal_actions.py`(5 项)、`test_state_tools.py::test_goal_lifecycle_create_edit_start_block` |
| A-08 | §2 问用户：直接提问、ABC 预设+自补、多问题（PRD:18） | `backend/budian_harness/questions.py:52-221`、`tools/ask.py` | `pytest` | 通过 | `test_questions.py`(11 项，含 `test_multiple_questions_and_custom_answer`) |
| A-09 | §2 派发子代理，一次最多 8 个（PRD:19） | `backend/budian_harness/agents.py:82,121-124`、`tools/agents.py:17-47` | `pytest`；UI 实测 | 通过 | `test_agents_stress.py::test_eight_concurrent_children_and_ninth_rejected`、`test_agents.py::test_spawn_rejects_ninth_active_agent_per_session`；mock 演示实跑：`evidence/30-delegation-done.png` |
| A-10 | §2 给代理发消息、代理可回主代理、主代理看到回复（PRD:20） | `tools/agents.py:56-153`、`agents.py:140-260` | `pytest`；UI 实测 | 通过 | `test_agents.py::test_message_to_running_agent_is_queued`、`test_agents_runtime.py::test_spawn_agent_runs_child_and_notifies_parent`；`evidence/30` 显示子代理回复回传 |
| A-11 | §2 Kill 子代理（PRD:21） | `tools/agents.py`（kill_agent）、`agents.py` | `pytest` | 通过 | `test_agents.py::test_kill_marks_terminal_and_emits_once` |
| A-12 | §2 模型自带搜索（PRD:22） | `backend/budian_harness/search.py`、`tools/web.py` | `pytest` | 通过 | `test_search.py`(6 项，含 `test_native_server_tools_are_added_for_deepseek`) |
| A-13 | §2 后台 Shell / 停止 / 读取（PRD:23、26） | `tools/shell.py:300-410`（`shell_start/shell_read/shell_stop`） | `pytest` | 通过 | `test_acceptance_history_shell.py::test_background_shell_tool_lifecycle`、`test_runtime_extra.py::test_background_shell_completion_wakes_idle_session` |
| A-14 | §2 搜索历史、读取历史（PRD:24） | `tools/history.py:11-65` | `pytest` | 通过 | `test_acceptance_history_shell.py::test_search_history_returns_event_ids_and_respects_limit`、`test_read_history_honours_session_boundary_and_trace_ids` |
| A-15 | §3 UI 用 Web、后端用 Python（PRD:30） | `dist/`（静态 UI）+ `backend/budian_harness`（FastAPI） | 实测：后端挂载 `../dist` 并跑通 | 通过 | `app.py` 前端挂载；E2E 探针 `docs/_acc/e2e1.js` 全流程无 console error |
| A-16 | §3 自动读取工作区 `Agents.MD` 并注入（PRD:30） | `runtime.py:98-111`（5 种大小写文件名）、`:173-175` 注入 | 读码 | 通过 | 代码证据；无直接单测（`test_system_prompt.py` 只覆盖 roster） |
| A-17 | §3 系统提示注入当前系统、语言、日期（PRD:30） | `runtime.py:150-160`（`platform.system()`、`当前语言：中文（简体）`、`当前日期`） | 读码；实测 `/api/sessions/{id}/messages` 投影 | 部分 | 系统/日期来自运行环境；语言硬编码「中文（简体）」，设置页语言不进入提示（见 A-81） |
| A-18 | §3 两个权限 Mode：替我审批 / 完全权限（PRD:32） | `permissions.py:35-95`、`dist/app.js:1116,1294` | `pytest`；UI 实测 | 部分 | 模式切换与「完全权限」橙色可用（`evidence/17-after-run.png`）；**名称仍是「持续审批」**，PRD 要求「替我审批」（复现：`grep -n 替我审批 dist/*.js` = 0） |
| A-19 | §3 替我审批：敏感工具前弹工具名+参数，三选项「允许 / 允许并不再询问 / 不允许（单次）」（PRD:34） | `permissions.py:69-95`（payload 含 tool/arguments/options）、`dist/api-bridge.js:1759-1762` | `pytest`；UI 读码 | 通过 | `test_acceptance_approvals.py`(5 项：单次允许不记忆、allow_always 记忆、deny 阻断、full 跳过)；UI 三态文案逐字一致 |
| A-20 | §3 完全权限：不限制任何功能，包括联网（PRD:36） | `permissions.py:69-70`、`dist/app.js:1116` | `pytest`；截图 | 通过 | `test_acceptance_approvals.py::test_full_permission_mode_skips_approval_entirely`；`17-after-run.png` 显示橙色「完全权限」及小字含联网 |
| A-21 | §3 模型可自行装/用 Skill，用户也可装，要给 Agents 接口（PRD:38） | `backend/budian_harness/skills.py`、`tools/skill.py`、`app.py` `/api/skills` | `pytest` | 通过 | `test_skills.py`(22 项)、`test_api_m1.py::test_skill_api_install_list_get_delete`、`test_mcp` 无；Agent 侧 `install_skill` + `read_skill` 已注册 |
| A-22 | §3 工作区可选择文件夹（PRD:40） | `app.py:434-450`、`dist/api-bridge.js`（工作区切换） | `pytest`；UI 实测 | 通过 | `test_session_workspace_api.py`(8 项)；`evidence/15-home-page.png` 工作区 chip「不点 AI」 |
| A-23 | §3 工作区可创建文件夹（PRD:40） | 无 | `pytest`；读码 | 未实现 | `app.py:441-446` 对不存在目录返回 400「workspace 目录不存在」；`test_session_workspace_api.py::test_create_session_rejects_missing_directory` 反证 |
| A-24 | §3 允许工作区外修改（PRD:40） | `tools/files.py:11-23`（相对路径落工作区、绝对路径直接使用，无越界校验） | 读码；`pytest` | 通过 | 代码证据；`test_mentions.py::test_unknown_and_escaping_tokens_are_unresolved` 仅限制 `@` 引用，不限制文件工具绝对路径 |
| A-25 | §3 可用 gh/cf cli、不能阻止联网和唤起浏览器（PRD:40） | Shell 继承宿主 CLI（`tools/shell.py:69-78` 无网络限制） | 读码；实测 shell | 通过 | 后端无网络/命令白名单；`test_acceptance_history_shell.py::test_foreground_shell_tool_reports_completion_event` |
| A-26 | §3 给 Agents 详细文档指引、软件按需装（PRD:42） | `docs/prompt-design.md`（本提交新增）、工作区 `AGENTS.md` 注入 | 读码 | 部分 | 文档已入仓并由 A-16 注入；「软件按需装」依赖模型自行 shell，无产品级引导页 |
| A-27 | §4 上下文 85% 自动触发压缩（PRD:46、68、282） | `backend/budian_harness/config.py:54`（默认 0.85）、`context.py:553`、`runtime.py:290,327,979-980` | `pytest`；API 实测 | 通过 | `test_acceptance_compaction.py::test_default_threshold_is_085_and_boundary_is_exact`、`::test_runtime_auto_compaction_fires_at_85_percent`；`/api/health` 返回 `"compact_threshold":0.85` |
| A-28 | §4 确定性轨迹压缩而非自然语言摘要（PRD:46） | `context.py:1-621`（`compact_events`/`_build_summary`） | `pytest`；读码 | 通过 | `test_compaction_stress.py`(3 项)、`test_acceptance_compaction.py::test_compaction_trace_ids_read_back_original_events` |
| A-29 | §4 按原始时间顺序保留用户消息/思考时长/工具调用/文件修改统计/命令状态/回答（PRD:48-56） | `context.py:233-528`、`store.py`（追加式事件） | `pytest` | 通过 | `test_acceptance_compaction.py::test_retention_window_keeps_recent_turns_and_truncates_old_results`、`test_compaction_stress.py::test_compaction_reduces_long_trajectory_without_mutating_history` |
| A-30 | §4 文件修改统计 `+15 -3` 形态（PRD:53） | `context.py:420-441`（`_describe_file_change`） | `pytest` | 通过 | `test_tools.py::test_write_edit_read_and_diff_stats`；事件 `file.changed` 含 added/removed |
| A-31 | §4 长结果截断并附原始轨迹 ID 可回读（PRD:58） | `context.py:82-83`（`[trace:<id>]`）、`tools/history.py` | `pytest` | 通过 | `test_acceptance_compaction.py::test_compaction_trace_ids_read_back_original_events`、`test_acceptance_history_shell.py::test_read_history_honours_session_boundary_and_trace_ids` |
| A-32 | §4 永久保留区不参与压缩、原始历史不删除（PRD:58、62） | `context.py:474-528`（Goal/Plan 固定进摘要）、`store.py`（append-only） | `pytest` | 通过 | `test_context.py::test_latest_goal_and_plan_are_pinned_into_summary`、`test_api_m1.py::test_manual_compaction_endpoint_keeps_original_history` |
| A-33 | §4 新增 `search_history` / `read_history` 工具（PRD:60） | `tools/history.py:11,42` | `pytest` | 通过 | `test_tools.py::test_history_search_and_read` |
| A-34 | §4 只改模型上下文、不删原始历史（PRD:62） | `store.py`、`context.py` | `pytest` | 通过 | 同上 `test_manual_compaction_endpoint_keeps_original_history` |
| A-35 | §4 压缩率/任务恢复准确率/长期表现未验证（PRD:62） | — | — | 未验证 | 现有测试只验证结构保留与稳定重复压缩，未测真实恢复准确率 |
| A-36 | §5 `/plan` 计划模式：调查、写 `plan.md`、批准或修改（PRD:66） | `runtime.py:505-520`（plan_mode 提示）、`app.py` 快捷命令、`dist/app.js:1191-1203` | `pytest`；读码 | 通过 | `test_api_m1.py::test_slash_commands_plan_goal_compact`；UI 计划批准/修改按钮见 app.js |
| A-37 | §5 `/goal` 显示在输入框上方，可展开/修改/开始/停止/删除（PRD:67） | `app.js:643-800`、`app.py:600-640` | `pytest`；UI 读码 | 部分 | `test_goal_actions.py` 全通过；UI 目标面板含修改/暂停/结束，输入框上方 goal chip 有代码（app.js:681-690），真实 goal 未在 E2E 中创建 |
| A-38 | §5 压缩命令用英文（PRD:68） | `dist/app.js:1213`（`/compact`）、`runtime.py` 快捷命令 | UI 实测 | 部分 | `evidence/08-slash-menu.png` 显示 `/plan /goal /compact`；英文满足，但 `16` 号口径要求「不得默认 `/compact`」，命令名仍属待确认（Q2） |
| A-39 | §5 `@` 可引用会话中文件或已安装 Skill（PRD:69） | `runtime.py:414-431`（`resolve_mentions` 注入）、`tools/mentions.py`、`dist/app.js:1483-1510` | `pytest`；UI 实测 | 通过 | `test_api_m1.py::test_skill_is_injected_and_readable_by_agent`、`test_mentions.py`(7 项)；`evidence/09-at-menu.png` |
| A-40 | §5 结束目标二次确认（第一次返回自查，第二次才结束）（PRD:71） | `tools/state.py`（complete_goal 二次调用）、`runtime.py` | `pytest` | 通过 | `test_state_tools.py::test_complete_goal_requires_second_call` |
| A-41 | §6 支持 OAI 与 ANT 协议（PRD:75） | `providers/openai_chat.py`、`openai_responses.py`、`anthropic_messages.py`、`router.py` | `pytest` | 部分 | 三族适配器实测通过（`test_extra_adapters.py`）；UI 供应商协议选项为「按模型自动/OpenAI Chat/OpenAI Responses/Anthropic Messages」，PRD 的「OAI/ANT」命名未落地（`evidence/11-settings-model.png`） |
| A-42 | §6 预设 DeepSeek、OpenCode Go（PRD:75） | `providers/catalog.py:74-88`（DeepSeek）、`:9-72`（Go 5 模型） | `pytest`；API 实测 | 通过 | `test_provider.py::test_catalog_presets_match_the_handoff`；`/api/providers` 实测返回 deepseek、opencode-go |
| A-43 | §6 可新增自定义供应商（名称/URL/Key/Model）（PRD:75） | `settings_store.py`、`dist/settings-page.js:18,80-100` | `pytest`；UI 实测 | 通过 | `test_settings_store.py::test_crud_roundtrip_and_reload`；`evidence/12-add-provider.png`（DeepSeek/OpenCode Go/自定义供应商） |
| A-44 | §6 每供应商最多 5 个模型（PRD:77） | `settings_store.py`（`rejects_more_than_five_models`）、`app.py` | `pytest`；UI 实测 | 通过 | `test_settings_store.py::test_rejects_more_than_five_models`；UI 模型区显示「模型 · 1/5」 |
| A-45 | §6 自填上下文长度（自定义 / 1M）（PRD:77） | `dist/app.js:1160-1170`（`上下文窗口` 数字输入）、`settings_store.py` | `pytest`；UI 实测 | 通过 | `evidence/25-model-dialog.png` 上下文窗口 `1048576` 可编辑 |
| A-46 | §6 勾选是否支持图片（Base64 传入）（PRD:77） | `media.py:1-124`、`runtime.py` | `pytest` | 通过 | `test_media.py`(13 项)、`test_api_m1.py::test_image_message_is_encoded_for_the_model` |
| A-47 | §6 模型级协议勾选（ANT / OAI）（PRD:77） | `dist/app.js:1160-1166`（模型协议下拉）、`catalog.py` 每模型 protocol | UI 实测 | 通过 | `evidence/26-model-dialog-advanced.png`；后端按 `api` 路由（`test_router.py::test_default_opencode_models_use_per_model_protocols`） |
| A-48 | §6 默认不能关闭思考，预设 Low/Medium/High/Max，可改（PRD:79、146） | `dist/app.js:1155-1170`（档位 chips + 自定义添加）、`settings_store.py` | UI 实测；`pytest` | 部分 | 档位 chips/添加输入存在（`evidence/26`），但 Playwright 读取 chips 文本为空（`e2e3.json`），排序拖拽未实测；后端拒非法档位（`test_settings_store.py::test_rejects_invalid_efforts`） |
| A-49 | §6 DeepSeek 预设：Chat(OAI)、`api.deepseek.com`、`deepseek-flash`、原生搜索、图片、原因 low/high/max（PRD:83-87） | `catalog.py:74-88` | `pytest` | 通过 | `test_provider.py::test_deepseek_catalog_normalization`、`::test_deepseek_adapter_sends_thinking_and_reasoning_effort`；`/api/providers` 实测 model=deepseek-flash、base_url=api.deepseek.com |
| A-50 | §6 DeepSeek 原生搜索需在系统提示说明（PRD:89） | `search.py`（server tools）、`runtime.py` 提示 | `pytest`；读码 | 部分 | `test_search.py::test_native_server_tools_are_added_for_deepseek` 证明工具注入；未见「在系统提示中说明原生搜索」的专门文本断言 |
| A-51 | §6 OpenCode Go 5 个模型与思考等级（PRD:95-103） | `catalog.py:9-72` | `pytest` | 通过 | `test_provider.py::test_catalog_presets_match_the_handoff`；5 个 ID：`deepseek-v4.1-flash/glm-5.3/kimi-k3.1-pro/claude-haiku-5-5/gpt-6-luna` |
| A-52 | §6 Go 三族协议按模型路由（PRD:75、C11） | `router.py`、`opencode_go.py`、三适配器 | `pytest` | 通过 | `test_opencode_go_routing.py`(3 项)、`test_router.py`(12 项) |
| A-53 | §6 Go 设置专属额度区：5 小时 / 7 天 / 30 天 + 重置时间（PRD:105） | `dist/model-picker.js:225-238`（5h 窗口/周额度/月额度 + resetsAt）、`app.py:780-797`（GET `/v1/usage`） | 读码；UI 读码 | 部分 | UI 三窗口与重置时间字段存在；真实额度接口未联调（mock 下 `/api/usage` 返回 409，属预期） |

## 3. PRD 第 7–14 章

| 编号 | 需求（PRD 行号） | 实现位置 | 验证方式 | 状态 | 证据 |
|---|---|---|---|---|---|
| A-54 | §7 `Ultra-Agents-Team` 默认挂载、协作策略常驻提示（PRD:109） | `backend/budian_harness/prompt_guidance.py:99-119`（`DELEGATION_POLICY` 每次注入） | 读码；`pytest` | 通过 | `build_guidance` 对主代理恒追加 DELEGATION_POLICY；`test_tool_loop.py` 系统提示断言 |
| A-55 | §7 子代理两种权限：只读 / 完全权限（PRD:111） | `runtime.py:499-512`（READ_ONLY_TOOLS）、`agents.py` | `pytest` | 通过 | `test_agents_runtime.py::test_read_only_child_cannot_write`；`test_agents.py::test_spawn_validates_name_and_permission` |
| A-56 | §7 主代理一次启动 8 个子代理（PRD:113） | `agents.py:82,121-124` | `pytest` | 通过 | `test_agents_stress.py::test_eight_concurrent_children_and_ninth_rejected` |
| A-57 | §7 子代理列表与描述常驻所有代理上下文（PRD:113） | `runtime.py:114-139`（`_format_agent_roster`）、`test_system_prompt.py` | `pytest` | 通过 | `test_system_prompt.py::test_agent_roster_is_injected_into_system_prompt`、`test_agents_runtime.py::test_live_roster_refreshes_in_parent_and_child_tool_rounds` |
| A-58 | §7 任意代理可向指定代理提问；运行中下一工具轮通知，空闲则唤醒（PRD:115） | `agents.py:140-260`、`runtime.py` | `pytest` | 通过 | `test_agents.py::test_message_to_idle_agent_wakes_it`、`::test_event_and_wake_order`、`test_agent_user_api.py`(2 项) |
| A-59 | §7 任意代理可 `@all`，可忽略或回复（PRD:117） | `tools/agents.py`（broadcast_agent_message）、`agents.py` | `pytest` | 通过 | `test_agents.py::test_broadcast_reaches_only_active_others` |
| A-60 | §7 只有运行中的子代理和主代理在列表；已完成不可唤醒（PRD:119） | `agents.py`、`test_agents.py` | `pytest` | 通过 | `test_agents.py::test_completed_and_killed_agents_cannot_receive_messages`、`::test_list_agents_filters_and_unknown_ids` |
| A-61 | §7 子代理参数：名字、描述、提示，名字由主代理命名（PRD:123） | `tools/agents.py:25-35`（required name/description/prompt） | `pytest`；UI 实测 | 通过 | `test_agents.py::test_spawn_record_and_event`；`evidence/30-delegation-done.png`（调研子代理） |
| A-62 | §7 子代理/后台 Shell 结束：空闲唤醒、运行中下一轮通知（PRD:125） | `runtime.py`、`agents.py` | `pytest` | 通过 | `test_agents.py::test_event_and_wake_order`、`test_runtime_extra.py::test_background_shell_completion_wakes_idle_session` |
| A-63 | §7 消息非阻塞：A 发消息后继续干活，B 执行工具后再回复（PRD:121） | `tools/agents.py:56-80`（描述「非阻塞」）、`runtime.py` | `pytest` | 通过 | `test_agents.py::test_message_to_running_agent_is_queued` |
| A-64 | §8 设置必须是完整独立页面，非浮窗/弹窗/模态（PRD:129） | `dist/index.html:70-73`（`#settingsPage`）、`dist/settings-page.js:110-141` | UI 实测 | 通过 | `evidence/10-settings-basic.png`、`11-settings-model.png`（整页，无 dialog 遮罩） |
| A-65 | §8 设置页提供返回首页入口（PRD:129） | `dist/index.html:71`、`settings-page.js:110-141` | UI 实测 | 通过 | `evidence/10` 左上「返回工作区」；e2e1 实测点击后 `#app` 恢复可见 |
| A-66 | §8 设置仅四类：基础 / 模型 / Agents / 关于（PRD:131-136） | `settings-page.js:104-107` | UI 实测 | 通过 | `e2e1.js` 读取 `.settings-nav` → `基础 / 模型 / Agents / 关于` |
| A-67 | §8 模型处显示共消耗 Tokens（PRD:138） | `settings-page.js:66`、`app.py:775`（`/api/settings/token-usage`） | UI 实测；API 实测 | 通过 | `evidence/11-settings-model.png` 文案「共消耗 Tokens」；`/api/settings/token-usage` → `{"total_tokens":0,...}` 200 |
| A-68 | §8 预设与自定义供应商 UI/配置整合在设置页（PRD:140） | `settings-page.js:18,80-100`、`api-bridge.js:2268+` | UI 实测 | 通过 | `evidence/11`（DeepSeek / OpenCode Go 列表 + 添加供应商） |
| A-69 | §8 供应商标签旁三点菜单：删除、关闭使用（PRD:140） | `settings-page.js`（provider-row-menu） | 读码 | 部分 | 三点菜单入口存在；删除/启用接口在 `api-bridge.js:2359-2400`，未做 UI 实测 |
| A-70 | §8 添加供应商：预设（DeepSeek/OpenCode）或自定义（PRD:142） | `settings-page.js:18` | UI 实测 | 通过 | `evidence/12-add-provider.png`（DeepSeek 预设 / OpenCode Go 预设 / 自定义供应商） |
| A-71 | §8 供应商设置：名称、协议、Base URL、API Key（可查看）、模型、添加模型、取消、保存（PRD:142） | `settings-page.js:88-100`、`app.js:1140-1160` | UI 实测 | 通过 | `evidence/11` 表单字段齐全；「眼睛」查看 Key 代码 `settings-page.js:94-95,300-310` |
| A-72 | §8 预制供应商显示「前往供应商获取 API Key」链接（PRD:142） | `settings-page.js:97` | UI 实测 | 通过 | `e2e1` 设置页文本含「前往供应商获取 API Key ↗」 |
| A-73 | §8 模型列表显示模型名、上下文窗口，提供修改、删除（PRD:142） | `settings-page.js:100-110`、`app.js:1150-1152` | UI 实测 | 部分 | 列表显示模型名 + 设置/删除；**上下文窗口只在模型弹窗内显示，列表行不显示**（`evidence/11`） |
| A-74 | §8 添加/修改模型弹窗：Model Name、上下文窗口、图片理解、原生搜索、高级配置、取消/保存（PRD:144-146） | `app.js:1160-1170`、`settings-page.js:182-190` | UI 实测 | 通过 | `evidence/25-model-dialog.png` 字段逐项可见 |
| A-75 | §8 高级配置：思考档位可增、删、拖动、排序（PRD:146） | `app.js:1165-1170`（chips + delete-effort + drag）、`app.js:1595-1598`（drag 排序） | 读码 | 部分 | 结构存在（`evidence/26-model-dialog-advanced.png`），Playwright 读取 chips 文本为空，拖拽排序未实测 |
| A-76 | §8 基础：语言、主题（黑白）、自定义指令（PRD:133） | `settings-page.js:157` | UI 实测 | 部分 | 主题三选（跟随系统/浅色/深色）可用；语言仅改标记（「界面译文尚未接入」）；自定义指令「仅在本页会话中保留草稿，不会传入后端系统提示」 |
| A-77 | §9 文件拖到对话页松手自动 @（PRD:150） | `dist/app.js:1564-1590`（dragover/drop 生成 `@name`） | UI 实测（合成 drop） | 部分 | `e2e3` 实测 `#prompt` 值变为 `@demo-note.txt`；但未生成引用 chip，且 `#references` 为空 |
| A-78 | §9 选中模型输出（非工具/思考）加入输入框引用（PRD:152） | `app.js:519-525`（mouseup → 引用 chip） | 读码 | 部分 | 代码路径存在（`#references` 渲染「引用」chip）；未做真实选中 E2E |
| A-79 | §9 模型回复中 @ 出来的文件用粗体显示（PRD:152） | `dist/ui.css:92`（`.inline-file{font-weight:680}`）、`app.js:190-200` | 读码 | 通过 | 代码证据；`e2e2` 回复中文件渲染为 `.inline-file` |
| A-80 | §9 写入/修改的代码差异实时刷新（每秒）（PRD:154） | 无秒级增量实现 | 读码；`grep` | 未实现 | 后端只在工具完成时发 `file.changed`；`grep -rn setInterval dist/app.js` 只命中运行时长计时，无 diff ticker；`test_acceptance_*` 无该用例 |
| A-81 | §9 右栏修改文件显示本次修改：加绿、减红（PRD:156） | `dist/ui.css:182-184`（`.diff-line.add/.del`）、`app.js:388-400` | 读码 | 通过 | CSS 绿/红背景；`renderFileDiff` 输出 add/del 行 |
| A-82 | §9 文档预览（如模型 @ 文件）不高亮、预览全文（PRD:156） | `app.js:434-437`、`api-bridge.js:2572-2620`、`ui.css:457` | 读码 | 部分 | 存在 `file-view`/`preview` 样式与 `/api/files` 预览；文件面板默认仍按 changed files 渲 diff，两种模式切换未实测 |
| A-83 | §10 首页文案「今天要构建些什么呢。」（用户定稿问号）（PRD:160） | `dist/index.html:47`、`greeting.js:13` | UI 实测 | 通过 | `#greeting` 实测 `今天要构建些什么呢？`；8–11 时段 24 小时表实测恒为主标语（`e2e2.json`） |
| A-84 | §10 极简 UI（PRD:160） | `ui.css`、`index.html` | UI 截图 | 通过 | `evidence/15-home-page.png`（装饰仅 logo/问候/composer） |
| A-85 | §10 输入框并非置底（PRD:160） | `ui.css:141`（`.home-mode .composer-area{margin-bottom:9vh}`） | UI 实测 | 通过 | `e2e2`：首页 composer 底距视口 324px（非贴底）；`evidence/15` |
| A-86 | §10 工作区附加框仅新对话出现、可单击更换（PRD:160） | `app.js:676-693`（`isHome` 才渲染 workspace chip）、`app.js:1320` | UI 实测 | 通过 | `e2e2` 首页 `#contextStrip` = 工作区「不点 AI」；对话页改为文件统计/Goal |
| A-87 | §10 彩蛋：按时间/用量显示不同文案（PRD:162-172） | `dist/greeting.js:5-14` | UI 实测（24 时段×3 概率） | 部分 | 24 小时表见 `e2e2.json`：8–11 恒为「今天要构建些什么呢？」✓；0–5 深夜 `熬夜 coding Go Go Go!` ✓（三 G 大写、无逗号）；6–7 仅 20% 概率「你说的对，但是」，80% 显示「早上好呀」；12–20 有 20% 概率插主标语（与「主标语与彩蛋不得混排」不符）；21–23 `Let’s go!`（弯引号） |
| A-88 | §10 模型选择显示供应商名、Model、思考等级；单击切供应商、滑块可拖（PRD:174） | `dist/model-picker.js:157-210` | UI 实测 | 通过 | `evidence/05-model-picker-ultra.png`、`06-provider-menu.png`；滑块 `#effortRange` 键 End → 标签 `Ultra`、类 `is-ultra` |
| A-89 | §10 加号/权限/上下文/模型/发送常驻；单击权限切换；完全权限橙红（PRD:176） | `index.html:57-70`、`app.js:659-665` | UI 截图 | 通过 | `evidence/17-after-run.png` 五个控件常驻；完全权限橙色 |
| A-90 | §10 输入 `/` 显示命令、`@` 或 `+` 显示文件/Skill（PRD:176） | `app.js:1512-1530`（slash/mention 菜单） | UI 实测 | 通过 | `evidence/08-slash-menu.png`（/plan /goal /compact）、`09-at-menu.png`（添加本地文件；已装 Skill 走 /api/skills） |
| A-91 | §10 Goal 状态显示在输入框上方（例 `Goal，已 3h 15m`）（PRD:176） | `app.js:681-690`（goal-chip + 秒级计时） | 读码 | 部分 | 代码存在；真实 Goal 未在 E2E 创建，未实测显示 |
| A-92 | §11 点击上下文占用图标展开详情（PRD:180） | `app.js:1085-1110`、`index.html:60` | UI 实测 | 通过 | `evidence/18-context-after-run.png` |
| A-93 | §11 显示上下文占用、平均缓存命中率、平均速度（以近况为准）（PRD:180） | `app.js:1091-1110`、`api-bridge.js:1478-1490` | UI 实测 | 通过 | `e2e2`：`已使用 317 / 1M · 0%`、`平均缓存命中率 0%`、`平均生成速度 470.6 tok/s`、`累计成本 $0` |
| A-94 | §11 进度条蓝色、环形图标黑=已用/灰=剩余（PRD:182） | `ui.css:130-131`（ring accent + hover 灰）、`ui.css:936`（home-mode 环 `#2d3949/#d6dce8`）、`ui.css:507` | 读码 | 通过 | 两套元件两套颜色，均有 CSS 定义 |
| A-95 | §12 输入框上方显示 Goal 状态与本轮修改统计，加绿减红（PRD:186） | `app.js:676-693`（change-chip `+N −N`） | 读码 | 部分 | 代码存在；mock 运行无文件修改，未实测 `N 个文件修改 +19 -2` |
| A-96 | §12 一轮结束后的状态气泡（PRD:186） | `app.js:484`（`renderRunStatus`）、`api-bridge.js:1651-1665` | UI 实测 | 通过 | `e2e2` 回复末尾出现「已完成 · 0 秒」；`evidence/17-after-run.png` |
| A-97 | §12 思考与工具灰色小字，单击展开 CoT/写入/修改/Shell（PRD:188） | `app.js:300-380`、`ui.css`（`.tool-detail`）、`model-picker.css:1134` | UI 实测；读码 | 通过 | `evidence/17` 折叠摘要灰色小字；单工具 `<details>` 可展开 |
| A-98 | §12 CoT 最多 5 行、可滚动、流式展示（PRD:188） | `model-picker.css:872`（`max-height:4.8em; overflow:hidden`）、`app.js:315-320` | 读码 | 部分 | CoT 容器高度约 3 行且 `overflow:hidden`，不可滚动；后端不推送流式 CoT（`backend/README.md` 已知边界），无真实数据源 |
| A-99 | §12 任务未结束时追加消息，在当前工具执行后发出，显示「下一步时发出」、可撤回（PRD:190） | `backend/budian_harness/queue.py`、`dist/app.js:511`、`app.py` queue API | `pytest`；读码 | 通过 | `test_queue.py`(8 项)、`test_api.py::test_message_sent_while_running_is_queued_and_then_sent`、`test_runtime_extra.py::test_agent_message_is_delivered_after_current_run`；UI 文案实测为「下一步时发出」+ 撤回/立即发送 |
| A-100 | §13 折叠一段工具：默认折叠（PRD:194） | `app.js:345`（`<details class="trace run-trace">` 默认无 open） | UI 实测 | 通过 | `evidence/17-after-run.png` 仅显示「本轮进展 + 摘要」 |
| A-101 | §13 单击展开（PRD:194） | `app.js:345`、bridge 事件 | 读码 | 通过 | `<details>` 原生交互 |
| A-102 | §13 此轮结束后自动折叠（PRD:194） | `app.js:401-436`（trace view 状态） | 读码 | 未验证 | 无「轮末重置 open」的明确代码/测试证据；未实测运行中展开后结束是否复位 |
| A-103 | §13 折叠摘要格式：思考 X 秒、写入/修改 N 个文件、Shell N 次、工作中时长（PRD:196-200） | `app.js:334-345`（`traceStats` 聚合 summary） | UI 实测 | 通过 | `e2e2`：「思考 1 秒 · 工具 1 次」；`app.js` 含文件计数与 `+N −N` |
| A-104 | §13 展开单工具：思考 5 行可滚、diff 前后一行、Shell 时长/命令/输出，仅 5 行可滚（PRD:220） | `ui.css:105-106`（`.short-code` 5 行）、`app.js:361-400` | 读码 | 部分 | Shell/输出 5 行容器存在；CoT 3 行不可滚，diff 容器为固定 340px（`model-picker.css:919`） |
| A-105 | §13 diff 显示上一行、绿加入、红减少、下一行（PRD:220） | `app.js:388-400`（diff 行渲染含上下文行） | 读码 | 通过 | 代码渲染 context/add/del 三类行；CSS 绿/红 |
| A-106 | §13 写入文件内容全绿高亮（PRD:220） | `app.js`（write 类型 diff 全 add）、`ui.css:183` | 读码 | 通过 | 代码证据 |
| A-107 | §13 Shell 单击展开显示运行时间、命令、输出（PRD:220） | `app.js:361-374`（traceCode 命令/输出）、事件 `shell.completed` | `pytest`；读码 | 通过 | `test_acceptance_history_shell.py::test_foreground_shell_tool_reports_completion_event` |
| A-108 | §14 左边栏可拖动边框调节宽度（有限位）（PRD:226） | `app.js:1599-1609`（`--left` 限 180–360） | 读码；E2E 尝试 | 部分 | 代码存在限位；Playwright 实拖 8px 手柄后宽度未变化，合成 PointerEvent 报 `setPointerCapture` 无活动指针，未获有效实测 |
| A-109 | §14 左栏：新建对话、置顶、工作区、会话、设置（PRD:226） | `index.html:23-39`、`app.js:250-260` | UI 实测 | 通过 | `evidence/15-home-page.png`：新建对话、置顶、工作区「不点 AI」、会话、设置 |
| A-110 | §14 会话三点：置顶、归档、改名（PRD:226） | `app.js:1230-1240` | UI 实测 | 通过 | `evidence/21-session-menu.png`：重命名 / 置顶·取消置顶 / 归档 |
| A-111 | §14 快速索引：悬停显示 User + 模型第一句，单击定位；上方显示对话名（PRD:228） | `app.js:950-1000`（`#timeline`、jump-preview）、`app.js:497` crumb | 读码 | 部分 | 时间线容器与悬停预览代码存在；单会话场景 `#timeline` 为空，未实测悬停/定位 |
| A-112 | §14 任务状态：`任务 3/8` 胶囊，点击展开浮窗显示待办、当前 Goal、Plan、子代理（PRD:230-232） | `index.html:47`（`.top-task`）、`app.js:945-990` | UI 实测 | 通过 | `evidence/19-status-preview.png`：To Do 计划 / 当前目标 / 子代理 + 打开右侧栏 |
| A-113 | §14 右边栏：文件预览和子代理、顶部导航、标签可关闭、可收起、可拖宽（PRD:234-236） | `index.html:77-84`、`app.js:960-990`、`app.js:1599-1609` | UI 实测 | 部分 | `evidence/23-inspector-open.png`：标签 To Do/目标/子代理/文件、可收起；单标签关闭与右栏拖宽未实测 |
| A-114 | §14 子代理及任务浮窗显示任务进度、子代理、已运行时间（例 `已运行 5m11s`）（PRD:236） | `app.js:960-990`（agents 标签）、`agentRows` | UI 实测 | 部分 | mock 委托实跑：子代理卡「调研子代理 / 已完成 · 0 秒」（`evidence/30`），未出现「已运行 5m11s」字样；运行中计时未实测 |
| A-115 | §14 右栏内显示子代理任务及回复、工具调用（PRD:236） | `app.js:984-990`（agent-thread） | 读码 | 部分 | 代码存在 agent 详情视图；E2E 只验证到列表（`evidence/31-inspector-agents.png`） |

## 4. PRD 第 15–18 章

| 编号 | 需求（PRD 行号） | 实现位置 | 验证方式 | 状态 | 证据 |
|---|---|---|---|---|---|
| A-116 | §15 模型提问直接盖在输入框上方，原输入框大小（PRD:240） | `dist/api-bridge.js:1948-2035`（`renderQuestion` 注入 `#interaction`）、`model-picker.css:1134-1158`（`.question-card` 圆角 13px） | 读码 | 部分 | 卡片渲染在 composer 区、样式存在；「覆盖输入框且同尺寸」未实测（E2E 无 approval/question 事件） |
| A-117 | §15 支持多个问题，显示 `1/4` 可切换（PRD:240） | `api-bridge.js:1958-1960`（bridge-pager `page+1 / questions.length`） | 读码；`pytest` | 通过 | `test_questions.py::test_multiple_questions_and_custom_answer`；前端翻页按钮代码 |
| A-118 | §15 A 预设 1（推荐）、B、C、D 用户补充（PRD:242-245） | `api-bridge.js:1962-1967`（选项 + 自定义输入） | 读码；`pytest` | 通过 | 后端 `questions.py:167-221` 支持 options + `allow_custom`；C9 裁定接受「自定义」按钮形态 |
| A-119 | §15 忽略、下一个操作（PRD:247） | `api-bridge.js:1969-1972`（「忽略此题」「下一步/提交」） | 读码 | 通过 | 代码证据 |
| A-120 | §15 向用户提问非阻塞，答完下一工具轮通知 Agents（PRD:247） | `questions.py`、`tools/ask.py`、`runtime.py` | `pytest` | 通过 | `test_questions.py::test_ask_user_tool_returns_pending_without_blocking`、`test_api_m1.py::test_question_answer_injects_at_next_tool_round` |
| A-121 | §16 启动时显示 BuDian 标识及 Loading 动画（PRD:251） | `app.js:1167-1173`、`index.html:30` | UI 实测 | 通过 | `evidence/01-startup.png`：logo + `BUDIAN HARNESS` + spinner + `loading` |
| A-122 | §16 启动/交接约定：固定 1.5 秒、每次冷启动显示（C13） | `app.js:1172-1173`（注释 + `setTimeout(onReady,1500)`） | UI 实测 | 通过 | `e2e1`：200ms 时仍为加载屏，1600ms 后进入引导页 |
| A-123 | §16 初次启动引导页 UI/动画「做精、做好」（PRD:251） | `app.js:1176-1179`、`ui.css` 引导样式 | 截图 | 未验证 | `evidence/02-onboarding.png`；主观视觉质量无法由脚本判定 |
| A-124 | §16 小蓝 Agents、自定义眼睛，眼睛左右移动带动画（PRD:253） | `ui.css:140-160`（`@keyframes eyes`）、`assets/xiaolan*.svg` | 读码；截图 | 通过 | CSS 眼睛动画存在；用户 2026-12-05 裁定「没必要改」，不列改造项 |
| A-125 | §16 引导文案「Hi! I'm Budian.」「开始使用。」协议勾选（PRD:255） | `app.js:1176-1179` | UI 实测 | 部分 | 文案为 `Hi! I’m Budian.`（弯引号）与「开始使用」；勾选未同意时按钮禁用（实测）；协议正文为六节草案而非 PRD 两点 |
| A-126 | §16/P15 启动→引导→「添个 API 以使用」→添加供应商→首页（原稿 P15；PRD 漏记） | `settings-page.js:404-426`（`showApiSetup`）、`app.js:1183-1187` | UI 实测 | 部分 | mock 模式实测：引导→「开始使用 · 1/1 / 当前使用模拟后端」→「进入工作区」→落到**空对话**而非首页；无「添个 API 以使用」原文案 |
| A-127 | §16 主代理启动子代理时显示子智能体标识及名字（PRD:257） | `app.js:440-460`（agent 卡）、`api-bridge.js` agent 事件 | UI 实测 | 通过 | `evidence/30-delegation-done.png`：`调研子代理 / 演示：梳理工作区结构 / 已完成 · 0 秒`；`31-inspector-agents.png` |
| A-128 | §16 网络异常自动重试，最多 5 次、5 秒一次（PRD:259） | `providers/retry.py:16-45`（attempts=5, delay=5.0）、`config.py:43-44` | `pytest` | 通过 | `test_acceptance_provider_contract.py`、`test_provider.py::test_retry_stops_after_first_emitted_chunk`、`::test_openai_chat_error_is_not_retryable_for_401` |
| A-129 | §17 检查并修复右侧栏布局/显示/交互问题（PRD:263） | `app.js:960-1000`、`ui.css` | UI 实测 | 部分 | `evidence/23-inspector-open.png`、`24-inspector-files.png` 可用；标签关闭/拖宽/预览模式未实测 |
| A-130 | §17 改善 UI 廉价感、遵循极简设计（PRD:263） | `dist/ui.css`、`model-picker.css` | 截图 | 未验证 | 主观项，无法脚本判定 |
| A-131 | §18 资料与整理依据（PRD:274-282） | `prd/organized/`、`prd/budian-prd-2026-12-05/emails/` | 读码 | 通过 | 目录与 16 页转录齐全；PRD 明确「未重新独立验证」 |

## 5. 16 页手写原稿逐页验收项

| 编号 | 需求（页码 + 原稿/PRD 行号） | 实现位置 | 验证方式 | 状态 | 证据 |
|---|---|---|---|---|---|
| A-132 | P01（IMG_9795）工具清单 13 项：写入/修改/查看、Shell、等待、plan/待办、四种目标、问用户、派子代理、代理消息、Kill、搜索 | 31 个注册工具（见 A-02） | 枚举实测 | 通过 | 13 项全部有对应工具；超出项为 ask_history/web/read_image 等 |
| A-133 | P01 两种权限：替我审批（三选项）/ 完全权限（含联网） | `permissions.py`、`app.js:1116` | `pytest`；UI 实测 | 部分 | 三选项与完全权限通过；命名「持续审批」（见 A-18） |
| A-134 | P02（IMG_9796）上下文 80% 触发 → 按 11-27 PRD 取 85% | `config.py:54`、`context.py:553` | `pytest`；API 实测 | 通过 | 见 A-27；80% 历史值仅在文档留痕，代码为 0.85 |
| A-135 | P02 `/plan`、`/goal`、压缩命令用英文、`@`；每供应商 ≤5 模型、自填上下文、勾选图片/协议 | 见 A-36..A-39、A-44..A-48 | `pytest`；UI 实测 | 通过 | 命令实测 `/plan /goal /compact`；设置页 1/5、上下文窗口、图片/搜索勾选实测 |
| A-136 | P03（IMG_9797）系统提示注入系统/语言/日期；工作区可选/建文件夹/区外修改；设置四项 | `runtime.py:150-175`、`app.py:434-450`、`settings-page.js:104-107` | 读码；实测 | 部分 | 注入与选择、区外修改通过；建文件夹未实现（A-23）；语言硬编码（A-76） |
| A-137 | P03 后台 Shell 三件套（run/stop/read）+ 结束唤醒 + 选中输出引用 + 拖文件 @ | `tools/shell.py`、`app.js:519-525,1564-1590` | `pytest`；UI 实测 | 部分 | 后台 Shell/唤醒/引用代码通过；拖文件 @ 只写入文本、无引用 chip（A-77） |
| A-138 | P04（IMG_9798）一次启动 8 个子代理；只读/完全两种；参数=名字/描述/提示 | `agents.py:82`、`tools/agents.py:25-35` | `pytest` | 通过 | 见 A-09、A-55、A-61 |
| A-139 | P04 任意代理可提问；`@all`；非阻塞；仅运行中在列表 | `agents.py:140-260`、`tools/agents.py` | `pytest` | 通过 | 见 A-58..A-63 |
| A-140 | P05（IMG_9799）误划段全部有效：Ultra 档在 Max 之上、请求仍传 Max、系统提示注入 Ultra、模型尽量用子代理调查/写码/测试/审计、显示为 Ultra | `runtime.py:521,531,585`、`prompt_guidance.py:15-118`、`model-picker.js:8,157-205` | `pytest`；UI 实测 | 部分 | `test_tool_loop.py::test_ultra_mode_maps_to_max_and_injects_prompt`；UI 实测滑块到顶显示 `Ultra` 且 `is-ultra`；「尽量用子代理」为提示词策略（DELEGATION_POLICY），无强制机制；「solo @GPT」未实现为功能（按 14 号规范仅作提示语境） |
| A-141 | P05 粗体 @ 文件、差异每秒刷新、右栏代码/文档预览+子代理、改文件绿加红减、文档预览不高亮 | `ui.css:92`、`ui.css:182-184`、`app.js:388-400` | 读码 | 部分 | 粗体/绿红/预览框架通过；每秒刷新未实现（A-80）、预览模式切换未实测（A-82） |
| A-142 | P06（IMG_9800）DeepSeek 预设（Chat/原生搜索/图片/low-high-max）；Go 五模型；额度接口疑问 | `catalog.py:9-88`、`model-picker.js:225-238` | `pytest`；读码 | 部分 | 模型/协议/图片通过；原生搜索系统提示说明无专门文本（A-50）；额度真实接口未联调（A-53） |
| A-143 | P07（IMG_9801）首页文案+彩蛋 7 条（用户 12-05 裁定覆盖） | `greeting.js:5-14` | UI 实测 24 时段 | 部分 | 见 A-87：8–11/深夜达标，6–8 与 12–20 混排不符 |
| A-144 | P07 左栏（新建/工作区/对话/设置、收起展开、快速索引）；模型选择（供应商/Model/思考等级/滑块）；输入框非置底 | `index.html:23-39`、`app.js:945-1000`、`model-picker.js`、`ui.css:141` | UI 实测 | 通过 | 见 A-88、A-109、A-85；快速索引仅代码（A-111） |
| A-145 | P08（IMG_9802）`/` 命令菜单；上下文详情示例（256K/1M、命中率、速度、以近况为准）；`@`/`+` 文件与 Skill；Goal 状态；权限切换；常驻控件 | `app.js:1085-1110`、`app.js:1512-1530`、`app.js:681-690` | UI 实测 | 部分 | 菜单/上下文/常驻通过（截图 08、18）；Goal chip 未实测（A-91）；`@` Skill 列表依赖已安装（A-39） |
| A-146 | P09（IMG_9803）Goal 用时、`N 个文件修改 +N -N`、轮末状态气泡、灰色思考/工具、CoT 5 行可滚、上下文环形黑/灰、追加消息 | `app.js:643-800`、`app.js:484`、`ui.css:936` | UI 实测；读码 | 部分 | 轮末气泡/灰色/环形颜色通过；Goal 用时与文件统计未实测；CoT 3 行不可滚（A-98） |
| A-147 | P10（IMG_9804）工具折叠三例、默认折叠、单击展开、轮末自动折叠、展开单工具 5 行、diff 前后一行、写入全绿、Shell 展开 | `app.js:273-400`、`ui.css:105-106` | UI 实测；读码 | 部分 | 折叠/摘要/绿红/Shell 通过；轮末自动折叠未验证（A-102）、CoT 5 行不达标（A-104） |
| A-148 | P11（IMG_9805）三栏、左右拖宽有限位、会话三点、快速索引、任务浮窗、右栏标签可关/收起/拖宽、子代理卡片已运行时长 | `app.js:945-1000,1599-1609`、`index.html` | UI 实测；读码 | 部分 | 三栏/三点/浮窗通过；拖宽未实测（A-108）、快速索引未实测（A-111）、子代理时长仅「已完成·0 秒」（A-114） |
| A-149 | P11/P12 新对话极简、输入框非置底、工作区附加框仅新对话 | `ui.css:141`、`app.js:676-693` | UI 实测 | 通过 | 见 A-85、A-86 |
| A-150 | P12（IMG_9806）模型提问卡盖在输入框上方、1/4 多问题、A/B/C/D、忽略/下一个、非阻塞 | `api-bridge.js:1948-2035` | 读码；`pytest` | 部分 | 多问题/选项/忽略/非阻塞通过；「覆盖输入框同尺寸」未实测（A-116） |
| A-151 | P12 启动屏 `Budian har… + loading`；网络异常重试最多 5 次 5 秒一次 | `app.js:1167-1173`、`retry.py` | UI 实测；`pytest` | 通过 | 见 A-121、A-128（启动屏文案为 `BUDIAN HARNESS`，含义一致） |
| A-152 | P13（IMG_9807）设置页返回；供应商三点删除/关闭；添加供应商（预设/自定义）；表单名称/协议/URL/Key（眼睛）/模型/添加/取消/保存；前往获取 Key；模型行名称+上下文；模型配置窗；档位编辑 | `settings-page.js:18,80-110,404-426`、`app.js:1160-1170` | UI 实测 | 部分 | 返回/添加/表单/Key 链接/配置窗通过；供应商三点的删除与关闭未实测（A-69）；模型行不显示上下文窗口（A-73）；档位拖排未实测（A-75） |
| A-153 | P14（IMG_9808）Model Name 与上下文窗口可改；勾选多模态/原生搜索；高级配置；小蓝眼睛；引导页文案+协议两点；子代理标识 | `app.js:1160-1170`、`settings-page.js:182-190`、`app.js:1176-1179` | UI 实测 | 部分 | 模型字段/勾选/子代理标识通过；协议为六节草案（A-125）；眼睛按用户裁定不改（A-124） |
| A-154 | P15（IMG_9809）启动屏→引导页→添个 API→添加供应商→首页；两者逐个显示 | `app.js:1183-1187`、`settings-page.js:404-426` | UI 实测 | 部分 | 启动→引导→API 步骤逐个显示通过；mock 模式无「添个 API」文案，完成后落空对话非首页（A-126） |
| A-155 | P16（IMG_9810）子代理与主对话并列、主代理工作中常驻；左栏远程控制（实验性）入口与面板；Cloudflare 方案未定则显示「此功能开发中」 | `app.js:440-460,1340`、`app.py:393`（`/api/remote` 501） | UI 实测；`pytest` | 部分 | 子代理并列/常驻与「此功能开发中」弹窗通过（`app.js:1340`）；Cloudflare/隧道选型未实现（Q5 未决） |

## 6. 被用户裁定覆盖的项（不按 PRD 原文验收）

| 编号 | 裁定内容 | 来源 | 当前实现 | 状态 |
|---|---|---|---|---|
| O-01 | 上下文自动压缩阈值取 **85%**（80% 仅作历史留痕，不删除） | `prd/organized/03-冲突与裁定.md` C1；`16-PRD勘误与执行口径.md` §1；PRD:46,68,282 | `config.py:54`、`context.py:553` = 0.85；`/api/health` 实测返回 0.85 | 已执行 |
| O-02 | 首页彩蛋三行：8–11 固定主标语「今天要构建些什么呢？」（问号）；深夜「熬夜 coding Go Go Go!」（三 G 大写、无逗号、ASCII `!`）；6–8「你说的对，但是」+ 待补（PRD「你的对手还……」是转录错误） | 用户 2026-12-05 裁定；`03-C7`；`16 §2`；`02-逐页手写转录.md` §5 | 8–11 与深夜逐字达标（`greeting.js:9,13`，24 时段实测）；6–8 仅 20% 概率显示，80% 显示「早上好呀」；后半句仍待补（Q4） | 部分 |
| O-03 | P05 划掉的 Ultra code mode 段为**误划、内容有效**：Ultra 档在 Max 之上、请求仍传 Max、系统提示注入 Ultra、显示为 Ultra | 用户 2026-12-05 裁定；`03-C20`；`14-Ultra模式规范.md` §0/§2.3 | `runtime.py:521,531,585`（ultra→max）、`prompt_guidance.py:15-118`（全文注入）、`model-picker.js:8,157-205`（显示 Ultra）；`test_tool_loop.py::test_ultra_mode_maps_to_max_and_injects_prompt`；E2E `05-model-picker-ultra.png` | 已执行 |
| O-04 | OpenCode Go 自定义头**只有两个**：`User-Agent` + `x-opencode-session`；第三参数 `agent_use` 不实现 | `16 §10.4`；`emails/2026-11-27-opencode-support.md`；`03-C11` | `providers/openai_chat.py:65-68`、`openai_responses.py:93-96`、`anthropic_messages.py:66-70`；`test_acceptance_provider_contract.py` 断言两种头 | 已执行 |
| O-05 | 首页主标语句末标点为**问号「？」** | 用户 2026-12-05 确认；`16 §10.1`；`14-Ultra模式规范.md` Q-17 关闭 | `index.html:47`、`greeting.js:13` 均为「今天要构建些什么呢？」；E2E 实测 `#greeting` 文本一致 | 已执行 |
| O-06 | 思考档位标签一律英文首字母大写、只渲染配置内档位、末尾追加 `Ultra`；请求 `ultra`→`max`（C19） | 用户 2026-12-05 追加规则；`03-C19`；`16 §8` | `model-picker.js:8` 映射表正确；选择器实测 `Low/High/Max/Ultra`；**会话输入框右上角档位仍渲染全大写 `MAX`**（`app.js:662` `effort.toUpperCase()`） | 部分 |
| O-07 | 小蓝眼睛「没必要改」（不作改造项）；子代理并发 8 覆盖早期 6 | 用户 2026-12-05 裁定；`03-C2`；`02 §8 已关闭` | 眼睛动画保留未改；`agents.py:82` = 8 | 已执行 |

## 7. 统计

按上文 155 个 A-xx 条目（PRD 18 章 + 16 页，去重后逐条）：

| 状态 | 数量 | 占比 |
|---|---:|---:|
| 通过 | 103 | 66.5% |
| 部分 | 46 | 29.7% |
| 未实现 | 2 | 1.3% |
| 未验证 | 4 | 2.6% |
| **合计** | **155** | 100% |

分布说明：

- 后端能力项（工具、压缩、审批、子代理、请求契约、重试、历史回读、Skill）几乎全部「通过」：`306 passed, 1 xfailed`，且 2026-12-05 新增的 5 个验收测试文件逐条覆盖必查项。
- 「部分」集中在 **前端 UI 交互与文案**（23 项）与 **真实外部依赖**（Go 额度/原生搜索/真实请求，7 项），以及少量「后端有、UI 未接」的链接（语言、自定义指令、Skill 导入、模型列表字段）。
- 2 项「未实现」：工作区创建文件夹（A-23）、代码差异每秒刷新（A-80）。
- 4 项「未验证」：压缩率/恢复准确率（A-35）、轮末自动折叠（A-102）、引导页主观视觉（A-123）、UI 廉价感改善（A-130）。
- 另有 7 条用户裁定覆盖项（O-01…O-07）：5 条已执行，2 条部分（O-02 彩蛋、O-06 档位标签大写）。

## 8. 距离交付还差什么（可执行）

按「阻断验收 → 体验偏差 → 外部依赖」排序，均为可复现的具体事项：

1. **文案与裁定偏差（P0 级，改 4 处文件）**
   - `dist/app.js:660,1116,1294` 权限名「持续审批」→「替我审批」，菜单小字改「仅在部分敏感工具时审批」；`app.js:1342,1387` 的 demo 审批弹窗仍是两按钮，需与 `api-bridge.js:1759-1762` 的三态一致。
   - `dist/app.js:662` 会话内档位标签 `effort.toUpperCase()` 渲染成 `MAX`；按 C19/O-06 改为与 `model-picker.js:8` 同一映射表（`Max`）。
   - `dist/greeting.js:12,14,15`：6:00–8:00 目前 80% 显示「早上好呀」、12:00–20:00 有 20% 概率插入主标语；按 `16 §2`/`03-C7` 改为 6–8 固定「你说的对，但是」（后半句待补，不得编造），主标语只在 8–11 且不与其他问候混排。
   - `dist/greeting.js:11` 21–24 点 `Let’s go!` 使用弯引号，与用户裁定「ASCII 」不符（属排版细则，需确认后统一）。
2. **启动后未落首页（P15 顺序偏差）**：`dist/api-bridge.js:329` boot 后 `A.isHome=false`，实测完成引导后进入空对话（`evidence/14-landing-after-boot.png`），而 P15 要求「添 API → 首页」。需在无会话/首次引导完成后保持 home 态（或提供明确入口）。
3. **代码差异每秒刷新未实现**：后端只在工具完成时发 `file.changed`，前端无 diff ticker。需在 write/edit 执行期新增增量事件或轮询，并在 `app.js` diff 区每秒刷新 `+N -N`（PRD:154、P05、P10）。
4. **CoT 5 行可滚动 + 流式数据源**：`model-picker.css:872` 的 CoT 为约 3 行且 `overflow:hidden`；后端不推送流式 CoT（`backend/README.md` 已知边界）。二者需一起改，或由产品明确关闭该项。
5. **工作区创建文件夹**：`app.py:434-450` 仅接受已存在目录；需增加创建目录路径或 UI 新建流程（PRD:40、P03、P11）。
6. **语言 / 自定义指令接通后端**：`settings-page.js:157` 明示「仅更改页面语言标记」「不会传入后端系统提示」；需写入 `build_system_prompt`（PRD:30、§8 基础）。
7. **右栏与交互补测/修复**：文档预览与 diff 模式切换、标签关闭、左右栏拖宽（`app.js:1599-1609` 代码有、E2E 未复现，`evidence/22-sidebar-resized.png`）；子代理运行中「已运行 XmYs」计时（当前 mock 只显示「已完成 · 0 秒」）。
8. **模型提问卡「覆盖输入框且同尺寸」**：`api-bridge.js:1948-2035` 有卡片与翻页，但无有效 E2E（当前无工具调用型供应商触发 question 事件）；需补 UI 集成测试后按 PRD:240 核对尺寸。
9. **移动端缺陷**：仓库 E2E `backend/scripts/e2e-ui.mjs` 步骤 e 失败——390×844 下 `#scrim` 被 `#sidebar .side-main` 拦截，关闭抽屉不可点（`evidence/e2e-ui/21-e2e-fail-e.png`、`21-e2e-ui-result.json`），需修抽屉层级/指针事件。
10. **设置页细节**：供应商三点菜单的删除/关闭使用未实测；模型列表行未显示上下文窗口（PRD:142）；模型弹窗档位 chips 拖拽排序未实测（Playwright 读到空文本）。
11. **真实供应商联调（外部依赖）**：无 DeepSeek/Go Key，三族真实请求、图片、工具调用、Go 额度 `/v1/usage` 均未验证；`glm-5.3` 在 `catalog.py` 中 `input_modalities` 仅 text，与 PRD:98「图片+搜索」不一致，需按真实目录核对后修正或留痕。
12. **压缩质量专项**：现有 306 测试覆盖结构与边界，未验证压缩率、任务恢复准确率、长期运行（PRD:62 自述未验证）。
13. **未决口径（非代码阻塞）**：Q2 压缩命令英文名（当前 `/compact`，`16` 要求不得默认）、Q4 6–8 彩蛋后半句、Q5 远程控制选型、Q7 关于页官网链接、Q8 用户协议两点 vs 六节草案、Q9 `Xhigh` 大小写与 None/Minimal 展示。

## 9. 复跑方式与证据索引

```sh
# 1) 后端全量测试（当前基线 306 passed, 1 xfailed）
cd /root/workspace/budian-harness/backend && .venv/bin/python -m pytest -q -p no:cacheprovider

# 2) 起 mock 后端（挂载 dist/）
.venv/bin/budian-harness --mock --data-dir /tmp/acc-runtime --port 8798

# 3) 仓库 UI E2E（另开终端；结果写 evidence 目录）
BUDIAN_E2E_URL=http://127.0.0.1:8798 BUDIAN_E2E_EVIDENCE=/root/workspace/docs/evidence/e2e-ui \
  node backend/scripts/e2e-ui.mjs

# 4) 本次自写探针（需 8798 上的 mock 后端；BASE 默认按脚本内地址）
node /root/workspace/docs/_acc/e2e1.js   # 首启/引导/首页/模型选择器/设置页
BASE=http://127.0.0.1:8798/ node /root/workspace/docs/_acc/e2e4.js   # 子代理委托全链路
```

| 证据 | 位置 |
|---|---|
| 自写探针断言 | `docs/_acc/e2e1.json`、`e2e2.json`、`e2e3.json`、`e2e4.json` |
| 截图 01–31 | `docs/evidence/`（启动、引导、首页、模型选择器 Ultra、上下文、设置、inspector、委托） |
| 仓库 E2E 结果 | `docs/evidence/e2e-ui/21-e2e-ui-result.json`（49/50 断言）+ 7 张过程图 |
| 后端测试 | 命令输出：306 passed、1 xfailed、2 warnings in 31.78s |
| 实时接口 | `GET /api/health` → `compact_threshold: 0.85`；`GET /api/models` → 5 模型；`GET /api/remote` → 501；mock 下 `GET /api/usage` → 409 |

## 10. 结论（事实陈述）

- 后端运行时对 PRD 的硬指标（85% 压缩、Ultra→Max 传输与提示注入、审批三态、8 子代理、Go 两自定义头、5×5s 重试、wait 900s、历史回读、Skill、图片 Base64）有测试与实测双重证据，**可作为验收通过**。
- 前端主流程（启动、引导、首页、模型选择器、发送、设置页、上下文详情、任务浮窗、子代理并列、拖文件 @）可运行且无 console error；但存在 46 项「部分」，其中 4 项文案/顺序偏差（替审批命名、档位大写、6–8 彩蛋、启动后落首页）与 2 项未实现（每秒 diff、建文件夹）属明确未达标。
- 真实供应商与额度未联调，压缩质量未专项验证，移动端有 1 个可复现阻断缺陷（抽屉关闭）。
- 因此当前状态为**「主体可交付、细节未收口」**：不能声称全部验收通过；上文第 8 节 1–9 项完成后可再复验。

---

## 11. 补验（2026-12-05 16:45，HEAD `602b3f4`）

> 本节针对上文「最新结论」里仍未达标的项做二次核验；未重跑全量 200+ 项矩阵，只补验变化项。证据均可在当前工作区复跑。

| 原编号 | 原状态 | 补验结果 | 证据 |
|---|---|---|---|
| A-23 工作区创建文件夹 | 未实现 | **已实现** | 新增 `POST /api/workspaces`（`backend/budian_harness/app.py`），`backend/tests/test_acceptance_workspaces.py` 5 项通过；实测 `POST /api/workspaces {"path":"/root/workspace/.runtime-dsh/new-ws-demo","create":true}` → 200 `{"created":true}`；UI 实测「工作区 → 新建文件夹 → 创建并使用」→ 对话框关闭、toast「已创建：…」、`homeWorkspace`/`budianWorkspacePath` 已更新 |
| A-80 代码差异每秒刷新 | 未实现 | **已实现（前端 ticker）** | `dist/app.js`：`startRunClock()` 内每秒调用 `refreshLiveDiffStats()`，运行中且当前工具为 write/modify 时刷新统计与右栏差异；限制：后端仍只在工具完成时发 `file.changed`，没有逐秒增量 patch |
| 权限命名「持续审批」 | 部分 | **已修正** | `dist/app.js` 全部改为「替我审批」，描述「仅在部分敏感工具时审批」；E2E Step g 通过 |
| 档位显示大写（MAX/HIGH） | 部分 | **已修正** | `dist/app.js` 统一为首字母大写（Low/High/Max/Ultra）；E2E Step b 断言 78/78 通过 |
| 启动后落首页 | 部分 | **已修正** | `dist/api-bridge.js` boot 完成后 `A.isHome = true`；桌面/移动 E2E Step a/e 通过 |
| 移动端抽屉关闭 | 阻断 | **已修正** | 品牌/首页动作在 ≤650px 时收起抽屉；E2E Step e 18/18 通过 |

补验后仍存在的真实缺口：

1. **6:00–8:00 彩蛋后半句**：占位「你说的对，但是」正确，但整句内容未提供（PRD 标注待补 @codex；属内容缺失，不是实现缺失）。
2. **真实供应商未联调**：无 DeepSeek / OpenCode Go Key；请求层、模型目录、额度接口只有 mock/录制级证据。
3. **历史回读上限（GAP-5）**：工具结果落库截断 200k、`read_history` 再截 120k，超长轨迹无法完整取回。
4. **逐秒增量 diff 未做后端流式**：前端 ticker 已按秒刷新，但后端只在工具完成时发一次 `file.changed`。

当前自动化证据：后端 `pytest -q` → **317 passed, 2 warnings**（2026-12-05 16:44）；UI E2E `backend/scripts/e2e-ui.mjs` → **全部 78/78 断言 + 4/4 预检通过，exit 0，console/pageerror 0**（16:44 一轮，证据 `audit/evidence/21-e2e-ui-result.json`）。

---

## 12. 补验 2（2026-12-05 17:00，HEAD `cfad265`）

| 原缺口 | 原状态 | 补验结果 | 证据 |
|---|---|---|---|
| GAP-5 历史回读截断 | 未实现/破损 | **已修复** | 落库上限 200k → **2,000,000**（`config.max_stored_tool_chars`，可 `BUDIAN_STORED_TOOL_LIMIT` 调整）；`read_history` 增加 `offset`/`limit` 分页，返回 `total_chars/next_offset`，无 `[truncated]` 静默截断；`test_gap_fixes.py` 覆盖 30 万字符完整回读 |
| A-98 CoT 只有约 3 行、不可滚 | 部分 | **已修复（严格 5 行 + 可滚动）** | `dist/model-picker.css`：`max-height: calc(5 * 1.6em)` + `overflow-y:auto`；浏览器实测 `maxHeight=96px / lineHeight=19.2px`（正好 5 行）、`scrollable=true` |
| A-125 引导文案弯引号 | 部分 | **已修复** | `Hi! I'm Budian.`（ASCII 撇号） |
| A-73 模型列表缺上下文窗口 | 部分 | **已修复** | 设置页模型行显示 `1M/1.05M 上下文`（`formatContextWindow`） |

自动化证据（本轮）：后端 `pytest -q` → **319 passed**（17:00）；UI E2E → **78/78 断言 + 4/4 预检，exit 0，console/pageerror 0**（17:03，`audit/evidence/21-e2e-ui-result.json`）。

**仍存在的限制（未变）**：真实供应商未联调；6:00–8:00 彩蛋后半句未提供；逐秒 diff 无后端流式增量；真实模型「主动派子代理」触发率未统计。

---

## 13. 补验 3（2026-12-05 17:05，HEAD `d28f6ab`）

| 项 | 原状态 | 补验结果 | 证据 |
|---|---|---|---|
| A-116 模型提问：直接盖在输入框上方、多问题、A/B/C + 自补、非阻塞 | 部分（仅读码） | **通过（浏览器实测）** | mock 触发「演示提问」→ 问题 sheet：题面「演示：请选择一个方案」、三个选项 A/B/C、提交按钮；选 B 方案提交后，回答注入下一轮 assistant 文本。脚本：`backend/scripts/e2e-extra.mjs`；结果 `audit/evidence/22-e2e-extra-result.json`（8/8） |
| A-37/A-91/A-95 Goal 状态条与用时 | 部分（未创建真实 Goal） | **通过（浏览器实测）** | `/goal 完成验收测试` → 对话框保存 → 输入框上方出现「目标进行中 0 秒」，`goalText=完成验收测试`；同脚本断言通过 |
| 离线演示触发词 | — | 文档化 | mock 供应商支持「演示子代理」（spawn→审批→子代理）与「演示提问」（ask_user→回答），仅用于离线走通核心旅程，不影响真实供应商 |

补验后自动化证据：后端 320 项测试（17:06 实测）；补充 E2E **8/8**；主 E2E **78/78 + 4/4**（16:53 一轮）。

---

## 14. 补验 4（2026-12-05 17:20，HEAD `bc0e81d`）

新增交互 E2E `backend/scripts/e2e-interactions.mjs`，覆盖此前只有读码、没有真机点击的交互：

| 项 | 结果 | 证据 |
|---|---|---|
| 右栏可打开 / 收起按钮关闭 | 通过 | 18/18 断言，`audit/evidence/23-e2e-interactions-result.json` |
| 右栏拖宽 + 限位（260–500） | 通过：336 → 500 被正确夹住 | 同上 |
| 右栏 4 个标签切换（任务/目标/子代理/文件） | 通过 | 同上 |
| 思考档位：移动排序 / 自定义添加 / 拖动排序 / 删除 | 通过（数据取 `data-settings-effort`） | 同上 |
| 选中模型输出 → 引用 chip | 通过 | 同上 |
| 快速索引悬停预览 | 通过（预览可见） | 同上 |
| 子代理列表 → 单击进入子代理详情 | 通过（thread + 返回全部子代理） | 截图 `23-agent-detail.png` |
| 全程 console/page error | 0 | 同上 |

说明：交互脚本发现并规避了「设置页有两套思考档位处理逻辑」的测试歧义（真实 UI 走 settings-page 的 `data-settings-effort` 一套）；**这不是产品缺陷**，但建议后续清理 app.js 里同名的死代码（`case 'add-effort'/'delete-effort'` 与 app.js 模型对话框），避免维护混淆。

累计自动化证据：后端 320 passed；主 E2E 78/78+4/4；补充 E2E 8/8；交互 E2E 18/18。

---

## 15. 补验 5：UI 视觉整改（2026-12-05 17:40）

用户反馈「UI 显得廉价、字体太大、空格太大」。已按实测量取做第一轮设计 token 收敛（报告：`audit/33-UI视觉整改.md`，截图 `audit/evidence/ui-polish/before|after/`）。

| 元素 | 改前（computed） | 改后（computed） |
|---|---|---|
| 首页主标题 | 46px / letter-spacing -0.035em | **30px** / -0.02em / weight 650 |
| 输入框 | 18px | **15px** |
| 品牌 | 19px / weight 760 / -0.055em | **14px** / 600 / -0.01em |
| 新建对话 | 15px / 47px 高 / 13px 圆角 | **13px / 34px / 8px** |
| 会话行 | 14px / 34px | **13px / 28px** |
| 区块标签 | 13px | **11px** |
| 顶栏 | 60px 高 / padding 20px | **52px / 16px** |
| 首页输入条 | 圆角 27 / padding 18 | **圆角 16 / padding 12** |
| 设置页 | h1 32px、字段 15px/44px | **h1 24px、13px/36px** |
| 选择器模型名 | 18px | **15px** |

同时修掉聊天态输入条残留大写档位 `MAX` → `Max`。新增 `--fs-*`、`--sp-*`、`--radius-*`、`--shadow-soft` token。

回归：主 E2E **78/78+4/4**、补充 E2E **8/8**、交互 E2E **18/18**，全部 exit 0，console/pageerror 0；移动端无横向溢出。

未复核：深色主题逐屏、启动页/引导页、设置页主题预览卡（属示意，未改）。

---

## 16. 补验 6：引导页与深色主题（2026-12-05 17:50）

| 项 | 结果 | 证据 |
|---|---|---|
| 首次引导：`Hi! I'm Budian.` + 协议勾选 + 「开始使用」（PRD P15/§16） | 通过；本轮补齐品牌 48px、标题 26px、协议行 12.5px、主按钮实心蓝 132×38 | `audit/evidence/ui-polish/after-extra/onboarding.png`、`onboarding-metrics.json` |
| 启动 loading → 引导 | 通过（300ms 截图可见 startup，2.5s 后引导） | `startup-250ms.png` |
| 深色主题首页/设置 | 通过：`data-theme=dark`、文字 `rgb(233,237,243)`，无样式错乱 | `dark-home.png`、`dark-settings.png`、`dark-metrics.json` |
| 移动端 390×844 抽屉/首页 | 通过：`overflowX=false`，抽屉可打开 | `mobile-drawer.png`、`mobile-drawer-metrics.json` |
| 后端 PRD 复审 | 37 项硬指标有证据；真实缺口 4 项（真实 Key、语言 i18n、彩蛋后半句、Plan 真实旅程） | `audit/31-后端PRD差距.md` |

累计回归：主 E2E 78/78+4/4、补充 8/8、交互 18/18（均在 UI 改动后复跑，exit 0）。

---

## 17. 补验 7：按原稿 P16/P04 对齐子代理展示（2026-12-05 18:05）

| 原稿要求 | 实现 | 证据 |
|---|---|---|
| P16：主对话模型回复后逐行显示「标识 + 子智能体 + 主代理起的名字」，可同时多个并列 | 已实现：`turn-agents` 纵向行，`[budian 标识] 子智能体 · <name> · 已完成 · 时长` | 截图 `ui-polish/after-extra/chat-tools.png`；E2E 断言「主对话出现子智能体启动行」 |
| P16：主代理「工作中 X 分 Y 秒」常驻 | 已有：运行中 `active-line`「工作中 + 计时」，每秒刷新 | `ui.css`/`app.js` running 分支；E2E 运行截图 |
| P04/§7：只有运行中的子代理和主代理在列表中，已完成的不能留在列表 | 已实现：右栏 agents 列表过滤 running；空状态文案「没有运行中的子代理」，主对话启动行仍可点开详情 | E2E 断言「已结束子代理不在右栏列表（只列运行中）」 |
| 「前往供应商获取 API Key」外链观感 | 已改为描边小 chip | `ui-polish/after-extra/settings-model.png` |

回归：主 E2E 78/78+4/4、补充 8/8、交互 19/19，全部 exit 0。

---

## 18. 补验 8：审计 P0/P1 修复（2026-12-05 19:05，HEAD 见上）

两份独立审计（`audit/35-前端全量PRD审计.md` P1×6、`audit/36-后端PRD逐条复核.md` P0×1+P1×9）落地修复：

| 审计编号 | 问题 | 修复 | 验证 |
|---|---|---|---|
| P0-01 | Linux/Android 保存 API Key 500（macOS Keychain 硬依赖） | `FileSecretStore`（0600 原子写）+ 平台自动选择 + Keychain 缺失转 SettingsError | `test_secret_store.py` 6 项（含 PUT 带 Key 200、权限 0600） |
| P1-05 | 压缩 summary 实例级共享，跨会话串话 | `_last_compaction_summaries` 按会话隔离 | 相关压缩测试通过 |
| P1-04 | 工具 arguments 落库 20k 截断 | 对齐 `max_stored_tool_chars`（2M） | 全量回归 |
| P1-07 | @all 不达主代理 | 子代理广播同时注入/唤醒主代理 | 代码路径 + agent 回归 11 项 |
| P1-08 | 只读子代理越权（可改 goal/plan/联网） | 白名单收窄为纯读+通信（PRD:111） | agent 回归 |
| P1-06 | goal 续跑 20 次静默停止 | 安全阀提至 100（可配置），顶点事件说明原因 | goal 回归 5 项 |
| P1-03 | 原生搜索未在系统提示说明（PRD:89） | 命中 server_tool_models 时注入说明段 | 代码 + prompt 测试 |
| F-P1-1 | 左栏拖宽无效（--left:218px 硬编码） | 删除两处覆盖 | 浏览器实测 `--left 236→352px`、grid 同步 352px |
| F-P1-3 | 工具展开未限 5 行 | `.trace-output`/`.diff-code` 限 `calc(5*1.65em)` | 浏览器实测 maxHeight=192px（≈5 行） |
| F-P1-4 | 折叠汇总缺「写入/修改/Shell」拆分 | 按 kind 拆分统计（PRD:196-200） | 代码断言 + demo 渲染 |
| F-P1-5 | Skill 安装无入口 | 设置→Agents「安装 Skill」→ POST /api/skills + 已装列表 | 浏览器实测按钮与列表出现 |
| F-P1-6 | ultra 会写进供应商配置 | 前端保存过滤 + api-bridge 过滤 + 后端 upsert 清洗（仅 ultra 的模型 400） | `test_secret_store.py` 2 项 |
| （新增） | 标准档位无行为调优（用户要求） | `EFFORT_TUNING` 六档（none→max）递进口径；Ultra 仍用原文全文不叠加；child 不注入 | `test_prompt_guidance.py` 10 项 + 运行时链路实测（High 档文本进 ChatRequest） |

回归：后端 **330 passed**；E2E 主 78/78+4/4、补充 8/8、交互 19/19，全部 exit 0。

未修（已登记）：P1-01（默认 mock 与 router 启动方式，属部署口径）、P1-02（router 模式 /api/usage 409）、P1-09（Go 三协议 effort 字段，无 Key 无法验证）、F-P1-2（子代理卡片呈现——与交互 E2E 断言矛盾，以 E2E 为准待人工复核）。

## 19. 补验 9：P1-01/02 与 F-P1-2（2026-12-05 19:25）

| 项 | 处置 | 验证 |
|---|---|---|
| P1-01 供应商配置与运行时断链 | mock 模式下一旦保存「已启用且带 Key」的供应商，启动与 health 自动升级 router，无需手动环境变量；无 Key 仍为 mock 演示（不冒充真实） | `test_secret_store.py`（health mock→router 升级断言），8 项 |
| P1-02 router 模式 /api/usage 409 | 从已保存的 OpenCode Go 供应商（hostname=opencode.ai、path=/inference/go）取 Key 调真实端点；无 Key 时 409 detail 给出行动指引 | `test_usage_router_mode_uses_saved_go_key`（mock 传输层断言 URL 正确） |
| F-P1-2 子代理卡片不呈现 | **审计误报关闭**：审计截图基线是旧 dist；当前 HEAD 真实路径实测「子智能体 调研子代理 已完成」启动行正常出现 | 交互 E2E 19/19（含「主对话出现子智能体启动行」断言） |

回归：后端 **332 passed**。剩余待办收敛为：P1-09（Go/DeepSeek 参数口径，等外部资料与 Key）、彩蛋 6–8 后半句（等内容）、真实 Key 联调。

## 20. 补验 10：P2 批量修复 + 行为评估协议（2026-12-05 19:50）

| 项 | 修复 | 验证 |
|---|---|---|
| B-P2-01 空 answers 500 | 400 + QuestionError 透出 | 全量回归 |
| B-P2-04 Ultra 不达子代理 | U-01 口径：全文对所有代理生效（spawn 剥离仍由工具层兜底） | prompt 测试 19 项 |
| B-P2-05 ultra→max 硬编码 | 传输档 = 目录 efforts 末项（支持自定义档位，PRD:146） | 代码 + 回归 |
| B-P2-06 max_tokens 从未传递 | router.output_limit(model) → ChatRequest（三适配器本就尊重该字段） | 回归 |
| B-P2-07 并发 8 硬编码 | `Settings.max_subagents`（默认 8，`BUDIAN_MAX_SUBAGENTS` 可调） | 回归 |
| B-P2-08 api_key_configured 假阳性 | 以 secrets 真实 Key 为准（无 Key=false） | `test_secret_store.py` 9 项 |
| B-P2-11 Shell 缓冲 200k | 2M（dropped_bytes 照记） | 回归 |
| B-P2-13/21 reasoning 不落库 | assistant.message 携带 reasoning（限 4000），刷新可回放 | 回归 |
| B-P2-17/18 | x-opencode-session 三适配器均只发 Go；router models 去重 | 回归 |
| F-P2-1 首页 gauge 隐藏 | 五项常驻（PRD:176），首页显示 | E2E 78/78 |
| F-P2-3 提问卡过大 | 高度收敛 184px 内滚（接近输入框尺寸） | E2E 回归 |
| F-P2-5/6 状态行缺空格 | CSS 间距 | 截图复核 |
| F-P2-7 供应商名重复首字 | 列表行隐藏首字母徽标 | E2E |
| F-P2-10 彩蛋无占位提示 | 「你说的对，但是……（整句待补）」 | greeting 输出验证 |
| 新增 | **行为评估协议** `scripts/behavior_eval.py` + `behavior_cases.json`（10 用例：该委派×4/不该委派×3/诚实性×3，档位对比模式，mock 守卫拒绝冒充） | mock 下正确拒绝（exit 2） |

回归：后端 **333 passed**；E2E 78/78+4/4、8/8、19/19 全部 exit 0。
未修登记：P2-02（提问超时对非阻塞无效——语义待裁）、P2-12（压缩摘要含全量事件——核心算法改动风险高）、P2-14（逐秒后端流式——架构级）、P2-15/16/19/23（低收益或依赖真实模型）、F-P2-2（标签单独关闭——语义待裁）、F-P2-8/9（PRD 未要求/大工程）。
