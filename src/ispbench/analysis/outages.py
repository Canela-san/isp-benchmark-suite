"""What the outages add up to: how much of the watched time the internet was there, on which side
each fall was, and the days laid out for the chart.

Only the time somebody was watching counts. With the computer off nothing is known, and calling
that "no outages" would be a lie in favor of the ISP."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta

from ispbench.domain import Outage, Place, WatchSpan
from ispbench.domain.clock import parse_utc


@dataclass(frozen=True, slots=True)
class Fall:
    """An outage with its times read, cut to what is being looked at."""

    outage: Outage
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        return max(0.0, (self.end - self.start).total_seconds())


@dataclass(frozen=True, slots=True)
class Availability:
    watched_s: float
    falls: tuple[Fall, ...]
    """Newest first."""

    @property
    def down_s(self) -> float:
        return sum(f.seconds for f in self.falls)

    def of(self, *places: Place) -> list[Fall]:
        return [f for f in self.falls if f.outage.place in places]

    @property
    def longest(self) -> Fall | None:
        return max(self.falls, key=lambda f: f.seconds, default=None)

    @property
    def typical_s(self) -> float | None:
        """The usual outage: half of them are shorter."""
        return statistics.median(f.seconds for f in self.falls) if self.falls else None

    @property
    def isp_pct(self) -> float | None:
        """How much of the time the ISP delivered. While the router or the Wi-Fi was down nobody
        could see the ISP, so that time does not count for or against it."""
        hidden = sum(f.seconds for f in self.of(Place.HOME))
        seen = self.watched_s - hidden
        if seen <= 0:
            return None
        lost = sum(f.seconds for f in self.of(Place.ISP, Place.UNKNOWN))
        return max(0.0, 100 * (1 - lost / seen))


def _cut(
    spans: Iterable[WatchSpan], since: datetime | None, now: datetime
) -> list[tuple[datetime, datetime]]:
    found = []
    for span in spans:
        start, end = parse_utc(span.started_at), min(parse_utc(span.ended_at), now)
        if since is not None:
            start = max(start, since)
        if end > start:
            found.append((start, end))
    return found


def falls(outages: Iterable[Outage], since: datetime | None, now: datetime) -> list[Fall]:
    """Newest first. One still going on lasts until now."""
    found = []
    for outage in outages:
        start = parse_utc(outage.started_at)
        end = now if outage.ended_at is None else parse_utc(outage.ended_at)
        if since is not None:
            start = max(start, since)
        if end >= start:
            found.append(Fall(outage, start, end))
    return sorted(found, key=lambda f: f.start, reverse=True)


def availability(
    spans: Iterable[WatchSpan], outages: Iterable[Outage], *, since: datetime | None, now: datetime
) -> Availability | None:
    """``None`` when nobody was watching."""
    watched = sum((end - start).total_seconds() for start, end in _cut(spans, since, now))
    found = falls(outages, since, now)
    if watched <= 0 and not found:
        return None
    return Availability(max(watched, sum(f.seconds for f in found)), tuple(found))


@dataclass(slots=True)
class Day:
    day: date
    watched: list[tuple[float, float]] = field(default_factory=list)
    """Hours of the local day: ``(8.5, 23.0)``."""
    falls: list[tuple[float, float, Fall]] = field(default_factory=list)

    @property
    def down_s(self) -> float:
        return sum((b - a) * 3600 for a, b, _ in self.falls)


def _split(start: datetime, end: datetime) -> Iterable[tuple[date, float, float]]:
    """A stretch cut at each local midnight."""
    start, end = start.astimezone(), end.astimezone()
    day = start.date()
    while True:
        midnight = datetime.combine(day, time()).astimezone()
        following = datetime.combine(day + timedelta(days=1), time()).astimezone()
        a, b = max(start, midnight), min(end, following)
        yield day, (a - midnight).total_seconds() / 3600, (b - midnight).total_seconds() / 3600
        if end <= following:
            return
        day += timedelta(days=1)


def days(
    spans: Sequence[WatchSpan], outages: Sequence[Outage], *, first: date, now: datetime
) -> list[Day]:
    """Each day from ``first`` to today, the last one first."""
    today = now.astimezone().date()
    found = {
        first + timedelta(days=n): Day(first + timedelta(days=n))
        for n in range((today - first).days + 1)
    }
    for start, end in _cut(spans, None, now):
        for day, a, b in _split(start, end):
            if day in found:
                found[day].watched.append((a, b))
    for fall in falls(outages, None, now):
        for day, a, b in _split(fall.start, fall.end):
            if day in found:
                found[day].falls.append((a, b, fall))
    return sorted(found.values(), key=lambda d: d.day, reverse=True)


def reaching(span: WatchSpan, until: str) -> WatchSpan:
    """The span being watched now goes further than what was written down."""
    return replace(span, ended_at=max(span.ended_at, until))
