from __future__ import annotations

import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness import update_worker
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.updates import (
    PINNED_REPO_URL,
    UpdateError,
    UpdateManager,
    normalize_manifest,
)

VERSION = "1.0.4-1216"
CURRENT = "1.0.3-1216"
COMMIT = "a" * 40
SHA = "b" * 64


def _manifest(
    version: str = VERSION,
    *,
    commit: str = COMMIT,
    sha256: str = SHA,
    repo: str = PINNED_REPO_URL,
    archive_url: str | None = None,
    branch: str = "main",
) -> dict:
    return {
        "schema": 1,
        "product": "budian-harness",
        "version": version,
        "released_at": "2026-12-17T00:00:00+08:00",
        "changelog": [{
            "version": version,
            "date": "2026-12-17",
            "changes": ["测试更新内容"],
        }],
        "source": {
            "type": "github-archive",
            "repo": repo,
            "url": archive_url or f"{PINNED_REPO_URL}/archive/{commit}.tar.gz",
            "branch": branch,
            "commit": commit,
            "sha256": sha256,
        },
    }


def _normalized(version: str = VERSION, **kwargs) -> dict:
    return normalize_manifest(_manifest(version, **kwargs))


def _ui(tmp_path: Path, version: str = CURRENT) -> Path:
    ui = tmp_path / "dist"
    ui.mkdir(parents=True, exist_ok=True)
    (ui / "settings-page.js").write_text(
        f"const APP_VERSION='{version}';\n", encoding="utf-8"
    )
    return ui


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")


def test_manifest_requires_pinned_repo_commit_and_sha():
    normalized = normalize_manifest(_manifest())
    assert normalized["source"] == {
        "type": "github-archive",
        "repo": PINNED_REPO_URL,
        "url": f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz",
        "branch": "main",
        "commit": COMMIT,
        "sha256": SHA,
    }
    with pytest.raises(UpdateError):
        normalize_manifest(_manifest(repo="https://github.com/evil/repo"))
    with pytest.raises(UpdateError):
        normalize_manifest(_manifest(sha256="not-a-sha"))
    with pytest.raises(UpdateError):
        normalize_manifest(
            _manifest(archive_url=f"{PINNED_REPO_URL}/archive/{'c' * 40}.tar.gz")
        )
    with pytest.raises(UpdateError):
        normalize_manifest(_manifest(commit="abc123"))


def test_check_only_offers_strictly_newer_version_and_hourly_throttle(tmp_path):
    ui = _ui(tmp_path)
    now = [1_000_000.0]
    calls = []
    payloads = [_normalized("1.0.2-1216"), _normalized(VERSION)]

    def fetch(_url):
        calls.append(1)
        return payloads[min(len(calls) - 1, len(payloads) - 1)]

    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: now[0],
        fetcher=fetch,
    )
    older = manager.check()
    assert older["checked"] is True
    assert older["update_available"] is False
    assert older["current_version"] == CURRENT

    now[0] += 3600 - 1
    throttled = manager.check()
    assert throttled["checked"] is False
    assert throttled["throttled"] is True
    assert len(calls) == 1

    now[0] += 1
    after_hour = manager.check()
    assert after_hour["checked"] is True
    assert after_hour["throttled"] is False
    assert after_hour["update_available"] is True
    assert after_hour["should_prompt"] is True
    assert len(calls) == 2

    forced = manager.check(force=True)
    assert forced["checked"] is True
    assert forced["update_available"] is True
    assert forced["should_prompt"] is True
    assert len(calls) == 3


def test_packaged_desktop_check_points_to_github_releases(tmp_path):
    ui = _ui(tmp_path)
    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: 1_000_000.0,
        fetcher=lambda _url: _normalized(VERSION),
    )
    result = manager.check(force=True)
    assert result["update_available"] is True
    assert result["can_apply"] is False
    assert result["release_url"] == f"{PINNED_REPO_URL}/releases/latest"


def test_local_checkout_ahead_of_manifest_is_not_an_update(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    ui = repo / "dist"
    ui.mkdir()
    (ui / "settings-page.js").write_text(
        f"const APP_VERSION='{CURRENT}';\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "local release base")
    local_commit = _git(repo, "rev-parse", "HEAD")
    # Even a numerically higher manifest version must not downgrade or replace
    # a checkout that already contains the manifest commit.
    manifest = _normalized("9.9.9-9999", commit=local_commit)
    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: 1_000_000.0,
        fetcher=lambda _url: manifest,
    )
    result = manager.check(force=True)
    assert result["local_ahead"] is True
    assert result["update_available"] is False


def test_skip_suppresses_auto_prompt_for_that_version_only(tmp_path):
    ui = _ui(tmp_path)
    now = [1_000_000.0]
    state = {"version": VERSION}

    def fetch(_url):
        return _normalized(state["version"])

    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: now[0],
        fetcher=fetch,
    )
    assert manager.check(force=True)["should_prompt"] is True
    skipped = manager.skip(VERSION)
    assert skipped["skipped"] is True
    now[0] += 24 * 3600 + 1
    auto = manager.check()
    assert auto["checked"] is True
    assert auto["update_available"] is True
    assert auto["skipped"] is True
    assert auto["should_prompt"] is False
    manual = manager.check(force=True)
    assert manual["should_prompt"] is True
    state["version"] = "1.0.5-1216"
    newer = manager.check(force=True)
    assert newer["skipped"] is False
    assert newer["should_prompt"] is True


def test_apply_requires_clean_main_and_spawns_lock_protected_worker(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    _init_repo(repo)
    ui = repo / "dist"
    ui.mkdir()
    (ui / "settings-page.js").write_text(
        f"const APP_VERSION='{CURRENT}';\n", encoding="utf-8"
    )
    (repo / "tracked.txt").write_text("clean", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    manifest = _normalized(VERSION)
    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: 1_000_000.0,
        fetcher=lambda _url: manifest,
    )
    manager.check(force=True)
    spawned: list[list[str]] = []
    monkeypatch.setattr(manager, "_spawn_worker", lambda command: spawned.append(command))
    status = manager.apply(VERSION)
    assert status["state"] == "starting"
    assert len(spawned) == 1
    command = spawned[0]
    assert "update_worker.py" in command[1]
    for flag, value in (
        ("--version", VERSION),
        ("--commit", COMMIT),
        ("--sha256", SHA),
        ("--repo-url", PINNED_REPO_URL),
        ("--archive-url", f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz"),
    ):
        assert command[command.index(flag) + 1] == value
    assert manager.lock_path.is_file()
    with pytest.raises(UpdateError, match="已有更新进程"):
        manager.apply(VERSION)

    lock_payload = __import__("json").loads(manager.lock_path.read_text(encoding="utf-8"))
    manager.release_lock(lock_payload["token"])
    assert not manager.lock_path.exists()

    (repo / "tracked.txt").write_text("dirty", encoding="utf-8")
    with pytest.raises(UpdateError, match="未提交"):
        manager.apply(VERSION)


def test_worker_archive_sha256_extract_and_version_checks(tmp_path):
    root = tmp_path / "budian-harness-test"
    (root / "dist").mkdir(parents=True)
    (root / "backend" / "budian_harness").mkdir(parents=True)
    (root / "dist" / "settings-page.js").write_text(
        f"const APP_VERSION='{VERSION}';\n", encoding="utf-8"
    )
    (root / "backend" / "budian_harness" / "ok.py").write_text(
        "value = 1\n", encoding="utf-8"
    )
    archive = tmp_path / "source.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(root, arcname=root.name)
    data = archive.read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    class Response:
        status = 200

        def __init__(self, body: bytes):
            self._body = io.BytesIO(body)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size: int = -1) -> bytes:
            return self._body.read(size)

    destination = tmp_path / "download.tar.gz"
    opener = lambda _request, timeout: Response(data)
    update_worker.download_archive(
        f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz",
        destination,
        digest,
        opener=opener,
    )
    assert destination.read_bytes() == data
    with pytest.raises(update_worker.WorkerError):
        update_worker.download_archive(
            f"{PINNED_REPO_URL}/archive/{COMMIT}.tar.gz",
            tmp_path / "bad.tar.gz",
            "0" * 64,
            opener=opener,
        )
    extracted = update_worker.extract_archive(destination, tmp_path / "stage")
    update_worker.verify_staged(extracted, VERSION)
    with pytest.raises(update_worker.WorkerError):
        update_worker.verify_staged(extracted, "9.9.9-9999")

    malicious = tmp_path / "evil.tar.gz"
    with tarfile.open(malicious, "w:gz") as tar:
        info = tarfile.TarInfo("../escape.txt")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(update_worker.WorkerError):
        update_worker.extract_archive(malicious, tmp_path / "evil-stage")


def test_worker_fetch_target_never_downgrades_local_ahead(tmp_path):
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)
    clone = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", str(bare), str(clone)], check=True, capture_output=True
    )
    _git(clone, "config", "user.email", "test@example.com")
    _git(clone, "config", "user.name", "Test")
    (clone / "app.txt").write_text("base", encoding="utf-8")
    _git(clone, "add", ".")
    _git(clone, "commit", "-m", "base")
    base = _git(clone, "rev-parse", "HEAD")
    _git(clone, "push", "-u", "origin", "main")
    (clone / "app.txt").write_text("local ahead", encoding="utf-8")
    _git(clone, "commit", "-am", "local ahead")
    ahead = _git(clone, "rev-parse", "HEAD")
    with pytest.raises(update_worker.WorkerError, match="领先或分叉"):
        update_worker.fetch_target(clone, "main", base)
    assert _git(clone, "rev-parse", "HEAD") == ahead


def test_worker_applies_verified_files_and_advances_git_tree(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "keep.txt").write_text("old\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "old")
    old_commit = _git(repo, "rev-parse", "HEAD")
    (repo / "keep.txt").write_text("new\n", encoding="utf-8")
    (repo / "added.txt").write_text("added\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "new")
    new_commit = _git(repo, "rev-parse", "HEAD")
    _git(repo, "reset", "--hard", old_commit)

    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "keep.txt").write_text("new\n", encoding="utf-8")
    (staged / "added.txt").write_text("added\n", encoding="utf-8")
    deletions = update_worker.prepare_staged_files(repo, staged, old_commit, new_commit)
    assert deletions == []
    update_worker.apply_staged_files(repo, staged, old_commit, new_commit, deletions)
    assert _git(repo, "rev-parse", "HEAD") == new_commit
    assert (repo / "keep.txt").read_text(encoding="utf-8") == "new\n"
    assert _git(repo, "status", "--porcelain", "--untracked-files=no") == ""


def test_update_api_contract(tmp_path):
    ui = _ui(tmp_path)
    settings = Settings(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        provider="mock",
        serve_ui=False,
    )
    app = create_app(settings, provider=MockProvider())
    manager = UpdateManager(
        data_dir=tmp_path / "data",
        ui_dir=ui,
        now=lambda: 1_000_000.0,
        fetcher=lambda _url: _normalized(VERSION),
    )
    app.state.update_manager = manager
    with TestClient(app) as client:
        state = client.get("/api/update/state")
        assert state.status_code == 200
        assert state.json()["current_version"] == CURRENT

        check = client.post("/api/update/check", json={"force": True})
        assert check.status_code == 200
        body = check.json()
        assert body["update_available"] is True
        assert body["latest"]["source"]["sha256"] == SHA
        assert body["should_prompt"] is True

        skipped = client.post("/api/update/skip", json={"version": VERSION})
        assert skipped.status_code == 200
        assert skipped.json()["skipped"] is True

        status = client.get("/api/update/status")
        assert status.status_code == 200
        assert status.json()["state"] == "idle"

        apply = client.post("/api/update/apply", json={"version": VERSION})
        assert apply.status_code == 409
        assert "不支持" in apply.json()["detail"]
