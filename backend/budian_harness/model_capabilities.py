"""Single source of truth for model reasoning-effort capabilities.

Providers configure only the native effort levels they actually support
(for example ``low/high/max``).  The harness layers two behavior tiers on top
of ``max``:

* ``ultra`` — Ultra agents-team behavior, transported as ``high``;
* ``persistent`` — persistent long-horizon behavior, transported as ``max``.

Both the API catalog (``/api/models``, ``/api/providers``), ACP declarations,
the runtime request builder and prompt guidance consume these helpers so a new
tier only has to be declared once.
"""

from __future__ import annotations

from typing import Any, Iterable

SYNTHETIC_EFFORTS = ("ultra", "persistent")
BEHAVIOR_EFFORTS = frozenset(SYNTHETIC_EFFORTS)


def normalize_efforts(values: Any) -> list[str]:
    """Return non-empty, unique effort names in declaration order."""
    if values is None:
        return []
    if isinstance(values, (str, bytes)):
        values = [values]
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def native_efforts(values: Any) -> list[str]:
    """Provider-native effort levels, excluding harness behavior tiers."""
    return [level for level in normalize_efforts(values) if level not in BEHAVIOR_EFFORTS]


def available_efforts(values: Any) -> list[str]:
    """Selectable effort levels: native levels plus derived behavior tiers."""
    levels = native_efforts(values)
    if "max" in levels:
        for tier in SYNTHETIC_EFFORTS:
            if tier not in levels:
                levels.append(tier)
    return levels


def wire_effort(effort: str | None, supported: Iterable[str] | None = None) -> str | None:
    """Map a selectable effort to the value sent on the provider wire.

    Behavior tiers never invent a provider value: ``ultra`` uses ``high`` and
    ``persistent`` uses ``max`` when supported, otherwise the highest supported
    native effort, falling back to ``high`` when no capability is known.
    """
    if effort is None:
        return None
    value = str(effort).strip()
    if not value:
        return value
    native = native_efforts(supported)
    if value == "ultra":
        return "high" if "high" in native else (native[-1] if native else "high")
    if value == "persistent":
        if "max" in native:
            return "max"
        if native:
            return native[-1]
        return "max"
    return value


def prompt_mode(effort: str | None) -> str:
    """Prompt-profile key for an effort (``standard`` for ordinary tiers)."""
    value = str(effort or "").strip().lower()
    return value if value in BEHAVIOR_EFFORTS else "standard"


def effort_capabilities(values: Any) -> dict[str, Any]:
    """Serialize the complete effort contract for one model."""
    native = native_efforts(values)
    available = available_efforts(native)
    tiers = {
        level: {
            "wire_effort": wire_effort(level, native),
            "prompt_mode": prompt_mode(level),
            "synthetic": level in BEHAVIOR_EFFORTS,
        }
        for level in available
    }
    return {
        "native_efforts": native,
        "available_efforts": available,
        "effort_tiers": tiers,
    }


__all__ = [
    "BEHAVIOR_EFFORTS",
    "SYNTHETIC_EFFORTS",
    "available_efforts",
    "effort_capabilities",
    "native_efforts",
    "normalize_efforts",
    "prompt_mode",
    "wire_effort",
]
