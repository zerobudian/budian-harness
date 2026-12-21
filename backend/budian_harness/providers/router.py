"""Resolve model ids to provider adapters backed by stored settings.

The router only constructs adapter objects.  It never performs a network
request; the runtime calls :meth:`Provider.stream` on the resolved adapter.
"""

from __future__ import annotations

import asyncio
import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from ..settings_store import ProviderConfig, SecretStore, SettingsStore
from .anthropic_messages import AnthropicMessagesProvider
from .base import Provider
from .effort import effective_effort_field, is_opencode_go_base_url
from .openai_chat import OpenAIChatProvider
from .openai_responses import OpenAIResponsesProvider
from .opencode_go import OpenCodeGoProvider

DEEPSEEK_HOST = "api.deepseek.com"


@dataclass
class Route:
    model_id: str
    provider_id: str
    protocol: str
    base_url: str
    adapter: Provider


class RouterError(Exception):
    """Raised when a model cannot be routed to a configured provider."""


def _is_deepseek(provider: ProviderConfig) -> bool:
    if provider.id == "deepseek":
        return True
    return urlsplit(provider.base_url).hostname == DEEPSEEK_HOST


def _key_priority(provider: ProviderConfig, secrets: SecretStore | None) -> int:
    """Rank a duplicate-model candidate by how usable its API key is.

    2 — ``api_key_ref`` is set and a truthy secret is retrievable;
    1 — ``api_key_ref`` is set but the secret is missing (keep the provider so
        the regular "API key ... is not configured" error is still raised
        instead of silently falling back to a keyless provider);
    0 — no ``api_key_ref`` (e.g. built-in keyless defaults).
    """
    ref = getattr(provider, "api_key_ref", None)
    if not ref:
        return 0
    if secrets is not None:
        try:
            if secrets.get(ref):
                return 2
        except Exception:
            # A failing secret backend is not a retrievable key; keep the
            # provider eligible so the normal API-key error can still surface.
            pass
    return 1


def preferred_model_provider(
    providers: Iterable[ProviderConfig],
    model_id: str,
    secrets: SecretStore | None = None,
    *,
    require_enabled: bool = True,
) -> tuple[ProviderConfig, Any] | None:
    """Pick which provider should serve ``model_id`` when duplicates exist.

    Built-in keyless defaults and user-added keyed providers can both list the
    same model id; taking the first match would route to the keyless default
    and fail with "has no API key reference configured". Preference order:

    1. provider with a non-empty ``api_key_ref`` whose secret is retrievable;
    2. provider with a non-empty ``api_key_ref`` (missing/blank secret still
       surfaces the API-key error);
    3. first match in configuration order.

    With ``secrets=None`` only ``api_key_ref`` presence is considered.
    Returns ``(provider, model)`` or ``None`` when nothing matches.
    """
    best: tuple[ProviderConfig, Any] | None = None
    best_priority = -1
    for provider in providers:
        if require_enabled and not getattr(provider, "enabled", True):
            continue
        for model in getattr(provider, "models", ()) or ():
            if getattr(model, "id", None) != model_id:
                continue
            if require_enabled and not getattr(model, "enabled", True):
                continue
            priority = _key_priority(provider, secrets)
            if priority > best_priority:
                best = (provider, model)
                best_priority = priority
                if priority == 2:
                    # Highest possible priority; ties keep the first match.
                    return best
    return best


def preferred_model_routes(
    providers: Iterable[ProviderConfig],
    secrets: SecretStore | None = None,
    *,
    require_enabled: bool = True,
) -> list[tuple[ProviderConfig, Any]]:
    """Return one preferred ``(provider, model)`` per model id.

    Model ids keep their first-seen configuration order so listings/catalogs
    built from this stay stable, while each model's metadata comes from the
    provider that :func:`preferred_model_provider` would route it to.
    """
    available = [
        provider
        for provider in providers
        if not require_enabled or getattr(provider, "enabled", True)
    ]
    model_ids: list[str] = []
    seen: set[str] = set()
    for provider in available:
        for model in getattr(provider, "models", ()) or ():
            if require_enabled and not getattr(model, "enabled", True):
                continue
            model_id = getattr(model, "id", None)
            if not model_id or model_id in seen:
                continue
            seen.add(model_id)
            model_ids.append(model_id)
    routes: list[tuple[ProviderConfig, Any]] = []
    for model_id in model_ids:
        picked = preferred_model_provider(
            available, model_id, secrets, require_enabled=require_enabled
        )
        if picked is not None:
            routes.append(picked)
    return routes


class ProviderRouter:
    """Select the enabled provider that serves an exact model id.

    When several providers serve the same model (for example a keyless built-in
    default plus a user-added keyed provider), the keyed provider wins; see
    :func:`preferred_model_provider`.
    """

    def __init__(
        self,
        store: SettingsStore,
        secrets: SecretStore,
        user_agent: str = "budian-harness/1.0",
        timeout: float = 600,
        client: Any = None,
    ) -> None:
        self.store = store
        self.secrets = secrets
        self.user_agent = user_agent
        self.timeout = timeout
        # 审计 A4：每个模型请求都新建 AsyncClient 等于每步重做一次 TCP+TLS 握手。
        # 路由持有按事件循环区分的连接池，所有适配器共用；app 关停时 aclose()。
        self._client_override = client
        self._clients: dict[int, tuple[Any, Any]] = {}
        # OpenCode Go 适配器持有目录缓存；按配置键复用，避免每个请求都新建
        # ModelCatalog 后重新请求 /v1/models。条目持有 client 引用，避免 id 复用。
        self._go_providers: OrderedDict[
            tuple[Any, ...], tuple[Any, OpenCodeGoProvider]
        ] = OrderedDict()
        self._go_providers_lock = threading.Lock()

    def _shared_client(self) -> Any:
        """Return the pooled client for the running loop, or None outside async.

        ``resolve`` is synchronous and also used by tests without a loop; in that
        case adapters keep their previous behaviour and create their own client.
        """

        if self._client_override is not None:
            return self._client_override
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        key = id(loop)
        entry = self._clients.get(key)
        if entry is not None and entry[0] is loop and not loop.is_closed():
            return entry[1]
        import httpx  # deferred: router construction must stay cold-start friendly

        client = httpx.AsyncClient(
            timeout=None,  # per-request timeout is set by the adapters
            limits=httpx.Limits(
                max_connections=32,
                max_keepalive_connections=16,
                keepalive_expiry=90.0,
            ),
            follow_redirects=False,
        )
        self._clients[key] = (loop, client)
        return client

    async def aclose(self) -> None:
        """Close every pooled client (app shutdown / tests)."""

        with self._go_providers_lock:
            self._go_providers.clear()
        clients = list(self._clients.values())
        self._clients.clear()
        for _loop, client in clients:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - best-effort cleanup
                pass

    def resolve(self, model_id: str) -> Route:
        if not isinstance(model_id, str) or not model_id.strip():
            raise RouterError("model id must be a non-empty string")

        provider, model = self._find_route(model_id)
        api_key = self._api_key(provider)
        protocol = model.protocol or provider.protocol
        adapter = self._build_adapter(provider, protocol, api_key, model)
        return Route(
            model_id=model_id,
            provider_id=provider.id,
            protocol=protocol,
            base_url=provider.base_url,
            adapter=adapter,
        )

    def output_limit(self, model_id: str) -> int | None:
        """Configured output token ceiling for a model, if any (P2-06)."""
        candidate = preferred_model_provider(
            self.store.list_providers(), model_id, self.secrets
        )
        return candidate[1].output if candidate is not None else None

    def _find_route(self, model_id: str):
        candidate = preferred_model_provider(
            self.store.list_providers(), model_id, self.secrets
        )
        if candidate is None:
            raise RouterError(f"No enabled provider serves model: {model_id}")
        return candidate

    def _api_key(self, provider: ProviderConfig) -> str:
        ref = provider.api_key_ref
        if not ref:
            raise RouterError(
                f"provider {provider.id!r} has no API key reference configured"
            )
        key = self.secrets.get(ref)
        if not key:
            raise RouterError(
                f"API key for provider {provider.id!r} is not configured"
            )
        return key

    def _build_adapter(
        self,
        provider: ProviderConfig,
        protocol: str,
        api_key: str,
        model: Any = None,
    ) -> Provider:
        parsed = urlsplit(provider.base_url)
        base_path = parsed.path.rstrip("/")
        client = self._shared_client()
        # 没有事件循环时（同步调用/测试）不注入 client，保持适配器自建。
        extra = {"client": client} if client is not None else {}
        if is_opencode_go_base_url(provider.base_url):
            declared = getattr(model, "effort_field", None)
            go_effort = effective_effort_field(
                provider.base_url, protocol, declared
            ) or "reasoning_effort"
            return self._open_code_go_adapter(
                provider=provider,
                protocol=protocol,
                api_key=api_key,
                effort_field=go_effort,
                client=client,
            )
        if protocol == "openai-chat":
            return self._build_openai_chat(
                provider, api_key, client, base_path, model
            )

        if protocol == "anthropic-messages":
            # 通用 Anthropic 兼容端点（如 MiniMax M Plan 的 /anthropic）按官方 Base URL
            # 语义追加 /v1/messages；Base URL 已含 /v1 时只追加 /messages。
            # OpenCode Go 网关在上面的分支已单独处理，不走这里。
            messages_path = "/messages" if base_path.endswith("/v1") else "/v1/messages"
            return AnthropicMessagesProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
                messages_path=messages_path,
                **extra,
            )

        if protocol == "openai-responses":
            responses_path = "/responses" if base_path.endswith("/v1") else "/v1/responses"
            return OpenAIResponsesProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
                responses_path=responses_path,
                **extra,
            )

        raise RouterError(
            f"unsupported protocol {protocol!r} "
            f"for provider {provider.id!r}"
        )

    _GO_PROVIDER_CACHE_LIMIT = 32

    def _open_code_go_adapter(
        self,
        *,
        provider: ProviderConfig,
        protocol: str,
        api_key: str,
        effort_field: str,
        client: Any,
    ) -> OpenCodeGoProvider:
        """Return the cached Go adapter for this exact configuration.

        Keying on every field that affects requests (including the full API
        key and raw base URL) keeps rotations and endpoint changes from
        reusing a stale catalog/credential.  Entries also pin the client so an
        id reuse cannot alias another event loop's connection pool.
        """

        key = (
            provider.base_url,
            api_key,
            self.user_agent,
            self.timeout,
            protocol,
            effort_field,
            id(client) if client is not None else None,
        )
        with self._go_providers_lock:
            entry = self._go_providers.get(key)
            if entry is not None and entry[0] is client:
                self._go_providers.move_to_end(key)
                return entry[1]
            extra = {"client": client} if client is not None else {}
            adapter = OpenCodeGoProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
                effort_field=effort_field,
                **extra,
            )
            self._go_providers[key] = (client, adapter)
            while len(self._go_providers) > self._GO_PROVIDER_CACHE_LIMIT:
                self._go_providers.popitem(last=False)
            return adapter

    def _build_openai_chat(
        self,
        provider: ProviderConfig,
        api_key: str,
        client: Any = None,
        base_path: str = "",
        model: Any = None,
    ) -> OpenAIChatProvider:
        extra = {"client": client} if client is not None else {}
        declared = getattr(model, "effort_field", None)
        protocol = getattr(model, "protocol", None) or provider.protocol
        effort_field = effective_effort_field(
            provider.base_url, protocol, declared
        )
        if _is_deepseek(provider):
            return OpenAIChatProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
                chat_path="/chat/completions",
                effort_field=effort_field,
                extra_body={"thinking": {"type": "enabled"}},
                reasoning_passthrough=True,
                **extra,
            )

        # 通用 OpenAI 兼容端点：预设里的 Base URL 已带版本段（/v1、/api/paas/v4），
        # 只需追加 /chat/completions；只有裸主机名才补 /v1。
        chat_path = "/chat/completions" if base_path else "/v1/chat/completions"
        return OpenAIChatProvider(
            api_key=api_key,
            base_url=provider.base_url,
            user_agent=self.user_agent,
            timeout=self.timeout,
            chat_path=chat_path,
            effort_field=effort_field,
            **extra,
        )
