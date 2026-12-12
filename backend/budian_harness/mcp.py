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

PROTOCOL_VERSION = "2024-11-05"
CLIENT_INFO = {"name": "budian-harness", "version": "0.1.0"}
DEFAULT_TIMEOUT = 30.0
CONFIG_FILE = "mcp_servers.json"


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
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._tool_cache: list[MCPToolInfo] | None = None
        self.stderr_tail: str = ""

    async def start(self) -> None:
        if self._process is not None:
            return
        env = dict(os.environ)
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
            )
        except FileNotFoundError:
            raise MCPError(f"MCP 服务器 {self.config.name} 的命令不存在：{self.config.command}") from None
        except OSError as exc:
            raise MCPError(f"MCP 服务器 {self.config.name} 启动失败：{exc}") from None
        self._reader = asyncio.create_task(self._read_loop())
        self._stderr = asyncio.create_task(self._drain_stderr())
        result = await self._request(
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

    async def _drain_stderr(self) -> None:
        assert self._process is not None and self._process.stderr is not None
        chunks: list[str] = []
        while True:
            line = await self._process.stderr.readline()
            if not line:
                break
            chunks.append(line.decode("utf-8", errors="replace"))
            if sum(len(c) for c in chunks) > 8192:
                chunks.pop(0)
        self.stderr_tail = "".join(chunks)[-8192:]

    async def _read_loop(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        while True:
            line = await self._process.stdout.readline()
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
            msg_id = message.get("id")
            if msg_id is None:
                continue
            future = self._pending.pop(msg_id, None)
            if future is not None and not future.done():
                future.set_result(message)
        for future in self._pending.values():
            if not future.done():
                future.set_exception(MCPError(f"MCP 服务器 {self.config.name} 已断开。"))
        self._pending.clear()

    def _write(self, message: dict[str, Any]) -> None:
        if self._process is None or self._process.stdin is None:
            raise MCPError(f"MCP 服务器 {self.config.name} 未运行。")
        payload = json.dumps(message, ensure_ascii=False).encode("utf-8")
        self._process.stdin.write(payload + b"\n")

    async def _request(self, method: str, params: dict[str, Any]) -> Any:
        if self._process is None:
            await self.start()
        self._next_id += 1
        msg_id = self._next_id
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = future
        self._write({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params})
        assert self._process is not None and self._process.stdin is not None
        await self._process.stdin.drain()
        try:
            message = await asyncio.wait_for(future, timeout=self.timeout)
        except asyncio.TimeoutError:
            self._pending.pop(msg_id, None)
            raise MCPError(f"MCP 服务器 {self.config.name} 在 {self.timeout:g}s 内没有响应 {method}。") from None
        if "error" in message:
            error = message["error"]
            raise MCPError(f"MCP 服务器 {self.config.name} 返回错误：{error}")
        return message.get("result")

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params})
        if self._process is not None and self._process.stdin is not None:
            await self._process.stdin.drain()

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
        if self._reader:
            self._reader.cancel()
        if self._stderr:
            self._stderr.cancel()
        if self._process is not None:
            try:
                self._process.stdin.close()
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._process.wait(), timeout=5)
            except (asyncio.TimeoutError, ProcessLookupError):
                self._process.kill()
            self._process = None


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
