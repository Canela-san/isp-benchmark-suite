"""Charts drawn with QPainter, in the style of the report (docs/plano/06-aplicativo.md, 6.6):
axes with units, no decoration, and gaps where there is no data, never a line joining far-apart
points. Each chart can also give its data as rows, for the "ver como tabela" button.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ispbench import textfmt
from ispbench.campaigns.plan import Coverage, Slot, SlotState
from ispbench.gui.theme import Tokens
from ispbench.i18n import N_, tr

WEEKDAYS = (N_("Seg"), N_("Ter"), N_("Qua"), N_("Qui"), N_("Sex"), N_("Sáb"), N_("Dom"))


def nice_step(span: float, ticks: int = 4) -> float:
    if span <= 0:
        return 1.0
    raw = span / ticks
    magnitude = float(10 ** math.floor(math.log10(raw)))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude:
            return factor * magnitude
    return 10 * magnitude


SECOND_STEPS = (0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 15, 20, 30, 60, 90, 120, 180, 300, 600, 900, 1800)
LABEL_PX = 64
"""Room for one label under a chart."""


def seconds_axis(x0: float, x1: float, count: int) -> list[tuple[float, str]]:
    """Labels for an axis in seconds since the run started, at round steps ("0 s", "15 s",
    "30 s"...), with a decimal only when the run is shorter than a few seconds."""
    raw = (x1 - x0) / max(1, count)
    step = next((s for s in SECOND_STEPS if s >= raw), 3600.0)
    value = math.ceil(x0 / step - 1e-9) * step
    ticks = []
    while value <= x1 + step * 1e-6:
        ticks.append((value, textfmt.elapsed(value, step)))
        value += step
    return ticks


def _color(value: str, alpha: float = 1.0) -> QColor:
    color = QColor(value)
    color.setAlphaF(alpha)
    return color


def _small_font(widget: QWidget, size: int = 11, weight: int = 500) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    return font


@dataclass(slots=True)
class Series:
    name: str
    points: list[tuple[float, float | None]]
    """``(x, y)``; ``y = None`` breaks the line."""
    color: str
    dashed: bool = False
    dots: bool = True
    line: bool = True
    band: list[tuple[float, float, float]] = field(default_factory=list)
    """``(x, low, high)``: a shaded range behind the line."""
    reference: bool = False
    """A reference line (the plan): drawn across gaps."""


class LineChart(QWidget):
    """Values over time (or over the seconds of a run)."""

    def __init__(
        self,
        tokens: Tokens,
        unit: str,
        *,
        x_format: Callable[[float], str],
        x_axis: Callable[[float, float, int], list[tuple[float, str]]] | None = None,
        gap: float | None = None,
        zero: bool = True,
        empty_text: str = "",
        min_height: int = 210,
        title: str = "",
    ) -> None:
        super().__init__()
        self.tokens = tokens
        self.unit = unit
        self.x_format = x_format
        self.x_axis = x_axis
        self.gap = gap
        self.zero = zero
        self.empty_text = empty_text or tr("Sem dados ainda.")
        self.series: list[Series] = []
        self.marks: list[tuple[float, str]] = []
        """Moments worth a line across the chart, with what happened."""
        self.x_range: tuple[float, float] | None = None
        self.y_max: float | None = None
        self.setMinimumHeight(min_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setAccessibleName(title)
        self._plot = QRectF()
        self._scale: tuple[float, float, float, float] = (0, 1, 0, 1)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(480, 220)

    def set_series(self, series: Sequence[Series]) -> None:
        self.series = list(series)
        self.update()

    def set_marks(self, marks: Sequence[tuple[float, str]]) -> None:
        self.marks = sorted(marks)
        self.setAccessibleDescription(
            "; ".join(f"{self.x_format(x)}: {name}" for x, name in self.marks)
        )
        self.update()

    def rows(self) -> tuple[list[str], list[list[str]]]:
        head = [tr("Quando"), *(f"{s.name} ({self.unit})" for s in self.series)]
        xs = sorted({x for s in self.series for x, _ in s.points})
        lookup = [dict(s.points) for s in self.series]
        body = [
            [self.x_format(x), *(textfmt.number(values.get(x), 1) for values in lookup)] for x in xs
        ]
        return head, body

    # --- drawing ------------------------------------------------------------------------------

    def _bounds(self) -> tuple[float, float, float, float] | None:
        xs = [x for s in self.series for x, y in s.points if y is not None]
        xs += [x for s in self.series for x, _, _ in s.band]
        ys = [y for s in self.series for _, y in s.points if y is not None]
        ys += [high for s in self.series for _, _, high in s.band]
        if not xs or not ys:
            return None
        x0, x1 = self.x_range if self.x_range else (min(xs), max(xs))
        if x1 - x0 <= 0:
            x0, x1 = x0 - 1, x1 + 1
        low = 0.0 if self.zero else min(ys)
        high = max(max(ys), self.y_max or 0)
        if high <= low:
            high = low + 1
        step = nice_step(high - low)
        low = math.floor(low / step) * step
        high = math.ceil(high * 1.04 / step) * step
        return x0, x1, low, high

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = self._bounds()
        font = _small_font(self)
        painter.setFont(font)
        if bounds is None:
            painter.setPen(_color(t.text_muted))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.empty_text)
            return
        x0, x1, low, high = bounds
        left, right, top, bottom = 52.0, 14.0, 26.0, 26.0
        plot = QRectF(left, top, self.width() - left - right, self.height() - top - bottom)
        self._plot = plot
        self._scale = (x0, x1, low, high)

        def px(x: float) -> float:
            return plot.left() + (x - x0) / (x1 - x0) * plot.width()

        def py(y: float) -> float:
            return plot.bottom() - (y - low) / (high - low) * plot.height()

        # grid and y labels
        step = nice_step(high - low)
        value = low
        while value <= high + step / 2:
            y = py(value)
            painter.setPen(QPen(_color(t.chart_grid), 1))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(_color(t.text_muted))
            text = textfmt.number(value, 0 if step >= 1 else 1)
            painter.drawText(
                QRectF(0, y - 8, left - 8, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
            value += step
        painter.setPen(_color(t.text_muted))
        painter.drawText(QRectF(0, 2, left + 80, 16), Qt.AlignmentFlag.AlignLeft, self.unit)

        # x labels: at round steps when the chart knows its axis, else a few evenly spread
        count = max(2, min(8, int(plot.width() // LABEL_PX)))
        if self.x_axis is not None:
            for x, text in self.x_axis(x0, x1, count):
                center = min(max(px(x), plot.left() + 20), plot.right() - 20)
                rect = QRectF(center - 60, plot.bottom() + 6, 120, 16)
                painter.drawText(rect, Qt.AlignmentFlag.AlignHCenter, text)
        else:
            for index in range(count):
                x = x0 + (x1 - x0) * index / (count - 1)
                align = Qt.AlignmentFlag.AlignHCenter
                rect = QRectF(px(x) - 60, plot.bottom() + 6, 120, 16)
                if index == 0:
                    rect = QRectF(px(x), plot.bottom() + 6, 120, 16)
                    align = Qt.AlignmentFlag.AlignLeft
                elif index == count - 1:
                    rect = QRectF(px(x) - 120, plot.bottom() + 6, 120, 16)
                    align = Qt.AlignmentFlag.AlignRight
                painter.drawText(rect, align, self.x_format(x))

        # legend
        if len(self.series) > 1:
            x = plot.right()
            for series in reversed(self.series):
                width = painter.fontMetrics().horizontalAdvance(series.name)
                x -= width
                painter.setPen(_color(t.text_muted))
                painter.drawText(
                    QRectF(x, 2, width + 2, 16), Qt.AlignmentFlag.AlignLeft, series.name
                )
                x -= 16
                pen = QPen(_color(series.color), 2.4)
                if series.dashed:
                    pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawLine(QPointF(x, 10), QPointF(x + 11, 10))
                x -= 18

        self._draw_marks(painter, plot, px)
        painter.setClipRect(plot.adjusted(-6, -6, 6, 6))
        for series in self.series:
            if series.band:
                path = QPainterPath()
                upper = [(px(x), py(h)) for x, _, h in series.band]
                lower = [(px(x), py(lo)) for x, lo, _ in reversed(series.band)]
                path.moveTo(*upper[0])
                for point in upper[1:] + lower:
                    path.lineTo(*point)
                path.closeSubpath()
                painter.fillPath(path, _color(series.color, 0.12))
            if series.line:
                pen = QPen(_color(series.color), 2.2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                if series.dashed:
                    pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                path = QPainterPath()
                previous: float | None = None
                drawing = False
                for xv, yv in series.points:
                    far = (
                        self.gap is not None
                        and not series.reference
                        and previous is not None
                        and xv - previous > self.gap
                    )
                    if yv is None or far:
                        drawing = False
                    if yv is None:
                        previous = None
                        continue
                    if drawing:
                        path.lineTo(px(xv), py(yv))
                    else:
                        path.moveTo(px(xv), py(yv))
                        drawing = True
                    previous = xv
                painter.drawPath(path)
            if series.dots:
                painter.setPen(QPen(_color(t.surface), 1.5))
                painter.setBrush(_color(series.color))
                radius = 3.2 if len(series.points) < 80 else 2.0
                for xv, yv in series.points:
                    if yv is not None:
                        painter.drawEllipse(QPointF(px(xv), py(yv)), radius, radius)

    def _draw_marks(self, painter: QPainter, plot: QRectF, px: Callable[[float], float]) -> None:
        """Under the data: a dashed line, and the name beside it where there is room."""
        t = self.tokens
        metrics = painter.fontMetrics()
        seen = [(px(x), name) for x, name in self.marks if plot.left() <= px(x) <= plot.right()]
        for index, (x, name) in enumerate(seen):
            painter.setPen(QPen(_color(t.text_muted, 0.7), 1.2, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_color(t.accent))
            painter.drawEllipse(QPointF(x, plot.top()), 4, 4)
            end = seen[index + 1][0] if index + 1 < len(seen) else plot.right()
            room = end - x - 14
            left = room < 60 and index == len(seen) - 1  # no room after it: write it before
            if left:
                room = x - (seen[index - 1][0] if index else plot.left()) - 14
            if room < 40:
                continue
            text = metrics.elidedText(name, Qt.TextElideMode.ElideRight, round(room))
            width = metrics.horizontalAdvance(text) + 2
            rect = QRectF(x - width - 9 if left else x + 9, plot.top() - 7, width, 16)
            painter.fillRect(rect.adjusted(-2, 0, 2, 0), _color(t.surface))
            painter.setPen(_color(t.text))
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter, text)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _mark_at(self, position: QPointF) -> str | None:
        x0, x1, _, _ = self._scale
        for x, name in self.marks:
            place = self._plot.left() + (x - x0) / (x1 - x0) * self._plot.width()
            if abs(place - position.x()) < 6 and position.y() < self._plot.top() + 16:
                return f"{name}\n{self.x_format(x)}"
        return None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if self._plot.isNull() or not self.series:
            return
        mark = self._mark_at(event.position())
        if mark is not None:
            QToolTip.showText(event.globalPosition().toPoint(), mark, self)
            return
        x0, x1, low, high = self._scale
        position = event.position()
        best: tuple[float, str] | None = None
        for series in self.series:
            for x, y in series.points:
                if y is None:
                    continue
                sx = self._plot.left() + (x - x0) / (x1 - x0) * self._plot.width()
                sy = self._plot.bottom() - (y - low) / (high - low) * self._plot.height()
                distance = math.hypot(sx - position.x(), sy - position.y())
                if distance < 24 and (best is None or distance < best[0]):
                    text = f"{series.name}: {textfmt.unit(y, self.unit)}\n{self.x_format(x)}"
                    best = (distance, text)
        if best is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(event.globalPosition().toPoint(), best[1], self)


class WeekGrid(QWidget):
    """The project's signature: each dot is one hour of the week. Full yellow is an hour where the
    download reached the reference; faded, below it; an empty ring, no measurement yet."""

    def __init__(self, tokens: Tokens, *, on_dark: bool = False) -> None:
        super().__init__()
        self.tokens = tokens
        self.on_dark = on_dark
        self.cells: dict[tuple[int, int], tuple[float, int]] = {}
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setMouseTracking(True)
        self._geometry: tuple[float, float, float, float] = (0, 0, 1, 1)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(520, 200)

    def set_cells(self, cells: dict[tuple[int, int], tuple[float, int]]) -> None:
        self.cells = cells
        hours = len(cells)
        self.setAccessibleName(tr("Grade da semana: {n} horas com medição de 168.").format(n=hours))
        self.update()

    def rows(self) -> tuple[list[str], list[list[str]]]:
        head = [tr("Dia"), tr("Hora"), tr("Download em relação à referência"), tr("Medições")]
        body = [
            [tr(WEEKDAYS[day]), f"{hour}h", textfmt.pct(100 * score, 0), str(runs)]
            for (day, hour), (score, runs) in sorted(self.cells.items())
        ]
        return head, body

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_small_font(self))
        left = 38.0
        cell = min((self.width() - left - 4) / 24, (self.height() - 26) / 7)
        top = max(22.0, (self.height() - 7 * cell) / 2)
        radius = cell * 0.34
        self._geometry = (left, top, cell, radius)
        muted = _color(t.sidebar_muted if self.on_dark else t.text_muted)
        painter.setPen(muted)
        for hour in range(0, 24, 3):
            painter.drawText(
                QRectF(left + hour * cell - cell, top - 20, cell * 3, 16),
                Qt.AlignmentFlag.AlignHCenter,
                f"{hour}h",
            )
        ring = _color(t.sidebar_hover if self.on_dark else t.border)
        for day in range(7):
            y = top + day * cell + cell / 2
            painter.setPen(muted)
            painter.drawText(
                QRectF(0, y - 8, left - 6, 16), Qt.AlignmentFlag.AlignLeft, tr(WEEKDAYS[day])
            )
            for hour in range(24):
                x = left + hour * cell + cell / 2
                value = self.cells.get((day, hour))
                if value is None:
                    painter.setPen(QPen(ring, 1.2))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(QPointF(x, y), radius * 0.8, radius * 0.8)
                    continue
                score, runs = value
                alpha = 0.22 + 0.78 * score if runs >= 2 else 0.22 + 0.4 * score
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(_color(t.accent, alpha))
                painter.drawEllipse(QPointF(x, y), radius, radius)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        left, top, cell, _ = self._geometry
        position = event.position()
        hour = int((position.x() - left) // cell)
        day = int((position.y() - top) // cell)
        if not (0 <= hour < 24 and 0 <= day < 7):
            QToolTip.hideText()
            return
        value = self.cells.get((day, hour))
        when = f"{tr(WEEKDAYS[day])}, {hour}h"
        if value is None:
            text = tr("{when}: sem medição").format(when=when)
        else:
            score, runs = value
            text = tr("{when}: {pct} da referência, {n} medições").format(
                when=when, pct=textfmt.pct(100 * score, 0), n=runs
            )
        QToolTip.showText(event.globalPosition().toPoint(), text, self)


def _slot_dot(
    t: Tokens, painter: QPainter, center: QPointF, radius: float, state: SlotState
) -> None:
    empty = Qt.BrushStyle.NoBrush
    if state in (SlotState.DONE, SlotState.PARTIAL):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_color(t.accent, 1.0 if state is SlotState.DONE else 0.45))
    elif state is SlotState.FUTURE:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_color(t.outline, 0.55))
        radius *= 0.42
    elif state is SlotState.SKIPPED:
        painter.setPen(QPen(_color(t.text_muted), 1.8))
        painter.drawLine(center - QPointF(radius * 0.7, 0), center + QPointF(radius * 0.7, 0))
        return
    elif state is SlotState.FAILED:
        painter.setPen(QPen(_color(t.error), 2.0))
        reach = radius * 0.62
        painter.drawLine(center - QPointF(reach, reach), center + QPointF(reach, reach))
        painter.drawLine(center + QPointF(-reach, reach), center + QPointF(reach, -reach))
        return
    else:
        pending = state is SlotState.PENDING
        painter.setPen(QPen(_color(t.accent if pending else t.outline), 1.8))
        painter.setBrush(empty)
    painter.drawEllipse(center, radius, radius)


LEGEND = (
    (SlotState.DONE, N_("medida")),
    (SlotState.PARTIAL, N_("medida em parte")),
    (SlotState.FAILED, N_("a internet falhou")),
    (SlotState.SKIPPED, N_("pulada")),
    (SlotState.MISSED, N_("computador desligado")),
    (SlotState.FUTURE, N_("por vir")),
)


class CoverageLegend(QWidget):
    """What each dot of the map means: a column beside a short campaign, a row under a long one."""

    def __init__(self, tokens: Tokens, *, across: bool) -> None:
        super().__init__()
        self.tokens = tokens
        self.across = across
        self.setAccessibleName(tr("Legenda do mapa"))
        fixed = QSizePolicy.Policy.Fixed
        self.setSizePolicy(QSizePolicy.Policy.Expanding if across else fixed, fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(420, 20) if self.across else QSize(190, 22 * len(LEGEND) + 4)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_small_font(self))
        x, y = 8.0, 10.0
        for state, name in LEGEND:
            text = tr(name)
            _slot_dot(self.tokens, painter, QPointF(x, y), 6.0, state)
            painter.setPen(_color(self.tokens.text_muted))
            width = painter.fontMetrics().horizontalAdvance(text) + 4
            painter.drawText(QRectF(x + 13, y - 9, width, 18), Qt.AlignmentFlag.AlignVCenter, text)
            if self.across:
                x += width + 34
            else:
                y += 22


class CoverageGrid(QWidget):
    """A campaign, one dot per planned measurement: days across, times of the day down
    (docs/plano/03-metodologia.md, 3.11). Full: measured; ring: missed; small: still to come."""

    run_clicked = Signal(str)

    LEFT = 48.0
    TOP = 22.0
    CELL = 26.0

    def __init__(self, tokens: Tokens, found: Coverage, *, title: str = "") -> None:
        super().__init__()
        self.tokens = tokens
        self.found = found
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setAccessibleName(
            tr("{title}: {done} medições feitas, {missed} perdidas.").format(
                title=title, done=found.done, missed=found.missed
            )
        )

    def _cell(self) -> tuple[float, float]:
        """Width and height of a cell: narrower for a month, flatter for 24 times a day."""
        wide = (self.width() - self.LEFT - 4) / max(1, len(self.found.days))
        return min(self.CELL + 8, wide), self._high()

    def _high(self) -> float:
        times = len(self.found.times)
        return self.CELL if times <= 8 else 17.0 if times <= 24 else 11.0

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(420, round(self.TOP + self._high() * len(self.found.times) + 4))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(260, self.sizeHint().height())

    def natural_width(self) -> int:
        """With the dots as far apart as they get."""
        return round(self.LEFT + (self.CELL + 8) * max(6, len(self.found.days)) + 4)

    def rows(self) -> tuple[list[str], list[list[str]]]:
        slots = [s for s in self.found.slots.values() if s.state is not SlotState.FUTURE]
        ordered = sorted(slots, key=lambda s: (s.day, s.time))
        head = [tr("Dia"), tr("Hora"), tr("Situação")]
        return head, [[textfmt.day(s.day), s.time, s.describe()] for s in ordered]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_small_font(self))
        wide, high = self._cell()
        painter.setPen(_color(t.text_muted))
        every = max(1, math.ceil(42 / wide))
        for column, day in enumerate(self.found.days):
            if column % every == 0:
                rect = QRectF(self.LEFT + column * wide + wide / 2 - 30, 0, 60, 16)
                painter.drawText(rect, Qt.AlignmentFlag.AlignHCenter, textfmt.day(day))
        for row, at in enumerate(self.found.times):
            rect = QRectF(0, self.TOP + row * high, self.LEFT - 10, high)
            align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            if high > 12 or row % 2 == 0:  # with 48 a day, only the whole hours fit
                painter.setPen(_color(t.text_muted))
                painter.drawText(rect.adjusted(0, -3, 0, 3), align, at)
            for column, day in enumerate(self.found.days):
                slot = self.found.slots.get((day, at))
                if slot is not None:
                    center = QPointF(
                        self.LEFT + (column + 0.5) * wide, self.TOP + (row + 0.5) * high
                    )
                    _slot_dot(self.tokens, painter, center, min(wide, high) * 0.32, slot.state)

    def _slot_at(self, position: QPointF) -> Slot | None:
        wide, high = self._cell()
        column = math.floor((position.x() - self.LEFT) / wide)
        row = math.floor((position.y() - self.TOP) / high)
        if not (0 <= column < len(self.found.days) and 0 <= row < len(self.found.times)):
            return None
        return self.found.slots.get((self.found.days[column], self.found.times[row]))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        slot = self._slot_at(event.position())
        clickable = slot is not None and slot.run_id is not None
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor
        )
        if slot is None:
            QToolTip.hideText()
            return
        text = f"{textfmt.day(slot.day)}, {slot.time}: {slot.describe()}"
        QToolTip.showText(event.globalPosition().toPoint(), text, self)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        slot = self._slot_at(event.position())
        if slot is not None and slot.run_id is not None:
            self.run_clicked.emit(slot.run_id)


@dataclass(slots=True)
class Group:
    name: str
    color: str
    values: list[float]


class DotStrip(QWidget):
    """One row of dots per scenario, one dot per run, and a tick at the median: the spread is as
    visible as the middle (3.12)."""

    def __init__(self, tokens: Tokens, unit: str, *, title: str = "") -> None:
        super().__init__()
        self.tokens = tokens
        self.unit = unit
        self.groups: list[Group] = []
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(title)

    ROW = 62.0
    """Each scenario: its name on top, then its band of dots."""

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(480, 40 + int(self.ROW) * max(1, len(self.groups)))

    def set_groups(self, groups: Sequence[Group]) -> None:
        self.groups = list(groups)
        self.setMinimumHeight(40 + int(self.ROW) * max(1, len(self.groups)))
        self.updateGeometry()
        self.update()

    def rows(self) -> tuple[list[str], list[list[str]]]:
        head = [tr("Cenário"), tr("Medições"), tr("Menor"), tr("Mediana"), tr("Maior")]
        body = []
        for group in self.groups:
            values = sorted(group.values)
            if not values:
                body.append([group.name, "0", "—", "—", "—"])
                continue
            middle = values[len(values) // 2]
            if len(values) % 2 == 0:
                middle = (values[len(values) // 2 - 1] + middle) / 2
            body.append(
                [
                    group.name,
                    str(len(values)),
                    textfmt.unit(values[0], self.unit),
                    textfmt.unit(middle, self.unit),
                    textfmt.unit(values[-1], self.unit),
                ]
            )
        return head, body

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        values = [v for g in self.groups for v in g.values]
        if not values:
            painter.setFont(_small_font(self))
            painter.setPen(_color(t.text_muted))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr("Sem dados ainda."))
            return
        high = max(values) * 1.05 or 1.0
        step = nice_step(high)
        high = math.ceil(high / step) * step
        left, right, top = 8.0, 18.0, 4.0
        width = self.width() - left - right
        bottom = top + self.ROW * len(self.groups)

        def px(v: float) -> float:
            return left + v / high * width

        bands = [
            (top + self.ROW * index + 24, top + self.ROW * (index + 1) - 2)
            for index in range(len(self.groups))
        ]
        painter.setFont(_small_font(self))
        value = 0.0
        while value <= high + step / 2:
            x = px(value)
            painter.setPen(QPen(_color(t.chart_grid), 1))
            for band_top, band_bottom in bands:
                painter.drawLine(QPointF(x, band_top), QPointF(x, band_bottom))
            painter.setPen(_color(t.text_muted))
            painter.drawText(
                QRectF(x - 40, bottom + 4, 80, 16),
                Qt.AlignmentFlag.AlignHCenter,
                textfmt.number(value, 0 if step >= 1 else 1),
            )
            value += step
        painter.drawText(
            QRectF(left + width - 80, bottom + 20, 80 + right, 16),
            Qt.AlignmentFlag.AlignRight,
            self.unit,
        )
        for (band_top, band_bottom), group in zip(bands, self.groups, strict=True):
            name_y = band_top - 22
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_color(group.color))
            painter.drawEllipse(QPointF(left + 5, name_y + 9), 5.0, 5.0)
            painter.setPen(_color(t.text))
            painter.setFont(_small_font(self, 12, 600))
            name = painter.fontMetrics().elidedText(
                group.name, Qt.TextElideMode.ElideRight, int(width - 18)
            )
            painter.drawText(
                QRectF(left + 16, name_y, width - 16, 18),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                name,
            )
            y = (band_top + band_bottom) / 2
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_color(group.color, 0.55))
            for order, v in enumerate(group.values):
                offset = ((order * 7919) % 13 - 6) * 1.2
                painter.drawEllipse(QPointF(px(v), y + offset), 4.0, 4.0)
            if group.values:
                ordered = sorted(group.values)
                middle = ordered[len(ordered) // 2]
                if len(ordered) % 2 == 0:
                    middle = (ordered[len(ordered) // 2 - 1] + middle) / 2
                pen = QPen(_color(t.text), 3)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.drawLine(QPointF(px(middle), y - 12), QPointF(px(middle), y + 12))


class DotField(QWidget):
    """The banner's field of dots, behind the hero cards: brightest at the right, fading out
    toward the text (assets/brand, banner B)."""

    def __init__(self, tokens: Tokens, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tokens = tokens
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        step = 22.0
        cols = int(self.width() // step) + 1
        rows = int(self.height() // step) + 1
        start = cols * 0.05
        for c in range(cols):
            fade = max(0.0, min(1.0, (c - start) / max(1.0, cols - start)))
            fade = fade * fade * (3 - 2 * fade)
            if fade <= 0.01:
                continue
            for r in range(rows):
                level = 0.35 if (r * 5 + c * 3) % 7 == 0 else (0.6 if (r + c) % 5 == 0 else 1.0)
                alpha = round(0.5 * fade * level, 2)
                if alpha <= 0.02:
                    continue
                painter.setBrush(_color(self.tokens.accent, alpha))
                painter.drawEllipse(QPointF(11 + c * step, 11 + r * step), 3.2, 3.2)


__all__ = [
    "WEEKDAYS",
    "CoverageGrid",
    "CoverageLegend",
    "DotField",
    "DotStrip",
    "Group",
    "LineChart",
    "Series",
    "WeekGrid",
]
