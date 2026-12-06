# 桌面客户端（Tauri 2）

**开发中，尚不可视为完整交付**：桌面客户端方案通过 sidecar 自动启动本机后端，并加载内置 Web UI；无需预先启动 8787。安全竞态和三平台安装验证仍待解决；稳定 origin 与 WebView 设置持久化尚需在真实桌面环境验证。
脚手架位于 [`src-tauri/`](../src-tauri/)，打包入口位于 [`desktop-packaging/`](../desktop-packaging/)；目标为 Linux deb/AppImage、Windows msi/nsis、macOS dmg。

## 现状与诚实边界

- **本仓库的开发环境（手机 proot Ubuntu）没有 Rust 工具链**，本脚手架从未在本机
  `cargo build` 过。它能被 CI 或任意装好 Rust 的桌面机构建，但"可编译"目前是
  基于对官方模板的最小改写 + 人工复查，**不是**本机实测结论。
- 本机可运行隔离的 Python sidecar 测试及 JSON/YAML 语法检查；这些不能代替安装包验证。`desktop-packaging/test_sidecar.py` 不使用用户数据，也不访问 8787。
- 安装包**不由本仓库开发环境产出**，一律走 CI 或用户桌面机。
- 应用未签名：Windows SmartScreen 与 macOS Gatekeeper 首次运行会弹警告
  （处理方式见"验收清单"）。

## 启动与安全边界

sidecar 独占绑定 `127.0.0.1:49293`（可通过 `BUDIAN_DESKTOP_PORT` 指定其他非 8787 的固定端口），持有监听 socket 直到退出；端口占用则启动失败，绝不连接占用它的服务。启动完成且健康检查成功后才经子进程管道向桌面端报告地址和一次性引导秘密。后端使用随机 API token；一次性引导页面通过同源登录换取 HttpOnly、SameSite cookie。后端 Host/Origin 防护仍生效，桌面窗口不导航到外部网站。关闭应用时仅操作自己启动的子进程，不按 PID 搜索、不接管或关闭 8787。启动失败或子进程停止会显示错误页；按产品要求，不增加托盘菜单。

默认数据目录为 `~/.budian-harness-desktop`，与现有 Web 服务隔离，不会清空或自动迁移原有数据。显式设置 `BUDIAN_DATA_DIR` 可选择其他目录，但不建议多个后端共享同一目录。UI 的语言、主题、onboarding 和工作区名使用 localStorage；固定端口和非无痕 WebView 旨在保留这些设置，Python 隔离测试已检查重启使用相同端口，**实际 WebView 持久化仍待真机验证**。更换端口会改变 origin，不会自动继承旧 Web UI 或旧端口的设置。

引导秘密存在于短暂本地 URL，token 和 cookie 仅针对本次进程；本地同用户恶意程序、进程内存/管道读取不在保护范围。若后端异常退出后端口被立即劫持，webview 连接仍存在竞争窗口，尚需真实平台测试和进一步加固；不要视为抵御恶意本地进程的安全边界。强制终止、系统崩溃下不保证优雅完成后台任务。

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
# 安装 Python 3.12，使用隔离环境后：
python -m pip install ./backend "pyinstaller>=6,<7"
python desktop-packaging/build.py       # 必须在目标平台和架构上执行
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
| 3 | **sidecar 生命周期与隔离** | 不启 8787 启动；再与已有 8787 并存，关闭桌面端确认原服务仍在；测试启动失败、异常退出和重新启动 | ❌ |
| 4 | **WS 流式** | 发一条消息，观察逐 token 流式渲染与中断/续传表现 | ❌（后端 WS 本身已有 E2E，桌面 webview 内的实测必须真机） |
| 5 | **附件与图片上传** | 分别测试接近 10,000,000 字节的文件和受支持的图片；确认上传与图片理解，并测试超限时提示 | ❌ |
| 6 | **三平台 webview UI 检查** | WebView2（Win）/ WebKitGTK（Linux）/ WKWebView（macOS）下过一遍样式：中英切换、暗色主题、滚动条、右键菜单、窗口缩放 | ❌ |
| 7 | 未签名提示 | Windows SmartScreen「仍要运行」；macOS 右键打开或 `xattr -d com.apple.quarantine` | ❌ |

## CI 上线后需要你做的

1. 确认 GitHub 上所选分支包含桌面客户端和 workflow 文件。
2. Actions 页确认 `desktop-build` 出现，先手动 Run workflow 跑一次 dispatch，
   看三平台是否全绿；红了把日志贴回来修。
3. 全绿后按上面的验收清单 2–7 在三台真机上过一遍。
4. 想发版：推 `v*` tag，检查 draft Release 内容后 publish。
5. 后续若要签名/公证：Windows 需要代码签名证书，macOS 需要 Apple Developer
   账号（`APPLE_CERTIFICATE` 等 secret），本 workflow 未包含这部分。
