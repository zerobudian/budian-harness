from __future__ import annotations

import random
from pathlib import Path

from budian_harness.config import Settings
from budian_harness.providers import MockProvider
from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Message
from budian_harness.runtime import Runtime
from budian_harness.store import EventStore


def _request():
    return ChatRequest(
        model="claude-haiku-5-5",
        session_id="ses_scope",
        messages=[
            Message(role="system", content="规则"),
            Message(role="user", content="你好"),
        ],
    )


def test_prompt_cache_defaults_to_known_anthropic_hosts_only():
    official = AnthropicMessagesProvider(
        api_key="key", base_url="https://api.anthropic.com"
    )
    assert official.prompt_caching is True
    official_body = official._body(_request())
    assert official_body["system"][0]["cache_control"] == {"type": "ephemeral"}

    minimax = AnthropicMessagesProvider(
        api_key="key", base_url="https://api.minimax.cn/anthropic"
    )
    assert minimax.prompt_caching is False
    minimax_body = minimax._body(_request())
    assert minimax_body["system"] == "规则"
    assert "cache_control" not in minimax_body["system"]

    forced = AnthropicMessagesProvider(
        api_key="key",
        base_url="https://api.minimax.cn/anthropic",
        prompt_caching=True,
    )
    forced_body = forced._body(_request())
    assert forced_body["system"] == [{
        "type": "text",
        "text": "规则",
        "cache_control": {"type": "ephemeral"},
    }]


def test_malformed_base_url_disables_prompt_cache_without_raising():
    provider = AnthropicMessagesProvider(api_key="key", base_url="http://[bad")
    assert provider.prompt_caching is False
    body = provider._body(_request())
    assert body["system"] == "规则"


def _runtime(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", provider="mock", serve_ui=False)
    settings.ensure_dirs()
    store = EventStore(settings.db_path)
    session = store.create_session(title="history", workspace=str(tmp_path), mode="full")
    runtime = Runtime(
        store,
        MockProvider(),
        settings,
        default_model="m",
        model_contexts={"m": 100_000},
    )
    return store, session["id"], runtime


def test_history_reads_latest_seq_once_and_cache_seq_stays_current(tmp_path: Path):
    for case, operations in enumerate(
        (
            [("assistant.message", {"text": "a0"})],
            [("user.message", {"text": "u1"}), ("assistant.message", {"text": "a1"})],
            [("context.reminder", {"text": "r2"}), ("assistant.message", {"text": "a2"})],
        )
    ):
        store, sid, runtime = _runtime(tmp_path / f"case-{case}")
        calls = 0
        original = store.last_event_seq

        def counted(session_id):
            nonlocal calls
            calls += 1
            return original(session_id)

        store.last_event_seq = counted
        runtime._history_messages(sid, "m")
        assert calls == 1
        assert runtime._history_cache[sid]["seq"] == original(sid)
        for event_type, data in operations:
            before = calls
            store.append_event(sid, event_type, data)
            runtime._history_messages(sid, "m")
            assert calls == before + 1
            assert runtime._history_cache[sid]["seq"] == original(sid)


def test_random_history_cache_seq_matches_store(tmp_path: Path):
    rng = random.Random(20261231)
    for case in range(12):
        store, sid, runtime = _runtime(tmp_path / f"random-{case}")
        for index in range(8):
            event_type = rng.choice(["user.message", "assistant.message", "context.reminder"])
            data = {"text": f"{event_type}-{index}-" + "x" * rng.randint(1, 50)}
            store.append_event(sid, event_type, data)
            runtime._history_messages(sid, "m")
            assert runtime._history_cache[sid]["seq"] == store.last_event_seq(sid)
