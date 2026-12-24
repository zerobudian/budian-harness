from __future__ import annotations

import datetime as dt
from typing import Any

from ..schedules import (
    ScheduleError,
    next_occurrence,
    parse_at_time,
    parse_days,
    parse_every_hours,
    parse_interval,
    parse_minute,
)
from .base import ToolContext, ToolResult, ToolSpec


def _describe(row: dict[str, Any]) -> str:
    if row.get("kind") == "hourly":
        hours = int(row.get("interval_hours") or 1)
        minute = int(row.get("at_minute") or 0)
        cadence = f"每 {hours} 小时（:{minute:02d}）"
    elif row.get("kind") == "interval":
        seconds = int(row.get("interval_seconds") or 0)
        if seconds % 86400 == 0:
            cadence = f"每 {seconds // 86400} 天"
        elif seconds % 3600 == 0:
            cadence = f"每 {seconds // 3600} 小时"
        else:
            cadence = f"每 {max(1, seconds // 60)} 分钟"
    else:
        cadence = f"每天 {row.get('at_time')}"
        days = str(row.get("days") or "")
        if days:
            names = {"1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "日"}
            cadence += "（周" + "、".join(names.get(part, part) for part in days.split(",") if part) + "）"
    state = "启用" if row.get("enabled") else "已暂停"
    return f"{row['id']} · {row.get('title') or '未命名'} · {cadence} · {state} · 下次 {row.get('next_run_at')}"


def _owner_session(ctx: ToolContext) -> str | None:
    value = getattr(ctx, "session_id", None)
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _owned_row(
    store: Any, schedule_id: str, owner: str, action: str
) -> tuple[dict[str, Any] | None, ToolResult | None]:
    row = store.get_schedule(schedule_id)
    if row is None:
        return None, ToolResult(f"找不到定时任务 {schedule_id}。", is_error=True)
    if row.get("session_id") != owner:
        return None, ToolResult(
            f"无权{action}其他会话的定时任务 {schedule_id}；"
            "定时任务只能绑定并操作当前会话。",
            is_error=True,
        )
    return row, None


class ScheduleTaskTool:
    spec = ToolSpec(
        name="schedule_task",
        description=(
            "定时任务：到点向当前会话发 prompt（只能绑定并操作当前会话）；"
            "操作 create/update/list/pause/resume/cancel，update 改触发按现在重算；"
            "停机错过的只补最近一次。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "update", "list", "pause", "resume", "cancel"]},
                "id": {"type": "string", "description": "任务 ID（update/pause/resume/cancel 必填）"},
                "title": {"type": "string", "description": "任务名（create 必填，update 可选）"},
                "prompt": {"type": "string", "description": "到点发送内容（create 必填，update 可选）"},
                "every": {"type": "string", "description": "间隔 30m/2h/1d（自创建起算）"},
                "every_hours": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 24,
                    "description": "每 N 小时整点触发（0 点起算）；与 every/at 三选一",
                },
                "minute": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 59,
                    "description": "配合 every_hours 的分钟，默认 0",
                },
                "at": {"type": "string", "description": "每天时间 HH:MM"},
                "days": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 1, "maximum": 7},
                    "description": "星期（1=周一…7=周日），留空每天",
                },
                "session_id": {
                    "type": "string",
                    "description": "投递会话；只能省略或传当前会话 ID",
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        sensitive=True,
    )

    async def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        action = str(args.get("action") or "").strip().lower()
        store = ctx.store
        if store is None:
            return ToolResult("当前运行时不支持定时任务。", is_error=True)
        owner = _owner_session(ctx)
        if owner is None:
            return ToolResult("缺少当前会话信息，不能管理定时任务。", is_error=True)

        if action == "list":
            rows = [
                row for row in store.list_schedules()
                if row.get("session_id") == owner
            ]
            if not rows:
                return ToolResult("还没有定时任务。")
            return ToolResult("\n".join(_describe(row) for row in rows))

        if action in {"pause", "resume", "cancel"}:
            schedule_id = str(args.get("id") or "").strip()
            if not schedule_id:
                return ToolResult(f"{action} 需要 id：先 list 看任务 id。", is_error=True)
            row, error = _owned_row(store, schedule_id, owner, action)
            if error is not None:
                return error
            assert row is not None
            if action == "cancel":
                store.delete_schedule(schedule_id)
                return ToolResult(f"已删除定时任务 {schedule_id}。")
            enabled = 1 if action == "resume" else 0
            updated = store.update_schedule(schedule_id, enabled=enabled) or row
            if enabled and action == "resume":
                # 恢复时按现在重算，避免暂停期间的欠账一次性补发。
                upcoming = next_occurrence(updated, dt.datetime.now(dt.timezone.utc))
                updated = store.update_schedule(
                    schedule_id, next_run_at=upcoming.isoformat(timespec="seconds")
                ) or updated
            state = "已恢复" if enabled else "已暂停"
            return ToolResult(f"{state}：{_describe(updated)}")

        if action == "update":
            schedule_id = str(args.get("id") or "").strip()
            if not schedule_id:
                return ToolResult("update 需要 id：先 list 看任务 id。", is_error=True)
            row, error = _owned_row(store, schedule_id, owner, action)
            if error is not None:
                return error
            assert row is not None
            fields: dict[str, Any] = {}
            if args.get("title") is not None:
                title = str(args.get("title") or "").strip()
                if not title:
                    return ToolResult("任务名不能为空。", is_error=True)
                fields["title"] = title
            if args.get("prompt") is not None:
                prompt = str(args.get("prompt") or "").strip()
                if not prompt:
                    return ToolResult("prompt 不能为空。", is_error=True)
                fields["prompt"] = prompt
            now = dt.datetime.now(dt.timezone.utc)
            every = args.get("every")
            at = args.get("at")
            every_hours = args.get("every_hours")
            if sum([every is not None, at is not None, every_hours is not None]) > 1:
                return ToolResult("every、every_hours、at 只能给一个。", is_error=True)
            if every is not None or at is not None or every_hours is not None:
                try:
                    if every_hours is not None:
                        merged = {"kind": "hourly", "interval_hours": parse_every_hours(every_hours),
                                  "at_minute": parse_minute(args.get("minute")),
                                  "interval_seconds": None, "at_time": None, "days": ""}
                    elif every:
                        merged = {"kind": "interval", "interval_seconds": parse_interval(every),
                                  "at_time": None, "days": ""}
                    else:
                        parse_at_time(at)
                        days = (parse_days(args.get("days")) if args.get("days") is not None
                                else str(row.get("days") or ""))
                        merged = {"kind": "daily", "interval_seconds": None,
                                  "at_time": str(at).strip(), "days": days}
                except ScheduleError as exc:
                    return ToolResult(str(exc), is_error=True)
                fields.update(merged)
                fields["next_run_at"] = next_occurrence(merged, now).isoformat(timespec="seconds")
            elif args.get("days") is not None and str(row.get("kind")) == "daily":
                try:
                    days = parse_days(args.get("days"))
                except ScheduleError as exc:
                    return ToolResult(str(exc), is_error=True)
                merged = {"kind": "daily", "at_time": row.get("at_time"), "days": days}
                fields.update({"days": days,
                               "next_run_at": next_occurrence(merged, now).isoformat(timespec="seconds")})
            if "session_id" in args:
                raw_target = args.get("session_id")
                if not isinstance(raw_target, str) or not raw_target.strip():
                    return ToolResult(
                        "定时任务必须绑定当前会话，不能清空或改为新建会话。",
                        is_error=True,
                    )
                target = raw_target.strip()
                if target != owner:
                    return ToolResult(
                        "定时任务只能绑定当前会话，不能改投其他会话。",
                        is_error=True,
                    )
                fields["session_id"] = owner
            if not fields:
                return ToolResult("没有要改的字段：可给 title/prompt/every/at/days/session_id。", is_error=True)
            updated = store.update_schedule(schedule_id, **fields) or row
            return ToolResult("已更新：" + _describe(updated))

        if action != "create":
            return ToolResult("action 只能是 create / list / pause / resume / cancel。", is_error=True)

        title = str(args.get("title") or "").strip()
        prompt = str(args.get("prompt") or "").strip()
        if not title or not prompt:
            return ToolResult("创建定时任务需要 title 和 prompt。", is_error=True)
        every = args.get("every")
        at = args.get("at")
        every_hours = args.get("every_hours")
        modes = [every is not None, at is not None, every_hours is not None]
        if sum(modes) != 1:
            return ToolResult("every（间隔）、every_hours（每几小时整点）、at（每天时间）三选一。", is_error=True)
        try:
            if every_hours is not None:
                hours = parse_every_hours(every_hours)
                minute = parse_minute(args.get("minute"))
                kind = "hourly"
                interval_seconds = None
                row = {"kind": kind, "interval_hours": hours, "at_minute": minute}
            elif every:
                kind = "interval"
                interval_seconds = parse_interval(every)
                row = {"kind": kind, "interval_seconds": interval_seconds}
            else:
                kind = "daily"
                parse_at_time(at)
                row = {"kind": kind, "at_time": str(at).strip(), "days": parse_days(args.get("days"))}
                interval_seconds = None
        except ScheduleError as exc:
            return ToolResult(str(exc), is_error=True)
        now = dt.datetime.now(dt.timezone.utc)
        upcoming = next_occurrence(row, now)
        if "session_id" in args:
            raw_target = args.get("session_id")
            if not isinstance(raw_target, str) or not raw_target.strip():
                return ToolResult(
                    "定时任务必须绑定当前会话，不能创建无会话/新会话任务。",
                    is_error=True,
                )
            target = raw_target.strip()
            if target != owner:
                return ToolResult(
                    "定时任务只能绑定当前会话，不能投递到其他会话。",
                    is_error=True,
                )
        session_id = owner
        created = store.create_schedule(
            title=title,
            prompt=prompt,
            kind=kind,
            next_run_at=upcoming.isoformat(timespec="seconds"),
            interval_seconds=interval_seconds,
            interval_hours=row.get("interval_hours"),
            at_time=row.get("at_time"),
            at_minute=row.get("at_minute"),
            days=row.get("days") or "",
            session_id=session_id,
            workspace=str(ctx.workspace) if ctx.workspace else None,
            model=None,
            effort=None,
        )
        return ToolResult("已创建：" + _describe(created))
