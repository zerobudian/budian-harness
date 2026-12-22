from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "eval_suite.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_suite_contract", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_suite_has_twelve_tasks_and_required_categories() -> None:
    suite = _load()
    assert suite.validate_tasks(suite.TASKS) == []
    assert len(suite.TASKS) >= 12
    names = [task["name"] for task in suite.TASKS]
    assert len(names) == len(set(names))
    categories = {task["category"] for task in suite.TASKS}
    assert set(suite.REQUIRED_CATEGORIES) <= categories
    for category in suite.REQUIRED_CATEGORIES:
        assert sum(1 for task in suite.TASKS if task["category"] == category) >= 2


def test_tasks_use_offline_verifiers_and_safe_paths() -> None:
    suite = _load()
    for task in suite.TASKS:
        assert task["verify"][0] == "python3", task["name"]
        assert task["files"], task["name"]
        for path in task["files"]:
            candidate = Path(path)
            assert not candidate.is_absolute(), (task["name"], path)
            assert ".." not in candidate.parts, (task["name"], path)


def test_validate_tasks_reports_broken_structure() -> None:
    suite = _load()
    broken = [
        {
            "name": "duplicate",
            "category": "fix",
            "files": {"ok.py": "x = 1"},
            "prompt": "fix",
            "verify": ["python3", "-c", "pass"],
        },
        {
            "name": "duplicate",
            "category": "fix",
            "files": {"../escape.py": "x = 1"},
            "prompt": "",
            "verify": [],
        },
    ]
    errors = suite.validate_tasks(broken)
    joined = "\n".join(errors)
    assert "at least 12" in joined
    assert "duplicate task name" in joined
    assert "stay inside workspace" in joined
    assert "prompt must be a non-empty string" in joined
    assert "verify must be a non-empty list" in joined
    assert "missing required categories" in joined


def test_tasks_materialize_into_temp_workspace(tmp_path: Path) -> None:
    suite = _load()
    for task in suite.TASKS:
        workspace = tmp_path / task["name"]
        suite._write_task_files(task, workspace)
        for name, content in task["files"].items():
            assert (workspace / name).read_text(encoding="utf-8") == content


def test_summarize_events_extracts_all_metrics() -> None:
    suite = _load()
    events = [
        {"type": "assistant.message", "data": {"usage": {"prompt_tokens": 50}}},
        {"type": "tool.call", "data": {"name": "read_file"}},
        {"type": "tool.result", "data": {}},
        {"type": "tool.call", "data": {"name": "shell"}},
        {"type": "tool.result", "data": {}},
        {"type": "context.compacted", "data": {"before_tokens": 900, "after_tokens": 300}},
        {"type": "assistant.message", "data": {"usage": {"prompt_tokens": 40}}},
        {
            "type": "run.completed",
            "data": {
                "steps": 3,
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                    "prompt_tokens_details": {"cached_tokens": 40},
                    "completion_tokens_details": {"reasoning_tokens": 5},
                },
                "stop_reason": "completed",
            },
        },
    ]
    info = suite.summarize_events(events)
    assert info["status"] == "completed"
    assert info["rounds"] == 3
    assert info["tool_calls"] == 2
    assert info["tool_results"] == 2
    assert info["compactions"] == 1
    assert info["tokens"] == {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
        "cached_tokens": 40,
        "reasoning_tokens": 5,
    }
    assert info["usage"]["prompt_tokens_details"]["cached_tokens"] == 40


def test_failed_and_cancelled_events_have_reasons() -> None:
    suite = _load()
    failed = [
        {
            "type": "assistant.message",
            "data": {
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 3,
                    "total_tokens": 15,
                    "prompt_tokens_details": {"cached_tokens": 4},
                }
            },
        },
        {
            "type": "run.failed",
            "data": {
                "error": "max tool steps exceeded (5)",
                "error_code": "max_tool_steps",
                "retryable": False,
            },
        },
    ]
    info = suite.summarize_events(failed)
    assert info["status"] == "failed"
    assert info["rounds"] == 1
    assert info["tokens"]["prompt_tokens"] == 12
    assert info["tokens"]["cached_tokens"] == 4

    result = suite._build_result(
        suite.TASKS[0],
        status="failed",
        verified=False,
        verify_output="",
        duration_s=2.0,
        info=info,
        workspace="/tmp/example",
    )
    assert result["success"] is False
    assert result["failure_reason"] == "max_tool_steps"

    cancelled = suite.summarize_events([{"type": "run.cancelled", "data": {}}])
    assert cancelled["status"] == "cancelled"
    cancelled_result = suite._build_result(
        suite.TASKS[0],
        status="cancelled",
        verified=False,
        verify_output="",
        duration_s=1.0,
        info=cancelled,
        workspace="/tmp/example",
    )
    assert cancelled_result["failure_reason"] == "cancelled"
    assert cancelled_result["success"] is False


def test_result_fields_and_success_rules() -> None:
    suite = _load()
    info = suite.summarize_events(
        [{"type": "run.completed", "data": {"steps": 1, "stop_reason": "completed"}}]
    )
    result = suite._build_result(
        suite.TASKS[0],
        status="completed",
        verified=True,
        verify_output="ok",
        duration_s=1.2,
        info=info,
        workspace="/tmp/example",
    )
    for field in (
        "task",
        "category",
        "status",
        "success",
        "verified",
        "failure_reason",
        "verify_output",
        "duration_s",
        "usage",
        "tokens",
        "cache_hit_rate",
        "rounds",
        "tool_calls",
        "tool_results",
        "compactions",
        "per_run",
        "error",
        "error_code",
        "stop_reason",
        "workspace",
    ):
        assert field in result, field
    assert result["success"] is True
    assert result["failure_reason"] is None

    failed_verify = suite._build_result(
        suite.TASKS[0],
        status="completed",
        verified=False,
        verify_output="assertion failed",
        duration_s=3.0,
        info=info,
        workspace="/tmp/example",
    )
    assert failed_verify["success"] is False
    assert failed_verify["failure_reason"] == "verification_failed"

    limited = dict(info)
    limited["limit_exceeded"] = {"kind": "max_tool_steps"}
    limited_result = suite._build_result(
        suite.TASKS[0],
        status="completed",
        verified=True,
        verify_output="ok",
        duration_s=3.0,
        info=limited,
        workspace="/tmp/example",
    )
    assert limited_result["success"] is False
    assert limited_result["failure_reason"] == "limit_exceeded:max_tool_steps"

    timeout_info = suite.summarize_events([])
    timeout_result = suite._build_result(
        suite.TASKS[0],
        status="timeout",
        verified=False,
        verify_output="",
        duration_s=240.0,
        info=timeout_info,
        workspace="/tmp/example",
    )
    assert timeout_result["failure_reason"] == "timeout"
    assert timeout_result["success"] is False


def test_offline_modes_do_not_touch_network(monkeypatch, capsys) -> None:
    suite = _load()

    def boom(*args, **kwargs):
        raise AssertionError("offline mode attempted network access")

    monkeypatch.setattr(suite.urllib.request, "urlopen", boom)
    for argv, expected in (
        (["eval_suite.py", "--list"], "fix_add"),
        (["eval_suite.py", "--dry-run"], '"mode": "dry-run"'),
        (["eval_suite.py", "--self-test"], "self-test ok"),
    ):
        monkeypatch.setattr(sys, "argv", argv)
        assert suite.main() == 0
        assert expected in capsys.readouterr().out


def test_fallback_dedupes_run_steps_and_prefers_explicit_total() -> None:
    suite = _load()
    events = [
        {"type": "assistant.message", "data": {
            "run_id": "run-x", "step": 1,
            "usage": {
                "prompt_tokens": 60,
                "completion_tokens": 10,
                "prompt_cache_hit_tokens": 30,
            },
        }},
        # Duplicate (run_id, step): a later fallback must not replace the first.
        {"type": "assistant.message", "data": {
            "run_id": "run-x", "step": 1,
            "usage": {"prompt_tokens": 90, "completion_tokens": 10},
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-x", "step": 2,
            "usage": {"prompt_tokens": 20, "completion_tokens": 5},
        }},
        # An explicit total replaces an earlier fallback for the same step.
        {"type": "assistant.message", "data": {
            "run_id": "run-x", "step": 2,
            "usage": {
                "total_tokens": 40,
                "prompt_tokens": 30,
                "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 12},
                "completion_tokens_details": {"reasoning_tokens": 3},
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-x", "step": 2,
            "usage": {"prompt_tokens": 500, "completion_tokens": 500},
        }},
        {"type": "run.completed", "data": {"run_id": "run-x", "steps": 2}},
    ]
    info = suite.summarize_events(events)
    assert info["status"] == "completed"
    assert info["rounds"] == 2
    assert info["tokens"] == {
        "prompt_tokens": 90,
        "completion_tokens": 20,
        "total_tokens": 110,
        "cached_tokens": 42,
        "reasoning_tokens": 3,
    }
    assert info["cache_hit_rate"] == 0.4667
    assert info["per_run"]["run-x"]["usage_source"] == "steps"
    assert info["per_run"]["run-x"]["tokens"] == info["tokens"]

    # Explicit total first: later fallback is ignored, not added.
    explicit_first = suite.summarize_events([
        {"type": "assistant.message", "data": {
            "run_id": "run-y", "step": 1,
            "usage": {
                "total_tokens": 50,
                "prompt_tokens": 40,
                "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 5},
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-y", "step": 1,
            "usage": {"prompt_tokens": 999, "completion_tokens": 999},
        }},
    ])
    assert explicit_first["tokens"] == {
        "prompt_tokens": 40,
        "completion_tokens": 10,
        "total_tokens": 50,
        "cached_tokens": 5,
        "reasoning_tokens": 0,
    }


def test_explicit_zero_total_and_missing_total_differ() -> None:
    suite = _load()
    zero_total = suite.summarize_events([
        {"type": "run.completed", "data": {
            "run_id": "r-zero",
            "usage": {"total_tokens": 0, "prompt_tokens": 7, "completion_tokens": 5},
        }},
    ])
    assert zero_total["tokens"] == {
        "prompt_tokens": 7,
        "completion_tokens": 5,
        "total_tokens": 0,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
    }

    missing_total = suite.summarize_events([
        {"type": "run.completed", "data": {
            "run_id": "r-missing",
            "usage": {"prompt_tokens": 7, "completion_tokens": 5},
        }},
    ])
    assert missing_total["tokens"]["total_tokens"] == 12

    # Bool/float/negative totals are not valid explicit totals; valid
    # prompt+completion integers fall back cleanly.
    for bad_total, expected in ((True, 12), (20.0, 12), (-1, 12)):
        info = suite.summarize_events([
            {"type": "run.completed", "data": {
                "run_id": "r-bad-total",
                "usage": {
                    "total_tokens": bad_total,
                    "prompt_tokens": 7,
                    "completion_tokens": 5,
                },
            }},
        ])
        assert info["tokens"]["total_tokens"] == expected, bad_total


def test_run_usage_is_authoritative_and_supplements_missing_breakdown() -> None:
    suite = _load()
    events = [
        {"type": "assistant.message", "data": {
            "run_id": "run-auth", "step": 1,
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-auth", "step": 2,
            "usage": {"prompt_tokens": 50, "completion_tokens": 10},
        }},
        {"type": "run.completed", "data": {
            "run_id": "run-auth",
            "steps": 2,
            "usage": {
                "prompt_tokens": 150,
                "completion_tokens": 30,
                "total_tokens": 180,
                "prompt_tokens_details": {"cached_tokens": 120},
                "completion_tokens_details": {"reasoning_tokens": 9},
            },
        }},
    ]
    info = suite.summarize_events(events)
    assert info["tokens"] == {
        "prompt_tokens": 150,
        "completion_tokens": 30,
        "total_tokens": 180,
        "cached_tokens": 120,
        "reasoning_tokens": 9,
    }
    assert info["cache_hit_rate"] == 0.8
    assert info["per_run"]["run-auth"]["usage_source"] == "run"
    assert info["per_run"]["run-auth"]["usage"] == events[-1]["data"]["usage"]

    # Assistant events that omit run_id still belong to the sole named run, so
    # its authoritative usage never gets added on top of fallback step usage.
    mixed = suite.summarize_events([
        {"type": "assistant.message", "data": {
            "usage": {"prompt_tokens": 500, "completion_tokens": 50},
        }},
        {"type": "run.completed", "data": {
            "run_id": "run-sole",
            "steps": 1,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 40},
            },
        }},
    ])
    assert mixed["tokens"] == {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
        "cached_tokens": 40,
        "reasoning_tokens": 0,
    }
    assert mixed["rounds"] == 1
    assert mixed["per_run"]["run-sole"]["tokens"] == mixed["tokens"]
    assert mixed["per_run"]["run-sole"]["usage_source"] == "run"

    # Run total is authoritative while missing breakdown comes from steps.
    total_only = suite.summarize_events([
        {"type": "assistant.message", "data": {
            "run_id": "run-total", "step": 1,
            "usage": {
                "prompt_tokens": 40,
                "completion_tokens": 10,
                "total_tokens": 50,
                "prompt_cache_hit_tokens": 20,
            },
        }},
        {"type": "run.completed", "data": {
            "run_id": "run-total",
            "steps": 1,
            "usage": {"total_tokens": 55},
        }},
    ])
    assert total_only["tokens"] == {
        "prompt_tokens": 40,
        "completion_tokens": 10,
        "total_tokens": 55,
        "cached_tokens": 20,
        "reasoning_tokens": 0,
    }
    assert total_only["cache_hit_rate"] == 0.5


def test_cache_token_shapes_and_zero_values() -> None:
    suite = _load()
    events = [
        {"type": "assistant.message", "data": {
            "run_id": "run-cache", "step": 1,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 10},
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-cache", "step": 2,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "prompt_cache_hit_tokens": 20,
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-cache", "step": 3,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "cache_read_input_tokens": 30,
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-cache", "step": 4,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "opencode": {"tokens": {"cache_read": 40}},
            },
        }},
        # Bool candidate is skipped; the next numeric field is used.
        {"type": "assistant.message", "data": {
            "run_id": "run-cache", "step": 5,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": True},
                "prompt_cache_hit_tokens": 25,
            },
        }},
        # First present numeric field wins even when it is an explicit zero.
        {"type": "assistant.message", "data": {
            "run_id": "run-cache", "step": 6,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 0},
                "prompt_cache_hit_tokens": 99,
            },
        }},
        {"type": "run.completed", "data": {"run_id": "run-cache", "steps": 6}},
    ]
    info = suite.summarize_events(events)
    assert info["tokens"] == {
        "prompt_tokens": 600,
        "completion_tokens": 60,
        "total_tokens": 660,
        "cached_tokens": 125,
        "reasoning_tokens": 0,
    }
    assert info["cache_hit_rate"] == 0.2083


def test_malformed_usage_and_mock_billing_are_ignored() -> None:
    suite = _load()
    events = [
        "not-an-event",
        None,
        {"type": "assistant.message", "data": ["bad-data"]},
        {"type": "assistant.message", "data": {"run_id": "r-bad", "step": 1, "usage": None}},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 2, "usage": {"prompt_tokens": 10},
        }},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 3,
            "usage": {"prompt_tokens": 10, "completion_tokens": -1},
        }},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 4,
            "usage": {"prompt_tokens": True, "completion_tokens": 5},
        }},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 5,
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "billing_source": "mock",
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 6, "usage": {"total_tokens": 7.0},
        }},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 7, "usage": [5, 6],
        }},
        {"type": "assistant.message", "data": {
            "run_id": "r-bad", "step": 8,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }},
        {"type": "run.failed", "data": {
            "run_id": "r-bad",
            "error": "boom",
            "error_code": "bad_usage",
            "usage": {"prompt_tokens": "not-a-number"},
        }},
    ]
    info = suite.summarize_events(events)
    assert info["status"] == "failed"
    assert info["error"] == "boom"
    assert info["error_code"] == "bad_usage"
    assert info["tokens"] == {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
    }
    assert info["rounds"] == 8

    # A mock run usage is invalid, so recorded non-mock steps fall back.
    fallback = suite.summarize_events([
        {"type": "assistant.message", "data": {
            "run_id": "r-mix", "step": 1,
            "usage": {"prompt_tokens": 30, "completion_tokens": 5},
        }},
        {"type": "run.completed", "data": {
            "run_id": "r-mix",
            "usage": {"total_tokens": 999, "billing_source": "mock"},
        }},
    ])
    assert fallback["tokens"] == {
        "prompt_tokens": 30,
        "completion_tokens": 5,
        "total_tokens": 35,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
    }
    assert fallback["per_run"]["r-mix"]["usage_source"] == "steps"

    all_mock = suite.summarize_events([
        {"type": "assistant.message", "data": {
            "run_id": "r-mock", "step": 1,
            "usage": {
                "prompt_tokens": 99,
                "completion_tokens": 1,
                "billing_source": "mock",
            },
        }},
        {"type": "run.completed", "data": {
            "run_id": "r-mock",
            "usage": {
                "prompt_tokens": 99,
                "completion_tokens": 1,
                "billing_source": "mock",
            },
        }},
    ])
    assert all_mock["tokens"]["total_tokens"] == 0
    assert all_mock["cache_hit_rate"] == 0.0


def test_summarize_events_includes_subagent_usage_from_agent_events() -> None:
    suite = _load()
    events = [
        {"type": "assistant.message", "data": {
            "run_id": "parent-run", "step": 1,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }},
        {"type": "run.completed", "data": {
            "run_id": "parent-run",
            "steps": 1,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 40},
                "completion_tokens_details": {"reasoning_tokens": 5},
            },
        }},
        # Nested message-only usage: input/output aliases and top-level cache.
        {"type": "agent.completed", "data": {
            "agent_id": "child-1",
            "usage": {
                "input_tokens": 50,
                "output_tokens": 10,
                "cached_tokens": 10,
                "total_tokens": 60,
            },
        }},
        # Same child completion duplicate must only count once.
        {"type": "agent.completed", "data": {
            "agent_id": "child-1",
            "usage": {
                "input_tokens": 50,
                "output_tokens": 10,
                "cached_tokens": 10,
                "total_tokens": 60,
            },
        }},
        # Failed child still spent tokens; normalize provider-style details.
        {"type": "agent.failed", "data": {
            "agent_id": "child-2",
            "usage": {
                "prompt_tokens": 20,
                "completion_tokens": 5,
                "prompt_tokens_details": {"cached_tokens": 4},
                "completion_tokens_details": {"reasoning_tokens": 2},
            },
        }},
        # Mock and malformed child usage contribute nothing.
        {"type": "agent.completed", "data": {
            "agent_id": "child-mock",
            "usage": {
                "prompt_tokens": 999,
                "completion_tokens": 999,
                "billing_source": "mock",
            },
        }},
        {"type": "agent.completed", "data": {
            "agent_id": "child-bad",
            "usage": {"prompt_tokens": 10},
        }},
    ]
    info = suite.summarize_events(events)
    assert info["tokens"] == {
        "prompt_tokens": 170,
        "completion_tokens": 35,
        "total_tokens": 205,
        "cached_tokens": 54,
        "reasoning_tokens": 7,
    }
    assert info["cache_hit_rate"] == round(54 / 170, 4)
    # agent.* events do not carry reliable round/tool-call counts.
    assert info["rounds"] == 1
    assert info["tool_calls"] == 0
    assert [item["id"] for item in info["subagents"]] == ["child-1", "child-2"]


def test_summarize_events_dedupes_child_run_events_with_agent_completed() -> None:
    suite = _load()
    parent = [
        {"type": "assistant.message", "session_id": "parent-ses", "data": {
            "run_id": "parent-run", "step": 1,
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }},
        {"type": "run.completed", "session_id": "parent-ses", "data": {
            "run_id": "parent-run",
            "steps": 1,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 40},
            },
        }},
        {"type": "agent.completed", "session_id": "parent-ses", "data": {
            "agent_id": "child-ses",
            "usage": {
                "prompt_tokens": 30,
                "completion_tokens": 10,
                "total_tokens": 40,
                "prompt_tokens_details": {"cached_tokens": 10},
            },
        }},
    ]
    child = [
        {"type": "assistant.message", "session_id": "child-ses", "data": {
            "run_id": "child-run", "step": 1,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }},
        {"type": "run.completed", "session_id": "child-ses", "data": {
            "run_id": "child-run",
            "steps": 1,
            "usage": {
                "prompt_tokens": 30,
                "completion_tokens": 10,
                "total_tokens": 40,
                "prompt_tokens_details": {"cached_tokens": 10},
            },
        }},
    ]
    info = suite.summarize_events(parent + child)
    assert info["tokens"] == {
        "prompt_tokens": 130,
        "completion_tokens": 30,
        "total_tokens": 160,
        "cached_tokens": 50,
        "reasoning_tokens": 0,
    }
    assert info["cache_hit_rate"] == round(50 / 130, 4)
    # Child events contribute their own rounds once (1 parent + 1 child).
    assert info["rounds"] == 2
    # Only the parent completion summary was deduped away.
    assert [item["id"] for item in info["subagents"]] == []

    # Legacy agent.completed carrying the child run_id (no session_id on child
    # events) must also dedupe against that child run.
    legacy = [
        {"type": "run.completed", "data": {
            "run_id": "child-run-2",
            "usage": {
                "prompt_tokens": 20,
                "completion_tokens": 5,
                "total_tokens": 25,
            },
        }},
        {"type": "agent.completed", "data": {
            "run_id": "child-run-2",
            "usage": {
                "prompt_tokens": 20,
                "completion_tokens": 5,
                "total_tokens": 25,
            },
        }},
    ]
    legacy_info = suite.summarize_events(legacy)
    assert legacy_info["tokens"] == {
        "prompt_tokens": 20,
        "completion_tokens": 5,
        "total_tokens": 25,
        "cached_tokens": 0,
        "reasoning_tokens": 0,
    }


def test_per_run_grouping_and_aggregate_cache_hit_rate_uses_totals() -> None:
    suite = _load()
    events = [
        {"type": "assistant.message", "data": {
            "run_id": "run-a", "step": 1,
            "usage": {"prompt_tokens": 40, "completion_tokens": 10},
        }},
        {"type": "tool.call", "data": {"run_id": "run-a", "name": "read_file"}},
        {"type": "tool.result", "data": {"run_id": "run-a"}},
        {"type": "run.completed", "data": {
            "run_id": "run-a",
            "steps": 2,
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
                "prompt_tokens_details": {"cached_tokens": 100},
                "completion_tokens_details": {"reasoning_tokens": 4},
            },
        }},
        {"type": "assistant.message", "data": {
            "run_id": "run-b", "step": 1,
            "usage": {
                "prompt_tokens": 900,
                "completion_tokens": 100,
                "prompt_cache_hit_tokens": 0,
            },
        }},
        {"type": "tool.call", "data": {"run_id": "run-b", "name": "shell"}},
        {"type": "tool.call", "data": {"run_id": "run-b", "name": "shell"}},
        {"type": "run.failed", "data": {
            "run_id": "run-b",
            "error": "boom",
            "error_code": "failed_b",
        }},
    ]
    info = suite.summarize_events(events)
    assert info["status"] == "failed"
    assert info["tokens"] == {
        "prompt_tokens": 1000,
        "completion_tokens": 120,
        "total_tokens": 1120,
        "cached_tokens": 100,
        "reasoning_tokens": 4,
    }
    # From totals (100/1000), not the average of per-run rates (1.0 and 0.0).
    assert info["cache_hit_rate"] == 0.1
    assert info["rounds"] == 3
    assert info["tool_calls"] == 3
    assert info["tool_results"] == 1
    assert set(info["per_run"]) == {"run-a", "run-b"}
    run_a = info["per_run"]["run-a"]
    assert run_a["status"] == "completed"
    assert run_a["rounds"] == 2
    assert run_a["tool_calls"] == 1
    assert run_a["tokens"]["total_tokens"] == 120
    assert run_a["cache_hit_rate"] == 1.0
    assert run_a["usage_source"] == "run"
    run_b = info["per_run"]["run-b"]
    assert run_b["status"] == "failed"
    assert run_b["rounds"] == 1
    assert run_b["tool_calls"] == 2
    assert run_b["tokens"]["total_tokens"] == 1000
    assert run_b["cache_hit_rate"] == 0.0
    assert run_b["usage_source"] == "steps"

    result_a = suite._build_result(
        suite.TASKS[0],
        status="completed",
        verified=True,
        verify_output="ok",
        duration_s=1.2,
        info=suite.summarize_events([
            {"type": "run.completed", "data": {
                "run_id": "a",
                "steps": 2,
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                    "prompt_tokens_details": {"cached_tokens": 100},
                },
            }},
        ]),
        workspace="/tmp/a",
    )
    result_b = suite._build_result(
        suite.TASKS[1],
        status="completed",
        verified=False,
        verify_output="failed",
        duration_s=2.3,
        info=suite.summarize_events([
            {"type": "run.failed", "data": {
                "run_id": "b",
                "steps": 1,
                "usage": {
                    "prompt_tokens": 900,
                    "completion_tokens": 100,
                    "total_tokens": 1000,
                    "prompt_cache_hit_tokens": 0,
                },
            }},
        ]),
        workspace="/tmp/b",
    )
    assert result_a["cache_hit_rate"] == 1.0
    aggregate = suite.aggregate_results([result_a, result_b])
    assert aggregate["tasks"] == 2
    assert aggregate["verified"] == 1
    assert aggregate["success"] == 1
    assert aggregate["failure_reasons"] == {"verification_failed": 1}
    assert aggregate["total_seconds"] == 3.5
    assert aggregate["tokens"] == {
        "prompt_tokens": 1000,
        "completion_tokens": 120,
        "total_tokens": 1120,
        "cached_tokens": 100,
        "reasoning_tokens": 0,
    }
    assert aggregate["cache_hit_rate"] == 0.1
    assert aggregate["rounds"] == 3
    assert aggregate["tool_calls"] == 0
