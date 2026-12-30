"""What an analysis is (docs/plano/12, 12.3): filters, sides and charts, described by choices that
fit in a small text. A panel is saved, copied, sent to another computer and opened by the command
line as that text."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from enum import StrEnum
from typing import Any

from ispbench.explore import fields as run_fields
from ispbench.explore import metrics
from ispbench.explore.filters import WHEN, Filter
from ispbench.i18n import N_, tr

FORMAT = 1
MOST_SIDES = 6
"""More than this and nobody tells the colors apart: more groups go side by side, in the bars or in
charts of their own."""


class Chart(StrEnum):
    DIFFERENCE = "difference"
    DAY = "day"
    STABILITY = "stability"
    TIME = "time"
    DELIVERY = "delivery"
    SPREAD = "spread"
    WEEK = "week"
    WEEK_DIFFERENCE = "week_difference"
    FALLS = "falls"
    LEGS = "legs"
    SCATTER = "scatter"
    BARS = "bars"
    WITHIN = "within"
    CALENDAR = "calendar"
    USES = "uses"
    HOME = "home"


CHARTS: dict[Chart, tuple[str, str]] = {
    Chart.DIFFERENCE: (N_("Diferença em todas as métricas"), N_("Em que cada um é melhor?")),
    Chart.DAY: (N_("Ao longo do dia"), N_("Em que horário piora?")),
    Chart.STABILITY: (N_("Estabilidade"), N_("Dá para contar com ela?")),
    Chart.TIME: (N_("Linha do tempo"), N_("Como foi ao longo dos dias?")),
    Chart.DELIVERY: (N_("Curva de entrega"), N_("Em quantos por cento das vezes chega a tanto?")),
    Chart.SPREAD: (N_("Distribuição"), N_("É constante ou varia muito?")),
    Chart.WEEK: (N_("Semana em calor"), N_("Que dia e hora evitar?")),
    Chart.WEEK_DIFFERENCE: (N_("Calor da diferença"), N_("Quando um lado ganha do outro?")),
    Chart.FALLS: (N_("Linha de quedas"), N_("Quando caiu, e por quanto tempo?")),
    Chart.LEGS: (N_("Trechos da conexão"), N_("Onde está a demora?")),
    Chart.SCATTER: (N_("Dispersão"), N_("Uma coisa explica a outra?")),
    Chart.BARS: (N_("Barras por grupo"), N_("Qual cômodo, banda ou mês é melhor?")),
    Chart.WITHIN: (N_("Dentro do teste"), N_("A velocidade se mantém?")),
    Chart.CALENDAR: (N_("Calendário"), N_("Que dias foram ruins?")),
    Chart.USES: (N_("Para que cada um serve"), N_("Dá para jogar, trabalhar e ver filmes?")),
    Chart.HOME: (N_("Mapa da casa"), N_("Em que lugar da casa é bom?")),
}
"""The name of each chart and the question it answers."""
WITHOUT_METRIC = frozenset(
    {Chart.DIFFERENCE, Chart.STABILITY, Chart.FALLS, Chart.LEGS, Chart.WITHIN, Chart.USES}
)
REPEATED = frozenset({Chart.DAY, Chart.TIME, Chart.DELIVERY, Chart.SPREAD, Chart.SCATTER})
"""Charts that can be drawn once for each group, with the same scale."""

SUMMARIES = {
    "median": N_("Mediana"),
    "mean": N_("Média"),
    "p10": N_("10% mais baixos"),
    "p90": N_("10% mais altos"),
    "p95": N_("5% mais altos"),
    "best": N_("Melhor"),
    "worst": N_("Pior"),
}
STEPS = {
    "run": N_("Cada medição"),
    "day": N_("Dia"),
    "week": N_("Semana"),
    "month": N_("Mês"),
}
AXES = {
    "auto": N_("Automático"),
    "zero": N_("A partir do zero"),
    "fit": N_("Ajustado aos dados"),
    "log": N_("Escala logarítmica"),
}
SHOWN = {
    "points": N_("Cada medição"),
    "line": N_("Linha"),
    "band": N_("Faixa dos 50% centrais"),
    "margin": N_("Margem de erro"),
    "counts": N_("Número de medições"),
    "events": N_("Eventos anotados"),
}
LINES = {
    "plan": N_("Plano"),
    "plan80": N_("80% do plano"),
    "plan40": N_("40% do plano"),
}
SMOOTH = (0, 3, 7)
COLUMNS = (1, 2, 3)


@dataclass(frozen=True, slots=True)
class View:
    """One chart of a panel, with everything that was adjusted in it."""

    chart: Chart
    metric: str = "download_mbps"
    other: str = "signal_dbm"
    """The horizontal axis of a scatter."""
    metrics: tuple[str, ...] = ()
    """Of the difference: which ones; empty for the usual ones."""
    by: str = "room"
    """What the bars gather."""
    each: str = ""
    """One chart for each value of this field."""
    summary: str = "median"
    step: str = "day"
    hidden: tuple[str, ...] = ()
    """What was turned off, of ``SHOWN``."""
    shown: tuple[str, ...] = ()
    """What was turned on besides the usual."""
    axis: str = "auto"
    low: float | None = None
    high: float | None = None
    lines: tuple[str, ...] = ()
    """Of ``LINES``, or ``value:100``."""
    smooth: int = 0
    in_bytes: bool = False
    """MB/s instead of Mbps."""
    title: str = ""
    note: str = ""
    wide: bool = False
    """The whole width of the panel."""

    def shows(self, part: str) -> bool:
        usual = {"points", "line", "band", "counts", "events", "margin"}
        if self.chart is Chart.DAY:
            usual -= {"points"}
        if self.chart is Chart.TIME:
            usual -= {"band"}
        return part in self.shown or (part in usual and part not in self.hidden)

    def turn(self, part: str, on: bool) -> View:
        hidden = tuple(p for p in self.hidden if p != part)
        shown = tuple(p for p in self.shown if p != part)
        return replace(
            self, hidden=hidden if on else (*hidden, part), shown=(*shown, part) if on else shown
        )


@dataclass(frozen=True, slots=True)
class Side:
    """One of the things compared: the runs that pass its filters."""

    name: str
    filters: tuple[Filter, ...] = ()
    color: str = ""


@dataclass(frozen=True, slots=True)
class Board:
    name: str = ""
    ready: str = ""
    """Which of the ready-made ones it is, or came from."""
    filters: tuple[Filter, ...] = ()
    split: str = "source"
    """The field whose values make the sides; empty for a single side with everything."""
    picked: tuple[str, ...] = ()
    """The values chosen; empty for the ones with the most runs."""
    sides: tuple[Side, ...] = ()
    """Sides made by hand, in the place of ``split``."""
    names: Mapping[str, str] = field(default_factory=dict)
    """Of the sides the person renamed."""
    colors: Mapping[str, str] = field(default_factory=dict)
    reference: str = ""
    """The side the others are measured against; empty for the first."""
    even: bool = True
    """Compare only what is comparable (``explore.even``)."""
    views: tuple[View, ...] = ()
    columns: int = 2
    """How many charts beside each other, where they fit."""
    note: str = ""
    """What the person has to say about it, for the report."""

    # --- changes --------------------------------------------------------------------------------

    def with_(self, **changes: Any) -> Board:
        return replace(self, **changes)

    def with_filter(self, wanted: Filter) -> Board:
        """In the place of the one of the same field, if there is; an empty one takes it out."""
        others = tuple(f for f in self.filters if f.field != wanted.field)
        empty = not wanted.values and wanted.low is None and wanted.high is None
        if empty:
            return replace(self, filters=others)
        places = [f.field for f in self.filters]
        if wanted.field in places:
            place = places.index(wanted.field)
            return replace(self, filters=(*others[:place], wanted, *others[place:]))
        return replace(self, filters=(*others, wanted))

    def without(self, name: str) -> Board:
        return replace(self, filters=tuple(f for f in self.filters if f.field != name))

    def filter(self, name: str) -> Filter | None:
        return next((f for f in self.filters if f.field == name), None)

    @property
    def medium(self) -> str:
        """``ethernet``, ``wifi`` or nothing: what the switch at the top says."""
        found = self.filter("medium")
        return found.values[0] if found and len(found.values) == 1 and not found.exclude else ""

    def only(self, medium: str) -> Board:
        return self.with_filter(Filter("medium", (medium,) if medium else ()))

    @property
    def when(self) -> str:
        found = self.filter(WHEN)
        return found.values[0] if found and found.values else ""

    def with_view(self, place: int, view: View) -> Board:
        return replace(self, views=(*self.views[:place], view, *self.views[place + 1 :]))

    def adding(self, view: View, place: int | None = None) -> Board:
        at = len(self.views) if place is None else place
        return replace(self, views=(*self.views[:at], view, *self.views[at:]))

    def without_view(self, place: int) -> Board:
        return replace(self, views=(*self.views[:place], *self.views[place + 1 :]))

    def moving(self, place: int, to: int) -> Board:
        """The chart in ``place`` goes to the place ``to`` of the list without it."""
        views = list(self.views)
        view = views.pop(place)
        views.insert(max(0, min(to, len(views))), view)
        return replace(self, views=tuple(views))

    # --- as text --------------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Only what differs from the usual, so the text is short and survives new choices."""
        plain = Board()
        found: dict[str, Any] = {"format": FORMAT}
        for name in ("name", "ready", "split", "reference", "even", "columns", "note"):
            if (value := getattr(self, name)) != getattr(plain, name):
                found[name] = value
        if self.picked:
            found["picked"] = list(self.picked)
        for name in ("names", "colors"):
            if value := getattr(self, name):
                found[name] = dict(value)
        if self.filters:
            found["filters"] = [f.to_dict() for f in self.filters]
        if self.sides:
            found["sides"] = [
                {"name": s.name, "filters": [f.to_dict() for f in s.filters]}
                | ({"color": s.color} if s.color else {})
                for s in self.sides
            ]
        found["views"] = [view_dict(v) for v in self.views]
        return found

    @classmethod
    def from_dict(cls, data: Any) -> Board:
        """Raises ``ValueError`` for what is not a panel. A file may come from someone else, so
        everything in it is looked at."""
        if not isinstance(data, Mapping):
            raise ValueError(tr("Não é um painel do ISP Bench."))
        if data.get("format", FORMAT) != FORMAT:
            raise ValueError(tr("Este painel é de uma versão mais nova do app."))
        split = _text(data, "split", "source")
        if split and not run_fields.known(split):
            raise ValueError(tr("Filtro desconhecido: {name}").format(name=split))
        sides = []
        for item in _list(data, "sides")[:MOST_SIDES]:
            if not isinstance(item, Mapping):
                raise ValueError(tr("Não é um painel do ISP Bench."))
            made = tuple(Filter.from_dict(f) for f in _list(item, "filters"))
            sides.append(Side(_text(item, "name", ""), made, color(_text(item, "color", ""))))
        return cls(
            name=_text(data, "name", ""),
            ready=_text(data, "ready", ""),
            filters=tuple(Filter.from_dict(f) for f in _list(data, "filters")),
            split=split,
            picked=tuple(str(k) for k in _list(data, "picked"))[:MOST_SIDES],
            sides=tuple(sides),
            names=_words(data, "names"),
            colors={k: c for k, v in _words(data, "colors").items() if (c := color(v))},
            reference=_text(data, "reference", ""),
            even=bool(data.get("even", True)),
            views=tuple(view_from(v) for v in _list(data, "views")),
            columns=columns if (columns := data.get("columns")) in COLUMNS else 2,
            note=_text(data, "note", ""),
        )

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


def loads(text: str) -> Board:
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(tr("Não é um painel do ISP Bench.")) from exc
    return Board.from_dict(data)


def _text(data: Mapping[str, Any], name: str, usual: str) -> str:
    value = data.get(name, usual)
    if not isinstance(value, str):
        raise ValueError(tr("Não é um painel do ISP Bench."))
    return value[:400]


def _list(data: Mapping[str, Any], name: str) -> list[Any]:
    value = data.get(name, [])
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError(tr("Não é um painel do ISP Bench."))
    return value


def _words(data: Mapping[str, Any], name: str) -> dict[str, str]:
    value = data.get(name, {})
    if not isinstance(value, Mapping):
        raise ValueError(tr("Não é um painel do ISP Bench."))
    return {str(k): str(v)[:80] for k, v in value.items()}


def color(text: str) -> str:
    """``#RRGGBB``, or nothing: it goes into a style sheet and a picture."""
    ok = len(text) == 7 and text[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in text[1:])
    return text if ok else ""


def view_dict(view: View) -> dict[str, Any]:
    usual = View(view.chart)
    found: dict[str, Any] = {"chart": str(view.chart)}
    for f in fields(View):
        value = getattr(view, f.name)
        if f.name != "chart" and value != getattr(usual, f.name):
            found[f.name] = list(value) if isinstance(value, tuple) else value
    return found


def view_from(data: Any) -> View:
    if not isinstance(data, Mapping):
        raise ValueError(tr("Não é um painel do ISP Bench."))
    try:
        chart = Chart(data.get("chart", ""))
    except ValueError:
        raise ValueError(
            tr("Gráfico desconhecido: {name}").format(name=data.get("chart"))
        ) from None
    usual = View(chart)
    values: dict[str, Any] = {}
    for f in fields(View):
        if f.name == "chart" or f.name not in data:
            continue
        given, normal = data[f.name], getattr(usual, f.name)
        if f.name in ("low", "high"):
            fits = given is None or (isinstance(given, int | float) and abs(given) < 1e12)
        elif isinstance(normal, tuple):
            fits = isinstance(given, list) and all(isinstance(v, str) for v in given)
            given = tuple(given) if fits else given
        else:
            fits = type(given) is type(normal)
        if not fits:
            raise ValueError(tr("Não é um painel do ISP Bench."))
        values[f.name] = given
    view = replace(usual, **values)
    for name in (view.metric, view.other, *view.metrics):
        if not metrics.known(name):
            raise ValueError(tr("Não conheço a métrica “{name}”.").format(name=name))
    for name in (view.by, view.each):
        if name and not run_fields.known(name):
            raise ValueError(tr("Filtro desconhecido: {name}").format(name=name))
    chosen = ((view.summary, SUMMARIES), (view.step, STEPS), (view.axis, AXES))
    if any(value not in options for value, options in chosen):
        raise ValueError(tr("Não é um painel do ISP Bench."))
    return replace(view, title=view.title[:200], note=view.note[:1000])


__all__ = [
    "AXES",
    "CHARTS",
    "COLUMNS",
    "LINES",
    "MOST_SIDES",
    "REPEATED",
    "SHOWN",
    "SMOOTH",
    "STEPS",
    "SUMMARIES",
    "WITHOUT_METRIC",
    "Board",
    "Chart",
    "Side",
    "View",
    "loads",
]
