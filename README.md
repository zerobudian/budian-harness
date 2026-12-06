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
  <img src="https://img.shields.io/badge/tests-527%20passed%20(2026--12--06)-2ea44f" alt="tests 527 passed on 2026-12-06"/>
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
- **代理工具集** — 读写文件带 diff、前台/后台 Shell、图片理解、网页搜索/抓取、计划与目标状态机、向用户提问、历史检索；敏感操作先审批（`allow` / `allow_always` / `deny`）。
- **子代理团队** — 最多 8 个并发，`read-only` / `full` 权限，完成后自动回报主代理。
- **确定性上下文压缩** — 80% 阈值；用户/模型消息原文永久保留，旧工具结果带 `[trace:]` 可回读；CJK 加权估算不低估中文。
- **安全模型** — 默认只绑 `127.0.0.1`；Host 白名单防 DNS 重绑定、跨源一律 403、全响应 CSP/nosniff/X-Frame-Options、WS 校验 Origin、可选 Bearer 登录。
- **中英双语 UI** — 一键切换，静态与运行时文案全过词典。

## 测试

```sh
cd backend && sh scripts/test.sh              # pytest 全量 + 浏览器 E2E 六套件
SKIP_E2E=1 sh scripts/test.sh                 # 只跑无浏览器部分
```

无浏览器全量回归 **527 passed**（2026-12-06 实测，代码演进后以实际输出为准），覆盖事件回放、SSE 契约、审批三态、队列 CAS、压缩质量、安全边界、红队 R2B 回归、子代理并发与前端无浏览器契约。

## 桌面客户端（Tauri 2）

桌面客户端方案内置后端与 UI sidecar，启动时使用独立随机本机端口，无需手动启动 8787；**仍在开发中**，UI 设置持久化、安全竞态及安装包验证尚未完成。
构建走 GitHub Actions 三平台 matrix 或桌面机 `cargo tauri build`，安装包不由本仓库开发环境产出。
验收清单与两条构建路径见 [`docs/desktop.md`](docs/desktop.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端全量参考：环境变量、工具表、API/事件清单、已知边界 |
| [`docs/opencode-go-contract.md`](docs/opencode-go-contract.md) | OpenCode Go API 契约与预设模型口径 |
| [`backend/docs/frontend-integration.md`](backend/docs/frontend-integration.md) | 前端接入契约（REST/WS/事件） |
| [`backend/docs/prd-coverage.md`](backend/docs/prd-coverage.md) | PRD 逐页覆盖与缺口 |
| [`docs/harness-todo.md`](docs/harness-todo.md) / [`docs/prompt-design.md`](docs/prompt-design.md) | 实现笔记 / 系统提示设计 |

## 当前状态与已知边界（如实）

- 桌面客户端 Tauri 2.x 脚手架已入库（[docs/desktop.md](docs/desktop.md)），但开发环境无 Rust 工具链，**未在本机编译验证**；构建与验收走 CI / 真桌面机。当前日常使用的交付物仍是响应式 Web UI。
- 远程设备控制为 `501` 占位（「此功能开发中」），不返回伪造数据。
- 压缩 token 数是 CJK 加权的确定性估算，不是分词器精确值；原始事件永不删除、可回读。
- 流式思考（CoT）不推送不落库，仅保留 reasoning token 计数，是否开放展示待产品确认。
- `@` 引用解析器已实现并测试，尚未接进 runtime 提示构建。
- 浏览器 E2E 六套件在无 Chromium 环境自动 SKIP；视觉验收由人工实机完成。
- 仓库尚未附 `LICENSE` 文件。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。
