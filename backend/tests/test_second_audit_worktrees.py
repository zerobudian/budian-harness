from __future__ import annotations

import asyncio
import datetime as dt
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from budian_harness.acp import (
    INVALID_PARAMS,
    SESSION_BUSY,
    AcpServer,
)
from budian_harness.config import Settings
from budian_harness.media import MediaError
from budian_harness.providers.base import Chunk
from budian_harness.queue import QueueError
from budian_harness.runtime import ActiveRunError
from budian_harness.schedules import (
    ScheduleError,
    ScheduleRunner,
    local_tz,
    next_occurrence,
    parse_interval,
)
from budian_harness.settings_store import (
    MemorySecretStore,
    ModelConfig,
    ProviderConfig,
    SettingsStore,
)
from budian_harness.store import EventStore
from budian_harness.worktrees import WorktreeError, WorktreeManager
from budian_harness.workspaces import WorkspaceService

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aX8AAAAASUVORK5CYII="
)


# -- git helpers / worktree fixtures -----------------------------------------
def run_git(args: list[str], *, cwd: Path | None = None, check: bool = True):
    completed = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd is not None else None,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and completed.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed ({completed.returncode}): {completed.stderr}"
        )
    return completed


def git_out(repo: Path, *args: str) -> str:
    return run_git(["-C", str(repo), *args]).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    run_git(["init", "-q", "-b", "main", str(path)])
    run_git(["-C", str(path), "config", "user.name", "Test"])
    run_git(["-C", str(path), "config", "user.email", "test@example.com"])
    (path / "a.txt").write_text("base a\n", encoding="utf-8")
    (path / "b.txt").write_text("base b\n", encoding="utf-8")
    run_git(["-C", str(path), "add", "."])
    run_git(["-C", str(path), "commit", "-qm", "initial"])
    return path


@pytest.fixture()
def env(tmp_path: Path, repo: Path) -> SimpleNamespace:
    store = EventStore(tmp_path / "state" / "harness.sqlite3")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    service = WorkspaceService(store, data_dir=data_dir)
    project = service.create_project("p", [str(repo)])
    root = project["roots"][0]
    parent = store.create_session(
        title="parent",
        workspace=str(repo),
        project_id=project["id"],
        project_workspace_id=root["id"],
        run_location="current",
    )
    manager = WorktreeManager(store, service)
    return SimpleNamespace(
        tmp_path=tmp_path,
        repo=repo,
        store=store,
        service=service,
        project=project,
        root=root,
        parent=parent,
        manager=manager,
    )


class FailingCommitConnection:
    def __init__(self, real) -> None:
        self._real = real
        self._fail_once = True

    def execute(self, *args, **kwargs):
        return self._real.execute(*args, **kwargs)

    def commit(self):
        if self._fail_once:
            self._fail_once = False
            raise sqlite3.OperationalError("forced commit failure")
        return self._real.commit()

    def rollback(self):
        return self._real.rollback()

    def close(self):
        return self._real.close()


# -- finding 1: merge DB failure must revert parent and stay retryable --------
def test_merge_commit_failure_reverts_parent_and_can_retry(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    row = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_merge_db_fail"
    )
    env.manager.activate(row["id"])
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("child changed a\n", encoding="utf-8")
    (worktree / "new.txt").write_text("child added\n", encoding="utf-8")
    assert git_out(env.repo, "status", "--porcelain") == ""

    real_open = env.manager._open
    monkeypatch.setattr(
        env.manager,
        "_open",
        lambda: FailingCommitConnection(real_open()),
    )
    with pytest.raises(sqlite3.OperationalError, match="forced commit failure"):
        env.manager.merge(row["id"])

    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "base a\n"
    assert not (env.repo / "new.txt").exists()
    assert git_out(env.repo, "status", "--porcelain") == ""
    assert git_out(env.repo, "diff", "--cached", "--name-only") == ""
    assert env.manager.get(row["id"])["status"] == "active"

    monkeypatch.setattr(env.manager, "_open", real_open)
    merged = env.manager.merge(row["id"])
    assert merged["status"] == "merged"
    assert (env.repo / "a.txt").read_text(encoding="utf-8") == "child changed a\n"
    assert (env.repo / "new.txt").read_text(encoding="utf-8") == "child added\n"
    status = git_out(env.repo, "status", "--porcelain")
    assert "M  a.txt" in status
    assert "A  new.txt" in status


def test_merge_rollback_failure_surfaces_clear_error(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
):
    row = env.manager.create(
        env.root["id"], env.parent["id"], session_id="ses_merge_revert_fail"
    )
    env.manager.activate(row["id"])
    worktree = Path(row["path"])
    (worktree / "a.txt").write_text("child changed a\n", encoding="utf-8")
    (worktree / "new.txt").write_text("child added\n", encoding="utf-8")

    real_open = env.manager._open
    monkeypatch.setattr(
        env.manager,
        "_open",
        lambda: FailingCommitConnection(real_open()),
    )
    real_run_git = env.manager._run_git

    def fake_run_git(args, **kwargs):
        if "apply" in args and "-R" in args:
            return subprocess.CompletedProcess(
                ["git", *args], 1, "", "simulated revert failure"
            )
        return real_run_git(args, **kwargs)

    monkeypatch.setattr(env.manager, "_run_git", fake_run_git)
    with pytest.raises(WorktreeError) as excinfo:
        env.manager.merge(row["id"])
    assert excinfo.value.code == "merge_rollback_failed"
    assert excinfo.value.status_code == 500
    assert "回滚" in excinfo.value.message
    assert env.manager.get(row["id"])["status"] == "active"


# -- finding 2: create must bind parent to the target project root ------------
def test_create_rejects_parent_worktree_from_other_root_and_accepts_same_root(
    env: SimpleNamespace,
):
    second_repo = env.tmp_path / "repo-b"
    shutil.copytree(env.repo, second_repo)
    root_b = env.service.add_root(env.project["id"], str(second_repo))
    parent_b = env.store.create_session(
        title="parent-b",
        workspace=str(second_repo),
        project_id=env.project["id"],
        project_workspace_id=root_b["id"],
        run_location="current",
    )
    row_b = env.manager.create(
        root_b["id"], parent_b["id"], session_id="ses_root_b_wt"
    )
    row_b = env.manager.activate(row_b["id"])
    child_b = env.store.create_session(
        session_id="ses_root_b_wt",
        title="child-b",
        workspace=row_b["path"],
        parent_session_id=parent_b["id"],
        project_id=env.project["id"],
        project_workspace_id=root_b["id"],
        run_location="worktree",
    )

    with pytest.raises(WorktreeError) as excinfo:
        env.manager.create(
            env.root["id"], child_b["id"], session_id="ses_cross_root"
        )
    assert excinfo.value.code == "parent_mismatch"
    assert excinfo.value.status_code == 400
    assert env.manager.list_for_session("ses_cross_root") == []

    same_root = env.manager.create(
        root_b["id"], child_b["id"], session_id="ses_same_root_b"
    )
    assert same_root["project_root_id"] == root_b["id"]
    assert same_root["status"] == "creating"
    assert Path(same_root["path"]).is_dir()


# -- finding 3: DST-aware wall-time scheduling --------------------------------
def test_daily_next_occurrence_follows_new_york_dst(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    tz = local_tz()
    assert isinstance(tz, ZoneInfo)

    # Spring forward (2026-03-08 02:00): 08:00 local must be 08:00 EDT.
    spring_after = dt.datetime(2026, 3, 7, 12, 0, tzinfo=tz)
    spring_next = next_occurrence(
        {"kind": "daily", "at_time": "08:00"}, spring_after
    )
    assert spring_next == dt.datetime(2026, 3, 8, 12, 0, tzinfo=dt.timezone.utc)
    spring_local = spring_next.astimezone(tz)
    assert (spring_local.hour, spring_local.minute) == (8, 0)
    assert spring_local.utcoffset() == dt.timedelta(hours=-4)

    # Fall back (2026-11-01 02:00): before and after transition offsets differ.
    fall_same_day = next_occurrence(
        {"kind": "daily", "at_time": "08:00"},
        dt.datetime(2026, 10, 31, 7, 0, tzinfo=tz),
    )
    assert fall_same_day == dt.datetime(
        2026, 10, 31, 12, 0, tzinfo=dt.timezone.utc
    )
    fall_next = next_occurrence(
        {"kind": "daily", "at_time": "08:00"},
        dt.datetime(2026, 10, 31, 12, 0, tzinfo=tz),
    )
    assert fall_next == dt.datetime(2026, 11, 1, 13, 0, tzinfo=dt.timezone.utc)
    fall_local = fall_next.astimezone(tz)
    assert (fall_local.hour, fall_local.minute) == (8, 0)
    assert fall_local.utcoffset() == dt.timedelta(hours=-5)

    # Ambiguous fall-back wall time: 01:45 EDT -> next 01:30 is the EST one.
    ambiguous = next_occurrence(
        {"kind": "daily", "at_time": "01:30"},
        dt.datetime(2026, 11, 1, 1, 45, tzinfo=tz, fold=0),
    )
    assert ambiguous == dt.datetime(
        2026, 11, 1, 6, 30, tzinfo=dt.timezone.utc
    )
    assert ambiguous.astimezone(tz).utcoffset() == dt.timedelta(hours=-5)

    # Nonexistent spring-gap wall time normalizes after the jump.
    gap_next = next_occurrence(
        {"kind": "daily", "at_time": "02:30"},
        dt.datetime(2026, 3, 7, 12, 0, tzinfo=tz),
    )
    assert gap_next == dt.datetime(2026, 3, 8, 7, 30, tzinfo=dt.timezone.utc)
    gap_local = gap_next.astimezone(tz)
    assert (gap_local.hour, gap_local.minute) == (3, 30)

    hourly = next_occurrence(
        {"kind": "hourly", "interval_hours": 1, "at_minute": 0},
        dt.datetime(2026, 3, 8, 1, 30, tzinfo=tz),
    )
    assert hourly == dt.datetime(2026, 3, 8, 7, 0, tzinfo=dt.timezone.utc)


# -- finding 7: strict parse_interval validation ------------------------------
def test_parse_interval_rejects_fractional_nonfinite_and_bool():
    assert parse_interval(90) == 90
    assert parse_interval(90.0) == 90
    assert parse_interval("90m") == 5400
    for bad in (
        90.9,
        float("inf"),
        float("-inf"),
        float("nan"),
        True,
        False,
        "90.9m",
        None,
    ):
        with pytest.raises(ScheduleError):
            parse_interval(bad)


# -- finding 4: schedule delivery failure is visible and not retried forever --
class FailingQueueRuntime:
    def __init__(self) -> None:
        self.started: list[tuple[str, str]] = []
        self.queued: list[tuple[str, str]] = []

    async def start_run(self, session_id: str, *, text: str, **_: object) -> dict:
        raise ActiveRunError("run_active")

    def enqueue_message(self, session_id: str, *, text: str, **_: object) -> dict:
        self.queued.append((session_id, text))
        raise QueueError("message queue is full (max_size=20)")


async def test_schedule_delivery_failure_is_visible_and_no_silent_success(
    tmp_path: Path,
):
    store = EventStore(tmp_path / "state" / "harness.sqlite3")
    runtime = FailingQueueRuntime()
    runner = ScheduleRunner(store, runtime)
    created = store.create_schedule(
        title="提醒",
        prompt="ping",
        kind="interval",
        interval_seconds=600,
        next_run_at="2026-12-14T00:00:00+00:00",
    )
    now = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc)
    assert await runner.tick(now) == []

    row = store.get_schedule(created["id"])
    assert row["last_run_at"] is None
    assert row["next_run_at"] == "2026-12-15T12:10:00+00:00"
    events = store.list_events(row["session_id"])
    assert not any(event["type"] == "schedule.fired" for event in events)
    failed = [event for event in events if event["type"] == "schedule.failed"]
    assert len(failed) == 1
    data = failed[0]["data"]
    assert data["schedule_id"] == created["id"]
    assert data["error_type"] == "QueueError"
    assert "queue is full" in data["error"]
    assert data["retryable"] is False
    assert data["next_run_at"] == "2026-12-15T12:10:00+00:00"
    assert row["last_event_seq"] == failed[0]["seq"]

    # Still before next_run_at: no tight retry loop and no duplicate failure.
    assert await runner.tick(now) == []
    assert len(
        [event for event in store.list_events(row["session_id"]) if event["type"] == "schedule.failed"]
    ) == 1


# -- finding 5: shared api_key_ref must survive provider deletion/update ------
def make_model() -> ModelConfig:
    return ModelConfig(
        id="model-1",
        name="model-1 name",
        context=128_000,
        output=8_192,
        image=False,
        native_search=False,
        efforts=["low", "high"],
        default_effort="high",
    )


def make_provider(provider_id: str, **overrides) -> ProviderConfig:
    values = {
        "id": provider_id,
        "name": f"{provider_id} provider",
        "protocol": "openai-chat",
        "base_url": "https://api.example.com",
        "enabled": True,
        "models": [make_model()],
        "api_key_ref": None,
    }
    values.update(overrides)
    return ProviderConfig(**values)


def test_delete_provider_preserves_shared_secret_until_last_reference(tmp_path):
    secrets = MemorySecretStore()
    settings_path = tmp_path / "settings.json"
    store = SettingsStore(settings_path, secrets)
    store.upsert_provider(make_provider("alpha"), api_key="sk-shared")
    store.upsert_provider(make_provider("beta", api_key_ref="alpha"))
    assert secrets.get("alpha") == "sk-shared"

    assert store.delete_provider("alpha") is True
    assert secrets.get("alpha") == "sk-shared"
    assert store.get_provider("beta").api_key_ref == "alpha"
    reloaded = SettingsStore(settings_path, secrets)
    reloaded.load()
    assert reloaded.get_provider("beta").api_key_ref == "alpha"
    assert secrets.get("alpha") == "sk-shared"

    assert store.delete_provider("beta") is True
    assert secrets.get("alpha") is None
    assert len(secrets) == 0


def test_update_provider_api_key_keeps_shared_ref_for_other(tmp_path):
    secrets = MemorySecretStore()
    settings_path = tmp_path / "settings.json"
    store = SettingsStore(settings_path, secrets)
    store.upsert_provider(make_provider("alpha", api_key_ref="shared"))
    secrets.set("shared", "sk-original")
    store.upsert_provider(make_provider("beta", api_key_ref="shared"))
    assert secrets.get("shared") == "sk-original"

    updated = store.upsert_provider(
        make_provider("alpha", api_key_ref="shared"), api_key="sk-rotated"
    )
    assert updated.api_key_ref == "alpha"
    assert secrets.get("alpha") == "sk-rotated"
    assert secrets.get("shared") == "sk-original"
    assert store.get_provider("beta").api_key_ref == "shared"
    reloaded = SettingsStore(settings_path, secrets)
    reloaded.load()
    assert reloaded.get_provider("beta").api_key_ref == "shared"
    assert secrets.get("shared") == "sk-original"


# -- finding 6: ACP uploaded images cleaned when start_run fails ---------------
class TextProvider:
    name = "script-text"

    async def stream(self, request):
        yield Chunk(type="text", text="ok")
        yield Chunk(type="usage", usage={"prompt_tokens": 1, "completion_tokens": 1})
        yield Chunk(type="done")


class AcpClient:
    def __init__(self, settings: Settings, provider) -> None:
        self.inbox: asyncio.Queue[str | None] = asyncio.Queue()
        self.outbox: asyncio.Queue[dict] = asyncio.Queue()
        self.backlog: list[dict] = []
        self.next_id = 1
        self.server = AcpServer(
            settings,
            provider=provider,
            read_line=self._read_line,
            write_line=self._write_line,
        )
        self.task: asyncio.Task | None = None

    async def _read_line(self) -> str | None:
        return await self.inbox.get()

    def _write_line(self, line: str) -> None:
        self.outbox.put_nowait(json.loads(line))

    async def start(self) -> "AcpClient":
        self.task = asyncio.create_task(self.server.run())
        return self

    async def close(self) -> None:
        await self.inbox.put(None)
        if self.task is not None:
            try:
                await asyncio.wait_for(self.task, timeout=5)
            except asyncio.TimeoutError:
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)

    async def send(self, message: dict) -> None:
        await self.inbox.put(json.dumps(message, ensure_ascii=False))

    async def request(self, method: str, params: dict | None = None) -> int:
        request_id = self.next_id
        self.next_id += 1
        await self.send({
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        })
        return request_id

    async def wait_for(self, predicate, timeout: float = 5.0) -> dict:
        for index, message in enumerate(self.backlog):
            if predicate(message):
                return self.backlog.pop(index)
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise AssertionError(
                    f"timed out waiting for message; backlog={self.backlog}"
                )
            try:
                message = await asyncio.wait_for(self.outbox.get(), remaining)
            except asyncio.TimeoutError:
                raise AssertionError(
                    f"timed out waiting for message; backlog={self.backlog}"
                ) from None
            if predicate(message):
                return message
            self.backlog.append(message)

    async def call(
        self, method: str, params: dict | None = None, timeout: float = 10.0
    ) -> dict:
        request_id = await self.request(method, params)
        return await self.wait_for(
            lambda m: m.get("id") == request_id and "method" not in m,
            timeout=timeout,
        )


async def test_acp_prompt_cleans_uploaded_images_on_start_run_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    settings = Settings(
        data_dir=tmp_path / "data", provider="mock", serve_ui=False
    )
    client = await AcpClient(settings, TextProvider()).start()
    try:
        await client.call(
            "initialize", {"protocolVersion": 1, "clientCapabilities": {}}
        )
        created = await client.call(
            "session/new", {"cwd": str(tmp_path), "mcpServers": []}
        )
        session_id = created["result"]["sessionId"]
        upload_dir = settings.data_dir / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        preexisting = upload_dir / "preexisting.png"
        preexisting.write_bytes(b"existing-upload")
        image_prompt = [
            {"type": "image", "data": PNG_B64, "mimeType": "image/png"}
        ]
        original_start = client.server.runtime.start_run

        async def fail_active(*args, **kwargs):
            raise ActiveRunError("run_busy")

        monkeypatch.setattr(
            client.server.runtime, "start_run", fail_active
        )
        busy = await client.call(
            "session/prompt",
            {"sessionId": session_id, "prompt": image_prompt},
        )
        assert busy["error"]["code"] == SESSION_BUSY
        assert sorted(p.name for p in upload_dir.iterdir()) == ["preexisting.png"]
        assert preexisting.read_bytes() == b"existing-upload"

        async def fail_validation(*args, **kwargs):
            raise ValueError("invalid image payload")

        monkeypatch.setattr(
            client.server.runtime, "start_run", fail_validation
        )
        invalid = await client.call(
            "session/prompt",
            {"sessionId": session_id, "prompt": image_prompt},
        )
        assert invalid["error"]["code"] == INVALID_PARAMS
        assert sorted(p.name for p in upload_dir.iterdir()) == ["preexisting.png"]

        async def fail_media(*args, **kwargs):
            raise MediaError("unsupported media")

        monkeypatch.setattr(client.server.runtime, "start_run", fail_media)
        media = await client.call(
            "session/prompt",
            {"sessionId": session_id, "prompt": image_prompt},
        )
        assert media["error"]["code"] == INVALID_PARAMS
        assert sorted(p.name for p in upload_dir.iterdir()) == ["preexisting.png"]

        # Successful runs keep their newly uploaded image.
        monkeypatch.setattr(client.server.runtime, "start_run", original_start)
        ok = await client.call(
            "session/prompt",
            {
                "sessionId": session_id,
                "prompt": [
                    {"type": "text", "text": "看图"},
                    *image_prompt,
                ],
            },
            timeout=15.0,
        )
        assert "result" in ok, ok
        assert ok["result"]["stopReason"] == "end_turn"
        remaining = list(upload_dir.iterdir())
        assert len(remaining) == 2
        assert "preexisting.png" in {p.name for p in remaining}
        assert preexisting.read_bytes() == b"existing-upload"
    finally:
        await client.close()
