# 审计整改最终清单（按编号）

日期：2026-12-16。范围：审计计划 2A、2B、3、S1–S5、审计复现与最终验证；附加实现“小蓝桌宠”接入（见文末）。

状态口径：

- **已修复**：代码已改且有回归测试/静态或 Node VM 行为证据（`pytest` 实跑）。
- **待验证**：实现已存在或仅离线/静态验证，缺真实凭据、真实供应商端点、Rust 编译或桌面 GUI。
- **未改**：本轮按证据/产品边界保留现状，未擅自更改。

> 本轮未读取/打印真实 API Key，未使用真实供应商端点，未自动 commit/push，未触碰仓库中既有的未跟踪文件 `trash-can.html`、`trash-icon.svg`。

## 验证汇总

- 阶段 2A 后曾跑全量：**1074 passed**。
- 2B/3 整合后全量：**1233 passed**。
- 最终收尾（清理桌宠页/微调事件映射/更新文档）后：相关回归 **58 passed**，桌宠专项 **4 passed**；再次运行收尾全量：**1233 passed in 346.08s**（2026-12-16，`pytest tests -q -p no:cacheprovider`）。
- 静态检查：全部 `dist/*.js` 通过 `node --check`；`tauri.conf.json`、`capabilities/default.json` 通过 JSON 解析；`git diff --check` 通过。
- **未做/不可做**：真实供应商端点调用、Go 真实额度、三平台桌宠窗口真实编译与桌面交互、真实浏览器视觉冒烟——本机无 Rust/GUI/可用真实凭据，均如实列为待验证。

## 阶段 2A（已修复，均有离线回归）

| 编号 | 状态 | 整改内容与证据 |
| --- | --- | --- |
| H1 | 已修复 | Anthropic `provider_state` 回放与持久化（含空 text block 不发 provider_state）；`test_phase2a_regressions.py` |
| H2 | 已修复 | `/models/sync` 仅允许 OpenCode Go 预设；`test_phase2a_regressions.py` |
| H17 | 已修复 | `effort_field` 默认值、设置迁移与持久化（Go 按 base URL 识别，已声明字段优先生效）；`test_phase2a_regressions.py` |
| M1 | 已修复 | 工具结果图片迁移为合成 user 消息并保持 tool 结果连续；`test_phase2a_regressions.py` |
| M2 | 已修复 | Responses 错误 code/message/retryability 归一化；`test_phase2a_regressions.py` |
| M3 | 已修复 | Responses `output_text.done` 地址别名匹配、incomplete usage、cached tokens；`test_phase2a_regressions.py` |
| M4 | 已修复 | GLM-5.3 图片能力贯穿预设、迁移、models API 与前端元数据；`test_phase2a_regressions.py` |
| L1 | 已修复 | 同上 Responses `output_text.done`/usage/cached tokens 修正（与 M3 合并）；`test_phase2a_regressions.py` |
| L2 | 已修复 | 仅 visible content 后停止重试；截断 Anthropic 流可重试；`test_phase2a_regressions.py` |

附加回归（同文件）：旧工具结果图片转引用并截断文本、同步预设保留既有自定义字段、空文本块不 emit provider_state、Responses `text_done` 别名、Go 声明 `effort_field`、按 base URL 迁移 Go 设置。

## 阶段 2B（已修复，均有离线回归）

| 编号 | 状态 | 整改内容与证据 |
| --- | --- | --- |
| H3 | 已修复 | 自动/手动压缩边界保留当前用户消息原文，多次压缩可重放；`test_phase2b_context.py`、`test_phase2b_runtime.py` |
| H8 | 已修复 | `edit_file` 拒绝非 UTF-8 并保持原字节；read/write 容忍行为保留；`test_phase2b_files.py` |
| H14 | 已修复 | Web 抓取 script/title 提取线性且有界、标签计数与输入大小上限；`test_phase2b_fetch.py` |
| H15 | 已修复 | 基础设置部分 PUT 保留自定义指令，不覆盖其它设置；`test_phase2b_settings.py` |
| M5 | 已修复 | 手动压缩按截断后的摘要正确计量长度；`test_phase2b_runtime.py` |
| M6 | 已修复 | 压缩无收益时不覆盖既有成功边界；`test_phase2b_runtime.py` |
| M7 | 已修复 | store 中活跃 run 期间预热不发 shadow 请求，结束后恢复；`test_phase2b_aux.py` |
| M8 | 已修复 | `send_agent_message` 竞态回退为注入；`test_phase2b_runtime.py` |
| M9 | 已修复 | 取消失效 flush 恢复注入与队列；`test_phase2b_runtime.py` |
| M10 | 已修复 | 设置写失败时内存/磁盘/密钥回滚，不产生半成品；`test_phase2b_settings.py` |
| M11 | 已修复 | 并发基础设置保存串行化，避免丢更新；`test_phase2b_settings.py` |
| M12 | 已修复 | MCP 懒启动按服务器串行化，失败启动回收子进程；`test_phase2b_aux.py` |
| M13 | 已修复 | 动态 GIF/WebP 累计帧像素/时长/单帧尺寸预算与重编码限制；`test_phase2b_aux.py` |
| M14 | 已修复 | 损坏设置文件保留备份并暴露告警，应用可启动；`test_phase2b_settings.py` |
| M26 | 已修复 | 前台取消/关停时 leader 退出后仍回收进程组后代；`test_shell_process_group.py` |
| M27 | 已修复 | 关停清理/等待已完成 job 的存活后代及后台派生进程；`test_shell_process_group.py` |
| M28 | 已修复 | leader 退出后继续读完输出再标记 incomplete；`test_shell_process_group.py` |
| L3 | 已修复 | 运行中排队消息应用 model/effort/mode 变更；`test_phase2b_runtime.py` |
| L4 | 已修复 | AGENTS.md 去重按完整行/段精确匹配，不做子串匹配；`test_phase2b_aux.py` |
| L5 | 已修复 | 显式 `gzip;q=0` 不被 `*` 覆盖；`test_phase2b_aux.py` |
| L6 | 已修复 | model 命令排除已禁用模型/供应商；`test_phase2b_runtime.py` |
| L9 | 已修复 | shell 启动只写一次 `shell.background.started`；`test_phase2b_runtime.py` |

## 阶段 3（已修复，均有离线/Node VM 回归）

| 编号 | 状态 | 整改内容与证据 |
| --- | --- | --- |
| H18 | 已修复 | 稀疏 `file.changed` diff 回退 `files[path]`，完整 diff 进步骤与文件面板；`test_phase3_app.py`、`test_phase3_bridge.py` |
| H19 | 已修复 | 可见会话为唯一发送目标，active/isHome 变化立即通知桥，busy 拒绝不误切；`test_phase3_app.py`、`test_phase3_bridge.py` |
| M15 | 已修复 | 空正文 assistant 消息仍展示 finishReason 备注；`test_phase3_app.py` |
| M16 | 已修复 | trace/CoT 展开选择跨 `run.started` 保留并按 run 隔离；`test_phase3_app.py`、`test_phase3_bridge.py` |
| M17 | 已修复 | 统计浮窗 3 秒刷新、同会话点击刷新、关闭清状态且可重新挂载；`test_phase3_app.py` |
| M18 | 已修复 | 缓存预热失败不触发请求/渲染风暴；`test_phase3_ui.py` |
| M19 | 已修复 | 非安全 LAN HTTP 下 `crypto.randomUUID()` 有回退；`test_phase3_ui.py` |
| M20 | 已修复 | 未保存的供应商名称/Base URL/协议草稿跨重渲染保留；`test_phase3_ui.py` |
| M21 | 已修复 | 202 不丢弃 WS 已确认消息；`test_phase3_bridge.py` |
| M22 | 已修复 | 首页创建会话在途锁；`test_phase3_bridge.py` |
| M23 | 已修复 | 终端 WS 关闭码停止重连并提示；认证/缺会话用可观测关闭码；`test_phase3_bridge.py`、`test_phase2b_settings.py` |
| M24 | 已修复 | 撤回失败不吞错：提示、刷新并恢复本地项；`test_phase3_bridge.py` |
| M25 | 已修复 | 会话被拒时不回退本地 demo；`test_phase3_bridge.py` |
| M29 | 已修复 | GitHub Actions 在 Tauri 构建前按平台生成带目标三元组 sidecar；脚本跨平台 Python、产物校验/失败退出；`test_phase3_ci.py`（真实三平台构建未在本机执行，待 CI 验证） |
| M30 | 已修复 | 新增 Node VM 前端行为回归（真实 dist 脚本驱动点击/发送/WS/HTTP）；`test_phase3_node.py` |
| L10 | 已修复 | 英文 i18n 覆盖补齐；`test_phase3_ui.py` |
| L11 | 已修复 | 亮色主题 enabled/pressed 标签对比度可读；`test_phase3_ui.py` |
| L12 | 已修复 | 已保存 DeepSeek 预设 id 随机化后仍保留 dsh 图标；`test_phase3_ui.py` |
| L13 | 已修复 | 统计浮窗关闭事件携带 variant 并移除空 host；`test_phase3_ui.py`、`test_phase3_app.py` |
| L14 | 已修复 | 切换会话/工作区清空 textPreview；`test_phase3_app.py` |
| L15 | 已修复 | 无桥/demo 模式下 queue-send 有应用侧处理；`test_phase3_app.py` |
| L16 | 已修复 | 会话 workspace PATCH 复用创建时路径校验；`test_phase2b_settings.py` |
| L17 | 已修复 | 后端 README 去除过时测试数断言，并同步实际默认值/能力（压缩阈值、Goal 续跑上限、模型数、CoT 与桥接状态）；阈值 80%/85% 来源冲突仍待产品确认 |

## 最终验证 S1–S5 与审计复现

| 编号 | 状态 | 结论 |
| --- | --- | --- |
| S1 | 待验证 | MiniMax M Plan Anthropic 路径认证头（Bearer）需真实端点确认；本轮无真实凭据，未调用真实供应商 |
| S2 | 待验证（行为未改） | MiniMax M Plan 的 DeepSeek-Flash 未配置 output 时回退 4096；`test_s2_deepseek_cap.py` 只读验证风险，是否显式配置上限需产品/真实额度确认 |
| S3 | 未改 | `traceKey` 现状保留（以首事件 ID 生成）；无确凿复现证据，本轮不擅自改键格式，列为后续可定位性核对项 |
| S4 | 已修复 | 排队消息附件 GC 路径识别 Windows 分隔符；`test_retention.py` |
| S5 | 未改 | 重复模型 ID 不自动合并/去重，保留产品决策空间 |

审计复现：无可用真实供应商密钥/端点，未做真实 API 复现；上述修复均以离线回归、Node VM 行为和静态契约复现验证。**真实 Go/DeepSeek 端点、额度、模型列表与认证头仍属未验证。**

## 小蓝桌宠（附加需求，已实现）

- 设置 → 基础 → 外观：小蓝桌宠开关（默认关闭）、设置弹层（大小 64–144 步进 4、气泡、减少动态跟随/覆盖、自动休息、重置位置、恢复默认值不关开关）、即时保存到 `localStorage` 键 `budian.xiaolanPet.v1`。
- 纯浏览器开关禁用并说明需要桌面版；不伪装桌面置顶窗口。
- Tauri 2 `xiaolan` 独立透明/无边框/置顶/跳任务栏/不可缩放窗口，全局唯一，拖拽/位置夹取/重启恢复；主页面宿主转发事件，回放不重复撒花；新增只读快照接口 `GET /api/sessions/{id}/pet-state`。
- 产品桌宠页已剥离 demo 控制台、绿色桌面、顶栏、dock、事件按钮、popout；中英文案加入现有词典。
- 回归：`test_xiaolan_pet.py`（4 项）通过；宿主 Node VM 设置/事件/回放/默认值行为有断言。
- **待验证**：本机无 Rust 工具链与桌面 GUI，`src-tauri` 未实际编译；透明/置顶/拖拽/多平台窗口属性、真实设置页视觉与键盘交互、右键菜单/托盘（本轮未实现原生右键菜单/托盘）必须由 CI 或真桌面机验收。

## 未验证边界（汇总）

1. 真实 DeepSeek / OpenCode Go / MiniMax 端点、额度与认证头；所有“已修复”仅指离线回归与静态/Node VM 证据。
2. Windows/macOS 打包与 sidecar 实跑；GitHub Actions 三平台构建链仅静态契约 + bash 语法验证。
3. Tauri 桌面壳编译、桌宠窗口真实表现与三平台 WebView UI。
4. 真实浏览器视觉冒烟；现有证据为 Node VM、静态契约与 pytest 接口测试。
5. 压缩阈值 80%（手写稿）与 85%（文字稿/代码）来源冲突、Ultra code mode 是否重新启用、traceKey 格式、重复模型 ID 合并等产品决策项未擅自改动。
