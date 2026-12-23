# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、本地优先的 Agent 运行时。

当前版本：**1.3.1-1223**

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

## 局域网 HTTPS

需要 HTTPS 时设 `BUDIAN_HTTPS=1`（CLI 用 `--https`）；首次启动生成内网 CA，访问设备需信任 `<data-dir>/tls/lan-ca.crt`。非公网可信证书；桌面端 sidecar 默认仍为 HTTP。

## 桌面端构建

Tauri 2 桌面端由 `.github/workflows/desktop-build.yml` 构建并校验 checksum，详见 [`docs/desktop.md`](docs/desktop.md)。在同一平台运行 `./desktop/build-sidecar.sh` 生成 sidecar（Python 3.12+、Node.js 22+ / npm、PyInstaller、内置固定版本 `agent-browser`），再执行 `cargo tauri build` 打包；macOS 需 Xcode CLT，Linux 需 webkit2gtk-4.1 等开发库。

## 更新日志

### 1.3.1-1223

- 优化了 token 效率。
- 缓解了防御性过强的问题。
- 修复了一些已知问题。
- 设置新增「快捷指令」：在输入框输入 `#` 弹出预设列表，支持中英文提示词与自定义增删、启用或关闭。
- 加了一些小彩蛋，预祝圣诞快乐。

### 1.3.0-1222

久等啦，今天的更新终于来啦 o(^▽^)o

1. 加固文件、图片、网页、仓库地图与外部内容传播边界，修复摘要、子代理状态、指令/经验持久化与版本缓存问题。
2. 优化了 token 效率，在部分场景下降低了 token 消耗，提升了 Agents 能力，缓解了过度思考的问题。
3. 修复了一些已知问题，优化了用户体验。

### 1.2.8-1221

- 修复了一些已知问题
- 优化了用户体验

### 1.2.7-1221

- 完成 340 个文件 / 114,156 行逐行审计，处理 201 项发现并修复 3 个源缺陷；修复安全审批、工具/运行时、存储更新、桌面与前端问题，补齐回归测试。
- 版本统一为 1.2.7-1221，四端构建同步更新。
- 自动检查更新改为每小时一次（版本保持 1.2.7-1221）。

### 1.2.5-1221

- 优化模型选择器、过程折叠与摘要、输入框、状态气泡、侧栏调宽和消息索引。
- 版本统一为 1.2.5-1221，四端构建同步更新。
- 下一次版本将是一次大更新，敬请期待。

### 1.2.3-1220

- 体验优化；新增一键置底与自动跟随。

### 1.2.2-1220

- 统一配色与交互；桌面窗口 1080×720 内嵌 Web UI；修复供应商与前端测试问题；许可证改为 ApacheNC-1.0。

## 文档

- [后端参考](backend/README.md) · [桌面构建](docs/desktop.md) · [更新站发布](docs/update-site.md)
- [优化与验收](docs/optimization-report.md) · [交付检查](docs/delivery-checklist.md) · [全仓审计](docs/repo-audit-100x.md) · [真实 E2E](docs/e2e-real.md) · [UI QA](docs/ui-qa/final-qa-report.md)

## 已知边界

- 自动更新仅支持带 `.git` 的源码运行；桌面端暂无预编译安装包。
- ACP 暂不支持音频输入与客户端 `mcpServers`；上下文压缩 token 数为估算。
- Linux ARM64 内置浏览器需系统 Chromium 或 Playwright Chromium；网页版小蓝桌宠不跨应用置顶，跨应用窗口由桌面端提供。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点。

## 许可证

[Apache 2.0 + NO CLAUDE License（ApacheNC-1.0）](LICENSE)：Apache 2.0 加第 10 条排除 Anthropic, PBC 及其关联方、代理与自动化系统；普通用户与开发者不受影响。这是修改过的非 OSI 许可；第三方组件许可见 [NOTICE](NOTICE)。
