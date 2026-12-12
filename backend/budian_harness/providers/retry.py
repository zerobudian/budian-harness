from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, AsyncIterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    import httpx

from .base import ChatRequest, Chunk, Provider, ProviderError


class RetryingProvider:
    """Retry only before the first chunk, so a partial answer is never duplicated.

    Handwritten PRD P12: network-caused API failures retry at most 5 times,
    five seconds apart. The initial HTTP request is included in that budget.
    """

    def __init__(self, inner: Provider, *, attempts: int = 5, delay: float = 5.0):
        self.inner = inner
        self.attempts = max(1, attempts)
        self.delay = max(0.0, delay)

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:
        import httpx  # deferred: only the retry path needs transport exceptions

        last_error: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            emitted = False
            try:
                async for chunk in self.inner.stream(request):
                    emitted = True
                    yield chunk
                return
            except ProviderError as exc:
                last_error = exc
                if emitted or not exc.retryable or attempt >= self.attempts:
                    raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if emitted or attempt >= self.attempts:
                    raise ProviderError(
                        f"network error after {attempt} attempt(s): {exc}",
                        retryable=True,
                    ) from exc
            if self.delay:
                await asyncio.sleep(self.delay)
        raise ProviderError(f"provider failed after {self.attempts} attempts: {last_error}", retryable=True)
