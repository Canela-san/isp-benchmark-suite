"""The words on the drawing, each where it has room. None covers another nor a point: what does not
fit is left out, the least important first, and how many were left out is said."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

NAME, ROOM_VALUE, HINT, SPOT_VALUE, MEASURE, AREA, NOTE = range(7)
"""In the order they get their place."""


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    size: int = 13
    weight: int = 600
    muted: bool = False


@dataclass(slots=True)
class Label:
    kind: int
    lines: tuple[Line, ...]
    places: Sequence[QPointF]
    """Where its center may be, the best first."""
    angle: float = 0.0
    within: tuple[float, float] | None = None
    """The width and height it has to fit in: the room it names, the wall it measures."""
    key: object = None
    halo: bool = True
    at: QPointF | None = None
    """Where it went."""
    box: QRectF = field(default_factory=QRectF)
    must: bool = False
    """What is chosen: it always shows, over the others."""
    keys: Sequence[object] = ()
    """What it is about at each of its places, when that changes: the same length on either side
    of a room is written once."""
    shorter: Sequence[tuple[Line, ...]] = ()
    """Fewer words, for when all of them have no room."""
    inside: Callable[[QRectF], bool] | None = None
    """Whether a box is where it may be: a name does not go over the walls of its room."""


def font(base: QFont, size: float, weight: int) -> QFont:
    made = QFont(base)
    made.setPixelSize(max(8, round(size)))
    made.setWeight(QFont.Weight(weight))
    return made


@lru_cache(maxsize=4096)
def _measured(family: str, size: int, weight: int, text: str) -> tuple[float, float]:
    made = QFont(family)
    made.setPixelSize(size)
    made.setWeight(QFont.Weight(weight))
    metrics = QFontMetricsF(made)
    return metrics.horizontalAdvance(text), metrics.capHeight()


@lru_cache(maxsize=2048)
def _outline(family: str, size: int, weight: int, text: str) -> QPainterPath:
    """The words as a shape centered on 0, 0."""
    made = QFont(family)
    made.setPixelSize(size)
    made.setWeight(QFont.Weight(weight))
    wide, cap = _measured(family, size, weight, text)
    path = QPainterPath()
    # The strokes of a letter of this font overlap: painted the usual way, they cut holes.
    path.setFillRule(Qt.FillRule.WindingFill)
    path.addText(QPointF(-wide / 2, cap / 2), made, text)
    return path


def size_of(lines: Sequence[Line], base: QFont, scale: float) -> tuple[float, float]:
    wide = max(_measured(base.family(), _px(ln, scale), ln.weight, ln.text)[0] for ln in lines)
    return wide, sum(_px(ln, scale) * 1.32 for ln in lines)


def _px(line: Line, scale: float) -> int:
    return max(8, round(line.size * scale))


class _Used:
    """The boxes with something in them, by the part of the window they are in."""

    SIDE = 96

    def __init__(self) -> None:
        self.parts: dict[tuple[int, int], list[QRectF]] = {}

    def _around(self, box: QRectF) -> list[tuple[int, int]]:
        side = self.SIDE
        columns = range(int(box.left() // side), int(box.right() // side) + 1)
        rows = range(int(box.top() // side), int(box.bottom() // side) + 1)
        return [(x, y) for x in columns for y in rows]

    def add(self, box: QRectF) -> None:
        for part in self._around(box):
            self.parts.setdefault(part, []).append(box)

    def count(self, box: QRectF) -> int:
        """How many of them ``box`` covers."""
        parts = self._around(box)
        if len(parts) == 1:
            return sum(box.intersects(other) for other in self.parts.get(parts[0], ()))
        near = {id(o): o for part in parts for o in self.parts.get(part, ())}
        return sum(box.intersects(other) for other in near.values())

    def meets(self, box: QRectF) -> bool:
        return any(
            box.intersects(other)
            for part in self._around(box)
            for other in self.parts.get(part, ())
        )


def _put(
    label: Label, lines: tuple[Line, ...], size: tuple[float, float], room: QRectF, used: _Used,
    light: _Used,
) -> bool:  # fmt: skip
    wide, high = size
    turn = math.radians(label.angle)
    cos, sin = abs(math.cos(turn)), abs(math.sin(turn))
    fits = label.within is None or (wide <= label.within[0] and high <= label.within[1] * 1.05)
    if not lines or not (fits or label.must):
        return False
    box_w, box_h = wide * cos + high * sin + 6, wide * sin + high * cos + 2
    second: tuple[int, QPointF, QRectF] | None = None
    for index, place in enumerate(label.places):
        box = QRectF(place.x() - box_w / 2, place.y() - box_h / 2, box_w, box_h)
        if not label.must:
            if not room.contains(box) or used.meets(box):
                continue
            if label.inside is not None and not label.inside(box):
                continue
            if light.meets(box):
                second = second or (index, place, box)
                continue
        second = (index, place, box)
        break
    if second is None:
        return False
    index, label.at, label.box = second
    if label.keys:
        label.key = label.keys[index]
    return True


def _put_over(
    label: Label, base: QFont, scale: float, room: QRectF, used: _Used, dots: _Used
) -> bool:
    """Where the words cover the fewest points."""
    for lines in (label.lines, *label.shorter):
        wide, high = size_of(lines, base, scale)
        fits = label.within is None or (wide <= label.within[0] and high <= label.within[1] * 1.05)
        if not lines or not (fits or label.must):
            continue
        box_w, box_h = wide + 6, high + 2
        best: tuple[int, QPointF, QRectF] | None = None
        for place in label.places:
            box = QRectF(place.x() - box_w / 2, place.y() - box_h / 2, box_w, box_h)
            if not room.contains(box) or used.meets(box):
                continue
            over = dots.count(box)
            if best is not None and over >= best[0]:
                continue  # looking at the walls takes longer than counting
            if label.inside is None or label.inside(box):
                best = over, place, box
        if best is not None:
            _, label.at, label.box = best
            label.lines = lines
            return True
    return False


def arrange(
    labels: Sequence[Label], base: QFont, *, scale: float, room: QRectF,
    taken: Sequence[QRectF] = (), soft: Sequence[QRectF] = (), dots: Sequence[QRectF] = (),
) -> Counter[int]:  # fmt: skip
    """Give each label its place, and count the ones left out, by kind. ``taken`` has something no
    word may cover; ``soft``, something they only cover when there is no other place. The points
    measured, ``dots``, are covered only by the name of a room that would be left without it."""
    used, light, bare, points = _Used(), _Used(), _Used(), _Used()
    for box in taken:
        used.add(box)
        bare.add(box)
    for box in dots:
        used.add(box)
        points.add(box)
    for box in soft:
        light.add(box)
    left_out: Counter[int] = Counter()
    for label in sorted(labels, key=lambda one: (not one.must, one.kind)):
        label.at, placed = None, False
        for lines in (label.lines, *label.shorter):
            if placed := _put(label, lines, size_of(lines, base, scale), room, used, light):
                label.lines = lines
                break
        if not placed and label.kind == NAME and dots:
            placed = _put_over(label, base, scale, room, bare, points)
        if placed:
            bare.add(label.box)
            used.add(label.box)
        elif any(room.contains(p) for p in label.places):
            left_out[label.kind] += 1  # what is out of the window is not hidden: it is elsewhere
    return left_out


def paint(
    painter: QPainter, label: Label, base: QFont, *, scale: float, ink: str, muted: str,
    behind: str, strength: float = 0.92, quick: bool = False,
) -> None:  # fmt: skip
    """With an outline of the background around each letter, to be read over any color. ``quick``:
    a plate instead, for a number that is another one at each step."""
    if label.at is None:
        return
    look = _Look(base.family(), scale, ink, muted, behind if label.halo else "", strength)
    device = painter.device()
    if quick:
        wide, high = size_of(label.lines, base, scale)
        plate = QColor(behind)
        plate.setAlphaF(strength)
        painter.save()
        painter.translate(label.at)
        painter.rotate(label.angle)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(plate)
        painter.drawRoundedRect(QRectF(-wide / 2 - 4, -high / 2, wide + 8, high), 4, 4)
        _write(painter, label.lines, replace(look, behind=""))
        painter.restore()
        return
    if isinstance(device, QImage | QPixmap | QWidget):
        # An outline takes a while to draw, and the same words are drawn at every step of a zoom.
        ratio = device.devicePixelRatioF()
        picture = _picture(label.lines, round(label.angle, 1), look, ratio)
        size = picture.deviceIndependentSize()
        corner = label.at - QPointF(size.width() / 2, size.height() / 2)
        painter.drawPixmap(
            QPointF(round(corner.x() * ratio) / ratio, round(corner.y() * ratio) / ratio), picture
        )
        return
    painter.save()
    painter.translate(label.at)
    painter.rotate(label.angle)
    _write(painter, label.lines, look)
    painter.restore()


@dataclass(frozen=True, slots=True)
class _Look:
    family: str
    scale: float
    ink: str
    muted: str
    behind: str
    strength: float


@lru_cache(maxsize=3000)
def _picture(lines: tuple[Line, ...], angle: float, look: _Look, ratio: float) -> QPixmap:
    wide, high = size_of(lines, QFont(look.family), look.scale)
    turn = math.radians(angle)
    cos, sin = abs(math.cos(turn)), abs(math.sin(turn))
    size = wide * cos + high * sin + 8, wide * sin + high * cos + 8
    picture = QPixmap(math.ceil(size[0] * ratio), math.ceil(size[1] * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(picture.width() / ratio / 2, picture.height() / ratio / 2)
    painter.rotate(angle)
    _write(painter, lines, look)
    painter.end()
    return picture


def _write(painter: QPainter, lines: Sequence[Line], look: _Look) -> None:
    """Around 0, 0."""
    _, high = size_of(lines, QFont(look.family), look.scale)
    y = -high / 2
    halo = QColor(look.behind)
    halo.setAlphaF(look.strength)
    pen = QPen(halo, 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
               Qt.PenJoinStyle.RoundJoin)  # fmt: skip
    for line in lines:
        px = _px(line, look.scale)
        path = _outline(look.family, px, line.weight, line.text).translated(0, y + px * 0.66)
        if look.behind:
            painter.strokePath(path, pen)
        painter.fillPath(path, QColor(look.muted if line.muted else look.ink))
        y += px * 1.32


def shortened(name: str, room: float, base: QFont, line: Line, scale: float) -> str | None:
    """A name for a small room: whole, or its beginning with a period. ``None``: not even that."""

    def wide(text: str) -> float:
        return _measured(base.family(), _px(line, scale), line.weight, text)[0]

    if wide(name) <= room:
        return name
    first = name.split()[0]
    numbered = name.split()[-1] if name.split()[-1].isdecimal() else ""
    for end in range(len(first) - 1, 2, -1):
        short = f"{first[:end].rstrip('aeiouáéíóúâêôãõ') or first[:end]}."
        text = f"{short} {numbered}".strip()
        if len(short) >= 4 and wide(text) <= room:
            return text
    return None


__all__ = [
    "AREA", "HINT", "MEASURE", "NAME", "NOTE", "ROOM_VALUE", "SPOT_VALUE", "Label", "Line",
    "arrange", "font", "paint", "shortened", "size_of",
]  # fmt: skip
