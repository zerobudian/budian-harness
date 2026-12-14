# 桌面客户端（Tauri 2）

budian harness 的桌面客户端是一个 **薄壳**：单一主窗口加载本机后端
`http://127.0.0.1:8787`，UI 仍然是仓库里那套零依赖静态 Web UI，不引入任何
Tauri 插件或自定义命令。脚手架位于 [`src-tauri/`](../src-tauri/)，
构建产物为三平台安装包（Linux deb/AppImage、Windows msi/nsis、macOS dmg）。

## 现状与诚实边界

- **本仓库的开发环境（手机 proot Ubuntu）没有 Rust 工具链**，本脚手架从未在本机
  `cargo build` 过。它能被 CI 或任意装好 Rust 的桌面机构建，但"可编译"目前是
  基于对官方模板的最小改写 + 人工复查，**不是**本机实测结论。
- 本机已做的验证只有：`tauri.conf.json` / capabilities JSON 语法解析、workflow
  YAML 语法解析、图标文件 PIL 回读、Rust 源码肉眼复查（见下文验收清单）。
- 安装包**不由本仓库开发环境产出**，一律走 CI 或用户桌面机。
- 应用未签名：Windows SmartScreen 与 macOS Gatekeeper 首次运行会弹警告
  （处理方式见"验收清单"）。

## 启动契约：splash → 后端 → 主界面

窗口先加载仓库内的 `dist/desktop-splash.html`：它每 600ms 探测
`http://127.0.0.1:8787/api/health`，就绪后跳到后端首页；超过 4 秒会显示手动启动
命令。启动时若端口已开，桌面端不重复拉起；否则尝试启动安装包旁边的
`budian-harness-sidecar`（可用 `BUDIAN_BACKEND_BIN` 显式指定）。没有 sidecar 的
开发构建保持"后端先启动"的契约。

打包时需要把后端做成名为 `budian-harness-sidecar` 的可执行文件放到主程序同目录
（Windows 加 `.exe`），参数为 `--host 127.0.0.1 --port 8787`。仓库已提供
`desktop/build-sidecar.sh`（见文末「Sidecar 打包」）；本机未编译过 Rust，
Rust 侧只经 CI 校验。

```sh
# 先起后端（任选一种，详见根 README）
cd backend
.venv/bin/budian-harness --mock --data-dir .runtime      # 离线体验
# 或 BUDIAN_PROVIDER=router .venv/bin/budian-harness --data-dir .runtime
```

后续项（不做任何承诺）：连接等待页 / 自动重试、tray 菜单。sidecar 打包脚本
已存在，但 `tauri.conf.json` 还没有把 sidecar 声明成 `externalBin`、也没把
`dist/` 打进可执行文件（见 `docs/code-index/04-shell-and-tests.md` 的待办）。

## 构建路径 A：GitHub Actions 一键（推荐）

`.github/workflows/desktop-build.yml`，matrix 三平台：

| 触发方式 | 行为 |
| --- | --- |
| `workflow_dispatch`（Actions 页手动 Run workflow） | 三平台构建，产物上传为 artifact（`budian-harness-linux` / `-windows` / `-macos`） |
| 推送 `v*` tag | 同上，另外自动创建 **draft Release** 并附上全部安装包 |

步骤：

1. 仓库管理员在 GitHub → Actions 页确认 `desktop-build` workflow 可见（首次
   push 本目录后自动出现）。
2. 手动场景：Actions → desktop-build → Run workflow → 选分支 → 运行。
3. 约 10–20 分钟后（首次无缓存偏慢），在该 run 页底部 Artifacts 区下载
   `budian-harness-{linux,windows,macos}`。
4. 发版场景：`git tag v0.1.0 && git push origin v0.1.0`，跑完后在 Releases 页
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

产物在 `src-tauri/target/release/bundle/` 下（Linux `deb/`+`appimage/`，
Windows `msi/`+`nsis/`，macOS `dmg/`）。

## 验收清单

下表是桌面端**必须实测**的项。✅=本仓库开发环境已做；❌=必须真桌面机 /
真实安装包完成，本手机环境无法代做。

| # | 验收项 | 怎么测 | 谁能测 |
| --- | --- | --- | --- |
| 0 | `tauri.conf.json` / capabilities JSON 语法 | python json 解析 | ✅ 已做 |
| 0 | `desktop-build.yml` YAML 语法 | python yaml 解析 | ✅ 已做 |
| 0 | 图标文件有效（PNG/ICO/ICNS） | PIL 回读 + icns 结构校验 | ✅ 已做（外观未人工复核） |
| 1 | **可编译** | CI 三平台 matrix 或桌面机 `cargo tauri build` 全绿 | ❌ 首次构建即验证 |
| 2 | **安装与启动** | 三平台各自安装 deb/AppImage/msi 或 nsis/dmg，启动出现主窗口 | ❌ |
| 3 | **后端先行契约** | 不启后端→窗口显示连接失败页；启后端→刷新后正常加载 | ❌ |
| 4 | **WS 流式** | 发一条消息，观察逐 token 流式渲染与中断/续传表现 | ❌（后端 WS 本身已有 E2E，桌面 webview 内的实测必须真机） |
| 5 | **10MB 上传** | 拖入/粘贴一个 ≥10MB 文件，确认上传进度与图片理解正常 | ❌ |
| 6 | **三平台 webview UI 检查** | WebView2（Win）/ WebKitGTK（Linux）/ WKWebView（macOS）下过一遍样式：中英切换、暗色主题、滚动条、右键菜单、窗口缩放 | ❌ |
| 7 | 未签名提示 | Windows SmartScreen「仍要运行」；macOS 右键打开或 `xattr -d com.apple.quarantine` | ❌ |

## CI 上线后需要你做的

1. 桌面端文件已在仓库内；改动后照常 commit+push 即可。
2. Actions 页确认 `desktop-build` 出现，先手动 Run workflow 跑一次 dispatch，
   看三平台是否全绿；红了把日志贴回来修。
3. 全绿后按上面的验收清单 2–7 在三台真机上过一遍。
4. 想发版：推 `v*` tag，检查 draft Release 内容后 publish。
5. 后续若要签名/公证：Windows 需要代码签名证书，macOS 需要 Apple Developer
   账号（`APPLE_CERTIFICATE` 等 secret），本 workflow 未包含这部分。

## Sidecar 打包

`desktop/build-sidecar.sh [输出目录]` 在本机把后端打成单文件可执行程序
`budian-harness-sidecar`（PyInstaller，Python 3.12+），默认输出到
`src-tauri/binaries/`。桌面壳会在启动时于主程序同目录查找该文件（也接受带
target triple 后缀的名字），或用 `BUDIAN_BACKEND_BIN` 指定路径。

- 打包机需要 Python 3.12+；PyInstaller 与后端依赖在打包时安装，不进仓库。
- **Linux 打包机还需要 `objdump`**（`apt-get install binutils`）：PyInstaller 6.x 用它
  分析二进制依赖，缺失会直接报 `On Linux, objdump is required` 并中断构建。
- 脚本用 `--add-data "<repo>/dist:dist"` 把前端一并塞进可执行文件；冻结后
  `sidecar_entry.py` 会把 `BUDIAN_UI_DIR` 指向解包目录里的 `dist/`，`config.resolve_ui_dir()`
  也会在读不到环境变量时回退到 `sys._MEIPASS/dist`。缺这一步的表现是：后端起来了，
  但窗口一片空白、`GET /` 返回 404。
- 若本机有 `rustc`，脚本会额外复制一份带目标三元组后缀的名字
  （`budian-harness-sidecar-x86_64-unknown-linux-gnu`），这是 Tauri `externalBin`
  打包时找的文件名；没有 `rustc` 时脚本会提示手工改名。
- 必须在目标平台各自构建（macOS 上出 macOS 二进制）。
- 尚未在本仓库开发容器验证（无 Rust、也无目标平台环境）；脚本只做了
  `bash -n` 与入口文件 `py_compile` 检查。
