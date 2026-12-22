"""Shell output truncation + externalization threshold ablation (offline).

Deterministic, no network, no model call. It compares model-facing token cost
and key-fact retention across candidate shell-view limits, and compares model
tokens vs event storage across candidate externalization thresholds.

Usage: python3 scripts/shell_threshold_ablation.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from budian_harness.context import (
    SHELL_MODEL_VIEW_CHARS,
    compact_shell_model_view,
    estimate_tokens,
    shell_projection_meta,
)
from budian_harness.tools.base import (
    TOOL_OUTPUT_RECEIPT_HEAD,
    TOOL_OUTPUT_RECEIPT_TAIL,
    build_output_receipt,
)


LIMITS = (1_000, 2_000, 3_000, 4_000, 6_000, 8_000, 12_000, 16_000)
EXTERNALIZE_THRESHOLDS = (4_000, 8_000, 12_000, 16_384, 32_768, 65_536, 131_072)


def _shell_content(command: str, output: str, status: str = "completed", exit_code: int = 0) -> str:
    header = f"$ {command}\nstatus: {status} · exit {exit_code} · 42ms\n"
    return header + output


def _make_corpus() -> list[dict[str, object]]:
    cases: list[dict[str, object]] = []

    # pytest failure: the useful failure summary sits in the last ~1.5k chars,
    # while the opening command context is at the head.
    lines = [f"tests/test_mod_{i}.py::test_case_{i} PASSED" for i in range(700)]
    lines += ["=================== FAILURES ==================="]
    # About 2k chars of failure detail before the final summary: a 2k model
    # view keeps the summary but loses the first failure, 4k keeps both.
    lines += [
        f"E       AssertionError: detail_{i:02d} " + "x" * 20
        for i in range(40)
    ]
    lines += ["FAILED tests/test_target.py::test_regression - AssertionError"]
    lines += ["====== 1 failed, 699 passed in 3.21s ======"]
    cases.append({
        "name": "pytest_fail",
        "command": "python3 -m pytest -q",
        "exit_code": 1,
        "status": "failed",
        "output": "\n".join(lines),
        "must_tail": "1 failed, 699 passed",
        "must_near_tail": "detail_00",
    })

    # grep: first and last matches are useful; middle is only needed on demand.
    matches = [f"src/file_{i}.py:{i + 10}: needle MARKER_HEAD{i}" for i in range(900)]
    matches[0] = "src/first.py:1: NEEDLE-HEAD important"
    matches[-2] = "src/last.py:9998: MARKER_HEAD899"
    matches[-1] = "src/last.py:9999: NEEDLE-TAIL important"
    cases.append({
        "name": "grep_many",
        "command": "grep -RIn 'needle' src",
        "output": "\n".join(matches),
        "must_head": "NEEDLE-HEAD important",
        "must_tail": "NEEDLE-TAIL important",
        "must_near_tail": "MARKER_HEAD899",
    })

    # build log: an error mid-stream and a final summary at the end.
    build_lines = [f"[{i:04d}] compiling module_{i}.c" for i in range(1200)]
    build_lines.insert(600, "ERROR: mid-build failure at module_600")
    build_lines.append("make: *** [all] Error 2")
    cases.append({
        "name": "build_log",
        "command": "make -j4",
        "output": "\n".join(build_lines),
        "exit_code": 2,
        "status": "failed",
        "must_tail": "make: *** [all] Error 2",
        "must_near_tail": "[1199] compiling module_1199.c",
    })

    # minified single-line payload: end/head boundaries and control characters.
    cases.append({
        "name": "minified_json",
        "command": "curl -s https://example.invalid/blob",
        "output": '{"start":true,"data":"' + ("ab" * 20_000) + '","end":true}',
        "must_head": '{"start":true',
        "must_tail": ',"end":true}',
    })

    # UTF-8/CJK logs must remain valid and preserve tail facts.
    cases.append({
        "name": "unicode_logs",
        "command": "python3 job.py --verbose",
        "output": ("日志行：处理中…\n" * 1000) + "最终结果：成功",
        "must_tail": "最终结果：成功",
    })

    cases.append({
        "name": "short_output",
        "command": "echo ok",
        "output": "ok\n",
        "must_head": "ok",
        "must_tail": "ok",
    })
    # Size sweep around candidate externalization thresholds.
    for target in (6_000, 10_000, 16_000, 24_000, 40_000, 64_000, 100_000, 160_000):
        head = f"START-{target}"
        tail = f"END-{target}"
        body_len = max(0, target - len(head) - len(tail))
        body = ("line of synthetic shell output 0123456789\n" * (body_len // 40 + 1))[:body_len]
        cases.append({
            "name": f"sized_{target}",
            "command": f"python3 emit.py --size {target}",
            "output": head + body + tail,
            "must_head": head,
            "must_tail": tail,
        })
    return cases


def _fact_kept(view: str, marker: object, *, tail_window: int = 2_400) -> bool:
    if not isinstance(marker, str) or not marker:
        return True
    if marker in view:
        return True
    return False


def truncation_ablation(cases: list[dict[str, object]]) -> dict[str, object]:
    rows: list[dict[str, object]] = []
    for limit in LIMITS:
        total_tokens = 0
        total_chars = 0
        all_head = all_tail = all_near_tail = all_status = True
        per_case: list[dict[str, object]] = []
        for case in cases:
            output = str(case["output"])
            content = _shell_content(
                str(case["command"]),
                output,
                str(case.get("status", "completed")),
                int(case.get("exit_code", 0)),
            )
            meta = shell_projection_meta({
                "command": str(case["command"]),
                "status": str(case.get("status", "completed")),
                "exit_code": int(case.get("exit_code", 0)),
                "duration_ms": 42,
                "output": output,
            })
            meta["output_offset"] = len(content) - len(output)
            view = compact_shell_model_view(content, meta, trace_id="trc_ablation", limit=limit)
            head_ok = _fact_kept(view, case.get("must_head"))
            tail_ok = _fact_kept(view, case.get("must_tail"))
            near_tail_ok = _fact_kept(view, case.get("must_near_tail"))
            status_ok = f"status: {case.get('status', 'completed')}" in view and (
                f"exit {case.get('exit_code', 0)}" in view
            )
            # Essential = head/tail/status + summary placed in normal tail area.
            essential = head_ok and tail_ok and near_tail_ok and status_ok
            all_head &= head_ok
            all_tail &= tail_ok
            all_near_tail &= near_tail_ok
            all_status &= status_ok
            tokens = estimate_tokens(view)
            total_tokens += tokens
            total_chars += len(view)
            per_case.append({
                "case": case["name"],
                "view_chars": len(view),
                "view_tokens": tokens,
                "head_ok": head_ok,
                "tail_ok": tail_ok,
                "near_tail_ok": near_tail_ok,
                "status_ok": status_ok,
                "essential": essential,
                "within_limit": len(view) <= limit,
            })
        rows.append({
            "limit": limit,
            "sum_view_chars": total_chars,
            "sum_view_tokens": total_tokens,
            "all_head": all_head,
            "all_tail": all_tail,
            "all_near_tail": all_near_tail,
            "all_status": all_status,
            "all_essential": all_head and all_tail and all_near_tail and all_status,
            "all_within_limit": all(item["within_limit"] for item in per_case),
            "cases": per_case,
        })
    return {"limits": LIMITS, "rows": rows}


def externalize_ablation(cases: list[dict[str, object]]) -> dict[str, object]:
    """Compare model tokens and stored event chars for each threshold.

    The model view limit is fixed at SHELL_MODEL_VIEW_CHARS (current 4,000).
    Below threshold: event stores full content and model sees shell view.
    Above threshold: event/model see receipt (4k head + 1k tail + note).
    """
    rows: list[dict[str, object]] = []
    fake_path = Path("/data/tool-outputs/trc_ablation.txt")
    for threshold in EXTERNALIZE_THRESHOLDS:
        model_tokens = 0
        event_chars = 0
        externalized_cases = 0
        lossy_cases = 0
        for case in cases:
            output = str(case["output"])
            content = _shell_content(
                str(case["command"]),
                output,
                str(case.get("status", "completed")),
                int(case.get("exit_code", 0)),
            )
            if len(content) > threshold:
                receipt = build_output_receipt(content, len(content), path=fake_path)
                model = receipt
                event = receipt
                externalized_cases += 1
                if len(receipt) > SHELL_MODEL_VIEW_CHARS:
                    lossy_cases += 1
            else:
                meta = shell_projection_meta({
                    "command": str(case["command"]),
                    "status": str(case.get("status", "completed")),
                    "exit_code": int(case.get("exit_code", 0)),
                    "duration_ms": 42,
                    "output": output,
                })
                meta["output_offset"] = len(content) - len(output)
                model = compact_shell_model_view(
                    content, meta, trace_id="trc_ablation",
                    limit=SHELL_MODEL_VIEW_CHARS,
                )
                event = content
            model_tokens += estimate_tokens(model)
            event_chars += len(event)
        rows.append({
            "threshold": threshold,
            "sum_model_tokens": model_tokens,
            "sum_event_chars": event_chars,
            "externalized_cases": externalized_cases,
            "receipt_over_4k_cases": lossy_cases,
        })
    return {
        "view_limit": SHELL_MODEL_VIEW_CHARS,
        "receipt_head": TOOL_OUTPUT_RECEIPT_HEAD,
        "receipt_tail": TOOL_OUTPUT_RECEIPT_TAIL,
        "rows": rows,
    }


def main() -> int:
    cases = _make_corpus()
    truncation = truncation_ablation(cases)
    externalize = externalize_ablation(cases)
    print(json.dumps({
        "corpus": [
            {
                "name": case["name"],
                "output_chars": len(str(case["output"])),
                "full_tokens": estimate_tokens(str(case["output"])),
            }
            for case in cases
        ],
        "truncation": truncation,
        "externalize": externalize,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
