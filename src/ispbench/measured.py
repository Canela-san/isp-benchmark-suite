"""Runs with their numbers, ready for a list, a chart or a comparison (docs/plano/12, 12.12).

The numbers of a run are computed once, when it is made, and kept in ``run_summary``: a year of
measurements every half hour opens in under a second, instead of being read probe by probe. Whoever
needs the rest of a run (its series, its route) asks for ``bundle``, one run at a time.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
import zlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any

from ispbench.analysis.metrics import FORMULAS, RunMetrics, local_time, run_metrics
from ispbench.calm import breathe, unhurried
from ispbench.domain import Medium, Profile, Run, RunBundle
from ispbench.domain.clock import format_utc
from ispbench.environment import signal_of
from ispbench.storage import Database
from ispbench.storage.repositories import BATCH
from ispbench.targets import DNS_SYSTEM_NEW

OF_THE_RUN = frozenset(
    {"run_id", "scenario_id", "started_at", "local_time", "method_version", "flags"}
)
"""What the numbers repeat from the run itself. Some of it changes (a run moved to another scenario
takes other marks), so it never comes from the summary."""
KEPT = tuple(f.name for f in fields(RunMetrics) if f.name not in OF_THE_RUN)


@dataclass(frozen=True, slots=True)
class Seen:
    """The little a list wants to know that is not a number."""

    dns: str | None = None
    """Address of the DNS in use."""
    nat: str | None = None
    collection: str | None = None
    """What the runs of one test, each through its own connection, have in common."""
    signal_dbm: float | None = None
    """How strong the Wi-Fi was."""
    on_battery: bool | None = None


TIDY_BATCH = 100
WARM_BATCH = 100
"""Runs or series at a time: a fraction of a second, so nobody waits for the database."""
SEEN = tuple(f.name for f in fields(Seen))
VERSION = FORMULAS * 100_000 + zlib.crc32(",".join((*KEPT, *SEEN)).encode()) % 100_000
"""A summary made by other formulas, or with another set of numbers, is made again."""


@dataclass(frozen=True, slots=True)
class Measured:
    """A run with its numbers."""

    run: Run
    metrics: RunMetrics
    seen: Seen = field(default_factory=Seen)
    _db: Database | None = field(default=None, repr=False, compare=False)
    _bundle: RunBundle | None = field(default=None, repr=False, compare=False)

    @classmethod
    def of(cls, bundle: RunBundle) -> Measured:
        return cls(bundle.run, run_metrics(bundle), _seen(bundle), _bundle=bundle)

    @property
    def bundle(self) -> RunBundle:
        """Everything measured in it, without the samples. Reads the database each time: for the
        one run on the screen, not for a list."""
        found = self._bundle
        if found is None and self._db is not None:
            found = self._db.runs.bundle(self.run.id, samples=False)
        return found if found is not None else RunBundle(run=self.run)


def _seen(bundle: RunBundle) -> Seen:
    nat = bundle.run.context.get("nat")
    collection = bundle.run.context.get("collection")
    found = bundle.run.context.get("netinfo")
    network = found if isinstance(found, dict) else {}
    return Seen(
        dns=next((s.address for s in bundle.latency if s.target_id == DNS_SYSTEM_NEW), None),
        nat=str(nat["type"]) if isinstance(nat, dict) and nat.get("type") else None,
        collection=str(collection) if collection else None,
        signal_dbm=signal_of(bundle.run),
        on_battery=power if isinstance(power := network.get("on_battery"), bool) else None,
    )


def _dump(metrics: RunMetrics, seen: Seen) -> str:
    numbers = [getattr(metrics, name) for name in KEPT]
    return json.dumps([numbers, [getattr(seen, n) for n in SEEN]], separators=(",", ":"))


Known = tuple[dict[str, Any], Seen]


def _load(texts: dict[str, str]) -> dict[str, Known]:
    """Many in each reading of JSON, because a year of runs has seventeen thousand; not all of them
    at once, because nothing else runs meanwhile, the screen included."""
    place = KEPT.index("services")
    found: dict[str, Known] = {}
    for batch in batched(texts.items(), BATCH, strict=False):
        breathe()
        rows = json.loads(f"[{','.join(text for _, text in batch)}]")
        for (run_id, _), (numbers, seen) in zip(batch, rows, strict=True):
            numbers[place] = tuple((name, ms) for name, ms in numbers[place])
            found[run_id] = (dict(zip(KEPT, numbers, strict=True)), Seen(*seen))
    return found


def _join(db: Database, run: Run, known: Known) -> Measured:
    numbers, seen = known
    metrics = RunMetrics(
        run_id=run.id,
        scenario_id=run.scenario_id,
        started_at=run.started_at,
        local_time=local_time(run.started_at, run.local_tz),
        method_version=run.method_version,
        flags=run.flags,
        **numbers,
    )
    return Measured(run, metrics, seen, db)


def measured(
    db: Database,
    *,
    scenario_id: str | None = None,
    days: float | None = None,
    limit: int | None = None,
    lan: bool = False,
    ignored: bool = False,
    medium: Medium | None = None,
) -> list[Measured]:
    """Runs newest first, with their numbers. ``lan`` includes the tests against a partner
    computer, which say nothing about the internet; ``ignored``, the runs the person set aside,
    which count for nothing but stay in the history; ``medium``, only the ones by the cable, or by
    the Wi-Fi."""
    since = format_utc(datetime.now(UTC) - timedelta(days=days)) if days else None
    skip = () if lan else (Profile.LAN,)
    return with_numbers(
        db,
        db.runs.select(
            scenario_id=scenario_id,
            since=since,
            limit=limit,
            skip=skip,
            ignored=ignored,
            medium=medium,
        ),
    )


def _changeable(run: Run) -> tuple[object, ...]:
    """What people may change in a run; what was measured stays as it was."""
    return (
        run.scenario_id, run.campaign_id, run.title, run.notes, run.room, run.spot, run.plan_id,
        run.floor, run.ignored, run.flags, run.tags, run.starred,
    )  # fmt: skip


def with_numbers(db: Database, runs: Sequence[Run]) -> list[Measured]:
    """The numbers of each run: from memory, from ``run_summary``, or computed now and kept."""
    known = db.summaries
    missing = [r.id for r in runs if r.id not in known]
    if missing:
        found = db.runs.summaries(missing, VERSION)
        known.update(_load(found))
        summarize(db, [run_id for run_id in missing if run_id not in found])
    ready: dict[str, Measured] = db.ready
    items = []
    for run in unhurried(runs):
        numbers = known.get(run.id)
        if numbers is None:
            continue  # deleted for good since the list was read
        item = ready.get(run.id)
        if item is None or (item.run is not run and _changeable(item.run) != _changeable(run)):
            item = ready[run.id] = _join(db, run, numbers)
        items.append(item)
    return items


def warm_up(db: Database, most: int = 5000) -> Iterator[int]:
    """Bring the newest runs to memory, a few at each step, before some screen lists them all."""
    ids = db.runs.newest(most)
    for start in range(0, len(ids), WARM_BATCH):
        with_numbers(db, db.runs.listed(ids[start : start + WARM_BATCH]))
        yield start


def summarize(db: Database, run_ids: Iterable[str]) -> int:
    """Compute the numbers of runs and keep them. Returns how many."""
    ids = list(run_ids)
    for start in range(0, len(ids), BATCH):
        made: dict[str, str] = {}
        for bundle in db.runs.bundles(ids[start : start + BATCH], routes=False, speeds=True):
            metrics, seen = run_metrics(bundle), _seen(bundle)
            made[bundle.run.id] = _dump(metrics, seen)
        db.summaries.update(_load(made))
        # Someone else writing (a run being saved) is no reason to fail: they are made next time.
        with contextlib.suppress(sqlite3.OperationalError):
            db.runs.save_summaries(made, VERSION)
    return len(ids)


def untidy(db: Database) -> bool:
    return bool(db.runs.without_summary(VERSION, 1))


def tidy(db: Database, budget_s: float = 5.0) -> bool:
    """What an update leaves to do, a little at a time: the summaries of before its formulas, the
    newest first. Returns whether there is more."""
    end = time.monotonic() + budget_s
    while time.monotonic() < end:
        missing = db.runs.without_summary(VERSION, TIDY_BATCH)
        if not missing:
            return False
        summarize(db, missing)
    return True


__all__ = [
    "Measured", "Seen", "measured", "summarize", "tidy", "untidy", "warm_up", "with_numbers",
]  # fmt: skip
