"""Deterministic local mock: multi-round reasoning -> speech -> tool -> speech.

Usage (from repo root, only with a temporary data dir; never the real runtime):

    PYTHONPATH=backend python3 backend/tests/fixtures/run_ui_mock_multi_turn.py \
        --mock --host 127.0.0.1 --port 8823 --data-dir /tmp/budian-ui-verify-trace-8823

The trigger runs two list_dir/read_file tool rounds and emits three assistant
messages, so the UI must render three process segments separated by speech:

    thinking1 -> speech1 -> tool1+thinking2 -> speech2
              -> tool2+thinking3 -> speech3

All waits are constants and the responses are fixed strings, so 390/1280
browser observations are reproducible. This file is intentionally not named
test_* so pytest does not collect it.
"""

from __future__ import annotations

import asyncio

from budian_harness.main import main
from budian_harness.providers.base import Chunk
from budian_harness.providers.mock import MockProvider

_TRIGGER = "多轮界面测试"
_CALL_1 = "call_ui_multi_1"
_CALL_2 = "call_ui_multi_2"


def _triggered(request) -> bool:
    """Only sessions whose latest real user message carries the trigger run it."""
    for message in reversed(request.messages):
        role = getattr(message, "role", None)
        if role != "user":
            continue
        content = getattr(message, "content", "")
        if isinstance(content, str) and "<context-reminder>" in content:
            continue
        return isinstance(content, str) and _TRIGGER in content
    return False


def _tool_call_ids(request) -> set[str]:
    """Tool calls made in the current user turn, ignoring older turns' history."""
    ids: set[str] = set()
    for message in reversed(request.messages):
        role = getattr(message, "role", None)
        if role == "tool":
            ids.add(str(getattr(message, "tool_call_id", "")))
            continue
        if role != "user":
            continue
        content = getattr(message, "content", "")
        if isinstance(content, str) and "<context-reminder>" in content:
            continue
        break
    return ids


async def _stream(self, request):
    last = self._last_turn(request)
    role = getattr(last, "role", None)

    if _triggered(request) and role == "user":
        for piece in ("第一轮先确认任务边界，", "再列目录确认工作区内容。"):
            yield Chunk(type="reasoning", text=piece)
            await asyncio.sleep(0.3)
        yield Chunk(type="text", text="第一轮正文开始。")
        await asyncio.sleep(0.4)
        yield Chunk(type="tool_call", tool_call={
            "index": 0,
            "id": _CALL_1,
            "type": "function",
            "function": {"name": "list_dir", "arguments": '{"path":"."}'},
        })
        yield Chunk(type="done")
        return

    if _triggered(request) and role == "tool":
        tool_ids = _tool_call_ids(request)
        if _CALL_1 in tool_ids and _CALL_2 not in tool_ids:
            for piece in ("收到目录结果，", "准备读取 README 验证第二轮。"):
                yield Chunk(type="reasoning", text=piece)
                await asyncio.sleep(0.3)
            yield Chunk(type="text", text="第一轮工具后的正文。")
            await asyncio.sleep(0.4)
            yield Chunk(type="tool_call", tool_call={
                "index": 0,
                "id": _CALL_2,
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path":"README.md","limit":5}'},
            })
            yield Chunk(type="done")
            return
        if _CALL_2 in tool_ids:
            yield Chunk(type="reasoning", text="最后一次整理工具结果。")
            await asyncio.sleep(0.25)
            for index, piece in enumerate(
                ("第二轮工具后的正文。\n\n", "```text\n", "多轮验证结束。\n```\n\n", "可以继续发送下一条消息。")
            ):
                yield Chunk(type="text", text=piece)
                if index < 3:
                    await asyncio.sleep(0.3)
            yield Chunk(type="usage", usage={
                "prompt_tokens": 180,
                "completion_tokens": 48,
                "cost": 0.0,
                "billing_source": "mock",
            })
            yield Chunk(type="done")
            return

    async for chunk in self._original_stream(request):
        yield chunk


MockProvider._original_stream = MockProvider.stream
MockProvider.stream = _stream


if __name__ == "__main__":
    main()
