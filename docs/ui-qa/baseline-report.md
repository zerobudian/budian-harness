# ZCode parity 基线报告

- 运行时间：2026-12-15T19:02:05+0800
- 分支/基线：`ui-fix-qa2`（基于 `622c17d`）
- 服务：`http://127.0.0.1:8820`，文档中提供的 `slow_turn_mock.py`（临时数据目录
  `/tmp/budian-ui-qa2`）
- 浏览器：Playwright Chromium，headless，DPR 1
- 视口/主题：390×844 light、390×844 dark、1440×900 light、1440×900 dark
- Prompt：`慢速界面测试`
- 原始数据：[metrics.json](baseline/metrics.json)（原 `baseline/` 的 44 张 PNG 已于 2026-12-18
  从仓库移除，下文截图链接仅作历史索引；需要时按 README 的命令重新采集）

## 结果总览

| Case | 自动检查通过 | 失败项数 | 会话 ID |
| --- | ---: | ---: | --- |
| mobile-light | 8 / 23 | 15 | `ses_01m9wnw3hsyw2bygbxfxm9w8xw` |
| mobile-dark | 8 / 23 | 15 | `ses_01m9wnwspp7v1fdafr8mw17qjx` |
| desktop-light | 11 / 23 | 12 | `ses_01m9wnxhqc24mevapjr8mdmdhs` |
| desktop-dark | 11 / 23 | 12 | `ses_01m9wnybajmhxnm7k18v36jjnm` |

自动检查只把与 ZCode 源规格不一致的项记为失败；浅/深主题数值基本一致，差异只在颜色。
23 项包括状态面板与模型菜单检查；即使元素在某个 case 未捕获，检查也会以失败记录，保证四组
检查数目一致。

## 四组共同失败项

| 项 | 基线实测 | ZCode 目标 | 影响 |
| --- | --- | --- | --- |
| composer 边框 | 1px | 0.5px | 描边偏重，浅/深色均可见 |
| 发送键 | 36×36 | 28×28 | 底部控制簇整体偏高 |
| 模型触发器 | 高 32px、圆角 8px | 高 28px、圆角 6px | 工具行高度不一致 |
| 用户气泡边框 | 1px | 0 | 多一圈描边 |
| 用户气泡右上角 | 2px | 12px | 尖角方向错误，偏离“右上角轻微收束” |
| 用户气泡背景 | light `.03` / dark `.05` | light `.05` / dark `.08` | 使用 `--zd-surface`，颜色偏淡 |
| 状态面板宽度 | 桌面约 296px；移动约 290px | 320px | 内容区被压窄 |
| 状态面板圆角 | 15px | 12px | 偏圆 |
| 状态面板 padding-y | 桌面 10px；移动 8px | 8px | 桌面内容离边缘更远 |
| 模型菜单圆角 | 桌面 12px；移动 16px（顶部） | 8px | 偏圆 |

## 视口差异

### 390×844

- composer padding 10px（目标 12px）、gap 8px（目标 12px）。
- 模型菜单为 **390×544** 的底部面板，宽于 ZCode 基准 288px，且高度超过 844px 视口的 60dvh
  （506.4px）。
- 状态入口为 28px 的顶栏 `.top-task`，基线没有 composer 状态胶囊；完成态入口消失。
- 用户动作行占位 40px（目标组件高度约 28px，含 24px 按钮 + 4px 间距）。
- 无横向溢出：`scrollWidth 390 / clientWidth 390`。

### 1440×900

- composer 的 padding 12px、圆角 16px、gap 10px（目标 12px）。
- 模型菜单 288×465，宽高均在目标范围内，但圆角 12px 而非 8px。
- 状态入口运行中可见（28px 顶栏按钮），完成态隐藏；桌面可打开状态面板，实测约 296×239。
- 对话列 1152px（匹配 ZCode `max-w-6xl`），无横向溢出：`scrollWidth 1440 / clientWidth 1440`。

## 通过项（应保持）

- composer 圆角 16px、字号 14px。
- prompt 桌面 14px、移动 16px；桌面高度 40px、移动 36px。
- composer 尾部控制簇 gap 6px。
- 用户气泡 padding 12px 16px、字号 14px / 行高约 21.7px。
- 助手正文 14px（浅/深色一致），桌面/移动均无横向溢出。
- 模型菜单位于桌面 288px 宽、最大高度不超过 60dvh。
- 浅/深色 token 正常切换；主题由 `html[data-theme]` 生效。

## 需补充核验的项

- 推理块在 streaming / complete 的默认展开状态：截图显示为收起行，但 harness 没有对
  `details`/`aria-expanded` 做断言，标为 P1 补验。
- 工具块的行间距、代码块复制按钮、error 态：本轮只有一个 `list_dir` 成功样本。
- 动作行的 hover/focus 可达性：只截图了静止态。
- 真实移动端（触屏）状态面板点击：harness 用 DOM click 避免流结束时入口消失，属于取证手段，
  不代表产品的触屏交互已验证。
- 模型菜单移动端的底部面板是否为产品有意保留的宿主适配：目前没有决策记录，需要设计负责人确认。

## 关键观察

1. 当前状态区在**顶栏**，且只在运行期间出现；ZCode 的状态胶囊在**composer 上方**，是会话/任务
   状态的持久入口。这是结构差异，不是单纯换色或改圆角能解决的。
2. 模型菜单桌面尺寸已经 288px，说明移动端 390px 全宽不是全局尺寸错误，而是响应式分支偏离。
3. 用户气泡已经预留了正确的 `--zd-user-bubble` token，却没有使用；修复时优先改引用而不是重新
   发明颜色。
4. 回归风险：`backend/tests/test_css_contract.py::test_zcode_conversation_and_composer_contract`
   仍断言用户气泡右上角 2px，并接纳 26–49px 的发送键宽度。实现者修视觉时必须同步更新该契约，
   否则会出现“视觉正确但静态测试失败”。

## 截图索引

每个 case 目录包含 11 张 PNG。常用入口：

| Case | 对话完成态 | composer | 状态区 | 模型菜单 | 站内概览 |
| --- | --- | --- | --- | --- | --- |
| mobile-light | [page-completed.png](baseline/mobile-light/page-completed.png) | [composer-completed.png](baseline/mobile-light/composer-completed.png) | [status-running.png](baseline/mobile-light/status-running.png) | [model-menu.png](baseline/mobile-light/model-menu.png) | [final-viewport.png](baseline/mobile-light/final-viewport.png) |
| mobile-dark | [page-completed.png](baseline/mobile-dark/page-completed.png) | [composer-completed.png](baseline/mobile-dark/composer-completed.png) | [status-running.png](baseline/mobile-dark/status-running.png) | [model-menu.png](baseline/mobile-dark/model-menu.png) | [final-viewport.png](baseline/mobile-dark/final-viewport.png) |
| desktop-light | [page-completed.png](baseline/desktop-light/page-completed.png) | [composer-completed.png](baseline/desktop-light/composer-completed.png) | [status-running.png](baseline/desktop-light/status-running.png) | [model-menu.png](baseline/desktop-light/model-menu.png) | [final-viewport.png](baseline/desktop-light/final-viewport.png) |
| desktop-dark | [page-completed.png](baseline/desktop-dark/page-completed.png) | [composer-completed.png](baseline/desktop-dark/composer-completed.png) | [status-running.png](baseline/desktop-dark/status-running.png) | [model-menu.png](baseline/desktop-dark/model-menu.png) | [final-viewport.png](baseline/desktop-dark/final-viewport.png) |

每组还包含 `page-empty.png`、`page-running.png`、`conversation-completed.png`、
`composer-empty.png`、`composer-running.png`、`model-menu-element.png`。

## 复现

```bash
cd backend
PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
  --data-dir /tmp/budian-ui-qa2 --host 127.0.0.1 --port 8820 --mock

cd ..
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8820 \
  --out docs/ui-qa/baseline
```

注意：脚本会创建新会话；如需保留本次会话 ID，请不要在复跑前清空数据目录。模型供应商目录由
mock 固定提供，截图中的模型列表不是真实账号状态。
