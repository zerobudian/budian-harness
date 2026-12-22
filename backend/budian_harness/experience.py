"""Session-level experience: a small, dynamically maintained memory.

Unlike the compaction summary (which is rewritten at compaction time), the
experience list is maintained by the model itself during the session with the
``update_experience`` tool.  Entries are reusable lessons, verified facts or
repeated failure patterns; progress and task state belong in the plan/goal and
must not be stored here.

The latest payload is an independent event (``session.experience``) and is
injected next to the conversation, never folded into the compaction summary.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .directives import sanitize

EVENT_TYPE = "session.experience"
EXPERIENCE_LIMIT = 1200
EXPERIENCE_MAX_ITEMS = 12
ITEM_LIMIT = 300


class ExperienceError(ValueError):
    """An experience update was rejected (wrong type, too many, too long)."""


def _normalize_items(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ExperienceError("entries must be an array of strings; pass [] to clear it.")
    items: list[str] = []
    seen: set[str] = set()
    for raw in value:
        if not isinstance(raw, str):
            raise ExperienceError("Every experience entry must be a string.")
        text = sanitize(raw).strip()
        if not text:
            continue
        if len(text) > ITEM_LIMIT:
            raise ExperienceError(
                f"An experience entry exceeds the {ITEM_LIMIT}-character limit ({len(text)} now). "
                "Rewrite it as a short reusable conclusion."
            )
        if text in seen:
            continue
        seen.add(text)
        items.append(text)
    if len(items) > EXPERIENCE_MAX_ITEMS:
        raise ExperienceError(
            f"At most {EXPERIENCE_MAX_ITEMS} experience entries are allowed ({len(items)} now); "
            "merge or delete stale entries."
        )
    total = sum(len(item) for item in items)
    if total > EXPERIENCE_LIMIT:
        raise ExperienceError(
            f"Total experience length exceeds {EXPERIENCE_LIMIT} characters ({total} now); "
            "delete stale entries or merge duplicates."
        )
    return items


@dataclass(slots=True)
class Experience:
    entries: list[str] = None  # type: ignore[assignment]
    updated_at: str = ""
    # Entries removed from earlier snapshots that are still absent.  Kept in
    # the event payload (and propagated by reminder_section) so the "removed"
    # supersede notice persists while an old snapshot may still be present.
    removed: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.entries is None:
            self.entries = []
        # Defensive: tolerate an old/broken event payload.
        try:
            self.entries = _normalize_items(list(self.entries))
        except ExperienceError:
            self.entries = []

    def is_empty(self) -> bool:
        return not self.entries

    def as_event_data(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "entries": list(self.entries),
            "updated_at": self.updated_at,
        }
        if self.removed:
            data["removed"] = list(self.removed)
        return data


def from_event(event: dict[str, Any] | None) -> Experience:
    """Parse the newest ``session.experience`` event payload."""
    if not event:
        return Experience()
    data = event.get("data")
    if not isinstance(data, dict):
        return Experience()
    raw_removed = data.get("removed")
    removed: list[str] = []
    if isinstance(raw_removed, list):
        for item in raw_removed:
            if isinstance(item, str) and item and item not in removed:
                removed.append(item)
    return Experience(
        entries=list(data.get("entries") or []),
        updated_at=str(data.get("updated_at") or ""),
        removed=tuple(removed),
    )


def replace(current: Experience, entries: Any, *, updated_at: str = "") -> Experience:
    """Full replacement: the model must keep/drop/merge entries explicitly."""
    items = _normalize_items(entries)
    removed: list[str] = []
    for item in (*current.removed, *current.entries):
        if item not in items and item not in removed:
            removed.append(item)
    if len(removed) > EXPERIENCE_MAX_ITEMS:
        removed = removed[-EXPERIENCE_MAX_ITEMS:]
    bounded: list[str] = []
    total = 0
    for item in reversed(removed):
        if total + len(item) > EXPERIENCE_LIMIT:
            break
        bounded.append(item)
        total += len(item)
    removed = list(reversed(bounded))
    return Experience(
        entries=items,
        updated_at=updated_at or current.updated_at,
        removed=tuple(removed),
    )


def reminder_section(experience: Experience, previous: Experience | None) -> str:
    """Render the current experience list for the tail reminder.

    Unchanged blocks stay byte-identical; only a real change gets a marker.
    """
    removed: list[str] = [
        item
        for item in experience.removed
        if item not in experience.entries
    ]
    if previous is not None:
        for item in (*previous.removed, *previous.entries):
            if item not in experience.entries and item not in removed:
                removed.append(item)
    if tuple(removed) != experience.removed:
        # Keep the sticky state on the object the runtime stores for the next
        # turn, even when the event payload predates the removed marker.
        experience.removed = tuple(removed)
    if experience.is_empty():
        if not experience.removed:
            return ""
        return (
            "## Session experience (just updated — this tail notice supersedes "
            "earlier experience and any frozen system-prompt snapshot)\n"
            "- (all entries cleared — supersedes earlier)"
        )
    changed = previous is None or previous.entries != experience.entries
    header = "## Session experience (dynamically maintained by the model; rewrite, merge, and delete stale entries)"
    if previous is not None and changed:
        header += " (just updated)"
    lines = [header]
    if experience.removed or (previous is not None and changed):
        lines.append(
            "This tail notice supersedes earlier experience, including any snapshot "
            "merged into the system prompt."
        )
    lines.extend(f"- {item}" for item in experience.entries)
    if experience.removed:
        lines.append("Removed (no longer applies):")
        lines.extend(f"- {item}" for item in experience.removed)
    return "\n".join(lines)


def system_prompt_section(experience: Experience) -> str:
    """Full block merged into the system prompt when the context is rebuilt."""
    if experience.is_empty():
        return ""
    lines = ["## Session experience (merged into the system prompt; later updates arrive as tail notices)"]
    lines.extend(f"- {item}" for item in experience.entries)
    return "\n".join(lines)


__all__ = [
    "EVENT_TYPE",
    "EXPERIENCE_LIMIT",
    "EXPERIENCE_MAX_ITEMS",
    "Experience",
    "ExperienceError",
    "from_event",
    "reminder_section",
    "replace",
    "system_prompt_section",
]
