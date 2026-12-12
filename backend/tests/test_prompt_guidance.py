from __future__ import annotations

from pathlib import Path

from budian_harness.prompt_guidance import ULTRA_MODE_TUNING, build_guidance
from budian_harness.runtime import build_system_prompt
from budian_harness.tools import agents as agent_tools


def test_default_prompt_teaches_proactive_delegation(tmp_path: Path):
    prompt = build_system_prompt(tmp_path, model="deepseek-v4.1-flash", effort="high")
    # 行为层（beta）：主动派发与主代理核对责任必须常驻
    assert "Ultra-Agents-Team" in prompt
    assert "主动派子代理" in prompt
    assert "一次最多同时运行 8 个子代理" in prompt
    assert "写范围必须不重叠" in prompt
    assert "继续推进其他工作，不要空等" in prompt
    assert "子代理的结论不等于事实" in prompt
    # 交付纪律
    assert "未验证" in prompt
    # 非 ultra 不注入 Ultra 调优全文
    assert "# Ultra Mode" not in prompt


def test_ultra_prompt_injects_full_tuning_and_model_note(tmp_path: Path):
    prompt = build_system_prompt(
        tmp_path, ultra=True, model="deepseek-v4.1-flash", effort="ultra"
    )
    assert "主动多智能体协作" in prompt
    assert "深度推理与执行" in prompt
    assert "主智能体职责" in prompt
    assert "质量控制" in prompt
    assert "任务终止条件" in prompt
    # 逐字调优文本的关键句
    assert "无须等待用户明确要求，主动创建和调度子智能体" in prompt
    assert "不得盲目信任子智能体的完成报告" in prompt
    assert "实际传输值：max" in prompt
    assert "Ultra 档表示最高投入" in prompt
    # 完整调优文本应原样包含
    assert ULTRA_MODE_TUNING in prompt


def test_child_prompt_is_task_scoped_and_cannot_spawn(tmp_path: Path):
    prompt = build_system_prompt(
        tmp_path,
        agent_name="审计员",
        agent_permission="read-only",
        parent_session_id="ses_parent",
    )
    assert "子代理职责" in prompt
    assert "不要启动新的子代理" in prompt
    # 用户 2026-12-05：子代理没有输入框，todo 清单是它的进度面板，必须明确教它用。
    assert "update_plan" in prompt and "todo" in prompt
    assert "主动派子代理" not in prompt
    assert "# Ultra Mode" not in prompt


def test_model_effort_guidance_maps_ultra_to_max(tmp_path: Path):
    guidance = build_guidance(model="kimi-k3.1-pro", effort="ultra")
    assert "当前模型：kimi-k3.1-pro" in guidance
    assert "实际传输值：max" in guidance
    assert "不是新的 API 参数字段" in guidance
    # 普通档位不出现 Ultra 说明
    guidance_high = build_guidance(model="kimi-k3.1-pro", effort="high")
    assert "Ultra 档表示最高投入" not in guidance_high
    assert "实际传输值：high" in guidance_high


def test_spawn_tool_description_states_when_to_delegate():
    spec = agent_tools.SpawnAgentTool.spec
    assert "主动使用时机" in spec.description
    assert "代码库探索" in spec.description
    assert "写范围不要重叠" in spec.description


# ---------------------------------------------------------------------------
# 运行时链路：系统提示必须真的进入模型请求（不只是函数单测）
# ---------------------------------------------------------------------------

import time

from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers.base import ChatRequest, Chunk


class _CapturingProvider:
    name = "capturing"

    def __init__(self):
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest):
        self.requests.append(request)
        yield Chunk(type="text", text="ok")
        yield Chunk(type="done")


def _client(tmp_path: Path, provider) -> TestClient:
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    return TestClient(create_app(settings, provider=provider))


def _wait_completed(client: TestClient, session_id: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = client.get(f"/api/sessions/{session_id}/events").json()["events"]
        if any(event["type"] == "run.completed" for event in events):
            return
        time.sleep(0.05)
    raise AssertionError("run did not complete")


def test_system_prompt_reaches_model_request_with_delegation_policy(tmp_path: Path):
    provider = _CapturingProvider()
    with _client(tmp_path, provider) as client:
        session = client.post("/api/sessions", json={"title": "prompt"}).json()
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"text": "帮我看看项目结构", "effort": "high"},
        )
        _wait_completed(client, session["id"])
    assert provider.requests, "model should have been called"
    system = provider.requests[0].messages[0]
    assert system.role == "system"
    assert "主动派子代理" in system.content
    assert "Ultra-Agents-Team" in system.content
    assert "# Ultra Mode" not in system.content


def test_ultra_effort_request_carries_full_ultra_tuning_and_max_transport(tmp_path: Path):
    provider = _CapturingProvider()
    with _client(tmp_path, provider) as client:
        session = client.post("/api/sessions", json={"title": "ultra"}).json()
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"text": "实现一个模块", "effort": "ultra"},
        )
        _wait_completed(client, session["id"])
    request = provider.requests[0]
    assert request.effort == "max", "ultra must be transported as the native top effort"
    system = request.messages[0]
    assert "主动多智能体协作" in system.content
    assert "不得盲目信任子智能体的完成报告" in system.content
    assert "实际传输值：max" in system.content


def test_standard_tiers_each_get_own_tuning():
    """用户 2026-12-05：调优不能只在 Ultra 生效；Low/Medium/High/Max 各有分档口径。"""
    from budian_harness.prompt_guidance import EFFORT_TUNING, build_guidance

    for effort, heading in [
        ("low", "档位执行期望（Low）"),
        ("medium", "档位执行期望（Medium）"),
        ("high", "档位执行期望（High）"),
        ("max", "档位执行期望（Max）"),
    ]:
        prompt = build_guidance(model="m", effort=effort)
        assert heading in prompt, f"{effort} 档缺少分档调优"
        assert "Ultra Mode" not in prompt
    assert set(EFFORT_TUNING) == {"none", "minimal", "low", "medium", "high", "max"}


def test_ultra_does_not_stack_tier_tuning():
    prompt = build_guidance(ultra=True, model="m", effort="ultra")
    assert "Ultra Mode" in prompt
    assert "档位执行期望" not in prompt  # Ultra 用原文全文，不叠加分档表


def test_children_do_not_get_tier_tuning():
    prompt = build_guidance(is_child=True, model="m", effort="high")
    assert "档位执行期望" not in prompt
    assert "子代理职责" in prompt




def test_base_behavior_engineering_disciplines():
    """吸收自工程纪律（AGENTS.md）：计划先行、何时问用户、失败熔断、根因优先。"""
    prompt = build_guidance(model="m", effort="low")
    for marker in ["定位根因", "做完怎么验证", "只在会改变方向", "连续失败两次"]:
        assert marker in prompt, marker


def test_agent_contract_is_injected_in_every_mode():
    from budian_harness.prompt_guidance import build_guidance

    for effort in (None, "low", "medium", "high", "max", "ultra"):
        text = build_guidance(effort=effort)
        assert "身份与目标" in text
        assert "目标与待办" in text
        assert "收尾" in text


def test_agent_contract_does_not_replace_ultra_verbatim_text():
    from budian_harness.prompt_guidance import ULTRA_MODE_TUNING, build_guidance

    ultra = build_guidance(ultra=True)
    assert ULTRA_MODE_TUNING in ultra
    assert "身份与目标" in ultra
    # 非 Ultra 档不得注入 Ultra 原文
    assert ULTRA_MODE_TUNING not in build_guidance(effort="high")


def test_child_agents_also_get_the_contract():
    from budian_harness.prompt_guidance import build_guidance

    child = build_guidance(is_child=True, effort="medium")
    assert "身份与目标" in child
    assert "子代理职责" in child
