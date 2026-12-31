"""The drawings of the screen "Operadoras". Each one says in words, to who listens to the screen,
what it shows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ispbench import textfmt
from ispbench.analysis.scoreboard import MarkResult
from ispbench.gui.theme import Tokens, level_color
from ispbench.i18n import tr

LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
CENTER = Qt.AlignmentFlag.AlignCenter


def _font(widget: QWidget, size: int, weight: int = 400) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    font.setFeature(QFont.Tag("tnum"), 1)
    return font


def mark_text(result: MarkResult) -> str:
    return textfmt.number(result.score, 1) if result.score is not None else textfmt.DASH


@dataclass(frozen=True, slots=True)
class Lane:
    name: str
    color: str
    result: MarkResult


class Ruler(QWidget):
    """One question, from 0 to 10, with a lane for each ISP: the dot is the mark, and the band
    behind it is where the true one may be."""

    LANE = 26

    def __init__(self, tokens: Tokens, lanes: Sequence[Lane]) -> None:
        super().__init__()
        self.tokens = tokens
        self.lanes = list(lanes)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(240)
        self.setFixedHeight(self.LANE * max(1, len(self.lanes)))
        words = []
        for lane in self.lanes:
            if lane.result.score is None:
                words.append(f"{lane.name}: {lane.result.why}")
            else:
                words.append(tr("{name}: nota {mark}, entre {low} e {high}").format(
                    name=lane.name, mark=mark_text(lane.result),
                    low=textfmt.number(lane.result.low, 1),
                    high=textfmt.number(lane.result.high, 1),
                ))  # fmt: skip
        self.setAccessibleName(". ".join(words))
        self.setToolTip("\n".join(words))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(420, self.height())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t, painter = self.tokens, QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        small, bold = _font(self, 12, 500), _font(self, 15, 700)
        words = QFontMetricsF(small)
        names = min(max((words.horizontalAdvance(x.name) for x in self.lanes), default=0) + 24,
                    0.38 * self.width())  # fmt: skip
        left, right = names + 8, self.width() - 52.0
        for index, lane in enumerate(self.lanes):
            middle = (index + 0.5) * self.LANE
            color = QColor(lane.color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(5, middle), 4.5, 4.5)
            painter.setFont(small)
            painter.setPen(QColor(t.text))
            name = words.elidedText(lane.name, Qt.TextElideMode.ElideRight, names - 20)
            painter.drawText(QRectF(17, middle - 11, names - 17, 22), LEFT, name)
            result = lane.result
            if result.score is None:
                painter.setPen(QColor(t.text_muted))
                why = words.elidedText(result.why, Qt.TextElideMode.ElideRight, right - left + 44)
                painter.drawText(QRectF(left, middle - 11, right - left + 44, 22), LEFT, why)
                continue
            place = lambda v: left + v / 10 * (right - left)  # noqa: E731
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.surface_alt))
            painter.drawRoundedRect(QRectF(left, middle - 3, right - left, 6), 3, 3)
            band = QColor(color)
            band.setAlphaF(0.30)
            painter.setBrush(band)
            start, end = place(result.low), place(result.high)
            painter.drawRoundedRect(QRectF(start, middle - 7, max(14.0, end - start), 14)
                                    if end - start >= 14 else
                                    QRectF(place(result.score) - 7, middle - 7, 14, 14),
                                    7, 7)  # fmt: skip
            painter.setBrush(color)
            painter.setPen(QPen(QColor(t.surface), 2))
            painter.drawEllipse(QPointF(place(result.score), middle), 6.5, 6.5)
            painter.setFont(bold)
            painter.setPen(QColor(t.text))
            painter.drawText(QRectF(right + 8, middle - 12, 44, 24), RIGHT, mark_text(result))
        painter.end()


class Butterfly(QWidget):
    """The marks of two ISPs, each growing to its side. The better one, when it is for sure, keeps
    its color; the other goes gray."""

    ROW = 40

    def __init__(
        self, tokens: Tokens, colors: tuple[str, str], names: tuple[str, str],
        rows: Sequence[tuple[MarkResult, MarkResult, int | None]],
    ) -> None:  # fmt: skip
        super().__init__()
        self.tokens, self.colors, self.names, self.rows = tokens, colors, names, list(rows)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(420)
        self.setFixedHeight(self.ROW * len(self.rows) + 26)
        words = []
        for a, b, win in self.rows:
            text = f"{a.mark.title}: {names[0]} {mark_text(a)}, {names[1]} {mark_text(b)}"
            words.append(f"{text}, {verdict(win, names)}")
        self.setAccessibleName(". ".join(words))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t, painter = self.tokens, QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        title, bold = _font(self, 13, 600), _font(self, 15, 700)
        small = _font(self, 12, 600)
        wide = max(QFontMetricsF(title).horizontalAdvance(a.mark.title) for a, _, _ in self.rows)
        half = max(wide, 96.0) / 2 + 16
        center, number = self.width() / 2, 44.0
        reach = center - half - number
        painter.setFont(small)
        metrics = QFontMetricsF(small)
        for side, sign in ((0, -1), (1, 1)):
            painter.setPen(QColor(t.text))
            name = metrics.elidedText(self.names[side], Qt.TextElideMode.ElideRight, reach - 18)
            size = metrics.horizontalAdvance(name)
            start = center + sign * half
            dot = start - 5 if sign < 0 else start + 5
            box = QRectF(start - 14 - size, 0, size, 18) if sign < 0 else QRectF(
                start + 14, 0, size + 2, 18)  # fmt: skip
            painter.drawText(box, LEFT, name)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors[side]))
            painter.drawEllipse(QPointF(dot, 9), 4.5, 4.5)
        for index, (a, b, win) in enumerate(self.rows):
            middle = 26 + (index + 0.5) * self.ROW
            painter.setFont(title)
            painter.setPen(QColor(t.text))
            painter.drawText(QRectF(center - half, middle - 12, 2 * half, 24), CENTER,
                             a.mark.title)  # fmt: skip
            for result, side, sign in ((a, 0, -1), (b, 1, 1)):
                start = center + sign * half
                if result.score is None:
                    painter.setFont(small)
                    painter.setPen(QColor(t.text_muted))
                    box = QRectF(start - 60 if sign < 0 else start, middle - 10, 60, 20)
                    painter.drawText(box, RIGHT if sign < 0 else LEFT, textfmt.DASH)
                    continue
                size = max(6.0, reach * result.score / 10)
                better = win == sign
                color = QColor(self.colors[side])
                if win in (-1, 1) and not better:
                    color = QColor(t.chart_second)
                    color.setAlphaF(0.55)
                elif win == 0:
                    color.setAlphaF(0.75)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(t.surface_alt))
                track = QRectF(start - reach if sign < 0 else start, middle - 8, reach, 16)
                painter.drawRoundedRect(track, 4, 4)
                painter.setBrush(color)
                painter.drawRoundedRect(
                    QRectF(start - size if sign < 0 else start, middle - 8, size, 16), 4, 4
                )
                painter.setPen(QPen(QColor(t.text), 1.4))
                near, far = result.low, result.high
                for v0, v1 in ((near, far),):
                    x0, x1 = (start + sign * reach * v / 10 for v in (v0, v1))
                    if abs(x1 - x0) > 4:
                        painter.drawLine(QPointF(x0, middle), QPointF(x1, middle))
                        for x in (x0, x1):
                            painter.drawLine(QPointF(x, middle - 4), QPointF(x, middle + 4))
                painter.setFont(bold if better or win == 0 else _font(self, 15, 500))
                painter.setPen(QColor(t.text))
                box = QRectF(0, middle - 12, number - 8, 24) if sign < 0 else QRectF(
                    self.width() - number + 8, middle - 12, number - 8, 24)  # fmt: skip
                painter.drawText(box, LEFT if sign < 0 else RIGHT, mark_text(result))
        painter.end()


def verdict(win: int | None, names: tuple[str, str]) -> str:
    if win is None:
        return tr("falta medir")
    if win == 0:
        return tr("empate")
    return tr("{name} é melhor").format(name=names[0 if win < 0 else 1])


class RoomBar(QWidget):
    """What the home asks for, inside what arrives. When it does not fit, what is missing sticks
    out in the color of a problem."""

    def __init__(self, tokens: Tokens, title: str, need: float, there: float | None) -> None:
        super().__init__()
        self.tokens, self.title, self.need, self.there = tokens, title, need, there
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(240)
        self.setFixedHeight(58)
        self.words = tr("A casa pede {need}, e chegam {there}").format(
            need=textfmt.mbps(need), there=textfmt.mbps(there))  # fmt: skip
        self.setAccessibleName(f"{title}: {self.words}")

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t, painter = self.tokens, QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_font(self, 13, 600))
        painter.setPen(QColor(t.text))
        painter.drawText(QRectF(0, 0, self.width(), 20), LEFT, self.title)
        painter.setFont(_font(self, 12, 500))
        painter.setPen(QColor(t.text_muted))
        painter.drawText(QRectF(0, 0, self.width(), 20), RIGHT, self.words)
        there = self.there or 0.0
        whole = max(self.need, there, 1.0)
        width = float(self.width())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.surface_alt))
        painter.drawRoundedRect(QRectF(0, 28, width, 18), 5, 5)
        arrives = QColor(t.ok)
        arrives.setAlphaF(0.28)
        painter.setBrush(arrives)
        painter.drawRoundedRect(QRectF(0, 28, width * there / whole, 18), 5, 5)
        fits = self.there is not None and self.need <= there
        painter.setBrush(QColor(t.ok if fits else t.error))
        if self.need > 0:
            painter.drawRoundedRect(QRectF(0, 28, max(8.0, width * self.need / whole), 18), 5, 5)
        if not fits and there > 0:
            painter.setBrush(QColor(t.ok))
            painter.drawRoundedRect(QRectF(0, 28, max(8.0, width * there / whole), 18), 5, 5)
        painter.end()


__all__ = ["Butterfly", "Lane", "RoomBar", "Ruler", "level_color", "mark_text", "verdict"]
