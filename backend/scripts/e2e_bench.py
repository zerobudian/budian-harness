"""End-to-end latency benchmark with a real server and keep-alive client.

Complements bench.py (cold import) and tool_bench.py (tool body): this measures
what a user feels — server boot, warm HTTP round trip, session creation, and one
complete mock run (model decision -> tool-free answer -> persisted).

Usage: python3 scripts/e2e_bench.py [--runs 10]
"""

from __future__ import annotations

import argparse
import json
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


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
    timeout: float = 90,
) -> float:
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        if server is not None:
            code = server.poll()
            if code is not None:
                tail = _log_tail(log_path)
                raise RuntimeError(
                    f"server exited with code {code} before becoming healthy"
                    + (f": {tail}" if tail else "")
                )
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                if r.status == 200:
                    return time.perf_counter() - start
        except Exception:
            time.sleep(0.02)
    raise TimeoutError("server never became healthy")


def _verify_owned(
    port: int,
    server: subprocess.Popen,
    data_dir: Path,
    log_path: Path | None = None,
) -> None:
    """Confirm the healthy endpoint is this child, not a pre-existing service."""
    code = server.poll()
    if code is not None:
        tail = _log_tail(log_path)
        raise RuntimeError(
            f"server child exited with code {code}" + (f": {tail}" if tail else "")
        )
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
            health = json.loads(r.read() or b"{}")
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
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/sessions", timeout=5) as r:
            sessions = json.loads(r.read() or b"{}").get("sessions") or []
    except Exception as exc:
        raise RuntimeError(f"could not verify fresh session store: {exc}") from exc
    if sessions:
        raise RuntimeError(
            f"port {port} already has {len(sessions)} session(s); refusing to reuse it"
        )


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


def _install_signal_exits() -> dict[int, object]:
    """Turn SIGINT/SIGTERM into SystemExit so main()'s finally cleanup runs."""
    previous: dict[int, object] = {}
    if threading.current_thread() is not threading.main_thread():
        return previous

    def _exit(signum, _frame):
        raise SystemExit(128 + signum)

    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            previous[signum] = signal.getsignal(signum)
            signal.signal(signum, _exit)
        except (ValueError, OSError):
            pass
    return previous


def _restore_signal_handlers(previous: dict[int, object]) -> None:
    for signum, handler in previous.items():
        try:
            signal.signal(signum, handler)
        except (ValueError, OSError):
            pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument(
        "--port", type=int, default=0,
        help="0 picks a free ephemeral port; an explicit port must be free",
    )
    args = parser.parse_args()

    previous_signals = _install_signal_exits()
    root: Path | None = None
    data_dir: Path | None = None
    log_path: Path | None = None
    log_file = None
    server = None
    mock_run_timeouts = 0
    boot = 0.0
    health: list[float] = []
    creates: list[float] = []
    runs: list[float] = []
    run_attempts = 0
    port = 0
    error: str | None = None
    try:
        port = _pick_free_port(args.port)
        root = Path(tempfile.mkdtemp(prefix="e2e-bench-"))
        data_dir = root / "data"
        data_dir.mkdir()
        log_path = root / "server.log"
        log_file = log_path.open("wb")
        server = subprocess.Popen(
            [PY, "-m", "budian_harness", "--data-dir", str(data_dir), "--mock",
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(Path.home())},
            stdout=log_file, stderr=subprocess.STDOUT,
        )
        boot = _wait_health(port, server, log_path)
        _verify_owned(port, server, data_dir, log_path)
        conn = _keepalive_client(port)
        try:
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
            run_attempts = min(args.runs, 5)
            for i in range(min(args.runs, 5)):
                if server.poll() is not None:
                    raise RuntimeError(
                        f"server exited during benchmark with code {server.returncode}"
                    )
                status, session = _request(conn, "POST", "/api/sessions", {"title": f"r{i}"})
                sid = session["id"]
                started = time.perf_counter()
                _request(conn, "POST", f"/api/sessions/{sid}/messages",
                         {"text": "只回复：好", "mode": "full"})
                completed = False
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise RuntimeError(
                            f"server exited during run with code {server.returncode}"
                        )
                    _, events = _request(conn, "GET", f"/api/sessions/{sid}/events?limit=200")
                    if any(e.get("type") == "run.completed" for e in events.get("events", [])):
                        completed = True
                        break
                    time.sleep(0.01)
                if completed:
                    runs.append(time.perf_counter() - started)
                else:
                    mock_run_timeouts += 1
        finally:
            try:
                conn.close()
            except Exception:
                pass
    except (RuntimeError, TimeoutError, OSError, KeyError, ValueError) as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if log_file is not None:
            try:
                log_file.close()
            except OSError:
                pass
        if server is not None:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
            else:
                server.wait()
        if (
            root is not None
            and root.parent == Path(tempfile.gettempdir())
            and root.name.startswith("e2e-bench-")
        ):
            shutil.rmtree(root, ignore_errors=True)
        _restore_signal_handlers(previous_signals)

    runs_ok = (
        error is None
        and run_attempts > 0
        and len(runs) == run_attempts
        and mock_run_timeouts == 0
    )
    result = {
        "port": port,
        "server_pid": server.pid if server is not None else None,
        "server_boot_ms": round(boot * 1000, 1),
        "warm_health_keepalive": _stats(health) if health else None,
        "session_create_keepalive": _stats(creates) if creates else None,
        "mock_run_total": _stats(runs) if runs else None,
        "mock_run_attempted": run_attempts,
        "mock_run_timeouts": mock_run_timeouts,
        "status": "PASS" if runs_ok else "FAIL",
    }
    if error is not None:
        result["error"] = error
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if runs_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
