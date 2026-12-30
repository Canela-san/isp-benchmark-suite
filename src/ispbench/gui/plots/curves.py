"""Lines: the hours of a day, the days, how often each speed is reached, the seconds of a test."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Sequence
from datetime import datetime, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QKeyEvent, QLinearGradient, QMouseEvent, QPainterPath, QWheelEvent

from ispbench import textfmt
from ispbench.explore.board import View
from ispbench.explore.data import Curve, Curves
from ispbench.explore.findings import FEW
from ispbench.gui.plots.base import (
    LEFT,
    RIGHT,
    Look,
    Plot,
    Spot,
    log_ticks,
    nice_ticks,
    tick_text,
)  # fmt: skip
from ispbench.gui.theme import Tokens
from ispbench.i18n import tr

DAY_S = 86_400.0
GRAB = 14.0
"""How close the mouse must be to a dot, in pixels."""


def time_ticks(start: float, end: float, most: int) -> list[tuple[float, str]]:
    """Hours for a day or two, then days, weeks and months, at local time."""
    span = end - start
    first, last = (datetime.fromtimestamp(v).astimezone() for v in (start, end))
    for hours in (1, 3, 6, 12):
        if span / (hours * 3600) <= most:
            at = first.replace(minute=0, second=0, microsecond=0)
            at = at.replace(hour=at.hour // hours * hours)
            found = []
            while at <= last:
                if at >= first:
                    text = textfmt.day(at) if at.hour == 0 else f"{at.hour}h"
                    found.append((at.timestamp(), text))
                at = (at + timedelta(hours=hours)).astimezone()
            return found
    midnight = first.replace(hour=0, minute=0, second=0, microsecond=0)
    for days in (1, 2, 4, 7, 14):
        if span / (days * DAY_S) <= most:
            at = midnight + timedelta(days=1)
            while days >= 7 and at.weekday():
                at += timedelta(days=1)
            found = []
            while at <= last:
                found.append((at.timestamp(), textfmt.day(at)))
                at = (at + timedelta(days=days)).replace(tzinfo=None).astimezone()
            return found
    found = []
    step = max(1, math.ceil(span / (30.4 * DAY_S) / most))
    month = first.year * 12 + first.month
    while True:
        at = datetime(month // 12, month % 12 + 1, 1).astimezone()
        if at > last:
            return found
        found.append((at.timestamp(), f"{at.month:02d}/{at.year % 100:02d}"))
        month += step


class CurvesPlot(Plot):
    zoomed = Signal(object)
    """``(from, to)``, or ``None`` when it shows everything again."""

    def __init__(self, tokens: Tokens, data: Curves, view: View, colors: Sequence[str],
                 scale: tuple[float, float] | None = None) -> None:  # fmt: skip
        self.stretch: tuple[float, float] | None = None
        self._drag: tuple[float, float] | None = None
        self._box = QRectF()
        self._x = (0.0, 1.0)
        self._y = (0.0, 1.0)
        self._log = False
        self._dots: list[tuple[float, float, int, Curve]] = []
        super().__init__(tokens, data, view, colors, scale)
        self.AXIS = data.axis if data.axis in ("hour", "time") else ""

    @property
    def curves(self) -> Curves:
        assert isinstance(self.data, Curves)  # noqa: S101 - for the type checker
        return self.data

    def height_at(self, width: int) -> int:
        if self.compact:
            return 190
        named = [c for c in self.curves.curves if not c.faint]
        # As wide as the name and the number take, whatever their weights.
        texts = [f"{c.name}   {self._worth(c)}" for c in named]
        alone = any(c.typical is not None for c in named)
        return (250 if width > 700 else 220) + max(24, self.legend_high(texts, width, alone=alone))

    def _worth(self, curve: Curve) -> str:
        return "" if curve.typical is None else textfmt.unit(curve.typical, self.curves.unit)

    # --- scales ---------------------------------------------------------------------------------

    def _whole(self) -> tuple[float, float]:
        curves = self.curves
        if curves.axis == "hour":
            return -0.4, 23.4
        xs = [x for c in curves.curves for x, _ in c.line]
        xs += [x for c in curves.curves for x, _, _ in c.dots]
        low, high = min(xs), max(xs)
        if curves.axis == "value":
            for value, _ in curves.lines:
                high = max(high, value)
            low = 0.0 if low > 0 and low < 0.6 * high else low
        if curves.axis == "second":
            low = 0.0
        if high <= low:
            pad = 3600.0 if curves.axis == "time" else max(1.0, abs(low) * 0.1)
            return low - pad, high + pad
        margin = 0.012 * (high - low)
        return (low - margin if curves.axis == "time" else low), high + margin

    def _range(self) -> tuple[float, float]:
        """Of the values. From zero when that says the truth about the size; cut, and marked as
        such, when everything is far from it."""
        view, curves = self.view, self.curves
        if curves.axis == "value":
            return 0.0, 100.0
        if self.scale is not None:
            low, high = self.scale
        else:
            start, end = self.stretch or self._whole()
            values = []
            for c in curves.curves:
                values += [y for x, y in c.line if start <= x <= end]
                values += [y for x, y, _ in c.dots if start <= x <= end]
                if view.shows("band") and len(curves.curves) <= 3:
                    values += [v for x, a, b in c.band if start <= x <= end for v in (a, b)]
            if not values:
                return 0.0, 1.0
            low, high = min(values), max(values)
        for value, _ in curves.lines:
            low, high = min(low, value), max(high, value)
        if view.axis == "log" and low > 0:
            return low / 1.1, high * 1.1
        room = (high - low) or max(1.0, abs(high) * 0.2)
        fit = view.axis == "fit" or (
            view.axis == "auto" and (low < 0 or (low > 0.6 * high and curves.unit != "Mbps"))
        )
        found = (
            (low - 0.12 * room, high + 0.12 * room) if fit else (min(0.0, low), high * 1.08 or 1)
        )
        if low >= 0:
            found = max(0.0, found[0]), found[1]
        if view.low is not None:
            found = view.low, found[1]
        if view.high is not None:
            found = found[0], view.high
        return found if found[1] > found[0] else (found[0], found[0] + 1)

    def px(self, x: float) -> float:
        a, b = self._x
        return self._box.left() + (x - a) / (b - a) * self._box.width()

    def at(self, px: float) -> float:
        a, b = self._x
        return a + (px - self._box.left()) / max(1.0, self._box.width()) * (b - a)

    def py(self, y: float) -> float:
        a, b = self._y
        share = (y - a) / (b - a)
        if self._log:
            share = math.log(max(y, 1e-9) / a) / math.log(b / a)
        return self._box.bottom() - share * self._box.height()

    # --- drawing --------------------------------------------------------------------------------

    def draw(self, look: Look, width: float, height: float) -> None:
        curves, t = self.curves, look.t
        named = [c for c in curves.curves if not c.faint]
        top = 4.0
        worth = [self._worth(c) for c in named]
        if (len(named) > 1 or any(worth)) and not self.compact:
            top = look.legend([(c.name, c.side) for c in named], 0.0, width, worth=worth)
        self._log = self.view.axis == "log" and curves.axis != "value"
        self._y = low, high = self._range()
        self._log = self._log and low > 0
        self._x = self.stretch or self._whole()
        ticks = (
            log_ticks(low, high) if self._log else nice_ticks(low, high, 4 if height < 220 else 5)
        )
        step = ticks[1] - ticks[0] if len(ticks) > 1 and not self._log else 0.0
        unit = "%" if curves.axis == "value" else curves.unit
        texts = [tick_text(v, step or (1 if v >= 1 else v)) for v in ticks]
        side = max((look.width_of(text) for text in texts), default=20.0) + 12
        self._box = box = QRectF(side, top + 18, width - side - 12, height - top - 18 - 24)
        if unit:
            text = f"{unit}, {curves.caption}" if curves.caption else unit
            look.text(QRectF(0, top - 2, 200, 16), text)
        for value, text in zip(ticks, texts, strict=True):
            y = self.py(value)
            look.pen(t.chart_grid if value or low < 0 else t.border, 1.0)
            look.painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            look.text(QRectF(0, y - 8, side - 8, 16), text, RIGHT)
        if low > 0 and not self._log and curves.axis != "value":
            self._cut(look)
        self._bottom(look)
        self._dots = []
        look.painter.save()
        look.painter.setClipRect(box.adjusted(-5, -8, 5, 5))
        band = self.view.shows("band") and len(named) <= 3
        for curve in curves.curves:
            if band and curve.band:
                self._band(look, curve)
        # From zero up: under a cut axis, the area would lie about how much there is.
        if len(curves.curves) == 1 and curves.axis in ("hour", "time") and low == 0:
            self._area(look, named[0])
        for value, _ in curves.lines:
            self._reference(look, value)
        for curve in curves.curves:
            self._scatter(look, curve)
        for curve in curves.curves:
            if curve.faint or self.view.shows("line"):
                self._line(look, curve)
        look.painter.restore()
        self._reference_names(look)
        self._events(look)

    def _cut(self, look: Look) -> None:
        """A tooth at the foot of the axis: it does not start at zero, and a picture that travels
        alone has to say so."""
        box, t = self._box, look.t
        x, y = box.left(), box.bottom()
        look.pen(t.text_muted, 1.4)
        look.painter.drawPolyline(
            [
                QPointF(x - 4, y + 1),
                QPointF(x + 1, y - 2),
                QPointF(x - 4, y - 5),
                QPointF(x + 1, y - 8),
            ]
        )
        unit = self.curves.unit + (f", {self.curves.caption}" if self.curves.caption else "")
        look.text(QRectF(look.width_of(unit) + 12, box.top() - 20, 200, 16),
                  tr("não começa em zero"), size=10)  # fmt: skip

    def _bottom(self, look: Look) -> None:
        box, axis = self._box, self.curves.axis
        start, end = self._x
        count = max(2, int(box.width() // 74))
        if axis == "hour":
            step = 3 if box.width() > 300 else 6
            ticks = [(float(h), f"{h}h") for h in range(0, 24, step)]
        elif axis == "time":
            ticks = time_ticks(start, end, count)
        elif axis == "second":
            ticks = [(v, textfmt.elapsed(v, 1)) for v in nice_ticks(start, end, min(count, 6))]
        else:
            found = nice_ticks(start, end, min(count, 7))
            gap = found[1] - found[0] if len(found) > 1 else 1
            ticks = [(v, tick_text(v, gap)) for v in found]
        for x, text in ticks:
            px = self.px(x)
            wide = look.width_of(text) + 4
            left = min(max(px - wide / 2, box.left() - 8), box.right() + 10 - wide)
            look.text(QRectF(left, box.bottom() + 6, wide, 16), text, LEFT)
        if axis == "value" and self.curves.unit:
            look.text(QRectF(box.right() - 100, box.top() - 20, 100 + 10, 16),
                      f"{self.curves.metric} ({self.curves.unit})", RIGHT)  # fmt: skip

    def _area(self, look: Look, curve: Curve) -> None:
        """A single line stands on a soft floor of its own color."""
        gap, box = self.curves.gap or math.inf, self._box
        shade = QLinearGradient(0, box.top(), 0, box.bottom())
        shade.setColorAt(0, look.ink(look.color(curve.side), 0.20))
        shade.setColorAt(1, look.ink(look.color(curve.side), 0.0))
        stretch: list[QPointF] = []
        last = -math.inf
        for x, y in [*curve.line, (math.inf, 0.0)]:
            if x - last > gap or x == math.inf:
                if len(stretch) > 1:
                    path = QPainterPath(QPointF(stretch[0].x(), box.bottom()))
                    for point in stretch:
                        path.lineTo(point)
                    path.lineTo(stretch[-1].x(), box.bottom())
                    path.closeSubpath()
                    look.painter.setPen(Qt.PenStyle.NoPen)
                    look.painter.setBrush(shade)
                    look.painter.drawPath(path)
                stretch = []
            if x < math.inf:
                stretch.append(QPointF(self.px(x), self.py(y)))
                last = x

    def _band(self, look: Look, curve: Curve) -> None:
        gap = self.curves.gap or math.inf
        stretch: list[tuple[float, float, float]] = []
        for point in [*curve.band, None]:
            if point is not None and (not stretch or point[0] - stretch[-1][0] <= gap):
                stretch.append(point)
                continue
            if len(stretch) > 1:
                path = QPainterPath(QPointF(self.px(stretch[0][0]), self.py(stretch[0][2])))
                for x, _, high in stretch[1:]:
                    path.lineTo(self.px(x), self.py(high))
                for x, low, _ in reversed(stretch):
                    path.lineTo(self.px(x), self.py(low))
                path.closeSubpath()
                look.fill(look.color(curve.side), 0.13)
                look.painter.drawPath(path)
            stretch = [point] if point is not None else []

    def _line(self, look: Look, curve: Curve) -> None:
        """Faded where few runs hold it up, and broken where there were none."""
        gap = self.curves.gap or math.inf
        color = look.color(curve.side)
        few = [n < FEW for n in curve.counts] if curve.counts and self.view.step != "run" else []
        solid, faded = QPainterPath(), QPainterPath()
        for i, (x, y) in enumerate(curve.line):
            here = QPointF(self.px(x), self.py(y))
            joined = i > 0 and x - curve.line[i - 1][0] <= gap
            if joined:
                path = faded if few and (few[i] or few[i - 1]) else solid
                path.moveTo(QPointF(self.px(curve.line[i - 1][0]), self.py(curve.line[i - 1][1])))
                path.lineTo(here)
            alone = not joined and (i + 1 == len(curve.line) or curve.line[i + 1][0] - x > gap)
            if alone:
                look.fill(color, 0.45 if few and few[i] else 1.0)
                look.painter.drawEllipse(here, 3.4, 3.4)
        look.pen(color, 1.1 if curve.faint else 2.2, 0.28 if curve.faint else 1.0)
        if not solid.isEmpty():
            look.painter.drawPath(solid)
        look.pen(color, 2.0, 0.38)
        if not faded.isEmpty():
            look.painter.drawPath(faded)

    def _scatter(self, look: Look, curve: Curve) -> None:
        start, end = self._x
        dots = [d for d in curve.dots if start <= d[0] <= end]
        if not dots:
            return
        if len(dots) > 3 * self._box.width():
            # More than fit: the lowest and the highest of each column, so no peak is lost.
            columns: dict[int, list[tuple[float, float, int]]] = {}
            for dot in dots:
                columns.setdefault(int(self.px(dot[0])), []).append(dot)
            ends = [sorted(found, key=lambda p: p[1]) for found in columns.values()]
            dots = [d for found in ends for d in {found[0], found[-1]}]
        many = len(dots) > 250
        look.fill(look.color(curve.side), 0.28 if many else 0.42)
        radius = 1.7 if many else 2.8
        for x, y, row in dots:
            px, py = self.px(x), self.py(y)
            look.painter.drawEllipse(QPointF(px, py), radius, radius)
            self._dots.append((px, py, row, curve))

    def _reference(self, look: Look, value: float) -> None:
        box = self._box
        if self.curves.axis == "value":
            x = self.px(value)
            look.dashed(QPointF(x, box.top()), QPointF(x, box.bottom()), look.t.text_muted)
        else:
            y = self.py(value)
            look.dashed(QPointF(box.left(), y), QPointF(box.right(), y), look.t.text_muted)

    def _reference_names(self, look: Look) -> None:
        """Beside each line, where the curves are not: over the horizontal ones, and to the right
        of the vertical ones, whose curve is already going down."""
        box = self._box
        taken: list[QRectF] = []
        for value, name in self.curves.lines:
            number = textfmt.unit(value, self.curves.unit)
            text = name if name == number else f"{name}: {number}"
            wide = min(look.width_of(text, 11, 600) + 6, box.width() * 0.7)
            if self.curves.axis == "value":
                x = self.px(value)
                fits = x + 5 + wide <= box.right() + 8
                rect = QRectF(x + 5, box.top() + 2, wide, 15)
                if not fits:
                    rect.moveTo(x - wide - 4, box.bottom() - 17)
            else:
                y = self.py(value)
                if not box.top() - 4 <= y <= box.bottom() + 4:
                    continue
                top = y - 17 if y - 17 > box.top() - 8 else y + 2
                rect = QRectF(box.right() - wide, top, wide, 15)
            while any(rect.intersects(other) for other in taken):
                rect.translate(0, 16)
            taken.append(QRectF(rect))
            look.painter.fillRect(rect, look.ink(look.t.surface, 0.72))
            look.text(rect, text, RIGHT if self.curves.axis != "value" else LEFT, weight=600)

    def _events(self, look: Look) -> None:
        """What the person noted, as a line across with the name beside it."""
        box, t = self._box, look.t
        start, end = self._x
        seen = [(self.px(x), name) for x, name in self.curves.marks if start <= x <= end]
        for i, (x, name) in enumerate(seen):
            look.dashed(QPointF(x, box.top()), QPointF(x, box.bottom()), t.text_muted, 1.2)
            look.fill(t.accent)
            look.painter.drawEllipse(QPointF(x, box.top()), 4, 4)
            room = (seen[i + 1][0] if i + 1 < len(seen) else box.right()) - x - 12
            if room < 50:
                room, x = x - box.left() - 12, x - min(look.width_of(name) + 14, x - box.left())
            if room > 40:
                wide = min(look.width_of(name) + 4, room)
                rect = QRectF(x + 8, box.top() - 8, wide, 15)
                look.painter.fillRect(rect, look.ink(t.surface, 0.85))
                look.text(rect, name, color=t.text)

    # --- the mouse ------------------------------------------------------------------------------

    def spot_at(self, x: float, y: float) -> Spot | None:
        box, curves = self._box, self.curves
        if not box.adjusted(-6, -10, 6, 20).contains(x, y):
            return None
        for place, name in curves.marks:
            if abs(self.px(place) - x) < 7 and y < box.top() + 12:
                return Spot([(name, textfmt.when(datetime.fromtimestamp(place).astimezone(),
                                                 year=True), None)], at=place)  # fmt: skip
        close = [
            (math.hypot(px - x, py - y), row, curve, py)
            for px, py, row, curve in self._dots
            if abs(px - x) < GRAB
        ]
        near = min(close, key=lambda d: d[0]) if close else None
        if near is not None and near[0] < (6 if len(self._dots) > 400 else GRAB):
            _, row, curve, _ = near
            found = next(d for d in curve.dots if d[2] == row)
            when = curves._x(found[0]) if curves.axis == "time" else f"{found[0]:.0f}h"
            return Spot([(textfmt.unit(found[1], curves.unit), curve.name, curve.side)], when,
                        row=row, at=found[0])  # fmt: skip
        return self._across(self.at(x))

    def _across(self, wanted: float) -> Spot | None:
        """Every side at the closest place: nobody has to hit a line two pixels thick."""
        curves = self.curves
        named = [c for c in curves.curves if not c.faint and c.line]
        places = sorted({p for c in named for p, _ in c.line})
        if not places:
            return None
        i = bisect_left(places, wanted)
        at = min(places[max(0, i - 1) : i + 1], key=lambda p: abs(p - wanted))
        lines: list[tuple[str, str, int | None]] = []
        for curve in named:
            j = bisect_left(curve.line, (at, -math.inf))
            around = curve.line[max(0, j - 1) : j + 1]
            if curves.axis == "value":
                share = next((s for v, s in curve.line if v >= at), 0.0)
                lines.append((textfmt.pct(share, 0), curve.name, curve.side))
                continue
            exact = next(((k, p) for k, p in enumerate(around) if p[0] == at), None)
            if exact is None:
                continue
            value = textfmt.unit(exact[1][1], curves.unit)
            name = curve.name
            place = max(0, j - 1) + exact[0]
            if curve.counts and self.view.shows("counts") and self.view.step != "run":
                name += f" ({textfmt.runs(curve.counts[place])})"
            lines.append((value, name, curve.side))
        title = curves._x(at)
        if curves.axis == "time" and self.view.step == "day":
            title = datetime.fromtimestamp(at).astimezone().strftime("%d/%m/%Y")
        elif curves.axis == "hour":
            title = tr("{a}h às {b}h").format(a=int(at), b=int(at) + 1)
        elif curves.axis == "value":
            title = tr("Pelo menos {value}").format(value=textfmt.unit(at, curves.unit))
        return Spot(lines, title, at=at)

    def overlay(self, look: Look) -> None:
        box = self._box
        place = self.spot.at if self.spot is not None else self.other_place
        if place is not None and self._x[0] <= place <= self._x[1]:
            x = self.px(place)
            look.pen(look.t.text_muted, 1.0, 0.7)
            look.painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
            for curve in self.curves.curves:
                if curve.faint or self.curves.axis == "value":
                    continue
                j = bisect_left(curve.line, (place, -math.inf))
                if j < len(curve.line) and curve.line[j][0] == place:
                    look.fill(look.t.surface)
                    look.painter.drawEllipse(QPointF(x, self.py(curve.line[j][1])), 6.2, 6.2)
                    look.fill(look.color(curve.side))
                    look.painter.drawEllipse(QPointF(x, self.py(curve.line[j][1])), 4.2, 4.2)
        if self._drag is not None:
            a, b = sorted(self._drag)
            look.fill(look.t.accent, 0.22)
            look.painter.drawRect(QRectF(a, box.top(), b - a, box.height()))

    # --- choosing a stretch, and coming closer --------------------------------------------------

    @property
    def _stretches(self) -> bool:
        return self.curves.axis in ("time", "hour")

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        x = event.position().x()
        if event.button() is Qt.MouseButton.LeftButton and self._stretches:
            self._drag = (x, x)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            box = self._box
            x = min(max(event.position().x(), box.left()), box.right())
            self._drag = (self._drag[0], x)
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        drag, self._drag = self._drag, None
        if drag is not None and abs(drag[1] - drag[0]) > 8:
            a, b = (self.at(v) for v in sorted(drag))
            self.picked.emit((self.curves.axis, repr(a), repr(b)))
            self.update()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        del event
        self.come_to(None)

    def come_to(self, window: tuple[float, float] | None) -> None:
        """Show only a stretch of time; ``None`` for everything."""
        whole = self._whole()
        if window is not None:
            least = min(whole[1] - whole[0], 1800.0)
            wide = min(max(window[1] - window[0], least), whole[1] - whole[0])
            middle = sum(window) / 2
            start = min(max(middle - wide / 2, whole[0]), whole[1] - wide)
            window = (start, start + wide)
            if wide >= 0.999 * (whole[1] - whole[0]):
                window = None
        if window != self.stretch:
            self.stretch = window
            self.spot = None
            self._still = None
            self.update()
            self.zoomed.emit(window)

    def zoom(self, factor: float, around: float | None = None) -> None:
        a, b = self._x
        center = (a + b) / 2 if around is None else around
        self.come_to((center - (center - a) * factor, center + (b - center) * factor))

    def pan(self, share: float) -> None:
        a, b = self._x
        if self.stretch is not None:
            self.come_to((a + share * (b - a), b + share * (b - a)))

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt
        """With Ctrl it comes closer; alone it scrolls the page, like everywhere else."""
        turn = event.angleDelta()
        if self.curves.axis != "time":
            event.ignore()
        elif event.modifiers() & Qt.KeyboardModifier.ControlModifier and turn.y():
            self.zoom(0.8 if turn.y() > 0 else 1.25, self.at(event.position().x()))
            event.accept()
        elif self.stretch is not None and turn.x():
            self.pan(-0.1 if turn.x() > 0 else 0.1)
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        key = event.key()
        if self.curves.axis == "time" and key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom(0.7)
        elif self.curves.axis == "time" and key == Qt.Key.Key_Minus:
            self.zoom(1.4)
        elif key in (Qt.Key.Key_0, Qt.Key.Key_Home, Qt.Key.Key_Escape) and self.stretch:
            self.come_to(None)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self._step(1 if key == Qt.Key.Key_Right else -1)
        else:
            super().keyPressEvent(event)

    def _step(self, way: int) -> None:
        """The arrows go from point to point, saying each one."""
        places = sorted({p for c in self.curves.curves if not c.faint for p, _ in c.line})
        if not places:
            return
        now = self.spot.at if self.spot is not None else None
        i = 0 if now is None else bisect_left(places, now) + way
        i = min(max(i, 0), len(places) - 1)
        if self.stretch is not None and not self._x[0] <= places[i] <= self._x[1]:
            wide = self._x[1] - self._x[0]
            self.come_to((places[i] - wide / 2, places[i] + wide / 2))
        spot = self._across(places[i])
        self._point(spot)
        if spot is not None:
            self.setAccessibleDescription(
                f"{spot.title}: " + "; ".join(f"{name} {value}" for value, name, _ in spot.lines)
            )


__all__ = ["CurvesPlot", "time_ticks"]
