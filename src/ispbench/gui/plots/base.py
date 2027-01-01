"""What every chart of the analysis shares: a still layer kept as a picture, a light one on top that
follows the mouse, and the same drawing on paper, on an image or on the screen."""

from __future__ import annotations

import html
import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from PySide6.QtCore import (
    QEvent,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)  # fmt: skip
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QHelpEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
)  # fmt: skip
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ispbench import textfmt
from ispbench.explore.board import View
from ispbench.explore.data import Data
from ispbench.gui import screen_first
from ispbench.gui.motion import moves
from ispbench.gui.theme import Tokens
from ispbench.i18n import tr

FADE_MS = 160
KEY = 12.0
"""Of a color key in a legend."""
Align = Qt.AlignmentFlag
LEFT = Align.AlignLeft | Align.AlignVCenter
RIGHT = Align.AlignRight | Align.AlignVCenter
CENTER = Align.AlignCenter


def nice_ticks(low: float, high: float, most: int = 5) -> list[float]:
    """Round numbers from ``low`` to ``high``."""
    if high <= low:
        return [low]
    raw = (high - low) / max(1, most)
    size = 10.0 ** math.floor(math.log10(raw))
    step = next(s for s in (size, 2 * size, 2.5 * size, 5 * size, 10 * size) if raw <= s * 1.0001)
    first = math.ceil(low / step - 1e-9)
    last = math.floor(high / step + 1e-9)
    return [round(k * step, 10) for k in range(first, last + 1)]


def log_ticks(low: float, high: float) -> list[float]:
    """1, 2, 5, 10, 20... between two positive numbers."""
    found = []
    for power in range(math.floor(math.log10(low)), math.ceil(math.log10(high)) + 1):
        found += [m * 10.0**power for m in (1, 2, 5)]
    inside = [v for v in found if low * 0.999 <= v <= high * 1.001]
    if len(inside) > 7:
        inside = [v for v in inside if math.isclose(math.log10(v) % 1, 0, abs_tol=1e-6)]
    return inside


def tick_text(value: float, step: float) -> str:
    digits = 0 if step >= 1 or step == 0 else min(3, math.ceil(-math.log10(step)))
    if digits == 1 and abs(step * 10 % 1) > 1e-6:
        digits = 2  # steps of 0,25
    return textfmt.number(value, digits)


@dataclass(slots=True)
class Look:
    """Where a chart is being drawn: the painter, the theme and the letters."""

    painter: QPainter
    t: Tokens
    font: QFont
    colors: Sequence[str]
    """Of each side."""

    def color(self, side: int) -> str:
        return self.colors[side % len(self.colors)] if self.colors else self.t.chart_main

    def ink(self, color: str, alpha: float = 1.0) -> QColor:
        found = QColor(color)
        found.setAlphaF(max(0.0, min(1.0, alpha)))
        return found

    def pen(self, color: str, width: float = 1.0, alpha: float = 1.0,
            style: Qt.PenStyle = Qt.PenStyle.SolidLine) -> None:  # fmt: skip
        pen = QPen(self.ink(color, alpha), width, style, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)  # fmt: skip
        self.painter.setPen(pen)
        self.painter.setBrush(Qt.BrushStyle.NoBrush)

    def fill(self, color: str, alpha: float = 1.0) -> None:
        self.painter.setPen(Qt.PenStyle.NoPen)
        self.painter.setBrush(self.ink(color, alpha))

    def face(self, size: int = 11, weight: int = 500) -> QFont:
        font = QFont(self.font)
        font.setPixelSize(size)
        font.setWeight(QFont.Weight(weight))
        return font

    def width_of(self, text: str, size: int = 11, weight: int = 500) -> float:
        return QFontMetricsF(self.face(size, weight)).horizontalAdvance(text)

    def text(
        self, rect: QRectF, text: str, align: Align = LEFT, *, size: int = 11, weight: int = 500,
        color: str = "",
    ) -> None:  # fmt: skip
        """Cut with "…" where it does not fit."""
        font = self.face(size, weight)
        self.painter.setFont(font)
        self.painter.setPen(self.ink(color or self.t.text_muted))
        fits = QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, rect.width() + 1)
        self.painter.drawText(rect, align, fits)

    def name(self, rect: QRectF, text: str, *, size: int = 12, weight: int = 600,
             color: str = "") -> None:  # fmt: skip
        """In two lines when one is not enough: a name cut in half is no name."""
        spaces = [n for n, letter in enumerate(text) if letter == " "]
        if not spaces or self.width_of(text, size, weight) <= rect.width() + 1:
            self.text(rect, text, size=size, weight=weight, color=color)
            return
        # As even as they can be, so that the longer of the two is as short as possible.
        at = min(spaces, key=lambda n: max(self.width_of(text[:n], size, weight),
                                           self.width_of(text[n + 1 :], size, weight)))  # fmt: skip
        high, middle = size + 2.0, rect.center().y()
        for line, part in ((-1, text[:at]), (0, text[at + 1 :])):
            self.text(QRectF(rect.left(), middle + line * high, rect.width(), high), part,
                      size=size, weight=weight, color=color)  # fmt: skip

    def dashed(self, a: QPointF, b: QPointF, color: str, width: float = 1.5) -> None:
        pen = QPen(self.ink(color), width)
        pen.setDashPattern([4.0, 2.7])
        self.painter.setPen(pen)
        self.painter.drawLine(a, b)

    def bar(self, rect: QRectF, *, from_left: bool = True) -> None:
        """Round where it ends and square where it starts, in one piece."""
        radius = min(4.0, rect.width() / 2)
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        path.addRoundedRect(rect, radius, radius)
        start = rect.left() if from_left else rect.right() - radius
        path.addRect(QRectF(start, rect.top(), radius, rect.height()))
        self.painter.drawPath(path)

    def key(self, x: float, y: float, side: int, *, line: bool) -> None:
        if line:
            self.pen(self.color(side), 2.6)
            self.painter.drawLine(QPointF(x, y), QPointF(x + KEY, y))
        else:
            self.fill(self.color(side))
            self.painter.drawEllipse(QPointF(x + KEY / 2, y), 4.5, 4.5)

    def legend(self, names: Sequence[tuple[str, int]], top: float, width: float, *,
               line: bool = True, left: float = 0.0,
               worth: Sequence[str] = ()) -> float:  # fmt: skip
        """The sides, each with the number it is ``worth``, on as many lines as they need. Returns
        where the chart can begin."""
        x, y = left, top
        for place, (name, side) in enumerate(names):
            value = worth[place] if worth else ""
            number = self.width_of(value, 12, 700) + 7 if value else 0.0
            wide = min(self.width_of(name, 12, 500), width - left - KEY - 6 - number)
            if x > left and x + KEY + 6 + wide + number > width:
                x, y = left, y + 18
            self.key(x, y + 8, side, line=line)
            self.text(QRectF(x + KEY + 6, y, wide + 2, 16), name, size=12, color=self.t.text)
            if value:
                self.text(QRectF(x + KEY + 13 + wide, y, number, 16), value, size=12, weight=700,
                          color=self.t.text)  # fmt: skip
            x += KEY + 6 + wide + number + 18
        return y + 24 if names else top


@dataclass(slots=True)
class Spot:
    """What is under the mouse."""

    lines: list[tuple[str, str, int | None]]
    """``(value, name, side)``: the number first, and whose it is."""
    title: str = ""
    row: int | None = None
    """The run to open with a click."""
    at: float | None = None
    """Where it is on the axis, for the other charts to point at the same place."""
    where: QRectF = field(default_factory=QRectF)
    pick: tuple[str, ...] = ()
    """What a click selects: ``("cell", "4", "21")``, ``("group", "room", "Sala")``."""


class Plot(QWidget):
    """One chart. The still layer is drawn once and kept; moving the mouse only draws what
    ``overlay`` does."""

    row_opened = Signal(int)
    """A run was clicked: its row in the table."""
    pointed = Signal(str, object)
    """``(axis, place)`` under the mouse, or ``(axis, None)`` when it left."""
    picked = Signal(tuple)
    """Something to look at alone, or to take out: a stretch of time, some hours, a group."""

    AXIS = ""
    """Charts with the same axis point at the same place together."""

    def __init__(
        self, tokens: Tokens, data: Data, view: View, colors: Sequence[str],
        scale: tuple[float, float] | None = None,
    ) -> None:  # fmt: skip
        super().__init__()
        self.tokens = tokens
        self.data = data
        self.view = view
        self.colors = list(colors)
        self.scale = scale
        self.compact = False
        """One of several, side by side: no legend, which is above all of them."""
        self.spot: Spot | None = None
        self.other_place: float | None = None
        self._still: QPixmap | None = None
        self._before: QPixmap | None = None
        self._share = 1.0
        self._by_key = False
        self._fading = QVariantAnimation(self, duration=FADE_MS)
        self._fading.setStartValue(0.0)
        self._fading.setEndValue(1.0)
        self._fading.valueChanged.connect(self._faded)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    # --- what each chart writes -----------------------------------------------------------------

    def height_at(self, width: int) -> int:
        """How tall it is best, that wide."""
        del width
        return 240

    def draw(self, look: Look, width: float, height: float) -> None:
        """The still layer. Keeps where things are, for ``spot_at``."""

    def spot_at(self, x: float, y: float) -> Spot | None:
        del x, y
        return None

    def overlay(self, look: Look) -> None:
        """What follows the mouse."""

    def legend_high(self, names: Sequence[str], width: float, *, alone: bool = False) -> int:
        """What ``Look.legend`` takes with these names. A single one has no legend, unless what it
        is worth is there to say (``alone``)."""
        if len(names) < (1 if alone else 2) or self.compact:
            return 0
        font = QFont(self.font())
        font.setPixelSize(12)
        metrics = QFontMetricsF(font)
        x, lines = 0.0, 1
        for name in names:
            wide = min(metrics.horizontalAdvance(name), width - KEY - 6)
            if x and x + KEY + 6 + wide > width:
                x, lines = 0.0, lines + 1
            x += KEY + 6 + wide + 18
        return 18 * lines + 6

    # --- changing -------------------------------------------------------------------------------

    def show_data(self, data: Data, view: View, colors: Sequence[str],
                  scale: tuple[float, float] | None) -> None:  # fmt: skip
        """New numbers in the same place: the old ones give way to them in a blink."""
        self._before = self._still if moves() and self.isVisible() else None
        self.data, self.view, self.colors, self.scale = data, view, list(colors), scale
        self.spot = None
        self.refresh()
        if self._before is not None:
            self._share = 0.0
            self._fading.start()

    def refresh(self) -> None:
        self._still = None
        self._fit()
        self.update()

    def _faded(self, value: float) -> None:
        self._share = float(value)
        if self._share >= 1.0:
            self._before = None
        self.update()

    def _fit(self) -> None:
        wanted = self.height_at(self.width())
        if wanted != self.minimumHeight():
            self.setFixedHeight(wanted)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(420, self.height_at(max(self.width(), 300)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(220, self.height_at(max(self.width(), 300)))

    # --- drawing --------------------------------------------------------------------------------

    def look(self, painter: QPainter, tokens: Tokens | None = None) -> Look:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        return Look(painter, tokens or self.tokens, self.font(), self.colors)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        ratio = self.devicePixelRatioF()
        if self._still is None:
            screen_first.drawing()
            self._still = QPixmap(self.size() * ratio)
            self._still.setDevicePixelRatio(ratio)
            self._still.fill(Qt.GlobalColor.transparent)
            painter = QPainter(self._still)
            self.draw(self.look(painter), self.width(), self.height())
            painter.end()
        painter = QPainter(self)
        if self._before is not None:
            painter.setOpacity(1.0 - self._share)
            painter.drawPixmap(0, 0, self._before)
            painter.setOpacity(self._share)
        painter.drawPixmap(0, 0, self._still)
        painter.setOpacity(1.0)
        look = self.look(painter)
        self.overlay(look)
        if self.hasFocus() and self._by_key:
            look.pen(self.tokens.text, 2.0)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        painter.end()

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt
        """The ring is for who walks with the keyboard."""
        keys = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self._by_key = event.reason() in keys
        super().focusInEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        self._still = self._before = None
        self._fit()

    # --- the mouse ------------------------------------------------------------------------------

    def _point(self, spot: Spot | None) -> None:
        if spot != self.spot:
            self.spot = spot
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if spot is not None and (spot.row is not None or spot.pick)
                else Qt.CursorShape.ArrowCursor
            )
            self.update()
            if self.AXIS:
                self.pointed.emit(self.AXIS, spot.at if spot else None)

    def point_elsewhere(self, place: float | None) -> None:
        """Another chart is pointing at this place of the same axis."""
        if place != self.other_place:
            self.other_place = place
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if self._still is None:
            return  # not drawn yet, or about to be drawn again: nothing is where it was
        place = event.position()
        self._point(self.spot_at(place.x(), place.y()))
        if self.spot is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(event.globalPosition().toPoint(), self.tip(self.spot), self)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt
        super().leaveEvent(event)
        self._point(None)

    def event(self, event: QEvent) -> bool:
        if isinstance(event, QHelpEvent) and event.type() is QEvent.Type.ToolTip:
            return True  # ours follows the mouse
        return super().event(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if event.button() is not Qt.MouseButton.LeftButton or self.spot is None:
            return
        if self.spot.row is not None:
            self.row_opened.emit(self.spot.row)
        elif self.spot.pick:
            self.picked.emit(self.spot.pick)

    def tip(self, spot: Spot) -> str:
        """The number first, then whose it is. Names come from people: they are never markup."""
        rows = []
        for value, name, side in spot.lines:
            key = ""
            if side is not None:
                color = self.colors[side % len(self.colors)]
                key = f"<span style='color:{color}'>\N{BOX DRAWINGS HEAVY HORIZONTAL}</span>&nbsp;"
            rows.append(f"{key}<b>{html.escape(value)}</b>&nbsp; {html.escape(name)}")
        title = [html.escape(spot.title)] if spot.title else []
        click = [f"<i>{html.escape(tr('Clique para abrir'))}</i>"] if spot.row is not None else []
        return "<br>".join([*title, *rows, *click])


__all__ = [
    "CENTER",
    "LEFT",
    "RIGHT",
    "Look",
    "Plot",
    "Spot",
    "log_ticks",
    "moves",
    "nice_ticks",
    "tick_text",
]
