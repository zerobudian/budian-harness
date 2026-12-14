# 02 · 后端子系统索引（Providers / Tools / Settings / Queue / Context / Policy）

> 约定：路径相对 `backend/budian_harness/`，行号对应当前工作区文件（人工通读，非脚本提取）。
> 标注「待确认」= 读取范围内无法自证，需交叉验证。

## 0. 总览

| 子系统 | 入口 | 核心类 |
|---|---|---|
| Providers | `providers/__init__.py` | `ProviderRouter`、4 个适配器、`RetryingProvider` |
| Tools | `tools/registry.py:63` | `ToolRegistry`、35 个内置工具 + 2 个 MCP 工具 |
| Settings & Secrets | `settings_store.py` | `SettingsStore`、`FileSecretStore`/`KeychainSecretStore` |
| Skills & MCP | `skills.py`、`mcp.py` | `SkillManager`、`MCPManager`/`MCPClient` |
| Queue & Questions | `queue.py`、`questions.py` | `QueueRegistry`、`SQLiteSessionQueue`、`QuestionManager` |
| Scheduling | `schedules.py:107` | `ScheduleRunner`（20s tick，错过只补最近一次） |
| Context & Stats | `session_stats.py`、`prewarm.py`、`compression.py` | `StatsAccumulator`、`CachePrewarmer`、`TextGZipMiddleware` |
| Policy & Retention | `permissions.py`、`approval_rules.py`、`retention.py` | `PermissionManager`、`classify_shell`、`gc_*` |

---

## 1. Providers

### 1.1 模块职责
把「模型 id + 消息」翻译成各家线上协议，产出统一的 `Chunk` 流；不持有会话状态，不写事件库（`router.py:1-5`）。

### 1.2 类/函数清单

| 名字 | 文件:行号 | 作用 |
|---|---|---|
| `Message` | `providers/base.py:8` | 归一化消息（role/content/tool_calls/reasoning_content） |
| `ChatRequest` | `providers/base.py:18` | 单次请求：model/messages/effort/tools/**tool_ir**/server_tools |
| `Chunk` | `providers/base.py:33` | 流单元，type ∈ text/reasoning/tool_call/usage/done |
| `ProviderError` | `providers/base.py:42` | 携带 status_code 与 **retryable** |
| `Provider` | `providers/base.py:49` | 协议：`async stream(request)` |
| `RetryingProvider` | `providers/retry.py:9` | 首个 chunk 前重试（默认 5 次 / 5s） |
| `MockProvider` | `providers/mock.py:9` | 离线确定性回复；含两个演示触发词 |
| `OpenAIChatProvider` | `providers/openai_chat.py:28` | Chat Completions SSE 适配 |
| `OpenAIResponsesProvider` | `providers/openai_responses.py:129` | Responses 事件流适配 |
| `AnthropicMessagesProvider` | `providers/anthropic_messages.py:47` | Messages SSE 适配 |
| `OpenCodeGoProvider` | `providers/opencode_go.py:15` | 按 catalog 的 protocol/efforts 二次分派到上面三者 |
| `ProviderRouter` | `providers/router.py:43` | 模型 id → 适配器；持有按事件循环区分的连接池 |
| `RouterError` | `providers/router.py:33` | 无可用 provider / 无 Key / 协议不支持 |
| `ModelCatalog` | `providers/catalog.py:173` | `/v1/models` 拉取 + TTL 300s 缓存（`:182` list_models，`:195` 缓存判定） |
| `DeepSeekCatalog` | `providers/catalog.py:225` | DeepSeek 侧模型清单（结构同上） |
| `normalize_live_model` / `normalize_deepseek_model` | `providers/catalog.py:121` / `:151` | 远端记录 → `{protocol, base_url, efforts, source}` |
| `preset_models` / `deepseek_preset_models` | `providers/catalog.py:103` / `:107` | 预设回退清单 |

### 1.3 对外契约
- 输入：`ChatRequest`；输出：`AsyncIterator[Chunk]`，**恰好一次** `done`（`openai_responses.py:345-346`、`anthropic_messages.py:254-255` 兜底）。
- 异常：仅 `ProviderError` 跨边界；`retryable=True` 仅用于 429/5xx/网络类（`openai_chat.py:132`、`anthropic_messages.py:167`、`openai_responses.py:213`）。
- 认证：无 Key 直接 `ProviderError(401)`（`openai_chat.py:118-119`）；`x-opencode-session` 仅在 `opencode.ai` 主机发送（`openai_chat.py:71-72`）。
- 共享连接池：`Router._shared_client()` 按 `id(loop)` 缓存，`aclose()` 关停（`router.py:63-103`）；同步上下文返回 `None` 让适配器自建。

### 1.4 供应商适配矩阵

| 协议 | 适配器 | effort 字段名 | 流式事件映射 | usage/cache 字段来源 |
|---|---|---|---|---|
| openai-chat | `openai_chat.py:28` | `body[effort_field]`，仅当构造时给了字段名（`:55`、`:101-102`）。DeepSeek/OpenCode 传 `reasoning_effort`（`router.py:199`、`opencode_go.py:49`）；裸 OpenAI 不传 | SSE `data:` → `delta.content`→text；`reasoning_content`/`reasoning`→reasoning；`delta.tool_calls`→tool_call；`finish_reason`→done；`[DONE]`→done（`:139-189`） | 事件自带的 `usage` 原样透传，保留 `opencode` 子对象（`:161-166`） |
| openai-responses | `openai_responses.py:129` | `reasoning.effort`（`:182-183`，无字段名协商） | `response.reasoning_summary_text.delta/done`、`reasoning_text.*`、`content_part.done`、`output_text.delta`、`output_item.done`(function_call)、`response.completed/failed/incomplete`、`error`（`:255-343`） | 仅 `response.completed.usage`；`_normalize_usage` 把 input/output→prompt/completion，`output_tokens_details.reasoning_tokens`→`completion_tokens_details`（`:12-35`） |
| anthropic-messages | `anthropic_messages.py:47` | `output_config.effort`（`:138-139`；官方 Anthropic 无此字段，属 OpenCode Go 网关约定 → 待确认） | `content_block_start`(tool_use)、`content_block_delta`(text_delta/thinking_delta/input_json_delta)、`content_block_stop`→tool_call、`message_start/message_delta`→usage、`message_stop`→done（`:201-252`） | input/output_tokens→prompt/completion（`:14-26`）；`cache_read_input_tokens` **未映射** |
| opencode-go（分派） | `opencode_go.py:15` | 统一 `reasoning_effort`，但先校验 catalog `efforts`（`:31-37`），不在列表则报错 | 透传内层适配器 | 透传内层 |
| mock | `mock.py:9` | 忽略 | 文本按 12 字切片 + usage + done（`:60-70`） | 估算 `len/4`，`billing_source=mock`（`:64-69`） |

---

## 2. Tools

### 2.1 框架
- `ToolSpec`（`tools/base.py:11`）：name/description/parameters/**sensitive**/**read_only**；`ToolContext`（`:36`）：session_id/run_id/workspace/store/mode/data_dir/emit。
- `ToolResult.clipped`（`tools/base.py:25`）、`clip_preserving_envelope`（`:73`，保护 UNTRUSTED 信封首尾成对）、`wrap_untrusted`（`:90`）。
- `externalize_tool_output`（`tools/base.py:142`）：超阈值结果落 `<data_dir>/tool-outputs/<stem>.txt`（0600，原子 `os.replace` 语义由 chmod+fdopen 保证），失败返回 `None` 回退旧行为；回执 = 头 4000 + 提示 + 尾 1000（`:96-139`）。
- `default_registry`（`tools/registry.py:63`）：35 个内置工具；MCP 两件套**仅当启动时配置了服务器**才注册（`:99-101`）。
- 并行判定：只读且非 sensitive 才可并行（`runtime.py:1965`）；批准优先回串行。

### 2.2 工具清单（37 个）

| 工具名 | 实现文件:行号 | sensitive | read_only | 一句话能力 | 关键参数 |
|---|---|---|---|---|---|
| read_file | `tools/files.py:72` | 否 | 是 | 带行号读文本，可读工作区外（挡 data_dir） | path, offset, limit≤2000 |
| write_file | `tools/files.py:132` | 是 | 否 | 整体覆盖写并回传 +/− 与 patch | path, content |
| edit_file | `tools/files.py:173` | 是 | 否 | 精确串替换，`old_string` 须唯一 | path, old_string, new_string, replace_all |
| list_dir | `tools/files.py:228` | 否 | 是 | 列目录（depth≤3，跳过 .git 等） | path, depth |
| shell | `tools/shell.py:737` | 是 | 否 | 前台执行，超时≤900s，可被转入后台 | command, timeout_seconds |
| shell_start | `tools/shell.py:796` | 是 | 否 | 后台启动长任务 | command, label |
| shell_read | `tools/shell.py:838` | 否 | 是 | 读后台任务输出（offset/limit 分页） | shell_id, offset, limit |
| shell_stop | `tools/shell.py:872` | 否 | 否 | 杀后台任务进程组 | shell_id |
| wait | `tools/shell.py:896` | 否 | 否 | 空等 0–900s | seconds, reason |
| update_plan | `tools/state.py:19` | 否 | 否 | 整体替换计划并推 `plan.updated` | items[{id,text,status}] |
| set_goal | `tools/state.py:303` | 否 | 否 | 建 draft 目标（active 时拒绝） | text |
| edit_goal | `tools/state.py:323` | 否 | 否 | 改 draft/active 文本 | text |
| start_goal | `tools/state.py:343` | 否 | 否 | draft→active | — |
| complete_goal | `tools/state.py:359` | 否 | 否 | 同 run 二次调用才 completed | — |
| block_goal | `tools/state.py:400` | 否 | 否 | 同 run 二次调用才 blocked | reason |
| pause_goal | `tools/state.py:450` | 否 | 否 | active→paused | — |
| resume_goal | `tools/state.py:466` | 否 | 否 | paused→active | — |
| delete_goal | `tools/state.py:482` | 否 | 否 | 任意态→deleted（留事件） | — |
| ask_user | `tools/ask.py:12` | 否 | 否 | 非阻塞提问，下一轮注入答案 | questions[{question,options≤6,allow_custom}] |
| spawn_agent | `tools/agents.py:15` | 是 | 否 | 后台起子代理（≤8） | name, description, prompt, permission |
| send_agent_message | `tools/agents.py:62` | 否 | 否 | 给子/父代理发消息，非阻塞 | target, message, kind |
| broadcast_agent_message | `tools/agents.py:97` | 否 | 否 | @all 广播 | message |
| list_agents | `tools/agents.py:116` | 否 | 是 | 列运行中子代理 | — |
| kill_agent | `tools/agents.py:138` | 否 | 否 | 终止子代理 | target |
| search_history | `tools/history.py:9` | 否 | 是 | 本会话事件关键词检索 | query, limit≤200 |
| read_history | `tools/history.py:40` | 否 | 是 | 按 event_id 读全文（字符分页） | event_id, offset, limit≤500k |
| read_skill | `tools/skill.py:53` | 否 | 是 | 读已安装 SKILL.md 全文 | name |
| install_skill | `tools/skill.py:11` | 是 | 否 | 装工作区内 .md/.zip（同名替换） | path |
| read_image | `tools/image.py:10` | 否 | 是 | 图片挂到下一轮上下文（≤10MB） | path |
| present_files | `tools/present.py:49` | 是 | 否 | 登记交付文件、发 `deliverables.presented`（限工作区、去重、≤20 个/50MB） | files[{path,title,description}] |
| schedule_task | `tools/schedule.py:35` | 是 | 否 | 建/改/列/暂停/恢复/删定时任务；改触发条件会按现在重算下次时间；支持每 N 小时对齐整点 | action, id, title, prompt, every, every_hours, minute, at, days, session_id |
| web_search | `tools/web.py:324` | 否 | 是 | DeepSeek Search API | query≤128, count≤50, need_content |
| web_fetch | `tools/web.py:375` | 否 | 是 | 直连抓网页（DoH+SSRF 守卫） | url≤8192 |
| browser | `tools/browser.py:109` | 是 | 否 | 转发 agent-browser CLI 一条命令 | command, session, timeout_ms |
| update_directives | `tools/directives.py:19` | 否 | 否 | 维护两会话记忆，可持久化到 AGENTS.md | user_instruction, session_rules, persist_rules |
| mcp_list | `tools/mcp.py:54` | 否 | 是 | 列 MCP 工具与完整 schema | server |
| mcp_call | `tools/mcp.py:98` | 是 | 否 | 调 MCP 工具（结果包 UNTRUSTED） | server, tool, arguments |

> 注：`shell_read`/`shell_stop` 都不是 sensitive，`PermissionManager` 对 `sensitive=False` 直接放行（`permissions.py:71-72`）。

### 2.3 契约
- 错误通过 `ToolResult(is_error=True)` 返回，**不抛**（`tools/web.py:353`、`tools/agents.py:54`、`tools/browser.py:189`）。
- 第三方内容必须 `wrap_untrusted`（web/mcp/browser 一致）。
- 大结果外置由 runtime 统一做：阈值 `tool_output_externalize_threshold=32768`，之后才走 `tool_output_limit`(50k) 与 `max_stored_tool_chars`(2M)（`runtime.py:2229-2266`、`config.py:57-65`）。

---

## 3. Settings & Secrets

| 名字 | 位置 | 作用 |
|---|---|---|
| `ModelConfig` | `settings_store.py:35` | id/name/context/output/image/native_search/efforts/default_effort/protocol/economy_context |
| `ProviderConfig` | `settings_store.py:50` | id/name/protocol/base_url/enabled/models/api_key_ref |
| `MemorySecretStore` | `:70` | 测试用内存密钥 |
| `KeychainSecretStore` | `:100` | macOS `security`；缺二进制转 `SettingsError`（`:129-134`） |
| `FileSecretStore` | `:179` | Linux/Android 默认 `secrets.json`，0600 原子写，内存缓存（`:197-230`） |
| `default_secret_store` | `:251` | darwin→Keychain，其余→文件 |
| `SettingsStore` | `:564` | load/save/upsert/delete/set_enabled；写前 `_validate_provider`（`:354`） |
| `default_settings` | `:472` | DeepSeek + OpenCode Go 两个预设（5 个 OpenCode 模型） |
| `load/save_basic_settings` | `:863` / `:887` | `data_dir/basic.json`：自定义指令/agents 开关/max_subagents/审计员/预热 |
| `basic_settings_generation` | `:833` | 进程内保存代次，规避 mtime 粒度 |

契约：`settings.json` 绝不含明文 Key（`_provider_from_dict:451-452` 直接拒绝 `api_key` 字段）；密钥 ref 即 provider id（`upsert_provider:766-767`）；`ultra` 档位拒绝落盘（`:750-759`）。

---

## 4. Skills & MCP

| 名字 | 位置 | 作用 |
|---|---|---|
| `SkillError` | `skills.py:28` | 校验/安装失败 |
| `_split_frontmatter` / `_parse_yaml` | `:61` / `:117` | 解析 `---` 头；无 PyYAML 时用 `_parse_simple_yaml`（`:77`） |
| `_validate_zip_entry_name` | `:163` | 拒绝对路径/`..`/反斜杠/NUL |
| `_read_zip_entry` | `:188` | 单条目 ≤1MB，流式读 |
| `SkillManager.install` | `:241` | .md/.zip 分发；staging→rename 原子替换（`:409`、`:438`） |
| `SkillManager._install_zip_archive` | `:289` | 加密/符号链接/文件数/解压总量全部设限 |
| `SkillManager.list_skills` / `get_skill` | `:493` / `:525` | 目录即真相；按 (mtime,ctime,size,ino) 缓存，拒绝符号链接 |
| `SkillManager.uninstall` | `:616` | rename 到 `.trash-*` 再删 |
| `MCPServerConfig` / `load_server_configs` | `mcp.py:37` / `:53` | 读 `mcp_servers.json`，坏条目跳过 |
| `MCPClient.start` | `:101` | stdio 起进程 + initialize 握手；失败即 kill |
| `MCPClient._read_loop` | `:165` | 按 id 派发响应；管道断 → 全部 pending 失败并复位以便重启 |
| `MCPClient._request` | `:252` | 30s 超时 + stderr 尾附错误 |
| `MCPClient.list_tools/call_tool` | `:300` / `:323` | tools/list 缓存；tools/call 原样返回 |
| `MCPManager` | `:333` | 懒启动，按名字复用 client；`close` 逐个关 |

契约：MCP 工具名/描述/schema 与返回内容均为第三方数据（`tools/mcp.py:14-17`、`:142-147`）；`MCPManager` 只在构造时读配置（`mcp.py:338`），故**改配置需重启**（配合 `registry.py:99`）。

---

## 5. Queue & Questions

| 名字 | 位置 | 作用 |
|---|---|---|
| `QueuedMessage` | `queue.py:27` | text/model/effort/mode/images/language/status/error |
| `SessionQueue` | `:40` | 进程内 FIFO；仅 `queued` 计入容量（`:56-57`、`:82`）；`pop_next` 即置 sent |
| `SQLiteSessionQueue` | `:158` | 持久队列；`BEGIN IMMEDIATE` + CAS 抢占（`:212-234`）；`revert_promotion` 防丢消息（`:236`） |
| `QueueRegistry` | `:299` | 每会话一个队列；有 `db_path` 则用 SQLite（`:316-317`） |
| `QuestionManager.create` | `questions.py:48` | 非阻塞登记 + `question.asked` 事件 |
| `QuestionManager.ask` | `:68` | 阻塞版（**当前无调用方**） |
| `QuestionManager.answer` | `:116` | 归一化答案并 resolve；重复/过期返回 False |
| `_normalize_questions` / `_normalize_answers` | `:167` / `:226` | 选项 ≤6、label 唯一、`qN` 题号、A/B/C 字母与大小写兜底（`_canonical_choice:293`） |
| `cancel_run` | `:152` | 用 `None` 哨兵解阻塞（不用 Future.cancel） |

契约：状态机 `queued → sent|cancelled|failed`；队列满抛 `QueueError`；生产连的是 SQLite（`runtime.py:462`）。

---

## 6. Context & Stats

| 名字 | 位置 | 作用 |
|---|---|---|
| `_usage_numbers` | `session_stats.py:80` | 归一化 input/output/cached/reasoning；缓存字段三选一（`:93-97`） |
| `StatsAccumulator.feed` | `:161` | 增量折叠事件；重试步骤覆盖同 step 用量而非重复累加（`:218-222`） |
| `StatsAccumulator.result` | `:239` | 有 run 用量用 run，否则用 step 之和；再叠加孤儿用量（`:256-267`） |
| `collect_session_stats` | `:335` | 一次性全量扫描入口 |
| `format_tokens` / `format_duration` | `:355` / `:373` | 面板展示 |
| `CachePrewarmer.record` | `prewarm.py:89` | 记最近请求前缀（每会话一条，最多 3 会话） |
| `CachePrewarmer.run_once` | `:146` | 跳过运行中/归档/离线 provider，重放前缀 + "OK"，max_tokens=1 |
| `prewarm._consume` | `:208` | 只统计 usage，丢弃正文；读 `cache_read_input_tokens`（`:219-223`） |
| `TextGZipMiddleware` | `compression.py:89` | 白名单文本类型 gzip；`/api/` 流式与非定长响应一律透传（`:186-195`） |
| `_flush_buffered` | `:241` | 定长缓冲压缩，重写 Content-Length 与 Vary（`:255-259`） |

契约：单轮 stats 的 `steps` 实际是 `tool.call` 事件数（`:319`），`files_changed` 按路径去重（`:232-235`）；`last_seq` 供增量喂入，日志被替换时调用方须全量重建（`:140-142`）。

---

## 7. Policy & Retention

| 名字 | 位置 | 作用 |
|---|---|---|
| `classify` | `approval_rules.py:163` | 只有 `shell` 参与规则判定 |
| `classify_shell` | `:125` | 元字符黑名单（`:22`）→ shlex → 只读白名单（`:24-29`）+ git 子命令白名单（`:31-34`）+ 按命令拦危险 argv（`:41-64`） |
| `_touches_secrets` | `:118` | 命中 secrets.json/harness.sqlite3/settings.json 等不自动放行 |
| `NON_SENSITIVE_TOOLS` | `permissions.py:14` | 免审批名单（ask_user/wait/plan/goal/history/read_skill/list_agents） |
| `PermissionManager.authorize` | `:58` | full 直通 → 非敏感直通 → 记忆直通 → 确定性规则 → AI 审计（25s 超时）→ 人工审批（600s） |
| `resolve` / `pending` / `cancel_run` | `:149` / `:160` / `:166` | allow / allow_always(记住) / deny |
| `gc_uploads` | `retention.py:92` | 超期且未被排队消息/历史引用才删，默认 7 天 |
| `gc_tool_outputs` | `:126` | 外置工具输出默认 30 天回收 |
| `queued_upload_paths` / `historical_upload_paths` | `:21` / `:61` | 引用集来源：queue_messages + `user.message` 事件 |
| `Directives` | `directives.py:48` | user_instruction≤750 / session_rules≤500；`sanitize` 去 Cc/Cf 隐藏字符（`:34`） |
| `merge_update` / `reminder_section` | `:92` / `:117` | 差量通知；系统提示重建时才整段并入（`:146`） |
| `append_rules_to_agents_md` | `:161` | 长期规则写工作区 AGENTS.md（幂等） |
| `ToolIR` / `render_*` | `tool_ir.py:59` / `:140-152` | 供应商无关工具定义；`normalize_schema` 强制 object root（`:36`） |
| `for_model` / `gemini` / `moonshot` | `tool_schema.py:215` / `:96` / `:190` | 按模型族修正 schema（`_FAMILY_PATTERNS:212`） |
| `ToolSpec.sensitive/read_only` | `tools/base.py:15-16` | 审批与并行判定的唯一权威来源（`runtime.py:2174`） |

---

## 8. 风险与陷阱（真实问题）

**R1 后台任务跨会话可读可杀（权限边界）。** `ShellManager.read`（`tools/shell.py:631-652`）与 `stop`（`:654-671`）只按 `shell_id` 查找，不校验 `session_id`；`shell_read`/`shell_stop` 两工具只传 id（`:858`、`:887`），且 `sensitive` 均为 False → `PermissionManager` 直接放行（`permissions.py:71-72`）。后果：A 会话模型猜/复用 id 即可读 B 会话命令输出或杀其进程。

**R2 `/proc` 绕过「应用数据目录不可读」保护。** `_denied_path` 只挡 `ctx.data_dir`（`tools/files.py:23-41`），`read_file` 接受任意绝对路径（`:88-89`）；而 API Key 支持环境变量注入（`config.py:32-36`）。`read_file("/proc/self/environ")` 不在拦截范围 → 可能把 Key 读进上下文与事件库。建议按「敏感路径白名单+环境变量脱敏」再收一层（待确认是否有上游拦截）。

**R3 Anthropic 缓存命中统计恒为 0（统计不一致）。** `anthropic_messages._normalize_usage` 只映射 input/output（`anthropic_messages.py:14-26`），`cache_read_input_tokens` 留在原键；`session_stats._usage_numbers` 只看 `cached_tokens`/`prompt_cache_hit_tokens`/`opencode.tokens.cache_read`（`session_stats.py:93-97`），因此面板 cache_hit_rate 永远 0；而 `prewarm` 却读了该字段（`prewarm.py:219-223`）→ 两处口径冲突。

**R4 正常结束的 run 不回收未回答的提问。** `QuestionManager.create` 把问题写进 `_meta`/`_run_pending`（`questions.py:63-64`），而 `cancel_run` 只在 `CancelledError`/`Exception` 分支调用（`runtime.py:1746-1747`、`:1769-1770`）；正常完成路径没有清理。`AskUserTool` 走的正是 `create`（`tools/ask.py:91`），阻塞式 `ask()` 无人调用（`questions.py:68`）→ 未答问题会一直出现在 `pending()` 里。

**R5 browser 输出先全量进内存，超时只杀直接子进程。** `communicate()` 无上限地把 stdout/stderr 读进内存（`tools/browser.py:193`），`MAX_OUTPUT_CHARS` 在事后才截断（`:202-204`）；超时仅 `process.kill()`（`:195-196`），未杀进程组 → 大 snapshot 可能顶高内存，CLI 后代进程可能泄漏。

**R6 重试只会「等」不会「退避」。** `RetryingProvider` 固定 `delay=5s`、最多 5 次（`providers/retry.py:16-44`），最坏叠加 20s 空等；且循环末尾的 `raise ProviderError(...)`（`:45`）不可达（每次失败要么 return、要么 raise、要么 sleep 后续跑），属死代码。

**R7 文件密钥缓存永不失效。** `FileSecretStore._load` 命中 `_cache` 即返回（`settings_store.py:197-210`），仅 `_save` 更新缓存（`:230`）→ 外部改写 `secrets.json`（换 Key/吊销）必须重启进程才生效，且无法感知。

**R8 macOS Keychain 用 argv 传明文密钥。** `security add-generic-password ... -w <secret>`（`settings_store.py:140-149`）→ 密钥短暂出现在进程参数列表（`ps` 可见），对多用户机器是实际泄露面。

**R9 外置结果回执指向会被删除的文件。** 回执里写死 `full output saved to <path>`（`tools/base.py:125-130`），而 `gc_tool_outputs` 30 天后按 mtime 删除（`retention.py:135-159`）→ 老事件里的路径失效，模型/用户按回执去读会失败（事件正文仍在，可 read_history 兜底）。

**R10 文件写入非原子。** `write_file` 直接 `write_text`（`tools/files.py:155`）、`edit_file` 同样（`:210`），无临时文件+rename、无锁、无 fsync → 并发或崩溃可能留半截文件；同时 `write_file` 不限制工作区，任意绝对路径都能写，唯一闸门是 sensitive 审批。

**R11 DeepSeek 被强制开启 thinking。** `_build_openai_chat` 固定注入 `extra_body={"thinking": {"type": "enabled"}}`（`providers/router.py:200`）→ 即便 `effort=low` 也无法关闭思考，与档位语义/成本预期冲突（是否该随 effort 联动：待确认）。

**R12 工具定义分支判据不一致（潜伏）。** `anthropic_messages` 仅在 `request.tools` 非空时才渲染 `tool_ir`（`anthropic_messages.py:140-145`），而 chat/responses 以 `if request.tool_ir` 为主（`openai_chat.py:103-108`、`openai_responses.py:186-191`）；当前 runtime 两者都传（`runtime.py:1525-1526`）故未触发。附带两处：chat 的 tool_ir 分支不写 `tool_choice`；responses 完全忽略 `server_tools`（DeepSeek 原生搜索在 responses 协议下静默丢失）。

**R13 死代码/空实现伪装成行为。** `directives.reminder_section` 的「无变化就保持字节一致」分支只有 `pass`（`directives.py:128-130`）；`append_rules_to_agents_md` 用子串判断幂等（`:178`），规则是既有文本子串时会被误判为已写入。

**R14 吞异常清单（可观测性缺口）。** `Router.aclose` 全捕获 `pass`（`router.py:99-103`）；`ShellManager._emit` 吞掉事件推送失败（`tools/shell.py:125-130`）；`permissions.authorize` 对审计员异常一律降级为 `None`（`permissions.py:89-96`）；`skills._skill_names` 遇 `OSError` 返回空列表（`skills.py:484-485`）。均无日志，故障时只能靠现象推断。
