# 桌面客户端（Tauri 2）

budian harness 的桌面客户端是一个 **薄壳**：启动本机后端后，在桌面窗口内显示
`http://127.0.0.1:8787` 的 Web UI（仓库里那套零依赖静态 Web UI）；只有跳转到
**外部页面**（非本地应用源）时才交给系统默认浏览器打开。Tauri 壳只提供小蓝桌宠与
「打开外部链接」所需的少量自定义命令（不引入 Tauri 插件）。脚手架位于
[`src-tauri/`](../src-tauri/)，
构建产物覆盖 macOS（arm64 / x64 双架构 dmg）、Windows（msi/nsis）与 Linux
（deb；AppImage 暂未启用——GitHub Actions runner 缺 FUSE，`linuxdeploy` 无法运行）。

## 现状与诚实边界

- 2026-12-19 已在 macOS x86_64 本机实测 `cargo build --release` 与
  `tauri build` 全链路通过（生成 `.app` + `.dmg`）；macOS arm64 / x64、Linux、
  Windows 由 CI 四端矩阵验证。（此前"手机 proot 开发环境没有 Rust 工具链、从未本机 cargo build"
  的历史说明保留在验收清单中。）
- 安装包主要由 CI 或用户桌面机构建；本机也可直接构建。
- macOS 包使用免费 ad-hoc 签名（`bundle.macOS.signingIdentity: "-"`）：满足
  arm64 的基础签名要求，但未做 Apple 公证，Gatekeeper 首次运行仍会提示未验证
  开发者；Windows 包未签名，SmartScreen 会提示（处理方式见"验收清单"）。

## 启动契约：splash → 后端 → 窗口内 Web UI

窗口先加载仓库内的 `dist/desktop-splash.html`：视觉与网页端启动 loading 相同
（小蓝 `.budian` 动画 + `BUDIAN HARNESS` + spinner + `loading`），小蓝眼神/眨眼由
`dist/assets/xiaolan-ui.js` 驱动。它每 600ms 探测
`http://127.0.0.1:8787/api/health`；就绪后在**当前桌面窗口内**跳转到
`http://127.0.0.1:8787/`，窗口继续显示 Web UI（启动时不自动拉起系统浏览器）。

外链由 `dist/external-links.js` 接管（仅在桌面端 `__TAURI__` 环境生效）：普通/中键
点击外部链接、`window.open(外链)`、以及「先开 about:blank 再 replace 到目标」的官网
跳转，都会调用 Tauri 命令 `open_external_url`（只接受 http/https）交给系统默认浏览器；
同源链接（相对路径、`#` 锚点、下载链接）留在窗口内。首次启动窗口默认 **1080×720**
（最小 **900×600**），可在 `src-tauri/tauri.conf.json` 调整。

启动时若端口已开，桌面端不重复拉起；否则等约 1.2 秒后启动随包携带的 onedir
sidecar（可用 `BUDIAN_BACKEND_BIN` 显式指定可执行文件）。桌面端默认以**完整模式**
启动 sidecar：未显式设置 `BUDIAN_PROVIDER` 时注入 `BUDIAN_PROVIDER=router`
（等同 `./start.sh real` 的真实供应商路由）；显式设置了 `BUDIAN_PROVIDER`
则尊重外部值。首次使用会走页面内的供应商配置引导。没有 sidecar 的开发构建保持
"后端先启动"的契约。

```sh
# 先起后端（任选一种，详见根 README）
cd backend
.venv/bin/budian-harness --mock --data-dir .runtime      # 离线体验
# 或 BUDIAN_PROVIDER=router .venv/bin/budian-harness --data-dir .runtime
```

后续项（不做任何承诺）：tray 菜单、失败自动重试。sidecar 现以 onedir 资源形式
随包携带（见文末「Sidecar 打包」）。

## 小蓝桌宠（设置 → 基础 → 外观）

- 设置入口在“基础设置”里的“外观”小节；**小蓝桌宠开关默认关闭**，关闭时“设置”
  按钮仍可调整大小、气泡、减少动态、自动休息并即时保存。
- 偏好存在 `localStorage` 的 `budian.xiaolanPet.v1`，包含 `enabled / size / bubble /
  reduceMotion / sleepAfter / x / y`；主窗口、桌宠窗口共享同一份值。`reduceMotion`
  为 `null` 表示跟随系统，手动切换后保存布尔覆盖。
- 仅桌面版启用开关。桌面版打开开关后，主页面通过 Tauri 命令创建独立
  `WebviewWindow`（label `xiaolan`，透明、无边框、置顶、跳过任务栏、不可缩放、
  无阴影），尺寸为 `2.5S × 2.3S`（S 48–72，步进 4，默认 48），全局最多一个；关闭即销毁窗口。
  重启时若 `enabled=true` 会自动重建，并等待主页面发送当前聚合状态快照。
- 纯浏览器中开关明确禁用并提示“需要桌面版”，只允许预存外观参数，不会用 iframe
  或页面内组件伪装桌面置顶窗口。桌宠页面本身是 `dist/xiaolan/index.html`
  （`?shell=1`），去掉 demo 控制台/桌面背景/事件按钮。
- 事件由 `dist/api-bridge.js` 的 `handleEvent` 转发给 `dist/xiaolan.js`：活跃 run、
  工具/编码、子代理（dispatch/message/finishMini）、待确认问题/审批（`ask` 保持到
  回答）、完成/失败瞬时态。`replay.completed` 后才发静态快照，回放不重复撒花。
  初始状态通过新增的只读接口 `GET /api/sessions/{id}/pet-state` 聚合（活跃 run、
  待确认数量、子代理/后台任务）。
- 桌宠窗口支持拖拽、点击/键盘互动、自动休息、减少动态；右键原生菜单与托盘
  不在本轮范围（Tauri 中右键无操作，设置统一在主窗口）。

已在本机验证的只有：`test_xiaolan_pet.py`（快照接口、静态契约、Node VM 宿主设置/
事件/回放行为）以及后端全量测试；**Tauri 窗口的真实透明/置顶/拖拽/多平台表现必须
在有 Rust 与桌面环境的机器上编译并实测**。

## 构建路径 A：GitHub Actions 一键（推荐）

`.github/workflows/desktop-build.yml`，matrix 四端（macOS arm64、macOS Intel、Windows、Linux）：

| 触发方式 | 行为 |
| --- | --- |
| `workflow_dispatch`（Actions 页手动 Run workflow） | 四端构建，产物上传为 artifact（`budian-harness-linux` / `-windows` / `-macos-arm64` / `-macos-x64`） |
| 推送 `v*` tag | 同上，另外自动创建 **draft Release** 并附上全部安装包 |

步骤：

1. 仓库管理员在 GitHub → Actions 页确认 `desktop-build` workflow 可见（首次
   push 本目录后自动出现）。
2. 手动场景：Actions → desktop-build → Run workflow → 选分支 → 运行。
3. 约 10–20 分钟后（首次无缓存偏慢），在该 run 页底部 Artifacts 区下载
   `budian-harness-{linux,windows,macos-arm64,macos-x64}`。
4. 发版场景：`git tag v1.2.2-1220 && git push origin v1.2.2-1220`，跑完后在 Releases 页
   把 draft 改成 publish。

## 构建路径 B：桌面机本地一条命令

前置（一次性）：桌面机装好 [Rust stable](https://rustup.rs/)；Linux 另需
`libwebkit2gtk-4.1-dev libxdo-dev libssl-dev libayatana-appindicator3-dev
librsvg2-dev`（Windows/macOS 无额外系统依赖）。仓库的 `dist/` 已入库，无需
Node/前端构建步骤。

```sh
git clone https://github.com/zerobudian/budian-harness.git
cd budian-harness
cargo install tauri-cli --version '^2'   # 一次性；或用 cargo-binstall
cargo tauri build
```

产物在 `src-tauri/target/release/bundle/` 下（Linux `deb/`，
Windows `msi/`+`nsis/`，macOS `dmg/`；AppImage 因 CI runner 缺 FUSE 暂未启用）。

## 验收清单

下表是桌面端**必须实测**的项。✅=本仓库开发环境已做；❌=必须真桌面机 /
真实安装包完成，本手机环境无法代做。

| # | 验收项 | 怎么测 | 谁能测 |
| --- | --- | --- | --- |
| 0 | `tauri.conf.json` / capabilities JSON 语法 | python json 解析 | ✅ 已做 |
| 0 | `desktop-build.yml` YAML 语法 | python yaml 解析 | ✅ 已做 |
| 0 | 图标文件有效（PNG/ICO/ICNS） | PIL 回读 + icns 结构校验 | ✅ 已做（外观未人工复核） |
| 1 | **可编译** | CI 四端 matrix 或桌面机 `cargo tauri build` 全绿 | ✅ macOS x86_64 本机已实测（2026-12-19）；macOS arm64 / x64、Linux、Windows 由 CI 四端验证（Linux 仅 deb） |
| 2 | **安装与启动** | 三平台各自安装 deb/msi 或 nsis/dmg，启动出现主窗口 | ❌ |
| 3 | **后端先行契约** | 不启后端→窗口显示连接失败页；启后端→刷新后正常加载 | ❌ |
| 4 | **WS 流式** | 发一条消息，观察逐 token 流式渲染与中断/续传表现 | ❌（后端 WS 本身已有 E2E，桌面 webview 内的实测必须真机） |
| 5 | **10MB 上传** | 拖入/粘贴一个 ≥10MB 文件，确认上传进度与图片理解正常 | ❌ |
| 6 | **三平台 webview UI 检查** | WebView2（Win）/ WebKitGTK（Linux）/ WKWebView（macOS）下过一遍样式：中英切换、暗色主题、滚动条、右键菜单、窗口缩放 | ❌ |
| 7 | 未签名提示 | Windows SmartScreen「仍要运行」；macOS 右键打开或 `xattr -d com.apple.quarantine` | ❌ |
| 8 | **小蓝桌宠窗口属性** | 开关打开/关闭各一次；确认透明、无边框、置顶、任务栏无图标、不可缩放、尺寸 `2.5S×2.3S`，重启恢复且不闪出空窗口 | ❌ 必须真桌面机（本机无 Rust/GUI） |
| 9 | **小蓝桌宠拖动/位置** | 拖到屏外再重启/重置位置，确认拉回主屏右下（24px 边距）；关闭后无幽灵窗口 | ❌ |
| 10 | **小蓝桌宠事件与设置** | 发消息/子代理/工具/审批/问题各跑一次；回放与重连不重复 `done` 撒花；关闭开关后设置仍可即时改；纯浏览器开关禁用并说明需要桌面版 | 部分：设置/事件映射有 Node VM 测试；真实窗口状态必须桌面机验证 |

## CI 上线后需要你做的

1. 桌面端文件已在仓库内；改动后照常 commit+push 即可。
2. Actions 页确认 `desktop-build` 出现，先手动 Run workflow 跑一次 dispatch，
   看四端是否全绿；红了把日志贴回来修。
3. 全绿后按上面的验收清单 2–7 在三台真机上过一遍。
4. 想发版：推 `v*` tag，检查 draft Release 内容后 publish。
5. 当前只配置了 macOS 免费 ad-hoc 签名；后续若要消除 Gatekeeper 提示，需要
   Apple Developer 账号（Developer ID Application 证书 + 公证，
   `APPLE_CERTIFICATE` 等 secret）。Windows 签名需要另配代码签名证书。

## Sidecar 打包

`desktop/build-sidecar.sh [输出目录]` 在本机把后端打成 **PyInstaller onedir**
目录 `src-tauri/binaries/budian-harness-sidecar/`（可执行文件 + `_internal/`），
Tauri 通过 `bundle.resources`（`binaries/budian-harness-sidecar/` → `sidecar/`）
把它复制到应用资源目录；桌面壳用 `app.path().resource_dir()/sidecar/` 定位并
启动它。`tauri.conf.json` 不再使用 `externalBin`，也不需要 target-triple 后缀。

为什么不用 onefile：macOS 会对首次加载的新路径二进制逐个做安全评估。onefile
每次启动都解包到全新的 `_MEI*` 临时目录（240 个文件、85 个原生库），实测每次
冷启动要 35–45 秒；onedir 放在固定的应用资源路径后只需评估一次，之后冷启动约
1–3 秒（源码直接运行约 1 秒）。**安装/更新后的第一次启动仍可能慢一次**（约
30–45 秒，视机器安全扫描而定），之后恢复正常；本机构建后可以先运行一次
`<app>/Contents/Resources/sidecar/budian-harness-sidecar --help` 预热。

- 打包机需要 Python 3.12+；PyInstaller 与后端依赖在打包时安装，不进仓库。
- 脚本用 `--add-data "<repo>/dist:dist"` 把前端一并塞进 onedir 的 `_internal/`；
  `sidecar_entry.py` 会把 `BUDIAN_UI_DIR` 指向解包目录里的 `dist/`，
  `config.resolve_ui_dir()` 也会在读不到环境变量时回退到 `sys._MEIPASS/dist`。
  缺这一步的表现是：后端起来了，但窗口一片空白、`GET /` 返回 404。
- 内置的 `agent-browser` CLI 同样打在 sidecar 目录里。
- macOS 上构建脚本会先用 `cp -RL` 展开 PyInstaller onedir 的符号链接，并给
  展开后的 `_internal/Python` 补 `@loader_path` rpath + ad-hoc 重签：Tauri
  复制 `bundle.resources` 时会解引用符号链接，否则启动报
  `Library not loaded: @rpath/libintl.8.dylib`。
- Linux 打包机还需要 `objdump`（`apt-get install binutils`）：PyInstaller 6.x 用它
  分析二进制依赖，缺失会直接报 `On Linux, objdump is required` 并中断构建。
- 必须在目标平台各自构建（macOS 上出 macOS 二进制）。
- 首次构建/打包的实测记录：macOS x86_64，PyInstaller 6.22.3，Python 3.12.15；
  onedir 打包产物可独立 `--help`，启动健康检查与首页正常。
