from __future__ import annotations

import secrets
import time


_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def _encode(value: int, width: int) -> str:
    chars = []
    for _ in range(width):
        value, rem = divmod(value, 32)
        chars.append(_ALPHABET[rem])
    return "".join(reversed(chars))


def new_id(prefix: str) -> str:
    """Time-sortable, collision-resistant identifier."""
    millis = int(time.time() * 1000)
    randomness = secrets.randbits(80)
    return f"{prefix}_{_encode(millis, 10)}{_encode(randomness, 16)}"
