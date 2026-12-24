"""Regression tests for the desktop-ops audit fixes in 1.3.1-1223.

Covers (tree tree-320ab6383df2307b, task wk-desktop):
* M23: per-launch sidecar token + challenge-response before navigation.
* L40: release version gate includes the SDK and frontend APP_VERSION.
* L41: Actions pinned by commit SHA, least-privilege permissions, pinned
  pip/PyInstaller versions in the sidecar build script.
* L42: SDK cancel on Windows/terminate exits as cancelled/130, not error/1.
* L43: ic13/ic14 ICNS chunks carry 256/512 px payloads.
* L44: Linux folder picker only treats a clean exit 1 as user cancel and
  falls back to kdialog on real failures.
* L45: pet position clamping follows the saved point's monitor, not primary.

No cargo/rustc is required: the Rust checks are static source contracts and
the executable parts (splash JS, SDK, workflow Python, icon binary) run for
real.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LIB_RS = ROOT / "src-tauri" / "src" / "lib.rs"
TAURI_CONF = ROOT / "src-tauri" / "tauri.conf.json"
CAPABILITY = ROOT / "src-tauri" / "capabilities" / "default.json"
BUILD_RS = ROOT / "src-tauri" / "build.rs"
SPLASH = ROOT / "dist" / "desktop-splash.html"
WORKFLOW = ROOT / ".github" / "workflows" / "desktop-build.yml"
SIDECAR_SCRIPT = ROOT / "desktop" / "build-sidecar.sh"
SDK_CLIENT = ROOT / "sdk" / "python" / "budian_harness_sdk" / "client.py"
SDK_README = ROOT / "sdk" / "python" / "README.md"
ICON_ICNS = ROOT / "src-tauri" / "icons" / "icon.icns"
GEN_ICONS = ROOT / "src-tauri" / "icons" / "gen_icons.py"

COMMANDS = [
    "open_external_url",
    "pick_folder",
    "xiaolan_open",
    "xiaolan_close",
    "xiaolan_set_size",
    "xiaolan_reset_position",
    "xiaolan_position",
    "xiaolan_drag_start",
    "desktop_auth_token",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _python_blocks(step: dict) -> list[str]:
    run = step.get("run", "")
    return re.findall(r"<<'PY'\n(.*?)\nPY(?:\n|$)", run, flags=re.S)


def _step_index(steps: list[dict], name: str) -> int:
    for index, step in enumerate(steps):
        if step.get("name") == name:
            return index
    raise AssertionError(f"step not found: {name}")


def _workflow() -> dict:
    data = yaml.safe_load(_read(WORKFLOW))
    assert isinstance(data, dict)
    return data


# --------------------------------------------------------------------------
# M23: local sidecar identity (token + challenge-response before navigation)
# --------------------------------------------------------------------------


def test_m23_rust_uses_per_launch_token_and_always_launches_bundled_sidecar():
    lib = _read(LIB_RS)
    assert 'const DESKTOP_TOKEN_ENV: &str = "BUDIAN_DESKTOP_TOKEN";' in lib
    # 32 bytes (64 lowercase hex chars) from the OS CSPRNG.
    assert "os_random_bytes(32)" in lib
    assert "BCryptGenRandom" in lib
    assert 'File::open("/dev/urandom")' in lib
    assert "HEX[(byte >> 4) as usize]" in lib
    assert "fn desktop_token() -> &'static str" in lib

    # Token command: Some(token) only when a bundled sidecar exists, None in
    # dev/backend-first mode (so the splash can keep the health fallback).
    assert "fn desktop_auth_token(app: AppHandle) -> Option<String>" in lib
    token_fn = lib[lib.index("fn desktop_auth_token"):lib.index("fn sidecar_bind_host")]
    assert "if sidecar_path(&app).is_some()" in token_fn
    assert "Some(desktop_token().to_string())" in token_fn
    assert "None" in token_fn

    # The sidecar receives the token via env (not argv, not HTTP).
    ensure = lib[lib.index("fn ensure_backend"):lib.index("fn open_external_url")]
    assert ".env(DESKTOP_TOKEN_ENV, token)" in ensure
    assert "sidecar_path(app)" in ensure
    # No "port open => reuse whatever listens there" shortcut anymore.
    assert "port_is_open" not in ensure

    # setup: packaged sidecar is launched regardless of a pre-existing
    # listener; the 1200ms wait only remains for the dev/backend-first path.
    setup = lib[lib.index("pub fn run()"):]
    sidecar_branch = setup[setup.index("if sidecar_path(&handle).is_some()"):]
    branch_head = sidecar_branch[:sidecar_branch.index("let deadline")]
    assert "ensure_backend(&handle);" in branch_head
    assert "port_is_open" not in branch_head


def test_m23_command_wired_in_build_rs_capability_and_handler():
    build = _read(BUILD_RS)
    listed = re.search(r"\.commands\(&\[(.*?)\]\)", build, re.S)
    assert listed
    assert re.findall(r'"([^"]+)"', listed.group(1)) == COMMANDS

    caps = json.loads(_read(CAPABILITY))
    assert "allow-desktop-auth-token" in caps["permissions"]
    assert caps["remote"]["urls"] == [
        "http://127.0.0.1:8787/*",
        "http://localhost:8787/*",
    ]

    lib = _read(LIB_RS)
    handler = re.search(r"generate_handler!\[(.*?)\]", lib, re.S)
    assert handler
    registered = re.findall(r"\b([a-z_][a-z0-9_]*)\b", handler.group(1))
    assert registered == COMMANDS
    assert registered.index("desktop_auth_token") > registered.index("xiaolan_drag_start")


def _node_splash(mode: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    harness = r"""
const fs = require('fs');
const vm = require('vm');
const crypto = require('crypto');
const mode = process.env.SPLASH_MODE;
const token = 'a'.repeat(64);
const html = fs.readFileSync(process.env.SPLASH_FILE, 'utf8');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
if (scripts.length !== 1) throw new Error('expected one inline script');
const navigations = [];
const fetches = [];
const invokes = [];
const note = {hidden: true, textContent: ''};
const bridge = {
  async invoke(cmd) {
    invokes.push(cmd);
    if (mode === 'token-null') return null;
    if (mode === 'invoke-error') throw new Error('denied');
    return token;
  },
};
const fetchMock = async (url) => {
  fetches.push(String(url));
  if (String(url).includes('/api/desktop/verify')) {
    const nonce = new URL(String(url)).searchParams.get('nonce');
    if (mode === 'ok' || mode === 'token-null') {
      const proof = crypto.createHash('sha256').update(token + ':' + nonce, 'utf8').digest('hex');
      return {status: 200, ok: true, json: async () => ({proof})};
    }
    if (mode === 'bad-proof') {
      return {status: 200, ok: true, json: async () => ({proof: '0'.repeat(64)})};
    }
    if (mode === 'forbidden') {
      return {status: 403, ok: false, json: async () => ({detail: 'forbidden'})};
    }
    throw new Error('unexpected verify mode');
  }
  // Plain health fallback is only allowed in the no-sidecar dev path.
  return {status: 200, ok: true, json: async () => ({ok: true})};
};
const window = {__TAURI_INTERNALS__: {invoke: bridge.invoke}};
const context = {
  window,
  document: {getElementById: (id) => (id === 'note' ? note : null)},
  fetch: fetchMock,
  location: {replace: (url) => navigations.push(url)},
  setTimeout: () => 0,
  clearTimeout: () => {},
  Date,
  console,
  crypto: crypto.webcrypto,
  Uint8Array,
};
vm.createContext(context);
vm.runInContext(scripts[0], context);
setTimeout(() => new Promise((resolve) => setTimeout(resolve, 90)).then(() => {
  process.stdout.write(JSON.stringify({navigations, fetches, invokes, note}));
  process.exit(0);
}), 90);
"""
    env = dict(os.environ, SPLASH_MODE=mode, SPLASH_FILE=str(SPLASH))
    completed = subprocess.run(
        [node, "-e", harness], capture_output=True, text=True, timeout=30, env=env
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return json.loads(completed.stdout)


def test_m23_splash_navigates_only_after_valid_challenge_response():
    result = _node_splash("ok")
    assert result["invokes"] == ["desktop_auth_token"]
    assert len(result["navigations"]) == 1
    assert result["navigations"][0] == "http://127.0.0.1:8787/"
    verify = [url for url in result["fetches"] if "/api/desktop/verify" in url]
    assert len(verify) == 1
    assert verify[0].startswith("http://127.0.0.1:8787/api/desktop/verify?nonce=")
    nonce = verify[0].split("nonce=", 1)[1]
    assert re.fullmatch(r"[0-9a-f]{32}", nonce)
    # The token itself never appears in any request URL.
    assert all("a" * 64 not in url for url in result["fetches"])
    assert not any("/api/health" in url for url in result["fetches"])


def test_m23_splash_fails_closed_on_bad_or_forbidden_proof():
    for mode in ("bad-proof", "forbidden"):
        result = _node_splash(mode)
        assert result["navigations"] == [], mode
        assert any("/api/desktop/verify" in url for url in result["fetches"]), mode
        # With a token present, never downgrade to the plain health probe.
        assert not any("/api/health" in url for url in result["fetches"]), mode


def test_m23_splash_dev_fallback_and_invoke_failure_handling():
    # Command returns None (no bundled sidecar): health fallback still works.
    result = _node_splash("token-null")
    assert any("/api/health" in url for url in result["fetches"])
    assert not any("/api/desktop/verify" in url for url in result["fetches"])
    assert result["navigations"] == ["http://127.0.0.1:8787/"]

    # A Tauri bridge whose token command fails must retry, not downgrade.
    result = _node_splash("invoke-error")
    assert result["navigations"] == []
    assert not any("/api/health" in url for url in result["fetches"])
    assert result["fetches"] == []


def test_m23_splash_csp_hash_matches_tauri_config():
    conf = json.loads(_read(TAURI_CONF))
    csp = conf["app"]["security"]["csp"]
    directives = {}
    for part in csp.split(";"):
        tokens = part.strip().split()
        if tokens:
            directives[tokens[0]] = tokens[1:]
    splash = _read(SPLASH).replace("\r\n", "\n").replace("\r", "\n")
    scripts = re.findall(r"<script>([\s\S]*?)</script>", splash)
    styles = re.findall(r"<style>([\s\S]*?)</style>", splash)
    assert len(scripts) == 1 and len(styles) == 1
    for body, directive in ((scripts[0], "script-src"), (styles[0], "style-src")):
        digest = base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode()
        assert f"'sha256-{digest}'" in directives[directive]
    source = _read(SPLASH)
    assert "desktop_auth_token" in source
    assert "/api/desktop/verify" in source
    assert "sha256Hex" in source
    assert "__TAURI_INTERNALS__" in source
    assert "never fall back" in source.lower() or "Never fall back" in source


# --------------------------------------------------------------------------
# L40: version gate covers SDK pyproject and frontend APP_VERSION
# --------------------------------------------------------------------------


def _version_script() -> str:
    wf = _workflow()
    steps = wf["jobs"]["build-desktop"]["steps"]
    step = steps[_step_index(steps, "Verify release tag matches project version")]
    blocks = _python_blocks(step)
    assert len(blocks) == 1
    return blocks[0]


def _run_version_gate(script: str, cwd: Path, ref_type: str = "branch", ref: str = "main"):
    env = dict(os.environ, GITHUB_REF_TYPE=ref_type, GITHUB_REF_NAME=ref)
    return subprocess.run(
        [sys.executable, "-c", script], cwd=cwd, env=env,
        capture_output=True, text=True, timeout=60,
    )


def test_l40_version_gate_reads_sdk_and_frontend_versions():
    script = _version_script()
    for marker in (
        "sdk/python/pyproject.toml",
        "dist/settings-page.js",
        "APP_VERSION",
        "sdk_pyproject",
        "app_match",
    ):
        assert marker in script, marker
    ok = _run_version_gate(script, ROOT)
    assert ok.returncode == 0, ok.stderr + ok.stdout
    version = tomllib.loads(_read(ROOT / "backend/pyproject.toml"))["project"]["version"]
    ok_tag = _run_version_gate(script, ROOT, "tag", f"v{version}")
    assert ok_tag.returncode == 0, ok_tag.stderr + ok_tag.stdout


def test_l40_version_gate_rejects_sdk_and_app_version_drift(tmp_path):
    script = _version_script()
    version = tomllib.loads(_read(ROOT / "backend/pyproject.toml"))["project"]["version"]
    files = [
        "backend/pyproject.toml",
        "backend/budian_harness/__init__.py",
        "dist/settings-page.js",
        "sdk/python/pyproject.toml",
        "src-tauri/Cargo.toml",
        "src-tauri/tauri.conf.json",
        "update-site/latest.json",
    ]
    drift = tmp_path / "drift"
    for rel in files:
        target = drift / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    assert _run_version_gate(script, drift).returncode == 0

    for rel, old, new in (
        ("sdk/python/pyproject.toml", version, "9.9.9-9999"),
        (
            "dist/settings-page.js",
            f"APP_VERSION='{version}'",
            "APP_VERSION='9.9.9-9999'",
        ),
    ):
        path = drift / rel
        original = _read(path)
        assert old in original, rel
        path.write_text(original.replace(old, new, 1), encoding="utf-8")
        result = _run_version_gate(script, drift)
        path.write_text(original, encoding="utf-8")
        assert result.returncode != 0, rel
        assert "disagree" in (result.stderr + result.stdout), rel
    assert _run_version_gate(script, drift).returncode == 0


# --------------------------------------------------------------------------
# L41: pinned Actions, least privilege, pinned build tools
# --------------------------------------------------------------------------


def test_l41_actions_pinned_and_least_privilege_permissions():
    raw = _read(WORKFLOW)
    wf = yaml.safe_load(raw)
    assert wf["permissions"] == {"contents": "read"}
    jobs = wf["jobs"]
    assert jobs["build-desktop"]["permissions"] == {"contents": "read"}
    publish = jobs["publish-desktop"]
    assert publish["permissions"] == {"contents": "write"}
    assert publish["needs"] == "build-desktop"
    assert "github.ref_type == 'tag'" in publish.get("if", "")

    uses = re.findall(r"uses:\s*([^\s#]+)", raw)
    assert len(uses) >= 12
    for ref in uses:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", ref), ref
    # The write token is never handed to third-party actions: publish only
    # uses gh CLI + pinned download-artifact.
    publish_uses = [s.get("uses") for s in publish["steps"] if s.get("uses")]
    assert all(u.startswith("actions/download-artifact@") for u in publish_uses)

    build_steps = jobs["build-desktop"]["steps"]
    action_step = build_steps[_step_index(build_steps, "Build Tauri bundles")]
    assert action_step["uses"].startswith("tauri-apps/tauri-action@")
    assert action_step["with"] == {"projectPath": "."}
    assert "GITHUB_TOKEN" not in action_step.get("env", {})
    assert "GITHUB_TOKEN" not in [s.get("env", {}).get("GITHUB_TOKEN") for s in build_steps]

    # Publishing happens only in publish-desktop and uses the gh CLI.
    create = publish["steps"][_step_index(publish["steps"], "Create draft release and upload assets")]
    assert create["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    for marker in ("gh release create", "--draft", "gh release upload", "gh release view"):
        assert marker in create["run"], marker
    verify = publish["steps"][_step_index(publish["steps"], "Verify draft release assets")]
    assert "missing assets" in verify["run"] and "checksum mismatch" in verify["run"]
    assert not any("tagName" in s.get("with", {}) for s in build_steps)


def test_l41_sidecar_build_pins_pip_and_pyinstaller_versions():
    script = _read(SIDECAR_SCRIPT)
    pip_match = re.search(r'^PIP_VERSION="([0-9]+(?:\.[0-9]+)+)"$', script, re.M)
    pyi_match = re.search(r'^PYINSTALLER_VERSION="([0-9]+(?:\.[0-9]+)+)"$', script, re.M)
    assert pip_match and pyi_match
    assert 'install --upgrade "pip==${PIP_VERSION}"' in script
    assert '"pyinstaller==${PYINSTALLER_VERSION}"' in script
    # No unpinned pip upgrade / pyinstaller install remains.
    assert 'install --upgrade "pip"' not in script
    assert " pyinstaller\n" not in script and " pyinstaller " not in script
    completed = subprocess.run(
        ["bash", "-n", str(SIDECAR_SCRIPT)], capture_output=True, text=True, timeout=30
    )
    assert completed.returncode == 0, completed.stderr


# --------------------------------------------------------------------------
# L42: SDK cancel maps to cancelled / 130 on every platform
# --------------------------------------------------------------------------


def _run_sdk_cancel_case(tmp_path: Path, *, check: bool):
    script = tmp_path / "fake_exec_sigint_exit1.py"
    started = {
        "schemaVersion": 1,
        "type": "turn.started",
        "sessionId": "ses_cancel",
        "turnId": "turn_cancel",
        "seq": 1,
        "data": {"status": "in_progress", "workspace": "/fake/ws"},
    }
    script.write_text(
        "import json, signal, sys, time\n"
        f"STARTED = json.loads({json.dumps(started)!r})\n"
        "def _cancel(*_):\n"
        "    sys.exit(1)\n"  # same exit code as Windows TerminateProcess
        "signal.signal(signal.SIGINT, _cancel)\n"
        "print(json.dumps(STARTED), flush=True)\n"
        "while True:\n"
        "    time.sleep(0.02)\n",
        encoding="utf-8",
    )
    sys.path.insert(0, str(ROOT / "sdk" / "python"))
    from budian_harness_sdk import Client, ExecError  # noqa: PLC0415

    thread = Client(command=[sys.executable, str(script)]).thread()
    if check:
        import threading  # noqa: PLC0415

        def cancel_when_running() -> None:
            import time  # noqa: PLC0415

            deadline = time.time() + 10
            while time.time() < deadline:
                proc = thread._proc
                if proc is not None and proc.poll() is None:
                    thread.cancel()
                    return
                time.sleep(0.01)

        canceller = threading.Thread(target=cancel_when_running, daemon=True)
        canceller.start()
        with pytest.raises(ExecError) as excinfo:
            thread.run("hi", check=True)
        canceller.join(timeout=10)
        return excinfo.value, thread

    import queue  # noqa: PLC0415
    import threading  # noqa: PLC0415

    inbox: "queue.Queue[object]" = queue.Queue()

    def worker() -> None:
        try:
            for event in thread.stream("hi"):
                inbox.put(event)
        finally:
            inbox.put(None)

    runner = threading.Thread(target=worker, daemon=True)
    runner.start()
    while True:
        item = inbox.get(timeout=10)
        if item is None or (isinstance(item, dict) and item.get("type") == "turn.started"):
            break
    assert thread.cancel() is True
    runner.join(timeout=15)
    assert not runner.is_alive()
    return thread.last_result, thread


def test_l42_sdk_cancel_without_terminal_event_reports_cancelled_130(tmp_path):
    result, thread = _run_sdk_cancel_case(tmp_path, check=False)
    assert result is not None
    assert result.exit_code == 130
    assert result.status == "cancelled"
    assert result.ok is False
    assert result.terminal is None
    assert result.error is not None and result.error.get("code") == "cancelled"
    assert result.retryable is True

    error, _ = _run_sdk_cancel_case(tmp_path, check=True)
    assert error.exit_code == 130
    assert error.status == "cancelled"
    assert error.code == "cancelled"
    assert thread is not None

    readme = _read(SDK_README)
    assert "Windows" in readme and "cancelled" in readme and "130" in readme


# --------------------------------------------------------------------------
# L43: ICNS ic13/ic14 payload sizes
# --------------------------------------------------------------------------


def test_l43_icns_chunks_match_apple_type_sizes_and_generator_is_fixed():
    gen = _read(GEN_ICONS)
    assert '(b"ic13", 256), (b"ic14", 512)' in gen
    assert '(b"ic13", 512)' not in gen and '(b"ic14", 1024)' not in gen

    data = ICON_ICNS.read_bytes()
    assert data[:4] == b"icns"
    assert struct.unpack(">I", data[4:8])[0] == len(data)
    expected = {
        b"ic07": 128,
        b"ic08": 256,
        b"ic09": 512,
        b"ic10": 1024,
        b"ic11": 32,
        b"ic12": 64,
        b"ic13": 256,
        b"ic14": 512,
    }
    from PIL import Image  # noqa: PLC0415
    import io  # noqa: PLC0415

    offset = 8
    seen = {}
    while offset < len(data):
        magic = data[offset:offset + 4]
        size = struct.unpack(">I", data[offset + 4:offset + 8])[0]
        assert size >= 8 and offset + size <= len(data)
        payload = data[offset + 8:offset + size]
        assert payload[:8] == b"\x89PNG\r\n\x1a\n"
        image = Image.open(io.BytesIO(payload))
        seen[magic] = image.size
        offset += size
    assert seen == {magic: (side, side) for magic, side in expected.items()}


# --------------------------------------------------------------------------
# L44: Linux folder picker error vs cancel
# --------------------------------------------------------------------------


def test_l44_linux_picker_cancel_requires_clean_exit_and_falls_back_to_kdialog():
    lib = _read(LIB_RS)
    picker = lib[lib.index("fn pick_folder_linux"):lib.index("fn primary_bounds")]
    assert 'run_linux_folder_picker(\n        "zenity"' in picker
    assert '"kdialog"' in picker
    # kdialog is attempted after any zenity error, not only NotFound.
    zenity_idx = picker.index('"zenity"')
    kdialog_idx = picker.index('"kdialog"')
    assert zenity_idx < kdialog_idx
    assert "Err(error) => error" in picker

    parse = picker[picker.index("fn parse_linux_folder_picker"):]
    assert "output.status.code() == Some(1)" in parse
    assert "stderr_trimmed.is_empty() || explicit_cancel" in parse
    assert "stdout.trim().is_empty()" in parse
    assert 'matches!(lower.as_str(), "cancel" | "canceled" | "cancelled")' in parse
    assert "Err(format!(\"{name} folder picker failed: {detail}\"))" in parse
    # The old unconditional "exit 1 => user cancel" branch is gone.
    assert "if output.status.code() == Some(1) {\n        return Ok(None);" not in parse


# --------------------------------------------------------------------------
# L45: multi-monitor pet clamping
# --------------------------------------------------------------------------


def test_l45_pet_clamping_uses_saved_points_monitor_with_primary_fallback():
    lib = _read(LIB_RS)
    assert "fn bounds_for_point(app: &AppHandle, x: i32, y: i32) -> MonitorBounds" in lib
    bounds_fn = lib[lib.index("fn bounds_for_point"):lib.index("fn clamp_to_bounds")]
    assert "app.available_monitors()" in bounds_fn
    assert "monitor_bounds(&monitor)" in bounds_fn
    assert "primary_bounds(app)" in bounds_fn  # fallback when no monitor contains it

    clamp_point = lib[lib.index("fn clamp_point"):lib.index("fn bottom_right_point")]
    assert "let bounds = bounds_for_point(app, x, y);" in clamp_point
    assert "clamp_to_bounds(x, y, width, height, bounds)" in clamp_point
    assert "primary_bounds" not in clamp_point

    clamp_bounds = lib[lib.index("fn clamp_to_bounds"):lib.index("fn clamp_point")]
    assert "primary_bounds" not in clamp_bounds

    # Explicit reset / no saved position still anchors to the primary monitor.
    bottom_right = lib[lib.index("fn bottom_right_point"):lib.index("fn outer_size_of")]
    assert "primary_bounds(app)" in bottom_right
    assert "clamp_to_bounds(x, y, width, height, primary_bounds(app))" in bottom_right
