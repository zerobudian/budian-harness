"""system 头部已冻结为纯静态段（前缀缓存友好，参照 Claude Code / Codex CLI /
OpenCode 的公开做法）：roster 不再进 system，改由每次请求末尾合成的
<context-reminder> user 消息携带（见 runtime.build_context_reminder）。"""
from __future__ import annotations

from pathlib import Path

from budian_harness.runtime import build_context_reminder, build_system_prompt


def _agents() -> list[dict]:
    return [
        {
            "agent_id": "ses_child_1",
            "name": "审计员",
            "description": "检查 PRD 覆盖",
            "permission": "read-only",
            "status": "running",
        },
        {
            "agent_id": "ses_child_2",
            "name": "实现员",
            "description": "写后端测试",
            "permission": "full",
            "status": "idle",
        },
    ]


def test_agent_roster_is_injected_into_context_reminder(tmp_path: Path):
    reminder = build_context_reminder(today="2026-12-06", agents=_agents())
    assert "<context-reminder>" in reminder and reminder.endswith("</context-reminder>")
    assert "当前日期：2026-12-06" in reminder
    assert "当前子代理" in reminder
    assert "主代理（你）" in reminder
    assert "审计员（运行中，只读）：检查 PRD 覆盖 [agent_id=ses_child_1]" in reminder
    assert "实现员（空闲，完全权限）：写后端测试 [agent_id=ses_child_2]" in reminder
    assert "spawn_agent" in reminder


def test_reminder_with_empty_roster_still_lists_main_agent(tmp_path: Path):
    reminder = build_context_reminder(today="2026-12-06", agents=[])
    assert "主代理（你）" in reminder
    assert "当前子代理（最多 8 个并行）：\n- 无" in reminder


def test_child_reminder_excludes_inactive_agents(tmp_path: Path):
    inactive_statuses = ("completed", "killed", "failed", "unknown")
    reminder = build_context_reminder(
        today="2026-12-06",
        agents=[
            {"agent_id": f"ses_{status}", "name": status, "status": status}
            for status in inactive_statuses
        ],
        is_child=True,
    )
    assert "主代理 [target=parent]" in reminder
    assert "spawn_agent" not in reminder
    assert "kill_agent" not in reminder
    assert all(f"agent_id=ses_{status}" not in reminder for status in inactive_statuses)


def test_system_prompt_is_frozen_static_segment(tmp_path: Path):
    """前缀缓存：system 字节稳定，且不再携带任何每请求变化的动态内容。"""
    first = build_system_prompt(tmp_path, model="m", effort="high")
    second = build_system_prompt(tmp_path, model="m", effort="high")
    assert first == second, "同状态两次构建 system 必须字节一致"
    assert "当前日期" not in first, "日期必须移出 system"
    assert "当前子代理" not in first, "roster 必须移出 system"


def test_deepseek_models_get_the_recency_note(tmp_path):
    prompt = build_system_prompt(tmp_path, model="deepseek-v4.1-flash")
    assert "知识时效（DeepSeek）" in prompt
    assert "优先使用搜索/抓取工具" in prompt
    assert "以用户的描述为准" in prompt


def test_other_models_do_not_get_the_deepseek_note(tmp_path):
    for model in ("glm-5.3", "kimi-k3.1-pro", "claude-haiku-5-5", None):
        prompt = build_system_prompt(tmp_path, model=model)
        assert "知识时效（DeepSeek）" not in prompt, model


def test_deepseek_note_survives_ultra_and_child_prompts(tmp_path):
    ultra = build_system_prompt(tmp_path, model="DeepSeek-V4", ultra=True)
    child = build_system_prompt(
        tmp_path, model="deepseek-v4.1-flash",
        agent_name="审计员", parent_session_id="ses_parent",
    )
    assert "知识时效（DeepSeek）" in ultra
    assert "知识时效（DeepSeek）" in child
