"""Compatibility: install a real third-party SKILL.md that ships in this repo.

agent-browser's skill uses the same front-matter contract (``name``,
``description`` plus extra top-level keys such as ``allowed-tools``); this test
proves our installer accepts it without silently dropping metadata.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness.skills import SkillManager

VENDORED = (
    Path(__file__).resolve().parents[2]
    / "third_party" / "agent-browser" / "skills" / "agent-browser" / "SKILL.md"
)


@pytest.mark.skipif(not VENDORED.is_file(), reason="vendored agent-browser skill missing")
def test_installs_vendored_agent_browser_skill(tmp_path: Path):
    manager = SkillManager(tmp_path)
    installed = manager.install(VENDORED)
    assert installed["name"] == "agent-browser"
    assert installed["description"].startswith("Browser automation CLI")
    skills = manager.list_skills()
    assert any(skill["name"] == "agent-browser" for skill in skills)
    skill = manager.get_skill("agent-browser")
    assert skill is not None and Path(skill["path"]).is_dir()
