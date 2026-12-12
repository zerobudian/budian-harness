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

```sh
# 开发期：二进制可由 npm 安装，或用 BUDIAN_BROWSER_CLI 指向已构建的产物
npm install -g agent-browser
export BUDIAN_BROWSER_CLI="$(command -v agent-browser)"
```

### 构建（桌面打包阶段）

上游 `package.json` 的 `optionalDependencies` 按平台分发预编译 CLI
（如 `@agent-browser/cli-linux-arm64-gnu`）。桌面安装包应把对应平台的
`agent-browser` 二进制放进应用资源目录，并把 `BUDIAN_BROWSER_CLI` 指向它。

浏览器运行时（Chrome for Testing）**不受 Linux ARM64 支持**：上游只提供
x64 版本。桌面端需要在安装包里附带或复用系统 Chromium，并通过
`--executable-path` 指定；本仓库不在运行时下载浏览器。
