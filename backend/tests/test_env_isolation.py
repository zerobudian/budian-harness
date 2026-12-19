from __future__ import annotations

import os

from budian_harness.config import Settings


def test_no_ambient_budian_env_leaks_into_tests():
    """conftest.isolated_env must strip every BUDIAN_* variable.

    Without it, Settings() would pick up a developer's real credentials and the
    suite would call live providers, so results differed between machines.
    """
    leaked = sorted(key for key in os.environ if key.startswith("BUDIAN_"))
    # conftest 会把 BUDIAN_DATA_DIR 指到临时目录，避免裸 Settings() 读到真实密钥库；
    # 其余任何 BUDIAN_*（尤其 Key）都不允许泄漏进测试。
    assert leaked in ([], ["BUDIAN_DATA_DIR"])
    if leaked:
        assert os.environ["BUDIAN_DATA_DIR"].startswith("/")
        assert "budian-data" in os.environ["BUDIAN_DATA_DIR"]


def test_settings_default_to_router_without_env():
    settings = Settings()
    assert settings.provider == "router"
    assert settings.opencode_api_key is None
    assert settings.deepseek_api_key is None
