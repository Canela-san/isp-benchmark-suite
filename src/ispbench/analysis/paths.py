"""The way the data goes, over the days: whether it changed, and whether a server close by is
reached the long way around (docs/metodologia.md, "Caminho e interferência")."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

NEAR = ("valve-gru", "aws-sa")
"""Targets that are in São Paulo: their time says how far the data went."""
AROUND_MS = 90.0
"""No place of Brazil is farther than about 3 600 km from São Paulo: 36 ms there and back in a
straight fiber. More than twice that at the best of times, and the data probably left the country,
or went through a satellite."""
SIDE_DAYS = 2
ALIKE = 0.4
"""Share of the routers in common under which it is another way. Networks spread the load over a
few of them, so some always differ."""


@dataclass(frozen=True, slots=True)
class Trip:
    """One time the way was looked at."""

    day: date
    target_id: str
    routers: frozenset[str]
    """Networks of the public addresses that answered (``/24`` or ``/48``)."""
    ms: float | None
    """Of the last one that answered, at its best."""


@dataclass(frozen=True, slots=True)
class Way:
    target_id: str
    days: int
    best_ms: float | None
    changes: tuple[date, ...] = ()
    around: bool = False


def block(address: str) -> str | None:
    """The network of a public address; ``None`` for one of the home or of the ISP's inside."""
    ip = ipaddress.ip_address(address)
    if not ip.is_global:
        return None
    return str(ipaddress.ip_network((address, 24 if ip.version == 4 else 48), strict=False))


def _alike(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def way(target_id: str, trips: Iterable[Trip]) -> Way:
    by_day: dict[date, set[str]] = {}
    times = []
    for trip in trips:
        by_day.setdefault(trip.day, set()).update(trip.routers)
        if trip.ms is not None:
            times.append(trip.ms)
    days = sorted(d for d, routers in by_day.items() if routers)
    changes: list[date] = []
    start = 0
    for at in range(SIDE_DAYS, len(days) - SIDE_DAYS + 1):
        if at - start < SIDE_DAYS:
            continue
        before = set().union(*(by_day[d] for d in days[max(start, at - 3) : at]))
        after = set().union(*(by_day[d] for d in days[at : at + 3]))
        # The day itself has to be of the new way, or the change would be told a day too soon.
        if _alike(before, after) < ALIKE and _alike(before, by_day[days[at]]) < ALIKE:
            changes.append(days[at])
            start = at
    best = min(times, default=None)
    around = target_id in NEAR and best is not None and best > AROUND_MS
    return Way(target_id, len(by_day), best, tuple(changes), around)


def ways(trips: Sequence[Trip]) -> list[Way]:
    targets: dict[str, list[Trip]] = {}
    for trip in trips:
        targets.setdefault(trip.target_id, []).append(trip)
    return [way(name, found) for name, found in targets.items()]


__all__ = ["NEAR", "Trip", "Way", "block", "way", "ways"]
