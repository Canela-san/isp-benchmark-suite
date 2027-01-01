"""The runs in columns: a filter, a chart or a count reads one column from top to bottom, which is
what keeps a year of measurements quick to look at (docs/plano/12, 12.12)."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import reduce
from itertools import compress
from operator import and_
from typing import Any

from ispbench.calm import breathe
from ispbench.domain import (
    Campaign,
    Computer,
    Direction,
    FloorPlan,
    Medium,
    Milestone,
    Outage,
    RunPrivate,
    Scenario,
    ThroughputKind,
    WatchSpan,
)
from ispbench.environment import Scene
from ispbench.explore import fields, metrics
from ispbench.explore.filters import WHEN, Filter, passes
from ispbench.measured import Measured, measured
from ispbench.storage import Database

Keys = Sequence[str | None] | Sequence[tuple[str, ...]]

ROOM = "room"
LATER_S = 600
"""For how long "the last 7 days" are the same ones."""


@dataclass(slots=True)
class Around:
    """What the runs refer to."""

    scenarios: Mapping[str, Scenario] = field(default_factory=dict)
    campaigns: Mapping[str, Campaign] = field(default_factory=dict)
    computers: Mapping[str, Computer] = field(default_factory=dict)
    private: Mapping[str, RunPrivate] = field(default_factory=dict)
    events: Sequence[Milestone] = ()
    spans: Mapping[str, Sequence[WatchSpan]] = field(default_factory=dict)
    outages: Mapping[str, Sequence[Outage]] = field(default_factory=dict)
    plans: Mapping[str, FloorPlan] = field(default_factory=dict)
    """The homes that were drawn."""

    @property
    def scene(self) -> Scene:
        return Scene(self.computers, self.private)


class Table:
    """Every run that counts, oldest first. Never changes: new data make another one."""

    def __init__(self, items: Iterable[Measured], around: Around | None = None) -> None:
        self.items = sorted(items, key=lambda m: (m.run.started_at, m.run.id))
        self.around = around or Around()
        self.size = len(self.items)
        self.times = [m.metrics.local_time for m in self.items]
        self.days: list[date] = [t.date() for t in self.times]
        self.hours = [t.hour for t in self.times]
        self.stamps = [t.timestamp() for t in self.times]
        self._columns: dict[str, Keys] = {}
        self._rooms: list[str | None] | None = None
        self._names: dict[str, dict[str, str]] = {}
        self._numbers: dict[str, list[float | None]] = {}
        self._masks: dict[tuple[Filter, int], int] = {}
        self.kept: dict[Hashable, Any] = {}
        """What was worked out from it and may be asked again (``answer``)."""

    def __len__(self) -> int:
        return self.size

    def scenario(self, index: int) -> Scenario | None:
        return self.around.scenarios.get(self.items[index].run.scenario_id)

    # --- columns --------------------------------------------------------------------------------

    def _fill(self, name: str) -> None:
        breathe()
        found = fields.named(name)
        keys, names = found.read(self)
        self._columns[name] = keys
        self._names[name] = found.ordered(keys, names)

    def column(self, name: str) -> Keys:
        """What each run has in a field; ``None``, or nothing, when it does not know."""
        if name not in self._columns:
            self._fill(name)
        return self._columns[name]

    def groups(self, name: str) -> Keys:
        """The same, to gather the runs by it. One by the cable is of no room: it is the same in the
        whole home, and would lift the room where the cable is. A filter still finds it there."""
        if name != ROOM:
            return self.column(name)
        if self._rooms is None:
            self._rooms = [
                None if item.run.iface_kind is Medium.ETHERNET else item.run.room
                for item in self.items
            ]
        return self._rooms

    def names(self, name: str) -> dict[str, str]:
        """Every value of a field and how people read it, in the order to show them."""
        if name not in self._names:
            self._fill(name)
        return self._names[name]

    def numbers(self, metric: str) -> list[float | None]:
        if metric not in self._numbers:
            self._numbers[metric] = metrics.column(self, metric)
        return self._numbers[metric]

    # --- choosing rows --------------------------------------------------------------------------

    def _mask(self, wanted: Filter) -> int:
        """A byte for each run, all in one number: ``and`` of two of them takes no loop."""
        key = (wanted, int(time.time() // LATER_S) if wanted.field == WHEN else 0)
        found = self._masks.get(key)
        if found is None:
            breathe()
            if len(self._masks) > 400:
                self._masks.clear()
            found = int.from_bytes(bytes(passes(self, wanted)), "little")
            self._masks[key] = found
        return found

    def mask(self, filters: Iterable[Filter]) -> bytes:
        every = int.from_bytes(b"\x01" * self.size, "little")
        whole = reduce(and_, (self._mask(f) for f in filters), every)
        return whole.to_bytes(self.size, "little")

    def rows(self, filters: Iterable[Filter] = ()) -> list[int]:
        """The runs that pass every filter, as positions in the table."""
        return list(compress(range(self.size), self.mask(filters)))

    def counts(self, name: str, filters: Iterable[Filter] = ()) -> Counter[str]:
        """How many runs have each value of a field, among the ones the other filters let pass:
        what the choices of a filter say beside their names."""
        others = [f for f in filters if f.field != name]
        return tally(self, name, self.mask(others))


def tally(table: Table, name: str, mask: bytes, *, groups: bool = False) -> Counter[str]:
    column = compress(table.groups(name) if groups else table.column(name), mask)
    if fields.named(name).several:
        return Counter(key for keys in column for key in keys or ())
    return Counter(key for key in column if key is not None)  # type: ignore[misc]


def load(db: Database) -> Table:
    """Everything that counts: what is in the trash or was set aside is out."""
    return table_of(db, measured(db, lan=True))


def table_of(db: Database, items: Sequence[Measured]) -> Table:
    scenarios = {s.id: s for s in db.scenarios.list(include_archived=True)}
    around = Around(
        scenarios=scenarios,
        campaigns={c.id: c for c in db.campaigns.list()},
        computers={c.id: c for c in db.computers.list()},
        private=db.runs.private([m.run.id for m in items]),
        events=db.milestones.list(),
        spans={s: found for s in scenarios if (found := db.outages.spans(s))},
        outages={s: falls for s in scenarios if (falls := db.outages.list(s))},
        plans={p.id: p for p in db.plans.list() if not p.empty},
    )
    return Table(items, around)


def speed_samples(db: Database, run_ids: Sequence[str]) -> dict[str, tuple[tuple[int, float], ...]]:
    """The download of each run, interval by interval."""
    return {
        bundle.run.id: test.samples
        for bundle in db.runs.bundles(run_ids, routes=False, speeds=True)
        for test in bundle.throughput
        if test.direction is Direction.DOWNLOAD and test.kind is ThroughputKind.INTERNET
    }


__all__ = ["LATER_S", "Around", "Keys", "Table", "load", "speed_samples", "table_of", "tally"]
