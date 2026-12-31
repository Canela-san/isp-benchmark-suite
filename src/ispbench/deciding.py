"""Everything it takes to choose an ISP, and to hold it to what it sold: the marks of each one, one
against the other, whether the plan fits the home, and what changed (docs/adr/0025).

It reads the whole history, so it runs away from the screen (``gui/away.py``)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from ispbench.analysis import anatel, paths
from ispbench.analysis import changes as moved
from ispbench.analysis import price as money
from ispbench.analysis.compare import MOST_DAYS, Comparison, Outcome, compare
from ispbench.analysis.fairness import Facts, Guide, guide
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.needs import USUAL, Fit, fit
from ispbench.analysis.outages import Day
from ispbench.analysis.periods import Period, shares
from ispbench.analysis.scoreboard import MIN_DAYS, Board, ahead, board
from ispbench.calm import breathe
from ispbench.domain import Campaign, Medium, Place, Scenario, new_id
from ispbench.domain.clock import utc_now
from ispbench.domain.flags import VPN
from ispbench.measured import Measured, measured
from ispbench.storage import Database
from ispbench.watch import service

DAYS = 90
"""Of each ISP, counted from the last time it was measured: one that was left behind a year ago is
judged by its last months, and not by nothing."""
SETTLING = ("download_mbps", "upload_mbps", "latency_ms", "stability", "bufferbloat_ms")
"""The numbers whose doubt is worth some more days."""


@dataclass(frozen=True, slots=True)
class Side:
    """An ISP in a home, with what counts of it."""

    scenario: Scenario
    runs: tuple[RunMetrics, ...]
    """Oldest first: the ones that say something of the ISP."""
    medium: Medium | None
    """``None``: of more than one kind of connection."""
    left_out: int
    """By the Wi-Fi, when there is enough by the cable."""
    board: Board
    facts: Facts
    price: money.Price | None
    watched: tuple[Day, ...] = ()
    vpn: tuple[RunMetrics, ...] = ()
    """The runs through a VPN, which count for nothing else."""

    @property
    def name(self) -> str:
        return self.scenario.title


@dataclass(frozen=True, slots=True)
class Versus:
    a: Side
    b: Side
    guide: Guide
    comparison: Comparison
    wins: Mapping[str, int | None]
    """Of each mark: ``-1`` when A is better for sure, ``1`` when B is, ``0`` for a draw, ``None``
    when one of them has none."""
    change: money.Change | None = None
    """What changing from A to B costs."""


@dataclass(frozen=True, slots=True)
class News:
    """What happened with one ISP."""

    changes: tuple[moved.Change, ...] = ()
    today: tuple[moved.Today, ...] = ()
    months: tuple[str, ...] = ()
    """With runs, the newest first."""
    month: moved.Month | None = None
    held: anatel.MonthIndicators | None = None
    """How the month did by the yardstick of ``analysis/anatel.py``."""
    outages: int = 0
    down_s: float = 0.0
    watched_s: float = 0.0
    """In the month, by the ISP."""


@dataclass(frozen=True, slots=True)
class Question:
    active: str | None = None
    pair: tuple[str, str] | None = None
    month: str = ""
    """``2026-12``; empty for the last one with runs."""
    only: Mapping[str, str] = field(default_factory=dict)
    """Of each scenario, the connection the person wants to see (``Config.only``)."""


@dataclass(frozen=True, slots=True)
class Found:
    question: Question
    sides: tuple[Side, ...] = ()
    versus: Versus | None = None
    fit: Fit | None = None
    news: News | None = None
    ways: tuple[paths.Way, ...] = ()
    vpn: Comparison | None = None
    """The active one without a VPN against the same one through it."""

    def side(self, scenario_id: str | None) -> Side | None:
        return next((s for s in self.sides if s.scenario.id == scenario_id), None)

    @property
    def active(self) -> Side | None:
        return self.side(self.question.active)


# --- each ISP -------------------------------------------------------------------------------------


def counted(items: Sequence[Measured], only: str = "") -> tuple[list[Measured], Medium | None, int]:
    """The runs that say something of the ISP: by the cable when there is enough of it, because the
    Wi-Fi changes with the room and the neighbors. A VPN is another ISP in the way."""
    items = [m for m in items if VPN not in m.run.flags]
    if only:
        medium = Medium(only)
        return [m for m in items if m.run.iface_kind is medium], medium, 0
    cable = [m for m in items if m.run.iface_kind is Medium.ETHERNET]
    if len({m.metrics.local_time.date() for m in cable}) >= MIN_DAYS:
        return cable, Medium.ETHERNET, len(items) - len(cable)
    kinds = {m.run.iface_kind for m in items}
    return items, kinds.pop() if len(kinds) == 1 else None, 0


def _facts(name: str, items: Sequence[Measured]) -> Facts:
    times = [m.metrics.local_time for m in items]
    days = {t.date() for t in times}
    tested = [m.metrics for m in items if m.metrics.download_mbps is not None]
    held = sum(m.limited_by is not None for m in tested)
    share = shares(times)
    return Facts(
        name=name,
        runs=len(items),
        days=len(days),
        cable=sum(m.run.iface_kind is Medium.ETHERNET for m in items),
        wifi=sum(m.run.iface_kind is Medium.WIFI for m in items),
        computers=frozenset(m.run.computer_id for m in items if m.run.computer_id),
        providers=frozenset(p for m in tested if (p := m.speed_provider)),
        versions=frozenset(m.run.method_version for m in items),
        hours=tuple((period, share[period]) for period in Period),
        weekend=any(d.weekday() >= 5 for d in days),
        held_back=held / len(tested) if tested else 0.0,
        first=min(days).isoformat() if days else "",
        last=max(days).isoformat() if days else "",
    )


def side_of(db: Database, scenario: Scenario, only: str = "", *, days: int = DAYS) -> Side:
    items = measured(db, scenario_id=scenario.id)
    if items:
        since = max(m.metrics.local_time for m in items) - timedelta(days=days)
        items = [m for m in items if m.metrics.local_time > since]
    used, medium, left_out = counted(items, only)
    through = [m.metrics for m in items if VPN in m.run.flags
               and (medium is None or m.run.iface_kind is medium)]  # fmt: skip
    seen = service.seen(db, scenario.id)
    isp = replace(seen, outages=[o for o in seen.outages if o.place is Place.ISP])
    watched = tuple(isp.days(days))
    runs = tuple(sorted((m.metrics for m in used), key=lambda m: m.started_at))
    return Side(
        scenario, runs, medium, left_out,
        board(runs, plan_down=scenario.plan_down_mbps, plan_up=scenario.plan_up_mbps,
              days=watched),
        _facts(scenario.title, used),
        money.price(scenario.price_month, scenario.price_setup, runs),
        watched,
        tuple(sorted(through, key=lambda m: m.started_at)),
    )  # fmt: skip


# --- one against the other ------------------------------------------------------------------------


def settle(comparison: Comparison) -> int | None:
    """How many days of each side the numbers still in doubt ask for."""
    needed = [m.days_needed for m in comparison.measured
              if m.metric in SETTLING and m.outcome is Outcome.INCONCLUSIVE
              and m.days_needed is not None and m.days_needed <= MOST_DAYS]  # fmt: skip
    return max(needed, default=None)


def versus(a: Side, b: Side) -> Versus:
    found = compare(a.runs, b.runs, name_a=a.name, name_b=b.name)
    wins = {m.mark.key: ahead(m, b.board.of(m.mark.key)) for m in a.board.marks}
    change = None if a.price is None or b.price is None else money.change(a.price, b.price)
    more = None if any(wins.values()) else settle(found)
    return Versus(a, b, guide(a.facts, b.facts, settle=more), found, wins, change)


def usual_pair(sides: Sequence[Side], active: str | None) -> tuple[str, str] | None:
    """The one in use against the one with the most days, when nobody chose."""
    if len(sides) < 2:
        return None
    first = next((s for s in sides if s.scenario.id == active), sides[0])
    others = [s for s in sides if s is not first]
    second = max(others, key=lambda s: s.facts.days)
    return first.scenario.id, second.scenario.id


# --- what happened --------------------------------------------------------------------------------


def news(side: Side, month: str = "", *, today: date | None = None) -> News:
    today = today or datetime.now().astimezone().date()
    months = tuple(sorted({f"{m.local_time:%Y-%m}" for m in side.runs}, reverse=True))
    chosen = month if month in months else (months[0] if months else "")
    odd = [t for metric in moved.WATCHED if (t := moved.today(side.runs, metric, today))]
    held = next((m for m in anatel.monthly(side.runs, side.scenario.plan_down_mbps)
                 if m.month == chosen), None)  # fmt: skip
    days = [d for d in side.watched if f"{d.day:%Y-%m}" == chosen]
    return News(
        changes=tuple(moved.changes(side.runs)),
        today=tuple(odd),
        months=months,
        month=moved.month_of(side.runs, chosen) if chosen else None,
        held=held,
        outages=sum(f.start.astimezone().date() == d.day for d in days for _, _, f in d.falls),
        down_s=sum(d.down_s for d in days),
        watched_s=sum((b - a) * 3600 for d in days for a, b in d.watched),
    )


# --- the way --------------------------------------------------------------------------------------

A_DAY = 4
"""Runs whose way is read in each day: it does not change by the hour."""
VPN_METRICS = ("latency_ms", "download_mbps", "upload_mbps", "jitter_ms", "loss_pct")


def ways_of(db: Database, side: Side) -> tuple[paths.Way, ...]:
    by_day: dict[date, list[RunMetrics]] = {}
    for m in side.runs:
        by_day.setdefault(m.local_time.date(), []).append(m)
    chosen = {}
    for day, runs in by_day.items():
        step = max(1, len(runs) // A_DAY)
        chosen.update({m.run_id: day for m in runs[::step][:A_DAY]})
    trips = []
    for run_id, traces in db.runs.routes(list(chosen)).items():
        for trace in traces:
            answered = [h for h in trace.hops if h.address]
            routers = frozenset(b for h in answered if (b := paths.block(str(h.address))))
            best = answered[-1].rtt_best_ms if answered else None
            trips.append(paths.Trip(chosen[run_id], trace.target_id, routers, best))
    return tuple(paths.ways(trips))


# --- all of it ------------------------------------------------------------------------------------


class Decider:
    """Answers, remembering the marks while nothing new is measured."""

    def __init__(self) -> None:
        self._version = -1
        self._sides: dict[tuple[str, str], Side] = {}
        self._ways: dict[int, tuple[paths.Way, ...]] = {}

    def answer(self, db: Database, question: Question) -> Found:
        version = int(db.conn.execute("PRAGMA data_version").fetchone()[0])
        if version != self._version:
            self._version, self._sides, self._ways = version, {}, {}
        sides = []
        for scenario in db.scenarios.list():
            key = scenario.id, question.only.get(scenario.id, "")
            if key not in self._sides:
                breathe()
                self._sides[key] = side_of(db, *(scenario, key[1]))
            sides.append(self._sides[key])
        found = Found(question, tuple(sides))
        pair = question.pair
        if pair is None or found.side(pair[0]) is None or found.side(pair[1]) is None:
            pair = usual_pair(sides, question.active)
        between, active = None, found.active
        if pair is not None and pair[0] != pair[1]:
            a, b = found.side(pair[0]), found.side(pair[1])
            between = versus(a, b) if a is not None and b is not None else None
        if active is None:
            return replace(found, versus=between)
        needs = dict(active.scenario.needs) or USUAL
        return replace(
            found,
            versus=between,
            fit=fit(needs, active.runs, plan_down=active.scenario.plan_down_mbps),
            news=news(active, question.month),
            ways=self._ways_of(db, active),
            vpn=compare(active.runs, active.vpn, VPN_METRICS) if active.vpn else None,
        )

    def _ways_of(self, db: Database, side: Side) -> tuple[paths.Way, ...]:
        if id(side) not in self._ways:
            breathe()
            self._ways[id(side)] = ways_of(db, side)
        return self._ways[id(side)]


def find(db: Database, question: Question) -> Found:
    """Once, without remembering."""
    return Decider().answer(db, question)


# --- the other home -------------------------------------------------------------------------------


def campaign_for(db: Database, wanted: Scenario, like: Scenario) -> Campaign | None:
    """The schedule to take to the other home: its own, or the same one of the other side, so that
    both are measured at the same hours."""
    own = db.campaigns.list(scenario_id=wanted.id)
    if own:
        return own[-1]
    model = db.campaigns.list(scenario_id=like.id)
    if not model:
        return None
    now = utc_now()
    return replace(model[-1], id=new_id(), scenario_id=wanted.id, active=False, room=None,
                   created_at=now, updated_at=now)  # fmt: skip


__all__ = [
    "DAYS", "Decider", "Found", "News", "Question", "Side", "Versus", "campaign_for", "find",
    "news", "settle", "side_of", "usual_pair", "versus",
]  # fmt: skip
