"""Compare KPI benchmark JSON against a baseline with regression tolerance.

Metrics whose names end in ``_ms`` are lower-is-better latency measurements.
A candidate value passes when it is <= baseline * (1 + tolerance) + abs_floor_ms.
Other scalar fields are treated as informational and ignored by the gate.
A comparison with no ``_ms`` metrics to check (empty baseline or only
informational fields) fails: ``passed`` is false and the CLI exits 1.

Usage:
  python3 scripts/kpi_gate.py baseline.json candidate.json [--tolerance 0.10]
Exit code 0 when no regression exceeds tolerance, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


def _finite_nonnegative(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and float(value) >= 0
    )


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"invalid non-finite JSON constant: {token}")


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(
        path.read_text(encoding="utf-8"),
        parse_constant=_reject_json_constant,
    )
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return data


def compare_metrics(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    tolerance: float = 0.10,
    abs_floor_ms: float = 0.0,
) -> dict[str, Any]:
    """Return a machine-readable comparison; never mutates inputs."""
    if not _finite_nonnegative(tolerance):
        raise ValueError("tolerance must be a finite number >= 0")
    if not _finite_nonnegative(abs_floor_ms):
        raise ValueError("abs_floor_ms must be a finite number >= 0")
    regressions: list[dict[str, Any]] = []
    missing: list[str] = []
    invalid: list[dict[str, Any]] = []
    passed = 0
    for key, base_value in baseline.items():
        if not key.endswith("_ms"):
            continue
        if isinstance(base_value, bool) or not isinstance(base_value, (int, float)):
            invalid.append({"metric": key, "side": "baseline", "value": repr(base_value)})
            continue
        if not _finite_nonnegative(base_value):
            invalid.append({"metric": key, "side": "baseline", "value": repr(base_value)})
            continue
        if key not in candidate:
            missing.append(key)
            continue
        cand_raw = candidate[key]
        if isinstance(cand_raw, bool) or not isinstance(cand_raw, (int, float)):
            missing.append(key)
            continue
        if not _finite_nonnegative(cand_raw):
            invalid.append({"metric": key, "side": "candidate", "value": repr(cand_raw)})
            continue
        cand_value = float(cand_raw)
        base_float = float(base_value)
        limit = base_float * (1.0 + tolerance) + abs_floor_ms
        ratio = round(cand_value / base_float, 4) if base_float > 0 else None
        if cand_value > limit:
            regressions.append({
                "metric": key,
                "baseline_ms": base_value,
                "candidate_ms": cand_value,
                "limit_ms": round(limit, 2),
                "ratio": ratio,
            })
        else:
            passed += 1
    checked = passed + len(regressions) + len(missing) + len(invalid)
    return {
        "passed": checked > 0 and not regressions and not missing and not invalid,
        "tolerance": tolerance,
        "abs_floor_ms": abs_floor_ms,
        "checked": checked,
        "passed_metrics": passed,
        "regressions": regressions,
        "missing": missing,
        "invalid": invalid,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--tolerance", type=float, default=0.10)
    parser.add_argument("--abs-floor-ms", type=float, default=0.5)
    args = parser.parse_args(argv)
    try:
        baseline = _load_json(args.baseline)
        candidate = _load_json(args.candidate)
        report = compare_metrics(
            baseline,
            candidate,
            tolerance=args.tolerance,
            abs_floor_ms=args.abs_floor_ms,
        )
    except (OSError, ValueError) as exc:
        print(f"kpi_gate: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
