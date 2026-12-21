from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import READ_ONLY_TOOLS, Runtime
from budian_harness.settings_store import MemorySecretStore
from budian_harness.store import EventStore


def _content(message) -> str:
    if isinstance(message.content, str):
        return message.content
    return " ".join(
        part.get("text", "") for part in message.content if isinstance(part, dict)
    )


def _conversation_tail(request) -> str:
    """runtime 在每次请求末尾追加合成的 <context-reminder> user 消息；
    取它之前的最后一条真实对话消息，保持脚本 provider 的旧匹配语义。"""
    for message in reversed(request.messages):
        text = _content(message)
        if isinstance(text, str) and "<context-reminder>" in text:
            continue
        return text
    return ""


class AgentProvider:
    name = "agent-script"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        last = _conversation_tail(request)
        has_tool = any(message.role == "tool" for message in request.messages)
        # 「启动子代理」必须先判：父消息里可能同时含子代理提示词的关键字
        # （如「启动子代理（只读计划）」既含 启动子代理 也含 只读计划）。
        if "启动全子代理" in last and not has_tool:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_spawn_full",
                "type": "function",
                "function": {
                    "name": "spawn_agent",
                    "arguments": json.dumps({
                        "name": "full_worker",
                        "description": "测试嵌套子代理",
                        "prompt": "子任务：启动子代理",
                        "permission": "full",
                    }),
                },
            })
        elif "启动子代理" in last and not has_tool:
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_spawn",
                "type": "function",
                "function": {
                    "name": "spawn_agent",
                    "arguments": json.dumps({
                        "name": "worker",
                        "description": "测试子代理",
                        "prompt": (
                            "只读计划：先列 todo" if "只读计划" in last
                            else "只读测试：尝试写文件" if "只读" in last
                            else "子任务：汇报结果"
                        ),
                        "permission": "read-only",
                    }),
                },
            })
        elif "只读测试" in last:
            if has_tool:
                yield Chunk(type="text", text="只读子代理无法写入。")
            else:
                yield Chunk(type="tool_call", tool_call={
                    "index": 0,
                    "id": "call_write",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "child.txt", "content": "no"}),
                    },
                })
        elif "只读计划" in last:
            if has_tool:
                yield Chunk(type="text", text="只读子代理的 todo 已更新。")
            else:
                yield Chunk(type="tool_call", tool_call={
                    "index": 0,
                    "id": "call_plan",
                    "type": "function",
                    "function": {
                        "name": "update_plan",
                        "arguments": json.dumps({"items": [
                            {"text": "读取相关文件", "status": "completed"},
                            {"text": "汇总发现", "status": "in_progress"},
                        ]}),
                    },
                })
        elif "子任务" in last:
            yield Chunk(type="text", text="子代理完成结果")
        elif "启动子代理" in last and has_tool:
            yield Chunk(type="text", text="已启动子代理。")
        elif "已完成" in last or "执行失败" in last:
            yield Chunk(type="text", text="父代理收到结果。")
        else:
            yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def _events(client: TestClient, session_id: str) -> list[dict]:
    return client.get(f"/api/sessions/{session_id}/events").json()["events"]


def _wait(client: TestClient, session_id: str, predicate, timeout: float = 8.0) -> list[dict]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = _events(client, session_id)
        if predicate(events):
            return events
        time.sleep(0.02)
    raise AssertionError("timed out")


def _app(tmp_path, provider):
    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    return create_app(settings, provider=provider, secrets=MemorySecretStore())


def test_spawn_agent_runs_child_and_notifies_parent(tmp_path):
    provider = AgentProvider()
    with TestClient(_app(tmp_path, provider)) as client:
        session = client.post("/api/sessions", json={
            "title": "parent", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "启动子代理"})

        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "agent.completed" for event in items
        ))
        assert any(event["type"] == "agent.spawned" for event in events)
        children = client.app.state.store.list_children(session["id"])
        assert len(children) == 1
        assert children[0]["agent_permission"] == "read-only"
        assert children[0]["agent_status"] == "completed"

        child_events = _events(client, children[0]["id"])
        assert any(
            event["type"] == "assistant.message"
            and "子代理完成结果" in event["data"].get("text", "")
            for event in child_events
        )
        assert not (tmp_path / "child.txt").exists()

        events = _wait(client, session["id"], lambda items: any(
            event["type"] == "assistant.message"
            and "父代理收到结果" in event["data"].get("text", "")
            for event in items
        ))
        assert any(event["type"] == "agent.completed" for event in events)


def test_full_child_can_spawn_grandchild(tmp_path):
    provider = AgentProvider()
    with TestClient(_app(tmp_path, provider)) as client:
        session = client.post("/api/sessions", json={
            "title": "parent-full", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "启动全子代理"})
        _wait(client, session["id"], lambda items: any(
            event["type"] == "agent.completed" for event in items
        ))
        children = client.app.state.store.list_children(session["id"])
        assert len(children) == 1
        full_child = children[0]
        assert full_child["agent_permission"] == "full"
        assert full_child["agent_status"] == "completed"
        grandchildren = client.app.state.store.list_children(full_child["id"])
        assert len(grandchildren) == 1
        assert grandchildren[0]["agent_permission"] == "read-only"
        assert grandchildren[0]["agent_status"] == "completed"


@pytest.mark.asyncio
async def test_live_roster_refreshes_in_parent_and_child_tool_rounds(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    parent_id = store.create_session(workspace=str(tmp_path), mode="full")["id"]
    idle = store.create_session(
        parent_session_id=parent_id, title="等候员", agent_name="等候员",
        agent_permission="full", agent_status="idle",
    )
    store.append_event(parent_id, "agent.spawned", {
        "agent_id": idle["id"], "description": "随时接手测试",
    })
    prompts: dict[str, list[str]] = {}
    child_seen = asyncio.Event()
    idle_killed = asyncio.Event()

    def tool_call(tool, **args):
        return Chunk(type="tool_call", tool_call={
            "index": 0,
            "id": f"call_{tool}",
            "type": "function",
            "function": {"name": tool, "arguments": json.dumps(args)},
        })

    class RosterProvider:
        name = "roster-script"

        async def stream(self, request: ChatRequest):
            history = prompts.setdefault(request.session_id, [])
            # roster 不再进 system（前缀缓存友好）：每步记录末尾合成的 reminder。
            history.append(_content(request.messages[-1]))
            step = len(history)
            if request.session_id == parent_id:
                if step == 1:
                    yield tool_call(
                        "spawn_agent", name="worker", description="检查测试覆盖",
                        prompt="只读审计", permission="read-only",
                    )
                elif step == 2:
                    await child_seen.wait()
                    yield tool_call("kill_agent", target=idle["id"])
                elif step == 3:
                    idle_killed.set()
                    while (await parent_events.get())["type"] != "agent.completed":
                        pass
                    yield tool_call("list_agents")
                else:
                    yield Chunk(type="text", text="收到审计结果")
            elif step == 1:
                child_seen.set()
                await idle_killed.wait()
                yield tool_call("list_agents")
            else:
                yield Chunk(type="text", text="审计完成")
            yield Chunk(type="done")

    settings = Settings(data_dir=tmp_path, provider="mock", goal_auto_continue=False)
    runtime = Runtime(store, RosterProvider(), settings, default_model="mock-model")
    parent_events = runtime.bus.subscribe(parent_id)
    try:
        run = await runtime.start_run(parent_id, text="启动子代理")
        await asyncio.wait_for(runtime._tasks[run["run"]["id"]], timeout=5)
        result = store.get_run(run["run"]["id"])
        assert result["status"] == "completed", result["error"]
        worker = next(child for child in store.list_children(parent_id) if child["agent_name"] == "worker")
        assert worker["agent_status"] == "completed"
        assert store.get_session(idle["id"])["agent_status"] == "killed"
        p1, p2, p3, p4 = prompts[parent_id]
        c1, c2 = prompts[worker["id"]]
        idle_entry = f"等候员 (idle, full): 随时接手测试 [agent_id={idle['id']}]"
        worker_entry = f"worker (running, read-only): 检查测试覆盖 [agent_id={worker['id']}]"
        assert all(
            "<context-reminder>" in prompt and "main agent (you)" in prompt
            for prompt in (p1, p2, p3, p4)
        )
        assert all(
            "<context-reminder>" in prompt and "main agent [target=parent]" in prompt
            for prompt in (c1, c2)
        )
        assert idle_entry in p1 and worker["id"] not in p1
        assert all(idle_entry in prompt and worker_entry in prompt for prompt in (p2, c1))
        assert all(idle["id"] not in prompt and worker_entry in prompt for prompt in (p3, c2))
        assert idle["id"] not in p4 and worker["id"] not in p4
        assert runtime.list_agents(parent_id) == []
        for agent_id in (worker["id"], idle["id"]):
            with pytest.raises(RuntimeError, match="已结束，不能唤醒"):
                await runtime.send_agent_message(parent_id, target=agent_id, message="请继续")
    finally:
        runtime.bus.unsubscribe(parent_id, parent_events)
        await runtime.shutdown()


def test_read_only_child_cannot_write(tmp_path):
    provider = AgentProvider()
    with TestClient(_app(tmp_path, provider)) as client:
        session = client.post("/api/sessions", json={
            "title": "parent-ro", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "启动子代理（只读）"})
        _wait(client, session["id"], lambda items: any(
            event["type"] == "agent.completed" for event in items
        ))
        child = client.app.state.store.list_children(session["id"])[0]
        child_events = _events(client, child["id"])
        denied = next(
            event for event in child_events if event["type"] == "tool.result"
        )
        assert denied["data"]["is_error"] is True
        assert "权限不允许" in denied["data"]["content"]
        assert not (tmp_path / "child.txt").exists()


def test_read_only_tools_allow_plan_but_not_writes():
    # 用户 2026-12-05：子代理也要有完整 todo 系统。update_plan 只写会话计划状态，
    # 不碰文件/命令，所以进只读白名单；写入与 Shell 仍然不给。
    assert "update_plan" in READ_ONLY_TOOLS
    for denied in ("write_file", "shell", "web_fetch", "spawn_agent"):
        assert denied not in READ_ONLY_TOOLS
    assert {"read_file", "list_dir", "read_image"} <= READ_ONLY_TOOLS


def test_read_only_child_can_update_plan(tmp_path):
    provider = AgentProvider()
    with TestClient(_app(tmp_path, provider)) as client:
        session = client.post("/api/sessions", json={
            "title": "parent-plan", "workspace": str(tmp_path), "mode": "full",
        }).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "启动子代理（只读计划）"})
        _wait(client, session["id"], lambda items: any(
            event["type"] == "agent.completed" for event in items
        ))
        child = client.app.state.store.list_children(session["id"])[0]
        assert child["agent_permission"] == "read-only"
        child_events = _events(client, child["id"])

        plan = next(event for event in child_events if event["type"] == "plan.updated")
        items = plan["data"]["items"]
        assert [item["status"] for item in items] == ["completed", "in_progress"]
        assert [item["text"] for item in items] == ["读取相关文件", "汇总发现"]

        results = [event for event in child_events if event["type"] == "tool.result"]
        assert results, "子代理应产生 tool.result"
        assert all(result["data"]["is_error"] is False for result in results)
        assert not (tmp_path / "child.txt").exists()


@pytest.mark.asyncio
async def test_same_name_child_prefers_the_live_one(tmp_path):
    """同名子代理：旧的那个结束后，按名字必须命中新的活代理。

    审计（2026-12-14）：名字只在 running/idle 时唯一，旧实现按 created_at 升序
    返回第一个同名项，send/kill 永远打在已结束的旧代理上。
    """
    from budian_harness.config import Settings
    from budian_harness.providers.mock import MockProvider
    from budian_harness.runtime import Runtime
    from budian_harness.store import EventStore

    store = EventStore(tmp_path / "h.sqlite3")
    runtime = Runtime(
        store, MockProvider(), Settings(data_dir=tmp_path, provider="mock", serve_ui=False),
        default_model="m", model_contexts={"m": 100_000},
    )
    parent = store.create_session(title="p", workspace=str(tmp_path), mode="full")
    old = store.create_session(
        title="old", workspace=str(tmp_path), mode="full",
        parent_session_id=parent["id"], agent_name="worker",
    )
    store.update_session(old["id"], agent_status="completed")
    new = store.create_session(
        title="new", workspace=str(tmp_path), mode="full",
        parent_session_id=parent["id"], agent_name="worker",
    )
    store.update_session(new["id"], agent_status="running")

    found = runtime._find_child(parent["id"], "worker")
    assert found is not None and found["id"] == new["id"]
    # 按 id 仍然精确命中旧的
    assert runtime._find_child(parent["id"], old["id"])["id"] == old["id"]
