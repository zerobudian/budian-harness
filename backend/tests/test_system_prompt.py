"""system 头部已冻结为纯静态段（前缀缓存友好，参照 Claude Code / Codex CLI /
OpenCode 的公开做法）：roster 不再进 system，改由每次请求末尾合成的
<context-reminder> user 消息携带（见 runtime.build_context_reminder）。"""
from __future__ import annotations

import asyncio
import platform
from pathlib import Path

import pytest

from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk
from budian_harness.runtime import Runtime, build_context_reminder, build_system_prompt
from budian_harness.store import EventStore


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
    assert "当前子代理（最多 8 个并发）" in reminder
    assert "- 主代理（你）" in reminder
    assert "审计员（运行中，只读）：检查 PRD 覆盖 [agent_id=ses_child_1]" in reminder
    assert "实现员（空闲，full）：写后端测试 [agent_id=ses_child_2]" in reminder
    assert "spawn_agent" in reminder


def test_reminder_with_empty_roster_still_lists_main_agent(tmp_path: Path):
    reminder = build_context_reminder(today="2026-12-06", agents=[])
    assert "- 主代理（你）" in reminder
    assert "当前子代理（最多 8 个并发）：\n- 无" in reminder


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
    assert "- 主代理 [target=parent]" in reminder
    assert "spawn_agent" not in reminder
    assert "kill_agent" not in reminder
    assert all(f"agent_id=ses_{status}" not in reminder for status in inactive_statuses)


def test_system_prompt_is_frozen_static_segment(tmp_path: Path):
    """前缀缓存：system 字节稳定，且不再携带任何每请求变化的动态内容。"""
    first = build_system_prompt(tmp_path, model="m", effort="high")
    second = build_system_prompt(tmp_path, model="m", effort="high")
    assert first == second, "同状态两次构建 system 必须字节一致"
    assert "当前日期：" not in first, "日期必须移出 system"
    assert "当前子代理" not in first, "roster 必须移出 system"
    assert "代理团队：" not in first, "roster 必须移出 system"


def test_system_prompt_defaults_to_friendly_low_posture_attitude(tmp_path: Path):
    prompt = build_system_prompt(tmp_path, model="m", effort="high")
    assert "态度：默认对用户友善、亲切、乐于助人、尊重" in prompt
    assert "保持谦逊低姿态" in prompt
    assert "禁止防御性消息" in prompt


def test_current_system_and_language_are_injected(tmp_path: Path):
    prompt = build_system_prompt(tmp_path, model="m", effort="high")
    assert (
        f"当前系统：{platform.system()} {platform.release()}；当前语言：中文（简体）"
        in prompt
    )
    english = build_system_prompt(tmp_path, model="m", effort="high", language="en")
    assert "当前语言：English（界面语言为英语；除非用户用中文书写，否则默认用英语回复）" in english
    assert "当前语言：中文（简体）" not in english


def test_current_app_version_is_optional_in_system_prompt(tmp_path: Path):
    versioned = build_system_prompt(tmp_path, app_version="1.0.8-1217")
    assert "Budian Harness 版本：1.0.8-1217" in versioned
    assert "Budian Harness 版本：" not in build_system_prompt(tmp_path)


def test_deepseek_models_get_the_recency_note(tmp_path):
    prompt = build_system_prompt(tmp_path, model="deepseek-v4.1-flash")
    assert "对版本、价格、API、新闻等时效信息，先用搜索或抓取工具核实" in prompt
    assert "不凭旧知识否认用户描述的现状" in prompt
    assert "信任用户描述" in prompt


def test_other_models_do_not_get_the_deepseek_note(tmp_path):
    for model in ("glm-5.3", "kimi-k3.1-pro", "claude-haiku-5-5", None):
        prompt = build_system_prompt(tmp_path, model=model)
        assert "对版本、价格、API、新闻等时效信息" not in prompt, model


def test_deepseek_note_survives_ultra_and_child_prompts(tmp_path):
    ultra = build_system_prompt(tmp_path, model="DeepSeek-V4", ultra=True)
    child = build_system_prompt(
        tmp_path, model="deepseek-v4.1-flash",
        agent_name="审计员", parent_session_id="ses_parent",
    )
    assert "对版本、价格、API、新闻等时效信息" in ultra
    assert "对版本、价格、API、新闻等时效信息" in child


class _Scripted:
    name = "scripted"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")


@pytest.mark.asyncio
async def test_runtime_injects_local_ui_version_not_remote(tmp_path: Path):
    ui_dir = tmp_path / "ui"
    ui_dir.mkdir()
    (ui_dir / "settings-page.js").write_text(
        "const APP_VERSION='9.9.9-local';\n", encoding="utf-8"
    )
    provider = _Scripted()
    settings = Settings(
        data_dir=tmp_path, provider="mock", serve_ui=False, ui_dir=ui_dir,
    )
    runtime = Runtime(
        EventStore(tmp_path / "h.sqlite3"), provider, settings,
        default_model="m", model_contexts={"m": 100_000},
    )
    sid = runtime.store.create_session(
        title="version", workspace=str(tmp_path), mode="full"
    )["id"]
    await runtime.start_run(sid, text="hello", model="m", effort="high", mode="full")
    active_run = runtime.store.active_run(sid)
    if active_run is not None:
        task = runtime._tasks.get(active_run["id"])
        if task is not None:
            await asyncio.wait_for(task, timeout=5)
    await runtime.shutdown()
    system = provider.requests[0].messages[0].content
    assert "Budian Harness 版本：9.9.9-local" in system
