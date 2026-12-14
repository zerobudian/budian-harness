"""Anthropic usage 归一化：缓存读写要进统计口径（审计 2026-12-14）。"""
from budian_harness.providers.anthropic_messages import _normalize_usage
from budian_harness.session_stats import collect_session_stats


def test_cache_read_is_counted_into_prompt_and_cached():
    usage = {
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_input_tokens": 3000,
        "cache_creation_input_tokens": 500,
    }
    normalized = _normalize_usage(usage)
    assert normalized["prompt_tokens"] == 4500
    assert normalized["completion_tokens"] == 200
    assert normalized["total_tokens"] == 4700
    assert normalized["prompt_tokens_details"]["cached_tokens"] == 3000

    stats = collect_session_stats([
        {"id": "e1", "type": "run.completed", "created_at": "2026-12-14T00:00:00Z",
         "data": {"run_id": "r1", "duration_ms": 1000, "usage": normalized}},
    ])
    assert stats["input_tokens"] == 4500
    assert stats["cached_tokens"] == 3000
    assert stats["cache_hit_rate"] == round(3000 / 4500, 4)


def test_usage_without_cache_fields_is_unchanged():
    normalized = _normalize_usage({"input_tokens": 10, "output_tokens": 2})
    assert normalized["prompt_tokens"] == 10
    assert normalized["completion_tokens"] == 2
    assert "prompt_tokens_details" not in normalized
