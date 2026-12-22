from __future__ import annotations

from budian_harness.session_stats import collect_session_stats, format_duration, format_tokens


def _event(kind: str, data: dict, created: str = "2026-12-13T10:00:00.000Z", event_id: str = "evt") -> dict:
    return {"id": event_id, "type": kind, "data": data, "created_at": created}


def test_empty_session_stats():
    stats = collect_session_stats([])
    assert stats["input_tokens"] == 0
    assert stats["output_tokens"] == 0
    assert stats["cache_hit_rate"] == 0
    assert stats["steps"] == 0
    assert stats["files_changed"] == 0
    assert stats["context"]["used_tokens"] == 0
    assert stats["context"]["limit"] == 0


def test_usage_prefers_run_total_and_ignores_step_double_count():
    stats = collect_session_stats([
        _event("run.started", {"run_id": "r1"}),
        _event("assistant.message", {"run_id": "r1", "step": 1, "usage": {
            "prompt_tokens": 100, "completion_tokens": 20,
            "prompt_tokens_details": {"cached_tokens": 80},
        }, "generation_ms": 1000}),
        _event("run.completed", {"run_id": "r1", "duration_ms": 2000, "usage": {
            "prompt_tokens": 150, "completion_tokens": 30,
            "prompt_tokens_details": {"cached_tokens": 120},
            "completion_tokens_details": {"reasoning_tokens": 5},
        }}),
    ])
    assert stats["input_tokens"] == 150
    assert stats["output_tokens"] == 30
    assert stats["total_tokens"] == 180
    assert stats["reasoning_tokens"] == 5
    assert stats["cache_hit_rate"] == 0.8
    # 速度分母只量该步的生成区间；numerator 是带计时的步输出 (20)，不是
    # run 级权威总数 (30)，也不使用整轮 2s 的 duration_ms。
    assert stats["generation_ms"] == 1000
    assert stats["tokens_per_second"] == 20.0


def test_step_usage_is_summed_when_run_usage_missing():
    stats = collect_session_stats([
        _event("run.started", {"run_id": "r2"}),
        _event("assistant.message", {"run_id": "r2", "step": 1, "usage": {"prompt_tokens": 10, "completion_tokens": 2}, "generation_ms": 1000}),
        _event("assistant.message", {"run_id": "r2", "step": 2, "usage": {"prompt_tokens": 20, "completion_tokens": 3}, "generation_ms": 3000}),
        _event("run.completed", {"run_id": "r2", "duration_ms": 1000}),
    ])
    assert stats["input_tokens"] == 30
    assert stats["output_tokens"] == 5
    assert stats["generation_ms"] == 4000
    assert stats["tokens_per_second"] == 1.25


def test_steps_files_and_context():
    stats = collect_session_stats([
        _event("tool.call", {"tool_call_id": "c1"}),
        _event("tool.call", {"tool_call_id": "c2"}),
        _event("file.changed", {"path": "a.py"}),
        _event("file.changed", {"path": "a.py"}),
        _event("file.changed", {"path": "b.py"}),
        _event("context.updated", {"used_tokens": 372_000, "context_limit": 1_000_000, "percent": 0.372}),
    ])
    assert stats["steps"] == 2
    assert stats["files_changed"] == 2
    context = stats["context"]
    assert context["used_tokens"] == 372_000
    assert context["limit"] == 1_000_000
    assert context["percent"] == 0.372


def test_cache_hit_rate_accepts_provider_shapes():
    stats = collect_session_stats([
        _event("assistant.message", {"usage": {"prompt_tokens": 100, "completion_tokens": 5,
                                               "prompt_cache_hit_tokens": 60},
                                        "run_id": "r_cache", "step": 1}, event_id="e1"),
        _event("assistant.message", {"usage": {"prompt_tokens": 100, "completion_tokens": 5,
                                               "opencode": {"tokens": {"cache_read": 40}}},
                                        "run_id": "r_cache", "step": 2}, event_id="e2"),
    ])
    assert stats["cached_tokens"] == 100
    assert stats["cache_hit_rate"] == 0.5
    # 没有 generation_ms 的旧日志不拿整轮/工具耗时兜底。
    assert stats["generation_ms"] == 0
    assert stats["tokens_per_second"] == 0.0


def test_cache_hit_rate_uses_all_session_input_tokens():
    stats = collect_session_stats([
        _event("run.started", {"run_id": "r1"}),
        _event("assistant.message", {
            "run_id": "r1", "step": 1, "generation_ms": 1000,
            "usage": {
                "prompt_tokens": 100, "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 60},
            },
        }),
        _event("run.completed", {"run_id": "r1", "duration_ms": 9000, "usage": {
            "prompt_tokens": 100, "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 60},
        }}),
        _event("run.started", {"run_id": "r2"}),
        _event("assistant.message", {
            "run_id": "r2", "step": 1, "generation_ms": 2000,
            "usage": {
                "prompt_tokens": 300, "completion_tokens": 20,
                "prompt_tokens_details": {"cached_tokens": 30},
            },
        }),
        _event("run.completed", {"run_id": "r2", "duration_ms": 9000, "usage": {
            "prompt_tokens": 300, "completion_tokens": 20,
            "prompt_tokens_details": {"cached_tokens": 30},
        }}),
    ])
    assert stats["input_tokens"] == 400
    assert stats["cached_tokens"] == 90
    assert stats["cache_hit_rate"] == 0.225
    assert stats["generation_ms"] == 3000
    assert stats["tokens_per_second"] == 10.0


def test_output_speed_excludes_queue_tools_and_unmeasured_steps():
    stats = collect_session_stats([
        _event("run.started", {"run_id": "r1"}),
        _event("assistant.message", {
            "run_id": "r1", "step": 1, "generation_ms": 1000,
            "usage": {"prompt_tokens": 1000, "completion_tokens": 20},
        }),
        _event("tool.call", {"run_id": "r1", "tool_call_id": "c1"}),
        _event("assistant.message", {
            "run_id": "r1", "step": 2, "generation_ms": 3000,
            "usage": {
                "prompt_tokens": 2000, "completion_tokens": 60,
                # completion_tokens 已包含思考 token，速度分子直接用总数。
                "completion_tokens_details": {"reasoning_tokens": 40},
            },
        }),
        # 旧日志/非流式单块没有生成区间：不计时，也不把它混进有计时的样本。
        _event("assistant.message", {
            "run_id": "r1", "step": 3,
            "usage": {"prompt_tokens": 3000, "completion_tokens": 100},
        }),
        _event("run.completed", {"run_id": "r1", "duration_ms": 60000, "usage": {
            "prompt_tokens": 6000, "completion_tokens": 180,
            "prompt_tokens_details": {"cached_tokens": 0},
        }}),
    ])
    assert stats["output_tokens"] == 180
    assert stats["generation_ms"] == 4000
    # 只算两步带计时的 20+60 输出 / 4s；整轮 60s 与工具等待都不参与。
    assert stats["tokens_per_second"] == 20.0


def test_duration_falls_back_to_event_span():
    stats = collect_session_stats([
        _event("tool.call", {}, created="2026-12-13T10:00:00.000Z"),
        _event("tool.call", {}, created="2026-12-13T10:00:03.000Z"),
    ])
    assert stats["duration_ms"] == 3000


def test_formatters():
    assert format_duration(48 * 60_000 + 21_000) == "48:21"
    assert format_tokens(369_560_000) == "369.56M"
    assert format_tokens(1_500) == "1.5K"


def _incremental_log() -> list[dict]:
    """一段带 step 去重、孤儿 usage、压缩、文件与上下文事件的真实形状日志。"""

    return [
        _event("run.started", {"run_id": "r1"}, "2026-12-13T10:00:00.000Z", "e1"),
        _event("assistant.message", {"run_id": "r1", "step": 1, "usage": {
            "prompt_tokens": 100, "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 60},
        }, "generation_ms": 1000}, "2026-12-13T10:00:01.000Z", "e2"),
        # 同一步重试：只算最后一次
        _event("assistant.message", {"run_id": "r1", "step": 1, "usage": {
            "prompt_tokens": 120, "completion_tokens": 12,
            "prompt_tokens_details": {"cached_tokens": 90},
        }}, "2026-12-13T10:00:02.000Z", "e3"),
        _event("tool.call", {"run_id": "r1", "tool_call_id": "c1"}, "2026-12-13T10:00:03.000Z", "e4"),
        _event("file.changed", {"run_id": "r1", "path": "a.py"}, "2026-12-13T10:00:04.000Z", "e5"),
        _event("file.changed", {"run_id": "r1", "path": "a.py"}, "2026-12-13T10:00:05.000Z", "e6"),
        _event("context.compacted", {"run_id": "r1"}, "2026-12-13T10:00:06.000Z", "e7"),
        # 无 run_id / step 的 usage：与 store 本地用量口径一致，不计入
        _event("assistant.message", {"usage": {"prompt_tokens": 7, "completion_tokens": 3}},
               "2026-12-13T10:00:07.000Z", "e8"),
        _event("run.completed", {"run_id": "r1", "duration_ms": 4000, "usage": {
            "prompt_tokens": 200, "completion_tokens": 40,
            "prompt_tokens_details": {"cached_tokens": 150},
            "completion_tokens_details": {"reasoning_tokens": 9},
        }}, "2026-12-13T10:00:08.000Z", "e9"),
        _event("context.updated", {"used_tokens": 5000, "context_limit": 20000, "percent": 0.25},
               "2026-12-13T10:00:09.000Z", "e10"),
    ]


def test_accumulator_matches_full_scan_when_fed_in_batches():
    from budian_harness.session_stats import StatsAccumulator

    events = _incremental_log()
    full = collect_session_stats(events, model_contexts={"m": 20000}, session_model="m")
    accumulator = StatsAccumulator()
    for chunk in (events[:1], events[1:4], events[4:7], events[7:]):
        accumulator.feed(chunk)
    incremental = accumulator.result(model_contexts={"m": 20000}, session_model="m")
    assert incremental == full
    assert full["generation_ms"] == 1000
    assert full["tokens_per_second"] == 10.0
    # seq 追踪取最大值，供接口判断“还有没有新事件”
    assert accumulator.last_seq == 0  # 这些测试事件没有 seq 字段
    assert accumulator._seen == len(events)


def test_accumulator_tracks_last_seq():
    from budian_harness.session_stats import StatsAccumulator

    accumulator = StatsAccumulator()
    accumulator.feed([{"id": "x", "seq": 3, "type": "tool.call", "data": {"run_id": "r"}}])
    accumulator.feed([{"id": "y", "seq": 7, "type": "tool.call", "data": {"run_id": "r"}}])
    assert accumulator.last_seq == 7
    assert accumulator.result()["steps"] == 2
