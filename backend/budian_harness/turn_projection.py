"""Project persisted runtime events into the public turn/item event model.

``TurnProjection`` is intentionally pure (no database, runtime or I/O): feed it
persisted event dictionaries (``{"type", "session_id", "seq", "data", ...}``)
in sequence order and it returns public JSON-serialisable events.  The CLI
(``exec``) and, later, ACP can therefore share exactly the same projection.

Public event envelope (``schemaVersion == 1``)::

    {
      "schemaVersion": 1,
      "sequence": 1,              # strictly monotonic for one writer
      "type": "turn.started",
      "sessionId": "ses_...",
      "turnId": "turn_...",
      "createdAt": "2026-...Z",
      "data": {...}
    }

Event types:

* ``turn.started`` / ``turn.completed``
* ``item.created`` / ``item.updated`` / ``item.completed`` with
  ``data.itemType`` in ``assistant_message`` / ``tool_call``.

Invariant: every ``tool.call`` produces exactly one terminal ``item.completed``
for its ``tool_call`` item.  If the run fails or is cancelled (or the turn is
finished) before a ``tool.result`` is recorded, a synthetic terminal item is
emitted with ``synthetic=True``.  Duplicate or malformed events are ignored.

Multiple internal runs (hidden continuation/injection runs) can share one
turn; the caller decides when the public turn is over by calling
``finish()``.  ``emit_terminal()`` writes the final event (for exec this is
``exec.completed``) and seals the projection so no later event can be emitted.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

SCHEMA_VERSION = 1

RUN_TERMINAL_EVENTS = frozenset({
    "run.completed",
    "run.failed",
    "run.cancelled",
    "run.interrupted",
})

_SUCCESS_STATUSES = frozenset({"success", "completed", "complete", "succeeded"})
_CANCELLED_STATUSES = frozenset({
    "cancelled", "canceled", "timeout", "needs_approval", "needs_input",
})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _parse_tool_arguments(raw: Any) -> Any:
    """Return parsed JSON arguments when possible, otherwise the raw value."""

    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return raw


class TurnProjection:
    """One public turn built from persisted runtime events."""

    def __init__(
        self,
        session_id: str,
        turn_id: str,
        *,
        sequence_start: int = 0,
        schema_version: int = SCHEMA_VERSION,
    ) -> None:
        self.session_id = str(session_id)
        self.turn_id = str(turn_id)
        self.schema_version = int(schema_version)
        self._sequence = max(0, int(sequence_start))
        self.events: list[dict[str, Any]] = []
        self._started = False
        self._finished = False
        self._sealed = False

        # Runs observed in this turn (started order) and their terminal outcome.
        self.runs: list[str] = []
        self.run_outcomes: dict[str, dict[str, Any]] = {}

        # Tool calls: open state, creation order, and already-terminal ids.
        self._open_tools: dict[str, dict[str, Any]] = {}
        self._tool_order: list[str] = []
        self._closed_tools: set[str] = set()

        # Assistant messages, whether streamed via deltas or persisted whole.
        self._assistant: dict[str, dict[str, Any]] = {}
        # One retained live snapshot per streamed assistant item.  Consumers
        # still receive every emitted ``item.updated`` from ``consume()``;
        # the retained projection replaces the previous snapshot in place so
        # memory/serialization stay linear instead of O(chunks^2).
        self._assistant_slots: dict[str, int] = {}
        # Events produced by the in-flight ``consume()`` call.  Streaming
        # snapshots replace retained entries in place, so ``self.events`` no
        # longer grows by one per delta and cannot be used as the output slice.
        self._output: list[dict[str, Any]] | None = None

    # -- introspection ----------------------------------------------------

    @property
    def sequence(self) -> int:
        return self._sequence

    @property
    def sealed(self) -> bool:
        return self._sealed

    @property
    def started(self) -> bool:
        return self._started

    @property
    def finished(self) -> bool:
        return self._finished

    @property
    def open_tool_ids(self) -> list[str]:
        return list(self._open_tools)

    # -- public mutation --------------------------------------------------

    def start(self, **data: Any) -> list[dict[str, Any]]:
        """Emit ``turn.started`` once.  Extra keyword arguments join payload."""

        if self._sealed or self._started:
            return []
        self._started = True
        payload = {"status": "in_progress"}
        payload.update({key: value for key, value in data.items() if value is not None})
        return self._emit("turn.started", payload)

    def consume(self, event: Any) -> list[dict[str, Any]]:
        """Consume one persisted runtime event and return new public events."""

        if self._sealed or self._finished or not isinstance(event, dict):
            return []
        event_session = event.get("session_id")
        if (
            isinstance(event_session, str)
            and event_session
            and self.session_id
            and event_session != self.session_id
        ):
            return []
        event_type = event.get("type")
        if not isinstance(event_type, str) or not event_type:
            return []
        data = event.get("data")
        if not isinstance(data, dict):
            # Malformed persisted events are ignored rather than projected as
            # empty assistant/tool items.
            return []

        output: list[dict[str, Any]] = []
        self._output = output
        try:
            if event_type == "assistant.delta":
                self._on_assistant_delta(data, event, reasoning=False)
            elif event_type == "assistant.reasoning.delta":
                self._on_assistant_delta(data, event, reasoning=True)
            elif event_type == "assistant.message":
                self._on_assistant_message(data, event)
            elif event_type == "tool.call":
                self._on_tool_call(data)
            elif event_type == "tool.result":
                self._on_tool_result(data)
            elif event_type == "run.started":
                self._on_run_started(data)
            elif event_type == "run.completed":
                self._on_run_terminal("completed", data)
            elif event_type == "run.failed":
                self._on_run_terminal("failed", data)
            elif event_type == "run.cancelled":
                self._on_run_terminal("cancelled", data)
            elif event_type == "run.interrupted":
                self._on_run_terminal("interrupted", data)
            # Unknown runtime events are deliberately ignored.
            return output
        finally:
            self._output = None

    def consume_many(self, events: Any) -> list[dict[str, Any]]:
        """Consume an iterable of persisted events in order."""

        output: list[dict[str, Any]] = []
        for event in events:
            output.extend(self.consume(event))
        return output

    def emit(self, event_type: str, data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Emit an arbitrary public event unless the projection is sealed."""

        if self._sealed or not isinstance(event_type, str) or not event_type:
            return []
        return self._emit(event_type, dict(data or {}))

    def finish(
        self,
        status: str = "completed",
        *,
        error: Any = None,
        limit_exceeded: Any = None,
        reason: str | None = None,
        exit_code: int | None = None,
        **extra: Any,
    ) -> list[dict[str, Any]]:
        """Close the public turn exactly once.

        Pending tool calls receive synthetic terminal items first, then
        ``turn.completed`` is emitted.  The projection is not sealed yet so the
        caller can still append its own terminal event (``exec.completed``).
        """

        if self._sealed or self._finished:
            return []
        if not self._started:
            self.start()
        before = len(self.events)
        normalized = str(status or "completed")
        if normalized.casefold() in _SUCCESS_STATUSES:
            synthetic_status = "failed"
            synthetic_reason = reason or "missing_tool_result"
        elif normalized.casefold() in _CANCELLED_STATUSES:
            synthetic_status = "cancelled"
            synthetic_reason = reason or normalized
        else:
            synthetic_status = "failed"
            synthetic_reason = reason or normalized
        for call_id in list(self._open_tools):
            self._close_tool_synthetic(
                call_id,
                status=synthetic_status,
                reason=synthetic_reason,
            )
        payload: dict[str, Any] = {"status": normalized}
        if reason:
            payload["reason"] = reason
        if error is not None:
            payload["error"] = error
        if limit_exceeded is not None:
            payload["limit_exceeded"] = limit_exceeded
        if exit_code is not None:
            payload["exit_code"] = exit_code
        if self.runs:
            payload["run_ids"] = list(self.runs)
        payload.update({key: value for key, value in extra.items() if value is not None})
        self._finished = True
        self._emit("turn.completed", payload)
        return self.events[before:]

    def emit_terminal(
        self,
        event_type: str = "exec.completed",
        data: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Emit the final event and seal the projection."""

        if self._sealed or not isinstance(event_type, str) or not event_type:
            return []
        emitted = self._emit(event_type, dict(data or {}))
        self._sealed = True
        self._finished = True
        return emitted

    # -- envelope ---------------------------------------------------------

    def _emit(self, event_type: str, data: dict[str, Any]) -> list[dict[str, Any]]:
        if self._sealed:
            return []
        event = self._next_event(event_type, data)
        self.events.append(event)
        if self._output is not None:
            self._output.append(event)
        return [event]

    def _emit_assistant_snapshot(
        self, event_type: str, data: dict[str, Any], message_id: str,
    ) -> list[dict[str, Any]]:
        """Emit a live assistant update without retaining every cumulative copy."""

        if self._sealed:
            return []
        event = self._next_event(event_type, data)
        slot = self._assistant_slots.get(message_id)
        if event_type == "item.completed":
            self.events.append(event)
            if slot is not None:
                self._assistant_slots.pop(message_id, None)
        elif event_type == "item.created":
            self.events.append(event)
            self._assistant_slots.pop(message_id, None)
        elif slot is not None:
            self.events[slot] = event
        else:
            self.events.append(event)
            self._assistant_slots[message_id] = len(self.events) - 1
        if self._output is not None:
            self._output.append(event)
        return [event]

    def _next_event(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        self._sequence += 1
        return {
            "schemaVersion": self.schema_version,
            "sequence": self._sequence,
            "type": event_type,
            "sessionId": self.session_id,
            "turnId": self.turn_id,
            "createdAt": utc_now(),
            "data": data,
        }

    # -- runtime event handlers ------------------------------------------

    def _on_run_started(self, data: dict[str, Any]) -> None:
        run_id = str(data.get("run_id") or "")
        if run_id and run_id not in self.runs:
            self.runs.append(run_id)

    def _on_run_terminal(self, kind: str, data: dict[str, Any]) -> None:
        run_id = str(data.get("run_id") or "")
        if run_id and run_id not in self.runs:
            self.runs.append(run_id)
        limit = data.get("limit_exceeded")
        outcome: dict[str, Any] = {
            "run_id": run_id,
            "event": f"run.{kind}",
            "status": kind,
        }
        if isinstance(limit, dict):
            outcome["limit_exceeded"] = limit
        if kind == "completed":
            outcome["finish_reason"] = data.get("finish_reason")
            outcome["stop_reason"] = data.get("stop_reason")
        elif kind == "failed":
            outcome["error"] = str(data.get("error") or "")
            outcome["retryable"] = bool(data.get("retryable"))
            if data.get("error_code") is not None:
                outcome["error_code"] = str(data.get("error_code"))
        elif kind == "interrupted":
            outcome["reason"] = str(data.get("reason") or "interrupted")
        if run_id:
            self.run_outcomes.setdefault(run_id, outcome)

        if kind == "completed":
            if isinstance(limit, dict) and limit.get("kind"):
                synthetic_status = "failed"
                synthetic_reason = f"run_{limit.get('kind')}"
            else:
                synthetic_status = "failed"
                synthetic_reason = "missing_tool_result"
        elif kind == "failed":
            synthetic_status = "failed"
            synthetic_reason = "run_failed"
        elif kind == "cancelled":
            synthetic_status = "cancelled"
            synthetic_reason = "run_cancelled"
        else:  # interrupted
            synthetic_status = "cancelled"
            synthetic_reason = "run_interrupted"

        for call_id in list(self._open_tools):
            state = self._open_tools.get(call_id)
            if state is None:
                continue
            if run_id and state.get("run_id") and state.get("run_id") != run_id:
                continue
            self._close_tool_synthetic(
                call_id,
                status=synthetic_status,
                reason=synthetic_reason,
            )

    # -- assistant items --------------------------------------------------

    def _assistant_id(self, data: dict[str, Any], event: dict[str, Any]) -> str:
        message_id = data.get("message_id")
        if isinstance(message_id, str) and message_id:
            return message_id
        run_id = str(data.get("run_id") or "run")
        seq = event.get("seq")
        if isinstance(seq, int):
            return f"assistant:{run_id}:{seq}"
        step = data.get("step")
        return f"assistant:{run_id}:{step if step is not None else 0}"

    def _assistant_state(self, message_id: str, data: dict[str, Any]) -> dict[str, Any]:
        state = self._assistant.get(message_id)
        if state is None:
            state = {
                "created": False,
                "completed": False,
                "text": "",
                "reasoning": "",
                "run_id": str(data.get("run_id") or ""),
            }
            self._assistant[message_id] = state
        elif not state.get("run_id") and data.get("run_id"):
            state["run_id"] = str(data.get("run_id") or "")
        return state

    def _assistant_fields(
        self,
        message_id: str,
        state: dict[str, Any],
        data: dict[str, Any],
    ) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "itemId": message_id,
            "itemType": "assistant_message",
            "runId": str(data.get("run_id") or state.get("run_id") or ""),
            "text": state.get("text") or "",
        }
        if state.get("reasoning"):
            fields["reasoning"] = state["reasoning"]
        for source, target in (
            ("model", "model"),
            ("effort", "effort"),
            ("step", "step"),
            ("finish_reason", "finishReason"),
            ("thinking_ms", "thinkingMs"),
            ("usage", "usage"),
        ):
            if data.get(source) is not None:
                fields[target] = data[source]
        if data.get("interrupted"):
            fields["interrupted"] = True
        return fields

    def _on_assistant_delta(
        self,
        data: dict[str, Any],
        event: dict[str, Any],
        *,
        reasoning: bool,
    ) -> None:
        text = data.get("text")
        if not isinstance(text, str) or not text:
            return
        message_id = self._assistant_id(data, event)
        state = self._assistant_state(message_id, data)
        if state.get("completed"):
            return
        key = "reasoning" if reasoning else "text"
        state[key] = str(state.get(key) or "") + text
        fields = self._assistant_fields(message_id, state, data)
        fields["status"] = "in_progress"
        self._emit_assistant_snapshot(
            "item.updated" if state.get("created") else "item.created",
            fields,
            message_id,
        )
        state["created"] = True

    def _on_assistant_message(
        self,
        data: dict[str, Any],
        event: dict[str, Any],
    ) -> None:
        message_id = self._assistant_id(data, event)
        state = self._assistant_state(message_id, data)
        if state.get("completed"):
            return
        text = data.get("text")
        if isinstance(text, str):
            state["text"] = text
        reasoning = data.get("reasoning")
        if isinstance(reasoning, str) and reasoning:
            state["reasoning"] = reasoning
        fields = self._assistant_fields(message_id, state, data)
        fields["status"] = "in_progress"
        if not state.get("created"):
            self._emit_assistant_snapshot("item.created", fields, message_id)
            state["created"] = True
        else:
            self._emit_assistant_snapshot("item.updated", fields, message_id)
        terminal = dict(fields)
        terminal["status"] = "cancelled" if data.get("interrupted") else "completed"
        self._emit_assistant_snapshot("item.completed", terminal, message_id)
        state["completed"] = True

    # -- tool items -------------------------------------------------------

    def _on_tool_call(self, data: dict[str, Any]) -> None:
        call_id = str(data.get("tool_call_id") or data.get("call_id") or "")
        if not call_id or call_id in self._open_tools or call_id in self._closed_tools:
            return
        state = {
            "run_id": str(data.get("run_id") or ""),
            "name": str(data.get("name") or ""),
            "step": data.get("step"),
            "arguments": _parse_tool_arguments(data.get("arguments")),
            "sensitive": bool(data.get("sensitive")),
        }
        self._open_tools[call_id] = state
        self._tool_order.append(call_id)
        payload = self._tool_fields(call_id, state)
        payload.update({
            "status": "in_progress",
            "arguments": state["arguments"],
            "sensitive": state["sensitive"],
        })
        self._emit("item.created", payload)

    def _on_tool_result(self, data: dict[str, Any]) -> None:
        call_id = str(data.get("tool_call_id") or data.get("call_id") or "")
        if not call_id or call_id in self._closed_tools:
            return
        if (
            data.get("synthetic")
            and str(data.get("reason") or "") == "cancelled"
            and call_id in self._open_tools
        ):
            # Runtime closes aborted tool calls with a synthetic cancelled
            # result just before run.cancelled.  Project it exactly like an
            # open call at the terminal run event: one synthetic cancelled
            # item.completed (and never a second one on run.cancelled).
            self._close_tool_synthetic(
                call_id, status="cancelled", reason="run_cancelled",
            )
            return
        state = self._open_tools.pop(call_id, None)
        orphan = state is None
        if state is None:
            state = {
                "run_id": str(data.get("run_id") or ""),
                "name": str(data.get("name") or ""),
                "step": data.get("step"),
                "arguments": None,
                "sensitive": False,
            }
            self._tool_order.append(call_id)
            created = self._tool_fields(call_id, state)
            created.update({
                "status": "in_progress",
                "arguments": None,
                "sensitive": False,
                "orphan": True,
            })
            self._emit("item.created", created)
        self._closed_tools.add(call_id)
        status = "failed" if data.get("is_error") else "completed"
        payload = self._tool_fields(call_id, state, data)
        payload.update({
            "status": status,
            "result": _stringify(data.get("content")),
            "isError": bool(data.get("is_error")),
        })
        for source, target in (
            ("duration_ms", "durationMs"),
            ("trace_id", "traceId"),
            ("images", "images"),
            ("externalized", "externalized"),
            ("background", "background"),
        ):
            if data.get(source) is not None:
                payload[target] = data[source]
        if orphan:
            payload["orphan"] = True
        payload["synthetic"] = False
        self._emit("item.completed", payload)

    def _tool_fields(
        self,
        call_id: str,
        state: dict[str, Any],
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        extra = data or {}
        fields: dict[str, Any] = {
            "itemId": call_id,
            "itemType": "tool_call",
            "runId": str(extra.get("run_id") or state.get("run_id") or ""),
            "name": str(extra.get("name") or state.get("name") or ""),
        }
        step = extra.get("step") if extra.get("step") is not None else state.get("step")
        if step is not None:
            fields["step"] = step
        return fields

    def _close_tool_synthetic(
        self,
        call_id: str,
        *,
        status: str,
        reason: str,
    ) -> None:
        if call_id in self._closed_tools:
            return
        state = self._open_tools.pop(call_id, None)
        if state is None:
            return
        self._closed_tools.add(call_id)
        payload = self._tool_fields(call_id, state)
        payload.update({
            "status": status,
            "result": f"Synthetic terminal result: {reason}",
            "isError": status == "failed",
            "synthetic": True,
            "syntheticReason": reason,
        })
        self._emit("item.completed", payload)


__all__ = [
    "RUN_TERMINAL_EVENTS",
    "SCHEMA_VERSION",
    "TurnProjection",
    "utc_now",
]
