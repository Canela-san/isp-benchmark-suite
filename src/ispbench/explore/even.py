"""Igualar condições (docs/plano/12, 12.4): leave on each side only what the others also have, and
say what was left out. What remains differs because of what is being compared, and not because one
side was measured at 3 in the morning, by the cable, with another speed test."""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from ispbench import textfmt
from ispbench.analysis.compare import MIN_DAYS, lowered
from ispbench.calm import breathe
from ispbench.explore import fields
from ispbench.explore.table import Table
from ispbench.i18n import N_, tr

Rows = list[int]


@dataclass(frozen=True, slots=True)
class Step:
    field: str
    done: str
    """What was left out, in words."""
    kept_apart: frozenset[str]
    """The splits in which this is just what is being compared."""


_LINK = frozenset({"medium", "connection", "standard", "band", "port", "adapter"})
STEPS = (
    Step("medium", N_("feitas por outro meio de conexão"), _LINK),
    Step("provider", N_("com outro teste de velocidade"), frozenset({"provider"})),
    Step("computer", N_("de outro computador"), frozenset({"computer", "adapter", "system"})),
    Step("weekday", N_("em dias da semana que só um lado tem"),
         frozenset({"weekday", "daytype", "day"})),
    Step("hour", N_("em horários que só um lado tem"), frozenset({"hour", "period"})),
    Step("signal", N_("com um sinal de Wi-Fi que só um lado tem"),
         _LINK | {"signal", "room", "channel", "router"}),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Evened:
    sides: list[Rows]
    left_out: list[str]
    """``35 em horários que só um lado tem``."""
    not_done: list[str]
    """Conditions that cannot be made equal without losing the comparison."""
    same_hours: bool
    medium: str = ""
    """The only connection left in, when every side also had enough by the other."""


def _days(table: Table, rows: Rows) -> int:
    return len({table.days[i] for i in rows})


def _enough(table: Table, before: Sequence[Rows], after: Sequence[Rows]) -> bool:
    """Whether the step still leaves enough days to compare, when there were enough."""
    return all(
        _days(table, new) >= min(MIN_DAYS, _days(table, old))
        for old, new in zip(before, after, strict=True)
    )


def _common(table: Table, step: Step, sides: Sequence[Rows]) -> list[Rows] | None:
    """The runs whose value every side has; the ones that do not know it stay. ``None``: there is
    nothing in common."""
    column = table.column(step.field)
    found = [{column[i] for i in rows} - {None} for rows in sides]
    if not all(found):
        return [list(rows) for rows in sides]  # a side never recorded it: nothing to compare
    common = set.intersection(*found)
    if not common:
        return None
    if step.field == "medium" and len(common) > 1:
        # Both by the cable and by the Wi-Fi: the cable shows the ISP, when it has enough days.
        for medium in ("ethernet", "wifi"):
            tried = [[i for i in rows if column[i] in (medium, None)] for rows in sides]
            if medium in common and _enough(table, sides, tried):
                return tried
    if step.field == "provider" and len(common) > 1:
        # Two tests never go into the same average: the one with more runs stays.
        counts = {p: min(sum(column[i] == p for i in rows) for rows in sides) for p in common}
        common = {max(sorted(counts, key=str), key=lambda p: counts[p])}
    return [[i for i in rows if column[i] is None or column[i] in common] for rows in sides]


def even(table: Table, sides: Sequence[Rows], split: str) -> Evened:
    now = [list(rows) for rows in sides]
    left_out, not_done = [], []
    same_hours, medium = False, ""
    if len(now) < 2 or not all(now):
        return Evened(now, [], [], False)
    for step in STEPS:
        if split in step.kept_apart or (step.field == "medium" and _apart(table, now)):
            continue
        if step.field in ("signal", "computer") and len(table.names(step.field)) < 2:
            continue
        tried = _common(table, step, now)
        if tried is None or not _enough(table, now, tried):
            name = lowered(fields.named(step.field).title)
            not_done.append(name)
            continue
        gone = sum(map(len, now)) - sum(map(len, tried))
        if gone and step.field == "medium":
            medium = _other_would_do(table, now, tried)
        if gone:
            text = tr("{n} {why}").format(n=textfmt.number(gone, 0), why=tr(step.done))
            left_out.append(text)
        now = tried
        if step.field == "hour":
            same_hours = True
    return Evened(now, left_out, not_done, same_hours, medium)


def _other_would_do(table: Table, before: Sequence[Rows], after: Sequence[Rows]) -> str:
    """The connection that stayed, when the one left out had something to say too."""
    column = table.column("medium")
    kept = {column[i] for rows in after for i in rows} - {None}
    stayed = str(next(iter(kept), ""))
    other = "wifi" if stayed == "ethernet" else "ethernet"
    tried = [[i for i in rows if column[i] == other] for rows in before]
    return stayed if all(_days(table, rows) >= MIN_DAYS for rows in tried) else ""


def _apart(table: Table, sides: Sequence[Rows]) -> bool:
    """Two connections of the same scenario: the connection is what is being compared."""
    homes = [{table.items[i].run.scenario_id for i in rows} for rows in sides]
    media = table.column("medium")
    links = [{media[i] for i in rows} - {None} for rows in sides]
    return homes[0] == homes[-1] and not set.intersection(*links)


def hour_effect(hours: Sequence[int], sides: Sequence[Sequence[tuple[int, float]]]) -> list[float]:
    """What each hour of the day adds to a metric, whichever the side: taken out, every hour weighs
    the same, and a side measured more often at night is not worse because of the night. ``sides``:
    ``(row, value)`` of each. Returns the 24 of them."""
    totals: dict[int, list[float]] = defaultdict(list)
    for points in sides:
        breathe()
        by_hour: dict[int, list[float]] = defaultdict(list)
        for row, value in points:
            by_hour[hours[row]].append(value)
        middles = {hour: statistics.median(values) for hour, values in by_hour.items()}
        if middles:
            center = statistics.fmean(middles.values())
            for hour, middle in middles.items():
                totals[hour].append(middle - center)
    return [statistics.fmean(totals[hour]) if hour in totals else 0.0 for hour in range(24)]


__all__ = ["Evened", "even", "hour_effect"]
