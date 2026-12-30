"""The home in the analysis: the same drawing as the screen of the map, one for each line of the
panel."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QLinearGradient

from ispbench import textfmt
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import bounds, to_mm
from ispbench.explore.data import Home
from ispbench.gui.plan import colors, drawing, labels, showing
from ispbench.gui.plan.view import around
from ispbench.gui.plots.base import LEFT, Look, Plot, Spot
from ispbench.homemap import MINUS
from ispbench.i18n import tr

FOOT = 34.0
TALLEST, LOWEST = 460, 220
EDGE = 10.0
SMALL = 0.95


def _said(value: float, unit: str) -> str:
    if value == 0:
        return f"0 {unit}".strip()
    return textfmt.unit(value, unit).replace("-", MINUS)


class HomePlot(Plot):
    @property
    def home(self) -> Home:
        assert isinstance(self.data, Home)  # noqa: S101 - for the type checker
        return self.data

    @property
    def _box(self) -> tuple[int, int, int, int]:
        home = self.home
        floor = home.plan.floor(home.floor)
        found = bounds(floor, [*(to_mm(d.at) for d in home.dots), *shapes.reach_of(floor)])
        return found or (0, 0, 6000, 4000)

    def height_at(self, width: int) -> int:
        left, top, right, bottom = self._box
        tall = (max(width, 200) - 2 * EDGE) * (bottom - top) / max(1, right - left)
        return round(max(LOWEST, min(TALLEST, tall + 2 * EDGE)) + FOOT)

    def _place(self, value: float) -> float:
        worst, best = self.home.ends
        return max(0.0, min(1.0, (value - worst) / ((best - worst) or 1.0)))

    def draw(self, look: Look, width: float, height: float) -> None:
        home, t, painter = self.home, look.t, look.painter
        floor = home.plan.floor(home.floor)
        room = QRectF(0, 0, width, height - FOOT)
        view = around(self._box, room.adjusted(EDGE, EDGE, -EDGE, -EDGE), most=0.2)
        self._view = view
        shown = showing.level("usual")
        if home.painted is not None:
            shares = [None if v is None else self._place(v) for v in home.painted.values]
            table = colors.ramp(dark=t.dark)
            drawing.paint_heat(painter, view, floor, drawing.heat_picture(home.painted, shares,
                               table), t, within=room)  # fmt: skip
        drawing.paint_floor(painter, view, floor, t, shown, usual=home.plan.material,
                            behind=t.surface)  # fmt: skip
        values = {k: _said(v, home.unit) for k, v in home.rooms.items()}
        words = drawing.floor_labels(view, floor, shown, look.font, values=values)
        taken = drawing.taken_by(view, floor, shown)
        dots = []
        for dot in home.dots:
            if not dot.exact:
                continue
            at = view.to_screen(to_mm(dot.at))
            for color, radius in ((t.surface, 6.4), (t.text, 5.2),
                                  (colors.heat_color(self._place(dot.value), dark=t.dark).name(),
                                   3.7)):  # fmt: skip
                look.fill(color)
                painter.drawEllipse(at, radius, radius)
            dots.append(QRectF(at.x() - 7, at.y() - 7, 14, 14))
        labels.arrange(words, look.font, scale=SMALL, room=room, taken=taken,
                       dots=dots,
                       soft=drawing.light_things(view, floor, shown))  # fmt: skip
        for word in words:
            labels.paint(painter, word, look.font, scale=SMALL, ink=t.text, muted=t.text_muted,
                         behind=t.surface)  # fmt: skip
        self._key(look, height - FOOT + 14)

    def _key(self, look: Look, y: float) -> None:
        home, wide = self.home, 110.0
        worst, best = (_said(v, home.unit) for v in home.ends)
        first = look.width_of(worst) + 4
        look.text(QRectF(EDGE, y, first, 14), worst, LEFT)
        x = EDGE + first + 6
        ramp = QLinearGradient(QPointF(x, 0), QPointF(x + wide, 0))
        table = colors.ramp(dark=look.t.dark)
        for step in range(17):
            ramp.setColorAt(step / 16, table[round(step / 16 * (len(table) - 1))])
        look.fill(look.t.surface)
        look.painter.setBrush(ramp)
        look.painter.drawRoundedRect(QRectF(x, y + 3, wide, 8), 4, 4)
        look.text(QRectF(x + wide + 8, y, 120, 14), best, LEFT)

    def spot_at(self, x: float, y: float) -> Spot | None:
        view = getattr(self, "_view", None)
        if view is None:
            return None
        near = [(math.hypot(at.x() - x, at.y() - y), at, dot) for dot in self.home.dots
                if dot.exact for at in [view.to_screen(to_mm(dot.at))]]  # fmt: skip
        found = min(near, key=lambda each: each[0], default=None)
        if found is None or found[0] > 16:
            return None
        _, at, dot = found
        return Spot(
            [(_said(dot.value, self.home.unit), self.home.name, None),
             (textfmt.runs(dot.count), "", None)],
            dot.room or tr("Ponto"), row=dot.row, where=QRectF(at.x() - 9, at.y() - 9, 18, 18),
        )  # fmt: skip

    def overlay(self, look: Look) -> None:
        if self.spot is not None:
            look.pen(look.t.text, 1.8)
            look.painter.drawEllipse(self.spot.where)


__all__ = ["HomePlot"]
