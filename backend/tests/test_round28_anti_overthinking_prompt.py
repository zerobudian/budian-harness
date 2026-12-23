from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.prompt_guidance import PLAN_AND_COMMUNICATION, build_guidance
from budian_harness.runtime import build_system_prompt

REQUIRED_RULES = [
    "- 推理服务于决策，按不确定性投入：信息足够就行动，没有新证据不重开已定结论或重复分析；只有需求含糊、真实风险、失败诊断或关键设计取舍才深入。",
    "- 如果存在 ≥2 种会实质改变工作的合理解释，用一句话说明分叉及取舍，并做一轮聚焦调查（最多 3 次直接读文件或一批只读子代理）；仍不清楚时先交代已知事实，再用 `ask_user` 问一次，有限选项给出 2–4 个具体方案并把推荐项放前面。得到回答后继续，不再重开该选择。",
]
ASK_RULE_INDEX = 1
CHILD_ASK_RULE = REQUIRED_RULES[1].replace(
    "再用 `ask_user` 问一次",
    "再用 `send_agent_message`（target=parent）联系主代理问一次",
)


def test_anti_overthinking_rules_are_in_permanent_contract() -> None:
    for rule in REQUIRED_RULES:
        assert PLAN_AND_COMMUNICATION.count(rule) == 1


@pytest.mark.parametrize(
    "effort",
    [None, "", "low", "medium", "high", "max", "ultra", "persistent"],
)
@pytest.mark.parametrize("is_child", [False, True])
def test_anti_overthinking_rules_in_all_guidance_variants(
    effort: str | None, is_child: bool
) -> None:
    text = build_guidance(is_child=is_child, model="m", effort=effort)
    if is_child:
        for index, rule in enumerate(REQUIRED_RULES):
            if index == ASK_RULE_INDEX:
                assert text.count(CHILD_ASK_RULE) == 1
            else:
                assert text.count(rule) == 1
        assert "ask_user" not in text
    else:
        for rule in REQUIRED_RULES:
            assert text.count(rule) == 1


def test_anti_overthinking_rules_in_main_system_prompt(tmp_path: Path) -> None:
    text = build_system_prompt(tmp_path, model="deepseek-v4.1-flash", effort="medium")
    for rule in REQUIRED_RULES:
        assert text.count(rule) == 1
