from __future__ import annotations

from pathlib import Path

from budian_harness.context import estimate_tokens
from budian_harness.prompt_guidance import build_guidance
from budian_harness.runtime import build_system_prompt


def test_prompt_guidance_budget_and_preserved_semantics(tmp_path: Path):
    guidance = build_guidance(model="deepseek-v4.1-flash", effort="medium")
    assert len(guidance) <= 19_200
    assert len(guidance.encode("utf-8")) <= 19_250
    assert estimate_tokens(guidance) <= 4_800

    system = build_system_prompt(
        tmp_path, model="deepseek-v4.1-flash", effort="medium"
    )
    assert len(system) <= 19_950
    assert len(system.encode("utf-8")) <= 20_000
    assert estimate_tokens(system) <= 5_000

    for marker in (
        "# Agent Operating Contract",
        "## 2. Mandatory Tool Call Communication",
        "## 11. Boundaries, Consent, and Privacy",
        "# Working Style Contract",
        "Keep three memory layers separate",
        "Plan mode is the sole exception",
        "Report the exact command and concise observed result",
        "On failure or fix, state impact, recovery/fix, verification, and current status.",
        "never drop a minor preference as stale",
        "Do not execute promotional actions such as starring a repository",
        "Proactively delegate complex work",
        "Run at most 8 subagents at once",
        "communicate asynchronously with send_agent_message",
        "Write scopes of parallel subagents must not overlap",
        "Every spawn_agent dispatch must state five things",
        "Each teammate is a supervisor and gate for its scope",
        "A report is not acceptance, an approval is.",
        "## Delivery report format for this repository",
        "budian-harness-VisualUI",
        "The toolchain remains available at every tier",
    ):
        assert marker in guidance, marker

    # Contract/team/reporting sections stay injected exactly once; dedupe moved
    # repeated team rules into the unconditional team contract rather than
    # dropping them.
    for heading in (
        "# Agent Operating Contract",
        "# Working Style Contract",
        "# Ultra Agents Team contract",
        "## Delivery report format for this repository",
    ):
        assert guidance.count(heading) == 1, heading
    assert guidance.count("Run at most 8 subagents at once") == 1
    assert guidance.count("Verify delegated results before integrating them.") == 1
    assert guidance.count("Each teammate is a supervisor and gate for its scope") == 1

    child = build_guidance(is_child=True, model="m", effort="high")
    for marker in (
        "## Subagent responsibilities (Budian Harness)",
        "may form your own subteam",
        "Every spawn_agent dispatch must state five things",
        "Each teammate is a supervisor and gate for its scope",
    ):
        assert marker in child, marker
    assert len(child) <= 17_600
    assert estimate_tokens(child) <= 4_420

    persistent = build_guidance(model="kimi-k3.1-pro", effort="persistent")
    assert len(persistent) <= 22_400
    assert estimate_tokens(persistent) <= 5_620
