"""What happened while the app was closed: the campaigns and the watch go on without it."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ispbench.domain import Medium, Scenario
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.environment import connection_of
from ispbench.measured import measured
from ispbench.storage import Database
from ispbench.usual import DAYS, Side, spread

LEAST_AWAY = timedelta(hours=3)
"""Less than this is the same sitting."""
MOST_AWAY = timedelta(days=60)
LEAST_RUNS = 3


@dataclass(frozen=True, slots=True)
class Meanwhile:
    since: datetime
    runs: int
    connection: str = ""
    """What ``download_mbps`` and ``latency_ms`` are of: the one with the most runs."""
    download_mbps: float | None = None
    latency_ms: float | None = None
    download_side: Side | None = None
    """Against the month before; nothing when that is not enough to say."""
    falls: int = 0
    down_s: float = 0.0
    cable_drops: int = 0

    @property
    def something(self) -> bool:
        return self.runs >= LEAST_RUNS or self.falls > 0 or self.cable_drops > 0


def meanwhile(
    db: Database, scenario: Scenario, since: str, now: datetime | None = None
) -> Meanwhile | None:
    """``since``: when the app was last in front of somebody. ``None`` when nothing happened, or
    it was a moment ago."""
    now = now or datetime.now(UTC)
    try:
        start = parse_utc(since)
    except ValueError:
        return None
    if not LEAST_AWAY <= now - start <= MOST_AWAY:
        return None
    items = measured(db, scenario_id=scenario.id, days=(now - start) / timedelta(days=1) + DAYS)
    moment = format_utc(start)
    new = [m for m in items if m.run.started_at >= moment]
    kinds = [k for m in new if (k := connection_of(m.run)) is not None]
    most = statistics.mode(kinds) if kinds else None
    mine = [m for m in new if connection_of(m.run) == most]

    def middle(metric: str) -> float | None:
        values = [v for m in mine if (v := m.metrics.get(metric)) is not None]
        return statistics.median(values) if values else None

    download = middle("download_mbps")
    usually = spread("download_mbps", [
        v for m in items
        if m.run.started_at < moment and connection_of(m.run) == most
        and (v := m.metrics.download_mbps) is not None
    ])  # fmt: skip
    falls = [o for o in db.outages.list(scenario.id, moment) if o.started_at >= moment]
    down = sum(
        ((parse_utc(o.ended_at) if o.ended_at else now) - parse_utc(o.started_at)).total_seconds()
        for o in falls
    )
    drops = [d for d in db.ports.list(scenario.id, moment) if d.started_at >= moment]
    found = Meanwhile(
        since=start,
        runs=len(new),
        connection=most.name if most and len(set(kinds)) > 1 else "",
        download_mbps=download,
        latency_ms=middle("latency_ms"),
        download_side=usually.side(download) if usually and download is not None else None,
        falls=len(falls),
        down_s=down,
        cable_drops=len(drops) if most is None or most.medium is not Medium.CELLULAR else 0,
    )
    return found if found.something else None


__all__ = ["Meanwhile", "meanwhile"]
