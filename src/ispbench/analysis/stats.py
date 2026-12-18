"""Statistics of probes and throughput samples (docs/plano/03-metodologia.md, 3.9).

Every function takes the values it summarizes and returns ``None`` when there is nothing to
summarize: a target that never answered has no latency, not a latency of 0 ms.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

DECIMALS = 3
"""Stored values keep microsecond precision (milliseconds with three decimals)."""


def _round(value: float | None, digits: int = DECIMALS) -> float | None:
    return None if value is None else round(value, digits)


def percentile(values: Iterable[float], q: float) -> float | None:
    """The ``q``-th percentile, interpolating linearly between ranks.

    This is method 7 of Hyndman and Fan (1996), the default of numpy, R and spreadsheets, so the
    numbers can be checked with any of them.

    >>> percentile([1, 2, 3, 4], 50)
    2.5
    """
    if not 0 <= q <= 100:
        raise ValueError(f"percentile must be between 0 and 100, got {q}")
    ordered = sorted(values)
    if not ordered:
        return None
    position = (len(ordered) - 1) * q / 100
    low = math.floor(position)
    high = math.ceil(position)
    return float(ordered[low] + (ordered[high] - ordered[low]) * (position - low))


def median(values: Iterable[float]) -> float | None:
    return percentile(values, 50)


def mean(values: Sequence[float]) -> float | None:
    return math.fsum(values) / len(values) if values else None


def pstdev(values: Sequence[float]) -> float | None:
    """Population standard deviation, the same quantity as the ``mdev`` of ``ping``."""
    if not values:
        return None
    center = math.fsum(values) / len(values)
    return math.sqrt(math.fsum((v - center) ** 2 for v in values) / len(values))


def jitter(rtts_in_order: Sequence[float]) -> float | None:
    """Mean absolute difference between consecutive replies (delay variation, RFC 3550 spirit).

    Lost probes are skipped: the difference is taken between the replies that arrived. Needs at
    least two replies.

    >>> jitter([10, 12, 11, 15])
    2.333
    """
    if len(rtts_in_order) < 2:
        return None
    diffs = [abs(b - a) for a, b in pairwise(rtts_in_order)]
    return _round(math.fsum(diffs) / len(diffs))


def max_loss_burst(replied: Iterable[bool]) -> int:
    """The longest run of consecutive probes without a reply."""
    longest = current = 0
    for ok in replied:
        current = 0 if ok else current + 1
        longest = max(longest, current)
    return longest


@dataclass(frozen=True, slots=True)
class RttSummary:
    sent: int
    received: int
    loss_pct: float
    min_ms: float | None
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None
    mean_ms: float | None
    stdev_ms: float | None
    jitter_ms: float | None
    max_loss_burst: int


def summarize_rtts(rtts_us: Sequence[int | None]) -> RttSummary:
    """Summary of a series of probes in the order they were sent. ``None`` is a lost probe."""
    sent = len(rtts_us)
    replies_ms = [rtt / 1000 for rtt in rtts_us if rtt is not None]
    received = len(replies_ms)
    loss = 0.0 if sent == 0 else round(100 * (sent - received) / sent, 3)
    return RttSummary(
        sent=sent,
        received=received,
        loss_pct=loss,
        min_ms=_round(min(replies_ms)) if replies_ms else None,
        p50_ms=_round(percentile(replies_ms, 50)),
        p95_ms=_round(percentile(replies_ms, 95)),
        p99_ms=_round(percentile(replies_ms, 99)),
        max_ms=_round(max(replies_ms)) if replies_ms else None,
        mean_ms=_round(mean(replies_ms)),
        stdev_ms=_round(pstdev(replies_ms)),
        jitter_ms=jitter(replies_ms),
        max_loss_burst=max_loss_burst(rtt is not None for rtt in rtts_us),
    )


@dataclass(frozen=True, slots=True)
class ThroughputSummary:
    mbps_mean: float | None
    """Bytes after the warm-up divided by the time after the warm-up."""
    mbps_p50: float | None
    mbps_p90: float | None


def summarize_throughput(
    samples: Sequence[tuple[int, float]], *, measured_bytes: int, measured_s: float
) -> ThroughputSummary:
    """``samples`` are the 250 ms intervals after the warm-up; the byte count covers the same
    window."""
    values = [mbps for _, mbps in samples]
    average = measured_bytes * 8 / measured_s / 1e6 if measured_s > 0 and values else None
    return ThroughputSummary(
        mbps_mean=_round(average, 2),
        mbps_p50=_round(percentile(values, 50), 2),
        mbps_p90=_round(percentile(values, 90), 2),
    )
