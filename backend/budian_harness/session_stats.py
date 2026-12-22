"""Session statistics projected from the append-only event log.

The HTTP endpoint, the ``/context`` slash command and (potentially) other
callers all need the same arithmetic.  Keeping it in a pure module makes the
contract testable without a provider or a running runtime.

Design rules:

* Tokens come from recorded ``usage`` only.  Nothing is estimated here, and a
  provider that reports nothing contributes nothing.
* ``run.completed.usage`` is the authoritative per-run total.  When a run has
  no such usage (interrupted/crashed) the per-step ``assistant.message.usage``
  events are summed instead; they are never added on top of the run total.
* Cache hits accept every shape the providers already normalise into:
  ``prompt_tokens_details.cached_tokens``, ``prompt_cache_hit_tokens`` and
  OpenCode Go's ``opencode.tokens.cache_read``.
* ``cache_hit_rate`` is the whole-session ratio: total cached input tokens /
  total input tokens (never the latest context size as denominator).
* ``tokens_per_second`` uses only the measured output phase of each model
  step: ``assistant.message.generation_ms`` from the first output token to the
  last output token, divided into that step's output tokens
  (``completion_tokens``, which includes reasoning/thinking tokens).  Queue/TTFT
  before the first token and tool execution between steps are excluded; steps
  without timing (legacy/non-streamed logs) contribute neither output tokens
  nor time, so there is no tool-inclusive fallback.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

__all__ = [
    "StatsAccumulator",
    "collect_session_stats",
    "format_duration",
    "format_tokens",
]


def _as_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    return 0


def _as_generation_ms(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _first_int(*values: Any) -> int:
    """First numeric candidate, including an explicit 0.

    Providers disagree on where cached tokens live; an explicit 0 in one field
    must not hide a real value in the next one, so prefer the first *present*
    numeric field rather than the first truthy one.
    """

    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        return int(value)
    return 0


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _diff_ms(start: datetime | None, end: datetime | None) -> int:
    if start is None or end is None:
        return 0
    try:
        return max(0, int((end - start).total_seconds() * 1000))
    except TypeError:  # naive vs aware timestamps in old rows
        return 0


def _usage_numbers(usage: dict[str, Any]) -> dict[str, Any]:
    """Normalise one usage dict into counters used by the panel."""

    input_tokens = _as_int(usage.get("prompt_tokens"))
    output_tokens = _as_int(usage.get("completion_tokens"))
    prompt_details = _as_dict(usage.get("prompt_tokens_details"))
    completion_details = _as_dict(usage.get("completion_tokens_details"))
    opencode_tokens = _as_dict(_as_dict(usage.get("opencode")).get("tokens"))
    cached_tokens = _first_int(
        prompt_details.get("cached_tokens"),
        usage.get("prompt_cache_hit_tokens"),
        opencode_tokens.get("cache_read"),
    )
    reasoning_tokens = _as_int(completion_details.get("reasoning_tokens"))
    # 与 store.py 的本地用量口径一致：显式非负整数 total_tokens 优先；
    # 缺失或无效时才由 input+output 推导。
    explicit_total = usage.get("total_tokens")
    if type(explicit_total) is int and explicit_total >= 0:
        total_tokens = explicit_total
    else:
        total_tokens = input_tokens + output_tokens
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "reasoning_tokens": reasoning_tokens,
        "total_tokens": total_tokens,
    }


def _has_explicit_total(usage: dict[str, Any]) -> bool:
    total = usage.get("total_tokens")
    return type(total) is int and total >= 0


def _valid_usage_numbers(usage: Any) -> dict[str, Any] | None:
    """Accept the same usage shapes as ``store._local_token_usage_records``."""

    if not isinstance(usage, dict) or usage.get("billing_source") == "mock":
        return None
    if _has_explicit_total(usage):
        return _usage_numbers(usage)
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if (
        type(prompt) is not int
        or type(completion) is not int
        or prompt < 0
        or completion < 0
    ):
        return None
    return _usage_numbers(usage)


def _has_usage_breakdown(usage: dict[str, Any]) -> bool:
    if any(
        isinstance(usage.get(key), (int, float))
        and not isinstance(usage.get(key), bool)
        for key in (
            "prompt_tokens", "completion_tokens",
        )
    ):
        return True
    return bool(
        _as_dict(usage.get("prompt_tokens_details"))
        or _as_dict(usage.get("completion_tokens_details"))
        or "prompt_cache_hit_tokens" in usage
        or "opencode" in usage
    )


def _has_usage(usage: dict[str, Any]) -> bool:
    return _valid_usage_numbers(usage) is not None


def _merge_counts(target: dict[str, Any], numbers: dict[str, Any]) -> None:
    for key, value in numbers.items():
        target[key] = target.get(key, 0) + int(value)


class StatsAccumulator:
    """Incrementally fold appended events into the stats contract.

    The event log is append-only, so the panel can keep one accumulator per
    session and only feed the new tail.  A full scan of 20k events costs
    ~150 ms; the UI polls this endpoint every 3 s while the panel is open, so
    the tail-only path matters for long sessions.

    ``last_seq`` is the highest event seq seen.  Callers must rebuild from
    scratch when the store no longer lines up with it (log truncated/replaced).
    """

    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.orphan_counts: dict[str, Any] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
        }
        self.tool_calls = 0
        self.compactions = 0
        self.files: set[str] = set()
        self.first_time: datetime | None = None
        self.last_time: datetime | None = None
        self.latest_context: tuple[datetime | None, dict[str, Any]] | None = None
        self.last_seq = 0
        self._seen = 0

    def feed(self, events: Iterable[dict[str, Any]]) -> None:
        for event in events:
            if not isinstance(event, dict):
                continue
            index = self._seen
            self._seen += 1
            seq = event.get("seq")
            if isinstance(seq, int) and not isinstance(seq, bool) and seq > self.last_seq:
                self.last_seq = seq
            event_type = event.get("type")
            data = _as_dict(event.get("data"))
            created = _parse_time(event.get("created_at"))
            if created is not None:
                self.first_time = created if self.first_time is None or created < self.first_time else self.first_time
                self.last_time = created if self.last_time is None or created > self.last_time else self.last_time

            run_id = data.get("run_id")
            run = None
            if isinstance(run_id, str) and run_id.strip():
                run = self.runs.setdefault(run_id, {
                    "started_at": None,
                    "completed_at": None,
                    "duration_ms": None,
                    "usage": {},
                    "has_run_usage": False,
                    "step_usage": {},
                    "step_generation_ms": {},
                    "step_counts": {
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cached_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_tokens": 0,
                    },
                })

            if event_type == "run.started" and run is not None:
                if created is not None and run["started_at"] is None:
                    run["started_at"] = created
            elif event_type == "run.completed" and run is not None:
                if created is not None:
                    run["completed_at"] = created
                duration = data.get("duration_ms")
                if isinstance(duration, (int, float)) and not isinstance(duration, bool):
                    run["duration_ms"] = max(0, int(duration))
                usage = data.get("usage")
                if _has_usage(usage):
                    run["usage"] = usage
                    run["has_run_usage"] = True
            elif event_type == "assistant.message":
                usage = data.get("usage")
                step = data.get("step")
                generation_ms = _as_generation_ms(data.get("generation_ms"))
                numbers = _valid_usage_numbers(usage)
                if (
                    run is not None
                    and type(step) is int
                    and step >= 1
                    and numbers is not None
                ):
                    key = ("step", step)
                    previous = run["step_usage"].get(key)
                    if previous is None:
                        run["step_usage"][key] = usage
                        _merge_counts(run["step_counts"], numbers)
                        if generation_ms:
                            run["step_generation_ms"][key] = generation_ms
                    elif (
                        _has_explicit_total(usage)
                        and not _has_explicit_total(previous)
                    ):
                        # 与 store 本地用量一致：显式 total 可替换先到的
                        # fallback；其余重复记录不覆盖、不重复计数。
                        previous_numbers = _valid_usage_numbers(previous)
                        if previous_numbers is not None:
                            _sub_counts(run["step_counts"], previous_numbers)
                        run["step_usage"][key] = usage
                        _merge_counts(run["step_counts"], numbers)
                        if generation_ms:
                            run["step_generation_ms"][key] = generation_ms
                        else:
                            run["step_generation_ms"].pop(key, None)
            elif event_type == "tool.call":
                self.tool_calls += 1
            elif event_type == "context.compacted":
                self.compactions += 1
            elif event_type == "file.changed":
                path = data.get("path") or data.get("file")
                if isinstance(path, str) and path.strip():
                    self.files.add(path.strip())
            elif event_type == "context.updated":
                self.latest_context = (created, data)

    def result(
        self,
        *,
        model_contexts: dict[str, int] | None = None,
        compact_threshold: float = 0.75,
        session_model: str | None = None,
        default_model: str | None = None,
    ) -> dict[str, Any]:
        model_contexts = model_contexts or {}
        total_counts: dict[str, Any] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
        }
        measured_duration = 0
        measured_any = False
        for run in self.runs.values():
            if run["has_run_usage"]:
                numbers = _usage_numbers(run["usage"])
                if _has_usage_breakdown(run["usage"]):
                    _merge_counts(total_counts, numbers)
                else:
                    # 运行级 usage 只有 total_tokens 时，用步级明细补 input/output，
                    # 但总数仍以运行级权威总数为准。
                    step_counts = run["step_counts"]
                    _merge_counts(total_counts, step_counts)
                    total_counts["total_tokens"] += int(numbers["total_tokens"]) - int(
                        step_counts.get("total_tokens", 0)
                    )
            else:
                _merge_counts(total_counts, run["step_counts"])
            if run["duration_ms"] is not None:
                measured_duration += run["duration_ms"]
                measured_any = True
            elif run["started_at"] is not None and run["completed_at"] is not None:
                measured_duration += _diff_ms(run["started_at"], run["completed_at"])
                measured_any = True
        _merge_counts(total_counts, self.orphan_counts)

        # Fallback for legacy/partial logs with no completed run duration: the
        # span between the first and last event is the best evidence available.
        if not measured_any:
            duration_ms = _diff_ms(self.first_time, self.last_time)
        else:
            duration_ms = measured_duration

        input_tokens = int(total_counts["input_tokens"])
        output_tokens = int(total_counts["output_tokens"])
        total_tokens = int(total_counts["total_tokens"])
        cached_tokens = int(total_counts["cached_tokens"])
        reasoning_tokens = int(total_counts["reasoning_tokens"])
        cache_hit_rate = round(cached_tokens / input_tokens, 4) if input_tokens else 0.0
        timed_output_tokens = 0
        generation_ms_total = 0
        for run in self.runs.values():
            for key, generation_ms in run["step_generation_ms"].items():
                usage = run["step_usage"].get(key)
                numbers = _valid_usage_numbers(usage)
                if (
                    numbers is None
                    or generation_ms <= 0
                    or int(numbers["output_tokens"]) <= 0
                ):
                    continue
                timed_output_tokens += int(numbers["output_tokens"])
                generation_ms_total += int(generation_ms)
        tokens_per_second = (
            round(timed_output_tokens / (generation_ms_total / 1000), 2)
            if generation_ms_total > 0 else 0.0
        )

        model = session_model or default_model
        context: dict[str, Any] = {
            "used_tokens": 0,
            "limit": 0,
            "percent": 0.0,
        }
        if self.latest_context is not None:
            context_data = self.latest_context[1]
            context_model = context_data.get("model")
            if isinstance(context_model, str) and context_model:
                model = context_model
            used = _as_int(context_data.get("used_tokens"))
            limit = _as_int(context_data.get("context_limit") or context_data.get("limit"))
            if not limit and model:
                limit = _as_int(model_contexts.get(model))
            percent = context_data.get("percent")
            if not isinstance(percent, (int, float)) or isinstance(percent, bool):
                percent = (used / limit) if limit else 0.0
            context = {
                "used_tokens": int(used),
                "limit": int(limit),
                "percent": round(float(percent), 4),
            }

        return {
            "model": model or None,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "cached_tokens": cached_tokens,
            "cache_hit_rate": cache_hit_rate,
            "reasoning_tokens": reasoning_tokens,
            "duration_ms": int(duration_ms),
            "generation_ms": int(generation_ms_total),
            "steps": int(self.tool_calls),
            "files_changed": len(self.files),
            "files": sorted(self.files),
            "tokens_per_second": tokens_per_second,
            "runs": len(self.runs),
            "compactions": self.compactions,
            "compact_threshold": float(compact_threshold),
            "context": context,
        }


def _sub_counts(target: dict[str, Any], numbers: dict[str, Any]) -> None:
    for key, value in numbers.items():
        target[key] = target.get(key, 0) - int(value)


def collect_session_stats(
    events: Iterable[dict[str, Any]],
    *,
    model_contexts: dict[str, int] | None = None,
    compact_threshold: float = 0.75,
    session_model: str | None = None,
    default_model: str | None = None,
) -> dict[str, Any]:
    """Aggregate one session's events into the stats-panel contract."""

    accumulator = StatsAccumulator()
    accumulator.feed(events)
    return accumulator.result(
        model_contexts=model_contexts,
        compact_threshold=compact_threshold,
        session_model=session_model,
        default_model=default_model,
    )


def format_tokens(value: Any) -> str:
    """Compact token count: 999, 372K, 1M, 369.56M."""

    number = max(0, _as_int(value))
    units = ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K"))
    for index, (divisor, suffix) in enumerate(units):
        if number < divisor:
            continue
        scaled = round(number / divisor, 2)
        # 999_999 / 1000 rounds to 1000K; promote it to 1M instead.
        if scaled >= 1000 and index > 0:
            divisor, suffix = units[index - 1]
            scaled = round(number / divisor, 2)
        text = f"{scaled:.2f}".rstrip("0").rstrip(".")
        return f"{text}{suffix}"
    return str(number)


def format_duration(value: Any) -> str:
    """``mm:ss`` under an hour, ``h:mm:ss`` above it (e.g. 48:21)."""

    milliseconds = max(0, _as_int(value))
    seconds = milliseconds // 1000
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"
