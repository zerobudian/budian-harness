from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from budian_harness.acp import _declared_efforts
from budian_harness.app import create_app
from budian_harness.config import Settings
from budian_harness.model_capabilities import (
    available_efforts,
    effort_capabilities,
    native_efforts,
    prompt_mode,
    wire_effort,
)
from budian_harness.settings_store import MemorySecretStore


def test_effort_capabilities_derive_behavior_tiers_from_max():
    assert native_efforts(["low", "high", "max", "ultra", "persistent"]) == [
        "low", "high", "max",
    ]
    assert available_efforts(["low", "high", "max"]) == [
        "low", "high", "max", "ultra", "persistent",
    ]
    assert available_efforts(["low", "high"]) == ["low", "high"]
    assert wire_effort("ultra", ["low", "high", "max"]) == "high"
    assert wire_effort("persistent", ["low", "high", "max"]) == "max"
    assert wire_effort("persistent", ["low", "high"]) == "high"
    assert wire_effort("persistent", []) == "max"
    assert wire_effort("ultra", []) == "high"
    assert prompt_mode("ultra") == "ultra"
    assert prompt_mode("persistent") == "persistent"
    assert prompt_mode("high") == "standard"
    assert prompt_mode(None) == "standard"


def test_effort_capabilities_payload_shape():
    payload = effort_capabilities(["low", "high", "max"])
    assert payload["native_efforts"] == ["low", "high", "max"]
    assert payload["available_efforts"] == [
        "low", "high", "max", "ultra", "persistent",
    ]
    assert payload["effort_tiers"]["ultra"] == {
        "wire_effort": "high",
        "prompt_mode": "ultra",
        "synthetic": True,
    }
    assert payload["effort_tiers"]["persistent"] == {
        "wire_effort": "max",
        "prompt_mode": "persistent",
        "synthetic": True,
    }
    assert payload["effort_tiers"]["high"]["synthetic"] is False


def test_acp_declares_the_same_derived_tiers():
    assert _declared_efforts(["low", "high", "max"]) == [
        "low", "high", "max", "ultra", "persistent",
    ]
    assert _declared_efforts(["low", "high"]) == ["low", "high"]


def test_models_and_providers_api_expose_unified_capabilities(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="router", serve_ui=False)
    app = create_app(settings, secrets=MemorySecretStore())
    with TestClient(app) as client:
        body = {
            "name": "Caps",
            "protocol": "openai-chat",
            "base_url": "https://api.example.com/v1",
            "models": [{
                "id": "caps-m1",
                "name": "Caps M1",
                "context": 1_000_000,
                "efforts": ["low", "high", "max"],
                "default_effort": "high",
            }],
        }
        saved = client.put("/api/providers/caps", json=body)
        assert saved.status_code == 200, saved.text
        saved_model = next(
            item for item in saved.json()["models"] if item["id"] == "caps-m1"
        )
        # Provider payload keeps the persisted/native effort list for compatibility.
        assert saved_model["efforts"] == ["low", "high", "max"]
        assert saved_model["available_efforts"] == [
            "low", "high", "max", "ultra", "persistent",
        ]
        assert saved_model["effort_tiers"]["ultra"]["wire_effort"] == "high"
        assert saved_model["effort_tiers"]["persistent"]["wire_effort"] == "max"

        listed = client.get("/api/models").json()["models"]
        model = next(item for item in listed if item["id"] == "caps-m1")
        assert model["efforts"] == ["low", "high", "max"]
        assert model["native_efforts"] == ["low", "high", "max"]
        assert model["available_efforts"] == [
            "low", "high", "max", "ultra", "persistent",
        ]
        assert model["effort_tiers"]["ultra"]["prompt_mode"] == "ultra"
        assert model["effort_tiers"]["persistent"]["prompt_mode"] == "persistent"
