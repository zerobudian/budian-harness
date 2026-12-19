# ZCode 对话页视觉对齐清单

- 基线工作树：`ui-fix-qa2`，基线提交 `622c17d`。
- 规格来源：`/root/workspace/zcode-ui-extract/`（ZCode 源码与 `docs/DESIGN.md`）。其中
  `ui/src/styles.css` 与 `ZCode/packages/ui/src/styles.css` 一致。
- 裁定规则：**源码优先，截图只作证据**。截图受字体、平台、数据量影响，不作为独立规格来源。
- 本轮范围：chat 会话页（头部、消息列、用户气泡、助手过程/正文、动作行）、composer（外壳、工具行、
  模型触发器、发送键、模型菜单）和运行状态区。不包含侧栏、设置页、定时任务页、图片/语音输入。
- Harness 自有的能力（会话侧栏、权限芯片、模型供应商列表、定时任务入口）不要求复制成 ZCode 组件；
  但它们如果占据对话区/输入区布局，须遵守同一套字号、圆角、间距和控件高度。
- `P0` = 视觉验收阻断；`P1` = 明显不一致、应在同一轮修复；`P2` = 渐进增强或需产品决策。

## 1. 页面结构

ZCode v4 对话页的层级（`ConversationHeader.tsx`、`ConversationTimeline.tsx`、
`ConversationComposer.tsx`）：

```text
Conversation pane
├─ 无完整标题栏：会话标题为 sr-only，顶部只叠放工作区 badge/关闭按钮
├─ 消息滚动区（内容列 max-w-6xl = 1152px，空会话时 max-w-2xl = 672px）
│  ├─ user row：右对齐；用户气泡（max-w-xl = 576px）+ 用户动作
│  ├─ assistant work items：reasoning / tool 行按 16px 间距分组
│  └─ answer：markdown，正文 14px；完成后在轮尾显动作行
└─ composer dock（宽度跟随当前内容列：会话 max-w-6xl，草稿 max-w-2xl）
   ├─ composer status row：居中，位于输入壳正上方，pb-4
   ├─ 附件/编辑条（按需）
   ├─ 输入壳：圆角 16px、0.5px 边框、内边距 12px、纵向 gap 12px
   │  ├─ prompt editor
   │  └─ toolbar：左侧模式/权限（宿主），右侧模型/思考/用量簇 + 发送/停止
   ├─ 提示按键等 footer
   └─ “AI 可能有误” note
```

关键结论：

1. **运行状态是 composer 的一部分**：状态胶囊行在输入壳上方，不是顶栏的临时按钮。
   `ConversationStatusPanel.tsx` 的结构是 `[data-testid="composer-status-row"]`，行本身居中并使用
   `pb-4`；胶囊由 `[data-status-capsule]` 按钮组成。当前 Harness 把运行状态放在 48px 顶栏的
   `.top-task` 中，且 `#composerMeta` 为空、运行结束后入口消失。
2. **ZCode v4 没有 48px 的可见会话标题栏**：`ConversationHeader` 只渲染 `sr-only` 标题和浮层工作区
   badge。Harness 的顶栏属于宿主壳层；是否移除顶栏需要产品决策，但状态入口迁回 composer 属于本轮
   `P0`，不能继续以顶栏作为唯一入口。
3. 活跃会话内容列与草稿列分别使用 `max-w-6xl` / `max-w-2xl`。当前 `--zd-content-max: 72rem`
   （1152px）与 `--zd-draft-max: 42rem`（672px）与此一致；1440px 下对话列实测 1152px，无横向溢出。
4. 用户回合和助手回合都先显示内容、再显示动作行；动作行在桌面 hover/focus 时显现，但仍占据布局
   高度，不能完全 absolute 覆盖到下一条消息上。

## 2. 设计 token

### 2.1 字号（`docs/DESIGN.md` Typography）

界面字号必须使用 `text-ui-*` 语义档位，默认 `--ui-font-size: 14px`；响应式字号只改
`--ui-font-size`，不改根 `html` 字号。图标、间距、圆角和其它 rem 几何量不随字号设置缩放。

| token | 默认值 | 主要角色 |
| --- | ---: | --- |
| `text-ui-xl` | 18px | Markdown h1 / 一级阅读标题 |
| `text-ui-lg` | 16px | Markdown h2 / 二级阅读标题 |
| `text-ui-base` | 14px | 正文、h3–h6、常规按钮、主要界面文字 |
| `text-ui-caption` | 13px | 比正文低一档的辅助文案 |
| `text-ui-sm` | 12px | 次级说明、helper、tooltip、行内代码 |
| `text-ui-xs` | 10px | tooltip 快捷键、badge、紧凑标签、计数、弱元数据 |
| `text-ui-2xs` | 9px | 仅限图轴装饰，不允许用于正文/标签/元数据 |

- 移动 Web 可编辑控件为防 iOS 聚焦缩放使用固定 16px `text-mobile-input-safe`；当前 mobile prompt
  实测 16px，属合理平台行为。
- 当前 `dist/zd-tokens.css` 已提供与上表一致的 `--zd-text-*`（xl 18 / lg 16 / base 14 / caption
  13 / sm 12 / xs 10），未发现级别名 `2xs`；目前没有业务用途，不要求补齐。
- 代码、diff、终端保持独立字号，不用 `text-ui-*` 覆盖。

### 2.2 颜色（`styles.css` 的 Zai Light / Zai Dark 分支）

Harness 采用 Zai 分支而非 ZCode 内置主题的默认 sky brand。

| 角色 | Light | Dark | 当前 Harness token |
| --- | --- | --- | --- |
| 页面背景 | `#f8f8f8` | `#161616` | `--zd-bg` |
| 卡片/次级表面 | `rgba(13,13,13,.03)` | `rgba(255,255,255,.05)` | `--zd-surface` |
| 用户气泡 | `rgba(13,13,13,.05)` | `rgba(255,255,255,.08)` | `--zd-user-bubble`（已定义） |
| 边框 | `rgba(13,13,13,.1)` | `rgba(255,255,255,.1)` | `--zd-border` |
| 输入壳 | `#ffffff` | `#2b2b2b` | `--zd-input` |
| 菜单 | `#ffffff` | `#2b2b2b` | 当前菜单背景实测同值 |
| 品牌/发送键 | `#000000` | `#ffffff` | `--zd-brand` |

重点：`--zd-user-bubble` 的值已经是正确的 `.05 / .08`，但当前
`#conversation .turn.user-turn .user-message` 用的是 `--zd-surface`（`.03 / .05`），
因此用户气泡偏淡。这是接线问题，不是新增 token 问题。

### 2.3 圆角、间距与控件高度

| 组件/角色 | ZCode 目标 | 依据 |
| --- | --- | --- |
| composer 外壳 | `rounded-2xl` = **16px**；支持 `corner-shape` 时 32px | `ChatPromptEditor.tsx`、`styles.css` |
| user bubble | 12px；**右上角 12px**；squircle 时 24px；**无边框** | `styles.css` `[data-v4-user-input-bubble]` |
| status capsule | 高 **32px**、全圆角、0.5px 边框、`bg-input` + soft shadow | `ConversationStatusPanel.tsx` |
| status panel | 宽 **320px**、最大宽 `100vw - 24px`、圆角 **12px**、padding **8px**、最大高 `min(60dvh, …)` | `ConversationStatusPanel.tsx` |
| select / model trigger | 高 **28px**、圆角 **6px**（`rounded-md`）、`text-ui-base/relaxed` | `components/ui/select.tsx` |
| 发送/停止按钮 | **28×28**、全圆角、品牌色；图标 16px | `components/ui/button.tsx` `size="icon-md"` |
| model menu | 桌面 `w-72` = **288px**、`min-w-32`、圆角 **8px**、padding **4px**；composer 内可随触发器宽度 | `ModelConfigSelect.tsx` |
| menu option | `min-h-8` = **32px** | `ModelConfigSelect.tsx` |
| composer 外壳间距 | padding **12px**、纵向 gap **12px**、0.5px 边框 | `ChatPromptEditor.tsx` |
| composer 尾部控制簇 | gap **6px**；模型/思考/用量按钮高 28px | `ChatPromptEditor.tsx`、`V4ComposerToolbar.tsx` |
| status row | 居中、与输入壳间距 **16px**；gap 8px，≤640px 时 4px | `ConversationStatusPanel.tsx` |
| 用户气泡内边距 | 纵向 **12px**、横向 **16px** | `ConversationUserInputBubble.tsx` |
| 动作行 | 按钮 24px（`icon-sm`），上间距 4px，gap 4px；桌面透明、hover/focus 显现 | `ai-elements/message.tsx`、`ConversationRowView.tsx` |
| 对话内容列 | 活跃 1152px，新会话 672px | `conversationLayout.ts` |

## 3. 组件对照与验收优先级

以下“基线”取自本次 `docs/ui-qa/baseline/metrics.json` 的 1440×900 / 390×844、浅/深主题实测。
只有明确写出“两主题一致”的数值表示四组一致；其余以浅色桌面的数值为主，并标注移动端差异。

| 项 | ZCode 目标 | 基线实测 | 判定 | 优先级 |
| --- | --- | --- | --- | --- |
| composer 圆角 | 16px | 16px | 通过 | — |
| composer 边框 | 0.5px | **1px** | 偏粗 | P0 |
| composer 桌面间距 | padding 12px / gap 12px | padding 12px / **gap 10px** | gap 偏差 | P0 |
| composer 移动间距 | padding 12px / gap 12px | **padding 10px / gap 8px** | 两处偏差 | P0 |
| composer 字号 | 14px | 14px | 通过 | — |
| prompt | 桌面 14px；移动可输入字号 16px | 桌面 14px / 移动 16px | 通过 | — |
| 发送键 | 28×28、全圆角 | **36×36**、全圆角 | 偏大 8px | P0 |
| 模型触发器 | 高 28px、圆角 6px | **高 32px、圆角 8px** | 偏大 | P0 |
| 尾部控制簇 gap | 6px | 6px | 通过 | — |
| user bubble 边框 | 0 | **1px** | 多出描边 | P0 |
| user bubble 右上角 | 12px | **2px** | 尖角方向错误 | P0 |
| user bubble 背景 | `.05 / .08` | **`.03 / .05`** | 使用错 token，整体偏淡 | P0 |
| user bubble padding | 12px 16px | 12px 16px | 通过 | — |
| 用户动作行高度 | 24px 按钮 + 4px 上间距 ≈ 28px | 桌面 28px；**移动 40px** | 移动偏高 | P2 |
| 推理/工具行 | streaming/complete 默认收起，保留运行文案 | 截图为多个收起行，未见展开内容 | 疑似通过（未自动判定） | P1 补验 |
| 助手正文 | 14px、正文行高约 1.6 | 14px / 23.1px；桌面 1.65 | 基本通过 | — |
| 状态入口位置 | composer 上方胶囊行，持久 | **顶栏 `.top-task`，仅运行中可见，完成即隐藏** | 结构和时机都不符 | P0 |
| 状态胶囊尺寸 | 32px 高、全圆角、0.5px 边框、 `bg-input` | 基线只有 28px 顶栏按钮，无 composer 胶囊 | 缺失组件 | P0 |
| 状态面板 | 宽 320px、圆角 12px、padding 8px、最大高 60dvh | 桌面 **296×239、圆角 15px、padding 10px**；移动约 290×198 | 尺寸/圆角/内边距不符 | P0 |
| 模型菜单宽度 | 桌面 288px；composer 内随触发器但不占满视口 | 桌面 288px；**移动 390px（全屏宽）** | 桌面通过，移动需对齐 | P0 移动 / P1 确认 |
| 模型菜单高度 | 不超过 `60dvh` | 桌面 465px（≤540）；**移动 544px（>506）** | 移动超高 | P0 |
| 模型菜单圆角 | 8px | 桌面 **12px**；移动 **16px** | 偏圆 | P1 |
| 模型选项密度 | min-height 32px | 桌面 36px；移动 44px | 偏松 | P1 |
| 模型菜单 desktop 选项宽 | — | 270px（288 减两侧 padding 后） | 可接受 | — |
| 文档横向溢出 | 0 | 四组均 `scrollWidth == clientWidth` | 通过 | — |
| 顶栏/头部 | ZCode 无 48px 可见标题栏 | Harness 48px 顶栏 + 标题 | 宿主壳层差异 | P1 / 待决策 |

补充说明：

1. 模型菜单在移动端当前是 **390×544 的底部面板样式**，阴影向上、顶部圆角 16px。ZCode 的模型
   popover/dropdown 以 288px 菜单为基准；如果 Harness 要保留移动端底部面板，必须由设计负责人明确
   记录这一例外，并至少满足：高度 ≤ 60dvh、面板不被视口裁切、选项命中区 ≥32px。当前 544px 已超过
   844px 视口的 60dvh（506px）。
2. 当前 `.top-task` 在运行中为 28px 高，比 ZCode composer 胶囊的 32px 还小；它完成态隐藏，
   而 ZCode 状态区承载当前目标、计划、子代理等持续可见的上下文。基线截图里完成态顶部无状态入口。
3. 对话内容列宽度 1152px、移动无横向滚动、composer 圆角 16px、prompt 字体与用户气泡内边距
   已经对齐，修复时不要回退这些项。
4. 当前 `--zd-text-base` 是 14px，但 composer 容器自身 line-height 为 22.4px；正文 `.answer`
   实测 23.1px（约 1.65）。ZCode 正文以 14px 为基准，未发现等级错误；如后续引入统一行高 token，
   需要同时检查 code block 和 markdown 嵌套，不能只改单条规则。

## 4. 现有静态契约测试的冲突（必须先处理）

`backend/tests/test_css_contract.py::test_zcode_conversation_and_composer_contract` 目前把以下
**旧基线**当作正确值：

```python
assert "border-radius: var(--zd-radius-lg) 2px var(--zd-radius-lg) var(--zd-radius-lg);" in bubble
```

这与 ZCode `[data-v4-user-input-bubble]` 的 `border-top-right-radius: 12px`、无边框、使用
`--color-user-message-bubble` 冲突。同一测试还把发送键宽度接受范围放宽到 26–49px，并期待
context chip 高 30px。

本轮 QA 不修改 dist 视觉实现，因此**不在本分支直接改这条测试**；否则套件会立刻变红。实现者修改
用户气泡/发送键时，必须在同一提交中同步更新该契约测试，至少覆盖：

- 用户气泡无边框，右上角为 12px（或 squircle 24px 分支）；
- 背景使用 `--zd-user-bubble` 而不是 `--zd-surface`；
- 发送键在桌面/移动的实测 28×28（若要保留宿主触控例外，需在测试里写明为什么不是 28px）；
- 状态入口从顶栏 `.top-task` 迁移后，更新仍引用 `.top-task` 的静态/E2E 断言。

这是本轮 QA 发现的最关键测试冲突：只改 CSS 而不改这条契约，视觉修复会被旧测试误判为回归。

## 5. 测量方法与基线

```bash
cd backend
PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
  --data-dir /tmp/budian-ui-qa2 --host 127.0.0.1 --port 8820 --mock

# 另一个终端
cd <worktree>
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8820 \
  --out docs/ui-qa/baseline
```

- 四组环境：390×844 light/dark、1440×900 light/dark，DPR 1。
- 每次用独立会话，发送固定 prompt `慢速界面测试`，采集 empty / running / completed / status /
  model-menu 状态，以及每个关键元素的计算样式和 bbox。
- 自动检查共 23 项；基线结果为移动端 8/23、桌面 11/23。检查失败表示“与 ZCode 目标不一致”，
  不表示脚本异常；`metrics.json` 记录了所有 `actual/expected/ok`。
- 证据：`docs/ui-qa/baseline/metrics.json`（四组 case 与检查记录）；原 PNG 截图已从仓库移除，
  复核时重新采集。更详细的逐项差异、截图索引和限制见 `docs/ui-qa/baseline-report.md`。
- 方法限制：使用确定性慢流 mock，不代表真实模型时延；未做像素级截图 diff；只验证了
  浅/深主题和两种视口；未验证字号设置、缩放 200%、Safari/WKWebView 字体、真机键盘安全区、
  屏幕阅读器和动画中间帧。

## 6. 建议的验收门槛

实现 agent 交付时至少满足：

1. 四组视口/主题重新运行 harness，`P0` 对应检查全部通过；移动端如选择保留 bottom sheet，
   需同时在文档中记录该例外，并保证高度 ≤ 60dvh。
2. 用户气泡与 composer 的改动不引入任何横向滚动；截图复验四个 case。
3. 状态入口从运行中顶栏迁移到 composer，完成态仍可打开状态面板；状态面板宽度/圆角/最大高度符合表 2.3。
4. 更新第 4 节的旧契约测试，并复跑 `backend/tests/test_css_contract.py`；不得靠删断言通过。
5. 更新基线报告和截图后，在交付说明中列出仍存在的 P1/P2 项，不能再用“已对齐”笼统概括。
