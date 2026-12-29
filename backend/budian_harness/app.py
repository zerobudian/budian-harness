from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import mimetypes
import os
import re
import secrets as secure_random
import sys
import tempfile
from collections import OrderedDict
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from . import __version__ as VERSION

from fastapi import (
    Body,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .compression import TextGZipMiddleware
from .config import Settings
from . import checkpoints as ckpt
from .lan_share import (
    DEVICE_TRUST_MAX_AGE,
    LAN_DEVICE_COOKIE,
    LAN_SESSION_COOKIE,
    LanShareError,
    LanShareManager,
    is_loopback_host,
    render_lan_message_page,
    render_pair_page,
)
from .prewarm import CachePrewarmer
from .path_policy import (
    is_in_data_read_dir,
    is_under_data_dir,
    read_access_reason,
)
from .queue import QueueError
from .runtime import ActiveRunError, Runtime
from .system_files import (
    SystemFileActionError,
    open_with_default_app,
    reveal_in_file_manager,
)
from .workspaces import WorkspaceError
from .assignments import AssignmentError
from .media import (
    DEFAULT_MAX_IMAGE_BYTES,
    MediaError,
    normalize_image,
    validate_upload_images,
    validate_upload_path,
)
from .settings_store import (
    default_secret_store,
    ModelConfig,
    ProviderConfig,
    SecretStore,
    SettingsError,
    SettingsStore,
    default_settings,
)
from .directives import (
    EVENT_TYPE as DIRECTIVES_EVENT,
    DirectivesError,
    append_rules_to_agents_md,
    from_event as directives_from_event,
    merge_update as merge_directives,
)
from .experience import (
    EVENT_TYPE as EXPERIENCE_EVENT,
    ExperienceError,
    from_event as experience_from_event,
    replace as replace_experience,
)
from .model_capabilities import effort_capabilities
from .questions import QuestionError
from .schedules import disable_schedules_for_session
from .session_stats import StatsAccumulator, collect_session_stats
from .skills import SkillError, SkillManager
from .store import EventStore, utc_now
from .updates import UpdateError, UpdateManager
from .tools.state import (
    GoalStateError,
    goal_deleted,
    goal_edited,
    goal_paused,
    goal_resumed,
    goal_user_started,
    latest_goal,
)

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .providers import Provider

logger = logging.getLogger(__name__)


def _ensure_private_dir(path: Path) -> None:
    """Create a data directory and tighten existing permissions to 0700."""

    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def _write_private_file(path: Path, data: bytes) -> None:
    """Write a data file with mode 0600, even under a permissive umask."""

    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_TRUNC
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def should_forward_live_event(event: dict[str, Any], cursor: int) -> bool:
    """回放结束后的实时事件是否还应该发给客户端。

    persisted 事件按 ``seq`` 去重；transient 事件没有 seq，靠 EventBus 打上的
    ``anchor_seq``（发布时已落库的最大序号）判断。回放期间排队的旧 transient
    可能早于回放里已经送达的终态事件，不能再补发——否则前端的
    ``assistant.delta`` / ``run.status`` 会在 ``run.completed`` 之后重新点亮
    busy/streaming。缺少锚点的旧格式事件保持原样转发。
    """
    seq = event.get("seq")
    if isinstance(seq, int):
        return seq > cursor
    anchor = event.get("anchor_seq")
    if isinstance(anchor, int) and anchor < cursor:
        return False
    return True


# 「节约模式」的上下文上限。只压低、不抬高：原上限低于 384K 的模型保持原值。
ECONOMY_CONTEXT_LIMIT = 384_000


def effective_context(context: Any, economy_context: Any) -> Any:
    """Return the context window actually used for a model.

    ``economy_context`` is only meaningful for integer context windows; a model
    whose published limit is below the cap keeps its original value.
    """

    if not isinstance(context, int) or isinstance(context, bool):
        return context
    if economy_context is not True:
        return context
    return min(context, ECONOMY_CONTEXT_LIMIT)


def __getattr__(name: str) -> Any:
    # Provider adapters and the HTTP client are imported on demand so the mock
    # provider (default offline/test mode) never pays for httpx at boot.  This
    # hook keeps ``budian_harness.app.httpx`` importable for callers/tests that
    # patch it; the returned object is the real module either way.
    if name == "httpx":
        import httpx

        return httpx
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def active_presets(settings: Settings) -> list[dict[str, Any]]:
    from .providers import deepseek_preset_models, preset_models

    if settings.provider == "deepseek":
        return deepseek_preset_models()
    return preset_models()


def active_api_key(settings: Settings) -> str | None:
    if settings.provider == "deepseek":
        return settings.deepseek_api_key
    return settings.opencode_api_key


class SessionCreate(BaseModel):
    title: str = ""
    workspace: str | None = None
    project_id: str | None = None
    root_id: str | None = None
    model: str | None = None
    effort: str | None = None
    mode: Literal["approval", "full"] = "approval"


class ProjectRootInput(BaseModel):
    path: str
    label: str = ""
    primary: bool = False


class ProjectCreate(BaseModel):
    name: str
    roots: list[ProjectRootInput]
    primary_index: int = 0


class ProjectPatch(BaseModel):
    name: str | None = None
    archived: bool | None = None


class RootCreate(BaseModel):
    path: str
    label: str = ""
    primary: bool = False


class SessionBind(BaseModel):
    project_id: str
    root_id: str | None = None
    run_location: Literal["current", "worktree"] = "current"


class SessionRebind(BaseModel):
    root_id: str


class AssignmentActionBody(BaseModel):
    review: str | None = None
    feedback: str | None = None
    reason: str | None = None


class WorkspaceCreate(BaseModel):
    path: str
    create: bool = True


class SessionPatch(BaseModel):
    title: str | None = None
    workspace: str | None = None
    model: str | None = None
    effort: str | None = None
    mode: Literal["approval", "full"] | None = None
    archived: bool | None = None
    pinned: bool | None = None


class ResumeBody(BaseModel):
    run_id: str | None = None


class ResumePolicyBody(BaseModel):
    policy: Literal["resume", "ask", "off"]


class AttachmentRef(BaseModel):
    path: str = Field(max_length=4096)
    name: str = Field(max_length=255)


class MessageCreate(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    model: str | None = None
    effort: str | None = None
    mode: Literal["approval", "full"] | None = None
    images: list[str] = Field(default_factory=list, max_length=8)
    attachments: list[AttachmentRef] = Field(default_factory=list, max_length=8)
    # 界面语言跟随：'en' 时系统提示注入英文回复要求；默认 zh 不变。
    language: Literal["zh", "en"] | None = None


class ScheduleCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20_000)
    every: str | None = Field(default=None, max_length=40)
    every_hours: int | None = Field(default=None, ge=1, le=24)
    minute: int | None = Field(default=None, ge=0, le=59)
    at: str | None = Field(default=None, max_length=5)
    days: list[int] = Field(default_factory=list, max_length=7)
    session_id: str | None = None


class SchedulePatch(BaseModel):
    enabled: bool | None = None
    title: str | None = Field(default=None, max_length=200)
    prompt: str | None = Field(default=None, max_length=20_000)
    every: str | None = Field(default=None, max_length=40)
    every_hours: int | None = Field(default=None, ge=1, le=24)
    minute: int | None = Field(default=None, ge=0, le=59)
    at: str | None = Field(default=None, max_length=5)
    days: list[int] | None = None
    session_id: str | None = None


class ApprovalDecision(BaseModel):
    decision: Literal["allow", "allow_always", "deny"]
    remember: bool = False


class ModelConfigBody(BaseModel):
    id: str
    name: str
    context: int
    output: int | None = None
    image: bool = False
    native_search: bool = False
    efforts: list[str] = Field(default_factory=lambda: ["high"])
    default_effort: str = "high"
    protocol: Literal["openai-chat", "openai-responses", "anthropic-messages"] | None = None
    effort_field: str | None = None
    economy_context: bool = False
    enabled: bool = True


class QuickCommandBody(BaseModel):
    """A trigger word mapped to a full prompt inserted from the # picker."""

    id: str | None = Field(default=None, max_length=80)
    trigger: str = Field(max_length=32)
    prompt: str = Field(max_length=8000)
    prompt_en: str | None = Field(default=None, max_length=8000)
    enabled: bool = True
    preset: bool = False


class BasicSettingsBody(BaseModel):
    """设置页「基础」写入体：自定义指令 + Agents 团队设置。"""

    # 必须可选：只更新显式传入的字段，不能把未传字段当成空串覆盖已存配置。
    custom_instructions: str | None = Field(default=None, max_length=8000)
    agents_enabled: bool | None = None
    max_subagents: int | None = Field(default=None, ge=1, le=8)
    approval_auditor: bool | None = None
    cache_prewarm: bool | None = None
    quick_commands: list[QuickCommandBody] | None = Field(default=None, max_length=50)


class UpdateCheckBody(BaseModel):
    force: bool = False


class UpdateVersionBody(BaseModel):
    version: str = Field(min_length=1, max_length=64)


def _validate_session_workspace(workspace: str) -> None:
    """创建与 PATCH 会话共用的 workspace 校验。"""

    if not workspace.strip():
        raise HTTPException(status_code=400, detail="workspace 不能是空字符串")
    if not os.path.isabs(workspace):
        raise HTTPException(
            status_code=400,
            detail=f"workspace 必须是存在的目录绝对路径：{workspace}",
        )
    if not Path(workspace).is_dir():
        raise HTTPException(
            status_code=400,
            detail=f"workspace 目录不存在：{workspace}",
        )


def _shared_workspaces_path(settings: Settings) -> Path:
    return settings.data_dir / "workspaces.json"


def _load_shared_workspaces(settings: Settings) -> list[str]:
    """读取本机持久化、对所有已配对局域网客户端可见的工作区列表。"""

    path = _shared_workspaces_path(settings)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        logger.warning("could not read shared workspaces: %s", exc)
        return []
    values = payload.get("workspaces") if isinstance(payload, dict) else payload
    if not isinstance(values, list):
        return []
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or not os.path.isabs(value):
            continue
        if value not in result:
            result.append(value)
    return result


def _remember_shared_workspace(settings: Settings, workspace: str) -> list[str]:
    """原子写入共享工作区列表；写入失败只记录警告，不破坏已成功的工作区操作。"""

    path = _shared_workspaces_path(settings)
    values = _load_shared_workspaces(settings)
    if workspace not in values:
        values.append(workspace)
    temp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.", dir=str(path.parent)
        )
        temp_path = Path(temp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(
                json.dumps({"workspaces": values}, ensure_ascii=False, indent=2)
                + "\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except OSError as exc:
        logger.warning("could not persist shared workspaces: %s", exc)
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
    return values


class ProviderBody(BaseModel):
    name: str
    protocol: Literal["openai-chat", "openai-responses", "anthropic-messages"] = "openai-chat"
    base_url: str
    enabled: bool = True
    models: list[ModelConfigBody]
    api_key: str | None = None
    # 乐观并发确认（M22）：客户端带上它读取到的 base_url / 是否已存 Key 的快照。
    # 任一字段提供时，若当前持久化配置已变化则返回 409，不保存。
    expected_base_url: str | None = None
    expected_key_configured: bool | None = None


class QuestionAnswerBody(BaseModel):
    answers: list[dict[str, Any]]


class DirectivesBody(BaseModel):
    user_instruction: str | None = None
    session_rules: str | None = None
    persist_rules: bool = False


class ExperienceBody(BaseModel):
    entries: list[str]


class GoalActionBody(BaseModel):
    action: Literal["edit", "start", "pause", "resume", "delete"]
    text: str | None = None


def _provider_payload(
    provider: ProviderConfig, secrets: SecretStore | None = None,
) -> dict[str, Any]:
    key_configured = bool(provider.api_key_ref)
    if key_configured and secrets is not None:
        try:
            key_configured = bool(secrets.get(provider.api_key_ref))
        except Exception:
            key_configured = False
    from .providers.effort import effective_effort_field

    return {
        "id": provider.id,
        "name": provider.name,
        "protocol": provider.protocol,
        "base_url": provider.base_url,
        "enabled": provider.enabled,
        "api_key_ref": provider.api_key_ref,
        "api_key_configured": key_configured,
        "models": [
            {
                "id": model.id,
                "name": model.name,
                # 供应商设置保存的是原始上限；生效上限见 /api/models。
                "context": model.context,
                "context_original": model.context,
                "economy_context": model.economy_context,
                "output": model.output,
                "image": model.image,
                "native_search": model.native_search,
                "efforts": model.efforts,
                **effort_capabilities(model.efforts),
                "default_effort": model.default_effort,
                "protocol": model.protocol,
                "effort_field": effective_effort_field(
                    provider.base_url,
                    model.protocol or provider.protocol,
                    model.effort_field,
                ),
                "enabled": model.enabled,
            }
            for model in provider.models
        ],
    }


_STATS_ACCUMULATOR_LIMIT = 24
_STATS_FEED_BATCH = 2000


def _find_deliverable(store: EventStore, session_id: str, item_id: str) -> dict[str, Any] | None:
    """在事件流里找登记的交付物（分页扫描，命中即返回）。"""
    cursor = 0
    while True:
        batch = store.list_events(session_id, after_seq=cursor, limit=2000)
        if not batch:
            return None
        for event in batch:
            if event.get("type") != "deliverables.presented":
                cursor = max(cursor, int(event.get("seq") or 0))
                continue
            data = event.get("data") or {}
            items = data.get("items") if isinstance(data, dict) else None
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and item.get("id") == item_id:
                        return item
            cursor = max(cursor, int(event.get("seq") or 0))
        if len(batch) < 2000:
            return None


def _is_registered_deliverable(store: Any, target: Path) -> bool:
    """Whether ``target`` is a workspace file registered by a deliverables event."""

    if store is None:
        return False
    try:
        sessions = store.list_sessions(include_archived=True)
    except Exception:
        return False
    for session in sessions:
        workspace_value = session.get("workspace")
        try:
            workspace = (
                Path(workspace_value).expanduser().resolve(strict=True)
                if workspace_value
                else None
            )
        except (OSError, RuntimeError, ValueError):
            workspace = None
        if workspace is None:
            continue
        session_id = session.get("id")
        if not isinstance(session_id, str):
            continue
        cursor = 0
        while True:
            try:
                batch = store.list_events(session_id, after_seq=cursor, limit=2000)
            except Exception:
                break
            if not batch:
                break
            for event in batch:
                if event.get("type") != "deliverables.presented":
                    continue
                data = event.get("data") or {}
                items = data.get("items") if isinstance(data, dict) else None
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    raw = item.get("path")
                    if not isinstance(raw, str) or not raw:
                        continue
                    try:
                        candidate = Path(raw).expanduser()
                        if not candidate.is_absolute():
                            candidate = workspace / candidate
                        resolved = candidate.resolve(strict=True)
                    except (OSError, RuntimeError, ValueError):
                        continue
                    if resolved == target and resolved.is_relative_to(workspace):
                        return True
            last_seq = int(batch[-1].get("seq") or 0)
            if len(batch) < 2000 or last_seq <= cursor:
                break
            cursor = last_seq
    return False


def _resolve_registered_deliverable(
    store: EventStore,
    session_id: str,
    item_id: str,
    data_dir: Path,
) -> tuple[Path, dict[str, Any]]:
    """Resolve one registered deliverable to a real workspace file.

    Rejects unknown sessions/items, path traversal, files removed after being
    registered, and app data files (uploads are allowed).
    """

    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    item = _find_deliverable(store, session_id, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="deliverable not found")
    workspace_value = session.get("workspace")
    try:
        workspace = (
            Path(workspace_value).expanduser().resolve(strict=True)
            if workspace_value
            else Path.cwd().resolve(strict=True)
        )
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail="deliverable not found") from exc
    relative = item.get("path")
    if not isinstance(relative, str) or not relative:
        raise HTTPException(status_code=404, detail="deliverable not found")
    try:
        target = (workspace / relative).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=404, detail="deliverable not found") from exc
    if not target.is_relative_to(workspace) or not target.is_file():
        raise HTTPException(status_code=404, detail="deliverable not found")
    resolved_data_dir = Path(data_dir).resolve()
    if target.is_relative_to(resolved_data_dir) and not target.is_relative_to(
        (resolved_data_dir / "uploads").resolve()
    ):
        raise HTTPException(status_code=403, detail="file is inside the app data directory")
    return target, item


def _snapshot_agents_md(workspace_value: str) -> tuple[Path, bytes | None, int] | None:
    """Capture the workspace rules file before promoting directives."""
    try:
        workspace = Path(workspace_value).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    for name in ("AGENTS.md", "Agents.md", "agents.md", "Agents.MD"):
        candidate = workspace / name
        if candidate.is_symlink():
            return None
        if candidate.exists():
            if not candidate.is_file():
                return None
            try:
                resolved = candidate.resolve()
                resolved.relative_to(workspace)
                data = candidate.read_bytes()
                mode = candidate.stat().st_mode & 0o777
            except (OSError, ValueError, RuntimeError):
                return None
            if resolved != candidate:
                return None
            return candidate, data, mode
    return workspace / "AGENTS.md", None, 0o600


def _restore_agents_md(snapshot: tuple[Path, bytes | None, int] | None) -> None:
    if snapshot is None:
        return
    target, data, mode = snapshot
    try:
        if data is None:
            target.unlink(missing_ok=True)
            return
        fd, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".AGENTS.md.restore.", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp_path, mode)
            os.replace(temp_path, target)
        except BaseException:
            try:
                temp_path.unlink()
            except OSError:
                pass
            raise
    except OSError:
        pass


def _session_stats_accumulator(
    app: FastAPI, store: EventStore, session_id: str
) -> StatsAccumulator:
    """Per-session incremental stats, fed only with events appended since last call.

    The log is append-only, so a panel poll that finds no new events costs one
    ``MAX(seq)`` query.  ``last_seq`` going backwards means the database was
    rebuilt under us: start over rather than report stale numbers.
    """

    cache: OrderedDict[str, StatsAccumulator] | None = getattr(
        app.state, "stats_accumulators", None
    )
    if cache is None:
        cache = OrderedDict()
        app.state.stats_accumulators = cache
    latest = store.last_seq(session_id)
    accumulator = cache.pop(session_id, None)
    if accumulator is None or accumulator.last_seq > latest:
        accumulator = StatsAccumulator()
        accumulator.feed(store.all_events(session_id))
    else:
        while accumulator.last_seq < latest:
            batch = store.list_events(
                session_id, after_seq=accumulator.last_seq, limit=_STATS_FEED_BATCH
            )
            if not batch:
                break
            accumulator.feed(batch)
    cache[session_id] = accumulator
    while len(cache) > _STATS_ACCUMULATOR_LIMIT:
        cache.popitem(last=False)
    return accumulator


def make_provider(settings: Settings) -> Provider:
    from .providers import MockProvider, OpenAIChatProvider, RetryingProvider

    if settings.provider in {"mock", "offline"}:
        return MockProvider()
    if settings.provider == "deepseek":
        inner = OpenAIChatProvider(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            user_agent=settings.user_agent,
            timeout=settings.request_timeout,
            chat_path="/chat/completions",
            effort_field="reasoning_effort",
            extra_body={"thinking": {"type": "enabled"}},
            reasoning_passthrough=True,
        )
        return RetryingProvider(inner, attempts=settings.retry_attempts, delay=settings.retry_delay)
    if settings.provider in {"opencode-go", "opencode_go"}:
        from .providers.opencode_go import OpenCodeGoProvider

        inner = OpenCodeGoProvider(
            api_key=settings.opencode_api_key, base_url=settings.opencode_base_url,
            user_agent=settings.user_agent, timeout=settings.request_timeout,
            effort_field=os.getenv("BUDIAN_OPENCODE_EFFORT_FIELD") or "reasoning_effort",
        )
        return RetryingProvider(inner, attempts=settings.retry_attempts, delay=settings.retry_delay)
    if settings.provider in {"openai-chat", "openai"}:
        inner = OpenAIChatProvider(
            api_key=settings.opencode_api_key,
            base_url=settings.opencode_base_url,
            user_agent=settings.user_agent,
            timeout=settings.request_timeout,
            effort_field=os.getenv("BUDIAN_OPENCODE_EFFORT_FIELD") or "reasoning_effort",
        )
        return RetryingProvider(inner, attempts=settings.retry_attempts, delay=settings.retry_delay)
    raise ValueError(f"unknown provider: {settings.provider}")


def create_app(
    settings: Settings | None = None,
    *,
    provider: Provider | None = None,
    secrets: SecretStore | None = None,
    lan_addresses: Callable[[], list[str]] | None = None,
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from .providers import DeepSeekCatalog, MockProvider, ModelCatalog
        from .providers.router import ProviderRouter, preferred_model_routes
        from .search import SearchClient

        settings.ensure_dirs()
        store = EventStore(settings.db_path)
        settings_store = SettingsStore(
            settings.data_dir / "settings.json",
            secrets if secrets is not None else default_secret_store(settings.data_dir),
        )
        try:
            if not settings_store.load():
                settings_store.save(default_settings())
            else:
                settings_store.migrate_presets()
        except SettingsError as exc:
            # load() 已自行隔离损坏文件；这里兜底保存默认配置失败等启动期
            # 错误，保证后续懒加载不会再次抛错令 API 无法启动。
            settings_store.fallback_to_empty(
                f"加载设置失败（{type(exc).__name__}），已用默认配置启动。"
            )
        if settings_store.recovery_warning:
            logger.warning("%s", settings_store.recovery_warning)
        router = ProviderRouter(
            settings_store,
            settings_store.secrets,
            user_agent=settings.user_agent,
            timeout=settings.request_timeout,
        )
        # P1-01：兼容显式 mock（或 BUDIAN_PROVIDER=mock）启动：一旦存在「已启用且
        # 已存 Key」的供应商，自动升级为 router；--mock 由 mock_only 阻止升级。
        # 默认启动现在直接是 router。
        effective_provider = settings.provider
        if (
            provider is None
            and not settings.mock_only
            and effective_provider == "mock"
            and any(
                configured_provider.enabled
                and configured_provider.api_key_ref
                and settings_store.secrets.get(configured_provider.api_key_ref)
                for configured_provider in settings_store.list_providers()
            )
        ):
            effective_provider = "router"
        router_mode = provider is None and effective_provider == "router"
        if router_mode:
            # 同一模型可能同时被无 Key 内置默认项与用户带 Key 供应商提供：
            # 元数据以路由会选中的（带 Key）供应商为准，模型顺序仍按首次出现。
            configured = [
                model
                for _configured_provider, model in preferred_model_routes(
                    settings_store.list_providers(), settings_store.secrets
                )
            ]
            presets = [
                {
                    "id": model.id,
                    "name": model.name,
                    "context": effective_context(model.context, model.economy_context),
                    "context_original": model.context,
                    "economy_context": model.economy_context,
                    "output": model.output,
                    "input_modalities": ["text"] + (["image"] if model.image else []),
                    "efforts": model.efforts,
                    **effort_capabilities(model.efforts),
                    "default_effort": model.default_effort,
                    "source": "settings",
                }
                for model in configured
            ] or active_presets(settings)
        else:
            presets = active_presets(settings)
        base_provider = provider or (
            MockProvider() if router_mode else make_provider(settings)
        )
        skill_manager = SkillManager(settings.data_dir)
        # web_search 工具与 web_fetch 回退使用的 DeepSeek Search API Key：
        # 环境变量优先；未设置时用设置页保存的 DeepSeek 供应商 Key（与额度/原生搜索同一密钥库）。
        search_api_key = settings.deepseek_api_key
        search_base_url = settings.deepseek_base_url
        if not search_api_key:
            for configured in settings_store.list_providers():
                if not configured.enabled or not configured.api_key_ref:
                    continue
                if urlsplit(configured.base_url).hostname != "api.deepseek.com":
                    continue
                stored_key = settings_store.secrets.get(configured.api_key_ref)
                if stored_key:
                    search_api_key = stored_key
                    search_base_url = configured.base_url
                    break
        search_client = SearchClient(
            api_key=search_api_key,
            base_url=search_base_url,
            user_agent=settings.user_agent,
        )
        if settings.provider == "deepseek":
            server_tool_models = {
                model["id"] for model in presets if model.get("native_search")
            }
        elif effective_provider == "router":
            # P1-01 同源坑：--mock 启动会自动升级为 router，门控必须看升级后的值，
            # 否则设置页保存的 DeepSeek 原生搜索永远不生效。
            # 同模型重复供应商时，只按路由会选中的那家供应商的元数据判定。
            server_tool_models = {
                model.id
                for configured_provider, model in preferred_model_routes(
                    settings_store.list_providers(), settings_store.secrets
                )
                if urlsplit(configured_provider.base_url).hostname == "api.deepseek.com"
                and model.native_search
            }
        else:
            server_tool_models = set()
        runtime = Runtime(
            store,
            base_provider,
            settings,
            default_model=settings.default_model or presets[0]["id"],
            model_contexts={
                model["id"]: effective_context(
                    model["context"], model.get("economy_context")
                )
                for model in presets
                if model.get("context")
            },
            provider_router=router if router_mode else None,
            skill_manager=skill_manager,
            server_tool_models=server_tool_models,
            search_client=search_client,
        )
        app.state.store = store
        app.state.runtime = runtime
        # 定时任务：到点把 prompt 投进会话；停机期间错过的只补最近一次。
        from .schedules import ScheduleRunner

        scheduler = ScheduleRunner(store, runtime)
        runtime.scheduler = scheduler
        app.state.scheduler = scheduler
        scheduler.start()
        # 全局缓存预热：后台按间隔重放最近请求的前缀，刷新供应商侧 KV 缓存 TTL。
        # 只影响延迟/费用，不影响对话内容；关闭后完全不发任何后台请求。
        stored_prewarm = True
        try:
            from .settings_store import load_basic_settings
            stored_prewarm = bool(
                load_basic_settings(settings.data_dir).get("cache_prewarm", True)
            )
        except Exception:
            stored_prewarm = True
        prewarm_enabled = bool(settings.cache_prewarm and stored_prewarm)
        prewarmer = CachePrewarmer(
            runtime,
            interval=settings.cache_prewarm_interval,
            max_sessions=settings.cache_prewarm_max_sessions,
            max_tokens=settings.cache_prewarm_max_tokens,
            enabled=prewarm_enabled,
        )
        runtime.prewarmer = prewarmer
        app.state.cache_prewarm = prewarmer
        # 始终启动循环：设置页在运行时把 cache_prewarm 从 false 切到 true 时，
        # 已有循环会按 self.enabled 决定是否发请求；只按启动时开关决定是否创建
        # 任务会让运行时开启永远不生效。
        prewarm_task: asyncio.Task[None] | None = asyncio.create_task(
            prewarmer.loop(), name="cache-prewarm"
        )
        app.state.cache_prewarm_task = prewarm_task
        app.state.catalog = ModelCatalog(
            base_url=settings.opencode_base_url,
            user_agent=settings.user_agent,
        )
        app.state.deepseek_catalog = DeepSeekCatalog(
            base_url=settings.deepseek_base_url,
            user_agent=settings.user_agent,
        )
        app.state.skill_manager = skill_manager
        app.state.search_client = search_client
        app.state.settings_store = settings_store
        app.state.settings_warning = settings_store.recovery_warning
        app.state.provider_router = router
        # /api/models 等路由据此区分“自动升级后的 router”与原始启动参数。
        app.state.router_mode = router_mode
        # 启动恢复：进程被杀（引擎/设备重启）时 runs 行会永远停在 running，
        # 而 _start_run_locked 会因为 active_run 一直拒绝新消息——会话就此永久锁死，
        # 用户点“停止”也无效（没有 task 可取消）。这里把孤儿 run 收尾为 interrupted。
        reconciled = 0
        for stale in store.list_runs("running"):
            session_id = stale["session_id"]
            if store.get_session(session_id) is None:
                continue
            # 崩溃也可能发生在「终态事件已落库、finish_run 还没执行」之间。
            # 事件日志里已有该 run 的终态时，必须以它为准并只收尾 DB 行，
            # 绝不能再补一条 run.interrupted（同一 run 出现两个终态事件）。
            terminal = store.terminal_run_event(session_id, stale["id"])
            if terminal is not None:
                data = terminal.get("data") or {}
                status = str(terminal.get("type") or "").split(".", 1)[-1]
                if status not in {"completed", "failed", "cancelled", "interrupted"}:
                    status = "interrupted"
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else None
                error = data.get("error") if isinstance(data.get("error"), str) else None
                store.finish_run(
                    stale["id"], status=status, usage=usage, error=error,
                )
                if store.get_session(session_id).get("parent_session_id"):
                    store.update_session(
                        session_id,
                        agent_status="completed" if status == "completed" else "failed",
                    )
                reconciled += 1
                continue
            runtime._append(session_id, "run.interrupted", {
                "run_id": stale["id"],
                "reason": "process_restart",
                "started_at": stale.get("started_at"),
            })
            store.finish_run(stale["id"], status="interrupted")
            if store.get_session(session_id).get("parent_session_id"):
                store.update_session(session_id, agent_status="failed")
            reconciled += 1
        if reconciled:
            app.state.reconciled_runs = reconciled
        # 队列 sent 行对账：pop→建 run 之间进程被杀时，这行会停在 sent，
        # 消息静默消失（既没进对话也没失败提示）。启动时收尾并广播，让用户看见。
        # 注入恢复：崩溃前「已入队未投递」的后台完成/子代理结果/问题答案放回内存队列。
        try:
            app.state.injected_restored = runtime.restore_pending_injections()
        except Exception:
            app.state.injected_restored = 0
        # 启动对账：pop→建 run 之间被杀的队列行收尾为 failed，并累计条数供监控
        # （之前用 getattr(...,0) 从不累加，静默丢消息在指标上恒为 0）。
        app.state.lost_queue_items = 0
        try:
            for lost in store.reconcile_sent_queue():
                event = store.append_event(lost["session_id"], "queue.updated", {
                    "queue_id": lost["id"], "status": "failed", "error": lost["error"],
                })
                runtime.bus.publish(lost["session_id"], {**event, "transient": True})
                app.state.lost_queue_items += 1
        except Exception:
            pass
        # 工作树对账：清理崩溃遗留的 creating/孤儿工作树；只看干净的树，
        # 脏树保留给用户合并或显式 force 删除，绝不静默丢修改。
        try:
            app.state.worktree_reconcile = runtime.worktrees.reconcile()
            app.state.missing_worktree_sessions = runtime.workspaces.reconcile_sessions()
        except Exception:
            logger.exception("worktree reconcile failed")
            app.state.worktree_reconcile = {"removed": [], "skipped": [], "errors": []}
            app.state.missing_worktree_sessions = []
        # 持久化目标续跑在重启后必须先解除武装：旧修订不能自动继续烧 token。
        # 自动恢复在收尾、队列和注入对账之后执行，避免和用户排队消息抢跑。
        try:
            app.state.recovery = await runtime.recover_interrupted_runs()
        except Exception:
            logger.exception("interrupted run recovery failed")
            app.state.recovery = {
                "resumed": [], "required": [], "skipped": [],
                "busy": [], "failed": [],
            }
        # 上传附件回收：uploads 目录以前只增不减，长期使用会吃满磁盘。
        # 只清理超过保留期且未被排队消息引用的文件（见 retention.py）。
        try:
            from .retention import gc_tool_outputs, gc_uploads
            app.state.upload_gc = gc_uploads(store, settings)
        except Exception:
            app.state.upload_gc = {"deleted": 0, "freed_bytes": 0}
        try:
            from .retention import gc_tool_outputs
            app.state.tool_output_gc = gc_tool_outputs(store, settings)
        except Exception:
            app.state.tool_output_gc = {"deleted": 0, "freed_bytes": 0}
        try:
            yield
        finally:
            # 先停预热：它会在关闭过程中继续发请求，必须在 provider/连接池关闭前停。
            if prewarm_task is not None:
                prewarm_task.cancel()
                await asyncio.gather(prewarm_task, return_exceptions=True)
            try:
                await scheduler.stop()
            except Exception:
                pass
            await runtime.shutdown()
            # 审计 A4：关闭共享连接池，避免解释器退出时留下未关闭的传输层。
            await router.aclose()

    app = FastAPI(title="Budian Harness Backend", version=VERSION, lifespan=lifespan)
    app.state.settings = settings
    lan_share = LanShareManager(addresses_provider=lan_addresses)
    app.state.lan_share = lan_share
    parent_pid: int | None = None
    try:
        if "--parent-pid" in sys.argv:
            parent_pid = int(sys.argv[sys.argv.index("--parent-pid") + 1])
    except (ValueError, IndexError):
        parent_pid = None
    app.state.update_manager = UpdateManager(
        data_dir=settings.data_dir,
        ui_dir=settings.ui_dir,
        host=settings.host,
        port=settings.port,
        mock=settings.provider == "mock" or settings.mock_only,
        serve_ui=settings.serve_ui,
        open_browser="--open" in sys.argv,
        parent_pid=parent_pid,
    )
    # The browser gets an opaque, process-local session, never the API token.
    browser_session = secure_random.token_urlsafe(32)
    cookie_name = "budian_session"
    # 安全（F-01）：Origin==Host 不能作为同源依据。Host 由浏览器按访问域名填写，
    # 攻击者可用 DNS 重绑定把 evil.example 解析到 127.0.0.1：此时 Origin 与 Host 同时
    # 是 evil.example，旧的 Origin==Host 判定会放行，任意网页即可读取本机 API。
    # 修法：入口先校验 Host 的主机名 ∈ 本机允许列表；额外主机名（反代/自定义域名）
    # 用环境变量 BUDIAN_ALLOWED_HOSTS 逗号分隔配置。
    allowed_hosts: set[str] = {"127.0.0.1", "localhost", "::1"}
    for item in os.getenv("BUDIAN_ALLOWED_HOSTS", "").split(","):
        extra_host = item.strip().strip("[]").lower()
        if extra_host:
            allowed_hosts.add(extra_host)
    bind_host = (settings.host or "").strip().strip("[]").lower()
    if bind_host and bind_host not in {"0.0.0.0", "::", "*"}:
        allowed_hosts.add(bind_host)
    # Starlette TestClient 的进程内 Host 固定为 testserver。只对本进程内测试客户端
    # （client.host == "testclient"）放行，网络请求的 client 是真实 IP，永远不命中。
    IN_PROCESS_TEST_HOST = "testserver"

    def _hostname_of(value: str) -> str:
        """从 Host 头（可带端口/IPv6 括号）取出小写主机名；非法 Host 一律返回空串。

        严格性：Host 里不允许出现 userinfo（``@``）、路径/查询分隔符、反斜杠或空白；
        端口必须可解析且落在 1..65535。这样 ``evil@127.0.0.1:8787``、
        ``localhost:8787.evil`` 之类畸形 Host 不会被误判成合法本机主机。
        """
        raw = (value or "").strip()
        if not raw:
            return ""
        if any(char in raw for char in ("@", "/", "\\", "?", "#", " ", "\t", "\r", "\n")):
            return ""
        try:
            parsed = urlsplit("//" + raw)
        except ValueError:
            return ""
        if parsed.username is not None or parsed.password is not None:
            return ""
        try:
            port = parsed.port
        except ValueError:
            # 端口不是 0..65535 的整数（例如 localhost:8787.evil.example）。
            return ""
        if port is not None and not (1 <= port <= 65535):
            return ""
        return (parsed.hostname or "").lower()

    def host_header_allowed(host_header: str, *, in_process: bool = False) -> bool:
        hostname = _hostname_of(host_header)
        if not hostname:
            return False
        if hostname in allowed_hosts:
            return True
        if in_process and hostname == IN_PROCESS_TEST_HOST:
            return True
        # LAN 客户端通过本机局域网 IP 访问；只接受本机接口上实际存在的地址，
        # 避免把任意 Host 名变成白名单（DNS 重绑定防线仍保持）。
        return bool(lan_share.is_local_host(hostname))

    def client_is_in_process(connection: Any) -> bool:
        client = getattr(connection, "client", None)
        return bool(client is not None and getattr(client, "host", None) == "testclient")

    def client_ip(connection: Any) -> str:
        client = getattr(connection, "client", None)
        return str(getattr(client, "host", "") or "") if client is not None else ""

    def client_is_local(connection: Any) -> bool:
        if client_is_in_process(connection):
            return True
        return is_loopback_host(client_ip(connection))

    def request_is_html(request: Request) -> bool:
        return (
            request.method in {"GET", "HEAD"}
            and "text/html" in (request.headers.get("accept", "").lower())
        )

    def request_is_local_only(request: Request) -> bool:
        """Host-only controls that a paired LAN browser must not reach."""

        path = request.url.path
        method = request.method.upper()
        if path == "/api/remote" or path.startswith("/api/remote/"):
            return True
        if path.startswith("/api/providers"):
            if method not in {"GET", "HEAD", "OPTIONS"}:
                return True
            if path.endswith("/key"):
                return True
        if path == "/api/update/apply":
            return True
        if (
            method == "POST"
            and path.startswith("/api/sessions/")
            and "/deliverables/" in path
            and (path.endswith("/open") or path.endswith("/reveal"))
        ):
            return True
        return False

    # WebSocket 是同源 ws://<location.host>，CSP 的 connect-src 需要显式列出 ws/wss。
    def _csp_host(host: str) -> str:
        return f"[{host}]" if ":" in host else host

    # Z-59：带端口通配的方括号 IPv6 源（ws://[::1]:*）被浏览器判非法并整段忽略，
    # 每次加载报 console error，且 IPv6 WS 反而脱离策略约束。IPv6 入口同源 ws
    # 由 connect-src 'self' 覆盖，因此只显式列出 IPv4/主机名源。
    ws_sources = " ".join(
        f"ws://{_csp_host(host)}:* wss://{_csp_host(host)}:*"
        for host in sorted(allowed_hosts | {IN_PROCESS_TEST_HOST})
        if ":" not in host
    )
    # CSP 说明：dist 里 api-bridge.js 会动态注入 <style> 元素（ensureSheetStyle 等），
    # 且大量 DOM 使用内联 style="" 属性。若 style-src 不含 'unsafe-inline'，这些样式会被
    # 浏览器整段丢弃（交互卡/审批弹层/子代理面板会裸奔）。脚本侧不放水：script-src 仍为 'self'，
    # 页面无内联 <script> 与内联事件处理器，不引入 'unsafe-inline'/'unsafe-eval'。
    csp_value = (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        f"connect-src 'self' ipc: http://ipc.localhost {ws_sources} https://ipwho.is; "
        "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    )
    security_headers = {
        "Content-Security-Policy": csp_value,
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }

    def _csp_with_ws_host(host: str) -> str:
        value = (host or "").strip()
        if not value or not all(char.isalnum() or char in ".-:[]" for char in value):
            return csp_value
        return csp_value.replace(
            "connect-src 'self' ",
            f"connect-src 'self' ws://{value} wss://{value} ",
            1,
        )

    def _with_security_headers(
        response: Response,
        *,
        allow_same_origin_frame: bool = False,
        ws_host: str = "",
    ) -> Response:
        csp = _csp_with_ws_host(ws_host)
        for name, value in security_headers.items():
            response.headers.setdefault(name, csp if name == "Content-Security-Policy" else value)
        if allow_same_origin_frame:
            # 网页版小蓝通过同源 iframe 内嵌；仅此页面允许同源框架，
            # 跨源点击劫持防护保持不变。
            response.headers["Content-Security-Policy"] = csp.replace(
                "frame-ancestors 'none'", "frame-ancestors 'self'"
            )
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response

    # 安全：不再使用 allow_origins=["*"]。UI 与 API 同源，跨域没有正当用途；
    # 而 * 会让「用户访问的任意网页」跨域读取本机 API（含 /api/providers/{id}/key 的真实 Key）。
    # 这里改为中间件：Host 白名单 + 只放行同源，跨域一律 403；并统一附加安全响应头。

    def lan_cookie_options(request: Request) -> dict[str, Any]:
        return {
            "httponly": True,
            "secure": request.url.scheme == "https",
            "samesite": "lax",
            "path": "/",
        }

    def lan_json_error(detail: str, status_code: int, ws_host: str = "") -> Response:
        return _with_security_headers(
            JSONResponse(
                {"detail": detail},
                status_code=status_code,
                headers={"Cache-Control": "no-store"},
            ),
            ws_host=ws_host,
        )

    def lan_html_page(title: str, message: str, status_code: int, ws_host: str = "") -> Response:
        return _with_security_headers(
            HTMLResponse(
                render_lan_message_page(title=title, message=message),
                status_code=status_code,
                headers={"Cache-Control": "no-store"},
            ),
            ws_host=ws_host,
        )

    @app.middleware("http")
    async def guard_cross_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        host_header = request.headers.get("host", "")
        in_process = client_is_in_process(request)
        # F-01：Host 不在本机白名单 → 拒绝，无论 Origin 是否与之匹配（DNS 重绑定防线）。
        if not host_header_allowed(host_header, in_process=in_process):
            return _with_security_headers(
                JSONResponse({"detail": "host not allowed"}, status_code=403)
            )
        # 桌面端 splash 需要在 tauri:// 源上探测就绪状态，并用 GET
        # /api/desktop/verify 完成 nonce 挑战应答（只返回 proof，不含数据）。
        # 其他跨源请求照旧 403，避免任意网页读取本机 API。
        health_probe = (
            request.method == "GET" and request.url.path == "/api/health"
        )
        desktop_verify = (
            request.method == "GET" and request.url.path == "/api/desktop/verify"
        )
        if (
            origin
            and not same_origin(origin, request.url.scheme, host_header)
            and not health_probe
            and not desktop_verify
        ):
            return _with_security_headers(
                JSONResponse({"detail": "cross-origin request blocked"}, status_code=403)
            )
        allow_probe_origin = bool((health_probe or desktop_verify) and origin)
        # 局域网访问与本机共用同一个端口、同一个前端和同一个服务。未配对的
        # 网络客户端只能看到配对页；配对后拿到独立 HttpOnly 会话 cookie。
        lan_pending_cookie = ""
        if not client_is_local(request):
            path = request.url.path
            pair_endpoint = path == "/lan-pair" and request.method in {"GET", "POST"}
            if not pair_endpoint and not desktop_verify:
                lan_session = lan_share.authenticate_session(
                    request.cookies.get(LAN_SESSION_COOKIE)
                )
                auto_limit = False
                # 已记住的设备可在配对码刷新后免输入配对码重新进入；仍受在线
                # 设备上限约束，且仅在共享开启期间有效。
                if lan_session is None and lan_share.enabled:
                    device_token = request.cookies.get(LAN_DEVICE_COOKIE)
                    if device_token:
                        try:
                            auto_login = lan_share.auto_login_trusted(
                                device_token,
                                peer_ip=client_ip(request),
                                user_agent=request.headers.get("user-agent", ""),
                            )
                        except LanShareError as exc:
                            auto_login = None
                            auto_limit = exc.code == "online_limit"
                        if auto_login is not None:
                            lan_session, _device = auto_login
                            lan_pending_cookie = lan_session.token
                if lan_session is not None:
                    request.state.lan_session = lan_session
                    if request_is_local_only(request):
                        return lan_json_error("仅本机可操作此功能", 403, host_header)
                else:
                    if not lan_share.enabled:
                        if request_is_html(request):
                            return lan_html_page(
                                "局域网共享未开启",
                                "请在主设备上打开「远程控制」并开启局域网共享，然后再刷新此页面。",
                                403,
                                host_header,
                            )
                        return lan_json_error("lan sharing is disabled", 403, host_header)
                    if auto_limit:
                        if request_is_html(request):
                            return lan_html_page(
                                "在线设备已达上限",
                                "当前在线设备数已达主设备设置的限值，请先在主设备断开一台设备后再试。",
                                403,
                                host_header,
                            )
                        return lan_json_error("online device limit reached", 401, host_header)
                    if request_is_html(request):
                        return _with_security_headers(
                            RedirectResponse(
                                "/lan-pair",
                                status_code=302,
                                headers={"Cache-Control": "no-store"},
                            ),
                            ws_host=host_header,
                        )
                    return lan_json_error("lan pairing required", 401, host_header)
        # R2B-05：JSON 端点此前无 body 上限（30MB 也会先解析再 422，白耗内存）。
        # 文本上限 200k 字符 ≈ 600KB UTF-8，2MB 封顶足够宽裕；/api/uploads 走自己的
        # multipart 10MB 通道，豁免。
        length = request.headers.get("content-length", "")
        if (
            request.method in {"POST", "PUT", "PATCH"}
            and request.url.path.startswith("/api/")
            and request.url.path != "/api/uploads"
        ):
            # Do not trust an absent length or chunked encoding: otherwise the
            # size check can be bypassed before the framework buffers the body.
            if request.headers.get("transfer-encoding") or not length.isdecimal():
                return _with_security_headers(
                    JSONResponse({"detail": "request requires a content length"}, status_code=411)
                )
            # Skill uploads are multipart: reserve space for framing in addition
            # to the 6 MB file limit enforced by the handler.
            max_body = 6_100_000 if request.url.path == "/api/skills" else 2_000_000
            if int(length) > max_body:
                return _with_security_headers(
                    JSONResponse({"detail": "request body too large"}, status_code=413)
                )
        response = await call_next(request)
        if request.url.path == "/lan-pair":
            # 全局 no-referrer 会让 Chromium 的表单 POST 携带 Origin: null，
            # 从而被下面的同源校验拒绝。配对页只需要同源内表单提交，改为
            # same-origin 即可恢复正确 Origin，且不泄露到其他来源。
            response.headers.setdefault("Referrer-Policy", "same-origin")
        if lan_pending_cookie:
            response.set_cookie(
                LAN_SESSION_COOKIE,
                lan_pending_cookie,
                **lan_cookie_options(request),
            )
        if allow_probe_origin:
            # 浏览器只认响应头：放行探测/挑战应答时必须回声 Origin，否则 fetch 读不到。
            response.headers.setdefault("Access-Control-Allow-Origin", origin)
            response.headers.setdefault("Vary", "Origin")
        if origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
        allow_same_origin_frame = (
            request.method in {"GET", "HEAD"}
            and request.url.path == "/xiaolan/index.html"
        )
        return _with_security_headers(
            response,
            allow_same_origin_frame=allow_same_origin_frame,
            ws_host=host_header,
        )

    def _scrub_surrogates(value: Any) -> Any:
        """剔除孤立代理对（U+D800–U+DFFF）：它们无法 UTF-8 编码，曾让错误回显变裸 500。"""
        if isinstance(value, str):
            return "".join(ch for ch in value if not 0xD800 <= ord(ch) <= 0xDFFF)
        if isinstance(value, list):
            return [_scrub_surrogates(item) for item in value]
        if isinstance(value, dict):
            return {key: _scrub_surrogates(item) for key, item in value.items()}
        return value

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> Response:
        return _with_security_headers(JSONResponse(
            {"detail": _scrub_surrogates(exc.errors())}, status_code=422,
        ))

    @app.exception_handler(UnicodeEncodeError)
    async def _unicode_encode_error(request: Request, exc: UnicodeEncodeError) -> Response:
        return _with_security_headers(JSONResponse(
            {"detail": "request text is not encodable as UTF-8"}, status_code=400,
        ))

    @app.exception_handler(WorkspaceError)
    async def _workspace_error(request: Request, exc: WorkspaceError) -> Response:
        return _with_security_headers(JSONResponse(
            {"detail": exc.message, "code": exc.code},
            status_code=exc.status_code,
        ))

    @app.exception_handler(AssignmentError)
    async def _assignment_error(request: Request, exc: AssignmentError) -> Response:
        return _with_security_headers(JSONResponse(
            {"detail": exc.message, "code": exc.code, "details": exc.details},
            status_code=exc.status_code,
        ))

    @app.exception_handler(LanShareError)
    async def _lan_share_error(request: Request, exc: LanShareError) -> Response:
        headers = {"Cache-Control": "no-store"}
        if exc.retry_after is not None:
            headers["Retry-After"] = str(exc.retry_after)
        return _with_security_headers(
            JSONResponse({"detail": exc.message}, status_code=exc.status_code, headers=headers),
            ws_host=request.headers.get("host", ""),
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(request: Request, exc: Exception) -> Response:
        # R2B-04：未处理异常的 500 也必须带安全头（此前 ServerErrorMiddleware 裸奔）。
        return _with_security_headers(JSONResponse(
            {"detail": "internal server error"}, status_code=500,
        ))

    @app.options("/{rest:path}")
    async def cors_preflight(rest: str, request: Request) -> Response:
        # 仅同源预检通过（跨域已在中间件被拒）。
        return Response(status_code=204, headers={"Vary": "Origin"})

    @app.middleware("http")
    async def limit_upload_request(request: Request, call_next):
        # Reject oversized multipart bodies before Starlette spools them to disk.
        if request.url.path == "/api/uploads" and request.method == "POST":
            value = request.headers.get("content-length", "")
            if not value.isdecimal() or request.headers.get("transfer-encoding"):
                return JSONResponse({"detail": "upload requires a content length"}, status_code=411)
            if int(value) > 10_065_536:
                return JSONResponse({"detail": "upload too large"}, status_code=413)
        return await call_next(request)

    def same_origin(origin: str | None, scheme: str, host: str) -> bool:
        return bool(origin and origin == f"{scheme}://{host}")

    def valid_bearer(header: str) -> bool:
        return bool(settings.api_token and secure_random.compare_digest(header.encode(), f"Bearer {settings.api_token}".encode()))

    def valid_cookie(value: str | None) -> bool:
        return bool(value and secure_random.compare_digest(value.encode(), browser_session.encode()))

    def auth(request: Request) -> None:
        token = settings.api_token
        if not token:
            return
        if valid_bearer(request.headers.get("authorization", "")):
            return
        if valid_cookie(request.cookies.get(cookie_name)):
            origin = request.headers.get("origin")
            if origin and not same_origin(origin, request.url.scheme, request.headers.get("host", "")):
                raise HTTPException(status_code=403, detail="invalid origin")
            if request.method not in {"GET", "HEAD", "OPTIONS"} and not origin:
                raise HTTPException(status_code=403, detail="origin required")
            return
        if getattr(request.state, "lan_session", None) is not None:
            origin = request.headers.get("origin")
            if origin and not same_origin(origin, request.url.scheme, request.headers.get("host", "")):
                raise HTTPException(status_code=403, detail="invalid origin")
            if request.method not in {"GET", "HEAD", "OPTIONS"} and not origin:
                raise HTTPException(status_code=403, detail="origin required")
            return
        raise HTTPException(status_code=401, detail="unauthorized")

    login_html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Budian Harness 登录</title><style>body{font:16px system-ui;background:#f7f8fa;color:#202535;display:grid;place-items:center;min-height:100vh;margin:0}main{background:white;padding:32px;border-radius:18px;box-shadow:0 8px 32px #18203418;width:min(340px,80vw)}input,button{box-sizing:border-box;width:100%;padding:12px;margin-top:12px;border:1px solid #cdd1da;border-radius:8px}button{background:#3979e8;color:white;border:0;cursor:pointer}</style><main><h1>Budian Harness</h1><p>输入本地服务访问令牌。</p><form method="post" action="/auth/login"><input type="password" name="token" autocomplete="off" required autofocus aria-label="访问令牌"><button type="submit">进入</button></form></main></html>"""

    @app.get("/auth/login", response_class=HTMLResponse)
    async def login_page() -> HTMLResponse:
        return HTMLResponse(login_html, headers={"Cache-Control": "no-store"})

    @app.post("/auth/login")
    async def login(request: Request, token: str = Form(...)) -> Response:
        if not same_origin(request.headers.get("origin"), request.url.scheme, request.headers.get("host", "")):
            raise HTTPException(status_code=403, detail="invalid origin")
        if not settings.api_token or not secure_random.compare_digest(token.encode(), settings.api_token.encode()):
            return HTMLResponse(login_html.replace("输入本地服务访问令牌。", "令牌不正确，请重试。"), status_code=401, headers={"Cache-Control": "no-store"})
        response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        response.set_cookie(cookie_name, browser_session, httponly=True, secure=request.url.scheme == "https", samesite="strict", path="/")
        return response

    @app.get("/lan-pair", response_class=HTMLResponse)
    async def lan_pair_page(request: Request, full: int = 0) -> Response:
        if client_is_local(request):
            return RedirectResponse("/", status_code=302)
        if not lan_share.enabled:
            return HTMLResponse(
                render_lan_message_page(
                    title="局域网共享未开启",
                    message="请在主设备上打开「远程控制」并开启局域网共享，然后再刷新此页面。",
                ),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        if lan_share.authenticate_session(request.cookies.get(LAN_SESSION_COOKIE)) is not None:
            return RedirectResponse("/", status_code=302, headers={"Cache-Control": "no-store"})
        device_id = request.cookies.get(LAN_DEVICE_COOKIE)
        if device_id:
            try:
                auto_login = lan_share.auto_login_trusted(
                    device_id,
                    peer_ip=client_ip(request),
                    user_agent=request.headers.get("user-agent", ""),
                )
            except LanShareError as exc:
                auto_login = None
                if exc.code == "online_limit":
                    return HTMLResponse(
                        render_lan_message_page(title="在线设备已达上限", message=exc.message),
                        status_code=403,
                        headers={"Cache-Control": "no-store"},
                    )
            if auto_login is not None:
                session, _device = auto_login
                response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
                response.set_cookie(
                    LAN_SESSION_COOKIE,
                    session.token,
                    **lan_cookie_options(request),
                )
                return response
        error = ""
        if full:
            error = f"在线设备已达上限（{lan_share.max_online} 台），请先在主设备断开一台设备。"
        return HTMLResponse(
            render_pair_page(error=error),
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/lan-pair")
    async def lan_pair_submit(
        request: Request,
        code: str = Form(""),
        device_name: str = Form(""),
    ) -> Response:
        if client_is_local(request):
            return RedirectResponse("/", status_code=302)
        try:
            session, device = lan_share.pair_with_code(
                code,
                device_id=request.cookies.get(LAN_DEVICE_COOKIE),
                device_name=device_name,
                user_agent=request.headers.get("user-agent", ""),
                peer_ip=client_ip(request),
                platform=request.headers.get("sec-ch-ua-platform", ""),
                model=request.headers.get("sec-ch-ua-model", ""),
            )
        except LanShareError as exc:
            headers = {"Cache-Control": "no-store"}
            if exc.retry_after is not None:
                headers["Retry-After"] = str(exc.retry_after)
            return HTMLResponse(
                render_pair_page(error=exc.message, device_name=device_name),
                status_code=exc.status_code,
                headers=headers,
            )
        response = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            LAN_SESSION_COOKIE,
            session.token,
            **lan_cookie_options(request),
        )
        response.set_cookie(
            LAN_DEVICE_COOKIE,
            device.id,
            max_age=DEVICE_TRUST_MAX_AGE,
            **lan_cookie_options(request),
        )
        return response

    @app.get("/")
    async def index(request: Request) -> Response:
        if (
            settings.api_token
            and not valid_cookie(request.cookies.get(cookie_name))
            and getattr(request.state, "lan_session", None) is None
        ):
            return RedirectResponse("/auth/login", status_code=303)
        if settings.serve_ui and settings.ui_dir and (settings.ui_dir / "index.html").is_file():
            return FileResponse(settings.ui_dir / "index.html")
        raise HTTPException(status_code=404, detail="UI not available")

    @app.get("/api/health")
    async def health(request: Request) -> Any:
        # L5：跨源只返回无数据 liveness，供桌面 splash 探测 res.ok 即可。
        origin = request.headers.get("origin")
        host_header = request.headers.get("host", "")
        if origin and not same_origin(origin, request.url.scheme, host_header):
            return {"ok": True}
        # 配置了访问令牌时，详细状态必须已鉴权（浏览器 cookie / Bearer / 局域网会话）。
        if settings.api_token:
            authorized = (
                valid_bearer(request.headers.get("authorization", ""))
                or valid_cookie(request.cookies.get(cookie_name))
                or getattr(request.state, "lan_session", None) is not None
            )
            if not authorized:
                return {"ok": True}
        if settings.provider in {"router", "mock"}:
            # 已保存（secrets 里真实存在）Key 的启用供应商即视为已配置；
            # 只看 api_key_ref 会产生 P2-08 的假阳性/假阴性。
            key_configured = any(
                provider.enabled and provider.api_key_ref
                and app.state.settings_store.secrets.get(provider.api_key_ref)
                for provider in app.state.settings_store.list_providers()
            )
        else:
            key_configured = bool(active_api_key(settings))
        effective = settings.provider
        # --mock 是显式离线：与 create_app 的自动升级保持同一口径，否则健康检查会谎报 router。
        if effective == "mock" and provider is None and not settings.mock_only:
            try:
                effective = "router" if any(
                    p.enabled and p.api_key_ref and app.state.settings_store.secrets.get(p.api_key_ref)
                    for p in app.state.settings_store.list_providers()
                ) else "mock"
            except Exception:
                pass
        warning = getattr(app.state, "settings_warning", None)
        if isinstance(warning, str):
            # 告警只回传说明，不回传本机绝对路径（数据目录位置属敏感信息）。
            warning = re.sub(
                r"(?:[A-Za-z]:[\\/]|/)[^\s，。；;\"'（）()]+",
                "数据目录",
                warning,
            )
        return {
            "ok": True,
            "version": VERSION,
            "provider": effective,
            "api_key_configured": bool(key_configured),
            "compact_threshold": settings.compact_threshold,
            # 设置文件损坏/恢复时给 UI/CLI 的可见警告（原文件已备份保留）。
            "settings_warning": warning,
            # 启动对账发现「已标记发送但从未落库」的队列消息条数（静默丢消息的指标）。
            "lost_queue_items": int(getattr(app.state, "lost_queue_items", 0) or 0),
            # 桌面端最常见的故障是「后端起来了但找不到 dist/」→ 白屏，这里直接暴露。
            "ui_available": bool(
                settings.serve_ui
                and settings.ui_dir
                and (settings.ui_dir / "index.html").is_file()
            ),
        }

    @app.get("/api/desktop/verify")
    async def desktop_verify_endpoint(
        request: Request, nonce: str | None = None
    ) -> JSONResponse:
        """M23：桌面 splash 的 nonce 挑战应答（token 本身永不回传）。

        proof = lower-hex(SHA-256(UTF-8(token + ":" + nonce))).  Endpoint 不要求
        auth/cookie，跨源可读但只暴露对随机 nonce 的 proof。
        """

        token = os.getenv("BUDIAN_DESKTOP_TOKEN", "")
        if (
            not token
            or not isinstance(nonce, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", nonce)
        ):
            return JSONResponse(
                {"detail": "forbidden"},
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        proof = hashlib.sha256(f"{token}:{nonce}".encode("utf-8")).hexdigest()
        return JSONResponse(
            {"proof": proof}, headers={"Cache-Control": "no-store"}
        )

    @app.get("/api/cache-prewarm", dependencies=[Depends(auth)])
    async def cache_prewarm_stats() -> dict[str, Any]:
        # 只返回聚合计数，不暴露会话 ID / 内容。
        prewarmer = getattr(app.state, "cache_prewarm", None)
        if prewarmer is None:
            return {"enabled": False, "tracked_sessions": 0}
        return prewarmer.stats()

    @app.post("/api/lan/heartbeat", dependencies=[Depends(auth)])
    async def lan_heartbeat() -> dict[str, Any]:
        # 中间件已校验并刷新局域网会话活跃时间；本机调用也保持幂等。
        return {"ok": True}

    def remote_state(request: Request) -> dict[str, Any]:
        return lan_share.state(
            port=settings.port,
            bind_host=settings.host,
            scheme=request.url.scheme,
        )

    @app.get("/api/remote", dependencies=[Depends(auth)])
    async def remote_control(request: Request, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return remote_state(request)

    @app.post("/api/remote/enable", dependencies=[Depends(auth)])
    async def remote_enable(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if not lan_share.enabled and not lan_share.available(settings.host):
            if lan_share.bind_required(settings.host):
                raise HTTPException(
                    status_code=409,
                    detail="当前服务只监听本机，无法接受局域网连接。请通过 start.sh 或桌面端启动后重试。",
                )
            raise HTTPException(
                status_code=409,
                detail="未检测到可用的局域网 IPv4 地址，请确认设备已连接 Wi-Fi 或局域网。",
            )
        limit = payload.get("max_online") if isinstance(payload, dict) else None
        lan_share.enable(limit)
        return remote_state(request)

    @app.post("/api/remote/disable", dependencies=[Depends(auth)])
    async def remote_disable(request: Request, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        lan_share.disable()
        return remote_state(request)

    @app.patch("/api/remote", dependencies=[Depends(auth)])
    async def remote_update(
        request: Request,
        response: Response,
        payload: dict[str, Any] = Body(default={}),
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if not isinstance(payload, dict) or "max_online" not in payload:
            raise HTTPException(status_code=400, detail="缺少 max_online")
        lan_share.set_max_online(payload.get("max_online"))
        return remote_state(request)

    @app.post("/api/remote/rotate-code", dependencies=[Depends(auth)])
    async def remote_rotate_code(request: Request, response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if not lan_share.enabled:
            raise HTTPException(status_code=409, detail="请先开启局域网共享")
        lan_share.rotate_code()
        return remote_state(request)

    @app.post("/api/remote/devices/{device_id}/disconnect", dependencies=[Depends(auth)])
    async def remote_disconnect_device(
        device_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        lan_share.disconnect_device(device_id)
        return remote_state(request)

    @app.post("/api/remote/devices/{device_id}/trust", dependencies=[Depends(auth)])
    async def remote_trust_device(
        device_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        lan_share.trust_device(device_id, True)
        return remote_state(request)

    @app.delete("/api/remote/devices/{device_id}/trust", dependencies=[Depends(auth)])
    async def remote_untrust_device(
        device_id: str,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        lan_share.trust_device(device_id, False)
        return remote_state(request)

    @app.get("/api/models", dependencies=[Depends(auth)])
    async def models(force: bool = False) -> dict[str, Any]:
        if getattr(app.state, "router_mode", False):
            from .providers.effort import effective_effort_field

            items = [
                {
                    "id": model.id,
                    "name": model.name,
                    "provider": provider.name,
                    "protocol": model.protocol or provider.protocol,
                    "base_url": provider.base_url,
                    "context": effective_context(model.context, model.economy_context),
                    "context_original": model.context,
                    "economy_context": model.economy_context,
                    "output": model.output,
                    "input_modalities": ["text"] + (["image"] if model.image else []),
                    "efforts": model.efforts,
                    "default_effort": model.default_effort,
                    "effort_field": effective_effort_field(
                        provider.base_url,
                        model.protocol or provider.protocol,
                        model.effort_field,
                    ),
                    "tools": True,
                    "source": "settings",
                }
                for provider in app.state.settings_store.list_providers()
                if provider.enabled
                for model in provider.models
                if model.enabled
            ]
            for item in items:
                item.update(effort_capabilities(item.get("efforts") or []))
            return {"models": items, "source": "settings"}
        catalog = app.state.deepseek_catalog if settings.provider == "deepseek" else app.state.catalog
        items, source = await catalog.list_models(
            api_key=active_api_key(settings), force=force,
        )
        runtime = app.state.runtime
        from .providers.effort import effective_effort_field

        for item in items:
            # 预设/实时目录没有用户级节约开关；这里补默认值，保持契约稳定。
            item.setdefault("economy_context", False)
            item.setdefault("context_original", item.get("context"))
            protocol = item.get("protocol")
            protocol = {
                "chat-completions": "openai-chat",
                "responses": "openai-responses",
                "messages": "anthropic-messages",
            }.get(protocol, protocol)
            base_url = item.get("base_url") or (
                getattr(settings, "deepseek_base_url", None)
                if settings.provider == "deepseek"
                else None
            )
            item["effort_field"] = effective_effort_field(
                base_url, protocol, item.get("effort_field")
            )
            if isinstance(item.get("context"), int):
                runtime.model_contexts[item["id"]] = effective_context(
                    item["context"], item.get("economy_context")
                )
        for item in items:
            item.update(effort_capabilities(item.get("efforts") or []))
        return {"models": items, "source": source}

    @app.post("/api/sessions", dependencies=[Depends(auth)])
    async def create_session(body: SessionCreate) -> dict[str, Any]:
        store: EventStore = app.state.store
        runtime: Runtime = app.state.runtime
        workspace = body.workspace
        project_id = body.project_id
        root_id = body.root_id
        selected_root: dict[str, Any] | None = None
        if root_id and not project_id:
            root = runtime.workspaces.get_root(root_id)
            project_id = root["project_id"]
        if project_id:
            selected_root = runtime.workspaces.resolve_root(project_id, root_id)
            if workspace is not None:
                if os.path.realpath(workspace) != os.path.realpath(selected_root["path"]):
                    raise WorkspaceError(
                        "workspace_mismatch",
                        "会话工作目录与项目根不一致",
                        400,
                    )
            workspace = selected_root["path"]
        if workspace is not None:
            _validate_session_workspace(workspace)
        session = store.create_session(
            title=body.title,
            workspace=workspace,
            model=body.model,
            effort=body.effort,
            mode=body.mode,
        )
        if project_id and selected_root is not None:
            runtime.workspaces.bind_session(
                session["id"], project_id, selected_root["id"], run_location="current"
            )
            session = store.get_session(session["id"]) or session
        return session

    @app.get("/api/projects", dependencies=[Depends(auth)])
    async def list_projects(include_archived: bool = False) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return {"projects": runtime.workspaces.list_projects(include_archived=include_archived)}

    @app.post("/api/projects", dependencies=[Depends(auth)])
    async def create_project(body: ProjectCreate) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        roots = [{"path": root.path, "label": root.label} for root in body.roots]
        primary_index = body.primary_index
        if primary_index == 0:
            marked = [index for index, root in enumerate(body.roots) if root.primary]
            if marked:
                primary_index = marked[0]
        return runtime.workspaces.create_project(
            body.name, roots, primary_index=primary_index
        )

    @app.get("/api/projects/{project_id}", dependencies=[Depends(auth)])
    async def get_project(project_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return runtime.workspaces.get_project(project_id)

    @app.patch("/api/projects/{project_id}", dependencies=[Depends(auth)])
    async def patch_project(project_id: str, body: ProjectPatch) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return runtime.workspaces.update_project(
            project_id, name=body.name, archived=body.archived
        )

    @app.delete("/api/projects/{project_id}", dependencies=[Depends(auth)])
    async def delete_project(project_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return runtime.workspaces.delete_project(project_id)

    @app.get("/api/projects/{project_id}/roots", dependencies=[Depends(auth)])
    async def list_project_roots(project_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return {"roots": runtime.workspaces.list_roots(project_id)}

    @app.post("/api/projects/{project_id}/roots", dependencies=[Depends(auth)])
    async def add_project_root(project_id: str, body: RootCreate) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return runtime.workspaces.add_root(
            project_id, body.path, label=body.label, primary=body.primary
        )

    @app.delete(
        "/api/projects/{project_id}/roots/{root_id}",
        dependencies=[Depends(auth)],
    )
    async def remove_project_root(project_id: str, root_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return runtime.workspaces.remove_root(project_id, root_id)

    @app.get("/api/assignments", dependencies=[Depends(auth)])
    async def list_assignments(
        parent_session_id: str | None = None,
        child_session_id: str | None = None,
        project_id: str | None = None,
        state: str | None = None,
    ) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return {
            "assignments": runtime.assignments.list_assignments(
                parent_session_id=parent_session_id,
                child_session_id=child_session_id,
                project_id=project_id,
                state=state,
            )
        }

    @app.get("/api/assignments/{assignment_id}", dependencies=[Depends(auth)])
    async def get_assignment(assignment_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return runtime.assignments.get(assignment_id)

    @app.post("/api/assignments/{assignment_id}/accept", dependencies=[Depends(auth)])
    async def accept_assignment(
        assignment_id: str, body: AssignmentActionBody
    ) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return await runtime.accept_assignment(assignment_id, review=body.review)

    @app.post("/api/assignments/{assignment_id}/rework", dependencies=[Depends(auth)])
    async def rework_assignment(
        assignment_id: str, body: AssignmentActionBody
    ) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return await runtime.rework_assignment(
            assignment_id, feedback=body.feedback, review=body.review
        )

    @app.post("/api/assignments/{assignment_id}/cancel", dependencies=[Depends(auth)])
    async def cancel_assignment(
        assignment_id: str, body: AssignmentActionBody
    ) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return await runtime.cancel_assignment(assignment_id, reason=body.reason)

    @app.post("/api/assignments/{assignment_id}/merge", dependencies=[Depends(auth)])
    async def merge_assignment(assignment_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        return await runtime.merge_assignment(assignment_id)

    @app.get("/api/assignments/{assignment_id}/diff", dependencies=[Depends(auth)])
    async def assignment_diff(assignment_id: str) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        assignment = runtime.assignments.get(assignment_id)
        worktree_id = assignment.get("worktree_id")
        if not worktree_id:
            raise AssignmentError(
                "no_worktree", "该 assignment 没有隔离工作树", 409
            )
        return runtime.worktrees.diff(worktree_id)

    @app.post("/api/sessions/{session_id}/bind", dependencies=[Depends(auth)])
    async def bind_session_workspace(
        session_id: str, body: SessionBind
    ) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime: Runtime = app.state.runtime
        root = runtime.workspaces.resolve_root(body.project_id, body.root_id)
        return runtime.workspaces.bind_session(
            session_id, body.project_id, root["id"], run_location=body.run_location
        )

    @app.post("/api/sessions/{session_id}/rebind", dependencies=[Depends(auth)])
    async def rebind_session_workspace(
        session_id: str, body: SessionRebind
    ) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime: Runtime = app.state.runtime
        return runtime.workspaces.rebind_session(session_id, body.root_id)

    @app.get("/api/workspaces", dependencies=[Depends(auth)])
    async def list_workspaces() -> dict[str, Any]:
        """共享工作区列表：持久化目录 + 现有会话引用，供所有已配对客户端使用。"""

        store: EventStore = app.state.store
        values = _load_shared_workspaces(settings)
        for session in store.list_sessions(include_archived=True):
            workspace = session.get("workspace")
            if (
                isinstance(workspace, str)
                and workspace.strip()
                and os.path.isabs(workspace)
                and workspace not in values
            ):
                values.append(workspace)
        return {"workspaces": values}

    @app.post("/api/workspaces", dependencies=[Depends(auth)])
    async def create_workspace(body: WorkspaceCreate) -> dict[str, Any]:
        """PRD §3：工作区可选择文件夹或创建文件夹。"""
        raw = (body.path or "").strip()
        if not raw:
            raise HTTPException(status_code=400, detail="path 不能是空字符串")
        if not os.path.isabs(raw):
            raise HTTPException(status_code=400, detail=f"path 必须是绝对路径：{raw}")
        target = Path(raw).expanduser()
        if target.exists():
            if not target.is_dir():
                raise HTTPException(status_code=400, detail=f"路径已存在且不是目录：{raw}")
            resolved = str(target.resolve())
            _remember_shared_workspace(settings, resolved)
            return {"path": resolved, "created": False}
        if not body.create:
            raise HTTPException(status_code=404, detail=f"目录不存在：{raw}")
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"创建目录失败：{exc}") from exc
        resolved = str(target.resolve())
        _remember_shared_workspace(settings, resolved)
        return {"path": resolved, "created": True}

    @app.get("/api/sessions", dependencies=[Depends(auth)])
    async def list_sessions(include_archived: bool = False) -> dict[str, Any]:
        store: EventStore = app.state.store
        return {"sessions": store.list_sessions(include_archived=include_archived)}

    @app.get("/api/sessions/{session_id}", dependencies=[Depends(auth)])
    async def get_session(session_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        session = store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found")
        return session

    @app.get("/api/sessions/{session_id}/directives", dependencies=[Depends(auth)])
    async def get_directives(session_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        current = directives_from_event(store.latest_event(session_id, DIRECTIVES_EVENT))
        return current.as_event_data()

    @app.put("/api/sessions/{session_id}/directives", dependencies=[Depends(auth)])
    async def put_directives(session_id: str, body: DirectivesBody) -> dict[str, Any]:
        store: EventStore = app.state.store
        session = store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found")
        current = directives_from_event(store.latest_event(session_id, DIRECTIVES_EVENT))
        try:
            updated = merge_directives(
                current,
                user_instruction=body.user_instruction,
                session_rules=body.session_rules,
                updated_at=utc_now(),
            )
        except DirectivesError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        snapshot = None
        written = None
        if body.persist_rules and session.get("workspace"):
            snapshot = _snapshot_agents_md(session["workspace"])
            try:
                written = append_rules_to_agents_md(
                    Path(session["workspace"]), updated.session_rules
                )
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"写入 AGENTS.md 失败：{exc}") from None
        try:
            store.append_event(session_id, DIRECTIVES_EVENT, updated.as_event_data())
        except Exception:
            if written is not None:
                _restore_agents_md(snapshot)
            raise
        return updated.as_event_data()

    @app.get("/api/sessions/{session_id}/experience", dependencies=[Depends(auth)])
    async def get_experience(session_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        current = experience_from_event(store.latest_event(session_id, EXPERIENCE_EVENT))
        return current.as_event_data()

    @app.put("/api/sessions/{session_id}/experience", dependencies=[Depends(auth)])
    async def put_experience(session_id: str, body: ExperienceBody) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        current = experience_from_event(store.latest_event(session_id, EXPERIENCE_EVENT))
        try:
            updated = replace_experience(current, body.entries, updated_at=utc_now())
        except ExperienceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        if updated.entries != current.entries:
            store.append_event(session_id, EXPERIENCE_EVENT, updated.as_event_data())
        return updated.as_event_data()

    @app.patch("/api/sessions/{session_id}", dependencies=[Depends(auth)])
    async def patch_session(session_id: str, body: SessionPatch) -> dict[str, Any]:
        store: EventStore = app.state.store
        current = store.get_session(session_id)
        if current is None:
            raise HTTPException(status_code=404, detail="session not found")
        fields = {key: value for key, value in body.model_dump(exclude_unset=True).items()}
        if "workspace" in fields:
            bound_to_project = bool(
                current.get("project_id")
                or current.get("project_workspace_id")
                or current.get("run_location") == "worktree"
            )
            if (
                bound_to_project
                and fields["workspace"] != current.get("workspace")
            ):
                # 项目/worktree 绑定由 bind/rebind 维护；PATCH 直接改工作目录
                # （包括置空）会破坏绑定关系与工作树约束，因此拒绝。
                raise HTTPException(
                    status_code=409,
                    detail="binding_conflict: 已绑定项目或工作树的会话不能直接修改 workspace，请使用绑定/重绑接口",
                )
        if fields.get("workspace") is not None:
            if (
                fields["workspace"] != current.get("workspace")
                and store.active_run(session_id) is not None
            ):
                raise HTTPException(
                    status_code=409,
                    detail="会话运行中不能修改工作目录，请先停止当前运行",
                )
            _validate_session_workspace(fields["workspace"])
        updated = store.update_session(session_id, **fields) or {}
        if fields.get("archived") is True and not current.get("archived"):
            # M19：归档会话时停用其绑定日程，避免调度器继续在隐藏会话上跑。
            disable_schedules_for_session(store, session_id)
            # M14 配套：归档后清掉运行期 per-session 缓存。
            runtime = getattr(app.state, "runtime", None)
            forget = getattr(runtime, "forget_session", None)
            if callable(forget):
                try:
                    forget(session_id)
                except Exception:
                    logger.exception("forget_session failed for archived session")
        return updated

    @app.get("/api/sessions/{session_id}/recovery", dependencies=[Depends(auth)])
    async def get_session_recovery(session_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime: Runtime = app.state.runtime
        return runtime.recovery_status(session_id)

    @app.post("/api/sessions/{session_id}/resume", dependencies=[Depends(auth)])
    async def resume_session(
        session_id: str, body: ResumeBody | None = None
    ) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime: Runtime = app.state.runtime
        try:
            result = await runtime.resume_interrupted(
                session_id, body.run_id if body else None
            )
        except ActiveRunError as exc:
            raise HTTPException(
                status_code=409, detail=f"session already has an active run: {exc.run_id}"
            ) from None
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except (RuntimeError, KeyError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return {"ok": True, **result}

    @app.put(
        "/api/sessions/{session_id}/resume-policy",
        dependencies=[Depends(auth)],
    )
    async def put_session_resume_policy(
        session_id: str, body: ResumePolicyBody
    ) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        policy = ckpt.set_resume_policy(store, session_id, body.policy)
        return {"ok": True, "session_id": session_id, "policy": policy}

    @app.get("/api/sessions/{session_id}/events", dependencies=[Depends(auth)])
    async def list_events(
        session_id: str,
        after: int = Query(0, ge=0, le=2**63 - 1),
        limit: int = 500,
    ) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        return {
            "events": store.list_events(session_id, after_seq=after, limit=limit),
            "last_seq": store.last_seq(session_id),
        }

    # 事件日志只追加，统计可以“喂尾巴”而不是每次全扫（2 万事件约 150 ms，
    # 面板每 3 s 轮询一次）。缓存按最近使用淘汰；seq 对不上说明库被重建，
    # 直接从头重算，绝不返回陈旧数字。
    @app.get("/api/sessions/{session_id}/messages", dependencies=[Depends(auth)])
    async def list_messages(session_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        return {"messages": store.provider_messages(session_id)}

    @app.get("/api/sessions/{session_id}/stats", dependencies=[Depends(auth)])
    async def session_stats(session_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        session = store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime: Runtime = app.state.runtime
        accumulator = _session_stats_accumulator(app, store, session_id)
        stats = accumulator.result(
            model_contexts=runtime.model_contexts,
            compact_threshold=settings.compact_threshold,
            session_model=session.get("model"),
            default_model=runtime.default_model,
        )
        stats["session_id"] = session_id
        return stats

    @app.post("/api/sessions/{session_id}/messages", dependencies=[Depends(auth)])
    async def send_message(
        session_id: str,
        body: MessageCreate,
        response: Response,
    ) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        # Only dereference files created by our upload endpoint, never workspace paths.
        upload_dir = (settings.data_dir / "uploads").resolve()
        # 文件只作为路径引用；内容由模型按需读取，避免把附件正文注入提示或事件。
        # JSON 行结构也供保留策略精确识别，名称始终作为数据而非路径。
        parts = []
        try:
            for ref in body.attachments:
                path = validate_upload_path(
                    ref.path, upload_dir, label="attachment"
                )
                parts.append("\n[File reference] " + json.dumps(
                    {"name": ref.name, "path": str(path)}, ensure_ascii=True
                ))
            # M15：images 必须同样来自 uploads 目录且是有效图片，防止把会话
            # 发送权限变成任意本机图片文件外发。
            validate_upload_images(body.images, upload_dir)
        except MediaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        text = body.text + "".join(parts)
        try:
            result = await runtime.start_run(
                session_id,
                text=text,
                model=body.model,
                effort=body.effort,
                mode=body.mode,
                images=body.images,
                language=body.language,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        except (ValueError, MediaError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except ActiveRunError as exc:
            try:
                queued = runtime.enqueue_message(
                    session_id,
                    text=text,
                    model=body.model,
                    effort=body.effort,
                    mode=body.mode,
                    images=body.images,
                    language=body.language,
                )
            except MediaError as image_exc:
                raise HTTPException(status_code=400, detail=str(image_exc)) from None
            except QueueError as queue_exc:
                raise HTTPException(status_code=409, detail=str(queue_exc)) from None
            response.status_code = 202
            return {
                "queued": True,
                "message": asdict(queued),
                "active_run_id": exc.run_id,
            }
        payload = {
            "run": result["run"],
            "message_id": result["message_id"],
            "event_seq": result["user_event"]["seq"],
        }
        # Local slash commands (/model, /context) finish synchronously and return
        # their visible system note so an HTTP-only client can render it too.
        if result.get("command"):
            payload["command"] = result["command"]
            payload["text"] = result.get("text", "")
        return payload

    @app.get("/api/sessions/{session_id}/queue", dependencies=[Depends(auth)])
    async def get_queue(
        session_id: str,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            messages = app.state.runtime.queue_snapshot(
                session_id, status, limit=limit, offset=offset
            )
        except QueueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"messages": [asdict(message) for message in messages]}

    @app.delete("/api/sessions/{session_id}/queue/{message_id}", dependencies=[Depends(auth)])
    async def cancel_queued_message(session_id: str, message_id: str) -> dict[str, Any]:
        cancelled = app.state.runtime.cancel_queued(session_id, message_id)
        if not cancelled:
            raise HTTPException(status_code=404, detail="queued message not found")
        return {"cancelled": True, "message_id": message_id}

    @app.post("/api/sessions/{session_id}/queue/{message_id}/promote", dependencies=[Depends(auth)])
    async def promote_queued_message(session_id: str, message_id: str) -> dict[str, Any]:
        """「立即发送」：原子地把队列项提升为运行；失败时消息仍保留在队列。"""
        from .runtime import QueueItemMissing, QueuePromoteError
        runtime: Runtime = app.state.runtime
        try:
            result = await runtime.promote_queued(session_id, message_id)
        except QueueItemMissing:
            # 必须排在 KeyError 之前：QueueItemMissing 继承 KeyError
            raise HTTPException(status_code=404, detail="queued message not found") from None
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        except QueuePromoteError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except QueueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return {"ok": True, "promoted": True, **result}

    @app.delete("/api/sessions/{session_id}/queue", dependencies=[Depends(auth)])
    async def clear_queue(session_id: str) -> dict[str, Any]:
        return {"cleared": app.state.runtime.clear_queue(session_id)}

    @app.post("/api/runs/{run_id}/cancel", dependencies=[Depends(auth)])
    async def cancel_run(run_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        cancelled = await app.state.runtime.cancel(run_id)
        return {"cancelled": cancelled, "run": store.get_run(run_id)}

    @app.post("/api/runs/{run_id}/shells/{tool_call_id}/background", dependencies=[Depends(auth)])
    async def background_foreground_shell(run_id: str, tool_call_id: str) -> dict[str, Any]:
        shells = app.state.runtime.shells
        # Only the run that owns this tool call may move its foreground command
        # to the background; unknown or foreign calls are a plain 404.
        if not shells.request_detach(run_id, tool_call_id):
            raise HTTPException(status_code=404, detail="foreground shell not found")
        shell_id = await shells.wait_for_detached(run_id, tool_call_id, timeout=3.0)
        if shell_id is None:
            raise HTTPException(status_code=404, detail="foreground shell is no longer running")
        return {"backgrounded": True, "shell_id": shell_id}

    @app.get("/api/approvals", dependencies=[Depends(auth)])
    async def list_approvals(session_id: str | None = None) -> dict[str, Any]:
        return {"approvals": app.state.runtime.permissions.pending(session_id)}

    @app.get("/api/questions", dependencies=[Depends(auth)])
    async def list_questions(session_id: str | None = None) -> dict[str, Any]:
        return {"questions": app.state.runtime.questions.pending(session_id)}

    @app.post("/api/questions/{question_id}/answer", dependencies=[Depends(auth)])
    async def answer_question(question_id: str, body: QuestionAnswerBody) -> dict[str, Any]:
        runtime: Runtime = app.state.runtime
        payload = next(
            (item for item in runtime.questions.pending() if item["question_id"] == question_id),
            None,
        )
        if not isinstance(body.answers, list) or not body.answers:
            raise HTTPException(status_code=400, detail="answers must be a non-empty list")
        try:
            normalized = runtime.questions.answer_normalized(question_id, body.answers)
        except QuestionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        if normalized is None:
            raise HTTPException(status_code=404, detail="pending question not found")
        delivery = await runtime.on_question_answered(
            payload["session_id"], question_id, normalized,
        )
        return {"ok": True, "question_id": question_id, "delivery": delivery}

    @app.post("/api/approvals/{approval_id}", dependencies=[Depends(auth)])
    async def resolve_approval(approval_id: str, body: ApprovalDecision) -> dict[str, Any]:
        resolved = app.state.runtime.permissions.resolve(
            approval_id, body.decision, remember=body.remember,
        )
        if not resolved:
            raise HTTPException(status_code=404, detail="pending approval not found")
        return {
            "ok": True,
            "approval_id": approval_id,
            "decision": body.decision,
            "remember": body.decision == "allow_always",
        }

    @app.post("/api/sessions/{session_id}/compact", dependencies=[Depends(auth)])
    async def compact_session(session_id: str, model: str | None = None) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            return await app.state.runtime.compact_session(session_id, model)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    @app.post("/api/sessions/{session_id}/goal", dependencies=[Depends(auth)])
    async def session_goal_action(session_id: str, body: GoalActionBody) -> dict[str, Any]:
        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime: Runtime = app.state.runtime
        async with runtime._lock_for(session_id):
            try:
                current = latest_goal(store, session_id)
                if body.action == "edit":
                    goal = goal_edited(current, body.text)
                elif body.action == "start":
                    goal = goal_user_started(current, body.text)
                elif body.action == "pause":
                    goal = goal_paused(current)
                elif body.action == "resume":
                    goal = goal_resumed(current)
                else:
                    goal = goal_deleted(current)
            except GoalStateError as exc:
                status_code = 409 if exc.conflict else 400
                raise HTTPException(status_code=status_code, detail=str(exc)) from None
            goal["source"] = "user"
            event = store.append_event(session_id, "goal.updated", goal)
            app.state.runtime.bus.publish(session_id, event)
            if body.action in {"start", "resume"}:
                runtime._goal_continuations[session_id] = 0
                ckpt.set_goal_continuation(
                    store,
                    session_id,
                    goal_id=str(goal.get("goal_id") or ""),
                    revision=int(event["seq"]),
                    armed=True,
                    rounds=0,
                    budget=int(runtime.settings.max_goal_continuations),
                )
                if store.active_run(session_id) is None:
                    await runtime._start_run_locked(
                        session_id,
                        text="Start advancing the current goal: break it into tasks, execute them, and verify the result.",
                        synthetic=True,
                    )
            active = store.active_run(session_id)
            return {
                "ok": True,
                "action": body.action,
                "goal": goal,
                "event_seq": event["seq"],
                "active_run_id": active["id"] if active else None,
            }

    @app.get("/api/sessions/{session_id}/agents", dependencies=[Depends(auth)])
    async def list_session_agents(session_id: str) -> dict[str, Any]:
        """Active sub-agents + background shells, with cumulative per-agent usage.

        Additive endpoint: existing field names on the session/agent records are kept;
        new keys (started_at, elapsed_ms, usage) are safe for old consumers.
        """
        if app.state.store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        return app.state.runtime.agent_overview(session_id)

    @app.get("/api/sessions/{session_id}/pet-state", dependencies=[Depends(auth)])
    async def get_session_pet_state(session_id: str) -> dict[str, Any]:
        """Small read-only snapshot for the Xiaolan desktop pet."""

        store: EventStore = app.state.store
        if store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        runtime = app.state.runtime
        approvals = runtime.permissions.pending(session_id)
        questions = runtime.questions.pending(session_id)
        active = store.active_run(session_id)
        overview = runtime.agent_overview(session_id)
        agents = len(overview.get("agents") or [])
        background = len(overview.get("background") or [])
        if approvals or questions:
            state = "ask"
        elif active is not None or agents or background:
            state = "thinking"
        else:
            state = "idle"
        return {
            "session_id": session_id,
            "state": state,
            "active_run_id": active["id"] if active else None,
            "pending_approvals": len(approvals),
            "pending_questions": len(questions),
            "agents": agents,
            "background": background,
        }

    @app.post("/api/sessions/{session_id}/agents/{agent_id}/message", dependencies=[Depends(auth)])
    async def send_agent_message(session_id: str, agent_id: str, body: dict[str, Any]) -> dict[str, Any]:
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400, detail="text must be a non-empty string")
        if app.state.store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            result = await app.state.runtime.send_agent_message(
                session_id, target=agent_id, message=text.strip()
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="session not found") from None
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return result

    @app.post("/api/sessions/{session_id}/agents/{agent_id}/kill", dependencies=[Depends(auth)])
    async def kill_agent(session_id: str, agent_id: str) -> dict[str, Any]:
        if app.state.store.get_session(session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        try:
            removed = await app.state.runtime.kill_agent(session_id, agent_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if removed is None:
            raise HTTPException(status_code=404, detail="agent not found")
        return removed

    @app.get("/api/skills", dependencies=[Depends(auth)])
    async def list_skills() -> dict[str, Any]:
        return {"skills": app.state.skill_manager.list_skills()}

    @app.post("/api/skills", dependencies=[Depends(auth)])
    async def install_skill(file: UploadFile = File(...)) -> dict[str, Any]:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".md", ".zip"}:
            raise HTTPException(status_code=400, detail="只接受 SKILL.md 或 .zip")
        data = await file.read(6_000_001)
        if len(data) > 6_000_000:
            raise HTTPException(status_code=413, detail="文件过大")
        descriptor, temp_name = tempfile.mkstemp(suffix=suffix)
        os.close(descriptor)
        temp_path = Path(temp_name)
        temp_path.write_bytes(data)
        try:
            return app.state.skill_manager.install(temp_path)
        except SkillError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            temp_path.unlink(missing_ok=True)

    @app.get("/api/skills/{name}", dependencies=[Depends(auth)])
    async def get_skill(name: str) -> dict[str, Any]:
        skill = app.state.skill_manager.get_skill(name)
        if skill is None:
            raise HTTPException(status_code=404, detail="skill not found")
        return skill

    @app.delete("/api/skills/{name}", dependencies=[Depends(auth)])
    async def uninstall_skill(name: str) -> dict[str, Any]:
        removed = app.state.skill_manager.uninstall(name)
        if not removed:
            raise HTTPException(status_code=404, detail="skill not found")
        return {"removed": True, "name": name}

    # -- 定时任务 ---------------------------------------------------------
    @app.get("/api/schedules", dependencies=[Depends(auth)])
    async def list_schedules() -> dict[str, Any]:
        store: EventStore = app.state.store
        return {"schedules": store.list_schedules()}

    @app.post("/api/schedules", dependencies=[Depends(auth)])
    async def create_schedule(body: ScheduleCreate) -> dict[str, Any]:
        from .schedules import (
            ScheduleError,
            next_occurrence,
            parse_at_time,
            parse_days,
            parse_every_hours,
            parse_interval,
            parse_minute,
        )

        store: EventStore = app.state.store
        modes = [bool(body.every), bool(body.at), body.every_hours is not None]
        if sum(modes) != 1:
            raise HTTPException(status_code=400, detail="every、every_hours、at 三选一")
        if not body.title.strip():
            raise HTTPException(status_code=400, detail="title 不能为空")
        if not body.prompt.strip():
            raise HTTPException(status_code=400, detail="prompt 不能为空")
        if body.session_id and store.get_session(body.session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        interval_hours = None
        at_minute = None
        try:
            if body.every_hours is not None:
                kind = "hourly"
                interval_seconds = None
                interval_hours = parse_every_hours(body.every_hours)
                at_minute = parse_minute(body.minute)
                at_time = None
                days = ""
            elif body.every:
                kind = "interval"
                interval_seconds: int | None = parse_interval(body.every)
                at_time = None
                days = ""
            else:
                kind = "daily"
                interval_seconds = None
                parse_at_time(body.at)
                at_time = str(body.at).strip()
                days = parse_days(body.days)
        except ScheduleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        now = dt.datetime.now(dt.timezone.utc)
        upcoming = next_occurrence(
            {"kind": kind, "interval_seconds": interval_seconds, "interval_hours": interval_hours,
             "at_time": at_time, "at_minute": at_minute, "days": days},
            now,
        )
        session = store.get_session(body.session_id) if body.session_id else None
        created = store.create_schedule(
            title=body.title.strip(),
            prompt=body.prompt,
            kind=kind,
            next_run_at=upcoming.isoformat(timespec="seconds"),
            interval_seconds=interval_seconds,
            interval_hours=interval_hours,
            at_time=at_time,
            at_minute=at_minute,
            days=days,
            session_id=body.session_id,
            workspace=(session or {}).get("workspace"),
            model=(session or {}).get("model"),
            effort=(session or {}).get("effort"),
        )
        return created

    @app.patch("/api/schedules/{schedule_id}", dependencies=[Depends(auth)])
    async def patch_schedule(schedule_id: str, body: SchedulePatch) -> dict[str, Any]:
        from .schedules import (
            ScheduleError,
            next_occurrence,
            parse_at_time,
            parse_days,
            parse_every_hours,
            parse_interval,
            parse_minute,
        )

        store: EventStore = app.state.store
        row = store.get_schedule(schedule_id)
        if row is None:
            raise HTTPException(status_code=404, detail="schedule not found")
        fields: dict[str, Any] = {}
        if body.title is not None:
            if not body.title.strip():
                raise HTTPException(status_code=400, detail="title 不能为空")
            fields["title"] = body.title.strip()
        if body.prompt is not None:
            if not body.prompt.strip():
                raise HTTPException(status_code=400, detail="prompt 不能为空")
            fields["prompt"] = body.prompt
        now = dt.datetime.now(dt.timezone.utc)
        try:
            if (body.every is not None or body.at is not None
                    or body.every_hours is not None):
                if sum([body.every is not None, body.at is not None,
                        body.every_hours is not None]) > 1:
                    raise ScheduleError("every、every_hours、at 只能给一个")
                if body.every_hours is not None:
                    merged = {"kind": "hourly",
                              "interval_hours": parse_every_hours(body.every_hours),
                              "at_minute": parse_minute(body.minute),
                              "interval_seconds": None, "at_time": None, "days": ""}
                elif body.every:
                    merged = {"kind": "interval", "interval_seconds": parse_interval(body.every),
                              "at_time": None, "days": ""}
                else:
                    parse_at_time(body.at)
                    days = (parse_days(body.days) if body.days is not None
                            else str(row.get("days") or ""))
                    merged = {"kind": "daily", "interval_seconds": None,
                              "at_time": str(body.at).strip(), "days": days}
                fields.update(merged)
                fields["next_run_at"] = next_occurrence(merged, now).isoformat(timespec="seconds")
            elif body.days is not None and str(row.get("kind")) == "daily":
                days = parse_days(body.days)
                merged = {"kind": "daily", "at_time": row.get("at_time"), "days": days}
                fields.update({"days": days,
                               "next_run_at": next_occurrence(merged, now).isoformat(timespec="seconds")})
        except ScheduleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        if body.session_id is not None:
            target = body.session_id.strip()
            target_session = store.get_session(target) if target else None
            if target and target_session is None:
                raise HTTPException(status_code=404, detail="session not found")
            fields["session_id"] = target or None
            fields["workspace"] = (target_session or {}).get("workspace")
            fields["model"] = (target_session or {}).get("model")
            fields["effort"] = (target_session or {}).get("effort")
        if body.enabled is not None:
            fields["enabled"] = 1 if body.enabled else 0
        if not fields:
            return row
        updated = store.update_schedule(schedule_id, **fields) or row
        # 只有真正的 disabled→enabled 切换才从当前时间重新排期。已启用任务显式
        # 带 enabled:true（或只改标题/内容时客户端回传 enabled）必须保留原
        # next_run_at，否则会跳过即将触发的一次或停机期间累积的欠账。
        if body.enabled and not row.get("enabled"):
            upcoming = next_occurrence(updated, dt.datetime.now(dt.timezone.utc))
            updated = store.update_schedule(
                schedule_id, next_run_at=upcoming.isoformat(timespec="seconds")
            ) or updated
        return updated

    @app.delete("/api/schedules/{schedule_id}", dependencies=[Depends(auth)])
    async def delete_schedule(schedule_id: str) -> dict[str, Any]:
        store: EventStore = app.state.store
        if not store.delete_schedule(schedule_id):
            raise HTTPException(status_code=404, detail="schedule not found")
        return {"deleted": schedule_id}

    @app.get("/api/providers", dependencies=[Depends(auth)])
    async def list_providers() -> dict[str, Any]:
        store: SettingsStore = app.state.settings_store
        return {
            "providers": [
                _provider_payload(provider, store.secrets) for provider in store.list_providers()
            ]
        }

    @app.put("/api/providers/{provider_id}", dependencies=[Depends(auth)])
    async def upsert_provider(provider_id: str, body: ProviderBody) -> dict[str, Any]:
        store: SettingsStore = app.state.settings_store
        config = ProviderConfig(
            id=provider_id,
            name=body.name,
            protocol=body.protocol,
            base_url=body.base_url,
            enabled=body.enabled,
            models=[ModelConfig(**model.model_dump()) for model in body.models],
            api_key_ref=provider_id,
        )
        try:
            previous = next((item for item in store.load() if item.id == provider_id), None)
            if (
                body.expected_base_url is not None
                or body.expected_key_configured is not None
            ):
                conflict_code = "provider_rebind_confirmation_required"

                def _conflict(message: str) -> JSONResponse:
                    return JSONResponse(
                        status_code=409,
                        content={
                            "code": conflict_code,
                            "detail": {"code": conflict_code, "message": message},
                        },
                    )

                if previous is None:
                    return _conflict("供应商配置已变化，请刷新后确认再保存")
                if body.expected_base_url is not None:
                    current_url = str(previous.base_url).rstrip("/")
                    expected_url = str(body.expected_base_url).rstrip("/")
                    if current_url != expected_url:
                        return _conflict("Base URL 已变化，请刷新后确认再保存")
                if body.expected_key_configured is not None:
                    try:
                        current_key_configured = bool(
                            previous.api_key_ref
                            and store.secrets.get(previous.api_key_ref)
                        )
                    except Exception:
                        current_key_configured = False
                    if current_key_configured != body.expected_key_configured:
                        return _conflict("已保存的 API Key 状态已变化，请刷新后确认再保存")
            stored = store.upsert_provider(config, api_key=body.api_key)
        except SettingsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        runtime = getattr(app.state, "runtime", None)
        if runtime is not None and getattr(app.state, "router_mode", False):
            # 保存后立刻让节约开关影响实际请求，而不是等下次重启。
            from .providers.router import preferred_model_routes

            for _configured, model in preferred_model_routes(
                store.list_providers(), store.secrets
            ):
                runtime.model_contexts[model.id] = effective_context(
                    model.context, model.economy_context
                )
        payload = _provider_payload(stored, store.secrets)
        # Z-20（安全 F-05）：换了 base_url 却没重填 Key 时，已存 Key 会随请求发往新地址。
        # 不阻止（改地址换网关是合法操作），但必须显式告知，不能静默外发。
        if (
            previous is not None
            and str(previous.base_url).rstrip("/") != str(body.base_url).rstrip("/")
            and not body.api_key
            and store.secrets.get(provider_id)
        ):
            payload["warning"] = (
                "Base URL 已更改，已保存的 API Key 将发送到新地址；如非有意，请重新填写 Key。"
            )
        return payload

    @app.post("/api/providers/{provider_id}/sync-models", dependencies=[Depends(auth)])
    async def sync_provider_models(provider_id: str) -> dict[str, Any]:
        """Refresh model metadata from the live catalog without dropping models.

        目录接口只返回**当前工作区可用**的模型：被工作区禁用的模型（例如
        Kimi / Claude / GPT 预设）根本不会出现在响应里。因此这里做合并而不是替换——
        已在配置里的模型保留，命中的更新元数据，目录里新增的追加（受 5 个上限约束）。
        """
        from dataclasses import replace as dataclass_replace

        from .providers.catalog import ModelCatalog
        from .providers.effort import effective_effort_field, is_opencode_go_base_url
        from .settings_store import ModelConfig

        store: SettingsStore = app.state.settings_store
        provider = store.get_provider(provider_id)
        if provider is None:
            raise HTTPException(status_code=404, detail="provider not found")
        if not is_opencode_go_base_url(provider.base_url):
            raise HTTPException(
                status_code=400,
                detail="model sync is only available for OpenCode Go providers",
            )
        api_key = store.secrets.get(provider.api_key_ref) if provider.api_key_ref else None
        if not api_key:
            raise HTTPException(status_code=400, detail="provider has no API key; save the key first")
        catalog = ModelCatalog(base_url=provider.base_url, user_agent=settings.user_agent)
        try:
            live_models, source = await catalog.list_models(api_key=api_key)
        except Exception as exc:  # noqa: BLE001 - surface upstream failure to the UI
            raise HTTPException(status_code=502, detail=f"catalog request failed: {exc}") from None

        protocol_map = {
            "chat-completions": "openai-chat",
            "responses": "openai-responses",
            "messages": "anthropic-messages",
        }
        # A preset fallback means the upstream catalog was unavailable.  It may
        # fill in missing Go presets, but must never overwrite fields the user
        # customized on models that already exist.
        fallback = source == "preset-fallback"
        by_id = {model.get("id"): model for model in live_models if model.get("id")}
        merged: list[ModelConfig] = []
        updated_ids: list[str] = []
        for existing in provider.models:
            live = by_id.pop(existing.id, None)
            if live is None or fallback:
                # 禁用/暂时不可见的模型保留原样，不删除用户配置。
                merged.append(existing)
                continue
            efforts = list(live.get("efforts") or existing.efforts)
            protocol = protocol_map.get(live.get("protocol"), existing.protocol)
            merged.append(
                ModelConfig(
                    id=existing.id,
                    name=str(live.get("name") or existing.name),
                    context=int(live.get("context") or existing.context),
                    output=int(live["output"]) if live.get("output") else existing.output,
                    image="image" in " ".join(live.get("input_modalities") or []),
                    native_search=existing.native_search,
                    efforts=efforts,
                    default_effort=existing.default_effort if existing.default_effort in efforts else efforts[0],
                    protocol=protocol,
                    effort_field=effective_effort_field(
                        provider.base_url, protocol, existing.effort_field
                    ),
                    economy_context=existing.economy_context,
                    enabled=existing.enabled,
                )
            )
            updated_ids.append(existing.id)
        added_ids: list[str] = []
        for model_id, live in by_id.items():
            if len(merged) >= store.max_models:
                break
            protocol = protocol_map.get(live.get("protocol"), "openai-chat")
            merged.append(
                ModelConfig(
                    id=model_id,
                    name=str(live.get("name") or model_id),
                    context=int(live.get("context") or 1_000_000),
                    output=int(live["output"]) if live.get("output") else None,
                    image="image" in " ".join(live.get("input_modalities") or []),
                    native_search=False,
                    efforts=list(live.get("efforts") or ["low", "high", "max"]),
                    default_effort=(live.get("efforts") or ["high"])[0],
                    protocol=protocol,
                    effort_field=effective_effort_field(
                        provider.base_url, protocol, None
                    ),
                    economy_context=False,
                )
            )
            added_ids.append(model_id)
        saved = store.upsert_provider(dataclass_replace(provider, models=merged))
        return {
            "provider": _provider_payload(saved, store.secrets),
            "source": source,
            "updated": updated_ids,
            "added": added_ids,
            "count": len(saved.models),
        }

    @app.delete("/api/providers/{provider_id}", dependencies=[Depends(auth)])
    async def delete_provider(provider_id: str) -> dict[str, Any]:
        store: SettingsStore = app.state.settings_store
        if not store.delete_provider(provider_id):
            raise HTTPException(status_code=404, detail="provider not found")
        return {"removed": True, "id": provider_id}

    @app.patch("/api/providers/{provider_id}/enabled", dependencies=[Depends(auth)])
    async def set_provider_enabled(provider_id: str, body: dict[str, bool]) -> dict[str, Any]:
        store: SettingsStore = app.state.settings_store
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise HTTPException(status_code=400, detail="enabled must be boolean")
        try:
            provider = store.set_enabled(provider_id, enabled)
        except SettingsError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return _provider_payload(provider, store.secrets)

    @app.get("/api/providers/{provider_id}/key", dependencies=[Depends(auth)])
    async def reveal_provider_key(provider_id: str) -> dict[str, Any]:
        store: SettingsStore = app.state.settings_store
        provider = store.get_provider(provider_id)
        if provider is None:
            raise HTTPException(status_code=404, detail="provider not found")
        key = store.secrets.get(provider.api_key_ref) if provider.api_key_ref else None
        return {"provider_id": provider_id, "api_key": key}

    @app.get("/api/settings/basic", dependencies=[Depends(auth)])
    def read_basic_settings() -> dict[str, Any]:
        from .settings_store import load_basic_settings
        return load_basic_settings(settings.data_dir)

    @app.put("/api/settings/basic", dependencies=[Depends(auth)])
    def write_basic_settings(body: BasicSettingsBody) -> dict[str, Any]:
        from .settings_store import save_basic_settings
        # 只持久化显式传入字段：未传的 custom_instructions 等保持原值，
        # 显式传 "" 仍按清空处理。
        payload = body.model_dump(exclude_unset=True)
        try:
            result = save_basic_settings(settings.data_dir, payload)
        except SettingsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        # 开关即时生效：不需要重启后端。
        prewarmer = getattr(app.state, "cache_prewarm", None)
        if prewarmer is not None and isinstance(payload.get("cache_prewarm"), bool):
            prewarmer.enabled = bool(result.get("cache_prewarm", True))
        return result

    @app.get("/api/update/state", dependencies=[Depends(auth)])
    def read_update_state() -> dict[str, Any]:
        manager: UpdateManager = app.state.update_manager
        return manager.snapshot()

    @app.post("/api/update/check", dependencies=[Depends(auth)])
    def check_for_update(body: UpdateCheckBody) -> dict[str, Any]:
        manager: UpdateManager = app.state.update_manager
        try:
            return manager.check(force=body.force)
        except UpdateError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/update/skip", dependencies=[Depends(auth)])
    def skip_update(body: UpdateVersionBody) -> dict[str, Any]:
        manager: UpdateManager = app.state.update_manager
        try:
            return manager.skip(body.version)
        except UpdateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/update/status", dependencies=[Depends(auth)])
    def read_update_status() -> dict[str, Any]:
        manager: UpdateManager = app.state.update_manager
        return manager.status()

    @app.post("/api/update/apply", dependencies=[Depends(auth)])
    def apply_update(body: UpdateVersionBody) -> dict[str, Any]:
        manager: UpdateManager = app.state.update_manager
        try:
            return manager.apply(body.version)
        except UpdateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/settings/token-usage", dependencies=[Depends(auth)])
    def local_token_usage() -> dict[str, int]:
        store: EventStore = app.state.store
        return store.local_token_usage()

    @app.get("/api/settings/token-usage-details", dependencies=[Depends(auth)])
    def local_token_usage_details(tz_offset: int = Query(0, ge=-840, le=840)) -> dict[str, Any]:
        store: EventStore = app.state.store
        return store.local_token_usage_details(tz_offset)

    @app.get("/api/usage", dependencies=[Depends(auth)])
    async def go_usage() -> dict[str, Any]:
        # P1-02：router 模式也要能用额度接口——从已保存的 OpenCode Go 供应商取 Key。
        base_url: str | None = None
        api_key: str | None = None
        if settings.provider in {"opencode-go", "opencode_go"}:
            base_url = settings.opencode_base_url
            api_key = settings.opencode_api_key
        elif settings.provider == "router" or settings.provider == "mock":
            for configured in app.state.settings_store.list_providers():
                if not configured.enabled:
                    continue
                parsed = urlsplit(configured.base_url)
                if parsed.hostname != "opencode.ai":
                    continue
                if parsed.path.rstrip("/") != "/inference/go":
                    continue
                key = (
                    app.state.settings_store.secrets.get(configured.api_key_ref)
                    if configured.api_key_ref else None
                )
                if key:
                    base_url = configured.base_url
                    api_key = key
                    break
        if not base_url or not api_key:
            raise HTTPException(
                status_code=409,
                detail="OpenCode Go 额度不可用：router/mock 模式下需先在设置页保存 OpenCode Go 的 API Key",
            )
        headers = {
            "Authorization": f"Bearer {api_key}",
            "User-Agent": settings.user_agent,
        }
        import httpx  # only /api/usage talks to the vendor quota API

        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(f"{base_url.rstrip('/')}/v1/usage", headers=headers)
        if response.status_code >= 400:
            raise HTTPException(status_code=response.status_code, detail=response.text[:500])
        return response.json()

    @app.websocket("/ws/sessions/{session_id}")
    async def session_socket(websocket: WebSocket, session_id: str) -> None:
        scheme = "https" if websocket.url.scheme == "wss" else "http"
        host_header = websocket.headers.get("host", "")
        in_process = client_is_in_process(websocket)
        # F-01：WebSocket 握手不吃 http 中间件，必须在这里独立做 Host 白名单校验，
        # 否则 DNS 重绑定后照样能连上订阅事件流。
        if not host_header_allowed(host_header, in_process=in_process):
            # 有意 accept 前拒绝：握手层直接 403，不占订阅资源；
            # 「策略违规」的 1008 关闭码用于下方 Origin 路径（那里必须先 accept 才能发关闭帧）。
            await websocket.close(code=1008)
            return
        lan_session_token = ""
        if not client_is_local(websocket):
            lan_session = lan_share.authenticate_session(
                websocket.cookies.get(LAN_SESSION_COOKIE)
            )
            if lan_session is None:
                # 与 HTTP 门禁一致：共享未开启 4403，未配对/会话失效 4401。
                await websocket.accept()
                await websocket.close(code=4403 if not lan_share.enabled else 4401)
                return
            lan_session_token = lan_session.token
            origin = websocket.headers.get("origin")
            if origin is not None and not same_origin(origin, scheme, host_header):
                await websocket.accept()
                await websocket.close(code=1008)
                return
        if settings.api_token:
            authorized = valid_bearer(websocket.headers.get("authorization", ""))
            if not authorized and valid_cookie(websocket.cookies.get(cookie_name)):
                authorized = same_origin(websocket.headers.get("origin"), scheme, host_header)
            if not authorized and lan_session_token:
                authorized = same_origin(websocket.headers.get("origin"), scheme, host_header)
            if not authorized:
                # 必须先 accept 再 close：握手前 close 会变成 HTTP 403，
                # 浏览器只能看到 1006 而拿不到 4401 认证失效码。
                await websocket.accept()
                await websocket.close(code=4401)
                return
        else:
            # F-02：无 token 模式也必须校验 Origin（浏览器 WS 必带 Origin），
            # 异源直接拒绝，挡住跨站 WebSocket 劫持；非浏览器客户端（CLI/测试）无 Origin 仍允许。
            origin = websocket.headers.get("origin")
            if origin is not None and not same_origin(origin, scheme, host_header):
                # 先 accept 再 close(1008)：客户端能观察到标准「策略违规」关闭码；
                # accept 后立即关闭，不订阅事件、不回放历史、不发送任何数据。
                await websocket.accept()
                await websocket.close(code=1008)
                return
        store: EventStore = app.state.store
        runtime: Runtime = app.state.runtime
        if store.get_session(session_id) is None:
            # 同上：accept 后以 4404 关闭，浏览器才能区分会话不存在并停止重连。
            await websocket.accept()
            await websocket.close(code=4404)
            return

        try:
            after = int(websocket.query_params.get("after", "0"))
        except ValueError:
            after = 0
        # F-04 残差：2^63 以上的 after 曾在 sqlite 层 OverflowError——与 REST 同口径 clamp。
        after = max(0, min(after, 2**63 - 1))
        # 可选批量回放：新前端带 batch=1，把历史事件按帧打包，避免长会话重连时
        # 每事件一次 send_json/await 的巨额往返；未带参数保持逐条旧协议兼容旧客户端。
        batch_replay = websocket.query_params.get("batch") == "1"
        await websocket.accept()
        queue = runtime.bus.subscribe(session_id)

        async def sender() -> None:
            # 重连回放必须完整：以前固定 limit=2000 就停，长会话重连后尾部事件
            # 直接丢失（审计实测 2501 → 2000，501 条无声消失），前端也没有缺口检测。
            # 现在分页拉完整个历史再转入实时；分页大小保持 2000 以限制单次查询。
            cursor = after
            total = 0
            while True:
                batch = store.list_events(session_id, after_seq=cursor, limit=2000)
                if not batch:
                    break
                if batch_replay:
                    for start in range(0, len(batch), 200):
                        chunk = batch[start:start + 200]
                        await websocket.send_json({
                            "type": "replay.batch",
                            "transient": True,
                            "data": {"events": chunk},
                        })
                        for event in chunk:
                            seq = event.get("seq")
                            if isinstance(seq, int):
                                cursor = max(cursor, seq)
                else:
                    for event in batch:
                        await websocket.send_json(event)
                        seq = event.get("seq")
                        if isinstance(seq, int):
                            cursor = max(cursor, seq)
                total += len(batch)
                if len(batch) < 2000:
                    break
            if total > 2000:
                # 让客户端知道这是一次长回放（便于诊断，不改变行为）
                await websocket.send_json({
                    "type": "replay.completed",
                    "transient": True,
                    "data": {"events": total, "after": after},
                })
            while True:
                event = await queue.get()
                if (
                    event is getattr(queue, "OVERFLOW_WAKEUP", None)
                    or getattr(queue, "dropped_events", 0) > 0
                ):
                    # 预算队列丢弃过事件（停滞读者）：流已不完整，以 1013 关闭，
                    # 客户端重连后从 seq 回放补齐，不做有缺口的静默推送。
                    # OVERFLOW_WAKEUP 只是超预算单事件丢弃后唤醒 sender 的哨兵。
                    await websocket.close(code=1013, reason="slow consumer")
                    break
                # 订阅发生在回放之前：回放期间写入的事件会同时进 live 队列，
                # 按 seq / anchor_seq 判断是否已被回放覆盖（旧 transient 不能补发）。
                seq = event.get("seq")
                if not should_forward_live_event(event, cursor):
                    continue
                await websocket.send_json(event)
                if isinstance(seq, int):
                    cursor = max(cursor, seq)

        async def receiver() -> None:
            while True:
                message = await websocket.receive_json()
                if not isinstance(message, dict):
                    continue
                if message.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
                elif message.get("type") == "cancel" and isinstance(message.get("run_id"), str):
                    await runtime.cancel(message["run_id"])

        sender_task = asyncio.create_task(sender(), name=f"ws-sender:{session_id}")
        watcher_task: asyncio.Task[None] | None = None
        if lan_session_token:
            async def watch_lan_session() -> None:
                while True:
                    await asyncio.sleep(2)
                    if not lan_share.touch_session(lan_session_token):
                        # 主端关闭共享、断开设备或会话过期：活跃连接不能继续收事件。
                        await websocket.close(code=4403)
                        return

            watcher_task = asyncio.create_task(
                watch_lan_session(), name=f"ws-lan-watch:{session_id}"
            )
        try:
            await receiver()
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            if watcher_task is not None:
                watcher_task.cancel()
                try:
                    await watcher_task
                except asyncio.CancelledError:
                    pass
            sender_task.cancel()
            try:
                await sender_task
            except asyncio.CancelledError:
                pass
            runtime.bus.unsubscribe(session_id, queue)

    @app.post("/api/uploads", dependencies=[Depends(auth)])
    async def upload_image(file: UploadFile = File(...), kind: str = Form("image")) -> dict[str, Any]:
        if kind not in {"image", "attachment"}:
            raise HTTPException(status_code=400, detail="invalid upload kind")
        data = await file.read(DEFAULT_MAX_IMAGE_BYTES + 1)
        if len(data) > DEFAULT_MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="文件超过 10MB 上限")
        upload_dir = (settings.data_dir / "uploads").resolve()
        _ensure_private_dir(upload_dir)
        if kind == "attachment":
            # Attachments stay opaque: no sniffing, no decoding, no rewriting.
            target = upload_dir / f"{uuid4().hex}.bin"
            _write_private_file(target, data)
            return {"path": str(target), "mime": "application/octet-stream", "bytes": len(data)}
        try:
            # Uploads are normalized: magic bytes win over the declared name, so a
            # PNG saved as .jpg is re-encoded to .png instead of being rejected.
            normalized = normalize_image(
                data,
                directory=upload_dir,
                declared_name=file.filename,
                stem=uuid4().hex,
            )
        except MediaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {
            "path": str(normalized.path),
            "mime": normalized.mime,
            "bytes": normalized.size,
        }

    @app.get("/api/files", dependencies=[Depends(auth)])
    async def get_file(request: Request, path: str) -> FileResponse:
        try:
            file_path = Path(path).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="file not found") from exc
        blocked_reason = read_access_reason(file_path)
        if blocked_reason:
            raise HTTPException(status_code=403, detail=blocked_reason)
        # 安全：数据目录里有 secrets.json / settings.json（真实 API Key），
        # 预览接口绝不能把本机凭据回显给前端或任何调用方。
        # 但 data_dir/uploads 与 data_dir/tool-outputs 属于用户/工具产物，必须仍可预览。
        data_dir = settings.data_dir.resolve()
        if is_under_data_dir(file_path, data_dir) and not is_in_data_read_dir(file_path, data_dir):
            raise HTTPException(status_code=403, detail="file is inside the app data directory")
        remote = (
            not client_is_local(request)
            or getattr(request.state, "lan_session", None) is not None
        )
        if remote:
            # 局域网/远程设备只能预览明确的用户产物（上传、工具输出或已登记交付物），
            # 不能借预览接口枚举本机任意文件（SSH Key、配置、源码等）。
            allowed = is_in_data_read_dir(file_path, data_dir) or _is_registered_deliverable(
                getattr(app.state, "store", None), file_path,
            )
            if not allowed:
                raise HTTPException(
                    status_code=403,
                    detail="remote file preview is limited to app artifacts",
                )
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail="file not found")
        try:
            size = file_path.stat().st_size
        except OSError as exc:
            raise HTTPException(status_code=404, detail="file not readable") from exc
        if size > 50_000_000:
            raise HTTPException(status_code=413, detail="file too large to preview")
        media_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        return FileResponse(file_path, media_type=media_type)

    @app.get("/api/sessions/{session_id}/deliverables/{item_id}", dependencies=[Depends(auth)])
    async def get_deliverable(session_id: str, item_id: str) -> FileResponse:
        """交付物读取：只认该会话 `deliverables.presented` 事件里登记过的文件。

        不能复用 `/api/files?path=`——那接受任意路径。这里按事件里的相对路径重新
        拼回工作区并再做一次边界校验，路径穿越、登记后文件被移出工作区都拒绝。
        """
        store: EventStore = app.state.store
        target, item = _resolve_registered_deliverable(
            store, session_id, item_id, settings.data_dir
        )
        try:
            size = target.stat().st_size
        except OSError as exc:
            raise HTTPException(status_code=404, detail="deliverable not found") from exc
        if size > 50_000_000:
            raise HTTPException(status_code=413, detail="file too large to download")
        name = item.get("name") if isinstance(item.get("name"), str) else target.name
        media_type = item.get("mime") if isinstance(item.get("mime"), str) else None
        media_type = media_type or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        return FileResponse(target, media_type=media_type, filename=name)

    def _require_local_file_action(request: Request) -> None:
        if not client_is_local(request):
            raise HTTPException(status_code=403, detail="仅本机可操作此功能")

    @app.post("/api/sessions/{session_id}/deliverables/{item_id}/open", dependencies=[Depends(auth)])
    async def open_deliverable(session_id: str, item_id: str, request: Request) -> dict[str, Any]:
        """用系统默认应用打开登记过的交付物（仅本机）。"""

        _require_local_file_action(request)
        store: EventStore = app.state.store
        target, _item = _resolve_registered_deliverable(
            store, session_id, item_id, settings.data_dir
        )
        try:
            open_with_default_app(target)
        except SystemFileActionError as exc:
            raise HTTPException(status_code=500, detail=str(exc) or "open failed") from exc
        return {"ok": True, "action": "open", "name": target.name}

    @app.post("/api/sessions/{session_id}/deliverables/{item_id}/reveal", dependencies=[Depends(auth)])
    async def reveal_deliverable(session_id: str, item_id: str, request: Request) -> dict[str, Any]:
        """在访达 / 文件管理器中显示登记过的交付物（仅本机）。"""

        _require_local_file_action(request)
        store: EventStore = app.state.store
        target, _item = _resolve_registered_deliverable(
            store, session_id, item_id, settings.data_dir
        )
        try:
            reveal_in_file_manager(target)
        except SystemFileActionError as exc:
            raise HTTPException(status_code=500, detail=str(exc) or "reveal failed") from exc
        return {"ok": True, "action": "reveal", "name": target.name}

    @app.get("/play")
    async def playground() -> FileResponse:
        path = Path(__file__).resolve().parent.parent / "playground" / "index.html"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="playground not found")
        return FileResponse(path)

    # A6：静态资源零压缩。只压文本类（js/css/html/json/svg），并跳过 SSE 与
    # 任何已经开始流式的 /api/ 响应；见 compression.py。放在最后注册，确保它是
    # 最外层中间件，CORS 中间件追加的 Vary: Origin 不会覆盖 Vary: Accept-Encoding。
    app.add_middleware(TextGZipMiddleware, minimum_size=1024, compresslevel=6)

    if settings.serve_ui and settings.ui_dir and (settings.ui_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(settings.ui_dir), html=True), name="ui")

    return app
