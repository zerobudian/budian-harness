from __future__ import annotations

from pathlib import Path

from budian_harness.runtime import build_system_prompt


def test_agent_roster_is_injected_into_system_prompt(tmp_path: Path):
    prompt = build_system_prompt(
        tmp_path,
        agents=[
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
        ],
    )
    assert "当前子代理" in prompt
    assert "主代理（你）" in prompt
    assert "审计员（运行中，只读）：检查 PRD 覆盖 [agent_id=ses_child_1]" in prompt
    assert "实现员（空闲，完全权限）：写后端测试 [agent_id=ses_child_2]" in prompt
    assert "spawn_agent" in prompt


def test_system_prompt_with_empty_roster_still_lists_main_agent(tmp_path: Path):
    prompt = build_system_prompt(tmp_path, agents=[])
    assert "主代理（你）" in prompt
    assert "当前子代理（最多 8 个并行）：\n- 无" in prompt


def test_child_system_prompt_excludes_inactive_agents(tmp_path: Path):
    inactive_statuses = ("completed", "killed", "failed", "unknown")
    prompt = build_system_prompt(
        tmp_path,
        agent_name="审计员",
        agent_permission="read-only",
        parent_session_id="ses_parent",
        agents=[
            {"agent_id": f"ses_{status}", "name": status, "status": status}
            for status in inactive_statuses
        ],
    )
    assert "主代理 [target=parent]" in prompt
    assert "spawn_agent" not in prompt
    assert "kill_agent" not in prompt
    assert all(f"agent_id=ses_{status}" not in prompt for status in inactive_statuses)
