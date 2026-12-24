from __future__ import annotations

import asyncio
import hashlib
import threading
import time
import weakref
from typing import Any

from .effort import is_opencode_go_base_url

PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek-v4.1-flash",
        "name": "DeepSeek V4.1 Flash",
        "provider": "opencode-go",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_000_000,
        "economy_context": False,
        "output": 384_000,
        "input_modalities": ["text", "image", "video"],
        "efforts": ["low", "high", "max"],
        "tools": True,
        "source": "preset",
    },
    {
        "id": "glm-5.3",
        "name": "GLM-5.3",
        "provider": "opencode-go",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_000_000,
        "economy_context": False,
        "output": 131_072,
        # 用户 2026-12-17 确认：GLM-5.3 不支持图片理解，GLM-5.4 才支持。
        # 原生搜索仍不开启：实测 Go 网关会静默忽略 deepseek_web_search 服务端工具
        # （无 tool_calls / 无 server_tool_use），开启只会让模型误以为能联网。
        "input_modalities": ["text"],
        "efforts": ["low", "high", "max"],
        "tools": True,
        "source": "preset",
    },
    {
        "id": "glm-5.4",
        "name": "GLM-5.4",
        "provider": "opencode-go",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_048_576,
        "economy_context": False,
        "output": 131_072,
        "input_modalities": ["text", "image"],
        "efforts": ["low", "high", "max"],
        "tools": True,
        "source": "preset",
    },
    {
        "id": "minimax-m4",
        "name": "MiniMax M4",
        "provider": "opencode-go",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_000_000,
        "economy_context": False,
        "output": 524_288,
        "input_modalities": ["text", "image"],
        "efforts": ["low", "medium", "high", "xhigh", "max"],
        "tools": True,
        "source": "preset",
    },
    {
        "id": "kimi-k3.1-pro",
        "name": "Kimi K3.1 Pro",
        "provider": "opencode-go",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_048_576,
        "economy_context": False,
        "output": 1_048_576,
        "input_modalities": ["text", "image", "video"],
        "efforts": ["low", "high", "max"],
        "tools": True,
        "source": "preset",
    },
    {
        "id": "claude-haiku-5-5",
        "name": "Claude Haiku 5.5",
        "provider": "opencode-go",
        "protocol": "messages",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_000_000,
        "economy_context": False,
        "output": 128_000,
        "input_modalities": ["text", "image", "pdf"],
        "efforts": ["low", "medium", "high", "xhigh", "max"],
        "tools": True,
        "source": "preset",
    },
    {
        "id": "gpt-6-luna",
        "name": "GPT-6 Luna",
        "provider": "opencode-go",
        "protocol": "responses",
        "base_url": "https://opencode.ai/inference/go",
        "context": 1_050_000,
        "economy_context": False,
        "output": 128_000,
        "input_modalities": ["text", "image"],
        "efforts": ["none", "low", "medium", "high", "xhigh", "max"],
        "tools": True,
        "source": "preset",
    },
]

DEEPSEEK_PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek-flash",
        "name": "DeepSeek V4.1 Flash",
        "provider": "deepseek",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://api.deepseek.com",
        "context": 1_048_576,
        "economy_context": False,
        "output": 393_216,
        "input_modalities": ["text", "image", "video"],
        "efforts": ["low", "high", "max"],
        "default_effort": "high",
        "native_search": True,
        "tools": True,
        "source": "preset",
    },
]


def preset_models() -> list[dict[str, Any]]:
    return [dict(model) for model in PRESETS]


def deepseek_preset_models() -> list[dict[str, Any]]:
    return [dict(model) for model in DEEPSEEK_PRESETS]


def _first_api(record: dict[str, Any]) -> tuple[str, str] | None:
    api = record.get("api")
    if not isinstance(api, dict) or not api:
        return None
    for protocol, entry in api.items():
        if protocol in {"chat-completions", "responses", "messages"} and isinstance(entry, dict) and isinstance(entry.get("base_url"), str):
            return protocol, entry["base_url"]
    return None


def normalize_live_model(record: dict[str, Any]) -> dict[str, Any] | None:
    model_id = record.get("id")
    if not isinstance(model_id, str) or not model_id:
        return None
    api = _first_api(record)
    if api is None:
        return None
    protocol, base_url = api
    limit = record.get("limit") if isinstance(record.get("limit"), dict) else {}
    modalities = record.get("modalities") if isinstance(record.get("modalities"), dict) else {}
    capabilities = record.get("capabilities") if isinstance(record.get("capabilities"), dict) else {}
    reasoning = capabilities.get("reasoning") if isinstance(capabilities.get("reasoning"), dict) else {}
    tools = capabilities.get("tools") if isinstance(capabilities.get("tools"), dict) else {}
    return {
        "id": model_id,
        "name": record.get("name") or model_id,
        "provider": "opencode-go",
        "protocol": protocol,
        "effort_field": "reasoning_effort" if protocol == "chat-completions" else None,
        "base_url": base_url,
        "context": limit.get("context"),
        "economy_context": False,
        "output": limit.get("output"),
        "input_modalities": modalities.get("input") or ["text"],
        "efforts": reasoning.get("effort") or [],
        "tools": bool(tools.get("supported", True)),
        "go": record.get("go") or {},
        "source": "live",
    }


def normalize_deepseek_model(record: dict[str, Any]) -> dict[str, Any] | None:
    model_id = record.get("id")
    if not isinstance(model_id, str) or not model_id:
        return None
    effort = record.get("effort") if isinstance(record.get("effort"), dict) else {}
    return {
        "id": model_id,
        "name": record.get("name") or model_id,
        "provider": "deepseek",
        "protocol": "chat-completions",
        "effort_field": "reasoning_effort",
        "base_url": "https://api.deepseek.com",
        "context": record.get("context_window"),
        "economy_context": False,
        "output": record.get("max_output_tokens"),
        "input_modalities": record.get("input_modalities") or ["text"],
        "efforts": effort.get("supported_levels") or ["low", "high", "max"],
        "default_effort": effort.get("default_level"),
        "tools": True,
        "source": "live",
    }


def _cache_key_for(api_key: str) -> str:
    """Fingerprint the full credential without keeping the raw key around."""

    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


class _CacheCoordinator:
    """Per-event-loop single-flight lock + thread-safe cache state guard.

    The dict/set of cached models is only mutated without yielding to the
    event loop, so a thread lock is enough to keep a catalog shared across
    threads consistent; concurrent network refreshes on one loop are
    serialized by an ``asyncio.Lock`` scoped to that loop.
    """

    def __init__(self, ttl: float) -> None:
        self.ttl = ttl
        self._cached_at = 0.0
        self._cached: list[dict[str, Any]] | None = None
        self._cache_key: str | None = None
        self._state_lock = threading.Lock()
        self._loop_locks: weakref.WeakKeyDictionary[Any, asyncio.Lock] = (
            weakref.WeakKeyDictionary()
        )

    def cached_for(self, cache_key: str, now: float) -> list[dict[str, Any]] | None:
        with self._state_lock:
            if (
                self._cached is not None
                and self._cache_key == cache_key
                and now - self._cached_at < self.ttl
            ):
                return self._cached
            return None

    def stale_for(self, cache_key: str) -> list[dict[str, Any]] | None:
        """Return the last successful catalog for this key even after TTL expiry."""

        with self._state_lock:
            if self._cached is not None and self._cache_key == cache_key:
                return self._cached
            return None

    def store(self, cache_key: str, models: list[dict[str, Any]], now: float) -> None:
        with self._state_lock:
            self._cached = models
            self._cached_at = now
            self._cache_key = cache_key

    def request_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        with self._state_lock:
            lock = self._loop_locks.get(loop)
            if lock is None:
                lock = asyncio.Lock()
                self._loop_locks[loop] = lock
            return lock

    def clear(self) -> None:
        with self._state_lock:
            self._cached = None
            self._cached_at = 0.0
            self._cache_key = None


class ModelCatalog:
    def __init__(self, *, base_url: str, user_agent: str, ttl: float = 300):
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self._cache = _CacheCoordinator(ttl)

    @property
    def ttl(self) -> float:
        return self._cache.ttl

    @ttl.setter
    def ttl(self, value: float) -> None:
        self._cache.ttl = value

    @property
    def _cached_at(self) -> float:
        return self._cache._cached_at

    @property
    def _cached(self) -> list[dict[str, Any]] | None:
        return self._cache._cached

    @property
    def _cache_key(self) -> str | None:
        return self._cache._cache_key

    def _fallback(self) -> list[dict[str, Any]]:
        """Only the official Go endpoint may fall back to Go preset models."""

        return preset_models() if is_opencode_go_base_url(self.base_url) else []

    def _transient_fallback(
        self, cache_key: str
    ) -> tuple[list[dict[str, Any]], str]:
        """Prefer the last successful live catalog over preset metadata.

        A transient network failure must not turn a live-only model into
        "not found": retain the last successful catalog when available and
        otherwise mark the source as a fallback so callers can retry.
        """

        stale = self._cache.stale_for(cache_key)
        if stale is not None:
            return stale, "stale-live"
        return self._fallback(), "preset-fallback"

    async def list_models(
        self,
        *,
        api_key: str | None,
        force: bool = False,
    ) -> tuple[list[dict[str, Any]], str]:
        if not api_key:
            return self._fallback(), "preset"

        cache_key = _cache_key_for(api_key)
        if not force:
            cached = self._cache.cached_for(cache_key, time.monotonic())
            if cached is not None:
                return cached, "live"

        async with self._cache.request_lock():
            now = time.monotonic()
            if not force:
                cached = self._cache.cached_for(cache_key, now)
                if cached is not None:
                    return cached, "live"

            headers = {"User-Agent": self.user_agent, "Authorization": f"Bearer {api_key}"}
            import httpx  # deferred: importing the catalog must not load the HTTP stack

            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.get(f"{self.base_url}/v1/models", headers=headers)
                    response.raise_for_status()
                    payload = response.json()
            except (httpx.HTTPError, ValueError):
                return self._transient_fallback(cache_key)

            records = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(records, list):
                return self._transient_fallback(cache_key)
            models = [normalized for record in records if isinstance(record, dict)
                      if (normalized := normalize_live_model(record)) is not None]
            if not models:
                return self._transient_fallback(cache_key)
            self._cache.store(cache_key, models, now)
            return models, "live"


class DeepSeekCatalog:
    def __init__(self, *, base_url: str, user_agent: str, ttl: float = 300):
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self._cache = _CacheCoordinator(ttl)

    @property
    def ttl(self) -> float:
        return self._cache.ttl

    @ttl.setter
    def ttl(self, value: float) -> None:
        self._cache.ttl = value

    @property
    def _cached_at(self) -> float:
        return self._cache._cached_at

    @property
    def _cached(self) -> list[dict[str, Any]] | None:
        return self._cache._cached

    @property
    def _cache_key(self) -> str | None:
        return self._cache._cache_key

    async def list_models(
        self,
        *,
        api_key: str | None,
        force: bool = False,
    ) -> tuple[list[dict[str, Any]], str]:
        if not api_key:
            return deepseek_preset_models(), "preset"

        cache_key = _cache_key_for(api_key)
        if not force:
            cached = self._cache.cached_for(cache_key, time.monotonic())
            if cached is not None:
                return cached, "live"

        async with self._cache.request_lock():
            now = time.monotonic()
            if not force:
                cached = self._cache.cached_for(cache_key, now)
                if cached is not None:
                    return cached, "live"

            headers = {"User-Agent": self.user_agent, "Authorization": f"Bearer {api_key}"}
            import httpx  # deferred: importing the catalog must not load the HTTP stack

            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.get(f"{self.base_url}/models", headers=headers)
                    response.raise_for_status()
                    payload = response.json()
            except (httpx.HTTPError, ValueError):
                return deepseek_preset_models(), "preset-fallback"

            records = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(records, list):
                return deepseek_preset_models(), "preset-fallback"
            models = [normalized for record in records if isinstance(record, dict)
                      if (normalized := normalize_deepseek_model(record)) is not None]
            if not models:
                return deepseek_preset_models(), "preset-fallback"
            self._cache.store(cache_key, models, now)
            return models, "live"
