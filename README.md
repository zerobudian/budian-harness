# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、把 Agent 与底层一起优化到极致的本地运行时。

当前界面版本：**1.0.8-1217**

- **模型效率** — 提示差量更新、压缩交接、按模型 384K 模式。
- **工具安全** — 真实执行、可审批、可中断、可回放。
- **子代理团队** — 默认最多 8 个并行。

快速开始 · 能力 · 性能 · 更新日志 · 文档 · 已知边界 · [English](README.en.md)

## 快速开始

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh          # 默认离线 mock，首次运行会创建 venv 并安装
# 需要真实模型时：
./start.sh real     # router 模式，在网页引导里配置供应商和 Key
```

一个脚本完成首次环境安装、准备内置浏览器 CLI、启动后端并自动打开浏览器（默认 `http://127.0.0.1:8787`）。`mock` 显式离线，即使本机已存 Key 也不会切到真实 API；`real` 使用页面里配置的供应商。`BUDIAN_DATA_DIR`（默认 `backend/.runtime`）、`BUDIAN_HOST` / `BUDIAN_PORT`（默认 `127.0.0.1:8787`）可覆盖数据目录和监听地址。

## 能力

- 对话界面：分段轨迹、模型/档位切换、用量详情、明暗主题、小蓝桌宠
- 工具：文件读写与精确替换、`grep` / `glob`、Shell、图片、网页搜索抓取、内置浏览器、MCP
- 上下文：85% 自动压缩交接、大输出外置、外部内容隔离
- 模型：供应商预设、OpenAI/Anthropic 兼容端点、Key 仅存本机、运行中切换
- 自动化：快捷命令、子代理团队、定时任务、交付文件卡片
- 扩展：标准 ACP stdio 服务，支持 dsh-go 等兼容客户端
- 更新：检查/手动更新、24 小时节流、更新/跳过、sha256 校验、失败回滚
- 技术栈：FastAPI + 零构建静态前端

## ACP 接入

内置标准 ACP（Agent Client Protocol）stdio 服务器，支持 dsh-go 及其他兼容客户端作为自定义 Agent 接入（已适配 DSH Go 2.0.0）。

```sh
# 首次使用先执行 ./start.sh 创建 venv
./backend/.venv/bin/budian-harness --acp --data-dir backend/.runtime
# 离线 mock：
./backend/.venv/bin/budian-harness --acp --mock --data-dir backend/.runtime
```

接入方式取决于客户端。以 dsh-go 为例，在「自定义 Agent → 添加 Agent」中填入上述命令即可（建议使用绝对路径）。

支持模型与推理强度选择、会话管理、流式输出、审批/提问及文本/图片输入。协议细节见 [`backend/README.md`](backend/README.md)。

## 性能

| 指标 | 优化前 | 现在 | 倍率 |
| --- | --- | --- | --- |
| 建会话 | 115 ms | 4.3 ms | 27× |
| 事件写入 | 47 ms | 1.4 ms | 32× |
| 1000 事件上下文重建 | 124 ms | 7.3 ms | 17× |
| 工具 schema 渲染 | 2.1 ms | 0.003 ms | ~700× |
| 技能目录每步 | 109 ms | ~10 ms | 10× |
| 首屏传输 | 642 KB | 170 KB | 3.8× |
| 混合轮次（3 只读+1 敏感） | 6.25 s | 2.03 s | 3.1× |
| 全量测试 | 16:14 | 4:32 | 3.6× |

数据来源：[`docs/optimization-report.md`](docs/optimization-report.md)；验收记录见 [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md)。

## 更新日志

### 1.0.8-1217

- 网页端支持“小蓝桌宠”：设置页同一个开关启用后，在布甸页面内显示可拖动的小蓝并记住位置；桌面端继续使用原生桌宠，两端说明文案统一。
- 桌宠页脚本改为同源外部文件加载，仅桌宠页允许同源 iframe 嵌入，兼容现有安全策略。
- 系统提示注入当前本地版本号（如 `Budian Harness version: 1.0.8-1217`），不读取远端最新版本。
- 新增 `check_harness_update` 只读工具：模型可直接从 CF 更新站获取最新版本与更新日志，并抓取 GitHub 最新 README，再与当前本地版本比较；不安装、不改更新状态，两个来源单独失败时仍返回其余可用内容。

### 1.0.6-1217

- 内置浏览器自动复用系统 Chrome/Chromium，缺失时使用 Playwright 缓存或自动安装；首次运行自动准备 `agent-browser` CLI。
- 清理 69 张历史 UI 审计 WebP 截图（约 3.1 MB）。

### 1.0.5-1217

- 三层记忆独立注入；系统提示与注入提醒统一为英文。
- 压缩摘要由模型重写并在对话流显示内联状态；反馈界面重做。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端参考：环境变量、工具表、API/事件 |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | 交付检查表：每条要求 → 代码 / 测试 / 文档 |
| [`docs/optimization-report.md`](docs/optimization-report.md) | 优化前后对比与口径 |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | 全仓审计：机会、证据与风险 |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 真实模型 + 真实 MCP 的功能矩阵 |
| [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md) | 最终视觉/交互 QA 与截图 |
| [`docs/update-site.md`](docs/update-site.md) | 更新站点、清单 sha256 校验与发布流程 |

## 已知边界

- 自动更新目前仅支持带 `.git` 的源码运行方式，暂不支持桌面安装包更新。
- 桌面端暂不提供预编译安装包，当前通过 `./start.sh` 启动 Web UI 使用。
- ACP 暂不支持音频输入及客户端传入的 `mcpServers`。
- 上下文压缩的 token 数为估算值；原始事件不会删除。
- 远程设备控制能力尚未开放。
- Linux ARM64 没有官方 Chrome for Testing：内置浏览器需要系统 Chromium 或本机 Playwright 缓存的 Chromium。
- 网页版小蓝桌宠是页面内浮层，可拖动；不提供跨应用置顶或桌面级透明窗口，这些由桌面端提供。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)。第三方组件（agent-browser、Inter 字体）的许可见 [NOTICE](NOTICE)。
