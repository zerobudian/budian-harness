from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import os
import re
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")
MIN_INTERVAL_SECONDS = 60
MAX_HOURLY_HOURS = 24
DEFAULT_TICK_SECONDS = 20.0


class ScheduleError(ValueError):
    """调度参数不合法（给用户看的中文说明）。"""


def _is_ascii_digits(value: str) -> bool:
    """Only ASCII 0-9; ``str.isdigit`` also accepts e.g. '²' and '١'."""

    return bool(value) and value.isascii() and value.isdigit()


def _zone_from_key(key: str) -> dt.tzinfo | None:
    name = key.strip()
    if name.startswith(":"):
        name = name[1:].strip()
    if not name or name.startswith("/") or ".." in name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None


def local_tz() -> dt.tzinfo:
    """返回带夏令时规则的本地时区（优先 IANA 名称，失败才退回固定偏移）。"""

    env_tz = os.environ.get("TZ")
    if env_tz:
        zone = _zone_from_key(env_tz)
        if zone is not None:
            return zone
    try:
        localtime = os.path.realpath("/etc/localtime")
        marker = os.sep + "zoneinfo" + os.sep
        if marker in localtime:
            zone = _zone_from_key(localtime.split(marker, 1)[1])
            if zone is not None:
                return zone
    except (OSError, ValueError):
        pass
    try:
        with open("/etc/timezone", encoding="utf-8") as handle:
            zone = _zone_from_key(handle.readline())
            if zone is not None:
                return zone
    except OSError:
        pass
    try:
        fallback = dt.datetime.now().astimezone().tzinfo
        if fallback is not None:
            return fallback
    except Exception:  # noqa: BLE001 - 极端环境退回 UTC
        pass
    return dt.timezone.utc


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_at_time(value: Any) -> tuple[int, int]:
    if not isinstance(value, str) or not TIME_RE.match(value.strip()):
        raise ScheduleError("时间要写成 HH:MM（例如 08:30）。")
    hour, minute = value.strip().split(":")
    return int(hour), int(minute)


def parse_interval(value: Any) -> int:
    """把 30m / 2h / 1d 解析成秒；最小 60 秒，避免把 tick 压成忙循环。"""

    if isinstance(value, bool):
        raise ScheduleError("间隔要写成 30m / 2h / 1d。")
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                raise ScheduleError("间隔必须是有限的整数秒，不能是小数或非有限数。")
        seconds = int(value)
    elif isinstance(value, str):
        text = value.strip().lower()
        match = re.fullmatch(r"([0-9]+)\s*([smhd])", text)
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
        if _is_ascii_digits(text):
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
    elif isinstance(value, str) and _is_ascii_digits(value.strip()):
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
    elif isinstance(value, str) and _is_ascii_digits(value.strip()):
        minute = int(value.strip())
    else:
        raise ScheduleError("分钟要写成 0–59。")
    if not 0 <= minute <= 59:
        raise ScheduleError("分钟要写成 0–59。")
    return minute


def _local_instants(naive: dt.datetime, tz: dt.tzinfo) -> list[dt.datetime]:
    """把本地墙面时间解析成 UTC 瞬间，正确处理 DST 重复/跳过。"""

    candidates: list[dt.datetime] = []
    seen: set[dt.datetime] = set()
    for fold in (0, 1):
        local = naive.replace(tzinfo=tz, fold=fold)
        instant = local.astimezone(dt.timezone.utc)
        back = instant.astimezone(tz)
        if back.replace(tzinfo=None) != naive:
            continue
        if instant not in seen:
            seen.add(instant)
            candidates.append(instant)
    if not candidates:
        # 春季跳过的本地时间（例如 02:30）：按跳变后的偏移归一化到随后时刻。
        candidates.append(
            naive.replace(tzinfo=tz, fold=0).astimezone(dt.timezone.utc)
        )
    candidates.sort()
    return candidates


def next_occurrence(row: dict[str, Any], after: dt.datetime) -> dt.datetime:
    """下一次触发时间（UTC）。

    间隔型从「现在」往后推，整点型对齐本地整点（0 点起算每次隔 N 小时），日/周型按本地
    时区的 HH:MM 对齐。都从 after 而不是
    上一次的 next_run_at 起算——机器停过一段时间后只补最近一次，不补历史欠账。
    """

    tz = local_tz()
    if after.tzinfo is None:
        after = after.replace(tzinfo=tz)
    after_utc = after.astimezone(dt.timezone.utc)
    if row.get("kind") == "interval":
        return after_utc + dt.timedelta(
            seconds=int(row.get("interval_seconds") or MIN_INTERVAL_SECONDS)
        )
    if row.get("kind") == "hourly":
        hours = max(1, min(MAX_HOURLY_HOURS, int(row.get("interval_hours") or 1)))
        minute = int(row.get("at_minute") or 0)
        local_day = after_utc.astimezone(tz).date()
        for offset in range(3):
            day = local_day + dt.timedelta(days=offset)
            best: dt.datetime | None = None
            for hour in range(24):
                if hour % hours != 0:
                    continue
                naive = dt.datetime.combine(day, dt.time(hour, minute))
                for instant in _local_instants(naive, tz):
                    if instant > after_utc and (best is None or instant < best):
                        best = instant
            if best is not None:
                return best
        return after_utc + dt.timedelta(hours=hours)
    hour, minute = parse_at_time(row.get("at_time"))
    days: set[int] = set()
    for part in str(row.get("days") or "").split(","):
        text = part.strip()
        if _is_ascii_digits(text):
            day = int(text)
            if 1 <= day <= 7:
                days.add(day)
    start_day = after_utc.astimezone(tz).date()
    for offset in range(370):
        day = start_day + dt.timedelta(days=offset)
        if days and day.isoweekday() not in days:
            continue
        naive = dt.datetime.combine(day, dt.time(hour, minute))
        for instant in _local_instants(naive, tz):
            if instant > after_utc:
                return instant
    raise ScheduleError("无法计算下一次触发时间。")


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
        upcoming = next_occurrence(row, now)
        upcoming_iso = upcoming.isoformat(timespec="seconds")
        now_iso_value = now.isoformat(timespec="seconds")
        session_id = row.get("session_id")
        session = self.store.get_session(session_id) if session_id else None
        # A bound schedule must never fire into an archived/deleted session or
        # a session whose workspace no longer matches the schedule's snapshot.
        skip_reason: str | None = None
        if session_id and session is None:
            skip_reason = "session_not_found"
        elif session is not None and session.get("archived"):
            skip_reason = "session_archived"
        elif session is not None and row.get("workspace"):
            expected = str(row.get("workspace"))
            actual = session.get("workspace")
            if not actual or _normalize_workspace(expected) != _normalize_workspace(str(actual)):
                skip_reason = "workspace_mismatch"
        if skip_reason is not None:
            self.store.update_schedule(row["id"], enabled=0)
            return {
                "schedule_id": row["id"],
                "session_id": session_id,
                "skipped": skip_reason,
            }
        if not session_id or session is None:
            session = self.store.create_session(
                title=str(row.get("title") or "定时任务"),
                workspace=row.get("workspace"),
                model=row.get("model"),
                effort=row.get("effort"),
            )
            session_id = session["id"]
            self.store.update_schedule(row["id"], session_id=session_id)
        try:
            await self._inject(session_id, str(row.get("prompt") or ""))
        except Exception as exc:  # noqa: BLE001 - 失败必须可见且不能无限重试
            failure_event: dict[str, Any] | None = None
            try:
                failure_event = self.store.append_event(session_id, "schedule.failed", {
                    "schedule_id": row["id"],
                    "title": row.get("title") or "",
                    "session_id": session_id,
                    "fired_at": now_iso_value,
                    "next_run_at": upcoming_iso,
                    "error": str(exc)[:2000],
                    "error_type": type(exc).__name__,
                    "retryable": False,
                })
            except Exception:  # noqa: BLE001 - 记录失败时仍要推进排期
                logger.exception("failed to record schedule.failed: %s", row.get("id"))
            updates: dict[str, Any] = {"next_run_at": upcoming_iso}
            if failure_event is not None:
                updates["last_event_seq"] = int(failure_event.get("seq") or 0)
            try:
                self.store.update_schedule(row["id"], **updates)
            except Exception:  # noqa: BLE001 - 保留原始投递错误
                logger.exception(
                    "failed to advance schedule after delivery failure: %s",
                    row.get("id"),
                )
            raise
        event = self.store.append_event(session_id, "schedule.fired", {
            "schedule_id": row["id"],
            "title": row.get("title") or "",
            "session_id": session_id,
            "fired_at": now_iso_value,
            "next_run_at": upcoming_iso,
        })
        self.store.update_schedule(
            row["id"],
            next_run_at=upcoming_iso,
            last_run_at=now_iso_value,
            last_event_seq=int(event.get("seq") or 0),
        )
        return {"schedule_id": row["id"], "session_id": session_id,
                "next_run_at": upcoming_iso}

    async def _inject(self, session_id: str, text: str) -> None:
        from .runtime import ActiveRunError

        try:
            await self.runtime.start_run(session_id, text=text)
        except ActiveRunError:
            self.runtime.enqueue_message(session_id, text=text)


def _normalize_workspace(value: str) -> str:
    try:
        return str(Path(value).expanduser().resolve(strict=False))
    except (OSError, RuntimeError, ValueError):
        return value


def disable_schedules_for_session(store: Any, session_id: str) -> int:
    """Pause every schedule bound to ``session_id`` (archive/delete cascade)."""

    disabled = 0
    if not isinstance(session_id, str) or not session_id:
        return 0
    for row in store.list_schedules():
        if row.get("session_id") != session_id or not row.get("enabled"):
            continue
        updated = store.update_schedule(row["id"], enabled=0)
        if updated is not None:
            disabled += 1
    return disabled
