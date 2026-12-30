"""Two metrics, one against the other: each run is a dot."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF

from ispbench import textfmt
from ispbench.explore.data import Cloud
from ispbench.gui.plots.base import CENTER, RIGHT, Look, Plot, Spot, nice_ticks, tick_text

Range = tuple[float, float]


class CloudPlot(Plot):
    @property
    def cloud(self) -> Cloud:
        assert isinstance(self.data, Cloud)  # noqa: S101 - for the type checker
        return self.data

    def height_at(self, width: int) -> int:
        if self.compact:
            return 210
        return (290 if width > 700 else 260) + self.legend_high(
            [name for name, _, _ in self.cloud.groups], width
        )

    def _ranges(self) -> tuple[Range, Range]:
        dots = [d for _, _, found in self.cloud.groups for d in found]

        def reach(values: list[float], zero: bool) -> Range:
            low, high = min(values), max(values)
            room = (high - low) or max(1.0, abs(high) * 0.2)
            start = 0.0 if zero and 0 <= low < 0.6 * high else low - 0.05 * room
            return start, high + 0.05 * room

        across = reach([x for x, _, _ in dots], True)
        up = reach([y for _, y, _ in dots], self.view.axis != "fit")
        if self.scale is not None:
            up = min(up[0], self.scale[0]), max(up[1], self.scale[1])
        low = up[0] if self.view.low is None else self.view.low
        high = up[1] if self.view.high is None else self.view.high
        return across, (low, high if high > low else low + 1)

    def draw(self, look: Look, width: float, height: float) -> None:
        cloud, t = self.cloud, look.t
        top = 0.0
        if len(cloud.groups) > 1 and not self.compact:
            top = look.legend([(n, s) for n, s, _ in cloud.groups], 0, width, line=False)
        (x0, x1), (y0, y1) = self._ranges()
        ups = nice_ticks(y0, y1, 5)
        gap = ups[1] - ups[0] if len(ups) > 1 else 1.0
        side = max(look.width_of(tick_text(v, gap)) for v in ups) + 12
        box = QRectF(side, top + 20, width - side - 10, height - top - 20 - 40)
        self._box = box
        self._px = lambda v: box.left() + (v - x0) / (x1 - x0) * box.width()
        self._py = lambda v: box.bottom() - (v - y0) / (y1 - y0) * box.height()
        named = f"{cloud.name_y} ({cloud.unit_y})" if cloud.unit_y else cloud.name_y
        look.text(QRectF(0, top, width, 16), named)
        for value in ups:
            y = self._py(value)
            look.pen(t.chart_grid)
            look.painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
            look.text(QRectF(0, y - 8, side - 8, 16), tick_text(value, gap), RIGHT)
        across = nice_ticks(x0, x1, max(3, int(box.width() // 70)))
        gap = across[1] - across[0] if len(across) > 1 else 1.0
        for value in across:
            x = self._px(value)
            look.text(QRectF(x - 35, box.bottom() + 6, 70, 16), tick_text(value, gap), CENTER)
        named = f"{cloud.name_x} ({cloud.unit_x})" if cloud.unit_x else cloud.name_x
        look.text(QRectF(box.left(), box.bottom() + 23, box.width(), 16), named, RIGHT)
        self._places: list[tuple[float, float, int, int, float, float]] = []
        total = sum(len(d) for _, _, d in cloud.groups)
        every = max(1, total // 3000)
        radius, alpha = (2.2, 0.35) if total > 400 else (3.8, 0.55)
        for index, (_, place, dots) in enumerate(cloud.groups):
            look.fill(look.color(place), alpha)
            for x, y, row in dots[::every]:
                px, py = self._px(x), self._py(y)
                if box.adjusted(-4, -4, 4, 4).contains(px, py):
                    look.painter.drawEllipse(QPointF(px, py), radius, radius)
                    self._places.append((px, py, index, row, x, y))

    def spot_at(self, x: float, y: float) -> Spot | None:
        near = min(
            ((math.hypot(p[0] - x, p[1] - y), p) for p in self._places),
            key=lambda pair: pair[0],
            default=None,
        )
        if near is None or near[0] > 16:
            return None
        px, py, index, row, across, up = near[1]
        name, side, _ = self.cloud.groups[index]
        return Spot(
            [
                (textfmt.unit(up, self.cloud.unit_y), self.cloud.name_y, side),
                (textfmt.unit(across, self.cloud.unit_x), self.cloud.name_x, None),
            ],
            name if len(self.cloud.groups) > 1 else "",
            row=row,
            where=QRectF(px - 8, py - 8, 16, 16),
        )

    def overlay(self, look: Look) -> None:
        if self.spot is not None:
            look.pen(look.t.text, 1.8)
            look.painter.drawEllipse(self.spot.where)


__all__ = ["CloudPlot"]
