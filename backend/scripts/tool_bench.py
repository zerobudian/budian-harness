"""Tool-call latency floor benchmark (local, no network).

Measures the harness-side cost of one tool call: dispatch + approval + tool body
+ result serialization. Shell also includes process spawn, which is the OS floor
on this device (~33ms observed).

Usage: python3 scripts/tool_bench.py [--runs 20]
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

import asyncio
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _stats(values: list[float]) -> dict:
    return {
        "median_ms": round(statistics.median(values) * 1000, 2),
        "min_ms": round(min(values) * 1000, 2),
        "max_ms": round(max(values) * 1000, 2),
    }


async def _time_call(runtime: Runtime, call: dict, workspace: Path, sid: str, runs: int) -> list[float]:
    samples: list[float] = []
    for _ in range(runs):
        started = time.perf_counter()
        await runtime._execute_tool_call(
            call, session_id=sid, run_id="bench", workspace=workspace,
            mode="full", step=1, allowed_tools=None,
        )
        samples.append(time.perf_counter() - started)
    return samples


async def main(runs: int) -> dict:
    if runs < 1:
        raise ValueError("runs must be >= 1")
    with tempfile.TemporaryDirectory(prefix="tool-bench-") as tmp_name:
        tmp = Path(tmp_name)
        store = EventStore(tmp / "h.sqlite3")
        runtime = Runtime(store, MockProvider(), Settings(data_dir=tmp, provider="mock", serve_ui=False),
                          default_model="m", model_contexts={"m": 100_000})
        workspace = tmp / "ws"
        workspace.mkdir()
        sid = store.create_session(title="bench", workspace=str(workspace), mode="full")["id"]

        (workspace / "small.txt").write_text("hello", encoding="utf-8")
        (workspace / "big.txt").write_text("x" * 200_000, encoding="utf-8")
        for i in range(50):
            (workspace / f"f{i}.txt").write_text("y", encoding="utf-8")

        def call(name: str, args: dict) -> dict:
            return {"id": f"c_{name}_{time.time_ns()}", "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}

        result = {
            "platform": "linux-aarch64",
            "runs": runs,
            "read_small": _stats(await _time_call(runtime, call("read_file", {"path": "small.txt"}), workspace, sid, runs)),
            "read_big_first": None,
            "shell_true": None,
            "list_dir": _stats(await _time_call(runtime, call("list_dir", {"path": "."}), workspace, sid, runs)),
            "search_history": _stats(await _time_call(runtime, call("search_history", {"query": "zzz"}), workspace, sid, runs)),
        }
        # 大文件首读（会真正读盘）
        started = time.perf_counter()
        await runtime._execute_tool_call(call("read_file", {"path": "big.txt"}),
                                         session_id=sid, run_id="bench", workspace=workspace,
                                         mode="full", step=1, allowed_tools=None)
        result["read_big_first"] = {"median_ms": round((time.perf_counter() - started) * 1000, 2)}

        shell_samples = await _time_call(runtime, call("shell", {"command": "true"}), workspace, sid, max(3, runs // 4))
        result["shell_true"] = _stats(shell_samples)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=20)
    args = parser.parse_args()
    if args.runs < 1:
        print(f"--runs must be >= 1 (got {args.runs})", file=sys.stderr)
        raise SystemExit(2)
    asyncio.run(main(args.runs))
