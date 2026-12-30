"""A chart of the analysis on the screen: its title, what it shows, the drawing (one or several on
the same scale) and what can be done with it."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QDrag, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QGridLayout, QMenu, QWidget

from ispbench.explore.answer import Answer
from ispbench.explore.board import CHARTS, REPEATED
from ispbench.explore.data import Curves
from ispbench.explore.maker import ChartAnswer
from ispbench.gui import icons, palette
from ispbench.gui.plots import CurvesPlot, Plot, plot_for
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import (
    Card,
    clear_layout,
    dots,
    grid,
    label,
    link,
    row,
    set_role,
)  # fmt: skip
from ispbench.i18n import tr

MIME = "application/x-ispbench-chart"
PART = 260
"""The least width of one of several charts of the same card."""


class _Handle(QWidget):
    """The title of a card: dragging it takes the chart to another place."""

    grabbed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._from: QPoint | None = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(tr("Arraste para mudar de lugar"))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if event.button() is Qt.MouseButton.LeftButton:
            self._from = event.position().toPoint()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if self._from is None:
            return
        moved = (event.position().toPoint() - self._from).manhattanLength()
        if moved >= QApplication.startDragDistance():
            self._from = None
            self.grabbed.emit()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        del event
        self._from = None


class ChartCard(Card):
    adjust = Signal(int)
    asked = Signal(int, str)
    """Something of the menu: ``table``, ``copy``, ``image``, ``data``, ``again``, ``remove``,
    ``before``, ``after``."""
    dropped = Signal(int, int)
    """The chart in the first place was let go over this one."""
    opened = Signal(int)
    """A run, by its row."""
    picked = Signal(int, tuple)
    pointed = Signal(str, object, object)
    """The axis, the place, and the plot that says so."""
    zoomed = Signal(object, object)

    def __init__(self, tokens: Tokens, place: int) -> None:
        super().__init__(margins=(18, 14, 14, 16))
        self.tokens = tokens
        self.place = place
        self.answer: Answer | None = None
        self.chart: ChartAnswer | None = None
        self.plots: list[Plot] = []
        self.setAcceptDrops(True)
        self.title = label("", "strong")
        self.title.setStyleSheet("font-size: 16px;")
        self.said = label("", "muted")
        self.whole = link(tr("Ver tudo"), lambda: self.zoomed.emit(None, None))
        self.whole.hide()
        menu = QMenu()
        for name, text, icon_name in (
            ("table", tr("Ver como tabela"), "table-2"),
            ("copy", tr("Copiar imagem"), "copy"),
            ("copy_data", tr("Copiar os dados"), "table-2"),
            ("image", tr("Guardar imagem…"), "image"),
            ("data", tr("Guardar os dados…"), "download"),
            ("", "", ""),
            ("before", tr("Mover para antes"), "arrow-up"),
            ("after", tr("Mover para depois"), "arrow-down"),
            ("again", tr("Duplicar"), "plus"),
            ("remove", tr("Tirar do painel"), "trash-2"),
        ):
            if not name:
                menu.addSeparator()
                continue
            action = QAction(icons.icon(icon_name, tokens.text_muted, 16), text, menu)
            action.setObjectName(name)
            action.triggered.connect(partial(self._ask, name))
            menu.addAction(action)
        self.menu = menu
        self.dots = dots(menu, tr("O que fazer com este gráfico"), tokens)
        settings = QMenu()
        self.tune = dots(settings, tr("Ajustar este gráfico"), tokens)
        self.tune.setMenu(None)  # type: ignore[arg-type]
        self.tune.setIcon(icons.icon("sliders-horizontal", tokens.text_muted, 17))
        self.tune.clicked.connect(lambda: self.adjust.emit(self.place))
        handle = _Handle()
        head = row(self.title, spacing=6)
        head.setStretch(0, 1)
        handle.setLayout(head)
        handle.grabbed.connect(self._drag)
        top = row(handle, self.whole, self.tune, self.dots, spacing=2)
        top.setStretch(0, 1)
        self.add(top)
        self.add(self.said)
        self.keys = label("", "small", rich=True)
        self.add(self.keys)
        self.holder = QWidget()
        self.area: QGridLayout = grid(1, 16)
        self.holder.setLayout(self.area)
        self.add(self.holder)
        self.notes = label("", "small")
        self.add(self.notes)
        self.body.addStretch(1)

    def _ask(self, name: str) -> None:
        self.asked.emit(self.place, name)

    @property
    def colors(self) -> list[str]:
        assert self.answer is not None  # noqa: S101 - for the type checker
        return [palette.shade(self.tokens, s.color) for s in self.answer.sides]

    def show_chart(self, answer: Answer, chart: ChartAnswer) -> None:
        """New numbers: a chart of the same kind changes in its place, without blinking."""
        same = [type(p.data) for p in self.plots] == [type(p.data) for p in chart.parts]
        self.answer, self.chart = answer, chart
        self.title.setText(chart.title)
        self.setAccessibleName(chart.title)
        what = chart.finding or chart.question
        self.said.setText(what if chart.parts else chart.empty)
        self.said.setToolTip(f"{tr(CHARTS[chart.view.chart][0])}: {chart.question}")
        for action in self.menu.actions():
            if action.objectName() in ("table", "copy", "copy_data", "image", "data"):
                action.setEnabled(bool(chart.parts))
        several = len(chart.parts) > 1 and len(answer.sides) > 1
        if several and chart.view.chart in REPEATED:
            self.keys.setText(
                "&nbsp;&nbsp; ".join(
                    f"<span style='color:{color}'>●</span> {side.name}"
                    for side, color in zip(answer.sides, self.colors, strict=True)
                )
            )
        self.keys.setVisible(several and chart.view.chart in REPEATED)
        notes = chart.notes()
        # Where the Wi-Fi is the question, saying it under every chart would only be noise.
        about_isps = answer.board.split in ("scenario", "isp", "plan", "tech", "place")
        if (
            chart.by_wifi
            and about_isps
            and any(
                answer.table.column("medium")[i] == "wifi"
                for s in answer.sides
                for i in s.rows[:50]
            )
        ):
            notes.append(tr("O Wi-Fi da casa interfere neste número."))
        self.notes.setText(" ".join(notes))
        self.notes.setVisible(bool(notes))
        if same and chart.parts:
            for plot, part in zip(self.plots, chart.parts, strict=True):
                plot.show_data(part.data, chart.view, self.colors, chart.scale)
                plot.setAccessibleDescription(self.said.text())
            self._names()
        else:
            self._build()
        self.whole.hide()

    def _build(self) -> None:
        assert self.chart is not None  # noqa: S101 - for the type checker
        clear_layout(self.area)
        self.plots = []
        for part in self.chart.parts:
            plot = plot_for(self.tokens, part.data, self.chart.view, self.colors, self.chart.scale)
            plot.compact = len(self.chart.parts) > 1
            plot.setAccessibleName(f"{self.chart.title} {part.name}".strip())
            plot.setAccessibleDescription(self.said.text())
            plot.row_opened.connect(self.opened.emit)
            plot.picked.connect(partial(self.picked.emit, self.place))
            plot.pointed.connect(partial(self._pointed, plot))
            if isinstance(plot, CurvesPlot):
                plot.zoomed.connect(partial(self._zoomed, plot))
            self.plots.append(plot)
        self._arrange()

    def _names(self) -> None:
        assert self.chart is not None  # noqa: S101 - for the type checker
        for name, part in zip(self._heads, self.chart.parts, strict=False):
            name.setText(part.name)

    def _arrange(self) -> None:
        """Several small charts beside each other, as many as fit."""
        assert self.chart is not None  # noqa: S101 - for the type checker
        room = max(self.width() - 32, PART)
        columns = 1 if len(self.plots) < 2 else max(1, min(3, (room + 16) // (PART + 16)))
        self._columns = columns
        self._heads = []
        for index, (plot, part) in enumerate(zip(self.plots, self.chart.parts, strict=True)):
            line, column = divmod(index, columns)
            if part.name:
                name = label(part.name, "strong")
                self._heads.append(name)
                self.area.addWidget(name, 2 * line, column)
            self.area.addWidget(plot, 2 * line + 1, column, Qt.AlignmentFlag.AlignTop)
        for column in range(3):
            self.area.setColumnStretch(column, 1 if column < columns else 0)

    def _pointed(self, plot: Plot, axis: str, place: object) -> None:
        self.pointed.emit(axis, place, plot)

    def _zoomed(self, plot: CurvesPlot, window: object) -> None:
        self.whole.setVisible(window is not None)
        self.zoomed.emit(window, plot)

    def point(self, axis: str, place: float | None, but: object) -> None:
        for plot in self.plots:
            if plot is not but and axis == plot.AXIS:
                plot.point_elsewhere(place)

    def come_to(self, window: tuple[float, float] | None, but: object = None) -> None:
        for plot in self.plots:
            if isinstance(plot, CurvesPlot) and isinstance(plot.data, Curves):
                if plot is but or plot.data.axis != "time":
                    continue
                plot.blockSignals(True)
                plot.come_to(window)
                plot.blockSignals(False)
                self.whole.setVisible(window is not None)

    # --- to another place -----------------------------------------------------------------------

    def _drag(self) -> None:
        drag = QDrag(self)
        data = QMimeData()
        data.setData(MIME, str(self.place).encode())
        drag.setMimeData(data)
        picture = self.grab()
        drag.setPixmap(picture.scaledToWidth(260, Qt.TransformationMode.SmoothTransformation))
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()
            set_role(self, "cardTarget")

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt
        del event
        set_role(self, "card")

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt
        set_role(self, "card")
        text = bytes(event.mimeData().data(MIME).data()).decode("ascii", "ignore")
        if text.isdigit():
            event.acceptProposedAction()
            self.dropped.emit(int(text), self.place)


__all__ = ["ChartCard"]
