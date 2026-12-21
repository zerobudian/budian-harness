"""Phase 2B auxiliary regressions: M7, M12, M13, L4, L5.

Only exercises the five isolated modules (prewarm, mcp, media, directives,
compression) with small fake servers/images so the targeted suite stays fast.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from budian_harness.compression import TextGZipMiddleware, _accepts_gzip
from budian_harness.directives import append_rules_to_agents_md
from budian_harness.media import (
    MAX_ANIMATION_DIMENSION,
    MAX_ANIMATION_FRAMES,
    MediaError,
    _encode_animated,
    normalize_image,
)
from budian_harness.mcp import MCPClient, MCPError, MCPManager, MCPServerConfig
from budian_harness.prewarm import CachePrewarmer
from budian_harness.providers.base import ChatRequest, Chunk, Message


# ---------------------------------------------------------------------------
# M7: prewarm must not send shadow requests while a run is active in the store
# ---------------------------------------------------------------------------


class _RecordingProvider:
    name = "recording"

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


class _FakeStore:
    def __init__(self) -> None:
        self.active: set[str] = {"s1"}

    def get_session(self, session_id: str):
        return {"id": session_id, "archived": 0}

    def active_run(self, session_id: str):
        return {"id": "run-1", "status": "running"} if session_id in self.active else None


class _FakeRuntime:
    def __init__(self) -> None:
        self.store = _FakeStore()
        self._session_locks: dict[str, asyncio.Lock] = {}
        self.provider_router = None
        self.provider = _RecordingProvider()


@pytest.mark.asyncio
async def test_prewarm_skips_store_active_run_and_resumes_after_finish():
    runtime = _FakeRuntime()
    prewarmer = CachePrewarmer(runtime, interval=300)
    prewarmer.record(
        session_id="s1",
        model="m",
        effort=None,
        messages=[Message(role="user", content="hello")],
    )

    skipped = await prewarmer.run_once()
    assert skipped["attempts"] == 0
    assert skipped["skipped"] == 1
    assert runtime.provider.requests == []

    runtime.store.active.clear()
    warmed = await prewarmer.run_once()
    assert warmed["attempts"] == 1 and warmed["ok"] == 1
    assert len(runtime.provider.requests) == 1
    assert runtime.provider.requests[0].session_id == "s1"


# ---------------------------------------------------------------------------
# M12: MCP lazy startup is serialized per server; failed starts reap children
# ---------------------------------------------------------------------------

_CONCURRENT_SERVER = '''#!/usr/bin/env python3
import json, os, sys, time

open(sys.argv[1], "a").write(str(os.getpid()) + "\\n")

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        time.sleep(0.15)
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake", "version": "1"},
        }})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{
            "name": "echo", "description": "echo",
            "inputSchema": {"type": "object"},
        }]}})
'''

_INVALID_INIT_SERVER = '''#!/usr/bin/env python3
import json, os, sys

open(sys.argv[1], "a").write(str(os.getpid()) + "\\n")

for line in sys.stdin:
    if not line.strip():
        continue
    msg = json.loads(line)
    if msg.get("method") == "initialize":
        sys.stdout.write(json.dumps({
            "jsonrpc": "2.0", "id": msg["id"], "result": 42,
        }) + "\\n")
        sys.stdout.flush()
'''


def _write_servers(tmp_path: Path, command: str, args: list[str]) -> None:
    (tmp_path / "mcp_servers.json").write_text(
        json.dumps({"servers": {"fake": {"command": command, "args": args}}}),
        encoding="utf-8",
    )


def _pid_gone(pid: int) -> bool:
    """只有进程真正消失（已被父进程回收）才算 gone；zombie 不算。"""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    # 仍能发信号：进程存在（包括尚未 waitpid 回收的 Z 状态僵尸），不能算清理完成。
    return False


async def _wait_pid_gone(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _pid_gone(pid):
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.mark.asyncio
async def test_concurrent_mcp_list_starts_only_one_server_process(tmp_path):
    script = tmp_path / "server.py"
    script.write_text(_CONCURRENT_SERVER, encoding="utf-8")
    pid_file = tmp_path / "spawned.pids"
    _write_servers(tmp_path, "python3", [str(script), str(pid_file)])
    manager = MCPManager(tmp_path)
    try:
        results = await asyncio.gather(
            *(manager.list_tools() for _ in range(5)),
            return_exceptions=True,
        )
        for result in results:
            assert not isinstance(result, BaseException), result
            assert [tool.name for tool in result] == ["echo"]
        pids = [int(line) for line in pid_file.read_text().splitlines() if line]
        assert len(pids) == 1, f"concurrent startup spawned {len(pids)} children"
    finally:
        await manager.close()
        for pid in pids if "pids" in locals() else []:
            assert await _wait_pid_gone(pid)


@pytest.mark.asyncio
async def test_mcp_failed_initialize_reaps_children_under_concurrency(tmp_path):
    script = tmp_path / "invalid.py"
    script.write_text(_INVALID_INIT_SERVER, encoding="utf-8")
    pid_file = tmp_path / "failed.pids"
    config = MCPServerConfig(name="fake", command="python3", args=[str(script), str(pid_file)])
    client = MCPClient(config, timeout=5.0)
    outcomes = await asyncio.gather(
        client.start(), client.start(), client.start(), return_exceptions=True
    )
    assert all(isinstance(outcome, MCPError) for outcome in outcomes), outcomes
    assert client._process is None
    pids = [int(line) for line in pid_file.read_text().splitlines() if line]
    assert pids, "server script never started"
    gone = [await _wait_pid_gone(pid) for pid in pids]
    assert all(gone), f"leaked children: {[pid for pid, ok in zip(pids, gone) if not ok]}"


# ---------------------------------------------------------------------------
# M13: animated GIF/WebP decode and re-encode budgets
# ---------------------------------------------------------------------------


def _animated_gif_bytes(
    *,
    frames: int,
    size: tuple[int, int] = (4, 4),
    duration: int = 80,
) -> bytes:
    images = [
        Image.new("RGB", size, ((index * 7) % 256, (index * 3) % 256, index % 256))
        for index in range(frames)
    ]
    buffer = io.BytesIO()
    images[0].save(
        buffer,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=duration,
        loop=0,
    )
    for image in images:
        image.close()
    return buffer.getvalue()


def test_animated_frames_over_limit_rejected(tmp_path):
    data = _animated_gif_bytes(frames=MAX_ANIMATION_FRAMES + 1)
    with pytest.raises(MediaError, match="帧数"):
        normalize_image(data, directory=tmp_path, declared_name="anim.gif", stem="frames")


def test_animated_cumulative_pixels_over_limit_rejected(tmp_path):
    data = _animated_gif_bytes(frames=4, size=(8, 8))  # 256 cumulative pixels
    with pytest.raises(MediaError, match="累计像素"):
        normalize_image(
            data,
            directory=tmp_path,
            declared_name="anim.gif",
            stem="pixels",
            max_animation_pixels=200,
        )
    assert not (tmp_path / "pixels.gif").exists()


def test_animated_duration_over_limit_rejected(tmp_path):
    data = _animated_gif_bytes(frames=3, duration=50_000)  # 150 s total
    with pytest.raises(MediaError, match="总时长"):
        normalize_image(
            data,
            directory=tmp_path,
            declared_name="anim.gif",
            stem="duration",
        )


def test_animated_frame_dimension_over_limit_rejected(tmp_path):
    data = _animated_gif_bytes(frames=2, size=(MAX_ANIMATION_DIMENSION + 1, 1))
    with pytest.raises(MediaError, match="尺寸"):
        normalize_image(
            data,
            directory=tmp_path,
            declared_name="anim.gif",
            stem="wide",
        )


def test_reencoded_animated_image_enforces_limits(tmp_path):
    data = _animated_gif_bytes(frames=4, size=(8, 8))
    with pytest.raises(MediaError, match="累计像素"):
        normalize_image(
            data,
            directory=tmp_path,
            declared_name="anim.png",
            stem="reencode",
            max_animation_pixels=200,
        )


def test_encode_animated_enforces_cumulative_pixel_limit():
    data = _animated_gif_bytes(frames=4, size=(8, 8))
    with Image.open(io.BytesIO(data)) as image:
        with pytest.raises(MediaError, match="累计像素"):
            _encode_animated(image, "image/gif", max_animation_pixels=200)


def test_animated_within_budget_still_succeeds(tmp_path):
    data = _animated_gif_bytes(frames=4, size=(8, 8))
    result = normalize_image(
        data, directory=tmp_path, declared_name="anim.png", stem="ok"
    )
    assert result.mime == "image/gif"
    assert result.reencoded is True
    with Image.open(result.path) as image:
        assert image.n_frames == 4


# ---------------------------------------------------------------------------
# L4: AGENTS.md dedupe only on complete lines/paragraphs
# ---------------------------------------------------------------------------


def test_agents_md_dedupe_does_not_use_substring_match(tmp_path):
    append_rules_to_agents_md(tmp_path, "提交前必须跑测试")
    target = append_rules_to_agents_md(tmp_path, "提交")
    assert target == tmp_path / "AGENTS.md"
    body = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "- 提交\n" in body
    # Exact duplicates remain idempotent.
    assert append_rules_to_agents_md(tmp_path, "提交") is None
    assert append_rules_to_agents_md(tmp_path, "提交前必须跑测试") is None

    # A rule that merely appears inside another line is not a duplicate either.
    assert append_rules_to_agents_md(tmp_path, "务必提交前必须跑测试完成") == target
    assert append_rules_to_agents_md(tmp_path, "必须跑测试") == target


def test_agents_md_multiline_rule_dedupe_is_exact(tmp_path):
    first = append_rules_to_agents_md(tmp_path, "第一条规则\n第二条规则")
    assert first is not None
    body = first.read_text(encoding="utf-8")
    assert "- 第一条规则\n第二条规则\n" in body
    assert append_rules_to_agents_md(tmp_path, "第一条规则\n第二条规则") is None
    # One matching line is not enough to consider the multiline rule present.
    assert append_rules_to_agents_md(tmp_path, "第一条规则\n第二条规则\n第三条规则") is not None


# ---------------------------------------------------------------------------
# L5: explicit gzip;q=0 must not be overridden by *
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("gzip;q=0, *", False),
        ("gzip;q=0, *;q=1", False),
        ("*;q=1, gzip;q=0", False),
        ("gzip;q=0", False),
        ("wbr, gzip;q=0, *;q=0.8", False),
        ("*", True),
        ("*;q=0.5", True),
        ("*;q=0", False),
        ("gzip;q=0.5, *;q=0", True),
        ("identity", False),
        ("", False),
    ],
)
def test_accepts_gzip_honours_explicit_q_zero(header, expected):
    assert _accepts_gzip(header) is expected


def test_gzip_middleware_respects_explicit_refusal():
    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"text/plain"),
                    (b"content-length", b"2048"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b"x" * 2048})

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"accept-encoding", b"gzip;q=0, *")],
    }
    asyncio.run(TextGZipMiddleware(app, minimum_size=16)(scope, None, send))  # type: ignore[arg-type]
    headers = dict(sent[0]["headers"])
    assert b"content-encoding" not in headers
    assert sent[1]["body"] == b"x" * 2048
