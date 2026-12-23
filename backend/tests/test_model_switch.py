from __future__ import annotations

from budian_harness.runtime import build_context_reminder


def test_model_change_note_states_old_and_new_identity():
    reminder = build_context_reminder(today="2026-12-12", model_change=("deepseek-v4", "glm-5"))
    assert "模型已从「deepseek-v4」改为「glm-5」" in reminder
    assert "系统提示中的身份与能力以当前模型为准" in reminder


def test_no_model_change_means_no_note():
    reminder = build_context_reminder(today="2026-12-12")
    assert "模型已从" not in reminder
