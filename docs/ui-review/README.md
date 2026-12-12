# UI 真实浏览器评审（2026-12-13 00:21 CST）

- 浏览器：Playwright Chromium 160.0.8195.19（headless，linux-arm64），真实 Chromium 渲染（数据源为 mock 后端）。
- 后端：`python3 -m budian_harness --mock`，`http://127.0.0.1:8795`。
- 视口：桌面 1280×800（DPR 1），移动 390×844（DPR 2），另含深色 1280×800。
- 原始数据：同目录 `report.json`（含每项计算样式、布局盒、选择器档位变量、console/WS 记录）。
- 截图时的工作树：`7806abe`（全幅布局后的截图提交），前端修复见文末提交号。

## 截图清单与逐张观察

| 文件 | 视口 | 状态 | 观察 |
| --- | --- | --- | --- |
| `desktop-home.png` | 1280×800 | 首页 / 新对话 | 三栏骨架正常：侧栏 236px、顶栏 46px、输入卡 860×108。问候语 25px/31.25，标题与输入区间距宽松；无横向滚动、无遮挡。右侧工作区按首页形态收起。 |
| `desktop-chat.png` | 1280×800 | 发送「你好」后的 mock 回复 | 用户气泡右对齐、助手正文左对齐；正文 744px 宽，14px/22.4px。运行状态「本轮进展 / 已完成」层级清楚，输入卡固定在底部。左侧时间线只有一条 `jump-mark` 短横线（见细节 1）。 |
| `desktop-picker.png` | 1280×800 | 模型选择器打开（初始 Max） | 310px 弹层，5 个模型 + 视觉徽标 + 4 档强度；弹层锚在输入卡上方，不遮挡发送键。滑块填充为品牌蓝，拇指位于 2/3（Max）。 |
| `picker-min.png` | 1280×800 | 滑块拖到最低档 Low | 轨道填充归零、粒子最淡；Low 标签加粗且完整可见，未被拇指遮住。模型名后档位为 `Low`。 |
| `picker-max.png` | 1280×800 | 滑块拖到最高档 Ultra | 填充 100%、粒子最亮，品牌蓝无紫红偏色；Ultra 标签完整显示，拇指位于最右。`is-ultra` 生效。 |
| `desktop-settings.png` | 1280×800 | 设置页（基础 tab） | 24px 标题 + 13px 分类导航，主题三卡横排、跟随系统选中态清晰。页面内容高 854 > 视口 800，底部「重新查看首次引导」在折叠线下（见细节 2）。 |
| `mobile-home.png` | 390×844@2x | 移动端首页 | 顶栏 51px，输入卡 362×104；「不点 AI / + / 完全权限 / 模型名 / 发送」单行排布，390px 下权限与模型名间距 19px，模型名完整显示。无横向滚动；发送键 44px 触达。 |
| `dark-home.png` | 1280×800 | 深色主题首页 | 背景/卡片/文字对比正常，品牌蓝主按钮可辨；未发现浅色残留块。 |
| `dark-chat.png` | 1280×800 | 深色主题对话 | 正文 14px/22.4px，用户气泡与助手正文层级正常；侧栏选中态、输入卡描边在深色下可读。 |

补充窄屏验证（同一构建、临时探针，不计入 report）：360px 下权限/模型间距 4px、模型名 106/120px 触发省略号；320px 下间距 4px、模型名 66/120px 省略；均无重叠、无文档横向滚动。

## 实测计算样式

桌面（1280×800，聊天态测量）：

| 元素 | 字号 | 行高 | 行高比 | 字重 | 内边距 | 尺寸 |
| --- | --- | --- | --- | --- | --- | --- |
| body | 14px | 22.4px | 1.6 | 400 | 0 | 1280×800 |
| .answer（助手正文） | 14px | 22.4px | 1.6 | 400 | 0 | 744×53 |
| .turn（回合容器） | 14px | 22.4px | 1.6 | 400 | 0 | 744×59 |
| 侧栏条目 `.session > button` | 13px | 18.2px | 1.4 | 450 | 6px 10px 6px 20px | 181×30 |
| 输入框 `.composer textarea` | 14px | 21px | 1.5 | 400 | 1px 5px 7px | 838×40 |
| 新建对话按钮 | 13px | 20.8px | 1.6 | 600 | 0 10px | 216×34 |

设置页：标题 24px/31.2px（1.3，650）；分类导航 13px/20.8px（1.6，550），单项 180×37；正文区 1172×666。

移动端（390×844，DPR 2）：body 14px/22.4px；`.answer` 同 14px/22.4px；输入框 14px/21px；首页标题 25px/31.25px（1.25，600）；侧栏条目 13px/18.85px（1.45）；输入卡 362×104。

深色（1280×800）：body/answer/turn/composer 与浅色完全一致（14/22.4、14/22.4、14/22.4、14/21），仅颜色变量变化。

结论：正文与 `body` 字号/行高一致；侧栏 13px/1.4、输入框 14px/1.5、标题 1.25–1.3，层级统一；未发现同层级字号漂移。

## 布局与溢出

- 桌面：文档 `1280/1280`，无横向滚动。`.app` 1280×800；其内部 `scrollWidth 1339`（收起的 inspector 在画布外）被 `overflow:hidden` 裁掉，不产生可见滚动条。侧栏 `240/236`（4px 内部溢出，无可见截断）。
- 设置页：1280×800，`scrollHeight 854` → 纵向可滚；正文 1172×666，无横向溢出。
- 移动：文档 `390/390`；app 390×844；输入卡 362×104，全部容器 `horizontalOverflow=false`。
- 选择器：弹层锚在输入卡上方，底部与输入卡上沿重叠约 36px（盖住卡片顶部圆角），不遮挡工具行与发送键；档位标签区高 54px，最低/最高档标签均未越界。

## 控制台 / 连接 / 引导

- `console_errors: []`，`console_warnings: []`（桌面、移动、深色三个页面均无 JS 错误）。
- WebSocket：打开 5 次（会话实时通道），页面能收到 mock 回复，说明 WS 正常。
- onboarding：桌面/移动/深色三个上下文都走完 `start + finish-api-setup`（勾选协议 → 开始使用 → 跳过供应商配置），之后 `#onboarding` 隐藏、输入框可用；未再出现覆盖层拦截点击。
- 模型选择器：拖拽方式（`method=drag`）到最低/最高档，无报错；`min/max` 档位与变量如下。

| 档位 | aria-valuetext | value | --particle-duration | --nebula-hue | --meteor-duration | --meteor-strength | --particle-strength |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Low | Low | 0 | 6.00s | 165 | 7.20s | 0.20 | 0.18 |
| Max（初始） | Max | 2 | 3.33s | 238.3 | 3.87s | 0.50 | 0.59 |
| Ultra | Ultra | 3 | 2.00s | 275 | 2.20s | 0.65 | 0.80 |

光效参数随档位单调变化；最高档填充已统一为品牌蓝（不再随 `--nebula-hue` 滑到紫红）。

## 问题分级

### 阻断（最终状态：无）

历史阻断已消除：首轮截图时 `#onboarding` 覆盖层拦截 pointer 事件、页面停在 loading，导致 `#modelControl` 点击 30s 超时。本次用真实 DOM 路径完成协议勾选、开始使用与供应商跳过，并等待输入框/模型名就绪后再操作。

### 明显（已修，均有截图复核）

1. 选择器最高档填充偏紫红：弹层作用域按 `--nebula-hue` 覆盖渐变。改为品牌蓝阶梯（`7df2484`），保留档位亮度差。
2. 选中档标签被滑块圆点压住：滑轨高度 44→54px、标签下移到 46px（`7df2484`），Low/Ultra 均完整可见。
3. 390px 底栏「完全权限 / 模型名 / 档位」挤成一行：文字零间距、模型名硬切、权限与模型控件 1px 重叠。移动端隐藏重复的档位字样、模型名省略、左组固定不收缩（`7df2484` + `63561b6`）；390px 实测间距 19px、模型名完整，360/320px 才触发省略号且不再重叠。
4. 真实浏览器里应用外圈留 14px 边距 + 圆角阴影形成一圈底色：改为铺满视口（`4f8cacc`），桌面/移动/深色截图均为全幅。
5. 窄屏省略号失效：`:root .model-control .model-name` 的 `overflow:visible;text-overflow:clip` 覆盖了移动端规则，模型名被硬切。以同特异性补 `overflow:hidden;text-overflow:ellipsis`（`4f8cacc` 随附），360/320px 显示真省略号。

### 细节（2026-12-13 复验后状态）

1. 单条助手回复时左侧时间线只渲染一个 `jump-mark`（22×18），视觉上像一条孤立短横线。**已修**：只有一轮时隐藏时间线，第二轮出现后恢复（见下节）。
2. 设置页内容 854px 高于 800px 视口，底部「重新查看首次引导」落在折叠线下，且无吸底操作条。**已修**：压缩桌面设置页顶部/分区间距，1280×800 下 `scrollHeight` 与视口同为 800，按钮完整可见。
3. 移动端底栏隐藏思考档位（仅在选择器内显示）。**已改**：390px 起显示短档位 `Max`（模型名让出空间并省略）；375px 及以下仍隐藏以保留模型名（见下节实测）。
4. onboarding 的「开始使用」禁用态仅用 `opacity:.45`，看起来仍像可点按钮。**已修**：禁用态改为灰底/灰字/描边/`not-allowed`，勾选协议后恢复品牌蓝主按钮。
5. 问候语会随机轮换（截图出现「美国作息都没你牛逼」「熬夜 coding Go Go Go!」等），文案风格问题，非布局问题；未改。
6. 深色主题只覆盖首页/对话，设置页深色未截图验证。**已补验**：深色设置页与「关于」页均截图，修正占位符与输入框描边对比度（见下节）。
7. 未做行为级屏幕阅读器、200% 缩放与长文案压力测量；本轮补充了关键前景/背景对比度数值。

## 2026-12-13 01:00 细节修复复验（真实浏览器）

- 同一 mock 后端（`--mock`，8795）与 Playwright Chromium；桌面 1280×800 DPR 1，移动 390×844 DPR 2，深色用 `color_scheme="dark"` 上下文。
- 修复前后截图均为 `detail-before-*.png` / `detail-after-*.png`；`page_errors` 为空（本次复验脚本）。

| # | 问题 | 修复前实测 | 最小修复 | 修复后实测 / 截图 |
| --- | --- | --- | --- | --- |
| 1 | 桌面设置页底部按钮在折叠线下 | `#settingsPage` scrollHeight 854 / clientHeight 800；「重新查看首次引导」y 771–806，`inViewport=false` | `dist/ui.css`：≥651px 时设置页 shell 上下 padding 28/48→18/24、h1 下边距 24→18、`.basic-section` 下边距 28→18（`:root` 提高特异性覆盖 `model-picker.css`） | scrollHeight 800；按钮 y 735–770，`inViewport=true`；移动端保持 696–731（844 内）。`detail-before/after-desktop-settings.png`、`detail-before/after-mobile-settings.png` |
| 2 | 深色设置页未验证 | 深色设置页实际可读，但占位符为 UA 默认 `#757575`（3.85:1），输入框描边为 12% 前景色（≈1.4:1，几乎不可见） | `dist/ui.css`：深色设置页输入框/语言选择器描边提到 36% 前景色（≈3.0:1）；占位符改 `var(--hint)` 并 `opacity:1`（5.62:1） | 正文 15.27:1、次级标签 7.98:1、标题 16.35:1；无白底白字/黑底黑字。「关于」页深色也正常。`detail-before/after-dark-settings.png`、`detail-before/after-dark-settings-about.png` |
| 3 | 单轮对话时间线只剩短横线 | `#timeline` 可见，1 个 `jump-mark`（22×18，`::before` 9×2） | `dist/app.js` `renderTimeline()`：`pairs.length<=1` 时 `hidden=true` 且清空 `innerHTML` | `hidden=true`、`marks=[]`；聊天气泡与输入卡不变。`detail-before/after-single-trace.png` |
| 4 | onboarding 禁用态只有 opacity | `disabled=true`，但仍是品牌蓝底白字，仅 `opacity:.45` | `dist/ui.css`：禁用态 `opacity:1`、`background:var(--soft)`、灰字（实测 5.33:1）、1px 描边、`cursor:not-allowed`；勾选后原蓝色主按钮样式不变 | 禁用态灰底灰字，明确不可点；勾选后 `disabled=false`、品牌蓝 + 阴影恢复。`detail-before/after-onboarding-disabled.png`、`detail-after-onboarding-enabled.png` |
| 5 | 移动端底栏不显示档位 | 390px 下 `.mono` 被隐藏；模型名 119.5px 完整，权限与模型控件间距 19px | `dist/ui.css`：390–640px 显示 `.mono`，档位 10.5px；模型控件 `max-width:calc(100vw - 260px)`（390 下 130px）、`gap:3px` | 390px：`Max` 宽 19.7px 可见，模型名 105.3/120px 省略，权限—模型间距 10.5px，模型—发送 6px，无文档横向溢出。375/360/320 仍隐藏档位以保留模型名。`detail-before/after-mobile-home-390.png`、`detail-after-mobile-home-360.png` |

### 取舍与观察

- 移动端档位：390px 显示 `Max` 的代价是模型名从「DeepSeek V4.1 Flash」截为「DeepSeek V4.1 …」；375px 若显示档位，模型名只能剩约 94px，360px 约 79px。因此把分界放在 390px：常见 390/393/414 宽机型可见档位，375/360/320 优先保留模型名。档位在选择器内仍始终可见。
- 设置页没有新增吸底操作条：仅压缩间距就让 1280×800 完整放下，避免 sticky 覆盖内容。当前只验证了 800 高；更矮视口（如 1280×720）仍可能需要滚动，未在本轮处理。
- 深色主题预览卡中的浅色缩略图是「浅色/跟随系统」预览，不是浅色残留；保持原样。

### 验证（本轮）

- `node --check dist/app.js` → 通过。
- `cd backend && python3 -m pytest -q tests/test_css_contract.py` → `15 passed`。
- 修复后截图 `page_errors` 为空；桌面/移动/深色设置页 `#settingsPage` 均无纵向滚动（`scrollHeight === clientHeight`）。
- 移动端 390/375/360/320 均无文档横向溢出；390px 档位显示，≤375px 档位隐藏。

### 本轮仍未验证

- 真机软键盘顶起后的输入卡与底栏、安全区；Safari/WKWebView 字体差异。
- 屏幕阅读器、键盘焦点顺序、200% 缩放、超长模型名/工作区名与长会话压力。
- 深色移动端设置页、深浅色运行时切换动画。

## 改动清单

- `backend/scripts/ui_screenshots.py`：真实关闭 onboarding（等待欢迎页 → 勾选协议 → 开始使用 → 跳过供应商 → 等待隐藏）；等待输入框与模型名就绪；设置页改为从侧栏进入（`#settings` 直接刷新会落在 app 就绪前）；模型选择器拖到最低/最高档并记录 CSS 变量；扩展计算样式、容器溢出、文档滚动测量；增加深色主题与 `measurements.dark` 一致 schema；汇总 console/WS。
- `dist/ui.css`：`#toolbarLeft { flex:0 0 auto }`（`63561b6`）与 `:root .composer-toolbar .model-control .model-name { overflow:hidden; text-overflow:ellipsis }`（`4f8cacc`），解决 ≤360px 左组溢出与硬切。
- 同轮并发提交带入并在最终截图中复验：`7df2484` 品牌蓝填充/档位标签/390 底栏；`4f8cacc` 全幅布局；`2ef58e3` 深色截图；`7806abe` 全幅后截图刷新。
- 2026-12-13 细节修复：`dist/ui.css` 追加设置页桌面紧凑间距、深色设置页输入框/占位符对比度、onboarding 禁用态、390–640px 档位显示；`dist/app.js` 单轮对话时隐藏时间线。截图与测量见上节「2026-12-13 01:00 细节修复复验」。

## 首轮验证（历史）

- `node --check dist/app.js` → 通过。
- `cd backend && python3 -m pytest -q tests/test_css_contract.py` → `15 passed`。
- `report.json`：`onboarding_dismissed=true`、`picker_extremes_ok=true`、`ws_connected=true`、`console_errors_empty=true`。

## 复现

```bash
cd backend
python3 -m budian_harness --data-dir /tmp/ui-review-data --mock --host 127.0.0.1 --port 8795 &
python3 scripts/ui_screenshots.py --base http://127.0.0.1:8795 --out ../docs/ui-review
```

## 仍未验证（首轮清单；对比度数值与深色设置页已在本轮补充）

- 真机手势（拖拽惯性、长按菜单）、软键盘弹出/收起与安全区。
- Safari/WKWebView、Windows WebView2 的字体与布局差异。
- 系统主题运行时切换、深浅色过渡动画。
- 长会话/长列表滚动性能与虚拟化、200% 缩放、超长模型名/工作区名。
- 屏幕阅读器、焦点顺序（对比度数值已在本轮补充：见 5.62:1 / 3.0:1 等）。
- 未签名安装包与桌面端首启体验。
