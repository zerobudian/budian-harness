from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider


@pytest.fixture()
def settings(tmp_path):
    return Settings(
        data_dir=tmp_path,
        provider="mock",
        serve_ui=False,
        retry_attempts=3,
        retry_delay=0,
    )


@pytest.fixture()
def client(settings):
    app = create_app(settings, provider=MockProvider())
    with TestClient(app) as test_client:
        yield test_client
