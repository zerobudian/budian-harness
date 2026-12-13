# 长期待办（更新：2026-12-14 上午）

上一轮暂停点（2026-12-13 16:47）的视觉审计项已清掉一批，本文件按「已完成 / 待确认 / 未动」重排。
每条都带证据位置或复验方式；恢复时先读本文件，再决定先做哪一批。

## 已完成（2026-12-14）

### 视觉审计 A 组
- **A5 暗色 composer 聚焦边框**：`dist/model-picker.css` 末尾新增
  `:root[data-theme="dark"] .chat-mode/home-mode .composer:focus-within{border-color:var(--accent)!important}`。
  实测暗色聚焦边框从 `rgba(...,.12)` 变为 `rgb(126,166,255)`。
- **A1 统计浮窗明细换行**：浮窗 300 → 320px，明细字号 11 → 10.5px、列间距 12 → 10px。
  实测 1440/390/360 三档明细均为 1 行（`detailRows:1`，无溢出）。
- **A2 Markdown 表格**：`dist/app.js` 新增 `mdTableCells/mdTableSeparator/mdTableMarkup`，3×3 + 4×4
  管道表渲染为真表格，不再漏 `| --- |`；`ui.css` 补 `.md-table-wrap`/`table/th/td` 样式，窄屏横向滚动。

### P2 组
- **P2-6 子代理卡**：`turnAgentCards()` 增加 `.agent-card-copy` 第二行 description（单行省略），
  状态改用 `margin-left:auto` 靠右，不再孤悬。
- **P2-7 命令回执**：统一为带左边线的系统行卡片，左对齐；纯命令回显（`/model`、`/context`）
  渲染成胶囊标签，不再占整张卡片。
- **P2-8 触屏目标**：`ui.css` 末尾的 `.composer .text-btn{min-height:30px}` 与移动端
  `.top-stats{min-height:28px}` 压掉了更早的 44px 可及性规则（真 bug）。在最后加载的样式表里重新断言：
  移动端 `.composer-toolbar` 内控件 44px、`.reveal-left` 44×44、`.top-stats` 44 高、
  统计浮窗关闭键 32 → 40px。实测 390/360 全部达标（会话「…」保持 40×40）。
- **P2-12 首页输入框悬空**：`.home-mode .stage` 改为 `justify-content:flex-end`，
  composer 底部留 14vh（手机 8vh）。实测下方空白 283 → 136px（1440）、321 → 78px（390）。
- **P2-13 代码块**：新增 `.md-code-wrap` + 语言标签 + 一键复制按钮（clipboard API，
  非安全上下文回退 `execCommand`），正文 11.5 → 12.5px。实测复制成功、按钮回显「已复制」。
- **右栏 5 个 tab 挤成「子…」**：徽标不再占据 tab 宽度（`.inspector .inspector-tab small{display:none}`），
  5 个标签全量显示；运行数量由顶栏胶囊与右栏内容承担。
- **右栏子代理用量换行以「·」开头**：去掉 `::before` 分隔符，改列间距，换行不再出现孤立的「·」。

### 工程
- `ruff --select F,E9` 清零：删除无用导入（`CORSMiddleware`、`KeychainSecretStore`、`sqlite3`、
  `dataclasses.field`、`TYPE_CHECKING` 下的 `httpx`）、无占位符 f-string、行尾空白。
- `runtime.broadcast_agent_message()` 的死变量 `delivered_to_parent` 写入 `agent.broadcast` 事件
  （`parent_woken`），排障时能区分「父代理是否也被唤醒」。
- **`ShellManager.shutdown()` 漏杀竞态（真 bug）**：`echo $$ > pid` 可能早于父任务恢复执行，
  shutdown 在「进程已起、还没登记 `_foreground`」的窗口里直接跳过，进程被孤儿化。负载下约 1/8 复现。
  修法：`run_foreground` 在 `create_subprocess_shell()` 之前 `_spawning += 1`、登记后 `-= 1`；
  `shutdown()` 先等 `_spawning` 归零（最多 2s）再杀。新增 `test_shutdown_waits_for_in_flight_spawn`
  （去掉修复必失败，加上必过）。
- 前端资源版本号 `?v=20261214a`。
- 契约测试新增：`test_markdown_table_and_dark_focus_contract`、`test_code_block_copy_contract`。

## 待确认（冻结区，需用户点头）

- **A3 移动端模型选择器盖住输入区 49px**：建议底部抽屉 `max-height:min(70dvh,520px)` + 内部滚动 + scrim。
- **A4 引导两屏版式不一致**：欢迎页居中 21px、配置页跳左上 29px；建议统一 480px 卡片居中。
- **P2-3 思考滑块星点/sheen/辉光过重**（`model-picker.css` 滑块段）。
- **P2-4 设置页主题卡**：三张预览卡内部 mock 不一致，「跟随系统」的黑条溢出到卡片外（截图
  `shots/today/d-settings-light.png`）；移动端 3 列不可辨。

## 未动

- **P2-5 右栏空态居中**：`model-picker.css` 已有 `.inspector-body > .panel-empty{min-height:calc(100dvh - 230px)}`，
  但本次没造出空态会话复验，算「已有实现、未复验」。
- **P2-10 字体**：`--font` 首选 Inter 但未随包提供，跨设备字宽会变；建议自带 woff2 或改系统字体栈。
- **P2-9 任务胶囊**：已加宽到 150px，本次 1440/390/360 未再见裁切，可关闭。
- **C. 事件回放工具输出**：`tool.result` 的 20000 字符 cap 只在收到实时事件时写入内存，
  重放（重新打开会话）时展开仍可能为空。
- **审计截图未入库**：`docs/ui-review-2026-12-13/` 仍为空；本轮截图在 `/tmp/ui-audit/shots/today/`。

## 建议顺序

1. A3/A4/P2-3/P2-4 都是冻结区，先问用户。
2. 未冻结的：P2-10 字体、C 事件回放补写、P2-5 复验。
3. 每次视觉改动后：跑 `backend/tests/test_css_contract.py` + 390/360 截图，再跑全量。
