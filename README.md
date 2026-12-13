# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness" />
</p>
<p align="center">
  <strong>轻量、把 Agent 与底层一起优化到极致的本地运行时</strong><br/>
  Ultra Agent Team · 极致省 Token · 直连真实 API
</p>
<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#能力">能力</a> ·
  <a href="#性能">性能</a> ·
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

不是聊天框。模型要改文件、跑命令、开浏览器、连 MCP，由运行时真实执行并把结果喂回去；每一步都可审批、可回放、可中断。

## 快速开始

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
./start.sh
```

打开 **`http://127.0.0.1:8787`**，首次启动的页面引导会带你接入模型。

## 能力

- **Ultra Agent Team** — 子代理并行成队（默认最多 8 个），主代理每轮看到名册、完成时收到摘要与事件 ID；大任务可以真正拆开跑。
- **Agent 与底层协同** — 工具、Shell、内置浏览器、MCP 全部由运行时调度；只读调用同轮并行，敏感调用逐次审批，不牺牲能力与精度。
- **Token 效率** — 系统提示冻结、只发差量；压缩即交接：原轨迹不保留，需求与结论带 trace 可回读；大输出外置成文件；按模型开启节约模式（384K）。
- **直连真实 API** — DeepSeek、OpenCode Go、任意 OpenAI / Anthropic 兼容端点；Key 只在环境变量或本机设置里，不经过第三方中转。
- **可控可回放** — 三态审批 + 只读规则短路 + AI 审计员；随时中断，运行中的命令可一键转后台；所有事件落库，可回放。
- **轻量单进程** — FastAPI + 零构建静态前端，没有 Node 构建链，不依赖系统浏览器或沙箱。

## 性能

| 指标 | 优化前 | 现在 |
| --- | --- | --- |
| 建会话 | 115 ms | 4.3 ms |
| 事件写入 | 47 ms | 1.4 ms |
| 1000 事件上下文重建 | 124 ms | 7.3 ms |
| 首屏传输 | 642 KB | 170 KB |

端到端 87% 的时间在模型与网络，本地全部归零也只有 1.147×，所以不承诺 100×——只承诺把本地每一层压到接近地板。明细见 [`docs/optimization-report.md`](docs/optimization-report.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [`backend/README.md`](backend/README.md) | 后端参考：环境变量、工具表、API/事件 |
| [`docs/delivery-checklist.md`](docs/delivery-checklist.md) | 交付检查表：每条要求 → 代码 / 测试 / 文档 |
| [`docs/optimization-report.md`](docs/optimization-report.md) | 优化前后对比与口径 |
| [`docs/repo-audit-100x.md`](docs/repo-audit-100x.md) | 全仓审计：机会、证据与风险 |
| [`docs/e2e-real.md`](docs/e2e-real.md) | 真实模型 + 真实 MCP 的功能矩阵 |

## 已知边界

- 桌面端脚手架已入库，但当前环境无 Rust 工具链，未编译验证；日常交付物是响应式 Web UI。
- 远程设备控制是 `501` 占位，不返回伪造数据。
- 压缩 token 数是 CJK 加权估算，不是分词器精确值；原始事件永不删除。
- 流式思考（CoT）按供应商返回展示并计数，不伪造模型没给的推理。

## 协议

项目按「现状」提供；使用前请阅读 UI 内置的用户协议要点（合法使用、后果自负）。
