# MCP 支持与浏览器工具

## 浏览器工具（`browser`）

后端原生工具 `browser` 调用随仓库分发的
[`agent-browser`](../third_party/README.md) CLI，每次调用转发一条命令：

```text
browser("open https://example.com")
browser("snapshot -i")          →  - button "登录" [ref=e1]
browser("click @e1")
browser("get url")
```

- 不经过 shell，参数用 `shlex` 分词后以 argv 执行，避免注入。
- 输出原样返回（最多 2,000,000 字符），**不做摘要或能力裁剪**：snapshot 精度、
  ref 语义、截图、trace、network、登录态全部由 CLI 负责。
- 可执行文件解析顺序：`BUDIAN_BROWSER_CLI` → 桌面 sidecar 内置 CLI →
  `third_party/agent-browser/bin` → `BUDIAN_BROWSER_TOOLS_DIR` 中的受管 CLI →
  `PATH` 中的 `agent-browser`。
- `./start.sh` 首次运行会通过 npm 安装固定版本的 `agent-browser` 原生二进制到
  `~/.budian-harness/tools/agent-browser`（可用 `BUDIAN_BROWSER_TOOLS_DIR` 覆盖）；
  后端首次调用浏览器工具时若仍缺少 CLI，会在本次调用内再尝试一次同样的安装。
  桌面包构建时会把 CLI 原生二进制直接打进 sidecar，不依赖用户全局安装 Node/npm。
- 浏览器运行时优先复用系统 Chrome/Chromium（由 CLI 自动发现）。缺失时，工具先查找
  本机 Playwright 缓存里的 Chromium/headless shell；仍找不到再运行一次
  `agent-browser install` 并重试原命令。不会在后端启动时下载。
- Linux ARM64 没有官方 Chrome for Testing 构建，该平台需系统 Chromium 或本机
  Playwright Chromium；也可用 `--executable-path` / `AGENT_BROWSER_EXECUTABLE_PATH`
  显式指定。自动安装可通过 `BUDIAN_BROWSER_AUTO_INSTALL=0` 关闭。

## MCP

配置写在 `<data_dir>/mcp_servers.json`：

```json
{
  "servers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/dir"],
      "env": {},
      "cwd": null
    }
  }
}
```

- 服务器**按需启动**：第一次调用 `mcp_list` / `mcp_call` 时才拉起子进程，
  配置坏了不会拖垮会话启动。
- 系统提示里**只留服务器名字的索引**，具体工具名和参数结构通过 `mcp_list`
  按需读取，避免把冷门工具的 schema 常驻上下文。
- 传输：MCP stdio（换行分隔的 JSON-RPC 2.0），支持 `initialize`、
  `tools/list`、`tools/call`。
- 返回的 `content` 文本块原样拼接；图片/资源块保留类型摘要，不静默丢弃。
- 协议错误、超时（默认 30s）、启动失败都会以可读错误返回给模型，不吞异常。

## 验证

```sh
cd backend
python3 -m pytest -q tests/test_mcp.py tests/test_browser_tool.py
```
