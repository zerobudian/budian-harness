"""Real performance baseline for Budian Harness.

Measures what we actually change:
  * cold import time (module graph load)
  * cold start -> /api/health ready (server boot)
  * hot request latency (/api/health, /api/models, session create)
  * RSS after boot
  * system prompt size and tool schema bytes
  * full test-suite duration (optional, --tests)

Usage:
  python3 scripts/bench.py [--runs 5] [--tests] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _time_import() -> float:
    code = "import budian_harness.app; import budian_harness.runtime; import budian_harness.prompt_guidance"
    start = time.perf_counter()
    subprocess.run([PY, "-c", code], cwd=ROOT, check=True, env={**os.environ, "PYTHONPATH": str(ROOT)})
    return time.perf_counter() - start


def _rss_kb(pid: int) -> int:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return 0


def _wait_health(port: int, timeout: float = 60) -> float:
    start = time.perf_counter()
    deadline = start + timeout
    while time.perf_counter() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
                if response.status == 200:
                    return time.perf_counter() - start
        except Exception:
            time.sleep(0.05)
    raise TimeoutError("backend did not become healthy")


def _get(port: int, path: str) -> float:
    start = time.perf_counter()
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=10) as response:
        response.read()
    return time.perf_counter() - start


def _post(port: int, path: str, payload: dict) -> float:
    import urllib.request

    data = json.dumps(payload).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data,
        headers={"content-type": "application/json"}, method="POST",
    )
    start = time.perf_counter()
    with urlopen(request, timeout=10) as response:
        response.read()
    return time.perf_counter() - start


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--tests", action="store_true", help="also time the full suite")
    parser.add_argument("--json", type=Path, default=ROOT.parent / "docs" / "bench-baseline.json")
    args = parser.parse_args()

    cold_imports = [_time_import() for _ in range(max(1, args.runs // 2 or 1))]

    data_dir = ROOT / ".bench-runtime"
    data_dir.mkdir(exist_ok=True)
    env = {**os.environ, "BUDIAN_PROVIDER": "mock"}
    server = subprocess.Popen(
        [PY, "-m", "budian_harness", "--data-dir", str(data_dir), "--host", "127.0.0.1", "--port", str(args.port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        boot = _wait_health(args.port)
        # warm up
        _get(args.port, "/api/health")
        health = [_get(args.port, "/api/health") for _ in range(args.runs)]
        models = [_get(args.port, "/api/models") for _ in range(args.runs)]
        sessions = [_post(args.port, "/api/sessions", {"title": "bench"}) for _ in range(args.runs)]
        rss = _rss_kb(server.pid)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    sys.path.insert(0, str(ROOT))
    from budian_harness.runtime import build_system_prompt
    from budian_harness.tools.registry import default_registry
    from budian_harness.tools.shell import ShellManager

    prompt = build_system_prompt(ROOT, model="deepseek-v4.1-flash", effort="medium")
    tools = default_registry(ShellManager()).specs()
    tool_bytes = len(json.dumps(tools, ensure_ascii=False).encode())

    suite_seconds = None
    if args.tests:
        start = time.perf_counter()
        subprocess.run([PY, "-m", "pytest", "-q"], cwd=ROOT, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        suite_seconds = time.perf_counter() - start

    def stats(values):
        return {
            "median_ms": round(statistics.median(values) * 1000, 2),
            "min_ms": round(min(values) * 1000, 2),
            "max_ms": round(max(values) * 1000, 2),
        }

    result = {
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "platform": f"{sys.platform}-{os.uname().machine}",
        "cold_import": stats(cold_imports),
        "cold_start_health": round(boot * 1000, 1),
        "hot_health": stats(health),
        "hot_models": stats(models),
        "hot_session_create": stats(sessions),
        "rss_mb": round(rss / 1024, 1),
        "system_prompt_chars": len(prompt),
        "tool_schema_bytes": tool_bytes,
        "tool_count": len(tools),
        "full_suite_seconds": round(suite_seconds, 1) if suite_seconds else None,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwritten to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
