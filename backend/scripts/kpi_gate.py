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
import sys
from pathlib import Path
from typing import Any


def compare_metrics(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    tolerance: float = 0.10,
    abs_floor_ms: float = 0.0,
) -> dict[str, Any]:
    """Return a machine-readable comparison; never mutates inputs."""
    if tolerance < 0:
        raise ValueError("tolerance must be >= 0")
    if abs_floor_ms < 0:
        raise ValueError("abs_floor_ms must be >= 0")
    regressions: list[dict[str, Any]] = []
    missing: list[str] = []
    passed = 0
    for key, base_value in baseline.items():
        if not key.endswith("_ms"):
            continue
        if not isinstance(base_value, (int, float)) or isinstance(base_value, bool):
            continue
        if not isinstance(candidate.get(key), (int, float)) or isinstance(
            candidate.get(key), bool
        ):
            missing.append(key)
            continue
        cand_value = float(candidate[key])
        limit = float(base_value) * (1.0 + tolerance) + abs_floor_ms
        ratio = round(cand_value / float(base_value), 4) if float(base_value) > 0 else None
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
    checked = passed + len(regressions) + len(missing)
    return {
        "passed": checked > 0 and not regressions and not missing,
        "tolerance": tolerance,
        "abs_floor_ms": abs_floor_ms,
        "checked": checked,
        "passed_metrics": passed,
        "regressions": regressions,
        "missing": missing,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--tolerance", type=float, default=0.10)
    parser.add_argument("--abs-floor-ms", type=float, default=0.5)
    args = parser.parse_args(argv)
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    candidate = json.loads(args.candidate.read_text(encoding="utf-8"))
    report = compare_metrics(
        baseline,
        candidate,
        tolerance=args.tolerance,
        abs_floor_ms=args.abs_floor_ms,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
