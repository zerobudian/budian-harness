# ZCode parity 截图/度量 harness

本目录提供可重复的真实浏览器验收工具：

- `zcode_parity_capture.py`：创建会话、发送慢流 prompt、在移动/桌面 × 浅/深色下采集对话、
  composer、状态区和模型菜单的截图 + 计算样式 + bbox + 溢出，并输出自动 parity checks。
- `slow_turn_mock.py`：仅供 harness 使用的临时 mock 服务。只有 prompt 包含
  `慢速界面测试` 时才产生固定的 reasoning → text → tool → text 流，其它 prompt 走原 mock。
- `baseline/`：2026-12-15 对 `ui-fix-qa2` 基线 `622c17d` 的度量证据（`metrics.json`，含四组
  case 与截图相对路径）。原 44 张 PNG 截图已于 2026-12-18 从仓库移除；需要复核时用下方的
  harness 命令重新生成。
- `border-check/`：2026-12-15 修复 composer border 判定后，对 integration `27f86a8` 的
  四组复跑证据（44 张 PNG + `metrics.json`）。
- `final-verify/`：2026-12-15 最终候选 integration `177d826`（含 composer border、模型触发器
  圆角和 zchrome 状态面板修复）的四组干净复跑证据（52 张 PNG + `metrics.json`）。
- 规则与判定口径：[`../zcode-parity.md`](../zcode-parity.md)
- 逐项基线差异和截图索引：[`baseline-report.md`](baseline-report.md)
- border 判定修复与复核数字：[`border-check-report.md`](border-check-report.md)
- 最终候选全量复核：[`final-qa-report.md`](final-qa-report.md)

## 依赖

- Python 3.12+
- `playwright` Python 包及 Chromium 浏览器
- 可运行的后端（建议使用本目录的慢流 mock，且使用一次性 `--data-dir`）

本机 Android/Ubuntu 环境已安装 Playwright Python，可直接运行；在标准开发机上先安装：

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
```

## 启动慢流 mock

必须从 `backend/` 目录启动并设置 `PYTHONPATH`，否则无法导入 `budian_harness`。不要对真实的
`backend/.runtime` 使用这个脚本。

```bash
cd backend
PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
  --data-dir /tmp/budian-ui-qa2 \
  --host 127.0.0.1 --port 8820 --mock

curl -s http://127.0.0.1:8820/api/health
```

## 运行采集

```bash
cd <worktree-root>
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8820 \
  --out docs/ui-qa/baseline

# 看真实浏览器窗口时
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8820 --out /tmp/zcode-parity --headed
```

输出目录会生成：

```text
<out>/
  metrics.json
  mobile-light/
    page-empty.png              # 空会话 + composer
    page-running.png            # 工具已出现、仍在流式
    page-completed.png          # 完成后视口
    conversation-completed.png  # 对话列元素截图
    composer-empty/running/completed.png
    status-running.png          # 仅运行态可打开的状态面板
    model-menu.png / model-menu-element.png
    final-viewport.png
  mobile-dark/
  desktop-light/
  desktop-dark/
```

`metrics.json` 的每个 case 包含：

- `sessionId`、`sessionTitle`、`viewport`、`theme`、`shots`、`notes`
- `empty` / `running` / `completed` / `statusRunning` / `status` / `modelMenu` 六个阶段的
  `elements`（bbox、computed 字号/颜色/边框/圆角/padding/gap/shadow），以及 `document` 溢出数据
- `composerBorder`：`#app .composer` 的 CSSOM 声明（`cssom`）、解析后的声明像素
  （`declaredPx`）和用于对照的 computed used value（`computedPx`）
- `checks`：`{name, actual, expected, ok}` 列表
- `zcodeTargets`：当前脚本使用的目标值

## 检查的语义

- 目标值来自 ZCode 提取源码，具体出处见 [`../zcode-parity.md`](../zcode-parity.md)。
- 脚本以 **退出码 0** 结束，即使有 parity 失败；标准输出会打印每个 case 的通过数和失败项。
  这是刻意设计：基线采样本应成功，视觉差异是产品问题，不是脚本崩溃。
- 23 项基线检查包含：4 组横溢出、composer 圆角/边框/内边距/间距/字号、发送键宽高、模型触发器
  高/圆角、用户气泡边框/右上角圆角/内边距、状态面板宽/圆角/padding、模型菜单宽/高/圆角。
  部分项只在元素可见时检查（如状态面板、模型菜单）。
- `composer border` 改读 CSSOM 中匹配当前视口的 `#app .composer` 边框声明，不再比较
  computed used value。Chromium 会把声明为 0.5px 的边框计算/绘制成 1px；旧口径会误报。
  旧 `baseline/` 证据保留当时的口径，新的采集结果以 `composerBorder` 为准。
- `notes` 中的失败表示取证手段失败（例如某个运行时元素在截图前关闭），不是通过。复跑时如果
  出现新的 `notes`，先排查网络、数据目录和慢流 mock。

## 取样细节与约束

- onboarding 用 localStorage `budian-onboarded=true` 跳过，主题用 `budian-theme` 设置，
  页面通过 `html[data-theme]` 生效。
- 每个 case 通过 `POST /api/sessions` 新建会话，标题带时间戳，避免旧消息污染截图。
- 390px 下侧栏可能收起；脚本先用普通点击，失败时通过 DOM click 触发同一事件委托路径。
- 运行态的状态入口在基线中是短暂的（流结束即隐藏），所以状态截图放在工具刚出现时采集；如果
  状态面板在截图前关闭，会记录失败 note，不伪造结果。
- 目前只覆盖一个固定的慢流 prompt、一个 list_dir 工具、一个推理段和一段代码正文。没有覆盖：
  多工具、权限审批、错误/撤销、长对话滚动、图片附件、markdown 表格、代码 diff、字号设置、
  真实触屏、Safari/WKWebView、DPR 2、动画中间帧、像素级截图对比。

## 修改目标/新增断言

1. 先确认 ZCode 源码依据，更新 `docs/zcode-parity.md` 的目标表和优先级。
2. 在 `zcode_parity_capture.py` 的 `TARGETS` 和 `evaluate_checks()` 中同步修改/新增检查；
   不要只改文档。
3. 在四组 viewport/theme 上复跑，提交新的 `metrics.json` 和截图；旧截图应由 `--out` 指向新目录
   或清理后重采，避免残留文件与 metrics 不一致。
4. 若修改了 `dist` 中的修复，同时更新 `backend/tests/test_css_contract.py` 中与新行为冲突的
   旧断言，再跑静态契约测试。

## 现有静态契约的重要冲突

`backend/tests/test_css_contract.py::test_zcode_conversation_and_composer_contract` 仍断言用户
气泡 `border-radius: ... 2px ...` 并使用宽松的发送键宽度范围。它记录了旧视觉，而不是本轮的目标。
本轮只交付 QA 清单/工具/证据，不在这里修改 dist；实现者修复用户气泡和发送键时应一并更新该测试。
详见 [`../zcode-parity.md`](../zcode-parity.md) 第 4 节。
