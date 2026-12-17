# UI 审计截图 · 2026-12-13 / 12-14

> 注：为减小仓库体积，本目录原收录的 69 张 WebP 截图已清理；下方审计结论、截图分组记录和复验方式保留。

本目录原收录 2026-12-13→14 视觉审计与对比度复核的截图（原图 69 张，PNG 转 WebP 压缩后 2.7 MB）。
截图文件名即场景，原分组如下。

## 对比度复核（2026-12-14 深夜）

复核脚本：全页逐元素计算 WCAG 对比度（`/tmp/ui-audit/contrast.py` 口径：正文 4.5、大字 3.0，
透明度 <0.6 的元素跳过，取最近不透明祖先背景）。

| 组合 | 结果 |
| --- | --- |
| 首页 / 对话页 × 浅色 / 深色 × 1512 / 390（8 组） | 全部 0 处不达标 |
| 模型选择器弹层 | 0 处 |
| 权限菜单 | 0 处 |
| 工作区菜单 | 0 处 |

本轮把最后两处旧橙色 `#d85f28`（3.76 / 4.18）换成 `--danger-text`：
浅色 5.22、深色 8.03。回归测试 `test_css_contract.py::test_danger_text_uses_accessible_token_everywhere`。

## 截图分组

| 分组 | 文件 |
| --- | --- |
| 首页 / 对话（1440、390、360） | `home2-*`、`d-home-*`、`d-chat-*`、`m-home-*`、`m-chat-*` |
| 抽屉（移动端） | `m-drawer-*` |
| 右栏四个标签（桌面 / 移动） | `ins-*`、`m-tab-*`、`d-tab-*` |
| 空态（任务 / 文件 / Agents / 整页） | `empty-*`、`empty2-*` |
| 工具卡与代码块 | `code-*`、`d-tools-*` |
| Agent 卡片窄屏 | `agent-320/360/390` |
| 设置页（浅 / 深） | `d-settings-*` |
| 表格与对齐 | `table-1440/390/320`、`align-grid`、`align-stats`、`align-chat-1440` |
| 平板 / 触控 | `tablet-768/1024/1280`、`pill-390`、`tabs-a11y` |
| 重放前/后（合批） | `replay-after`、`replay-live` |

## 复验方式

```bash
cd backend && PYTHONPATH=. python3 -m pytest tests/test_css_contract.py -q
# 8 组页面 + 3 个弹层对比度：见 /tmp/ui-audit/contrast.py 的 run(view, theme, width)
```

未收进本目录的项：冻结区四项（模型选择器盖输入区、引导版式、思考滑块、主题卡）等用户拍板后再改并补图。
