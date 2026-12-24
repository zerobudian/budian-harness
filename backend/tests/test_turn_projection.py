from __future__ import annotations

from budian_harness.turn_projection import SCHEMA_VERSION, TurnProjection

SESSION = "ses_test"
TURN = "turn_test"


def _ev(event_type: str, data: dict | None = None, *, seq: int = 1, session_id: str = SESSION) -> dict:
    return {
        "type": event_type,
        "session_id": session_id,
        "seq": seq,
        "data": data or {},
    }


def _types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


def _terminal_tool_events(events: list[dict]) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for event in events:
        if event["type"] != "item.completed":
            continue
        data = event["data"]
        if data.get("itemType") != "tool_call":
            continue
        result.setdefault(data["itemId"], []).append(data)
    return result


def _assert_envelope(events: list[dict], projection: TurnProjection) -> None:
    assert events
    for index, event in enumerate(events, start=1):
        assert event["schemaVersion"] == SCHEMA_VERSION == 1
        assert event["sequence"] == index
        assert event["sessionId"] == projection.session_id
        assert event["turnId"] == projection.turn_id
        assert isinstance(event["createdAt"], str) and event["createdAt"]
        assert isinstance(event["data"], dict)


def test_envelope_sequence_and_streaming_items():
    projection = TurnProjection(SESSION, TURN)
    emitted: list[dict] = []
    emitted += projection.start(prompt="hi", workspace="/tmp/ws")
    # Transient deltas are optional for the projection, but supported.
    emitted += projection.consume(_ev("assistant.delta", {"message_id": "msg_1", "run_id": "run_1", "text": "Hel"}))
    emitted += projection.consume(_ev("assistant.delta", {"message_id": "msg_1", "run_id": "run_1", "text": "lo"}))
    emitted += projection.consume(_ev("assistant.message", {
        "message_id": "msg_1", "run_id": "run_1", "text": "Hello",
        "finish_reason": "stop", "step": 1,
    }))
    emitted += projection.consume(_ev("run.started", {"run_id": "run_1"}))
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_1", "run_id": "run_1", "name": "read_file",
        "arguments": '{"path":"a.txt"}', "step": 1,
    }))
    emitted += projection.consume(_ev("tool.result", {
        "tool_call_id": "call_1", "run_id": "run_1", "name": "read_file",
        "content": "body", "is_error": False, "duration_ms": 3, "step": 1,
    }))
    emitted += projection.consume(_ev("run.completed", {
        "run_id": "run_1", "finish_reason": "stop", "stop_reason": "completed",
    }))
    emitted += projection.finish("success")
    emitted += projection.emit_terminal("exec.completed", {"status": "success", "exit_code": 0})

    _assert_envelope(emitted, projection)
    assert _types(emitted[:1]) == ["turn.started"]
    assert _types(emitted)[-2:] == ["turn.completed", "exec.completed"]
    assert projection.sequence == len(emitted)
    assert projection.sealed is True
    assert not projection.open_tool_ids

    assistant = [
        event for event in emitted
        if event["data"].get("itemType") == "assistant_message"
    ]
    assert _types(assistant) == ["item.created", "item.updated", "item.updated", "item.completed"]
    assert assistant[0]["data"]["text"] == "Hel"
    assert assistant[-1]["data"]["status"] == "completed"
    assert assistant[-1]["data"]["text"] == "Hello"

    terminals = _terminal_tool_events(emitted)
    assert list(terminals) == ["call_1"]
    assert terminals["call_1"][0]["status"] == "completed"
    assert terminals["call_1"][0]["result"] == "body"
    assert terminals["call_1"][0]["synthetic"] is False
    assert projection.run_outcomes["run_1"]["event"] == "run.completed"

    # Sealed: nothing can be emitted after the terminal event.
    assert projection.consume(_ev("assistant.message", {"message_id": "late", "text": "late"})) == []
    assert projection.emit("item.created", {"itemId": "late"}) == []
    assert projection.finish("failed") == []
    assert projection.emit_terminal("exec.completed", {"status": "late"}) == []
    # Every streamed delta is still emitted to the caller, but the retained
    # projection coalesces cumulative assistant snapshots into one slot.
    assert len(emitted) == 9
    assert len(projection.events) == 8
    assert len([e for e in emitted if e["type"] == "item.updated"]) == 2
    assert len([
        event for event in projection.events
        if event["type"] == "item.updated"
        and event["data"].get("itemType") == "assistant_message"
    ]) == 1


def test_each_tool_call_gets_exactly_one_terminal_result():
    projection = TurnProjection(SESSION, TURN)
    projection.start()
    emitted: list[dict] = []
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_ok", "run_id": "run_1", "name": "read_file",
        "arguments": '{"path":"a.txt"}',
    }, seq=1))
    emitted += projection.consume(_ev("tool.result", {
        "tool_call_id": "call_ok", "run_id": "run_1", "name": "read_file",
        "content": "ok", "is_error": False,
    }, seq=2))
    # Duplicate result and duplicate call events are idempotent.
    emitted += projection.consume(_ev("tool.result", {
        "tool_call_id": "call_ok", "run_id": "run_1", "name": "read_file",
        "content": "duplicate", "is_error": False,
    }, seq=3))
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_ok", "run_id": "run_1", "name": "read_file",
        "arguments": '{"path":"b.txt"}',
    }, seq=4))
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_err", "run_id": "run_1", "name": "shell",
        "arguments": '{"command":"false"}',
    }, seq=5))
    emitted += projection.consume(_ev("tool.result", {
        "tool_call_id": "call_err", "run_id": "run_1", "name": "shell",
        "content": "failed", "is_error": True,
    }, seq=6))
    emitted += projection.consume(_ev("run.completed", {"run_id": "run_1"}, seq=7))
    emitted += projection.finish("success")

    terminals = _terminal_tool_events(emitted)
    assert set(terminals) == {"call_ok", "call_err"}
    for items in terminals.values():
        assert len(items) == 1
    assert terminals["call_ok"][0]["status"] == "completed"
    assert terminals["call_ok"][0]["result"] == "ok"
    assert terminals["call_err"][0]["status"] == "failed"
    assert terminals["call_err"][0]["isError"] is True
    assert not projection.open_tool_ids


def test_cancelled_run_fills_pending_tool_calls_with_synthetic_terminals():
    projection = TurnProjection(SESSION, TURN)
    projection.start()
    emitted: list[dict] = []
    emitted += projection.consume(_ev("run.started", {"run_id": "run_1"}, seq=1))
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_pending", "run_id": "run_1", "name": "write_file",
        "arguments": '{"path":"out.txt","content":"x"}', "step": 1,
    }, seq=2))
    emitted += projection.consume(_ev("run.cancelled", {"run_id": "run_1"}, seq=3))
    emitted += projection.finish("cancelled", error={"code": "cancelled"}, exit_code=130)

    terminals = _terminal_tool_events(emitted)
    assert list(terminals) == ["call_pending"]
    assert len(terminals["call_pending"]) == 1
    item = terminals["call_pending"][0]
    assert item["status"] == "cancelled"
    assert item["synthetic"] is True
    assert item["syntheticReason"] == "run_cancelled"
    assert not projection.open_tool_ids
    assert projection.run_outcomes["run_1"]["event"] == "run.cancelled"
    turn_completed = [event for event in emitted if event["type"] == "turn.completed"]
    assert len(turn_completed) == 1
    assert turn_completed[0]["data"]["status"] == "cancelled"
    # The completed tool terminal is not duplicated by finish().
    assert len(_terminal_tool_events(projection.events)["call_pending"]) == 1


def test_failed_run_fills_only_its_own_pending_tool_calls():
    projection = TurnProjection(SESSION, TURN)
    projection.start()
    emitted: list[dict] = []
    emitted += projection.consume(_ev("run.started", {"run_id": "run_1"}, seq=1))
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_1", "run_id": "run_1", "name": "read_file",
        "arguments": '{"path":"a.txt"}',
    }, seq=2))
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_2", "run_id": "run_2", "name": "read_file",
        "arguments": '{"path":"b.txt"}',
    }, seq=3))
    emitted += projection.consume(_ev("run.failed", {
        "run_id": "run_1", "error": "boom", "retryable": False,
    }, seq=4))
    terminals = _terminal_tool_events(emitted)
    assert len(terminals["call_1"]) == 1
    assert terminals["call_1"][0]["status"] == "failed"
    assert terminals["call_1"][0]["synthetic"] is True
    assert terminals["call_1"][0]["syntheticReason"] == "run_failed"
    # A terminal event for another run must not close run_2's call.
    assert "call_2" not in terminals
    assert projection.open_tool_ids == ["call_2"]

    emitted += projection.finish("failed", error={"code": "run_failed"}, exit_code=4)
    terminals = _terminal_tool_events(emitted)
    assert len(terminals["call_1"]) == 1
    assert len(terminals["call_2"]) == 1
    assert terminals["call_2"][0]["status"] == "failed"
    assert terminals["call_2"][0]["synthetic"] is True
    assert projection.run_outcomes["run_1"]["event"] == "run.failed"
    assert projection.run_outcomes["run_1"]["error"] == "boom"


def test_finish_closes_dangling_tool_call_on_success():
    projection = TurnProjection(SESSION, TURN)
    projection.start()
    emitted: list[dict] = []
    emitted += projection.consume(_ev("tool.call", {
        "tool_call_id": "call_dangling", "run_id": "run_1", "name": "read_file",
        "arguments": "{}",
    }))
    emitted += projection.consume(_ev("run.completed", {"run_id": "run_1"}))
    emitted += projection.finish("success")
    terminals = _terminal_tool_events(emitted)
    assert len(terminals["call_dangling"]) == 1
    assert terminals["call_dangling"][0]["status"] == "failed"
    assert terminals["call_dangling"][0]["synthetic"] is True
    assert terminals["call_dangling"][0]["syntheticReason"] == "missing_tool_result"


def test_unknown_malformed_and_cross_session_events_are_ignored():
    projection = TurnProjection(SESSION, TURN)
    projection.start()
    before = len(projection.events)
    assert projection.consume(None) == []
    assert projection.consume("not an event") == []
    assert projection.consume({}) == []
    assert projection.consume({"type": "future.event", "data": {"x": 1}, "session_id": SESSION}) == []
    assert projection.consume(_ev("assistant.message", {"message_id": "m", "text": "x"}, session_id="ses_other")) == []
    assert projection.consume({"type": "assistant.message"}) == []  # missing data -> ignored
    # Verify no cross-session/unknown event leaked, and unknown types never emit.
    emitted = projection.consume({"type": "unknown.again", "session_id": SESSION, "data": {}})
    assert emitted == []
    types = _types(projection.events[before:])
    assert "future.event" not in types


def test_limit_exceeded_completed_run_is_tracked():
    projection = TurnProjection(SESSION, TURN)
    projection.start()
    projection.consume(_ev("tool.call", {
        "tool_call_id": "call_1", "run_id": "run_1", "name": "read_file",
        "arguments": "{}",
    }))
    emitted = projection.consume(_ev("run.completed", {
        "run_id": "run_1", "limit_exceeded": {"kind": "output_limit"},
    }))
    terminals = _terminal_tool_events(emitted)
    assert terminals["call_1"][0]["status"] == "failed"
    assert terminals["call_1"][0]["syntheticReason"] == "run_output_limit"
    assert projection.run_outcomes["run_1"]["limit_exceeded"] == {"kind": "output_limit"}


def test_sequence_can_continue_across_turns():
    first = TurnProjection(SESSION, "turn_1")
    first.start()
    first.finish("success")
    second = TurnProjection(SESSION, "turn_2", sequence_start=first.sequence)
    second.start()
    second.finish("success")
    assert [event["sequence"] for event in first.events + second.events] == list(
        range(1, len(first.events) + len(second.events) + 1)
    )
    assert first.events[-1]["turnId"] == "turn_1"
    assert second.events[-1]["turnId"] == "turn_2"
