from __future__ import annotations

from budian_harness.runtime import build_context_reminder


def test_model_change_note_states_old_and_new_identity():
    reminder = build_context_reminder(today="2026-12-12", model_change=("deepseek-v4", "glm-5"))
    assert 'The model was changed from "deepseek-v4" to "glm-5".' in reminder
    assert "identity and capabilities declared in the system prompt now refer to the current model" in reminder


def test_no_model_change_means_no_note():
    reminder = build_context_reminder(today="2026-12-12")
    assert "## Model change" not in reminder
