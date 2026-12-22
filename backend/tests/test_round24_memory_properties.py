"""Round 24 memory/compression boundary and property tests.

These tests pin concrete invariants across the summary-memory and gzip
middleware helpers:

* every clipped digest or composed summary respects its character budget;
* fenced code blocks in a summary are content, not template headings, and an
  unclosed fence left by an earlier truncation still lets later headings parse;
* fallback merging is deterministic and idempotent, dedupes lines, and never
  lets an oversized preamble erase the required sections;
* repeated ``Accept-Encoding`` field lines behave like one comma-joined list
  (RFC 9110), and gzip wire bytes are deterministic;
* chunk boundaries and buffer limits preserve the decompressed payload.
"""
from __future__ import annotations

import asyncio
import gzip
import random

import pytest

from budian_harness.compression import TextGZipMiddleware, _accepts_gzip
from budian_harness.summary_memory import (
    SUMMARY_SECTION_HEADINGS,
    SummaryDraft,
    _clip_middle,
    _parse_document,
    build_rewrite_messages,
    clean_summary,
    merge_summary_fallback,
    rewrite_drops_constraints,
    section_body,
)

MARKER = "\n\n...[middle of trajectory omitted]...\n\n"


def _summary(sections: dict[str, str], preamble: str = "") -> str:
    parts = [preamble] if preamble else []
    for heading in SUMMARY_SECTION_HEADINGS:
        body = sections.get(heading, "")
        parts.append(f"## {heading}\n{body if body else '(none)'}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# summary_memory: clipping and rewrite request budget
# ---------------------------------------------------------------------------


def test_clip_middle_respects_limit_at_every_boundary():
    text = "A" * 200 + "B" * 200
    assert _clip_middle(text, 0) == ""
    assert _clip_middle("short", 5) == "short"
    assert _clip_middle("short", 4) == "s…rt"
    for limit in (1, 2, 10, len(MARKER) - 1, len(MARKER), len(MARKER) + 1, 120):
        clipped = _clip_middle(text, limit)
        assert len(clipped) <= limit
    full_marker_clip = _clip_middle(text, 120)
    assert full_marker_clip.startswith("A" * 48)
    assert full_marker_clip.endswith("B" * 32)
    assert MARKER in full_marker_clip
    assert len(full_marker_clip) == 120


def test_clip_middle_randomized_budget_property():
    rng = random.Random(24)
    samples = [
        "",
        "x",
        "a" * 300,
        "中文🙂\n```\n## heading\n```\n" * 20,
        "line\n" * 100,
    ]
    alphabet = "ab\n中…🙂`~# "
    for _ in range(200):
        text = rng.choice(samples) + "".join(
            rng.choice(alphabet) for _ in range(rng.randint(0, 80))
        )
        limit = rng.randint(-3, 180)
        clipped = _clip_middle(text, limit)
        assert len(clipped) <= max(0, limit)
        if limit <= 0:
            assert clipped == ""
        elif len(text) <= limit:
            assert clipped == text


def test_rewrite_messages_enforce_digest_budget_including_empty_inputs():
    long_digest = "D" * 500 + "E" * 500
    for max_chars in (0, 1, 25, len(MARKER) + 3):
        messages = build_rewrite_messages(
            SummaryDraft(previous_summary="", digest=long_digest),
            max_digest_chars=max_chars,
        )
        assert [m["role"] for m in messages] == ["system", "user"]
        user = messages[1]["content"]
        marker = "## New trajectory digest (merge and rewrite with the previous summary)\n"
        start = user.index(marker) + len(marker)
        end = user.index("\n\nOutput the complete rewritten handoff summary", start)
        assert end - start <= max_chars

    empty = build_rewrite_messages(SummaryDraft(previous_summary="", digest=""))
    assert "## New trajectory digest" in empty[1]["content"]


# ---------------------------------------------------------------------------
# summary_memory: template parser, code fences, CRLF, unicode
# ---------------------------------------------------------------------------


def test_template_parser_ignores_headings_inside_code_fences_and_preserves_content():
    decisions = "```sh\n## Not a heading\necho 中文🙂\n```\n- keep me"
    files = "~~~\n## Constraints and pitfalls\n~~~"
    commands = "run:\n```python\n## still not a heading\nprint('hi')\n```"
    summary = _summary(
        {
            "Decisions": decisions,
            "Files changed": files,
            "Current task and remaining work": "- finish",
            "Constraints and pitfalls": "- 回答中文",
            "Key commands": commands,
        },
        preamble="# Handoff — note",
    )

    document = _parse_document(summary)
    assert document is not None
    preamble, sections = document
    assert preamble == "# Handoff — note"
    assert list(sections) == list(SUMMARY_SECTION_HEADINGS)
    assert sections["Decisions"] == decisions
    assert sections["Files changed"] == files
    assert sections["Key commands"] == commands
    assert section_body(summary, "Key commands") == commands

    cleaned = clean_summary(summary, require_template=True)
    assert cleaned is not None
    assert clean_summary(cleaned, require_template=True) == cleaned


def test_template_parser_handles_crlf_and_unclosed_clipped_fence():
    summary = _summary(
        {
            "Decisions": "- 决定🙂\n```sh\n## fake\n```",
            "Files changed": "- a.py",
            "Current task and remaining work": "- next",
            "Constraints and pitfalls": "- 不要删偏好",
            "Key commands": "- pytest",
        }
    )
    crlf = summary.replace("\n", "\r\n")
    parsed = _parse_document(crlf)
    assert parsed is not None
    assert parsed[1]["Decisions"].replace("\r\n", "\n") == (
        "- 决定🙂\n```sh\n## fake\n```"
    )
    assert parsed[1]["Key commands"] == "- pytest"

    # A persisted summary truncated inside a fence must still expose all five
    # following template headings instead of swallowing them as code content.
    clipped_fence = summary.replace("## fake\n```", "## fake…")
    recovered = _parse_document(clipped_fence)
    assert recovered is not None
    assert list(recovered[1]) == list(SUMMARY_SECTION_HEADINGS)
    assert recovered[1]["Key commands"] == "- pytest"
    assert recovered[1]["Constraints and pitfalls"] == "- 不要删偏好"


def test_closed_fence_quoting_next_template_heading_is_content():
    decisions = "```md\n## Files changed\n- example inside fence\n```\n- real decision"
    summary = _summary(
        {
            "Decisions": decisions,
            "Files changed": "- a.py",
            "Current task and remaining work": "- next",
            "Constraints and pitfalls": "- 回答中文",
            "Key commands": "- pytest",
        }
    )

    document = _parse_document(summary)
    assert document is not None
    assert document[1]["Decisions"] == decisions
    assert document[1]["Files changed"] == "- a.py"
    assert section_body(summary, "Key commands") == "- pytest"
    assert clean_summary(summary, require_template=True) == summary


def test_legacy_extra_sections_remain_parseable_and_preserve_memory():
    old = (
        "# Session handoff\n\n"
        "## Decisions\n- old decision\n"
        "## Files changed\n- a.py\n"
        "## Notes\n- legacy-note\n"
        "## Current task and remaining work\n- old task\n"
        "## Constraints and pitfalls\n- 回答中文\n- 不要删除旧偏好\n"
        "## Key commands\n- pytest\n"
        "## Appendix\n- legacy-appendix"
    )

    document = _parse_document(old)
    assert document is not None
    preamble, sections = document
    assert preamble == "# Session handoff"
    assert list(sections) == list(SUMMARY_SECTION_HEADINGS)
    assert "legacy-note" in sections["Files changed"]
    assert "legacy-appendix" in sections["Key commands"]
    assert "回答中文" in sections["Constraints and pitfalls"]

    merged = merge_summary_fallback(old, _summary({"Decisions": "- new"}), limit=4000)
    assert "legacy-note" in merged and "legacy-appendix" in merged
    assert "回答中文" in merged and "不要删除旧偏好" in merged
    assert "- new" in merged
    assert _parse_document(merged) is not None

    dropped = _summary({})
    assert rewrite_drops_constraints(old, dropped, "updated code") is True
    assert rewrite_drops_constraints(
        old, dropped, "用户说撤回之前的偏好",
    ) is False


def test_heading_regex_never_matches_across_lines():
    broken = (
        "## \nDecisions\n"
        "## Files changed\n- (none)\n"
        "## Current task and remaining work\n- (none)\n"
        "## Constraints and pitfalls\n- (none)\n"
        "## Key commands\n- (none)"
    )
    assert clean_summary(broken, require_template=True) is None
    assert _parse_document(broken) is None


def test_clean_summary_unwraps_fences_preserves_unicode_and_handles_limits():
    body = _summary(
        {
            "Decisions": "- 中文🙂 decision",
            "Constraints and pitfalls": "- 回答中文\n- 不要使用表情符号",
        }
    )
    wrapped = "```markdown\n" + body + "\n```\n"
    cleaned = clean_summary(wrapped, require_template=True)
    assert cleaned == body

    assert clean_summary("", require_template=True) is None
    assert clean_summary("   \n\t", require_template=True) is None
    assert clean_summary(None, require_template=True) is None  # type: ignore[arg-type]
    assert clean_summary(body, limit=0, require_template=True) is None
    assert clean_summary(body, limit=-10, require_template=True) is None

    for limit in (5, 60, 116, 117, 200, 420):
        out = clean_summary(body, limit=limit, require_template=True)
        if out is not None:
            assert len(out) <= limit
            assert _parse_document(out) is not None
        else:
            assert limit <= 120


def test_clean_summary_randomized_template_budget_property():
    rng = random.Random(241)
    pieces = [
        "- item α",
        "- 用户偏好：中文回答",
        "- emoji 🙂🙂",
        "```sh\n## fake heading\n```",
        "multi\nline\nvalue",
        "- (none)",
    ]

    def body() -> str:
        return "\n".join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))

    for _ in range(120):
        summary = _summary({heading: body() for heading in SUMMARY_SECTION_HEADINGS})
        limit = rng.randint(1, 600)
        cleaned = clean_summary(summary, limit=limit, require_template=True)
        if cleaned is not None:
            assert len(cleaned) <= limit
            assert _parse_document(cleaned) is not None


# ---------------------------------------------------------------------------
# summary_memory: fallback merge determinism, dedup, preamble, constraints
# ---------------------------------------------------------------------------


def test_merge_fallback_is_deterministic_idempotent_and_dedupes():
    previous = _summary(
        {
            "Decisions": "- 旧决定\n- shared",
            "Files changed": "- a.py\n- a.py",
            "Current task and remaining work": "- 旧目标",
            "Constraints and pitfalls": "- 回答中文\n- 不要使用表情符号",
            "Key commands": "- pytest",
        }
    )
    deterministic = _summary(
        {
            "Decisions": "- 新决定\n- shared",
            "Files changed": "- a.py\n- b.py",
            "Current task and remaining work": "- 新目标",
            "Constraints and pitfalls": "- 回答中文\n- 新约束",
            "Key commands": "- pytest\n- ruff check",
        }
    )
    merged = merge_summary_fallback(previous, deterministic, limit=4000)
    assert merged == merge_summary_fallback(previous, deterministic, limit=4000)
    assert merged == merge_summary_fallback(merged, deterministic, limit=4000)
    assert "旧目标" not in merged and "新目标" in merged
    assert merged.count("- a.py") == 1
    assert merged.count("- shared") == 1
    assert merged.count("- pytest") == 1
    assert merged.count("- 回答中文") == 1
    assert "不要使用表情符号" in merged and "新约束" in merged
    assert merged.index("- 旧决定") < merged.index("- 新决定")
    assert _parse_document(merged) is not None


def test_merge_fallback_randomized_budget_and_parseability():
    rng = random.Random(242)
    pieces = [
        "- item α",
        "- 用户偏好：中文回答",
        "- emoji 🙂🙂",
        "```sh\n## fake heading\n```",
        "multi\nline\nvalue",
        "- trailing spaces   ",
        "- (none)",
    ]

    def body() -> str:
        return "\n".join(rng.choice(pieces) for _ in range(rng.randint(0, 6)))

    for _ in range(120):
        previous = _summary({heading: body() for heading in SUMMARY_SECTION_HEADINGS})
        if rng.random() < 0.25:
            previous = "# " + "T" * rng.randint(0, 400) + "\n\n" + previous
        deterministic = _summary(
            {heading: body() for heading in SUMMARY_SECTION_HEADINGS}
        )
        limit = rng.randint(1, 900)
        first = merge_summary_fallback(previous, deterministic, limit=limit)
        second = merge_summary_fallback(previous, deterministic, limit=limit)
        assert first == second
        assert len(first) <= limit
        if first:
            document = _parse_document(first)
            assert document is not None
            assert list(document[1]) == list(SUMMARY_SECTION_HEADINGS)


def test_oversized_preamble_cannot_erase_fallback_sections():
    previous = _summary(
        {
            "Decisions": "- 决定",
            "Current task and remaining work": "- next",
            "Constraints and pitfalls": "- 必须回答中文",
            "Key commands": "- pytest",
        },
        preamble="# Handoff\n\n" + "X" * 5000,
    )
    deterministic = _summary({"Constraints and pitfalls": "- 新约束"})
    merged = merge_summary_fallback(previous, deterministic, limit=420)
    assert merged
    assert len(merged) <= 420
    assert "XXXX" not in merged
    assert "必须回答中文" in merged
    assert _parse_document(merged) is not None
    assert clean_summary(previous, limit=420, require_template=True) is not None

    # A short preamble that fits is still preserved.
    small_preamble = _summary(
        {"Decisions": "- ok"},
        preamble="# Handoff\n\nnote",
    )
    kept = merge_summary_fallback(small_preamble, "", limit=2000)
    assert kept.startswith("# Handoff\n\nnote")


def test_merge_fallback_nonpositive_limits_and_unstructured_inputs():
    assert merge_summary_fallback("plain", "plain2", limit=-5) == ""
    assert merge_summary_fallback("plain", "plain2", limit=0) == ""
    assert merge_summary_fallback("plain", "plain2", limit=7) == "plain2"
    summary = _summary({"Constraints and pitfalls": "- 回答中文"})
    for limit in (-1, 0, 1, 5):
        out = merge_summary_fallback(summary, "", limit=limit)
        assert len(out) <= max(0, limit)


def test_rewrite_guard_properties_for_partial_loss_and_retraction():
    full = _summary(
        {
            "Constraints and pitfalls": (
                "- 回答中文\n- 不要使用表情符号\n- 必须先跑测试\n- 不要删掉这条偏好"
            )
        }
    )
    kept = _summary(
        {
            "Constraints and pitfalls": (
                "- 回答中文（始终）\n- 不要使用表情符号\n- 必须先跑测试\n"
                "- 不要删掉这条偏好"
            )
        }
    )
    dropped_one = _summary(
        {"Constraints and pitfalls": "- 回答中文\n- 不要使用表情符号\n- 必须先跑测试"}
    )
    assert rewrite_drops_constraints(full, kept, "updated code") is False
    assert rewrite_drops_constraints(full, dropped_one, "updated code") is True
    assert rewrite_drops_constraints(
        full, dropped_one, "tool output: 取消按钮", user_text="继续修测试",
    ) is True
    assert rewrite_drops_constraints(
        full, dropped_one, "tool output", user_text="用户说撤回之前的偏好",
    ) is False
    # Ambiguous substring in tool output must not authorize dropping anything
    # when the real user delta has no retraction.
    assert rewrite_drops_constraints(
        full, _summary({}), "cancel.py 不用表情符号", user_text="fix tests",
    ) is True
    assert rewrite_drops_constraints(full, full, "随便") is False


# ---------------------------------------------------------------------------
# compression.py: Accept-Encoding negotiation and byte-exact payloads
# ---------------------------------------------------------------------------


def _http_scope(*, headers: list[tuple[bytes, bytes]], path: str = "/") -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": b"",
        "root_path": "",
        "headers": list(headers),
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }


def _run_gzip_payload(
    accept_headers: list[tuple[bytes, bytes]],
    payload: bytes,
    *,
    chunks: list[bytes] | None = None,
    path: str = "/",
    content_type: str = "text/plain",
    include_content_length: bool = True,
    **middleware_kwargs,
) -> tuple[dict[str, str], list[dict], bytes]:
    parts = chunks if chunks is not None else [payload]

    async def app(scope, receive, send):
        response_headers = [
            (b"content-type", content_type.encode("latin-1")),
        ]
        if include_content_length:
            response_headers.append(
                (b"content-length", str(len(payload)).encode("latin-1"))
            )
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": response_headers,
            }
        )
        for index, part in enumerate(parts):
            await send(
                {
                    "type": "http.response.body",
                    "body": part,
                    "more_body": index < len(parts) - 1,
                }
            )

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    middleware = TextGZipMiddleware(app, **middleware_kwargs)
    scope = _http_scope(headers=accept_headers, path=path)
    asyncio.run(middleware(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {
        name.decode("latin-1").lower(): value.decode("latin-1")
        for name, value in start["headers"]
    }
    wire_body = b"".join(
        m.get("body", b"") for m in sent if m["type"] == "http.response.body"
    )
    return headers, sent, wire_body


def test_gzip_repeated_accept_encoding_field_lines_are_combined():
    payload = b"repeatable text payload " * 200
    cases = [
        ([b"br", b"gzip"], True),
        ([b"gzip;q=0", b"*"], False),
        ([b"br", b"*"], True),
        ([b"gzip;q=0", b"gzip;q=1"], False),
        ([b"identity", b"deflate"], False),
        ([], False),
    ]
    for values, expected in cases:
        raw = [(b"accept-encoding", value) for value in values]
        headers, sent, wire = _run_gzip_payload(
            raw, payload, minimum_size=16, buffer_limit=1 << 20,
        )
        assert ("content-encoding" in headers) is expected, values
        if expected:
            assert headers["content-encoding"] == "gzip"
            assert gzip.decompress(wire) == payload
            assert int(headers["content-length"]) == len(wire)
            assert "accept-encoding" in headers.get("vary", "").lower()
        else:
            assert wire == payload
        assert [m["type"] for m in sent] == [
            "http.response.start", "http.response.body",
        ]


def test_gzip_accept_encoding_randomized_equivalence_and_determinism():
    rng = random.Random(243)
    payload = b"deterministic payload " * 150
    tokens = [
        "gzip", "br", "identity", "*", "deflate", "GZIP",
        "gzip;q=0", "gzip;q=1", "gzip;q=0.5", "*;q=0", "*;q=0.5",
        "gzip;q=0.0;level=9", "gzip;q=abc", "gzip;q=0, *", "",
    ]
    for _ in range(80):
        lines = [rng.choice(tokens) for _ in range(rng.randint(1, 4))]
        raw = [(b"accept-encoding", line.encode("latin-1")) for line in lines]
        expected = _accepts_gzip(", ".join(lines))
        headers, _, wire = _run_gzip_payload(
            raw, payload, minimum_size=16, buffer_limit=1 << 20,
        )
        assert ("content-encoding" in headers) is expected, lines
        if expected:
            assert gzip.decompress(wire) == payload
            _, _, wire_again = _run_gzip_payload(
                raw, payload, minimum_size=16, buffer_limit=1 << 20,
            )
            assert wire_again == wire
        else:
            assert wire == payload


def test_gzip_chunked_responses_preserve_payload_across_buffer_boundary():
    rng = random.Random(244)
    for _ in range(50):
        size = rng.randint(0, 1600)
        payload = bytes(rng.randrange(32, 127) for _ in range(size))
        cuts = sorted(rng.sample(range(size + 1), min(3, size + 1)))
        bounds = [0, *cuts, size]
        chunks = [payload[a:b] for a, b in zip(bounds, bounds[1:])]
        buffer_limit = rng.choice([32, 256, 1024, 4096])
        minimum_size = 16
        raw = [(b"accept-encoding", b"gzip")]
        headers, _, wire = _run_gzip_payload(
            raw,
            payload,
            chunks=chunks,
            minimum_size=minimum_size,
            buffer_limit=buffer_limit,
        )
        should_compress = minimum_size <= size <= buffer_limit
        assert ("content-encoding" in headers) is should_compress, (
            size, buffer_limit, chunks,
        )
        if should_compress:
            assert gzip.decompress(wire) == payload
            assert int(headers["content-length"]) == len(wire)
        else:
            assert wire == payload


def test_gzip_streaming_api_stays_incremental_with_combined_headers():
    payload = b"data: one\n\n"
    raw = [(b"accept-encoding", b"br"), (b"accept-encoding", b"gzip")]
    # First chunk has more_body=True: /api streaming must pass through untouched.
    headers, sent, wire = _run_gzip_payload(
        raw,
        payload,
        chunks=[b"data: one\n\n", b"data: two\n\n"],
        path="/api/runs/run_x/events",
        content_type="text/event-stream",
        include_content_length=False,
        minimum_size=1,
        buffer_limit=1 << 20,
    )
    assert "content-encoding" not in headers
    assert "content-length" not in headers
    bodies = [m["body"] for m in sent if m["type"] == "http.response.body"]
    assert bodies == [b"data: one\n\n", b"data: two\n\n"]
    assert wire == b"data: one\n\ndata: two\n\n"
    streamed = [m for m in sent if m["type"] == "http.response.body"]
    assert streamed[0]["more_body"] is True and streamed[1]["more_body"] is False
