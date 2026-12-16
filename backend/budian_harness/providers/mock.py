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

    # 演示触发词：让离线 mock 也能跑通「主代理主动派子代理」的完整链路。
    DELEGATION_MARKER = "演示子代理"
    # 演示触发词：走通「向用户提问（多问题/选项/自补）」链路。
    QUESTION_MARKER = "演示提问"

    async def stream(self, request: ChatRequest) -> AsyncIterator[Chunk]:
        # The offline/demo provider cannot really rewrite a summary.  Echo the
        # deterministic trajectory digest instead so compaction remains useful
        # without a configured provider and tests keep a stable handoff.
        summary_digest = self._summary_digest(request)
        if summary_digest is not None:
            for index in range(0, len(summary_digest), 12):
                yield Chunk(type="text", text=summary_digest[index:index + 12])
            yield Chunk(type="usage", usage={
                "prompt_tokens": 0,
                "completion_tokens": max(1, len(summary_digest) // 4),
                "cost": 0.0,
                "billing_source": "mock",
            })
            yield Chunk(type="done")
            return
        last_message = self._last_turn(request)
        last = last_message.content if last_message is not None else ""
        if self._wants_question(last_message):
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_demo_question",
                "type": "function",
                "function": {
                    "name": "ask_user",
                    "arguments": (
                        '{"questions":[{"question":"演示：请选择一个方案",'
                        '"options":[{"label":"A 方案"},{"label":"B 方案"},{"label":"C 方案"}],'
                        '"allow_custom":true}]}'
                    ),
                },
            })
            yield Chunk(type="done")
            return
        if self._wants_delegation(last_message):
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": "call_demo_delegate",
                "type": "function",
                "function": {
                    "name": "spawn_agent",
                    "arguments": (
                        '{"name":"调研子代理","description":"演示：梳理工作区结构",'
                        '"prompt":"请汇报当前工作区根目录有哪些文件","permission":"read-only"}'
                    ),
                },
            })
            yield Chunk(type="done")
            return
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

    @staticmethod
    def _summary_digest(request: ChatRequest) -> str | None:
        system = "\n".join(
            str(message.content) for message in request.messages
            if message.role == "system"
        )
        if "You maintain the compaction summary for Budian Harness" not in system:
            return None
        user = "\n".join(
            str(message.content) for message in request.messages
            if message.role == "user"
        )
        marker = "## New trajectory digest (merge and rewrite with the previous summary)\n"
        if marker not in user:
            return ""
        digest = user.split(marker, 1)[1]
        return digest.split("\n\nOutput the complete rewritten handoff summary in English.", 1)[0].strip()

    def _last_turn(self, request: ChatRequest):
        """runtime 会在每次请求末尾追加合成的 <context-reminder> user 消息；
        它不是对话内容，选择「最后一条真实消息」时跳过它。"""
        for message in reversed(request.messages):
            content = getattr(message, "content", "")
            if (
                getattr(message, "role", None) == "user"
                and isinstance(content, str)
                and "<context-reminder>" in content
            ):
                continue
            return message
        return None

    def _wants_delegation(self, message: object) -> bool:
        """Only a fresh user turn triggers the demo; tool-result rounds do not."""
        role = getattr(message, "role", None)
        if role != "user":
            return False
        content = getattr(message, "content", "")
        text = content if isinstance(content, str) else ""
        return self.DELEGATION_MARKER in text

    def _wants_question(self, message: object) -> bool:
        role = getattr(message, "role", None)
        if role != "user":
            return False
        content = getattr(message, "content", "")
        text = content if isinstance(content, str) else ""
        return self.QUESTION_MARKER in text
