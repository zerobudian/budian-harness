"""Deterministic and randomized coverage for the history read/search tools.

Pins the invariants that make read_history / search_history safe for the model:

* a ``trace:trc_xxx`` pointer resolves only to the event whose ``data.trace_id``
  equals it, never to an earlier message that merely quotes the pointer;
* trace / event IDs never cross the session boundary;
* ``offset`` / ``limit`` are clamped and invalid values never crash the tool;
* pagination reconstructs the exact JSON payload and advertises a truthful
  ``next_offset``;
* search previews stay single-line, bounded, and deterministic, and find
  matches inside very large event bodies.
"""

from __future__ import annotations

import json
import random

import pytest

from budian_harness.store import EventStore
from budian_harness.tools.base import ToolContext
from budian_harness.tools.history import ReadHistoryTool, SearchHistoryTool


def _new_store(tmp_path):
    store = EventStore(tmp_path / "harness.sqlite3")
    session = store.create_session(title="history-props")
    return store, session["id"]


def _ctx(tmp_path, store, session_id):
    return ToolContext(
        session_id=session_id,
        run_id="run_props",
        workspace=tmp_path,
        store=store,
        mode="full",
    )


def _payload_for(store, event_id):
    return json.dumps(store.event_by_id(event_id), ensure_ascii=False, indent=2)


def _parse_search_ids(content):
    ids = []
    for line in content.splitlines():
        if line.startswith("seq "):
            ids.append(line.rsplit(" · ", 1)[-1])
    return ids


@pytest.mark.asyncio
async def test_trace_pointer_only_resolves_owning_event(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)

    mention = store.append_event(
        session_id,
        "user.message",
        {"text": "earlier note quoting read_history(event_id=trc_owner_1)"},
    )
    owner = store.append_event(
        session_id,
        "tool.result",
        {
            "tool_call_id": "call_owner",
            "content": "OWNER-EVENT-BODY",
            "trace_id": "trc_owner_1",
        },
    )
    store.append_event(
        session_id,
        "assistant.message",
        {"text": "later pointer read_history(event_id=trc_owner_1)"},
    )

    found = await ReadHistoryTool().run({"event_id": "trc_owner_1"}, ctx)
    assert found.is_error is False, found.content
    assert found.data["event"]["id"] == owner["id"]
    assert found.data["event"]["id"] != mention["id"]
    assert "OWNER-EVENT-BODY" in found.content

    # The literal truncation-marker spelling (and surrounding whitespace) works.
    prefixed = await ReadHistoryTool().run(
        {"event_id": "  trace: trc_owner_1  "}, ctx
    )
    assert prefixed.is_error is False, prefixed.content
    assert prefixed.data["event"]["id"] == owner["id"]

    # A prefix of a real trace id must not silently select arbitrary events.
    prefix = await ReadHistoryTool().run({"event_id": "trc_owner"}, ctx)
    assert prefix.is_error is True
    assert "事件不存在" in prefix.content

    # A string that only appears in message text is not a resolvable trace id.
    store.append_event(
        session_id, "user.message", {"text": "mentioned only trc_text_only"}
    )
    text_only = await ReadHistoryTool().run({"event_id": "trc_text_only"}, ctx)
    assert text_only.is_error is True
    assert "事件不存在" in text_only.content

    # Trace pointers from another session must not resolve or leak.
    other = store.create_session(title="other")
    foreign = store.append_event(
        other["id"],
        "tool.result",
        {
            "tool_call_id": "call_foreign",
            "content": "FOREIGN-SECRET",
            "trace_id": "trc_foreign_1",
        },
    )
    leaked = await ReadHistoryTool().run({"event_id": "trc_foreign_1"}, ctx)
    assert leaked.is_error is True
    assert "FOREIGN-SECRET" not in leaked.content
    assert foreign["id"] not in leaked.content


@pytest.mark.asyncio
async def test_trace_pointer_survives_more_than_bounded_substring_hits(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)

    # Fill the bounded substring-search window (200) with quote-only mentions
    # so only the exact trace_id scan can still find the real owner.
    for index in range(205):
        store.append_event(
            session_id,
            "user.message",
            {"text": f"quote {index}: read_history(event_id=trc_buried_1)"},
        )
    owner = store.append_event(
        session_id,
        "tool.result",
        {
            "tool_call_id": "call_buried",
            "content": "BURIED-OWNER-BODY",
            "trace_id": "trc_buried_1",
        },
    )

    found = await ReadHistoryTool().run({"event_id": "trc_buried_1"}, ctx)
    assert found.is_error is False, found.content
    assert found.data["event"]["id"] == owner["id"]
    assert "BURIED-OWNER-BODY" in found.content


@pytest.mark.asyncio
async def test_read_history_arguments_are_validated_and_clamped(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    event = store.append_event(
        session_id,
        "tool.result",
        {"tool_call_id": "call_page", "content": "abcdefghij" * 20},
    )
    full = _payload_for(store, event["id"])
    total = len(full)
    tool = ReadHistoryTool()

    for bad in ({}, {"event_id": None}, {"event_id": ""}, {"event_id": "   "},
                {"event_id": 123}, {"event_id": ["evt_x"]},
                {"event_id": "trace:"}, {"event_id": "trace:   "}):
        result = await tool.run(bad, ctx)
        assert result.is_error is True
        assert "event_id" in result.content

    # offset / limit parsing never raises and always clamps.
    offset_non_int = await tool.run(
        {"event_id": event["id"], "offset": "not-a-number"}, ctx
    )
    assert offset_non_int.is_error is False
    assert offset_non_int.data["offset"] == 0
    assert offset_non_int.data["returned_chars"] == total

    offset_negative = await tool.run(
        {"event_id": event["id"], "offset": -5}, ctx
    )
    assert offset_negative.data["offset"] == 0

    limit_zero = await tool.run(
        {"event_id": event["id"], "offset": 0, "limit": 0}, ctx
    )
    assert limit_zero.data["returned_chars"] == 1
    assert limit_zero.data["next_offset"] == 1

    limit_negative = await tool.run(
        {"event_id": event["id"], "offset": 0, "limit": -9}, ctx
    )
    assert limit_negative.data["returned_chars"] == 1

    limit_noise = await tool.run(
        {"event_id": event["id"], "limit": "bad", "offset": "bad"}, ctx
    )
    assert limit_noise.data["returned_chars"] == total
    assert limit_noise.data["next_offset"] is None

    beyond = await tool.run(
        {"event_id": event["id"], "offset": total + 50}, ctx
    )
    assert beyond.is_error is False
    assert beyond.data["offset"] == total
    assert beyond.data["returned_chars"] == 0
    assert beyond.data["next_offset"] is None
    _, _, beyond_body = beyond.content.partition("\n")
    assert beyond_body == ""

    # Exact end-of-payload boundaries.
    last = await tool.run(
        {"event_id": event["id"], "offset": total - 1, "limit": 1}, ctx
    )
    _, _, last_body = last.content.partition("\n")
    assert last_body == full[-1]
    assert last.data["next_offset"] is None

    exact = await tool.run(
        {"event_id": event["id"], "offset": 0, "limit": total}, ctx
    )
    assert exact.data["next_offset"] is None
    assert exact.data["returned_chars"] == total

    first = await tool.run({"event_id": event["id"]}, ctx)
    second = await tool.run({"event_id": event["id"]}, ctx)
    assert first.content == second.content
    assert first.data == second.data


@pytest.mark.asyncio
async def test_read_history_upper_limit_and_unicode_payload(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    event = store.append_event(
        session_id,
        "tool.result",
        {"tool_call_id": "call_big", "content": "🐟中文\n" * 100_000},
    )
    result = await ReadHistoryTool().run(
        {"event_id": event["id"], "limit": 10**9}, ctx
    )
    assert result.is_error is False
    assert result.data["returned_chars"] == 500_000
    assert result.data["next_offset"] == 500_000
    header, _, body = result.content.partition("\n")
    assert f"total {result.data['total_chars']} chars" in header
    assert len(body) == 500_000


@pytest.mark.asyncio
async def test_search_history_previews_are_single_line_and_bounded(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    nasty = "safe-prefix\r\nFAKE · seq 999\n\x1b[31mred\x00\x7f\tend\u2028\u2029tail"
    store.append_event(session_id, "user.message", {"text": nasty})
    long_event = store.append_event(
        session_id, "user.message", {"text": "safe-prefix " + "L" * 500}
    )
    tool = SearchHistoryTool()

    result = await tool.run({"query": "safe-prefix"}, ctx)
    assert result.is_error is False, result.content
    lines = result.content.splitlines()
    assert lines[0].startswith("找到 2 条")
    previews = [line for line in lines if line.startswith("  ")]
    assert len(previews) == 2
    for preview in previews:
        body = preview[2:]
        assert len(body) <= 160
        for ch in "\r\t\x1b\x00\x7f\u2028\u2029":
            assert ch not in body
    assert long_event["id"] in result.content

    # A query echoed in a "not found" message cannot forge extra lines either.
    missing = await tool.run({"query": "no-such\nINJECT\r\u2028"}, ctx)
    assert missing.is_error is False
    assert "没有找到" in missing.content
    assert missing.content.count("\n") == 0

    # Deterministic output for identical input.
    again = await tool.run({"query": "safe-prefix"}, ctx)
    assert again.content == result.content


@pytest.mark.asyncio
async def test_search_history_limit_boundaries(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    for index in range(25):
        store.append_event(
            session_id, "user.message", {"text": f"bounded-needle {index}"}
        )
    tool = SearchHistoryTool()

    default = await tool.run({"query": "bounded-needle"}, ctx)
    assert default.content.startswith("找到 20 条")

    invalid = await tool.run({"query": "bounded-needle", "limit": "bad"}, ctx)
    assert invalid.is_error is False
    assert invalid.content.startswith("找到 20 条")

    zero = await tool.run({"query": "bounded-needle", "limit": 0}, ctx)
    assert zero.content.startswith("找到 1 条")

    negative = await tool.run({"query": "bounded-needle", "limit": -4}, ctx)
    assert negative.content.startswith("找到 1 条")

    high = await tool.run({"query": "bounded-needle", "limit": 999}, ctx)
    assert high.content.startswith("找到 25 条")

    for bad in ({}, {"query": None}, {"query": "   "}):
        result = await tool.run(bad, ctx)
        assert result.is_error is True
        assert "query" in result.content

    # The tool itself caps the limit handed to the store at 200.
    class _RecordingStore:
        def __init__(self, inner):
            self.inner = inner
            self.limits = []

        def search_events(self, session_id, query, *, limit=50):
            self.limits.append(limit)
            return self.inner.search_events(session_id, query, limit=limit)

    recording = _RecordingStore(store)
    rec_ctx = ToolContext(
        session_id=session_id,
        run_id="run_props",
        workspace=tmp_path,
        store=recording,
        mode="full",
    )
    for requested in (None, 0, 9999):
        args = {"query": "bounded-needle"}
        if requested is not None:
            args["limit"] = requested
        await tool.run(args, rec_ctx)
    assert recording.limits == [20, 1, 200]


@pytest.mark.asyncio
async def test_search_matches_inside_very_large_event(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    large = store.append_event(
        session_id,
        "tool.result",
        {
            "tool_call_id": "call_large",
            "content": "Q" * 150_000 + "\nTAIL_NEEDLE_42",
        },
    )
    store.append_event(session_id, "user.message", {"text": "TAIL_NEEDLE_42"})

    result = await SearchHistoryTool().run({"query": "TAIL_NEEDLE_42"}, ctx)
    assert result.is_error is False, result.content
    assert result.content.startswith("找到 2 条")
    assert large["id"] in result.content


@pytest.mark.asyncio
async def test_read_history_pagination_property(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    tool = ReadHistoryTool()
    alphabet = ["a", "中", "😀", "\n", '"', "\\", "\t", "\r", "\u2028", " "]

    for seed in (0, 1, 7, 23, 99):
        rng = random.Random(seed)
        fragment = "".join(
            rng.choice(alphabet) for _ in range(rng.randint(0, 400))
        )
        event = store.append_event(
            session_id,
            "tool.result",
            {"tool_call_id": f"call_{seed}", "content": fragment, "seed": seed},
        )
        full = _payload_for(store, event["id"])
        total = len(full)

        offset = 0
        chunks = []
        while offset is not None:
            limit = rng.randint(1, 97)
            result = await tool.run(
                {"event_id": event["id"], "offset": offset, "limit": limit}, ctx
            )
            assert result.is_error is False
            header, _, body = result.content.partition("\n")
            assert header.startswith(f"[event {event['id']} · total {total} chars")
            assert body == full[offset:offset + limit]
            assert result.data["total_chars"] == total
            assert result.data["offset"] == offset
            assert result.data["returned_chars"] == len(body)
            assert result.data["returned_chars"] <= limit
            expected_next = offset + len(body)
            if expected_next >= total:
                assert result.data["next_offset"] is None
                offset = None
            else:
                assert result.data["next_offset"] == expected_next
                offset = expected_next
            chunks.append(body)
        assert "".join(chunks) == full

        for _ in range(8):
            offset = rng.choice(
                [0, total, rng.randint(0, total), rng.randint(0, total + 50)]
            )
            limit = rng.randint(1, 5000)
            result = await tool.run(
                {"event_id": event["id"], "offset": offset, "limit": limit}, ctx
            )
            assert result.is_error is False
            clamped = min(offset, total)
            expected = full[clamped:clamped + limit]
            _, _, body = result.content.partition("\n")
            assert body == expected
            assert result.data["offset"] == clamped
            assert result.data["returned_chars"] == len(expected)
            expected_next = clamped + len(expected)
            if expected_next >= total:
                assert result.data["next_offset"] is None
            else:
                assert result.data["next_offset"] == expected_next


@pytest.mark.asyncio
async def test_search_history_property_matches_in_order(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    rng = random.Random(20231222)
    pieces = ["a", "B", "中", "😀", " ", "\n", "needle", "other"]

    events = []
    for index in range(40):
        token = f"needle{index % 7}" if rng.random() < 0.7 else "filler"
        body = token + "-" + "".join(
            rng.choice(pieces) for _ in range(rng.randint(0, 30))
        )
        data = {"text": body, "index": index}
        if rng.random() < 0.2:
            data["content"] = body
        events.append(store.append_event(session_id, "user.message", data))
    large = store.append_event(
        session_id,
        "tool.result",
        {"tool_call_id": "call_large", "content": "Z" * 90_000 + "\nneedle6"},
    )
    events.append(large)

    tool = SearchHistoryTool()
    for round_index in range(14):
        token_index = round_index % 7
        query = f"needle{token_index}"
        if round_index % 3 == 0:
            query = query.upper()
        limit = rng.randint(1, 100)
        expected = [
            event["id"]
            for event in events
            if query.lower() in json.dumps(
                event["data"], ensure_ascii=False
            ).lower()
        ]
        result = await tool.run({"query": query, "limit": limit}, ctx)
        assert result.is_error is False
        if not expected:
            assert "没有找到" in result.content
            continue
        assert result.content.startswith(
            f"找到 {len(expected[:min(limit, 200)])} 条"
        )
        assert _parse_search_ids(result.content) == expected[:min(limit, 200)]
        repeat = await tool.run({"query": query, "limit": limit}, ctx)
        assert repeat.content == result.content
        for line in result.content.splitlines():
            if line.startswith("  "):
                assert len(line[2:]) <= 160
                assert "\r" not in line and "\t" not in line


@pytest.mark.asyncio
async def test_trace_resolution_property(tmp_path):
    store, session_id = _new_store(tmp_path)
    ctx = _ctx(tmp_path, store, session_id)
    rng = random.Random(4242)

    owners = []
    mentions = []
    for index in range(25):
        trace_id = f"trc_prop_{index}"
        if rng.random() < 0.5:
            mentions.append(
                store.append_event(
                    session_id,
                    "user.message",
                    {"text": f"quote {trace_id} before or after"},
                )
            )
        owner = store.append_event(
            session_id,
            "tool.result",
            {
                "tool_call_id": f"call_prop_{index}",
                "content": f"BODY-{index}-" + "x" * rng.randint(0, 50),
                "trace_id": trace_id,
            },
        )
        owners.append((trace_id, owner["id"]))
        if rng.random() < 0.5:
            mentions.append(
                store.append_event(
                    session_id,
                    "assistant.message",
                    {"text": f"see read_history(event_id={trace_id})"},
                )
            )

    for trace_id, event_id in owners:
        result = await ReadHistoryTool().run({"event_id": trace_id}, ctx)
        assert result.is_error is False, result.content
        assert result.data["event"]["id"] == event_id

    # Unrelated trc_ strings that only occur in text remain unresolvable.
    for index in range(10):
        fake = f"trc_fake_{index}"
        store.append_event(session_id, "user.message", {"text": f"mentions {fake}"})
        result = await ReadHistoryTool().run({"event_id": fake}, ctx)
        assert result.is_error is True
        assert "事件不存在" in result.content
    assert mentions  # the randomized layout really did include decoys
