"""Offline regressions for the 1.3.1-1223 scripts audit fixes.

Covers kpi_gate strict metric validation (L46), ui_screenshots report checks
(L47), eval_suite selection/temp cleanup (L48/M25), kpi_bench/tool_bench temp
cleanup and --runs validation (M25), bench/e2e_bench port+ownership checks
(M24), and e2e_real_matrix private outside path + non-empty asset validation
(L49/L51). No browser, network provider or real user data is touched.
"""

from __future__ import annotations

import asyncio
import http.server
import importlib.util
import json
import shutil
import socket
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]
SCRIPTS = BACKEND / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_fix_{name}", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- L46 kpi_gate ----------------------------------------------------------

def test_kpi_gate_rejects_nan_inf_negative_and_non_numeric(tmp_path: Path, capsys):
    gate = _load("kpi_gate")
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"a_ms": 100}), encoding="utf-8")

    for bad in (float("nan"), float("inf"), -5.0):
        report = gate.compare_metrics({"a_ms": 100}, {"a_ms": bad})
        assert report["passed"] is False, bad
        assert report["invalid"], bad

    for bad in (float("nan"), float("inf"), -5.0):
        report = gate.compare_metrics({"a_ms": bad}, {"a_ms": 100})
        assert report["passed"] is False, bad
        assert report["invalid"], bad

    for kwargs in ({"tolerance": float("nan")}, {"tolerance": -0.1},
                   {"tolerance": float("inf")},
                   {"abs_floor_ms": float("nan")}, {"abs_floor_ms": -0.5}):
        with pytest.raises(ValueError):
            gate.compare_metrics({"a_ms": 1}, {"a_ms": 1}, **kwargs)

    candidate = tmp_path / "candidate.json"
    candidate.write_text('{"a_ms": NaN}', encoding="utf-8")
    assert gate.main([str(base), str(candidate)]) == 2
    assert "NaN" in capsys.readouterr().err

    candidate.write_text('{"a_ms": -1}', encoding="utf-8")
    assert gate.main([str(base), str(candidate)]) == 1
    assert json.loads(capsys.readouterr().out)["passed"] is False

    # Existing contract still holds for finite, non-negative inputs.
    candidate.write_text('{"a_ms": 101}', encoding="utf-8")
    assert gate.main([str(base), str(candidate)]) == 0


# --- L47 ui_screenshots ----------------------------------------------------

def test_ui_screenshots_picker_and_report_checks():
    shots = _load("ui_screenshots")
    states = {"min": {"ariaValueText": "Low"}, "max": {"ariaValueText": "Ultra"}}
    assert shots._picker_extremes_ok(states) is True
    assert shots._picker_extremes_ok(
        {"min": {"ariaValueText": "Low"}, "max": {"ariaValueText": "High"}}
    ) is False
    assert shots._picker_extremes_ok(
        {"min": {"ariaValueText": "Ultra"}, "max": {"ariaValueText": "Low"}}
    ) is False
    assert shots._picker_extremes_ok({"min": None, "max": None}) is False

    checks = {key: True for key in shots.REQUIRED_CHECKS}
    assert shots._report_ok({"checks": checks}, []) is True
    assert shots._report_ok({"checks": checks}, ["console error"]) is False
    broken = dict(checks, console_errors_empty=False)
    assert shots._report_ok({"checks": broken}, []) is False
    missing = {key: value for key, value in checks.items() if key != "ws_connected"}
    assert shots._report_ok({"checks": missing}, []) is False
    assert shots._report_ok({}, []) is False


# --- L48/M25 eval_suite ----------------------------------------------------

def test_eval_suite_unknown_task_exits_2_for_list_and_dry_run(monkeypatch, capsys):
    suite = _load("eval_suite")
    for mode in ("--list", "--dry-run"):
        monkeypatch.setattr(sys, "argv", ["eval_suite.py", mode, "--task", "NOPE"])
        assert suite.main() == 2, mode
        captured = capsys.readouterr()
        assert "unknown tasks: NOPE" in captured.err
        assert captured.out == ""


def test_eval_suite_run_task_cleans_workspace(monkeypatch):
    suite = _load("eval_suite")
    seen: dict[str, Path] = {}

    def fake_runner(base, task, model, effort, timeout, workspace, *,
                    keep_workspace=False):
        seen["ws"] = workspace
        (workspace / "artifact.txt").write_text("made by agent", encoding="utf-8")
        return {"status": "verified", "workspace": str(workspace)}

    monkeypatch.setattr(suite, "_run_task_in_workspace", fake_runner)
    result = suite.run_task("http://offline", {"name": "probe"}, "m", "low", 1)
    assert result["status"] == "verified"
    assert not seen["ws"].exists(), "default run must remove its workspace"

    kept = suite.run_task(
        "http://offline", {"name": "probe"}, "m", "low", 1, keep_workspace=True
    )
    assert kept["status"] == "verified"
    assert seen["ws"].is_dir(), "explicit keep_workspace preserves the dir"
    shutil.rmtree(seen["ws"], ignore_errors=True)


# --- M25 kpi_bench / tool_bench --------------------------------------------

def test_kpi_bench_rejects_zero_runs_and_cleans_temp(monkeypatch, tmp_path, capsys):
    kpi = _load("kpi_bench")
    assert kpi.main(["--runs", "0"]) == 2
    assert "runs must be >= 1" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    metrics = kpi.collect_metrics(runs=1, skip_ws=True)
    assert metrics["runtime_10_steps_skills0_ms"] > 0
    assert list(tmp_path.iterdir()) == [], "kpi_bench must not leak temp dirs"


def test_tool_bench_rejects_zero_runs_and_cleans_temp(monkeypatch, tmp_path, capsys):
    tool = _load("tool_bench")
    with pytest.raises(ValueError):
        asyncio.run(tool.main(0))

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    result = asyncio.run(tool.main(1))
    assert result["runs"] == 1
    assert result["read_small"]["median_ms"] >= 0
    assert list(tmp_path.iterdir()) == [], "tool_bench must not leak temp dirs"
    capsys.readouterr()


# --- M24 bench / e2e_bench -------------------------------------------------

class _StubServer:
    def __init__(self, code=None):
        self.code = code
        self.pid = 12345

    def poll(self):
        return self.code


def _free_port() -> tuple[socket.socket, int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock, int(sock.getsockname()[1])


def test_bench_rejects_occupied_port_and_detects_dead_child(tmp_path):
    bench = _load("bench")
    e2e_bench = _load("e2e_bench")
    sock, port = _free_port()
    try:
        with pytest.raises(RuntimeError):
            bench._pick_free_port(port)
        with pytest.raises(RuntimeError):
            e2e_bench._pick_free_port(port)
    finally:
        sock.close()

    # Dead child is detected before any HTTP request is attempted.
    log = tmp_path / "server.log"
    with pytest.raises(RuntimeError, match="exited with code 1"):
        bench._wait_health(1, _StubServer(1), log)
    with pytest.raises(RuntimeError, match="exited with code 1"):
        e2e_bench._wait_health(1, _StubServer(1), log)


def _start_http_stub(health: dict, sessions: dict):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: D401 - silence test server
            return

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/health":
                payload = health
            elif path == "/api/sessions":
                payload = sessions
            else:
                payload = {"detail": "not found"}
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, int(server.server_address[1])


def test_verify_owned_rejects_preexisting_service(tmp_path):
    bench = _load("bench")
    e2e_bench = _load("e2e_bench")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "harness.sqlite3").write_text("", encoding="utf-8")

    server, port = _start_http_stub(
        {"ok": True, "provider": "mock"}, {"sessions": [{"id": "pre-existing"}]}
    )
    try:
        for module in (bench, e2e_bench):
            with pytest.raises(RuntimeError, match="already has 1 session"):
                module._verify_owned(port, _StubServer(), data_dir)
    finally:
        server.shutdown()
        server.server_close()

    server, port = _start_http_stub(
        {"ok": True, "provider": "router"}, {"sessions": []}
    )
    try:
        with pytest.raises(RuntimeError, match="expected the freshly started mock"):
            bench._verify_owned(port, _StubServer(), data_dir)
    finally:
        server.shutdown()
        server.server_close()


def test_e2e_bench_occupied_port_fails_without_pass(monkeypatch, capsys):
    e2e_bench = _load("e2e_bench")
    sock, port = _free_port()
    try:
        monkeypatch.setattr(
            sys, "argv", ["e2e_bench.py", "--port", str(port), "--runs", "1"]
        )
        assert e2e_bench.main() == 1
    finally:
        sock.close()
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "FAIL"
    assert "error" in report and str(port) in report["error"]


# --- L49/L51 e2e_real_matrix ------------------------------------------------

def test_e2e_real_matrix_private_outside_and_asset_extraction():
    matrix = _load("e2e_real_matrix")
    root = Path("/tmp/e2e-matrix-unit-root")
    outside = matrix.approval_outside_path(root)
    assert outside == root / "outside.txt"
    assert outside.parent == root
    assert outside.name != "e2e-outside.txt"

    source = (SCRIPTS / "e2e_real_matrix.py").read_text(encoding="utf-8")
    assert "/tmp/e2e-outside.txt" not in source

    html = """<link href='ui.css?v=1'>
    <script src="./app.js"></script>
    <script src="/assets/x.js#frag"></script>
    <a href="https://example.com/x.js">x</a>
    <img src="data:image/png;base64,AA">"""
    assets, local = matrix.local_asset_paths(html)
    assert local == ["app.js", "assets/x.js", "ui.css"]
    assert len(assets) == 5
    assert matrix.local_asset_paths("<html><body>no assets</body></html>") == ([], [])
