"""Ajustar: everything about one chart that can be changed (docs/plano/12, 12.8), in a drawer at the
right. Each change is seen at once, and Ctrl+Z takes it back."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)  # fmt: skip

from ispbench.explore import fields, metrics
from ispbench.explore.board import (
    AXES,
    CHARTS,
    LINES,
    REPEATED,
    SHOWN,
    SMOOTH,
    STEPS,
    SUMMARIES,
    WITHOUT_METRIC,
    Chart,
    View,
)  # fmt: skip
from ispbench.explore.findings import use_lines
from ispbench.explore.table import Table
from ispbench.gui.choosers import ListPopup, NumberField, metric_entries, split_entries
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Combo, button, clear_layout, hline, label, row
from ispbench.i18n import tr

WIDTH = 330
DRAWN = frozenset({Chart.DAY, Chart.TIME})
"""Charts with a line that can be summed up and smoothed."""
SCALED = frozenset({Chart.DAY, Chart.TIME, Chart.SPREAD, Chart.BARS, Chart.SCATTER})
LINED = frozenset({Chart.DAY, Chart.TIME, Chart.DELIVERY, Chart.SPREAD, Chart.BARS})
SUMMED = frozenset({Chart.DAY, Chart.TIME, Chart.WEEK, Chart.WEEK_DIFFERENCE, Chart.CALENDAR,
                    Chart.BARS})  # fmt: skip
PARTS = {
    Chart.DAY: ("points", "line", "band", "counts"),
    Chart.TIME: ("points", "line", "band", "counts", "events"),
    Chart.BARS: ("margin",),
}


class AdjustDrawer(QFrame):
    changed = Signal(int, object)
    """The place of the chart and its new ``View``."""
    asked = Signal(int, str)
    closed = Signal()

    def __init__(self, tokens: Tokens, parent: QWidget) -> None:
        super().__init__(parent)
        self.setProperty("role", "drawer")
        self.setFixedWidth(WIDTH)
        self.tokens = tokens
        self.place = 0
        self.view = View(Chart.DAY)
        self.table: Table | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        inside = QWidget()
        self.body = QVBoxLayout(inside)
        self.body.setContentsMargins(20, 24, 20, 24)
        self.body.setSpacing(10)
        area.setWidget(inside)
        outer.addWidget(area)

    def show_view(self, place: int, view: View, table: Table) -> None:
        """Written again only when what it offers changes, so the field in use keeps the focus."""
        shape = (place, view.chart, bool(view.each), language_free(view))
        again = shape != getattr(self, "_shape", ()) or self.table is not table
        self.place, self.view, self.table = place, view, table
        if again:
            self._shape = shape
            self._fill()

    def _set(self, **changes: object) -> None:
        view = replace(self.view, **changes)  # type: ignore[arg-type]
        if view != self.view:
            self.view = view
            self.changed.emit(self.place, view)

    # --- pieces ---------------------------------------------------------------------------------

    def _combo(self, title: str, options: Mapping[str, str], now: str,
               take: Callable[[str], None]) -> None:  # fmt: skip
        combo = Combo()
        combo.setAccessibleName(title)
        for key, name in options.items():
            combo.addItem(tr(name), key)
        combo.setCurrentIndex(max(0, combo.findData(now)))
        combo.activated.connect(lambda i: take(str(combo.itemData(i))))
        self.body.addWidget(label(title, "label"))
        self.body.addWidget(combo)

    def _pick(self, title: str, now: str, entries: Callable[[], Sequence[object]], current: str,
              take: Callable[[str], None]) -> QPushButton:  # fmt: skip
        """A button that opens a list with a search: there are too many for a plain one."""
        chosen = button(now)
        chosen.setAccessibleName(f"{title}: {now}")
        chosen.setStyleSheet("text-align: left;")

        def open_list() -> None:
            popup = ListPopup(self, self.tokens, title, entries(), current)  # type: ignore[arg-type]
            popup.chosen.connect(take)
            popup.open_under(chosen)

        chosen.clicked.connect(open_list)
        self.body.addWidget(label(title, "label"))
        self.body.addWidget(chosen)
        return chosen

    def _check(self, text: str, on: bool, take: Callable[[bool], None]) -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(on)
        box.toggled.connect(take)
        self.body.addWidget(box)
        return box

    # --- all of it ------------------------------------------------------------------------------

    def _fill(self) -> None:
        clear_layout(self.body)
        table, view = self.table, self.view
        assert table is not None  # noqa: S101 - for the type checker
        chart = view.chart
        close = button(tr("Fechar"), "ghost", on_click=self.closed.emit)
        self.body.addLayout(row(label(tr("Ajustar"), "h3"), None, close))
        self._combo(tr("Gráfico"), {str(c): name for c, (name, _) in CHARTS.items()}, str(chart),
                    lambda key: self._set(chart=Chart(key)))  # fmt: skip
        self.body.addWidget(label(tr(CHARTS[chart][1]), "muted"))
        if chart not in WITHOUT_METRIC:
            name = tr("Na vertical") if chart is Chart.SCATTER else tr("Métrica")
            metric = metrics.named(view.metric)
            self._pick(name, metric.title, lambda: metric_entries(table), view.metric,
                       lambda key: self._set(metric=key))  # fmt: skip
            self.body.addWidget(label(tr(metric.help), "small"))
        if chart is Chart.SCATTER:
            self._pick(tr("Na horizontal"), metrics.named(view.other).title,
                       lambda: metric_entries(table), view.other,
                       lambda key: self._set(other=key))  # fmt: skip
        if chart is Chart.BARS:
            self._pick(tr("Uma barra para cada"), fields.named(view.by).title,
                       lambda: [e for e in split_entries(table) if e.key], view.by,
                       lambda key: self._set(by=key))  # fmt: skip
        if chart is Chart.DIFFERENCE:
            self._which()
        if chart in SUMMED:
            self._combo(tr("Resumo"), SUMMARIES, view.summary, lambda k: self._set(summary=k))
        if chart is Chart.TIME:
            self._combo(tr("Um ponto para cada"), STEPS, view.step, lambda k: self._set(step=k))
        if chart in REPEATED:
            now = fields.named(view.each).title if view.each else tr("Não: um gráfico só")
            self._pick(tr("Um gráfico para cada"), now, lambda: split_entries(table), view.each,
                       lambda key: self._set(each=key))  # fmt: skip
        if parts := PARTS.get(chart):
            self.body.addWidget(hline())
            self.body.addWidget(label(tr("Mostrar"), "label"))
            for part in parts:
                self._check(
                    tr(SHOWN[part]), view.shows(part),
                    lambda on, p=part: self._turn(p, on),  # type: ignore[misc]
                )  # fmt: skip
        if chart in DRAWN:
            words = {str(n): tr("Não") if not n else tr("Mediana de {n} pontos").format(n=n)
                     for n in SMOOTH}  # fmt: skip
            self._combo(tr("Suavizar"), words, str(view.smooth),
                        lambda k: self._set(smooth=int(k)))  # fmt: skip
        if chart in SCALED:
            self._axis()
        if chart in LINED:
            self._lines()
        if chart not in WITHOUT_METRIC and metrics.named(view.metric).unit == "Mbps":
            self._check(tr("Em MB/s, como nos downloads"), view.in_bytes,
                        lambda on: self._set(in_bytes=on))  # fmt: skip
        self._words()
        self.body.addStretch(1)

    def _turn(self, part: str, on: bool) -> None:
        view = self.view.turn(part, on)
        if view != self.view:
            self.view = view
            self.changed.emit(self.place, view)

    def _which(self) -> None:
        """Of the difference: the usual metrics, or some chosen one by one."""
        table, view = self.table, self.view
        assert table is not None  # noqa: S101 - for the type checker
        self.body.addWidget(label(tr("Métricas"), "label"))
        from ispbench.analysis.compare import DEFAULT_METRICS

        now = view.metrics or DEFAULT_METRICS
        for key in now:
            self._check(metrics.named(key).title, True,
                        lambda _, k=key: self._set(metrics=tuple(m for m in now if m != k)))  # type: ignore[misc]  # fmt: skip

        def add(widget: QWidget) -> None:
            entries = [e for e in metric_entries(table) if e.key not in now]
            popup = ListPopup(self, self.tokens, tr("Mais uma métrica"), entries)
            popup.chosen.connect(lambda key: self._set(metrics=(*now, key)))
            popup.open_under(widget)

        more = button(tr("Mais uma métrica"), "chip", icon_name="plus", tokens=self.tokens)
        more.clicked.connect(lambda: add(more))
        line = row(more, None)
        if view.metrics:
            usual = button(tr("As de sempre"), "ghost", on_click=lambda: self._set(metrics=()))
            line.addWidget(usual)
        self.body.addLayout(line)

    def _axis(self) -> None:
        view = self.view
        self.body.addWidget(hline())
        options = {k: v for k, v in AXES.items() if k != "log" or view.chart in DRAWN}
        self._combo(tr("Eixo"), options, view.axis, lambda k: self._set(axis=k))
        low, high = NumberField(tr("De"), view.low), NumberField(tr("Até"), view.high)
        low.changed.connect(lambda v: self._set(low=v))
        high.changed.connect(lambda v: self._set(high=v))
        for field in (low, high):
            field.setMaximumWidth(WIDTH)
        self.body.addLayout(row(low, high))

    def _lines(self) -> None:
        view = self.view
        self.body.addWidget(hline())
        self.body.addWidget(label(tr("Linhas de referência"), "label"))
        values = [line for line in view.lines if line.startswith("value:")]

        def turn(key: str, on: bool) -> None:
            others = tuple(line for line in self.view.lines if line != key)
            self._set(lines=(*others, key) if on else others)

        if metrics.named(view.metric).unit in ("Mbps", "%"):
            for key, name in LINES.items():
                self._check(tr(name), key in view.lines, lambda on, k=key: turn(k, on))  # type: ignore[misc]
        for key, name in use_lines(view.metric):
            self._check(name[:1].upper() + name[1:], key in view.lines,
                        lambda on, k=key: turn(k, on))  # type: ignore[misc]  # fmt: skip
        typed = None
        if values:
            try:
                typed = float(values[0].partition(":")[2])
            except ValueError:
                typed = None
        own = NumberField(tr("Um valor"), typed)

        def write(value: float | None) -> None:
            kept = tuple(line for line in self.view.lines if not line.startswith("value:"))
            self._set(lines=kept if value is None else (*kept, f"value:{value:g}"))

        own.changed.connect(write)
        self.body.addLayout(row(label(tr("Um valor meu"), wrap=False), None, own))

    def _words(self) -> None:
        view = self.view
        self.body.addWidget(hline())
        title = QLineEdit(view.title)
        title.setAccessibleName(tr("Título"))
        title.setPlaceholderText(tr("O de sempre"))
        title.setMaxLength(200)
        title.editingFinished.connect(lambda: self._set(title=title.text().strip()))
        self.body.addWidget(label(tr("Título"), "label"))
        self.body.addWidget(title)
        note = QPlainTextEdit(view.note)
        note.setAccessibleName(tr("Uma nota sobre o gráfico"))
        note.setTabChangesFocus(True)
        note.setFixedHeight(74)
        self.body.addWidget(label(tr("Uma nota sobre o gráfico"), "label"))
        self.body.addWidget(note)
        keep = button(tr("Guardar a nota"), "chip")
        keep.clicked.connect(lambda: self._set(note=note.toPlainText().strip()[:1000]))
        self.body.addLayout(row(None, keep))
        self._check(tr("Largura inteira"), view.wide, lambda on: self._set(wide=on))
        self.body.addWidget(hline())
        usual = button(tr("Voltar ao padrão"), "ghost", on_click=self._usual)
        gone = button(tr("Tirar do painel"), "ghost",
                      on_click=lambda: self.asked.emit(self.place, "remove"))  # fmt: skip
        self.body.addLayout(row(usual, None, gone))

    def _usual(self) -> None:
        view = self.view
        self.view = View(view.chart, view.metric, other=view.other, by=view.by, wide=view.wide)
        del self._shape
        self.changed.emit(self.place, self.view)


def language_free(view: View) -> tuple[object, ...]:
    """What changes the fields the drawer offers."""
    return (view.metric, view.other, view.by, view.each, view.metrics)


__all__ = ["WIDTH", "AdjustDrawer"]
