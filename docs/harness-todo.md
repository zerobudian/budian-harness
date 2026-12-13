# budian harness 待办

基准为手写 PRD、确认的首页与模型选择器图片，以及 2026-11-26 的自发邮件《待办｜budian harness：UI 与后端改进事项》及三封补充。

## 本轮已实现

- 模型选择器统一深浅色布局，按模型配置呈现视觉能力和思考档位。
- 思考强度沿用 PRD 的离散定位点，以稳定的品牌蓝表示已选区间；拖动时滑块跟手，去掉最高档位的流动渐变、扫光和随机粒子。
- 仅 OpenCode Go 显示三个用量窗口和重置时间。未配置 Key 时标注示例。配置 Key 后 GET https://opencode.ai/inference/go/v1/usage，解析 usage.rolling / weekly / monthly 的 percent、resetsAt。加载、超时、401、403、失败重试均有状态；真实账户联调尚未完成。
- 设置独立路由 #settings，完整页面整合预设和自定义供应商。模型与供应商使用嵌套草稿，保存供应商后生效；取消丢弃草稿。每供应商五模型上限，拒绝同名模型。
- OpenCode Go 初始预设按手绘 PRD 的五个模型对齐：DeepSeek V4.1 Flash、GLM-5.3、Kimi 3.1 Pro、Claude Haiku 5.5、GPT-6 Luna。模型 ID 与各自协议、上下文及思考档位已写入 `docs/opencode-go-contract.md`；接入后端必须改用 Go 模型目录实时元数据。
- 正在工作的右侧工作台采用 To Do、目标、子代理、文件四个标签页；顶部状态胶囊反映当前栏目。对话中的文件名和代码差异打开同一个右栏，多文件统计显示文件数、总变更行数和增减量。再次点当前文件差异会收起右栏。
- 目标入口统一为右栏目标面板；修改目标后通过发送把修正内容送回当前对话。已移除旧的独立目标概览弹窗逻辑。
- 清理旧样式覆盖：居中孤立的工作状态、过时 task detail 入口、READ 红色徽章、旧红色删除行及旧目标概览弹窗样式。
- 欢迎语以时段为主，使用用户修正后的“早上好呀”“下午好呀”“晚上好呀”“Let’s go!”和“你说的对，但是”。21–24 点显示 Let’s go!，0–6 点主要显示熬夜 coding go go go!，少量出现原稿彩蛋。具体时段边界和概率为可调整实现值。
- 启动页小蓝 v1.2、BUDIAN HARNESS、loading 和转圈。独立动态跟随系统深浅色，不读取工作台主题选择。

## 尚未完成

- 右侧工作台、目标、文件差异及状态胶囊仍需真机和窄屏视觉复核；当前是前端交互样例，不能当作后端运行状态。
- 完整历史按原始顺序保留用户消息、模型回答、思考时长、工具调用、文件路径与增减行数、命令与执行状态。
- search_history 搜索当前会话完整历史，read_history 按 ID 回读原始消息、工具和执行轨迹。
- 确定性轨迹压缩。80% 阈值触发，永久保留区不压缩，原始历史不删除。长命令/结果可截断展示，但附原轨迹 ID 可完整回读。
- 轨迹压缩效率、恢复准确率和长期运行稳定性专项测试。邮件附件 IMG_9856.png 为格式示意，并非已验证实现。

## 验证范围

本轮通过 `node --check`（app、settings、model picker）、`git diff --check` 和 jsdom 行为测试；覆盖五个 Go 预设及各自思考等级、GLM 视觉能力、四个右栏标签、目标修正发送、文件差异展开/收起、变更统计和思考占位符。使用 Chromium 390 CSS px / DPR 2 移动视口检查并截图记录文件差异栏与五模型选择器。

真实 OpenCode Go 账户额度尚未联调；移动视口截图属于本地原型预览，不代表 Safari/Android 真机验收。

## 2026-12-12 新增（本轮）

- `browser` 原生工具：转发 agent-browser CLI（argv、无 shell、输出原样），源码 vendor 在 `third_party/agent-browser`。
- MCP：stdio 客户端 + `mcp_list` / `mcp_call`，配置 `<data_dir>/mcp_servers.json`；系统提示只保留服务器名索引。
- 中途换模型：记录上次模型，发 `session.model.changed` 并在上下文尾部通知“模型已从 A 更换为 B”。
- 常驻操作契约：身份/待办/沟通/推理/执行/工程标准/委派/验证/收尾，各档位与子代理都注入；Ultra 原文不动。
- MIX 会话指令：`update_directives`（用户指示 ≤750 字、会话规则 ≤500 字），默认只进尾部差量通知，压缩/换模型等重建时才并入系统提示；长期规则可写 AGENTS.md。
- 代理名册：状态没变时只回一行摘要，变化时才重发完整名册（名字＋描述＋状态）。
- UI：运行中去掉重复的“本轮进展”标题；字号统一到 `--fs-*` 令牌（视觉尺寸不变）。

## 2026-12-12 第二轮

- ToolIR 增加按模型投影：Gemini（required 过滤、布尔 exclusive 边界、tuple→prefixItems、递归 $ref 截断）、Moonshot/Kimi（enum 补 type、$ref 去兄弟、tuple→anyOf），移植自 OpenCode。
- 会话指令开放 REST：`GET/PUT /api/sessions/{id}/directives`，服务端校验 750/500 字上限，可选写入 AGENTS.md。
- Agents 设置接通：`basic.json` 的 `agents_enabled` / `max_subagents` 由 spawn 强制执行。

## 2026-12-13 第三轮（进行中）

- [x] 上下文交接机制：压缩后不保留原轨迹，摘要由「用户需求 + 助手结论 + 工具经验 + 状态」组成。
- [x] CoT：推理增量解析、token 计数（供应商未报按 CJK 加权估算）、落库、流式可见。
- [x] 运行状态单行化：去掉「本轮进展」标题与重复 active-line。
- [ ] 对话详情统计面板：输入/输出 tokens、总耗时、步数、平均速度、缓存命中率、上下文进度条（`/api/sessions/{id}/stats`）。
- [ ] 斜杠命令补到 5 个：新增 `/model`（换模型）与 `/context`（上下文状态）。
- [ ] 输入框上方气泡完全按 ZCode；移除「思考 N tokens」气泡，思考 token 并入运行状态行。
- [ ] 活跃后台任务与子代理面板：名字、运行时间、输入/输出/缓存命中 token。

> 2026-12-13 16:47 暂停：剩余视觉/体验项已全部转入 [`docs/backlog.md`](backlog.md)，恢复时先读它。
