# budian harness

<p align="center">
  <img src="dist/assets/xiaolan.svg" width="96" alt="budian harness 吉祥物小蓝" />
</p>

轻量、把 Agent 与底层一起优化到极致的本地运行时。

当前界面版本：**1.2.3-1220**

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

一个脚本完成首次环境安装、准备内置浏览器 CLI、启动后端并自动打开浏览器（默认 `http://127.0.0.1:8787`）。默认使用页面里配置的供应商（router 模式，首次请按引导配置供应商和 Key）；`real` 与默认相同，仍可显式指定；`mock` 显式离线，即使本机已存 Key 也不会切到真实 API。`BUDIAN_DATA_DIR`（默认 `backend/.runtime`）、`BUDIAN_HOST`、`BUDIAN_PORT` 可覆盖数据目录和监听地址；`BUDIAN_HTTPS=1` 启用内网 CA 的 HTTPS（服务器仍监听同一端口，协议整体切换为 HTTPS）；`start.sh` 默认监听 `0.0.0.0`，直接运行 CLI 默认只监听 `127.0.0.1`。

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

### 1.2.1-1220

- 桌面版发现新版本时改为显示「前往 GitHub 下载」，在新标签页打开 GitHub Releases 获取对应安装包；源码运行方式仍校验 sha256 并自动更新。
- macOS 安装包启用免费 ad-hoc 签名，覆盖 Apple Silicon（arm64）与 Intel（x64）；修复 PyInstaller `Python.framework` 重签导致的 CI 失败。
- GitHub Actions 升级为四端构建：macOS arm64、macOS Intel、Windows、Linux deb，全部使用同一版本并上传 Release。

### 1.2.0-1219

- 新增 Ultra Agents Team：派发必须交代背景、角色、所需上下文、干活内容与交付条件；子代理是监工/门控，可在深度/并发上限内自组队。
- 新增 Assignment 工作流：子代理完成自动提交报告，父代理用 `accept_assignment` / `rework_assignment` 验收；打回会唤醒原代理返工，支持取消与 worktree diff/merge。
- 新增项目根、会话绑定/重绑与隔离 git worktree；启动时对账失效工作区，并发 full 子代理自动升级工作树。
- 恢复与限制：启动恢复/手动续跑、结构化终态与错误码、length 截断续写、溢出紧急压缩、工具循环熔断与 max steps。
- 权限：窄范围记忆授权（路径、命令参数、URL origin、参数哈希）与 plan 模式硬闸。
- 新增非交互 JSONL `exec` 与 Python SDK；TurnProjection 统一公共事件，ACP 补齐取消/失败工具终态并返回 usage 与 turn meta。
- 新增 12 题评测套件、离线自检与 CI 确定性测试；文档同步。

### 1.1.5-1218

- 右栏检查器新增「记忆」标签页：可查看、编辑、清空当前会话的用户指令、会话规则和经验，仅作用于当前会话；补齐经验读写接口与跨会话隔离。
- 前端状态与路由统一到客户端 store/router，刷新、前进后退、会话切换和草稿恢复更稳定。
- 上下文压缩改用固定五段交接模板，保留最近 4 轮原文；模型输出不符合模板时回退确定性摘要。
- 工作风格契约统一为英文并补充：能直接回答的问题直接、简短回答；能简单回答或确定的问题不长篇；工具调用快速简短但不牺牲质量，有任何不确定先调工具验证。
- 前端测试转向真实行为场景，替换脆弱源码字符串断言，保留安全、性能等必要契约。

### 1.1.4-1218

- 新增 Persistent 持续档位（位于 Ultra 之上）：前端和 ACP 声明 `persistent`；后端传输使用 `max`（无 `max` 时使用最高支持档）并注入持续工作流提示词与 24 小时时间预算（每 12 小时刷新）。
- 修复刷新对话/设置页会回到首页：URL 记住当前会话与设置页，刷新后恢复原会话/设置页。
- 修复深色主题下桌宠窗口出现白色背景；小蓝尺寸调整为 48–72px（默认 48，中等预设 64），设置弹窗居中并统一控件对齐，恢复工具/状态气泡。
- GLM-5.3 改为纯文本模型，GLM-5.4 支持视觉但默认不启用（5.3 额度多 140 USD）。

### 1.1.3-1217

- 修复思考强度拖到 Ultra 后，发送消息再打开选择器会回退到 Max 的问题；档位同步、目录刷新和本地记忆都保留 Ultra，刷新页面也能恢复。
- ACP 的思考强度选项也声明 Ultra；后端仍按 `high` 传输并注入 Ultra 提示词特调。

### 1.1.2-1217

- 记住对话里选过的模型、思考强度和所属供应商；刷新或重新打开页面后自动恢复，模型不可用时回退到当前可用目录（按浏览器本地保存）。

### 1.1.1-1217

- 远程控制弹窗在移动端上下左右居中，统一字号、圆角、按钮高度与警示/信任色；去掉重复说明，未开启状态更简洁。
- 新增内网 CA HTTPS：直接运行 CLI 时加 `--https`，或用 `BUDIAN_HTTPS=1 ./start.sh`；自动为 `localhost` 和当前局域网 IPv4 签发证书，CA 需在访问设备首次安装并信任一次；远程控制弹窗在 HTTPS 下显示 `https://` 地址与加密/信任 CA 提示。

### 1.1.0-1217

- 侧栏设置旁新增“远程控制”：复用同一个 8787 服务开启局域网共享，手机/电脑浏览器经配对码访问同一套工作区、对话列表、对话和聊天能力。
- 配对码 `XXX-XXX`，15 分钟有效，大小写不敏感，也接受 6 位无连字符；自动/手动刷新不影响已连接设备，单 IP 15 分钟内最多尝试 15 次。
- 默认最多 3 台设备同时在线，可调上限、查看在线设备、断开连接、记住设备免配对或取消免配对；断开未记住设备需重新配对，已记住设备可免码恢复。
- 未启用 HTTPS 时首次开启显示 HTTP 明文风险提示；启用内网 CA HTTPS 后改为提示安装/信任 CA。已配对客户端不能访问主端鉴权、供应商 Key、更新等仅本机接口；关闭共享立即清空会话和信任。
- 共享工作区列表持久化并在设备间同步；`start.sh` 和桌面端默认绑定 `0.0.0.0`，并修复部分浏览器首次配对被误判跨域的问题。

### 1.0.8-1217

- 网页端支持“小蓝桌宠”：设置页同一个开关启用后，在布甸页面内显示可拖动的小蓝并记住位置；桌面端继续使用原生桌宠，两端说明文案统一。
- 桌宠页脚本改为同源外部文件加载，仅桌宠页允许同源 iframe 嵌入，兼容现有安全策略。
- 系统提示注入当前本地版本号（如 `Budian Harness version: 1.0.8-1217`），不读取远端最新版本。
- 新增 `check_harness_update` 只读工具：模型可直接从 CF 更新站获取最新版本与更新日志，并抓取 GitHub 最新 README，再与当前本地版本比较；不安装、不改更新状态，两个来源单独失败时仍返回其余可用内容。

### 1.0.6-1217

- 内置浏览器自动复用系统 Chrome/Chromium，缺失时使用 Playwright 缓存或自动安装；首次运行自动准备 `agent-browser` CLI。
- 清理 69 张历史 UI 审计 WebP 截图（约 3.1 MB）。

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
