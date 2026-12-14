from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.providers import MockProvider

# Settings reads every field from the environment at construction time, so a
# developer machine with real credentials would make tests hit the network with
# a live key. Clear the whole BUDIAN_* namespace for every test.
_ENV_PREFIX = "BUDIAN_"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path_factory):
    for name in [key for key in os.environ if key.startswith(_ENV_PREFIX)]:
        monkeypatch.delenv(name, raising=False)
    # 裸 Settings() 也不能落到开发机真实数据目录（里面有 secrets.json 与事件库）。
    monkeypatch.setenv("BUDIAN_DATA_DIR", str(tmp_path_factory.mktemp("budian-data")))
    yield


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
