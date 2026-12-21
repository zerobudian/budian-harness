# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、把 Agent 与底层一起优化到极致的本地运行时。

当前界面版本：**1.2.7-1221**

- **模型效率** — 提示差量更新、压缩交接、按模型 384K 模式。
- **工具安全** — 真实执行、可审批、可中断、可回放。
- **子代理团队** — 默认最多 8 个并行，支持五要素派发、监工/验收与工作树隔离。

快速开始 · 能力 · 性能 · 更新日志 · 文档 · 已知边界 · [English](README.en.md)

## 快速开始

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh          # 默认 router 模式，首次运行会创建 venv 并安装
# 需要离线 mock 时：
./start.sh mock     # 显式离线，不需要 API Key
# 需要局域网 HTTPS 时：
BUDIAN_HTTPS=1 ./start.sh
```

一个脚本完成首次环境安装、准备内置浏览器 CLI、启动后端并自动打开浏览器（默认 `http://127.0.0.1:8787`）。默认使用页面里配置的供应商（router 模式，首次请按引导配置供应商和 Key）；`real` 与默认相同，仍可显式指定；`mock` 显式离线，即使本机已存 Key 也不会切到真实 API。`BUDIAN_DATA_DIR`（默认 `backend/.runtime`）、`BUDIAN_HOST`、`BUDIAN_PORT` 可覆盖数据目录和监听地址；`BUDIAN_HTTPS=1` 启用内网 CA 的 HTTPS（服务器仍监听同一端口，协议整体切换为 HTTPS）；`start.sh` 默认监听 `0.0.0.0`，直接运行 CLI 与桌面端 App 启动的 sidecar 默认只监听 `127.0.0.1`（桌面端仅显式设置 `BUDIAN_HOST` 才开放局域网，且仍需应用内开启局域网共享并配对）。

## 能力

- 对话：分段轨迹、模型/档位切换、用量统计、明暗主题、小蓝桌宠。
- 工具：文件读写与替换、`grep` / `glob`、Shell、图片、网页搜索/抓取、内置浏览器、MCP。
- 上下文与模型：85% 自动压缩交接、大输出外置、外部内容隔离；供应商预设、OpenAI/Anthropic 兼容端点、本机 Key、运行中切换。
- 自动化与安全：快捷命令、子代理团队、定时任务、ACP、局域网共享、审批与更新校验；FastAPI + 零构建前端。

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

## 局域网 HTTPS（内网 CA）

需要 HTTPS 时在 `start.sh` 或直接 CLI 加 `--https`（脚本对应 `BUDIAN_HTTPS=1`），依赖本机 `openssl`。首次启动生成仅供本 Harness 使用的 CA 和服务器证书，保存在数据目录 `tls/`（默认 `backend/.runtime/tls/`）；访问设备需安装并信任 `lan-ca.crt`。CA 会复用，服务器证书每次启动重签；删除或更换 CA 后需重新信任。这只是局域网内网 CA，不是公网可信证书；桌面端自带 sidecar 默认仍走 HTTP。

## 桌面客户端与 sidecar 构建

Tauri 2 桌面端由 `.github/workflows/desktop-build.yml` 在 macOS arm64 / Intel、Windows、Linux 四端构建并校验 checksum，细节见 [`docs/desktop.md`](docs/desktop.md)。

```sh
./desktop/build-sidecar.sh   # 生成 onedir sidecar，打入 dist/ 与固定版本 agent-browser
cargo tauri build            # 在目标平台打包桌面端
```

要求：Python 3.12+（`PYTHON` 可覆盖）、Node.js 22+ / npm、PyInstaller、Rust stable、Tauri 2 CLI；macOS 需 Xcode CLT（`install_name_tool` / `codesign`），Linux 需 webkit2gtk-4.1 / xdo / ssl / appindicator / rsvg 开发库与 `objdump`。各平台分别构建；缺 sidecar 或 `dist/` 会导致无后端或首页 404。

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

### 1.2.7-1221

- 完成 340 个文件、114,156 行代码的逐行审计，处理 201 项发现，并额外修复 3 个源缺陷（完成运行取消幂等、调度整数校验、标准 Git LFS 配置兼容）。
- 集中修复安全审批、工具边界、流式协议、运行时清理、存储更新、桌面 CSP 与前端问题，补齐回归测试。
- 版本统一为 1.2.7-1221，四端构建同步更新。

### 1.2.5-1221

- 模型选择器只显示已配置可用 Key 且启用的供应商，不再固定截断 5 行。
- 运行结束后自动折叠过程，仅保留消息、摘要与最终回答；摘要展示耗时、思考时间与工具统计。
- 桌面启动页欢迎语轮换；修复长消息发送后输入框高度不恢复。
- 状态气泡显示实时内容并每秒刷新；侧栏可拖动调宽与收起；消息索引改为胶囊声纹轨道。
- 版本统一为 1.2.5-1221，四端构建同步更新。
- 下一次版本将是一次大更新，敬请期待。

### 1.2.3-1220

- 体验优化与已知问题修复；新增一键置底与自动跟随。

### 1.2.2-1220

- 统一浮层、弹窗与检查器配色；桌面窗口调整为 1080×720，启动页就绪后内嵌进入 Web UI。
- 修复重复供应商遮蔽带 Key 供应商导致的运行失败；补齐桌面 Tauri 命令 ACL、文件夹选择与拖拽添加。
- 修复 Node 沙箱前端契约测试；许可证改为 Apache 2.0 + NO CLAUDE（ApacheNC-1.0）。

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
- Linux ARM64 没有官方 Chrome for Testing：内置浏览器需要系统 Chromium 或本机 Playwright 缓存的 Chromium。
- 网页版小蓝桌宠是页面内浮层，可拖动；不提供跨应用置顶或桌面级透明窗口，这些由桌面端提供。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。

## 许可证

本项目采用 [Apache 2.0 + NO CLAUDE License（ApacheNC-1.0）](LICENSE)：完整 Apache License 2.0 条款（含专利授权）加上第 10 条「排除 Anthropic」——除 Anthropic, PBC 及其关联方、代理与由其运营的自动化系统外，任何人可照常使用、修改和分发；普通用户与开发者不受影响。这是修改过的许可，不是 Apache License 2.0，也非 OSI 认可的开源许可。第三方组件（agent-browser、Inter 字体）仍按其各自许可，见 [NOTICE](NOTICE)。
