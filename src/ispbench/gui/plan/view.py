"""Where the drawing is on the screen: how close, and which part of it. And the marks of the ruler
and of the grid, that follow how close one is."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QTransform

CLOSEST = 1.0
"""A pixel for each millimeter."""
FARTHEST = 0.004
"""A block of 300 meters across the window."""
MM_PER_PX = 25.4 / 96


@dataclass(frozen=True, slots=True)
class View:
    """``scale`` is in pixels per millimeter; ``x`` and ``y`` are the place of the drawing at the
    top left corner of the screen."""

    x: float = 0.0
    y: float = 0.0
    scale: float = 0.05

    def to_screen(self, p: Sequence[float]) -> QPointF:
        return QPointF((p[0] - self.x) * self.scale, (p[1] - self.y) * self.scale)

    def to_plan(self, at: QPointF) -> tuple[float, float]:
        return self.x + at.x() / self.scale, self.y + at.y() / self.scale

    @property
    def transform(self) -> QTransform:
        return QTransform(self.scale, 0, 0, self.scale, -self.x * self.scale, -self.y * self.scale)

    def zoomed(self, by: float, at: QPointF) -> View:
        """Closer or farther, and what is under ``at`` stays under it."""
        scale = max(FARTHEST, min(CLOSEST, self.scale * by))
        x, y = self.to_plan(at)
        return View(x - at.x() / scale, y - at.y() / scale, scale)

    def moved(self, dx: float, dy: float) -> View:
        """By so many pixels, as when a sheet is pulled."""
        return replace(self, x=self.x - dx / self.scale, y=self.y - dy / self.scale)

    @property
    def ratio(self) -> int:
        """As a printed plan says it: 75 for 1:75, on a screen of the usual density."""
        return max(1, round(1 / (self.scale * MM_PER_PX)))


def around(box: Sequence[float], room: QRectF, *, most: float = 0.12) -> View:
    """The whole of ``box`` (left, top, right, bottom) in the middle of ``room``, as close as it
    fits and never closer than ``most``: a single wall does not need to fill the window."""
    wide, high = max(1.0, box[2] - box[0]), max(1.0, box[3] - box[1])
    scale = max(FARTHEST, min(most, room.width() / wide, room.height() / high))
    middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return View(middle[0] - room.center().x() / scale, middle[1] - room.center().y() / scale, scale)


_STEPS = (1, 5, 10, 50, 100, 250, 500, 1000, 2000, 5000, 10_000, 20_000, 50_000)


def grid_steps(scale: float) -> tuple[int, int]:
    """The thin lines of the grid and the strong ones, in millimeters: never so close that they
    become a gray sheet."""
    thin = next((s for s in _STEPS if s * scale >= 9), _STEPS[-1])
    strong = next((s for s in _STEPS if s >= 2 * thin and s % thin == 0 and s * scale >= 44),
                  _STEPS[-1])  # fmt: skip
    return thin, strong


def ruler_step(scale: float) -> int:
    """Between one number of the ruler and the next."""
    return next((s for s in _STEPS if s * scale >= 56), _STEPS[-1])


def step_for(scale: float) -> int:
    """The step of the grid chosen by the app: what a hand can aim at, this close."""
    return next((s for s in (1, 5, 10, 50, 100, 250, 500) if s * scale >= 2.5), 500)


def ticks(start: float, end: float, step: int) -> range:
    return range(math.floor(start / step) * step, math.ceil(end) + step, step)


__all__ = [
    "CLOSEST", "FARTHEST", "View", "around", "grid_steps", "ruler_step", "step_for", "ticks",
]  # fmt: skip
