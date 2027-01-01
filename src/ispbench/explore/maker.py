"""The numbers of each chart of a panel (docs/plano/12, 12.7)."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from ispbench import homemap, textfmt
from ispbench.analysis import outages
from ispbench.analysis import stability as steadiness
from ispbench.analysis.cable import is_below
from ispbench.analysis.compare import (
    LAN_METRICS,
    Comparison,
    MetricComparison,
    Outcome,
    lowered,
    sample,
)
from ispbench.analysis.heatmap import heat
from ispbench.analysis.stats import percentile
from ispbench.analysis.student import t_point
from ispbench.analysis.verdicts import Verdict, builtin_thresholds, verdicts
from ispbench.calm import breathe
from ispbench.domain import Medium, Outage, WatchSpan
from ispbench.domain import flags as run_flags
from ispbench.domain.clock import parse_utc
from ispbench.domain.enums import RunStatus
from ispbench.events import marks as event_marks
from ispbench.explore import data, fields, metrics
from ispbench.explore.board import (
    CHARTS,
    LINES,
    REPEATED,
    SUMMARIES,
    WITHOUT_METRIC,
    Board,
    Chart,
    View,
)
from ispbench.explore.data import Rows
from ispbench.explore.filters import WHEN, span_of
from ispbench.explore.findings import finding, use_limit
from ispbench.explore.sides import Chosen, compare_sides, summarize
from ispbench.explore.table import Table
from ispbench.i18n import tr, trn
from ispbench.services import nat_type

MOST_BARS = 24
MOST_REPEATED = 8
MOST_TESTS = 12
"""Of each side, inside the test."""
FEW = 3
"""Under this many runs, a point of a line or a square is drawn faded."""
Samples = Callable[[Sequence[str]], Mapping[str, Sequence[tuple[int, float]]]]
"""The speed over the seconds of the download of each run (``speed_samples``)."""


@dataclass(slots=True)
class ChartAnswer:
    view: View
    title: str
    question: str
    parts: list[data.Part]
    finding: str = ""
    """What the chart shows, in a sentence."""
    empty: str = ""
    """What to measure for it to have something to show."""
    failed: int = 0
    """Tests that failed, and so have no number to draw."""
    scale: tuple[float, float] | None = None
    """The same for every part."""
    by_wifi: bool = False
    """The Wi-Fi of the home is in these numbers."""

    @property
    def data(self) -> data.Data | None:
        return self.parts[0].data if self.parts else None

    def notes(self) -> list[str]:
        """What to know before believing the chart, in small letters under it."""
        found = [self.view.note] if self.view.note else []
        if self.failed:
            found.append(
                trn(
                    "{n} teste falhou e não tem número para mostrar aqui.",
                    "{n} testes falharam e não têm número para mostrar aqui.",
                    self.failed,
                ).format(n=self.failed)
            )
        if self.view.smooth and self.view.chart in (Chart.DAY, Chart.TIME) and self.parts:
            found.append(
                tr("Linha suavizada: cada ponto é a mediana de {n} vizinhos.").format(
                    n=self.view.smooth
                )
            )
        return found

    def rows(self) -> Rows:
        """Of every part, one below the other."""
        if not self.parts:
            return [], []
        head, body = self.parts[0].data.rows()
        if len(self.parts) == 1:
            return head, body
        whole = [[part.name, *line] for part in self.parts for line in part.data.rows()[1]]
        return [tr("Grupo"), *head], whole


def _smooth(line: list[tuple[float, float]], window: int) -> list[tuple[float, float]]:
    """A moving median: it follows a change of level without inventing values between."""
    if window < 2:
        return line
    reach = window // 2
    return [
        (x, statistics.median(y for _, y in line[max(0, i - reach) : i + reach + 1]))
        for i, (x, _) in enumerate(line)
    ]


class Maker:
    """Makes the numbers of each chart of one panel."""

    def __init__(
        self,
        table: Table,
        board: Board,
        sides: Sequence[Chosen],
        comparisons: Sequence[Comparison],
        questions: int,
        *,
        samples: Samples | None,
        now: datetime,
    ) -> None:
        self.table = table
        self.board = board
        self.sides = sides
        self.comparisons = comparisons
        self.questions = questions
        self.samples = samples
        self.now = now
        self._make: dict[Chart, Callable[[View, Sequence[Chosen]], data.Data | None]] = {
            Chart.DAY: self._day,
            Chart.STABILITY: self._steady,
            Chart.TIME: self._time,
            Chart.DELIVERY: self._delivery,
            Chart.SPREAD: self._spread,
            Chart.LEGS: self._legs,
            Chart.SCATTER: self._scatter,
            Chart.BARS: self._bars,
            Chart.WITHIN: self._within,
            Chart.FALLS: self._falls,
            Chart.USES: self._uses,
        }

    def chart(self, view: View) -> ChartAnswer:
        sides = [s for s in self.sides if s.rows]
        name, question = CHARTS[view.chart]
        metric = metrics.named(view.metric)
        title = view.title or tr(name)
        if not view.title and view.chart is Chart.BARS and view.by:
            title = tr("{metric} por {field}").format(
                metric=metric.title, field=lowered(fields.named(view.by).title)
            )
        elif not view.title and view.chart is Chart.SCATTER:
            title = tr("{a} e {b}").format(a=metrics.named(view.other).title, b=metric.title)
        elif not view.title and view.chart is Chart.DAY:
            title = tr("{metric} ao longo do dia").format(metric=metric.title)
        elif not view.title and view.chart not in WITHOUT_METRIC:
            title = f"{tr(name)}: {metric.title}"
        breathe()
        found = ChartAnswer(view, title, tr(question), [])
        found.by_wifi = metric.by_wifi and view.chart not in WITHOUT_METRIC
        found.parts = self._parts(view, sides)
        if len(found.parts) > 1:
            found.scale = data.union(found.parts)
        found.failed = self._failed(view, sides)
        if not found.parts or all(p.data.empty for p in found.parts):
            found.parts = []
            found.empty = self._missing(view, sides)
        else:
            found.finding = finding(view, found.parts)
        return found

    def _parts(self, view: View, sides: list[Chosen]) -> list[data.Part]:
        if not sides:
            return []
        if view.chart is Chart.DIFFERENCE:
            forest = self._difference(view)
            return [data.Part("", forest)] if forest else []
        if view.chart is Chart.WEEK:
            return self._weeks(view, sides)
        if view.chart is Chart.CALENDAR:
            return self._calendars(view, sides)
        if view.chart is Chart.WEEK_DIFFERENCE:
            return self._week_differences(view, sides)
        if view.chart is Chart.HOME:
            return self._homes(view, sides)
        make = self._make[view.chart]
        if view.each and view.chart in REPEATED:
            column = self.table.groups(view.each)
            several = fields.named(view.each).several
            parts = []
            for key, name in self.table.names(view.each).items():
                inside = [
                    replace(
                        s,
                        rows=[
                            i
                            for i in s.rows
                            if (key in (column[i] or ()) if several else column[i] == key)
                        ],
                    )
                    for s in sides
                ]
                one = (
                    make(view, [s for s in inside if s.rows])
                    if any(s.rows for s in inside)
                    else None
                )
                if one is not None and not one.empty:
                    parts.append(data.Part(name, one))
            return parts[:MOST_REPEATED]
        whole = make(view, sides)
        return [data.Part("", whole)] if whole is not None else []

    # --- units and lines ------------------------------------------------------------------------

    def _unit(self, view: View, key: str) -> tuple[str, float]:
        unit = metrics.named(key).unit
        return ("MB/s", 1 / 8) if view.in_bytes and unit == "Mbps" else (unit, 1.0)

    def _values(self, view: View, side: Chosen, key: str) -> list[tuple[int, float]]:
        _, factor = self._unit(view, key)
        found = side.values(key)
        return found if factor == 1.0 else [(i, v * factor) for i, v in found]

    def _lines(self, view: View, sides: Sequence[Chosen]) -> list[tuple[float, str]]:
        """The plan, a limit of some use, or any value the person wrote."""
        _, factor = self._unit(view, view.metric)
        found: dict[float, str] = {}
        for line in view.lines:
            if line in LINES:
                share = {"plan": 1.0, "plan80": 0.8, "plan40": 0.4}[line]
                for value in self._plans(view.metric, sides):
                    found.setdefault(round(value * share * factor, 3), tr(LINES[line]))
            elif line.startswith("value:"):
                try:
                    value = float(line.removeprefix("value:"))
                except ValueError:
                    continue
                found.setdefault(value, textfmt.unit(value, self._unit(view, view.metric)[0]))
            elif line.startswith("use:"):
                for value, text in use_limit(line.removeprefix("use:"), view.metric):
                    found.setdefault(value * factor, text)
        return sorted(found.items())

    @staticmethod
    def _plans(key: str, sides: Sequence[Chosen]) -> set[float]:
        if key in ("plan_down_pct", "plan_up_pct"):
            return {100.0}
        if key not in ("download_mbps", "upload_mbps", "worst_second_mbps"):
            return set()
        plans = set()
        for side in sides:
            for scenario in side.scenarios:
                up = key == "upload_mbps"
                plan = scenario.plan_up_mbps if up else scenario.plan_down_mbps
                if plan:
                    plans.add(plan)
        return plans

    def _marks(self, sides: Sequence[Chosen], first: float, last: float) -> list[tuple[float, str]]:
        ids = {s.id for side in sides for s in side.scenarios}
        events = [e for e in self.table.around.events if e.scenario_id in ids | {None}]
        return [(at, text) for at, text in event_marks(events) if first <= at <= last]

    # --- each one -------------------------------------------------------------------------------

    def _day(self, view: View, sides: Sequence[Chosen]) -> data.Curves:
        higher = metrics.named(view.metric).higher_is_better
        curves = []
        for side in sides:
            by_hour: dict[int, list[float]] = defaultdict(list)
            curve = data.Curve(side.name, side.place)
            for i, v in self._values(view, side, view.metric):
                by_hour[self.table.times[i].hour].append(v)
                if view.shows("points"):
                    at = self.table.times[i]
                    curve.dots.append((at.hour + at.minute / 60, v, i))
            for hour, values in sorted(by_hour.items()):
                curve.line.append((float(hour), summarize(values, view.summary, higher)))
                curve.band.append(
                    (float(hour), percentile(values, 25) or 0.0, percentile(values, 75) or 0.0)
                )
                curve.counts.append(len(values))
            curve.line = _smooth(curve.line, view.smooth)
            curve.typical = self._typical(view, side)
            curves.append(curve)
        return data.Curves(
            "hour", metrics.named(view.metric).title, self._unit(view, view.metric)[0], curves,
            lines=self._lines(view, sides), gap=2.5,
            caption=tr("{what} de cada hora").format(what=lowered(tr(SUMMARIES[view.summary]))),
        )  # fmt: skip

    def _typical(self, view: View, side: Chosen) -> float | None:
        """What the comparison takes the side for: every day counts the same."""
        value = sample(side.points(view.metric), view.metric).value
        return None if value is None else value * self._unit(view, view.metric)[1]

    def _steady(self, _: View, sides: Sequence[Chosen]) -> data.Steady | None:
        groups: list[tuple[data.Steady.Group, dict[str, data.Steady.Cell]]] = []
        for side in sides:
            values = side.values("stability")
            each_day = sample([(self.table.days[i], v) for i, v in values], "stability")
            if each_day.value is None:
                continue
            low = high = None
            if (n := len(each_day.days)) > 1:
                margin = t_point(n - 1) * math.sqrt(each_day.spread / n)
                low, high = each_day.value - margin, each_day.value + margin
            cells = self._steady_cells([i for i, _ in values])
            group = data.Steady.Group(
                side.name, side.place, each_day.value,
                None if low is None else max(0.0, low), None if high is None else min(100.0, high),
                len(values), n, sum(v < steadiness.UNSTEADY for _, v in values), [],
            )  # fmt: skip
            groups.append((group, cells))
        if not groups:
            return None
        columns = [(i.key, i.title, tr(i.help)) for i in steadiness.ITEMS]
        columns.append((steadiness.PORT, tr(steadiness.PORT_NAME), tr(steadiness.PORT_HELP)))
        columns = [c for c in columns if any(c[0] in cells for _, cells in groups)]
        for one, cells in groups:
            one.cells = [cells.get(key) for key, _, _ in columns]
        return data.Steady([(title, about) for _, title, about in columns], [g for g, _ in groups])

    def _steady_cells(self, rows: Sequence[int]) -> dict[str, data.Steady.Cell]:
        """The average of each thing, and what it was worth in the score."""
        cells = {}
        items = [self.table.items[i] for i in rows]
        for item in steadiness.ITEMS:
            breathe()
            found = [v for m in items if (v := item.read(m.metrics)) is not None]
            if found:
                worth = statistics.fmean(item.score(v) for v in found)
                text = textfmt.unit(statistics.fmean(found), item.unit)
                if item.key == "micro_per_min":
                    text = tr("{n}/min").format(n=text)
                cells[item.key] = data.Steady.Cell(text, worth)
        wired = [m.run for m in items if m.run.iface_kind is Medium.ETHERNET and m.run.link_mbps]
        if wired:
            slow = sum(is_below(r) for r in wired)
            best = max(r.link_mbps or 0.0 for r in wired)
            text = tr("lenta em {n}").format(n=slow) if slow else textfmt.link(best)
            # Once is enough to look at the cable, however many good runs there are.
            score = 100.0 if not slow else 60.0 if slow < 0.1 * len(wired) else 30.0
            cells[steadiness.PORT] = data.Steady.Cell(text, score, counted=False)
        return cells

    def _moment(self, day: date, step: str) -> tuple[date, float]:
        """The group of a day and where it goes on the line: at its middle."""
        if step == "week":
            start = day - timedelta(days=day.weekday())
            middle = datetime.combine(start + timedelta(days=3), time(12))
        elif step == "month":
            start = day.replace(day=1)
            middle = datetime.combine(start + timedelta(days=14), time(12))
        else:
            start, middle = day, datetime.combine(day, time(12))
        return start, middle.astimezone().timestamp()

    def _time(self, view: View, sides: Sequence[Chosen]) -> data.Curves:
        higher = metrics.named(view.metric).higher_is_better
        curves = []
        for side in sides:
            values = self._values(view, side, view.metric)
            curve = data.Curve(side.name, side.place)
            if view.shows("points") or view.step == "run":
                curve.dots = [(self.table.stamps[i], v, i) for i, v in values]
            if view.step == "run":
                curve.line = _smooth([(x, y) for x, y, _ in curve.dots], view.smooth)
                curve.counts = [1] * len(curve.line)
            else:
                groups: dict[tuple[date, float], list[float]] = defaultdict(list)
                places = {
                    d: self._moment(d, view.step) for d in {self.table.days[i] for i, _ in values}
                }
                for i, v in values:
                    groups[places[self.table.days[i]]].append(v)
                for (_, x), found in sorted(groups.items()):
                    curve.line.append((x, summarize(found, view.summary, higher)))
                    curve.band.append(
                        (x, percentile(found, 25) or 0.0, percentile(found, 75) or 0.0)
                    )
                    curve.counts.append(len(found))
                curve.line = _smooth(curve.line, view.smooth)
            curves.append(curve)
        xs = [x for c in curves for x, _ in c.line] + [x for c in curves for x, _, _ in c.dots]
        gap = {"day": 1.6, "week": 8.0, "month": 33.0}.get(view.step, 0.0) * 86_400
        if view.step == "run":
            steps = [
                b - a for c in curves for (a, _), (b, _) in zip(c.line, c.line[1:], strict=False)
            ]
            gap = max(3 * statistics.median(steps), 3 * 3600.0) if steps else 3600.0
        found_marks = self._marks(sides, min(xs), max(xs)) if xs and view.shows("events") else []
        return data.Curves(
            "time", metrics.named(view.metric).title, self._unit(view, view.metric)[0], curves,
            marks=found_marks, lines=self._lines(view, sides), gap=gap,
        )  # fmt: skip

    def _delivery(self, view: View, sides: Sequence[Chosen]) -> data.Curves:
        """In how many of the runs it was at least this good."""
        higher = metrics.named(view.metric).higher_is_better
        curves = []
        for side in sides:
            values = sorted(v for _, v in self._values(view, side, view.metric))
            n = len(values)
            curve = data.Curve(side.name, side.place)
            every = max(1, n // 200)
            places = sorted({*range(0, n, every), n - 1}) if n else []
            curve.line = [
                (values[i], 100 * (n - i) / n if higher else 100 * (i + 1) / n) for i in places
            ]
            curves.append(curve)
        return data.Curves(
            "value", metrics.named(view.metric).title, self._unit(view, view.metric)[0], curves,
            lines=self._lines(view, sides),
        )  # fmt: skip

    def _spread(self, view: View, sides: Sequence[Chosen]) -> data.Spread:
        groups = []
        for side in sides:
            dots = [(v, i) for i, v in self._values(view, side, view.metric)]
            group = data.Spread.Group(side.name, side.place, dots, count=len(dots))
            if dots:
                values = sorted(v for v, _ in dots)
                group.low, group.high = values[0], values[-1]
                group.quarter = percentile(values, 25) or 0.0
                group.middle = statistics.median(values)
                group.three_quarters = percentile(values, 75) or 0.0
            groups.append(group)
        return data.Spread(
            metrics.named(view.metric).title, self._unit(view, view.metric)[0], groups,
            self._lines(view, sides),
        )  # fmt: skip

    def _heat(self, view: View, side: Chosen) -> dict[tuple[int, int], tuple[float, int]]:
        higher = metrics.named(view.metric).higher_is_better
        by_cell: dict[tuple[int, int], list[float]] = defaultdict(list)
        for i, v in self._values(view, side, view.metric):
            at = self.table.times[i]
            by_cell[(at.weekday(), at.hour)].append(v)
        return {k: (summarize(v, view.summary, higher), len(v)) for k, v in by_cell.items()}

    def _heats(
        self,
        view: View,
        sides: Sequence[Chosen],
        kind: str,
        cells: Sequence[dict[tuple[int, int], tuple[float, int]]],
        start: date | None = None,
    ) -> list[data.Part]:
        """One for each side, all with the same colors for the same values."""
        values = [v for one in cells for v, _ in one.values()]
        if not values:
            return []
        metric = metrics.named(view.metric)
        low, high = percentile(values, 5) or 0.0, percentile(values, 95) or 0.0
        if high - low < metric.notice(high):  # all alike: no color should say otherwise
            low = high - 4 * metric.notice(high) if metric.higher_is_better else low
            high = high if metric.higher_is_better else low + 4 * metric.notice(high)
        low = view.low if view.low is not None else low
        high = view.high if view.high is not None else high
        unit, _ = self._unit(view, view.metric)
        return [
            data.Part(
                side.name if len(sides) > 1 else "",
                data.Heat(kind, metric.title, unit, one, low, high, metric.higher_is_better,
                          sides=(side.place, side.place), start=start),
            )
            for side, one in zip(sides, cells, strict=True)
            if one
        ]  # fmt: skip

    def _weeks(self, view: View, sides: Sequence[Chosen]) -> list[data.Part]:
        return self._heats(view, sides, "week", [self._heat(view, s) for s in sides])

    def _calendars(self, view: View, sides: Sequence[Chosen]) -> list[data.Part]:
        higher = metrics.named(view.metric).higher_is_better
        by_side = []
        for side in sides:
            by_day: dict[date, list[float]] = defaultdict(list)
            for i, v in self._values(view, side, view.metric):
                by_day[self.table.days[i]].append(v)
            by_side.append(by_day)
        every = [d for one in by_side for d in one]
        if not every:
            return []
        first = max(min(every), max(every) - timedelta(days=364))
        start = first - timedelta(days=first.weekday())
        cells = [
            {
                (d.weekday(), (d - start).days // 7): (summarize(v, view.summary, higher), len(v))
                for d, v in one.items()
                if d >= first
            }
            for one in by_side
        ]
        return self._heats(view, sides, "calendar", cells, start)

    def _week_differences(self, view: View, sides: Sequence[Chosen]) -> list[data.Part]:
        if len(sides) < 2:
            return []
        metric = metrics.named(view.metric)
        unit, factor = self._unit(view, view.metric)
        reference = self._heat(view, sides[0])
        parts = []
        for other in sides[1:]:
            theirs = self._heat(view, other)
            cells = {
                k: (theirs[k][0] - reference[k][0], min(theirs[k][1], reference[k][1]))
                for k in reference.keys() & theirs.keys()
            }
            if not cells:
                continue
            middle = statistics.median(v for v, _ in reference.values())
            notice = metric.notice(middle / factor) * factor
            reach = max(percentile([abs(v) for v, _ in cells.values()], 95) or 0.0, 2 * notice)
            ahead = (sides[0], other) if metric.higher_is_better else (other, sides[0])
            parts.append(
                data.Part(
                    f"{other.name} \N{MINUS SIGN} {sides[0].name}",
                    data.Heat(
                        "week", metric.title, unit, cells, -reach, reach, metric.higher_is_better,
                        names=(ahead[0].name, ahead[1].name),
                        sides=(ahead[0].place, ahead[1].place),
                    ),
                )
            )  # fmt: skip
        return parts

    def _difference(self, view: View) -> data.Forest | None:
        sides = self.sides
        if len(sides) < 2 or not self.comparisons:
            return None
        results = self.comparisons
        asked_now = self.questions
        if view.metrics:
            results, asked_now = compare_sides(sides, view.metrics)
        by_name: dict[str, dict[int, MetricComparison]] = {}
        for place, result in enumerate(results):
            for item in result.metrics:
                by_name.setdefault(item.metric, {})[place] = item
        lines = []
        for name, found in by_name.items():
            row = [
                found.get(p) or MetricComparison(name, 0, 0, 0, 0, None, None)
                for p in range(len(results))
            ]
            if all(r.outcome is Outcome.NO_DATA for r in row):
                continue
            lines.append((metrics.named(name).title if metrics.known(name) else name, row))
        others = [(s.name, s.place) for s in sides[1:]]
        return data.Forest(sides[0].name, others, lines, asked_now)

    def _bars(self, view: View, sides: Sequence[Chosen]) -> data.Bars:
        metric = metrics.named(view.metric)
        by = fields.named(view.by or "room")
        unit, factor = self._unit(view, view.metric)
        alone = by.key == self.board.split and not self.board.sides
        column, names = self.table.groups(by.key), self.table.names(by.key)
        bars: list[tuple[str, data.Bars.Bar]] = []
        for side in sides:
            groups: dict[str, list[tuple[int, float]]] = defaultdict(list)
            for i, v in side.values(view.metric):
                keys: Any = column[i]
                for key in (keys or ()) if by.several else (keys,):
                    if key is not None:
                        groups[key].append((i, v * factor))
            for key, found in groups.items():
                if alone and key != side.key:
                    continue
                values = [v for _, v in found]
                own = view.metric in LAN_METRICS
                each_day = sample(
                    [(i if own else self.table.days[i], v) for i, v in found], view.metric
                )
                value, low, high = (
                    summarize(values, view.summary, metric.higher_is_better),
                    None,
                    None,
                )
                if view.summary == "median" and each_day.value is not None:
                    value = each_day.value
                    n = len(each_day.days)
                    if n > 1 and view.shows("margin"):
                        margin = t_point(n - 1) * math.sqrt(each_day.spread / n)
                        low, high = value - margin, value + margin
                bars.append(
                    (key, data.Bars.Bar(
 key, names.get(key, key), side.place, value, low, high,
                                        len(found), len(each_day.days)))
                )  # fmt: skip
        order = {key: place for place, key in enumerate(names)}
        if not by.fixed:  # nothing says which comes first: the best one does
            best: dict[str, float] = {}
            for key, bar in bars:
                best[key] = max(best.get(key, -math.inf), bar.value)
            ranked = sorted(best, key=lambda k: best[k], reverse=metric.higher_is_better)
            order = {key: place for place, key in enumerate(ranked)}
        bars.sort(key=lambda pair: (order.get(pair[0], 0), pair[1].side))
        several = [s.name for s in self.sides] if len(sides) > 1 and not alone else []
        return data.Bars(
            metric.title, unit, by.title, by.key, [b for _, b in bars][:MOST_BARS], several,
            self._lines(view, sides),
        )  # fmt: skip

    def _legs(self, _: View, sides: Sequence[Chosen]) -> data.Legs:
        found = []
        for side in sides:
            home = sample(side.points("gateway_ms"), "gateway_ms")
            inside = sample(side.points("within_isp_ms"), "within_isp_ms")
            after = sample(side.points("beyond_isp_ms"), "beyond_isp_ms")
            beyond = sample(side.points("beyond_home_ms"), "beyond_home_ms")
            if home.value is None or beyond.value is None:
                continue
            legs = [(0, home.value)]
            # The equipment of the ISP does not always answer: then what is after the router is one.
            if (
                inside.value is not None
                and after.value is not None
                and 2 * inside.runs >= home.runs
            ):
                legs += [(1, inside.value), (2, after.value)]
            else:
                legs.append((3, beyond.value))
            found.append((side.name, side.place, legs, home.runs))
        return data.Legs(found)

    def _scatter(self, view: View, sides: Sequence[Chosen]) -> data.Cloud:
        unit_x, factor = self._unit(view, view.other)
        unit_y, _ = self._unit(view, view.metric)
        other = self.table.numbers(view.other)
        groups = [
            (
                side.name,
                side.place,
                [
                    (x * factor, y, i)
                    for i, y in self._values(view, side, view.metric)
                    if (x := other[i]) is not None
                ],
            )
            for side in sides
        ]
        names = metrics.named(view.other).title, metrics.named(view.metric).title
        return data.Cloud(names[0], unit_x, names[1], unit_y, groups)

    def _within(self, view: View, sides: Sequence[Chosen]) -> data.Curves | None:
        if self.samples is None:
            return None
        down = self.table.numbers("download_mbps")
        last = {
            side.key: [i for i in side.rows if down[i] is not None][-MOST_TESTS:] for side in sides
        }
        ids = [self.table.items[i].run.id for rows in last.values() for i in rows]
        found = self.samples(ids)
        unit, factor = ("MB/s", 1 / 8) if view.in_bytes else ("Mbps", 1.0)
        curves = []
        for side in sides:
            seconds: dict[int, list[float]] = defaultdict(list)
            for i in last[side.key]:
                points = found.get(self.table.items[i].run.id) or ()
                if len(points) < 4:
                    continue
                start = points[0][0]
                each: dict[int, list[float]] = defaultdict(list)
                for t_ms, mbps in points:
                    each[(t_ms - start) // 1000].append(mbps * factor)
                line = [(float(s), statistics.fmean(v)) for s, v in sorted(each.items())]
                curves.append(
                    data.Curve(textfmt.when(self.table.times[i]), side.place,
                               dots=[], line=line, faint=True)
                )  # fmt: skip
                for second, value in line:
                    seconds[int(second)].append(value)
            whole = [(float(s), statistics.median(v)) for s, v in sorted(seconds.items())]
            counts = [len(v) for _, v in sorted(seconds.items())]
            curves.append(data.Curve(side.name, side.place, whole, counts=counts))
        return data.Curves("second", tr("Download"), unit, curves, gap=2.5)

    def _falls(self, _: View, sides: Sequence[Chosen]) -> data.Falls:
        """What the watch saw in the homes of each side, by the connections being looked at."""
        chosen = self.board.filter(WHEN)
        start, end = -math.inf, self.now.timestamp()
        if chosen and chosen.values and not chosen.exclude:
            events = [(e.id, parse_utc(e.at).timestamp()) for e in self.table.around.events]
            start, until = span_of(chosen.values[0], events, self.now)
            end = min(end, until)
        strips, seen = [], set()
        for side in sides:
            ids = tuple(s.id for s in side.scenarios)
            media = self._media(side)
            if (ids, media) in seen:
                continue  # two rooms of a home have the same outages
            seen.add((ids, media))
            strip = self._strip(side, ids, media, start, end)
            if strip is not None:
                strips.append(strip)
        return data.Falls(strips)

    def _media(self, side: Chosen) -> frozenset[Medium] | None:
        if "|" not in side.key and not self.board.medium and self.board.split != "medium":
            return None
        kinds = {self.table.items[i].run.iface_kind for i in side.rows}
        return frozenset(k for k in kinds if k is not None)

    def _strip(
        self, side: Chosen, ids: tuple[str, ...], media: frozenset[Medium] | None,
        start: float, end: float,
    ) -> data.Falls.Strip | None:  # fmt: skip
        around = self.table.around
        spans: list[WatchSpan] = [
            s for i in ids for s in around.spans.get(i, ()) if media is None or s.medium in media
        ]
        falls: list[Outage] = [
            o for i in ids for o in around.outages.get(i, ()) if media is None or o.medium in media
        ]
        if not spans and not falls:
            return None
        now = datetime.fromtimestamp(end, UTC)
        began = min([s.started_at for s in spans] + [o.started_at for o in falls])
        first = max(parse_utc(began).timestamp(), start, end - 60 * 86_400)
        since = datetime.fromtimestamp(first, UTC)
        found = outages.availability(spans, falls, since=since, now=now)
        if found is None:
            return None
        days = outages.days(spans, falls, first=since.astimezone().date(), now=now)
        while len(days) > 1 and not days[0].watched and not days[0].falls:
            days.pop(0)  # it is not being watched any more
        return data.Falls.Strip(
            side.name, side.place, days[-1].day, days[0].day,
            [
                data.Fall(day.day, a, (b - a) * 3600, fall.outage.place)
                for day in reversed(days)
                for a, b, fall in day.falls
            ],
            {day.day: day.watched for day in days if day.watched},
            found.isp_pct,
        )  # fmt: skip

    def _uses(self, _: View, sides: Sequence[Chosen]) -> data.Uses:
        rules = builtin_thresholds()
        found = []
        for side in sides:
            items = [self.table.items[i] for i in side.rows]
            runs = [m.metrics for m in items]
            found.append(verdicts(runs, rules.uses, nat_type=nat_type(items)))
        lines: list[tuple[str, list[Verdict | None]]] = [
            (tr(rule.label), [side[place] for side in found])
            for place, rule in enumerate(rules.uses)
        ]
        return data.Uses([(s.name, s.place) for s in sides], lines)

    # --- words ----------------------------------------------------------------------------------

    def _homes(self, view: View, sides: Sequence[Chosen]) -> list[data.Part]:
        """A map of each side; a single one when the sides are the rooms of the same home."""
        if self.board.split == "room":
            groups = [("", sorted({i for s in sides for i in s.rows}))]
        else:
            groups = [(s.name if len(sides) > 1 else "", list(s.rows)) for s in sides]
        numbers, plans = self.table.numbers(view.metric), self.table.around.plans
        known = {self.table.items[i].run.id: i for _, rows in groups for i in rows}

        def value(place: homemap.Place) -> float | None:
            found = [v for m in place.items if (v := numbers[known[m.run.id]]) is not None]
            return statistics.median(found) if found else None

        drawn = []
        for name, rows in groups:
            by_plan: dict[str, list[int]] = defaultdict(list)
            for i in rows:
                scenario = self.table.scenario(i)
                if scenario is not None and scenario.plan_id in plans:
                    by_plan[scenario.plan_id or ""].append(i)
            if by_plan:
                plan = plans[max(by_plan, key=lambda key: len(by_plan[key]))]
                items = [self.table.items[i] for i in reversed(by_plan[plan.id])]
                places = [p for p in homemap.places(plan, items)[0] if value(p) is not None]
                drawn.append((name, plan, places))
        values = [v for _, _, places in drawn for p in places if (v := value(p)) is not None]
        if not values:
            return []
        metric = metrics.named(view.metric)
        if view.metric == "signal_dbm":
            ends = homemap.metric_of("signal").scale(values)
        else:
            ends = (0.0, max(values) or 1.0)
            ends = ends if metric.higher_is_better else (ends[1], ends[0])
        parts = []
        for name, plan, places in drawn:
            for number, floor in enumerate(plan.floors):
                here = [p for p in places if p.floor == floor.id]
                if not here:
                    continue
                grounds = homemap.Grounds.of(plan, floor.id, [p.at for p in here])
                samples = homemap.samples(plan, floor.id, places, value)
                dots = [
                    data.Home.Dot(p.at, p.room or "", value(p) or 0.0, len(p.items),
                                  known[p.items[0].run.id], p.exact)
                    for p in here
                ]  # fmt: skip
                level = homemap.floor_name(floor, number) if len(plan.floors) > 1 else ""
                parts.append(data.Part(", ".join(x for x in (name, level) if x), data.Home(
                    plan, floor.id, metric.title, metric.unit, dots,
                    homemap.room_values(here, floor.id, plan, value),
                    heat(grounds.best(samples), samples) if grounds is not None else None, ends,
                )))  # fmt: skip
        return parts[:MOST_REPEATED]

    def _failed(self, view: View, sides: Sequence[Chosen]) -> int:
        """A test that failed has no number, but it must not vanish."""
        if view.chart in WITHOUT_METRIC or view.metric not in metrics.FAILED_TESTS:
            return 0
        column = self.table.numbers(view.metric)
        items = self.table.items
        return sum(
            column[i] is None
            and (
                items[i].run.status is RunStatus.FAILED
                or run_flags.SPEED_TEST_FAILED in items[i].run.flags
            )
            for side in sides
            for i in side.rows
        )

    def _missing(self, view: View, sides: Sequence[Chosen]) -> str:
        """What to measure for the chart to have something to show."""
        if not sides:
            return tr("Nenhuma medição passa por estes filtros.")
        if view.chart in (Chart.DIFFERENCE, Chart.WEEK_DIFFERENCE) and len(sides) < 2:
            return tr("Este gráfico compara linhas, e só há uma. Ligue outra em Linhas.")
        if view.chart is Chart.WEEK_DIFFERENCE:
            return tr("As linhas não têm nenhuma hora da semana em comum.")
        if view.chart is Chart.STABILITY:
            return tr("Nenhuma destas medições mediu perda ou jitter.")
        if view.chart is Chart.FALLS:
            return tr("Ligue o vigia em Quedas: ele anota cada vez que a internet cai.")
        if view.chart is Chart.HOME and not any(
            (s := self.table.scenario(i)) is not None and s.plan_id in self.table.around.plans
            for side in sides for i in side.rows
        ):  # fmt: skip
            return tr(
                "Desenhe a casa em Mapa e meça em cada cômodo: ela aparece aqui com as cores."
            )
        if view.chart is Chart.WITHIN:
            return tr("Nenhuma destas medições guardou a velocidade segundo a segundo.")
        rows = [i for side in sides for i in side.rows]
        wifi = any(self.table.items[i].run.iface_kind is Medium.WIFI for i in rows)
        if view.chart is Chart.HOME and not wifi:
            return tr("O mapa da casa é só do Wi-Fi, e nenhuma destas medições foi feita por ele.")
        if view.chart is Chart.BARS and fields.known(view.by):
            column = self.table.groups(view.by)
            if not any(column[i] for i in rows):
                if any(self.table.column(view.by)[i] for i in rows):
                    return tr("O cabo é igual na casa toda: o cômodo só conta para o Wi-Fi.")
                name = lowered(fields.named(view.by).title)
                return tr("Nenhuma destas medições diz: {field}.").format(field=name)
        name = metrics.named(view.metric).title
        if view.chart is Chart.SCATTER:
            across = self.table.numbers(view.other)
            if any(across[i] is not None for i in rows):
                return tr("Nenhuma medição tem os dois números ao mesmo tempo.")
            name = metrics.named(view.other).title
        return tr("Nenhuma destas medições tem: {metric}.").format(metric=name)


__all__ = ["ChartAnswer", "Maker", "Samples"]
