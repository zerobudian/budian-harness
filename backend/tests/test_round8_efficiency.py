from __future__ import annotations

from pathlib import Path

from budian_harness.context import estimate_tokens
from budian_harness.prompt_guidance import build_guidance
from budian_harness.runtime import build_system_prompt


def test_prompt_guidance_budget_and_preserved_semantics(tmp_path: Path):
    guidance = build_guidance(model="deepseek-v4.1-flash", effort="medium")
    assert len(guidance) <= 3_200
    assert len(guidance.encode("utf-8")) <= 9_000
    assert estimate_tokens(guidance) <= 1_650

    system = build_system_prompt(
        tmp_path, model="deepseek-v4.1-flash", effort="medium"
    )
    assert len(system) <= 4_500
    assert len(system.encode("utf-8")) <= 10_000
    assert estimate_tokens(system) <= 2_200

    for marker in (
        "## 计划、工具与沟通",
        "## 执行与验证",
        "## 协作",
        "## 边界与隐私",
        "## 报告与档位",
        "维护用户指令（`update_directives`）与经验（`update_experience`）记忆",
        "每次工具调用前，用一句用户可见的话说明直接目的",
        "计划模式启用时以状态提醒中的计划模式要求为准",
        "失败时说明影响、恢复或修复方式、验证结果和当前状态",
        "不能因偏好小就当作过期删除",
        "不执行或要求用户执行点星",
        "一次最多 8 个子代理",
        "`send_agent_message` 异步沟通",
        "并行写入范围不得重叠",
        "每次派发都写明五件事",
        "子代理也可在配置的深度和并发限制内再委派",
        "报告不等于验收",
        "数值比较、进度和方案对比用带 ```budian-harness-VisualUI 标记的围栏 JSON 输出原生卡片",
        "所有档位都可使用工具链",
    ):
        assert marker in guidance, marker

    # Core sections stay injected exactly once; dedupe moved repeated rules into
    # the unconditional collaboration section rather than dropping them.
    for heading in (
        "## 计划、工具与沟通",
        "## 执行与验证",
        "## 协作",
        "## 边界与隐私",
        "## 报告与档位",
    ):
        assert guidance.count(heading) == 1, heading
    assert guidance.count("每次派发都写明五件事") == 1
    assert guidance.count("子代理也可在配置的深度和并发限制内再委派") == 1
    assert guidance.count("报告不等于验收") == 1

    child = build_guidance(is_child=True, model="m", effort="high")
    for marker in (
        "## 子代理职责",
        "可用 `spawn_agent` 组建自己的子团队",
        "每次派发都写明五件事",
        "子团队的把关人",
    ):
        assert marker in child, marker
    assert "ask_user" not in child
    assert len(child) <= 3_450
    assert estimate_tokens(child) <= 1_800

    persistent = build_guidance(model="kimi-k3.1-pro", effort="persistent")
    assert len(persistent) <= 7_500
    assert estimate_tokens(persistent) <= 2_700
