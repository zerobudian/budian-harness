"""Deterministic assignment lifecycle service.

This module is a pure service layer: it does not import FastAPI, asyncio or
any runtime singleton.  Callers inject an :class:`EventStore`, optionally a
``WorkspaceService`` / ``WorktreeManager`` and the two limits that used to live
only in settings.

Persisted row conventions
-------------------------
``result`` holds a JSON report envelope written by :meth:`report`::

    {"summary": "...", "result": <optional validated value>, "diff": <optional cached diff>}

``evidence`` and ``deliverables`` are JSON arrays.  Deliverables use exactly the
item shape emitted by ``tools.present`` (``deliverables.presented`` events):
``id, path, name, title, description, size, mime``.

``review`` stores the latest review/termination record as JSON.  Accept/rework
reviews carry a ``decision`` (``accepted`` / ``needs_rework``); cancel/fail
use ``cancelled`` / ``failed`` with an optional ``note`` so the reason remains
readable without scanning the event log.

State machine
-------------
::

    queued -> running -> reported -> accepted
              |          |-------> needs_rework -> running -> reported ...
              |          |-------> failed / cancelled
              +---------> failed / cancelled

``accepted``, ``failed`` and ``cancelled`` are terminal.  Merge is a side
effect available only from ``accepted``: success sets ``merged_at`` and
``merge_result`` while keeping ``state='accepted'`` (``merged_at`` is the
merged flag; there is no separate ``merged`` state).

Audit events are appended to the parent session's event log.  Every event data
object carries ``assignment_id, parent_session_id, child_session_id, state,
round, depth`` plus an ``action`` and action-specific results.
"""

from __future__ import annotations

import json
import math
import mimetypes
import sqlite3
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .db import connect
from .ids import new_id
from .store import EventStore, utc_now
from .workspaces import WorkspaceError
from .worktrees import WorktreeManager

ASSIGNMENT_STATES = (
    "queued",
    "running",
    "reported",
    "accepted",
    "needs_rework",
    "failed",
    "cancelled",
)
TERMINAL_STATES = frozenset({"accepted", "failed", "cancelled"})

TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled", "failed"}),
    "running": frozenset({"reported", "cancelled", "failed"}),
    "reported": frozenset({"accepted", "needs_rework", "failed", "cancelled"}),
    "needs_rework": frozenset({"running", "cancelled", "failed"}),
    "accepted": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

_MISSING = object()

_JSON_TYPES = frozenset(
    {"object", "array", "string", "number", "integer", "boolean", "null"}
)
_SUPPORTED_SCHEMA_KEYWORDS = frozenset(
    {"type", "properties", "required", "additionalProperties", "items", "enum", "const"}
)
_IGNORED_SCHEMA_ANNOTATIONS = frozenset(
    {"$schema", "$id", "title", "description", "default", "examples"}
)
_DELIVERABLE_FIELDS = ("id", "path", "name", "title", "description", "size", "mime")
_WORKSPACE_MODES = frozenset({"shared", "worktree", "root"})
_MERGE_LOCK = threading.Lock()


class AssignmentError(Exception):
    """Structured assignment failure with a machine code and HTTP-like status."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = int(status_code)
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "status_code": self.status_code,
            "details": self.details,
        }

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message


# -- JSON helpers --------------------------------------------------------------
def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _parse_json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if not isinstance(value, str):
        return value
    if value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _require_json_serializable(value: Any, code: str, message: str) -> None:
    try:
        _dumps(value)
    except (TypeError, ValueError) as exc:
        raise AssignmentError(code, f"{message}：{exc}", 400) from exc


def _json_equal(first: Any, second: Any) -> bool:
    """JSON equality that keeps booleans distinct from numbers."""
    if isinstance(first, bool) or isinstance(second, bool):
        return type(first) is type(second) and first == second
    if isinstance(first, (int, float)) and isinstance(second, (int, float)):
        return first == second
    if type(first) is not type(second):
        return False
    if isinstance(first, dict):
        if first.keys() != second.keys():
            return False
        return all(_json_equal(first[key], second[key]) for key in first)
    if isinstance(first, list):
        return len(first) == len(second) and all(
            _json_equal(a, b) for a, b in zip(first, second)
        )
    return first == second


def _matches_type(value: Any, type_name: str) -> bool:
    if type_name == "null":
        return value is None
    if type_name == "boolean":
        return type(value) is bool
    if type_name == "object":
        return isinstance(value, dict)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "number":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            try:
                float(value)
            except OverflowError:
                return False
            return True
        return isinstance(value, float) and math.isfinite(value)
    if type_name == "integer":
        if type(value) is int:
            try:
                float(value)
            except OverflowError:
                return False
            return True
        return (
            isinstance(value, float)
            and math.isfinite(value)
            and value.is_integer()
        )
    return False


def _check_schema(schema: Any, path: str = "$") -> None:
    """Validate the supported JSON Schema subset at creation/report time.

    Unsupported keywords (``anyOf``, ``$ref``, ``pattern`` ...) are rejected
    explicitly rather than silently ignored, which keeps validation
    deterministic.  Pure annotations (title/description/...) are ignored.
    """
    if not isinstance(schema, dict):
        raise AssignmentError(
            "invalid_schema", f"JSON Schema 必须是对象（位置 {path}）", 400
        )
    for key in schema:
        if not isinstance(key, str):
            raise AssignmentError(
                "invalid_schema", f"JSON Schema 关键字必须是字符串（位置 {path}）", 400
            )
        if key in _SUPPORTED_SCHEMA_KEYWORDS or key in _IGNORED_SCHEMA_ANNOTATIONS:
            continue
        raise AssignmentError(
            "invalid_schema",
            f"不支持的 JSON Schema 关键字：{key}（位置 {path}）",
            400,
            details={"keyword": key, "path": path},
        )

    if "type" in schema:
        raw_type = schema["type"]
        if isinstance(raw_type, str):
            type_names = [raw_type]
        elif (
            isinstance(raw_type, list)
            and raw_type
            and all(isinstance(item, str) for item in raw_type)
        ):
            type_names = raw_type
        else:
            raise AssignmentError(
                "invalid_schema", f"type 必须是类型字符串或非空字符串列表（位置 {path}）", 400
            )
        for type_name in type_names:
            if type_name not in _JSON_TYPES:
                raise AssignmentError(
                    "invalid_schema",
                    f"不支持的 JSON Schema 类型：{type_name}（位置 {path}）",
                    400,
                )

    if "properties" in schema:
        properties = schema["properties"]
        if not isinstance(properties, dict):
            raise AssignmentError(
                "invalid_schema", f"properties 必须是对象（位置 {path}）", 400
            )
        for key, sub_schema in properties.items():
            if not isinstance(key, str):
                raise AssignmentError(
                    "invalid_schema", f"属性名必须是字符串（位置 {path}）", 400
                )
            _check_schema(sub_schema, f"{path}.properties.{key}")

    if "required" in schema:
        required = schema["required"]
        if not isinstance(required, list) or not all(
            isinstance(item, str) for item in required
        ):
            raise AssignmentError(
                "invalid_schema", f"required 必须是字符串列表（位置 {path}）", 400
            )

    if "additionalProperties" in schema:
        additional = schema["additionalProperties"]
        if isinstance(additional, bool):
            pass
        elif isinstance(additional, dict):
            _check_schema(additional, f"{path}.additionalProperties")
        else:
            raise AssignmentError(
                "invalid_schema",
                f"additionalProperties 必须是布尔值或 schema 对象（位置 {path}）",
                400,
            )

    if "items" in schema:
        items = schema["items"]
        if not isinstance(items, dict):
            raise AssignmentError(
                "invalid_schema", f"items 必须是单个 schema 对象（位置 {path}）", 400
            )
        _check_schema(items, f"{path}.items")

    if "enum" in schema:
        enum = schema["enum"]
        if not isinstance(enum, list) or not enum:
            raise AssignmentError(
                "invalid_schema", f"enum 必须是非空列表（位置 {path}）", 400
            )
        try:
            _dumps(enum)
        except (TypeError, ValueError) as exc:
            raise AssignmentError(
                "invalid_schema", f"enum 必须可 JSON 序列化（位置 {path}）：{exc}", 400
            ) from exc

    if "const" in schema:
        try:
            _dumps(schema["const"])
        except (TypeError, ValueError) as exc:
            raise AssignmentError(
                "invalid_schema", f"const 必须可 JSON 序列化（位置 {path}）：{exc}", 400
            ) from exc


def _validate_instance(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    if "const" in schema and not _json_equal(value, schema["const"]):
        errors.append(f"{path}: 必须等于 const 指定的值")

    if "enum" in schema and not any(
        _json_equal(value, item) for item in schema["enum"]
    ):
        errors.append(f"{path}: 必须是 enum 中的值")

    type_names: list[str] | None = None
    if "type" in schema:
        raw_type = schema["type"]
        type_names = [raw_type] if isinstance(raw_type, str) else list(raw_type)
        if not any(_matches_type(value, name) for name in type_names):
            errors.append(f"{path}: 类型应为 {'/'.join(type_names)}")
            return

    if isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if key not in value:
                    errors.append(f"{path}: 缺少必填属性 {key}")
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            properties = {}
        for key, sub_schema in properties.items():
            if key in value:
                _validate_instance(value[key], sub_schema, f"{path}.{key}", errors)
        additional = schema.get("additionalProperties", True)
        for key in value:
            if key in properties:
                continue
            if additional is False:
                errors.append(f"{path}: 不允许额外属性 {key}")
            elif isinstance(additional, dict):
                _validate_instance(value[key], additional, f"{path}.{key}", errors)

    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            _validate_instance(item, schema["items"], f"{path}[{index}]", errors)


def _validate_result(result: Any, schema: Any) -> None:
    if not isinstance(schema, dict):
        # done_when that is not an object (criteria list/string) imposes no
        # machine-readable result schema.
        return
    _check_schema(schema)
    errors: list[str] = []
    _validate_instance(result, schema, "$", errors)
    if errors:
        raise AssignmentError(
            "result_validation_failed",
            "result 不符合 done_when schema：" + "；".join(errors[:5]),
            400,
            details={"errors": errors[:50]},
        )


# -- row helpers ---------------------------------------------------------------
def _row_to_assignment(row: Any) -> dict[str, Any]:
    item = dict(row)
    item["done_when"] = _parse_json(row["done_when"], [])
    item["result"] = _parse_json(row["result"], None)
    item["evidence"] = _parse_json(row["evidence"], [])
    item["deliverables"] = _parse_json(row["deliverables"], [])
    item["review"] = _parse_json(row["review"], None)
    item["merge_result"] = _parse_json(row["merge_result"], None)
    return item


def _report_parts(assignment: dict[str, Any]) -> dict[str, Any]:
    """Extract summary/result from a stored report envelope for events."""
    report = assignment.get("result")
    if isinstance(report, dict):
        return {
            "summary": report.get("summary"),
            "result": report.get("result"),
            "evidence": assignment.get("evidence") or [],
            "deliverables": assignment.get("deliverables") or [],
        }
    return {
        "summary": None,
        "result": None,
        "evidence": assignment.get("evidence") or [],
        "deliverables": assignment.get("deliverables") or [],
    }


def _make_review(
    decision: str,
    review: Any = None,
    note: str | None = None,
) -> dict[str, Any]:
    if review is not None and not isinstance(review, (dict, str)):
        raise AssignmentError("invalid_review", "review 必须是对象或字符串", 400)
    if note is not None and not isinstance(note, str):
        raise AssignmentError("invalid_review", "note 必须是字符串", 400)
    if review is None:
        data: dict[str, Any] = {"decision": decision}
        if note:
            data["note"] = note
    elif isinstance(review, str):
        data = {"decision": decision, "note": review}
        if note:
            data["feedback"] = note
    else:
        data = dict(review)
        data["decision"] = decision
        if note and "note" not in data:
            data["note"] = note
    _require_json_serializable(data, "invalid_review", "review 必须可 JSON 序列化")
    return data


def _coerce_limit(value: Any) -> int:
    """Normalize a numeric limit to int, rejecting bool/NaN/inf/fractions."""
    if isinstance(value, bool):
        raise ValueError("assignment limits must be integers")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError("assignment limits must be integers")
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("assignment limits must be integers") from exc
    # Fraction/Decimal (and other numeric types) can implement __int__ by
    # truncating; only the explicitly supported int/float/int-string forms
    # are accepted.
    raise ValueError("assignment limits must be integers")


class AssignmentService:
    """Create, transition, review and merge delegated assignments."""

    def __init__(
        self,
        store: EventStore,
        workspace_service: Any = None,
        worktree_manager: WorktreeManager | None = None,
        *,
        data_dir: Any = None,
        max_rework_rounds: int = 3,
        max_assignment_depth: int = 3,
    ) -> None:
        max_rework_rounds = _coerce_limit(max_rework_rounds)
        max_assignment_depth = _coerce_limit(max_assignment_depth)
        if max_rework_rounds < 0:
            raise ValueError("max_rework_rounds must be >= 0")
        if max_assignment_depth < 1:
            raise ValueError("max_assignment_depth must be >= 1")
        self.store = store
        self.workspace_service = workspace_service
        self.worktree_manager = (
            worktree_manager
            if worktree_manager is not None
            else WorktreeManager(store, workspace_service)
        )
        self.data_dir = data_dir
        self.max_rework_rounds = max_rework_rounds
        self.max_assignment_depth = max_assignment_depth

    # -- low-level DB / event helpers -------------------------------------
    def _open(self):
        return connect(self.store.db_path)

    def _invalid_transition(self, assignment: dict[str, Any], target: str) -> AssignmentError:
        state = assignment["state"]
        return AssignmentError(
            "invalid_state",
            f"assignment 状态 {state} 不能迁移到 {target}",
            409,
            details={
                "assignment_id": assignment["id"],
                "state": state,
                "target": target,
            },
        )

    def _event_data(
        self,
        assignment: dict[str, Any],
        *,
        action: str,
        previous_state: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "assignment_id": assignment["id"],
            "parent_session_id": assignment["parent_session_id"],
            "child_session_id": assignment["child_session_id"],
            "project_id": assignment.get("project_id"),
            "project_root_id": assignment.get("project_root_id"),
            "state": assignment["state"],
            "round": assignment["round"],
            "depth": assignment["depth"],
            "action": action,
        }
        if previous_state is not None:
            data["previous_state"] = previous_state
        data.update(extra)
        return data

    def _emit(
        self,
        assignment: dict[str, Any],
        event_type: str,
        *,
        action: str,
        previous_state: str | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        data = self._event_data(
            assignment,
            action=action,
            previous_state=previous_state,
            **extra,
        )
        return self.store.append_event(
            assignment["parent_session_id"], event_type, data
        )

    def _transition(
        self,
        assignment: dict[str, Any],
        target: str,
        *,
        event_type: str,
        action: str,
        fields: dict[str, Any] | None = None,
        event_extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        current = assignment["state"]
        if target not in TRANSITIONS.get(current, frozenset()):
            raise self._invalid_transition(assignment, target)

        updates = dict(fields or {})
        updates.update({"state": target, "updated_at": utc_now()})
        columns = ", ".join(f"{key}=?" for key in updates)
        extra = dict(event_extra or {})
        extra.setdefault("previous_state", current)
        extra.pop("previous_state", None)
        event: dict[str, Any] | None = None
        with self.store.write_transaction() as conn:
            cursor = conn.execute(
                f"UPDATE assignments SET {columns} WHERE id=? AND state=?",
                (*updates.values(), assignment["id"], current),
            )
            if cursor.rowcount != 1:
                raise AssignmentError(
                    "invalid_state",
                    "assignment 状态已变化，请重新读取",
                    409,
                    details={
                        "assignment_id": assignment["id"],
                        "state": current,
                        "target": target,
                    },
                )
            row = conn.execute(
                "SELECT * FROM assignments WHERE id=?", (assignment["id"],)
            ).fetchone()
            if row is None:
                raise AssignmentError(
                    "assignment_not_found",
                    f"assignment 不存在：{assignment['id']}",
                    404,
                )
            updated = _row_to_assignment(row)
            event = self.store.insert_event(
                conn,
                updated["parent_session_id"],
                event_type,
                self._event_data(
                    updated,
                    action=action,
                    previous_state=current,
                    **extra,
                ),
            )
        self.store.notify_event(event)
        return updated

    # -- depth -------------------------------------------------------------
    def _parent_depth(self, parent_session_id: str) -> int:
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT depth FROM assignments WHERE child_session_id=? "
                "ORDER BY created_at DESC LIMIT 1",
                (parent_session_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is not None:
            return int(row["depth"])

        # Parent session was not created through an assignment; fall back to
        # the session parent chain so agent nesting still counts.
        depth = 0
        current: str | None = parent_session_id
        seen: set[str] = set()
        while current and current not in seen:
            seen.add(current)
            session = self.store.get_session(current)
            if session is None:
                break
            parent = session.get("parent_session_id")
            if not parent:
                break
            depth += 1
            current = parent
        return depth

    def _depth_for_child(self, parent_session_id: str) -> int:
        depth = self._parent_depth(parent_session_id) + 1
        if depth > self.max_assignment_depth:
            raise AssignmentError(
                "max_assignment_depth_exceeded",
                f"assignment 嵌套深度 {depth} 超过上限 {self.max_assignment_depth}",
                409,
                details={
                    "depth": depth,
                    "max_assignment_depth": self.max_assignment_depth,
                },
            )
        return depth

    # -- create / get / list ----------------------------------------------
    def create(
        self,
        parent_session_id: str,
        child_session_id: str,
        objective: str,
        *,
        done_when: Any = None,
        project_id: str | None = None,
        project_root_id: str | None = None,
        workspace_mode: str | None = None,
        worktree_id: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(parent_session_id, str) or not parent_session_id.strip():
            raise AssignmentError("invalid_session", "parent_session_id 不能为空", 400)
        if not isinstance(child_session_id, str) or not child_session_id.strip():
            raise AssignmentError("invalid_session", "child_session_id 不能为空", 400)
        if parent_session_id == child_session_id:
            raise AssignmentError("invalid_session", "父子会话不能是同一个会话", 400)
        if not isinstance(objective, str) or not objective.strip():
            raise AssignmentError("invalid_objective", "objective 不能为空", 400)

        parent = self.store.get_session(parent_session_id)
        if parent is None:
            raise AssignmentError(
                "session_not_found", f"父会话不存在：{parent_session_id}", 404
            )
        child = self.store.get_session(child_session_id)
        if child is None:
            raise AssignmentError(
                "session_not_found", f"子会话不存在：{child_session_id}", 404
            )

        if done_when is None:
            done_when_value: Any = []
        elif isinstance(done_when, dict):
            _check_schema(done_when)
            done_when_value = done_when
        elif isinstance(done_when, (str, list)):
            _require_json_serializable(
                done_when, "invalid_done_when", "done_when 必须可 JSON 序列化"
            )
            done_when_value = done_when
        else:
            raise AssignmentError(
                "invalid_done_when",
                "done_when 必须是 JSON Schema 对象、字符串或列表",
                400,
            )

        resolved_project = project_id or child.get("project_id") or parent.get("project_id")
        resolved_root = (
            project_root_id
            or child.get("project_workspace_id")
            or parent.get("project_workspace_id")
        )
        if resolved_project is not None and not isinstance(resolved_project, str):
            raise AssignmentError("invalid_project", "project_id 必须是字符串", 400)
        if resolved_root is not None and not isinstance(resolved_root, str):
            raise AssignmentError("invalid_project", "project_root_id 必须是字符串", 400)

        if worktree_id is not None:
            if not isinstance(worktree_id, str) or not worktree_id.strip():
                raise AssignmentError("invalid_worktree", "worktree_id 不能为空", 400)
            try:
                self.worktree_manager.get(worktree_id)
            except WorkspaceError as exc:
                raise AssignmentError(
                    exc.code, exc.message, exc.status_code
                ) from exc

        if workspace_mode is None:
            workspace_mode = "worktree" if worktree_id else "shared"
        if not isinstance(workspace_mode, str) or not workspace_mode.strip():
            raise AssignmentError("invalid_workspace_mode", "workspace_mode 不能为空", 400)
        if workspace_mode not in _WORKSPACE_MODES:
            raise AssignmentError(
                "invalid_workspace_mode",
                "workspace_mode 必须是 shared、worktree 或 root",
                400,
                details={"workspace_mode": workspace_mode},
            )
        if worktree_id is not None and workspace_mode != "worktree":
            raise AssignmentError(
                "invalid_workspace_mode",
                "worktree_id 只能与 workspace_mode=worktree 一起使用",
                400,
                details={
                    "workspace_mode": workspace_mode,
                    "worktree_id": worktree_id,
                },
            )

        depth = self._depth_for_child(parent_session_id)

        conn = self._open()
        try:
            existing = conn.execute(
                "SELECT id FROM assignments WHERE child_session_id=?",
                (child_session_id,),
            ).fetchone()
        finally:
            conn.close()
        if existing is not None:
            raise AssignmentError(
                "assignment_exists",
                f"子会话已有 assignment：{child_session_id}",
                409,
                details={"assignment_id": existing["id"]},
            )

        assignment_id = new_id("asg")
        now = utc_now()
        conn = self._open()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO assignments("
                    "id, parent_session_id, child_session_id, project_id, project_root_id, "
                    "objective, done_when, workspace_mode, worktree_id, state, "
                    "result, evidence, deliverables, depth, round, review, "
                    "created_at, updated_at, merged_at, merge_result"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        assignment_id,
                        parent_session_id,
                        child_session_id,
                        resolved_project,
                        resolved_root,
                        objective.strip(),
                        _dumps(done_when_value),
                        workspace_mode,
                        worktree_id,
                        "queued",
                        None,
                        "[]",
                        "[]",
                        depth,
                        0,
                        None,
                        now,
                        now,
                        None,
                        None,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise AssignmentError(
                "assignment_exists",
                f"子会话已有 assignment：{child_session_id}",
                409,
            ) from exc
        finally:
            conn.close()

        assignment = self.get(assignment_id)
        report = _report_parts(assignment)
        self._emit(
            assignment,
            "assignment.created",
            action="create",
            objective=assignment["objective"],
            done_when=assignment["done_when"],
            workspace_mode=assignment["workspace_mode"],
            worktree_id=assignment["worktree_id"],
            summary=report["summary"],
            result=report["result"],
        )
        return assignment

    def get(self, assignment_id: str) -> dict[str, Any]:
        if not isinstance(assignment_id, str) or not assignment_id.strip():
            raise AssignmentError("assignment_not_found", "assignment 不存在", 404)
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT * FROM assignments WHERE id=?", (assignment_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise AssignmentError(
                "assignment_not_found", f"assignment 不存在：{assignment_id}", 404
            )
        return _row_to_assignment(row)

    def get_by_child(self, child_session_id: str) -> dict[str, Any]:
        if not isinstance(child_session_id, str) or not child_session_id.strip():
            raise AssignmentError("assignment_not_found", "assignment 不存在", 404)
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT * FROM assignments WHERE child_session_id=?",
                (child_session_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise AssignmentError(
                "assignment_not_found",
                f"子会话没有 assignment：{child_session_id}",
                404,
            )
        return _row_to_assignment(row)

    @staticmethod
    def _validate_state(state: Any) -> str | None:
        if state is None:
            return None
        if not isinstance(state, str) or state not in ASSIGNMENT_STATES:
            raise AssignmentError(
                "invalid_state", f"无效的 assignment 状态：{state}", 400
            )
        return state

    def list_assignments(
        self,
        *,
        parent_session_id: str | None = None,
        child_session_id: str | None = None,
        project_id: str | None = None,
        state: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("parent_session_id", parent_session_id),
            ("child_session_id", child_session_id),
            ("project_id", project_id),
        ):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                raise AssignmentError("invalid_filter", f"{column} 必须是非空字符串", 400)
            clauses.append(f"{column}=?")
            params.append(value)
        valid_state = self._validate_state(state)
        if valid_state is not None:
            clauses.append("state=?")
            params.append(valid_state)

        sql = "SELECT * FROM assignments"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        # rowid preserves insertion order even when two assignments are created
        # within the same millisecond (new_id is time-sortable but random per ms).
        sql += " ORDER BY created_at ASC, rowid ASC"
        conn = self._open()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        return [_row_to_assignment(row) for row in rows]

    def list_for_parent(
        self, parent_session_id: str, *, state: str | None = None
    ) -> list[dict[str, Any]]:
        return self.list_assignments(parent_session_id=parent_session_id, state=state)

    def list_for_child(
        self, child_session_id: str, *, state: str | None = None
    ) -> list[dict[str, Any]]:
        return self.list_assignments(child_session_id=child_session_id, state=state)

    def list_for_project(
        self, project_id: str, *, state: str | None = None
    ) -> list[dict[str, Any]]:
        return self.list_assignments(project_id=project_id, state=state)

    def list_by_state(self, state: str) -> list[dict[str, Any]]:
        return self.list_assignments(state=state)

    # -- deliverables ------------------------------------------------------
    def deliverable_from_file(
        self,
        session_id: str,
        path: str,
        *,
        title: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Build a present-compatible deliverable item from a workspace file."""
        if not isinstance(path, str) or not path.strip():
            raise AssignmentError("invalid_deliverable", "交付物路径不能为空", 400)
        session = self.store.get_session(session_id)
        if session is None:
            raise AssignmentError(
                "session_not_found", f"会话不存在：{session_id}", 404
            )
        workspace_value = session.get("workspace")
        if not isinstance(workspace_value, str) or not workspace_value.strip():
            raise AssignmentError(
                "workspace_missing", f"会话没有可用工作区：{session_id}", 400
            )
        workspace_path = Path(workspace_value)
        data_dir = Path(self.data_dir) if self.data_dir else None
        # Reuse the exact workspace/data-dir safety checks from present_files.
        from .tools.present import _resolve_in_workspace

        context = SimpleNamespace(workspace=workspace_path, data_dir=data_dir)
        target, error = _resolve_in_workspace(context, path.strip())
        if target is None:
            raise AssignmentError("invalid_deliverable", error, 400)

        workspace_resolved = workspace_path.resolve()
        relative = target.relative_to(workspace_resolved).as_posix()
        name = target.name
        clean_title = (
            title.strip() if isinstance(title, str) and title.strip() else name
        )
        clean_description = description.strip() if isinstance(description, str) else ""
        return {
            "id": new_id("dlv"),
            "path": relative,
            "name": name,
            "title": clean_title,
            "description": clean_description,
            "size": target.stat().st_size,
            "mime": mimetypes.guess_type(name)[0] or "application/octet-stream",
        }

    def deliverables_from_files(
        self, session_id: str, entries: Any
    ) -> list[dict[str, Any]]:
        if not isinstance(entries, list):
            raise AssignmentError("invalid_deliverables", "deliverables 必须是列表", 400)
        items: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        for entry in entries:
            if isinstance(entry, str):
                item = self.deliverable_from_file(session_id, entry)
            elif isinstance(entry, dict):
                raw_path = entry.get("path")
                if not isinstance(raw_path, str) or not raw_path.strip():
                    raise AssignmentError(
                        "invalid_deliverable", "交付物缺少 path", 400
                    )
                item = self.deliverable_from_file(
                    session_id,
                    raw_path,
                    title=entry.get("title") if isinstance(entry.get("title"), str) else None,
                    description=(
                        entry.get("description")
                        if isinstance(entry.get("description"), str)
                        else None
                    ),
                )
            else:
                raise AssignmentError(
                    "invalid_deliverable", "交付物必须是文件路径或对象", 400
                )
            if item["path"] in seen_paths:
                continue
            seen_paths.add(item["path"])
            items.append(item)
        return items

    def deliverables_from_events(
        self, session_id: str, *, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Collect present-compatible items from deliverables.presented events."""
        if limit is None:
            conn = self._open()
            try:
                rows = conn.execute(
                    "SELECT id, session_id, seq, type, data, created_at FROM events "
                    "WHERE session_id=? AND type=? ORDER BY seq ASC",
                    (session_id, "deliverables.presented"),
                ).fetchall()
            finally:
                conn.close()
            events: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                try:
                    item["data"] = json.loads(item["data"])
                except (TypeError, ValueError):
                    item["data"] = {}
                events.append(item)
        else:
            events = list(
                reversed(
                    self.store.events_of_type(
                        session_id,
                        "deliverables.presented",
                        limit=max(1, min(int(limit), 2000)),
                    )
                )
            )
        by_path: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        for event in events:  # chronological order
            data = event.get("data")
            if not isinstance(data, dict):
                continue
            items = data.get("items")
            if not isinstance(items, list):
                continue
            for raw in items:
                if not isinstance(raw, dict):
                    continue
                path = raw.get("path")
                if not isinstance(path, str) or not path:
                    continue
                item = dict(raw)
                name = item.get("name")
                if not isinstance(name, str) or not name:
                    name = Path(path).name
                    item["name"] = name
                if not isinstance(item.get("title"), str) or not item["title"]:
                    item["title"] = name
                if not isinstance(item.get("description"), str):
                    item["description"] = ""
                if "id" not in item or not isinstance(item.get("id"), str):
                    item["id"] = new_id("dlv")
                if path not in by_path:
                    order.append(path)
                by_path[path] = item
        return [by_path[path] for path in order]

    def _normalize_deliverables(
        self, child_session_id: str, deliverables: Any
    ) -> list[dict[str, Any]]:
        if deliverables is None:
            return self.deliverables_from_events(child_session_id)
        if not isinstance(deliverables, list):
            raise AssignmentError("invalid_deliverables", "deliverables 必须是列表", 400)
        items: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        for entry in deliverables:
            if isinstance(entry, str):
                item = self.deliverable_from_file(child_session_id, entry)
            elif isinstance(entry, dict):
                path = entry.get("path")
                if not isinstance(path, str) or not path.strip():
                    raise AssignmentError(
                        "invalid_deliverable", "交付物缺少 path", 400
                    )
                if (
                    "title" in entry
                    and entry["title"] is not None
                    and not isinstance(entry["title"], str)
                ):
                    raise AssignmentError(
                        "invalid_deliverable", "交付物 title 必须是字符串", 400
                    )
                if (
                    "description" in entry
                    and entry["description"] is not None
                    and not isinstance(entry["description"], str)
                ):
                    raise AssignmentError(
                        "invalid_deliverable", "交付物 description 必须是字符串", 400
                    )
                existing = all(field in entry for field in _DELIVERABLE_FIELDS)
                if existing:
                    if not isinstance(entry.get("id"), str) or not entry["id"]:
                        raise AssignmentError(
                            "invalid_deliverable", "交付物 id 必须是非空字符串", 400
                        )
                    if not isinstance(entry.get("name"), str) or not entry["name"]:
                        raise AssignmentError(
                            "invalid_deliverable", "交付物 name 必须是非空字符串", 400
                        )
                    if not isinstance(entry.get("size"), int) or isinstance(
                        entry.get("size"), bool
                    ):
                        raise AssignmentError(
                            "invalid_deliverable", "交付物 size 必须是整数", 400
                        )
                    if not isinstance(entry.get("mime"), str):
                        raise AssignmentError(
                            "invalid_deliverable", "交付物 mime 必须是字符串", 400
                        )
                    if (
                        not isinstance(entry.get("title"), str)
                        or not entry["title"].strip()
                    ):
                        raise AssignmentError(
                            "invalid_deliverable", "交付物 title 必须是非空字符串", 400
                        )
                    if not isinstance(entry.get("description"), str):
                        raise AssignmentError(
                            "invalid_deliverable", "交付物 description 必须是字符串", 400
                        )
                    canonical = self.deliverable_from_file(
                        child_session_id,
                        path,
                        title=entry.get("title"),
                        description=entry.get("description"),
                    )
                    if entry["name"] != canonical["name"]:
                        raise AssignmentError(
                            "invalid_deliverable",
                            "交付物 name 与工作区文件不一致",
                            400,
                        )
                    if entry["size"] != canonical["size"] or entry["size"] < 0:
                        raise AssignmentError(
                            "invalid_deliverable",
                            "交付物 size 与工作区文件不一致",
                            400,
                        )
                    if not entry["mime"] or entry["mime"] != canonical["mime"]:
                        raise AssignmentError(
                            "invalid_deliverable",
                            "交付物 mime 与工作区文件不一致",
                            400,
                        )
                    item = dict(entry)
                    item["path"] = canonical["path"]
                    _require_json_serializable(
                        item, "invalid_deliverable", "交付物必须可 JSON 序列化"
                    )
                else:
                    item = self.deliverable_from_file(
                        child_session_id,
                        path,
                        title=entry.get("title")
                        if isinstance(entry.get("title"), str)
                        else None,
                        description=entry.get("description")
                        if isinstance(entry.get("description"), str)
                        else None,
                    )
            else:
                raise AssignmentError(
                    "invalid_deliverable", "交付物必须是文件路径或对象", 400
                )
            if item["path"] in seen_paths:
                continue
            seen_paths.add(item["path"])
            items.append(item)
        return items

    # -- lifecycle ---------------------------------------------------------
    def start(self, assignment_id: str) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        return self._transition(
            assignment,
            "running",
            event_type="assignment.updated",
            action="start",
        )

    def report(
        self,
        assignment_id: str,
        *,
        summary: str | None = None,
        result: Any = _MISSING,
        evidence: Any = None,
        deliverables: Any = None,
        include_diff: bool = True,
    ) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        if assignment["state"] != "running":
            raise self._invalid_transition(assignment, "reported")
        if not isinstance(summary, str) or not summary.strip():
            raise AssignmentError("invalid_report", "summary 必填且不能为空", 400)

        has_result = result is not _MISSING
        validated_result: Any = None
        if has_result:
            _require_json_serializable(
                result, "invalid_result", "result 必须可 JSON 序列化"
            )
            _validate_result(result, assignment["done_when"])
            validated_result = result

        if evidence is None:
            evidence_value: list[Any] = []
        else:
            if not isinstance(evidence, list):
                raise AssignmentError("invalid_evidence", "evidence 必须是列表", 400)
            _require_json_serializable(
                evidence, "invalid_evidence", "evidence 必须可 JSON 序列化"
            )
            evidence_value = list(evidence)

        deliverables_value = self._normalize_deliverables(
            assignment["child_session_id"], deliverables
        )

        diff: dict[str, Any] | None = None
        if include_diff and assignment.get("worktree_id"):
            try:
                diff = self.worktree_manager.diff(assignment["worktree_id"])
            except WorkspaceError as exc:
                raise AssignmentError(
                    exc.code,
                    f"生成 diff 失败：{exc.message}",
                    exc.status_code,
                    details={
                        "operation": "diff",
                        "assignment_id": assignment_id,
                        "worktree_id": assignment["worktree_id"],
                    },
                ) from exc

        envelope: dict[str, Any] = {
            "summary": summary.strip(),
            "result": validated_result if has_result else None,
            "diff": diff,
        }
        fields = {
            "result": _dumps(envelope),
            "evidence": _dumps(evidence_value),
            "deliverables": _dumps(deliverables_value),
            "review": None,
        }
        event_extra = {
            "summary": envelope["summary"],
            "result": envelope["result"],
            "has_result": has_result,
            "evidence": evidence_value,
            "deliverables": deliverables_value,
            "diff": diff,
        }
        return self._transition(
            assignment,
            "reported",
            event_type="assignment.reported",
            action="report",
            fields=fields,
            event_extra=event_extra,
        )

    def accept(
        self, assignment_id: str, *, review: Any = None
    ) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        if assignment["state"] != "reported":
            raise self._invalid_transition(assignment, "accepted")
        review_data = _make_review("accepted", review)
        report = _report_parts(assignment)
        return self._transition(
            assignment,
            "accepted",
            event_type="assignment.reviewed",
            action="accept",
            fields={"review": _dumps(review_data)},
            event_extra={
                "decision": "accepted",
                "review": review_data,
                "summary": report["summary"],
                "result": report["result"],
            },
        )

    def request_rework(
        self,
        assignment_id: str,
        *,
        feedback: str | None = None,
        review: Any = None,
    ) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        if assignment["state"] != "reported":
            raise self._invalid_transition(assignment, "needs_rework")
        if feedback is not None and not isinstance(feedback, str):
            raise AssignmentError("invalid_review", "feedback 必须是字符串", 400)
        current_round = int(assignment["round"] or 0)
        if current_round + 1 > self.max_rework_rounds:
            raise AssignmentError(
                "max_rework_rounds_exceeded",
                f"已达到最大返工次数 {self.max_rework_rounds}，不能继续打回",
                409,
                details={
                    "assignment_id": assignment_id,
                    "round": current_round,
                    "max_rework_rounds": self.max_rework_rounds,
                },
            )
        new_round = current_round + 1
        review_data = _make_review("needs_rework", review, feedback)
        report = _report_parts(assignment)
        return self._transition(
            assignment,
            "needs_rework",
            event_type="assignment.reviewed",
            action="rework",
            fields={
                "round": new_round,
                "review": _dumps(review_data),
            },
            event_extra={
                "decision": "needs_rework",
                "review": review_data,
                "feedback": feedback,
                "round": new_round,
                "summary": report["summary"],
                "result": report["result"],
            },
        )

    def rework(
        self, assignment_id: str, *, feedback: str | None = None, review: Any = None
    ) -> dict[str, Any]:
        """Alias for :meth:`request_rework`."""
        return self.request_rework(assignment_id, feedback=feedback, review=review)

    def cancel(
        self, assignment_id: str, *, reason: str | None = None
    ) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        if assignment["state"] in TERMINAL_STATES or "cancelled" not in TRANSITIONS.get(
            assignment["state"], frozenset()
        ):
            raise self._invalid_transition(assignment, "cancelled")
        if reason is not None and not isinstance(reason, str):
            raise AssignmentError("invalid_reason", "reason 必须是字符串", 400)
        review_data = _make_review("cancelled", None, reason)
        return self._transition(
            assignment,
            "cancelled",
            event_type="assignment.updated",
            action="cancel",
            fields={"review": _dumps(review_data)},
            event_extra={"reason": reason, "review": review_data},
        )

    def fail(
        self,
        assignment_id: str,
        *,
        error: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        if assignment["state"] in TERMINAL_STATES or "failed" not in TRANSITIONS.get(
            assignment["state"], frozenset()
        ):
            raise self._invalid_transition(assignment, "failed")
        if error is not None and not isinstance(error, str):
            raise AssignmentError("invalid_error", "error 必须是字符串", 400)
        if reason is not None and not isinstance(reason, str):
            raise AssignmentError("invalid_reason", "reason 必须是字符串", 400)
        note = error if error is not None else reason
        review_data = _make_review("failed", None, note)
        return self._transition(
            assignment,
            "failed",
            event_type="assignment.updated",
            action="fail",
            fields={"review": _dumps(review_data)},
            event_extra={"error": error, "reason": reason, "review": review_data},
        )

    # -- merge -------------------------------------------------------------
    def merge(self, assignment_id: str) -> dict[str, Any]:
        with _MERGE_LOCK:
            return self._merge_locked(assignment_id)

    def _merge_locked(self, assignment_id: str) -> dict[str, Any]:
        assignment = self.get(assignment_id)
        if assignment["state"] != "accepted":
            raise AssignmentError(
                "invalid_state",
                f"只有 accepted 状态的 assignment 才能合并，当前为 {assignment['state']}",
                409,
                details={
                    "assignment_id": assignment_id,
                    "state": assignment["state"],
                    "target": "merged",
                },
            )
        if assignment.get("merged_at"):
            return assignment
        worktree_id = assignment.get("worktree_id")
        if not worktree_id:
            raise AssignmentError(
                "no_worktree",
                "assignment 没有关联 worktree，无法合并",
                409,
                details={"assignment_id": assignment_id},
            )

        parent_id = assignment["parent_session_id"]
        if self.store.active_run(parent_id) is not None:
            error = AssignmentError(
                "parent_busy",
                "父会话正在运行，不能合并",
                409,
                details={
                    "assignment_id": assignment_id,
                    "parent_session_id": parent_id,
                    "worktree_id": worktree_id,
                },
            )
            self._emit_merge_failed(assignment, error.to_dict())
            raise error

        try:
            merge_result = self.worktree_manager.merge(
                worktree_id, parent_session_id=parent_id
            )
        except WorkspaceError as exc:
            error = AssignmentError(
                exc.code,
                exc.message,
                exc.status_code,
                details={
                    "operation": "merge",
                    "assignment_id": assignment_id,
                    "worktree_id": worktree_id,
                    "parent_session_id": parent_id,
                },
            )
            self._emit_merge_failed(assignment, error.to_dict())
            raise error from exc

        now = utc_now()
        conn = self._open()
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE assignments SET merged_at=?, merge_result=?, "
                    "state='accepted', updated_at=? "
                    "WHERE id=? AND state='accepted' AND merged_at IS NULL",
                    (now, _dumps(merge_result), now, assignment_id),
                )
                if cursor.rowcount != 1:
                    raise AssignmentError(
                        "merge_conflict",
                        "assignment 已合并或状态已变化，未重复应用合并",
                        409,
                        details={
                            "assignment_id": assignment_id,
                            "state": assignment["state"],
                            "target": "merged",
                        },
                    )
        finally:
            conn.close()

        updated = self.get(assignment_id)
        self._emit(
            updated,
            "assignment.merged",
            action="merge",
            previous_state="accepted",
            merge_result=merge_result,
        )
        return updated

    def _emit_merge_failed(
        self, assignment: dict[str, Any], error: dict[str, Any]
    ) -> None:
        self._emit(
            assignment,
            "assignment.merge_failed",
            action="merge_failed",
            previous_state=assignment["state"],
            error=error,
        )
