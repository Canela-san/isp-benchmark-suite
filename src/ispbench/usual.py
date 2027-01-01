"""What is normal here: where the numbers of this connection usually are, so that one measurement
says more than how much of the plan it reached."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from ispbench.domain import Medium, Profile, Run
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.environment import ConnectionKind, connection_of
from ispbench.measured import Measured, measured, with_numbers
from ispbench.storage import Database

DAYS = 30
LEAST = 6
"""With fewer runs than this there is no usual yet."""
HIGHER_IS_BETTER = {"download_mbps": True, "upload_mbps": True, "stability": True,
                    "latency_ms": False, "bufferbloat_ms": False}  # fmt: skip


class Side(StrEnum):
    BELOW = "below"
    INSIDE = "inside"
    ABOVE = "above"


@dataclass(frozen=True, slots=True)
class Usual:
    """The half of the runs in the middle is between ``low`` and ``high``; almost all of them,
    between ``least`` and ``most``."""

    metric: str
    least: float
    low: float
    high: float
    most: float
    runs: int

    def side(self, value: float) -> Side:
        return Side.BELOW if value < self.low else Side.ABOVE if value > self.high else Side.INSIDE

    def worse(self, value: float) -> bool:
        """Out of the usual, and for the worse side."""
        side = self.side(value)
        bad = Side.BELOW if HIGHER_IS_BETTER[self.metric] else Side.ABOVE
        return side is bad


def spread(metric: str, values: Sequence[float]) -> Usual | None:
    if len(values) < LEAST:
        return None
    parts = statistics.quantiles(values, n=20, method="inclusive")
    return Usual(metric, parts[0], parts[4], parts[14], parts[18], len(values))


def before(db: Database, run: Run, days: int = DAYS) -> list[Measured]:
    """The runs that this one may be compared with: the same scenario and the same connection, in
    the days before it. By Wi-Fi, in the same room, when there are enough of them there."""
    kind = connection_of(run)
    if kind is None or run.profile is Profile.LAN:
        return []
    start = format_utc(parse_utc(run.started_at) - timedelta(days=days))
    found = [
        r for r in db.runs.select(scenario_id=run.scenario_id, since=start, skip=(Profile.LAN,),
                                  ignored=False)
        if r.started_at < run.started_at and connection_of(r) == kind
    ]  # fmt: skip
    if run.iface_kind is Medium.WIFI and run.room:
        here = [r for r in found if r.room == run.room]
        found = here if len(here) >= LEAST else found
    return with_numbers(db, found)


def usual(db: Database, run: Run) -> dict[str, Usual]:
    """By metric, what was normal when ``run`` was made."""
    items = before(db, run)
    found = {}
    for metric in HIGHER_IS_BETTER:
        values = [v for m in items if (v := m.metrics.get(metric)) is not None]
        if (one := spread(metric, values)) is not None:
            found[metric] = one
    return found


@dataclass(frozen=True, slots=True)
class Pulse:
    """How a scenario has been lately, by the connection it was measured through the most."""

    connection: str
    """Its name, when there is more than one."""
    download_mbps: float | None
    latency_ms: float | None
    downloads: tuple[float, ...]
    """One after the other, the newest at the end."""


def pulse(db: Database, scenario_id: str, limit: int = 60, most: int = 24) -> Pulse | None:
    """Of the last ``limit`` runs, ``most`` of them drawn."""
    by: dict[ConnectionKind, list[Measured]] = {}
    for item in measured(db, scenario_id=scenario_id, limit=limit):
        if (kind := connection_of(item.run)) is not None:
            by.setdefault(kind, []).append(item)
    if not by:
        return None
    # With as many of each, the cable: it is the one that is about the ISP.
    kind, items = max(by.items(), key=lambda x: (len(x[1]), x[0].medium is Medium.ETHERNET))
    downloads = [v for m in items if (v := m.metrics.download_mbps) is not None]
    latencies = [v for m in items if (v := m.metrics.latency_ms) is not None]
    return Pulse(
        connection=kind.name if len(by) > 1 else "",
        download_mbps=statistics.median(downloads) if downloads else None,
        latency_ms=statistics.median(latencies) if latencies else None,
        downloads=tuple(reversed(downloads[:most])),
    )


__all__ = [
    "DAYS", "HIGHER_IS_BETTER", "LEAST", "Pulse", "Side", "Usual", "before", "pulse", "spread",
    "usual",
]  # fmt: skip
