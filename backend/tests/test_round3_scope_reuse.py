"""Safe file-path scope reuse regressions (round 3)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.permissions import AuthorizationResult
from budian_harness.providers.base import Chunk
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def test_authorization_result_stays_a_plain_compatible_tuple() -> None:
    result = AuthorizationResult(True, "full", None)
    assert isinstance(result, tuple)
    assert len(result) == 2
    assert result == (True, "full")
    allowed, detail = result
    assert allowed is True and detail == "full"
    assert result.scope is None


class _OneReadProvider:
    name = "scripted"

    def __init__(self, path: str) -> None:
        self.path = path
        self.calls = 0

    async def stream(self, request):
        self.calls += 1
        if self.calls == 1:
            yield Chunk(
                type="tool_call",
                tool_call={
                    "index": 0,
                    "id": "c1",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": '{"path":"' + self.path + '"}',
                    },
                },
            )
        else:
            yield Chunk(type="text", text="done")
        yield Chunk(type="done")


async def _run_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str,
                    workspace: Path) -> list[dict]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    settings = Settings(data_dir=data_dir, provider="mock", serve_ui=False)
    store = EventStore(tmp_path / "scope.sqlite3")
    runtime = Runtime(
        store, _OneReadProvider(path), settings,
        default_model="m", model_contexts={"m": 100000},
    )
    resolve_calls: list[str] = []
    original = Path.resolve

    def spy(self: Path, *args, **kwargs):
        resolve_calls.append(str(self))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", spy)
    session = store.create_session(
        title="scope", workspace=str(workspace), mode="full",
    )
    try:
        started = await runtime.start_run(
            session["id"], text="go", model="m", effort="medium",
        )
        await runtime._tasks[started["run"]["id"]]
    finally:
        await runtime.shutdown()
    return store.list_events(session["id"]), resolve_calls


@pytest.mark.asyncio
async def test_safe_read_resolves_path_at_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "ws"
    sub = workspace / "sub"
    sub.mkdir(parents=True)
    (sub / "note.txt").write_text("hello\n", encoding="utf-8")
    events, resolve_calls = await _run_read(
        tmp_path, monkeypatch, "sub/note.txt", workspace,
    )
    tool_result = next(event for event in events if event["type"] == "tool.result")
    assert "hello" in str(tool_result["data"]["content"])
    # The approval scope is not a trusted pre-resolved path: read_file resolves
    # the caller's raw argument again when the tool actually executes.
    assert any(call.endswith("note.txt") for call in resolve_calls), resolve_calls


@pytest.mark.asyncio
async def test_symlink_read_does_not_reuse_unverified_lexical_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    real = workspace / "real.txt"
    real.write_text("from-real\n", encoding="utf-8")
    (workspace / "link.txt").symlink_to(real.name)
    events, resolve_calls = await _run_read(
        tmp_path, monkeypatch, "link.txt", workspace,
    )
    tool_result = next(event for event in events if event["type"] == "tool.result")
    assert "from-real" in str(tool_result["data"]["content"])
    assert not tool_result["data"].get("is_error")
    assert any(call.endswith("link.txt") for call in resolve_calls), resolve_calls


@pytest.mark.asyncio
async def test_read_file_directory_error_after_stat_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    events, _resolve_calls = await _run_read(
        tmp_path, monkeypatch, ".", workspace,
    )
    tool_result = next(event for event in events if event["type"] == "tool.result")
    assert tool_result["data"].get("is_error") is True
    assert "这是一个目录" in str(tool_result["data"]["content"])


@pytest.mark.asyncio
async def test_read_file_fifo_rejected_without_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    os.mkfifo(workspace / "pipe")
    events, _resolve_calls = await _run_read(
        tmp_path, monkeypatch, "pipe", workspace,
    )
    tool_result = next(event for event in events if event["type"] == "tool.result")
    assert tool_result["data"].get("is_error") is True
    assert "只能读取普通文件" in str(tool_result["data"]["content"])
