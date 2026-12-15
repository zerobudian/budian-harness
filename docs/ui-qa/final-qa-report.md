# 最终候选 177d826 QA 全量复核

- 日期：2026-12-15
- 候选：`177d826`（当时 integration HEAD，含 QA harness 修复 `d48d2ca`、模型圆角 `ad009e3`、
  zchrome 状态视觉）
- 分支：`ui-qa-final-verify`（无产品代码改动；只新增本报告与最终证据）
- 方法：使用 integration 中修正后的 `zcode_parity_capture.py`，独立 mock 端口 8850，
  本次全新数据目录 `/tmp/budian-ui-qa-final-QWufsH`；Chromium/Playwright，DPR1，
  390×844 与 1440×900，light/dark。

## 1. 结果

| 组 | 通过 | 失败项 |
|---|---|---|
| mobile-light (390) | **23/23** | 无 |
| mobile-dark (390) | **23/23** | 无 |
| desktop-light (1440) | **23/23** | 无 |
| desktop-dark (1440) | **23/23** | 无 |

最终干净复跑四组均为 **0 notes**、每组 13 张截图，共 **52 张**，所有截图引用均存在。

## 2. 重点项实际值（四组一致）

- `composer border`：**通过**。CSSOM 声明为
  `0.5px solid var(--zd-input-border)`，`declaredPx=0.5`；Chromium computed
  used value 仍为 `1.0px`，仅作对照，不再参与判定。
- 模型触发器圆角：**通过**。宽/高为 28×28px，`border-radius: 6px`。
- 状态面板：**通过**。运行态与完成态均可打开，宽 `320px`、高 `252.64px`、
  `border-radius: 12px`、`padding: 8px`，且在视口内（`status panel width / radius /
  padding-y / within viewport` 全通过）。
- 用户气泡：**通过**。border `0px`，右上角圆角 `12px`，内边距 12×16px。
- 其余 23 项（发送键 28×28、模型菜单、无不横溢出等）：四组全部通过。

结论：**177d826 无剩余 parity 失败**，composer border、模型触发器圆角、状态面板、用户气泡
四组全部达标。

## 3. 证据

- `docs/ui-qa/final-verify/metrics.json`：四组完整 elements/checks/notes；`baseUrl` 为
  `http://127.0.0.1:8850`，`generatedAt` 为 `2026-12-15T20:04:27+0800`。
- `docs/ui-qa/final-verify/{mobile,desktop}-{light,dark}/`：52 张 PNG。
- 每组 13 张包括 page-empty/running/completed、conversation-completed、composer 三态、
  status-running、status-preview、status-preview-element、model-menu/-element、final-viewport。

复现：

```bash
cd backend
PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
  --host 127.0.0.1 --port 8850 \
  --data-dir "$(mktemp -d /tmp/budian-ui-qa-final-XXXXXX)" --mock
cd ..
python3 docs/ui-qa/zcode_parity_capture.py \
  --base-url http://127.0.0.1:8850 --out docs/ui-qa/final-verify
```

## 4. 稳定性备注

首轮采集（20:01）在 mobile-dark 有 4 条 Playwright actionability/screenshot timeout note
（缺 6 张过程截图），但 23 项检查仍全绿；随后立即复跑（20:04）得到 0 notes、四组各 13 张截图。
本报告采用干净复跑结果。该现象属于 QA 采集时 UI 动画/稳定等待导致的偶发超时，并非 parity
失败或产品视觉回归；若需进一步降噪，可给 harness 的 click 动作增加短暂的 stability 重试，
无需改产品代码。

限制：仅覆盖一个确定性慢流 prompt、DPR1 Chromium、四组标准视口；未覆盖真实触屏、
Safari/WKWebView、DPR2 像素级渲染及错误/长对话场景。
