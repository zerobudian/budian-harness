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

    if limit <= 0 or len(text) <= limit:
        return text
    marker = "\n\n...[middle of trajectory omitted]...\n\n"
    budget = max(0, limit - len(marker))
    head = int(budget * 0.6)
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


_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)


def _has_fixed_template(value: str) -> bool:
    """True when all required headings appear once, in the fixed order."""

    headings = [match.group(1).strip().casefold() for match in _HEADING_RE.finditer(value)]
    expected = [heading.casefold() for heading in SUMMARY_SECTION_HEADINGS]
    return headings == expected


def _parse_document(value: str) -> tuple[str, dict[str, str]] | None:
    """Split a fixed-template summary into (preamble, heading -> body)."""

    if not _has_fixed_template(value):
        return None
    matches = list(_HEADING_RE.finditer(value))
    preamble = value[: matches[0].start()].strip()
    canonical = {heading.casefold(): heading for heading in SUMMARY_SECTION_HEADINGS}
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        heading = canonical[match.group(1).strip().casefold()]
        end = matches[index + 1].start() if index + 1 < len(matches) else len(value)
        sections[heading] = value[match.end():end].strip()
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
    parts_count = len(headings) + (1 if header else 0)
    headings_len = sum(len(heading) + 4 for heading in headings)  # "## " + "\n"
    overhead = (
        len(header)
        + headings_len
        + max(0, parts_count - 1) * 2
        + 1  # trailing newline
    )
    budget = limit - overhead
    if budget < 0:
        return None
    total = sum(len(body) for body in bodies)
    if total > budget:
        allocations = [max(1, budget * len(body) // total) for body in bodies]
        while sum(allocations) > budget:
            index = max(range(len(allocations)), key=allocations.__getitem__)
            if allocations[index] <= 1:
                return None
            allocations[index] -= 1
        cursor = 0
        while sum(allocations) < budget and cursor < len(allocations):
            index = cursor % len(allocations)
            if allocations[index] < len(bodies[index]):
                allocations[index] += 1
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
        rows: list[str] = []
        for source in (previous.get(heading, ""), deterministic.get(heading, "")):
            body = source.strip()
            if not body or body == "(none)" or body in rows:
                continue
            rows.append(body)
        merged[heading] = "\n".join(rows) if rows else "(none)"
    return _compose_sections(merged, limit, preamble) or ""


def section_body(summary: str, heading: str) -> str:
    """Return one canonical template section body, or empty when unparsable."""

    sections = _parse_sections(str(summary or ""))
    if sections is None:
        return ""
    return sections.get(heading, "").strip()


_RETRACTION_HINTS = (
    "retract", "revoke", "no longer", "forget", "cancel", "stop requiring",
    "don't require", "do not require", "remove the rule", "drop the rule",
    "撤回", "取消", "不用", "不再", "别再", "忽略之前", "删除这条", "删掉这条",
)


def _section_is_empty(body: str) -> bool:
    lines = [line.strip() for line in str(body or "").splitlines() if line.strip()]
    return not lines or all(
        line in {"(none)", "- (none)", "* (none)"} for line in lines
    )


def rewrite_drops_constraints(
    previous_summary: str,
    candidate_summary: str,
    new_digest: str,
) -> bool:
    """Reject a rewrite that clears recorded constraints without retraction."""

    heading = SUMMARY_SECTION_HEADINGS[3]
    previous = section_body(previous_summary, heading)
    if _section_is_empty(previous):
        return False
    candidate = section_body(candidate_summary, heading)
    if not _section_is_empty(candidate):
        return False
    lowered = str(new_digest or "").casefold()
    return not any(hint in lowered for hint in _RETRACTION_HINTS)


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
