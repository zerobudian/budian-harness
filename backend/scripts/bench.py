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
import socket
import statistics
import subprocess
import sys
import tempfile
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


def _pick_free_port(preferred: int = 0) -> int:
    """Return an ephemeral port, or verify an explicitly requested port is free."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", max(0, preferred)))
        port = int(sock.getsockname()[1])
    except OSError as exc:
        raise RuntimeError(
            f"port {preferred} is not available on 127.0.0.1: {exc}"
        ) from exc
    finally:
        sock.close()
    if port <= 0:
        raise RuntimeError(f"could not allocate a free port for requested {preferred}")
    return port


def _log_tail(log_path: Path | None, limit: int = 800) -> str:
    if log_path is None:
        return ""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:].strip()


def _wait_health(
    port: int,
    server: subprocess.Popen | None = None,
    log_path: Path | None = None,
    timeout: float = 60,
) -> float:
    start = time.perf_counter()
    deadline = start + timeout
    while time.perf_counter() < deadline:
        if server is not None:
            code = server.poll()
            if code is not None:
                tail = _log_tail(log_path)
                raise RuntimeError(
                    f"backend exited with code {code} before becoming healthy"
                    + (f": {tail}" if tail else "")
                )
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
                if response.status == 200:
                    return time.perf_counter() - start
        except Exception:
            time.sleep(0.05)
    raise TimeoutError("backend did not become healthy")


def _verify_owned(
    port: int,
    server: subprocess.Popen,
    data_dir: Path,
    log_path: Path | None = None,
) -> None:
    """Confirm the healthy endpoint belongs to this child and its fresh data dir."""
    code = server.poll()
    if code is not None:
        tail = _log_tail(log_path)
        raise RuntimeError(
            f"backend child exited with code {code}"
            + (f": {tail}" if tail else "")
        )
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as response:
            health = json.loads(response.read() or b"{}")
    except Exception as exc:
        raise RuntimeError(f"could not verify health ownership: {exc}") from exc
    if not isinstance(health, dict) or health.get("ok") is not True:
        raise RuntimeError(f"unexpected health payload from port {port}: {health!r}")
    if health.get("provider") != "mock":
        raise RuntimeError(
            f"port {port} is serving provider {health.get('provider')!r}, expected the "
            "freshly started mock backend"
        )
    if not (data_dir / "harness.sqlite3").is_file():
        raise RuntimeError(
            f"backend on port {port} did not create its own database in {data_dir}"
        )
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/sessions", timeout=5) as response:
            sessions = json.loads(response.read() or b"{}").get("sessions") or []
    except Exception as exc:
        raise RuntimeError(f"could not verify fresh session store: {exc}") from exc
    if sessions:
        raise RuntimeError(
            f"port {port} already has {len(sessions)} session(s); refusing to reuse it"
        )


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
    parser.add_argument(
        "--port", type=int, default=0,
        help="0 picks a free ephemeral port; an explicit port must be free",
    )
    parser.add_argument("--tests", action="store_true", help="also time the full suite")
    parser.add_argument("--json", type=Path, default=ROOT.parent / "docs" / "bench-baseline.json")
    args = parser.parse_args()

    cold_imports = [_time_import() for _ in range(max(1, args.runs // 2 or 1))]

    try:
        port = _pick_free_port(args.port)
    except RuntimeError as exc:
        print(f"bench: {exc}", file=sys.stderr)
        return 2
    env = {**os.environ, "BUDIAN_PROVIDER": "mock"}
    with tempfile.TemporaryDirectory(prefix="budian-bench-") as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        log_path = tmp_path / "server.log"
        server: subprocess.Popen | None = None
        with log_path.open("wb") as log_file:
            server = subprocess.Popen(
                [PY, "-m", "budian_harness", "--data-dir", str(data_dir),
                 "--host", "127.0.0.1", "--port", str(port)],
                cwd=ROOT, env=env, stdout=log_file, stderr=subprocess.STDOUT,
            )
            try:
                boot = _wait_health(port, server, log_path)
                _verify_owned(port, server, data_dir, log_path)
                # warm up
                _get(port, "/api/health")
                health = [_get(port, "/api/health") for _ in range(args.runs)]
                models = [_get(port, "/api/models") for _ in range(args.runs)]
                sessions = [_post(port, "/api/sessions", {"title": "bench"}) for _ in range(args.runs)]
                rss = _rss_kb(server.pid)
                server_pid = server.pid
            finally:
                if server is not None and server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        try:
                            server.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            pass
                elif server is not None:
                    server.wait()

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
        "port": port,
        "server_pid": server_pid,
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
