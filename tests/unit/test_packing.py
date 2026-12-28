from __future__ import annotations

import struct
import zlib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ispbench.storage import packing

TIMES = st.integers(min_value=0, max_value=2**31 - 1)


@given(st.lists(st.tuples(TIMES, st.none() | st.integers(0, 2**31 - 1))))
def test_probes_come_back_as_they_were(samples: list[tuple[int, int | None]]) -> None:
    assert packing.unpack_probes(packing.pack_probes(samples)) == tuple(samples)


@given(st.lists(st.tuples(TIMES, st.floats(0, 1e6))))
def test_speeds_come_back_with_every_digit(samples: list[tuple[int, float]]) -> None:
    assert packing.unpack_speeds(packing.pack_speeds(samples)) == tuple(samples)


def test_a_long_series_is_a_tenth_of_its_rows() -> None:
    samples = [(i * 200, None if i % 97 == 0 else 9000 + (i * 37) % 900) for i in range(3000)]
    assert len(packing.pack_probes(samples)) < 12_000


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x01\x02",
        struct.pack("<BI", 9, 1) + zlib.compress(b"\0" * 8),
        struct.pack("<BI", 1, 2**32 - 1) + zlib.compress(b"\0" * 8),
        struct.pack("<BI", 1, 2) + b"nada disso",
        struct.pack("<BI", 1, 1) + zlib.compress(b"\0" * 50_000_000),
    ],
    ids=["empty", "short", "version", "count", "garbage", "bomb"],
)
def test_what_this_app_did_not_write_is_refused(data: bytes) -> None:
    with pytest.raises(ValueError, match="amostras"):
        packing.unpack_probes(data)
