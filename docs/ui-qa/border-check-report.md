# Composer border 判定修复与最新候选复核

- 日期：2026-12-15
- 分支：`ui-qa-border-check`
- 基点：最新 integration `27f86a8`（已包含 docs `9da3fd8` 与 QA `d65d0bb`）
- 范围：只改 QA harness、QA 单测、文档/证据；未改产品代码，未 push，未触碰 integration/main/8787。

## 1. 修复内容

`zcode_parity_capture.py` 的 `composer border` 不再使用
`getComputedStyle(#composer).borderTopWidth`（Chromium 会把声明 0.5px 的边框算成 1px），
改为：

- 在 `MEASURE_JS` 中遍历 `document.styleSheets` 的 CSSOM，只收匹配当前 viewport 的
  `@media` 规则，以及 selector 列表精确含 `#app .composer` 的规则；
- 收集 `border` / `border-top` / `border-width` / `border-top-width` 声明，按规则顺序、
  同一规则内优先长属性取最终声明；
- 每个 case 输出 `composerBorder = {source, declared, declaredPx, computedPx, cssom}`；
- `composer border` 检查只比较声明值 `0.5px`，computed 仅保留作对照。

测试覆盖：

- 在真实 baseline case 上把 computed 手工设为 `1px`，声明 `0.5px` 必须通过；
- 同一 case 声明 `1px` 必须失败；
- CSSOM 记录顺序/长属性优先级、空记录必须失败。

## 2. 测试

```bash
cd backend
python3 -m pytest -q \
  tests/test_ui_zcode_parity_contract.py \
  tests/test_ui_composer_picker_zcode.py \
  tests/test_css_contract.py
# 70 passed

python3 -m pytest -q tests/test_ui*.py
# 55 passed
```

## 3. 最新候选实跑（四组，8820 临时 mock）

环境：全新数据目录 `/tmp/budian-ui-qa-border-Wbkcll`，DPR1 Chromium，四组 viewport/theme。
证据：`docs/ui-qa/border-check/metrics.json` + 44 张 PNG。

- `composer border`：四组均 `ok=true`；`declared=0.5px solid var(--zd-input-border)`，
  `declaredPx=0.5`，`computedPx=1.0`，证明误报已消除。
- 通过数：mobile-light 20/23、mobile-dark 20/23、desktop-light 19/23、desktop-dark 19/23；
  旧口径下分别为 17/23、17/23、16/23、16/23。差异来自 composer border 误报消除，
  以及 integration 已合入用户气泡修复。
- 模型触发器圆角：**仍为 8px（目标 6px）**，四组「model trigger radius」失败；高度 28px 通过。
- 状态面板：**仍未修复**。移动宽 289.98/289.95px，桌面宽 295.78/295.89px（目标 320px）；
  圆角 15px（目标 12px）；移动 padding-y 8px 通过，桌面 padding-y 10px 失败（目标 8px）。
- 用户气泡：border 0px、右上角 12px，四组已通过。
- 无横向溢出四组通过；23 项检查数量不变。
- notes 为空；用户气泡/状态项按 harness 既有口径正常采集；mock 未触碰 8787。

## 4. 复现

```bash
cd backend
PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
  --host 127.0.0.1 --port 8820 \
  --data-dir "$(mktemp -d /tmp/budian-ui-qa-border-XXXXXX)" --mock

cd ..
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8820 --out docs/ui-qa/border-check
```

## 5. 结论

harness 的 composer border 误报已修复并有正反例单测；最新 integration 候选上四组均按声明
0.5px 通过。产品侧仍剩模型触发器圆角 8→6px、状态面板宽度/圆角/桌面 padding 的旧差距；
这些已在本轮实跑中记录，不属于 harness 本次修改。
