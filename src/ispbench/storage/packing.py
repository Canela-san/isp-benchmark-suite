"""The samples of a series in one compressed value (docs/plano/04-dados.md, 4.4).

A run has thousands of probes. A row for each took 70 KB of the database per run, with a week of
measurements every half hour adding up to 25 MB. Packed, the same probes take about 10 KB, and
come back exactly as they were.

Layout: a byte with the version, the number of points (4 bytes), then, compressed with zlib, all
the times and all the values. Times are the differences between neighbors, which compress better.
Everything is little-endian, whatever the computer.
"""

from __future__ import annotations

import struct
import sys
import zlib
from array import array
from collections.abc import Sequence
from itertools import accumulate, pairwise

from ispbench.i18n import tr

VERSION = 1
LOST = -1
"""A probe without a reply. A real time is never negative."""
MOST_POINTS = 5_000_000
"""Two months of a probe per second: anything longer is not ours."""
_HEADER = struct.Struct("<BI")


def _bytes(values: array[int] | array[float]) -> bytes:
    if sys.byteorder == "big":
        values.byteswap()
    return values.tobytes()


def _pack(times: Sequence[int], values: array[int] | array[float]) -> bytes:
    steps = array("i", (b - a for a, b in pairwise((0, *times))))
    body = zlib.compress(_bytes(steps) + _bytes(values), 6)
    return _HEADER.pack(VERSION, len(times)) + body


def _unpack[V: (int, float)](data: bytes, kind: str) -> tuple[list[int], array[V]]:
    """Raises ``ValueError`` for what this module did not write: an imported file may carry
    anything, a few bytes that open into gigabytes included."""
    if len(data) < _HEADER.size:
        raise ValueError("amostras incompletas")
    version, count = _HEADER.unpack_from(data)
    if version != VERSION or count > MOST_POINTS:
        raise ValueError(f"amostras num formato desconhecido ({version}, {count})")
    steps: array[int] = array("i")
    values: array[V] = array(kind)
    size = count * (steps.itemsize + values.itemsize)
    engine = zlib.decompressobj()
    try:
        body = engine.decompress(data[_HEADER.size :], size + 1)
    except zlib.error as exc:
        raise ValueError(f"amostras danificadas: {exc}") from exc
    if len(body) != size:
        raise ValueError(tr("amostras de tamanho errado"))
    middle = count * steps.itemsize
    steps.frombytes(body[:middle])
    values.frombytes(body[middle:])
    if sys.byteorder == "big":
        steps.byteswap()
        values.byteswap()
    return list(accumulate(steps)), values


def pack_probes(samples: Sequence[tuple[int, int | None]]) -> bytes:
    """``(t_ms, rtt_us)`` per probe; ``None`` is one without a reply."""
    return _pack(
        [t for t, _ in samples],
        array("i", (LOST if rtt is None else rtt for _, rtt in samples)),
    )


def unpack_probes(data: bytes) -> tuple[tuple[int, int | None], ...]:
    times, values = _unpack(data, "i")
    return tuple((t, None if v == LOST else int(v)) for t, v in zip(times, values, strict=True))


def pack_speeds(samples: Sequence[tuple[int, float]]) -> bytes:
    """``(t_ms, mbps)`` per interval, with every digit it had."""
    return _pack([t for t, _ in samples], array("d", (mbps for _, mbps in samples)))


def unpack_speeds(data: bytes) -> tuple[tuple[int, float], ...]:
    times, values = _unpack(data, "d")
    return tuple(zip(times, map(float, values), strict=True))
