from __future__ import annotations

import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ispbench.domain.ids import new_id, timestamp_ms, uuid7, uuid7_from


@given(st.integers(min_value=0, max_value=(1 << 48) - 1), st.binary(min_size=10, max_size=10))
def test_uuid7_layout(ts_ms: int, random_bits: bytes) -> None:
    value = uuid7(ts_ms, random_bits)
    assert value.version == 7
    assert value.variant == uuid.RFC_4122
    assert timestamp_ms(value) == ts_ms


def test_uuid7_sorts_by_time() -> None:
    ids = [str(uuid7(ts)) for ts in (1_700_000_000_000, 1_700_000_000_001, 1_800_000_000_000)]
    assert ids == sorted(ids)


def test_seeded_ids_are_stable_and_distinct() -> None:
    a = uuid7_from(1_714_000_000_000, "legacy-run", "5G", "2026-04-26_10-00-00")
    b = uuid7_from(1_714_000_000_000, "legacy-run", "5G", "2026-04-26_10-00-00")
    c = uuid7_from(1_714_000_000_000, "legacy-run", "2G", "2026-04-26_10-00-00")
    assert a == b
    assert a != c


def test_seed_parts_do_not_run_together() -> None:
    assert uuid7_from(0, "ab", "c") != uuid7_from(0, "a", "bc")


def test_new_ids_are_uuid7_text() -> None:
    value = new_id()
    assert uuid.UUID(value).version == 7
    assert new_id() != value


@pytest.mark.parametrize("ts_ms", [-1, 1 << 48])
def test_timestamp_out_of_range(ts_ms: int) -> None:
    with pytest.raises(ValueError, match="out of range"):
        uuid7(ts_ms)


def test_needs_enough_random_bytes() -> None:
    with pytest.raises(ValueError, match="10 random bytes"):
        uuid7(0, b"short")


def test_timestamp_of_other_versions_is_refused() -> None:
    with pytest.raises(ValueError, match="not a UUIDv7"):
        timestamp_ms(uuid.uuid4())
