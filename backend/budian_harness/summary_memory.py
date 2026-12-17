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
- Do not append. Merge duplicates, rewrite conclusions that changed, and delete content that is stale, superseded, or no longer relevant.
- Use this exact fixed template with these five level-2 headings in this order, and no other headings:
  ## Decisions
  What was decided and why; keep only decisions that still apply.
  ## Files changed
  Files created, modified, or deleted, with paths and what changed or remains unverified.
  ## Current task and remaining work
  The active objective, completed items, open items, next steps, and pending verification.
  ## Constraints and pitfalls
  User constraints, environment constraints, failed attempts, risks, and pitfalls discovered.
  ## Key commands
  Important commands or tests run and their outcomes; omit trivial reads.
- Write "(none)" inside a section that has no content.
- Recent turns after the compaction boundary are preserved verbatim separately. Do not repeat or summarize them in this summary.
- Keep useful [trace:<event id>] pointers. Never invent event IDs, tool results, or file content.
- Current user instructions and current experience are separate memory layers. Do not copy them into this summary; reference them when needed and say they are held in those layers.
- Keep the summary concise and actionable. Write in English. Do not wrap the result in a Markdown code fence and do not explain what you are doing.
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
    if any(headings.count(heading) != 1 for heading in expected):
        return False
    positions = [headings.index(heading) for heading in expected]
    return positions == sorted(positions)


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
        value = value[:limit].rstrip()
    return value or None


__all__ = [
    "SUMMARY_INPUT_MAX_CHARS",
    "SUMMARY_MAX_CHARS",
    "SUMMARY_SECTION_HEADINGS",
    "SUMMARY_SYSTEM_PROMPT",
    "SummaryDraft",
    "build_rewrite_messages",
    "clean_summary",
]
