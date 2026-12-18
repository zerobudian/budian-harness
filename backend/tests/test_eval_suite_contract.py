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
        "rounds",
        "tool_calls",
        "tool_results",
        "compactions",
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
