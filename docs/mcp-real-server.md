# 用真实 MCP 服务器验证 stdio 客户端

本文记录用**真实的第三方 MCP 服务器**（官方 filesystem 服务器）验证
`backend/budian_harness/mcp.py` 的结果，补充 `docs/mcp-and-browser.md` 中
只用本地假服务器覆盖的部分。验证时间：2026-12-12。

## 环境

- aarch64 Ubuntu 24.04（proot），Node v24.22.1，npm 11.19.1
- Python 3.12.15
- 客户端：`backend/budian_harness/mcp.py`（stdio JSON-RPC，协议版本 `2024-11-05`）
- 未提交任何服务器依赖或临时脚本；`/tmp` 下的内容可随时删除

## 安装

```sh
npm install --prefix /tmp/mcp-srv @modelcontextprotocol/server-filesystem@latest
```

实际安装结果：

| 项目 | 值 |
| --- | --- |
| 包名 | `@modelcontextprotocol/server-filesystem` |
| 版本 | **2.4.3**（`latest`，安装时 13 个依赖包，约 38 MB） |
| 入口 | `node_modules/@modelcontextprotocol/server-filesystem/dist/index.js` |
| `bin` | `mcp-server-filesystem` → `dist/index.js` |
| 引擎要求 | Node >= 24 |

入口以安装后 `package.json` 的 `bin` 为准（该包没有 `main` 字段，`bin` 指向
`dist/index.js`）：

```sh
node -e "const p=require('/tmp/mcp-srv/node_modules/@modelcontextprotocol/server-filesystem/package.json'); console.log(p.version, p.bin)"
# 2.4.3 { 'mcp-server-filesystem': 'dist/index.js' }
```

> 另一个候选 `@modelcontextprotocol/server-everything` 未使用；本次 filesystem
> 包在 aarch64 + Node 24 上安装、启动、调用均正常。

## 配置

临时数据目录 `/tmp/mcp-live-data/mcp_servers.json`：

```json
{
  "servers": {
    "fs": {
      "command": "node",
      "args": [
        "/tmp/mcp-srv/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js",
        "/tmp/mcp-workspace"
      ]
    }
  }
}
```

工作区里准备 `hello.txt`、`sub/nested.txt`，以及一个约 110 KB 的 `big.txt`
用于大结果测试。真实场景可直接用 `npx -y @modelcontextprotocol/server-filesystem <dir>`
或写本机绝对路径。

## 验证输出摘要

一次性脚本（`/tmp/mcp_live_probe.py`，未提交）直接用 `MCPManager(data_dir)`
走完整链路：`initialize` → `tools/list` → `tools/call`。

`list_tools()` 返回 16 个工具：

```text
fs/read_file              fs/read_text_file        fs/read_media_file
fs/read_multiple_files    fs/write_file            fs/append_file
fs/edit_file              fs/create_directory      fs/list_directory
fs/list_directory_with_sizes  fs/directory_tree    fs/move_file
fs/copy_file              fs/search_files          fs/get_file_info
fs/list_allowed_directories
```

真实调用（只读）：

```text
read_file("/tmp/mcp-workspace/hello.txt")
  → "hello from real mcp\n"

list_directory("/tmp/mcp-workspace")
  → [FILE] hello.txt
    [DIR] sub
```

工具层 `backend/budian_harness/tools/mcp.py`：

- `MCPListTool`：`is_error=False`，13,915 字符，含工具名、描述和完整
  `inputSchema`，文本原样输出。
- `MCPCallTool(read_file)`：`is_error=False`，内容与客户端原始文本块逐字节一致。
- 读不存在的文件：`is_error=True`，文本为
  `ENOENT: no such file or directory, lstat '.../nope.txt'`，可读。
- 参数缺失：`is_error=True`，
  `Input validation error: Invalid arguments for tool read_file: path: ...`。
  服务器把参数错误放在 `content` 文本块里并置 `isError`，工具层正确透传。

`structuredContent` 也会随结果返回（filesystem 服务器实现了它），
客户端保留在原始结果里，工具层只把结构化数据放进 `ToolResult.data`，
模型的文本视图仍是原始文本块。

## 边界测试

| 场景 | 结果 |
| --- | --- |
| 配置不存在的命令 `definitely-not-real-mcp-binary` | 0.01 s 内抛 `MCPError`：`MCP 服务器 ghost 的命令不存在：...`，不卡死 |
| 服务器不响应 `initialize`（`sleep 60`，客户端 `timeout=1s`） | 1.04 s 抛 `MCPError`：`在 1s 内没有响应 initialize`；子进程被回收，`close()` 立即返回 |
| 服务器先写 stderr 再挂起 | 超时错误里带 `服务器 stderr：silent server started`，便于排查 |
| 服务器在 `tools/list` 时崩溃 | 在途调用立即得到 `已断开。`，下一次调用自动重启服务器并成功 |
| 读取约 110 KB 文本 | **修复前**：读取任务崩溃并让调用挂到 30 s 超时；**修复后**：1.85 s 返回 110,110 字符 |

## 发现并修复的问题

真实服务器暴露了三个假服务器测试覆盖不到的问题，均在
`backend/budian_harness/mcp.py` 修复，并新增**不依赖网络**的回归测试
`backend/tests/test_mcp_robustness.py`（3 个用例，约 6 s）：

1. **64 KiB 单行上限打挂读取循环（严重）**
   stdio 传输是一行一条 JSON-RPC 消息，而 `asyncio` 的 `StreamReader`
   默认单行上限 64 KiB。真实 filesystem 服务器读一个 110 KB 文件就会让
   `readline()` 抛 `ValueError: Separator is not found, and chunk exceed the limit`。
   旧实现没有捕获该异常：读取任务直接死掉，对应的 future 永远不完成，
   调用一直挂到 30 s 超时，且此后该客户端的所有调用都不可用
   （`MCPManager` 是会话级长生命周期对象）。
   修复：创建子进程时把 `limit` 提升到 32 MiB（`MAX_MESSAGE_BYTES`），
   并让读取循环捕获异常、以可读 `MCPError` 失败所有在途 future、
   杀掉并重置子进程，使下一次调用可以重新拉起服务器。
2. **initialize 超时后留下半启动客户端**
   握手超时后 `_process` 仍非空，后续调用会继续向同一个不响应的进程写请求，
   每次都再等一个完整超时，进程只有 `close()` 时才被清理。
   修复：`start()` 中除 `FileNotFoundError`/`OSError` 外的任何失败（含超时、
   非法 initialize 响应）都立即终止子进程并重置状态，下次调用重新握手。
3. **子进程中途退出后写入死管道；stderr 只在 EOF 才可见**
   读取循环在 EOF 时登记了 `已断开`，但没有清空 `_process`，后续请求会写进
   已关闭的 stdin，抛出未包装的 `OSError`/`RuntimeError`（工具层只捕获
   `MCPError`）。同时 `stderr_tail` 只在 stderr EOF 时才赋值，进程还活着时
   超时错误里看不到任何 stderr。
   修复：读取循环结束时重置进程与工具缓存（下一次调用自动重启）；
   写管道失败包装成 `MCPError`；stderr 增量累积并附加到超时错误里。

回归测试覆盖：大结果单行、initialize 超时（子进程不泄漏 + stderr 可见）、
子进程崩溃后自动重启。原有 `backend/tests/test_mcp.py` 未改动。

```sh
cd backend
python3 -m pytest -q tests/test_mcp.py tests/test_mcp_robustness.py
# 10 passed
```

## 是否建议把真实服务器测试纳入 CI

**结论：不建议放进默认 CI；建议作为可选的 nightly 任务。**

理由：

- **联网**：`npm install` 依赖 npm registry，CI 断网、镜像抖动或上游撤回版本
  都会造成假失败；默认流水线应保持确定性。
- **体积与耗时**：本次安装 38 MB、13 个包，加上 Node 运行时；每次 CI 拉取
  不划算，缓存也会随 `@latest` 漂移。
- **可重复性**：`@latest` 不是固定输入，服务器升级可能改变工具集合或输出，
  会让断言周期性失效。
- **已有覆盖**：真实服务器暴露的协议层问题已经沉淀为离线回归测试
  （`test_mcp_robustness.py`），默认 CI 跑这些即可；真实链路验证更适合
  手工/夜间执行。

如果确实要做 nightly：

1. 固定版本（如 `server-filesystem@2.4.3`），不用 `latest`；
2. 预装到缓存目录，复用 npm cache 与 `node_modules`；
3. 单独 job、`continue-on-error`，失败只告警不阻塞合并；
4. 只跑只读工具（`read_text_file`、`list_directory`），不写用户目录；
5. 设置整体超时（例如 5 分钟），避免服务器挂起拖住流水线。

复现命令（离线回归测试）：

```sh
cd backend && python3 -m pytest -q tests/test_mcp_robustness.py
```
