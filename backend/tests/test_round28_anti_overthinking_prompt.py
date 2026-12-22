from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.prompt_guidance import AGENT_CONTRACT, build_guidance
from budian_harness.runtime import build_system_prompt


REQUIRED_RULES = [
    "- Ambiguity circuit breaker: if ≥2 plausible scope or architectural interpretations would materially change the work, state each fork and its core trade-off in one sentence; do not design implementation details, edge cases, or speculative refactors for unchosen paths. Make routine judgment calls yourself; scout discoverable facts in at most one focused pass (≤3 direct file reads or one read-only subagent batch), then ask once if still unclear.",
    "- When asking is necessary, make it one check-in: state the relevant known facts in 2–3 sentences and ask once. For finite choices, offer 2–4 concrete options with the recommended one first; for open intent, ask one concise question; use `ask_user` when available. After the answer, proceed without reopening the choice.",
    "- Keep deeper reasoning compact: goal, approach, and main risk or edge case; stop once those are settled. Never invent hypothetical future requirements or bundle unrequested cleanups, but complete the full requested scope. Brevity applies to the final reply, not to necessary verification.",
]
ASK_RULE_INDEX = 1
CHILD_ASK_REPLACEMENT = (
    "ask the main agent with `send_agent_message` (target=parent)."
)


def test_anti_overthinking_rules_are_in_permanent_contract() -> None:
    for rule in REQUIRED_RULES:
        assert AGENT_CONTRACT.count(rule) == 1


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
                child_rule = rule.replace(
                    "use `ask_user` when available.", CHILD_ASK_REPLACEMENT,
                )
                assert text.count(child_rule) == 1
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
