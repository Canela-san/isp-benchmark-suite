"""Periods of the day (docs/plano/03-metodologia.md, 3.11), in the time zone where each run
happened."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from enum import StrEnum

from ispbench.i18n import N_


class Period(StrEnum):
    DAWN = "dawn"
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"


LABELS = {
    Period.DAWN: N_("madrugada"),
    Period.MORNING: N_("manhã"),
    Period.AFTERNOON: N_("tarde"),
    Period.EVENING: N_("noite"),
}
HOURS = {
    Period.DAWN: N_("0h às 6h"),
    Period.MORNING: N_("6h às 12h"),
    Period.AFTERNOON: N_("12h às 18h"),
    Period.EVENING: N_("18h às 24h"),
}
PEAK_HOURS = range(19, 23)
"""19h to 23h: when most homes use the internet at the same time."""


def period_of(moment: datetime) -> Period:
    hour = moment.hour
    if hour < 6:
        return Period.DAWN
    if hour < 12:
        return Period.MORNING
    if hour < 18:
        return Period.AFTERNOON
    return Period.EVENING


def shares(moments: Iterable[datetime]) -> dict[Period, float]:
    counts = Counter(period_of(m) for m in moments)
    total = sum(counts.values())
    return {p: (counts[p] / total if total else 0.0) for p in Period}


def distance(a: dict[Period, float], b: dict[Period, float]) -> float:
    """Total variation distance between two distributions of periods: 0 identical, 1 disjoint."""
    return 0.5 * sum(abs(a[p] - b[p]) for p in Period)


def dominant(share: dict[Period, float]) -> tuple[Period, float]:
    period = max(Period, key=lambda p: share[p])
    return period, share[period]
