"""Agent Client Protocol (ACP) stdio server for the local budian runtime.

Speaks newline-delimited JSON-RPC 2.0 on stdin/stdout and reuses the same
EventStore/Runtime as the HTTP UI.  Logs never go to stdout.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import mimetypes
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from . import __version__ as VERSION
from .config import Settings
from .ids import new_id
from .media import DEFAULT_MAX_IMAGE_BYTES, MediaError
from .model_capabilities import available_efforts
from .runtime import ActiveRunError, BudgetedEventQueue, Runtime
from .store import EventStore
from .turn_projection import TurnProjection

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = 1
MAX_TOOL_RESULT_CHARS = 20_000
MAX_STREAMED_ENTRIES = 128
MAX_STREAMED_MESSAGE_CHARS = 32_000
MAX_STREAMED_TOTAL_CHARS = 256_000
MAX_TURN_META_EVENTS = 200
MAX_TURN_META_BYTES = 200_000
MAX_TURN_META_STRING_CHARS = 8_000

_MAX_TOKEN_FINISH_REASONS = frozenset({
    "length", "max_tokens", "max_output_tokens",
})

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
SESSION_BUSY = -31900
RESOURCE_NOT_FOUND = -32002

_IMAGE_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _declared_efforts(efforts: Any) -> list[str]:
    # 统一由后端模型能力模块派生行为档（Ultra / Persistent）。
    return available_efforts(efforts)


def _clip_meta_value(value: Any) -> Any:
    if isinstance(value, str):
        if len(value) > MAX_TURN_META_STRING_CHARS:
            return (
                value[:MAX_TURN_META_STRING_CHARS]
                + f"…（已截断，共 {len(value)} 字符）"
            )
        return value
    if isinstance(value, dict):
        return {str(key): _clip_meta_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clip_meta_value(item) for item in value]
    return value


def _bounded_turn_events(
    events: Any,
) -> tuple[list[dict[str, Any]], dict[str, int], int]:
    """Return a bounded, clipped tail of projected events plus omitted counts."""

    source = list(events or [])
    total = len(source)
    omitted: dict[str, int] = {}
    if not source:
        return [], omitted, 0
    if total > MAX_TURN_META_EVENTS:
        head = source[: total - MAX_TURN_META_EVENTS]
        source = source[total - MAX_TURN_META_EVENTS:]
        for event in head:
            event_type = str(event.get("type") or "") if isinstance(event, dict) else ""
            omitted[event_type] = omitted.get(event_type, 0) + 1
    clipped = [_clip_meta_value(event) for event in source]
    sizes = [
        len(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
        for event in clipped
    ]
    total_bytes = sum(sizes) + 2
    while len(clipped) > 1 and total_bytes > MAX_TURN_META_BYTES:
        dropped = clipped.pop(0)
        dropped_size = sizes.pop(0)
        total_bytes -= dropped_size + 1
        event_type = str(dropped.get("type") or "") if isinstance(dropped, dict) else ""
        omitted[event_type] = omitted.get(event_type, 0) + 1
    if clipped:
        last_size = len(
            json.dumps(clipped[-1], ensure_ascii=False, separators=(",", ":"))
        )
        if last_size > MAX_TURN_META_BYTES:
            last = clipped[-1] if isinstance(clipped[-1], dict) else {}
            event_type = str(last.get("type") or "")
            clipped[-1] = {
                "schemaVersion": last.get("schemaVersion", 1),
                "sequence": last.get("sequence"),
                "type": event_type,
                "data": {"truncated": True},
            }
    return clipped, omitted, total


class AcpError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def build_runtime(
    settings: Settings, *, provider: Any = None
) -> tuple[Runtime, EventStore, Any, list[dict[str, Any]]]:
    from .app import active_presets, effective_context, make_provider
    from .providers import MockProvider
    from .providers.router import ProviderRouter, preferred_model_routes
    from .search import SearchClient
    from .settings_store import (
        SettingsError,
        SettingsStore,
        default_secret_store,
        default_settings,
    )
    from .skills import SkillManager

    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    settings_store = SettingsStore(
        settings.data_dir / "settings.json",
        default_secret_store(settings.data_dir),
    )
    try:
        if not settings_store.load():
            settings_store.save(default_settings())
        else:
            settings_store.migrate_presets()
    except SettingsError as exc:
        settings_store.fallback_to_empty(f"加载设置失败（{exc}），已用默认配置启动。")

    router = ProviderRouter(
        settings_store,
        settings_store.secrets,
        user_agent=settings.user_agent,
        timeout=settings.request_timeout,
    )
    effective_provider = settings.provider
    if (
        provider is None
        and not settings.mock_only
        and effective_provider == "mock"
        and any(
            configured.enabled
            and configured.api_key_ref
            and settings_store.secrets.get(configured.api_key_ref)
            for configured in settings_store.list_providers()
        )
    ):
        effective_provider = "router"
    router_mode = provider is None and effective_provider == "router"
    if router_mode:
        configured_presets: list[dict[str, Any]] = []
        for _configured_provider, model in preferred_model_routes(
            settings_store.list_providers(), settings_store.secrets
        ):
            configured_presets.append({
                "id": model.id,
                "name": model.name,
                "context": effective_context(model.context, model.economy_context),
                "efforts": list(model.efforts or []),
                "default_effort": model.default_effort,
                "input_modalities": ["text"] + (["image"] if model.image else []),
            })
        presets = configured_presets or active_presets(settings)
    else:
        presets = active_presets(settings)
    base_provider = provider or (
        MockProvider() if router_mode else make_provider(settings)
    )
    skill_manager = SkillManager(settings.data_dir)
    search_api_key = settings.deepseek_api_key
    search_base_url = settings.deepseek_base_url
    if not search_api_key:
        for configured in settings_store.list_providers():
            if not configured.enabled or not configured.api_key_ref:
                continue
            if urlsplit(configured.base_url).hostname != "api.deepseek.com":
                continue
            stored_key = settings_store.secrets.get(configured.api_key_ref)
            if stored_key:
                search_api_key = stored_key
                search_base_url = configured.base_url
                break
    search_client = SearchClient(
        api_key=search_api_key,
        base_url=search_base_url,
        user_agent=settings.user_agent,
    )
    if settings.provider == "deepseek":
        server_tool_models = {
            model["id"] for model in presets if model.get("native_search")
        }
    elif effective_provider == "router":
        server_tool_models = {
            model.id
            for configured_provider, model in preferred_model_routes(
                settings_store.list_providers(), settings_store.secrets
            )
            if urlsplit(configured_provider.base_url).hostname == "api.deepseek.com"
            and model.native_search
        }
    else:
        server_tool_models = set()
    runtime = Runtime(
        store,
        base_provider,
        settings,
        default_model=settings.default_model or presets[0]["id"],
        model_contexts={
            model["id"]: effective_context(
                model["context"], model.get("economy_context")
            )
            for model in presets
            if model.get("context")
        },
        provider_router=router if router_mode else None,
        skill_manager=skill_manager,
        server_tool_models=server_tool_models,
        search_client=search_client,
    )
    models = [
        {
            "id": str(model.get("id")),
            "name": str(model.get("name") or model.get("id")),
            "efforts": _declared_efforts(model.get("efforts")),
            "default_effort": model.get("default_effort"),
            "input_modalities": [
                str(item) for item in (model.get("input_modalities") or [])
            ],
        }
        for model in presets
        if model.get("id")
    ]
    return runtime, store, router, models


def _reconcile_stale_runs(store: EventStore, runtime: Runtime) -> None:
    for stale in store.list_runs("running"):
        session_id = stale["session_id"]
        session = store.get_session(session_id)
        if session is None:
            continue
        terminal = store.terminal_run_event(session_id, stale["id"])
        if terminal is not None:
            data = terminal.get("data") or {}
            status = str(terminal.get("type") or "").split(".", 1)[-1]
            if status not in {"completed", "failed", "cancelled", "interrupted"}:
                status = "interrupted"
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
            error = data.get("error") if isinstance(data.get("error"), str) else None
            store.finish_run(stale["id"], status=status, usage=usage, error=error)
            if session.get("parent_session_id"):
                store.update_session(
                    session_id,
                    agent_status="completed" if status == "completed" else "failed",
                )
            continue
        runtime._append(session_id, "run.interrupted", {
            "run_id": stale["id"],
            "reason": "process_restart",
            "started_at": stale.get("started_at"),
        })
        store.finish_run(stale["id"], status="interrupted")
        if session.get("parent_session_id"):
            store.update_session(session_id, agent_status="failed")


def _tool_kind(name: str) -> str:
    if name in {"read_file", "read_image", "read_skill", "read_history"}:
        return "read"
    if name in {"write_file", "edit_file"}:
        return "edit"
    if name in {
        "search_history",
        "web_search",
        "list_dir",
        "glob",
        "grep",
        "repo_map",
        "list_agents",
    }:
        return "search"
    if name in {"shell", "shell_start", "shell_read", "shell_stop", "wait"}:
        return "execute"
    if name in {"web_fetch", "browser", "mcp_call"}:
        return "fetch"
    if name in {
        "update_plan",
        "set_goal",
        "edit_goal",
        "start_goal",
        "complete_goal",
        "block_goal",
        "pause_goal",
        "resume_goal",
        "delete_goal",
        "ask_user",
        "update_directives",
        "update_experience",
    }:
        return "think"
    return "other"


def _tool_title(name: str, arguments: dict[str, Any] | None) -> str:
    if not name:
        return "tool"
    arguments = arguments if isinstance(arguments, dict) else {}
    if name in {"read_file", "write_file", "edit_file", "read_image"}:
        path = arguments.get("path") or arguments.get("file_path")
        if isinstance(path, str) and path:
            return f"{name} · {path}"
    if name in {"shell", "shell_start"}:
        command = arguments.get("command") or arguments.get("cmd")
        if isinstance(command, str) and command:
            return f"{name} · {command[:120]}"
    if name == "web_fetch":
        url = arguments.get("url")
        if isinstance(url, str) and url:
            return f"web_fetch · {url[:120]}"
    if name in {"glob", "grep"}:
        pattern = arguments.get("pattern")
        if isinstance(pattern, str) and pattern:
            title = f"{name} · {pattern[:120]}"
            path = arguments.get("path")
            if isinstance(path, str) and path:
                title += f" · {path[:120]}"
            return title
    if name == "repo_map":
        path = arguments.get("path")
        if isinstance(path, str) and path:
            return f"repo_map · {path[:120]}"
    return name


def _parse_tool_arguments(raw: Any) -> tuple[dict[str, Any] | None, Any]:
    if isinstance(raw, dict):
        return raw, raw
    if not isinstance(raw, str):
        return None, raw
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None, raw
    if isinstance(parsed, dict):
        return parsed, parsed
    return None, raw


def _effort_label(effort: str) -> str:
    return {
        "none": "关闭",
        "low": "低",
        "medium": "中",
        "high": "高",
        "xhigh": "极高",
        "max": "最高",
        "ultra": "最强",
        "persistent": "persistent",
    }.get(effort, effort)


def _compact_result_text(result: dict[str, Any]) -> str:
    """Render the persisted ``/compact`` outcome as visible ACP text."""
    before = result.get("before_tokens")
    after = result.get("after_tokens")
    tokens = ""
    if (
        isinstance(before, (int, float))
        and not isinstance(before, bool)
        and isinstance(after, (int, float))
        and not isinstance(after, bool)
    ):
        tokens = f"（{int(before)} → {int(after)} tokens）"
    reason = result.get("reason")
    if result.get("triggered") is False or reason:
        if reason == "no_gain":
            return f"上下文压缩未执行：压缩后上下文不会更小{tokens}。"
        return f"上下文压缩未执行{tokens}。"
    return f"上下文已压缩{tokens}。"


def _terminal_tool_reason(event_type: str, data: dict[str, Any]) -> str:
    if event_type == "run.completed":
        limit = data.get("limit_exceeded")
        if isinstance(limit, dict) and limit.get("kind"):
            return f"run_{limit.get('kind')}"
        return "missing_tool_result"
    if event_type == "run.failed":
        return "run_failed"
    if event_type == "run.cancelled":
        return "run_cancelled"
    if event_type == "run.interrupted":
        return "run_interrupted"
    return "missing_tool_result"


def _terminal_tool_update(call_id: str, reason: str) -> dict[str, Any]:
    return {
        "sessionUpdate": "tool_call_update",
        "toolCallId": call_id,
        "status": "failed",
        "content": [{
            "type": "content",
            "content": {"type": "text", "text": f"Synthetic terminal result: {reason}"},
        }],
    }


def _stop_reason_from_finish_reason(value: Any) -> str:
    if (
        isinstance(value, str)
        and value.strip().lower() in _MAX_TOKEN_FINISH_REASONS
    ):
        return "max_tokens"
    return "end_turn"


class SessionBridge:
    """Bridges one budian session's EventBus stream to ACP session updates."""

    def __init__(self, server: "AcpServer", session_id: str) -> None:
        self.server = server
        self.session_id = session_id
        self.runtime = server.runtime
        self.store = server.store
        self._seq = self.store.last_event_seq(session_id)
        self.queue = self.runtime.bus.subscribe(session_id)
        self._pump_task = asyncio.create_task(self._pump(), name=f"acp-pump:{session_id}")
        self._ui_tasks: set[asyncio.Task[Any]] = set()
        self._ui_task_meta: dict[asyncio.Task[Any], tuple[str, str]] = {}
        self._tool_calls: dict[tuple[str, str], list[str]] = {}
        self._tool_meta: dict[str, dict[str, Any]] = {}
        self._last_ask_call: dict[str, str] = {}
        self._outcomes: dict[str, dict[str, Any]] = {}
        self._outcome_waiters: dict[str, list[asyncio.Future[dict[str, Any]]]] = {}
        self._streamed: dict[str, dict[str, str]] = {}
        self._last_finish_reason: str | None = None
        self._turn_lock = asyncio.Lock()
        self._turn: TurnProjection | None = None
        self._turn_after_seq = 0
        self._terminal_tool_ids: set[str] = set()

    async def _pump(self) -> None:
        try:
            while True:
                if self.queue.dropped_events > 0:
                    await self._resync_from_store()
                    continue
                event = await self.queue.get()
                if (
                    event is BudgetedEventQueue.OVERFLOW_WAKEUP
                    or self.queue.dropped_events > 0
                ):
                    await self._resync_from_store()
                    continue
                if not isinstance(event, dict):
                    continue
                try:
                    await self._handle_event(event)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - keep streaming on malformed events
                    logger.exception("ACP event mapping failed")
        except asyncio.CancelledError:
            pass

    async def _resync_from_store(self) -> None:
        """Replay persisted events after queue overflow instead of losing updates."""
        pending: list[dict[str, Any]] = []
        while True:
            try:
                item = self.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if isinstance(item, dict):
                pending.append(item)
        # Reset before reading so drops that happen while replaying are seen again.
        self.queue.dropped_events = 0
        cursor = self._seq
        while True:
            batch = self.store.list_events(
                self.session_id, after_seq=cursor, limit=2000,
            )
            if not batch:
                break
            for event in batch:
                seq = event.get("seq")
                if isinstance(seq, int):
                    cursor = max(cursor, seq)
                try:
                    await self._handle_event(event)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - keep resyncing remaining events
                    logger.exception("ACP overflow replay failed")
            if len(batch) < 2000:
                break
        for item in pending:
            seq = item.get("seq")
            if isinstance(seq, int):
                if seq <= self._seq:
                    continue
            else:
                anchor = item.get("anchor_seq")
                if isinstance(anchor, int) and anchor < self._seq:
                    continue
            try:
                await self._handle_event(item)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("ACP queued event replay failed")

    async def _send_update(self, update: dict[str, Any]) -> None:
        await self.server.send_notification("session/update", {
            "sessionId": self.session_id,
            "update": update,
        })

    def _record_outcome(self, run_id: str, outcome: dict[str, Any]) -> None:
        for key in [key for key in self._tool_calls if key[0] == run_id]:
            self._tool_calls.pop(key, None)
        self._last_ask_call.pop(run_id, None)
        for call_id in [
            call_id for call_id, meta in self._tool_meta.items()
            if meta.get("run_id") == run_id
        ]:
            self._tool_meta.pop(call_id, None)
        self._outcomes[run_id] = outcome
        while len(self._outcomes) > 128:
            oldest = next(iter(self._outcomes))
            if oldest not in {rid for rid in self._outcome_waiters}:
                self._outcomes.pop(oldest, None)
            else:
                break
        for waiter in self._outcome_waiters.pop(run_id, []):
            if not waiter.done():
                waiter.set_result(outcome)

    async def _wait_outcome(self, run_id: str) -> dict[str, Any]:
        outcome = self._outcomes.get(run_id)
        if outcome is not None:
            return outcome
        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._outcome_waiters.setdefault(run_id, []).append(waiter)
        return await waiter

    def _spawn_ui_task(
        self,
        coro: Awaitable[Any],
        name: str,
        *,
        run_id: str = "",
        kind: str = "",
    ) -> None:
        task = asyncio.create_task(coro, name=name)
        self._ui_tasks.add(task)
        self._ui_task_meta[task] = (run_id, kind)

        def _cleanup(done: asyncio.Task[Any]) -> None:
            self._ui_tasks.discard(done)
            self._ui_task_meta.pop(done, None)

        task.add_done_callback(_cleanup)

    def _cancel_run_ui_tasks(self, run_id: str, *, include_questions: bool) -> None:
        for task, (task_run, kind) in list(self._ui_task_meta.items()):
            if task_run != run_id or task.done():
                continue
            if kind == "question" and not include_questions:
                continue
            task.cancel()

    async def _emit_projection_events(self, projected: list[dict[str, Any]]) -> None:
        for item in projected:
            if item.get("type") != "item.completed":
                continue
            data = item.get("data")
            if not isinstance(data, dict):
                continue
            if data.get("itemType") != "tool_call" or not data.get("synthetic"):
                continue
            call_id = str(data.get("itemId") or "")
            if not call_id or call_id in self._terminal_tool_ids:
                continue
            self._terminal_tool_ids.add(call_id)
            text = str(data.get("result") or "")
            await self._send_update({
                "sessionUpdate": "tool_call_update",
                "toolCallId": call_id,
                "status": "failed",
                "content": [{
                    "type": "content",
                    "content": {"type": "text", "text": text},
                }],
            })

    def _turn_usage(self, projection: TurnProjection) -> dict[str, Any]:
        total: dict[str, Any] = {}
        for run_id in projection.runs:
            run = self.store.get_run(run_id) or {}
            usage = run.get("usage")
            if not isinstance(usage, dict):
                continue
            for key, value in usage.items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    total[key] = total.get(key, 0) + value
        if "total_tokens" not in total and (
            "prompt_tokens" in total or "completion_tokens" in total
        ):
            total["total_tokens"] = int(total.get("prompt_tokens", 0)) + int(
                total.get("completion_tokens", 0)
            )
        return total

    def _turn_meta(
        self,
        projection: TurnProjection,
        *,
        status: str,
        usage: dict[str, Any],
        error: str | None = None,
    ) -> dict[str, Any]:
        events, omitted, total = _bounded_turn_events(projection.events)
        meta: dict[str, Any] = {
            "schemaVersion": projection.schema_version,
            "turnId": projection.turn_id,
            "status": status,
            "sequence": projection.sequence,
            "runs": list(projection.runs),
            "usage": usage,
            "events": events,
        }
        if omitted:
            meta["eventsTotal"] = total
            meta["eventsOmitted"] = sum(omitted.values())
            meta["omittedEventTypes"] = omitted
        if error is not None:
            meta["error"] = error
        return meta

    def _streamed_total_chars(self) -> int:
        total = 0
        for entry in self._streamed.values():
            for field in ("text", "reasoning"):
                stored = entry.get(field)
                if isinstance(stored, str):
                    total += len(stored)
        return total

    def _append_streamed_delta(
        self, message_id: str, field: str, text: str,
    ) -> dict[str, Any]:
        entry = self._streamed.get(message_id)
        if entry is None:
            while len(self._streamed) >= MAX_STREAMED_ENTRIES:
                oldest = next(iter(self._streamed))
                self._streamed.pop(oldest, None)
            entry = {}
            self._streamed[message_id] = entry
        count_key = f"{field}_chars"
        entry[count_key] = int(entry.get(count_key) or 0) + len(text)
        stored = entry.get(field)
        stored = stored if isinstance(stored, str) else ""
        entry_chars = sum(
            len(value)
            for key, value in entry.items()
            if key in {"text", "reasoning"} and isinstance(value, str)
        )
        room = MAX_STREAMED_MESSAGE_CHARS - entry_chars
        if room > 0:
            entry[field] = stored + text[:room]
        while self._streamed_total_chars() > MAX_STREAMED_TOTAL_CHARS:
            victim = next(
                (mid for mid in self._streamed if mid != message_id),
                None,
            )
            if victim is None:
                break
            self._streamed.pop(victim, None)
        return entry

    @staticmethod
    def _streamed_remainder(
        entry: dict[str, Any], field: str, final_text: str,
    ) -> str:
        stored = entry.get(field)
        stored = stored if isinstance(stored, str) else ""
        total = entry.get(f"{field}_chars")
        if not isinstance(total, int) or isinstance(total, bool) or total < 0:
            total = len(stored)
        if total < len(stored):
            total = len(stored)
        if not final_text.startswith(stored) or len(final_text) < total:
            return ""
        return final_text[total:]

    async def _handle_event(self, event: dict[str, Any]) -> None:
        event_type = event.get("type")
        data = event.get("data")
        if not isinstance(event_type, str) or not isinstance(data, dict):
            return
        seq = event.get("seq")
        if isinstance(seq, int):
            if seq <= self._seq:
                return
            self._seq = seq
        else:
            anchor = event.get("anchor_seq")
            if isinstance(anchor, int) and anchor < self._seq:
                return
        turn = self._turn
        if turn is not None and not turn.sealed:
            if not isinstance(seq, int) or seq > self._turn_after_seq:
                await self._emit_projection_events(turn.consume(event))

        if event_type == "user.message":
            text = data.get("text")
            if not isinstance(text, str) or not text:
                return
            if data.get("command_result"):
                await self._send_update({
                    "sessionUpdate": "agent_message_chunk",
                    "messageId": str(data.get("message_id") or "") or None,
                    "content": {"type": "text", "text": text},
                })
            return

        if event_type == "assistant.delta":
            text = data.get("text")
            if isinstance(text, str) and text:
                message_id = str(data.get("message_id") or "")
                self._append_streamed_delta(message_id, "text", text)
                await self._send_update({
                    "sessionUpdate": "agent_message_chunk",
                    "messageId": message_id or None,
                    "content": {"type": "text", "text": text},
                })
            return

        if event_type == "assistant.reasoning.delta":
            text = data.get("text")
            if isinstance(text, str) and text:
                message_id = str(data.get("message_id") or "")
                self._append_streamed_delta(message_id, "reasoning", text)
                await self._send_update({
                    "sessionUpdate": "agent_thought_chunk",
                    "messageId": f"{message_id}:thinking" if message_id else None,
                    "content": {"type": "text", "text": text},
                })
            return

        if event_type == "assistant.message":
            message_id = str(data.get("message_id") or "")
            seen = self._streamed.get(message_id) or {}
            text = data.get("text")
            if isinstance(text, str) and text:
                remainder = self._streamed_remainder(seen, "text", text)
                if remainder:
                    await self._send_update({
                        "sessionUpdate": "agent_message_chunk",
                        "messageId": message_id or None,
                        "content": {"type": "text", "text": remainder},
                    })
            reasoning = data.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                remainder = self._streamed_remainder(seen, "reasoning", reasoning)
                if remainder:
                    await self._send_update({
                        "sessionUpdate": "agent_thought_chunk",
                        "messageId": f"{message_id}:thinking" if message_id else None,
                        "content": {"type": "text", "text": remainder},
                    })
            finish_reason = data.get("finish_reason")
            if isinstance(finish_reason, str):
                self._last_finish_reason = finish_reason
            self._streamed.pop(message_id, None)
            return

        if event_type == "tool.call":
            call_id = str(data.get("tool_call_id") or "")
            run_id = str(data.get("run_id") or "")
            name = str(data.get("name") or "")
            if not call_id:
                return
            parsed, raw_input = _parse_tool_arguments(data.get("arguments"))
            title = _tool_title(name, parsed)
            kind = _tool_kind(name)
            self._tool_meta[call_id] = {
                "title": title,
                "kind": kind,
                "rawInput": raw_input,
                "name": name,
                "run_id": run_id,
            }
            if data.get("sensitive"):
                self._tool_calls.setdefault((run_id, name), []).append(call_id)
            if name == "ask_user":
                self._last_ask_call[run_id] = call_id
            await self._send_update({
                "sessionUpdate": "tool_call",
                "toolCallId": call_id,
                "title": title,
                "kind": kind,
                "status": "pending",
                "rawInput": raw_input,
            })
            return

        if event_type == "tool.result":
            call_id = str(data.get("tool_call_id") or "")
            if not call_id:
                return
            if call_id in self._terminal_tool_ids:
                return
            self._terminal_tool_ids.add(call_id)
            content = data.get("content")
            if isinstance(content, str):
                text = content
            else:
                try:
                    text = json.dumps(content, ensure_ascii=False)
                except (TypeError, ValueError):
                    text = str(content)
            if len(text) > MAX_TOOL_RESULT_CHARS:
                text = text[:MAX_TOOL_RESULT_CHARS] + "\n…（输出已截断）"
            await self._send_update({
                "sessionUpdate": "tool_call_update",
                "toolCallId": call_id,
                "status": "failed" if data.get("is_error") else "completed",
                "content": [{
                    "type": "content",
                    "content": {"type": "text", "text": text},
                }],
            })
            return

        if event_type == "approval.requested":
            approval_id = str(data.get("approval_id") or "")
            if not approval_id:
                return
            run_id = str(data.get("run_id") or "")
            tool = str(data.get("tool") or "")
            queue = self._tool_calls.get((run_id, tool))
            call_id = queue.pop(0) if queue else f"approval:{approval_id}"
            # Only explicitly rememberable approvals may offer allow_always;
            # missing/legacy metadata fails closed to one-shot approval.
            rememberable = data.get("rememberable") is True
            rememberable_reason = data.get("rememberable_reason")
            if not isinstance(rememberable_reason, str):
                rememberable_reason = None
            self._spawn_ui_task(
                self._ask_permission(
                    approval_id, run_id, tool, call_id, data.get("options"),
                    rememberable=rememberable,
                    rememberable_reason=rememberable_reason,
                ),
                name=f"acp-approval:{approval_id}",
                run_id=run_id,
                kind="approval",
            )
            return

        if event_type == "question.asked":
            question_id = str(data.get("question_id") or "")
            run_id = str(data.get("run_id") or "")
            questions = data.get("questions")
            if not question_id or not isinstance(questions, list) or not questions:
                return
            self._spawn_ui_task(
                self._ask_question(question_id, run_id, questions),
                name=f"acp-question:{question_id}",
                run_id=run_id,
                kind="question",
            )
            return

        if event_type == "plan.updated":
            items = data.get("items")
            if not isinstance(items, list):
                return
            entries = []
            for raw in items:
                if not isinstance(raw, dict):
                    continue
                status = str(raw.get("status") or "pending")
                if status not in {"pending", "in_progress", "completed"}:
                    status = "pending"
                entries.append({
                    "content": str(raw.get("text") or ""),
                    "priority": "medium",
                    "status": status,
                })
            await self._send_update({
                "sessionUpdate": "plan",
                "entries": entries,
            })
            return

        if event_type == "context.updated":
            used = data.get("used_tokens")
            size = data.get("context_limit")
            if isinstance(used, int) and isinstance(size, int) and size > 0:
                await self._send_update({
                    "sessionUpdate": "usage_update",
                    "used": max(0, used),
                    "size": size,
                })
            return

        if event_type == "run.completed":
            run_id = str(data.get("run_id") or "")
            payload_reason = data.get("finish_reason")
            finish_reason = (
                payload_reason
                if isinstance(payload_reason, str)
                else self._last_finish_reason
            )
            stop_reason = _stop_reason_from_finish_reason(finish_reason)
            self._last_finish_reason = None
            self._streamed.clear()
            if run_id:
                self._cancel_run_ui_tasks(run_id, include_questions=False)
                outcome = {"stopReason": stop_reason}
                if isinstance(data.get("limit_exceeded"), dict):
                    outcome["limit_exceeded"] = data["limit_exceeded"]
                self._record_outcome(run_id, outcome)
            if data.get("command") == "compact" and isinstance(data.get("result"), dict):
                result_text = _compact_result_text(data["result"])
                if result_text:
                    await self._send_update({
                        "sessionUpdate": "agent_message_chunk",
                        "messageId": f"compact:{run_id}" if run_id else None,
                        "content": {"type": "text", "text": result_text},
                    })
            return

        if event_type == "run.failed":
            run_id = str(data.get("run_id") or "")
            self._last_finish_reason = None
            self._streamed.clear()
            if run_id:
                self._cancel_run_ui_tasks(run_id, include_questions=True)
            if run_id:
                outcome = {
                    "error": str(data.get("error") or "run failed"),
                    "run_id": run_id,
                }
                if data.get("error_code") is not None:
                    outcome["error_code"] = str(data["error_code"])
                if isinstance(data.get("limit_exceeded"), dict):
                    outcome["limit_exceeded"] = data["limit_exceeded"]
                self._record_outcome(run_id, outcome)
            return

        if event_type == "run.cancelled":
            run_id = str(data.get("run_id") or "")
            self._last_finish_reason = None
            self._streamed.clear()
            if run_id:
                self._cancel_run_ui_tasks(run_id, include_questions=True)
            if run_id:
                self._record_outcome(run_id, {"stopReason": "cancelled"})
            return

        if event_type == "run.interrupted":
            run_id = str(data.get("run_id") or "")
            self._last_finish_reason = None
            self._streamed.clear()
            if run_id:
                self._cancel_run_ui_tasks(run_id, include_questions=True)
                self._record_outcome(run_id, {"stopReason": "cancelled"})
            return

    async def _ask_permission(
        self,
        approval_id: str,
        run_id: str,
        tool: str,
        call_id: str,
        raw_options: Any = None,
        *,
        rememberable: bool = False,
        rememberable_reason: str | None = None,
    ) -> None:
        decision = "deny"
        try:
            meta = self._tool_meta.get(call_id, {})
            options = raw_options if isinstance(raw_options, list) else [
                "allow", "allow_always", "deny",
            ]
            acp_options: list[dict[str, Any]] = []
            for option in options:
                if option == "allow":
                    acp_options.append({
                        "optionId": "allow",
                        "name": "允许本次",
                        "kind": "allow_once",
                    })
                elif option == "allow_always":
                    if not rememberable:
                        continue
                    acp_options.append({
                        "optionId": "allow_always",
                        "name": "始终允许",
                        "kind": "allow_always",
                    })
                elif option == "deny":
                    acp_options.append({
                        "optionId": "deny",
                        "name": "拒绝",
                        "kind": "reject_once",
                    })
            if not acp_options:
                acp_options = [{
                    "optionId": "deny", "name": "拒绝", "kind": "reject_once",
                }]
            tool_call: dict[str, Any] = {
                "toolCallId": call_id,
                "title": meta.get("title") or _tool_title(tool, None),
                "kind": meta.get("kind") or _tool_kind(tool),
                "status": "pending",
            }
            if "rawInput" in meta:
                tool_call["rawInput"] = meta["rawInput"]
            timeout = self._bounded_timeout(
                getattr(self.runtime.permissions, "timeout", None)
            )
            result = await self.server.request_client(
                "session/request_permission",
                {
                    "sessionId": self.session_id,
                    "toolCall": tool_call,
                    "options": acp_options,
                },
                timeout=timeout,
            )
            outcome = result.get("outcome") if isinstance(result, dict) else None
            if isinstance(outcome, dict) and outcome.get("outcome") == "selected":
                option_id = outcome.get("optionId")
                if option_id in {"allow", "allow_always", "deny"}:
                    decision = option_id
                    if option_id == "allow_always" and not rememberable:
                        reason = rememberable_reason or "本次调用不能保存为规则"
                        # Permissions.resolve still records remember_error and
                        # refuses to persist; tell the client why it was not
                        # remembered so the UI does not claim otherwise.
                        try:
                            if callable(
                                getattr(self.server, "send_notification", None)
                            ):
                                await self._send_update({
                                    "sessionUpdate": "agent_message_chunk",
                                    "content": {
                                        "type": "text",
                                        "text": f"未能记住本次规则：{reason}",
                                    },
                                })
                        except Exception:  # noqa: BLE001 - feedback must not deny
                            logger.warning(
                                "failed to report remember_error for ACP approval %s",
                                approval_id,
                                exc_info=True,
                            )
        except asyncio.CancelledError:
            self.runtime.permissions.resolve(approval_id, "deny")
            raise
        except asyncio.TimeoutError:
            logger.warning("ACP permission request timed out: %s", approval_id)
        except Exception:  # noqa: BLE001 - permission failures deny safely
            logger.exception("ACP permission flow failed")
        finally:
            if not asyncio.current_task().cancelling():
                self.runtime.permissions.resolve(approval_id, decision)

    @staticmethod
    def _bounded_timeout(value: Any) -> float:
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value > 0
        ):
            return float(value)
        return 600.0

    def _cancel_question(self, question_id: str, run_id: str, reason: str) -> bool:
        """Remove one pending question so it can never stay unanswerable."""
        manager = self.runtime.questions
        meta = getattr(manager, "_meta", None)
        payload = meta.pop(question_id, None) if isinstance(meta, dict) else None
        pending = getattr(manager, "_pending", None)
        future = pending.pop(question_id, None) if isinstance(pending, dict) else None
        run_pending = getattr(manager, "_run_pending", None)
        if isinstance(run_pending, dict):
            ids = run_pending.get(run_id)
            if isinstance(ids, set) and question_id in ids:
                ids.discard(question_id)
                if not ids:
                    run_pending.pop(run_id, None)
        if payload is None:
            return False
        if future is not None:
            if future.done():
                return True
            # Give ``ask()`` its neutral cancelled sentinel so it returns a
            # timeout result without emitting a second timeout event.
            from .questions import _CANCELLED as QUESTION_CANCELLED

            future.set_result(QUESTION_CANCELLED)
        try:
            manager._emit(
                str(payload.get("session_id") or self.session_id),
                "question.timeout",
                {**payload, "reason": reason},
            )
        except Exception:  # noqa: BLE001 - cleanup must not kill the pump
            logger.exception("failed to emit ACP question cancellation")
        return True

    async def _decline_question(
        self,
        question_id: str,
        run_id: str,
        prompt_text: str,
        reason: str,
    ) -> None:
        text = prompt_text or "需要你回答问题。"
        text += f"\n\n（当前 ACP 客户端无法回答该问题：{reason}；已取消此提问。）"
        await self._send_update({
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": text},
        })
        self._cancel_question(question_id, run_id, "cancelled")

    async def _ask_question(
        self,
        question_id: str,
        run_id: str,
        questions: list[Any],
    ) -> None:
        try:
            normalized = [q for q in questions if isinstance(q, dict)]
            if not normalized:
                self._cancel_question(question_id, run_id, "cancelled")
                return
            lines = []
            for index, question in enumerate(normalized, start=1):
                text = str(question.get("question") or "").strip()
                lines.append(f"{index}. {text}")
                for option_index, option in enumerate(question.get("options") or [], start=1):
                    if not isinstance(option, dict):
                        continue
                    label = str(option.get("label") or "").strip()
                    description = str(option.get("description") or "").strip()
                    suffix = f" — {description}" if description else ""
                    lines.append(f"   {option_index}. {label}{suffix}")
            prompt_text = "需要你回答问题：\n" + "\n".join(lines)

            prepared: list[tuple[str, str, list[dict[str, str]], dict[str, str]]] = []
            for index, question in enumerate(normalized, start=1):
                options = question.get("options")
                if not isinstance(options, list):
                    options = []
                acp_options: list[dict[str, str]] = []
                labels: dict[str, str] = {}
                for option_index, option in enumerate(options, start=1):
                    if not isinstance(option, dict):
                        continue
                    label = str(option.get("label") or "").strip()
                    if not label:
                        continue
                    option_id = f"q{option_index}"
                    labels[option_id] = label
                    acp_options.append({
                        "optionId": option_id,
                        "name": label,
                        "kind": "allow_once",
                    })
                if not acp_options:
                    await self._decline_question(
                        question_id,
                        run_id,
                        prompt_text,
                        "该问题没有可供选择的预设选项，自由输入无法通过 ACP 权限请求传递",
                    )
                    return
                prepared.append((
                    str(question.get("id") or f"q{index}"),
                    str(question.get("question") or "提问"),
                    acp_options,
                    labels,
                ))

            call_id = self._last_ask_call.get(run_id) or f"question:{question_id}"
            timeout = self._bounded_timeout(
                getattr(self.runtime.questions, "timeout", None)
            )
            answers: list[dict[str, Any]] = []
            for question_key, title, acp_options, labels in prepared:
                tool_call = {
                    "toolCallId": call_id,
                    "title": title,
                    "kind": "other",
                    "status": "pending",
                    "rawInput": {"questions": normalized},
                }
                result = await self.server.request_client(
                    "session/request_permission",
                    {
                        "sessionId": self.session_id,
                        "toolCall": tool_call,
                        "options": acp_options,
                    },
                    timeout=timeout,
                )
                outcome = result.get("outcome") if isinstance(result, dict) else None
                if not (isinstance(outcome, dict) and outcome.get("outcome") == "selected"):
                    self._cancel_question(question_id, run_id, "cancelled")
                    return
                label = labels.get(str(outcome.get("optionId") or ""))
                if label is None:
                    self._cancel_question(question_id, run_id, "cancelled")
                    return
                answers.append({"question_id": question_key, "choice": label})

            normalized = self.runtime.questions.answer_normalized(question_id, answers)
            if normalized is None:
                self._cancel_question(question_id, run_id, "cancelled")
                return
            await self.runtime.on_question_answered(
                self.session_id, question_id, normalized,
            )
        except asyncio.CancelledError:
            self._cancel_question(question_id, run_id, "cancelled")
            raise
        except asyncio.TimeoutError:
            logger.warning("ACP question request timed out: %s", question_id)
            self._cancel_question(question_id, run_id, "timeout")
        except Exception:  # noqa: BLE001 - question UI failures must not kill the pump
            logger.exception("ACP question flow failed")
            self._cancel_question(question_id, run_id, "cancelled")

    async def prompt(self, blocks: Any) -> dict[str, Any]:
        if self._turn_lock.locked():
            raise AcpError(SESSION_BUSY, "session is busy")
        async with self._turn_lock:
            text, images = self.server.build_prompt_content(blocks)
            try:
                if not text.strip() and not images:
                    raise AcpError(INVALID_PARAMS, "prompt is empty")
                self._turn_after_seq = self.store.last_event_seq(self.session_id)
                turn = TurnProjection(self.session_id, new_id("turn"))
                turn.start()
                self._turn = turn
                self._terminal_tool_ids = set()
                try:
                    started = await self.runtime.start_run(
                        self.session_id,
                        text=text if text.strip() else "请查看以下图片。",
                        images=images or None,
                    )
                except ActiveRunError as exc:
                    self._turn = None
                    raise AcpError(
                        SESSION_BUSY, f"session has an active run: {exc.run_id}"
                    ) from None
                except KeyError:
                    self._turn = None
                    raise AcpError(RESOURCE_NOT_FOUND, "session not found") from None
                except (ValueError, MediaError) as exc:
                    self._turn = None
                    raise AcpError(INVALID_PARAMS, str(exc)) from None
                except Exception:
                    self._turn = None
                    raise
            except BaseException:
                # 运行未成功启动：本次 prompt 刚写入 uploads 的图片不能留成孤儿。
                # 只清理本次 build_prompt_content 返回的新文件，已有上传不受影响。
                self.server.discard_uploaded_images(images)
                raise
            run_id = started["run"]["id"]
            outcome: dict[str, Any] = {}
            while True:
                await self._await_run_task(run_id)
                outcome = await self._wait_outcome(run_id)
                if outcome.get("error") is not None:
                    break
                if outcome.get("stopReason") == "cancelled":
                    break
                active = self.store.active_run(self.session_id)
                if active is not None and active["id"] != run_id:
                    run_id = active["id"]
                    continue
                break
            usage = self._turn_usage(self._turn)
            if outcome.get("error") is not None:
                error = str(outcome["error"])
                error_code = outcome.get("error_code")
                limit_exceeded = outcome.get("limit_exceeded")
                projected = self._turn.finish(
                    status="failed",
                    error=error,
                    limit_exceeded=limit_exceeded if isinstance(limit_exceeded, dict) else None,
                )
                await self._emit_projection_events(projected)
                meta = self._turn_meta(
                    self._turn, status="failed", usage=usage, error=error
                )
                self._turn = None
                data: dict[str, Any] = {
                    "run_id": run_id,
                    "usage": usage,
                    "_meta": {"budian/turn": meta},
                }
                details: list[str] = []
                if error_code is not None:
                    data["error_code"] = str(error_code)
                    details.append(f"error_code={error_code}")
                if isinstance(limit_exceeded, dict):
                    data["limit_exceeded"] = limit_exceeded
                    kind = limit_exceeded.get("kind")
                    if kind is not None:
                        details.append(f"limit_exceeded={kind}")
                message = f"{error} ({', '.join(details)})" if details else error
                raise AcpError(
                    INTERNAL_ERROR,
                    message,
                    data,
                )
            stop_reason = outcome.get("stopReason") or "end_turn"
            status = "cancelled" if stop_reason == "cancelled" else "completed"
            projected = self._turn.finish(
                status=status,
                limit_exceeded=outcome.get("limit_exceeded"),
            )
            await self._emit_projection_events(projected)
            meta = self._turn_meta(self._turn, status=status, usage=usage)
            self._turn = None
            return {
                "stopReason": stop_reason,
                "usage": usage,
                "_meta": {"budian/turn": meta},
            }

    async def _await_run_task(self, run_id: str) -> None:
        task = self.runtime._tasks.get(run_id)
        if task is None:
            return
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
        except Exception:  # noqa: BLE001 - outcome comes from run.* events
            pass

    async def cancel(self) -> None:
        # 先取消 run，让它以 run.cancelled 终态落库；若先取消审批 UI 任务，
        # _ask_permission 会把取消当成 deny 解析，run 可能抢在 runtime.cancel
        # 之前正常完成，stopReason 就会错误地变成 end_turn。
        active = self.store.active_run(self.session_id)
        if active is not None:
            await self.runtime.cancel(active["id"])
        for task in list(self._ui_tasks):
            task.cancel()
        if self._ui_tasks:
            await asyncio.gather(*self._ui_tasks, return_exceptions=True)

    async def close(self) -> None:
        for waiters in self._outcome_waiters.values():
            for waiter in waiters:
                if not waiter.done():
                    waiter.set_result({"stopReason": "cancelled"})
        self._outcome_waiters.clear()
        if not self._pump_task.done():
            self._pump_task.cancel()
        for task in list(self._ui_tasks):
            task.cancel()
        await asyncio.gather(
            self._pump_task, *self._ui_tasks, return_exceptions=True,
        )
        self.runtime.bus.unsubscribe(self.session_id, self.queue)


class AcpServer:
    def __init__(
        self,
        settings: Settings,
        *,
        provider: Any = None,
        read_line: Callable[[], Awaitable[str | None]] | None = None,
        write_line: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = settings
        self._provider = provider
        self._read_line = read_line or _stdio_read_line
        self._write_line = write_line or _stdio_write_line
        self.runtime: Runtime
        self.store: EventStore
        self.router: Any = None
        self.models: list[dict[str, Any]] = []
        self._scheduler: Any = None
        self._write_lock = asyncio.Lock()
        self._bridges: dict[str, SessionBridge] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._client_requests: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_client_request_id = 1
        self._initialized = False

    async def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        async with self._write_lock:
            self._write_line(line + "\n")

    async def send_notification(self, method: str, params: dict[str, Any]) -> None:
        await self.send({"jsonrpc": "2.0", "method": method, "params": params})

    async def request_client(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if timeout is None:
            timeout = self._client_timeout(
                getattr(self.settings, "approval_timeout", None)
            )
        timeout = self._client_timeout(timeout)
        request_id = self._next_client_request_id
        self._next_client_request_id += 1
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._client_requests[request_id] = future
        try:
            await self.send({
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params,
            })
            try:
                message = await asyncio.wait_for(future, timeout=timeout)
            except asyncio.TimeoutError:
                raise asyncio.TimeoutError(
                    f"client request timed out: {method}"
                ) from None
            result = message.get("result")
            return result if isinstance(result, dict) else {}
        finally:
            self._client_requests.pop(request_id, None)

    @staticmethod
    def _client_timeout(value: Any) -> float:
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value > 0
        ):
            return float(value)
        return 600.0

    def _handle_client_response(self, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        if not isinstance(request_id, int):
            return
        future = self._client_requests.pop(request_id, None)
        if future is not None and not future.done():
            future.set_result(message)

    async def run(self) -> None:
        self.runtime, self.store, self.router, self.models = build_runtime(
            self.settings, provider=self._provider,
        )
        _reconcile_stale_runs(self.store, self.runtime)
        from .schedules import ScheduleRunner

        self._scheduler = ScheduleRunner(self.store, self.runtime)
        self.runtime.scheduler = self._scheduler
        self._scheduler.start()
        try:
            while True:
                line = await self._read_line()
                if line is None or line == "":
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    message = json.loads(line)
                except (TypeError, ValueError):
                    await self.send({
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": PARSE_ERROR, "message": "Parse error"},
                    })
                    continue
                if not isinstance(message, dict):
                    await self.send({
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": INVALID_REQUEST, "message": "Invalid Request"},
                    })
                    continue
                self._dispatch(message)
        finally:
            await self._shutdown()

    def _dispatch(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        if isinstance(method, str):
            if "id" in message:
                task = asyncio.create_task(
                    self._handle_request(message),
                    name=f"acp-request:{method}",
                )
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
            else:
                self._handle_notification(message)
        else:
            self._handle_client_response(message)

    async def _handle_request(self, message: dict[str, Any]) -> None:
        request_id = message.get("id")
        method = str(message.get("method") or "")
        params = message.get("params")
        if params is None:
            params = {}
        try:
            if not isinstance(params, dict):
                raise AcpError(INVALID_PARAMS, "params must be an object")
            result = await self._call_method(method, params)
            await self.send({"jsonrpc": "2.0", "id": request_id, "result": result})
            if method in {"session/new", "session/load", "session/resume"}:
                session_id = None
                if isinstance(result, dict):
                    session_id = result.get("sessionId")
                if not isinstance(session_id, str):
                    session_id = params.get("sessionId")
                if isinstance(session_id, str) and session_id in self._bridges:
                    await self._announce_commands(session_id)
        except AcpError as exc:
            error: dict[str, Any] = {"code": exc.code, "message": exc.message}
            if exc.data is not None:
                error["data"] = exc.data
            await self.send({"jsonrpc": "2.0", "id": request_id, "error": error})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - JSON-RPC must always answer
            logger.exception("ACP request failed: %s", method)
            await self.send({
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": INTERNAL_ERROR, "message": str(exc)[:2000]},
            })

    async def _call_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            self._initialized = True
            return {
                "protocolVersion": PROTOCOL_VERSION,
                "agentCapabilities": {
                    "loadSession": True,
                    "promptCapabilities": {
                        "image": True,
                        "audio": False,
                        "embeddedContext": True,
                    },
                    "mcpCapabilities": {"http": False, "sse": False},
                    "sessionCapabilities": {
                        "options": {},
                        "resume": {},
                        "close": {},
                        "list": {},
                        "delete": {},
                        "title": {},
                    },
                },
                "agentInfo": {
                    "name": "budian-harness",
                    "title": "Budian Harness",
                    "version": VERSION,
                },
                "authMethods": [],
            }
        if not self._initialized:
            raise AcpError(INVALID_REQUEST, "initialize must be called first")
        if method == "authenticate":
            return {}
        if method == "session/new":
            return self._new_session(params)
        if method == "session/load":
            return await self._load_session(params, replay=True)
        if method == "session/resume":
            return await self._load_session(params, replay=False)
        if method == "session/options":
            return self._session_options(params)
        if method == "session/set_config_option":
            return self._set_config_option(params)
        if method == "session/set_mode":
            return await self._set_mode(params)
        if method == "session/close":
            return await self._close_session(params)
        if method == "session/delete":
            return await self._delete_session(params)
        if method == "session/list":
            return self._list_sessions(params)
        if method == "session/set_title":
            return await self._set_title(params)
        if method == "session/prompt":
            session_id = params.get("sessionId")
            if not isinstance(session_id, str) or not session_id:
                raise AcpError(INVALID_PARAMS, "sessionId is required")
            bridge = self._bridges.get(session_id)
            if bridge is None:
                raise AcpError(
                    RESOURCE_NOT_FOUND,
                    "session not found",
                    {"sessionId": session_id},
                )
            return await bridge.prompt(params.get("prompt"))
        raise AcpError(METHOD_NOT_FOUND, f"method not found: {method}")

    def _new_session(self, params: dict[str, Any]) -> dict[str, Any]:
        cwd = params.get("cwd")
        if not isinstance(cwd, str) or not cwd.strip():
            raise AcpError(INVALID_PARAMS, "cwd is required")
        if not Path(cwd).is_absolute():
            raise AcpError(INVALID_PARAMS, "cwd must be an absolute path")
        workspace = Path(cwd)
        if not workspace.is_dir():
            raise AcpError(INVALID_PARAMS, f"cwd is not a directory: {cwd}")
        mcp_servers = params.get("mcpServers")
        if isinstance(mcp_servers, list) and mcp_servers:
            logger.warning(
                "ACP client supplied %d MCP server(s); this server uses its own configured MCP",
                len(mcp_servers),
            )
        session = self.store.create_session(
            title=workspace.name or "ACP",
            workspace=str(workspace),
        )
        session_id = session["id"]
        for entry in params.get("configOptions") or []:
            if isinstance(entry, dict):
                self._apply_config_value(
                    session_id,
                    str(entry.get("configId") or ""),
                    entry.get("value"),
                    strict=False,
                )
        self._bridges[session_id] = SessionBridge(self, session_id)
        return {
            "sessionId": session_id,
            "configOptions": self._session_config_options(session_id),
            "modes": self._mode_state(session_id),
        }

    async def _load_session(
        self, params: dict[str, Any], *, replay: bool,
    ) -> dict[str, Any]:
        session_id = params.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError(INVALID_PARAMS, "sessionId is required")
        session = self.store.get_session(session_id)
        if session is None:
            raise AcpError(
                RESOURCE_NOT_FOUND,
                "session not found",
                {"sessionId": session_id},
            )
        cwd = params.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            raise AcpError(INVALID_PARAMS, "cwd must be an absolute path")
        if not Path(cwd).is_dir():
            raise AcpError(INVALID_PARAMS, f"cwd is not a directory: {cwd}")
        mcp_servers = params.get("mcpServers")
        if isinstance(mcp_servers, list) and mcp_servers:
            logger.warning(
                "ACP client supplied %d MCP server(s); this server uses its own configured MCP",
                len(mcp_servers),
            )
        config_entries = params.get("configOptions")
        seen_ids: set[str] = set()
        if isinstance(config_entries, list):
            for entry in config_entries:
                if not isinstance(entry, dict):
                    continue
                config_id = entry.get("configId")
                if not isinstance(config_id, str):
                    continue
                if config_id in seen_ids:
                    raise AcpError(INVALID_PARAMS, f"duplicate configId: {config_id}")
                seen_ids.add(config_id)
                self._apply_config_value(
                    session_id, config_id, entry.get("value"), strict=False,
                )
        if session_id not in self._bridges:
            self._bridges[session_id] = SessionBridge(self, session_id)
            if replay:
                await self._replay_history(session_id)
        return {
            "configOptions": self._session_config_options(session_id),
            "modes": self._mode_state(session_id),
        }

    async def _replay_history(self, session_id: str) -> None:
        open_tools: dict[str, str] = {}
        closed_tools: set[str] = set()

        async def send_update(update: dict[str, Any]) -> None:
            await self.send_notification("session/update", {
                "sessionId": session_id,
                "update": update,
            })

        async def close_open_tools(event_type: str, data: dict[str, Any]) -> None:
            run_id = str(data.get("run_id") or "")
            reason = _terminal_tool_reason(event_type, data)
            for call_id, call_run in list(open_tools.items()):
                if run_id and call_run and call_run != run_id:
                    continue
                open_tools.pop(call_id, None)
                closed_tools.add(call_id)
                await send_update(_terminal_tool_update(call_id, reason))

        for event in self.store.all_events(session_id):
            event_type = event.get("type")
            data = event.get("data")
            if not isinstance(data, dict):
                continue
            if event_type == "user.message":
                if data.get("injection"):
                    continue
                text = data.get("text")
                if not isinstance(text, str) or not text:
                    continue
                message_id = str(data.get("message_id") or "") or None
                if data.get("command_result"):
                    await send_update({
                        "sessionUpdate": "agent_message_chunk",
                        "messageId": message_id,
                        "content": {"type": "text", "text": text},
                    })
                elif not data.get("synthetic"):
                    await send_update({
                        "sessionUpdate": "user_message_chunk",
                        "messageId": message_id,
                        "content": {"type": "text", "text": text},
                    })
            elif event_type == "assistant.message":
                message_id = str(data.get("message_id") or "")
                text = data.get("text")
                if isinstance(text, str) and text:
                    await send_update({
                        "sessionUpdate": "agent_message_chunk",
                        "messageId": message_id or None,
                        "content": {"type": "text", "text": text},
                    })
                reasoning = data.get("reasoning")
                if isinstance(reasoning, str) and reasoning:
                    await send_update({
                        "sessionUpdate": "agent_thought_chunk",
                        "messageId": f"{message_id}:thinking" if message_id else None,
                        "content": {"type": "text", "text": reasoning},
                    })
            elif event_type == "tool.call":
                call_id = data.get("tool_call_id")
                if not isinstance(call_id, str) or not call_id:
                    continue
                if call_id in closed_tools:
                    continue
                name = str(data.get("name") or "")
                parsed, raw_input = _parse_tool_arguments(data.get("arguments"))
                open_tools[call_id] = str(data.get("run_id") or "")
                await send_update({
                    "sessionUpdate": "tool_call",
                    "toolCallId": call_id,
                    "title": _tool_title(name, parsed),
                    "kind": _tool_kind(name),
                    "status": "pending",
                    "rawInput": raw_input,
                })
            elif event_type == "tool.result":
                call_id = data.get("tool_call_id")
                if not isinstance(call_id, str) or not call_id:
                    continue
                if call_id in closed_tools:
                    continue
                open_tools.pop(call_id, None)
                closed_tools.add(call_id)
                content = data.get("content")
                if isinstance(content, str):
                    text = content
                else:
                    try:
                        text = json.dumps(content, ensure_ascii=False)
                    except (TypeError, ValueError):
                        text = str(content)
                if len(text) > MAX_TOOL_RESULT_CHARS:
                    text = text[:MAX_TOOL_RESULT_CHARS] + "\n…（输出已截断）"
                await send_update({
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "failed" if data.get("is_error") else "completed",
                    "content": [{
                        "type": "content",
                        "content": {"type": "text", "text": text},
                    }],
                })
            elif event_type == "plan.updated":
                items = data.get("items")
                if not isinstance(items, list):
                    continue
                entries = []
                for raw in items:
                    if not isinstance(raw, dict):
                        continue
                    status = str(raw.get("status") or "pending")
                    if status not in {"pending", "in_progress", "completed"}:
                        status = "pending"
                    entries.append({
                        "content": str(raw.get("text") or ""),
                        "priority": "medium",
                        "status": status,
                    })
                await send_update({"sessionUpdate": "plan", "entries": entries})
            elif event_type in {
                "run.completed", "run.failed", "run.cancelled", "run.interrupted",
            }:
                if event_type == "run.completed" and data.get("command") == "compact":
                    result = data.get("result")
                    if isinstance(result, dict):
                        result_text = _compact_result_text(result)
                        if result_text:
                            await send_update({
                                "sessionUpdate": "agent_message_chunk",
                                "messageId": f"compact:{data.get('run_id') or ''}",
                                "content": {"type": "text", "text": result_text},
                            })
                await close_open_tools(event_type, data)
        for call_id in list(open_tools):
            open_tools.pop(call_id, None)
            closed_tools.add(call_id)
            await send_update(_terminal_tool_update(call_id, "missing_tool_result"))

    def _model_entry(self, model_id: str | None) -> dict[str, Any] | None:
        if not model_id:
            return None
        for model in self.models:
            if model["id"] == model_id:
                return model
        return None

    def _current_model_id(self, session_id: str | None) -> str:
        session = self.store.get_session(session_id) if session_id else None
        if session and session.get("model"):
            return str(session["model"])
        if session_id is None and self.settings.default_model:
            return str(self.settings.default_model)
        default = getattr(self.runtime, "default_model", None)
        if default:
            return str(default)
        return self.models[0]["id"] if self.models else ""

    def _session_config_options(self, session_id: str | None) -> list[dict[str, Any]]:
        session = self.store.get_session(session_id) if session_id else None
        current_model = self._current_model_id(session_id)
        effort_values = [
            (str(model["id"]), str(model["name"]))
            for model in self.models
        ]
        if current_model and not any(value == current_model for value, _ in effort_values):
            effort_values.append((current_model, current_model))
        config_options: list[dict[str, Any]] = [
            {
                "id": "model",
                "name": "模型",
                "category": "model",
                "type": "select",
                "currentValue": current_model,
                "options": [
                    {"value": value, "name": name}
                    for value, name in effort_values
                ],
            }
        ]
        entry = self._model_entry(current_model)
        efforts = list(entry.get("efforts") or []) if entry else []
        if current_model and efforts:
            current_effort = session.get("effort") if session else None
            if current_effort not in efforts:
                current_effort = entry.get("default_effort") if entry else None
            if current_effort not in efforts:
                current_effort = efforts[0]
            config_options.append({
                "id": "reasoning",
                "name": "推理强度",
                "category": "thought_level",
                "type": "select",
                "currentValue": str(current_effort),
                "options": [
                    {"value": effort, "name": _effort_label(effort)}
                    for effort in efforts
                ],
            })
        return config_options

    def _session_options(self, params: dict[str, Any]) -> dict[str, Any]:
        cwd = params.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            raise AcpError(INVALID_PARAMS, "cwd must be an absolute path")
        if not Path(cwd).is_dir():
            raise AcpError(INVALID_PARAMS, f"cwd is not a directory: {cwd}")
        session_id = params.get("sessionId")
        if session_id is not None:
            if not isinstance(session_id, str) or self.store.get_session(session_id) is None:
                raise AcpError(
                    RESOURCE_NOT_FOUND,
                    "session not found",
                    {"sessionId": session_id},
                )
        return {
            "configOptions": self._session_config_options(session_id),
            "modes": self._mode_state(session_id),
        }

    def _mode_state(self, session_id: str | None) -> dict[str, Any]:
        session = self.store.get_session(session_id) if session_id else None
        current = session.get("mode") if session else None
        if current not in {"approval", "full"}:
            current = "approval"
        return {
            "availableModes": [
                {
                    "id": "approval",
                    "name": "审批模式",
                    "description": "敏感操作执行前请求确认",
                },
                {
                    "id": "full",
                    "name": "完全权限",
                    "description": "跳过敏感操作确认",
                },
            ],
            "currentModeId": current,
        }

    async def _set_mode(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("sessionId")
        if not isinstance(session_id, str) or session_id not in self._bridges:
            raise AcpError(
                RESOURCE_NOT_FOUND,
                "session not found",
                {"sessionId": session_id},
            )
        mode_id = params.get("modeId")
        if mode_id not in {"approval", "full"}:
            raise AcpError(INVALID_PARAMS, f"unknown mode: {mode_id}")
        self.store.update_session(session_id, mode=mode_id)
        bridge = self._bridges[session_id]
        await bridge._send_update({
            "sessionUpdate": "current_mode_update",
            "currentModeId": mode_id,
        })
        return {}

    async def _close_session(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError(INVALID_PARAMS, "sessionId is required")
        bridge = self._bridges.pop(session_id, None)
        if bridge is not None:
            await bridge.cancel()
            await bridge.close()
        return {}

    async def _delete_session(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError(INVALID_PARAMS, "sessionId is required")
        bridge = self._bridges.pop(session_id, None)
        if bridge is not None:
            await bridge.cancel()
            await bridge.close()
        if self.store.get_session(session_id) is not None:
            self.store.update_session(session_id, archived=True)
        from .schedules import disable_schedules_for_session

        disable_schedules_for_session(self.store, session_id)
        forget = getattr(self.runtime, "forget_session", None)
        if callable(forget):
            try:
                forgotten = forget(session_id)
                if hasattr(forgotten, "__await__"):
                    await forgotten
            except Exception:  # noqa: BLE001 - archive already committed
                logger.warning(
                    "failed to forget archived session %s", session_id,
                    exc_info=True,
                )
        return {}

    def _list_sessions(self, params: dict[str, Any]) -> dict[str, Any]:
        cwd = params.get("cwd")
        if cwd is not None:
            if not isinstance(cwd, str) or not Path(cwd).is_absolute():
                raise AcpError(INVALID_PARAMS, "cwd must be an absolute path")
        sessions = []
        for session in self.store.list_sessions():
            workspace = session.get("workspace")
            if not isinstance(workspace, str) or not workspace:
                continue
            if cwd is not None and workspace != cwd:
                continue
            sessions.append({
                "sessionId": session["id"],
                "cwd": workspace,
                "title": session.get("title") or None,
                "updatedAt": session.get("updated_at"),
            })
        return {"sessions": sessions}

    async def _set_title(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("sessionId")
        title = params.get("title")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError(INVALID_PARAMS, "sessionId is required")
        if not isinstance(title, str):
            raise AcpError(INVALID_PARAMS, "title is required")
        normalized = title.strip()[:200]
        if not normalized:
            raise AcpError(INVALID_PARAMS, "title must not be empty")
        if self.store.get_session(session_id) is None:
            raise AcpError(
                RESOURCE_NOT_FOUND,
                "session not found",
                {"sessionId": session_id},
            )
        updated = self.store.update_session(session_id, title=normalized)
        stored = str((updated or {}).get("title") or normalized)
        bridge = self._bridges.get(session_id)
        if bridge is not None:
            await bridge._send_update({
                "sessionUpdate": "session_info_update",
                "title": stored,
                "updatedAt": (updated or {}).get("updated_at"),
            })
        return {"title": stored}

    def _apply_config_value(
        self,
        session_id: str,
        config_id: str,
        value: Any,
        *,
        strict: bool,
    ) -> bool:
        def reject(message: str) -> bool:
            if strict:
                raise AcpError(INVALID_PARAMS, message)
            return False

        session = self.store.get_session(session_id)
        if session is None:
            return reject("session not found")
        if config_id == "model":
            if not isinstance(value, str) or self._model_entry(value) is None:
                return reject(f"unknown model: {value}")
            entry = self._model_entry(value) or {}
            efforts = list(entry.get("efforts") or [])
            effort = session.get("effort")
            if effort not in efforts:
                effort = entry.get("default_effort") if entry.get("default_effort") in efforts else (
                    efforts[0] if efforts else None
                )
            self.store.update_session(session_id, model=value, effort=effort)
            return True
        if config_id == "reasoning":
            model_entry = self._model_entry(self._current_model_id(session_id))
            efforts = list(model_entry.get("efforts") or []) if model_entry else []
            if not isinstance(value, str) or value not in efforts:
                return reject(f"unknown reasoning effort: {value}")
            self.store.update_session(session_id, effort=value)
            return True
        return reject(f"unknown config option: {config_id}")

    def _set_config_option(self, params: dict[str, Any]) -> dict[str, Any]:
        session_id = params.get("sessionId")
        if not isinstance(session_id, str) or session_id not in self._bridges:
            raise AcpError(
                RESOURCE_NOT_FOUND,
                "session not found",
                {"sessionId": session_id},
            )
        config_id = params.get("configId")
        if not isinstance(config_id, str):
            raise AcpError(INVALID_PARAMS, "configId is required")
        self._apply_config_value(
            session_id, config_id, params.get("value"), strict=True,
        )
        return {"configOptions": self._session_config_options(session_id)}

    async def _announce_commands(self, session_id: str) -> None:
        await self.send_notification("session/update", {
            "sessionId": session_id,
            "update": {
                "sessionUpdate": "available_commands_update",
                "availableCommands": [
                    {
                        "name": "plan",
                        "description": "进入计划模式，先调查并写出计划",
                        "input": {"hint": "可选：计划要求"},
                    },
                    {
                        "name": "goal",
                        "description": "设置持续推进的目标",
                        "input": {"hint": "目标内容"},
                    },
                    {
                        "name": "compact",
                        "description": "压缩当前会话上下文",
                    },
                    {
                        "name": "model",
                        "description": "查看或切换当前模型",
                        "input": {"hint": "模型 ID"},
                    },
                    {
                        "name": "context",
                        "description": "查看上下文与压缩状态",
                    },
                ],
            },
        })

    def _handle_notification(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params")
        if method == "session/cancel" and isinstance(params, dict):
            session_id = params.get("sessionId")
            if isinstance(session_id, str):
                bridge = self._bridges.get(session_id)
                if bridge is not None:
                    task = asyncio.create_task(
                        bridge.cancel(), name=f"acp-cancel:{session_id}",
                    )
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)

    def build_prompt_content(self, blocks: Any) -> tuple[str, list[str]]:
        if not isinstance(blocks, list) or not blocks:
            raise AcpError(INVALID_PARAMS, "prompt must be a non-empty array")
        parts: list[str] = []
        images: list[str] = []
        try:
            return self._collect_prompt_content(blocks, parts, images)
        except Exception:
            self.discard_uploaded_images(images)
            raise

    @staticmethod
    def discard_uploaded_images(paths: list[str]) -> None:
        for path in paths:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass

    def _collect_prompt_content(
        self, blocks: list[Any], parts: list[str], images: list[str],
    ) -> tuple[str, list[str]]:
        for block in blocks:
            if not isinstance(block, dict):
                raise AcpError(INVALID_PARAMS, "prompt content block must be an object")
            block_type = block.get("type")
            if block_type == "text":
                text = block.get("text")
                if not isinstance(text, str):
                    raise AcpError(INVALID_PARAMS, "text block requires text")
                parts.append(text)
            elif block_type == "resource_link":
                uri = block.get("uri")
                if not isinstance(uri, str) or not uri:
                    raise AcpError(INVALID_PARAMS, "resource_link requires uri")
                name = str(block.get("name") or uri)
                description = block.get("description")
                parsed = urlsplit(uri)
                if parsed.scheme == "file":
                    path = unquote(parsed.path)
                    reference = {"name": name, "path": path}
                    parts.append(
                        "\n[File reference] "
                        + json.dumps(reference, ensure_ascii=False)
                    )
                else:
                    line = f"[resource_link] {name}: {uri}"
                    if isinstance(description, str) and description.strip():
                        line += f" — {description.strip()}"
                    parts.append(line)
            elif block_type == "resource":
                resource = block.get("resource")
                if not isinstance(resource, dict):
                    raise AcpError(INVALID_PARAMS, "resource block requires resource")
                uri = str(resource.get("uri") or resource.get("name") or "resource")
                text = resource.get("text")
                if isinstance(text, str):
                    parts.append(f"[嵌入内容 {uri}]\n{text}")
                    continue
                blob = resource.get("blob")
                mime_type = str(resource.get("mimeType") or "")
                if isinstance(blob, str) and mime_type.startswith("image/"):
                    images.append(self._save_image(blob, mime_type))
                    continue
                raise AcpError(INVALID_PARAMS, "unsupported embedded resource type")
            elif block_type == "image":
                data = block.get("data")
                mime_type = block.get("mimeType")
                if not isinstance(data, str) or not isinstance(mime_type, str):
                    raise AcpError(INVALID_PARAMS, "image block requires data and mimeType")
                images.append(self._save_image(data, mime_type))
            else:
                raise AcpError(
                    INVALID_PARAMS, f"unsupported prompt content type: {block_type}",
                )
        return "\n\n".join(part for part in parts if part), images

    def _save_image(self, data: str, mime_type: str) -> str:
        cleaned = "".join(data.split())
        try:
            raw = base64.b64decode(cleaned, validate=True)
        except Exception:
            raise AcpError(INVALID_PARAMS, "image data is not valid base64") from None
        if not raw:
            raise AcpError(INVALID_PARAMS, "image data is empty")
        if len(raw) > DEFAULT_MAX_IMAGE_BYTES:
            raise AcpError(INVALID_PARAMS, "image exceeds 10MB limit")
        upload_dir = (self.settings.data_dir / "uploads").resolve()
        upload_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        extension = _IMAGE_EXTENSIONS.get(mime_type.lower()) or (
            mimetypes.guess_extension(mime_type) or ".img"
        )
        target = upload_dir / f"{uuid4().hex}{extension}"
        target.write_bytes(raw)
        return str(target)

    async def _shutdown(self) -> None:
        bridges = list(self._bridges.values())
        self._bridges.clear()
        for bridge in bridges:
            await bridge.close()
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for future in list(self._client_requests.values()):
            if not future.done():
                future.cancel()
        self._client_requests.clear()
        if self._scheduler is not None:
            try:
                await self._scheduler.stop()
            except Exception:  # noqa: BLE001
                pass
        try:
            await self.runtime.shutdown()
        finally:
            if self.router is not None:
                try:
                    await self.router.aclose()
                except Exception:  # noqa: BLE001
                    pass


async def _stdio_read_line() -> str | None:
    return await asyncio.to_thread(sys.stdin.readline)


def _stdio_write_line(line: str) -> None:
    sys.stdout.write(line)
    sys.stdout.flush()


def run_acp_stdio(settings: Settings | None = None, *, provider: Any = None) -> None:
    settings = settings or Settings()
    server = AcpServer(settings, provider=provider)

    async def _main() -> None:
        await server.run()

    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="budian-harness-acp",
        description="Budian Harness ACP stdio server",
    )
    parser.add_argument("--mock", action="store_true", help="use the offline mock provider")
    parser.add_argument("--data-dir", type=Path, default=None)
    args = parser.parse_args()
    settings = Settings()
    if args.data_dir is not None:
        settings.data_dir = args.data_dir.expanduser()
    if args.mock:
        settings.provider = "mock"
        settings.mock_only = True
    run_acp_stdio(settings)


__all__ = [
    "AcpError",
    "AcpServer",
    "PROTOCOL_VERSION",
    "SessionBridge",
    "build_runtime",
    "main",
    "run_acp_stdio",
]
