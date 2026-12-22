"""Round 24 regression and property tests for agent tools and assignments.

Focus: argument validation at the agent-tool boundary, blank broadcasts that
must not wake idle children, deterministic ordering, terminal state
immutability, and concurrent create/transition races.
"""

from __future__ import annotations

import random
import threading
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from budian_harness.assignments import (
    ASSIGNMENT_STATES,
    AssignmentError,
    AssignmentService,
)
from budian_harness.store import EventStore
from budian_harness.tools.agents import (
    BroadcastAgentMessageTool,
    KillAgentTool,
    SendAgentMessageTool,
    SpawnAgentTool,
)
from budian_harness.tools.base import ToolContext


# ---------------------------------------------------------------------------
# Agent tool boundary
# ---------------------------------------------------------------------------
class _FakeRuntime:
    def __init__(self) -> None:
        self.spawn_calls: list[tuple[str, dict]] = []
        self.send_calls: list[tuple[str, dict]] = []
        self.broadcast_calls: list[tuple[str, str]] = []
        self.kill_calls: list[tuple[str, str]] = []
        self.agents: list[dict] = []
        self.error: BaseException | None = None
        self.killed: dict | None = {"agent_id": "ses_child", "name": "worker"}

    def _maybe_fail(self) -> None:
        if self.error is not None:
            raise self.error

    async def spawn_agent(self, session_id: str, **kwargs):
        self.spawn_calls.append((session_id, kwargs))
        self._maybe_fail()
        return {"agent_id": "ses_new", "name": kwargs["name"]}

    async def send_agent_message(self, session_id: str, **kwargs):
        self.send_calls.append((session_id, kwargs))
        self._maybe_fail()
        return {"status": "queued"}

    async def broadcast_agent_message(self, session_id: str, message: str):
        self.broadcast_calls.append((session_id, message))
        self._maybe_fail()
        return 2

    def list_agents(self, session_id: str):
        self._maybe_fail()
        return list(self.agents)

    async def kill_agent(self, session_id: str, target: str):
        self.kill_calls.append((session_id, target))
        self._maybe_fail()
        return self.killed


def _ctx(runtime: _FakeRuntime, tmp_path: Path, session_id: str = "ses_parent"):
    return ToolContext(
        session_id=session_id,
        run_id="run_1",
        workspace=tmp_path,
        store=None,
        runtime=runtime,
    )


_BASE_SPAWN = {
    "name": "worker",
    "description": "职责",
    "prompt": "do work",
    "permission": "read-only",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["name", "prompt"])
@pytest.mark.parametrize("bad", [None, "", "   ", 0, 7, True, [], {}, ["worker"]])
async def test_spawn_required_text_rejects_coercible_junk(
    tmp_path: Path, field: str, bad
):
    runtime = _FakeRuntime()
    args = {**_BASE_SPAWN, field: bad}
    result = await SpawnAgentTool().run(args, _ctx(runtime, tmp_path))
    assert result.is_error is True
    assert runtime.spawn_calls == []


@pytest.mark.asyncio
async def test_spawn_none_name_is_not_turned_into_literal_None(tmp_path: Path):
    runtime = _FakeRuntime()
    args = {**_BASE_SPAWN, "name": None}
    result = await SpawnAgentTool().run(args, _ctx(runtime, tmp_path))
    assert result.is_error is True
    assert "None" not in result.content
    assert runtime.spawn_calls == []


@pytest.mark.asyncio
async def test_spawn_forwards_exact_strings_and_defaults(tmp_path: Path):
    runtime = _FakeRuntime()
    result = await SpawnAgentTool().run(
        {"name": " worker ", "description": "d", "prompt": "do it"},
        _ctx(runtime, tmp_path),
    )
    assert result.is_error is False
    assert len(runtime.spawn_calls) == 1
    session_id, kwargs = runtime.spawn_calls[0]
    assert session_id == "ses_parent"
    assert kwargs["name"] == " worker "
    assert kwargs["prompt"] == "do it"
    assert kwargs["description"] == "d"
    assert kwargs["permission"] == "read-only"
    assert kwargs["workspace_mode"] == "shared"
    assert kwargs["background"] == ""
    assert kwargs["role"] == ""
    assert kwargs["context"] == ""
    assert kwargs["delivery_conditions"] == ""
    assert kwargs["root_id"] is None
    assert kwargs["done_when"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("permission", "admin"),
        ("permission", "READ-ONLY"),
        ("permission", 1),
        ("workspace_mode", "bogus"),
        ("workspace_mode", "SHARED"),
        ("workspace_mode", 0),
        ("root_id", 123),
        ("root_id", ["root"]),
    ],
)
async def test_spawn_rejects_invalid_enum_and_root_types(
    tmp_path: Path, field: str, value
):
    runtime = _FakeRuntime()
    result = await SpawnAgentTool().run(
        {**_BASE_SPAWN, field: value}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert runtime.spawn_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "done_when",
    ["tests pass", ["ok", 1], ["ok", "   "], [""], 3, {"a": 1}],
)
async def test_spawn_rejects_invalid_done_when(tmp_path: Path, done_when):
    runtime = _FakeRuntime()
    result = await SpawnAgentTool().run(
        {**_BASE_SPAWN, "done_when": done_when}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert runtime.spawn_calls == []


def _expected_spawn_ok(args: dict) -> bool:
    if not (isinstance(args.get("name"), str) and args["name"].strip()):
        return False
    if not (isinstance(args.get("prompt"), str) and args["prompt"].strip()):
        return False
    for key in ("description", "background", "role", "context", "delivery_conditions"):
        value = args.get(key)
        if value is not None and not isinstance(value, str):
            return False
    for key, allowed in (
        ("permission", {"read-only", "full"}),
        ("workspace_mode", {"shared", "worktree", "root"}),
    ):
        value = args.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or value not in allowed:
            return False
    root_id = args.get("root_id")
    if root_id is not None and root_id != "" and not isinstance(root_id, str):
        return False
    done_when = args.get("done_when")
    if done_when is not None:
        if not isinstance(done_when, list):
            return False
        if not all(isinstance(item, str) and item.strip() for item in done_when):
            return False
    return True


@pytest.mark.asyncio
async def test_spawn_argument_property_matches_validation_rules(tmp_path: Path):
    rng = random.Random(20261222)
    bad_values = [0, 1, True, False, [], {}, ["x"]]

    def pick_text(*, optional: bool) -> object:
        if rng.random() < 0.72:
            if optional and rng.random() < 0.15:
                return None
            return rng.choice(["worker", "任务", "do work", "desc", " context "])
        if rng.random() < 0.5:
            return rng.choice(["", "   ", "\n"])
        return rng.choice(bad_values)

    def pick_enum(options: list[str]) -> object:
        if rng.random() < 0.72:
            return rng.choice([None, "", *options])
        return rng.choice(["bad", "SHARED", "READ-ONLY", 2, True])

    def pick_done_when() -> object:
        if rng.random() < 0.65:
            return rng.choice([None, [], ["a"], ["a", "b"], ["test", "audit"]])
        return rng.choice([["a", ""], ["ok", 1], "a", 3, {}])

    accepted = rejected = 0
    for _ in range(120):
        runtime = _FakeRuntime()
        args: dict = {
            "name": pick_text(optional=False),
            "prompt": pick_text(optional=False),
        }
        for key in ("description", "background", "role", "context", "delivery_conditions"):
            if rng.random() < 0.7:
                args[key] = pick_text(optional=True)
        if rng.random() < 0.8:
            args["permission"] = pick_enum(["read-only", "full"])
        if rng.random() < 0.8:
            args["workspace_mode"] = pick_enum(["shared", "worktree", "root"])
        if rng.random() < 0.5:
            args["root_id"] = rng.choice([None, "", "root_a", " root_b ", 5, False])
        if rng.random() < 0.5:
            args["done_when"] = pick_done_when()
        expected_ok = _expected_spawn_ok(args)
        result = await SpawnAgentTool().run(args, _ctx(runtime, tmp_path))
        if expected_ok:
            accepted += 1
            assert result.is_error is False, (args, result.content)
            assert len(runtime.spawn_calls) == 1
            _, kwargs = runtime.spawn_calls[0]
            assert kwargs["name"] == args["name"]
            assert kwargs["prompt"] == args["prompt"]
            done_when = args.get("done_when")
            assert kwargs["done_when"] == (
                list(done_when) if isinstance(done_when, list) else None
            )
            assert kwargs["root_id"] == (
                args["root_id"] if isinstance(args.get("root_id"), str) and args["root_id"] else None
            )
        else:
            rejected += 1
            assert result.is_error is True, args
            assert runtime.spawn_calls == [], args
    assert accepted > 0 and rejected > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [None, "", "   ", 1, ["a"]])
async def test_send_rejects_bad_target_or_message(tmp_path: Path, bad):
    runtime = _FakeRuntime()
    result = await SendAgentMessageTool().run(
        {"target": bad, "message": "hi"}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert runtime.send_calls == []
    result = await SendAgentMessageTool().run(
        {"target": "worker", "message": bad}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert runtime.send_calls == []


@pytest.mark.asyncio
async def test_send_validates_kind_and_wraps_runtime_errors(tmp_path: Path):
    runtime = _FakeRuntime()
    result = await SendAgentMessageTool().run(
        {"target": "worker", "message": "ping", "kind": "bogus"},
        _ctx(runtime, tmp_path),
    )
    assert result.is_error is True
    assert runtime.send_calls == []
    result = await SendAgentMessageTool().run(
        {"target": "worker", "message": "ping"}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is False
    assert runtime.send_calls[0][1] == {
        "target": "worker",
        "message": "ping",
        "kind": "message",
    }
    runtime.error = RuntimeError("boom")
    result = await SendAgentMessageTool().run(
        {"target": "worker", "message": "ping"}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert "boom" in result.content


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [None, "", "   ", "\n\t", 5, True, [], {}])
async def test_broadcast_rejects_blank_or_non_string_without_calling_runtime(
    tmp_path: Path, bad
):
    runtime = _FakeRuntime()
    result = await BroadcastAgentMessageTool().run(
        {"message": bad}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert runtime.broadcast_calls == []


@pytest.mark.asyncio
async def test_broadcast_wraps_runtime_errors_instead_of_raising(tmp_path: Path):
    runtime = _FakeRuntime()
    runtime.error = RuntimeError("offline")
    result = await BroadcastAgentMessageTool().run(
        {"message": "公共消息"}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert "offline" in result.content
    assert runtime.broadcast_calls == [("ses_parent", "公共消息")]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [None, "", "   ", 1, ["id"]])
async def test_kill_rejects_bad_target_without_calling_runtime(tmp_path: Path, bad):
    runtime = _FakeRuntime()
    result = await KillAgentTool().run({"target": bad}, _ctx(runtime, tmp_path))
    assert result.is_error is True
    assert runtime.kill_calls == []


@pytest.mark.asyncio
async def test_kill_missing_target_is_an_error_not_silent_success(tmp_path: Path):
    runtime = _FakeRuntime()
    runtime.killed = None
    result = await KillAgentTool().run(
        {"target": "worker"}, _ctx(runtime, tmp_path)
    )
    assert result.is_error is True
    assert result.content == "没有找到该子代理。"
    assert runtime.kill_calls == [("ses_parent", "worker")]

    runtime.killed = {"agent_id": "ses_child", "name": "worker"}
    ok = await KillAgentTool().run({"target": "worker"}, _ctx(runtime, tmp_path))
    assert ok.is_error is False
    assert "worker" in ok.content


@pytest.mark.asyncio
async def test_blank_broadcast_through_tool_does_not_wake_idle_agents(tmp_path: Path):
    from budian_harness.config import Settings
    from budian_harness.providers.mock import MockProvider
    from budian_harness.runtime import Runtime

    settings = Settings(
        data_dir=tmp_path / "data",
        provider="mock",
        serve_ui=False,
        goal_auto_continue=False,
    )
    store = EventStore(settings.data_dir / "harness.sqlite3")
    parent = store.create_session(title="parent", workspace=str(tmp_path), mode="full")
    child = store.create_session(
        title="idle-worker",
        workspace=str(tmp_path),
        mode="full",
        parent_session_id=parent["id"],
        agent_name="idle-worker",
        agent_permission="full",
        agent_status="idle",
    )
    runtime = Runtime(
        store, MockProvider(), settings, default_model="mock-model",
        model_contexts={"mock-model": 100_000},
    )
    try:
        parent_events_before = list(store.list_events(parent["id"]))
        child_events_before = list(store.all_events(child["id"]))
        ctx = ToolContext(
            session_id=parent["id"],
            run_id="run_1",
            workspace=tmp_path,
            store=store,
            runtime=runtime,
        )
        for bad in ("   ", None, ""):
            result = await BroadcastAgentMessageTool().run({"message": bad}, ctx)
            assert result.is_error is True
        assert store.list_events(parent["id"]) == parent_events_before
        assert store.all_events(child["id"]) == child_events_before
        assert store.get_session(child["id"])["agent_status"] == "idle"
        assert runtime.list_agents(parent["id"])[0]["status"] == "idle"
    finally:
        await runtime.shutdown()


# ---------------------------------------------------------------------------
# Assignment service validation
# ---------------------------------------------------------------------------
@pytest.fixture()
def env(tmp_path: Path) -> SimpleNamespace:
    store = EventStore(tmp_path / "state" / "harness.sqlite3")
    ws = tmp_path / "ws"
    ws.mkdir()
    parent = store.create_session(title="parent", workspace=str(ws))
    child = store.create_session(
        title="child",
        workspace=str(ws),
        parent_session_id=parent["id"],
    )
    service = AssignmentService(
        store,
        data_dir=tmp_path / "data",
        max_rework_rounds=2,
        max_assignment_depth=3,
    )
    return SimpleNamespace(
        tmp_path=tmp_path,
        ws=ws,
        store=store,
        parent=parent,
        child=child,
        service=service,
    )


_COUNTER = 0


def _new_child(env: SimpleNamespace) -> str:
    global _COUNTER
    _COUNTER += 1
    sid = f"ses_child_{_COUNTER}"
    env.store.create_session(
        session_id=sid,
        title=sid,
        workspace=str(env.ws),
        parent_session_id=env.parent["id"],
    )
    return sid


def _all_assignment_events(env: SimpleNamespace) -> list[dict]:
    return [
        event
        for event in env.store.list_events(env.parent["id"])
        if event["type"].startswith("assignment.")
    ]


def test_workspace_mode_enum_is_validated_atomically(env: SimpleNamespace):
    for bad in ["bogus", "SHARED", " shared", "shared ", "git"]:
        child_id = _new_child(env)
        with pytest.raises(AssignmentError) as excinfo:
            env.service.create(
                env.parent["id"], child_id, "task", workspace_mode=bad
            )
        assert excinfo.value.code == "invalid_workspace_mode"
        assert excinfo.value.status_code == 400
        assert excinfo.value.details.get("workspace_mode") == bad
        assert env.service.list_for_child(child_id) == []
        assert not [
            event
            for event in _all_assignment_events(env)
            if event["data"].get("child_session_id") == child_id
        ]
    child_id = _new_child(env)
    with pytest.raises(AssignmentError) as excinfo:
        env.service.create(env.parent["id"], child_id, "task", workspace_mode=123)
    assert excinfo.value.code == "invalid_workspace_mode"
    assert excinfo.value.status_code == 400
    assert env.service.list_for_child(child_id) == []

    child_id = _new_child(env)
    created = env.service.create(
        env.parent["id"], child_id, "task", workspace_mode="shared"
    )
    assert created["workspace_mode"] == "shared"
    root_child = _new_child(env)
    root_assignment = env.service.create(
        env.parent["id"], root_child, "task", workspace_mode="root"
    )
    assert root_assignment["workspace_mode"] == "root"


def test_worktree_id_requires_worktree_mode(env: SimpleNamespace):
    class _StubWorktrees:
        def get(self, worktree_id: str):
            return {"id": worktree_id, "status": "active"}

    service = AssignmentService(
        env.store, worktree_manager=_StubWorktrees(), data_dir=env.tmp_path / "data"
    )
    for mode in ("shared", "root"):
        child_id = _new_child(env)
        with pytest.raises(AssignmentError) as excinfo:
            service.create(
                env.parent["id"],
                child_id,
                "task",
                workspace_mode=mode,
                worktree_id="wt_1",
            )
        assert excinfo.value.code == "invalid_workspace_mode"
        assert excinfo.value.status_code == 400
        assert service.list_for_child(child_id) == []
    ok_child = _new_child(env)
    ok = service.create(
        env.parent["id"],
        ok_child,
        "task",
        workspace_mode="worktree",
        worktree_id="wt_1",
    )
    assert ok["worktree_id"] == "wt_1"
    inferred_child = _new_child(env)
    inferred = service.create(
        env.parent["id"], inferred_child, "task", worktree_id="wt_1"
    )
    assert inferred["workspace_mode"] == "worktree"


@pytest.mark.parametrize(
    "bad",
    [True, False, float("inf"), float("-inf"), float("nan"), 2.5, "abc", None, [], {}],
)
def test_assignment_limits_reject_non_integers_cleanly(env: SimpleNamespace, bad):
    with pytest.raises(ValueError, match="assignment limits must be integers"):
        AssignmentService(env.store, max_rework_rounds=bad)
    with pytest.raises(ValueError, match="assignment limits must be integers"):
        AssignmentService(env.store, max_assignment_depth=bad)


@pytest.mark.parametrize(
    "bad",
    [
        Fraction(3, 2),
        Fraction(2, 1),
        Decimal("1.5"),
        Decimal("2"),
        complex(2, 0),
    ],
)
def test_assignment_limits_reject_fraction_decimal_and_unsupported_numeric_types(
    env: SimpleNamespace, bad
):
    # Fraction/Decimal can define __int__ by truncating; they must not be
    # silently accepted as integral limits.
    with pytest.raises(ValueError, match="assignment limits must be integers"):
        AssignmentService(env.store, max_rework_rounds=bad)
    with pytest.raises(ValueError, match="assignment limits must be integers"):
        AssignmentService(env.store, max_assignment_depth=bad)


def test_assignment_limits_accept_int_like_values(env: SimpleNamespace):
    service = AssignmentService(
        env.store,
        max_rework_rounds=2.0,
        max_assignment_depth="3",
    )
    assert service.max_rework_rounds == 2
    assert service.max_assignment_depth == 3
    with pytest.raises(ValueError):
        AssignmentService(env.store, max_rework_rounds=-1)
    with pytest.raises(ValueError):
        AssignmentService(env.store, max_assignment_depth=0)


# ---------------------------------------------------------------------------
# Assignment state machine properties
# ---------------------------------------------------------------------------
# Independent reference model: op -> (required source state, target state).
_REFERENCE: dict[str, tuple[str, str]] = {
    "start": ("queued", "running"),
    "report": ("running", "reported"),
    "accept": ("reported", "accepted"),
    "rework": ("reported", "needs_rework"),
}
_TERMINAL = {"accepted", "failed", "cancelled"}


def _make_running(env: SimpleNamespace, child_id: str, **kwargs) -> dict:
    assignment = env.service.create(env.parent["id"], child_id, "task", **kwargs)
    return env.service.start(assignment["id"])


def test_terminal_states_are_immutable_and_emit_no_events(env: SimpleNamespace):
    paths = {
        "accepted": lambda aid: (
            env.service.start(aid),
            env.service.report(aid, summary="done"),
            env.service.accept(aid),
        ),
        "failed": lambda aid: env.service.fail(aid, error="boom"),
        "cancelled": lambda aid: env.service.cancel(aid, reason="stop"),
    }
    for terminal, reach in paths.items():
        child_id = _new_child(env)
        assignment = env.service.create(env.parent["id"], child_id, "task")
        aid = assignment["id"]
        reach(aid)
        current = env.service.get(aid)
        assert current["state"] == terminal
        events_before = len(_all_assignment_events(env))

        calls = [
            lambda: env.service.start(aid),
            lambda: env.service.report(aid, summary="late"),
            lambda: env.service.accept(aid),
            lambda: env.service.request_rework(aid),
            lambda: env.service.cancel(aid),
            lambda: env.service.fail(aid, error="late"),
            lambda: env.service.merge(aid),
        ]
        for call in calls:
            with pytest.raises(AssignmentError) as excinfo:
                call()
            expected = (
                "no_worktree"
                if terminal == "accepted" and excinfo.value.code == "no_worktree"
                else "invalid_state"
            )
            assert excinfo.value.code == expected
            assert excinfo.value.status_code == 409
        after = env.service.get(aid)
        assert after["state"] == terminal
        assert after["round"] == current["round"]
        assert len(_all_assignment_events(env)) == events_before
        assert env.service.get(aid) == after


def test_randomized_state_machine_matches_reference_model(tmp_path: Path):
    for seed in range(5):
        tmp = tmp_path / f"seed_{seed}"
        tmp.mkdir()
        ws = tmp / "ws"
        ws.mkdir()
        store = EventStore(tmp / "state" / "harness.sqlite3")
        parent = store.create_session(title="parent", workspace=str(ws))
        child = store.create_session(
            title="child", workspace=str(ws), parent_session_id=parent["id"]
        )
        max_rounds = 2
        service = AssignmentService(
            store,
            data_dir=tmp / "data",
            max_rework_rounds=max_rounds,
            max_assignment_depth=3,
        )
        aid = service.create(parent["id"], child["id"], "task")["id"]
        # Deterministic prelude: exercise both report-validation failures so
        # the 400/409 distinction is not left to the random walk.
        with pytest.raises(AssignmentError) as excinfo:
            service.report(aid, summary="   ")
        assert excinfo.value.code == "invalid_state"
        assert excinfo.value.status_code == 409
        service.start(aid)
        with pytest.raises(AssignmentError) as excinfo:
            service.report(aid, summary="   ")
        assert excinfo.value.code == "invalid_report"
        assert excinfo.value.status_code == 400
        assert service.get(aid)["state"] == "running"
        rng = random.Random(seed + 1)

        def all_events() -> list[dict]:
            return [
                event
                for event in store.list_events(parent["id"])
                if event["type"].startswith("assignment.")
            ]

        for _ in range(35):
            before = service.get(aid)
            events_before = all_events()
            op = rng.choice(
                ["start", "report", "accept", "rework", "cancel", "fail"]
            )
            bad_report = False
            if op == "report" and rng.random() < 0.35:
                bad_report = True

            expected_ok = False
            if op in _REFERENCE:
                source, _target = _REFERENCE[op]
                expected_ok = before["state"] == source
                if op == "rework":
                    expected_ok = expected_ok and before["round"] < max_rounds
            elif op in {"cancel", "fail"}:
                expected_ok = before["state"] not in _TERMINAL
            if bad_report:
                expected_ok = False

            error: AssignmentError | None = None
            out = None
            try:
                if op == "start":
                    out = service.start(aid)
                elif op == "report":
                    if bad_report:
                        out = service.report(aid, summary="   ")
                    else:
                        out = service.report(aid, summary="done", evidence=["e"])
                elif op == "accept":
                    out = service.accept(aid)
                elif op == "rework":
                    out = service.request_rework(aid, feedback="fix")
                elif op == "cancel":
                    out = service.cancel(aid, reason="stop")
                else:
                    out = service.fail(aid, error="boom")
            except AssignmentError as exc:
                error = exc

            after = service.get(aid)
            events_after = all_events()
            if expected_ok:
                assert error is None, (seed, op, error)
                assert after["state"] in ASSIGNMENT_STATES
                assert out["state"] == after["state"]
                assert after["state"] == out["state"]
                assert len(events_after) == len(events_before) + 1
                event = events_after[-1]["data"]
                assert event["assignment_id"] == aid
                assert event["parent_session_id"] == parent["id"]
                assert event["child_session_id"] == child["id"]
                assert event["previous_state"] == before["state"]
                assert event["state"] == after["state"]
                assert event["round"] == after["round"]
                assert event["depth"] == 1
                if op == "rework":
                    assert after["round"] == before["round"] + 1
                else:
                    assert after["round"] == before["round"]
                if op in {"start", "accept", "rework", "cancel", "fail"}:
                    assert event["action"] == op
                if op == "report":
                    assert event["summary"] == "done"
                if op in _TERMINAL or op in {"accept", "cancel", "fail"}:
                    assert after["state"] in ASSIGNMENT_STATES
            else:
                assert error is not None, (seed, op, before, after)
                if bad_report:
                    if before["state"] == "running":
                        assert error.code == "invalid_report"
                        assert error.status_code == 400
                    else:
                        assert error.code == "invalid_state"
                        assert error.status_code == 409
                elif op == "rework" and before["state"] == "reported":
                    assert error.code == "max_rework_rounds_exceeded"
                    assert error.status_code == 409
                else:
                    assert error.code == "invalid_state"
                    assert error.status_code == 409
                assert after == before
                assert len(events_after) == len(events_before)
            assert after["state"] in ASSIGNMENT_STATES
            assert 0 <= after["round"] <= max_rounds
            if before["state"] in _TERMINAL:
                assert after["state"] == before["state"]


def test_list_order_is_deterministic_even_with_identical_timestamps(
    env: SimpleNamespace, monkeypatch
):
    monkeypatch.setattr(
        "budian_harness.assignments.utc_now",
        lambda: "2026-12-22T00:00:00+00:00",
    )
    created_ids: list[str] = []
    for index in range(15):
        child_id = _new_child(env)
        assignment = env.service.create(env.parent["id"], child_id, f"task {index}")
        created_ids.append(assignment["id"])
    listed = env.service.list_for_parent(env.parent["id"])
    assert [item["id"] for item in listed] == created_ids
    for _ in range(5):
        assert env.service.list_for_parent(env.parent["id"]) == listed
        assert [item["id"] for item in env.service.list_by_state("queued")] == created_ids
    for assignment_id in created_ids[:5]:
        env.service.start(assignment_id)
    queued = [
        item["id"]
        for item in env.service.list_for_parent(env.parent["id"], state="queued")
    ]
    assert queued == created_ids[5:]
    running = [
        item["id"]
        for item in env.service.list_for_parent(env.parent["id"], state="running")
    ]
    assert running == created_ids[:5]


def test_parallel_create_same_child_has_one_winner_and_one_event(
    env: SimpleNamespace,
):
    for _ in range(3):
        child_id = _new_child(env)
        barriers = threading.Barrier(6)
        results: list[dict] = []
        errors: list[AssignmentError] = []
        lock = threading.Lock()

        def worker() -> None:
            barriers.wait()
            try:
                record = env.service.create(env.parent["id"], child_id, "race")
            except AssignmentError as exc:
                with lock:
                    errors.append(exc)
            except BaseException as exc:  # pragma: no cover - diagnostic
                with lock:
                    errors.append(exc)  # type: ignore[arg-type]
            else:
                with lock:
                    results.append(record)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
            assert not thread.is_alive()
        assert len(results) == 1, errors
        assert len(errors) == 5
        assert all(
            isinstance(exc, AssignmentError) and exc.code == "assignment_exists"
            for exc in errors
        )
        assert env.service.get_by_child(child_id)["id"] == results[0]["id"]
        assert len(env.service.list_for_child(child_id)) == 1
        created = [
            event
            for event in _all_assignment_events(env)
            if event["type"] == "assignment.created"
            and event["data"].get("child_session_id") == child_id
        ]
        assert len(created) == 1


def test_parallel_transition_race_has_single_winner_and_event(env: SimpleNamespace):
    for index in range(4):
        child_id = _new_child(env)
        assignment = env.service.create(env.parent["id"], child_id, "race")
        aid = assignment["id"]

        # Phase 1: two concurrent start() calls from queued.
        barrier = threading.Barrier(2)
        start_results: list[dict] = []
        start_errors: list[AssignmentError] = []
        lock = threading.Lock()

        def start_worker() -> None:
            barrier.wait()
            try:
                record = env.service.start(aid)
            except AssignmentError as exc:
                with lock:
                    start_errors.append(exc)
            else:
                with lock:
                    start_results.append(record)

        threads = [threading.Thread(target=start_worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert len(start_results) == 1
        assert len(start_errors) == 1
        assert start_errors[0].code == "invalid_state"

        # Phase 2: two concurrent report() calls from running.  Only one may
        # win; the loser must not overwrite the report or emit a second event.
        barrier = threading.Barrier(2)
        phase2: list[tuple[str, object]] = []

        def report_worker(summary: str) -> None:
            barrier.wait()
            try:
                record = env.service.report(aid, summary=summary)
            except AssignmentError as exc:
                with lock:
                    phase2.append(("error", exc))
            else:
                with lock:
                    phase2.append(("ok", record))

        threads = [
            threading.Thread(target=report_worker, args=("done-a",)),
            threading.Thread(target=report_worker, args=("done-b",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
            assert not thread.is_alive()
        ok_items = [item for item in phase2 if item[0] == "ok"]
        error_items = [item for item in phase2 if item[0] == "error"]
        assert len(ok_items) == 1, phase2
        assert len(error_items) == 1, phase2
        winner = ok_items[0][1]
        loser = error_items[0][1]
        assert isinstance(loser, AssignmentError)
        assert loser.code == "invalid_state"
        assert env.service.get(aid)["state"] == winner["state"]
        assert winner["state"] == "reported"
        events = [
            event
            for event in _all_assignment_events(env)
            if event["data"].get("assignment_id") == aid
        ]
        assert [event["type"] for event in events] == [
            "assignment.created",
            "assignment.updated",
            "assignment.reported",
        ]
        assert events[-1]["data"]["state"] == "reported"
        assert events[-1]["data"]["summary"] == winner["result"]["summary"]

        # Phase 3: accept() vs request_rework() from reported are mutually
        # exclusive.
        barrier = threading.Barrier(2)
        phase3: list[tuple[str, object]] = []

        def accept_worker() -> None:
            barrier.wait()
            try:
                record = env.service.accept(aid, review="ok")
            except AssignmentError as exc:
                with lock:
                    phase3.append(("error", exc))
            else:
                with lock:
                    phase3.append(("ok", record))

        def rework_worker() -> None:
            barrier.wait()
            try:
                record = env.service.request_rework(aid, feedback="fix")
            except AssignmentError as exc:
                with lock:
                    phase3.append(("error", exc))
            else:
                with lock:
                    phase3.append(("ok", record))

        threads = [
            threading.Thread(target=accept_worker),
            threading.Thread(target=rework_worker),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
            assert not thread.is_alive()
        ok3 = [item for item in phase3 if item[0] == "ok"]
        err3 = [item for item in phase3 if item[0] == "error"]
        assert len(ok3) == 1, phase3
        assert len(err3) == 1, phase3
        final_winner = ok3[0][1]
        final_loser = err3[0][1]
        assert isinstance(final_loser, AssignmentError)
        assert final_loser.code == "invalid_state"
        assert final_winner["state"] in {"accepted", "needs_rework"}
        assert env.service.get(aid)["state"] == final_winner["state"]
        reviewed = [
            event
            for event in _all_assignment_events(env)
            if event["type"] == "assignment.reviewed"
            and event["data"].get("assignment_id") == aid
        ]
        assert len(reviewed) == 1
        assert reviewed[0]["data"]["state"] == final_winner["state"]


def test_paused_transition_cannot_interleave_event_order_before_commit(
    env: SimpleNamespace, monkeypatch
):
    child_id = _new_child(env)
    assignment = env.service.create(env.parent["id"], child_id, "atomic")
    aid = assignment["id"]
    store = env.store
    original_insert = store.insert_event
    paused = threading.Event()
    release = threading.Event()

    def paused_insert(conn, session_id, event_type, data):
        # Pause after the UPDATE statement has run but before the transition
        # event is inserted, inside the same transaction.
        if data.get("action") == "start" and not paused.is_set():
            paused.set()
            assert release.wait(5), "paused transition was never released"
        return original_insert(conn, session_id, event_type, data)

    monkeypatch.setattr(store, "insert_event", paused_insert)

    start_results: list[dict] = []
    start_errors: list[BaseException] = []

    def start_worker() -> None:
        try:
            start_results.append(env.service.start(aid))
        except BaseException as exc:  # pragma: no cover - assertion aid
            start_errors.append(exc)

    worker = threading.Thread(target=start_worker)
    worker.start()
    assert paused.wait(5), "start transition never reached event insertion"

    # While the first transition is between UPDATE and event insert, the
    # uncommitted state is invisible and no second event may jump ahead.
    assert env.service.get(aid)["state"] == "queued"
    assert [
        event["type"]
        for event in _all_assignment_events(env)
        if event["data"].get("assignment_id") == aid
    ] == ["assignment.created"]

    contender: dict[str, object] = {}

    def report_worker() -> None:
        try:
            contender["ok"] = env.service.report(aid, summary="done")
        except BaseException as exc:
            contender["error"] = exc

    other = threading.Thread(target=report_worker)
    other.start()
    other.join(timeout=2)
    assert not other.is_alive()
    # The contender only sees the committed pre-transition state, so it is
    # rejected instead of emitting assignment.reported ahead of start.
    assert isinstance(contender.get("error"), AssignmentError)
    error = contender["error"]
    assert error.code == "invalid_state"
    assert error.status_code == 409
    assert "ok" not in contender

    release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert start_errors == []
    assert len(start_results) == 1
    assert start_results[0]["state"] == "running"

    events = [
        event
        for event in _all_assignment_events(env)
        if event["data"].get("assignment_id") == aid
    ]
    assert [event["type"] for event in events] == [
        "assignment.created",
        "assignment.updated",
    ]
    assert events[-1]["data"]["action"] == "start"
    assert events[-1]["data"]["state"] == "running"
    assert events[-1]["data"]["previous_state"] == "queued"

    # A legal follow-up operation after the atomic transition emitted its
    # event still appends strictly after it.
    reported = env.service.report(aid, summary="done")
    assert reported["state"] == "reported"
    events = [
        event
        for event in _all_assignment_events(env)
        if event["data"].get("assignment_id") == aid
    ]
    assert [event["type"] for event in events] == [
        "assignment.created",
        "assignment.updated",
        "assignment.reported",
    ]
