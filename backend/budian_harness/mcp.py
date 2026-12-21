"""Minimal MCP (Model Context Protocol) client over stdio.

Scope: exactly what the harness needs to expose MCP tools to the model —
``initialize``, ``tools/list`` and ``tools/call``. Transport is the MCP stdio
transport: newline-delimited JSON-RPC 2.0 on the child process's stdin/stdout.

Design: servers are configured in ``<data_dir>/mcp_servers.json`` and started
lazily on first use, so a broken server never blocks session startup. Tool
schemas are only fetched when the model asks for them (the system prompt keeps
nothing but a one-line index), which keeps the prompt small.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__ as VERSION

PROTOCOL_VERSION = "2024-11-05"
CLIENT_INFO = {"name": "budian-harness", "version": VERSION}
DEFAULT_TIMEOUT = 30.0
CONFIG_FILE = "mcp_servers.json"
# stdio transport is newline-delimited: one JSON-RPC message is one line. The
# asyncio default (64 KiB) is far too small for real servers — reading a 100 KB
# file already overflows it and used to kill the reader loop for good.
MAX_MESSAGE_BYTES = 32 * 1024 * 1024


class MCPError(Exception):
    """A configured MCP server could not be reached or returned an error."""


@dataclass
class MCPServerConfig:
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None


@dataclass
class MCPToolInfo:
    server: str
    name: str
    description: str
    input_schema: dict[str, Any]


def load_server_configs(data_dir: Path) -> list[MCPServerConfig]:
    """Read ``mcp_servers.json``; malformed entries are skipped, not fatal."""
    path = data_dir / CONFIG_FILE
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    servers = raw.get("servers") if isinstance(raw, dict) else None
    if not isinstance(servers, dict):
        return []
    configs: list[MCPServerConfig] = []
    for name, spec in servers.items():
        if not isinstance(name, str) or not isinstance(spec, dict):
            continue
        command = spec.get("command")
        if not isinstance(command, str) or not command.strip():
            continue
        args = spec.get("args")
        env = spec.get("env")
        cwd = spec.get("cwd")
        configs.append(
            MCPServerConfig(
                name=name,
                command=command,
                args=[str(a) for a in args] if isinstance(args, list) else [],
                env={str(k): str(v) for k, v in env.items()} if isinstance(env, dict) else {},
                cwd=cwd if isinstance(cwd, str) else None,
            )
        )
    return configs


class MCPClient:
    """One running MCP server process."""

    def __init__(self, config: MCPServerConfig, *, timeout: float = DEFAULT_TIMEOUT):
        self.config = config
        self.timeout = timeout
        self._process: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._stderr: asyncio.Task[None] | None = None
        # Serialises lazy startup: concurrent list_tools/call_tool calls must
        # not spawn two children or write before initialize completes.
        self._start_lock = asyncio.Lock()
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._tool_cache: list[MCPToolInfo] | None = None
        self.stderr_tail: str = ""

    async def start(self) -> None:
        async with self._start_lock:
            await self._start_locked()

    async def _ensure_started(self) -> None:
        async with self._start_lock:
            if self._process is None:
                await self._start_locked()

    async def _start_locked(self) -> None:
        """Spawn + handshake; caller holds ``self._start_lock``."""
        if self._process is not None:
            return
        # The MCP server is third-party code: never hand it the backend's own
        # credentials. Strip every inherited BUDIAN_* variable first (matched
        # case-insensitively), then apply entries explicitly configured for
        # this server so mcp_servers.json can still provide the env it needs.
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith("BUDIAN_")
        }
        env.update(self.config.env)
        try:
            self._process = await asyncio.create_subprocess_exec(
                self.config.command,
                *self.config.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=self.config.cwd,
                limit=MAX_MESSAGE_BYTES,
            )
        except FileNotFoundError:
            raise MCPError(f"MCP 服务器 {self.config.name} 的命令不存在：{self.config.command}") from None
        except OSError as exc:
            raise MCPError(f"MCP 服务器 {self.config.name} 启动失败：{exc}") from None
        try:
            self._reader = asyncio.create_task(self._read_loop())
            self._stderr = asyncio.create_task(self._drain_stderr())
            result = await self._send_request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": CLIENT_INFO,
                },
            )
            if not isinstance(result, dict):
                raise MCPError(f"MCP 服务器 {self.config.name} 返回了无效的 initialize 响应。")
            await self._notify("notifications/initialized", {})
        except BaseException:
            # A server that never finishes the handshake is unusable. Kill it
            # instead of keeping a half-started client for the whole session.
            await self._shutdown(grace=0.0)
            raise

    async def _drain_stderr(self) -> None:
        process = self._process
        assert process is not None and process.stderr is not None
        while True:
            line = await process.stderr.readline()
            if not line:
                break
            # Update the tail while the server runs: it is attached to timeout
            # and disconnect errors, where the process may still be alive.
            self.stderr_tail = (self.stderr_tail + line.decode("utf-8", errors="replace"))[-8192:]

    def _stderr_hint(self) -> str:
        tail = self.stderr_tail.strip()
        if not tail:
            return ""
        return f"服务器 stderr：{tail[-500:]}"

    def _fail_pending(self, error: MCPError) -> None:
        pending = list(self._pending.values())
        self._pending.clear()
        for future in pending:
            if not future.done():
                future.set_exception(error)

    async def _read_loop(self) -> None:
        process = self._process
        assert process is not None and process.stdout is not None
        error: MCPError | None = None
        try:
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    message = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if not isinstance(message, dict):
                    continue
                if "method" in message:
                    # Server-initiated request/notification: never treat it as
                    # the response to a pending client request, even if ids
                    # collide. Only responses carry result/error without method.
                    continue
                if "result" not in message and "error" not in message:
                    continue
                msg_id = message.get("id")
                if isinstance(msg_id, bool) or not isinstance(msg_id, (int, str)):
                    continue
                future = self._pending.pop(msg_id, None)
                if future is not None and not future.done():
                    future.set_result(message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # e.g. StreamReader line-length overrun
            error = MCPError(
                f"MCP 服务器 {self.config.name} 的响应无法读取：{exc}。"
                "服务器返回的消息可能超过客户端缓冲上限。"
            )
        if error is None:
            error = MCPError(f"MCP 服务器 {self.config.name} 已断开。")
        self._fail_pending(error)
        # The pipe (or the child) is gone: reset so a later call restarts the
        # server instead of writing into a dead stdin.
        if self._process is process:
            self._process = None
            self._tool_cache = None
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(process.wait(), timeout=2)
        except (asyncio.TimeoutError, ProcessLookupError):
            pass

    async def _shutdown(self, *, grace: float) -> None:
        for task in (self._reader, self._stderr):
            if task is not None:
                task.cancel()
        self._reader = None
        self._stderr = None
        process, self._process = self._process, None
        self._tool_cache = None
        self._fail_pending(MCPError(f"MCP 服务器 {self.config.name} 已关闭。"))
        if process is None:
            return
        try:
            if process.stdin is not None and not process.stdin.is_closing():
                process.stdin.close()
        except Exception:
            pass
        if process.returncode is not None:
            return
        try:
            await asyncio.wait_for(process.wait(), timeout=max(grace, 0.01))
        except asyncio.TimeoutError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except (asyncio.TimeoutError, ProcessLookupError):
                pass
        except ProcessLookupError:
            pass

    def _write(self, message: dict[str, Any]) -> None:
        if self._process is None or self._process.stdin is None:
            raise MCPError(f"MCP 服务器 {self.config.name} 未运行。")
        payload = json.dumps(message, ensure_ascii=False).encode("utf-8")
        self._process.stdin.write(payload + b"\n")

    async def _request(self, method: str, params: dict[str, Any]) -> Any:
        await self._ensure_started()
        return await self._send_request(method, params)

    async def _send_request(self, method: str, params: dict[str, Any]) -> Any:
        """Send one request to an already-started server."""
        if self._process is None:
            raise MCPError(f"MCP 服务器 {self.config.name} 未运行。")
        self._next_id += 1
        msg_id = self._next_id
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = future
        try:
            self._write({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params})
        except MCPError:
            self._pending.pop(msg_id, None)
            raise
        except (OSError, RuntimeError) as exc:
            self._pending.pop(msg_id, None)
            raise MCPError(f"MCP 服务器 {self.config.name} 的输入管道已断开：{exc}") from None
        process = self._process
        if process is None or process.stdin is None:
            self._pending.pop(msg_id, None)
            raise MCPError(f"MCP 服务器 {self.config.name} 未运行。")
        try:
            await process.stdin.drain()
        except (OSError, RuntimeError) as exc:
            self._pending.pop(msg_id, None)
            raise MCPError(f"MCP 服务器 {self.config.name} 的输入管道已断开：{exc}") from None
        try:
            message = await asyncio.wait_for(future, timeout=self.timeout)
        except asyncio.TimeoutError:
            self._pending.pop(msg_id, None)
            hint = self._stderr_hint()
            raise MCPError(
                f"MCP 服务器 {self.config.name} 在 {self.timeout:g}s 内没有响应 {method}。"
                + (f"（{hint}）" if hint else "")
            ) from None
        if "error" in message:
            error = message["error"]
            raise MCPError(f"MCP 服务器 {self.config.name} 返回错误：{error}")
        return message.get("result")

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        process = self._process
        if process is None or process.stdin is None:
            raise MCPError(f"MCP 服务器 {self.config.name} 未运行。")
        try:
            self._write({"jsonrpc": "2.0", "method": method, "params": params})
            await process.stdin.drain()
        except (OSError, RuntimeError) as exc:
            raise MCPError(f"MCP 服务器 {self.config.name} 的输入管道已断开：{exc}") from None

    async def list_tools(self, *, refresh: bool = False) -> list[MCPToolInfo]:
        if self._tool_cache is not None and not refresh:
            return self._tool_cache
        result = await self._request("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise MCPError(f"MCP 服务器 {self.config.name} 的 tools/list 响应无效。")
        info: list[MCPToolInfo] = []
        for tool in tools:
            if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
                continue
            schema = tool.get("inputSchema")
            info.append(
                MCPToolInfo(
                    server=self.config.name,
                    name=tool["name"],
                    description=str(tool.get("description") or ""),
                    input_schema=schema if isinstance(schema, dict) else {"type": "object"},
                )
            )
        self._tool_cache = info
        return info

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = await self._request("tools/call", {"name": name, "arguments": arguments})
        if not isinstance(result, dict):
            raise MCPError(f"MCP 服务器 {self.config.name} 的 tools/call 响应无效。")
        return result

    async def close(self) -> None:
        await self._shutdown(grace=5.0)


class MCPManager:
    """Owns configured servers and the lazy clients for them."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.configs = load_server_configs(data_dir)
        self._clients: dict[str, MCPClient] = {}

    def server_names(self) -> list[str]:
        return [config.name for config in self.configs]

    def has_servers(self) -> bool:
        return bool(self.configs)

    def client(self, name: str) -> MCPClient:
        for config in self.configs:
            if config.name == name:
                client = self._clients.get(name)
                if client is None:
                    client = MCPClient(config)
                    self._clients[name] = client
                return client
        raise MCPError(f"未知的 MCP 服务器：{name}")

    async def list_tools(self, server: str | None = None) -> list[MCPToolInfo]:
        names = [server] if server else self.server_names()
        tools: list[MCPToolInfo] = []
        for name in names:
            tools.extend(await self.client(name).list_tools())
        return tools

    async def close(self) -> None:
        for client in self._clients.values():
            await client.close()
        self._clients.clear()
