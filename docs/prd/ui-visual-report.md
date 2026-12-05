# 33 · UI 视觉整改（第一轮：字号 / 间距 / 圆角 / 阴影）

> 时间：2026-12-05 17:20–17:40 · 分支 `deliver/integration` · 提交 `e12c631`（后续设置页收紧见下一提交）
> 触发：用户反馈「UI 看着还是很廉价，有些字体太大、空格太大、怪怪的」。
> 方法：先量取 computed style（`audit/evidence/ui-audit/measure-*.json`）找证据，再按设计 token 收敛；改完用三套 E2E 回归并截图对比。

## 1. 实测证据（改前）

| 元素 | 改前实测 | 问题 |
|---|---|---|
| 首页主标题 `#greeting` | **46px**（`clamp(30px,3.45vw,46px)`），letter-spacing -0.035em | 过大，廉价感主要来源 |
| 输入框 `#prompt` | **18px** | 比正文大 4px，与"工具型产品"不符 |
| 品牌 `.brand` | **19px**，letter-spacing -0.055em，weight 760 | 过重、过挤 |
| 新建对话 | 15px / 高 47px / 圆角 13px | 与列表字号脱节 |
| 会话行 | 14px / 高 34px | 偏大、偏松 |
| 区块标签 `.nav-label` | 13px | 与正文同大，层级不清 |
| 顶栏 `.topbar` | 高 60px / padding 0 20px | 偏高 |
| 首页输入条 `.composer` | 圆角 **27px** / padding 18px | 过圆过胖 |
| 上下文 chip | 高 40px / 15px | 偏大 |
| 全局字号 | 13/14/15/17/18/19/46 混用 | 无阶梯 |
| 内边距 | 17/19/20/22px 随机 | 无 4/8/12/16 节奏 |
| 圆角 | 8/9/11/13/21/27px 混用 | 无统一 |
| 阴影 | 0 4px 18px、0 13px 27px 等 | 偏重 |

## 2. 改后（computed 实测）

| 元素 | 改后 |
|---|---|
| `#greeting` | **30px** / 行高 1.25 / weight 650 / letter-spacing -0.02em |
| `#prompt` | **15px** |
| `.brand` | **14px** / weight 600 / letter-spacing -0.01em；logo 29→24px |
| 新建对话 | **13px / 高 34px / 圆角 8px** |
| 会话行 | **13px / 高 28px** |
| `.nav-label` | **11px** |
| 顶栏 | **高 52px / padding 0 16px** |
| 首页输入条 | **圆角 16px / padding 12px** |
| 上下文 chip | 高 32px / 13px / 圆角 16px |
| 设置页 h1 | 32 → **24px**；正文/字段 15 → 13px；行高 44 → 36px |
| 模型选择器 | 模型名 18 → **15px**；区块标签 15 → 12px；档位输出 17 → 14px |

新增设计 token（`dist/ui.css :root`）：`--fs-11/12/13/14/15`、`--sp-1..6`（4/8/12/16/20/24）、`--radius-sm/md/lg`（8/10/14）、`--shadow-soft`。
同时修掉一处残留大写档位标签（聊天态输入条显示 `MAX` → `Max`，`dist/model-picker.js`）。

## 3. 回归证据

| 套件 | 结果 |
|---|---|
| `backend/scripts/e2e-ui.mjs` | **78/78 断言 + 4/4 预检，exit 0**，console/pageerror 0 |
| `backend/scripts/e2e-extra.mjs` | **8/8，exit 0** |
| `backend/scripts/e2e-interactions.mjs` | **18/18，exit 0** |
| 移动端 390×844 | `overflowX=false`，无横向溢出 |

截图：`audit/evidence/ui-polish/before/`（改前）与 `audit/evidence/ui-polish/after/`（改后），含桌面首页/对话/选择器/设置与移动端首页。

## 4. 还没做/待复核

- 深色主题只做了 token 级继承，未逐屏截图复核。
- 设置页主题预览卡仍偏大（属于预览示意，未改）。
- 选择器滑杆渐变（蓝→紫）是否够"高级"仍可再调；Ultra 动效已单独更快更亮。
- 启动页/引导页未在本轮截图复核。

## 5. 第二轮（按用户指出的两处 + 原稿 P16/P04 对齐）

| 项 | 改前 | 改后 |
|---|---|---|
| 「前往供应商获取 API Key」链接 | 浏览器默认蓝色下划线，廉价 | 12px 描边小 chip，hover 才变强调色（`provider-key-actions a`） |
| 主对话子代理启动行 | 圆角卡片：图标 + 名字 + 描述 + 状态，缺少原稿元素 | 按 P16：`[主代理同款标识] 子智能体 + 名字` 单行，右侧状态/时长；多个子代理纵向并列 |
| 右栏子代理列表 | 运行中/已完成混排 | 按 P04/§7：只列运行中；已结束的不在列表，但主对话启动行保留并可点开详情 |
| 设置页「共消耗 Tokens」 | 文字与说明重叠 | grid 布局：标题+数值一行、说明占满下一行 |
| 设置页 Agents/关于 | 已截图复核，无需改 | — |

证据：`audit/evidence/ui-polish/after-extra/chat-tools.png`、`settings-model.png`；E2E 新增断言「主对话出现子智能体启动行」「已结束子代理不在右栏列表」，交互 E2E 19/19、主 E2E 78/78、补充 8/8 全部 exit 0。
