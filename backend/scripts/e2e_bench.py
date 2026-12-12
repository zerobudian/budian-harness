"""End-to-end latency benchmark with a real server and keep-alive client.

Complements bench.py (cold import) and tool_bench.py (tool body): this measures
what a user feels — server boot, warm HTTP round trip, session creation, and one
complete mock run (model decision -> tool-free answer -> persisted).

Usage: python3 scripts/e2e_bench.py [--runs 10]
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _wait_health(port: int, timeout: float = 90) -> float:
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                if r.status == 200:
                    return time.perf_counter() - start
        except Exception:
            time.sleep(0.02)
    raise TimeoutError("server never became healthy")


def _keepalive_client(port: int):
    import http.client

    return http.client.HTTPConnection("127.0.0.1", port, timeout=30)


def _request(conn, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    body = None if payload is None else json.dumps(payload).encode()
    headers = {"content-type": "application/json"} if body else {}
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    raw = response.read()
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return response.status, data


def _stats(values: list[float]) -> dict:
    return {
        "median_ms": round(statistics.median(values) * 1000, 2),
        "min_ms": round(min(values) * 1000, 2),
        "max_ms": round(max(values) * 1000, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--port", type=int, default=8897)
    args = parser.parse_args()

    data_dir = Path(tempfile.mkdtemp(prefix="e2e-bench-"))
    server = subprocess.Popen(
        [PY, "-m", "budian_harness", "--data-dir", str(data_dir), "--mock",
         "--host", "127.0.0.1", "--port", str(args.port)],
        cwd=ROOT, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(Path.home())},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        boot = _wait_health(args.port)
        conn = _keepalive_client(args.port)
        _request(conn, "GET", "/api/health")
        health = []
        for _ in range(args.runs):
            started = time.perf_counter()
            _request(conn, "GET", "/api/health")
            health.append(time.perf_counter() - started)

        creates = []
        for i in range(args.runs):
            started = time.perf_counter()
            _request(conn, "POST", "/api/sessions", {"title": f"b{i}"})
            creates.append(time.perf_counter() - started)

        runs = []
        for i in range(min(args.runs, 5)):
            status, session = _request(conn, "POST", "/api/sessions", {"title": f"r{i}"})
            sid = session["id"]
            started = time.perf_counter()
            _request(conn, "POST", f"/api/sessions/{sid}/messages",
                     {"text": "只回复：好", "mode": "full"})
            deadline = time.time() + 30
            while time.time() < deadline:
                _, events = _request(conn, "GET", f"/api/sessions/{sid}/events?limit=200")
                if any(e.get("type") == "run.completed" for e in events.get("events", [])):
                    break
                time.sleep(0.01)
            runs.append(time.perf_counter() - started)
        conn.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()

    result = {
        "server_boot_ms": round(boot * 1000, 1),
        "warm_health_keepalive": _stats(health),
        "session_create_keepalive": _stats(creates),
        "mock_run_total": _stats(runs),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
