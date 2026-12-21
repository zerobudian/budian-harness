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

- 对话界面：分段轨迹、模型/档位切换并记住上次选择、用量详情、明暗主题、小蓝桌宠
- 工具：文件读写与精确替换、`grep` / `glob`、Shell、图片、网页搜索抓取、内置浏览器、MCP
- 上下文：85% 自动压缩交接、大输出外置、外部内容隔离
- 模型：供应商预设、OpenAI/Anthropic 兼容端点、Key 仅存本机、运行中切换
- 自动化：快捷命令、子代理团队、定时任务、交付文件卡片
- 扩展：标准 ACP stdio 服务，支持 dsh-go 等兼容客户端
- 更新：检查/手动更新、24 小时节流、更新/跳过、sha256 校验、失败回滚
- 局域网共享：同一服务的动态配对码访问、设备上限、免配对设备与即时断开；可选内网 CA HTTPS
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

## 局域网 HTTPS（内网 CA）

局域网默认走 HTTP；需要使用 HTTPS 时，在 `start.sh` 或直接 CLI 加 `--https`（脚本对应 `BUDIAN_HTTPS=1`）。首次启动会用本机 `openssl` 生成一个仅供本机 Harness 使用的 CA，以及包含 `localhost`、`127.0.0.1`、`::1` 和当前局域网 IPv4 的服务器证书，保存在数据目录的 `tls/` 下：

- CA 证书：`<data-dir>/tls/lan-ca.crt`；CA 私钥和服务器私钥权限为 `600`。
- 默认数据目录是 `backend/.runtime`，此时 CA 在 `backend/.runtime/tls/lan-ca.crt`。
- 每台访问设备首次访问前需安装并信任该 CA（手机可在系统设置中安装 CA 证书，具体路径随系统版本略有不同）；不信任会看到浏览器证书警告。
- CA 在首次启动时生成后会复用；服务器证书每次启动重新签发，因此切换局域网 IP 不需要重新信任 CA。若删除或更换 CA，所有设备需重新安装。
- HTTPS 模式下本机和远程地址都变为 `https://`；远程控制弹窗会显示加密提示和 CA 提示，不再显示 HTTP 明文警告。`HTTPS` 依赖本机安装 `openssl`。

这是面向局域网的内网 CA 方案，不是公网受信任证书；Windows/macOS 桌面端自带的 sidecar 仍按默认 HTTP 启动，需要 HTTPS 时请用上述 Web 启动方式。

## 桌面客户端与 sidecar 构建

桌面客户端（Tauri 2）的构建路径与验收清单见 [`docs/desktop.md`](docs/desktop.md)；CI 由 `.github/workflows/desktop-build.yml` 在 macOS arm64 / Intel、Windows、Linux 四端构建并校验产物 checksum。

```sh
# ① 在目标平台生成 onedir sidecar：src-tauri/binaries/budian-harness-sidecar/
./desktop/build-sidecar.sh

# ② 再用 Tauri CLI 打包桌面安装包（Linux 产物在 bundle/deb/）
cargo tauri build
```

构建环境要求：

- Python 3.12+（可用 `PYTHON` 指定解释器）：`build-sidecar.sh` 在临时 venv 中安装 PyInstaller 与后端依赖，并把 `dist/` 前端与固定版本 `agent-browser` CLI 一并打进 sidecar。
- Node.js 22+（含 `npm`）：构建 sidecar 时用于安装固定版本的 `agent-browser` 原生 CLI。
- Rust stable 与 Tauri 2 CLI（`cargo install tauri-cli --version '^2'`）；macOS 需 Xcode Command Line Tools（`install_name_tool` / `codesign`），Linux 需 `libwebkit2gtk-4.1-dev`、`libxdo-dev`、`libssl-dev`、`libayatana-appindicator3-dev`、`librsvg2-dev` 与 `objdump`（`binutils`）。
- 每个平台在目标平台上分别构建（不跨平台复用 sidecar）；缺 sidecar 或未把 `dist/` 打入时，桌面窗口会无后端可启动或首页 404 白屏。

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

- 完成 340 个文件、114,156 行第一方代码的逐行审计，处理 201 项审计发现，并额外修复 3 个由加强回归暴露的源缺陷（已完成运行的取消幂等、调度参数严格整数校验、标准 Git LFS 过滤配置兼容）。
- 集中修复安全审批、工具/Shell/MCP/浏览器边界、流式协议与用量、运行时取消与清理、存储/更新可靠性、桌面 CSP 与前端状态/布局等问题，并修复大量假绿测试、补齐回归测试。
- 版本统一为 1.2.7-1221，macOS arm64 / Intel、Windows、Linux 四端构建同步更新。

### 1.2.5-1221

- 模型选择器只显示已配置可用 API Key 且启用模型的供应商，不再固定显示 DeepSeek / OpenCode。
- 运行结束后自动折叠本轮过程，只保留用户消息、摘要和最终回答；摘要展示总耗时、模型累计思考时间、编辑/Shell 等统计，点击摘要可展开或收起全部过程。
- 收紧工具、思考块与中间消息的间距，让同一轮过程更紧凑，同时保留用户消息和最终回答的分隔。
- 桌面启动页新增多句随机渐显欢迎语，按等待时长持续轮换；保留后台就绪状态与超时提示。
- 修复发送长消息后输入框高度未立即恢复、需要再输入字符才缩回的问题。
- 模型选择器不再把列表固定截断在 5 行（OpenCode 预设的 7 个模型可完整显示），只有视口空间不足时由整个弹层滚动。
- 输入框上方的状态气泡（To Do、Goal、文件、活跃）按对应气泡显示各自的实时内容，并每秒刷新状态、计时与文件统计。
- 左侧会话栏在桌面端与电脑网页端支持拖动调宽（不再限定 180–440px：最宽随窗口延伸，拖到极窄松手自动收起，并记住上次可用宽度），栏内按钮可一键收起、顶栏按钮可重新展开；手机端抽屉保持原样。
- 消息快速索引加宽为胶囊声纹轨道（对话区宽度 ≥600px 时显示），闲置时各索引条以错峰波浪节奏律动，悬停或聚焦时停下并显示该轮预览；系统开启“减少动态效果”时保持静止。
- 版本统一为 1.2.5-1221，macOS arm64 / Intel、Windows、Linux 四端构建同步更新。
- 下一次版本将是一次大更新，敬请期待。

### 1.2.3-1220

- 优化了一些体验，修复了已知 bug。
- 一键置底：向上翻阅对话时出现「回到底部」按钮，点击立即回到最新消息。
- 自动跟随：停留在底部时新消息自动向下滚动；手动上滑后暂停，回到最底部后恢复（网页端与桌面端一致）。

### 1.2.2-1220

- 统一浮层与弹窗配色：权限/工作区菜单、提问卡片、时间线预览、状态气泡、弹窗与 toast 改为中性浮层色（浅色白、深色中性灰），深色下不再发蓝。
- 右侧检查器内部卡片（diff、待办、目标、空面板、追踪/思考行悬停）同步改用主题色；保留发送按钮、开关、进度、Ultra 渐变等强调色。
- 版本号统一为 1.2.2-1220：设置页、后端健康检查、桌面配置、更新清单与 SDK 对齐；修改过的样式资源缓存版本号同步提升。
- 修复前端契约测试在 Node 沙箱缺少 window 的既有失败。
- 桌面端默认窗口调整为 1080×720（最小 900×600），启动页就绪后在窗口内嵌进入 Web UI；仅外部页面（API Key 获取链接、GitHub Releases、官网等）交给系统默认浏览器打开。
- 补齐桌面端远程页面调用 Tauri 命令的 ACL 授权（外链、系统文件夹选择器、小蓝桌宠 `xiaolan_*`）；「添加工作区」改为拉起系统文件夹选择窗口（浏览器回退手动输入），文件拖入支持整窗浮层（文件或图片拖动到此处即可添加；图片最多 8 张、每张 10MB）。
- 修复重复供应商遮蔽带 Key 供应商导致的「无法解析模型供应商」运行失败：路由优先选带可用 API Key 的同模型供应商，预设添加复用已有默认项不再建重复项；无 Key 时启动自动引导、发送前拦截并保留输入草稿。
- 隐藏 macOS 原生标题栏文字；侧边栏品牌大写 BUDIAN HARNESS，新建对话改为填充主按钮，导航与底部按钮比例对齐 DeepSeek Harness。
- 整体体验优化：细节交互与视觉一致性打磨。
- 许可证由 Apache-2.0 变更为 Apache 2.0 + NO CLAUDE（ApacheNC-1.0）：保留完整 Apache 2.0 条款（含专利授权），新增第 10 条排除 Anthropic, PBC 及其关联方、代理与自动化系统；普通用户与开发者用法不变，第三方组件许可不变。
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
