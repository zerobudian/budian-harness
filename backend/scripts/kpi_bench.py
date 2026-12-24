"""Unified local KPI benchmark for Budian Harness.

Measures harness-controlled overhead on deterministic workloads (no model or
network latency). Outputs JSON with millisecond metrics whose names end in
``_ms`` so ``kpi_gate.py`` can compare candidate runs against a baseline.

Usage:
  python3 scripts/kpi_bench.py [--runs 3] [--skip-ws] > candidate.json
  python3 scripts/kpi_bench.py [--runs 3] --out /tmp/kpi-candidate.json
  python3 scripts/kpi_bench.py --out ../docs/kpi-baseline.json  # explicit baseline refresh
  python3 scripts/kpi_bench.py --skip-ws

Without ``--out`` the JSON is only printed to stdout; the tracked
``docs/kpi-baseline.json`` is never overwritten implicitly.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _StepProvider:
    name = "scripted"

    def __init__(self, steps: int) -> None:
        self.steps = steps
        self.calls = 0

    async def stream(self, request):  # noqa: ANN001 - provider protocol
        from budian_harness.providers.base import Chunk

        self.calls += 1
        index = self.calls
        if index <= self.steps:
            yield Chunk(
                type="tool_call",
                tool_call={
                    "index": 0,
                    "id": f"c{index}",
                    "type": "function",
                    "function": {
                        "name": "read_file",
                        "arguments": json.dumps({"path": f"f{index - 1}.txt"}),
                    },
                },
            )
        else:
            yield Chunk(type="text", text="done")
        yield Chunk(type="done")


async def _scripted_runtime_once(skills: int) -> float:
    from budian_harness.config import Settings
    from budian_harness.runtime import Runtime
    from budian_harness.skills import SkillManager
    from budian_harness.store import EventStore

    tmp = Path(tempfile.mkdtemp(prefix="kpi-runtime-"))
    try:
        data = tmp / "data"
        data.mkdir()
        workspace = tmp / "ws"
        workspace.mkdir()
        for index in range(30):
            (workspace / f"f{index}.txt").write_text(
                f"hello world {index}\nline2\n", encoding="utf-8"
            )
        (workspace / "AGENTS.md").write_text("Follow rules.\n" * 50, encoding="utf-8")
        if skills:
            manager = SkillManager(data)
            for index in range(skills):
                markdown = tmp / f"s{index}.md"
                markdown.write_text(
                    f"---\nname: skill{index}\ndescription: desc {index}\n---\nbody {index}\n",
                    encoding="utf-8",
                )
                manager.install_markdown(markdown)
        settings = Settings(data_dir=data, provider="mock", serve_ui=False)
        store = EventStore(tmp / "h.sqlite3")
        runtime = Runtime(
            store,
            _StepProvider(10),
            settings,
            default_model="m",
            model_contexts={"m": 100_000},
        )
        try:
            session = store.create_session(title="kpi", workspace=str(workspace), mode="full")
            started = time.perf_counter()
            result = await runtime.start_run(
                session["id"], text="go", model="m", effort="medium"
            )
            await runtime._tasks[result["run"]["id"]]
            return time.perf_counter() - started
        finally:
            await runtime.shutdown()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _scripted_runtime_ms(runs: int, skills: int) -> float:
    # Warmup is separate from measured samples.
    asyncio.run(_scripted_runtime_once(skills))
    samples = [asyncio.run(_scripted_runtime_once(skills)) for _ in range(runs)]
    return round(statistics.median(samples) * 1000, 2)


def _median_ms(func: Callable[[], Any], *, runs: int, warmup: int = 1) -> float:
    for _ in range(warmup):
        func()
    samples: list[float] = []
    for _ in range(runs):
        started = time.perf_counter()
        func()
        samples.append(time.perf_counter() - started)
    return round(statistics.median(samples) * 1000, 2)


def _file_metrics(runs: int) -> dict[str, Any]:
    from budian_harness.tools.files import _page_lines, build_diff

    raw = b"".join(
        f"line {index:06d}: padding text for page benchmark\n".encode("utf-8")
        for index in range(120_000)
    )
    old_lines = [f"row {index}: value={index % 97} payload" for index in range(6000)]
    new_lines = list(old_lines)
    for offset in range(0, 6000, 40):
        new_lines[offset] = old_lines[offset] + " changed"

    page_ms = _median_ms(lambda: _page_lines(raw, 500, 100), runs=runs)
    diff_ms = _median_ms(
        lambda: build_diff("\n".join(old_lines) + "\n", "\n".join(new_lines) + "\n", "big.py"),
        runs=runs,
    )
    _, _, diff_text = build_diff(
        "\n".join(old_lines) + "\n", "\n".join(new_lines) + "\n", "big.py"
    )
    return {
        "read_page_5mb_ms": page_ms,
        "read_page_bytes": len(raw),
        "read_page_lines": 120_000,
        "build_diff_6000_lines_ms": diff_ms,
        "build_diff_chars": len(diff_text),
    }


def _skill_metrics(runs: int) -> dict[str, Any]:
    from budian_harness.skills import SkillManager

    tmp = Path(tempfile.mkdtemp(prefix="kpi-skills-"))
    try:
        data = tmp / "data"
        data.mkdir()
        manager = SkillManager(data)
        for index in range(20):
            markdown = tmp / f"s{index}.md"
            markdown.write_text(
                f"---\nname: skill{index}\ndescription: desc {index}\n---\nbody {index}\n",
                encoding="utf-8",
            )
            manager.install_markdown(markdown)
        return {
            "skills_20_skill_names_ms": _median_ms(manager.skill_names, runs=runs),
            "skills_20_list_skills_ms": _median_ms(manager.list_skills, runs=runs),
            "skills_count": len(manager.skill_names()),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _prompt_metrics(runs: int) -> dict[str, Any]:
    from budian_harness.runtime import build_system_prompt
    from budian_harness.tools.registry import default_registry
    from budian_harness.tools.shell import ShellManager

    def build() -> str:
        return build_system_prompt(ROOT, model="deepseek-v4.1-flash", effort="medium")

    prompt = build()
    specs = default_registry(ShellManager()).specs()
    return {
        "system_prompt_build_ms": _median_ms(build, runs=runs),
        "system_prompt_chars": len(prompt),
        "tool_schema_bytes": len(json.dumps(specs, ensure_ascii=False).encode("utf-8")),
        "tool_count": len(specs),
    }


def _ws_replay_metrics() -> dict[str, Any]:
    """Measure both WS replay protocols through the real FastAPI app."""
    from fastapi.testclient import TestClient

    from budian_harness.app import create_app
    from budian_harness.config import Settings
    from budian_harness.providers import MockProvider

    tmp = Path(tempfile.mkdtemp(prefix="kpi-ws-"))
    try:
        return _ws_replay_metrics_in(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _ws_replay_metrics_in(tmp: Path) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from budian_harness.app import create_app
    from budian_harness.config import Settings
    from budian_harness.providers import MockProvider

    app = create_app(
        Settings(data_dir=tmp / "data", provider="mock", serve_ui=False),
        provider=MockProvider(),
    )
    with TestClient(app) as client:
        def make_session(title: str) -> str:
            sid = client.post("/api/sessions", json={"title": title}).json()["id"]
            store = client.app.state.store
            for index in range(2101):
                store.append_event(
                    sid,
                    "plan.updated",
                    {"items": [{"id": f"p{index}", "text": f"t{index}", "status": "pending"}]},
                )
            return sid

        batch_sid = make_session("batch")
        legacy_sid = make_session("legacy")

        started = time.perf_counter()
        batch_frames = 0
        with client.websocket_connect(
            f"/ws/sessions/{batch_sid}?after=0&batch=1"
        ) as socket:
            while True:
                message = socket.receive_json()
                if message.get("type") == "replay.completed":
                    break
                assert message.get("type") == "replay.batch"
                batch_frames += 1
        batch_ms = round((time.perf_counter() - started) * 1000, 2)

        started = time.perf_counter()
        legacy_frames = 0
        with client.websocket_connect(
            f"/ws/sessions/{legacy_sid}?after=0"
        ) as socket:
            while True:
                message = socket.receive_json()
                if message.get("type") == "replay.completed":
                    break
                legacy_frames += 1
        legacy_ms = round((time.perf_counter() - started) * 1000, 2)

    return {
        "ws_batch_replay_ms": batch_ms,
        "ws_legacy_replay_ms": legacy_ms,
        "ws_batch_frames": batch_frames,
        "ws_legacy_frames": legacy_frames,
    }


def collect_metrics(*, runs: int = 3, skip_ws: bool = False) -> dict[str, Any]:
    if isinstance(runs, bool) or not isinstance(runs, int) or runs < 1:
        raise ValueError("runs must be an integer >= 1")
    metrics: dict[str, Any] = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "platform": f"{sys.platform}-{platform.machine()}",
        "runs": runs,
    }
    metrics["runtime_10_steps_skills0_ms"] = _scripted_runtime_ms(runs, 0)
    metrics["runtime_10_steps_skills20_ms"] = _scripted_runtime_ms(runs, 20)
    metrics.update(_file_metrics(runs))
    metrics.update(_skill_metrics(runs))
    metrics.update(_prompt_metrics(runs))
    if not skip_ws:
        metrics.update(_ws_replay_metrics())
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--skip-ws", action="store_true")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="explicit output path; omit to print JSON to stdout only",
    )
    args = parser.parse_args(argv)
    if args.runs < 1:
        print(f"--runs must be >= 1 (got {args.runs})", file=sys.stderr)
        return 2
    metrics = collect_metrics(runs=args.runs, skip_ws=args.skip_ws)
    rendered = json.dumps(metrics, ensure_ascii=False, indent=2)
    print(rendered)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")
        print(f"written to {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
