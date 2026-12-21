"""Non-interactive ``budian-harness exec`` mode.

Runs the same :class:`budian_harness.runtime.Runtime` as the HTTP app and ACP
server, but without starting a web server.  Public stdout is newline-delimited
JSON (one public event per line, ``schemaVersion == 1``); diagnostics go to
stderr.  Each input prompt is one public turn; one process emits exactly one
terminal ``exec.completed`` event and nothing after it.

Exit codes:

* ``0`` success
* ``2`` configuration / argument / workspace-binding error
* ``3`` needs approval / needs input (non-interactive)
* ``4`` run failure
* ``5`` timeout
* ``6`` step / loop / output limit
* ``130`` cancelled (SIGINT or explicit cancel)

Interaction approvals and questions are deliberately not answered here: the
running turn is cancelled and reported as ``needs_approval`` / ``needs_input``
so a non-interactive caller never hangs.  Interactive approval remains an ACP
(or HTTP UI) concern.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import signal
import sys
from pathlib import Path
from typing import Any, Iterable, TextIO

from .acp import build_runtime
from .config import Settings
from .ids import new_id
from .media import MediaError
from .runtime import ActiveRunError
from .turn_projection import RUN_TERMINAL_EVENTS, TurnProjection

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_NEEDS = 3
EXIT_RUN_FAILED = 4
EXIT_TIMEOUT = 5
EXIT_LIMIT = 6
EXIT_CANCELLED = 130

LIMIT_KINDS = frozenset({"max_tool_steps", "tool_loop", "output_limit"})
VALID_MODES = frozenset({"approval", "full", "plan"})
CANCEL_GRACE_SECONDS = 5.0
POLL_INTERVAL_SECONDS = 0.02


# ---------------------------------------------------------------------------
# CLI argument plumbing
# ---------------------------------------------------------------------------


def _configure_parser(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("prompt", nargs="?", default=None, help="single prompt (otherwise read one prompt per stdin line)")
    parser.add_argument("--session", default=None, help="resume this session id")
    parser.add_argument("--cwd", default=None, help="workspace directory (bound to the session)")
    parser.add_argument("--model", default=None)
    parser.add_argument("--effort", default=None)
    parser.add_argument("--timeout", type=float, default=None, help="overall timeout in seconds for one turn")
    parser.add_argument("--max-steps", type=int, default=None, help="maximum model/tool steps for one turn")
    parser.add_argument("--mode", choices=sorted(VALID_MODES), default=None, help="permission mode for this run")
    parser.add_argument(
        "--json", action="store_true",
        help="emit JSONL on stdout (JSONL is always the exec stdout format)",
    )
    # These are also accepted after the subcommand; SUPPRESS keeps the values
    # parsed before ``exec`` from being overwritten by subparser defaults.
    parser.add_argument("--data-dir", type=Path, default=argparse.SUPPRESS)
    parser.add_argument("--mock", action="store_true", default=argparse.SUPPRESS)
    return parser


def add_exec_parser(subparsers: Any) -> argparse.ArgumentParser:
    """Register the ``exec`` subcommand on an existing argparse subparsers."""

    parser = subparsers.add_parser(
        "exec",
        help="run one or more prompts non-interactively and print JSONL events",
    )
    return _configure_parser(parser)


def build_exec_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="budian-harness exec")
    return _configure_parser(parser)


def main(argv: list[str] | None = None) -> int:
    """Standalone entry point (``python -m budian_harness.exec``)."""

    parser = build_exec_parser()
    args = parser.parse_args(argv)
    settings = Settings()
    data_dir = getattr(args, "data_dir", None)
    if data_dir:
        settings.data_dir = Path(data_dir).expanduser()
    if getattr(args, "mock", False):
        settings.provider = "mock"
        settings.mock_only = True
    return run_exec_cli(args, settings)


# ---------------------------------------------------------------------------
# Public JSONL helpers
# ---------------------------------------------------------------------------


def _write_event(out: TextIO, event: dict[str, Any]) -> None:
    out.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
    out.flush()


def _write_events(out: TextIO, events: Iterable[dict[str, Any]]) -> None:
    wrote = False
    for event in events:
        out.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        wrote = True
    if wrote:
        out.flush()


def _log(err: TextIO | None, message: str) -> None:
    if err is None:
        return
    try:
        print(f"[budian-harness exec] {message}", file=err, flush=True)
    except Exception:
        pass


def _error(code: str, message: str, retryable: bool) -> dict[str, Any]:
    return {"code": code, "message": message, "retryable": bool(retryable)}


def _emit_fatal(
    out: TextIO,
    *,
    session_id: str,
    sequence_start: int,
    status: str,
    error: dict[str, Any],
    exit_code: int,
    extra: dict[str, Any] | None = None,
) -> int:
    projection = TurnProjection(
        session_id or "", new_id("turn"), sequence_start=sequence_start
    )
    data: dict[str, Any] = {
        "status": status,
        "exit_code": exit_code,
        "turns": 0,
        "error": error,
    }
    if extra:
        data.update(extra)
    _write_events(out, projection.emit_terminal("exec.completed", data))
    return exit_code


# ---------------------------------------------------------------------------
# Signal / cancel helpers
# ---------------------------------------------------------------------------


def _install_sigint(loop: asyncio.AbstractEventLoop, cancel: asyncio.Event) -> tuple[Any, bool]:
    """Route SIGINT to cancel; returns (previous handler, installed)."""

    try:
        previous = signal.getsignal(signal.SIGINT)
    except Exception:
        previous = None
    try:
        loop.add_signal_handler(signal.SIGINT, cancel.set)
        return previous, True
    except (NotImplementedError, RuntimeError, ValueError):
        pass
    try:
        previous = signal.getsignal(signal.SIGINT)
        signal.signal(
            signal.SIGINT,
            lambda *_: loop.call_soon_threadsafe(cancel.set),
        )
        return previous, True
    except (ValueError, OSError, RuntimeError):
        return previous, False


def _restore_sigint(previous: Any, installed: bool) -> None:
    if not installed:
        return
    try:
        signal.signal(signal.SIGINT, previous if previous is not None else signal.default_int_handler)
    except (ValueError, OSError, RuntimeError, TypeError):
        pass


async def _wait_task(task: asyncio.Task[Any] | None) -> None:
    if task is None or task.done():
        return
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling():
            raise
    except Exception:
        pass


async def _cancel_runtime_run(runtime: Any, run_id: str) -> None:
    try:
        await asyncio.wait_for(runtime.cancel(run_id), timeout=10.0)
    except asyncio.TimeoutError:
        pass
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling():
            raise
    except Exception:
        pass


async def _shutdown_runtime(runtime: Any) -> None:
    try:
        await asyncio.wait_for(runtime.shutdown(), timeout=15.0)
    except asyncio.TimeoutError:
        pass
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling():
            raise
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Turn monitoring
# ---------------------------------------------------------------------------


def _active_or_unfinished_run(
    store: Any,
    session_id: str,
    started_runs: list[str],
    terminal_runs: set[str],
) -> str | None:
    active = store.active_run(session_id)
    if active is not None and active.get("id"):
        return str(active["id"])
    for run_id in reversed(started_runs):
        if run_id and run_id not in terminal_runs:
            return run_id
    return None


def _resolve_turn_outcome(
    *,
    cancel_reason: str | None,
    cancel_detail: dict[str, Any] | None,
    timeout: float | None,
    started_runs: list[str],
    run_outcomes: dict[str, dict[str, Any]],
) -> tuple[str, int, dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, str | None]:
    """Return (status, exit_code, error, limit_exceeded, needs, reason)."""

    if cancel_reason == "needs_approval":
        tool = (cancel_detail or {}).get("tool") or "unknown"
        error = _error("needs_approval", f"approval required for tool: {tool}", False)
        return "needs_approval", EXIT_NEEDS, error, None, cancel_detail, "needs_approval"
    if cancel_reason == "needs_input":
        error = _error("needs_input", "the run is waiting for user input", False)
        return "needs_input", EXIT_NEEDS, error, None, cancel_detail, "needs_input"
    if cancel_reason == "timeout":
        suffix = f" after {timeout} seconds" if timeout is not None else ""
        error = _error("timeout", f"exec timed out{suffix}", True)
        return "timeout", EXIT_TIMEOUT, error, None, None, "timeout"
    if cancel_reason == "cancelled":
        error = _error("cancelled", "run cancelled", True)
        return "cancelled", EXIT_CANCELLED, error, None, None, "cancelled"

    for run_id in started_runs:
        outcome = run_outcomes.get(run_id)
        if not outcome:
            continue
        event = outcome.get("event")
        limit = outcome.get("limit_exceeded")
        if event == "run.failed":
            kind = outcome.get("error_code") or (
                limit.get("kind") if isinstance(limit, dict) else None
            )
            message = str(outcome.get("error") or "run failed")
            if kind in LIMIT_KINDS:
                error = _error(str(kind), message, False)
                return (
                    "limit_exceeded", EXIT_LIMIT, error,
                    limit if isinstance(limit, dict) else {"kind": str(kind)},
                    None, str(kind),
                )
            error = _error(
                str(kind or "run_failed"),
                message,
                bool(outcome.get("retryable")),
            )
            return "failed", EXIT_RUN_FAILED, error, None, None, "run_failed"
        if event == "run.completed":
            if isinstance(limit, dict) and limit.get("kind"):
                kind = str(limit["kind"])
                error = _error(kind, f"run stopped by limit: {kind}", False)
                return "limit_exceeded", EXIT_LIMIT, error, limit, None, kind
        if event == "run.cancelled":
            error = _error("cancelled", "run cancelled", True)
            return "cancelled", EXIT_CANCELLED, error, None, None, "cancelled"
        if event == "run.interrupted":
            error = _error(
                "run_interrupted",
                str(outcome.get("reason") or "run interrupted"),
                bool(outcome.get("retryable")),
            )
            return "failed", EXIT_RUN_FAILED, error, None, None, "run_interrupted"

    # Every followed run completed normally (hidden continuation runs included).
    if started_runs and all(
        (run_outcomes.get(run_id) or {}).get("event") == "run.completed"
        for run_id in started_runs
    ):
        return "success", EXIT_OK, None, None, None, None
    # No terminal outcome was observed (e.g. forced cancellation timeout).
    if started_runs:
        error = _error("no_terminal_run", "run ended without a terminal event", True)
        return "failed", EXIT_RUN_FAILED, error, None, None, "no_terminal_run"
    return "success", EXIT_OK, None, None, None, None


async def _monitor_turn(
    *,
    runtime: Any,
    store: Any,
    session_id: str,
    run_id: str,
    baseline: int,
    projection: TurnProjection,
    timeout: float | None,
    deadline: float | None,
    cancel: asyncio.Event,
    out: TextIO,
    err: TextIO | None,
) -> tuple[str, int, dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, str | None]:
    loop = asyncio.get_running_loop()
    cursor = baseline
    started_runs: list[str] = [run_id]
    terminal_runs: set[str] = set()
    first_needs: tuple[str, dict[str, Any]] | None = None
    cancel_reason: str | None = None
    cancel_detail: dict[str, Any] | None = None
    cancel_sent_for: set[str] = set()
    cancel_deadline: float | None = None

    while True:
        # 1. Drain persisted events and project them to stdout.
        while True:
            batch = store.list_events(session_id, after_seq=cursor, limit=500)
            if not batch:
                break
            for event in batch:
                seq = event.get("seq")
                if isinstance(seq, int) and seq > cursor:
                    cursor = seq
                event_type = event.get("type")
                data = event.get("data")
                if not isinstance(data, dict):
                    data = {}
                for public in projection.consume(event):
                    _write_event(out, public)
                if event_type == "run.started":
                    rid = str(data.get("run_id") or "")
                    if rid and rid not in started_runs:
                        started_runs.append(rid)
                elif event_type in RUN_TERMINAL_EVENTS:
                    rid = str(data.get("run_id") or "")
                    if rid:
                        terminal_runs.add(rid)
                elif event_type == "approval.requested":
                    if first_needs is None:
                        first_needs = ("needs_approval", {
                            "approval_id": data.get("approval_id"),
                            "run_id": data.get("run_id"),
                            "tool": data.get("tool"),
                            "arguments": data.get("arguments"),
                            "options": data.get("options"),
                        })
                elif event_type == "question.asked":
                    if first_needs is None:
                        first_needs = ("needs_input", {
                            "question_id": data.get("question_id"),
                            "run_id": data.get("run_id"),
                            "questions": data.get("questions"),
                        })

        latest = started_runs[-1] if started_runs else run_id

        # 2. Natural completion: the latest run is terminal, its runtime task
        # has finished launching any hidden continuation, and no new active run
        # exists.  (Checking the task avoids ending the turn in the small window
        # where Runtime has emitted run.completed but still starts a goal/queue
        # continuation.)
        if latest in terminal_runs:
            # ask_user is non-blocking in the Runtime: it can record
            # question.asked and still finish the run without waiting.  The
            # non-interactive contract is still "input required", not success.
            if first_needs is not None and cancel_reason is None:
                cancel_reason, cancel_detail = first_needs
            tasks = getattr(runtime, "_tasks", {})
            task = tasks.get(latest) if isinstance(tasks, dict) else None
            if task is not None and not task.done():
                await _wait_task(task)
                continue
            active = store.active_run(session_id)
            if active is not None and active.get("id") not in terminal_runs:
                if active.get("id") not in started_runs:
                    await asyncio.sleep(0.005)
                continue
            break

        # 3. Handle cancellation, timeout, and non-interactive interaction.
        now = loop.time()
        if cancel_reason is None:
            if cancel.is_set():
                cancel_reason = "cancelled"
            elif deadline is not None and now >= deadline:
                cancel_reason = "timeout"
            elif first_needs is not None:
                cancel_reason, cancel_detail = first_needs
        if cancel_reason is not None:
            target = _active_or_unfinished_run(
                store, session_id, started_runs, terminal_runs
            )
            if target and target not in cancel_sent_for:
                cancel_sent_for.add(target)
                cancel_deadline = now + CANCEL_GRACE_SECONDS
                await _cancel_runtime_run(runtime, target)
                continue
            if (
                cancel_deadline is not None
                and now >= cancel_deadline
                and latest not in terminal_runs
            ):
                # The run ignored cancellation; do not hang forever.  Shutdown
                # in the outer finally still cancels remaining tasks.
                break

        sleep_for = POLL_INTERVAL_SECONDS
        if cancel_reason is None and deadline is not None:
            remaining = deadline - loop.time()
            if remaining <= 0:
                continue
            sleep_for = min(sleep_for, remaining)
        if cancel_deadline is not None and latest not in terminal_runs:
            remaining = cancel_deadline - loop.time()
            if remaining <= 0:
                continue
            sleep_for = min(sleep_for, remaining)
        await asyncio.sleep(sleep_for)

    outcome = _resolve_turn_outcome(
        cancel_reason=cancel_reason,
        cancel_detail=cancel_detail,
        timeout=timeout,
        started_runs=started_runs,
        run_outcomes=projection.run_outcomes,
    )
    if cancel_reason is None and outcome[0] not in {"success"}:
        _log(err, f"turn ended with status={outcome[0]} error={outcome[2]}")
    return outcome


# ---------------------------------------------------------------------------
# Async execution core
# ---------------------------------------------------------------------------


async def _run_exec_async(
    settings: Settings,
    prompts: list[str],
    *,
    session_id: str | None,
    workspace: Path | None,
    model: str | None,
    effort: str | None,
    timeout: float | None,
    max_steps: int | None,
    mode: str | None,
    provider: Any,
    out: TextIO,
    err: TextIO | None,
    cancel_event: asyncio.Event | None,
) -> int:
    cancel = cancel_event or asyncio.Event()
    loop = asyncio.get_running_loop()
    previous_signal, signal_installed = _install_sigint(loop, cancel)

    runtime: Any = None
    store: Any = None
    active_session_id = str(session_id or "")
    seq = 0
    turns_run = 0
    final_projection: TurnProjection | None = None
    final_status = "error"
    final_exit = EXIT_CONFIG
    final_error: dict[str, Any] | None = None
    final_limit: dict[str, Any] | None = None
    final_needs: dict[str, Any] | None = None
    terminal_written = False

    try:
        if max_steps is not None:
            settings.max_tool_steps = int(max_steps)
        try:
            runtime, store, _router, _models = build_runtime(
                settings, provider=provider
            )
        except Exception as exc:  # noqa: BLE001 - setup failures are config errors
            error = _error(
                "runtime_setup_failed",
                f"{type(exc).__name__}: {exc}"[:2000],
                False,
            )
            _log(err, f"runtime setup failed: {error['message']}")
            # Let the single terminal writer in ``finally`` emit exec.completed
            # with the error fields; emitting it here as well would duplicate
            # the terminal event.
            final_status = "error"
            final_exit = EXIT_CONFIG
            final_error = error
            return final_exit

        # Resolve/validate the session and its workspace binding.
        try:
            session: dict[str, Any] | None = None
            effective_workspace: Path | None = workspace
            if active_session_id:
                session = store.get_session(active_session_id)
                if session is None:
                    final_status = "error"
                    final_exit = EXIT_CONFIG
                    final_error = _error(
                        "session_not_found",
                        f"session not found: {active_session_id}",
                        False,
                    )
                    final_projection = TurnProjection(
                        active_session_id, new_id("turn"), sequence_start=seq
                    )
                    seq = final_projection.sequence
                    return final_exit
                session_ws_raw = session.get("workspace")
                session_ws: Path | None = None
                if isinstance(session_ws_raw, str) and session_ws_raw.strip():
                    session_ws = Path(session_ws_raw).expanduser().resolve()
                if workspace is not None:
                    if session_ws is not None and session_ws != workspace:
                        final_status = "error"
                        final_exit = EXIT_CONFIG
                        final_error = _error(
                            "workspace_mismatch",
                            f"session {active_session_id} is bound to workspace "
                            f"{session_ws}, not {workspace}",
                            False,
                        )
                        final_projection = TurnProjection(
                            active_session_id, new_id("turn"), sequence_start=seq
                        )
                        seq = final_projection.sequence
                        return final_exit
                    effective_workspace = workspace
                    if session_ws is None:
                        store.update_session(
                            active_session_id, workspace=str(workspace)
                        )
                        session["workspace"] = str(workspace)
                else:
                    if session_ws is not None:
                        effective_workspace = session_ws
                    else:
                        effective_workspace = Path.cwd().expanduser().resolve()
                        store.update_session(
                            active_session_id,
                            workspace=str(effective_workspace),
                        )
                        session["workspace"] = str(effective_workspace)
            else:
                if workspace is None:
                    workspace = Path.cwd().expanduser().resolve()
                effective_workspace = workspace
                session = store.create_session(
                    title=effective_workspace.name or str(effective_workspace),
                    workspace=str(effective_workspace),
                    model=model,
                    effort=effort,
                    mode=mode or "approval",
                )
                session_id = str(session["id"])
                active_session_id = session_id
        except Exception as exc:  # noqa: BLE001 - DB/session resolution failure
            final_status = "error"
            final_exit = EXIT_CONFIG
            final_error = _error(
                "session_setup_failed",
                f"{type(exc).__name__}: {exc}"[:2000],
                False,
            )
            final_projection = TurnProjection(
                active_session_id, new_id("turn"), sequence_start=seq
            )
            seq = final_projection.sequence
            _log(err, final_error["message"])
            return final_exit

        assert effective_workspace is not None
        assert session is not None
        session_model = model or session.get("model")
        session_effort = effort if effort is not None else session.get("effort")
        session_mode = mode or session.get("mode") or "approval"

        for prompt in prompts:
            projection = TurnProjection(
                active_session_id, new_id("turn"), sequence_start=seq
            )
            final_projection = projection
            for public in projection.start(
                prompt=prompt,
                workspace=str(effective_workspace),
                model=session_model,
                effort=session_effort,
                mode=session_mode,
            ):
                _write_event(out, public)
            seq = projection.sequence
            turns_run += 1

            if cancel.is_set():
                final_status = "cancelled"
                final_exit = EXIT_CANCELLED
                final_error = _error("cancelled", "run cancelled", True)
                _write_events(out, projection.finish(
                    final_status,
                    error=final_error,
                    exit_code=final_exit,
                    reason="cancelled",
                ))
                seq = projection.sequence
                break

            baseline = store.last_event_seq(active_session_id)
            turn_started = loop.time()
            deadline = turn_started + timeout if timeout is not None else None

            outcome: tuple[
                str, int, dict[str, Any] | None, dict[str, Any] | None,
                dict[str, Any] | None, str | None,
            ]
            try:
                started = await runtime.start_run(
                    active_session_id,
                    text=prompt,
                    model=model,
                    effort=effort,
                    mode=mode,
                )
                run_id = str(started["run"]["id"])
            except ActiveRunError as exc:
                outcome = (
                    "failed", EXIT_RUN_FAILED,
                    _error("session_busy", f"session has an active run: {exc.run_id}", True),
                    None, None, "session_busy",
                )
            except (ValueError, KeyError, MediaError) as exc:
                outcome = (
                    "error", EXIT_CONFIG,
                    _error("invalid_request", str(exc)[:2000], False),
                    None, None, "invalid_request",
                )
            except Exception as exc:  # noqa: BLE001 - start boundary
                outcome = (
                    "failed", EXIT_RUN_FAILED,
                    _error(
                        "start_failed",
                        f"{type(exc).__name__}: {exc}"[:2000],
                        bool(getattr(exc, "retryable", False)),
                    ),
                    None, None, "start_failed",
                )
            else:
                outcome = await _monitor_turn(
                    runtime=runtime,
                    store=store,
                    session_id=active_session_id,
                    run_id=run_id,
                    baseline=baseline,
                    projection=projection,
                    timeout=timeout,
                    deadline=deadline,
                    cancel=cancel,
                    out=out,
                    err=err,
                )

            status, exit_code, error, limit_exceeded, needs, reason = outcome
            finish_events = projection.finish(
                status,
                error=error,
                limit_exceeded=limit_exceeded,
                reason=reason,
                exit_code=exit_code,
                needs=needs,
            )
            _write_events(out, finish_events)
            seq = projection.sequence
            final_status = status
            final_exit = exit_code
            final_error = error
            final_limit = limit_exceeded
            final_needs = needs
            if status != "success":
                break

    except Exception as exc:  # noqa: BLE001 - never leave the protocol unfinished
        final_status = "failed"
        final_exit = EXIT_RUN_FAILED
        final_error = _error(
            "exec_failed", f"{type(exc).__name__}: {exc}"[:2000], False
        )
        _log(err, final_error["message"])
        if final_projection is not None and not final_projection.finished and not final_projection.sealed:
            try:
                _write_events(out, final_projection.finish(
                    "failed",
                    error=final_error,
                    exit_code=final_exit,
                    reason="exec_failed",
                ))
                seq = final_projection.sequence
            except Exception:
                pass

    finally:
        if runtime is not None:
            await _shutdown_runtime(runtime)
        if not terminal_written:
            if final_projection is None or final_projection.sealed:
                previous_seq = (
                    final_projection.sequence if final_projection is not None else seq
                )
                final_projection = TurnProjection(
                    active_session_id, new_id("turn"), sequence_start=previous_seq
                )
            terminal_data: dict[str, Any] = {
                "status": final_status,
                "exit_code": final_exit,
                "turns": turns_run,
            }
            if final_error is not None:
                terminal_data["error"] = final_error
            if final_limit is not None:
                terminal_data["limit_exceeded"] = final_limit
            if final_needs is not None:
                terminal_data["needs"] = final_needs
            if final_projection.runs:
                terminal_data["run_ids"] = list(final_projection.runs)
            try:
                _write_events(
                    out,
                    final_projection.emit_terminal("exec.completed", terminal_data),
                )
            except BrokenPipeError:
                pass
            terminal_written = True
        _restore_sigint(previous_signal, signal_installed)

    return final_exit


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


async def run_exec(
    settings: Settings,
    prompts: Iterable[str],
    *,
    session_id: str | None = None,
    workspace: str | Path | None = None,
    model: str | None = None,
    effort: str | None = None,
    timeout: float | None = None,
    max_steps: int | None = None,
    mode: str | None = None,
    provider: Any = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    cancel_event: asyncio.Event | None = None,
) -> int:
    """Run prompts through the Runtime and write public JSONL to ``stdout``.

    This is the async programmatic entry point (tests inject ``provider`` and
    capture ``stdout``); the CLI wrapper is :func:`run_exec_cli`.
    """

    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    session_id = str(session_id).strip() if session_id else None
    if session_id == "":
        session_id = None
    model = str(model).strip() if model else None
    effort = str(effort).strip() if effort else None
    prompts_list = [str(prompt) for prompt in prompts if str(prompt).strip()]
    if not prompts_list:
        error = _error(
            "empty_prompt",
            "no prompt provided; pass one prompt or pipe one prompt per line on stdin",
            False,
        )
        return _emit_fatal(
            out,
            session_id=session_id or "",
            sequence_start=0,
            status="error",
            error=error,
            exit_code=EXIT_CONFIG,
        )
    if timeout is not None:
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = float("nan")
        if not math.isfinite(timeout) or timeout <= 0:
            return _emit_fatal(
                out,
                session_id=session_id or "",
                sequence_start=0,
                status="error",
                error=_error("invalid_timeout", "timeout must be a positive number of seconds", False),
                exit_code=EXIT_CONFIG,
            )
    if max_steps is not None:
        try:
            max_steps = int(max_steps)
        except (TypeError, ValueError):
            max_steps = 0
        if max_steps < 1:
            return _emit_fatal(
                out,
                session_id=session_id or "",
                sequence_start=0,
                status="error",
                error=_error("invalid_max_steps", "max-steps must be a positive integer", False),
                exit_code=EXIT_CONFIG,
            )
    if mode is not None and mode not in VALID_MODES:
        return _emit_fatal(
            out,
            session_id=session_id or "",
            sequence_start=0,
            status="error",
            error=_error("invalid_mode", f"mode must be one of: {', '.join(sorted(VALID_MODES))}", False),
            exit_code=EXIT_CONFIG,
        )
    workspace_path: Path | None = None
    if workspace is not None:
        try:
            workspace_path = Path(workspace).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            return _emit_fatal(
                out,
                session_id=session_id or "",
                sequence_start=0,
                status="error",
                error=_error("invalid_workspace", f"invalid workspace: {exc}", False),
                exit_code=EXIT_CONFIG,
            )
        if not workspace_path.is_dir():
            return _emit_fatal(
                out,
                session_id=session_id or "",
                sequence_start=0,
                status="error",
                error=_error(
                    "invalid_workspace",
                    f"workspace is not a directory: {workspace_path}",
                    False,
                ),
                exit_code=EXIT_CONFIG,
            )
    return await _run_exec_async(
        settings,
        prompts_list,
        session_id=session_id,
        workspace=workspace_path,
        model=model,
        effort=effort,
        timeout=timeout,
        max_steps=max_steps,
        mode=mode,
        provider=provider,
        out=out,
        err=err,
        cancel_event=cancel_event,
    )


def _read_prompts(args: argparse.Namespace, stdin: TextIO) -> list[str]:
    prompt = getattr(args, "prompt", None)
    if prompt is not None:
        return [str(prompt)]
    try:
        is_tty = stdin.isatty()
    except Exception:
        is_tty = False
    if is_tty:
        return []
    try:
        content = stdin.read()
    except Exception:
        return []
    return [line for line in str(content).splitlines() if line.strip()]


def run_exec_cli(
    args: argparse.Namespace,
    settings: Settings | None = None,
    *,
    provider: Any = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Synchronous CLI wrapper; returns the process exit code."""

    settings = settings if settings is not None else Settings()
    data_dir = getattr(args, "data_dir", None)
    if data_dir:
        settings.data_dir = Path(data_dir).expanduser()
    if getattr(args, "mock", False):
        settings.provider = "mock"
        settings.mock_only = True
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    source = stdin if stdin is not None else sys.stdin
    prompts = _read_prompts(args, source)
    try:
        return asyncio.run(run_exec(
            settings,
            prompts,
            session_id=getattr(args, "session", None),
            workspace=getattr(args, "cwd", None),
            model=getattr(args, "model", None),
            effort=getattr(args, "effort", None),
            timeout=getattr(args, "timeout", None),
            max_steps=getattr(args, "max_steps", None),
            mode=getattr(args, "mode", None),
            provider=provider,
            stdout=out,
            stderr=err,
        ))
    except KeyboardInterrupt:
        return EXIT_CANCELLED


__all__ = [
    "EXIT_CANCELLED",
    "EXIT_CONFIG",
    "EXIT_LIMIT",
    "EXIT_NEEDS",
    "EXIT_OK",
    "EXIT_RUN_FAILED",
    "EXIT_TIMEOUT",
    "add_exec_parser",
    "build_exec_parser",
    "main",
    "run_exec",
    "run_exec_cli",
]
