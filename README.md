# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、本地优先的 Agent 运行时。

当前版本：**1.3.2-1224**

- **模型效率** — 提示差量更新、压缩交接、按模型 384K 模式。
- **工具安全** — 真实执行、审批、中断与回放。
- **子代理团队** — 默认最多 8 个并行，支持派发、验收与工作树隔离。

快速开始 · 能力 · 更新日志 · 文档 · [English](README.en.md)

## 快速开始

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh
```

默认 router 模式，首次运行自动安装并打开 `http://127.0.0.1:8787`。

## 能力

- 对话：分段轨迹、模型/档位切换、用量、明暗主题、小蓝桌宠。
- 工具：文件、Shell、浏览器、网页搜索/抓取、MCP。
- 上下文与模型：75% 自动压缩、大输出外置、外部内容隔离；多供应商兼容、本机 Key、运行中切换。
- 自动化与安全：命令、子代理、定时任务、ACP、局域网共享、审批与更新校验。

## ACP 接入

内置标准 ACP（Agent Client Protocol）stdio 服务，兼容 dsh-go（已适配 DSH Go 2.0.0）等客户端；协议与启动方式见 [`backend/README.md`](backend/README.md)。

## 更新日志

### 1.3.2-1224

- 修复 95 个已知问题，优化用户体验。🎄❤️
- 重点加固审批、Shell、文件/凭据访问与桌面启动身份校验，完善 ACP、更新器与前端状态处理。
- 改进运行时投影、上下文压缩、缓存与日程/队列管理，补齐评测、E2E 脚本与回归测试。
- 本版本暂不提供 macOS arm64 安装包，本次发布 Linux、Windows 与 macOS x64 三端。

[查看历史更新日志](历史更新日志.md)

## 文档

- [后端参考](backend/README.md) · [更新站发布](docs/update-site.md)
- [优化与验收](docs/optimization-report.md) · [交付检查](docs/delivery-checklist.md) · [全仓审计](docs/repo-audit-100x.md) · [真实 E2E](docs/e2e-real.md) · [UI QA](docs/ui-qa/final-qa-report.md)

## 已知边界

- 自动更新仅支持带 `.git` 的源码运行；桌面端暂无预编译安装包。
- ACP 暂不支持音频输入与客户端 `mcpServers`；上下文压缩 token 数为估算。
- Linux ARM64 内置浏览器需系统 Chromium 或 Playwright Chromium；网页版小蓝桌宠不跨应用置顶，跨应用窗口由桌面端提供。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点。

## 许可证

[Apache 2.0 + NO CLAUDE License（ApacheNC-1.0）](LICENSE)：Apache 2.0 加第 10 条排除 Anthropic, PBC 及其关联方、代理与自动化系统；普通用户与开发者不受影响。这是修改过的非 OSI 许可；第三方组件许可见 [NOTICE](NOTICE)。
