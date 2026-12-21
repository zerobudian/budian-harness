from __future__ import annotations

import asyncio
import datetime as dt
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MIN_INTERVAL_SECONDS = 60
MAX_HOURLY_HOURS = 24
DEFAULT_TICK_SECONDS = 20.0


class ScheduleError(ValueError):
    """调度参数不合法（给用户看的中文说明）。"""


def local_tz() -> dt.tzinfo:
    return dt.datetime.now().astimezone().tzinfo or dt.timezone.utc


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_at_time(value: Any) -> tuple[int, int]:
    if not isinstance(value, str) or not TIME_RE.match(value.strip()):
        raise ScheduleError("时间要写成 HH:MM（例如 08:30）。")
    hour, minute = value.strip().split(":")
    return int(hour), int(minute)


def parse_interval(value: Any) -> int:
    """把 30m / 2h / 1d 解析成秒；最小 60 秒，避免把 tick 压成忙循环。"""

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = int(value)
    elif isinstance(value, str):
        text = value.strip().lower()
        match = re.fullmatch(r"(\d+)\s*([smhd])", text)
        if not match:
            raise ScheduleError("间隔要写成 30m / 2h / 1d。")
        amount, unit = int(match.group(1)), match.group(2)
        seconds = amount * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    else:
        raise ScheduleError("间隔要写成 30m / 2h / 1d。")
    if seconds < MIN_INTERVAL_SECONDS:
        raise ScheduleError("间隔不能小于 1 分钟。")
    if seconds > 366 * 86400:
        raise ScheduleError("间隔不能超过一年。")
    return seconds


def parse_days(value: Any) -> str:
    """星期用 1–7（周一=1），也接受“一/二/…/日”；返回逗号分隔的规范串。"""

    if value in (None, "", []):
        return ""
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,，\s]+", str(value))
    mapping = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7,
               "mo": 1, "tu": 2, "we": 3, "th": 4, "fr": 5, "sa": 6, "su": 7}
    days: set[int] = set()
    for item in items:
        text = str(item).strip().lower()
        if not text:
            continue
        if text.isdigit():
            number = int(text)
        elif text in mapping:
            number = mapping[text]
        else:
            raise ScheduleError("星期要写成 1–7（周一=1）。")
        if not 1 <= number <= 7:
            raise ScheduleError("星期要写成 1–7（周一=1）。")
        days.add(number)
    return ",".join(str(day) for day in sorted(days))


def parse_every_hours(value: Any) -> int:
    """整点型：每 N 小时（1–24），从本地 0 点起算对齐。"""

    if isinstance(value, bool):
        raise ScheduleError("每几小时要写成 1–24 的整数。")
    if type(value) is int:
        hours = value
    elif isinstance(value, float) and value.is_integer():
        hours = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        hours = int(value.strip())
    else:
        raise ScheduleError("每几小时要写成 1–24 的整数。")
    if not 1 <= hours <= MAX_HOURLY_HOURS:
        raise ScheduleError("每几小时要写成 1–24 的整数。")
    return hours


def parse_minute(value: Any) -> int:
    if value in (None, ""):
        return 0
    if isinstance(value, bool):
        raise ScheduleError("分钟要写成 0–59。")
    if type(value) is int:
        minute = value
    elif isinstance(value, float) and value.is_integer():
        minute = int(value)
    elif isinstance(value, str) and value.strip().isdigit():
        minute = int(value.strip())
    else:
        raise ScheduleError("分钟要写成 0–59。")
    if not 0 <= minute <= 59:
        raise ScheduleError("分钟要写成 0–59。")
    return minute


def next_occurrence(row: dict[str, Any], after: dt.datetime) -> dt.datetime:
    """下一次触发时间（UTC）。

    间隔型从「现在」往后推，整点型对齐本地整点（0 点起算每次隔 N 小时），日/周型按本地
    时区的 HH:MM 对齐。都从 after 而不是
    上一次的 next_run_at 起算——机器停过一段时间后只补最近一次，不补历史欠账。
    """

    tz = local_tz()
    if after.tzinfo is None:
        after = after.replace(tzinfo=tz)
    if row.get("kind") == "interval":
        return after + dt.timedelta(seconds=int(row.get("interval_seconds") or MIN_INTERVAL_SECONDS))
    if row.get("kind") == "hourly":
        hours = max(1, min(MAX_HOURLY_HOURS, int(row.get("interval_hours") or 1)))
        minute = int(row.get("at_minute") or 0)
        local = after.astimezone(tz)
        candidate = local.replace(minute=minute, second=0, microsecond=0)
        if candidate <= local:
            candidate += dt.timedelta(hours=1)
        for _ in range(MAX_HOURLY_HOURS):
            if candidate.hour % hours == 0:
                break
            candidate += dt.timedelta(hours=1)
        return candidate.astimezone(dt.timezone.utc)
    hour, minute = parse_at_time(row.get("at_time"))
    local = after.astimezone(tz)
    candidate = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += dt.timedelta(days=1)
    days = [int(part) for part in str(row.get("days") or "").split(",") if part.strip().isdigit()]
    if days:
        for _ in range(8):
            if candidate.isoweekday() in days:
                break
            candidate += dt.timedelta(days=1)
    return candidate.astimezone(dt.timezone.utc)


class ScheduleRunner:
    """后台 tick 循环：到点就把 prompt 投进目标会话（没有就新建一个）。"""

    def __init__(self, store: Any, runtime: Any, *, tick_seconds: float = DEFAULT_TICK_SECONDS):
        self.store = store
        self.runtime = runtime
        self.tick_seconds = tick_seconds
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="schedule-ticker")

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 - 关停路径不抛
            pass

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 一次失败不能让循环退出
                logger.exception("schedule tick failed")
            await asyncio.sleep(self.tick_seconds)

    async def tick(self, now: dt.datetime | None = None) -> list[dict[str, Any]]:
        now = now or dt.datetime.now(dt.timezone.utc)
        due = self.store.due_schedules(now.isoformat(timespec="seconds"))
        fired: list[dict[str, Any]] = []
        for row in due:
            try:
                fired.append(await self.fire(row, now))
            except Exception:  # noqa: BLE001 - 单条坏调度不影响其他
                logger.exception("schedule fire failed: %s", row.get("id"))
        return fired

    async def fire(self, row: dict[str, Any], now: dt.datetime | None = None) -> dict[str, Any]:
        now = now or dt.datetime.now(dt.timezone.utc)
        session_id = row.get("session_id")
        if not session_id or self.store.get_session(session_id) is None:
            session = self.store.create_session(
                title=str(row.get("title") or "定时任务"),
                workspace=row.get("workspace"),
                model=row.get("model"),
                effort=row.get("effort"),
            )
            session_id = session["id"]
            self.store.update_schedule(row["id"], session_id=session_id)
        # 先推进时间再投递：投递失败也不会让同一条在每个 tick 反复触发。
        upcoming = next_occurrence(row, now)
        event = self.store.append_event(session_id, "schedule.fired", {
            "schedule_id": row["id"],
            "title": row.get("title") or "",
            "session_id": session_id,
            "fired_at": now.isoformat(timespec="seconds"),
            "next_run_at": upcoming.isoformat(timespec="seconds"),
        })
        self.store.update_schedule(
            row["id"],
            next_run_at=upcoming.isoformat(timespec="seconds"),
            last_run_at=now.isoformat(timespec="seconds"),
            last_event_seq=int(event.get("seq") or 0),
        )
        await self._inject(session_id, str(row.get("prompt") or ""))
        return {"schedule_id": row["id"], "session_id": session_id,
                "next_run_at": upcoming.isoformat(timespec="seconds")}

    async def _inject(self, session_id: str, text: str) -> None:
        from .runtime import ActiveRunError

        try:
            await self.runtime.start_run(session_id, text=text)
        except ActiveRunError:
            self.runtime.enqueue_message(session_id, text=text)
