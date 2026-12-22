"""Positional diff fast-path equivalence regressions (round 3)."""
from __future__ import annotations

import difflib
import random

from budian_harness.tools.files import (
    _positional_opcodes_if_safe,
    build_diff,
)


def _reference(old: str, new: str, path: str) -> str:
    lines = list(difflib.unified_diff(
        old.splitlines(),
        new.splitlines(),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="",
    ))
    return "\n".join(lines)[:120_000]


def test_positional_fast_path_matches_sequence_matcher_exactly() -> None:
    rng = random.Random(20261221)
    for _ in range(400):
        size = rng.randint(0, 40)
        old = [f"line-{index}-{rng.random()}" for index in range(size)]
        new = list(old)
        for index in rng.sample(range(size), k=rng.randint(0, size)):
            new[index] = f"changed-{index}-{rng.random()}"
        expected = difflib.SequenceMatcher(
            None, old, new, autojunk=False,
        ).get_opcodes()
        fast = _positional_opcodes_if_safe(old, new)
        assert fast == expected
        old_text = "\n".join(old) + ("\n" if old else "")
        new_text = "\n".join(new) + ("\n" if new else "")
        plus, minus, diff = build_diff(old_text, new_text, "f.py")
        assert diff == _reference(old_text, new_text, "f.py")
        ref_ops = expected
        assert minus == sum(i2 - i1 for tag, i1, i2, _j1, _j2 in ref_ops
                            if tag in {"replace", "delete"})
        assert plus == sum(j2 - j1 for tag, _i1, _i2, j1, j2 in ref_ops
                           if tag in {"replace", "insert"})


def test_unsafe_shapes_fall_back_to_sequence_matcher() -> None:
    # Insert/delete changes length.
    assert _positional_opcodes_if_safe(["a", "b"], ["a", "b", "c"]) is None
    # Duplicate line in one side.
    assert _positional_opcodes_if_safe(["a", "a"], ["a", "b"]) is None
    # Shared line moved to a different index.
    assert _positional_opcodes_if_safe(["a", "b"], ["b", "a"]) is None
    # Fallback output still matches difflib byte-for-byte.
    old = "a\nb\nc\nd\n"
    new = "a\nx\nb\nc\nnew\n"
    assert build_diff(old, new, "m.py")[2] == _reference(old, new, "m.py")
