"""usage 合并口径：SSE 的累计快照不能相加（审计 2026-12-14）。

真实缺陷：Anthropic 在 message_start 与 message_delta 各发一次**累计** usage，
runtime 的处理是「到账即并入 total」，于是 prompt_tokens 被算成两倍
（实测 4500 → 9000、completion 200 → 201、total 4700 → 9201）。
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.runtime import Runtime


def _merge():
    return Runtime._merge_usage


def test_cumulative_snapshots_are_not_summed():
    total: dict = {}
    applied: dict = {}
    merge = _merge()
    merge(total, {"prompt_tokens": 4500, "completion_tokens": 1, "total_tokens": 4501}, applied)
    merge(total, {"prompt_tokens": 4500, "completion_tokens": 200, "total_tokens": 4700}, applied)
    assert total["prompt_tokens"] == 4500
    assert total["completion_tokens"] == 200
    assert total["total_tokens"] == 4700


def test_multiple_steps_still_accumulate():
    total: dict = {}
    merge = _merge()
    merge(total, {"prompt_tokens": 100, "completion_tokens": 10}, {})
    merge(total, {"prompt_tokens": 200, "completion_tokens": 20}, {})
    assert total["prompt_tokens"] == 300
    assert total["completion_tokens"] == 30


def test_nested_details_are_not_double_counted():
    total: dict = {}
    applied: dict = {}
    merge = _merge()
    first = {
        "prompt_tokens": 4500,
        "prompt_tokens_details": {"cached_tokens": 3000},
        "completion_tokens_details": {"reasoning_tokens": 40},
    }
    second = {
        "prompt_tokens": 4500,
        "prompt_tokens_details": {"cached_tokens": 3000},
        "completion_tokens_details": {"reasoning_tokens": 40},
    }
    merge(total, first, applied)
    merge(total, second, applied)
    assert total["prompt_tokens_details"]["cached_tokens"] == 3000
    assert total["completion_tokens_details"]["reasoning_tokens"] == 40


def test_growth_within_a_step_counts_only_the_delta():
    total: dict = {}
    applied: dict = {}
    merge = _merge()
    merge(total, {"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 20}}, applied)
    merge(total, {"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 60}}, applied)
    assert total["prompt_tokens_details"]["cached_tokens"] == 60


def test_non_numeric_usage_is_ignored():
    total: dict = {}
    merge = _merge()
    merge(total, {"prompt_tokens": None, "completion_tokens": "12", "total_tokens": True}, {})
    assert total == {}


class _Response:
    status_code = 200

    def __init__(self, lines):
        self._lines = lines

    async def aread(self):
        return b""

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Client:
    def __init__(self, lines):
        self._lines = lines

    def stream(self, *args, **kwargs):
        return _Response(self._lines)


SSE = [
    "event: message_start",
    'data: {"type":"message_start","message":{"id":"m1","usage":{"input_tokens":1000,'
    '"cache_creation_input_tokens":500,"cache_read_input_tokens":3000,"output_tokens":1}}}',
    "event: content_block_start",
    'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}',
    "event: content_block_delta",
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"hi"}}',
    "event: content_block_stop",
    'data: {"type":"content_block_stop","index":0}',
    "event: message_delta",
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":200}}',
    "event: message_stop",
    'data: {"type":"message_stop"}',
]


def test_anthropic_run_reports_usage_once(tmp_path: Path):
    """端到端：run.completed 里的 usage 必须是 4500/200/4700，不是翻倍值。"""
    provider = AnthropicMessagesProvider(api_key="k", client=_Client(SSE))
    settings = Settings(
        data_dir=tmp_path / "data", provider="mock", serve_ui=False,
        retry_delay=0, approval_timeout=5,
    )
    app = create_app(settings, provider=provider)
    with TestClient(app) as client:
        session = client.post("/api/sessions", json={
            "title": "a", "workspace": str(tmp_path), "mode": "full"}).json()
        client.post(f"/api/sessions/{session['id']}/messages", json={"text": "hi"})
        completed = None
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            for event in client.get(f"/api/sessions/{session['id']}/events").json()["events"]:
                if event["type"] == "run.completed":
                    completed = event
            if completed:
                break
            time.sleep(0.02)
    assert completed is not None
    usage = completed["data"]["usage"]
    assert usage["prompt_tokens"] == 4500, usage
    assert usage["completion_tokens"] == 200, usage
    assert usage["total_tokens"] == 4700, usage
    assert usage["prompt_tokens_details"]["cached_tokens"] == 3000, usage
