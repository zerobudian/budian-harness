# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、把 Agent 与底层一起优化到极致的本地运行时。

- **模型效率** — 系统提示冻结只发差量、压缩即交接（原轨迹不保留）、按模型节约模式 384K，同样任务更少 token。
- **Agent 质量** — 工具真实执行、每一步可审批可回放、只读命令规则短路、疑难交自动审批裁决；不牺牲能力与精度。
- **Ultra Agent Team** — 子代理并行成队（默认最多 8 个），主代理每轮看到名册、完成时收到摘要与事件 ID，大任务真正拆开跑。

快速开始 · 能力 · 性能 · 文档 · 已知边界 · [English](README.en.md)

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

- **界面** — ZCode v4 对话体验：分段轨迹与思考、输入区状态胶囊、模型/档位选择器、用量详情页；390/1280/1440 宽度与浅/深主题响应式。
- **工具** — 文件读写与 diff、Shell（前台/后台/中断）、图片理解、网页搜索与抓取、内置浏览器（`agent-browser` 源码入仓，Apache-2.0）、MCP 客户端。网页抓取在普通失败且已配置 Key 时可回退 DeepSeek Fetch API（URL 会发送给该服务；安全策略失败不回退）。
- **控制** — 三态审批、只读规则短路、自动审批、随时中断、运行中命令一键转后台；所有事件落库可回放。
- **上下文** — 85% 自动压缩并交接，旧轨迹不再重放；大输出外置；第三方内容统一加不可信信封。
- **模型** — DeepSeek、OpenCode Go、GLM（国内 bigmodel / 国外 z.ai）、MiniMax（国内 minimax.cn / 国外 minimax.io）预设，以及任意 OpenAI / Anthropic 兼容端点；预设模型 GLM-5.4、GLM-5.3-Flash、MiniMax-M4；Key 只在本机；中途换模型重建上下文并明确标注。
- **可观测** — 顶栏「统计」浮窗：用时、步骤、改动文件、输入/输出/思考/缓存 token、上下文水位与阈值、压缩次数、tokens/秒、命中率、轮次。
- **快捷命令** — 5 个斜杠命令：`/plan` `/goal` `/compact` `/model`（按 id 或序号换模型）`/context`（当前上下文），回执以系统提示呈现、不污染用户历史。
- **团队** — 子代理名册、并发上限、完成摘要与 token 统计；后台任务可查看名字、运行时间与用量。
- **自动化** — `schedule_task` 定时任务（间隔 30m/2h/1d、每 N 小时对齐整点、每天+星期；停机只补最近一次），agent 可自己建、也可改已有任务（标题、prompt、触发条件、目标会话），到点自动把 prompt 投进指定/新建会话；侧栏「定时任务」入口可直接暂停、恢复、删除；`present_files` 登记交付文件，对话里出下载卡片，下载接口按事件记录逐次校验路径。
- **轻量** — FastAPI + 零构建静态前端，没有 Node 构建链，不依赖系统浏览器或沙箱。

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

2026-12-15 本轮验收：全量 **1022 passed**；ZCode v4 parity QA 四组（390/1440 × 浅/深）**23/23**、52 张截图；视觉验证在 headless Chromium 完成，不等同真机 Safari/WKWebView。详见 [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端参考：环境变量、工具表、API/事件 |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | 交付检查表：每条要求 → 代码 / 测试 / 文档 |
| [`docs/optimization-report.md`](docs/optimization-report.md) | 优化前后对比与口径 |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | 全仓审计：机会、证据与风险 |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 真实模型 + 真实 MCP 的功能矩阵 |
| [`docs/ui-qa/final-qa-report.md`](docs/ui-qa/final-qa-report.md) | 最终四组视觉/交互 QA、52 张截图与指标 |

## 已知边界

- 桌面端脚手架已入库，但按当前决定暂不编译、不签名、不做自动更新；日常交付物是响应式 Web UI（`./start.sh` 起后端 + 浏览器）。
- 远程设备控制 API 仍是 `501` 占位，不返回伪造数据；当前 ZCode v4 对话壳层不显示实验性前端入口。
- 对话页顶部仍保留 48px 可见标题栏；sr-only 标题栏作为后续 P1 待办（本轮未并入）。
- 压缩 token 数是 CJK 加权估算，不是分词器精确值；原始事件永不删除。
- 流式思考（CoT）按供应商返回展示并计数，不伪造模型没给的推理。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。

## 许可证

本项目采用 [Apache License 2.0](LICENSE)。第三方组件（agent-browser、Inter 字体）的许可见 [NOTICE](NOTICE)。
