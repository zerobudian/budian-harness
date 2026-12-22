from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = _load("kpi_gate")
bench = _load("kpi_bench")


def test_gate_passes_within_tolerance_and_computes_ratio():
    report = gate.compare_metrics(
        {"a_ms": 100.0, "info": 5},
        {"a_ms": 109.0, "info": 999},
        tolerance=0.10,
    )
    assert report["passed"] is True
    assert report["checked"] == 1
    assert report["regressions"] == []


def test_gate_flags_regression_and_missing_metric():
    report = gate.compare_metrics(
        {"a_ms": 100.0, "b_ms": 10.0},
        {"a_ms": 120.0},
        tolerance=0.10,
        abs_floor_ms=0.5,
    )
    assert report["passed"] is False
    assert [item["metric"] for item in report["regressions"]] == ["a_ms"]
    assert report["regressions"][0]["limit_ms"] == 110.5
    assert report["regressions"][0]["ratio"] == 1.2
    assert report["missing"] == ["b_ms"]


def test_gate_absolute_floor_allows_sub_millisecond_noise():
    report = gate.compare_metrics(
        {"tiny_ms": 1.0},
        {"tiny_ms": 1.4},
        tolerance=0.0,
        abs_floor_ms=0.5,
    )
    assert report["passed"] is True


def test_gate_rejects_negative_tolerance():
    with pytest.raises(ValueError):
        gate.compare_metrics({"a_ms": 1}, {"a_ms": 1}, tolerance=-0.1)


def test_gate_fails_when_no_metrics_are_checked():
    empty = gate.compare_metrics({}, {"a_ms": 10})
    assert empty["passed"] is False
    assert empty["checked"] == 0
    assert empty["regressions"] == []
    assert empty["missing"] == []

    informational = gate.compare_metrics(
        {"runs": 3, "platform": "linux", "read_page_bytes": 100},
        {"runs": 99, "platform": "other", "read_page_bytes": 1},
    )
    assert informational["passed"] is False
    assert informational["checked"] == 0


def test_gate_cli_exit_codes(tmp_path: Path, capsys):
    base = tmp_path / "base.json"
    good = tmp_path / "good.json"
    bad = tmp_path / "bad.json"
    empty = tmp_path / "empty.json"
    info_only = tmp_path / "info-only.json"
    base.write_text(json.dumps({"a_ms": 100}), encoding="utf-8")
    good.write_text(json.dumps({"a_ms": 105}), encoding="utf-8")
    bad.write_text(json.dumps({"a_ms": 140}), encoding="utf-8")
    empty.write_text("{}", encoding="utf-8")
    info_only.write_text(json.dumps({"runs": 3, "notes": "x"}), encoding="utf-8")

    assert gate.main([str(base), str(good), "--abs-floor-ms", "0"]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] is True
    assert gate.main([str(base), str(bad), "--abs-floor-ms", "0"]) == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False
    assert gate.main([str(empty), str(good)]) == 1
    empty_report = json.loads(capsys.readouterr().out)
    assert empty_report["passed"] is False
    assert empty_report["checked"] == 0
    assert gate.main([str(info_only), str(good)]) == 1
    info_report = json.loads(capsys.readouterr().out)
    assert info_report["passed"] is False
    assert info_report["checked"] == 0


def test_local_bench_collects_required_metrics():
    metrics = bench.collect_metrics(runs=1, skip_ws=True)
    for key in (
        "runtime_10_steps_skills0_ms",
        "runtime_10_steps_skills20_ms",
        "read_page_5mb_ms",
        "build_diff_6000_lines_ms",
        "skills_20_skill_names_ms",
        "skills_20_list_skills_ms",
        "system_prompt_build_ms",
    ):
        assert isinstance(metrics[key], (int, float)) and metrics[key] > 0, key
    assert metrics["tool_count"] > 0
    assert metrics["skills_count"] == 20
    assert metrics["build_diff_chars"] > 0
    assert "ws_batch_replay_ms" not in metrics


def test_bench_default_prints_json_without_overwriting_tracked_baseline(
    monkeypatch, capsys
):
    baseline = SCRIPTS.parent / "docs" / "kpi-baseline.json"
    before = baseline.read_bytes() if baseline.exists() else None
    metrics = {"runtime_ms": 12.5, "tool_count": 3}
    monkeypatch.setattr(
        bench,
        "collect_metrics",
        lambda **kwargs: dict(metrics),
    )

    assert bench.main([]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == metrics
    assert "written to" not in captured.out
    assert captured.err == ""
    after = baseline.read_bytes() if baseline.exists() else None
    assert after == before


def test_bench_writes_only_explicit_out_path(tmp_path: Path, monkeypatch, capsys):
    metrics = {"runtime_ms": 12.5, "tool_count": 3}
    monkeypatch.setattr(
        bench,
        "collect_metrics",
        lambda **kwargs: dict(metrics),
    )
    out = tmp_path / "nested" / "candidate.json"

    assert bench.main(["--out", str(out)]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == metrics
    assert json.loads(out.read_text(encoding="utf-8")) == metrics
    assert "written to" in captured.err
