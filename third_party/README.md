# third_party

本目录存放 Budian Harness 直接使用或修改的开源项目**源码**，随仓库一起分发：
用户安装桌面端时不需要另外下载这些项目（依赖在打包阶段解析并打进安装包）。

## agent-browser

- 上游：https://github.com/vercel-labs/agent-browser
- 版本：`0.45.0`，提交 `8e9f220d597179f9176e1b0c99f569fd2ef40f8e`（2026-12-11）
- 许可：Apache License 2.0（见 `agent-browser/LICENSE`，保留原样）
- 用途：后端原生工具 `browser` 的浏览器自动化后端。工具通过 argv 调用 CLI，
  不经过 shell，输出原样返回，因此不损失 CLI 的能力与精度。
- 修改：当前为**未修改的上游源码**。若后续需要改动，必须在本文件记录改动点、
  原因和上游同步方式，并保留 Apache-2.0 的版权与 NOTICE 要求。

### 在本机使用

源码运行由 `./start.sh` 自动把固定版本的 CLI 安装到
`~/.budian-harness/tools/agent-browser`；也可用 `BUDIAN_BROWSER_TOOLS_DIR`
改变位置，或用 `BUDIAN_BROWSER_CLI` 显式指向已有可执行文件。

### 构建（桌面打包阶段）

上游 `package.json` 的 `optionalDependencies` 按平台分发预编译 CLI
（如 `@agent-browser/cli-linux-arm64-gnu`）。`desktop/build-sidecar.sh`
会把对应平台的 `agent-browser` 原生二进制打进 sidecar，`browser.py` 在
PyInstaller 运行时直接从内置资源解析，不依赖用户全局安装 Node/npm。

浏览器运行时优先复用系统 Chrome/Chromium（CLI 自动发现）。后端 `browser`
工具在首次需要且未找到浏览器时，会先查找本机 Playwright 缓存里的
Chromium/headless shell；仍找不到再执行一次 `agent-browser install` 并重试，
可用 `BUDIAN_BROWSER_AUTO_INSTALL=0` 关闭自动安装。该兜底不在后端启动时触发。

Linux ARM64 没有官方 Chrome for Testing 构建，因此该平台需要系统 Chromium
或本机 Playwright Chromium（也可通过 `--executable-path` 显式指定）。
桌面安装包仍建议附带或复用系统 Chromium。
