"""The answer of each chart, as numbers: what the app draws, the command line writes and the tables
show. Each one also gives its rows as text, so a chart always has a table that says the same."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from ispbench import textfmt
from ispbench.analysis import heatmap as homeheat
from ispbench.analysis.compare import MetricComparison
from ispbench.analysis.verdicts import Verdict
from ispbench.domain import FloorPlan, Place
from ispbench.domain.floorplan import Point
from ispbench.i18n import N_, tr

Rows = tuple[list[str], list[list[str]]]
"""The heading and the lines of a table."""


class Data(Protocol):
    def rows(self) -> Rows: ...

    @property
    def empty(self) -> bool: ...


@dataclass(slots=True)
class Curve:
    name: str
    side: int
    """Which side it is of: its color."""
    line: list[tuple[float, float]] = field(default_factory=list)
    band: list[tuple[float, float, float]] = field(default_factory=list)
    """``(x, low, high)``."""
    counts: list[int] = field(default_factory=list)
    """Runs behind each point of the line."""
    dots: list[tuple[float, float, int]] = field(default_factory=list)
    """``(x, y, row of the table)``: each run."""
    faint: bool = False
    """One of many, behind the one that sums them up."""
    typical: float | None = None
    """The whole line in a number: what the day is worth, on average."""


@dataclass(slots=True)
class Curves:
    """Lines over the hours, the days, the values or the seconds of a test."""

    axis: str
    """``hour``, ``time``, ``value`` or ``second``."""
    metric: str
    unit: str
    curves: list[Curve]
    marks: list[tuple[float, str]] = field(default_factory=list)
    """Moments worth a line, with what happened."""
    lines: list[tuple[float, str]] = field(default_factory=list)
    """Values worth a line, with what they are."""
    gap: float | None = None
    """No line joins two points further apart than this."""
    caption: str = ""
    """Beside the unit: what each point is."""

    @property
    def empty(self) -> bool:
        return not any(c.line or c.dots for c in self.curves)

    def _x(self, x: float) -> str:
        match self.axis:
            case "hour":
                return f"{x:.0f}h"
            case "time":
                return textfmt.when(datetime.fromtimestamp(x).astimezone(), year=True)
            case "second":
                return textfmt.elapsed(x, 1)
        return textfmt.unit(x, self.unit)

    def rows(self) -> Rows:
        heads = {"hour": tr("Hora"), "time": tr("Quando"), "second": tr("Tempo"),
                 "value": self.metric}  # fmt: skip
        share = self.axis == "value"
        unit = "%" if share else self.unit
        curves = [c for c in self.curves if not c.faint]
        head = [heads[self.axis], *(c.name for c in curves)]
        several = any(c.counts for c in curves)
        if several:
            head += [tr("Medições de {name}").format(name=c.name) for c in curves]
        lookup = [dict(c.line) for c in curves]
        counted = [dict(zip((x for x, _ in c.line), c.counts, strict=False)) for c in curves]
        xs = sorted({x for known in lookup for x in known})
        body = []
        for x in xs:
            line = [self._x(x), *(textfmt.unit(known.get(x), unit) for known in lookup)]
            if several:
                line += [str(known.get(x, 0)) for known in counted]
            body.append(line)
        return head, body


@dataclass(slots=True)
class Heat:
    """Squares: the hours of the week, or the days of the months."""

    kind: str
    """``week`` or ``calendar``."""
    metric: str
    unit: str
    cells: dict[tuple[int, int], tuple[float, int]]
    """``(weekday, hour)`` or ``(weekday, week)``: the value and how many runs."""
    low: float
    high: float
    higher_is_better: bool
    names: tuple[str, str] = ("", "")
    """Of a difference: who is ahead below zero, and who is above."""
    sides: tuple[int, int] = (0, 0)
    start: date | None = None
    """Of a calendar: the Monday of the first week."""

    @property
    def diverging(self) -> bool:
        return bool(self.names[1])

    @property
    def empty(self) -> bool:
        return not self.cells

    def rows(self) -> Rows:
        from ispbench.explore.fields import WEEKDAYS

        head = [tr("Dia"), tr("Hora"), self.metric, tr("Medições")]
        body = []
        for (day, column), (value, count) in sorted(self.cells.items()):
            text = textfmt.unit(value, self.unit)
            if self.diverging:
                text = ("+" if value >= 0 else "\N{MINUS SIGN}") + textfmt.unit(
                    abs(value), self.unit
                )
            body.append([tr(WEEKDAYS[day]), f"{column}h", text, str(count)])
        if self.kind == "calendar" and self.start is not None:
            head = [tr("Dia"), self.metric, tr("Medições")]
            by_date = sorted(
                (self.day_of(day, week), value, count)
                for (day, week), (value, count) in self.cells.items()
            )
            body = [
                [d.strftime("%d/%m/%Y"), textfmt.unit(value, self.unit), str(count)]
                for d, value, count in by_date
            ]
        return head, body

    def day_of(self, weekday: int, week: int) -> date:
        start = self.start or date(1970, 1, 5)
        return date.fromordinal(start.toordinal() + 7 * week + weekday)


@dataclass(slots=True)
class Spread:
    """Every run of each side, with the box of the middle half."""

    @dataclass(slots=True)
    class Group:
        name: str
        side: int
        dots: list[tuple[float, int]]
        """``(value, row)``."""
        low: float = 0.0
        quarter: float = 0.0
        middle: float = 0.0
        three_quarters: float = 0.0
        high: float = 0.0
        count: int = 0

    metric: str
    unit: str
    groups: list[Group]
    lines: list[tuple[float, str]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not any(g.dots for g in self.groups)

    def rows(self) -> Rows:
        head = [tr("Lado"), tr("Medições"), tr("Menor"), tr("25% mais baixos até"), tr("Mediana"),
                tr("25% mais altos desde"), tr("Maior")]  # fmt: skip
        return head, [
            [
                g.name,
                str(g.count),
                *(
                    textfmt.unit(v if g.count else None, self.unit)
                    for v in (g.low, g.quarter, g.middle, g.three_quarters, g.high)
                ),
            ]
            for g in self.groups
        ]


@dataclass(slots=True)
class Forest:
    """The difference in every metric, each with its margin."""

    reference: str
    others: list[tuple[str, int]]
    """The name and the side of each one that is measured against the reference."""
    lines: list[tuple[str, list[MetricComparison]]]
    """A metric and its comparison with each of the others."""
    asked: int = 0
    """How many comparisons share the 5%."""

    @property
    def empty(self) -> bool:
        return not any(c.diff is not None for _, found in self.lines for c in found)

    def rows(self) -> Rows:
        from ispbench.analysis.compare import signed

        head = [tr("Métrica"), self.reference, tr("Comparado com"), tr("Valor"), tr("Diferença"),
                tr("Margem de erro"), tr("Conclusão")]  # fmt: skip
        body = []
        for name, found in self.lines:
            for (other, _), item in zip(self.others, found, strict=True):
                interval = "—"
                if item.ci_low is not None and item.ci_high is not None:
                    interval = tr("{low} a {high}").format(
                        low=signed(item.ci_low, item.unit), high=signed(item.ci_high, item.unit)
                    )
                body.append(
                    [
                        name,
                        textfmt.unit(item.value_a, item.unit),
                        other,
                        textfmt.unit(item.value_b, item.unit),
                        "—" if item.diff is None else signed(item.diff, item.unit),
                        interval,
                        item.verdict(self.reference, other),
                    ]
                )
        return head, body


@dataclass(slots=True)
class Bars:
    @dataclass(slots=True)
    class Bar:
        key: str
        name: str
        side: int
        value: float
        low: float | None
        high: float | None
        """The margin; ``None`` with fewer than two days."""
        count: int
        days: int

    metric: str
    unit: str
    by: str
    by_key: str
    """The field of ``by``, for a filter."""
    bars: list[Bar]
    sides: list[str] = field(default_factory=list)
    """Their names, when each group has a bar for each."""
    lines: list[tuple[float, str]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.bars

    def rows(self) -> Rows:
        several = len(self.sides) > 1
        head = [self.by, *([tr("Lado")] if several else []), self.metric, tr("Margem de erro"),
                tr("Medições"), tr("Dias")]  # fmt: skip
        body = []
        for bar in self.bars:
            margin = "—"
            if bar.low is not None and bar.high is not None:
                margin = tr("{low} a {high}").format(
                    low=textfmt.unit(bar.low, self.unit), high=textfmt.unit(bar.high, self.unit)
                )
            side = [self.sides[bar.side]] if several else []
            value = textfmt.unit(bar.value, self.unit)
            body.append([bar.name, *side, value, margin, str(bar.count), str(bar.days)])
        return head, body


LEGS = (
    N_("Até o roteador"),
    N_("Do roteador à operadora"),
    N_("Da operadora ao destino"),
    N_("Do roteador ao destino"),
)
"""The last one stands for the two before it when the equipment of the ISP does not answer."""


@dataclass(slots=True)
class Legs:
    sides: list[tuple[str, int, list[tuple[int, float]], int]]
    """The name, the side, ``(leg, ms)`` in the order of the way, and the runs."""

    @property
    def empty(self) -> bool:
        return not self.sides

    def rows(self) -> Rows:
        head = [tr("Lado"), tr("Trecho"), tr("Tempo"), tr("Medições")]
        return head, [
            [name, tr(LEGS[leg]), textfmt.ms(value), str(count)]
            for name, _, legs, count in self.sides
            for leg, value in legs
        ]


@dataclass(slots=True)
class Cloud:
    """Two metrics, one against the other."""

    name_x: str
    unit_x: str
    name_y: str
    unit_y: str
    groups: list[tuple[str, int, list[tuple[float, float, int]]]]
    """The name, the side and ``(x, y, row)`` of each run."""

    @property
    def empty(self) -> bool:
        return not any(dots for _, _, dots in self.groups)

    def rows(self) -> Rows:
        head = [tr("Lado"), self.name_x, self.name_y]
        return head, [
            [name, textfmt.unit(x, self.unit_x), textfmt.unit(y, self.unit_y)]
            for name, _, dots in self.groups
            for x, y, _ in dots
        ]


PLACES = {
    Place.ISP: N_("Operadora"),
    Place.HOME: N_("Wi-Fi ou roteador"),
    Place.UNKNOWN: N_("Não deu para saber"),
}


@dataclass(frozen=True, slots=True)
class Fall:
    day: date
    start: float
    """Hours since midnight."""
    seconds: float
    place: Place


@dataclass(slots=True)
class Falls:
    @dataclass(slots=True)
    class Strip:
        name: str
        side: int
        first: date
        last: date
        falls: list[Fall]
        watched: dict[date, list[tuple[float, float]]]
        """The hours of each day in which somebody was looking."""
        isp_pct: float | None = None

    strips: list[Strip]

    @property
    def empty(self) -> bool:
        return not any(s.watched or s.falls for s in self.strips)

    def rows(self) -> Rows:
        head = [tr("Lado"), tr("Dia"), tr("Hora"), tr("Durou"), tr("De onde")]
        body = []
        for strip in self.strips:
            for fall in strip.falls:
                minutes = round(fall.start * 60)
                body.append(
                    [
                        strip.name,
                        fall.day.strftime("%d/%m/%Y"),
                        f"{minutes // 60:02d}:{minutes % 60:02d}",
                        textfmt.seconds(fall.seconds),
                        tr(PLACES[fall.place]),
                    ]
                )
        return head, body


@dataclass(slots=True)
class Steady:
    """How steady each side is: the score, and each thing that makes it."""

    @dataclass(frozen=True, slots=True)
    class Cell:
        text: str
        score: float | None
        """What it is worth from 0 to 100, for the mark beside it."""
        counted: bool = True
        """Whether ``score`` is its part in the score of the side."""

    @dataclass(slots=True)
    class Group:
        name: str
        side: int
        score: float
        low: float | None
        high: float | None
        """The margin; ``None`` with fewer than two days."""
        runs: int
        days: int
        unsteady: int
        """Runs with a score under 50."""
        cells: list[Steady.Cell | None]
        """In the order of ``items``; ``None`` where it was not measured."""

    items: list[tuple[str, str]]
    """The title and the explanation of each column."""
    groups: list[Group]

    @property
    def empty(self) -> bool:
        return not self.groups

    def rows(self) -> Rows:
        from ispbench.analysis.stability import word

        head = [tr("Lado"), tr("Nota de 0 a 100"), tr("Como é"), tr("Margem de erro"),
                *(title for title, _ in self.items), tr("Medições"),
                tr("Com problema")]  # fmt: skip
        body = []
        for group in self.groups:
            margin = "—"
            if group.low is not None and group.high is not None:
                margin = tr("{low} a {high}").format(
                    low=textfmt.unit(group.low, textfmt.SCORE),
                    high=textfmt.unit(group.high, textfmt.SCORE),
                )
            body.append(
                [
                    group.name,
                    textfmt.unit(group.score, textfmt.SCORE),
                    word(group.score),
                    margin,
                    *("—" if cell is None else cell.text for cell in group.cells),
                    str(group.runs),
                    str(group.unsteady),
                ]
            )
        return head, body


@dataclass(slots=True)
class Uses:
    names: list[tuple[str, int]]
    lines: list[tuple[str, list[Verdict | None]]]

    @property
    def empty(self) -> bool:
        return not any(v and v.level is not None for _, found in self.lines for v in found)

    def rows(self) -> Rows:
        head = [tr("Uso"), *(name for name, _ in self.names)]
        return head, [
            [
                use,
                *(
                    v.level.label if v is not None and v.level is not None else tr("Sem dados")
                    for v in found
                ),
            ]
            for use, found in self.lines
        ]


@dataclass(slots=True)
class Home:
    """A floor of a home, with what was measured in it."""

    @dataclass(slots=True)
    class Dot:
        at: Point
        room: str
        value: float
        count: int
        row: int
        """The newest run made there."""
        exact: bool

    plan: FloorPlan
    floor: str
    name: str
    """Of the metric."""
    unit: str
    dots: list[Dot]
    rooms: dict[str, float]
    """The number of each room, by the id of its name."""
    painted: homeheat.Heat | None = None
    ends: tuple[float, float] = (0.0, 1.0)
    """The worst and the best of the colors; the same for every map of the chart."""

    @property
    def empty(self) -> bool:
        return not self.dots

    def rows(self) -> Rows:
        head = [tr("Lugar"), self.name, tr("Medições")]
        return head, [
            [d.room or tr("Ponto"), textfmt.unit(d.value, self.unit), str(d.count)]
            for d in self.dots
        ]


@dataclass(frozen=True, slots=True)
class Part:
    """A chart; or one of several, when there is one for each group."""

    name: str
    data: Data


def union(parts: Sequence[Part]) -> tuple[float, float] | None:
    """The same scale for charts side by side: from the lowest to the highest of all."""
    values: list[float] = []
    for part in parts:
        if isinstance(part.data, Curves):
            for curve in part.data.curves:
                values += [y for _, y in curve.line]
                values += [y for _, y, _ in curve.dots]
                values += [v for _, low, high in curve.band for v in (low, high)]
        elif isinstance(part.data, Spread):
            values += [v for g in part.data.groups for v, _ in g.dots]
        elif isinstance(part.data, Cloud):
            values += [y for _, _, dots in part.data.groups for _, y, _ in dots]
    return (min(values), max(values)) if values else None


__all__ = [
    "LEGS",
    "PLACES",
    "Bars",
    "Cloud",
    "Curve",
    "Curves",
    "Data",
    "Fall",
    "Falls",
    "Forest",
    "Heat",
    "Legs",
    "Part",
    "Rows",
    "Spread",
    "Steady",
    "Uses",
    "union",
]
