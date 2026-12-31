"""What changed in a connection, and since when (docs/metodologia.md, "O que mudou").

The days are lined up, and every place where they could be cut in two is tried. The cut that parts
them best is a change only if chance would hardly make one like it **anywhere** (each place tried
counts against it), and if the difference is one that people notice.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from ispbench.analysis.compare import Runs, Sample, threshold_of
from ispbench.analysis.compare import sample as sample_of
from ispbench.analysis.metrics import HIGHER_IS_BETTER, RunMetrics
from ispbench.analysis.student import both_tails

WATCHED = ("download_mbps", "upload_mbps", "latency_ms", "bufferbloat_ms", "stability")
SIDE_DAYS = 4
"""Fewer days than this on a side of the cut could be a bad weekend."""
SURE, LIKELY = 0.01, 0.05
FLOOR = 0.02
"""Days that repeat to the decimal are not that certain: at least this share of the value."""


@dataclass(frozen=True, slots=True)
class Change:
    metric: str
    since: date
    before: float
    after: float
    chance: float
    """How often days that did not change would show a cut like this one."""

    @property
    def diff(self) -> float:
        return self.after - self.before

    @property
    def better(self) -> bool:
        return (self.diff > 0) == (self.metric in HIGHER_IS_BETTER)

    @property
    def sure(self) -> bool:
        return self.chance < SURE


def _daily(runs: Sequence[RunMetrics], metric: str) -> list[tuple[date, float]]:
    points = Runs(runs).points(metric)
    by_day: dict[date, list[float]] = {}
    for day, value in points:
        if isinstance(day, date):
            by_day.setdefault(day, []).append(value)
    found = []
    for day in sorted(by_day):
        middle = sample_of([(day, v) for v in by_day[day]], metric).value
        if middle is not None:
            found.append((day, middle))
    return found


def _chance(a: Sample, b: Sample, tried: int) -> float:
    count_a, count_b = len(a.days), len(b.days)
    low = (FLOOR * abs(statistics.fmean((*a.days, *b.days)))) ** 2
    part_a, part_b = max(a.spread, low) / count_a, max(b.spread, low) / count_b
    if part_a + part_b == 0:
        return 1.0
    freedom = (part_a + part_b) ** 2 / (part_a**2 / (count_a - 1) + part_b**2 / (count_b - 1))
    apart = abs((b.value or 0.0) - (a.value or 0.0)) / math.sqrt(part_a + part_b)
    return min(1.0, both_tails(apart, freedom) * tried)


def _best_cut(days: Sequence[tuple[date, float]], metric: str) -> tuple[int, Change] | None:
    values = [v for _, v in days]
    places = range(SIDE_DAYS, len(values) - SIDE_DAYS + 1)
    best: tuple[int, Change] | None = None
    for at in places:
        a, b = Sample(at, tuple(values[:at])), Sample(len(values) - at, tuple(values[at:]))
        before, after = a.value or 0.0, b.value or 0.0
        if abs(after - before) < threshold_of(metric, before):
            continue
        chance = _chance(a, b, len(places))
        if chance < LIKELY and (best is None or chance < best[1].chance):
            best = at, Change(metric, days[at][0], before, after, chance)
    return best


def last_change(runs: Sequence[RunMetrics], metric: str) -> Change | None:
    """The most recent one: after each cut, the days that follow it are looked at again."""
    days = _daily(runs, metric)
    found: Change | None = None
    while (cut := _best_cut(days, metric)) is not None:
        at, found = cut
        days = days[at:]
    return found


def changes(runs: Sequence[RunMetrics], metrics: Sequence[str] = WATCHED) -> list[Change]:
    """The newest first."""
    found = [c for metric in metrics if (c := last_change(runs, metric)) is not None]
    return sorted(found, key=lambda c: (c.since, -c.chance), reverse=True)


# --- today ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Today:
    metric: str
    value: float
    usual: float
    odd: bool
    """Out of what the last weeks showed, by more than people notice."""

    @property
    def better(self) -> bool:
        return (self.value > self.usual) == (self.metric in HIGHER_IS_BETTER)


def today(
    runs: Sequence[RunMetrics], metric: str, day: date, *, back: int = 28, least: int = 5
) -> Today | None:
    """The day against the ones before it. ``None`` without runs today, or with few days before."""
    days = _daily(runs, metric)
    now = next((v for d, v in days if d == day), None)
    before = [v for d, v in days if day - timedelta(days=back) <= d < day]
    if now is None or len(before) < least:
        return None
    usual = statistics.median(before)
    far = max(threshold_of(metric, usual), 2 * statistics.pstdev(before))
    return Today(metric, now, usual, abs(now - usual) > far)


# --- the month ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Month:
    month: str
    """``2026-12``."""
    runs: int
    days: int
    values: tuple[tuple[str, float], ...]
    """The mean of the days, of each metric."""
    before: tuple[tuple[str, float], ...] = ()
    best: tuple[date, float] | None = None
    worst: tuple[date, float] | None = None
    """The day with the best and with the worst usual download."""

    def of(self, metric: str) -> float | None:
        return dict(self.values).get(metric)

    def was(self, metric: str) -> float | None:
        return dict(self.before).get(metric)


def _values(runs: Sequence[RunMetrics], metrics: Sequence[str]) -> tuple[tuple[str, float], ...]:
    found = []
    for metric in metrics:
        days = _daily(runs, metric)
        if days:
            found.append((metric, statistics.fmean(v for _, v in days)))
    return tuple(found)


def month_of(
    runs: Sequence[RunMetrics], month: str, metrics: Sequence[str] = WATCHED
) -> Month | None:
    first = date.fromisoformat(f"{month}-01")
    previous = f"{first - timedelta(days=1):%Y-%m}"
    by_month: dict[str, list[RunMetrics]] = {month: [], previous: []}
    for m in runs:
        key = f"{m.local_time:%Y-%m}"
        if key in by_month:
            by_month[key].append(m)
    here = by_month[month]
    if not here:
        return None
    downs = _daily(here, "download_mbps")
    many = len(downs) >= 3
    return Month(
        month, len(here), len({m.local_time.date() for m in here}), _values(here, metrics),
        _values(by_month[previous], metrics),
        max(downs, key=lambda d: d[1]) if many else None,
        min(downs, key=lambda d: d[1]) if many else None,
    )  # fmt: skip


__all__ = ["Change", "Month", "Today", "changes", "last_change", "month_of", "today"]
