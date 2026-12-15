# ZCode 输入区/菜单分支独立复核

- 日期：2026-12-15
- 分支：`ui-qa-visual`（独立 QA 分支，不修改 integration/main/8787）
- 被测合并版本：`6b4ba94` = `59e9c9d` + `64b49a2`
- QA 工具：`b36be56` 的 docs/harness 已 cherry-pick 到本分支（`79d5212`），随后新增本轮脚本/报告；产品代码只有合并冲突解决，无视觉修复。
- 环境：Chromium/Playwright，DPR 1，390×844 与 1440×900，light/dark；8820 临时 mock，数据目录 `/tmp/budian-ui-qa-visual-z11xzc`，未接触 8787。

## 1. 合并与冲突

`git switch -c ui-qa-visual 59e9c9d` 后合并 `64b49a2`，只有一个冲突：

- `dist/index.html`：3 个脚本的缓存版本号并行改动，无产品逻辑重叠。
- 解决：保留 `59e9c9d` 的 `api-bridge.js?v=20261215d`、`settings-page.js?v=20261215i`；采用 `64b49a2` 的 `app.js?v=20261215l`、`model-picker.js?v=20261215y`；其余资源版本也按两边最新值组合（`ui.css` `f`、`model-picker.css` `ak`、`zd-tokens.css` `c`、`zd-composer.css` `e`）。
- 合并提交：`6b4ba94`。合并后没有再做产品修复。
- 测试：`test_css_contract.py + test_ui_composer_picker_zcode.py + test_ui_usage_and_presets.py + test_ui_zcode_parity_contract.py` 共 72 passed；全部 `tests/test_ui*.py`（7 个文件）51 passed。未发现语义冲突。

## 2. P0 验收结果

| 项目 | 目标 | 实测（四组一致，除注明外） | 结论 |
|---|---|---|---|
| 输入壳边框 | 0.5px | `zd-composer.css:39` 声明 `border: 0.5px solid var(--zd-input-border)`；Chromium computed 为 1px | **源码达标**；计算值检查是浏览器取整误报（见 §3） |
| 桌面 gap | 12px | 12px（1440 两组） | 通过 |
| 移动 padding / gap | 12 / 12px | 12 / 12px（390 两组） | 通过 |
| 发送键 | 28×28 | 28×28；`border-radius: 50%` | 通过 |
| 模型触发器高度 | 28px | 28px | 通过 |
| 模型触发器圆角 | 6px | **8px** | **未通过** |
| 模型菜单宽度/圆角 | 288px / 8px | 288px / 8px（四组） | 通过 |
| 模型菜单选项最小高度 | 32px | 全部 32px；7 个选项 | 通过 |
| 模型菜单移动端高度 | 不超 60dvh | 323.98px < 506.4px；未再出现底部全宽 sheet | 通过 |
| 附件菜单不遮会话 | 紧凑浮层、可关闭、不遮输入框 | 264px 宽（移动高 128.38，桌面高 116.38）；与 composer 重叠 0；与可见 answer/user 消息块重叠 0；仅移动端覆盖 conversation 容器底部 1884.96px²（约 0.9%），桌面 0；点按可关闭 | 通过 |
| 横向溢出 | 无 | empty/completed/attachment/quote/model-menu 各状态 `scrollWidth == clientWidth`（390/1440） | 通过 |
| pageerror | 0 | 四组均 `[]`；console error 也均为 `[]` | 通过 |

交互验证（四组均为 20/20 项通过）：

- **发送**：慢流对话完成，出现 `流式验证结束`，`#send` 不再是 `.is-stop`。
- **模型切换**：DeepSeek V4.1 Flash Max → GLM-5.3 Low，trigger 文本和选项 `aria-pressed` 更新；再点回 DeepSeek 后原模型重新选中。切换模型会把 effort 重置为 Low（后台实现的 `effort=''`），不影响视觉验收，记录为行为观察。
- **引用**：选中答案正文后 `#references` 出现 `引用` 按钮；点击生成 `.ref-chip`，并把焦点移回 `#prompt`。
- **菜单关闭**：Escape 关闭模型菜单并恢复 trigger `aria-expanded=false`；附件菜单再次点“+”可关闭。
- **附件菜单**：`#suggestions[data-mode="plus"]`；与 `#composer` 无重叠，未覆盖实际可见的 answer/user 消息。它是 ZCode 式的 `side=top` 紧凑浮层，而不是全屏/底部 sheet。

## 3. 残留差距

### 必须修（本轮 P0 唯一未通过项）

**模型触发器圆角 8px，目标 6px**

- 选择器：`#app .composer-toolbar #modelControl`
- 文件：`dist/zd-composer.css:197` 使用 `border-radius: var(--zd-radius-sm)`；`dist/zd-tokens.css:59` 中 `--zd-radius-sm: 8px`。目标对应 `--zd-radius-xs`（6px）。
- 建议修复：改为 `border-radius: var(--zd-radius-xs)`（或在 ZCode 作用域显式 6px）。
- 责任：`64b49a2` 的输入区/菜单 owner（`ui-fix-visual` / sub-visual）；修复时同步补断言。
- 建议断言：在 `backend/tests/test_ui_composer_picker_zcode.py` 的 `test_toolbar_keeps_28px_controls_28px_brand_send_and_44px_hit_areas`（或 `test_css_contract.py`）中固定 `#modelControl` 的 `border-radius` 为 6px/`--zd-radius-xs`；当前测试只断言高度 28px，未覆盖圆角，导致 8px 漏检。

### QA 工具误报（非产品缺陷）

- `zcode_parity_capture.py` 的 `composer border` 检查比较 computed `borderTopWidth`。Chromium 对 0.5px 边框的 used value 在 DPR1/DPR2 都返回 1px（用独立 `border:.5px` 元素验证）；因此当前 harness 无论代码是否正确都会报 1px。
- 建议：基线检查改为读取 stylesheet 声明（如 `border: 0.5px`），或将 computed 检查降级为 source/视觉说明；不要把该失败计为产品回归。本轮交互脚本已记录 `#app .composer` 的 CSSOM 声明为 `0.5px solid var(--zd-input-border)`。

### 本轮目标之外仍存在（来自上一轮基线，未由本次分支修复）

- 用户气泡：`border: 1px`（目标 0）、右上角 `2px`（目标 12px）、背景仍为 `--zd-surface`（light `.03` / dark `.05`，目标 `--zd-user-bubble` `.05` / `.08`）。四组仍被旧 harness 报失败。
- 状态入口仍在顶栏且完成态隐藏；状态面板约 289–296px 宽、圆角 15px、padding 8/10px（目标 320px / 12px / 8px）。属于上轮 P0，建议另派给对应 owner，不计入本轮输入区/菜单结论。

## 4. 旧契约检查

- `backend/tests/test_css_contract.py` 在本次合并后已与输入区/菜单新视觉基本同步（`64b49a2` 更新了 composer 相关断言）；当前套件 72 passed，无因新输入区视觉导致的失败。
- 仍与新 ZCode 视觉目标冲突的断言：`test_css_contract.py:85` 固定用户气泡右上角 `2px`（ZCode 目标 12px）。当前产品气泡也仍是 2px，所以测试继续通过；**修气泡时必须同步改为 12px（并补边框/背景断言），否则旧契约会把正确修复判红**。这是上轮气泡残留，不属于本输入区/菜单分支。
- `test_css_contract.py:51-52` 对 `.send` 宽度只检查 26–49px；与 28px 不冲突但过宽，建议收紧到 28px 以防止回归。
- 本轮未发现 `test_css_contract.py` 对 composer/menu 的新冲突；问题主要是“缺少断言”（模型触发器圆角）而不是“旧断言过严”。

## 5. 证据与复现

证据目录：

- `docs/ui-qa/visual-verify/metrics.json`：四组 computed 值、23 项原有 parity 检查、44 张截图。
- `docs/ui-qa/visual-verify/interactions/metrics.json`：四组 20 项交互/错误/溢出检查、快照、32 张截图。
- `docs/ui-qa/visual-verify-report.md`：本报告。
- 新增脚本：`docs/ui-qa/visual_verify.py`。

复现：

```bash
cd /root/workspace/.ui-worktrees/sub-qa2/backend
PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
  --data-dir /tmp/budian-ui-qa-visual-z11xzc --host 127.0.0.1 --port 8820 --mock

cd /root/workspace/.ui-worktrees/sub-qa2
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8820 --out docs/ui-qa/visual-verify
python3 docs/ui-qa/visual_verify.py \
  --base-url http://127.0.0.1:8820 --out docs/ui-qa/visual-verify/interactions
```

本轮 harness 的 23 项结果：移动端 17/23、桌面端 16/23；未通过项为本轮目标外的气泡/状态项、模型触发器圆角，以及上述 composer 边框 computed 误报。

## 6. 结论与建议

- **可以接受该合并分支**：输入区/菜单的 P0 中，除模型触发器圆角 8px 应为 6px 外均通过；附件菜单未遮挡实际消息，模型菜单在四组都保持 288px/8px/32px 并在移动端不超视口；无横向溢出、无 pageerror，发送/切换/引用/关闭交互正常。
- **合并冲突处理安全**：仅 `dist/index.html` 缓存版本号冲突，组合两边版本即可；合并后相关测试全绿。
- **建议下一步**：让输入区 owner 先修 `#modelControl` 圆角为 6px 并补测试；QA 下一轮把 composer 边框检查改为基于 CSS 声明。用户气泡和状态入口按各自既有任务继续跟进。

## 7. 限制

- 仅 Chromium/Playwright DPR1；未测真实触屏、Safari/WKWebView、DPR2 像素级渲染、系统字号/缩放。
- 只使用一个确定性慢流 prompt；未覆盖多工具、长对话、错误态、流式中途取消。
- “引用”验证的是选中答案正文后的 `引用` chip；`@` 文件引用/mention 菜单未单独走端到端交互（静态 mention 菜单契约测试仍通过）。
- 附件菜单的“不遮会话”按 ZCode `side=top` 紧凑浮层口径验收；它仍在 `#feed` 区域上方浮起（移动端覆盖容器空白约 0.9%），不覆盖实际可见消息块，也不覆盖输入框。如果验收要求与消息区域零重叠，需要产品重新定义布局，而不是本轮 CSS 尺寸问题。
