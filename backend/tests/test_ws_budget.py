"""F-06：WS 订阅队列必须有字节预算。

审计实测：原实现只限 4000 个事件、不限字节，一个停滞读者可钉住
4000 × 2MB 工具结果 ≈ 8GB 内存（引擎 OOM 的已知诱因之一）。
修复后单订阅者预算 8MB：超出丢最旧并计数，sender 以 1013 关闭让客户端重连回放。
"""
from __future__ import annotations

import asyncio
import json

import pytest

from budian_harness.runtime import BudgetedEventQueue, EventBus


def _event(size_hint: int) -> dict:
    return {"type": "tool.result", "seq": 1, "data": {"content": "x" * size_hint}}


def _size(event: dict) -> int:
    return len(json.dumps(event, ensure_ascii=False, default=str))


def test_byte_budget_drops_oldest_and_counts():
    queue = BudgetedEventQueue(max_events=100, max_bytes=10_000)
    events = [_event(2_600) for _ in range(6)]  # 每条 ~2.6KB，6 条 ~15.7KB > 10KB
    for event in events:
        queue.put_budgeted(event, _size(event))
    assert queue.dropped_events >= 2, "超出预算必须丢最旧并如实计数"
    assert queue._bytes <= 10_000, f"钉住 {queue._bytes}B，预算失效"
    remaining = []
    while not queue.empty():
        remaining.append(queue.get_nowait())
    assert 0 < len(remaining) <= 4
    assert queue._bytes == 0  # 消费后记账归零


def test_oversized_single_event_is_dropped_whole():
    queue = BudgetedEventQueue(max_events=10, max_bytes=5_000)
    huge = _event(6_000)
    queue.put_budgeted(huge, _size(huge))
    assert queue.empty() and queue.dropped_events == 1


def test_consumer_contract_unchanged_and_accounting_survives_drain():
    queue = BudgetedEventQueue(max_events=100, max_bytes=10_000)
    small = {"type": "user.message", "data": {"text": "hello"}}
    for _ in range(5):
        queue.put_budgeted(small, _size(small))
    drained = [queue.get_nowait() for _ in range(5)]
    assert drained[0]["type"] == "user.message"  # 消费方拿到的仍是事件字典
    assert queue._bytes == 0
    # 账清零后再入队不误丢
    for _ in range(3):
        queue.put_budgeted(small, _size(small))
    assert queue.dropped_events == 0 and queue.qsize() == 3


def test_event_count_limit_still_drops_oldest():
    queue = BudgetedEventQueue(max_events=4, max_bytes=10_000_000)
    tiny = {"type": "delta", "data": {"text": "x"}}
    for index in range(8):
        queue.put_budgeted({"type": "delta", "data": {"text": f"x{index}"}}, _size(tiny))
    assert queue.qsize() == 4 and queue.dropped_events == 4


@pytest.mark.asyncio
async def test_bus_integration_budgets_stalled_subscriber():
    bus = EventBus()
    stalled = bus.subscribe("ses_stalled")
    active = bus.subscribe("ses_stalled")
    total = 0
    for _ in range(8):
        event = _event(1_200_000)  # 每条 ~1.2MB，8 条 ~9.6MB > 8MB 预算
        bus.publish("ses_stalled", event)
        total += _size(event)
    assert total > stalled._max_bytes  # 确实灌了超过预算的量
    assert stalled.dropped_events > 0, "停滞订阅者必须触发丢最旧"
    assert stalled._bytes <= stalled._max_bytes
    # 活跃消费者正常收到事件且是字典
    first = await asyncio.wait_for(active.get(), timeout=1)
    assert isinstance(first, dict)
    bus.unsubscribe("ses_stalled", stalled)
    bus.unsubscribe("ses_stalled", active)


@pytest.mark.asyncio
async def test_get_path_does_not_double_deduct():
    """红队 R2B HIGH 回归：asyncio.Queue.get() 内部调用被重写的 get_nowait()，
    若 get() 再扣一次会导致账面提前归零、字节预算静默绕过（手机 OOM 风险）。"""
    queue = BudgetedEventQueue(max_events=100, max_bytes=1000)
    for _ in range(10):
        queue.put_budgeted({"x": "y"}, 100)
    await queue.get()
    assert queue.qsize() == 9 and len(queue._sizes) == 9, "qsize 与 sizes 失同步"
    assert queue._bytes == 900, f"双扣残留：{queue._bytes}"
    for _ in range(5):
        await queue.get()
    assert queue.qsize() == len(queue._sizes) == 4
    assert queue._bytes == 400


@pytest.mark.asyncio
async def test_budget_actually_engages_after_partial_drain():
    """规模场景回归：部分消费后再灌满，预算必须真实拦截（修复前账面归零、dropped=0）。"""
    queue = BudgetedEventQueue(max_events=4000, max_bytes=8_000_000)
    for _ in range(2000):
        queue.put_budgeted({"e": 1}, 4_000)
    for _ in range(1000):
        await queue.get()
    assert queue.qsize() == len(queue._sizes) == 1000
    assert queue._bytes == 4_000_000
    for _ in range(2000):
        queue.put_budgeted({"e": 2}, 4_000)
    assert queue._bytes <= queue._max_bytes, "预算被绕过"
    assert queue.dropped_events > 0, "超预算未丢最旧"
    assert queue.qsize() == len(queue._sizes)
