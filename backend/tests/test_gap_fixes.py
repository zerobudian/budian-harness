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
from budian_harness.permission_rules import list_rules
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
        assert list_rules(store, session_id) == []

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


def test_read_history_pages_long_event(tmp_path: Path):
    """GAP-5：超长事件可用 offset/limit 分页完整回读。"""
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="long", workspace=str(tmp_path), mode="full")
    event = store.append_event(session["id"], "tool.result", {
        "tool_call_id": "c1", "content": "Y" * 300_000,
    })
    ctx = ToolContext(session_id=session["id"], run_id="r", workspace=tmp_path, store=store)
    tool = ReadHistoryTool()

    import asyncio

    chunks: list[str] = []
    offset = 0
    total = None
    while True:
        result = asyncio.run(tool.run({"event_id": event["id"], "offset": offset, "limit": 100_000}, ctx))
        assert result.is_error is False
        assert "[truncated]" not in result.content
        data = result.data or {}
        total = data.get("total_chars")
        header, _, body = result.content.partition("\n")
        assert "next_offset" in header
        chunks.append(body)
        offset = data.get("next_offset")
        if offset is None:
            break
    joined = "".join(chunks)
    assert total == len(joined)
    assert "Y" * 300_000 in joined
    assert len(chunks) >= 3


def test_large_tool_output_is_externalized_with_receipt(tmp_path: Path):
    """GAP-5 演进：30 万字符全文落盘（0600），事件只保留回执，不再重复占空间。"""
    command = "python3 -c \"print('Z' * 300000)\""
    provider = ScriptedProvider([
        [_call("shell", {"command": command, "timeout": 30})],
        [("text", "命令执行完成")],
    ])
    with _client(tmp_path, provider) as client:
        session = client.post("/api/sessions", json={
            "title": "big-output", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "运行输出测试"})
        _wait(client, session["id"], "run.completed", timeout=30)
        events = _events(client, session["id"])
        result = next(e for e in events if e["type"] == "tool.result")
        data = result["data"]
        content = data["content"]
        assert data["storage_truncated"] is False
        assert data["content_chars"] >= 300_000
        assert "Z" * 300_000 not in content
        assert "[storage truncated" not in content
        assert "total " in content and "chars" in content
        externalized = data["externalized"]
        path = Path(externalized["path"])
        assert path.parent == tmp_path / "data" / "tool-outputs"
        assert path.stat().st_mode & 0o777 == 0o600
        assert "Z" * 300_000 in path.read_text(encoding="utf-8")


def test_broadcast_wakes_idle_children(tmp_path):
    """PRD §7：@all 对不在运行的 idle 子代理也应唤醒并真正跑一轮模型。"""
    import asyncio

    from budian_harness.config import Settings
    from budian_harness.runtime import Runtime

    class BroadcastCapture:
        name = "broadcast-capture"

        def __init__(self):
            self.requests: list[ChatRequest] = []

        async def stream(self, request: ChatRequest):
            self.requests.append(request)
            yield Chunk(type="text", text="收到公共消息")
            yield Chunk(type="done")

    store = EventStore(tmp_path / "h.sqlite3")
    provider = BroadcastCapture()
    settings = Settings(
        data_dir=tmp_path / "data", provider="mock", serve_ui=False,
        goal_auto_continue=False,
    )
    runtime = Runtime(store, provider, settings, default_model="m", model_contexts={"m": 100_000})
    parent_id = store.create_session(
        title="broadcast", workspace=str(tmp_path), mode="full",
    )["id"]
    idle_children = []
    for index in range(2):
        child = store.create_session(
            title=f"空闲代理{index}", workspace=str(tmp_path), model="m", mode="full",
            parent_session_id=parent_id, agent_name=f"空闲代理{index}",
            agent_permission="read-only", agent_status="idle",
        )
        idle_children.append(child)
    finished = store.create_session(
        title="已结束代理", workspace=str(tmp_path), model="m", mode="full",
        parent_session_id=parent_id, agent_name="已结束代理",
        agent_permission="read-only", agent_status="completed",
    )

    async def main():
        try:
            count = await runtime.broadcast_agent_message(parent_id, "公共消息")
            assert count == 2, "两个 idle 子代理都应计入广播唤醒"
            deadline = asyncio.get_running_loop().time() + 5
            while asyncio.get_running_loop().time() < deadline:
                done = all(
                    any(e["type"] == "run.completed" for e in store.all_events(child["id"]))
                    for child in idle_children
                )
                if done:
                    break
                await asyncio.sleep(0.01)
            for child in idle_children:
                events = store.all_events(child["id"])
                assert any(e["type"] == "run.completed" for e in events), "idle 子代理应被 @all 唤醒"
                requests = [r for r in provider.requests if r.session_id == child["id"]]
                assert requests, "被唤醒的子代理应真正调用模型"
                assert any(
                    "公共消息" in str(m.content)
                    for m in requests[0].messages if m.role == "user"
                )
            assert not any(e["type"] == "run.started" for e in store.all_events(finished["id"]))
            broadcast = store.latest_event(parent_id, "agent.broadcast")
            assert broadcast["data"]["count"] == 2
            assert broadcast["data"]["parent_woken"] is False
        finally:
            await runtime.shutdown()

    asyncio.run(main())
