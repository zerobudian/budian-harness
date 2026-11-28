from __future__ import annotations

import asyncio
from typing import AsyncIterator

from .base import ChatRequest, Chunk


class MockProvider:
    """Deterministic offline provider used by tests and first-run demo."""

    name = "mock"

    def __init__(self, *, delay: float = 0.0, text: str | None = None):
        self.delay = delay
        self.text = text

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:
        last = request.messages[-1].content if request.messages else ""
        text = self.text or f"收到：{last}\n\n这是本地 mock 运行时的回复。配置 OpenCode Go Key 后会切换到真实模型。"
        if self.delay:
            await asyncio.sleep(self.delay)
        for index in range(0, len(text), 12):
            if self.delay and index:
                await asyncio.sleep(self.delay)
            yield Chunk(type="text", text=text[index:index + 12])
        yield Chunk(type="usage", usage={
            "prompt_tokens": max(1, sum(len(m.content) for m in request.messages) // 4),
            "completion_tokens": max(1, len(text) // 4),
            "cost": 0.0,
            "billing_source": "mock",
        })
        yield Chunk(type="done")
