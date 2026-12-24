"""Route OpenCode Go requests using the current per-model API catalog."""
from __future__ import annotations

from dataclasses import replace
from typing import AsyncIterator
from urllib.parse import urlsplit

from .anthropic_messages import AnthropicMessagesProvider
from .base import ChatRequest, Chunk, ProviderError
from .catalog import ModelCatalog
from .openai_chat import OpenAIChatProvider
from .openai_responses import OpenAIResponsesProvider


class OpenCodeGoProvider:
    name = "opencode-go"

    def __init__(self, *, api_key: str | None, base_url: str, user_agent: str, timeout: float, effort_field: str = "reasoning_effort", client=None):
        self.api_key = api_key
        # 与 router 共用连接池；None 时由内层适配器自行创建（测试/独立用法）。
        self._client = client
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.timeout = timeout
        self.effort_field = effort_field
        self.catalog = ModelCatalog(base_url=self.base_url, user_agent=user_agent)

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:
        models, source = await self.catalog.list_models(api_key=self.api_key)
        model = next((item for item in models if item.get("id") == request.model), None)
        if model is None:
            if source in {"preset-fallback", "stale-live"}:
                # The live catalog could not be fetched (or is stale after a
                # transient failure).  A live-only model may exist upstream, so
                # this is not a permanent "model not found" result.
                raise ProviderError(
                    f"OpenCode Go catalog temporarily unavailable; model "
                    f"{request.model} was not in the cached/fallback catalog",
                    retryable=True,
                )
            raise ProviderError(f"model not found in OpenCode Go catalog: {request.model}")
        efforts = model.get("efforts") or []
        if request.effort and efforts and request.effort not in efforts:
            raise ProviderError(f"unsupported effort for model {request.model}: {request.effort}")
        if not efforts and request.effort:
            request = replace(request, effort=None)
        protocol = model.get("protocol")
        live = model.get("source") == "live"
        base = model.get("base_url") if live else self.base_url
        expected, actual = urlsplit(self.base_url), urlsplit(base or "")
        if (expected.scheme, expected.netloc) != (actual.scheme, actual.netloc):
            raise ProviderError("catalog API endpoint is not on the configured OpenCode host")
        common = dict(api_key=self.api_key, base_url=base, user_agent=self.user_agent, timeout=self.timeout)
        # 只有真正持有连接池时才注入，避免覆盖调用方/测试传进来的 client。
        if self._client is not None:
            common["client"] = self._client
        if protocol == "chat-completions":
            adapter = OpenAIChatProvider(**common, chat_path="/chat/completions" if live else "/openai/v1/chat/completions", effort_field=self.effort_field)
        elif protocol == "responses":
            adapter = OpenAIResponsesProvider(**common, responses_path="/responses" if live else "/openai/v1/responses")
        elif protocol == "messages":
            adapter = AnthropicMessagesProvider(**common, messages_path="/messages" if live else "/anthropic/v1/messages", bearer_auth=True)
        else:
            raise ProviderError(f"unsupported OpenCode Go protocol: {protocol}")
        async for chunk in adapter.stream(request):
            yield chunk
