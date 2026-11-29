# 前端接入契约 · Budian Harness 后端

> 契约快照：2026-11-28，对应 `budian_harness` 当前工作树，后端版本 `0.1.0`。
>
> 本文只定义后端对外契约，供已冻结的静态前端 `dist/` 后续接入使用。**本次不修改 `dist/` 的任何文件，也不要求重新构建前端**；后端启动时会原样挂载现有 `dist/`。若本文与代码不一致，以 `backend/budian_harness/` 的代码为准。

## 1. 启动方式与 Base URL

### 1.1 本地启动

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 离线 mock，不需要任何模型 Key
.venv/bin/budian-harness --mock --data-dir .runtime
```

启动后打开：

```text
http://127.0.0.1:8787/
```

默认行为：

- `BUDIAN_HOST=127.0.0.1`，`BUDIAN_PORT=8787`；默认只绑定本机。
- `BUDIAN_SERVE_UI=true` 时，若 `../dist/index.html` 存在，整个 `dist/` 会挂载到 `/`。`/api/*` 与 `/ws/*` 优先于静态文件，不会被前端路由遮挡。
- 数据默认在 `~/.budian-harness`；示例命令用 `--data-dir .runtime` 隔离。
- `--no-ui` 只提供 API/WS；`--mock` 强制离线 mock 供应商。

前端与后端同源时：

```js
const API_BASE = location.origin;                 // 例：http://127.0.0.1:8787
const WS_BASE = location.origin.replace(/^http/, "ws");
// REST: `${API_BASE}/api/...`
// WS:   `${WS_BASE}/ws/sessions/{id}`
```

前端单独跑开发服务器时，把 `API_BASE` 指向 `http://127.0.0.1:8787` 即可。后端已开启 CORS（允许所有来源、方法和请求头），不依赖 Cookie。

### 1.2 可选 `BUDIAN_API_TOKEN`

默认不设置，本机请求不需要认证。设置后：

```sh
BUDIAN_API_TOKEN='本地随机长字符串' .venv/bin/budian-harness --data-dir .runtime
```

| 通道 | 认证方式 | 失败表现 |
| --- | --- | --- |
| REST | 请求头 `Authorization: Bearer <token>` | `401 {"detail":"unauthorized"}` |
| WebSocket | 查询参数 `?token=<token>` | 服务端以 `4401` 关闭；浏览器可能只看到握手失败 |
| `GET /api/health` | 不需要认证 | 始终可访问，可用于探活 |
| 静态 `dist/` | 不需要认证 | 由 `StaticFiles` 直接返回 |

注意：

- REST 不接受 `?token=`；WebSocket 不接受 `Authorization` 头。两者方式不同。
- Token 只应放在运行时配置或现有设置页的本地存储中，**不要写进 `dist/` 源码、文档或 git**。
- 如果绑定到 `0.0.0.0` 或通过反向代理暴露，务必设置 Token，并优先使用 TLS（`wss://`）。
- `GET /api/health` 是唯一不需要 Token 的 `/api` 端点。

## 2. 通用约定

### 2.1 编码与命名

- 请求和响应均为 JSON，字段使用 `snake_case`。
- 时间戳是 UTC ISO 8601 字符串，带毫秒和 `+00:00`，例如 `2026-11-28T12:00:00.123+00:00`。
- ID 是不透明字符串，不要解析其内部结构；常见前缀：`ses_`（会话）、`msg_`（消息）、`run_`（运行）、`evt_`（事件）、`apr_`（审批）、`q_`（提问）、`goal_`（目标）、`trc_`（轨迹）、`call_`（工具调用）、`sh_`（后台 Shell）。
- 所有成功响应默认 HTTP `200`；唯一例外是运行中追加消息，返回 `202`。
- 未知字段可能增加，前端应忽略不认识的字段，不要做严格等值断言。

### 2.2 错误格式

FastAPI 的标准错误体：

```json
{"detail": "session not found"}
```

请求体校验失败为 `422`，`detail` 是字段错误数组。业务错误常见状态码：

| 状态 | 含义 |
| --- | --- |
| `400` | 参数或状态不合法（如空消息、`/goal` 后没有内容、未知压缩模型） |
| `401` | 设置了 Token 但 Bearer 不正确 |
| `404` | 会话、运行、待审批、待回答、Skill、Provider 不存在 |
| `409` | 队列已满；`/api/usage` 在非 OpenCode Go 模式下不可用 |
| `413` | Skill 上传文件超过 6 MB |
| `422` | JSON 字段校验失败 |

### 2.3 会话对象

`POST /api/sessions`、`GET /api/sessions`、`GET /api/sessions/{id}`、`PATCH /api/sessions/{id}` 返回的会话对象：

```json
{
  "id": "ses_demo",
  "title": "登录排查",
  "workspace": "/Users/me/project",
  "model": "deepseek-v4.1-flash",
  "effort": "high",
  "mode": "approval",
  "created_at": "2026-11-28T12:00:00.123+00:00",
  "updated_at": "2026-11-28T12:01:02.345+00:00",
  "archived": 0,
  "pinned": 0,
  "parent_session_id": null,
  "agent_name": null,
  "agent_permission": null,
  "agent_status": null
}
```

字段说明：

| 字段 | 说明 |
| --- | --- |
| `workspace` | 工具的工作目录；`null` 时后端使用自己的当前目录 |
| `model` / `effort` | 可为 `null`，运行时回退到会话默认值或后端默认模型 |
| `mode` | `approval`（替我审批）或 `full`（完全权限） |
| `archived` / `pinned` | SQLite 投影，值为 `0`/`1`，前端用 `Boolean(...)` 归一化 |
| `parent_session_id` | 主会话为 `null`；子代理会话指向父会话 |
| `agent_name` / `agent_permission` / `agent_status` | 子代理元数据；主会话通常全为 `null` |

`GET /api/sessions` 默认不返回已归档会话，排序为 `pinned DESC, updated_at DESC`。它也会返回子代理会话；主会话列表应过滤 `parent_session_id == null`。后端没有“删除会话”端点，归档使用 `PATCH`。

### 2.4 事件信封

持久事件（会写 SQLite、可回放）的统一形状：

```json
{
  "id": "evt_01",
  "session_id": "ses_demo",
  "seq": 3,
  "type": "run.started",
  "data": {
    "run_id": "run_1",
    "model": "deepseek-v4.1-flash",
    "effort": "high",
    "mode": "approval",
    "user_message_id": "msg_user_1",
    "command": null,
    "plan_mode": false
  },
  "created_at": "2026-11-28T12:00:00.123+00:00"
}
```

瞬态事件（只走 WebSocket 实时通道，不落库、不回放）：

```json
{
  "type": "assistant.delta",
  "session_id": "ses_demo",
  "transient": true,
  "created_at": "2026-11-28T12:00:01.234+00:00",
  "data": {
    "run_id": "run_1",
    "message_id": "msg_asst_1",
    "step": 1,
    "text": "我先"
  }
}
```

- `seq` 是**会话内**单调递增序号，只存在于持久事件。
- 瞬态事件没有 `id` 和 `seq`，带 `transient: true`。
- `data` 是事件相关字段的增量集合；同一事件类型在不同阶段可能缺少可选字段，前端应做容错。
- 当前瞬态事件只有 `assistant.delta` 和 `run.status`；其余事件均持久化。

## 3. REST 端点表

除 `GET /api/health` 外，所有 `/api/*` 在设置 `BUDIAN_API_TOKEN` 后都需要 Bearer 认证。

| 方法 | 路径 | 成功 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/health` | 200 | 探活；不需要认证 |
| GET | `/api/models?force=false` | 200 | 当前供应商/设置中的模型目录 |
| POST | `/api/sessions` | 200 | 新建会话 |
| GET | `/api/sessions?include_archived=false` | 200 | 列出会话 |
| GET | `/api/sessions/{session_id}` | 200 | 会话详情 |
| PATCH | `/api/sessions/{session_id}` | 200 | 改名、工作区、模型、档位、模式、置顶、归档 |
| GET | `/api/sessions/{session_id}/events?after=0&limit=500` | 200 | 事件回放；`limit` 上限 2000 |
| GET | `/api/sessions/{session_id}/messages` | 200 | 模型可见消息投影，不是 UI 完整轨迹 |
| POST | `/api/sessions/{session_id}/messages` | 200 或 202 | 发送消息；运行中返回 202 并入队 |
| GET | `/api/sessions/{session_id}/queue?status=queued` | 200 | 队列快照；可按状态过滤 |
| DELETE | `/api/sessions/{session_id}/queue/{message_id}` | 200 | 撤回一条排队消息 |
| DELETE | `/api/sessions/{session_id}/queue` | 200 | 清空所有 `queued` 消息 |
| POST | `/api/runs/{run_id}/cancel` | 200 | 取消运行 |
| GET | `/api/approvals?session_id=...` | 200 | 待审批列表 |
| POST | `/api/approvals/{approval_id}` | 200 | 允许 / 始终允许 / 拒绝 |
| GET | `/api/questions?session_id=...` | 200 | 待回答列表 |
| POST | `/api/questions/{question_id}/answer` | 200 | 提交回答并触发下一轮注入 |
| POST | `/api/sessions/{session_id}/compact?model=...` | 200 | 手动压缩上下文 |
| GET | `/api/skills` | 200 | 已安装 Skill 列表 |
| POST | `/api/skills` | 200 | 上传安装 `.md` 或 `.zip` |
| GET | `/api/skills/{name}` | 200 | Skill 详情（含全文） |
| DELETE | `/api/skills/{name}` | 200 | 卸载 Skill |
| GET | `/api/files?path=` | 200 | 本地文件/图片预览 |
| POST | `/api/uploads` | 200 | 上传图片到本地附件目录 |
| GET | `/api/providers` | 200 | 供应商与模型配置 |
| PUT | `/api/providers/{provider_id}` | 200 | 新建或整体更新供应商 |
| DELETE | `/api/providers/{provider_id}` | 200 | 删除供应商并清 Key |
| PATCH | `/api/providers/{provider_id}/enabled` | 200 | 启用/关闭供应商 |
| GET | `/api/providers/{provider_id}/key` | 200 | 查看本机 Key（仅设置页使用） |
| GET | `/api/usage` | 200 | 仅 OpenCode Go 三窗口额度，原样透传 |
| WS | `/ws/sessions/{session_id}?after=0` | 握手 | 先回放持久事件，再实时推送 |

### 3.1 健康检查与模型

```http
GET /api/health
```

```json
{
  "ok": true,
  "version": "0.1.0",
  "provider": "mock",
  "api_key_configured": false,
  "compact_threshold": 0.8
}
```

`provider` 可能是 `mock`、`deepseek`、`opencode-go`、`router`。前端可用 `api_key_configured` 决定是否显示“未配置 Key”的提示，但真实请求仍可能失败，需要处理 `run.failed`。

```http
GET /api/models?force=true
```

```json
{
  "models": [
    {
      "id": "deepseek-v4.1-flash",
      "name": "DeepSeek V4.1 Flash",
      "provider": "opencode-go",
      "protocol": "chat-completions",
      "base_url": "https://opencode.ai/inference/go",
      "context": 1000000,
      "output": 384000,
      "input_modalities": ["text", "image"],
      "efforts": ["low", "high", "max"],
      "tools": true,
      "source": "preset"
    }
  ],
  "source": "preset"
}
```

- `source` 可能是 `preset`、`live`、`preset-fallback`、`settings`。
- `default_effort` 只有部分模型有；没有时用 `efforts[0]` 或会话当前档位。
- `input_modalities` 可能包含 `image`、`video`、`pdf`；不要假设只有文本。
- `force=true` 绕过 5 分钟模型目录缓存。

### 3.2 会话

新建：

```http
POST /api/sessions
Content-Type: application/json

{
  "title": "登录排查",
  "workspace": "/Users/me/project",
  "model": "deepseek-v4.1-flash",
  "effort": "high",
  "mode": "approval"
}
```

所有字段可选；`title` 默认空字符串，`mode` 默认 `approval`。响应是完整会话对象，并已在 `seq=1` 写入 `session.created` 事件。

更新：

```http
PATCH /api/sessions/ses_demo
Content-Type: application/json

{
  "title": "登录排查（已归档）",
  "pinned": true,
  "archived": true
}
```

可更新字段：`title`、`workspace`、`model`、`effort`、`mode`、`archived`、`pinned`。返回更新后的会话对象。`archived`/`pinned` 返回 `0`/`1`。

注意：

- `PATCH` 不会写事件，也不会通过 WebSocket 通知其他窗口；前端必须用响应更新本地会话列表。
- 后端没有删除会话端点；用 `archived` 隐藏。
- 修改 `model`/`effort`/`mode` 只影响后续运行。

### 3.3 事件回放

```http
GET /api/sessions/ses_demo/events?after=0&limit=500
```

```json
{
  "events": [
    {
      "id": "evt_01",
      "session_id": "ses_demo",
      "seq": 1,
      "type": "session.created",
      "data": {
        "title": "登录排查",
        "workspace": "/Users/me/project",
        "model": "deepseek-v4.1-flash",
        "effort": "high",
        "mode": "approval"
      },
      "created_at": "2026-11-28T12:00:00.000+00:00"
    }
  ],
  "last_seq": 1
}
```

- `after` 是排他序号：只返回 `seq > after`。
- `limit` 默认 500，服务端限制在 1..2000。
- 事件按 `seq ASC` 返回；`last_seq` 是该会话当前最大序号。
- 回放只包含持久事件；`assistant.delta`、`run.status` 不会出现。
- 大历史应分页拉取，直到 `events.length < limit` 或最后一条 `seq == last_seq`，再建立 WebSocket。

### 3.4 发送消息（200 / 202）

```http
POST /api/sessions/ses_demo/messages
Content-Type: application/json

{
  "text": "帮我检查登录流程",
  "model": "deepseek-v4.1-flash",
  "effort": "high",
  "mode": "approval",
  "images": ["/Users/me/project/screens/login.png"]
}
```

请求字段：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `text` | 1..200000 字符，且不能全为空白 | 用户消息；斜杠命令也走这里 |
| `model` | 可选 | 覆盖会话模型 |
| `effort` | 可选 | 思考档位；`ultra` 会映射为传输层 `max` 并注入 Ultra 提示 |
| `mode` | `approval` / `full`，可选 | 覆盖会话权限模式 |
| `images` | 最多 8 个字符串 | **本机文件路径**，不是 Base64、不是上传文件 |

`images` 是后端可读的本地路径（绝对路径或相对工作区）。后端会校验 PNG/JPEG/GIF/WebP 的扩展名与文件头是否一致，单张上限 10 MB。路径无效或图片格式错误不会让 POST 立即返回 400，而会在运行中触发 `run.failed`。

正常启动运行，返回 200：

```json
{
  "run": {
    "id": "run_1",
    "session_id": "ses_demo",
    "status": "running",
    "model": "deepseek-v4.1-flash",
    "effort": "high",
    "error": null,
    "usage": {},
    "created_at": "2026-11-28T12:00:00.100+00:00",
    "started_at": "2026-11-28T12:00:00.100+00:00",
    "ended_at": null
  },
  "message_id": "msg_user_1",
  "event_seq": 2
}
```

`event_seq` 是本次 `user.message` 的序号，可用于校准回放位置。响应返回时模型尚未完成；后续内容通过 WebSocket 推送。

已有运行中，返回 202 并入队：

```json
{
  "queued": true,
  "message": {
    "id": "msg_q_1",
    "text": "顺便看一下注册",
    "model": null,
    "effort": null,
    "mode": null,
    "images": [],
    "status": "queued",
    "created_at": "2026-11-28T12:00:03.000+00:00",
    "error": null
  },
  "active_run_id": "run_1"
}
```

202 的 `message.id` 是**队列条目 ID**，不是事件 ID。该消息真正开始运行时，后端会新写一条 `user.message` 事件，并生成新的 `message_id`。

其他错误：

- `400`：`text` 全空白、`/goal` 后没有目标内容。
- `404`：会话不存在。
- `409`：队列已满（每会话最多 20 条 `queued`）。
- `422`：字段类型/长度不符合 Pydantic 约束。

### 3.5 队列

```http
GET /api/sessions/ses_demo/queue
GET /api/sessions/ses_demo/queue?status=queued
```

```json
{
  "messages": [
    {
      "id": "msg_q_1",
      "text": "顺便看一下注册",
      "model": null,
      "effort": null,
      "mode": null,
      "images": [],
      "status": "queued",
      "created_at": "2026-11-28T12:00:03.000+00:00",
      "error": null
    }
  ]
}
```

`status` 只接受 `queued`、`sent`、`cancelled`、`failed`；其他值返回 400。列表按提交顺序返回，包含已发送/已取消/失败的历史条目。只有 `queued` 计入 20 条上限。

撤回一条：

```http
DELETE /api/sessions/ses_demo/queue/msg_q_1
```

```json
{"cancelled": true, "message_id": "msg_q_1"}
```

只能撤回 `status == "queued"` 的条目；已发送、已取消、已失败或不存在返回 404。

清空：

```http
DELETE /api/sessions/ses_demo/queue
```

```json
{"cleared": 2}
```

只把当前 `queued` 改成 `cancelled`，保留历史条目。

重要边界：

- 队列是**内存状态**，后端重启后丢失；持久事件不会丢。
- 队列状态变化**不产生事件**；没有 `queue.updated`。前端需要在 202 响应、`run.completed`、手动刷新/轮询时更新队列 UI。
- 当前运行**成功完成**（`run.completed` 路径）后，后端最多自动取出下一条 `queued` 消息启动新运行；新运行成功完成后再取下一条。运行失败/取消不会自动抽取队列，队列会保留。

### 3.6 取消运行

```http
POST /api/runs/run_1/cancel
```

```json
{
  "cancelled": true,
  "run": {
    "id": "run_1",
    "session_id": "ses_demo",
    "status": "cancelled",
    "model": "deepseek-v4.1-flash",
    "effort": "high",
    "error": null,
    "usage": {},
    "created_at": "2026-11-28T12:00:00.100+00:00",
    "started_at": "2026-11-28T12:00:00.100+00:00",
    "ended_at": "2026-11-28T12:00:05.000+00:00"
  }
}
```

- 运行不存在返回 404。
- 运行已结束返回 200，但 `cancelled` 为 `false`，`run.status` 是终态。
- 取消是异步协作式取消；前端应以 `run.cancelled` 事件为最终依据，而不是只看 HTTP 响应。
- 取消时若有流式文本尚未落成 `assistant.message`，后端会写一条带 `"interrupted": true` 的 `assistant.message`，再写 `run.cancelled`。
- 取消会清掉该运行的待审批/待提问；**不会**补发 `approval.resolved` 或 `question.timeout`（非阻塞提问路径），前端收到 `run.cancelled` 后应自行关闭对应面板。

### 3.7 审批

待审批：

```http
GET /api/approvals
GET /api/approvals?session_id=ses_demo
```

```json
{
  "approvals": [
    {
      "approval_id": "apr_1",
      "run_id": "run_1",
      "session_id": "ses_demo",
      "tool": "write_file",
      "arguments": {
        "path": "src/auth.ts",
        "content": "..."
      },
      "options": ["allow", "allow_always", "deny"]
    }
  ]
}
```

提交决定：

```http
POST /api/approvals/apr_1
Content-Type: application/json

{"decision": "allow", "remember": false}
```

`decision` 只能是 `allow`、`allow_always`、`deny`。响应：

```json
{
  "ok": true,
  "approval_id": "apr_1",
  "decision": "allow",
  "remember": false
}
```

规则：

- `allow_always` 会强制 `remember=true`，并把“当前会话 + 工具名”写入 `auto_approvals`；之后同工具不再询问。
- `allow` + `remember:true` 也会记住；`deny` 不记住。
- 待审批只在内存中；后端重启后 `GET /api/approvals` 为空。回放里旧的 `approval.requested` 可能仍在，但应视为已过期，不要重新弹窗。
- 默认等待 600 秒（`BUDIAN_APPROVAL_TIMEOUT`）；超时会写 `approval.resolved`，`decision` 为 `"timeout"`，工具不会执行，运行继续。
- `mode=full` 不拦截工具；`mode=approval` 只拦截敏感工具（`write_file`、`edit_file`、`shell`、`shell_start`）。
- **WebSocket 不能解决审批**，只能走 `POST /api/approvals/{id}`。

### 3.8 提问与回答

待回答：

```http
GET /api/questions
GET /api/questions?session_id=ses_demo
```

```json
{
  "questions": [
    {
      "question_id": "q_1",
      "session_id": "ses_demo",
      "run_id": "run_1",
      "questions": [
        {
          "id": "q1",
          "question": "登录页使用哪种方案？",
          "options": [
            {"label": "A. 复用现有组件", "description": "改动最小"},
            {"label": "B. 重写表单"}
          ],
          "allow_custom": true
        }
      ]
    }
  ]
}
```

提交回答：

```http
POST /api/questions/q_1/answer
Content-Type: application/json

{
  "answers": [
    {
      "question_id": "q1",
      "choice": "A. 复用现有组件",
      "custom_text": "保持现有视觉"
    }
  ]
}
```

响应：

```json
{
  "ok": true,
  "question_id": "q_1",
  "delivery": "queued"
}
```

`delivery` 有两种值：

| 值 | 含义 |
| --- | --- |
| `queued` | 会话当前有活动运行；回答先进入 `_pending_injections`，在下一工具轮注入；若运行在注入前结束，则在 `run.completed` 之后自动启动一轮合成运行 |
| `woken` | 当前没有活动运行；后端立即用回答启动一轮合成运行 |

回答校验规则：

- `answers` 必须是非空数组；可以只回答部分问题。
- 每个 `question_id` 必须是 `q1`、`q2`……，且不能重复。
- `choice` 可以是选项原文、大小写不敏感匹配，或 `A`/`B`/`C` 字母。
- `custom_text` 只有该题 `allow_custom=true` 时允许。
- 每题 `choice` 与 `custom_text` 至少有一个非空。
- 重复提交或题目已不存在返回 404。
- 非法 `answers` 当前会抛 `QuestionError` 而不是映射成 400，可能表现为 500；前端应先本地校验，避免把 500 当作“问题不存在”。

### 3.9 手动压缩

```http
POST /api/sessions/ses_demo/compact?model=deepseek-v4.1-flash
```

`model` 是查询参数，不是 JSON body。响应：

```json
{
  "event_id": "evt_90",
  "triggered": true,
  "before_tokens": 820000,
  "after_tokens": 310000,
  "kept_events": 18,
  "compacted_events": 7
}
```

- `kept_events` / `compacted_events` 是**数量**，不是事件 ID 数组。
- 无论是否达到阈值都会写一条 `context.compacted`（`manual:true`），`triggered` 表示是否实际超过阈值。
- 模型未知/没有上下文上限返回 400；会话不存在返回 404。
- 也可以用消息 `/compact` 或 `/compress` 触发，此时事件顺序是 `user.message` → `run.started` → `context.compacted` → `run.completed`，没有模型调用。

### 3.10 Skill

列表：

```http
GET /api/skills
```

```json
{
  "skills": [
    {
      "name": "test-skill",
      "description": "A test skill",
      "path": "/Users/me/.budian-harness/skills/test-skill",
      "installed_at": "2026-11-28T12:00:00.000+00:00"
    }
  ]
}
```

安装：

```http
POST /api/skills
Content-Type: multipart/form-data
```

表单字段名必须是 `file`，文件扩展名 `.md` 或 `.zip`。`.md` 必须有 YAML frontmatter 的 `name` 和 `description`，且正文非空；`.zip` 必须包含合格的 `SKILL.md`。应用层限制 6 MB，Skill 管理器内部还有更小的单文件限制。

详情：

```http
GET /api/skills/test-skill
```

返回列表字段外加 `source`、`sha256`、`content`（`SKILL.md` 全文）。

卸载：

```http
DELETE /api/skills/test-skill
```

```json
{"removed": true, "name": "test-skill"}
```

已安装 Skill 会出现在后续运行的系统提示里，不需要重启后端。

### 3.11 供应商

列表：

```http
GET /api/providers
```

```json
{
  "providers": [
    {
      "id": "deepseek",
      "name": "DeepSeek",
      "protocol": "openai-chat",
      "base_url": "https://api.deepseek.com",
      "enabled": true,
      "api_key_ref": "deepseek",
      "api_key_configured": true,
      "models": [
        {
          "id": "deepseek-flash",
          "name": "DeepSeek Flash",
          "context": 1048576,
          "output": null,
          "image": true,
          "native_search": true,
          "efforts": ["low", "high", "max"],
          "default_effort": "high",
          "protocol": "openai-chat"
        }
      ]
    }
  ]
}
```

新建/整体更新：

```http
PUT /api/providers/custom
Content-Type: application/json

{
  "name": "Custom",
  "protocol": "openai-chat",
  "base_url": "https://api.example.com",
  "enabled": true,
  "models": [
    {
      "id": "custom-model",
      "name": "Custom Model",
      "context": 128000,
      "output": 4096,
      "image": false,
      "native_search": false,
      "efforts": ["low", "high"],
      "default_effort": "high",
      "protocol": "openai-chat"
    }
  ],
  "api_key": "<由用户在本机设置页临时输入，不要写入 dist 或仓库>"
}
```

- 每个供应商最多 5 个模型。
- `api_key` 只在 PUT 请求中出现；响应只返回 `api_key_configured`，不回显 Key。
- 省略 `api_key` 时保留已有 Key；显式传入空字符串会报 400。
- `DELETE /api/providers/{id}` 会删除配置并清理对应 Key。
- `PATCH /api/providers/{id}/enabled` 请求体是 `{"enabled": true}`。
- `GET /api/providers/{id}/key` 返回 `{"provider_id":"...","api_key":"..."}`；**只供本机设置页使用，不要写日志或持久化到前端。**
- 这些配置只有在后端以 `BUDIAN_PROVIDER=router` 启动时才参与实际路由；`mock`/`deepseek`/`opencode-go` 模式仍使用环境变量指定的供应商。前端应把这一点提示给用户。

### 3.12 Usage

```http
GET /api/usage
```

只在 `BUDIAN_PROVIDER=opencode-go`（或别名 `opencode_go`）时可用；其他模式返回 409。后端把 OpenCode Go 的 `/v1/usage` 响应原样返回，不解析字段。常见结构包含 `usage.rolling`、`usage.weekly`、`usage.monthly`，每项可能有 `status`、`percent`、`resetsAt`；字段缺失时应降级显示。

上游 401/403/5xx 会以相同状态码返回，`detail` 是截断后的响应文本。前端不要显示 Key。

## 4. WebSocket 协议

### 4.1 连接

```text
ws://127.0.0.1:8787/ws/sessions/ses_demo?after=0
ws://127.0.0.1:8787/ws/sessions/ses_demo?after=42&token=<BUDIAN_API_TOKEN>
```

- `after` 是排他序号，默认 0；非整数按 0 处理。
- 设置 Token 时必须带 `token` 查询参数；错误会关闭连接，服务端使用关闭码 `4401`（浏览器可能只表现为握手失败）。
- 会话不存在使用关闭码 `4404`，同样可能表现为握手失败。
- 握手成功后，服务端先发送最多 2000 条 `seq > after` 的持久事件，再持续发送实时事件。
- 服务端在回放前就订阅了实时队列，因此回放与实时之间不会漏事件；但**没有“回放结束”标记**。

推荐连接顺序：

1. 先用 `GET /api/sessions/{id}/events` 分页拉完历史，记录 `last_seq`；
2. 再连接 `?after={last_seq}`；
3. 这样 WebSocket 通常只推送新事件；若拉取与连接之间有新事件，会通过回放补上。

如果直接 `after=0`，请用 `seq` 连续性判断状态；不要依赖某个“ready”消息。

### 4.2 事件形状

持久事件：

```json
{
  "id": "evt_10",
  "session_id": "ses_demo",
  "seq": 10,
  "type": "assistant.message",
  "data": {},
  "created_at": "2026-11-28T12:00:00.123+00:00"
}
```

瞬态事件：

```json
{
  "type": "assistant.delta",
  "session_id": "ses_demo",
  "transient": true,
  "created_at": "2026-11-28T12:00:00.123+00:00",
  "data": {}
}
```

- 同一连接内，持久事件按 `seq` 升序；实时事件按产生顺序。
- 瞬态事件没有 `id`/`seq`，重连后无法回放。
- `assistant.delta` 是增量文本，不是累计文本；按 `(run_id, message_id)` 拼接。
- `run.status` 只在每个工具轮开始时推送 `status:"running"`，不是终态事件；终态看 `run.completed`/`run.failed`/`run.cancelled`。
- 服务端发送队列上限 4000；客户端读取过慢时可能丢弃最旧事件。长时间离线或慢客户端应重新用 REST 回放校准。

### 4.3 客户端消息

```json
{"type": "ping"}
```

服务端返回：

```json
{"type": "pong"}
```

`pong` 不是事件信封，只是控制消息。

```json
{"type": "cancel", "run_id": "run_1"}
```

服务端调用取消，但没有 ACK；以 `run.cancelled` 事件为准。

- 未知 `type` 会被忽略。
- 发送非 JSON 文本会导致连接关闭。
- **WebSocket 不支持审批和提问回答**；这两类必须走 REST。

## 5. 事件目录

### 5.1 持久事件

| 类型 | `data` 关键字段 | UI 用途 |
| --- | --- | --- |
| `session.created` | `title`、`workspace`、`model`、`effort`、`mode` | 会话建立；通常 `seq=1` |
| `user.message` | `message_id`、`text`、`model`、`effort`、`mode`、`synthetic`、`goal_continuation`、`images`；注入时还有 `injection` | 用户消息、队列落地、回答注入、系统合成消息 |
| `run.started` | `run_id`、`model`、`effort`、`mode`、`user_message_id`、`command`、`plan_mode` | 开始一轮运行；`command` 为 `null`/`plan`/`goal`/`compact` |
| `assistant.message` | `message_id`、`run_id`、`text`、`model`、`effort`、`step`、`usage`；工具轮有 `tool_calls`；取消时有 `interrupted` | 模型每轮落库消息；最终回答是最后一个没有 `tool_calls` 的条目 |
| `tool.call` | `tool_call_id`、`run_id`、`name`、`arguments`、`step`、`sensitive` | 工具调用开始；`arguments` 是 JSON 字符串 |
| `tool.result` | `tool_call_id`、`run_id`、`name`、`content`、`is_error`、`duration_ms`、`step`、`trace_id` | 工具结果；`trace_id` 可用于历史回读 |
| `file.changed` | `path`、`absolute_path`、`operation`、`plus`、`minus`、`patch`、`run_id`、`tool_call_id`、`step`、`trace_id` | 文件写入/编辑；刷新 Files 面板 |
| `shell.completed` | `shell_id`、`command`、`status`、`exit_code`、`output`、`truncated`、`duration_ms`、`started_at`、`ended_at`、`run_id`、`tool_call_id` | 前台 Shell 完成 |
| `shell.background.started` | `shell_id`、`command`、`label`、`cwd`、`started_at`、`run_id`、`tool_call_id` | 后台任务启动 |
| `shell.background.completed` | `shell_id`、`command`、`label`、`status`、`exit_code`、`started_at`、`ended_at`、`run_id`、`tool_call_id` | 后台任务结束；**不含输出** |
| `approval.requested` | `approval_id`、`run_id`、`session_id`、`tool`、`arguments`、`options` | 弹出审批卡片 |
| `approval.resolved` | `approval_id`、`run_id`、`decision`、`remembered` | 关闭审批卡片；超时 `decision:"timeout"` |
| `question.asked` | `question_id`、`session_id`、`run_id`、`questions` | 渲染提问面板 |
| `question.answered` | 同 `question.asked`，另加 `answers` | 标记问题已回答 |
| `question.timeout` | 同 `question.asked`，另加 `reason` | 仅旧的阻塞式 `QuestionManager.ask` 路径会产生；当前 `ask_user` 工具不走这条 |
| `plan.updated` | `items`、`updated_at` | 整体替换 To Do/Plan；`status` 为 `pending`/`in_progress`/`completed` |
| `goal.updated` | `goal_id`、`text`、`status`、`created_at`/`updated_at`；可能带 `source`、`started_at`、`ended_at`、`reason` | 目标状态机；`status` 为 `draft`/`active`/`blocked`/`completed` |
| `goal.continued` | `goal_id`、`count` | Goal 自动续跑开始第 N 次 |
| `goal.continuation.stopped` | `goal_id`、`reason`、`count` | 续跑达到上限；`reason:"max_continuations"` |
| `context.updated` | `model`、`used_tokens`、`context_limit`、`percent`、`threshold`、`compaction_required` | 更新上下文占用条 |
| `context.compacted` | `model`、`manual`、`before_tokens`、`after_tokens`、`threshold`、`kept_events`、`compacted_events`、`summary`、`triggered` | 压缩完成；后两项数量是计数 |
| `agent.spawned` | `agent_id`、`name`、`description`、`prompt`、`permission` | 父会话出现子代理卡片 |
| `agent.message` | `from_agent`、`from_id`、`to`、`kind`、`message`；给子代理时有 `to_id` | 父子代理消息，通常写在根会话 |
| `agent.broadcast` | `from_agent`、`message`、`count` | 广播记录 |
| `agent.completed` | `agent_id`、`name`、`permission`、`output`、`usage`、`failed:false` | 子代理完成；父会话通知 |
| `agent.failed` | 同 `agent.completed`，`failed:true` | 子代理失败；父会话通知 |
| `agent.killed` | `agent_id`、`name` | 子代理被停止 |
| `run.completed` | `run_id`、`message_id`、`user_message_id`、`steps`、`duration_ms`、`usage`；`/compact` 时还有 `command:"compact"`、`result`、`steps:0` | 运行成功结束 |
| `run.failed` | `run_id`、`error`、`retryable` | 运行失败 |
| `run.cancelled` | `run_id` | 运行被取消 |

### 5.2 瞬态事件

| 类型 | `data` 关键字段 | 说明 |
| --- | --- | --- |
| `assistant.delta` | `run_id`、`message_id`、`step`、`text` | 流式文本增量；无 `seq` |
| `run.status` | `run_id`、`status:"running"`、`step`、`user_message_id`、`message_id` | 每轮开始；无 `seq` |

## 6. 关键事件 JSON 示例

> 下列示例中的 ID、序号和时间均为示意；同一会话内 `seq` 递增。除特别标注 `transient` 外，都是持久事件。

### 6.1 `user.message`

```json
{
  "id": "evt_02",
  "session_id": "ses_demo",
  "seq": 2,
  "type": "user.message",
  "data": {
    "message_id": "msg_user_1",
    "text": "帮我检查登录流程",
    "model": "deepseek-v4.1-flash",
    "effort": "high",
    "mode": "approval",
    "synthetic": false,
    "goal_continuation": false,
    "images": []
  },
  "created_at": "2026-11-28T12:00:00.100+00:00"
}
```

系统/队列/回答注入的消息也会是 `user.message`，但 `synthetic` 为 `true`。回答注入可能额外带 `"injection": true`，且字段可能只有 `message_id`、`text`、`synthetic`、`injection`；不要假设所有 `user.message` 都有 `model`。

### 6.2 `run.started`

```json
{
  "id": "evt_03",
  "session_id": "ses_demo",
  "seq": 3,
  "type": "run.started",
  "data": {
    "run_id": "run_1",
    "model": "deepseek-v4.1-flash",
    "effort": "high",
    "mode": "approval",
    "user_message_id": "msg_user_1",
    "command": null,
    "plan_mode": false
  },
  "created_at": "2026-11-28T12:00:00.110+00:00"
}
```

`/plan` 时 `command:"plan"`、`plan_mode:true`；`/goal` 时 `command:"goal"`；`/compact` 时 `command:"compact"`。`/plan` 的 `user.message.text` 已去掉 `/plan` 前缀；`/goal` 的 `user.message.text` 是后端生成的执行提示，原目标看 `goal.updated.data.text`；`/compact` 的 `user.message.text` 保留原命令。

### 6.3 `assistant.delta`（瞬态）

```json
{
  "type": "assistant.delta",
  "session_id": "ses_demo",
  "transient": true,
  "created_at": "2026-11-28T12:00:01.000+00:00",
  "data": {
    "run_id": "run_1",
    "message_id": "msg_asst_1",
    "step": 1,
    "text": "我先看一下"
  }
}
```

### 6.4 `assistant.message`

```json
{
  "id": "evt_04",
  "session_id": "ses_demo",
  "seq": 4,
  "type": "assistant.message",
  "data": {
    "message_id": "msg_asst_1",
    "run_id": "run_1",
    "text": "我先看一下登录相关文件。",
    "model": "deepseek-v4.1-flash",
    "effort": "high",
    "step": 1,
    "usage": {
      "prompt_tokens": 1280,
      "completion_tokens": 64,
      "total_tokens": 1344
    }
  },
  "created_at": "2026-11-28T12:00:01.500+00:00"
}
```

工具轮的 `assistant.message` 会带 `tool_calls`，例如：

```json
{
  "tool_calls": [
    {
      "id": "call_1",
      "type": "function",
      "function": {
        "name": "read_file",
        "arguments": "{\"path\":\"src/auth.ts\"}"
      }
    }
  ]
}
```

### 6.5 `tool.call`

```json
{
  "id": "evt_05",
  "session_id": "ses_demo",
  "seq": 5,
  "type": "tool.call",
  "data": {
    "tool_call_id": "call_1",
    "run_id": "run_1",
    "name": "read_file",
    "arguments": "{\"path\":\"src/auth.ts\"}",
    "step": 1,
    "sensitive": false
  },
  "created_at": "2026-11-28T12:00:01.510+00:00"
}
```

`arguments` 是 JSON 字符串，可能被截断到 20k 字符；前端应 `JSON.parse` 并捕获异常。

### 6.6 `tool.result`

```json
{
  "id": "evt_09",
  "session_id": "ses_demo",
  "seq": 9,
  "type": "tool.result",
  "data": {
    "tool_call_id": "call_1",
    "run_id": "run_1",
    "name": "read_file",
    "content": "src/auth.ts（120 行）\n1: import ...\n...",
    "is_error": false,
    "duration_ms": 8,
    "step": 1,
    "trace_id": "trc_1"
  },
  "created_at": "2026-11-28T12:00:01.520+00:00"
}
```

事件里的 `content` 最多约 200k 字符；回传给模型的内容还会按 `BUDIAN_TOOL_OUTPUT_LIMIT`（默认 50k）截断，并附 `trace:<id>`。前端可展示事件内容，但不要假设它等于模型实际看到的全文。

### 6.7 `file.changed`

```json
{
  "id": "evt_08",
  "session_id": "ses_demo",
  "seq": 8,
  "type": "file.changed",
  "data": {
    "path": "src/auth.ts",
    "absolute_path": "/Users/me/project/src/auth.ts",
    "operation": "edit",
    "plus": 3,
    "minus": 1,
    "patch": "--- a/src/auth.ts\n+++ b/src/auth.ts\n@@ ...",
    "run_id": "run_1",
    "tool_call_id": "call_2",
    "step": 2,
    "trace_id": "trc_2"
  },
  "created_at": "2026-11-28T12:00:02.000+00:00"
}
```

`operation` 为 `write` 或 `edit`；`patch` 是 unified diff，最多约 120k 字符。后端没有“读取工作区文件”的 REST 端点，Files 面板只能用该 diff、事件里的 `tool.result` 内容，或本机文件访问能力。

### 6.8 `approval.requested` / `approval.resolved`

```json
{
  "id": "evt_06",
  "session_id": "ses_demo",
  "seq": 6,
  "type": "approval.requested",
  "data": {
    "approval_id": "apr_1",
    "run_id": "run_1",
    "session_id": "ses_demo",
    "tool": "write_file",
    "arguments": {
      "path": "src/auth.ts",
      "content": "..."
    },
    "options": ["allow", "allow_always", "deny"]
  },
  "created_at": "2026-11-28T12:00:01.800+00:00"
}
```

```json
{
  "id": "evt_07",
  "session_id": "ses_demo",
  "seq": 7,
  "type": "approval.resolved",
  "data": {
    "approval_id": "apr_1",
    "run_id": "run_1",
    "decision": "allow",
    "remembered": false
  },
  "created_at": "2026-11-28T12:00:01.900+00:00"
}
```

超时解决时 `decision` 为 `"timeout"`，`remembered` 为 `false`。

### 6.9 `question.asked` / `question.answered`

```json
{
  "id": "evt_10",
  "session_id": "ses_demo",
  "seq": 10,
  "type": "question.asked",
  "data": {
    "question_id": "q_1",
    "session_id": "ses_demo",
    "run_id": "run_1",
    "questions": [
      {
        "id": "q1",
        "question": "登录页使用哪种方案？",
        "options": [
          {"label": "A. 复用现有组件", "description": "改动最小"},
          {"label": "B. 重写表单"}
        ],
        "allow_custom": true
      }
    ]
  },
  "created_at": "2026-11-28T12:00:02.500+00:00"
}
```

```json
{
  "id": "evt_11",
  "session_id": "ses_demo",
  "seq": 11,
  "type": "question.answered",
  "data": {
    "question_id": "q_1",
    "session_id": "ses_demo",
    "run_id": "run_1",
    "questions": [
      {
        "id": "q1",
        "question": "登录页使用哪种方案？",
        "options": [
          {"label": "A. 复用现有组件", "description": "改动最小"},
          {"label": "B. 重写表单"}
        ],
        "allow_custom": true
      }
    ],
    "answers": [
      {
        "question_id": "q1",
        "choice": "A. 复用现有组件",
        "custom_text": "保持现有视觉"
      }
    ]
  },
  "created_at": "2026-11-28T12:00:03.000+00:00"
}
```

回答后模型侧看到的注入事件示例（下一工具轮，可能带 `injection:true`）：

```json
{
  "id": "evt_12",
  "session_id": "ses_demo",
  "seq": 12,
  "type": "user.message",
  "data": {
    "message_id": "msg_inject_1",
    "text": "[用户回答了问题 q_1]\n[{\"question_id\":\"q1\",\"choice\":\"A. 复用现有组件\",\"custom_text\":\"保持现有视觉\"}]",
    "synthetic": true,
    "injection": true
  },
  "created_at": "2026-11-28T12:00:03.010+00:00"
}
```

### 6.10 `plan.updated`

```json
{
  "id": "evt_13",
  "session_id": "ses_demo",
  "seq": 13,
  "type": "plan.updated",
  "data": {
    "items": [
      {"id": "p1", "text": "定位登录入口", "status": "completed"},
      {"id": "p2", "text": "补充表单校验", "status": "in_progress"},
      {"id": "p3", "text": "补测试", "status": "pending"}
    ],
    "updated_at": "2026-11-28T12:00:04.000+00:00"
  },
  "created_at": "2026-11-28T12:00:04.000+00:00"
}
```

每次 `update_plan` 整体替换计划，前端直接以最新事件为准。

### 6.11 `goal.updated`

```json
{
  "id": "evt_14",
  "session_id": "ses_demo",
  "seq": 14,
  "type": "goal.updated",
  "data": {
    "goal_id": "goal_1",
    "text": "完成登录流程重构",
    "status": "active",
    "source": "command",
    "created_at": "2026-11-28T12:00:04.100+00:00",
    "started_at": "2026-11-28T12:00:04.100+00:00",
    "updated_at": "2026-11-28T12:00:04.100+00:00"
  },
  "created_at": "2026-11-28T12:00:04.100+00:00"
}
```

`status` 为 `draft`、`active`、`blocked`、`completed`。`block_goal` 会额外带 `reason` 和 `ended_at`；`complete_goal` 完成时带 `ended_at`。`/goal` 命令直接写 `active`，`set_goal` 先写 `draft`。

### 6.12 `agent.spawned` / `agent.completed`

```json
{
  "id": "evt_15",
  "session_id": "ses_demo",
  "seq": 15,
  "type": "agent.spawned",
  "data": {
    "agent_id": "ses_child_1",
    "name": "audit-auth",
    "description": "审查认证模块",
    "prompt": "检查 src/auth.ts 的登录流程并汇报问题",
    "permission": "read-only"
  },
  "created_at": "2026-11-28T12:00:05.000+00:00"
}
```

```json
{
  "id": "evt_16",
  "session_id": "ses_demo",
  "seq": 16,
  "type": "agent.completed",
  "data": {
    "agent_id": "ses_child_1",
    "name": "audit-auth",
    "permission": "read-only",
    "output": "发现 2 处问题：...",
    "usage": {
      "prompt_tokens": 2000,
      "completion_tokens": 300,
      "total_tokens": 2300
    },
    "failed": false
  },
  "created_at": "2026-11-28T12:00:08.000+00:00"
}
```

失败时事件类型是 `agent.failed`，`failed` 为 `true`，`output` 会包含失败摘要。

### 6.13 `run.completed`

```json
{
  "id": "evt_17",
  "session_id": "ses_demo",
  "seq": 17,
  "type": "run.completed",
  "data": {
    "run_id": "run_1",
    "message_id": "msg_asst_2",
    "user_message_id": "msg_user_1",
    "steps": 2,
    "duration_ms": 3456,
    "usage": {
      "prompt_tokens": 3000,
      "completion_tokens": 420,
      "total_tokens": 3420
    }
  },
  "created_at": "2026-11-28T12:00:08.000+00:00"
}
```

`/compact` 触发的运行会返回 `command:"compact"`、`message_id:null`、`steps:0`、`usage:{}`、`result`（压缩统计），且没有 `duration_ms`。

### 6.14 `run.failed` / `run.cancelled`

```json
{
  "id": "evt_18",
  "session_id": "ses_demo",
  "seq": 18,
  "type": "run.failed",
  "data": {
    "run_id": "run_1",
    "error": "无法解析模型供应商：...",
    "retryable": false
  },
  "created_at": "2026-11-28T12:00:09.000+00:00"
}
```

```json
{
  "id": "evt_19",
  "session_id": "ses_demo",
  "seq": 19,
  "type": "run.cancelled",
  "data": {
    "run_id": "run_1"
  },
  "created_at": "2026-11-28T12:00:10.000+00:00"
}
```

## 7. 三条前端流程

### 7.1 流式对话

```text
创建/选择会话
  → GET /api/sessions/{id}/events 分页拉完历史，记录 last_seq
  → 连接 WS /ws/sessions/{id}?after={last_seq}
  → POST /api/sessions/{id}/messages
      ├─ 200：启动新 run
      └─ 202：进入队列，显示 queue chip
  → run.started
  → run.status（瞬态，可显示“思考中/第 N 轮”）
  → assistant.delta（瞬态，追加到当前 message_id 的流式气泡）
  → assistant.message（落库，替换该 message_id 的流式文本）
      ├─ 有 tool_calls：继续 tool.call / tool.result / file.changed
      └─ 无 tool_calls：本轮最终回答
  → run.completed
  → context.updated（若该模型配置了上下文上限）
```

前端状态建议：

- 维护 `runs[run_id] = {status, steps, userMessageId, finalMessageId}`。
- `assistant.delta` 按 `message_id` 累积；`assistant.message` 到达后以落库 `text` 为准，清掉该 `message_id` 的临时 buffer。
- 工具轮的 `assistant.message` 可能只有一句前言 + `tool_calls`；不要把它的文本当成最终回答。最终回答看最后一个无 `tool_calls` 的 `assistant.message`，或 `run.completed.data.message_id`。
- `tool.call` 先到，随后可能 `approval.requested`，批准后才有 `tool.result`；`file.changed` 在 `tool.result` 之前写入。
- `run.status` 只有 `running`，不是完成信号；完成信号只有 `run.completed`/`run.failed`/`run.cancelled`。
- 重连后瞬态 delta 丢失，无法恢复半截流式文本；若已有 `assistant.message` 用落库文本，否则显示“重新连接，等待最终回答”。

### 7.2 审批

```text
tool.call（sensitive:true）
  → approval.requested（持久）
  → 前端弹审批卡片
  → POST /api/approvals/{approval_id}
      {"decision":"allow"|"allow_always"|"deny","remember":false}
  → 200（接口确认）
  → approval.resolved（事件，最终依据）
      ├─ decision=allow/allow_always → 工具执行 → tool.result
      └─ decision=deny               → 工具不执行 → is_error=true 的 tool.result
  → 后续 assistant.message → run.completed
```

要点：

- 审批卡片以 `approval.requested.data` 为准；`arguments` 因工具而异，按 `tool` 渲染摘要。
- `GET /api/approvals?session_id=...` 用于刷新/重连恢复；它只包含内存中仍待处理的审批。回放里旧的 `approval.requested` 若不在该列表，应标记为过期。
- 在用户批准之前不要乐观地让工具“已执行”；以 `approval.resolved` 和 `tool.result` 为准。
- `allow_always` 会记住“当前会话 + 工具”；之后同工具不再弹窗。没有清除记忆的 REST 端点。
- 默认 600 秒超时；超时也会收到 `approval.resolved`（`decision:"timeout"`），运行继续，工具结果为错误。
- 取消运行时待审批会被清掉，可能没有 `approval.resolved`；收到 `run.cancelled` 后关闭卡片。
- 审批只能走 REST；WebSocket 只支持 `ping` 和 `cancel`。

### 7.3 问用户（非阻塞 + 下一轮注入）

```text
assistant 调用 ask_user
  → question.asked（持久）
  → 前端渲染问题卡片（现有 #interaction 区域）
  → POST /api/questions/{question_id}/answer
      {"answers":[{question_id, choice, custom_text?}]}
  → 200 {"delivery":"queued"|"woken"}
  → question.answered（持久）
      ├─ delivery=queued：活动运行下一工具轮注入
      │     → user.message（synthetic:true, injection:true）
      │     → 模型下一轮看到回答
      └─ delivery=woken：当前无活动运行
            → user.message（synthetic:true）
            → run.started
  → 后续 assistant.message → run.completed
```

要点：

- `ask_user` 是**非阻塞**工具：工具结果立即返回 `status:"pending"`，模型可以继续工作；回答到达后由后端注入，不需要前端再发一条普通消息。
- `delivery:"queued"` 表示回答先挂在 `_pending_injections`。如果活动运行在下一工具轮之前**成功完成**，后端会在 `run.completed` 后自动启动一轮合成运行；如果运行失败/取消，回答不会立即触发新运行，但会保留在内存中，等下一轮运行的首个工具轮注入。因此回答气泡可能出现在 `run.completed` 之后，也可能等到用户下一次发送后才出现。
- 注入文本形如 `[用户回答了问题 q_1]\n[{...answers...}]`；同轮多条回答可能合并。`user.message.synthetic=true` 表示不是用户手输；`injection=true` 只出现在工具轮内注入，新起运行的注入通常只有 `synthetic=true`。
- 前端应把 `question.answered` 当作“已回答”的权威事件；注入的 `user.message` 是模型侧记录，不要把它渲染成用户新输入的气泡，或至少用系统样式弱化。
- `GET /api/questions?session_id=...` 用于刷新/重连恢复；和审批一样，它只含内存中仍待回答的问题。
- 非阻塞路径没有后端超时；问题会一直 pending，直到回答或运行取消。取消运行时问题被静默移除，**不会**发 `question.timeout`。
- `question.timeout` 只属于旧的阻塞式 `QuestionManager.ask` 路径；当前 `ask_user` 工具不走它。README 里“ask_user 当前阻塞”的描述落后于当前代码。
- 回答非法时当前可能返回 500，前端应在提交前检查题号、选项和 `allow_custom`。

## 8. 队列与撤回的 UI 建议

现有 `dist/` 已经有队列条和“运行中追加消息”的交互，可以按以下方式接真实后端：

1. **发送时**：`POST /messages` 返回 `202` → 把 `response.message` 立即加入本地队列条，显示 `queued`，并保留 `active_run_id`。
2. **同步时**：`run.completed` 后调用 `GET /queue?status=queued` 刷新；不要依赖事件，因为队列变化不发事件。
3. **落地时**：队列条目真正运行后会生成新的 `user.message` 事件（新 `message_id`），文本与队列条目相同；按文本/时间匹配，把 chip 从 `queued` 移除或改为 `sent`。不要用队列 `id` 去匹配事件 `message_id`，两者不同。
4. **撤回**：`DELETE /queue/{message_id}` 只对 `queued` 有效；成功后立即从本地移除；404 表示已被取出或已取消，刷新队列即可。
5. **清空**：`DELETE /queue` 返回 `cleared` 数量；只取消 `queued`，`sent`/`cancelled`/`failed` 仍保留在快照里，UI 可过滤。
6. **失败**：队列条目可能变成 `failed` 并带 `error`；在 chip 上显示可展开错误，不要静默丢弃。
7. **重启**：队列是内存态，后端重启后清空；不要从事件回放里“恢复”队列。
8. **顺序**：每次**成功完成**（`run.completed` 路径）后最多自动取一条 `queued`；回答注入优先于队列。若同时有回答注入和队列，先跑注入的合成运行，再跑队列。运行失败/取消不会自动抽取队列，队列会保留到下一次成功完成。

建议状态颜色/文案：

- `queued`：灰色“排队中”，可撤回。
- `sent`：正常用户消息，已进入事件流。
- `cancelled`：删除线或“已撤回”，保留短暂历史。
- `failed`：红色“发送失败”，可展开 `error`。

## 9. Goal 自动续跑的 UI 建议

后端行为：

- `goal.updated` 是事件溯源状态；前端以最后一条的 `status` 为准。
- `status:"active"` 且 `BUDIAN_GOAL_AUTO_CONTINUE=true` 时，每轮 `run.completed` 后，后端会检查最新目标；未完成则写 `goal.continued`（带 `count`），然后启动一轮合成运行。
- 合成运行的事件：`goal.continued` → `user.message`（`synthetic:true`、`goal_continuation:true`）→ `run.started` → ... → `run.completed`。
- 默认上限 20 次（`BUDIAN_MAX_GOAL_CONTINUATIONS`）；达到上限写 `goal.continuation.stopped`，`reason:"max_continuations"`，`count` 为已续跑次数。
- `complete_goal` 需要同一 run 内二次调用才真正写 `completed`；第一次只返回 `needs_confirmation:true` 的工具结果，目标仍是 `active`。
- `block_goal` 写 `blocked` 并带 `reason`、`ended_at`；之后不再自动续跑。
- `/goal <内容>` 命令会先写一条 `active` 的 `goal.updated`（`source:"command"`），再开始运行。

UI 建议：

- 右栏“目标”面板展示 `goal.updated` 的最新 `text`/`status`/`reason`；不要为每次续跑新建目标。
- 把合成续跑消息折叠成“目标自动续跑 第 N 次”，不要显示成用户又发了一条消息。
- `goal.continued.count` 可用于显示 `N/20` 预算；`goal.continuation.stopped` 用黄色警告提示“已停止自动续跑，请检查目标或手动继续”。
- 用户在目标面板修改目标时，现有交互是把修正内容作为普通消息发回对话；后端没有“直接改目标”的 REST 端点，只有模型工具 `edit_goal`/`set_goal`。
- 取消当前运行可以中断本次续跑；若要彻底关闭自动续跑，需要后端以 `BUDIAN_GOAL_AUTO_CONTINUE=false` 启动（没有 per-session 开关端点）。

## 10. 子代理完成通知的 UI 建议

后端行为：

- 父代理调用 `spawn_agent` 后，父会话写 `agent.spawned`；子代理是独立会话，`GET /api/sessions` 中会出现 `parent_session_id`、`agent_name`、`agent_permission`、`agent_status`。
- 子代理完成时：
  - 父会话写 `agent.completed`（失败为 `agent.failed`），包含 `output`（最多 20k）和 `usage`；
  - 如果父会话有活动运行，完成通知以普通队列消息进入父会话，等当前运行成功结束后再送达；
  - 如果父会话空闲，后端自动用通知文本启动一轮合成运行。
- 通知文本形如：

```text
[子代理「audit-auth」已完成]
发现 2 处问题：...
```

- `agent.message`/`agent.broadcast` 也写在根会话；子代理之间的消息不会出现在子会话的 WebSocket 里（子会话只有自己的运行事件）。
- `agent.killed` 表示停止；子会话若正在运行，会先写 `run.cancelled`。
- 最多 8 个并发子代理；`read-only` 子代理只能读/计划/提问/消息，`full` 子代理可写/可 Shell，但不能继续 `spawn_agent`。

UI 建议：

- 右栏“子代理”标签以 `agent.spawned` 建卡，以 `agent.completed`/`agent.failed`/`agent.killed` 更新状态；卡片上显示名字、权限、状态、耗时/usage。
- 收到 `agent.completed`/`agent.failed` 时弹一次 toast，并提供“查看子代理会话”入口；点击后用 `agent_id` 打开该会话的 WS/事件回放。
- 父会话随后出现的 `user.message`（`synthetic:true`，文本以 `[子代理「...」已完成]` 开头）是后端自动通知，不要再次当作用户输入弹 toast，否则会重复提醒。
- 若父会话正在运行，通知会先在队列里；父会话 UI 的队列条应能显示这条系统消息，或至少在 `agent.completed` 到达时标记“结果将在当前轮成功结束后送达”。
- 不要从 `agent.completed` 推断子代理会话已经归档；用 `GET /api/sessions/{agent_id}` 的 `agent_status` 为准。
- 后端没有 REST 的“列出子代理/发送消息/停止子代理”端点；这些只能由模型工具触发。前端只做展示和跳转，不要伪造控制接口。

## 11. 前端状态归约与恢复

推荐维护以下状态：

```text
sessions: Map<session_id, session>
events:   Map<session_id, {lastSeq, list}>
runs:     Map<run_id, {status, steps, userMessageId, finalMessageId}>
deltas:   Map<(run_id,message_id), text>
approvals:Map<approval_id, approval>
questions:Map<question_id, question>
queue:    Map<session_id, QueuedMessage[]>
plans:    Map<session_id, items[]>
goals:    Map<session_id, goal>
files:    Map<session_id, Map<path, FileChange>>
agents:   Map<session_id, Map<agent_id, agent>>
```

归约规则：

1. 持久事件只在 `seq > lastSeq` 时应用，然后更新 `lastSeq`；重复回放不会重复渲染。
2. 瞬态事件不写入持久事件表，只更新 `runs`/`deltas` 的临时状态。
3. `assistant.delta` 追加；`assistant.message` 到达后覆盖同 `message_id` 的文本并清空 delta。
4. `run.started` 建运行；`run.completed`/`run.failed`/`run.cancelled` 关闭运行。
5. `approval.requested` 建卡片；`approval.resolved` 关卡片；重连后用 `GET /api/approvals` 对账。
6. `question.asked` 建卡片；`question.answered` 关卡片；重连后用 `GET /api/questions` 对账。
7. `plan.updated` 整体替换；`goal.updated` 以最后一条为准；`context.updated` 更新占用条。
8. `file.changed` 按 `path` 合并，累计 `plus`/`minus` 时注意同文件多次修改要按事件顺序展示或取最新。
9. `agent.spawned` 建卡；`agent.completed`/`agent.failed`/`agent.killed` 更新。
10. 会话改名/置顶/归档没有事件，必须用 `PATCH` 响应更新本地；会话列表可在需要时重新 `GET /api/sessions`。

恢复顺序建议：

```text
GET /api/health                  → 探活/判断 Key 状态
GET /api/sessions               → 会话列表
GET /api/sessions/{id}          → 当前会话详情
GET /api/sessions/{id}/events   → 分页回放，直到 last_seq
GET /api/approvals?session_id=  → 对账待审批
GET /api/questions?session_id=  → 对账待回答
GET /api/sessions/{id}/queue    → 对账队列
WS ?after=last_seq              → 接实时
```

注意：`GET /api/sessions/{id}/messages` 是模型可见投影（user/assistant/tool），会包含 `tool_calls` 和 `tool_call_id`，但**不包含**文件变更、审批、提问、Goal、Plan、子代理事件。UI 的完整时间线应使用 `/events`，不要用 `/messages` 重建。

## 12. 冻结边界与已知缺口

### 12.1 本次边界

- `dist/` 是冻结产物；本次只新增本文档，**不修改 `index.html`、`app.js`、`ui.css`、`model-picker.*`、`settings-page.js` 或任何 `dist/` 文件**。
- 后端通过 `StaticFiles` 原样挂载 `dist/`；不需要前端构建步骤。
- 未来解冻前端时，接入工作应另立任务，并保持现有 DOM 结构与视觉；本文只定义数据契约。
- 不要在 `dist/` 或本文中写 Token、API Key、Cookie 或其他密钥。
- 本文不提交 git；它只是当前工作树的契约快照。

### 12.2 没有的端点/能力（不要在前端伪造）

- 没有 `GET /api/runs/{id}`、`GET /api/runs` 或运行列表端点；运行状态从事件流归约。
- 没有 `DELETE /api/sessions/{id}`；只能归档。
- 没有队列变化事件；队列通过 REST 快照和 202 响应同步。
- 没有文件读取/工作区浏览的 REST 端点；`file.changed.patch` 和 `tool.result` 是主要来源。
- 没有 Goal/Plan 的 REST 写端点；它们由模型工具写事件，前端展示。
- 没有子代理的 REST 控制端点；spawn/kill/message 都是模型工具。
- WebSocket 不支持审批、提问回答、队列操作；只支持 `ping` 和 `cancel`。
- 没有“当前活动 run”的查询端点；重连时从最后的 `run.started` 与终态事件推断。
- `question.timeout` 不是当前 `ask_user` 非阻塞路径的常规事件；不要依赖它清理面板。

### 12.3 运行时限制

- 队列、待审批、待提问、回答注入、Goal 续跑计数都在内存中；后端重启会丢失，持久事件仍在。
- 瞬态 `assistant.delta`/`run.status` 不落库，重连后不可恢复。
- WebSocket 单次回放最多 2000 条持久事件；更长历史先用 REST 分页。
- 慢客户端可能丢最旧实时事件（队列上限 4000）；重连后应用 REST 回放校准。
- 隐藏 Chain-of-Thought 不落库、不推送；usage 里可能只有 `completion_tokens_details.reasoning_tokens`、`cost`、`server_tool_use` 等聚合计数，前端按需展示，不要期待推理文本。
- 工具结果事件最多约 200k 字符，回传模型默认截断到 50k；不要把事件内容当作模型上下文全文。
- 子代理通知、Goal 续跑、提问注入都会产生 `synthetic:true` 的 `user.message`；UI 应使用系统样式，不要计为用户输入。

## 13. 最小验收清单

1. `GET /api/health` 返回 `ok:true`；若设置 Token，REST 无 Bearer 返回 401。
2. `POST /api/sessions` 后，`GET /events` 第一条是 `session.created`，`seq=1`。
3. 连接 WS `after=last_seq`，`POST /messages` 返回 200；能收到 `assistant.delta`、`assistant.message`、`run.completed`、`context.updated`。
4. 运行中再次 `POST /messages` 返回 202；队列条出现；`DELETE` 撤回成功；本轮成功结束后下一条自动运行。
5. 触发敏感工具：收到 `approval.requested`；`POST /approvals/{id}` 后收到 `approval.resolved` 和 `tool.result`；`allow_always` 后同工具不再请求。
6. 触发 `ask_user`：收到 `question.asked`；`POST /answers` 返回 `delivery`；随后收到 `question.answered` 和注入的 `user.message`（或新 `run.started`）。
7. 触发文件写入：收到 `file.changed`，`plus`/`minus`/`patch` 可用于 Files 面板。
8. 触发 `/goal`：收到 `goal.updated(active)`；一轮结束后若未完成，收到 `goal.continued` 与合成运行；达到上限收到 `goal.continuation.stopped`。
9. 触发 `spawn_agent`：父会话收到 `agent.spawned`；子代理完成后收到 `agent.completed`/`agent.failed`，并能用 `agent_id` 打开子会话。
10. 刷新页面后按 `last_seq` 重连，持久时间线不重复、不缺失；未完成的审批/提问用 REST 对账。
