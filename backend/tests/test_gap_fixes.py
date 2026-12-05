"""回归测试：后端验收报告 audit/20 §5 的 GAP-2/3/4/6 最小修复。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.providers.openai_chat import OpenAIChatProvider
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.history import ReadHistoryTool


class ScriptedProvider:
    name = "scripted"

    def __init__(self, scripts: list[list[tuple[str, Any]]]):
        self.scripts = scripts
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.scripts) - 1)
        for kind, value in self.scripts[index]:
            if kind == "text":
                yield Chunk(type="text", text=value)
            elif kind == "tool":
                yield Chunk(type="tool_call", tool_call=value)
        yield Chunk(type="done")


def _call(name: str, arguments: dict, call_id: str = "call_1") -> tuple[str, dict]:
    return ("tool", {
        "index": 0,
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
    })


def _client(tmp_path: Path, provider: ScriptedProvider) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        retry_delay=0,
        approval_timeout=10,
    )
    return TestClient(create_app(settings, provider=provider))


def _session(client: TestClient, tmp_path: Path) -> str:
    response = client.post("/api/sessions", json={
        "title": "gap-fix", "workspace": str(tmp_path), "mode": "approval",
    })
    assert response.status_code == 200
    return response.json()["id"]


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client: TestClient, session_id: str, event_type: str, count: int = 1, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        matched = [e for e in _events(client, session_id) if e["type"] == event_type]
        if len(matched) >= count:
            return matched
        time.sleep(0.02)
    raise AssertionError(f"timeout waiting for {event_type}: {[e['type'] for e in _events(client, session_id)]}")


def test_read_file_is_not_gated_in_approval_mode(tmp_path: Path):
    """GAP-3：ToolSpec.sensitive=False 的只读工具不再弹审批。"""
    (tmp_path / "note.txt").write_text("hello read", encoding="utf-8")
    provider = ScriptedProvider([
        [_call("read_file", {"path": "note.txt"})],
        [("text", "读完了")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _session(client, tmp_path)
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "读一下 note.txt"})
        _wait(client, session_id, "run.completed")
        events = _events(client, session_id)
        assert not [e for e in events if e["type"] == "approval.requested"], "read_file 不应触发审批"
        tool_call = next(e for e in events if e["type"] == "tool.call")
        assert tool_call["data"]["sensitive"] is False
        result = next(e for e in events if e["type"] == "tool.result")
        assert "hello read" in result["data"]["content"]
        assert result["data"]["is_error"] is False


def test_allow_with_remember_flag_is_not_persisted(tmp_path: Path):
    """GAP-2：allow + remember=true 不等于 allow_always，不写 auto_approvals。"""
    provider = ScriptedProvider([
        [_call("write_file", {"path": "a.txt", "content": "1"})],
        [("text", "写完")],
        [_call("write_file", {"path": "b.txt", "content": "2"}, "call_2")],
        [("text", "再写")],
    ])
    with _client(tmp_path, provider) as client:
        session_id = _session(client, tmp_path)
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写文件 a"})
        approval = _wait(client, session_id, "approval.requested")[-1]
        resolved = client.post(
            f"/api/approvals/{approval['data']['approval_id']}",
            json={"decision": "allow", "remember": True},
        )
        assert resolved.status_code == 200
        assert resolved.json()["remember"] is False
        _wait(client, session_id, "run.completed")
        store = client.app.state.store
        assert store.is_tool_remembered(session_id, "write_file") is False

        # 第二次同一工具仍应再次询问
        client.post(f"/api/sessions/{session_id}/messages", json={"text": "写文件 b"})
        approvals = _wait(client, session_id, "approval.requested", count=2)
        assert approvals[-1]["data"]["tool"] == "write_file"


def test_read_history_accepts_trace_prefix(tmp_path: Path):
    """GAP-4：截断提示里的 trace:trc_xxx 可直接回读。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="hist", workspace=str(tmp_path), mode="full")
    event = store.append_event(session["id"], "tool.result", {
        "tool_call_id": "c1", "content": "X" * 500,
    })
    ctx = ToolContext(
        session_id=session["id"],
        run_id="run_1",
        workspace=tmp_path,
        store=store,
    )
    tool = ReadHistoryTool()
    import asyncio

    direct = asyncio.run(tool.run({"event_id": event["id"]}, ctx))
    prefixed = asyncio.run(tool.run({"event_id": f"trace:{event['id']}"}, ctx))
    assert direct.is_error is False
    assert prefixed.is_error is False
    assert "X" * 100 in prefixed.content


def test_opencode_session_header_only_for_go():
    """GAP-6：x-opencode-session 只发给 OpenCode Go 端点。"""
    go = OpenAIChatProvider(api_key="k", base_url="https://opencode.ai/inference/go")
    deepseek = OpenAIChatProvider(api_key="k", base_url="https://api.deepseek.com")
    go_headers = go._headers("ses_1")
    ds_headers = deepseek._headers("ses_1")
    assert go_headers.get("x-opencode-session") == "ses_1"
    assert "x-opencode-session" not in ds_headers
    assert ds_headers["User-Agent"]
