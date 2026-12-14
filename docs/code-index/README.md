# 内部代码索引

给人和 agent 用的「这座仓库长什么样」的地图：每个模块干什么、关键函数在哪一行、事件怎么流动。
由 4 个只读代理逐行通读代码后整理，2026-12-14 生成；行号对应提交 `877861e` 前后的工作区。

> 维护方式：改了大结构（新增子系统、事件类型、工具、CSS 分层）就更新对应分片；
> 小改动不用动索引，行号漂移以 `文件:行号` 为准重新搜索即可。

## 分片

| 文档 | 覆盖范围 | 什么时候看 |
| --- | --- | --- |
| [01-backend-core.md](01-backend-core.md) | `runtime.py`、`context.py`、`store.py`、`db.py`、`app.py`、`config.py`、`ids.py` | 改一次 run 的生命周期、事件落库、上下文压缩/交接、HTTP 路由 |
| [02-backend-subsystems.md](02-backend-subsystems.md) | providers/、tools/、settings_store、skills、mcp、queue、questions、compression、session_stats、prompt_guidance、directives、approval_rules、permissions、prewarm、retention、media、search、tool_ir/schema | 加供应商、加工具、改审批/权限、改提示词、改统计 |
| [03-frontend.md](03-frontend.md) | `dist/` 全部 JS/CSS/HTML（零构建） | 改界面、改事件映射、改 Markdown/代码块渲染、排查前端定时器 |
| [04-shell-and-tests.md](04-shell-and-tests.md) | 入口、`start.sh`、desktop/、src-tauri/、third_party/、107 个测试文件、docs 清单 | 改启动/打包、找该在哪个测试里加断言、查文档是否过时 |

## 常见任务 → 先看哪里

| 我要… | 入口 |
| --- | --- |
| 理解一次对话从点击发送到落库 | 01 的「一次 run 的事件序列」+ 03 的「handleEvent」 |
| 加一个工具 | 02「工具清单」+ `tools/base.py` 的 `ToolSpec`（sensitive/read_only 决定审批） |
| 加一个供应商/协议 | 02「供应商适配矩阵」+ `providers/router.py` |
| 改提示词/档位行为 | 02 的 `prompt_guidance.py`；Ultra 只挂行为提示词，API 侧固定 `high` |
| 改审批规则 | 02 的 `approval_rules.py`（argv 级白名单）+ `permissions.py` |
| 改统计浮窗/会话统计 | 01 的 `session_stats.py` 增量累加器 + 03 的 `session-stats.js` |
| 排查「消息发了但没到」 | 01 的 `queue`/`injection` 账本 + 02 的 `queue.py` |
| 改样式 | 03 的「CSS 分层」：`ui.css` → `model-picker.css` → `session-stats.css` 依次覆盖 |
| 启动/打包 | 04「启动链路」「桌面壳」 |

## 三条稳定约定

1. **事件日志是唯一真相**：`store.events` 只追加；`runtime._append()` 是唯一写入口，
   前端 `api-bridge.handleEvent` 是唯一读入口。
2. **上下文不是历史**：超过阈值/换模型时压缩成交接（用户要求 + 结论 + 经验 + 摘要），
   原轨迹不进新上下文（见 01 的 `context.py` 小节）。
3. **工具边界即信任边界**：`sensitive` 走审批，`read_only` 才能并行；应用数据目录
   （密钥/设置/事件库）对 agent 一律不可见（见 02 的「路径与密钥隔离」）。
