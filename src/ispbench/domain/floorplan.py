"""The floor plan of a home: walls, doors, the names of the rooms and the router, in meters.

Only data and geometry, no drawing: the screen that draws it and the map that colors it
(``analysis.heatmap``) both start from here.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

Point = tuple[float, float]
"""Meters to the right and down from the corner of the drawing."""

GRID_M = 0.25
"""Walls start and end on a grid this fine: a hand-drawn plan, not an engineering one."""
DOOR_M = 0.8
MAX_PARTS = 2000
MAX_M = 1000.0
MAX_NAME = 60
_STRAIGHT_DEG = 14.0
"""A line closer than this to horizontal or vertical was meant to be."""
_BEND_M = 0.45
"""A stroke that strays less than this from a straight line is one."""
_CLOSE_M = 0.8
_MAGNET_M = 0.45


@dataclass(frozen=True, slots=True)
class Segment:
    a: Point
    b: Point

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)

    @property
    def middle(self) -> Point:
        return (self.a[0] + self.b[0]) / 2, (self.a[1] + self.b[1]) / 2


@dataclass(frozen=True, slots=True)
class RoomLabel:
    name: str
    at: Point


@dataclass(frozen=True, slots=True, kw_only=True)
class FloorPlan:
    id: str
    title: str
    walls: tuple[Segment, ...] = ()
    doors: tuple[Segment, ...] = ()
    """Each lies on a wall: there, what crosses the wall is not stopped by it."""
    rooms: tuple[RoomLabel, ...] = ()
    router: Point | None = None
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("a floor plan needs a title")
        if len(self.walls) + len(self.doors) + len(self.rooms) > MAX_PARTS:
            raise ValueError("the floor plan has too many parts")
        points = [p for s in (*self.walls, *self.doors) for p in (s.a, s.b)]
        points += [r.at for r in self.rooms] + ([self.router] if self.router else [])
        if not all(math.isfinite(v) and abs(v) <= MAX_M for p in points for v in p):
            raise ValueError("the floor plan has a point out of place")
        if any(not r.name.strip() or len(r.name) > MAX_NAME for r in self.rooms):
            raise ValueError("a room needs a name")

    @property
    def empty(self) -> bool:
        return not (self.walls or self.rooms or self.router)

    def drawing(self) -> str:
        """The drawing as stored: short keys, centimetres of precision."""

        def flat(segments: Iterable[Segment]) -> list[list[float]]:
            return [[_cm(v) for v in (*s.a, *s.b)] for s in segments]

        return json.dumps(
            {
                "version": 1,
                "walls": flat(self.walls),
                "doors": flat(self.doors),
                "rooms": [{"name": r.name, "at": [_cm(v) for v in r.at]} for r in self.rooms],
                "router": None if self.router is None else [_cm(v) for v in self.router],
            },
            ensure_ascii=False,
        )


def _cm(value: float) -> float:
    return round(value, 2)


def _point(value: Any) -> Point:
    x, y = value
    return float(x), float(y)


def _segments(rows: Any) -> tuple[Segment, ...]:
    return tuple(Segment(_point(r[:2]), _point(r[2:])) for r in rows)


def from_drawing(
    plan_id: str, title: str, text: str, created_at: str, updated_at: str
) -> FloorPlan:
    """The plan of a stored drawing. ``ValueError`` when the text is not one."""
    try:
        data = json.loads(text)
        if data["version"] != 1:
            raise ValueError(f"unknown drawing version: {data['version']!r}")
        router = data.get("router")
        return FloorPlan(
            id=plan_id,
            title=title,
            walls=_segments(data["walls"]),
            doors=_segments(data["doors"]),
            rooms=tuple(RoomLabel(str(r["name"]), _point(r["at"])) for r in data["rooms"]),
            router=None if router is None else _point(router),
            created_at=created_at,
            updated_at=updated_at,
        )
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"not a floor plan: {exc}") from exc


# --- from a hand-drawn stroke to walls ------------------------------------------------------------


def snap(point: Point, step: float = GRID_M) -> Point:
    return round(point[0] / step) * step, round(point[1] / step) * step


def _off_line(p: Point, a: Point, b: Point) -> float:
    """How far ``p`` is from the stretch between ``a`` and ``b``."""
    return math.dist(p, _nearest_on(p, a, b))


def _nearest_on(p: Point, a: Point, b: Point) -> Point:
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dy * dy
    if size == 0:
        return a
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size))
    return a[0] + t * dx, a[1] + t * dy


def _corners(path: Sequence[Point]) -> list[Point]:
    """The few points that keep the shape of a stroke (Ramer-Douglas-Peucker)."""
    if len(path) < 3:
        return list(path)
    keep = {0, len(path) - 1}
    pending = [(0, len(path) - 1)]
    while pending:
        start, end = pending.pop()
        worst, far = 0, 0.0
        for index in range(start + 1, end):
            off = _off_line(path[index], path[start], path[end])
            if off > far:
                worst, far = index, off
        if far > _BEND_M:
            keep.add(worst)
            pending += [(start, worst), (worst, end)]
    return [path[i] for i in sorted(keep)]


def straighten(path: Sequence[Point]) -> list[Point]:
    """The walls someone meant with a stroke of the mouse: its corners, with nearly level lines
    made level and the ends on the grid. A stroke that comes back to its start closes."""
    corners = _corners(path)
    if len(corners) < 2:
        return []
    closed = len(corners) > 3 and math.dist(corners[0], corners[-1]) <= _CLOSE_M
    if closed:
        corners[-1] = corners[0]
    level = math.tan(math.radians(_STRAIGHT_DEG))
    for index in range(1, len(corners)):
        (ax, ay), (bx, by) = corners[index - 1], corners[index]
        dx, dy = abs(bx - ax), abs(by - ay)
        if dy <= dx * level:
            by = ay
        elif dx <= dy * level:
            bx = ax
        corners[index] = (bx, by)
    if closed:
        # The last side has to end where the first one starts: move the corner before it.
        (px, py), (sx, sy) = corners[-2], corners[0]
        ex, ey = corners[-1]
        if (ex, ey) != (sx, sy):
            corners[-2] = (px + sx - ex, py) if abs(ex - px) < abs(ey - py) else (px, py + sy - ey)
            corners[-1] = (sx, sy)
    found: list[Point] = []
    for corner in map(snap, corners):
        if not found or corner != found[-1]:
            found.append(corner)
    return found if len(found) > 1 else []


def settle(plan: FloorPlan, corners: Sequence[Point]) -> list[Point]:
    """New walls moved a little to meet the ones there are: beside one, onto it; ending near one,
    against it. A gap a hand leaves without noticing would join two rooms on the map."""
    points = [list(c) for c in corners]
    closed = len(points) > 2 and points[0] == points[-1]
    if closed:
        points[-1] = points[0]  # the same corner, not a copy of it
    for a, b in pairwise(points):
        for axis in (0, 1):
            if a[axis] == b[axis]:
                a[axis] = b[axis] = _wall_line(plan, axis, a, b)
    if not closed and len(points) > 1:
        for end, other in ((points[0], points[1]), (points[-1], points[-2])):
            _reach(plan, end, other)
    return [(p[0], p[1]) for p in points]


def _wall_line(plan: FloorPlan, axis: int, a: Sequence[float], b: Sequence[float]) -> float:
    """Where the wall beside the line from ``a`` to ``b`` is, or the line itself with none."""
    along = 1 - axis
    low, high = sorted((a[along], b[along]))
    best, near = a[axis], _MAGNET_M
    for wall in plan.walls:
        if wall.a[axis] != wall.b[axis]:
            continue
        start, end = sorted((wall.a[along], wall.b[along]))
        off = abs(wall.a[axis] - a[axis])
        if min(high, end) - max(low, start) > -_MAGNET_M and off <= near:
            best, near = wall.a[axis], off
    return best


def _reach(plan: FloorPlan, end: list[float], other: list[float]) -> None:
    here = (end[0], end[1])
    meets = [_nearest_on(here, w.a, w.b) for w in plan.walls]
    target = min(meets, key=lambda p: math.dist(p, here), default=None)
    if target is None or math.dist(target, here) > _MAGNET_M:
        return
    for axis in (0, 1):
        if end[axis] == other[axis]:
            other[axis] = target[axis]  # a level wall stays level
        end[axis] = target[axis]


def rectangle(a: Point, b: Point) -> list[Point]:
    """The four walls of a room from two opposite corners, back to the first."""
    (ax, ay), (bx, by) = snap(a), snap(b)
    if ax == bx or ay == by:
        return []
    return [(ax, ay), (bx, ay), (bx, by), (ax, by), (ax, ay)]


def with_walls(plan: FloorPlan, corners: Sequence[Point]) -> FloorPlan:
    """The plan with a wall between each corner and the next, except what was already wall."""
    walls = list(plan.walls)
    for a, b in pairwise(corners):
        new = Segment(a, b)
        if new.length > 0 and not any(_covers(old, new) for old in walls):
            walls = [old for old in walls if not _covers(new, old)]
            walls.append(new)
    return replace(plan, walls=tuple(walls))


def _covers(long: Segment, short: Segment) -> bool:
    return all(_off_line(p, long.a, long.b) < 0.01 for p in (short.a, short.b))


# --- doors, and what is under the pointer ---------------------------------------------------------


def door_at(plan: FloorPlan, point: Point, reach: float = 0.6) -> Segment | None:
    """A door on the wall nearest to ``point``, or ``None`` with no wall there."""
    near = min(plan.walls, key=lambda w: _off_line(point, w.a, w.b), default=None)
    if near is None or _off_line(point, near.a, near.b) > reach or near.length == 0:
        return None
    width = min(DOOR_M, near.length)
    center = math.dist(near.a, _nearest_on(point, near.a, near.b))
    start = max(0.0, min(near.length - width, center - width / 2))
    return Segment(_along(near, start), _along(near, start + width))


@dataclass(frozen=True, slots=True)
class Part:
    kind: str
    """``wall``, ``door``, ``room`` or ``router``."""
    index: int = 0


def part_at(plan: FloorPlan, point: Point, reach: float = 0.4) -> Part | None:
    """What is drawn at ``point``. A door comes before the wall it is on."""
    if plan.router is not None and math.dist(plan.router, point) <= reach:
        return Part("router")
    for index, room in enumerate(plan.rooms):
        # A name is wider than tall.
        if abs(room.at[0] - point[0]) <= 0.9 and abs(room.at[1] - point[1]) <= 0.35:
            return Part("room", index)
    for kind, segments in (("door", plan.doors), ("wall", plan.walls)):
        off = [_off_line(point, s.a, s.b) for s in segments]
        if off and min(off) <= reach:
            return Part(kind, off.index(min(off)))
    return None


def without(plan: FloorPlan, part: Part) -> FloorPlan:
    def rest[T](items: tuple[T, ...]) -> tuple[T, ...]:
        return items[: part.index] + items[part.index + 1 :]

    if part.kind == "router":
        return replace(plan, router=None)
    if part.kind == "room":
        return replace(plan, rooms=rest(plan.rooms))
    if part.kind == "door":
        return replace(plan, doors=rest(plan.doors))
    walls = rest(plan.walls)
    # A door without its wall would be a hole in the air.
    doors = tuple(d for d in plan.doors if any(_covers(w, d) for w in walls))
    return replace(plan, walls=walls, doors=doors)


def standing(plan: FloorPlan) -> list[Segment]:
    """The walls as they are seen: without the stretch each door takes."""
    found: list[Segment] = []
    for wall in plan.walls:
        size = wall.length
        gaps = sorted(
            sorted((math.dist(wall.a, d.a), math.dist(wall.a, d.b)))
            for d in plan.doors
            if _covers(wall, d)
        )
        done = 0.0
        for start, end in [*gaps, [size, size]]:
            if start - done > 0.01:
                found.append(Segment(_along(wall, done), _along(wall, start)))
            done = max(done, end)
    return found


def _along(wall: Segment, distance: float) -> Point:
    part = distance / wall.length
    return (
        wall.a[0] + (wall.b[0] - wall.a[0]) * part,
        wall.a[1] + (wall.b[1] - wall.a[1]) * part,
    )


def nearest_room(plan: FloorPlan, point: Point) -> str | None:
    """The closest name: for a plan whose walls do not close a room around ``point``."""
    best = min(plan.rooms, key=lambda r: math.dist(r.at, point), default=None)
    return best.name if best else None


def bounds(
    plan: FloorPlan, others: Iterable[Point] = ()
) -> tuple[float, float, float, float] | None:
    """``(left, top, right, bottom)`` of everything drawn, and of ``others``."""
    points = [p for w in plan.walls for p in (w.a, w.b)]
    points += [r.at for r in plan.rooms] + ([plan.router] if plan.router else []) + list(others)
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


__all__ = [
    "DOOR_M",
    "GRID_M",
    "MAX_NAME",
    "FloorPlan",
    "Part",
    "Point",
    "RoomLabel",
    "Segment",
    "bounds",
    "door_at",
    "from_drawing",
    "nearest_room",
    "part_at",
    "rectangle",
    "settle",
    "snap",
    "standing",
    "straighten",
    "with_walls",
    "without",
]
