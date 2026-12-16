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

from dataclasses import dataclass

SUMMARY_MAX_CHARS = 6000
SUMMARY_INPUT_MAX_CHARS = 48_000

SUMMARY_SYSTEM_PROMPT = """You maintain the compaction summary for Budian Harness.

Your only task: rewrite the PREVIOUS SUMMARY together with the NEW TRAJECTORY DIGEST into one new handoff summary that fully replaces the previous summary.
- Do not append. Merge duplicates, rewrite conclusions that changed, and delete content that is stale, superseded, or no longer relevant.
- Keep what still matters: active conclusions, key decisions and reasons, open risks and items awaiting verification, important files and operation outcomes.
- Keep useful [trace:<event id>] pointers. Never invent event IDs, tool results, or file content.
- Current user instructions and current experience are separate memory layers. Do not copy them into this summary; reference them when needed and say they are held in those layers.
- Organize by importance and keep it concise and actionable. Write in English. Do not wrap the result in a Markdown code fence and do not explain what you are doing.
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
    sections.append("Output the complete rewritten handoff summary in English.")
    return [
        {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(sections)},
    ]


def clean_summary(text: str, *, limit: int = SUMMARY_MAX_CHARS) -> str | None:
    """Normalize a model answer; ``None`` when unusable."""

    value = str(text or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            value = "\n".join(lines[1:-1]).strip()
    if not value:
        return None
    if len(value) > limit:
        value = value[:limit].rstrip()
    return value or None


__all__ = [
    "SUMMARY_INPUT_MAX_CHARS",
    "SUMMARY_MAX_CHARS",
    "SUMMARY_SYSTEM_PROMPT",
    "SummaryDraft",
    "build_rewrite_messages",
    "clean_summary",
]
