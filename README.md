# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness" />
</p>
<p align="center">
  <strong>本地优先的 AI 编程代理运行时</strong><br/>
  会读写文件、跑命令、开浏览器、连 MCP，每一步都可审批、可回放、可中断。
</p>
<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#能力">能力</a> ·
  <a href="#性能">性能</a> ·
  <a href="#开发与测试">开发与测试</a> ·
  <a href="#文档">文档</a> ·
  <a href="#已知边界">已知边界</a>
</p>
<p align="center">
  简体中文 | <a href="README.en.md">English</a>
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white" alt="Python 3.12+"/>
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/tests-739%20passed%20(2026--12--13)-2ea44f" alt="tests 739 passed on 2026-12-13"/>
</p>

不是又一个聊天框。模型说要改哪个文件、跑哪条命令、打开哪个页面，都由这个运行时真正执行，再把结果喂回模型——而你随时可以拦下、批准或拒绝。

## 快速开始

需要 Python 3.12+，三条命令离线跑起来，不需要任何 Key：

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness/backend
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/budian-harness --mock --data-dir .runtime
```

打开 **`http://127.0.0.1:8787`** 即可使用。

<details>
<summary>接真实模型（DeepSeek / OpenCode Go / router）</summary>

```sh
# DeepSeek 官方
BUDIAN_PROVIDER=deepseek BUDIAN_DEEPSEEK_API_KEY='sk-...' \
.venv/bin/budian-harness --data-dir .runtime

# OpenCode Go（用你自己的 Key）
BUDIAN_PROVIDER=opencode-go BUDIAN_OPENCODE_API_KEY='oc_sk_...' \
.venv/bin/budian-harness --data-dir .runtime

# router：在设置页里管理多家供应商与模型
BUDIAN_PROVIDER=router .venv/bin/budian-harness --data-dir .runtime
```

密钥只从环境变量或设置页进入（macOS Keychain / 其余平台 0600 文件），不落仓库、不进日志。
</details>

## 能力

- **工具** — 文件读写与 diff、Shell（前台/后台/中断）、图片理解、网页搜索与抓取、内置浏览器（[`agent-browser`](third_party/agent-browser) 源码入仓，Apache-2.0）、MCP 客户端。
- **控制** — 三态审批（`allow` / `allow_always` / `deny`）、只读命令规则短路、疑难交 AI 审计员并回落人工；运行中的命令可一键「移至后台」。
- **上下文** — 85% 自动压缩、系统提示冻结只发差量、大输出外置、第三方内容加不可信信封；原始消息永不删除、可回读。
- **模型** — `mock` / `deepseek` / `opencode-go` / `router` 四种模式；中途换模型会重建上下文并明确标注；节约模式按模型把上限压到 384K。
- **团队** — 子代理最多 8 个并发，Read-only / Full 权限；主代理每轮看到名册，完成时收到摘要与事件 ID。
- **安全默认** — 只绑 `127.0.0.1`、Host 白名单防 DNS 重绑定、跨源 403、CSP/nosniff、WS 校验 Origin、可选 Bearer 登录。

## 性能

本机实测（aarch64 手机 proot）：

| 指标 | 优化前 | 现在 |
| --- | --- | --- |
| 建会话 | 115 ms | 4.3 ms |
| 事件写入 | 47 ms | 1.4 ms |
| 1000 事件上下文重建 | 124 ms | 7.3 ms |
| 首屏传输 | 642 KB | 170 KB |

端到端 **87% 的时间在模型与网络**，本地全部归零也只有 1.147×，所以不承诺 100×——只承诺把能优化的部分优化到接近地板。明细与复验命令：[`docs/optimization-report.md`](docs/optimization-report.md)。

## 开发与测试

```sh
cd backend
python3 -m pytest -q                 # 739 passed / 约 3 分钟
sh scripts/test.sh                   # 全量 + 浏览器 E2E（无 Chromium 自动 SKIP）
python3 scripts/bench.py --runs 3    # 冷启动 / 热请求 / 内存
```

后端代码在 `backend/`，前端是零构建静态页 `dist/`，桌面壳在 `src-tauri/`。改动说明与验收口径见 [`docs/delivery-checklist.md`](docs/delivery-checklist.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端全量参考：环境变量、工具表、API/事件、边界 |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | 交付检查表：每条要求 → 代码 / 测试 / 文档 |
| [`docs/optimization-report.md`](docs/optimization-report.md) | 优化前后对比与口径 |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | 全仓审计：机会、证据与风险 |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 真实模型 + 真实 MCP 的 14 项功能矩阵 |
| [`docs/desktop.md`](docs/desktop.md) | 桌面端构建与验收 |

## 已知边界

- 桌面端 Tauri 2 脚手架已入库，但本机无 Rust 工具链，**未编译验证**；日常交付物是响应式 Web UI。
- 远程设备控制是 `501` 占位，不返回伪造数据。
- 压缩 token 数是 CJK 加权估算，不是分词器精确值；原始事件永不删除。
- 流式思考（CoT）不推送不落库，仅保留计数。
- 仓库根目录暂无 `LICENSE`（`third_party/agent-browser` 自带 Apache-2.0）。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。
