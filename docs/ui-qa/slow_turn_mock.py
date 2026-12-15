"""Throwaway mock server with a slow reasoning -> text -> tool -> text turn.

This is QA tooling for ``docs/ui-qa/zcode_parity_capture.py``. Run it only
against a temporary ``--data-dir`` (never the real backend runtime) and from
the backend directory so the package import works:

    cd backend
    PYTHONPATH=. python3 ../docs/ui-qa/slow_turn_mock.py \
        --data-dir /tmp/budian-ui-qa2 --host 127.0.0.1 --port 8820 --mock

Only the exact prompt "慢速界面测试" produces the deterministic
reasoning -> text -> tool -> text sequence. Other prompts use the stock mock
provider. The tool call is a read-only ``list_dir``.
"""
from __future__ import annotations

import asyncio

from budian_harness.main import main
from budian_harness.providers.base import Chunk
from budian_harness.providers.mock import MockProvider

_TRIGGER = "慢速界面测试"


async def _stream(self, request):
    last = self._last_turn(request)
    role = getattr(last, "role", None)
    content = getattr(last, "content", "")
    text = content if isinstance(content, str) else ""

    if role == "user" and _TRIGGER in text:
        for piece in (
            "先梳理一下这个任务需要确认哪些前提，",
            "再检查当前工作区是否具有可用文件。",
            "接下来准备调用一个只读工具来确认目录结构。",
        ):
            yield Chunk(type="reasoning", text=piece)
            await asyncio.sleep(0.35)
        yield Chunk(type="text", text="这是正文开始。")
        await asyncio.sleep(0.45)
        yield Chunk(
            type="tool_call",
            tool_call={
                "index": 0,
                "id": "call_ui_check",
                "type": "function",
                "function": {
                    "name": "list_dir",
                    "arguments": '{"path":"."}',
                },
            },
        )
        yield Chunk(type="done")
        return

    # Second provider turn after the list_dir tool result arrives.
    if role == "tool":
        pieces = (
            "工具结果之后继续回答。\n\n",
            "```python\n",
            "print('ui-check')\n",
            "```\n\n",
            "流式验证结束。",
        )
        for index, piece in enumerate(pieces):
            yield Chunk(type="text", text=piece)
            if index < len(pieces) - 1:
                await asyncio.sleep(0.35)
        yield Chunk(
            type="usage",
            usage={
                "prompt_tokens": 120,
                "completion_tokens": 32,
                "cost": 0.0,
                "billing_source": "mock",
            },
        )
        yield Chunk(type="done")
        return

    async for chunk in self._original_stream(request):
        yield chunk


MockProvider._original_stream = MockProvider.stream
MockProvider.stream = _stream


if __name__ == "__main__":
    main()
