"""PRD §4「永久保留区」：旧用户/助手消息原文留在事件库，摘要只留 trace。

实现口径（用户要求）：旧 user.message / assistant.message 不再永久注入摘要原文，
每个消息保留可回读的 trace 指针，原文只在事件库与最近保留轮次中；goal/plan/file.changed
不进消息投影，但其关键字段固定写进确定性摘要（被压掉的只有 patch 全文等大字段）。
这些事件的 id 通过 CompactionResult.permanent_event_ids 暴露，摘要头部也写明规模，便于核对。
"""
from __future__ import annotations

from budian_harness.context import compact_events


def _events():
    events = [{"id": "u1", "type": "user.message", "data": {"text": "第一问"}},
              {"id": "a1", "type": "assistant.message", "data": {"text": "第一答"}},
              {"id": "g1", "type": "goal.updated", "data": {"goal_id": "g", "text": "目标", "status": "active"}},
              {"id": "p1", "type": "plan.updated", "data": {"items": [{"id": "p1", "text": "步骤", "status": "pending"}]}},
              {"id": "f1", "type": "file.changed", "data": {"path": "app.py", "added": 15, "removed": 3}}]
    for index in range(6):
        events.append({"id": f"t{index}", "type": "tool.result",
                       "data": {"tool_call_id": f"c{index}", "content": "X" * 4000}})
        events.append({"id": f"u{index}", "type": "user.message", "data": {"text": f"追问 {index}"}})
        events.append({"id": f"a2{index}", "type": "assistant.message", "data": {"text": f"回 {index}"}})
    return events


def test_messages_are_permanent_and_stay_verbatim():
    result = compact_events(_events(), context_limit=2_000, threshold=0.85)
    assert result.triggered is True
    permanent = set(result.permanent_event_ids)
    assert {"u1", "a1"} <= permanent
    # 新上下文机制：旧消息折进摘要，最近 4 轮原文保留；原始事件永不删除
    # （permanent_event_ids 仍完整）。
    assert [
        message["content"] for message in result.messages
        if message["role"] in {"user", "assistant"} and message["content"]
    ] == [
        "追问 2", "回 2", "追问 3", "回 3", "追问 4", "回 4", "追问 5", "回 5",
    ]
    assert "第一问" not in result.summary
    assert "第一答" not in result.summary
    assert "[trace:u1]" in result.summary
    assert "[trace:a1]" in result.summary


def test_summary_declares_zone_sizes():
    result = compact_events(_events(), context_limit=2_000, threshold=0.85)
    assert "permanent_zone=" in result.summary
    assert "pinned_in_summary=" in result.summary
    # goal/plan/file 的关键字段仍在摘要里
    assert "## Current task and remaining work" in result.summary
    assert "目标" in result.summary
    assert "步骤" in result.summary
    assert "## Files changed" in result.summary
    assert "app.py" in result.summary


def test_zone_is_reported_even_when_compaction_does_not_fire():
    """永久区是投影的固有属性，与是否触发压缩无关。"""
    result = compact_events(_events()[:3], context_limit=10_000_000, threshold=0.85)
    assert result.triggered is False
    assert result.permanent_event_ids == ["u1", "a1"]
    assert result.summary == ""
