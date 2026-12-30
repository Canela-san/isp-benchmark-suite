"""Lengths as people write them, and where the pointer meant to be when it is only near.

What is typed is never rounded: ``3,543`` is 3543 millimeters. The grid and the magnet only help
the hand.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import MAX_MM, Floor, Mm

UNITS = {"m": 1000.0, "cm": 10.0, "mm": 1.0}
_PART = re.compile(r"(\d+(?:[.,]\d*)?|[.,]\d+)\s*(mm|cm|m)?(?:\s*(\d{1,3})\s*(cm|mm)?)?")

STEPS = (1, 10, 50, 100, 250, 500)
"""What the grid can be, in millimeters."""


def read_length(text: str, unit: str = "m") -> int | None:
    """``3,543``, ``3.543 m``, ``354,3 cm``, ``3543 mm``, ``3m54`` or a sum of them, in
    millimeters; ``None`` when it is not a length. Without a unit it is in ``unit``: but nobody has
    a wall of 354 meters, so ``354`` is in centimeters and ``3543`` in millimeters."""
    line = text.strip().casefold().replace("\N{MINUS SIGN}", "-")
    if not line:
        return None
    total, sign, place = 0.0, 1, 0
    expected = True
    while place < len(line):
        if line[place].isspace():
            place += 1
            continue
        if line[place] in "+-" and not expected:
            sign = 1 if line[place] == "+" else -1
            expected = True
            place += 1
            continue
        found = _PART.match(line, place)
        if found is None or not expected:
            return None
        value = _one(found, unit)
        if value is None:
            return None
        total += sign * value
        expected = False
        place = found.end()
    if expected or not math.isfinite(total):
        return None
    size = math.floor(total + 0.5)
    return size if 1 <= size <= MAX_MM else None


def _one(found: re.Match[str], unit: str) -> float | None:
    number, own, rest, rest_unit = found.groups()
    value = float(number.replace(",", "."))
    if rest is not None:  # 3m54, 3 m 54 cm
        if own != "m":
            return None
        if rest_unit is None:
            return value * 1000 + float(rest.ljust(3, "0"))
        return value * 1000 + float(rest) * UNITS[rest_unit]
    if own is not None:
        return value * UNITS[own]
    whole = not re.search(r"[.,]", number)
    if unit == "m" and whole and value >= 1000:
        return value
    if unit == "m" and whole and value >= 50:
        return value * 10
    return value * UNITS[unit]


def read_angle(text: str) -> float | None:
    line = text.strip().rstrip("°").replace(",", ".").replace("\N{MINUS SIGN}", "-")
    try:
        value = float(line)
    except ValueError:
        return None
    return value % 360 if math.isfinite(value) else None


def digits(size: float) -> tuple[float, int]:
    """A length in meters and how many places it needs: two, and a third only for a millimeter."""
    whole = math.floor(abs(size) + 0.5)
    return math.copysign(whole / 1000, size) if whole else 0.0, 3 if whole % 10 else 2


# --- where the pointer meant to be ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Snap:
    at: Mm
    kind: str = ""
    """What it held on to: ``corner``, ``middle``, ``wall``, ``line``, ``grid``, or nothing."""
    guides: tuple[tuple[Mm, Mm], ...] = ()
    """The thin lines that show why."""


@dataclass(frozen=True, slots=True)
class Aids:
    """What helps the hand, as the person left it."""

    step: int = 50
    """0: no grid."""
    magnet: bool = True
    square: bool = True
    """Only straight up, down and to the sides, or at each 15 degrees."""


def snapped(
    floor: Floor,
    p: Sequence[float],
    reach: float,
    aids: Aids,
    *,
    start: Mm | None = None,
    others: Sequence[Mm] = (),
    but: Collection[str] = (),
) -> Snap:
    """The place meant by ``p``. ``start``: where the wall being drawn begins; ``others``: points
    of it that are not on the floor yet; ``but``: corners that are moving with the hand."""
    corners = [at for name, at in floor.corners.items() if name not in but]
    corners += others
    if aids.magnet:
        near = min(corners, key=lambda c: math.dist(c, p), default=None)
        if near is not None and math.dist(near, p) <= reach:
            return Snap(near, "corner")
    way = _way(start, p) if start is not None and aids.square else None
    if way is not None and start is not None:
        return _along(floor, p, reach, aids, start, way, corners, but)
    if aids.magnet:
        segments = [floor.ends(w) for w in floor.walls if not {w.a, w.b} & set(but)]
        for a, b in segments:
            middle = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
            if math.dist(middle, p) <= reach:
                return Snap(middle, "middle", ((a, b),))
        onto = min((shapes.nearest_on(p, a, b) for a, b in segments),
                   key=lambda q: math.dist(q, p), default=None)  # fmt: skip
        if onto is not None and math.dist(onto, p) <= reach:
            return Snap(_on_grid(onto, aids, floor, segments), "wall")
    x, y, guides = p[0], p[1], []
    held = [False, False]
    if aids.magnet:
        for axis in (0, 1):
            line = min(corners, key=lambda c: (abs(c[axis] - p[axis]), math.dist(c, p)),
                       default=None)  # fmt: skip
            if line is not None and abs(line[axis] - p[axis]) <= reach / 2:
                held[axis] = True
                if axis == 0:
                    x = line[0]
                else:
                    y = line[1]
                guides.append(line)
    if aids.step:
        x = x if held[0] else round(x / aids.step) * aids.step
        y = y if held[1] else round(y / aids.step) * aids.step
    at = (round(x), round(y))
    return Snap(at, "line" if guides else "grid" if aids.step else "",
                tuple((g, at) for g in guides))  # fmt: skip


def _on_grid(
    onto: tuple[float, float], aids: Aids, floor: Floor, segments: Sequence[tuple[Mm, Mm]]
) -> Mm:
    """On the wall, and on the grid along it."""
    if aids.step:
        for a, b in segments:
            if shapes.off_line(onto, a, b) > 0.5:
                continue
            if a[1] == b[1]:
                x = round(onto[0] / aids.step) * aids.step
                return max(min(a[0], b[0]), min(max(a[0], b[0]), x)), a[1]
            if a[0] == b[0]:
                y = round(onto[1] / aids.step) * aids.step
                return a[0], max(min(a[1], b[1]), min(max(a[1], b[1]), y))
    return round(onto[0]), round(onto[1])


def _way(start: Mm, p: Sequence[float]) -> tuple[float, float] | None:
    dx, dy = p[0] - start[0], p[1] - start[1]
    if not dx and not dy:
        return None
    angle = math.degrees(math.atan2(dy, dx))
    square = round(angle / 90) * 90
    angle = square if abs(angle - square) <= 10 else round(angle / 15) * 15
    turn = math.radians(angle)
    return round(math.cos(turn), 9), round(math.sin(turn), 9)


def _along(
    floor: Floor, p: Sequence[float], reach: float, aids: Aids, start: Mm,
    way: tuple[float, float], corners: Sequence[Mm], but: Collection[str],
) -> Snap:  # fmt: skip
    """On the line that leaves ``start`` in one of the directions allowed: where it meets a wall,
    beside another corner, or at a round length."""
    far = (p[0] - start[0]) * way[0] + (p[1] - start[1]) * way[1]
    best, kind = far, ""
    guides: tuple[tuple[Mm, Mm], ...] = ()
    if aids.step:
        best, kind = round(far / aids.step) * aids.step, "grid"
    if aids.magnet:
        stops: list[tuple[float, float, str, tuple[tuple[Mm, Mm], ...]]] = []
        for wall in floor.walls:
            if {wall.a, wall.b} & set(but):
                continue
            a, b = floor.ends(wall)
            where = _meets(start, way, a, b)
            if where is not None:
                stops.append((abs(where - far), where, "wall", ()))
        for corner in corners:
            for axis in (0, 1):
                if abs(way[axis]) < 0.1:
                    continue
                where = (corner[axis] - start[axis]) / way[axis]
                if where > 0:
                    at = _at(start, way, where)
                    stops.append((abs(where - far), where, "line", ((corner, at),)))
        stops = [s for s in stops if s[0] <= reach]
        if stops:
            # A wall says more than being level with some corner.
            _, best, kind, guides = min(stops, key=lambda s: (s[2] != "wall", s[0]))
    return Snap(_at(start, way, max(0.0, best)), kind, guides)


def _at(start: Mm, way: tuple[float, float], far: float) -> Mm:
    return round(start[0] + way[0] * far), round(start[1] + way[1] * far)


def _meets(start: Mm, way: tuple[float, float], a: Mm, b: Mm) -> float | None:
    """How far from ``start`` in the direction ``way`` the wall is."""
    sx, sy = b[0] - a[0], b[1] - a[1]
    turn = way[0] * sy - way[1] * sx
    if abs(turn) < 1e-9:
        return None
    dx, dy = a[0] - start[0], a[1] - start[1]
    far = (dx * sy - dy * sx) / turn
    along = (dx * way[1] - dy * way[0]) / turn
    return far if far > 1 and -1e-6 <= along <= 1 + 1e-6 else None


def at_distance(start: Mm, toward: Sequence[float], size: int) -> Mm:
    """The point ``size`` away from ``start`` in the direction of ``toward``: at exactly that
    length, as it is written."""
    way = shapes.direction(start, toward)
    x, y = start[0] + way[0] * size, start[1] + way[1] * size
    around = [(i, j) for i in {math.floor(x), math.ceil(x)} for j in {math.floor(y), math.ceil(y)}]
    return min(around, key=lambda c: (
        math.floor(math.dist(start, c) + 0.5) != size, abs(math.dist(start, c) - size)
        + math.dist(c, (x, y)) / 10
    ))  # fmt: skip


__all__ = [
    "STEPS", "Aids", "Snap", "at_distance", "digits", "read_angle", "read_length", "snapped",
]  # fmt: skip
