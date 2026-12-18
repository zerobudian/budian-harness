from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SDK_ROOT = REPO_ROOT / "sdk" / "python"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from budian_harness_sdk import (  # noqa: E402
    EXIT_CANCELLED,
    EXIT_CONFIG,
    EXIT_NEEDS,
    Client,
    ExecError,
    NeedsApprovalError,
    NeedsInputError,
    RunResult,
    Thread,
    WorkspaceMismatchError,
)


def _cli_client(tmp_path: Path, **kwargs) -> Client:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    options = {
        "command": [sys.executable, "-m", "budian_harness.main"],
        "data_dir": tmp_path / "data",
        "mock": True,
        "env": env,
    }
    options.update(kwargs)
    return Client(**options)


def _contract(session_id: str, turn_id: str, sequence: int, event_type: str, data: dict) -> dict:
    return {
        "schemaVersion": 1,
        "sequence": sequence,
        "type": event_type,
        "sessionId": session_id,
        "turnId": turn_id,
        "createdAt": "2026-01-01T00:00:00.000Z",
        "data": data,
    }


def _write_event_script(tmp_path: Path, name: str, events: list[dict], exit_code: int) -> Path:
    path = tmp_path / name
    payload = json.dumps(events, ensure_ascii=False)
    path.write_text(
        "import json, sys\n"
        f"EVENTS = json.loads({payload!r})\n"
        "for event in EVENTS:\n"
        "    print(json.dumps(event, ensure_ascii=False), flush=True)\n"
        f"sys.exit({exit_code})\n",
        encoding="utf-8",
    )
    return path


def _success_script(tmp_path: Path) -> Path:
    sid, tid = "ses_fake", "turn_fake"
    events = [
        _contract(sid, tid, 1, "turn.started", {
            "status": "in_progress", "workspace": "/fake/ws", "prompt": "x",
        }),
        {
            "schemaVersion": 1, "sequence": 2, "type": "future.event",
            "sessionId": sid, "turnId": tid, "data": {"x": 1},
        },
        _contract(sid, tid, 2, "item.created", {
            "itemId": "msg_1", "itemType": "assistant_message",
            "status": "in_progress", "text": "",
        }),
        # Malformed line (not JSON) is inserted between stdout events.
        "__MALFORMED__",
        _contract(sid, tid, 3, "item.completed", {
            "itemId": "msg_1", "itemType": "assistant_message",
            "status": "completed", "text": "hi",
        }),
        _contract(sid, tid, 4, "turn.completed", {"status": "success"}),
        _contract(sid, tid, 5, "exec.completed", {
            "status": "success", "exit_code": 0, "turns": 1,
        }),
        # Protocol-violating event after the terminal must be ignored.
        _contract(sid, tid, 6, "item.updated", {
            "itemId": "late", "itemType": "assistant_message", "text": "late",
        }),
    ]
    path = tmp_path / "fake_exec_success.py"
    payload = json.dumps(events, ensure_ascii=False)
    path.write_text(
        "import json, sys\n"
        f"EVENTS = json.loads({payload!r})\n"
        "for event in EVENTS:\n"
        "    if event == '__MALFORMED__':\n"
        "        print('this is not json', flush=True)\n"
        "        continue\n"
        "    print(json.dumps(event, ensure_ascii=False), flush=True)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    return path


def _cancel_script(tmp_path: Path) -> Path:
    sid, tid = "ses_cancel", "turn_cancel"
    started = _contract(sid, tid, 1, "turn.started", {
        "status": "in_progress", "workspace": "/fake/ws",
    })
    completed = _contract(sid, tid, 2, "turn.completed", {
        "status": "cancelled",
        "error": {"code": "cancelled", "message": "run cancelled", "retryable": True},
        "exit_code": EXIT_CANCELLED,
    })
    terminal = _contract(sid, tid, 3, "exec.completed", {
        "status": "cancelled",
        "error": {"code": "cancelled", "message": "run cancelled", "retryable": True},
        "exit_code": EXIT_CANCELLED,
    })
    path = tmp_path / "fake_exec_cancel.py"
    path.write_text(
        "import json, signal, sys, time\n"
        f"STARTED = json.loads({json.dumps(started, ensure_ascii=False)!r})\n"
        f"COMPLETED = json.loads({json.dumps(completed, ensure_ascii=False)!r})\n"
        f"TERMINAL = json.loads({json.dumps(terminal, ensure_ascii=False)!r})\n"
        "def _cancel(*_):\n"
        "    print(json.dumps(COMPLETED, ensure_ascii=False), flush=True)\n"
        "    print(json.dumps(TERMINAL, ensure_ascii=False), flush=True)\n"
        "    sys.exit(130)\n"
        "signal.signal(signal.SIGINT, _cancel)\n"
        "print(json.dumps(STARTED, ensure_ascii=False), flush=True)\n"
        "while True:\n"
        "    time.sleep(0.05)\n",
        encoding="utf-8",
    )
    return path


def test_sdk_run_and_resume_keep_session_bound_to_workspace(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = _cli_client(tmp_path)
    thread = client.thread(cwd=ws)

    result = thread.run("你好")
    assert isinstance(result, RunResult)
    assert result.ok is True
    assert result.exit_code == 0
    assert result.status == "success"
    assert result.session_id and result.session_id.startswith("ses_")
    assert result.turn_id and result.turn_id.startswith("turn_")
    assert thread.session_id == result.session_id
    assert Path(thread.workspace).resolve() == ws.resolve()
    assert result.events[0]["type"] == "turn.started"
    assert result.events[-1]["type"] == "exec.completed"
    assert sum(event["type"] == "exec.completed" for event in result.events) == 1
    assert "收到" in result.assistant_text
    assert result.error is None
    assert result.retryable is False

    # Same Thread reuses the session id and workspace.
    second = thread.run("again")
    assert second.ok and second.session_id == result.session_id

    # stream() yields the same public events and stops at exec.completed.
    streamed = list(thread.stream("streamed"))
    assert streamed[0]["type"] == "turn.started"
    assert streamed[-1]["type"] == "exec.completed"
    assert [event["sequence"] for event in streamed] == list(range(1, len(streamed) + 1))

    # Client.resume with the same cwd succeeds and is the same session.
    resumed = client.resume(result.session_id, cwd=ws)
    third = resumed.run("resumed")
    assert third.ok and third.session_id == result.session_id

    # Client.resume without cwd lets exec use the stored session workspace.
    implicit = client.resume(result.session_id)
    fourth = implicit.run("implicit")
    assert fourth.ok and fourth.session_id == result.session_id
    assert Path(implicit.workspace).resolve() == ws.resolve()


def test_sdk_unknown_events_and_malformed_lines_are_ignored(tmp_path):
    script = _success_script(tmp_path)
    client = Client(command=[sys.executable, str(script)])
    thread = client.thread()
    result = thread.run("hi")
    assert result.ok is True
    assert result.exit_code == 0
    assert result.status == "success"
    assert result.session_id == "ses_fake"
    assert result.turn_id == "turn_fake"
    assert thread.session_id == "ses_fake"
    assert thread.workspace == "/fake/ws"
    assert [event["type"] for event in result.events] == [
        "turn.started", "item.created", "item.completed",
        "turn.completed", "exec.completed",
    ]
    assert all(event["type"] != "future.event" for event in result.events)
    assert all(event["data"].get("itemId") != "late" for event in result.events)
    assert result.assistant_text == "hi"


def test_sdk_workspace_mismatch_is_non_retryable(tmp_path):
    ws1 = tmp_path / "ws1"
    ws2 = tmp_path / "ws2"
    ws1.mkdir()
    ws2.mkdir()
    client = _cli_client(tmp_path)
    first = client.thread(cwd=ws1).run("first")
    session_id = first.session_id
    assert session_id

    mismatch = client.resume(session_id, cwd=ws2)
    with pytest.raises(WorkspaceMismatchError) as excinfo:
        mismatch.run("second")
    error = excinfo.value
    assert isinstance(error, ExecError)
    assert error.exit_code == EXIT_CONFIG == 2
    assert error.status == "error"
    assert error.code == "workspace_mismatch"
    assert error.retryable is False
    assert error.events[-1]["type"] == "exec.completed"
    assert error.result is not None and error.result.ok is False

    # check=False gives the same result without raising.
    unchecked = mismatch.run("third", check=False)
    assert unchecked.ok is False
    assert unchecked.exit_code == EXIT_CONFIG
    assert unchecked.status == "error"
    assert (unchecked.error or {}).get("code") == "workspace_mismatch"
    assert unchecked.retryable is False

    # Thread.resume() with a different cwd is rejected the same way.
    bound = client.resume(session_id, cwd=ws1)
    with pytest.raises(WorkspaceMismatchError):
        bound.resume(cwd=ws2).run("fourth")


def test_sdk_needs_input_and_needs_approval_map_to_errors(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    client = _cli_client(tmp_path)
    thread = client.thread(cwd=ws)

    unchecked = thread.run("演示提问", check=False)
    assert unchecked.ok is False
    assert unchecked.exit_code == EXIT_NEEDS == 3
    assert unchecked.status == "needs_input"
    assert (unchecked.error or {}).get("code") == "needs_input"
    assert unchecked.retryable is False

    with pytest.raises(NeedsInputError) as excinfo:
        client.thread(cwd=ws).run("演示提问")
    err = excinfo.value
    assert err.exit_code == EXIT_NEEDS
    assert err.status == "needs_input"
    assert err.retryable is False
    assert err.events

    # needs_approval mapping via the public JSONL contract.
    sid, tid = "ses_approval", "turn_approval"
    error = {"code": "needs_approval", "message": "approval required", "retryable": False}
    events = [
        _contract(sid, tid, 1, "turn.started", {"status": "in_progress"}),
        _contract(sid, tid, 2, "turn.completed", {
            "status": "needs_approval", "error": error, "exit_code": 3,
        }),
        _contract(sid, tid, 3, "exec.completed", {
            "status": "needs_approval", "error": error, "exit_code": 3,
        }),
    ]
    script = _write_event_script(tmp_path, "needs_approval.py", events, 3)
    approval_client = Client(command=[sys.executable, str(script)])
    with pytest.raises(NeedsApprovalError) as approval_exc:
        approval_client.thread().run("write")
    assert approval_exc.value.exit_code == 3
    assert approval_exc.value.status == "needs_approval"
    assert approval_exc.value.retryable is False


def test_sdk_cancel_sends_sigint_and_thread_reports_130(tmp_path):
    script = _cancel_script(tmp_path)
    client = Client(command=[sys.executable, str(script)])
    thread = client.thread()
    events: list[dict] = []
    for event in thread.stream("hi"):
        events.append(event)
        if event["type"] == "turn.started":
            assert thread.cancel() is True
    assert events[-1]["type"] == "exec.completed"
    assert events[-1]["data"]["status"] == "cancelled"
    assert thread.last_result is not None
    assert thread.last_result.exit_code == EXIT_CANCELLED == 130
    assert thread.last_result.status == "cancelled"
    assert thread.last_result.ok is False
    assert thread.cancel() is False  # no process left to cancel

    sid, tid = "ses_cancelled", "turn_cancelled"
    cancelled_events = [
        _contract(sid, tid, 1, "turn.started", {"status": "in_progress"}),
        _contract(sid, tid, 2, "turn.completed", {
            "status": "cancelled",
            "error": {"code": "cancelled", "message": "run cancelled", "retryable": True},
            "exit_code": 130,
        }),
        _contract(sid, tid, 3, "exec.completed", {
            "status": "cancelled",
            "error": {"code": "cancelled", "message": "run cancelled", "retryable": True},
            "exit_code": 130,
        }),
    ]
    cancelled_script = _write_event_script(
        tmp_path, "cancelled_result.py", cancelled_events, 130
    )
    with pytest.raises(ExecError) as excinfo:
        Client(command=[sys.executable, str(cancelled_script)]).thread().run("hi")
    assert excinfo.value.exit_code == EXIT_CANCELLED
    assert excinfo.value.status == "cancelled"


def test_sdk_client_cancel_running_thread(tmp_path):
    script = _cancel_script(tmp_path)
    client = Client(command=[sys.executable, str(script)])
    thread = client.thread()
    inbox: "queue.Queue[tuple[str, object]]" = queue.Queue()

    def worker() -> None:
        try:
            for event in thread.stream("hi"):
                inbox.put(("event", event))
        except BaseException as exc:  # noqa: BLE001 - surfaced to the test
            inbox.put(("exc", exc))
        finally:
            inbox.put(("done", thread.last_result))

    runner = threading.Thread(target=worker)
    runner.start()
    # Wait until the child has installed its SIGINT handler and emitted
    # turn.started, so cancel() has a deterministic target.
    while True:
        kind, payload = inbox.get(timeout=5)
        if kind == "event" and isinstance(payload, dict) and payload.get("type") == "turn.started":
            break
    assert client.cancel() is True
    runner.join(timeout=5)
    assert not runner.is_alive()
    result = thread.last_result
    assert result is not None
    assert result.exit_code == EXIT_CANCELLED
    assert result.status == "cancelled"
