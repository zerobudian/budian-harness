from __future__ import annotations

import os

from budian_harness.config import Settings


def test_no_ambient_budian_env_leaks_into_tests():
    """conftest.isolated_env must strip every BUDIAN_* variable.

    Without it, Settings() would pick up a developer's real credentials and the
    suite would call live providers, so results differed between machines.
    """
    leaked = sorted(key for key in os.environ if key.startswith("BUDIAN_"))
    assert leaked == []


def test_settings_default_to_mock_without_env():
    settings = Settings()
    assert settings.provider == "mock"
    assert settings.opencode_api_key is None
    assert settings.deepseek_api_key is None
