"""Two drawings that fit beside a number: where it is among the usual ones, and how the last ones
went."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ispbench import textfmt
from ispbench.gui.theme import Tokens
from ispbench.i18n import tr
from ispbench.usual import Side, Usual

DOT = 4.5


def usual_text(found: Usual, unit: str) -> str:
    """``seu normal: 430 a 470 Mbps``; a single number when both ends read the same."""
    low, high = textfmt.unit(found.low, unit), textfmt.unit(found.high, unit)
    if low == high:
        return tr("seu normal: {value}").format(value=high)
    suffix = f" {unit}" if unit != textfmt.SCORE else ""
    return tr("seu normal: {low} a {high}").format(low=low.removesuffix(suffix), high=high)


class UsualStrip(QWidget):
    """A line with the usual values thicker in the middle, and a dot where this one is."""

    def __init__(self, tokens: Tokens, found: Usual, value: float, unit: str) -> None:
        super().__init__()
        self.tokens = tokens
        self.found = found
        self.value = value
        self.setFixedHeight(14)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        where = {
            Side.BELOW: tr("abaixo do normal daqui"),
            Side.INSIDE: tr("dentro do normal daqui"),
            Side.ABOVE: tr("acima do normal daqui"),
        }[found.side(value)]
        self.where = where
        text = tr("{where}. Metade das {n} medições de antes ficou de {low} a {high}.").format(
            where=where[:1].upper() + where[1:], n=found.runs, low=textfmt.unit(found.low, unit),
            high=textfmt.unit(found.high, unit))  # fmt: skip
        self.setAccessibleName(text)
        self.setToolTip(text)

    def place(self, value: float) -> float:
        """In pixels; the line goes a little beyond whatever is farthest."""
        first, last = min(self.found.least, self.value), max(self.found.most, self.value)
        if last - first < 1e-9:
            return self.width() / 2
        edge = DOT + 1.5
        return edge + (value - first) / (last - first) * (self.width() - 2 * edge)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t, painter, middle = self.tokens, QPainter(self), self.height() / 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.surface_alt))
        painter.drawRoundedRect(QRectF(0, middle - 2, self.width(), 4), 2, 2)
        start, end = self.place(self.found.low), self.place(self.found.high)
        if end - start < 10:
            start, end = (start + end) / 2 - 5, (start + end) / 2 + 5
        band = QColor(t.text_muted)
        band.setAlphaF(0.45)
        painter.setBrush(band)
        painter.drawRoundedRect(QRectF(start, middle - 3, end - start, 6), 3, 3)
        painter.setBrush(QColor(t.warning if self.found.worse(self.value) else t.text))
        painter.setPen(QPen(QColor(t.surface), 2))
        painter.drawEllipse(QPointF(self.place(self.value), middle), DOT, DOT)


class Spark(QWidget):
    """The last values, the newest at the right with a dot. No axis: it says the way things are
    going, and the numbers are beside it."""

    def __init__(self, color: str, back: str, values: Sequence[float], name: str) -> None:
        super().__init__()
        self.color = color
        self.back = back
        self.values = list(values)
        self.setMinimumSize(90, 34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(name)
        self.setToolTip(name)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(200, self.minimumHeight())

    def points(self) -> list[QPointF]:
        """From zero up, so that a swing of 2% does not look like a fall."""
        if len(self.values) < 2:
            return []
        top, low = max(self.values), min(self.values)
        base = 0.0 if top <= 0 else min(low, top * 0.35)
        high, edge = max(1e-9, top - base), DOT + 1.5
        room, across = self.height() - 2 * edge, self.width() - 2 * edge
        step = across / (len(self.values) - 1)
        return [
            QPointF(edge + n * step, edge + room * (1 - (v - base) / high))
            for n, v in enumerate(self.values)
        ]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        points = self.points()
        if not points:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        line = QPainterPath(points[0])
        for point in points[1:]:
            line.lineTo(point)
        under = QPainterPath(line)
        under.lineTo(points[-1].x(), self.height())
        under.lineTo(points[0].x(), self.height())
        under.closeSubpath()
        fade = QLinearGradient(0, 0, 0, self.height())
        color = QColor(self.color)
        for at, alpha in ((0.0, 0.28), (1.0, 0.0)):
            color.setAlphaF(alpha)
            fade.setColorAt(at, color)
        painter.fillPath(under, fade)
        pen = QPen(QColor(self.color), 1.8)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(line)
        painter.setPen(QPen(QColor(self.back), 2))
        painter.setBrush(QColor(self.color))
        painter.drawEllipse(points[-1], DOT, DOT)


__all__ = ["Spark", "UsualStrip", "usual_text"]
