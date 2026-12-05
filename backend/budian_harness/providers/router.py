"""Resolve model ids to provider adapters backed by stored settings.

The router only constructs adapter objects.  It never performs a network
request; the runtime calls :meth:`Provider.stream` on the resolved adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from ..settings_store import ProviderConfig, SecretStore, SettingsStore
from .anthropic_messages import AnthropicMessagesProvider
from .base import Provider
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


class ProviderRouter:
    """Select the first enabled provider that serves an exact model id."""

    def __init__(
        self,
        store: SettingsStore,
        secrets: SecretStore,
        user_agent: str = "budian-harness/1.0",
        timeout: float = 600,
    ) -> None:
        self.store = store
        self.secrets = secrets
        self.user_agent = user_agent
        self.timeout = timeout

    def resolve(self, model_id: str) -> Route:
        if not isinstance(model_id, str) or not model_id.strip():
            raise RouterError("model id must be a non-empty string")

        provider, model = self._find_route(model_id)
        api_key = self._api_key(provider)
        protocol = model.protocol or provider.protocol
        adapter = self._build_adapter(provider, protocol, api_key)
        return Route(
            model_id=model_id,
            provider_id=provider.id,
            protocol=protocol,
            base_url=provider.base_url,
            adapter=adapter,
        )

    def output_limit(self, model_id: str) -> int | None:
        """Configured output token ceiling for a model, if any (P2-06)."""
        for provider in self.store.list_providers():
            if not provider.enabled:
                continue
            for model in provider.models:
                if model.id == model_id:
                    return model.output
        return None

    def _find_route(self, model_id: str):
        for provider in self.store.list_providers():
            if not provider.enabled:
                continue
            for model in provider.models:
                if model.id == model_id:
                    return provider, model
        raise RouterError(f"No enabled provider serves model: {model_id}")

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
        self, provider: ProviderConfig, protocol: str, api_key: str
    ) -> Provider:
        parsed = urlsplit(provider.base_url)
        if parsed.hostname == "opencode.ai" and parsed.path.rstrip("/") == "/inference/go":
            return OpenCodeGoProvider(api_key=api_key, base_url=provider.base_url, user_agent=self.user_agent, timeout=self.timeout)
        if protocol == "openai-chat":
            return self._build_openai_chat(provider, api_key)

        if protocol == "anthropic-messages":
            return AnthropicMessagesProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
            )

        if protocol == "openai-responses":
            return OpenAIResponsesProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
            )

        raise RouterError(
            f"unsupported protocol {protocol!r} "
            f"for provider {provider.id!r}"
        )

    def _build_openai_chat(
        self, provider: ProviderConfig, api_key: str
    ) -> OpenAIChatProvider:
        if _is_deepseek(provider):
            return OpenAIChatProvider(
                api_key=api_key,
                base_url=provider.base_url,
                user_agent=self.user_agent,
                timeout=self.timeout,
                chat_path="/chat/completions",
                effort_field="reasoning_effort",
                extra_body={"thinking": {"type": "enabled"}},
                reasoning_passthrough=True,
            )

        return OpenAIChatProvider(
            api_key=api_key,
            base_url=provider.base_url,
            user_agent=self.user_agent,
            timeout=self.timeout,
        )
