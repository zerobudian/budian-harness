"""Pure helpers for resolving ``@token`` references in user text.

The runtime can call :func:`resolve_mentions` before building a prompt so that
``@README.md`` or ``@my-skill`` inlines a file or a Skill's ``SKILL.md``.  This
module has no runtime dependency: it only reads local files and the optional
``SkillManager`` passed in by the caller, and it never mutates its inputs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

MAX_CONTENT_BYTES = 20 * 1024

# A token ends at whitespace or common punctuation.  Dots and slashes stay in
# the token because they are part of file names and relative paths.
MENTION_PATTERN = re.compile(
    r"(?<![\w@])@([^\s@,;:!?，。；：！？、'\"()（）\[\]【】{}<>《》]+)"
)
_TRAILING_DOTS = "."


def _clean_token(raw: str) -> str:
    """Drop sentence-ending periods while keeping names like ``.env``."""
    return raw.rstrip(_TRAILING_DOTS)


def _read_file(token: str, root: Path) -> dict[str, Any] | None:
    try:
        candidate = (root / token).expanduser().resolve()
        # Mentions must stay inside the session workspace.
        candidate.relative_to(root)
        if not candidate.is_file():
            return None
        with candidate.open("rb") as handle:
            raw = handle.read(MAX_CONTENT_BYTES)
    except (OSError, RuntimeError, ValueError):
        return None
    return {
        "kind": "file",
        "name": token,
        "path": str(candidate),
        "content": raw.decode("utf-8", "replace"),
    }


def _read_skill(token: str, skill_manager: Any) -> dict[str, Any] | None:
    if skill_manager is None:
        return None
    getter = getattr(skill_manager, "get_skill", None)
    if not callable(getter):
        return None
    skill = getter(token)
    if not isinstance(skill, dict):
        return None
    content = skill.get("content")
    if not isinstance(content, str):
        return None
    directory = skill.get("path")
    skill_md = Path(directory) / "SKILL.md" if isinstance(directory, str) and directory else None
    return {
        "kind": "skill",
        "name": token,
        "path": str(skill_md) if skill_md is not None else "",
        "content": content.encode("utf-8")[:MAX_CONTENT_BYTES].decode("utf-8", "replace"),
    }


def resolve_mentions(
    text: str,
    workspace: Path,
    skill_manager: Any = None,
) -> dict[str, Any]:
    """Resolve every ``@token`` in ``text`` into a file or Skill reference.

    Returns ``{"text": <original text>, "mentions": [...],
    "unresolved": [...]}``.  Resolved entries are ``{"kind", "name", "path",
    "content"}``; entries are de-duplicated in first-seen order and the input
    text is returned unchanged.
    """

    if not isinstance(text, str):
        text = str(text)
    root = Path(workspace).expanduser().resolve()

    mentions: list[dict[str, Any]] = []
    unresolved: list[str] = []
    seen: set[str] = set()
    for match in MENTION_PATTERN.finditer(text):
        token = _clean_token(match.group(1))
        if not token or token in seen:
            continue
        seen.add(token)
        # Files win over Skills when both use the same name.
        item = _read_file(token, root) or _read_skill(token, skill_manager)
        if item is None:
            unresolved.append(token)
        else:
            mentions.append(item)

    return {"text": text, "mentions": mentions, "unresolved": unresolved}


__all__ = ["MAX_CONTENT_BYTES", "MENTION_PATTERN", "resolve_mentions"]
