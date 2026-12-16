from __future__ import annotations

import asyncio
import random
from typing import AsyncIterator

from .base import ChatRequest, Chunk, Provider, ProviderError


class RetryingProvider:
    """Retry until visible content is emitted, so a partial answer is not duplicated.

    Handwritten PRD P12: network-caused API failures retry at most 5 times,
    five seconds apart. The initial HTTP request is included in that budget.
    """

    def __init__(self, inner: Provider, *, attempts: int = 5, delay: float = 5.0):
        self.inner = inner
        self.attempts = max(1, attempts)
        self.delay = max(0.0, delay)

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:
        import httpx  # deferred: only the retry path needs transport exceptions

        for attempt in range(1, self.attempts + 1):
            emitted = False
            try:
                async for chunk in self.inner.stream(request):
                    # Usage snapshots and opaque provider state are not visible to
                    # the user; a stream that dies after message_start/usage-only
                    # can still be retried safely.
                    if chunk.type in {"text", "reasoning", "tool_call", "done"}:
                        emitted = True
                    yield chunk
                return
            except ProviderError as exc:
                if emitted or not exc.retryable or attempt >= self.attempts:
                    raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if emitted or attempt >= self.attempts:
                    detail = str(exc).strip()
                    message = f"network error after {attempt} attempt(s)"
                    if detail:
                        message = f"{message}: {detail}"
                    raise ProviderError(message, retryable=True) from exc
            # PRD P12 规定「最多 5 次、每次间隔 5 秒」，所以不做指数退避（会把等待
            # 从 20s 抬到 65s）；但加上 ±20% 抖动，避免大量客户端在过载时同步重试。
            if self.delay and attempt < self.attempts:
                jitter = 0.8 + 0.4 * random.random()
                await asyncio.sleep(self.delay * jitter)
        raise ProviderError(f"provider failed after {self.attempts} attempts", retryable=True)
