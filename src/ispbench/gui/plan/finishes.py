"""What covers the floor of each room: a small tile that repeats, painted at the size it is about to
be seen, so that it is never a blur nor a flicker."""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from functools import lru_cache
from itertools import pairwise

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPolygonF, QTransform

from ispbench.gui.plan.view import View

_SPAN = {
    "wood": 1200, "herringbone": 640, "tile": 1200, "small_tile": 600, "checker": 800,
    "marble": 1600, "stone": 1500, "concrete": 1600, "carpet": 400, "deck": 1120, "grass": 900,
}  # fmt: skip
"""Of the piece that repeats, in millimeters."""
_BASE = {
    False: {
        "wood": "#EBD5B3", "herringbone": "#E6CDA6", "tile": "#EFF1F5", "small_tile": "#E3EEF4",
        "checker": "#F4F4F6", "marble": "#F3F3F5", "stone": "#DDD9D0", "concrete": "#E2E4E8",
        "carpet": "#E9DFE7", "deck": "#D9B98C", "grass": "#CFE4C3",
    },
    True: {
        "wood": "#4B3E30", "herringbone": "#4E4030", "tile": "#2A344C", "small_tile": "#29405A",
        "checker": "#2B3550", "marble": "#313B53", "stone": "#3D3F47", "concrete": "#2E3850",
        "carpet": "#443B52", "deck": "#54422F", "grass": "#2C4634",
    },
}  # fmt: skip
_SMALLEST, _BIGGEST = 24, 768


def color_of(finish: str, *, dark: bool) -> QColor:
    return QColor(_BASE[dark][finish])


def brush(finish: str, view: View, *, dark: bool, ratio: float = 1.0) -> QBrush:
    """To fill the floor of a room with, on the screen of ``view``: it stays with the home when the
    home moves."""
    span = _SPAN[finish]
    wanted = span * view.scale * ratio
    side = max(_SMALLEST, min(_BIGGEST, 2 ** round(math.log2(max(1.0, wanted)))))
    made = QBrush(_tile(finish, side, dark))
    by = span * view.scale / side
    made.setTransform(QTransform(by, 0, 0, by, -view.x * view.scale, -view.y * view.scale))
    return made


@lru_cache(maxsize=96)
def _tile(finish: str, side: int, dark: bool) -> QImage:
    image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
    base = color_of(finish, dark=dark)
    image.fill(base)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(side / _SPAN[finish], side / _SPAN[finish])
    _HOW[finish](painter, base, random.Random(finish), side / _SPAN[finish])  # noqa: S311
    painter.end()
    return image


def _deeper(base: QColor, by: int) -> QColor:
    return base.darker(by) if base.lightness() > 110 else base.lighter(round(by * 1.12))


def _pen(color: QColor, mm: float, seen: float) -> QPen:
    """A line of so many millimeters, and never thinner than what can be seen."""
    return QPen(color, max(mm, 0.7 / seen))


def _boards(p: QPainter, base: QColor, chance: random.Random, seen: float, wide: int,
            long: int) -> None:  # fmt: skip
    size = _SPAN["wood"] if wide == 150 else _SPAN["deck"]
    rows = size // wide
    gap = _pen(_deeper(base, 116), 4, seen)
    for row in range(rows):
        start = (row * 7 % rows) * long / rows
        for piece in range(-1, size // long + 1):
            box = QRectF(start + piece * long, row * wide, long, wide)
            shade = base.lighter(chance.choice((98, 100, 102, 104)))
            p.fillRect(box, shade)
            p.setPen(gap)
            p.drawLine(box.topLeft(), box.topRight())
            p.drawLine(box.topLeft(), box.bottomLeft())
            if seen > 0.08:
                p.setPen(_pen(_deeper(shade, 105), 2, seen))
                for grain in (0.3, 0.55, 0.78):
                    y = box.top() + wide * (grain + chance.uniform(-0.06, 0.06))
                    left = box.left() + long * chance.uniform(0.05, 0.3)
                    p.drawLine(QPointF(left, y),
                               QPointF(left + long * chance.uniform(0.3, 0.6), y))  # fmt: skip


def _wood(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    _boards(p, base, chance, seen, 150, 1200)


def _deck(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    _boards(p, base, chance, seen, 140, 1120)
    p.setPen(_pen(_deeper(base, 150), 9, seen))
    for row in range(9):
        p.drawLine(QPointF(0, row * 140), QPointF(1120, row * 140))


def _herringbone(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    """Strips of four by one: along a line, and across the next."""
    unit = _SPAN["herringbone"] / 8
    p.setPen(_pen(_deeper(base, 118), 3, seen))
    shades = [base.lighter(chance.choice((95, 99, 103, 107))) for _ in range(16)]
    for row in range(-8, 16):
        for start in range(row - 16, 16, 8):
            p.setBrush(shades[(row * 3 + 1) % 8])
            p.drawRect(QRectF(start * unit, row * unit, 4 * unit, unit))
            p.setBrush(shades[8 + (row * 5 + 2) % 8])
            p.drawRect(QRectF(row * unit, (start + 1) * unit, unit, 4 * unit))


def _grid(p: QPainter, base: QColor, chance: random.Random, seen: float, size: int, span: int,
          joint: float) -> None:  # fmt: skip
    for x in range(0, span, size):
        for y in range(0, span, size):
            p.fillRect(QRectF(x, y, size, size), base.lighter(chance.choice((99, 100, 101, 102))))
    p.setPen(_pen(_deeper(base, 111), joint, seen))
    for at in range(0, span + 1, size):
        p.drawLine(QPointF(at, 0), QPointF(at, span))
        p.drawLine(QPointF(0, at), QPointF(span, at))


def _checker(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    del chance
    other = _deeper(base, 124)
    p.fillRect(QRectF(0, 0, 400, 400), other)
    p.fillRect(QRectF(400, 400, 400, 400), other)
    p.setPen(_pen(_deeper(base, 112), 3, seen))
    for at in (0, 400, 800):
        p.drawLine(QPointF(at, 0), QPointF(at, 800))
        p.drawLine(QPointF(0, at), QPointF(800, at))


def _marble(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    for x in (0, 800):
        for y in (0, 800):
            p.save()
            p.setClipRect(QRectF(x, y, 800, 800))
            for wide in (22, 10, 5, 5):
                vein = _deeper(base, 108)
                vein.setAlphaF(0.75)
                p.setPen(_pen(vein, wide, seen))
                at = QPointF(x + chance.uniform(-100, 500), y - 20)
                for _ in range(9):
                    to = at + QPointF(chance.uniform(20, 130), chance.uniform(70, 150))
                    p.drawLine(at, to)
                    at = to
            p.restore()
    p.setPen(_pen(_deeper(base, 109), 3, seen))
    for at_ in (0, 800, 1600):
        p.drawLine(QPointF(at_, 0), QPointF(at_, 1600))
        p.drawLine(QPointF(0, at_), QPointF(1600, at_))


def _stone(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    p.fillRect(QRectF(0, 0, 1500, 1500), _deeper(base, 113))
    p.setPen(Qt.PenStyle.NoPen)
    del seen
    for row in range(5):
        cuts = sorted({0, 1500, *(round(chance.uniform(180, 1320) / 60) * 60 for _ in range(4))})
        shift = chance.uniform(0, 300)
        for left, right in pairwise(cuts):
            shade = base.lighter(chance.choice((96, 100, 103, 106)))
            p.setBrush(shade)
            for turn in (0, -1500):  # what goes out by one side comes in by the other
                box = QRectF(left + shift + turn + 9, row * 300 + 9, right - left - 18, 282)
                p.drawRoundedRect(box, 40, 40)


def _concrete(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    del seen
    p.setPen(Qt.PenStyle.NoPen)
    for _ in range(90):
        spot = _deeper(base, chance.choice((102, 103, 105)))
        spot.setAlphaF(0.5)
        p.setBrush(spot)
        x, y, r = chance.uniform(0, 1600), chance.uniform(0, 1600), chance.uniform(20, 130)
        for dx in (-1600, 0, 1600):
            for dy in (-1600, 0, 1600):
                p.drawEllipse(QPointF(x + dx, y + dy), r, r * 0.7)


def _carpet(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    del seen
    p.setPen(Qt.PenStyle.NoPen)
    for x in range(0, 400, 25):
        for y in range(0, 400, 25):
            p.setBrush(_deeper(base, chance.choice((103, 106, 109))))
            p.drawEllipse(QPointF(x + 12 + (y // 25 % 2) * 6, y + 12), 6, 6)


def _grass(p: QPainter, base: QColor, chance: random.Random, seen: float) -> None:
    for _ in range(70):
        x, y = chance.uniform(0, 900), chance.uniform(0, 900)
        p.setPen(_pen(_deeper(base, chance.choice((108, 114, 121))), 9, seen))
        lean = [chance.uniform(-26, 26) for _ in range(3)]
        for dx in (-900, 0, 900):
            for dy in (-900, 0, 900):
                for i, by in enumerate(lean):
                    foot = QPointF(x + dx + 12 * (i - 1), y + dy)
                    p.drawLine(foot, foot + QPointF(by, -48))


_HOW: dict[str, Callable[[QPainter, QColor, random.Random, float], None]] = {
    "wood": _wood, "herringbone": _herringbone, "deck": _deck, "checker": _checker,
    "tile": lambda p, b, c, s: _grid(p, b, c, s, 600, 1200, 5),
    "small_tile": lambda p, b, c, s: _grid(p, b, c, s, 200, 600, 7),
    "marble": _marble, "stone": _stone, "concrete": _concrete, "carpet": _carpet,
    "grass": _grass,
}  # fmt: skip


def sample(finish: str, width: int, height: int, *, dark: bool, ratio: float = 2.0) -> QImage:
    """A piece of it to choose by."""
    image = QImage(round(width * ratio), round(height * ratio), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing
                           | QPainter.RenderHint.SmoothPixmapTransform)  # fmt: skip
    painter.scale(ratio, ratio)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(brush(finish, View(0, 0, width / 1300), dark=dark, ratio=ratio))
    painter.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(width, 0), QPointF(width, height),
                                   QPointF(0, height)]))  # fmt: skip
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image


__all__ = ["brush", "color_of", "sample"]
