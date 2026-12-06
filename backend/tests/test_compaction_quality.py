"""Z-54（PRD:62 自述未验证 → 定量实测）：压缩率与恢复准确率。

构造带已知事实的合成历史（goal/plan/file.changed/30 对用户-助手标记句/
20 条 30KB 工具结果/思考时长），强制触发压缩，然后量化验收：
1. 压缩率：after_tokens 明显小于 before_tokens（阈值 0.6）；
2. 恢复准确率：永久保留区的全部用户/助手句子逐字保留（一个都不能少）；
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


def test_compaction_keeps_image_paths_and_recent_images():
    events = [
        {"id": f"u{i}", "type": "user.message", "data": {"text": f"turn {i}", "images": [f"/tmp/image-{i}.png"]}}
        for i in range(8)
    ]
    result = compact_events(events, context_limit=1, threshold=0.0, keep_recent_turns=2)
    assert result.triggered
    users = [m for m in result.messages if m["role"] == "user"]
    assert '[Image reference] "/tmp/image-0.png"' in users[0]["content"]
    assert "images" not in users[0]
    assert users[-1]["images"] == ["/tmp/image-7.png"]


def test_compaction_ratio_and_recovery_accuracy():
    result = compact_events(_history(), context_limit=40_000, threshold=0.85)
    assert result.triggered is True

    # --- 1) 压缩率 ---
    ratio = result.after_tokens / max(1, result.before_tokens)
    print(f"before={result.before_tokens} after={result.after_tokens} ratio={ratio:.3f}")
    assert ratio < 0.6, f"压缩率不足：ratio={ratio:.3f}"

    # --- 2) 恢复准确率：永久保留区逐字完整 ---
    projected = " ".join(str(m.get("content", "")) for m in result.messages)
    for index in range(TURNS):
        assert f"MARK-U-{index:02d}" in projected, f"用户第 {index} 轮句子丢失"
        assert f"MARK-A-{index:02d}" in projected, f"助手第 {index} 轮句子丢失"

    # --- 3) 摘要可回读关键事实 ---
    summary = result.summary
    assert "把压缩率做成可量化的验收项" in summary, "goal 文本未进摘要"
    assert "量化压缩率" in summary, "plan 项未进摘要"
    assert "app.py" in summary and "15" in summary and "3" in summary, "文件 +15/−3 未进摘要"
    assert "1200" in summary, "思考时长未进摘要"

    # --- 4) 截断结果带 trace 标记 ---
    truncated_outputs = [
        m for m in result.messages
        if m.get("role") == "tool" and "[trace:" in str(m.get("content", ""))
    ]
    assert truncated_outputs, "被截断的工具结果缺少 [trace:] 回读标记"


def test_compaction_keeps_recent_tool_results_full():
    """近 4 轮的工具结果不截断（保留窗口语义），只有更早的被压缩。"""
    events = _history()
    result = compact_events(events, context_limit=40_000, threshold=0.85)
    full_recent = [
        m for m in result.messages
        if m.get("role") == "tool" and "X" * 100 in str(m.get("content", ""))
    ]
    assert full_recent, "近窗口内的工具结果不应被截断"
