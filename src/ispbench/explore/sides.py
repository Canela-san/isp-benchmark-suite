"""The sides of a panel: which runs each one has, its name and its color, and how they compare."""

from __future__ import annotations

import statistics
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from ispbench.analysis.compare import (
    LAN_METRICS,
    Comparison,
    Points,
    Sample,
    asked,
    judge_all,
    method_warning,
    sample,
    when_warning,
)
from ispbench.analysis.periods import Period, period_of
from ispbench.analysis.stats import percentile
from ispbench.calm import breathe
from ispbench.domain import Scenario
from ispbench.explore import fields
from ispbench.explore.board import (
    MOST_SIDES,
    Board,
)
from ispbench.explore.even import hour_effect
from ispbench.explore.table import ROOM, Table, tally
from ispbench.i18n import tr

COLORS = ("#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00")
"""Okabe-Ito, without its yellow (the brand's) and its black (the text's)."""


@dataclass(slots=True)
class Chosen:
    """One side with its runs. It is a ``compare.Group``."""

    key: str
    name: str
    color: str
    place: int
    table: Table
    rows: list[int]
    peers: list[Chosen] = field(default_factory=list)
    """Every side, this one included, when each hour is to weigh the same (``even``)."""
    effects: dict[str, list[float]] = field(default_factory=dict)
    """What each hour adds to a metric, as far as it was asked; the sides share it."""

    @property
    def times(self) -> list[datetime]:
        return [self.table.times[i] for i in self.rows]

    @property
    def days(self) -> int:
        return len({self.table.days[i] for i in self.rows})

    @property
    def versions(self) -> set[int]:
        return {self.table.items[i].run.method_version for i in self.rows}

    @property
    def providers(self) -> set[str]:
        found = (self.table.items[i].metrics for i in self.rows)
        return {m.speed_provider for m in found if m.speed_provider and not m.approximate}

    @property
    def scenarios(self) -> list[Scenario]:
        ids = dict.fromkeys(self.table.items[i].run.scenario_id for i in self.rows)
        return [s for i in ids if (s := self.table.around.scenarios.get(i))]

    def values(self, metric: str) -> list[tuple[int, float]]:
        """``(row, value)`` of the runs that measured it."""
        breathe()
        column = self.table.numbers(metric)
        return [(i, v) for i in self.rows if (v := column[i]) is not None]

    def points(self, metric: str) -> Points:
        breathe()
        if metric in LAN_METRICS:
            return self.values(metric)
        days, column = self.table.days, self.table.numbers(metric)
        if not self.peers:
            return [(days[i], v) for i in self.rows if (v := column[i]) is not None]
        hours = self.table.hours
        if metric not in self.effects:
            self.effects[metric] = hour_effect(hours, [s.values(metric) for s in self.peers])
        effect = self.effects[metric]
        return [(days[i], v - effect[hours[i]]) for i in self.rows if (v := column[i]) is not None]

    def during(self, period: Period) -> Chosen:
        times = self.table.times
        return replace(self, rows=[i for i in self.rows if period_of(times[i]) is period])


@dataclass(frozen=True, slots=True)
class Choice:
    """A value a split could take."""

    key: str
    name: str
    count: int
    chosen: bool


def _colors(table: Table, board: Board, keys: Sequence[str]) -> dict[str, str]:
    """By the place of each value among all there are, so a filter that hides one repaints none."""
    every = list(table.names(board.split))
    places = {key: every.index(key) if key in every else 0 for key in keys}
    used: dict[int, str] = {}
    for key in sorted(keys, key=lambda k: places[k]):
        slot = places[key] % len(COLORS)
        while slot in used:
            slot = (slot + 1) % len(COLORS)
        used[slot] = key
    found = {key: COLORS[slot] for slot, key in used.items()}
    if board.split in ("source", "scenario"):
        taken: set[str] = set()
        for key in keys:  # the color the person gave the scenario, on its first connection
            scenario = table.around.scenarios.get(key.partition("|")[0])
            if scenario and scenario.color and scenario.color not in taken:
                clash = next((k for k, c in found.items() if c == scenario.color), None)
                if clash is not None and clash != key:
                    found[clash] = found[key]
                found[key] = scenario.color
                taken.add(scenario.color)
    return found


def _by_hand(table: Table, board: Board, mask: bytes) -> list[Chosen]:
    found = []
    for place, side in enumerate(board.sides[:MOST_SIDES]):
        own = table.mask(side.filters)
        rows = [i for i in range(table.size) if mask[i] and own[i]]
        color = side.color or COLORS[place % len(COLORS)]
        found.append(Chosen(f"side:{place}", side.name, color, place, table, rows))
    return found


def short_names(names: list[str]) -> list[str]:
    """Without what all of them say: beside "Casa · Wi-Fi 6", "Casa · Cabo" is "Cabo"."""
    if len(names) < 2:
        return names
    split = [n.split(" · ") for n in names]
    shared = set.intersection(*map(set, split))
    short = [" · ".join(part for part in parts if part not in shared) for parts in split]
    return short if all(short) and len(set(short)) == len(short) else names


def choose(table: Table, board: Board) -> tuple[list[Chosen], list[Choice]]:
    """The sides of a panel, the reference first, and what else could be one."""
    mask = table.mask(board.filters)
    if board.sides:
        return _by_hand(table, board, mask), []
    everything = [i for i in range(table.size) if mask[i]]
    if not board.split:
        return [Chosen("all", tr("Todas"), COLORS[0], 0, table, everything)], []
    counts = tally(table, board.split, mask, groups=True)
    column, names = table.groups(board.split), table.names(board.split)
    if board.split == ROOM:
        there = set(column)
        names = {k: n for k, n in names.items() if k in there}
    picked = [k for k in board.picked if k in names]
    if not picked:
        most = sorted(counts, key=lambda k: (-counts[k], k))[:MOST_SIDES]
        picked = [k for k in names if k in most]
    if board.reference in picked:
        picked.remove(board.reference)
        picked.insert(0, board.reference)
    choices = [Choice(k, n, counts.get(k, 0), k in picked) for k, n in names.items()]
    colors = {**_colors(table, board, picked), **board.colors}
    several = fields.named(board.split).several
    rows: dict[str, list[int]] = {k: [] for k in picked}
    for i in everything:
        for key in column[i] or () if several else (column[i],):
            if key in rows:
                rows[key].append(i)
    shown = short_names([names[k] for k in picked])
    sides = [
        Chosen(k, board.names.get(k) or name, colors[k], place, table, rows[k])
        for place, (k, name) in enumerate(zip(picked, shown, strict=True))
    ]
    return sides, choices


def compare_sides(sides: Sequence[Chosen], wanted: Sequence[str]) -> tuple[list[Comparison], int]:
    """The reference with each of the others. All the questions share the 5%."""
    reference, others = sides[0], sides[1:]
    names = {other.key: asked(reference, other, wanted) for other in others}
    first: dict[str, Sample] = {}
    pairs: dict[Hashable, tuple[str, Sample, Sample]] = {}
    for other in others:
        for name in names[other.key]:
            if name not in first:
                first[name] = sample(reference.points(name), name)
            pairs[(other.key, name)] = (name, first[name], sample(other.points(name), name))
    judged = judge_all(pairs)
    questions = sum(1 for _, a, b in pairs.values() if a.days and b.days)
    return [
        Comparison(
            metrics=tuple(judged[(other.key, name)] for name in names[other.key]),
            n_a=len(reference.rows),
            n_b=len(other.rows),
            days_a=reference.days,
            days_b=other.days,
            period_warning=when_warning(reference, other, reference.name, other.name),
            method_warning=method_warning([reference, other]),
        )
        for other in others
    ], questions


# --- summaries ------------------------------------------------------------------------------------


def summarize(values: Sequence[float], how: str, higher: bool) -> float:
    match how:
        case "mean":
            return statistics.fmean(values)
        case "p10" | "p90" | "p95":
            return percentile(values, float(how[1:])) or 0.0
        case "best":
            return max(values) if higher else min(values)
        case "worst":
            return min(values) if higher else max(values)
    return statistics.median(values)


__all__ = ["COLORS", "Choice", "Chosen", "choose", "compare_sides", "short_names", "summarize"]
