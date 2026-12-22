"""Model-maintained compaction summary helpers.

The summary is the third memory layer.  Unlike the user-instruction and
experience layers (which the model rewrites through tools during normal
turns), this layer is only rewritten when the context is compacted.  The model
receives the previous summary plus a bounded digest of the newly compacted
trajectory and must rewrite the whole summary: merge, deduplicate, and drop
stale content instead of appending forever.

This module is pure: no provider or store access.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SUMMARY_MAX_CHARS = 6000
SUMMARY_INPUT_MAX_CHARS = 48_000

SUMMARY_SECTION_HEADINGS = (
    "Decisions",
    "Files changed",
    "Current task and remaining work",
    "Constraints and pitfalls",
    "Key commands",
)

SUMMARY_SYSTEM_PROMPT = """You maintain the compaction summary for Budian Harness.

Your only task: rewrite the PREVIOUS SUMMARY together with the NEW TRAJECTORY DIGEST into one new handoff summary that fully replaces the previous summary.
- Do not append. Merge duplicates, rewrite conclusions that changed, and delete content that is stale, superseded, or no longer relevant — never drop a user preference, habit, style/format rule, constraint, or correction merely because it is small, old, mentioned once, or seems unrelated. Preserve those concisely in Constraints and pitfalls (or Current task when active) until the user explicitly retracts or supersedes them.
- Use this exact fixed template with these five level-2 headings in this order, and no other headings:
  ## Decisions
  What was decided and why; keep only decisions that still apply.
  ## Files changed
  Files created, modified, or deleted, with paths and what changed or remains unverified.
  ## Current task and remaining work
  The active objective, completed items, open items, next steps, and pending verification.
  ## Constraints and pitfalls
  User preferences and habits (even tiny or mentioned once), rejected approaches, constraints, environment constraints, failed attempts, risks, and pitfalls discovered.
  ## Key commands
  Important commands or tests run and their outcomes; omit trivial reads.
- Write "(none)" inside a section that has no content.
- Recent turns after the compaction boundary are preserved verbatim separately. Do not repeat or summarize them in this summary.
- Keep useful [trace:<event id>] pointers. Never invent event IDs, tool results, or file content.
- Current user instructions and current experience are separate memory layers. Do not copy them into this summary; reference them when needed and say they are held in those layers. If a durable user preference is not yet recorded there, keep it briefly in this summary.
- Keep the summary concise and evidence-backed: prefer exact paths, commands, outcomes, and existing [trace:<event id>] pointers over copied code, logs, or narrative. Write in English. Do not wrap the result in a Markdown code fence and do not explain what you are doing.
- Output only the rewritten summary body."""


@dataclass(slots=True)
class SummaryDraft:
    """One model rewrite request plus the fallback used if the call fails."""

    previous_summary: str
    digest: str
    directives: str = ""
    experience: str = ""
    active_user: str = ""


def _clip_middle(text: str, limit: int) -> str:
    """Keep head and tail so both old requirements and newest results survive."""

    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    marker = "\n\n...[middle of trajectory omitted]...\n\n"
    if limit <= len(marker):
        # The full marker would exceed the budget.  Keep a single-character
        # omission mark and split the rest between head and tail.
        if limit == 1:
            return "…"
        budget = limit - 1
        head = budget // 2
        tail = budget - head
        return text[:head] + "…" + (text[-tail:] if tail else "")
    budget = limit - len(marker)
    head = budget * 3 // 5
    tail = budget - head
    return text[:head] + marker + (text[-tail:] if tail else "")


def build_rewrite_messages(
    draft: SummaryDraft,
    *,
    max_digest_chars: int = SUMMARY_INPUT_MAX_CHARS,
) -> list[dict[str, str]]:
    """Messages for the summary model request (system + one user turn)."""

    sections = []
    if draft.previous_summary.strip():
        sections.append("## Previous summary\n" + draft.previous_summary.strip())
    if draft.directives.strip():
        sections.append(
            "## Current user instructions (separate memory; do not copy them, only know they are preserved elsewhere)\n"
            + draft.directives.strip()
        )
    if draft.experience.strip():
        sections.append(
            "## Current experience (separate memory; do not copy it, only know it is preserved elsewhere)\n"
            + draft.experience.strip()
        )
    if draft.active_user.strip():
        sections.append(
            "## Active user message (preserved verbatim separately; use it as context, do not copy it into the summary)\n"
            + draft.active_user.strip()
        )
    sections.append(
        "## New trajectory digest (merge and rewrite with the previous summary)\n"
        + _clip_middle(draft.digest.strip(), max_digest_chars)
    )
    sections.append(
        "Output the complete rewritten handoff summary in English.\n"
        "Use the fixed five-section template from the system prompt and keep the section headings in order."
    )
    return [
        {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(sections)},
    ]


_HEADING_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _scan_headings(
    value: str, *, allow_implicit_close: bool = True,
) -> list[tuple[int, int, str]]:
    """Return ``(line_start, line_end, heading)`` for template-level headings.

    Headings inside fenced code blocks are content, not template structure.
    When ``allow_implicit_close`` is true, a fence left unclosed by an earlier
    truncation can be closed implicitly at the next expected template heading
    so persisted history remains parseable.  The parser first scans with real
    closing fences only (``allow_implicit_close=False``) and only falls back to
    implicit closing when that cannot recover the required template headings;
    a normally closed fence quoting a template heading therefore stays content.
    """

    lines = value.split("\n")
    contents = [line[:-1] if line.endswith("\r") else line for line in lines]
    expected = [heading.casefold() for heading in SUMMARY_SECTION_HEADINGS]
    expected_index = 0
    fence_char = ""
    fence_len = 0
    headings: list[tuple[int, int, str]] = []
    offset = 0
    for index, content in enumerate(contents):
        match = _HEADING_RE.match(content)
        if fence_char:
            closing = _FENCE_RE.match(content)
            if (
                closing is not None
                and closing.group(1)[0] == fence_char
                and len(closing.group(1)) >= fence_len
                and not content[closing.end():].strip()
            ):
                fence_char = ""
                fence_len = 0
            elif (
                allow_implicit_close
                and match is not None
                and expected_index < len(expected)
                and match.group(1).strip().casefold() == expected[expected_index]
            ):
                fence_char = ""
                fence_len = 0
                headings.append(
                    (offset, offset + len(content), match.group(1).strip())
                )
                expected_index += 1
        else:
            opening = _FENCE_RE.match(content)
            if opening is not None:
                marker = opening.group(1)
                fence_char, fence_len = marker[0], len(marker)
            elif match is not None:
                headings.append(
                    (offset, offset + len(content), match.group(1).strip())
                )
                if (
                    expected_index < len(expected)
                    and match.group(1).strip().casefold() == expected[expected_index]
                ):
                    expected_index += 1
        offset += len(lines[index]) + 1
    return headings


def _template_headings(value: str) -> list[tuple[int, int, str]] | None:
    """Find headings satisfying the template, preferring real fences.

    Extra level-2 headings outside code fences are tolerated so summaries
    persisted before the stricter five-heading check (for example one with an
    added ``## Notes`` section) remain parseable.  Missing, duplicated, or
    out-of-order required headings are still rejected.
    """

    expected = [heading.casefold() for heading in SUMMARY_SECTION_HEADINGS]
    for allow_implicit_close in (False, True):
        matches = _scan_headings(
            value, allow_implicit_close=allow_implicit_close,
        )
        headings = [heading.casefold() for _, _, heading in matches]
        if any(headings.count(heading) != 1 for heading in expected):
            continue
        positions = [headings.index(heading) for heading in expected]
        if positions == sorted(positions):
            return matches
    return None


def _has_fixed_template(value: str) -> bool:
    """True when all required headings appear once, in the fixed order."""

    return _template_headings(value) is not None


def _parse_document(value: str) -> tuple[str, dict[str, str]] | None:
    """Split a fixed-template summary into (preamble, heading -> body)."""

    matches = _template_headings(value)
    if matches is None:
        return None
    canonical = {heading.casefold(): heading for heading in SUMMARY_SECTION_HEADINGS}
    sections: dict[str, str] = {heading: "" for heading in SUMMARY_SECTION_HEADINGS}
    preamble = value[: matches[0][0]].strip()
    current: str | None = None
    for index, (start, line_end, heading_text) in enumerate(matches):
        end = matches[index + 1][0] if index + 1 < len(matches) else len(value)
        key = heading_text.casefold()
        if key in canonical:
            current = canonical[key]
            sections[current] = value[line_end:end].strip()
        else:
            # Backward compatibility: keep legacy/extra sections (e.g.
            # "## Notes") by folding them into the preceding canonical section
            # instead of dropping their content.
            block = value[start:end].strip()
            if current is None:
                preamble = (preamble + "\n\n" + block).strip() if preamble else block
            else:
                existing = sections.get(current, "").strip()
                sections[current] = (
                    existing + "\n\n" + block if existing else block
                ).strip()
    return preamble, sections


def _parse_sections(value: str) -> dict[str, str] | None:
    document = _parse_document(value)
    return document[1] if document is not None else None


def _clip_body(text: str, budget: int) -> str:
    if budget <= 0:
        return ""
    if len(text) <= budget:
        return text
    if budget == 1:
        return "…"
    return text[: budget - 1].rstrip() + "…"


def _compose_sections(
    sections: dict[str, str], limit: int, preamble: str = "",
) -> str | None:
    """Render the fixed template without ever truncating later headings."""

    headings = list(SUMMARY_SECTION_HEADINGS)
    bodies = [sections.get(heading, "").strip() or "(none)" for heading in headings]
    header = str(preamble or "").strip()
    headings_len = sum(len(heading) + 4 for heading in headings)  # "## " + "\n"

    def _budget(header_value: str) -> int:
        parts_count = len(headings) + (1 if header_value else 0)
        overhead = (
            (len(header_value) if header_value else 0)
            + headings_len
            + max(0, parts_count - 1) * 2
            + 1  # trailing newline
        )
        return limit - overhead

    budget = _budget(header)
    if header and budget < len(headings):
        # The preamble is optional decoration.  Drop it rather than letting a
        # huge or over-limit preamble erase the required sections entirely.
        header = ""
        budget = _budget("")
    if budget < 0:
        return None
    total = sum(len(body) for body in bodies)
    if total > budget:
        count = len(bodies)
        if budget < count:
            return None
        # Reserve up to a quarter of the content budget for "Current task" and
        # "Constraints and pitfalls" before proportional sharing; otherwise a
        # verbose Decisions/Files section can truncate recorded user
        # preferences and constraints away.
        allocations = [1] * count
        remaining = budget - count
        priority_quota = max(1, budget // 4)
        for index in (2, 3):
            grant = min(
                len(bodies[index]) - allocations[index],
                max(0, priority_quota - allocations[index]),
                remaining,
            )
            allocations[index] += grant
            remaining -= grant
        needs = [
            max(0, len(body) - allocation)
            for body, allocation in zip(bodies, allocations)
        ]
        total_need = sum(needs)
        if remaining > 0 and total_need > 0:
            pool = remaining
            for index, need in enumerate(needs):
                grant = min(need, pool * need // total_need)
                allocations[index] += grant
                remaining -= grant
            cursor = 0
            while remaining > 0 and cursor < count * 2:
                index = cursor % count
                if allocations[index] < len(bodies[index]):
                    allocations[index] += 1
                    remaining -= 1
                cursor += 1
        bodies = [
            _clip_body(body, allocation)
            for body, allocation in zip(bodies, allocations)
        ]
    parts = [header] if header else []
    parts.extend(f"## {heading}\n{body}" for heading, body in zip(headings, bodies))
    return "\n\n".join(parts).rstrip() + "\n"


def merge_summary_fallback(
    previous_summary: str,
    deterministic_summary: str,
    *,
    limit: int = SUMMARY_MAX_CHARS,
) -> str:
    """Preserve model-written memory when a rewrite is unavailable or rejected."""

    previous_doc = _parse_document(str(previous_summary or ""))
    deterministic_doc = _parse_document(str(deterministic_summary or ""))
    previous = previous_doc[1] if previous_doc is not None else None
    deterministic = deterministic_doc[1] if deterministic_doc is not None else None
    if previous is None and deterministic is None:
        if limit <= 0:
            return ""
        return str(deterministic_summary or previous_summary or "").strip()[:limit]
    preamble = ""
    if previous_doc is not None and previous_doc[0]:
        preamble = previous_doc[0]
    elif deterministic_doc is not None:
        preamble = deterministic_doc[0]
    if previous is None:
        return _compose_sections(deterministic or {}, limit, preamble) or ""
    if deterministic is None:
        return _compose_sections(previous, limit, preamble) or ""
    merged: dict[str, str] = {}
    for heading in SUMMARY_SECTION_HEADINGS:
        merged[heading] = _merge_section_bodies(
            previous.get(heading, ""),
            deterministic.get(heading, ""),
            replace=heading == SUMMARY_SECTION_HEADINGS[2],
        )
    return _compose_sections(merged, limit, preamble) or ""


def section_body(summary: str, heading: str) -> str:
    """Return one canonical template section body, or empty when unparsable."""

    sections = _parse_sections(str(summary or ""))
    if sections is None:
        return ""
    return sections.get(heading, "").strip()


_RETRACTION_PATTERNS = (
    re.compile(r"\bretract(?:s|ed|ing)?\b", re.IGNORECASE),
    re.compile(r"\brevoke(?:s|d|ing)?\b", re.IGNORECASE),
    re.compile(r"\bno longer\b", re.IGNORECASE),
    re.compile(r"\bforget\b", re.IGNORECASE),
    re.compile(
        r"\bcancel\s+(?:that|this|the|my|previous|old|rule|preference|constraint)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bstop requiring\b", re.IGNORECASE),
    re.compile(r"\b(?:don't|do not) require\b", re.IGNORECASE),
    re.compile(
        r"\b(?:remove|drop)\s+(?:the|that|this)\s+(?:rule|constraint|preference)\b",
        re.IGNORECASE,
    ),
)
# Chinese retraction hints require an explicit retraction object/semantic
# pattern.  Bare words such as "取消", "不用", "不再", or "别再" also occur in
# ordinary requests ("不要取消这个功能", "这个问题不用管", "不再兼容旧字段")
# and must not authorize dropping recorded constraints.
_RETRACTION_ACTION_RE = re.compile(
    r"(撤回|撤销|取消|删除|删掉|废除|作废|移除|去掉|忽略)"
    r"(?:掉|了|这条|那条|所有|全部|之前|此前|原来|原先|以前|旧的?|的|\s)*"
    r"(约束|规则|偏好|限制|要求|指令|指示|习惯|设定)"
)
_NEGATED_RETRACTION_RE = re.compile(
    r"(?:不要|不用|不必|无需|不需要|不能|不可|禁止|勿|别|未|不)"
    r"[^，,。.;；!！?？\n]{0,4}$"
)
_RETRACTION_OBLIGATION_RE = re.compile(
    r"(?:不再|别再|不要再|不用再|无需再|不必再|不用|无需|不必)"
    r"(?:要求|遵守|遵循)"
)
_RETRACTION_OBJECT_FIRST_RE = re.compile(
    r"(?:之前|此前|原来|原先|以前|旧的?)(?:的)?"
    r"(?:约束|规则|偏好|限制|要求|指令|指示|习惯|设定)"
    r"(?:都|也)?(?:撤回|撤销|取消|删除|删掉|去掉|作废)"
)
_PLACEHOLDER_LINES = {"(none)", "- (none)", "* (none)"}
_CONSTRAINT_TOKEN_RE = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]", re.IGNORECASE)


def _is_placeholder_line(line: str) -> bool:
    return line.strip() in _PLACEHOLDER_LINES


def _merge_section_bodies(
    previous_body: str, deterministic_body: str, *, replace: bool = False,
) -> str:
    """Merge fallback sections without losing constraints or retaining stale state."""

    det_empty = _section_is_empty(deterministic_body)
    if replace:
        # Current task is live state: the fresh deterministic goal/plan replaces
        # the previous snapshot instead of letting an old objective coexist.
        return (previous_body if det_empty else deterministic_body).strip() or "(none)"
    rows: list[str] = []
    seen: set[str] = set()
    for source in (previous_body, deterministic_body):
        if _section_is_empty(source):
            continue
        for line in source.splitlines():
            stripped = line.strip()
            if not stripped or _is_placeholder_line(stripped) or stripped in seen:
                continue
            seen.add(stripped)
            rows.append(line.rstrip())
    return "\n".join(rows) if rows else "(none)"


def _constraint_items(body: str) -> list[str]:
    return [
        line.strip()
        for line in str(body or "").splitlines()
        if line.strip() and not _is_placeholder_line(line)
    ]


def _tokens(text: str) -> set[str]:
    return set(_CONSTRAINT_TOKEN_RE.findall(str(text).casefold()))


def _constraint_covered(item: str, candidates: list[str]) -> bool:
    normalized = item.casefold().strip()
    item_tokens = _tokens(normalized)
    for candidate in candidates:
        candidate_normalized = candidate.casefold().strip()
        if normalized in candidate_normalized:
            return True
        if item_tokens:
            overlap = len(item_tokens & _tokens(candidate_normalized))
            if overlap / len(item_tokens) >= 0.6:
                return True
    return False


def _is_negated_retraction(text: str, action_start: int) -> bool:
    window = text[max(0, action_start - 12):action_start]
    return bool(_NEGATED_RETRACTION_RE.search(window))


def _has_retraction_hint(text: str) -> bool:
    raw = str(text or "")
    if any(pattern.search(raw) for pattern in _RETRACTION_PATTERNS):
        return True
    if _RETRACTION_OBLIGATION_RE.search(raw):
        return True
    if _RETRACTION_OBJECT_FIRST_RE.search(raw):
        return True
    for match in _RETRACTION_ACTION_RE.finditer(raw):
        if not _is_negated_retraction(raw, match.start()):
            return True
    return False


def _section_is_empty(body: str) -> bool:
    lines = [line.strip() for line in str(body or "").splitlines() if line.strip()]
    return not lines or all(
        line in {"(none)", "- (none)", "* (none)"} for line in lines
    )


def rewrite_drops_constraints(
    previous_summary: str,
    candidate_summary: str,
    new_digest: str,
    *,
    user_text: str | None = None,
) -> bool:
    """Reject a rewrite that drops recorded constraints without a user retraction."""

    heading = SUMMARY_SECTION_HEADINGS[3]
    previous = section_body(previous_summary, heading)
    if _section_is_empty(previous):
        return False
    candidate = section_body(candidate_summary, heading)
    candidates = _constraint_items(candidate)
    missing = [
        item for item in _constraint_items(previous)
        if not _constraint_covered(item, candidates)
    ]
    if not missing:
        return False
    # Prefer the actual new user text when the caller supplies it; scanning the
    # whole digest would let tool output such as "cancel.py" or a cancelled UI
    # button authorise deleting user constraints.
    trigger_text = str(new_digest or "") if user_text is None else user_text
    return not _has_retraction_hint(trigger_text)


def clean_summary(
    text: str,
    *,
    limit: int = SUMMARY_MAX_CHARS,
    require_template: bool = False,
) -> str | None:
    """Normalize a model answer; ``None`` when unusable.

    With ``require_template=True`` the answer must use the fixed five-section
    template; callers then keep the deterministic template summary instead of
    persisting an unstructured model rewrite.
    """

    value = str(text or "").strip()
    if limit <= 0:
        return None
    if value.startswith("```"):
        lines = value.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            value = "\n".join(lines[1:-1]).strip()
    if not value:
        return None
    if require_template and not _has_fixed_template(value):
        return None
    if len(value) > limit:
        document = _parse_document(value)
        if document is not None:
            value = _compose_sections(document[1], limit, document[0])
            if value is None:
                return None
        else:
            value = value[:limit].rstrip()
    if require_template and not _has_fixed_template(value):
        return None
    return value or None


__all__ = [
    "SUMMARY_INPUT_MAX_CHARS",
    "SUMMARY_MAX_CHARS",
    "SUMMARY_SECTION_HEADINGS",
    "SUMMARY_SYSTEM_PROMPT",
    "SummaryDraft",
    "build_rewrite_messages",
    "clean_summary",
    "merge_summary_fallback",
    "rewrite_drops_constraints",
    "section_body",
]
