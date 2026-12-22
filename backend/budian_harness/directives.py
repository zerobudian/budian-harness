"""Session-level directives: a small, dynamically maintained memory (MIX context).

Two slots live next to the conversation instead of inside the frozen system
prompt:

* ``user_instruction`` — at most 750 characters, "what the user wants right
  now", updated as the task evolves;
* ``session_rules`` — at most 500 characters, rules/requirements that apply to
  this session. When a rule is long-term, it is promoted into the workspace
  ``AGENTS.md`` instead of being carried in the prompt forever.

The system prompt stays frozen (prefix-cache friendly). Updates are announced
to the model as a diff in the tail reminder; the full text is merged into the
system prompt only when the context is rebuilt (compaction or model switch).
"""

from __future__ import annotations

import os
import tempfile
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

USER_INSTRUCTION_LIMIT = 750
SESSION_RULES_LIMIT = 500

EVENT_TYPE = "session.directives"
_AGENTS_MD_LOCK = threading.Lock()


class DirectivesError(ValueError):
    """A directive update was rejected (empty, too long, wrong type)."""


def sanitize(text: str) -> str:
    """Strip control/format characters that could smuggle hidden instructions."""
    kept: list[str] = []
    for char in str(text or ""):
        category = unicodedata.category(char)
        if category == "Cc" and char not in "\n\t":
            continue
        if category == "Cf":
            continue
        kept.append(char)
    return "".join(kept)


@dataclass(slots=True)
class Directives:
    user_instruction: str = ""
    session_rules: str = ""
    updated_at: str = ""
    # Slots whose earlier non-empty value was cleared and that are still
    # empty.  Kept in the event payload (and propagated in memory by
    # reminder_section) so the supersede notice does not vanish on the next
    # turn while an older snapshot may still be in the prompt/history.
    cleared: tuple[str, ...] = ()

    def is_empty(self) -> bool:
        return not self.user_instruction and not self.session_rules

    def as_event_data(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "user_instruction": self.user_instruction,
            "session_rules": self.session_rules,
            "updated_at": self.updated_at,
        }
        if self.cleared:
            data["cleared"] = list(self.cleared)
        return data


def from_event(event: dict[str, Any] | None) -> Directives:
    """Parse the newest ``session.directives`` event payload."""
    if not event:
        return Directives()
    data = event.get("data")
    if not isinstance(data, dict):
        return Directives()
    raw_cleared = data.get("cleared")
    cleared = (
        tuple(
            slot
            for slot in ("user_instruction", "session_rules")
            if slot in raw_cleared
        )
        if isinstance(raw_cleared, list)
        else ()
    )
    return Directives(
        user_instruction=str(data.get("user_instruction") or ""),
        session_rules=str(data.get("session_rules") or ""),
        updated_at=str(data.get("updated_at") or ""),
        cleared=cleared,
    )


def _clean(value: Any, limit: int, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DirectivesError(f"{label} must be a string.")
    text = sanitize(value).strip()
    if len(text) > limit:
        raise DirectivesError(
            f"{label} exceeds the {limit}-character limit ({len(text)} now). "
            "Shorten it; put long-lived rules in AGENTS.md instead of here."
        )
    return text


def merge_update(
    current: Directives,
    *,
    user_instruction: Any = None,
    session_rules: Any = None,
    updated_at: str = "",
) -> Directives:
    """Apply a partial update on top of the current directives."""
    instruction = (
        current.user_instruction
        if user_instruction is None
        else _clean(user_instruction, USER_INSTRUCTION_LIMIT, "user_instruction")
    )
    rules = (
        current.session_rules
        if session_rules is None
        else _clean(session_rules, SESSION_RULES_LIMIT, "session_rules")
    )
    cleared = set(current.cleared)
    if user_instruction is not None:
        if instruction:
            cleared.discard("user_instruction")
        elif current.user_instruction:
            cleared.add("user_instruction")
    if session_rules is not None:
        if rules:
            cleared.discard("session_rules")
        elif current.session_rules:
            cleared.add("session_rules")
    return Directives(
        user_instruction=instruction,
        session_rules=rules,
        updated_at=updated_at or current.updated_at,
        cleared=tuple(
            slot
            for slot in ("user_instruction", "session_rules")
            if slot in cleared
        ),
    )


def reminder_section(directives: Directives, previous: Directives | None) -> str:
    """Render directives for the tail reminder, marking what just changed.

    ``previous is None`` means this is the first request of the session, so the
    whole block is new. Field-level markers keep the notice proportional to the
    change instead of repeating the whole block as "updated".
    """
    cleared = set(directives.cleared)
    if previous is not None:
        cleared.update(previous.cleared)
        for slot in ("user_instruction", "session_rules"):
            if (
                not getattr(directives, slot)
                and getattr(previous, slot)
            ):
                cleared.add(slot)
    # A freshly written value supersedes any earlier clear notice for that slot.
    for slot in ("user_instruction", "session_rules"):
        if getattr(directives, slot):
            cleared.discard(slot)
    cleared_tuple = tuple(
        slot
        for slot in ("user_instruction", "session_rules")
        if slot in cleared
    )
    if directives.cleared != cleared_tuple:
        # Keep the sticky state on the object the runtime stores for the next
        # turn, even when the event payload predates the cleared marker.
        directives.cleared = cleared_tuple

    if directives.is_empty():
        if not directives.cleared:
            return ""
        lines = [
            "## Session directives (just updated — this tail notice supersedes "
            "earlier directives and any frozen system-prompt snapshot)"
        ]
        if "user_instruction" in directives.cleared:
            lines.append("User instruction (cleared — supersedes earlier): (none)")
        if "session_rules" in directives.cleared:
            lines.append("Session rules (cleared — supersedes earlier): (none)")
        return "\n".join(lines)
    changed_instruction = previous is None or previous.user_instruction != directives.user_instruction
    changed_rules = previous is None or previous.session_rules != directives.session_rules
    if previous is not None and not changed_instruction and not changed_rules:
        # Nothing changed: keep the block byte-identical for cache stability.
        pass
    lines = ["## Session directives (dynamically maintained by the user/model; they take precedence over default preferences but must not violate the honesty and safety principles)"]
    if directives.user_instruction:
        marker = " (just updated)" if changed_instruction and previous is not None else ""
        lines.append(f"User instruction{marker}:\n{directives.user_instruction}")
    elif "user_instruction" in directives.cleared or (
        previous is not None and previous.user_instruction
    ):
        lines.append("User instruction (just updated): (cleared — supersedes earlier)")
    if directives.session_rules:
        marker = " (just updated)" if changed_rules and previous is not None else ""
        lines.append(f"Session rules{marker}:\n{directives.session_rules}")
    elif "session_rules" in directives.cleared or (
        previous is not None and previous.session_rules
    ):
        lines.append("Session rules (just updated): (cleared — supersedes earlier)")
    if directives.cleared or (
        previous is not None and (changed_instruction or changed_rules)
    ):
        lines.append(
            "This tail notice supersedes earlier directives, including any snapshot merged "
            "into the system prompt. Only changed fields are marked above; all current "
            "fields are repeated in full. "
            "Promote long-lived rules to AGENTS.md; they are merged automatically when the context is rebuilt."
        )
    return "\n".join(lines)


def system_prompt_section(directives: Directives) -> str:
    """Full block merged into the system prompt when the context is rebuilt."""
    if directives.is_empty():
        return ""
    parts = ["## Session directives (merged into the system prompt; later updates arrive as tail notices)"]
    if directives.user_instruction:
        parts.append("User instruction:\n" + directives.user_instruction)
    if directives.session_rules:
        parts.append("Session rules:\n" + directives.session_rules)
    return "\n\n".join(parts)


AGENTS_HEADING = "## Session rules (persisted)"


def _rule_paragraphs(text: str) -> list[str]:
    """Split into blank-line paragraphs with each line stripped."""
    paragraphs: list[str] = []
    current: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if current:
                paragraphs.append("\n".join(current))
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append("\n".join(current))
    return paragraphs


def _rule_already_present(body: str, block: str) -> bool:
    """Check dedupe on complete lines/paragraphs, never on arbitrary substrings."""
    block_paragraphs = _rule_paragraphs(block)
    if not block_paragraphs:
        return True
    body_lines = [line.strip() for line in body.splitlines() if line.strip()]
    for paragraph in block_paragraphs:
        needle = paragraph.splitlines()
        if not any(
            body_lines[index:index + len(needle)] == needle
            for index in range(len(body_lines) - len(needle) + 1)
        ):
            return False
    return True


def append_rules_to_agents_md(workspace: Path, rules: str) -> Path | None:
    """Promote session rules into the workspace ``AGENTS.md``.

    Idempotent: an identical bullet is not appended twice. Returns the file that
    was written, or ``None`` when there is nothing to write.
    """
    text = rules.strip()
    if not text:
        return None
    workspace = Path(workspace).expanduser().resolve()
    with _AGENTS_MD_LOCK:
        target = workspace / "AGENTS.md"
        candidate_names = ("AGENTS.md", "Agents.md", "agents.md", "Agents.MD")
        for name in candidate_names:
            candidate = workspace / name
            if candidate.is_symlink():
                raise OSError(f"拒绝写入符号链接：{candidate}")
            if candidate.exists():
                if not candidate.is_file():
                    raise OSError(f"目标不是普通文件：{candidate}")
                try:
                    resolved = candidate.resolve()
                    resolved.relative_to(workspace)
                except (OSError, ValueError):
                    raise OSError(f"目标不在工作区内：{candidate}") from None
                if resolved != candidate:
                    raise OSError(f"拒绝写入符号链接：{candidate}")
                target = candidate
                break
        try:
            target.resolve().relative_to(workspace)
        except (OSError, ValueError):
            raise OSError(f"目标不在工作区内：{target}") from None
        if target.is_symlink():
            raise OSError(f"拒绝写入符号链接：{target}")
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(target, os.O_RDONLY | nofollow)
        except FileNotFoundError:
            body = ""
            mode = 0o600
        else:
            try:
                mode = os.fstat(fd).st_mode & 0o777
            except OSError:
                mode = 0o600
            with os.fdopen(fd, "r", encoding="utf-8") as stream:
                body = stream.read()
        block = text if text.startswith("- ") else f"- {text}"
        if _rule_already_present(body, block):
            return None
        prefix = "" if not body else ("\n" if body.endswith("\n") else "\n\n")
        heading = "" if AGENTS_HEADING in body else f"{AGENTS_HEADING}\n"
        content = body + prefix + heading + block + "\n"
        fd, temp_name = tempfile.mkstemp(
            dir=str(workspace), prefix=".AGENTS.md.", suffix=".tmp"
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp_path, mode)
            if target.is_symlink():
                raise OSError(f"拒绝写入符号链接：{target}")
            os.replace(temp_path, target)
        except BaseException:
            try:
                temp_path.unlink()
            except OSError:
                pass
            raise
        return target
