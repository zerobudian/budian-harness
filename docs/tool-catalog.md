# 工具目录（Tool catalog）

> 依据：手写 PRD P01/P03（`IMG_9795`、`IMG_9797`）、文字版 PRD §2/§3/§4/§7、用户 2026-12-05 裁定。
> 用途：给运行时实现与模型提示词提供统一清单；参数名为建议值，落地时以 runtime 为准。

## 1. 文件工具

| 工具 | 参数（建议） | 约束 |
|---|---|---|
| `read_file` | `path`, `offset?`, `limit?` | 文本/图片；图片走视觉通道 |
| `write_file` | `path`, `content` | 完整写入；返回行数统计 |
| `edit_file` | `path`, `old_text`, `new_text` | 单处替换；失败时返回上下文 |
| `list_files` / `search_files` | `path`, `pattern` | 只读 |

## 2. Shell 与后台任务

| 工具 | 参数 | 约束 |
|---|---|---|
| `shell` | `command`, `cwd?`, `timeout?` | 继承系统 CLI；保留危险命令警示态；默认非交互 |
| `shell_background` | `command`, `cwd?` | 后台 run；返回任务 ID |
| `shell_background_read` | `id` | 未完成时读已有输出；不阻塞 |
| `shell_background_stop` | `id` | 停止即停止 |

## 3. 等待与提问

| 工具 | 参数 | 约束 |
|---|---|---|
| `wait` | `seconds` | **上限 900s**；工具描述写「一般不超过 1 分钟」 |
| `ask_user` | `questions[]` | 支持多问题；A/B/C 预设 + 用户自补；非阻塞 |

## 4. 计划与目标

| 工具 | 参数 | 约束 |
|---|---|---|
| `write_plan` / `todo` | `steps[]`, `status` | 写 `plan.md`；待办勾选 |
| `goal_set` | `text` | 创建/修改目标 |
| `goal_start` / `goal_pause` | — | 开始/暂停 |
| `goal_finish` | — | **需二次确认**：首次调用返回自查提示，再次调用才结束 |
| `goal_blocked` | `reason` | 标记受阻 |

## 5. 子代理与消息（Ultra-Agents-Team）

| 工具 | 参数 | 约束 |
|---|---|---|
| `spawn_subagent` | `name`, `description`, `prompt`, `permission`（read-only/full） | 主代理一次最多 **8** 个；名字由主代理给 |
| `send_agent_message` | `target`, `message` | 非阻塞；运行中下一工具轮送达，未运行则唤醒 |
| `kill_subagent` | `target` | 结束后不可唤醒 |
| `@all` | 消息内容 | 公共消息；各代理可忽略或以 `@all` 回复 |

## 6. 搜索与历史

| 工具 | 参数 | 约束 |
|---|---|---|
| `web_search` | `query` | 模型自带搜索（供应商支持时） |
| `search_history` | `query`, `session?` | 搜索当前会话完整历史 |
| `read_history` | `id` | 按轨迹 ID 回读原始消息/工具调用/执行轨迹 |

## 7. Skill

| 工具 | 参数 | 约束 |
|---|---|---|
| `install_skill` | `source`（SKILL.md / zip） | 主代理与子代理可共用；导入后注册 |

## 8. 上下文压缩

| 工具 | 参数 | 约束 |
|---|---|---|
| `compact_context` | — | 手动压缩；**85%** 自动触发；确定性轨迹压缩，原始历史不删 |

## 9. 系统提示注入（非工具）

注入内容：当前系统、语言、日期、工作区 `Agents.MD`、Ultra 模式说明（若启用）。统一在会话开始时构造，压缩后仍需保留注入区。
