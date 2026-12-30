"""Squares in color: the hours of the week and the days of the months."""

from __future__ import annotations

from datetime import timedelta

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QLinearGradient

from ispbench import textfmt
from ispbench.explore.data import Heat
from ispbench.explore.fields import WEEKDAYS
from ispbench.explore.findings import FEW
from ispbench.gui import palette
from ispbench.gui.plots.base import LEFT, Look, Plot, Spot
from ispbench.i18n import tr

SIDE = 42.0
"""For the names of the days."""


def day_short(day: int) -> str:
    return tr(WEEKDAYS[day])[:3]


class HeatPlot(Plot):
    AXIS = "hour"

    @property
    def heat(self) -> Heat:
        assert isinstance(self.data, Heat)  # noqa: S101 - for the type checker
        return self.data

    @property
    def _columns(self) -> int:
        if self.heat.kind == "week":
            return 24
        return 1 + max((column for _, column in self.heat.cells), default=0)

    def _cell(self, width: float) -> float:
        return min((width - SIDE - 4) / self._columns, 26.0 if self.heat.kind == "week" else 20.0)

    def height_at(self, width: int) -> int:
        cell = max(self._cell(max(width, 280)), 9.0)
        return round(24 + 7 * cell + 38)

    def _color(self, look: Look, value: float) -> str:
        heat = self.heat
        if heat.diverging:
            below, above = (look.color(side) for side in heat.sides)
            return palette.between(look.t, below, above, value / (heat.high or 1.0))
        share = (value - heat.low) / ((heat.high - heat.low) or 1.0)
        return palette.bad(look.t, 1 - share if heat.higher_is_better else share)

    def draw(self, look: Look, width: float, height: float) -> None:
        heat, t = self.heat, look.t
        self._wide = width
        cell = self._cell(width)
        self._geometry = (SIDE, 22.0, cell)
        if heat.kind == "week":
            for hour in range(0, 24, 3 if cell > 11 else 6):
                look.text(QRectF(SIDE + hour * cell, 2, 40, 16), f"{hour}h")
        else:
            self._months(look, cell)
        for day in range(7):
            y = 22 + day * cell
            if heat.kind == "week" or day % 2 == 0 or cell > 13:
                look.text(QRectF(0, y + cell / 2 - 8, SIDE - 8, 16), day_short(day))
            for column in range(self._columns):
                rect = QRectF(SIDE + column * cell + 1, y + 1, cell - 2, cell - 2)
                found = heat.cells.get((day, column))
                if found is None:
                    look.fill(t.chart_grid, 0.55)
                    look.painter.drawEllipse(rect.center(), 1.6, 1.6)
                    continue
                value, count = found
                look.fill(self._color(look, value), 1.0 if count >= FEW or heat.kind == "calendar"
                          else 0.55)  # fmt: skip
                look.painter.drawRoundedRect(rect, min(4.0, cell / 4), min(4.0, cell / 4))
        self._key(look, 22 + 7 * cell + 12)

    def _months(self, look: Look, cell: float) -> None:
        if self.heat.start is None:
            return
        seen, free = None, 0.0
        for week in range(self._columns):
            day = self.heat.start + timedelta(days=7 * week + 6)
            x = SIDE + week * cell
            if (day.year, day.month) != seen and x >= free:
                seen = (day.year, day.month)
                text = f"{day.month:02d}/{day.year % 100:02d}"
                look.text(QRectF(x, 2, 60, 16), text)
                free = x + look.width_of(text) + 8

    def _key(self, look: Look, y: float) -> None:
        """From one end to the other, in words: the color alone says nothing."""
        heat, wide = self.heat, 110.0
        if heat.diverging:
            ends = [tr("{name} melhor").format(name=name) for name in heat.names]
            stops = [(i / 8, palette.between(look.t, look.color(heat.sides[0]),
                                             look.color(heat.sides[1]), i / 4 - 1))
                     for i in range(9)]  # fmt: skip
        else:
            good, worst = (heat.high, heat.low) if heat.higher_is_better else (heat.low, heat.high)
            ends = [
                tr("melhor: {value}").format(value=textfmt.unit(good, heat.unit)),
                tr("pior: {value}").format(value=textfmt.unit(worst, heat.unit)),
            ]
            stops = [(i / 8, palette.bad(look.t, i / 8)) for i in range(9)]
        room = max(40.0, (self._wide - SIDE - wide) / 2 - 12)
        first = min(look.width_of(ends[0]) + 4, room)
        look.text(QRectF(SIDE, y, first, 14), ends[0], LEFT)
        x = SIDE + first + 6
        ramp = QLinearGradient(QPointF(x, 0), QPointF(x + wide, 0))
        for place, color in stops:
            ramp.setColorAt(place, look.ink(color))
        look.fill(look.t.surface)
        look.painter.setBrush(ramp)
        look.painter.drawRoundedRect(QRectF(x, y + 3, wide, 8), 4, 4)
        look.text(QRectF(x + wide + 8, y, room, 14), ends[1], LEFT)

    def spot_at(self, x: float, y: float) -> Spot | None:
        left, top, cell = self._geometry
        column, day = int((x - left) // cell), int((y - top) // cell)
        if not (0 <= day < 7 and 0 <= column < self._columns):
            return None
        heat = self.heat
        found = heat.cells.get((day, column))
        where = QRectF(left + column * cell, top + day * cell, cell, cell)
        if heat.kind == "week":
            title = tr("{day}, {a}h às {b}h").format(day=tr(WEEKDAYS[day]), a=column, b=column + 1)
            pick: tuple[str, ...] = ("cell", str(day), str(column))
            at = float(column)
        else:
            date = heat.day_of(day, column)
            title = f"{tr(WEEKDAYS[day])}, {date.strftime('%d/%m/%Y')}"
            pick, at = ("day", date.isoformat()), None
        if found is None:
            return Spot([(tr("sem medição"), "", None)], title, at=at, where=where)
        value, count = found
        text = textfmt.unit(value, heat.unit)
        if heat.diverging:
            sign = "+" if value >= 0 else "\N{MINUS SIGN}"
            text = sign + textfmt.unit(abs(value), heat.unit)
        return Spot([(text, textfmt.runs(count), None)], title, at=at, where=where, pick=pick)

    def overlay(self, look: Look) -> None:
        left, top, cell = self._geometry
        if self.spot is not None:
            look.pen(look.t.text, 1.8)
            look.painter.drawRoundedRect(self.spot.where, 4, 4)
        elif self.other_place is not None and self.heat.kind == "week":
            column = round(self.other_place)
            look.pen(look.t.text_muted, 1.4)
            look.painter.drawRoundedRect(QRectF(left + column * cell, top, cell, 7 * cell), 4, 4)


__all__ = ["HeatPlot", "day_short"]
