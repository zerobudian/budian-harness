# budian harness

[中文](README.md) | [English](README.en.md)

<div align="center">
  <img src="dist/assets/xiaolan.svg" width="110" alt="budian mascot" />
</div>
<p align="center">
  <strong>本地优先的 AI 编程代理运行时</strong><br/>
  FastAPI 后端 + 零依赖静态 Web UI，把 DeepSeek 官方 API、OpenCode Go 网关与自定义供应商<br/>
  统一进一个可审批、可回放、崩溃不丢工作的工作台。
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/tests-739%20passed%20(2026--12--13)-2ea44f" alt="tests 739 passed on 2026-12-13"/>
</p>

## 快速开始

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness/backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 离线体验，无需任何 Key
.venv/bin/budian-harness --mock --data-dir .runtime
```

打开 **`http://127.0.0.1:8787`** 即可使用。

<details>
<summary>接真实模型（三种模式）</summary>

```sh
# DeepSeek 官方
BUDIAN_PROVIDER=deepseek BUDIAN_DEEPSEEK_API_KEY='sk-...' \
.venv/bin/budian-harness --data-dir .runtime

# OpenCode Go（用你自己的 Key）
BUDIAN_PROVIDER=opencode-go BUDIAN_OPENCODE_API_KEY='oc_sk_...' \
.venv/bin/budian-harness --data-dir .runtime

# router：在设置页里管理供应商与模型
BUDIAN_PROVIDER=router .venv/bin/budian-harness --data-dir .runtime
```

密钥只从环境变量或设置页进入（macOS 存 Keychain，其余平台 0600 文件），不落仓库、不进日志。
</details>

## 它能做什么

- **多供应商路由** — `mock` / `deepseek` / `opencode-go` / `router` 四种模式，设置页管理供应商与模型（每家 ≤5 模型，模型级协议/上下文/图片/思考档位）。
- **代理工具集** — 读写文件带 diff、前台/后台 Shell、图片理解、网页搜索/抓取、内置浏览器（[`agent-browser`](third_party/agent-browser) 源码入仓，Apache-2.0）、MCP 客户端（`mcp_list` / `mcp_call`）、计划与目标状态机、向用户提问、历史检索。
- **审批与审计** — 敏感操作先审批（`allow` / `allow_always` / `deny`）；可证明只读的命令走规则短路，疑难交给无工具的 AI 审计员，失败回落人工。
- **子代理团队** — 默认最多 8 个并发，`read-only` / `full` 权限；主代理每轮看到名册，完成时收到摘要和事件 ID，不改系统提示。
- **确定性上下文压缩** — 85% 阈值；用户/模型消息原文永久保留，旧工具结果带 `[trace:]` 可回读；CJK 加权估算不低估中文。压缩摘要直接成为新上下文。
- **提示分层** — 系统提示冻结，技能/MCP/指令变化只在尾部发差量；压缩或中途换模型才重建并合并。
- **节约模式** — 按模型把上下文上限压到 384K，关闭即恢复原值；原本低于 384K 的模型保持原值。
- **大输出与外部内容** — >32,768 字符的工具输出落文件，模型只看头尾；浏览器/搜索/MCP 输出统一包 `[不可信外部内容]` 信封。
- **可中断的后台任务** — 运行中的前台命令可由用户一键「移至后台」，回执给出任务 ID。
- **安全模型** — 默认只绑 `127.0.0.1`；Host 白名单防 DNS 重绑定、跨源一律 403、全响应 CSP/nosniff/X-Frame-Options、WS 校验 Origin、可选 Bearer 登录。
- **中英双语 UI** — 一键切换，静态与运行时文案全过词典。

## 测试

```sh
cd backend && sh scripts/test.sh              # pytest 全量 + 浏览器 E2E 六套件
SKIP_E2E=1 sh scripts/test.sh                 # 只跑无浏览器部分
```

无浏览器全量回归 **739 passed / 3 分 06 秒**（2026-12-13 实测），覆盖事件回放、SSE 契约、审批三态与规则短路、队列 CAS、压缩质量、提示冻结、工具输出外置、混合轮次并行、gzip 与流式透传、安全边界、红队 R2B 回归、子代理并发与前端无浏览器契约。

## 性能（本机实测，aarch64 手机 proot）

| 指标 | 优化前 | 现在 |
| --- | --- | --- |
| 建会话 | 115 ms | 4.3 ms |
| 事件写入 | 47 ms | 1.4 ms |
| 1000 事件上下文重建 | 124 ms | 7.3 ms |
| 技能目录每步 | 109 ms | ~10 ms |
| 首屏传输 | 642 KB | 170 KB |

端到端 **87% 的时间在模型与网络**（真实矩阵 240.6 s 中 209.8 s），本地全部归零也只有 1.147×，
所以项目不承诺 100×。完整前后对比与复验命令见 [`docs/optimization-report.md`](docs/optimization-report.md)。

## 桌面客户端（Tauri 2）

仓库内置 `src-tauri/` 桌面客户端脚手架：单一主窗口加载 `http://127.0.0.1:8787`，后端需先启动（暂无 sidecar 自动拉起）。
构建走 GitHub Actions 三平台 matrix 或桌面机 `cargo tauri build`，安装包不由本仓库开发环境产出。
验收清单与两条构建路径见 [`docs/desktop.md`](docs/desktop.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端全量参考：环境变量、工具表、API/事件清单、已知边界 |
| [`docs/opencode-go-contract.md`](docs/opencode-go-contract.md) | OpenCode Go API 契约与预设模型口径 |
| [`backend/docs/frontend-integration.md`](backend/docs/frontend-integration.md) | 前端接入契约（REST/WS/事件） |
| [`backend/docs/prd-coverage.md`](backend/docs/prd-coverage.md) | PRD 逐页覆盖与缺口 |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | 交付检查表：每条要求 → 代码 / 测试 / 文档 |
| [`docs/optimization-report.md`](docs/optimization-report.md) | 优化数据总账（优化前 / 后 / 倍率 / 口径） |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | 全仓审计：23 条机会、证据强度与风险 |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 真实模型 + 真实 MCP 的 14 项功能矩阵 |
| [`docs/highlights.md`](docs/highlights.md) | 可对外引用的实测数字与诚实边界 |
| [`docs/harness-todo.md`](docs/harness-todo.md) / [`docs/prompt-design.md`](docs/prompt-design.md) | 实现笔记 / 系统提示设计 |

## 当前状态与已知边界（如实）

- 桌面客户端 Tauri 2.x 脚手架已入库（[docs/desktop.md](docs/desktop.md)），但开发环境无 Rust 工具链，**未在本机编译验证**；构建与验收走 CI / 真桌面机。当前日常使用的交付物仍是响应式 Web UI。
- 远程设备控制为 `501` 占位（「此功能开发中」），不返回伪造数据。
- 压缩 token 数是 CJK 加权的确定性估算，不是分词器精确值；原始事件永不删除、可回读。
- 流式思考（CoT）不推送不落库，仅保留 reasoning token 计数，是否开放展示待产品确认。
- `@` 引用（文件 / 技能）已接进 runtime 提示构建。
- 浏览器 E2E 六套件在无 Chromium 环境自动 SKIP；视觉验收由人工实机完成。
- 仓库根目录尚未附 `LICENSE` 文件（`third_party/agent-browser` 自带 Apache-2.0 许可证）。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。
