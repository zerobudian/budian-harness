# 纯文本交接包 · 说明

本目录是 BuDian Harness 的**纯文本交接包**，用于在设备/agent 之间无图片、无二进制地传递需求与实现现状。

## 用途

- 给 codex / 其他 agent 直接阅读并开始改代码；
- 给新设备快速恢复上下文（配合 GitHub 仓库与资料包）；
- 给产品方核对口径。

## 文件

| 文件 | 说明 |
|---|---|
| `HANDOVER.md` | 全量交接正文：定位、需求、Ultra 规范、裁定、API 契约、UI 验收、源码现状与修复、未决问题、资料清单 |
| `README.md` | 本文件 |
| `manifest.txt` | 包内文件 sha256 清单，用于校验完整性 |

## 不含什么（重要）

- **不含任何图片**：16 页手写原稿、v10 截图均不在包内。
- 视觉验收以资料包 `prd/budian-prd-2026-12-05/original_prd/IMG_9795.jpeg`–`IMG_9810.jpeg` 为准；v10 截图为实现参考，冲突以原图为准。
- 不含源码：源码在 `/root/workspace/budian-harness`（`main` @ `bee0c7f`）。

## 来源与权威

1. 用户 2026-12-05 对话裁定（Ultra 三条、彩蛋三行、8–11 主标语、小蓝不改造）
2. 2026-11-27 `PRD.md`（282 行）
3. 16 页手写原稿（`IMG_9795`–`IMG_9810`）
4. v10 交接包（backend-handoff / harness-todo / 前端视觉回归清单 / 启动动效约定）
5. 源码审计 `audit/10–14`（2 P0 / 13 P1 / 22 P2；Ultra dist 3.6% / backend 21.9%）

## 校验

```sh
cd handover && sha256sum -c manifest.txt
```

或逐个核对：

```sh
sha256sum HANDOVER.md README.md
```

## 更新方式

- 口径变化先改 `prd/organized/16-PRD勘误与执行口径.md`，再同步本包 `HANDOVER.md` 第 4 节。
- 源码修复进度变化时，更新本包第 7 节与 `audit/12`、`audit/14`，然后重算 `manifest.txt`。
- 重新生成 manifest：

```sh
cd handover && sha256sum HANDOVER.md README.md > manifest.txt
```
