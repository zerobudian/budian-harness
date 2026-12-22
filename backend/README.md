# Budian Harness 后端

Python 本地运行时。前端 `dist/` 保持冻结，本目录通过 REST + WebSocket 对接现有 UI；启动时可直接把 `../dist` 挂到 `/`。

当前状态：核心运行时和前端桥接已实现；测试数量随改动变化，以实际运行的 `pytest` 输出为准。浏览器使用脚本化供应商验证了带令牌的附件、审批、提问、子代理及文件预览。Go 三种协议和工具回环已离线测试；本轮未使用真实供应商密钥。

逐页实现情况与缺口见 [`docs/prd-coverage.md`](docs/prd-coverage.md)；前端接入契约见 [`docs/frontend-integration.md`](docs/frontend-integration.md)。

## 运行

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 默认 router 模式：按设置页保存的供应商/模型路由
.venv/bin/budian-harness --data-dir .runtime

# 离线 mock（无需 Key）
.venv/bin/budian-harness --mock --data-dir .runtime

# DeepSeek 直连（Key 只从环境变量读，不落盘）
BUDIAN_PROVIDER=deepseek \
BUDIAN_DEEPSEEK_API_KEY='sk-...' \
.venv/bin/budian-harness --data-dir .runtime

# OpenCode Go（每位用户自己的 Key）
BUDIAN_PROVIDER=opencode-go \
BUDIAN_OPENCODE_API_KEY='oc_sk_...' \
.venv/bin/budian-harness --data-dir .runtime

# 设置页模式：按 settings.json 的供应商/模型路由，Key 在 macOS Keychain
BUDIAN_PROVIDER=router \
.venv/bin/budian-harness --data-dir .runtime

# 局域网 HTTPS（内网 CA；服务器监听 0.0.0.0，证书在 .runtime/tls/）
.venv/bin/budian-harness --host 0.0.0.0 --https --data-dir .runtime
```

打开 `http://127.0.0.1:8787` 加载现有 `dist/`。API 在 `/api/*`，WebSocket 在 `/ws/sessions/{id}`。`--https` 启用内网 CA 的 HTTPS，启动日志会打印 `lan-ca.crt` 路径；访问设备需先安装并信任该 CA。服务器证书每次启动按当前局域网 IPv4 重新签发，CA 本身会复用。

### ACP（Agent Client Protocol）

内置 ACP stdio 服务器，可直接被最新版 **dsh-go**（已适配 DSH Go 2.0.0 / 12160327）作为自定义 ACP Agent 原生接入，无需额外桥接进程。

```sh
# stdio 模式接入支持 ACP 的客户端（如 DSH）；不启动 HTTP/UI
.venv/bin/budian-harness --acp --data-dir .runtime
.venv/bin/budian-harness --acp --mock --data-dir .runtime
```

也可用 `budian-harness-acp` 入口。支持 `initialize`、`session/new`、`session/prompt`、`session/cancel`，把思考/正文/工具调用/计划/用量事件映射为 `session/update`；敏感工具审批与 `ask_user` 提问走 `session/request_permission`。会话管理覆盖 `session/load`（带历史回放）、`session/resume`、`session/list`、`session/close`、`session/delete`、`session/set_title`、`session/set_mode`（审批/完全权限两种模式），并广播可用斜杠命令。`configOptions` 提供模型与推理强度选择（含 Ultra；API 仍传 `high` 并注入 Ultra 提示词），支持 `session/set_config_option` / `session/options`。提示输入支持 `text`、`resource_link`、`resource`（文本及图片 blob）与 `image`；客户端传入的 `mcpServers`、音频输入与 `session/set_config_option` 的布尔选项暂不支持。

### 脚本入口

```sh
# 离线 mock，无需 Key
sh scripts/run-dev.sh

# OpenCode Go；先在当前终端导入你自己的 Key（值不写入仓库），
# 脚本只检查 BUDIAN_OPENCODE_API_KEY 是否存在，不读取/回显 Key
sh scripts/run-opencode-go.sh

# 测试
sh scripts/test.sh
sh scripts/test.sh -k goal       # 追加参数透传给 pytest
```

脚本均执行 `set -eu`、切到 `backend/`、使用 `.venv/bin/...`，不写死任何 Key。数据目录可用 `BUDIAN_DEV_DATA_DIR` / `BUDIAN_GO_DATA_DIR` 覆盖。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `BUDIAN_DATA_DIR` | `~/.budian-harness` | SQLite、设置、Skill 目录 |
| `BUDIAN_HOST` / `BUDIAN_PORT` | `127.0.0.1` / `8787` | 直接 CLI 与桌面端 sidecar 默认只绑本机；`start.sh` 默认 `0.0.0.0`；均可用 `BUDIAN_HOST` 覆盖（桌面端需显式设置才开放局域网） |
| `BUDIAN_HTTPS` | `0` | `1` 时 `start.sh` 加 `--https`；直接 CLI 用 `--https` |
| `BUDIAN_API_TOKEN` | 无 | 浏览器登录后使用同源会话；REST 和非浏览器 WS 支持 Bearer |
| `BUDIAN_PROVIDER` | `router` | `mock`、`deepseek`、`opencode-go`、`router` |
| `BUDIAN_DEEPSEEK_API_KEY` | 无 | DeepSeek Key |
| `BUDIAN_DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | DeepSeek 根地址 |
| `BUDIAN_OPENCODE_API_KEY` | 无 | OpenCode Go Key |
| `BUDIAN_OPENCODE_BASE_URL` | `https://opencode.ai/inference/go` | Go API 根地址 |
| `BUDIAN_DEFAULT_MODEL` | 当前供应商首个模型 | 默认模型 ID |
| `BUDIAN_RETRY_ATTEMPTS` / `BUDIAN_RETRY_DELAY` | `5` / `5` | 仅首 chunk 前重试 |
| `BUDIAN_MAX_TOOL_STEPS` | `50` | 单次运行工具轮上限 |
| `BUDIAN_APPROVAL_TIMEOUT` | `600` | 审批等待秒数 |
| `BUDIAN_QUESTION_TIMEOUT` | `600` | 问用户等待秒数 |
| `BUDIAN_TOOL_OUTPUT_LIMIT` | `50000` | 回传模型的工具结果上限 |
| `BUDIAN_COMPACT_THRESHOLD` | `0.75` | 上下文压缩阈值（代码默认 75%） |
| `BUDIAN_GOAL_AUTO_CONTINUE` | `true` | active 目标自动续跑 |
| `BUDIAN_MAX_GOAL_CONTINUATIONS` | `100` | 续跑上限，防止失控 |
| `BUDIAN_OPENCODE_EFFORT_FIELD` | 无 | 确认 Go 协议字段后再填；不猜 |
| `BUDIAN_SERVE_UI` | `true` | 是否挂载 `../dist` |
| `BUDIAN_BROWSER_CLI` | 无 | 显式指定 `agent-browser` 可执行文件 |
| `BUDIAN_BROWSER_TOOLS_DIR` | `~/.budian-harness/tools/agent-browser` | 受管 CLI 的 npm 安装目录；`start.sh` 与浏览器工具共用 |
| `BUDIAN_BROWSER_AUTO_INSTALL` | `true` | 缺失时自动安装 CLI 与浏览器；`0` 关闭 |

## 已实现

### 会话与事件

- SQLite 追加式事件日志：`sessions`、`events`、`runs`、`auto_approvals`。
- 用户消息、模型消息、工具调用/结果、文件变更、Shell、Goal、Plan、审批、提问、子代理事件全部落库。
- 稳定 ID、原始顺序、`search_history` / `read_history` 回读。
- 运行中追加消息进入 FIFO 队列，本轮结束后自动发出；支持撤回。
- 会话改名、置顶、归档、权限模式切换。
- 推理内容（CoT）：供应商返回的 reasoning 文本随 `assistant.message` 事件的 `reasoning` 字段落库，并以瞬态 `assistant.reasoning.delta` 推送给 UI；usage 保留 `reasoning_tokens` 计数，回传历史时重建 `reasoning_content`。

### 工具

| 工具 | 说明 |
| --- | --- |
| `read_file` / `list_dir` | 读取文本（带行号、分页）、列目录 |
| `grep` / `glob` | 只读正则逐行搜索（可加 `include` glob 过滤）与 glob 模式查找文件/目录；支持 `**`，跳过 `.git`/`node_modules`/`.venv` 等，不跟随符号链接，不泄漏数据目录 |
| `read_image` | 读取本地图片（PNG/JPEG/GIF/WebP，≤10 MB）并附加到下一轮模型上下文 |
| `write_file` / `edit_file` | 写入/精确替换；`edit_file` 支持 `edits` 顺序原子批量替换（任一校验/匹配失败不改文件，兼容原单次参数）；返回 `+N −M` 与 unified diff，推送 `file.changed` |
| `shell` | 前台命令，超时/退出码/输出，最长 900s |
| `shell_start` / `shell_read` / `shell_stop` | 后台 Shell、增量读取、停止 |
| `wait` | 最长 15 分钟 |
| `update_plan` | To Do / Plan 状态，推送 `plan.updated` |
| `update_experience` | 用短小可复用的经验/已验证事实/重复失败模式维护会话经验记忆（最多 12 条 / 1200 字符），推送 `session.experience` |
| `set_goal` / `edit_goal` / `start_goal` / `complete_goal` / `block_goal` | 目标状态机；`complete_goal` 二次确认 |
| `pause_goal` / `resume_goal` / `delete_goal` | 目标暂停/恢复/删除；删除写 `deleted` 状态，不删历史事件 |
| `ask_user` | 多问题、A/B/C 预设与自补选项；非阻塞，回答在下一工具轮注入或唤醒新运行 |
| `spawn_agent` | 启动子代理，最多 8 并发 |
| `send_agent_message` / `broadcast_agent_message` | 非阻塞消息/@all |
| `list_agents` / `kill_agent` | 运行中列表、停止 |
| `search_history` / `read_history` | 当前会话历史检索/按 ID 回读 |
| `read_skill` | 读取已安装 Skill 全文 |
| `present_files` | 登记工作区内交付文件（≤20 个、单个 ≤50 MB），推送 `deliverables.presented`，对话里出下载卡片 |
| `schedule_task` | 定时任务：间隔（`30m`/`2h`/`1d`）、每 N 小时对齐整点（`every_hours`+`minute`）或每天 `HH:MM` + 可选星期；`create`/`update`（改标题、prompt、触发条件、目标会话）/`list`/`pause`/`resume`/`cancel`，到点投递 prompt |
| `web_search` / `web_fetch` | DeepSeek Search/Fetch API；实时网页搜索与正文读取 |
| `check_harness_update` | 直接请求官方 CF 更新站清单，返回最新版本、发布时间与更新日志，并抓取 GitHub 最新 README，与当前本地版本比较；只读，不安装、不改更新状态；单个来源失败时仍返回其余可用内容 |

### 权限

- `approval`（自动审批）：敏感工具交给 AI 自动裁决，只在明显恶意时才拦下来问人。
- `full`（完全权限）：不拦截。
- 审批选项：`allow` / `allow_always` / `deny`；`allow_always` 写入 `auto_approvals`，后续同工具不再询问。
- 敏感工具调用前推送 `approval.requested`，通过 API 或 WS 解决。

### 上下文

- 默认 75% 阈值（`BUDIAN_COMPACT_THRESHOLD` 可覆盖；`config.py` / `session_stats.py` 默认 `0.75`）。
- 确定性轨迹压缩：用户消息与模型回答原文保留；旧工具结果截断并附 `[trace:<id>]`；文件变更保留 path/±行数；最新 Goal/Plan 固定进摘要。
- 模型摘要重写：压缩时把旧摘要与新轨迹摘要交给模型合并、去重、更新结论，失败时回退确定性摘要；当前活跃用户原话始终保留。手动与自动压缩期间通过瞬态 `context.compacting` / `context.compaction_finished` 通知前端，完成后写入持久 `context.compacted`。
- 原始事件永不删除；`read_history` 可按 trace ID 回读。
- 每次请求前检查历史占用；也支持 `POST /api/sessions/{id}/compact` 手动压缩。

### 模型与供应商

- DeepSeek：`deepseek-flash`，`thinking` + `reasoning_effort`，SSE、usage、图片。
- OpenCode Go：五个预设与实时 `/v1/models`；模型级协议（Chat/Responses/Anthropic）。
- 自定义供应商：设置页 CRUD；每供应商最多 20 模型；模型级协议、上下文、图片、原生搜索、思考档位。
- Key 存储：`router` 模式用 macOS Keychain；`settings.json` 只存 `api_key_ref`。
- 网络重试：最多 5 次 × 5 秒，只在首个 chunk 前；401/403 不重试。
- Ultra code mode：记录 `ultra`，实际 API 传 `high`（不支持 high 时退回支持的最高档），系统提示注入 Ultra 指令。
- 图片：Base64 data URL；最多 8 张；支持 PNG/JPEG/GIF/WebP。

### Ultra-Agents-Team

- 子代理独立会话，父会话 `parent_session_id` 关联。
- 最多 8 个并发；名字、描述、提示、权限由父代理指定。
- `read-only` 只允许读/计划/消息/提问；`full` 可写、可 Shell，但不能再 `spawn_agent`。
- 子代理完成/失败后写 `agent.completed` / `agent.failed` 并通知父代理；父代理运行中则入队，空闲则自动唤醒。
- 只列出 running/idle；已完成不可再被消息唤醒。

### 快捷命令

- `/plan <消息>`：计划模式，系统提示要求先调查并写 `plan.md`，批准前不修改。
- `/goal <消息>`：创建并启动目标，随后按 Goal 自动续跑。
- `/compact`：立即执行确定性压缩。

### Skill

- 校验 `SKILL.md` / `.zip`，防路径穿越、符号链接、zip bomb、超限。
- 安装到 `data_dir/skills/<name>`，写 `metadata.json`。
- 已安装 Skill 出现在系统提示；主代理与子代理共用。

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查 |
| GET | `/api/models` | 当前供应商/设置模型目录 |
| POST/GET | `/api/sessions` | 新建/列出会话 |
| GET/PATCH | `/api/sessions/{id}` | 详情/改名/置顶/归档/权限 |
| GET | `/api/sessions/{id}/events` | 事件回放 |
| GET | `/api/sessions/{id}/messages` | 模型可见消息投影 |
| POST | `/api/sessions/{id}/messages` | 发送消息；运行中返回 202 入队 |
| GET/DELETE | `/api/sessions/{id}/queue` | 队列列表/清空 |
| DELETE | `/api/sessions/{id}/queue/{message_id}` | 撤回排队消息 |
| POST | `/api/sessions/{id}/compact` | 手动压缩 |
| POST | `/api/runs/{id}/cancel` | 取消运行 |
| GET | `/api/approvals` | 待审批列表 |
| POST | `/api/approvals/{id}` | 允许/始终允许/拒绝 |
| GET | `/api/questions` | 待回答问题 |
| POST | `/api/questions/{id}/answer` | 回答 |
| GET/POST | `/api/schedules` | 定时任务列表/新建（`every` 或 `at`+`days` 二选一） |
| PATCH/DELETE | `/api/schedules/{id}` | 暂停恢复/删除 |
| GET | `/api/sessions/{id}/deliverables/{item_id}` | 下载 `present_files` 登记的交付文件（按事件重校验路径） |
| GET/POST | `/api/skills` | 列表/上传安装 |
| GET/DELETE | `/api/skills/{name}` | 读取/卸载 |
| GET | `/api/files?path=` | 本地文件/图片预览 |
| POST | `/api/uploads` | 上传图片到本地附件目录 |
| GET/PUT | `/api/providers`、`/api/providers/{id}` | 供应商 CRUD |
| DELETE | `/api/providers/{id}` | 删除并清 Key |
| PATCH | `/api/providers/{id}/enabled` | 启用/关闭 |
| GET | `/api/providers/{id}/key` | 查看 Key（本机） |
| GET | `/api/usage` | 仅 OpenCode Go 三窗口额度 |
| GET | `/api/remote` | 局域网共享状态（地址、动态配对码、在线/已记住设备；仅本机） |
| POST | `/api/remote/enable`、`/disable`、`/rotate-code` | 开启/关闭局域网共享、刷新配对码（仅本机） |
| PATCH | `/api/remote` | 设置最高同时在线设备数（默认 3，范围 1–10；仅本机） |
| POST/DELETE | `/api/remote/devices/{id}/trust`、`POST .../disconnect` | 设置/取消免配对、断开设备并撤销信任（仅本机） |
| GET/POST | `/api/workspaces` | 共享工作区列表 / 校验并记住工作区 |
| GET/POST | `/lan-pair` | 局域网配对页 / 输入 6 位配对码换取独立会话 cookie |
| POST | `/api/lan/heartbeat` | 局域网会话保活（已配对客户端可用） |
| WS | `/ws/sessions/{id}?after=0` | 历史回放 + 实时事件 |

事件类型：`session.created`、`user.message`、`run.started`、`assistant.message`、`tool.call`、`tool.result`、`file.changed`、`shell.completed`、`shell.background.*`、`approval.*`、`question.*`、`plan.updated`、`goal.updated`、`goal.continued`、`session.experience`、`context.updated`、`context.compacted`、`agent.spawned`、`agent.message`、`agent.completed`、`agent.failed`、`agent.killed`、`deliverables.presented`、`schedule.fired`、`run.completed`、`run.failed`、`run.cancelled`。

流式 `assistant.delta`、`assistant.reasoning.delta`、`run.status` 以及压缩进度 `context.compacting` / `context.compaction_finished` 是瞬态事件，不落库；轮结束时 `assistant.message` 中的最终 `reasoning` 会落库。

## 测试

```sh
sh scripts/test.sh
# 测试数量与结果以实际执行为准
```

覆盖：事件顺序/回放、SSE 契约、DeepSeek 请求字段、工具回环、权限允许/拒绝、取消、队列、Goal 自动续跑与上限、Goal 暂停/恢复/删除、压缩、Skill、`@` 引用解析、设置/Key 隔离、供应商路由、图片、子代理只读限制与 8 并发、快捷命令、局域网共享配对与设备管理。

## 已知边界

- 前端通过 `dist/api-bridge.js` 接 REST/WS（后端不可用时回退静态原型）；接入契约见 `docs/frontend-integration.md`。
- DeepSeek 直连支持服务端原生搜索；OpenCode Go 文档未提供搜索能力，实测 Go 的搜索参数被忽略，因此 Go 模型不启用原生搜索，需要搜索时请配置 DeepSeek Key 使用 `web_search` / `web_fetch` 客户端工具。设置页的 `native_search` 勾选也只对 `api.deepseek.com` 主机模型生效。
- 局域网共享复用同一个 8787 FastAPI 服务、同一套前端和 WebSocket：非本机请求必须先在 `/lan-pair` 输入 `XXX-XXX` 形式的 6 位配对码（大小写不限、可省略连字符）。配对码 15 分钟有效，有效期内可给多台设备使用；自动轮换或手动刷新只影响后续配对，不影响已配对会话。同一 IP 15 分钟内最多尝试 15 次，超限后 15 分钟内拒绝配对。共享默认关闭，可在本机“远程控制”弹窗中开启，最高同时在线默认 3 台，支持按设备断开、记住设备免配对和取消免配对：断开未记住设备后需重新输入配对码，已记住设备可用设备 cookie 免码恢复，取消免配对后失效；关闭共享会清空会话与信任。共享状态仅保存在进程内存中，重启后回到关闭状态。默认走 HTTP 明文，远程控制弹窗会提示消息、文件与工作区内容可能被窃取或篡改；启用 `--https` 后改用内网 CA 加密，弹窗改为提示信任 CA。主端鉴权/供应商 Key/更新等管理接口仅本机可用。`start.sh` 默认绑定 `0.0.0.0`（可用 `BUDIAN_HOST` 覆盖）；桌面端启动的 sidecar 与直接运行 CLI 默认只监听 `127.0.0.1`，桌面端仅在显式设置 `BUDIAN_HOST`（如 `BUDIAN_HOST=0.0.0.0`）时才绑定局域网地址，直接 CLI 需加 `--host 0.0.0.0`；即使监听局域网地址，远程客户端仍须在应用内开启局域网共享开关并完成配对。HTTPS 需要本机 `openssl`：CA 与服务器证书位于数据目录的 `tls/`，CA 复用、服务器证书每次启动重新签发；删除或更换 CA 后所有访问设备需重新信任。共享工作区列表持久化在数据目录的 `workspaces.json`。
- 流式 CoT：后端消费供应商返回的 reasoning chunk，实时以瞬态 `assistant.reasoning.delta` 推送给 UI（不落库）；轮结束时完整 reasoning 写入 `assistant.message` 事件的 `reasoning` 字段落库，并保留 `reasoning_tokens` 计数，后续历史重建时回传 `reasoning_content`。
- `@` 文件/Skill 的解析器（`tools/mentions.py`）已实现并通过测试，但尚未接入 runtime 提示构建；当前需前端解析或后续接线。
- 模型只有 `read_skill` 可读取已安装 Skill，不能自行安装/卸载；安装走 `POST /api/skills`。子代理列表与描述也需通过 `list_agents` 主动查询，未常驻系统提示。
- agent shell 内远程 `git fetch` / `git ls-remote` 不可用（本机实测为 DNS 不可达；XPC/trustd/keychain 路径亦未成功），需在宿主终端执行 fetch/push。
- OpenCode Go 的第三个自定义参数仍未确认，已预留 `BUDIAN_OPENCODE_EFFORT_FIELD`，不猜测字段名。
- 压缩与 8 并发已做自动化长跑/压力测试；真实生产流量下的长期稳定性仍需持续观察。
- 自动续跑默认开启，最多 20 次；生产前建议按预算调整。
