"""Client/Thread wrappers around the public ``budian-harness exec`` contract.

Only stdout JSONL events (``schemaVersion == 1``) and the process exit code
are consumed.  Unknown event types and malformed stdout lines are ignored so
older SDKs keep working when the CLI adds events.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import threading
import weakref
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Mapping, Sequence

SCHEMA_VERSION = 1

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_NEEDS = 3
EXIT_RUN_FAILED = 4
EXIT_TIMEOUT = 5
EXIT_LIMIT = 6
EXIT_CANCELLED = 130

KNOWN_EVENT_TYPES = frozenset({
    "turn.started",
    "turn.completed",
    "item.created",
    "item.updated",
    "item.completed",
    "exec.completed",
})


def _resolve_command(executable: Any, command: Any) -> list[str]:
    if command is not None:
        if isinstance(command, str):
            return [command]
        return [str(part) for part in command]
    if executable is None:
        executable = os.environ.get("BUDIAN_HARNESS_BIN") or "budian-harness"
    if isinstance(executable, str):
        return [executable]
    return [str(part) for part in executable]


class ExecError(RuntimeError):
    """A non-success exec result (or a protocol/process failure)."""

    def __init__(
        self,
        message: str,
        *,
        exit_code: int = 1,
        status: str = "error",
        error: Mapping[str, Any] | None = None,
        events: Iterable[dict[str, Any]] | None = None,
        result: "RunResult | None" = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = int(exit_code)
        self.status = str(status)
        if isinstance(error, Mapping):
            self.error = dict(error)
        else:
            self.error = {
                "code": "error",
                "message": str(error if error else message),
                "retryable": False,
            }
        self.events = list(events or [])
        self.result = result

    @property
    def code(self) -> str:
        return str(self.error.get("code") or "error")

    @property
    def retryable(self) -> bool:
        return bool(self.error.get("retryable", False))


class WorkspaceMismatchError(ExecError):
    """Resuming a session from a different workspace (non-retryable)."""


class NeedsApprovalError(ExecError):
    """The turn stopped because a tool requires human approval."""


class NeedsInputError(ExecError):
    """The turn stopped because the agent asked the user a question."""


@dataclass
class RunResult:
    """Parsed result of one ``Thread.run`` call."""

    events: list[dict[str, Any]] = field(default_factory=list)
    exit_code: int = 1
    session_id: str | None = None
    turn_id: str | None = None
    status: str = "error"
    terminal: dict[str, Any] | None = None
    stderr: str = ""
    # Error synthesized by the SDK when the process ended without a terminal
    # event (currently only a requested cancel, e.g. Windows TerminateProcess).
    _synthetic_error: dict[str, Any] | None = field(
        default=None, repr=False, compare=False
    )

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and self.status == "success"

    @property
    def error(self) -> dict[str, Any] | None:
        if isinstance(self.terminal, dict):
            data = self.terminal.get("data")
            if not isinstance(data, dict):
                return None
            error = data.get("error")
            return error if isinstance(error, dict) else None
        return self._synthetic_error

    @property
    def retryable(self) -> bool:
        error = self.error
        return bool(error.get("retryable")) if error else False

    @property
    def assistant_text(self) -> str:
        chunks: list[str] = []
        for event in self.events:
            if event.get("type") != "item.completed":
                continue
            data = event.get("data")
            if not isinstance(data, dict) or data.get("itemType") != "assistant_message":
                continue
            text = data.get("text")
            if isinstance(text, str) and text:
                chunks.append(text)
        return "\n".join(chunks)


def _error_message(status: str, exit_code: int, error: Mapping[str, Any] | None) -> str:
    if error and error.get("message"):
        return str(error["message"])
    if error and error.get("code"):
        return str(error["code"])
    return f"exec failed with status={status} (exit code {exit_code})"


def _raise_for_result(result: RunResult) -> None:
    if result.ok:
        return
    error = dict(result.error or {})
    if not error:
        error = {
            "code": "cancelled" if result.status == "cancelled" else "exec_failed",
            "message": _error_message(result.status, result.exit_code, None),
            "retryable": result.status in {"timeout", "cancelled"},
        }
    if result.terminal is None and not (
        result.status == "cancelled" and result.exit_code == EXIT_CANCELLED
    ):
        error = {
            "code": "missing_terminal_event",
            "message": "exec produced no exec.completed event",
            "retryable": False,
        }
    code = str(error.get("code") or "")
    message = _error_message(result.status, result.exit_code, error)
    if code == "workspace_mismatch":
        cls: type[ExecError] = WorkspaceMismatchError
    elif result.status == "needs_approval" or code == "needs_approval":
        cls = NeedsApprovalError
    elif result.status == "needs_input" or code == "needs_input":
        cls = NeedsInputError
    else:
        cls = ExecError
    raise cls(
        message,
        exit_code=result.exit_code,
        status=result.status,
        error=error,
        events=result.events,
        result=result,
    )


class Thread:
    """One exec session/thread; one ``run``/``stream`` is one exec process."""

    def __init__(
        self,
        client: "Client",
        *,
        session_id: str | None = None,
        workspace: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_steps: int | None = None,
        mode: str | None = None,
    ) -> None:
        self.client = client
        self.session_id = session_id
        self.workspace = str(workspace) if workspace is not None else None
        self.model = model
        self.effort = effort
        self.timeout = timeout
        self.max_steps = max_steps
        self.mode = mode
        self.turn_id: str | None = None
        self.last_exit_code: int | None = None
        self.last_result: RunResult | None = None
        self._known_workspace: str | None = self.workspace
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stderr_file: Any = None
        self._cancel_requested = False
        client._threads.add(self)

    # -- process control --------------------------------------------------

    def cancel(self) -> bool:
        """Ask the running exec process to cancel (SIGINT, graceful 130).

        On Windows the process is terminated instead; ``stream``/``run`` still
        report the requested cancel as ``status="cancelled"`` and exit code
        130 even when the terminated CLI could not emit a terminal event.
        """

        with self._lock:
            proc = self._proc
        if proc is None or proc.poll() is not None:
            return False
        with self._lock:
            self._cancel_requested = True
        try:
            if os.name == "posix":
                proc.send_signal(signal.SIGINT)
            else:  # pragma: no cover - non-POSIX fallback
                proc.terminate()
            return True
        except (ProcessLookupError, OSError):
            with self._lock:
                self._cancel_requested = False
            return False

    @staticmethod
    def _terminate(proc: subprocess.Popen[str]) -> None:
        try:
            if proc.poll() is not None:
                return
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception:
            pass

    # -- command line -----------------------------------------------------

    def _build_argv(self, prompt: str) -> list[str]:
        argv = list(self.client.command)
        if self.client.data_dir is not None:
            argv += ["--data-dir", str(self.client.data_dir)]
        if self.client.mock:
            argv += ["--mock"]
        argv += ["exec"]
        if self.session_id:
            argv += ["--session", str(self.session_id)]
        if self.workspace is not None:
            argv += ["--cwd", str(self.workspace)]
        if self.model:
            argv += ["--model", str(self.model)]
        if self.effort:
            argv += ["--effort", str(self.effort)]
        if self.timeout is not None:
            argv += ["--timeout", str(self.timeout)]
        if self.max_steps is not None:
            argv += ["--max-steps", str(self.max_steps)]
        if self.mode:
            argv += ["--mode", str(self.mode)]
        argv += ["--json", "--", prompt]
        return argv

    # -- event state ------------------------------------------------------

    def _absorb(self, event: dict[str, Any]) -> None:
        session_id = event.get("sessionId")
        if isinstance(session_id, str) and session_id:
            self.session_id = session_id
        turn_id = event.get("turnId")
        if isinstance(turn_id, str) and turn_id and event.get("type") in {
            "turn.started", "turn.completed",
        }:
            self.turn_id = turn_id
        if event.get("type") == "turn.started":
            data = event.get("data")
            if isinstance(data, dict):
                workspace = data.get("workspace")
                if isinstance(workspace, str) and workspace:
                    self.workspace = workspace
                    self._known_workspace = workspace

    def _make_result(
        self,
        events: list[dict[str, Any]],
        exit_code: int,
        terminal: dict[str, Any] | None,
        stderr: str,
    ) -> RunResult:
        session_id = self.session_id
        turn_id = self.turn_id
        for event in events:
            sid = event.get("sessionId")
            if isinstance(sid, str) and sid:
                session_id = sid
            tid = event.get("turnId")
            if isinstance(tid, str) and tid and event.get("type") in {
                "turn.started", "turn.completed",
            }:
                turn_id = tid
        status = "error"
        synthetic_error: dict[str, Any] | None = None
        if isinstance(terminal, dict):
            data = terminal.get("data")
            if isinstance(data, dict) and isinstance(data.get("status"), str):
                status = str(data["status"])
        elif exit_code == EXIT_CANCELLED:
            status = "cancelled"
            synthetic_error = {
                "code": "cancelled",
                "message": "run cancelled",
                "retryable": True,
            }
        result = RunResult(
            events=list(events),
            exit_code=int(exit_code),
            session_id=session_id,
            turn_id=turn_id,
            status=status,
            terminal=terminal,
            stderr=stderr,
            _synthetic_error=synthetic_error,
        )
        return result

    # -- streaming / running ---------------------------------------------

    def stream(self, prompt: str) -> Iterator[dict[str, Any]]:
        """Yield known public events from one exec process.

        Unknown event types and malformed lines are ignored.  The iterator
        stops after the terminal ``exec.completed`` event, so any (protocol
        violating) events after it are ignored as well.
        """

        if not isinstance(prompt, str):
            prompt = str(prompt)
        argv = self._build_argv(prompt)
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                raise RuntimeError("thread already has a running exec process")
            self._cancel_requested = False
            errfile = tempfile.TemporaryFile(
                mode="w+", encoding="utf-8", errors="replace"
            )
            try:
                proc = subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=errfile,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=self.client._env(),
                )
            except OSError as exc:
                errfile.close()
                raise ExecError(
                    f"failed to start exec process: {exc}",
                    exit_code=127,
                    status="error",
                    error={
                        "code": "spawn_failed",
                        "message": str(exc),
                        "retryable": False,
                    },
                ) from exc
            self._proc = proc
            self._stderr_file = errfile

        events: list[dict[str, Any]] = []
        terminal: dict[str, Any] | None = None
        saw_terminal = False
        exit_code = 1
        stderr_text = ""
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("schemaVersion") != SCHEMA_VERSION:
                    continue
                event_type = event.get("type")
                if not isinstance(event_type, str) or event_type not in KNOWN_EVENT_TYPES:
                    continue
                self._absorb(event)
                events.append(event)
                yield event
                if event_type == "exec.completed":
                    terminal = event
                    saw_terminal = True
                    break
        finally:
            if proc.poll() is None:
                if saw_terminal:
                    # Keep stdout open while the child finishes so a
                    # misbehaving writer after the terminal cannot hit
                    # BrokenPipe and change the exit code.  Anything printed
                    # after exec.completed is ignored (already stopped
                    # yielding).
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self._terminate(proc)
                else:
                    # Consumer stopped early or stdout closed before terminal.
                    self._terminate(proc)
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            try:
                exit_code = int(proc.wait())
            except Exception:
                exit_code = 1
            with self._lock:
                cancel_requested = self._cancel_requested
            if cancel_requested and not saw_terminal and exit_code != 0:
                # Windows ``Popen.terminate()`` is TerminateProcess: the CLI
                # gets no chance to emit exec.completed/exit 130.  Preserve the
                # documented cancel contract for callers on every platform.
                exit_code = EXIT_CANCELLED
            try:
                errfile.seek(0)
                stderr_text = errfile.read()
            except Exception:
                stderr_text = ""
            try:
                errfile.close()
            except Exception:
                pass
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    self._stderr_file = None
            self.last_exit_code = exit_code
            result = self._make_result(events, exit_code, terminal, stderr_text)
            self.last_result = result

    def run(self, prompt: str, *, check: bool = True) -> RunResult:
        """Run one prompt to completion.

        With ``check=True`` (default), a non-success result raises
        :class:`ExecError` (or a subclass).  ``check=False`` returns the
        parsed :class:`RunResult` for any status, including
        ``needs_approval`` / ``needs_input``.
        """

        events = list(self.stream(prompt))
        result = self.last_result
        if result is None:
            result = self._make_result(events, self.last_exit_code or 1, None, "")
        if check:
            _raise_for_result(result)
        return result

    def resume(self, *, cwd: str | None = None, **overrides: Any) -> "Thread":
        """Return a new Thread for this thread's session id."""

        if not self.session_id:
            raise ValueError("thread has no session id to resume")
        kwargs: dict[str, Any] = {
            "model": self.model,
            "effort": self.effort,
            "timeout": self.timeout,
            "max_steps": self.max_steps,
            "mode": self.mode,
        }
        kwargs.update(overrides)
        return self.client.resume(
            self.session_id,
            cwd=cwd if cwd is not None else self.workspace,
            **kwargs,
        )


class Client:
    """Factory for exec-backed :class:`Thread` objects."""

    def __init__(
        self,
        executable: Any = None,
        *,
        command: Sequence[str] | str | None = None,
        data_dir: str | os.PathLike[str] | None = None,
        mock: bool = False,
        env: Mapping[str, str] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        model: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_steps: int | None = None,
        mode: str | None = None,
    ) -> None:
        self.command = _resolve_command(executable, command)
        self.data_dir = str(data_dir) if data_dir is not None else None
        self.mock = bool(mock)
        self.env = dict(env) if env is not None else None
        self.workspace = str(cwd) if cwd is not None else None
        self.model = model
        self.effort = effort
        self.timeout = timeout
        self.max_steps = max_steps
        self.mode = mode
        self._threads: "weakref.WeakSet[Thread]" = weakref.WeakSet()

    def _env(self) -> dict[str, str] | None:
        if self.env is None:
            return None
        merged = dict(os.environ)
        merged.update({str(key): str(value) for key, value in self.env.items()})
        return merged

    def _thread_kwargs(
        self,
        *,
        cwd: str | os.PathLike[str] | None,
        model: str | None,
        effort: str | None,
        timeout: float | None,
        max_steps: int | None,
        mode: str | None,
    ) -> dict[str, Any]:
        return {
            "workspace": str(cwd) if cwd is not None else self.workspace,
            "model": model if model is not None else self.model,
            "effort": effort if effort is not None else self.effort,
            "timeout": timeout if timeout is not None else self.timeout,
            "max_steps": max_steps if max_steps is not None else self.max_steps,
            "mode": mode if mode is not None else self.mode,
        }

    def thread(
        self,
        *,
        cwd: str | os.PathLike[str] | None = None,
        session_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_steps: int | None = None,
        mode: str | None = None,
    ) -> Thread:
        kwargs = self._thread_kwargs(
            cwd=cwd, model=model, effort=effort, timeout=timeout,
            max_steps=max_steps, mode=mode,
        )
        return Thread(self, session_id=session_id, **kwargs)

    new_thread = thread

    def resume(
        self,
        session_id: str,
        *,
        cwd: str | os.PathLike[str] | None = None,
        model: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_steps: int | None = None,
        mode: str | None = None,
    ) -> Thread:
        """Reattach to an existing session.

        The session is bound to the workspace recorded by exec.  Passing a
        different ``cwd`` yields a non-retryable :class:`WorkspaceMismatchError`
        (from the exec terminal error, exit code 2).  Omitting ``cwd`` lets
        exec use the session's stored workspace.
        """

        if not session_id:
            raise ValueError("session_id is required")
        kwargs = self._thread_kwargs(
            cwd=None, model=model, effort=effort, timeout=timeout,
            max_steps=max_steps, mode=mode,
        )
        # For resume, an omitted cwd must stay unspecified so the CLI checks
        # the session's stored workspace rather than the client default.
        kwargs["workspace"] = str(cwd) if cwd is not None else None
        return Thread(self, session_id=str(session_id), **kwargs)

    def run(
        self,
        prompt: str,
        *,
        check: bool = True,
        cwd: str | os.PathLike[str] | None = None,
        session_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_steps: int | None = None,
        mode: str | None = None,
    ) -> RunResult:
        thread = self.thread(
            cwd=cwd, session_id=session_id, model=model, effort=effort,
            timeout=timeout, max_steps=max_steps, mode=mode,
        )
        return thread.run(prompt, check=check)

    def stream(
        self,
        prompt: str,
        *,
        cwd: str | os.PathLike[str] | None = None,
        session_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        timeout: float | None = None,
        max_steps: int | None = None,
        mode: str | None = None,
    ) -> Iterator[dict[str, Any]]:
        thread = self.thread(
            cwd=cwd, session_id=session_id, model=model, effort=effort,
            timeout=timeout, max_steps=max_steps, mode=mode,
        )
        return thread.stream(prompt)

    def cancel(self, thread: Thread | None = None) -> bool:
        """Cancel one thread, or every currently running thread of this client."""

        if thread is not None:
            return thread.cancel()
        cancelled = False
        for item in list(self._threads):
            if item.cancel():
                cancelled = True
        return cancelled


__all__ = [
    "EXIT_CANCELLED",
    "EXIT_CONFIG",
    "EXIT_LIMIT",
    "EXIT_NEEDS",
    "EXIT_OK",
    "EXIT_RUN_FAILED",
    "EXIT_TIMEOUT",
    "KNOWN_EVENT_TYPES",
    "SCHEMA_VERSION",
    "Client",
    "ExecError",
    "NeedsApprovalError",
    "NeedsInputError",
    "RunResult",
    "Thread",
    "WorkspaceMismatchError",
]
