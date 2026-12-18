"""UUIDv7 identifiers (RFC 9562).

They sort by creation time and do not collide when data from two people is merged, which the
``.ispbench`` exchange format relies on. New ids come from the standard library; this module adds
the deterministic variant that imports need.
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid

_TS_MASK = (1 << 48) - 1
_RAND_A_MASK = (1 << 12) - 1
_RAND_B_MASK = (1 << 62) - 1


def uuid7(ts_ms: int | None = None, random_bits: bytes | None = None) -> uuid.UUID:
    """A UUIDv7 for ``ts_ms`` (Unix milliseconds; now by default).

    ``random_bits`` (at least 10 bytes) fills the 74 random bits; by default they come from the OS.
    """
    if ts_ms is None:
        ts_ms = time.time_ns() // 1_000_000
    if ts_ms < 0 or ts_ms > _TS_MASK:
        raise ValueError(f"timestamp out of range for UUIDv7: {ts_ms}")
    raw = random_bits if random_bits is not None else os.urandom(10)
    if len(raw) < 10:
        raise ValueError("UUIDv7 needs at least 10 random bytes")
    rand = int.from_bytes(raw[:10], "big")  # 80 bits; 74 are used
    rand_a = (rand >> 62) & _RAND_A_MASK
    rand_b = rand & _RAND_B_MASK
    value = (ts_ms & _TS_MASK) << 80
    value |= 0x7 << 76
    value |= rand_a << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_from(ts_ms: int, *seed: str) -> uuid.UUID:
    """A deterministic UUIDv7: same timestamp and seed, same id.

    Used where importing the same data twice must not create duplicates (legacy files).
    """
    digest = hashlib.sha256("\x1f".join(seed).encode("utf-8")).digest()
    return uuid7(ts_ms, digest)


def new_id() -> str:
    """A fresh UUIDv7 as text, the form stored in the database."""
    return str(uuid.uuid7())


def timestamp_ms(value: str | uuid.UUID) -> int:
    """The Unix milliseconds carried by a UUIDv7."""
    as_uuid = value if isinstance(value, uuid.UUID) else uuid.UUID(value)
    if as_uuid.version != 7:
        raise ValueError(f"not a UUIDv7: {as_uuid}")
    return as_uuid.int >> 80
