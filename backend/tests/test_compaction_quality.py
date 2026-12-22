"""压缩率与恢复准确率的高保真验收。

构造带已知事实的合成历史（goal/plan/file.changed/30 对用户-助手标记句/
20 条 30KB 工具结果/思考时长），强制触发压缩，然后量化验收：
1. 压缩率：after_tokens 明显小于 before_tokens（阈值 0.6）；
2. 恢复准确率：摘要保留旧消息 trace 与关键状态，最近 4 轮原文
   留在 messages（不重复塞进摘要）；
   goal/plan/文件 +N/−N/思考时长在摘要里可回读；
3. 被截断的工具结果带 [trace:] 可回读标记。
"""
from __future__ import annotations

from budian_harness.context import compact_events

TURNS = 30
TOOLS = 20
TOOL_CHARS = 30_000


def _history() -> list[dict]:
    events: list[dict] = [
        {"id": "u0", "type": "user.message", "data": {"text": "开始任务"}},
        {"id": "g1", "type": "goal.updated",
         "data": {"goal_id": "g", "text": "把压缩率做成可量化的验收项", "status": "active"}},
        {"id": "p1", "type": "plan.updated", "data": {"items": [
            {"id": "s1", "text": "构造合成历史", "status": "completed"},
            {"id": "s2", "text": "量化压缩率", "status": "in_progress"},
            {"id": "s3", "text": "验证恢复准确率", "status": "pending"},
        ]}},
        {"id": "f1", "type": "file.changed",
         "data": {"path": "app.py", "operation": "write", "plus": 15, "minus": 3}},
    ]
    for index in range(TURNS):
        events.append({"id": f"u{index + 1}", "type": "user.message",
                       "data": {"text": f"MARK-U-{index:02d} 第 {index} 轮指令"}})
        events.append({"id": f"a{index + 1}", "type": "assistant.message",
                       "data": {"text": f"MARK-A-{index:02d} 第 {index} 轮回答", "thinking_ms": 1200 + index}})
        if index < TOOLS:
            events.append({"id": f"t{index}", "type": "tool.result",
                           "data": {"tool_call_id": f"c{index}", "content": "X" * TOOL_CHARS}})
    return events


def test_compaction_keeps_image_paths_in_the_handoff():
    events = [
        {"id": f"u{i}", "type": "user.message", "data": {"text": f"turn {i}", "images": [f"/tmp/image-{i}.png"]}}
        for i in range(8)
    ]
    result = compact_events(events, context_limit=1, threshold=0.0)
    assert result.triggered
    # 最近 4 轮用户消息及其图片原样保留；更旧的图片只留路径，模型需要时可以 read_image。
    assert result.messages == [
        {"role": "user", "content": f"turn {i}", "images": [f"/tmp/image-{i}.png"]}
        for i in range(4, 8)
    ]
    for i in range(4, 8):
        assert f'[Image reference] "/tmp/image-{i}.png"' not in result.summary
    for i in range(4):
        assert f'[Image reference] "/tmp/image-{i}.png"' in result.summary


def test_compaction_ratio_and_recovery_accuracy():
    result = compact_events(_history(), context_limit=40_000, threshold=0.85)
    assert result.triggered is True

    # --- 1) 压缩率 ---
    ratio = result.after_tokens / max(1, result.before_tokens)
    print(f"before={result.before_tokens} after={result.after_tokens} ratio={ratio:.3f}")
    assert ratio < 0.6, f"压缩率不足：ratio={ratio:.3f}"

    # --- 2) 恢复准确率：旧消息只留 trace，最近 4 轮原文在 messages ---
    projected = result.summary
    recent_start = TURNS - 4
    for index in range(recent_start):
        assert f"MARK-U-{index:02d}" not in projected, f"旧用户第 {index} 轮原文不应永久注入摘要"
    for index in range(TURNS - 12, recent_start):
        assert f"MARK-A-{index:02d}" not in projected, f"旧助手第 {index} 轮原文不应永久注入摘要"
    for trace_id in ("u1", "u26", "a1", "a26"):
        assert f"[trace:{trace_id}]" in projected, trace_id
    contents = [str(message.get("content", "")) for message in result.messages]
    for index in range(recent_start, TURNS):
        assert f"MARK-U-{index:02d}" not in projected
        assert f"MARK-A-{index:02d}" not in projected
        assert any(
            content.startswith(f"MARK-U-{index:02d}") for content in contents
        ), f"最近用户第 {index} 轮未原样保留"
        assert any(
            content.startswith(f"MARK-A-{index:02d}") for content in contents
        ), f"最近助手第 {index} 轮未原样保留"

    # --- 3) 摘要可回读关键事实 ---
    summary = result.summary
    assert "把压缩率做成可量化的验收项" in summary, "goal 文本未进摘要"
    assert "量化压缩率" in summary, "plan 项未进摘要"
    assert "1. 构造合成历史" in summary, "plan 项未渲染为编号行"
    assert "2. 量化压缩率" in summary, "plan 项未渲染为编号行"
    assert "3. 验证恢复准确率" in summary, "plan 项未渲染为编号行"
    assert "data=" not in summary, "plan 退回了原始 JSON data= 兜底"
    assert "path=app.py" in summary and "+15 -3" in summary, "文件 +15/-3 未进摘要"
    assert "1200 ms" in summary, "思考时长未进摘要"

    # --- 4) 工具产出以摘要形式保留，并带 trace 回读标记 ---
    assert "[trace:" in result.summary, "工具产出缺少 [trace:] 回读标记"


def test_compaction_summarizes_large_tool_results_with_trace():
    """30KB 工具结果不再整段重放；最近 4 轮原文保留，旧结果只留可回读片段与 trace。"""
    events = _history()
    result = compact_events(events, context_limit=40_000, threshold=0.85)

    assert [message["role"] for message in result.messages] == ["user", "assistant"] * 4
    for offset, index in enumerate(range(TURNS - 4, TURNS)):
        assert str(result.messages[offset * 2]["content"]).startswith(
            f"MARK-U-{index:02d}"
        )
        assert str(result.messages[offset * 2 + 1]["content"]).startswith(
            f"MARK-A-{index:02d}"
        )
    # 只保留片段，不整段重放 30KB。
    assert "X" * 1000 not in result.summary
    assert len(result.summary) < 20_000
    assert "[trace:t0]" in result.summary
    assert "[trace:t19]" in result.summary


def test_summary_keeps_assistant_conclusion_but_not_large_metadata():
    """摘要保留结论/工具引用/思考时长，不重复倾倒 provider_state 等大字段。"""
    events = [
        {"id": "u1", "type": "user.message", "data": {"text": "任务"}},
        {
            "id": "a1",
            "type": "assistant.message",
            "data": {
                "text": "永久结论",
                "thinking_ms": 321,
                "tool_calls": [{
                    "id": "call_1",
                    "function": {"name": "read_file", "arguments": '{"path":"x"}'},
                }],
                "provider_state": {"anthropic": {"blocks": ["SECRET-STATE" * 500]}},
                "reasoning": "SECRET-REASONING" * 500,
                "usage": {"total_tokens": 99},
            },
        },
        {"id": "tr1", "type": "tool.result",
         "data": {"tool_call_id": "call_1", "content": "ok"}},
        {"id": "u2", "type": "user.message", "data": {"text": "继续"}},
    ]
    result = compact_events(
        events, context_limit=1, threshold=0.0, keep_recent_turns=1,
    )
    assert result.triggered is True
    summary = result.summary
    assert "永久结论" not in summary
    assert "[trace:a1]" in summary
    assert "call_1:read_file" in summary
    assert "thinking_ms=321" in summary
    assert "SECRET-STATE" not in summary
    assert "SECRET-REASONING" not in summary
    assert "total_tokens" not in summary
