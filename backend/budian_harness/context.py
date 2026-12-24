"""Deterministic, trajectory-based context compaction.

The compaction here never calls a model and never mutates the input event
log.  It only builds the model-visible context for the next request:

* raw user/assistant message text is never copied into the persisted
  deterministic summary; every compacted message leaves a trace pointer and
  the original event remains readable from the append-only event store;
* the newest ``keep_recent_turns`` user turns are kept in full;
* older tool results are truncated and carry a ``[trace:<event_id>]`` marker
  so ``read_history`` (or the event store) can retrieve the original record;
* older tool calls are represented by a deterministic parameter summary;
* file changes keep path / line deltas plus a trace marker, never the patch;
* runtime events are omitted from ``messages`` but described in ``summary``;
* the latest goal and plan are always pinned into ``summary``.

Original events stay append-only outside this module; the returned
``kept_event_ids`` / ``compacted_event_ids`` only describe the projection.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any

from .summary_memory import SUMMARY_SECTION_HEADINGS

_TOKEN_OVERHEAD = 4
_ARGS_PREVIEW_CHARS = 400
_RUNTIME_PREVIEW_CHARS = 500

_MESSAGE_EVENT_TYPES = {"user.message", "assistant.message"}
# PRD §4「永久保留区」：这些轨迹不参与压缩，payload 必须完整保留。
# 用户消息/模型回答始终原文进入投影；goal/plan/file.changed 进入确定性摘要而
# 不截断其关键字段 —— 三者合起来构成可核对的"永久保留区"。
PERMANENT_EVENT_TYPES = {
    "user.message",
    "assistant.message",
}
# 这些不进入消息投影，但关键字段固定在摘要里（goal/plan 当前状态、文件路径与 +N/-N），
# 它们的原始 payload（如 patch 全文）可以被压掉 —— 与 PRD「永久保留区」互补。
PINNED_IN_SUMMARY_TYPES = {
    "goal.updated",
    "plan.updated",
    "file.changed",
}
_HANDLED_EVENT_TYPES = {
    "user.message",
    "context.reminder",
    "assistant.message",
    "tool.call",
    "tool.result",
    "file.changed",
    "goal.updated",
    "plan.updated",
}
# UI telemetry and superseded memory snapshots: current values are injected
# separately; keeping every historical copy bloats the deterministic summary.
_SUMMARY_OMIT_EVENT_TYPES = {
    "context.updated",
    "session.created",
    "session.directives",
    "session.experience",
}
_TEXT_KEYS = ("text", "content", "title", "description", "summary", "message")


@dataclass
class CompactionResult:
    triggered: bool
    messages: list[dict]
    summary: str
    kept_event_ids: list[str]
    compacted_event_ids: list[str]
    before_tokens: int
    after_tokens: int
    threshold: float
    permanent_event_ids: list[str] = field(default_factory=list)
    boundary_seq: int | None = None
    # Set when the boundary moved past the newest user message (inside the
    # active turn): the provider replay must prepend this user message again.
    active_user_event_id: str | None = None


import re as _re

_WIDE_RANGES = ((0x2E80, 0x9FFF), (0xF900, 0xFAFF), (0xFF00, 0xFFEF))
_WIDE_RE = _re.compile("[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")


def char_stats(text: str) -> tuple[int, int]:
    """(wide, narrow) counts used by the estimator; compiled regex = C loop."""
    wide = len(_WIDE_RE.findall(text))
    return wide, len(text) - wide


def estimate_tokens_from_stats(wide: int, narrow: int) -> int:
    estimated = int(wide * 0.6 + narrow / 4)
    return _TOKEN_OVERHEAD + max(1, estimated)


def estimate_tokens(text: str) -> int:
    """Deterministic token estimate that is honest about CJK.

    纯 len//4 对中文低估 1.7–2.4 倍（审计实测；DeepSeek 自身约 0.6 token/字符），
    导致默认 75% 阈值迟迟不触发、上下文先一步超限。这里按字符类别分别估算：
    CJK/全角字符按 1 字符 ≈ 0.6 token，ASCII 仍按 4 字符 ≈ 1 token。
    仍是确定性估算（不用分词器），但比单一 //4 更接近真实占用。
    """
    if not text:
        return _TOKEN_OVERHEAD
    wide, narrow = char_stats(text)
    return estimate_tokens_from_stats(wide, narrow)


# -- small helpers --------------------------------------------------------


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _data(event: dict[str, Any]) -> dict[str, Any]:
    data = event.get("data")
    return data if isinstance(data, dict) else {}


def _event_id(event: dict[str, Any], index: int) -> str:
    raw = event.get("id")
    if isinstance(raw, str) and raw:
        return raw
    if raw is not None:
        return str(raw)
    return f"event-{index + 1}"


def _trace(event_id: str) -> str:
    return f"[trace:{event_id}]"


def _is_command_result(event: dict[str, Any]) -> bool:
    """Slash-command feedback is a system note, not a model-visible user turn."""

    return bool(_data(event).get("command_result"))


def _is_visible_user_message(event: dict[str, Any]) -> bool:
    """True when a user.message event actually becomes a model user message.

    ``_build_messages`` skips command results and empty texts, so the compaction
    boundary must skip them too; otherwise the real current instruction could
    still fall before the boundary and only survive inside a truncated summary.
    Synthetic/injected user messages are model-visible turns (for example a
    subagent task, an ask_user answer, or a goal continuation) and therefore
    count as boundary candidates; ``_is_user_requirement`` stays strict so they
    never become permanent user requirements.
    """

    if event.get("type") != "user.message" or _is_command_result(event):
        return False
    data = _data(event)
    text = data.get("text")
    return isinstance(text, str) and bool(text)


def _is_synthetic_user_message(event: dict[str, Any]) -> bool:
    if event.get("type") != "user.message":
        return False
    data = _data(event)
    return bool(data.get("synthetic") or data.get("injection"))


def _is_user_requirement(event: dict[str, Any]) -> bool:
    """A real user turn, never command feedback or a synthetic injection."""

    if event.get("type") != "user.message" or _is_command_result(event):
        return False
    data = _data(event)
    if data.get("synthetic") or data.get("injection"):
        return False
    text = data.get("text")
    images = data.get("images")
    return bool(
        (isinstance(text, str) and text)
        or (isinstance(images, list) and any(isinstance(path, str) and path for path in images))
    )


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return _json_text(value)
    return str(value)


def _arguments_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return "{}"
    return _json_text(value)


def _summarize_args(value: Any, limit: int = _ARGS_PREVIEW_CHARS) -> str:
    text = _arguments_text(value)
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        parsed = None
    if isinstance(parsed, (dict, list)):
        text = _json_text(parsed)
    text = text.strip() or "{}"
    if len(text) > limit:
        text = text[:limit].rstrip() + "..."
    return text


def _compact_json(value: Any, limit: int = _RUNTIME_PREVIEW_CHARS) -> str:
    text = _json_text(value)
    if len(text) > limit:
        text = text[:limit].rstrip() + "..."
    return text


def _number(value: Any) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return value if value is not None else 0


def _extract_call_id(data: dict[str, Any]) -> str:
    for key in ("tool_call_id", "call_id"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
        if value is not None:
            return str(value)
    for key in ("tool_call", "function"):
        nested = data.get(key)
        if isinstance(nested, dict):
            value = nested.get("id")
            if isinstance(value, str) and value:
                return value
            if value is not None:
                return str(value)
    return ""


def _extract_tool_name(data: dict[str, Any]) -> str:
    for key in ("name", "tool", "tool_name"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    for key in ("function", "tool_call"):
        nested = data.get(key)
        if not isinstance(nested, dict):
            continue
        for name_key in ("name", "tool", "tool_name"):
            value = nested.get(name_key)
            if isinstance(value, str) and value:
                return value
        inner = nested.get("function")
        if isinstance(inner, dict):
            value = inner.get("name")
            if isinstance(value, str) and value:
                return value
    return ""


def _extract_args(data: dict[str, Any]) -> Any:
    for key in ("arguments", "args", "input"):
        if key in data:
            return data.get(key)
    for key in ("function", "tool_call"):
        nested = data.get(key)
        if not isinstance(nested, dict):
            continue
        for args_key in ("arguments", "args", "input"):
            if args_key in nested:
                return nested.get(args_key)
        inner = nested.get("function")
        if isinstance(inner, dict):
            for args_key in ("arguments", "args", "input"):
                if args_key in inner:
                    return inner.get(args_key)
    return None


def _normalize_tool_calls(raw_calls: Any, event_id: str) -> list[dict[str, Any]]:
    """Return OpenAI-style tool calls without mutating the event payload."""

    if not isinstance(raw_calls, list):
        return []
    calls: list[dict[str, Any]] = []
    for position, raw in enumerate(raw_calls):
        if not isinstance(raw, dict):
            continue
        call = copy.deepcopy(raw)
        call_id = call.get("id")
        if not isinstance(call_id, str) or not call_id:
            call_id = f"call_{event_id}_{position + 1}"
        call["id"] = call_id
        call.setdefault("type", "function")
        function = call.get("function")
        if isinstance(function, dict):
            name = function.get("name") or _extract_tool_name(call) or "unknown"
            function["name"] = str(name)
            function["arguments"] = _arguments_text(function.get("arguments"))
        else:
            call["function"] = {
                "name": _extract_tool_name(call) or "unknown",
                "arguments": _arguments_text(_extract_args(call)),
            }
        calls.append(call)
    return calls


def _tool_result_content(data: dict[str, Any]) -> str:
    value = data.get("content")
    if isinstance(value, str):
        return value
    if "content" in data:
        return _as_text(value)
    if "output" in data:
        return _as_text(data.get("output"))
    return ""


SHELL_MODEL_VIEW_CHARS = 4_000
_SHELL_MODEL_COMMAND_CHARS = 600


def shell_projection_meta(shell_result: dict[str, Any]) -> dict[str, Any]:
    """Small, durable metadata needed to rebuild the shell model view later."""
    command = str(shell_result.get("command") or "")
    if len(command) > _SHELL_MODEL_COMMAND_CHARS + 1:
        command = command[:_SHELL_MODEL_COMMAND_CHARS] + "…"
    return {
        "command": command,
        "status": shell_result.get("status"),
        "exit_code": shell_result.get("exit_code"),
        "duration_ms": shell_result.get("duration_ms"),
        "shell_id": shell_result.get("shell_id"),
        "truncated": bool(shell_result.get("truncated")),
        "dropped_bytes": shell_result.get("dropped_bytes") or 0,
        "incomplete": bool(
            shell_result.get("incomplete") or shell_result.get("reader_timed_out")
        ),
        "output_chars": len(str(shell_result.get("output") or "")),
        "output_offset": shell_result.get("output_offset"),
    }


def _clip_with_note(text: str, limit: int, note: str) -> str:
    """Clip both ends while keeping the exact result within ``limit`` chars."""
    if len(text) <= limit:
        return text
    suffix = f"; {note}" if note else ""
    fixed = len("\n…[ chars omitted") + len(suffix) + len("]\n")
    available = max(0, limit - fixed - len(str(len(text))))
    head = available * 2 // 5
    tail = available - head
    omitted = len(text) - available
    marker = f"\n…[{omitted} chars omitted{suffix}]\n"
    result = text[:head] + marker + (text[-tail:] if tail else "")
    return result[:limit] if len(result) > limit else result


def _assemble_shell_view(
    header: str,
    output: str,
    footer: str,
    *,
    limit: int,
    full_content: str,
    trace_note: str,
) -> str:
    fixed_marker = len("\n…[ chars omitted]\n")
    content_limit = limit - len(header) - len(footer)
    if content_limit < fixed_marker + len(str(len(output))) + 20:
        return _clip_with_note(full_content, limit, f"chars clamped; {trace_note}")
    if len(output) <= content_limit:
        body = output
    else:
        overhead = fixed_marker + len(str(len(output)))
        text_budget = max(0, content_limit - overhead)
        head = text_budget * 2 // 5
        tail = text_budget - head
        omitted = len(output) - text_budget
        body = (
            output[:head]
            + f"\n…[{omitted} chars omitted]\n"
            + (output[-tail:] if tail else "")
        )
    result = header + body + footer
    return result[:limit] if len(result) > limit else result


def compact_shell_model_view(
    full_content: str,
    meta: dict[str, Any],
    *,
    trace_id: str,
    limit: int = SHELL_MODEL_VIEW_CHARS,
    storage_truncated: bool = False,
) -> str:
    """Return a bounded model-facing shell result while preserving key facts.

    Keeps command/status/exit code, truncation and incomplete flags, both
    output ends (more tail space for errors), and a read-back pointer.  The
    stored ``tool.result.content`` remains untouched.
    """
    if len(full_content) <= limit:
        return full_content
    trace_note = (
        f"full result: read_history(event_id={trace_id})"
        + ("; stored history was size-truncated" if storage_truncated else "")
    )
    offset = meta.get("output_offset")
    if isinstance(offset, int) and 0 <= offset <= len(full_content):
        output = full_content[offset:]
    else:
        status_at = full_content.find("\nstatus: ")
        line_end = (
            full_content.find("\n", status_at + 1) if status_at >= 0 else -1
        )
        output = full_content[line_end + 1 :] if line_end >= 0 else full_content
    output = output or "(no output)"
    if meta.get("status") == "backgrounded":
        header = (
            f"$ {meta.get('command') or ''}\n"
            f"用户已将该命令转入后台，任务 ID={meta.get('shell_id') or ''}；"
            "可用 shell_read 查询，任务结束会通知。\n"
        )
    else:
        header = (
            f"$ {meta.get('command') or ''}\n"
            f"status: {meta.get('status')} · exit {meta.get('exit_code')} · "
            f"{meta.get('duration_ms')}ms\n"
        )
        flags: list[str] = []
        if meta.get("truncated"):
            flags.append(
                f"capture truncated (dropped_bytes={meta.get('dropped_bytes', 0)})"
            )
        if meta.get("incomplete"):
            flags.append(
                "output incomplete (reader timed out; trailing output may be missing)"
            )
        if flags:
            header += "flags: " + "; ".join(flags) + "\n"
    output_chars = meta.get("output_chars")
    if not isinstance(output_chars, int) or output_chars < 0:
        output_chars = len(output)
    footer = (
        f"\n\n[shell model view limited to {limit} chars; output "
        f"{output_chars} chars; {trace_note}]"
    )
    return _assemble_shell_view(
        header,
        output,
        footer,
        limit=limit,
        full_content=full_content,
        trace_note=trace_note,
    )


def compact_tool_model_view(
    full_content: str,
    *,
    trace_id: str,
    limit: int = SHELL_MODEL_VIEW_CHARS,
    storage_truncated: bool = False,
) -> str:
    """Bound a non-shell tool result while keeping both ends and a read pointer.

    The full result remains in the event store (or external file); this view is
    only what the model sees in the current turn and in cross-turn projection.
    """
    trace_note = f"full result: read_history(event_id={trace_id})"
    if storage_truncated:
        trace_note += "; stored history was size-truncated"
    return _clip_with_note(full_content, limit, trace_note)


def _project_tool_result_content(data: dict[str, Any], event_id: str) -> str:
    content = _tool_result_content(data)
    meta = data.get("shell_meta")
    if isinstance(meta, dict) and content:
        trace_id = data.get("trace_id") or event_id
        return compact_shell_model_view(
            content,
            meta,
            trace_id=str(trace_id),
            storage_truncated=bool(data.get("storage_truncated")),
        )
    if isinstance(content, str) and len(content) > SHELL_MODEL_VIEW_CHARS:
        trace_id = data.get("trace_id") or event_id
        return compact_tool_model_view(
            content,
            trace_id=str(trace_id),
            storage_truncated=bool(data.get("storage_truncated")),
        )
    return content


# -- message projection ---------------------------------------------------


def _build_messages(
    events: list[dict[str, Any]],
    *,
    triggered: bool,
    cutoff: int,
    max_tool_chars: int,
) -> list[dict[str, Any]]:
    """Build OpenAI-style messages while keeping tool_call/tool pairs intact.

    A tool.result that has no preceding assistant tool_calls (for example a
    runtime that persists calls as separate ``tool.call`` events) gets a
    deterministic synthesized assistant call first.  That keeps every tool
    message paired without changing any original text.
    """

    # Index tool.call metadata so a result can recover the call name/args even
    # when the assistant message did not carry tool_calls.
    call_meta: dict[str, dict[str, Any]] = {}
    for index, event in enumerate(events):
        if event.get("type") != "tool.call":
            continue
        data = _data(event)
        call_id = _extract_call_id(data)
        if call_id and call_id not in call_meta:
            call_meta[call_id] = {
                "name": _extract_tool_name(data) or "unknown",
                "args": _extract_args(data),
                "event_id": _event_id(event, index),
            }

    messages: list[dict[str, Any]] = []
    declared: set[str] = set()

    for index, event in enumerate(events):
        event_type = event.get("type")
        data = _data(event)
        event_id = _event_id(event, index)
        old = triggered and index < cutoff

        if event_type == "user.message":
            if _is_command_result(event):
                continue
            text = data.get("text")
            if isinstance(text, str) and text:
                images = data.get("images")
                paths = [p for p in images if isinstance(p, str) and p] if isinstance(images, list) else []
                if old and paths:
                    # 压缩旧图为可再次 read_image 的路径；用户原文保持不变。
                    text += "".join("\n[Image reference] " + json.dumps(p, ensure_ascii=True) for p in paths)
                message = {"role": "user", "content": text}
                if paths and not old:
                    message["images"] = paths
                messages.append(message)
            continue

        if event_type == "context.reminder":
            text = data.get("text")
            if isinstance(text, str) and text:
                messages.append({"role": "user", "content": text})
            continue

        if event_type == "assistant.message":
            text = data.get("text")
            content = text if isinstance(text, str) else ""
            calls = _normalize_tool_calls(data.get("tool_calls"), event_id)
            provider_state = data.get("provider_state")
            if not content and not calls and not provider_state:
                continue
            message: dict[str, Any] = {"role": "assistant", "content": content}
            # DeepSeek 要求：带 tools 的请求必须完整回传历史 reasoning_content，
            # 压缩投影此前把它丢了 —— 任何一次压缩后的请求都会 400（不可自愈）。
            reasoning = data.get("reasoning")
            if isinstance(reasoning, str) and reasoning:
                message["reasoning_content"] = reasoning
            if calls:
                message["tool_calls"] = calls
                declared.update(call["id"] for call in calls)
            if isinstance(provider_state, (dict, list)) and provider_state:
                message["provider_state"] = provider_state
            messages.append(message)
            continue

        if event_type == "tool.call":
            # Already represented by an assistant message when possible;
            # otherwise it is summarized, or synthesized at its tool.result.
            continue

        if event_type == "tool.result":
            call_id = _extract_call_id(data)
            if not call_id:
                continue
            if call_id not in declared:
                meta = call_meta.get(call_id) or {}
                name = meta.get("name") or _extract_tool_name(data) or "unknown"
                args = meta.get("args")
                trace_id = meta.get("event_id") or event_id
                if old:
                    arguments = _json_text({
                        "summary": _summarize_args(args),
                        "trace": trace_id,
                    })
                else:
                    arguments = _arguments_text(args)
                messages.append({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{
                        "id": call_id,
                        "type": "function",
                        "function": {"name": name, "arguments": arguments},
                    }],
                })
                declared.add(call_id)

            content = _project_tool_result_content(data, event_id)
            images = data.get("images")
            paths = (
                [p for p in images if isinstance(p, str) and p]
                if isinstance(images, list)
                else []
            )
            if old:
                # Old tool results keep only a textual reference to their
                # images; embedding base64 screenshots after compaction would
                # pin large payloads in every subsequent request.  Truncate the
                # text before appending the references.
                if isinstance(content, str) and len(content) > max_tool_chars:
                    content = content[:max_tool_chars] + "\n\n" + _trace(event_id)
                if paths:
                    content += "".join(
                        "\n[Image reference] " + json.dumps(p, ensure_ascii=True)
                        for p in paths
                    )
            elif paths:
                from .media import build_content

                try:
                    content = build_content(
                        content if isinstance(content, str) else "",
                        [Path(path) for path in paths],
                    )
                except Exception:
                    # A stale/missing image must not remove the tool text.
                    pass
            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": content,
            })
            continue

        # file.changed / run.* / context.updated / goal.updated / shell.*
        # are not OpenAI messages.  They are represented in the summary.

    return messages


# -- deterministic summary ------------------------------------------------


def _latest_event(
    events: list[dict[str, Any]], event_type: str
) -> tuple[int, dict[str, Any]] | None:
    for index in range(len(events) - 1, -1, -1):
        if events[index].get("type") == event_type:
            return index, events[index]
    return None


def _pick_text(data: dict[str, Any]) -> str:
    for key in _TEXT_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _inline_dynamic(text: str) -> str:
    """Keep generated state text on one line so embedded ``##`` cannot add a
    template heading and break summary parsing/fallback."""

    return " ".join(str(text or "").splitlines()).strip()


def _describe_goal(latest: tuple[int, dict[str, Any]] | None) -> list[str]:
    if latest is None:
        return ["- (none)"]
    index, event = latest
    data = _data(event)
    event_id = _event_id(event, index)
    nested = data.get("goal")
    text = _pick_text(data)
    status = data.get("status") or data.get("state")
    if isinstance(nested, str) and nested.strip():
        text = text or nested
    elif isinstance(nested, dict):
        text = text or _pick_text(nested)
        status = status or nested.get("status") or nested.get("state")
    line = f"- {_trace(event_id)}"
    if status is not None:
        line += f" status={_inline_dynamic(_as_text(status))}"
    if text:
        line += f" text={_inline_dynamic(text)}"
    else:
        line += f" data={_compact_json(data, 800)}"
    return [line]


def _describe_plan(latest: tuple[int, dict[str, Any]] | None) -> list[str]:
    if latest is None:
        return ["- (none)"]
    index, event = latest
    data = _data(event)
    event_id = _event_id(event, index)
    nested = data.get("plan")
    text = _pick_text(data)
    status = data.get("status") or data.get("state")
    items = data.get("items")
    steps = items if isinstance(items, list) else data.get("steps")
    if isinstance(nested, str) and nested.strip():
        text = text or nested
    elif isinstance(nested, dict):
        text = text or _pick_text(nested)
        status = status or nested.get("status") or nested.get("state")
        if not isinstance(steps, list):
            nested_items = nested.get("items")
            steps = (
                nested_items
                if isinstance(nested_items, list)
                else nested.get("steps")
            )

    header = f"- {_trace(event_id)}"
    if status is not None:
        header += f" status={_inline_dynamic(_as_text(status))}"
    if isinstance(steps, list) and steps:
        lines = [header]
        for number, step in enumerate(steps, start=1):
            if isinstance(step, dict):
                step_text = _pick_text(step) or _compact_json(step, 200)
            else:
                step_text = _as_text(step)
            lines.append(f"  {number}. {_inline_dynamic(step_text)}")
        if text:
            lines.append(f"  summary: {_inline_dynamic(text)}")
        return lines
    if text:
        return [f"{header} text={_inline_dynamic(text)}"]
    return [f"{header} data={_compact_json(data, 800)}"]


def _describe_file_change(event: dict[str, Any], index: int) -> str:
    data = _data(event)
    nested = data.get("file_change")
    fields = dict(data)
    if isinstance(nested, dict):
        fields.update(nested)
    path = ""
    for key in ("path", "file", "file_path"):
        value = fields.get(key)
        if isinstance(value, str) and value:
            path = value
            break
    plus = _number(fields.get("plus", fields.get("additions", 0)))
    minus = _number(fields.get("minus", fields.get("deletions", 0)))
    operation = fields.get("operation")
    line = f"- {_trace(_event_id(event, index))} path={_inline_dynamic(path) or '(unknown)'}"
    if isinstance(operation, str) and operation:
        line += f" operation={_inline_dynamic(operation)}"
    line += f" +{plus} -{minus}"
    return line


def _describe_tool_call(event: dict[str, Any], index: int) -> str:
    data = _data(event)
    name = _extract_tool_name(data) or "unknown"
    args = _summarize_args(_extract_args(data))
    return f"- {_trace(_event_id(event, index))} {name} args={args}"


def _describe_truncated_results(
    events: list[dict[str, Any]],
    *,
    triggered: bool,
    cutoff: int,
    max_tool_chars: int,
) -> list[str]:
    if not triggered:
        return []
    lines: list[str] = []
    for index, event in enumerate(events):
        if index >= cutoff or event.get("type") != "tool.result":
            continue
        data = _data(event)
        content = _tool_result_content(data)
        if len(content) <= max_tool_chars:
            continue
        call_id = _extract_call_id(data) or "(unknown)"
        lines.append(
            f"- {_trace(_event_id(event, index))} tool_call_id={call_id} "
            f"original_chars={len(content)} shown_chars={max_tool_chars}"
        )
    return lines


def _boundary_index(
    events: list[dict[str, Any]],
    rebuild_after_seq: int | None,
    keep_recent_turns: int = 1,
) -> int:
    """Index of the first event that belongs to the new trajectory.

    The handoff summary covers everything before this point; only events at or
    after it are replayed as messages.  The boundary is anchored at a
    model-visible ``user.message`` so recent turns (including the active
    instruction and its tail) replay verbatim instead of living only in the
    bounded summary.  Up to ``keep_recent_turns`` recent turns are kept, but
    when compaction is triggered at least one older turn stays in the summary
    so the projection still reduces old history.  This also covers mid-run
    recompaction, where the previous compaction point can precede the active
    user message.

    ``rebuild_after_seq`` remains a fallback for histories that contain no
    model-visible user message at all.
    """

    user_indexes = [
        index for index, event in enumerate(events)
        if _is_visible_user_message(event)
    ]
    if user_indexes:
        recent = max(1, int(keep_recent_turns))
        keep = min(recent, len(user_indexes) - 1) if len(user_indexes) > 1 else 1
        boundary = user_indexes[max(0, len(user_indexes) - max(1, keep))]
        # A single long user turn (tool loop) has no later user.message to
        # anchor the boundary.  Move it inside the active turn, keeping the
        # last ``recent`` assistant/tool groups verbatim; everything older is
        # folded into the summary together with earlier turns.  The active
        # user message itself is preserved by ``compact_events``.
        active_user = user_indexes[-1]
        group_starts = [
            index for index in range(active_user + 1, len(events))
            if events[index].get("type") == "assistant.message"
        ]
        if len(group_starts) > recent:
            boundary = max(boundary, group_starts[len(group_starts) - recent])
        return boundary

    if rebuild_after_seq is None:
        return len(events)
    for index, event in enumerate(events):
        seq = event.get("seq")
        if isinstance(seq, int) and seq > rebuild_after_seq:
            return index
    return len(events)


def _user_requirements(events: list[dict[str, Any]], *, include_text: bool = False) -> list[str]:
    """Every real user turn by trace id; raw text only for transient rewrites."""

    rows: list[str] = []
    for index, event in enumerate(events):
        if not _is_user_requirement(event):
            continue
        data = _data(event)
        text = data.get("text")
        text_value = text if isinstance(text, str) else ""
        images = data.get("images")
        has_images = isinstance(images, list) and any(
            isinstance(path, str) and path for path in images
        )
        row = f"- {_trace(_event_id(event, index))} user.message"
        if include_text:
            if text_value:
                row += " " + text_value
        else:
            row += " (original text archived; read_history)"
        if has_images:
            for path in images:
                if isinstance(path, str) and path:
                    row += f"\n  [Image reference] {json.dumps(path, ensure_ascii=True)}"
        rows.append(row)
    return rows


def _synthetic_user_messages(
    events: list[dict[str, Any]], *, include_text: bool = False,
) -> list[str]:
    """Trace pointers for synthetic/injected user events (not requirements)."""

    rows: list[str] = []
    for index, event in enumerate(events):
        if not _is_synthetic_user_message(event):
            continue
        data = _data(event)
        text = data.get("text")
        text_value = text if isinstance(text, str) else ""
        if not text_value:
            continue
        row = (
            f"- {_trace(_event_id(event, index))} user.message "
            "(synthetic/injected; not a user requirement)"
        )
        if include_text:
            row += ": " + text_value
        else:
            row += "; original text archived; read_history"
        rows.append(row)
    return rows


def _assistant_conclusions(
    events: list[dict[str, Any]], *, include_text: bool = False,
) -> list[str]:
    """Every assistant message by trace id and metadata, text only transiently."""

    rows: list[str] = []
    for index, event in enumerate(events):
        if event.get("type") != "assistant.message":
            continue
        data = _data(event)
        text = data.get("text")
        text_value = text if isinstance(text, str) else ""
        call_refs: list[str] = []
        raw_calls = data.get("tool_calls")
        if isinstance(raw_calls, list):
            for call in raw_calls:
                if not isinstance(call, dict):
                    continue
                function = call.get("function")
                name = function.get("name") if isinstance(function, dict) else None
                call_id = call.get("id")
                ref = ":".join(
                    part for part in (
                        str(call_id) if call_id else "",
                        str(name) if name else "",
                    ) if part
                )
                if ref:
                    call_refs.append(ref)
        meta_parts: list[str] = []
        if call_refs:
            meta_parts.append("tool_calls=" + ",".join(call_refs))
        thinking_ms = data.get("thinking_ms")
        if isinstance(thinking_ms, int) and thinking_ms > 0:
            meta_parts.append(f"thinking_ms={thinking_ms}")
        row = f"- {_trace(_event_id(event, index))} assistant.message:"
        if include_text and text_value:
            row += " " + text_value
        elif text_value:
            row += " (original text archived; read_history)"
        if meta_parts:
            # 永久区保留可读结论、工具调用引用与思考时长；整份 provider_state /
            # reasoning / usage 等大字段不重复塞进摘要，原文由事件 ID 的 trace
            # 指针通过 read_history 回读，避免压缩后摘要被元数据撑大。
            row += "\n  meta=" + " ".join(meta_parts)
        rows.append(row)
    return rows


def _experience(
    events: list[dict[str, Any]],
    *,
    include_text: bool = False,
    max_rows: int = 20,
    snippet: int = 140,
) -> list[str]:
    """Tool outcomes with trace pointers.

    Only transient rewrite digests carry a short outcome snippet; persisted
    deterministic summaries keep trace/status/name metadata and read the
    original output back via ``read_history``.
    """

    rows: list[str] = []
    for index, event in enumerate(events):
        if event.get("type") != "tool.result":
            continue
        data = _data(event)
        name = _extract_tool_name(data) or "unknown"
        content = data.get("content")
        if not isinstance(content, str):
            content = _json_text(content)
        if include_text:
            text = " ".join(content.split())[:snippet]
            if data.get("is_error"):
                text = "ERROR: " + text
            rows.append(f"- {_trace(_event_id(event, index))} {name}: {text}")
        else:
            status = " error" if data.get("is_error") else ""
            rows.append(
                f"- {_trace(_event_id(event, index))} {name}{status} "
                "(output archived; read_history)"
            )
    return rows[-max_rows:]


def _build_summary(
    events: list[dict[str, Any]],
    *,
    triggered: bool,
    cutoff: int,
    before_tokens: int,
    max_tool_chars: int,
    include_message_text: bool = False,
) -> str:
    if not triggered:
        return ""

    file_changes = [
        _describe_file_change(event, index)
        for index, event in enumerate(events)
        if event.get("type") == "file.changed"
    ]
    tool_calls = [
        _describe_tool_call(event, index)
        for index, event in enumerate(events)
        if event.get("type") == "tool.call"
    ]
    runtime_events = [
        f"- {_trace(_event_id(event, index))} {event.get('type')} "
        f"{_compact_json(_data(event))}"
        for index, event in enumerate(events)
        if event.get("type") not in _HANDLED_EVENT_TYPES
        and event.get("type") not in _SUMMARY_OMIT_EVENT_TYPES
    ]
    # PRD §4：轨迹里要保留"模型思考时长"。此前完全没进摘要（审计 P0-4）。
    thinking = [
        f"- step {_data(event).get('step')}: "
        f"{int(_data(event).get('thinking_ms') or 0)} ms "
        f"{_trace(_event_id(event, index))}"
        for index, event in enumerate(events)
        if event.get("type") == "assistant.message"
        and isinstance(_data(event).get("thinking_ms"), int)
        and _data(event).get("thinking_ms") > 0
    ]
    truncated = _describe_truncated_results(
        events,
        triggered=triggered,
        cutoff=cutoff,
        max_tool_chars=max_tool_chars,
    )

    def section(title: str, rows: list[str]) -> list[str]:
        return [f"## {title}", *(rows or ["- (none)"]), ""]

    lines = [
        "# Session handoff (requirements / experience / state)",
        f"events={len(events)} compacted_region={max(0, min(cutoff, len(events)))} "
        f"before_tokens={before_tokens} threshold_applied={triggered}",
        (
            f"permanent_zone={len([e for e in events if e.get('type') in PERMANENT_EVENT_TYPES])} "
            + (
                "user/assistant events included transiently for summary rewrite; "
                if include_message_text
                else "user/assistant event text archived; trace pointers only; "
            )
            + f"pinned_in_summary={len([e for e in events if e.get('type') in PINNED_IN_SUMMARY_TYPES])} "
            "(goal/plan/file-change fields)"
        ),
        "",
        *section(
            SUMMARY_SECTION_HEADINGS[0],
            _assistant_conclusions(events, include_text=include_message_text),
        ),
        *section(SUMMARY_SECTION_HEADINGS[1], file_changes),
        *section(
            SUMMARY_SECTION_HEADINGS[2],
            [
                *_describe_goal(_latest_event(events, "goal.updated")),
                *_describe_plan(_latest_event(events, "plan.updated")),
            ],
        ),
        *section(
            SUMMARY_SECTION_HEADINGS[3],
            [
                *_user_requirements(events, include_text=include_message_text),
                *_synthetic_user_messages(events, include_text=include_message_text),
                *_experience(events, include_text=include_message_text),
                *runtime_events,
                *truncated,
            ],
        ),
        *section(
            SUMMARY_SECTION_HEADINGS[4],
            [*tool_calls, *thinking],
        ),
    ]
    return "\n".join(lines).rstrip() + "\n"


# -- public API -----------------------------------------------------------


def _recent_cutoff(events: list[dict[str, Any]], keep_recent_turns: int) -> int:
    if keep_recent_turns <= 0:
        return len(events)
    user_indexes = [
        index for index, event in enumerate(events)
        if _is_visible_user_message(event)
    ]
    if not user_indexes:
        return len(events)
    start = max(0, len(user_indexes) - keep_recent_turns)
    return user_indexes[start]


def _generated_text(messages: list[dict[str, Any]], summary: str) -> str:
    parts = [_json_text(message) for message in messages]
    if summary:
        parts.append(summary)
    return "\n".join(parts)


def compact_events(
    events: list[dict],
    *,
    context_limit: int,
    threshold: float = 0.75,
    keep_recent_turns: int = 4,
    max_tool_chars: int = 800,
    before_tokens: int | None = None,
    measure_after: bool = True,
    rebuild_after_seq: int | None = None,
) -> CompactionResult:
    """Project an append-only event list into the next model context.

    ``events`` is read-only: the list and every nested payload are left
    untouched.  Calling this function twice with the same arguments produces
    byte-identical messages and summary.
    """

    max_tool_chars = max(0, int(max_tool_chars))
    keep_recent_turns = max(0, int(keep_recent_turns))

    if before_tokens is None:
        before_tokens = estimate_tokens(
            "\n".join(_json_text(_data(event)) for event in events)
        )
    cutoff = _recent_cutoff(events, keep_recent_turns)
    triggered = before_tokens >= threshold * context_limit

    if triggered:
        # 新上下文机制：摘要只覆盖边界之前的旧历史；边界固定在最后一条
        # 模型可见 user.message，该消息及之后的事件原文进入模型上下文，
        # 避免当前长指令只存在于被截断的摘要里。
        boundary = _boundary_index(events, rebuild_after_seq, keep_recent_turns)
        visible_users = [
            index for index, event in enumerate(events)
            if _is_visible_user_message(event)
        ]
        active_user_index = visible_users[-1] if visible_users else None
        active_user_dropped = (
            active_user_index is not None
            and active_user_index < boundary
        )
        # goal/plan/file 状态事件不进入消息投影；若它们发生在边界之后，
        # 仍须纳入摘要，否则会在投影里完全消失。
        summary_events = events[:boundary] + [
            event
            for event in events[boundary:]
            if event.get("type") in PINNED_IN_SUMMARY_TYPES
        ]
        if rebuild_after_seq is not None:
            summary_events = [
                event for event in summary_events
                if (
                    event.get("type") not in ("goal.updated", "plan.updated")
                    and (
                        not isinstance(event.get("seq"), int)
                        or event["seq"] > rebuild_after_seq
                    )
                )
            ]
            # 增量重建只重放上次边界之后的轨迹，但当前 goal/plan 是 pinned
            # 状态，不能因发生在旧边界之前就从确定性摘要中消失。
            for kind in ("goal.updated", "plan.updated"):
                latest = next(
                    (event for event in reversed(events) if event.get("type") == kind),
                    None,
                )
                if latest is not None and not any(
                    event is latest for event in summary_events
                ):
                    summary_events.append(latest)
        messages: list[dict[str, Any]] = []
        if active_user_dropped:
            # The boundary is inside the active turn; keep the current user
            # message (and its image references) ahead of the replayed tail.
            messages = _build_messages(
                events[active_user_index:active_user_index + 1],
                triggered=False,
                cutoff=1,
                max_tool_chars=max_tool_chars,
            )
        messages.extend(_build_messages(
            events[boundary:],
            triggered=False,
            cutoff=len(events) - boundary,
            max_tool_chars=max_tool_chars,
        ))
        boundary_seq = None
        if boundary < len(events):
            raw_seq = events[boundary].get("seq")
            if isinstance(raw_seq, int):
                boundary_seq = raw_seq
        summary = _build_summary(
            summary_events,
            triggered=True,
            cutoff=len(summary_events),
            before_tokens=before_tokens,
            max_tool_chars=max_tool_chars,
        )
        kept_event_ids: list[str] = []
        compacted_event_ids: list[str] = []
        for index, event in enumerate(events):
            event_id = _event_id(event, index)
            if index >= boundary or (
                active_user_dropped and index == active_user_index
            ):
                kept_event_ids.append(event_id)
            else:
                compacted_event_ids.append(event_id)
        active_user_event_id = (
            _event_id(events[active_user_index], active_user_index)
            if active_user_dropped and active_user_index is not None
            else None
        )
    else:
        messages = _build_messages(
            events,
            triggered=False,
            cutoff=len(events),
            max_tool_chars=max_tool_chars,
        )
        summary = ""
        kept_event_ids = [
            _event_id(event, index) for index, event in enumerate(events)
        ]
        compacted_event_ids = []
        boundary_seq = None
        active_user_event_id = None

    # 未触发压缩时 after_tokens 只有压缩事件会用到；调用方给出 measure_after=False
    # 时跳过整段文本重扫（237k 字符在本机约 50ms）。
    after_tokens = (
        estimate_tokens(_generated_text(messages, summary)) if measure_after else before_tokens
    )
    permanent_ids = [
        _event_id(event, index)
        for index, event in enumerate(events)
        if event.get("type") in PERMANENT_EVENT_TYPES
    ]
    return CompactionResult(
        triggered=triggered,
        messages=messages,
        summary=summary,
        kept_event_ids=kept_event_ids,
        compacted_event_ids=compacted_event_ids,
        permanent_event_ids=permanent_ids,
        before_tokens=before_tokens,
        after_tokens=after_tokens,
        threshold=threshold,
        boundary_seq=boundary_seq,
        active_user_event_id=active_user_event_id,
    )


def summarize_trajectory(events: list[dict[str, Any]], *, max_tool_chars: int = 800) -> str:
    """Bounded transient digest of an arbitrary event slice, with raw text.

    Used as the new-trajectory input to the model summary rewrite.  Unlike
    ``compact_events``' handoff (which intentionally stops before the active
    user message and never persists message text), this helper is called only
    for the events being compacted/rewritten now and renders them so current
    preferences and work reach the model once.  The result is never persisted
    as the fallback summary.
    """

    return _build_summary(
        events,
        triggered=True,
        cutoff=len(events),
        before_tokens=0,
        max_tool_chars=max(0, int(max_tool_chars)),
        include_message_text=True,
    )


__all__ = [
    "CompactionResult",
    "compact_events",
    "estimate_tokens",
    "summarize_trajectory",
]
