# 长期待办（暂停点：2026-12-13 16:47）

用户要求在此暂停，剩余工作全部转成长期待办，以下按来源与优先级归档。
每条都带证据位置或复验方式；恢复时先读本文件，再决定先做哪一批。

## A. 视觉审计剩余项（来自 /tmp/ui-audit/REPORT.md，截图在 /tmp/ui-audit/shots/）

### A1. 统计浮窗明细换行（P1-7，未完成）
- 现状：卡宽 300 时 detail 高约 36px，五项换两行（“缓存 6.52K”单独一行）。
- 建议：宽度 320；或 `gap:2px 8px` + detail 10.5px；主数字可 22–24px。
- 位置：`dist/session-stats.css`、`dist/app.js positionStatsFloat()`。

### A2. Markdown 表格不渲染（P1-14，未完成）
- 现状：模型输出表格时原样漏出 `| --- |`。
- 建议：`answerInnerHTML`（`dist/app.js:917-952`）加 table 分支，3×3 验证；样式
  `table{width:100%;border-collapse:collapse;font-size:13px}`、表头 soft 背景、单元格 6/8 内边距。

### A3. 移动端模型选择器盖住输入区（P1-13，未完成，属冻结区需用户确认）
- 现状：390 下 picker 高 458px，盖 composer 49px。
- 建议：底部抽屉 `max-height:min(70dvh,520px)` + 内部滚动 + scrim。

### A4. 引导两屏版式不一致（P1-12，未完成，属冻结区需用户确认）
- 现状：欢迎页居中 21px；配置页跳左上、29px。
- 建议：两步统一 480px 卡片居中，标题 22–24px。

### A5. 暗色 composer 聚焦边框回归（1 行，未完成）
- 现状：暗色下只有 3px ring，border 不变 accent；被
  `:root[data-theme="dark"] .chat-mode .composer`（0,4,0）压住。
- 修复：` :root[data-theme="dark"] .chat-mode .composer:focus-within{border-color:var(--accent)} `。

### A6. 其余 P2（未动）
- P2-3 思考滑块星点/sheen/辉光过重（`model-picker.css:48/51/1341-1361`）。
- P2-4 设置页主题卡 50% 硬切、移动端 3 列不可辨（冻结区）。
- P2-5 右栏空态仍偏上（`.inspector-body` 未整体居中）。
- P2-6 对话内子代理卡状态孤悬、缺 description 第二行。
- P2-7 命令回执移动端左对齐/换行不统一。
- P2-8 触屏目标：`.reveal-left` 29×39、`.model-control` 130×30、统计关闭 32×32 仍 <44。
- P2-10 Inter 未随包提供，跨设备字宽会变（建议自带 woff2 或改系统字体栈）。
- P2-12 首页移动端输入框悬空（composer 下方 282/232px 空白）。
- P2-13 代码块 11.5px、无语言标签/复制/展开。
- P2-9 顶栏任务胶囊已加宽到 150px，可复验是否仍有裁切。

## B. 已验证但建议补测

- 工具卡展开输出：审计复验通过（`step.output` 写入，展开可见）；但本地假 provider 多次请求会因状态计数导致无 tool 步，复测时务必重启服务只发一条消息。
- 手机端 390/360：P0 三项已复验通过；A2 表格与 A3 picker 仍未在真机复验。
- 长会话滚动、真机软键盘、Safari/WebView 仍未覆盖（本机只有 Chromium）。

## C. 代码与工程（非视觉）

- `docs/ui-review-2026-12-13/` 截图证据未入库（当前删除，审计截图在 /tmp）。
- `session_stats` 的 `compactions` 字段已加，但前端只在浮窗显示；设置页/导出未用。
- 审计报告中「P1-5 工具输出」的 cap 20000 写入内存，未做事件回放时的同款填充（重放后展开仍为空，除非重新收到 tool.result）。
- 全量测试 768 passed / 3:27；新增视觉改动只跑了 CSS/static 契约与人工截图，恢复后需再跑一次全量。

## D. 恢复时的建议顺序

1. A5（1 行）→ A1（统计细节）→ A2（表格）→ A6 的 P2-6/P2-7/P2-8。
2. A3/A4 属冻结区，先问用户是否解冻。
3. 最后跑全量 + 390/360 截图，更新 README 的测试数字。
