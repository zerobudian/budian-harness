from __future__ import annotations

import ast
import asyncio
import re
from pathlib import Path

import httpx
import pytest

import budian_harness
from budian_harness import acp as acp_module
from budian_harness import app as app_module
from budian_harness import mcp as mcp_module
from budian_harness.providers.base import ChatRequest, Message
from budian_harness.providers.opencode_go import OpenCodeGoProvider
from budian_harness.providers.router import ProviderRouter
from budian_harness.settings_store import (
    MemorySecretStore,
    SettingsStore,
    default_settings,
)


def _go_store(tmp_path):
    secrets = MemorySecretStore()
    provider = next(
        item for item in default_settings() if item.id == "opencode-go"
    )
    provider.api_key_ref = "opencode-go"
    store = SettingsStore(tmp_path / "settings.json", secrets)
    store.save([provider])
    secrets.set("opencode-go", "sk-first-key-1234")
    return store, secrets


def _catalog_payload():
    return {
        "data": [
            {
                "id": "glm-5.3",
                "name": "GLM-5.3",
                "api": {
                    "chat-completions": {
                        "base_url": "https://opencode.ai/inference/go/openai/v1"
                    }
                },
                "limit": {"context": 1_000_000, "output": 131_072},
                "modalities": {"input": ["text"]},
                "capabilities": {
                    "reasoning": {"effort": ["low", "high"]},
                    "tools": {"supported": True},
                },
                "go": {},
            }
        ]
    }


def _install_http(monkeypatch, *, delay: float = 0.0):
    """Route catalog GETs to a stub and chat streams to a mock transport."""

    catalog_hits: list[tuple[str, str]] = []
    chat_hits: list[str] = []

    class StubCatalogClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, headers=None):
            catalog_hits.append((url, (headers or {}).get("Authorization", "")))
            if delay:
                await asyncio.sleep(delay)
            return httpx.Response(
                200,
                json=_catalog_payload(),
                request=httpx.Request("GET", url),
            )

    def chat_handler(request: httpx.Request) -> httpx.Response:
        chat_hits.append(str(request.url))
        return httpx.Response(
            200,
            content=(
                'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
                "data: [DONE]\n\n"
            ).encode(),
        )

    router_client = httpx.AsyncClient(transport=httpx.MockTransport(chat_handler))
    monkeypatch.setattr(httpx, "AsyncClient", StubCatalogClient)
    return router_client, catalog_hits, chat_hits


async def _collect(adapter, request: ChatRequest) -> list:
    return [chunk async for chunk in adapter.stream(request)]


@pytest.mark.asyncio
async def test_opencode_go_reuses_catalog_and_invalidates_on_config_change(
    tmp_path, monkeypatch
):
    store, secrets = _go_store(tmp_path)
    router_client, catalog_hits, chat_hits = _install_http(monkeypatch)
    router = ProviderRouter(store, secrets, client=router_client)
    request = ChatRequest(
        model="glm-5.3",
        messages=[Message(role="user", content="hi")],
        session_id="ses-cache",
    )

    first = router.resolve("glm-5.3")
    second = router.resolve("glm-5.3")
    assert isinstance(first.adapter, OpenCodeGoProvider)
    assert first.adapter is second.adapter
    assert first.adapter.catalog is second.adapter.catalog

    for _ in range(2):
        chunks = await _collect(second.adapter, request)
        assert any(chunk.type == "done" for chunk in chunks)
    assert len(catalog_hits) == 1
    assert catalog_hits[0][1] == "Bearer sk-first-key-1234"
    assert len(chat_hits) == 2

    # A rotated credential must not reuse the old provider/catalog.
    secrets.set("opencode-go", "sk-second-key-5678")
    rotated = router.resolve("glm-5.3")
    assert rotated.adapter is not first.adapter
    assert rotated.adapter.catalog is not first.adapter.catalog
    await _collect(rotated.adapter, request)
    assert len(catalog_hits) == 2
    assert catalog_hits[1][1] == "Bearer sk-second-key-5678"

    # A changed base URL must invalidate the cached provider too.
    updated = store.get_provider("opencode-go")
    updated.base_url = "https://opencode.ai/inference/go/alt"
    store.upsert_provider(updated)
    moved = router.resolve("glm-5.3")
    assert moved.adapter is not rotated.adapter
    assert moved.adapter.base_url == "https://opencode.ai/inference/go/alt"
    await _collect(moved.adapter, request)
    assert len(catalog_hits) == 3

    # force=True bypasses the TTL cache and refreshes the live catalog.
    models, source = await moved.adapter.catalog.list_models(
        api_key="sk-second-key-5678", force=True
    )
    assert source == "live" and [item["id"] for item in models] == ["glm-5.3"]
    assert len(catalog_hits) == 4
    await moved.adapter.catalog.list_models(api_key="sk-second-key-5678")
    assert len(catalog_hits) == 4

    # Expiry uses the existing TTL semantics.
    moved.adapter.catalog.ttl = 0.0
    await moved.adapter.catalog.list_models(api_key="sk-second-key-5678")
    assert len(catalog_hits) == 5

    await router.aclose()
    assert router._go_providers == {}


@pytest.mark.asyncio
async def test_concurrent_routed_streams_share_one_catalog_refresh(
    tmp_path, monkeypatch
):
    store, secrets = _go_store(tmp_path)
    router_client, catalog_hits, chat_hits = _install_http(
        monkeypatch, delay=0.02
    )
    router = ProviderRouter(store, secrets, client=router_client)
    request = ChatRequest(
        model="glm-5.3",
        messages=[Message(role="user", content="hi")],
        session_id="ses-concurrent",
    )
    adapter = router.resolve("glm-5.3").adapter

    results = await asyncio.gather(
        *(_collect(adapter, request) for _ in range(4))
    )
    assert all(any(chunk.type == "done" for chunk in chunks) for chunks in results)
    assert len(catalog_hits) == 1
    assert len(chat_hits) == 4
    await router.aclose()


def test_version_has_a_single_package_source():
    assert app_module.VERSION == budian_harness.__version__
    assert acp_module.VERSION == budian_harness.__version__
    assert mcp_module.CLIENT_INFO["version"] == budian_harness.__version__

    root = Path(__file__).resolve().parents[1] / "budian_harness"
    for name in ("app.py", "acp.py", "mcp.py"):
        source = (root / name).read_text(encoding="utf-8")
        tree = ast.parse(source)
        assignments = {
            node.targets[0].id: node.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "VERSION"
        }
        if name != "mcp.py":
            # app.VERSION / acp.VERSION must be imported, never a literal.
            assert "VERSION" not in assignments
        assert f'"{budian_harness.__version__}"' not in source

    # Desktop packaging parses __version__ with this regex; keep it satisfied.
    init_source = (root / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', init_source)
    assert match is not None and match.group(1) == budian_harness.__version__
