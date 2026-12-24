"""Regression coverage for CI/update-site/desktop-docs audit fixes.

Static and executable checks (no network, no browser, no GitHub API):

* ``.github/workflows/ci.yml`` runs the browser-free Node contract tests and
  keeps the deterministic Python subset (including the new desktop/update
  contract tests) intact.
* ``.github/workflows/desktop-build.yml`` verifies tag/version consistency,
  generates and re-verifies per-platform SHA256SUMS before uploads, verifies
  the downloaded artifact and (on tags) the draft release assets, and uses
  only the built-in ``GITHUB_TOKEN``.
* ``update-site/index.html`` matches ``update-site/latest.json`` (version,
  commit, sha256, changelog) and its links are current, GitHub-hosted and
  free of the old rickroll/commit links.
* README/docs document the real desktop sidecar build steps and requirements.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parents[2]
CI_YML = ROOT / ".github/workflows/ci.yml"
DESKTOP_YML = ROOT / ".github/workflows/desktop-build.yml"
UPDATE_SITE = ROOT / "update-site"
PINNED_REPO = "https://github.com/zerobudian/budian-harness"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _project_version() -> str:
    pyproject = tomllib.loads(_read(ROOT / "backend/pyproject.toml"))
    return pyproject["project"]["version"]


def _workflow(path: Path) -> dict:
    data = yaml.safe_load(_read(path))
    assert isinstance(data, dict), f"{path} must be a YAML mapping"
    return data


def _triggers(workflow: dict) -> dict:
    value = workflow.get("on", workflow.get(True))
    assert isinstance(value, dict), "workflow must declare an on: mapping"
    return value


def _steps(workflow: dict) -> list[dict]:
    return [
        step
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
    ]


def _step_index(steps: list[dict], name: str) -> int:
    for index, step in enumerate(steps):
        if step.get("name") == name:
            return index
    raise AssertionError(f"step not found: {name}")


def _python_blocks(step: dict) -> list[str]:
    run = step.get("run", "")
    return re.findall(r"<<'PY'\n(.*?)\nPY(?:\n|$)", run, flags=re.S)


def _step_python(step: dict) -> str:
    blocks = _python_blocks(step)
    assert len(blocks) == 1, f"{step.get('name')}: expected one inline Python block"
    return blocks[0]


def _run_script(script: str, cwd: Path, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for key in ("GITHUB_REF_TYPE", "GITHUB_REF_NAME", "ARTIFACT_NAME", "RUNNER_OS", "TAG"):
        env.pop(key, None)
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_ci_runs_node_contracts_and_deterministic_ui_tests():
    workflow = _workflow(CI_YML)
    assert {"backend", "frontend-contracts"} <= set(workflow["jobs"])

    backend = workflow["jobs"]["backend"]
    backend_runs = [step.get("run", "") for step in backend["steps"]]
    assert any("actions/setup-python" in step.get("uses", "") for step in backend["steps"])
    pytest_run = next(run for run in backend_runs if "pytest" in run)
    for required in (
        "tests/test_ui_zcode_parity_contract.py",
        "tests/test_desktop_packaging.py",
        "tests/test_desktop_permissions.py",
        "tests/test_desktop_ux.py",
        "tests/test_update_ui_contract.py",
        "tests/test_audit_fixes_ci_update.py",
    ):
        assert required in pytest_run, f"deterministic pytest subset is missing {required}"
    assert "pyyaml" in "\n".join(backend_runs), "CI must install PyYAML for workflow tests"

    frontend = workflow["jobs"]["frontend-contracts"]
    node_setup = next(
        step for step in frontend["steps"] if step.get("uses", "").startswith("actions/setup-node")
    )
    assert node_setup["with"]["node-version"] == "22"
    node_run = "\n".join(step.get("run", "") for step in frontend["steps"])
    assert "node " in node_run and "scripts/test-*.mjs" in node_run
    # Browser E2E (Chromium + mock server) stays out of deterministic CI.
    assert "test-e2e.sh" not in node_run
    assert "test.sh" not in node_run

    # Every browser-free Node contract listed (or globbed) by test.sh must
    # exist and actually be executed with node.
    test_sh = _read(ROOT / "backend/scripts/test.sh")
    available = {path.name for path in (ROOT / "backend/scripts").glob("test-*.mjs")}
    assert available, "expected scripts/test-*.mjs Node contract tests"
    listed = re.findall(r"node\s+[\"']?(scripts/test-[\w.-]+\.mjs)[\"']?", test_sh)
    globbed = re.findall(
        r"for\s+[A-Za-z_][A-Za-z0-9_]*\s+in\s+[\"']?(scripts/test-\*\.mjs)[\"']?\s*;",
        test_sh,
    )
    assert listed or globbed, "test.sh should list or glob Node contract tests"
    for rel in listed:
        assert (ROOT / "backend" / rel).is_file(), f"missing Node contract test {rel}"
        assert Path(rel).name in available
    if globbed:
        assert globbed == ["scripts/test-*.mjs"], globbed
        for name in available:
            assert (ROOT / "backend" / "scripts" / name).is_file()
        # The loop must expand the contract glob, guard against an empty match
        # and run node on each file (not just echo or skip).
        assert re.search(
            r"for\s+[A-Za-z_][A-Za-z0-9_]*\s+in\s+scripts/test-\*\.mjs;\s*do", test_sh
        ), "glob loop missing"
        assert re.search(
            r'if\s+\[\s*!\s*-f\s+"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"\s*\]', test_sh
        ), "glob loop must fail when no contract files match"
        assert re.search(
            r'node\s+"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"', test_sh
        ), "glob loop must run node on each contract"
        assert "no scripts/test-*.mjs contracts found" in test_sh


def test_desktop_workflow_verifies_version_checksums_and_release_assets():
    workflow = _workflow(DESKTOP_YML)
    triggers = _triggers(workflow)
    assert "workflow_dispatch" in triggers
    assert "v*" in triggers["push"]["tags"]

    raw = _read(DESKTOP_YML)
    secrets_used = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", raw))
    assert secrets_used == {"GITHUB_TOKEN"}, f"unexpected secrets required: {secrets_used}"

    # Least privilege: default/build jobs are read-only; only the tag-only
    # publish job can write (draft release + assets). Every third-party action
    # is pinned to a full commit SHA.
    assert workflow["permissions"] == {"contents": "read"}
    build_job = workflow["jobs"]["build-desktop"]
    assert build_job["permissions"] == {"contents": "read"}
    publish_job = workflow["jobs"]["publish-desktop"]
    assert publish_job["permissions"] == {"contents": "write"}
    assert publish_job["needs"] == "build-desktop"
    assert "github.ref_type == 'tag'" in publish_job.get("if", "")
    assert publish_job["env"]["GH_REPO"] == "${{ github.repository }}"
    for step in _steps(workflow):
        if step.get("uses"):
            assert re.fullmatch(
                r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", step["uses"]
            ), f"unpinned action: {step['uses']}"

    assert build_job["strategy"]["matrix"]["include"]
    steps = build_job["steps"]
    version_idx = _step_index(steps, "Verify release tag matches project version")
    build_idx = _step_index(steps, "Build Tauri bundles")
    checksum_idx = _step_index(steps, "Verify built artifacts and generate SHA256SUMS")
    first_upload_idx = min(
        index
        for index, step in enumerate(steps)
        if step.get("name", "").startswith("Upload artifacts")
    )
    download_idx = next(
        index
        for index, step in enumerate(steps)
        if step.get("uses", "").startswith("actions/download-artifact")
    )
    verify_upload_idx = _step_index(steps, "Verify uploaded artifact checksums")
    assert version_idx < build_idx < checksum_idx < first_upload_idx
    assert first_upload_idx < download_idx < verify_upload_idx
    # Publishing (write token) must not happen inside the build matrix job.
    assert "Verify draft release assets" not in [step.get("name") for step in steps]

    version_step = steps[version_idx]
    assert version_step.get("shell") == "bash"
    version_script = _step_python(version_step)
    for marker in (
        "GITHUB_REF_TYPE",
        "GITHUB_REF_NAME",
        "backend/pyproject.toml",
        "sdk/python/pyproject.toml",
        "src-tauri/tauri.conf.json",
        "dist/settings-page.js",
        "APP_VERSION",
        "update-site/latest.json",
        "does not match project version",
    ):
        assert marker in version_script

    checksum_step = steps[checksum_idx]
    assert checksum_step.get("shell") == "bash"
    checksum_script = _step_python(checksum_step)
    for marker in (
        "hashlib.sha256",
        "SHA256SUMS-{artifact}.txt",
        "required",
        "checksum verification failed",
        "manifest_path.read_text",
    ):
        assert marker in checksum_script

    upload_steps = [
        step for step in steps if step.get("name", "").startswith("Upload artifacts")
    ]
    assert len(upload_steps) == 3
    for step in upload_steps:
        paths = step["with"]["path"]
        if isinstance(paths, list):
            paths = "\n".join(paths)
        assert "checksums/SHA256SUMS-${{ matrix.artifact }}.txt" in paths
        assert "if-no-files-found" in step["with"]

    upload_script = _step_python(steps[verify_upload_idx])
    assert "uploaded asset checksum mismatch" in upload_script
    assert "verify-download" in upload_script or "rglob" in upload_script

    action_step = steps[build_idx]
    assert action_step["uses"].startswith("tauri-apps/tauri-action")
    # tauri-action only builds here; release creation lives in the publish job.
    assert action_step["with"] == {"projectPath": "."}
    assert "GITHUB_TOKEN" not in action_step.get("env", {})

    publish_steps = publish_job["steps"]
    download_all_idx = next(
        index
        for index, step in enumerate(publish_steps)
        if step.get("uses", "").startswith("actions/download-artifact")
    )
    create_release_idx = _step_index(publish_steps, "Create draft release and upload assets")
    release_idx = _step_index(publish_steps, "Verify draft release assets")
    assert download_all_idx < create_release_idx < release_idx
    download_all = publish_steps[download_all_idx]
    assert download_all["with"]["pattern"] == "budian-harness-*"
    assert download_all["with"]["merge-multiple"] is True

    create_release_step = publish_steps[create_release_idx]
    assert create_release_step["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    create_release_run = create_release_step["run"]
    for marker in ("gh release create", "gh release upload", "gh release view", "--draft"):
        assert marker in create_release_run, marker

    release_step = publish_steps[release_idx]
    assert release_step.get("env", {}).get("GH_TOKEN") is None
    release_run = release_step["run"]
    for marker in ("release-assets", "missing assets", "checksum mismatch"):
        assert marker in release_run, marker
    assert _python_blocks(release_step)

    # The inline version/tag check runs against this repository and rejects drift.
    version = _project_version()
    ok = _run_script(version_script, ROOT, {"GITHUB_REF_TYPE": "branch", "GITHUB_REF_NAME": "main"})
    assert ok.returncode == 0, ok.stderr
    ok_tag = _run_script(
        version_script,
        ROOT,
        {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": f"v{version}"},
    )
    assert ok_tag.returncode == 0, ok_tag.stderr
    assert f"release tag verified: v{version}" in ok_tag.stdout
    bad_tag = _run_script(
        version_script,
        ROOT,
        {"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.0.0-0"},
    )
    assert bad_tag.returncode != 0
    assert "does not match project version" in (bad_tag.stderr + bad_tag.stdout)

    drifted = Path(_tmp_dir())
    try:
        for rel in (
            "backend/pyproject.toml",
            "backend/budian_harness/__init__.py",
            "dist/settings-page.js",
            "sdk/python/pyproject.toml",
            "src-tauri/Cargo.toml",
            "src-tauri/tauri.conf.json",
            "update-site/latest.json",
        ):
            target = drifted / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, target)
        cargo = drifted / "src-tauri/Cargo.toml"
        cargo_original = cargo.read_text(encoding="utf-8")
        cargo.write_text(cargo_original.replace(version, "0.0.0-0", 1), encoding="utf-8")
        mismatch = _run_script(version_script, drifted)
        assert mismatch.returncode != 0
        assert "disagree" in (mismatch.stderr + mismatch.stdout)
        cargo.write_text(cargo_original, encoding="utf-8")
        # SDK and frontend version declarations are part of the gate too.
        for rel, old, new in (
            ("sdk/python/pyproject.toml", version, "0.0.0-0"),
            ("dist/settings-page.js", f"APP_VERSION='{version}'", "APP_VERSION='0.0.0-0'"),
        ):
            target = drifted / rel
            original = target.read_text(encoding="utf-8")
            assert old in original, rel
            target.write_text(original.replace(old, new, 1), encoding="utf-8")
            drift = _run_script(version_script, drifted)
            target.write_text(original, encoding="utf-8")
            assert drift.returncode != 0, rel
            assert "disagree" in (drift.stderr + drift.stdout), rel
    finally:
        shutil.rmtree(drifted, ignore_errors=True)


def _tmp_dir() -> str:
    import tempfile

    return tempfile.mkdtemp(prefix="audit-ci-update-")


def test_embedded_checksum_scripts_execute_end_to_end():
    workflow = _workflow(DESKTOP_YML)
    steps = workflow["jobs"]["build-desktop"]["steps"]
    publish_steps = workflow["jobs"]["publish-desktop"]["steps"]
    checksum_script = _step_python(steps[_step_index(steps, "Verify built artifacts and generate SHA256SUMS")])
    upload_verify_script = _step_python(steps[_step_index(steps, "Verify uploaded artifact checksums")])
    release_script = _step_python(publish_steps[_step_index(publish_steps, "Verify draft release assets")])

    cases = [
        (
            "Linux",
            "budian-harness-linux",
            {
                "deb/budian harness_1.2.5-1221_amd64.deb": b"deb-payload",
                "appimage/budian harness_1.2.5-1221_amd64.AppImage": b"appimage-payload",
            },
            ["deb/budian harness_1.2.5-1221_amd64.deb", "appimage/budian harness_1.2.5-1221_amd64.AppImage"],
        ),
        (
            "Windows",
            "budian-harness-windows",
            {
                "msi/budian harness_1.2.5-1221_x64_en-US.msi": b"msi-payload",
                "nsis/budian harness_1.2.5-1221_x64-setup.exe": b"nsis-payload",
            },
            ["msi/budian harness_1.2.5-1221_x64_en-US.msi", "nsis/budian harness_1.2.5-1221_x64-setup.exe"],
        ),
        (
            "macOS",
            "budian-harness-macos-arm64",
            {"dmg/budian harness_1.2.5-1221_aarch64.dmg": b"dmg-payload"},
            ["dmg/budian harness_1.2.5-1221_aarch64.dmg"],
        ),
    ]

    for os_name, artifact, files, listed in cases:
        work = Path(_tmp_dir())
        try:
            bundle = work / "src-tauri/target/release/bundle"
            for rel, payload in files.items():
                target = bundle / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            result = _run_script(
                checksum_script,
                work,
                {"RUNNER_OS": os_name, "ARTIFACT_NAME": artifact},
            )
            assert result.returncode == 0, result.stderr + result.stdout
            manifest = work / "checksums" / f"SHA256SUMS-{artifact}.txt"
            lines = manifest.read_text(encoding="utf-8").splitlines()
            assert len(lines) == len(files)
            expected = {
                Path(rel).name.replace(" ", "."): hashlib.sha256(payload).hexdigest()
                for rel, payload in files.items()
            }
            for line in lines:
                digest, name = line.split("  ", 1)
                assert expected[name] == digest

            # Post-upload verification passes on the copied artifact layout and
            # fails when a file is tampered with.
            upload_root = work / "verify-download" / artifact
            for rel, payload in files.items():
                target = upload_root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            checksum_dir = upload_root / "checksums"
            checksum_dir.mkdir(parents=True)
            (checksum_dir / manifest.name).write_text(manifest.read_text(encoding="utf-8"), encoding="utf-8")
            verified = _run_script(upload_verify_script, work, {"ARTIFACT_NAME": artifact})
            assert verified.returncode == 0, verified.stderr + verified.stdout

            tampered = upload_root / listed[0]
            tampered.write_bytes(b"tampered")
            bad = _run_script(upload_verify_script, work, {"ARTIFACT_NAME": artifact})
            assert bad.returncode != 0
            assert "checksum mismatch" in (bad.stderr + bad.stdout)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # Missing required artifact or empty artifact must fail closed.
    work = Path(_tmp_dir())
    try:
        bundle = work / "src-tauri/target/release/bundle"
        (bundle / "deb").mkdir(parents=True)
        missing = _run_script(
            checksum_script,
            work,
            {"RUNNER_OS": "Linux", "ARTIFACT_NAME": "budian-harness-linux"},
        )
        assert missing.returncode != 0
        empty = bundle / "deb/empty.deb"
        empty.write_bytes(b"")
        empty_result = _run_script(
            checksum_script,
            work,
            {"RUNNER_OS": "Linux", "ARTIFACT_NAME": "budian-harness-linux"},
        )
        assert empty_result.returncode != 0
        assert "empty artifact" in (empty_result.stderr + empty_result.stdout)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    # Draft release asset verification (publish job) succeeds with all four
    # platform manifests + installers, fails when an installer is missing from
    # the release, and fails when a downloaded asset does not match its hash.
    work = Path(_tmp_dir())
    try:
        release_root = work / "release-assets"
        release_root.mkdir()
        asset_names: list[str] = []
        payloads: dict[str, bytes] = {}
        for artifact in (
            "budian-harness-linux",
            "budian-harness-windows",
            "budian-harness-macos-arm64",
            "budian-harness-macos-x64",
        ):
            payload = f"{artifact}-installer".encode()
            installer = f"{artifact}_1.2.5-1221.bin"
            (release_root / installer).write_bytes(payload)
            payloads[installer] = payload
            manifest_name = f"SHA256SUMS-{artifact}.txt"
            (release_root / manifest_name).write_text(
                f"{hashlib.sha256(payload).hexdigest()}  {installer}\n",
                encoding="utf-8",
            )
            asset_names.extend([installer, manifest_name])
        assets = work / "release-assets.txt"
        assets.write_text("\n".join(asset_names) + "\n", encoding="utf-8")
        ok = _run_script(release_script, work)
        assert ok.returncode == 0, ok.stderr + ok.stdout

        first_installer = asset_names[0]
        (release_root / first_installer).write_bytes(b"tampered")
        bad_hash = _run_script(release_script, work)
        assert bad_hash.returncode != 0
        assert "checksum mismatch" in (bad_hash.stderr + bad_hash.stdout)
        (release_root / first_installer).write_bytes(payloads[first_installer])

        assets.write_text("\n".join(asset_names[1:]) + "\n", encoding="utf-8")
        bad = _run_script(release_script, work)
        assert bad.returncode != 0
        assert "missing assets" in (bad.stderr + bad.stdout)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_update_site_matches_manifest_and_has_no_stale_or_rickroll_links():
    manifest = json.loads(_read(UPDATE_SITE / "latest.json"))
    page = _read(UPDATE_SITE / "index.html")
    version = _project_version()
    released_version = manifest["version"]

    assert manifest["schema"] == 1
    assert manifest["product"] == "budian-harness"
    assert manifest["channel"] == "stable"
    # The release commit may land before the update-site manifest commit.
    # During that window the published version must be the one documented in
    # history, and the current project version must be the README release note.
    if released_version != version:
        assert f"**{version}**" in _read(ROOT / "README.md")
        assert f"### {released_version}" in _read(ROOT / "历史更新日志.md")
    datetime.fromisoformat(manifest["released_at"])

    commit = manifest["commit"]
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    assert manifest["source"]["commit"] == commit
    assert manifest["source"]["repo"] == PINNED_REPO
    assert manifest["source"]["type"] == "github-archive"
    assert manifest["source"]["branch"] == "main"
    assert manifest["source"]["url"] == f"{PINNED_REPO}/archive/{commit}.tar.gz"
    assert re.fullmatch(r"[0-9a-f]{64}", manifest["source"]["sha256"])

    changelog = manifest["changelog"]
    assert changelog and changelog[0]["version"] == released_version
    assert all(entry["version"] and entry["date"] and entry["changes"] for entry in changelog)

    assert re.search(rf'id="version"[^>]*>\s*{re.escape(released_version)}\s*<', page)
    assert commit in page
    assert manifest["source"]["sha256"] in page
    assert manifest["released_at"][:10] in page
    for entry in changelog:
        assert f"<strong>{entry['version']}</strong>" in page

    # Normalized visible text must contain every changelog bullet from latest.json.
    visible = re.sub(r"<style.*?</style>", " ", page, flags=re.S)
    visible = re.sub(r"</?code>", "", visible)
    visible = re.sub(r"<[^>]+>", " ", visible)
    visible = html.unescape(visible).replace("`", "")
    visible = re.sub(r"\s+", " ", visible).strip()
    for entry in changelog:
        for change in entry["changes"]:
            needle = re.sub(r"\s+", " ", change.replace("`", "")).strip()
            assert needle in visible, f"update-site/index.html is missing changelog text: {needle}"

    # No rickroll / stale commit / stale archive links remain.
    for forbidden in (
        "dQw4w9WgXcQ",
        "youtube.com",
        "youtu.be",
        "3f2b2da22c31da655a9e5d3e0efb722283a3abfd",
    ):
        assert forbidden not in page, f"stale/rickroll marker remains: {forbidden}"
    hex_commits = set(re.findall(r"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", page))
    assert hex_commits == {commit}

    hrefs = re.findall(r'href="([^"]+)"', page)
    assert hrefs, "update page should contain links"
    assert "latest.json" in hrefs and (UPDATE_SITE / "latest.json").is_file()
    expected_links = {
        PINNED_REPO,
        f"{PINNED_REPO}/releases/tag/v{released_version}",
        f"{PINNED_REPO}/commit/{commit}",
        manifest["source"]["url"],
    }
    assert expected_links <= set(hrefs), f"missing current links: {expected_links - set(hrefs)}"

    for href in hrefs:
        if href.startswith("#"):
            continue
        parsed = urlparse(href)
        if not parsed.scheme:
            assert (UPDATE_SITE / href.split("#", 1)[0]).is_file(), f"broken relative link: {href}"
            continue
        assert parsed.scheme == "https", href
        assert parsed.netloc == "github.com", href
        assert (
            parsed.path == "/zerobudian/budian-harness"
            or parsed.path.startswith("/zerobudian/budian-harness/")
        ), f"unexpected GitHub target: {href}"
        if "/archive/" in parsed.path:
            assert href == manifest["source"]["url"]
        if "/releases/tag/" in parsed.path:
            assert parsed.path.endswith(f"/releases/tag/v{released_version}")
        if "/commit/" in parsed.path:
            assert parsed.path.endswith(f"/commit/{commit}")


def test_docs_document_sidecar_build_and_environment_requirements():
    readme = _read(ROOT / "README.md")
    desktop_doc = _read(ROOT / "docs/desktop.md")
    script = _read(ROOT / "desktop/build-sidecar.sh")

    assert (ROOT / "desktop/build-sidecar.sh").is_file()
    assert "--onedir" in script and "browser_bootstrap --install" in script
    assert "_internal" in script

    for requirement in ("build-sidecar.sh", "Python 3.12+", "Node.js 22+", "PyInstaller", "agent-browser"):
        assert requirement in desktop_doc, f"docs/desktop.md misses {requirement}"

    # Desktop build instructions are kept out of README (user-requested).
    assert "build-sidecar.sh" not in readme
    assert "cargo tauri build" not in readme
    assert ".github/workflows/desktop-build.yml" not in readme
    assert "./desktop/build-sidecar.sh" in desktop_doc
    for requirement in ("objdump", "install_name_tool", "codesign", "Git Bash"):
        assert requirement in desktop_doc, f"docs/desktop.md misses {requirement}"

    # Documented requirements match the real script/bootstrap messages.
    assert "version_info >= (3, 12)" in script
    bootstrap = _read(ROOT / "backend/budian_harness/browser_bootstrap.py")
    assert "Node.js 22+" in bootstrap
