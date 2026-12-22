from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.prompt_guidance import AGENT_CONTRACT, build_guidance
from budian_harness.runtime import build_system_prompt


REQUIRED_RULES = [
    "- Thinking is not a deliverable: use it only to decide the next action or resolve real uncertainty.",
    "- When the next action is clear, stop reasoning and act; routine or reversible steps need no extended deliberation.",
    "- Do not restate the request or tool output in reasoning, pre-simulate tool results, or draft the user-facing reply in reasoning.",
    "- Without new evidence, do not reopen settled decisions, repeat the same analysis in different words, or explore hypothetical alternatives that cannot change the next action.",
    "- Expand reasoning only for ambiguous requirements, meaningful risk, failure diagnosis, or a design tradeoff that changes the implementation.",
]


def test_ineffective_thinking_rules_are_in_permanent_contract() -> None:
    for rule in REQUIRED_RULES:
        assert AGENT_CONTRACT.count(rule) == 1


@pytest.mark.parametrize(
    "effort",
    [None, "", "low", "medium", "high", "max", "ultra", "persistent"],
)
@pytest.mark.parametrize("is_child", [False, True])
def test_ineffective_thinking_rules_in_all_guidance_variants(
    effort: str | None, is_child: bool
) -> None:
    text = build_guidance(is_child=is_child, model="m", effort=effort)
    for rule in REQUIRED_RULES:
        assert text.count(rule) == 1


def test_ineffective_thinking_rules_in_main_system_prompt(tmp_path: Path) -> None:
    text = build_system_prompt(tmp_path, model="deepseek-v4.1-flash", effort="medium")
    for rule in REQUIRED_RULES:
        assert text.count(rule) == 1
