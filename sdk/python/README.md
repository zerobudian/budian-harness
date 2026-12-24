# budian-harness Python SDK

Thin wrapper around the public `budian-harness exec` JSONL contract. It only
reads stdout events (`schemaVersion == 1`) and the process exit code; it never
opens the Runtime's SQLite database or starts an HTTP server.

```python
from budian_harness_sdk import Client

client = Client()  # uses $BUDIAN_HARNESS_BIN or `budian-harness` on PATH
thread = client.thread(cwd="/path/to/workspace")

result = thread.run("修复这个失败测试")
print(result.status, result.assistant_text)

# Same session and workspace on the next turn.
thread.run("再跑一遍")

# Reattach later. The session is bound to its original workspace.
resumed = client.resume(result.session_id)
for event in resumed.stream("继续"):
    print(event["type"])
```

From a source checkout, point the client at the CLI module:

```python
import sys
from budian_harness_sdk import Client

client = Client(
    command=[sys.executable, "-m", "budian_harness.main"],
    env={"PYTHONPATH": "/path/to/budian-harness/backend"},
)
```

`--mock` / `data_dir` are sent before the `exec` subcommand; all other options
are sent after it. The prompt is passed as a positional argument after `--`,
so embedded newlines are safe and stdin is not used by the SDK.

## API

- `Client(executable=None, *, command=None, data_dir=None, mock=False, env=None,
  cwd=None, model=None, effort=None, timeout=None, max_steps=None, mode=None)`
- `Client.thread(cwd=None, session_id=None, ...)` / `Client.new_thread(...)`
- `Client.resume(session_id, cwd=None, ...)` — omit `cwd` to use the session's
  stored workspace
- `Client.run(prompt, check=True, ...)` / `Client.stream(prompt, ...)`
- `Client.cancel(thread=None)` — cancel one thread or all running threads
- `Thread.run(prompt, check=True) -> RunResult`
- `Thread.stream(prompt)` — yields public events; stops after `exec.completed`
- `Thread.cancel()` — asks the running exec process to cancel: sends SIGINT on
  POSIX; on Windows it terminates the process. When a requested cancel ends
  the process without a terminal event, the SDK reports `status="cancelled"`,
  `exit_code=130` and error code `cancelled` consistently on every platform.
- `Thread.resume(cwd=None, ...)` — new Thread for the same session
- `RunResult`: `events`, `exit_code`, `session_id`, `turn_id`, `status`,
  `terminal`, `stderr`, `ok`, `error`, `retryable`, `assistant_text`
- `ExecError` (subclasses `WorkspaceMismatchError`, `NeedsApprovalError`,
  `NeedsInputError`): `exit_code`, `status`, `error`, `events`, `result`,
  `code`, `retryable`

`check=True` raises on any non-success result. `check=False` returns the
`RunResult` (useful for `needs_input` / `needs_approval` / timeouts). Unknown
event types, malformed stdout lines, wrong `schemaVersion`, and events after
`exec.completed` are ignored.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | success |
| 2 | configuration, argument, or workspace-binding error |
| 3 | `needs_approval` / `needs_input` |
| 4 | run failure |
| 5 | timeout |
| 6 | limit exceeded (`max_tool_steps` / `tool_loop` / `output_limit`) |
| 130 | cancelled (SIGINT; synthesized by the SDK on Windows) |

## Approval and questions

`exec` is non-interactive. When a tool needs approval or the agent asks the
user a question it cancels/ends the turn and reports `needs_approval` /
`needs_input` with exit code 3; it does not wait for a human or expose a
second bidirectional protocol. Interactive approval and questions remain an
ACP (and HTTP UI) feature. `ask_user` is non-blocking in the Runtime, but exec
still reports `needs_input` if the run records a question.
