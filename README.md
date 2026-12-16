# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、把 Agent 与底层一起优化到极致的本地运行时。

当前界面版本：**1.0.4-1217**（2026-12-16）

- **模型效率** — 系统提示冻结只发差量、压缩即交接（原轨迹不保留）、按模型节约模式 384K，同样任务更少 token。
- **Agent 质量** — 工具真实执行、每一步可审批可回放、只读命令规则短路、疑难交自动审批裁决；不牺牲能力与精度。
- **Ultra Agent Team** — 子代理并行成队（默认最多 8 个），主代理每轮看到名册、完成时收到摘要与事件 ID，大任务真正拆开跑。

快速开始 · 能力 · 性能 · 更新日志 · 文档 · 已知边界 · [English](README.en.md)

## 快速开始

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh          # 默认离线 mock，首次运行会创建 venv 并安装
# 需要真实模型时：
./start.sh real     # router 模式，在网页引导里配置供应商和 Key
```

一个脚本完成首次环境安装、启动后端并自动打开浏览器（默认 `http://127.0.0.1:8787`）。`mock` 通过 `--mock` 显式离线，即使本机已存 Key 也不会自动切到真实 API；`real` 才使用 router 与页面里配置的供应商。`BUDIAN_DATA_DIR`（默认 `backend/.runtime`）、`BUDIAN_HOST` / `BUDIAN_PORT`（默认 `127.0.0.1:8787`）可覆盖数据目录和监听地址。

## 能力

- **对话界面** — ZCode v4 响应式体验：分段轨迹、输入区状态、模型/档位选择、用量详情、浅/深主题与小蓝桌宠。
- **工具** — 文件读写/精确替换、专用只读 `grep` / `glob`（正则搜索与模式查找）、Shell、图片、网页搜索抓取、内置浏览器、MCP；所有事件落库、可审批、可中断、可回放。
- **上下文** — 85% 自动压缩交接、大输出外置、第三方内容不可信信封。
- **模型** — DeepSeek/OpenCode Go/GLM/MiniMax 预设与任意 OpenAI/Anthropic 兼容端点，Key 仅存本机，支持运行中换模型。
- **自动化** — `/plan` `/goal` `/compact` `/model` `/context` 快捷命令、子代理团队、定时任务与交付文件卡片。
- **ACP 原生接入** — 内置 ACP stdio 服务器，可被最新版 **dsh-go** 作为自定义 Agent 原生接入：模型/推理强度选择、会话恢复、审批与流式事件开箱即用。
- **自动更新** — 设置 → 关于可检查更新或手动更新；启动自动检查并按 24 小时节流，发现新版本可“更新 / 跳过此版本”；源码包从固定 GitHub 仓库拉取并校验 sha256，维护进程应用、重启并在失败时回滚。
- **轻量** — FastAPI + 零构建静态前端，无 Node 构建链，不依赖系统浏览器或沙箱。

## ACP 接入（dsh-go）

内置标准 Agent Client Protocol（ACP）stdio 服务器，最新版 **dsh-go** 可以直接把它作为自定义 ACP Agent 原生接入，不需要额外桥接或代理进程。已适配 **DSH Go 2.0.0（12160327）**（原作者 ccch1mneyyy · [chimneys.ai](https://chimneys.ai)）。

```sh
# 首次需要先准备 venv（执行过 ./start.sh 就已就绪）
./backend/.venv/bin/budian-harness --acp --data-dir backend/.runtime
# 离线 mock：
./backend/.venv/bin/budian-harness --acp --mock --data-dir backend/.runtime
```

在 dsh-go 的「自定义 Agent → 添加 Agent」里，命令填上面的启动命令（建议用机器上的绝对路径，例如 `/你的路径/budian-harness/backend/.venv/bin/budian-harness --acp --data-dir /你的路径/budian-harness/backend/.runtime`），名称随意。

接入后可用标准 ACP 能力：

- **模型与推理强度** — 通过 `session/new` 的 `configOptions` 提供模型和 thought level 下拉，切换后写入会话设置，支持 `session/set_config_option` 与 `session/options`。
- **会话管理** — `session/load`（回放历史）、`session/resume`、`session/list`、`session/set_title`、`session/close`、`session/delete`、`session/set_mode`（审批 / 完全权限）。
- **交互** — 思考与正文流式输出、工具调用与结果、计划、上下文用量、可用斜杠命令；敏感工具审批和 `ask_user` 提问映射为 `session/request_permission`。
- **输入** — `text`、`resource_link`、`resource`（文本及图片 blob）、`image`。

协议细节与已知边界见 [`backend/README.md`](backend/README.md)；`mcpServers` 由客户端传入、音频输入和布尔型 config option 暂不支持。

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

端到端 87% 的时间在模型与网络，本地全部归零也只有 1.147×，所以不承诺 100×——只承诺把本地每一层压到接近地板。明细见 [`docs/optimization-report.md`](docs/optimization-report.md)。

2026-12-16 本轮验收（资源版本 `20261216`）：全量 **1233 passed**；ZCode v4 parity QA 四组（390/1440 × 浅/深）**23/23**、52 张截图；视觉验证在 headless Chromium 完成，不等同真机 Safari/WKWebView。详见 [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md)。

## 更新日志

### 1.0.4-1217（2026-12-16）

- 设置 → 关于新增 **检查更新 / 手动更新**；启动自动检查并按 24 小时节流。
- 发现新版本弹窗提供 **更新 / 跳过此版本**；跳过后同一版本不再自动提示，更高版本仍会提示。
- 更新清单固定官方 GitHub 仓库、提交与源码包 `sha256`；客户端从官方仓库下载源码包，校验 `sha256`、包内版本与后端语法。
- 维护进程只允许快进更新；本地领先/分叉、工作区不干净或分支不一致会拒绝。应用后重启并做健康检查，失败自动回滚。目前仅支持带 `.git` 的源码运行方式。
- 新增只读文件工具 `grep` / `glob`：正则逐行搜索（支持 `include` 过滤）、glob 查找文件/目录；不跟随符号链接，跳过数据目录与常见依赖目录，并纳入只读子代理白名单。
- README 增补自动更新说明、边界与更新日志。

### 1.0.3-1216（2026-12-16）

- 新增 ACP stdio 接入，可被 dsh-go 作为自定义 Agent 原生接入。
- 精简 README 能力说明并同步验收记录。

### 1.0.2-1216（2026-12-16）

- 完成审计整改阶段 2A、2B、3 与离线回归测试。
- 新增小蓝桌宠设置、事件驱动与 Tauri 窗口接入。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端参考：环境变量、工具表、API/事件 |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | 交付检查表：每条要求 → 代码 / 测试 / 文档 |
| [`docs/optimization-report.md`](docs/optimization-report.md) | 优化前后对比与口径 |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | 全仓审计：机会、证据与风险 |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 真实模型 + 真实 MCP 的功能矩阵 |
| [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md) | 最终四组视觉/交互 QA、52 张截图与指标 |
| [`docs/update-site.md`](docs/update-site.md) | 自动更新站点、清单 sha256 校验与发布流程 |

## 已知边界

- 桌面端脚手架已入库，但按当前决定暂不编译、不签名、不做自动更新；日常交付物是响应式 Web UI（`./start.sh` 起后端 + 浏览器）。
- 源码自动更新目前只支持带 `.git` 的源码运行方式，且要求本地分支可快进；桌面安装包更新尚未接入。
- 远程设备控制 API 仍是 `501` 占位，不返回伪造数据；当前 ZCode v4 对话壳层不显示实验性前端入口。
- 对话页顶部仍保留 48px 可见标题栏；sr-only 标题栏作为后续 P1 待办（本轮未并入）。
- 压缩 token 数是 CJK 加权估算，不是分词器精确值；原始事件永不删除。
- 流式思考（CoT）按供应商返回展示并计数，不伪造模型没给的推理。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)。第三方组件（agent-browser、Inter 字体）的许可见 [NOTICE](NOTICE)。
