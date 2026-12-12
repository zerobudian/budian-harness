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
- 可执行文件解析顺序：`BUDIAN_BROWSER_CLI` → `third_party/agent-browser/bin` →
  `PATH` 中的 `agent-browser`。
- 浏览器运行时（Chromium/Chrome）不在运行时下载：由桌面安装包附带，或用
  `--executable-path` 指向系统浏览器。Linux ARM64 没有官方 Chrome for Testing。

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
