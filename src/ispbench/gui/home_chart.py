"""The chart of the home screen: one number of the last days, run by run for a week, and one point
a day, with the spread of each, for a month, a season or a year."""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from math import ceil

from PySide6.QtWidgets import QWidget

from ispbench import events, textfmt
from ispbench.analysis.metrics import LABELS
from ispbench.domain import Medium, Scenario
from ispbench.gui import charts, dialogs
from ispbench.gui.choosers import Entry, ListPopup
from ispbench.gui.context import AppContext
from ispbench.gui.events import note as note_event
from ispbench.gui.lines_bar import Choice, Segments
from ispbench.gui.widgets import Card, Flow, label, link, row, titled
from ispbench.i18n import N_, tr
from ispbench.services import Measured

DAY_S = 86_400
PERIODS = ((7, N_("7 dias")), (30, N_("30 dias")), (90, N_("90 dias")), (365, N_("1 ano")))
SHORT = {7: N_("7 d"), 30: N_("30 d"), 90: N_("90 d"), 365: N_("1 ano")}
NUMBERS = ("download_mbps", "upload_mbps", "latency_ms", "stability")
RUN_BY_RUN = 7
"""Up to this many days each run is a point; beyond, each day is."""


def midnight(day: date) -> float:
    return datetime.combine(day, datetime.min.time()).astimezone().timestamp()


def days_axis(x0: float, x1: float, count: int) -> list[tuple[float, str]]:
    """A label for each day, at noon, or for every so many when they would not fit."""
    first = datetime.fromtimestamp(x0).astimezone().date()
    days = [first + timedelta(days=n) for n in range(round((x1 - x0) / DAY_S))]
    every = max(1, ceil(len(days) / max(1, count + 1)))
    return [(midnight(d) + DAY_S / 2, textfmt.day(d)) for d in days[::every]]


class HomeChart(Card):
    def __init__(self, ctx: AppContext, parent: QWidget, scenario: Scenario,
                 runs: Callable[[int], list[Measured]]) -> None:  # fmt: skip
        """``runs``: the ones of the last so many days, of the connection and room on screen."""
        super().__init__()
        self.ctx = ctx
        self.scenario = scenario
        self._runs = runs
        self._page = parent
        config = ctx.config
        self.number = config.home_metric if config.home_metric in NUMBERS else NUMBERS[0]
        self.days = config.home_days if config.home_days in dict(PERIODS) else RUN_BY_RUN
        t = ctx.tokens
        self.title = label("", "h3")
        note = link(tr("Anotar"), lambda: note_event(ctx, parent, scenario=scenario))
        note.setAccessibleName(tr("Anotar um evento"))
        note.setToolTip(tr("Trocou o roteador? Mudou de plano? Marque no gráfico."))
        see = link(tr("Ver como tabela"), self._table)
        links = QWidget()
        links.setLayout(row(note, see, spacing=16))
        self.add(titled(self.title, links))
        self.controls = QWidget()
        self._line = Flow()
        self.controls.setLayout(self._line)
        self.add(self.controls)
        self.chart = charts.LineChart(
            t, "Mbps", x_format=self._moment, x_axis=days_axis, gap=DAY_S / 2, title="",
            empty_text=tr("Sem medições neste período."),
        )  # fmt: skip
        self.chart.set_marks(events.marks(ctx.db.milestones.list(scenario.id)))
        self.add(self.chart, 1)
        periods = [(str(days), tr(SHORT[days]), "") for days, _ in PERIODS]
        self.period = Segments(t, tr("Período"), periods, str(self.days))
        self.period.chosen.connect(lambda days: self.show_these(days=int(days)))
        self.which = Choice(t, tr(LABELS[self.number][0]), tr("O que mostrar"))
        self.which.clicked.connect(self._pick)
        for days, name in PERIODS:
            self.period.buttons[str(days)].setAccessibleName(tr(name))
        self._line.addWidget(self.which)
        self._line.addWidget(self.period)
        self._fill()

    def _moment(self, x: float) -> str:
        when = datetime.fromtimestamp(x).astimezone()
        return textfmt.when(when) if self.days <= RUN_BY_RUN else textfmt.day(when.date())

    def _pick(self) -> ListPopup:
        entries = [Entry(key, tr(LABELS[key][0])) for key in NUMBERS]
        popup = ListPopup(self, self.ctx.tokens, tr("O que mostrar"), entries, self.number)
        popup.chosen.connect(lambda metric: self.show_these(metric=metric))
        popup.open_under(self.which)
        return popup

    def show_these(self, *, metric: str = "", days: int = 0) -> None:
        self.number, self.days = metric or self.number, days or self.days
        changed = self.ctx.config.with_(home_metric=self.number, home_days=self.days)
        self.ctx.save_config(changed)
        name = tr(LABELS[self.number][0])
        self.period.buttons[str(self.days)].setChecked(True)
        self.which.setText(f"{name} ")
        self.which.setAccessibleName(f"{tr('O que mostrar')}: {name}")
        self._fill()

    def _table(self) -> None:
        dialogs.show_table(self._page, self.title.text(), self.chart)

    def _fill(self) -> None:
        name, unit = LABELS[self.number]
        name, period = tr(name), tr(dict(PERIODS)[self.days])
        self.title.setText(tr("{metric}, {period}").format(metric=name, period=period))
        chart = self.chart
        chart.unit = "" if unit == textfmt.SCORE else unit
        chart.setAccessibleName(self.title.text())
        chart.y_max = 100.0 if unit == textfmt.SCORE else None
        today = datetime.now().astimezone().date()
        first = today - timedelta(days=self.days - 1)
        chart.x_range = (midnight(first), midnight(today + timedelta(days=1)))
        runs = [m for m in self._runs(self.days) if m.metrics.local_time.date() >= first]
        known = [(m.metrics.local_time, v) for m in runs if (v := m.metrics.get(self.number))
                 is not None]  # fmt: skip
        by_day: dict[date, list[float]] = defaultdict(list)
        for when, value in known:
            by_day[when.date()].append(value)
        noon = {d: midnight(d) + DAY_S / 2 for d in by_day}
        each = self.days <= RUN_BY_RUN
        chart.gap = DAY_S / 2 if each else max(2.5, self.days / 30) * DAY_S
        points: list[tuple[float, float | None]] = (
            sorted((when.timestamp(), value) for when, value in known)
            if each
            else [(noon[d], statistics.median(by_day[d])) for d in sorted(by_day)]
        )
        band = [(noon[d], min(v), max(v)) for d, v in sorted(by_day.items()) if len(v) > 1]
        chart.set_series(
            [
                charts.Series(name, points, self.ctx.tokens.chart_main, band=band,
                              dots=each or len(points) < 45),
                *self._references(runs, points),
            ]
        )  # fmt: skip

    def _references(
        self, runs: Sequence[Measured], points: Sequence[tuple[float, float | None]]
    ) -> list[charts.Series]:
        """What was paid for, and what the port of the cable lets through."""
        t, x_range = self.ctx.tokens, self.chart.x_range
        plan = {"download_mbps": self.scenario.plan_down_mbps,
                "upload_mbps": self.scenario.plan_up_mbps}.get(self.number)  # fmt: skip
        if not points or x_range is None:
            return []

        def flat(name: str, value: float, color: str) -> charts.Series:
            line: list[tuple[float, float | None]] = [(x_range[0], value), (x_range[1], value)]
            return charts.Series(name, line, color, dashed=True, dots=False, reference=True)

        found = [flat(tr("Plano"), plan, t.chart_second)] if plan else []
        ceilings = [c for m in runs if (c := m.metrics.ceiling_mbps) is not None]
        by_cable = all(m.run.iface_kind is Medium.ETHERNET for m in runs)
        if ceilings and by_cable and self.number == "download_mbps":
            port = statistics.median(ceilings)
            if port < 1.25 * max(plan or 0.0, max(y or 0.0 for _, y in points)):
                found.append(flat(tr("Teto da porta"), port, t.text_muted))
        return found


__all__ = ["HomeChart", "days_axis", "midnight"]
