from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.mock import MockProvider
from budian_harness.runtime import ActiveRunError, EventBus
from budian_harness.schedules import (
    ScheduleError,
    ScheduleRunner,
    local_tz,
    next_occurrence,
    parse_at_time,
    parse_days,
    parse_every_hours,
    parse_interval,
    parse_minute,
)
from budian_harness.settings_store import MemorySecretStore
from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.schedule import ScheduleTaskTool


@pytest.fixture()
def store(tmp_path):
    return EventStore(tmp_path / "harness.sqlite3")


class FakeRuntime:
    def __init__(self, busy: bool = False):
        self.started: list[tuple[str, str]] = []
        self.queued: list[tuple[str, str]] = []
        self.busy = busy

    async def start_run(self, session_id: str, *, text: str, **_: object) -> dict:
        if self.busy:
            raise ActiveRunError("会话正在运行")
        self.started.append((session_id, text))
        return {"run": {"id": "run_fake"}}

    def enqueue_message(self, session_id: str, *, text: str, **_: object) -> dict:
        self.queued.append((session_id, text))
        return {"queued": True}


def test_parse_interval_and_days():
    assert parse_interval("30m") == 1800
    assert parse_interval("2h") == 7200
    assert parse_interval("1d") == 86400
    assert parse_interval(120) == 120
    for bad in ("30s", "abc", 0, -5, 400 * 86400):
        with pytest.raises(ScheduleError):
            parse_interval(bad)
    assert parse_days(["一", "三"]) == "1,3"
    assert parse_days("1, 7") == "1,7"
    assert parse_days([]) == ""
    with pytest.raises(ScheduleError):
        parse_days([9])
    assert parse_at_time("08:30") == (8, 30)
    with pytest.raises(ScheduleError):
        parse_at_time("8:30")


def test_next_occurrence_interval_and_daily():
    now = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.timezone.utc)
    interval = next_occurrence({"kind": "interval", "interval_seconds": 1800}, now)
    assert interval == now + dt.timedelta(minutes=30)

    tz = local_tz()
    local_now = now.astimezone(tz)
    later_same_day = next_occurrence({"kind": "daily", "at_time": "23:59"}, local_now)
    assert later_same_day.astimezone(tz).strftime("%H:%M") == "23:59"
    assert later_same_day.date() == local_now.date()

    already_passed = next_occurrence({"kind": "daily", "at_time": "00:01"}, local_now)
    assert already_passed > later_same_day
    assert already_passed.astimezone(tz).day == (local_now + dt.timedelta(days=1)).day


def test_next_occurrence_respects_weekdays():
    tz = local_tz()
    # 2026-12-15 是周二；只允许周一 ⇒ 下一次是 12-21。
    after = dt.datetime(2026, 12, 15, 12, 0, tzinfo=tz)
    nxt = next_occurrence({"kind": "daily", "at_time": "09:00", "days": "1"}, after)
    assert nxt.astimezone(tz).isoweekday() == 1
    assert nxt.astimezone(tz).date() == dt.date(2026, 12, 21)


def test_store_schedule_crud(store):
    created = store.create_schedule(
        title="晨报", prompt="汇总今天的日程", kind="daily",
        at_time="08:30", days="1,3,5", next_run_at="2026-12-15T00:30:00+00:00",
    )
    assert created["id"].startswith("sch_")
    assert [row["id"] for row in store.list_schedules()] == [created["id"]]

    updated = store.update_schedule(created["id"], enabled=0)
    assert updated["enabled"] == 0
    assert store.due_schedules("2026-12-16T00:00:00+00:00") == []

    store.update_schedule(created["id"], enabled=1)
    assert [row["id"] for row in store.due_schedules("2026-12-16T00:00:00+00:00")] == [created["id"]]
    assert store.delete_schedule(created["id"]) is True
    assert store.delete_schedule(created["id"]) is False


async def test_runner_fires_once_and_advances(store):
    runtime = FakeRuntime()
    runner = ScheduleRunner(store, runtime)
    created = store.create_schedule(
        title="提醒", prompt="该喝水了", kind="interval", interval_seconds=600,
        next_run_at="2026-12-14T00:00:00+00:00",
    )

    fired = await runner.tick(dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc))
    assert [item["schedule_id"] for item in fired] == [created["id"]]
    assert runtime.started and runtime.started[0][1] == "该喝水了"
    row = store.get_schedule(created["id"])
    assert row["next_run_at"] > "2026-12-15T12:00:00+00:00"
    events = store.list_events(row["session_id"])
    assert any(event["type"] == "schedule.fired" for event in events)

    # 同一时刻再 tick 不会重复触发。
    assert await runner.tick(dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc)) == []


async def test_runner_updates_bus_watermark_after_direct_fire_event(store):
    """schedule.fired 直接落库也要通过 store 监听推进 transient 水位。"""
    session = store.create_session(title="调度水位")
    runtime = FakeRuntime()
    runtime.bus = EventBus(seq_provider=store.last_seq)
    # 模拟 Runtime 的接线：任何 append_event 都通知 EventBus。
    store.add_event_listener(runtime.bus.observe_persisted)
    queue = runtime.bus.subscribe(session["id"])
    store.create_schedule(
        title="提醒",
        prompt="ping",
        kind="interval",
        interval_seconds=600,
        next_run_at="2026-12-14T00:00:00+00:00",
        session_id=session["id"],
    )
    runner = ScheduleRunner(store, runtime)

    await runner.tick(dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc))
    expected = store.last_seq(session["id"])
    runtime.bus.publish(session["id"], {
        "type": "assistant.delta",
        "session_id": session["id"],
        "transient": True,
        "data": {"text": "fresh"},
    })

    assert queue.get_nowait()["anchor_seq"] == expected


async def test_runner_collapses_missed_runs(store):
    runtime = FakeRuntime()
    runner = ScheduleRunner(store, runtime)
    created = store.create_schedule(
        title="每小时", prompt="ping", kind="interval", interval_seconds=3600,
        next_run_at="2026-12-01T00:00:00+00:00",
    )
    fired = await runner.tick(dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc))
    assert len(fired) == 1
    row = store.get_schedule(created["id"])
    assert row["next_run_at"] == "2026-12-15T13:00:00+00:00"


async def test_runner_creates_session_and_queues_when_busy(store):
    runner = ScheduleRunner(store, FakeRuntime())
    created = store.create_schedule(
        title="新建会话的任务", prompt="做点什么", kind="interval", interval_seconds=600,
        next_run_at="2026-12-14T00:00:00+00:00",
    )
    await runner.tick(dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc))
    row = store.get_schedule(created["id"])
    assert row["session_id"], "没有指定会话时应新建一个"
    assert store.get_session(row["session_id"])["title"] == "新建会话的任务"

    busy = FakeRuntime(busy=True)
    busy_runner = ScheduleRunner(store, busy)
    created2 = store.create_schedule(
        title="忙线任务", prompt="排队吧", kind="interval", interval_seconds=600,
        next_run_at="2026-12-14T00:00:00+00:00",
    )
    await busy_runner.tick(dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc))
    assert busy.queued and busy.queued[0][1] == "排队吧"
    assert store.get_schedule(created2["id"])["last_run_at"] is not None


async def test_schedule_tool_create_list_pause_cancel(store, tmp_path):
    ctx = ToolContext(session_id="ses_x", run_id="run_x", workspace=tmp_path, store=store)

    created = await ScheduleTaskTool().run(
        {"action": "create", "title": "日报", "prompt": "写日报", "every": "2h"}, ctx
    )
    assert not created.is_error, created.content
    listed = await ScheduleTaskTool().run({"action": "list"}, ctx)
    assert "日报" in listed.content
    schedule_id = store.list_schedules()[0]["id"]

    paused = await ScheduleTaskTool().run({"action": "pause", "id": schedule_id}, ctx)
    assert "已暂停" in paused.content
    assert store.get_schedule(schedule_id)["enabled"] == 0
    resumed = await ScheduleTaskTool().run({"action": "resume", "id": schedule_id}, ctx)
    assert "已恢复" in resumed.content

    cancelled = await ScheduleTaskTool().run({"action": "cancel", "id": schedule_id}, ctx)
    assert "已删除" in cancelled.content
    assert store.list_schedules() == []

    bad = await ScheduleTaskTool().run(
        {"action": "create", "title": "x", "prompt": "y", "every": "30s"}, ctx
    )
    assert bad.is_error
    both = await ScheduleTaskTool().run(
        {"action": "create", "title": "x", "prompt": "y", "every": "2h", "at": "08:00"}, ctx
    )
    assert both.is_error


@pytest.fixture()
def schedule_client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    app = create_app(settings, provider=MockProvider(), secrets=MemorySecretStore())
    with TestClient(app) as client:
        yield client


def test_schedule_rest_lifecycle(schedule_client):
    created = schedule_client.post("/api/schedules", json={
        "title": "晨间提醒", "prompt": "看看今天的日程", "every": "30m",
    })
    assert created.status_code == 200, created.text
    schedule_id = created.json()["id"]

    listed = schedule_client.get("/api/schedules").json()["schedules"]
    assert [row["id"] for row in listed] == [schedule_id]

    paused = schedule_client.patch(f"/api/schedules/{schedule_id}", json={"enabled": False})
    assert paused.status_code == 200 and paused.json()["enabled"] == 0
    resumed = schedule_client.patch(f"/api/schedules/{schedule_id}", json={"enabled": True})
    assert resumed.json()["enabled"] == 1

    assert schedule_client.delete(f"/api/schedules/{schedule_id}").status_code == 200
    assert schedule_client.get("/api/schedules").json()["schedules"] == []
    assert schedule_client.delete(f"/api/schedules/{schedule_id}").status_code == 404


def test_schedule_rest_validation(schedule_client):
    both = schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "y", "every": "2h", "at": "08:00",
    })
    assert both.status_code == 400
    neither = schedule_client.post("/api/schedules", json={"title": "x", "prompt": "y"})
    assert neither.status_code == 400
    bad_interval = schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "y", "every": "30s",
    })
    assert bad_interval.status_code == 400
    bad_time = schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "y", "at": "8:00",
    })
    assert bad_time.status_code == 400
    missing_session = schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "y", "every": "2h", "session_id": "ses_missing",
    })
    assert missing_session.status_code == 404
    blank_title = schedule_client.post("/api/schedules", json={
        "title": " ", "prompt": "y", "every": "2h",
    })
    assert blank_title.status_code == 400
    blank_prompt = schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "   ", "every": "2h",
    })
    assert blank_prompt.status_code == 400


def test_schedule_rest_create_list_persists_across_restart(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)

    def make_client() -> TestClient:
        app = create_app(settings, provider=MockProvider(), secrets=MemorySecretStore())
        return TestClient(app)

    with make_client() as client:
        created = client.post("/api/schedules", json={
            "title": "午间巡检", "prompt": "检查服务是否在线", "at": "12:30", "days": [1, 3, 5],
        })
        assert created.status_code == 200, created.text
        schedule_id = created.json()["id"]
        listed = client.get("/api/schedules").json()["schedules"]
        assert [(row["id"], row["title"]) for row in listed] == [(schedule_id, "午间巡检")]

    with make_client() as client:
        listed = client.get("/api/schedules").json()["schedules"]
        assert [(row["id"], row["title"]) for row in listed] == [(schedule_id, "午间巡检")]
        row = listed[0]
        assert row["prompt"] == "检查服务是否在线"
        assert row["kind"] == "daily" and row["at_time"] == "12:30" and row["days"] == "1,3,5"


async def test_schedule_tool_updates_conditions(store, tmp_path):
    ctx = ToolContext(session_id="ses_x", run_id="run_x", workspace=tmp_path, store=store)
    await ScheduleTaskTool().run(
        {"action": "create", "title": "旧名字", "prompt": "旧内容", "every": "2h"}, ctx
    )
    schedule_id = store.list_schedules()[0]["id"]

    changed = await ScheduleTaskTool().run({
        "action": "update", "id": schedule_id,
        "title": "新名字", "prompt": "新内容", "at": "07:15", "days": [2, 4],
    }, ctx)
    assert not changed.is_error, changed.content
    row = store.get_schedule(schedule_id)
    assert (row["title"], row["prompt"]) == ("新名字", "新内容")
    assert row["kind"] == "daily" and row["at_time"] == "07:15" and row["days"] == "2,4"
    assert row["interval_seconds"] is None

    switched = await ScheduleTaskTool().run({"action": "update", "id": schedule_id, "every": "1d"}, ctx)
    assert not switched.is_error, switched.content
    row = store.get_schedule(schedule_id)
    assert row["kind"] == "interval" and row["interval_seconds"] == 86400

    missing = await ScheduleTaskTool().run({"action": "update", "id": "sch_missing", "title": "x"}, ctx)
    assert missing.is_error
    empty = await ScheduleTaskTool().run({"action": "update", "id": schedule_id}, ctx)
    assert empty.is_error
    bad = await ScheduleTaskTool().run({"action": "update", "id": schedule_id, "every": "5s"}, ctx)
    assert bad.is_error
    both = await ScheduleTaskTool().run(
        {"action": "update", "id": schedule_id, "every": "2h", "at": "08:00"}, ctx
    )
    assert both.is_error


def test_schedule_rest_edit(schedule_client):
    created = schedule_client.post("/api/schedules", json={
        "title": "旧任务", "prompt": "旧内容", "every": "2h",
    }).json()
    schedule_id = created["id"]

    edited = schedule_client.patch(f"/api/schedules/{schedule_id}", json={
        "title": "改过的任务", "prompt": "新内容", "at": "21:40", "days": [6, 7],
    })
    assert edited.status_code == 200, edited.text
    row = edited.json()
    assert row["title"] == "改过的任务" and row["prompt"] == "新内容"
    assert row["kind"] == "daily" and row["at_time"] == "21:40" and row["days"] == "6,7"

    back = schedule_client.patch(f"/api/schedules/{schedule_id}", json={"every": "30m"})
    assert back.status_code == 200
    assert back.json()["kind"] == "interval" and back.json()["interval_seconds"] == 1800

    assert schedule_client.patch(f"/api/schedules/{schedule_id}", json={"every": "5s"}).status_code == 400
    assert schedule_client.patch(f"/api/schedules/{schedule_id}", json={"title": " "}).status_code == 400
    assert schedule_client.patch(
        f"/api/schedules/{schedule_id}", json={"session_id": "ses_missing"}
    ).status_code == 404


def test_parse_every_hours_and_minute():
    assert parse_every_hours(2) == 2
    assert parse_every_hours("6") == 6
    for bad in (0, 25, "x", True, 1.5, "1h"):
        with pytest.raises(ScheduleError):
            parse_every_hours(bad)
    assert parse_minute(None) == 0
    assert parse_minute(30) == 30
    assert parse_minute("05") == 5
    for bad in (60, -1, "x", True, 1.5):
        with pytest.raises(ScheduleError):
            parse_minute(bad)


def test_next_occurrence_hourly_aligned():
    tz = local_tz()
    row = {"kind": "hourly", "interval_hours": 2, "at_minute": 0}
    start = dt.datetime(2026, 12, 14, 10, 17, tzinfo=tz)
    first = next_occurrence(row, start).astimezone(tz)
    assert (first.hour % 2, first.minute) == (0, 0) and first > start
    assert first == dt.datetime(2026, 12, 14, 12, 0, tzinfo=tz)

    exact = dt.datetime(2026, 12, 14, 12, 0, tzinfo=tz)
    assert next_occurrence(row, exact).astimezone(tz) == dt.datetime(2026, 12, 14, 14, 0, tzinfo=tz)

    quarter = {"kind": "hourly", "interval_hours": 3, "at_minute": 30}
    got = next_occurrence(quarter, dt.datetime(2026, 12, 14, 12, 45, tzinfo=tz)).astimezone(tz)
    assert got.minute == 30 and got.hour % 3 == 0 and got > dt.datetime(2026, 12, 14, 12, 45, tzinfo=tz)

    hourly = {"kind": "hourly", "interval_hours": 1, "at_minute": 15}
    got = next_occurrence(hourly, dt.datetime(2026, 12, 14, 12, 16, tzinfo=tz)).astimezone(tz)
    assert got == dt.datetime(2026, 12, 14, 13, 15, tzinfo=tz)


async def test_schedule_tool_hourly(store, tmp_path):
    ctx = ToolContext(session_id="ses_x", run_id="run_x", workspace=tmp_path, store=store)
    created = await ScheduleTaskTool().run({
        "action": "create", "title": "整点巡检", "prompt": "看看日志", "every_hours": 6,
    }, ctx)
    assert not created.is_error, created.content
    row = store.list_schedules()[0]
    assert row["kind"] == "hourly" and row["interval_hours"] == 6 and row["at_minute"] == 0
    assert "每 6 小时" in created.content

    edited = await ScheduleTaskTool().run({
        "action": "update", "id": row["id"], "every_hours": 2, "minute": 30,
    }, ctx)
    assert not edited.is_error, edited.content
    row = store.get_schedule(row["id"])
    assert (row["interval_hours"], row["at_minute"]) == (2, 30)
    assert row["kind"] == "hourly"

    clash = await ScheduleTaskTool().run({
        "action": "update", "id": row["id"], "every_hours": 2, "at": "08:00",
    }, ctx)
    assert clash.is_error
    bad = await ScheduleTaskTool().run({"action": "create", "title": "x", "prompt": "y",
                                        "every_hours": 25}, ctx)
    assert bad.is_error
    none = await ScheduleTaskTool().run({"action": "create", "title": "x", "prompt": "y"}, ctx)
    assert none.is_error


def test_schedule_rest_hourly(schedule_client):
    created = schedule_client.post("/api/schedules", json={
        "title": "整点", "prompt": "跑", "every_hours": 4, "minute": 5,
    })
    assert created.status_code == 200, created.text
    row = created.json()
    assert row["kind"] == "hourly" and row["interval_hours"] == 4 and row["at_minute"] == 5

    edited = schedule_client.patch(f"/api/schedules/{row['id']}", json={
        "every_hours": 1, "minute": 0,
    })
    assert edited.status_code == 200 and edited.json()["at_minute"] == 0

    assert schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "y", "every_hours": 0,
    }).status_code == 422
    assert schedule_client.post("/api/schedules", json={
        "title": "x", "prompt": "y", "every": "2h", "every_hours": 2,
    }).status_code == 400


def test_schedule_rest_blank_title_and_prompt_rejected(schedule_client):
    for payload in (
        {"title": "   ", "prompt": "有效内容", "every": "30m"},
        {"title": "有效标题", "prompt": " \t\n", "every": "30m"},
    ):
        response = schedule_client.post("/api/schedules", json=payload)
        assert response.status_code == 400, response.text
    created = schedule_client.post("/api/schedules", json={
        "title": "  带空格的标题  ", "prompt": "内容", "every": "30m",
    })
    assert created.status_code == 200, created.text
    assert created.json()["title"] == "带空格的标题"
    schedule_id = created.json()["id"]
    patched = schedule_client.patch(f"/api/schedules/{schedule_id}", json={"prompt": "   "})
    assert patched.status_code == 400
    patched_title = schedule_client.patch(f"/api/schedules/{schedule_id}", json={"title": "  "})
    assert patched_title.status_code == 400


def test_schedule_survives_app_restart(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)

    def make_client():
        return TestClient(create_app(settings, provider=MockProvider(), secrets=MemorySecretStore()))

    with make_client() as client:
        sid = client.post("/api/sessions", json={"title": "sched-session"}).json()["id"]
        created = client.post("/api/schedules", json={
            "title": "重启后还在", "prompt": "写日报", "every": "1d", "session_id": sid,
        })
        assert created.status_code == 200, created.text
        schedule_id = created.json()["id"]
        next_run_at = created.json()["next_run_at"]

    with make_client() as client:
        rows = client.get("/api/schedules").json()["schedules"]
        row = next(item for item in rows if item["id"] == schedule_id)
        assert row["title"] == "重启后还在"
        assert row["prompt"] == "写日报"
        assert row["kind"] == "interval"
        assert row["interval_seconds"] == 86400
        assert row["session_id"] == sid
        assert row["next_run_at"] == next_run_at, "重启读取不应改写已持久化的触发时间"
        # 未来才到期的任务不应在启动时被补触发。
        events = client.get(f"/api/sessions/{sid}/events").json()["events"]
        assert not any(event["type"] == "schedule.fired" for event in events)


def test_patch_enabled_true_keeps_next_run_at_for_enabled_schedule(schedule_client):
    """已启用任务显式 enabled:true 不得重排 next_run_at（停机欠账/即将触发）。"""
    created = schedule_client.post("/api/schedules", json={
        "title": "保持排期", "prompt": "ping", "every": "30m",
    })
    assert created.status_code == 200, created.text
    schedule_id = created.json()["id"]
    store = schedule_client.app.state.store
    past_due = "2026-01-01T00:00:00+00:00"
    imminent = (
        dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=15)
    ).isoformat(timespec="seconds")

    for due in (past_due, imminent):
        store.update_schedule(schedule_id, next_run_at=due)
        response = schedule_client.patch(
            f"/api/schedules/{schedule_id}", json={"enabled": True}
        )
        assert response.status_code == 200, response.text
        assert response.json()["next_run_at"] == due
        assert store.get_schedule(schedule_id)["next_run_at"] == due

    # 同时改标题但回传 enabled:true 也不能重排。
    store.update_schedule(schedule_id, next_run_at=past_due)
    renamed = schedule_client.patch(
        f"/api/schedules/{schedule_id}",
        json={"enabled": True, "title": "改名但保持排期"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "改名但保持排期"
    assert renamed.json()["next_run_at"] == past_due
    # 仍留在到期队列，供 tick 补触发一次。
    assert any(
        row["id"] == schedule_id
        for row in store.due_schedules("2026-01-02T00:00:00+00:00")
    )


def test_patch_enabled_true_rearms_only_when_reenabling(schedule_client):
    created = schedule_client.post("/api/schedules", json={
        "title": "重排", "prompt": "ping", "every": "30m",
    })
    assert created.status_code == 200, created.text
    schedule_id = created.json()["id"]
    store = schedule_client.app.state.store
    due = "2026-01-01T00:00:00+00:00"
    store.update_schedule(schedule_id, enabled=0, next_run_at=due)

    response = schedule_client.patch(
        f"/api/schedules/{schedule_id}", json={"enabled": True}
    )
    assert response.status_code == 200, response.text
    assert response.json()["enabled"] == 1
    assert response.json()["next_run_at"] != due, "disabled→enabled 应按现在重排"
    assert dt.datetime.fromisoformat(response.json()["next_run_at"]) > dt.datetime.now(dt.timezone.utc)


async def test_preserved_due_schedule_fires_once_across_restart(store):
    """存储层：改标题/保持启用不移动 due；换新 runner（模拟重启）仍补触发一次。"""
    runtime = FakeRuntime()
    created = store.create_schedule(
        title="停机欠账", prompt="补一次", kind="interval", interval_seconds=600,
        next_run_at="2026-12-01T00:00:00+00:00",
    )
    kept = store.update_schedule(created["id"], enabled=1, title="重命名")
    assert kept["next_run_at"] == "2026-12-01T00:00:00+00:00"

    # 模拟进程重启：同一 SQLite 上的全新 runner。
    runner = ScheduleRunner(store, runtime)
    now = dt.datetime(2026, 12, 15, 12, 0, tzinfo=dt.timezone.utc)
    fired = await runner.tick(now)
    assert [item["schedule_id"] for item in fired] == [created["id"]]
    assert runtime.started and runtime.started[0][1] == "补一次"
    assert await runner.tick(now) == []
    row = store.get_schedule(created["id"])
    assert row["next_run_at"] > "2026-12-15T12:00:00+00:00"
