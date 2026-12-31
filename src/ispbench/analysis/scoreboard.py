"""The scoreboard of an ISP: five marks from 0 to 10, one for each question people ask, and how
much each one may still change (docs/metodologia.md, "Placar da operadora").

Every mark is the plain average of its parts, and every part is a number that was measured, turned
into 0 to 100 by a scale that is written here. The day is the unit, as in the comparison: thirty
runs of one afternoon say less than ten days. How far a mark could be from the true one is worked
out by leaving out one day at a time (the jackknife), so nothing is drawn by lot and the same data
always gives the same answer.

There is no overall mark unless the person says what matters to them.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from ispbench.analysis.emodel import call_mos
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.outages import Day
from ispbench.analysis.periods import PEAK_HOURS
from ispbench.analysis.stability import ITEMS, Scale
from ispbench.analysis.student import t_point
from ispbench.analysis.verdicts import Level
from ispbench.i18n import N_, tr

MIN_DAYS = 3
"""With fewer days than this there is no mark at all."""
WATCHED_S = 3600.0
"""A day the watch looked at for less than this says nothing about outages."""
MONTH_S = 30 * 86400.0
ONE_FALL_MIN = 10.0
"""How long a fall takes where none was seen yet."""
SPEED_SHARE = 80.0
"""Of the plan: what the rules of 2011 asked of the monthly average, still the usual yardstick."""

Point = tuple[float, float]
"""``(sum, weight)`` of a day: the value of a part is the first over the second, all days in."""


@dataclass(frozen=True, slots=True)
class Part:
    key: str
    name: str
    unit: str
    help: str
    scale: Scale

    @property
    def title(self) -> str:
        return tr(self.name)

    def score(self, value: float) -> float:
        """A straight line between each two points of the scale."""
        points = self.scale
        if value <= points[0][0]:
            return points[0][1]
        for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):  # noqa: RUF007 - hot
            if value <= x1:
                return y0 + (value - x0) / (x1 - x0) * (y1 - y0)
        return points[-1][1]


_STEADY = {item.key: item for item in ITEMS}


def _same(key: str) -> Part:
    """A part the stability already has, with the same scale: one question, one answer."""
    item = _STEADY[key]
    return Part(key, item.name, item.unit, item.help, item.scale)


@dataclass(frozen=True, slots=True)
class Mark:
    key: str
    name: str
    asks: str
    parts: tuple[Part, ...]

    @property
    def title(self) -> str:
        return tr(self.name)


MARKS = (
    Mark("delivery", N_("Entrega"), N_("Chega o que foi contratado?"), (
        Part("peak_share", N_("Download no horário de pico"), "%",
             N_("Quanto do plano chega das 19h às 23h."),
             ((0, 0), (40, 30), (80, 70), (95, 95), (100, 100))),
        Part("enough_pct", N_("Tempo com 80% do plano"), "%",
             N_("Em quantas das medições o download passou de 80% do contratado."),
             ((0, 0), (50, 40), (80, 70), (95, 92), (100, 100))),
        Part("up_share", N_("Upload"), "%", N_("Quanto do upload contratado chega."),
             ((0, 0), (40, 30), (80, 70), (95, 95), (100, 100))),
    )),
    Mark("steady", N_("Constância"), N_("É igual a qualquer hora?"), (
        Part("hours_pct", N_("Pior hora do dia"), "%",
             N_("Quanto o pior download do dia chega perto do melhor do mesmo dia."),
             ((20, 0), (50, 40), (70, 68), (85, 88), (95, 100))),
        _same("steadiness_pct"),
    )),
    Mark("response", N_("Resposta"), N_("Responde rápido?"), (
        Part("latency_ms", N_("Latência"), "ms", N_("O tempo de ida e volta, com a rede livre."),
             ((5, 100), (15, 90), (30, 70), (60, 40), (100, 15), (200, 0))),
        Part("latency_p95_ms", N_("Latência nos piores momentos"), "ms",
             N_("A que só 5% das sondas passam."),
             ((10, 100), (30, 85), (50, 68), (100, 35), (200, 0))),
        Part("bufferbloat_ms", N_("Com a rede ocupada"), "ms",
             N_("Quanto a latência sobe quando alguém baixa ou envia algo grande."),
             ((5, 100), (30, 85), (60, 65), (200, 25), (400, 0))),
    )),
    Mark("falls", N_("Quedas"), N_("Fica no ar?"), (
        Part("up_pct", N_("Tempo no ar"), "%", N_("Do tempo que o vigia olhou."),
             ((95, 0), (99, 40), (99.5, 60), (99.9, 85), (99.99, 100))),
        Part("falls_month", N_("Quedas por mês"), "", N_("Só as da operadora, e não as da casa."),
             ((0, 100), (1, 90), (4, 65), (10, 35), (30, 0))),
        Part("back_min", N_("Tempo para voltar"), "min", N_("Quanto cada queda dura, em média."),
             ((0.5, 100), (2, 85), (10, 60), (60, 30), (240, 0))),
    )),
    Mark("live", N_("Chamadas e jogos"), N_("Dá para falar e jogar sem travar?"), (
        _same("jitter_ms"), _same("loss_pct"), _same("micro_per_min"),
        Part("call_mos", N_("Nota de chamada"), "", N_("De 1 a 5, como a telefonia mede."),
             ((2.5, 0), (3.1, 30), (3.6, 55), (4.0, 80), (4.3, 100))),
    )),
)  # fmt: skip
BY_KEY = {mark.key: mark for mark in MARKS}
LIKES = {0: N_("Não importa"), 1: N_("Importa"), 3: N_("Importa muito")}
"""What the person may say of each question, and how much each answer weighs."""


@dataclass(frozen=True, slots=True)
class PartResult:
    part: Part
    value: float
    score: float


@dataclass(frozen=True, slots=True)
class MarkResult:
    mark: Mark
    days: int = 0
    score: float | None = None
    """From 0 to 10."""
    error: float = 0.0
    """Half of the interval where the true mark is, 95 times in 100."""
    freedom: int = 0
    parts: tuple[PartResult, ...] = ()
    why: str = ""
    """Why there is no mark."""

    @property
    def low(self) -> float:
        return max(0.0, (self.score or 0.0) - self.error)

    @property
    def high(self) -> float:
        return min(10.0, (self.score or 0.0) + self.error)

    @property
    def level(self) -> Level | None:
        """As the mark is written, with one decimal: 6,5 is always the same word."""
        if self.score is None:
            return None
        shown = round(self.score, 1)
        steps = ((8.5, Level.GREAT), (6.5, Level.GOOD), (4.0, Level.FAIR))
        return next((level for least, level in steps if shown >= least), Level.POOR)

    @property
    def worst(self) -> PartResult | None:
        return min(self.parts, key=lambda p: p.score, default=None)


@dataclass(frozen=True, slots=True)
class Board:
    marks: tuple[MarkResult, ...]
    runs: int = 0
    days: int = 0
    held_back: int = 0
    """Runs whose speed says more about the cable or the Wi-Fi than about the ISP."""

    def of(self, key: str) -> MarkResult:
        return next(m for m in self.marks if m.mark.key == key)

    @property
    def any(self) -> bool:
        return any(m.score is not None for m in self.marks)


# --- the numbers of each day ----------------------------------------------------------------------


def _middle(values: Sequence[float]) -> float:
    ordered = sorted(values)
    half = len(ordered) // 2
    return ordered[half] if len(ordered) % 2 else (ordered[half - 1] + ordered[half]) / 2


def _by_day(
    runs: Sequence[RunMetrics], read: Callable[[RunMetrics], float | None],
    join: Callable[[Sequence[float]], float | None] = _middle,
) -> dict[date, Point]:  # fmt: skip
    found: defaultdict[date, list[float]] = defaultdict(list)
    for run in runs:
        value = read(run)
        if value is not None:
            found[run.local_time.date()].append(value)
    made = {day: join(values) for day, values in found.items()}
    return {day: (value, 1.0) for day, value in made.items() if value is not None}


def _average(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


def _worst_hour(values: Sequence[float]) -> float | None:
    """Two runs of a day may be of the same hour: it takes three to say something."""
    best = max(values)
    return 100 * min(values) / best if len(values) >= 3 and best > 0 else None


def _of_runs(
    runs: Sequence[RunMetrics], down: float | None, up: float | None
) -> dict[str, dict[date, Point]]:
    free = [m for m in runs if m.limited_by is None]
    points: dict[str, dict[date, Point]] = {}
    if down:
        full = down

        def share(m: RunMetrics) -> float | None:
            return None if m.download_mbps is None else min(100.0, 100 * m.download_mbps / full)

        busy = [m for m in free if m.local_time.hour in PEAK_HOURS]
        points["peak_share"] = _by_day(busy, share)
        points["enough_pct"] = _by_day(
            free, lambda m: None if (s := share(m)) is None else 100.0 * (s >= SPEED_SHARE),
            _average,
        )  # fmt: skip
        if up:
            sold = up
            points["up_share"] = _by_day(
                free,
                lambda m: None if m.upload_mbps is None else min(100, 100 * m.upload_mbps / sold),
            )
    points["hours_pct"] = _by_day(free, lambda m: m.download_mbps, _worst_hour)
    for key in ("steadiness_pct", "latency_ms", "latency_p95_ms", "bufferbloat_ms", "jitter_ms"):
        points[key] = _by_day(runs, lambda m, key=key: m.get(key))  # type: ignore[misc]
    for key in ("loss_pct", "micro_per_min"):  # fine most of the time: a median would hide them
        points[key] = _by_day(runs, lambda m, key=key: m.get(key), _average)  # type: ignore[misc]
    points["call_mos"] = _by_day(runs, lambda m: call_mos(m.latency_ms, m.jitter_ms, m.loss_pct))
    return points


def _of_falls(days: Sequence[Day]) -> dict[str, dict[date, Point]]:
    """Only what was the ISP's: ``days`` come without the falls of the home."""
    up: dict[date, Point] = {}
    count: dict[date, Point] = {}
    back: dict[date, Point] = {}
    for day in days:
        watched = sum(b - a for a, b in day.watched) * 3600
        if watched < WATCHED_S:
            continue
        # One that goes past midnight is of the day it started.
        falls = sum(f.start.astimezone().date() == day.day for _, _, f in day.falls)
        up[day.day] = 100 * max(0.0, watched - day.down_s), watched
        count[day.day] = falls * MONTH_S, watched
        back[day.day] = day.down_s / 60, float(falls)
    return {"up_pct": up, "falls_month": count, "back_min": back}


# --- the marks ------------------------------------------------------------------------------------


def _mark(mark: Mark, points: Mapping[str, Mapping[date, Point]], why: str) -> MarkResult:
    used = [(part, points[part.key]) for part in mark.parts if points.get(part.key)]
    days = sorted({day for _, by_day in used for day in by_day})
    if len(days) < MIN_DAYS:
        return MarkResult(mark, len(days), why=why)
    sums = [
        (part, by_day, math.fsum(v for v, _ in by_day.values()),
         math.fsum(w for _, w in by_day.values()))
        for part, by_day in used
    ]  # fmt: skip

    def score(without: date | None) -> float | None:
        found = []
        for part, by_day, total, weight in sums:
            value, share = by_day.get(without, (0.0, 0.0)) if without else (0.0, 0.0)
            if weight - share > 1e-9:
                found.append(part.score((total - value) / (weight - share)))
        return math.fsum(found) / len(found) if found else None

    whole = score(None)
    if whole is None:
        return MarkResult(mark, len(days), why=why)
    each = [s for day in days if (s := score(day)) is not None]
    middle = math.fsum(each) / len(each)
    count = len(each)
    error = math.sqrt((count - 1) / count * math.fsum((s - middle) ** 2 for s in each))
    freedom = max(1, count - 1)
    margin = t_point(freedom, 0.05) * error
    if mark.key == "falls":
        margin = max(margin, _one_more_fall(sums, whole))
    parts = tuple(
        PartResult(part, total / weight, part.score(total / weight))
        for part, _, total, weight in sums
        if weight > 1e-9
    )
    return MarkResult(mark, len(days), whole / 10, margin / 10, freedom, parts)


def _one_more_fall(sums: Sequence[tuple[Part, object, float, float]], now: float) -> float:
    """How far the mark would go down with a single fall more. Three days without a fall do not
    prove that there is none: they only say it is not every day."""
    totals = {part.key: (part, total, weight) for part, _, total, weight in sums}
    watched = totals["up_pct"][2]
    lasted, count = totals["back_min"][1:] if "back_min" in totals else (0.0, 0.0)
    usual_min = lasted / count if count else ONE_FALL_MIN
    found = {
        "up_pct": (totals["up_pct"][1] - 100 * usual_min * 60) / watched,
        "falls_month": (totals["falls_month"][1] + MONTH_S) / watched,
        "back_min": usual_min,
    }
    parts = BY_KEY["falls"].parts
    return max(0.0, now - math.fsum(p.score(found[p.key]) for p in parts) / len(parts))


def board(
    runs: Sequence[RunMetrics], *, plan_down: float | None = None, plan_up: float | None = None,
    days: Sequence[Day] = (),
) -> Board:  # fmt: skip
    """``days``: what the outage watch saw, a day at a time, without the falls of the home."""
    points = _of_runs(runs, plan_down, plan_up) | _of_falls(days)
    held = sum(m.limited_by is not None for m in runs)
    few = tr("Faltam dias medidos: são precisos pelo menos {n}.").format(n=MIN_DAYS)
    whys = {
        "delivery": few if plan_down else tr("Diga a velocidade contratada para ter esta nota."),
        "falls": tr("Ligue o vigia de quedas para ter esta nota."),
    }
    if plan_down and held and held == sum(m.download_mbps is not None for m in runs):
        whys["delivery"] = tr("O cabo ou o Wi-Fi segurou a velocidade em todas as medições.")
    if any(points["up_pct"]):
        whys["falls"] = few
    marks = tuple(_mark(mark, points, whys.get(mark.key, few)) for mark in MARKS)
    return Board(marks, len(runs), len({m.local_time.date() for m in runs}), held)


# --- one against the other, and all together ------------------------------------------------------


def ahead(a: MarkResult, b: MarkResult) -> int | None:
    """``-1`` when ``a`` is better for sure, ``1`` when ``b`` is, ``0`` when they cannot be told
    apart. ``None``: one of them has no mark."""
    if a.score is None or b.score is None:
        return None
    apart = b.score - a.score
    # The errors come from each side's own days: together they are smaller than their sum.
    if abs(apart) < 0.5 or abs(apart) <= math.hypot(a.error, b.error):
        return 0
    return 1 if apart > 0 else -1


@dataclass(frozen=True, slots=True)
class Overall:
    score: float
    error: float
    missing: tuple[str, ...] = field(default=())
    """Marks that matter to the person and are not there."""


def overall(found: Board, likes: Mapping[str, int]) -> Overall | None:
    """What the person said that matters, in one mark. ``None`` when nothing was said, or when none
    of what matters has a mark."""
    weights = {m.mark.key: likes.get(m.mark.key, 0) for m in found.marks}
    if not any(weights.values()):
        return None
    counted = [(m, weights[m.mark.key]) for m in found.marks
               if m.score is not None and weights[m.mark.key]]  # fmt: skip
    total = sum(w for _, w in counted)
    if not total:
        return None
    score = sum((m.score or 0.0) * w for m, w in counted) / total
    error = math.sqrt(sum((m.error * w) ** 2 for m, w in counted)) / total
    missing = tuple(m.mark.key for m in found.marks if m.score is None and weights[m.mark.key])
    return Overall(score, error, missing)


__all__ = [
    "BY_KEY", "LIKES", "MARKS", "MIN_DAYS", "Board", "Mark", "MarkResult", "Overall", "Part",
    "PartResult", "ahead", "board", "overall",
]  # fmt: skip
