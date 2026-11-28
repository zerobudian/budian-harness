from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from budian_harness.agents import (
    AgentError,
    AgentLimitError,
    AgentManager,
    AgentRecord,
)

SESSION = "ses_main"


def make_manager(*, max_concurrent: int = 8, log: list[str] | None = None):
    events: list[tuple[str, str, dict]] = []
    wakes: list[tuple[str, dict]] = []

    def emit(session_id: str, event_type: str, data: dict) -> None:
        events.append((session_id, event_type, data))
        if log is not None:
            log.append(event_type)

    def on_wake(agent_id: str, message: dict) -> None:
        wakes.append((agent_id, message))
        if log is not None:
            log.append("wake")

    manager = AgentManager(max_concurrent=max_concurrent, emit=emit, on_wake=on_wake)
    return manager, events, wakes


def test_spawn_record_and_event():
    manager, events, wakes = make_manager()

    record = manager.spawn(
        SESSION,
        "researcher",
        "查阅资料",
        "读取仓库并总结",
        parent_id="main",
    )

    assert isinstance(record, AgentRecord)
    assert record.id.startswith("agt_")
    assert record.session_id == SESSION
    assert record.parent_id == "main"
    assert record.name == "researcher"
    assert record.description == "查阅资料"
    assert record.prompt == "读取仓库并总结"
    assert record.permission == "read-only"
    assert record.status == "running"
    assert record.created_at
    assert record.ended_at is None
    assert record.inbox == []

    assert manager.get(record.id) is record
    assert manager.list_agents(SESSION) == [record]
    assert wakes == []

    assert len(events) == 1
    session_id, event_type, data = events[0]
    assert session_id == SESSION
    assert event_type == "agent.spawned"
    assert data["agent"]["id"] == record.id
    assert data["agent"]["name"] == "researcher"
    assert data["agent"]["permission"] == "read-only"
    assert data["agent"]["status"] == "running"
    assert data["agent"]["inbox_count"] == 0


def test_spawn_rejects_ninth_active_agent_per_session():
    manager, events, _ = make_manager()

    agents = [
        manager.spawn(SESSION, f"worker-{index}", "", "")
        for index in range(8)
    ]
    assert len(agents) == 8
    assert all(agent.status == "running" for agent in agents)
    assert len(manager.list_agents(SESSION)) == 8

    with pytest.raises(AgentLimitError):
        manager.spawn(SESSION, "worker-8", "", "")
    assert len(events) == 8
    assert len(manager.list_agents(SESSION)) == 8

    # The cap is per parent session, not global.
    other = manager.spawn("ses_other", "worker-0", "", "")
    assert other.session_id == "ses_other"
    assert len(manager.list_agents(SESSION)) == 8

    # Finished agents free a slot.
    manager.mark_completed(agents[0].id)
    replacement = manager.spawn(SESSION, "worker-9", "", "")
    assert replacement.status == "running"
    assert len(manager.list_agents(SESSION)) == 8
    assert all(agent.id != agents[0].id for agent in manager.list_agents(SESSION))


def test_spawn_rejects_duplicate_name_in_same_session():
    manager, events, _ = make_manager()
    first = manager.spawn(SESSION, "researcher", "", "")

    with pytest.raises(AgentError):
        manager.spawn(SESSION, "researcher", "另一个描述", "")

    # Whitespace is normalized before the duplicate check.
    with pytest.raises(AgentError):
        manager.spawn(SESSION, "  researcher  ", "", "", permission="full")

    # Different parent sessions have independent namespaces.
    other = manager.spawn("ses_other", "researcher", "", "")
    assert other.id != first.id

    # Finished identities stay reserved, so an old name cannot silently revive.
    manager.mark_completed(first.id)
    with pytest.raises(AgentError):
        manager.spawn(SESSION, "researcher", "", "")

    assert [event[1] for event in events] == [
        "agent.spawned",
        "agent.spawned",
        "agent.completed",
    ]
    assert len(manager.list_agents(SESSION)) == 0


def test_spawn_validates_name_and_permission():
    manager, _, _ = make_manager()

    with pytest.raises(AgentError):
        manager.spawn(SESSION, "   ", "", "")
    with pytest.raises(AgentError):
        manager.spawn(SESSION, "bad-permission", "", "", permission="admin")

    assert manager.list_agents(SESSION) == []


def test_message_to_running_agent_is_queued():
    manager, events, wakes = make_manager()
    sender = manager.spawn(SESSION, "sender", "", "")
    target = manager.spawn(SESSION, "target", "", "")
    events.clear()

    result = manager.send_message(sender.id, target.id, "请检查接口", kind="question")

    assert result["status"] == "queued"
    item = result["message"]
    assert item["id"].startswith("msg_")
    assert item["from_id"] == sender.id
    assert item["to_id"] == target.id
    assert item["message"] == "请检查接口"
    assert item["kind"] == "question"
    assert item["created_at"]

    assert target.status == "running"
    assert target.inbox == [item]
    assert wakes == []

    assert len(events) == 1
    _, event_type, data = events[0]
    assert event_type == "agent.message"
    assert data["agent_id"] == target.id
    assert data["delivery"] == "queued"
    assert data["message"] == item


def test_message_to_idle_agent_wakes_it():
    manager, events, wakes = make_manager()
    sender = manager.spawn(SESSION, "sender", "", "")
    target = manager.spawn(SESSION, "target", "", "")
    manager.mark_idle(target.id)
    assert target.status == "idle"
    events.clear()

    result = manager.send_message(sender.id, target.id, "继续执行")

    assert result["status"] == "woken"
    assert target.status == "running"
    assert target.inbox == [result["message"]]
    assert wakes == [(target.id, result["message"])]
    assert events[-1][1] == "agent.message"
    assert events[-1][2]["delivery"] == "woken"


def test_completed_and_killed_agents_cannot_receive_messages():
    manager, events, _ = make_manager()
    sender = manager.spawn(SESSION, "sender", "", "")
    completed = manager.spawn(SESSION, "completed", "", "")
    killed = manager.spawn(SESSION, "killed", "", "")

    manager.mark_completed(completed.id)
    assert completed.ended_at
    with pytest.raises(AgentError):
        manager.send_message(sender.id, completed.id, "醒来")
    with pytest.raises(AgentError):
        manager.mark_idle(completed.id)
    with pytest.raises(AgentError):
        manager.kill(completed.id)

    manager.kill(killed.id)
    assert killed.ended_at
    with pytest.raises(AgentError):
        manager.send_message(sender.id, killed.id, "醒来")
    with pytest.raises(AgentError):
        manager.mark_completed(killed.id)

    assert completed.inbox == []
    assert killed.inbox == []
    assert manager.list_agents(SESSION) == [sender]

    # Event count is unchanged by the rejected messages.
    assert [event[1] for event in events] == [
        "agent.spawned",
        "agent.spawned",
        "agent.spawned",
        "agent.completed",
        "agent.killed",
    ]


def test_broadcast_reaches_only_active_others():
    manager, events, wakes = make_manager()
    sender = manager.spawn(SESSION, "sender", "", "")
    idle = manager.spawn(SESSION, "idle", "", "")
    running = manager.spawn(SESSION, "running", "", "")
    finished = manager.spawn(SESSION, "finished", "", "")
    manager.mark_idle(idle.id)
    manager.mark_completed(finished.id)
    events.clear()

    count = manager.broadcast(sender.id, "@all 同步进度")

    assert count == 2
    assert sender.inbox == []
    assert finished.inbox == []
    assert idle.status == "running"
    assert len(idle.inbox) == 1
    assert len(running.inbox) == 1
    assert idle.inbox[0]["kind"] == "broadcast"
    assert idle.inbox[0]["from_id"] == sender.id
    assert idle.inbox[0]["message"] == "@all 同步进度"
    assert wakes == [(idle.id, idle.inbox[0])]

    broadcast_events = [event for event in events if event[1] == "agent.broadcast"]
    assert len(broadcast_events) == 1
    data = broadcast_events[0][2]
    assert data["from_id"] == sender.id
    assert data["count"] == 2
    assert data["recipients"] == [idle.id, running.id]
    assert [item["delivery"] for item in data["deliveries"]] == ["woken", "queued"]

    # A sender outside the registry (the main agent) reaches all active agents.
    count = manager.broadcast("main", "主代理广播")
    assert count == 3
    assert [len(agent.inbox) for agent in (sender, idle, running)] == [1, 2, 2]
    assert finished.inbox == []


def test_claim_inbox_clears_queue():
    manager, _, _ = make_manager()
    sender = manager.spawn(SESSION, "sender", "", "")
    target = manager.spawn(SESSION, "target", "", "")

    first = manager.send_message(sender.id, target.id, "一")["message"]
    second = manager.send_message(sender.id, target.id, "二")["message"]

    assert manager.claim_inbox(target.id) == [first, second]
    assert target.inbox == []
    assert manager.claim_inbox(target.id) == []


def test_kill_marks_terminal_and_emits_once():
    manager, events, _ = make_manager()
    target = manager.spawn(SESSION, "target", "", "")
    events.clear()

    killed = manager.kill(target.id)

    assert killed is target
    assert target.status == "killed"
    assert target.ended_at
    assert manager.list_agents(SESSION) == []
    assert [event[1] for event in events] == ["agent.killed"]
    assert events[0][2]["agent"]["status"] == "killed"
    assert events[0][2]["agent"]["ended_at"] == target.ended_at

    manager.kill(target.id)
    assert len(events) == 1


def test_event_and_wake_order():
    log: list[str] = []
    manager, events, wakes = make_manager(log=log)

    sender = manager.spawn(SESSION, "sender", "", "")
    target = manager.spawn(SESSION, "target", "", "")
    manager.send_message(sender.id, target.id, "第一轮")
    manager.mark_idle(target.id)
    manager.send_message(sender.id, target.id, "第二轮")
    manager.mark_completed(target.id)
    manager.kill(sender.id)
    manager.spawn(SESSION, "late", "", "")
    manager.broadcast("main", "收尾")

    assert log == [
        "agent.spawned",
        "agent.spawned",
        "agent.message",
        "agent.idle",
        "agent.message",
        "wake",
        "agent.completed",
        "agent.killed",
        "agent.spawned",
        "agent.broadcast",
    ]
    assert [event[1] for event in events] == [
        event_type for event_type in log if event_type != "wake"
    ]
    assert len(wakes) == 1
    assert all(event[0] == SESSION for event in events)


def test_list_agents_filters_and_unknown_ids():
    manager, _, _ = make_manager()
    running = manager.spawn(SESSION, "running", "", "")
    idle = manager.spawn(SESSION, "idle", "", "")
    done = manager.spawn(SESSION, "done", "", "")
    other = manager.spawn("ses_other", "other", "", "")
    manager.mark_idle(idle.id)
    manager.mark_completed(done.id)

    assert manager.list_agents(SESSION) == [running, idle]
    assert manager.list_agents(SESSION, running_only=True) == [running]
    assert manager.list_agents("ses_other") == [other]
    assert manager.list_agents() == [running, idle, other]

    assert manager.get(done.id) is done
    assert manager.get("agt_missing") is None

    with pytest.raises(AgentError):
        manager.claim_inbox("agt_missing")
    with pytest.raises(AgentError):
        manager.kill("agt_missing")
    with pytest.raises(AgentError):
        manager.send_message(running.id, "agt_missing", "hi")
    with pytest.raises(ValueError):
        AgentManager(max_concurrent=0)


def test_concurrent_spawns_still_enforce_limit():
    manager = AgentManager()
    barrier = threading.Barrier(20)

    def attempt(index: int):
        barrier.wait(timeout=5)
        try:
            return manager.spawn(SESSION, f"thread-{index}", "", "")
        except AgentLimitError:
            return None

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(attempt, range(20)))

    assert sum(result is not None for result in results) == 8
    assert len(manager.list_agents(SESSION)) == 8
    assert {agent.name for agent in manager.list_agents(SESSION)} == {
        f"thread-{index}" for index in range(20) if results[index] is not None
    }
