"""Every way to change a floor plan. Each one takes a floor and gives another: undoing is going back
to the one there was, and nothing here knows about the screen.

Whatever is done, what comes out is **woven**: walls only meet at corners. A wall drawn across
another one cuts it in two, one that ends in the middle of another gives it a corner there, and two
in the same place are one. The doors stay on the stretch where they were.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import (
    OPENINGS,
    PARTS,
    SIZES,
    THICK,
    WIDTHS,
    Device,
    Dimension,
    Floor,
    FloorPlan,
    Mm,
    Note,
    Opening,
    Placed,
    Room,
    Thing,
    Wall,
)

Segment = tuple[Mm, Mm]

_ON = 1.0
"""In millimeters: a corner this close to a wall is on it. Rounding a slanted wall is never more."""
_BESIDE = [(x, y) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y]
_STRAIGHT_DEG = 14.0
"""A line closer than this to horizontal or vertical was meant to be."""
_BEND = 450
"""A stroke that strays less than this from a straight line is one."""
_CLOSE = 800
NEAR = 300
"""What a hand leaves between two walls without noticing."""


# --- one wall for each place ----------------------------------------------------------------------


class _Sketch:
    """A floor taken apart, to put pieces in and take them out."""

    def __init__(self, floor: Floor) -> None:
        self.floor = floor
        self.corners: dict[str, Mm] = dict(floor.corners)
        self.walls: dict[str, Wall] = {w.id: w for w in floor.walls}
        self.openings: dict[str, Opening] = {o.id: o for o in floor.openings}
        self._last: dict[str, int] = {}
        taken = floor.ids()
        for letter in ("c", "w", "o"):
            self._last[letter] = max(
                (int(i[1:]) for i in taken if i[:1] == letter and i[1:].isdecimal()), default=0
            )

    def new_id(self, letter: str) -> str:
        self._last[letter] += 1
        return f"{letter}{self._last[letter]}"

    def corner(self, at: Mm) -> str:
        """The corner there, or a new one."""
        for name, place in self.corners.items():
            if place == at:
                return name
        name = self.new_id("c")
        self.corners[name] = at
        return name

    def length(self, wall: Wall) -> float:
        return math.dist(self.corners[wall.a], self.corners[wall.b])

    def done(self) -> Floor:
        used = {c for w in self.walls.values() for c in (w.a, w.b)}
        return replace(
            self.floor,
            corners={k: v for k, v in self.corners.items() if k in used},
            walls=tuple(self.walls.values()),
            openings=tuple(o for o in self.openings.values() if o.wall in self.walls),
        )

    # --- openings -------------------------------------------------------------------------------

    def on(self, wall_id: str) -> list[Opening]:
        return [o for o in self.openings.values() if o.wall == wall_id]

    def settle(self, opening: Opening) -> None:
        """Back on its wall, and never wider than it."""
        size = int(self.length(self.walls[opening.wall]))
        width = max(1, min(opening.width, size))
        at = max(0, min(size - width, opening.at))
        self.openings[opening.id] = replace(opening, at=at, width=width)

    def turned(self, opening: Opening, size: int) -> Opening:
        """The same door on the same wall told from its other end."""
        return replace(
            opening, at=size - opening.at - opening.width, far_hinge=not opening.far_hinge,
            other_side=not opening.other_side,
        )  # fmt: skip


def woven(floor: Floor, fresh: Collection[str] | None = None) -> Floor:
    """The same drawing with every meeting of two walls made a corner. ``fresh``: the only walls
    that changed, when the rest was already in order."""
    sketch = _Sketch(floor)
    looking: set[str] | None = None if fresh is None else set(fresh)
    if _merge_corners(sketch):
        looking = None
    for _ in range(12):  # a cut rounds a corner, and that may put it on yet another wall
        _drop_repeated(sketch)
        cuts = _meetings(sketch, looking)
        if not cuts:
            break
        looking = {piece for wall_id, corners in cuts.items()
                   for piece in _cut(sketch, wall_id, corners)}  # fmt: skip
        if _merge_corners(sketch):
            looking = None
    _drop_repeated(sketch)
    return sketch.done()


def _merge_corners(sketch: _Sketch) -> bool:
    """One corner for each place; the older one stays. Two a millimeter apart are what rounding
    made of a single one. ``True`` when a wall had to move for that."""
    kept: dict[Mm, str] = {}
    same: dict[str, str] = {}
    pulled = False
    for name, at in sketch.corners.items():
        found = kept.get(at)
        if found is None:
            found = next(
                (kept[near] for dx, dy in _BESIDE if (near := (at[0] + dx, at[1] + dy)) in kept),
                None,
            )
            pulled = pulled or found is not None
        if found is None:
            kept[at] = found = name
        same[name] = found
    if len(kept) == len(sketch.corners):
        return False
    sketch.corners = {name: at for at, name in kept.items()}
    for wall in [*sketch.walls.values()]:
        a, b = same[wall.a], same[wall.b]
        if a == b:
            del sketch.walls[wall.id]
        elif (a, b) != (wall.a, wall.b):
            sketch.walls[wall.id] = replace(wall, a=a, b=b)
    return pulled


def _drop_repeated(sketch: _Sketch) -> None:
    kept: dict[frozenset[str], Wall] = {}
    for wall in [*sketch.walls.values()]:
        if wall.a == wall.b:
            del sketch.walls[wall.id]
            continue
        old = kept.setdefault(frozenset((wall.a, wall.b)), wall)
        if old is wall:
            continue
        for opening in sketch.on(wall.id):
            if old.a != wall.a:
                opening = sketch.turned(opening, round(sketch.length(wall)))
            sketch.openings[opening.id] = replace(opening, wall=old.id)
        del sketch.walls[wall.id]


def _meetings(sketch: _Sketch, fresh: Collection[str] | None) -> dict[str, list[str]]:
    """For each wall, the corners it has to be cut at."""
    cuts: dict[str, list[str]] = defaultdict(list)
    walls = [*sketch.walls.values()]
    boxes = []
    for wall in walls:
        (ax, ay), (bx, by) = sketch.corners[wall.a], sketch.corners[wall.b]
        boxes.append((min(ax, bx) - _ON, min(ay, by) - _ON, max(ax, bx) + _ON, max(ay, by) + _ON))
    crossings: list[tuple[Wall, Wall, Mm]] = []
    for i, one in enumerate(walls):
        left, top, right, bottom = boxes[i]
        new = fresh is None or one.id in fresh
        for j in range(i + 1, len(walls)):
            box = boxes[j]
            if box[0] > right or box[2] < left or box[1] > bottom or box[3] < top:
                continue
            two = walls[j]
            if not new and fresh is not None and two.id not in fresh:
                continue
            _meeting(sketch, one, two, cuts, crossings)
    for one, two, at in crossings:
        name = sketch.corner(at)
        for wall in (one, two):
            if name not in (wall.a, wall.b):
                cuts[wall.id].append(name)
    return cuts


def _meeting(
    sketch: _Sketch,
    one: Wall,
    two: Wall,
    cuts: dict[str, list[str]],
    crossings: list[tuple[Wall, Wall, Mm]],
) -> None:
    p, q = sketch.corners[one.a], sketch.corners[one.b]
    r, s = sketch.corners[two.a], sketch.corners[two.b]
    touching = bool({one.a, one.b} & {two.a, two.b})
    for corner, wall, (a, b) in (
        (one.a, two, (r, s)), (one.b, two, (r, s)), (two.a, one, (p, q)), (two.b, one, (p, q)),
    ):  # fmt: skip
        if corner in (wall.a, wall.b):
            continue
        at = sketch.corners[corner]
        if shapes.off_line(at, a, b) <= _ON:
            touching = True
            if math.dist(at, a) > _ON and math.dist(at, b) > _ON:
                cuts[wall.id].append(corner)
    if touching:
        return
    turn = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0])
    if turn == 0:
        return
    t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / turn
    u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / turn
    if 0 < t < 1 and 0 < u < 1:
        crossings.append(
            (one, two, (round(p[0] + t * (q[0] - p[0])), round(p[1] + t * (q[1] - p[1]))))
        )


def _cut(sketch: _Sketch, wall_id: str, corners: Sequence[str]) -> list[str]:
    """The wall in pieces, each opening on the one its middle is on. Gives their names."""
    wall = sketch.walls[wall_id]
    start = sketch.corners[wall.a]
    stops = sorted(set(corners), key=lambda c: math.dist(start, sketch.corners[c]))
    chain = [wall.a, *stops, wall.b]
    openings = sketch.on(wall_id)
    names, done = [], 0.0
    for index, (a, b) in enumerate(pairwise(chain)):
        if a == b:
            continue
        name = wall_id if index == 0 else sketch.new_id("w")
        piece = replace(wall, id=name, a=a, b=b)
        sketch.walls[name] = piece
        size = sketch.length(piece)
        for opening in openings:
            last = b == wall.b
            if done <= opening.middle < done + size or (last and opening.middle >= done + size):
                sketch.settle(replace(opening, wall=name, at=round(opening.at - done)))
        done += size
        names.append(name)
    return names


# --- names, routers and beds go along with their room ---------------------------------------------


def _same_face(old: shapes.Face, faces: Sequence[shapes.Face]) -> shapes.Face | None:
    """The place that is still the one it was: the one with most of its walls."""
    walls, corners = set(old.walls), set(old.corners)

    def alike(face: shapes.Face) -> tuple[int, int]:
        return len(walls & set(face.walls)), len(corners & set(face.corners))

    best = max(faces, key=alike, default=None)
    return best if best is not None and sum(alike(best)) > 1 else None


def _box(polygon: shapes.Polygon) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def carrier(old: Floor, new: Floor) -> Callable[[Sequence[float]], tuple[float, float]]:
    """Where each place of ``old`` is in ``new``: at the same part of its room, when the walls of
    the room moved; beside the same corner, out of any room."""
    if old.corners == new.corners and old.walls == new.walls:
        return lambda p: (p[0], p[1])
    faces = shapes.shape(new).faces
    shared = [c for c in old.corners if c in new.corners]
    known: dict[tuple[str, ...], shapes.Face | None] = {}

    def moved(p: Sequence[float]) -> tuple[float, float]:
        face = shapes.face_at(old, p)
        if face is not None:
            if face.corners not in known:
                known[face.corners] = _same_face(face, faces)
            now = known[face.corners]
            if now is None:
                return p[0], p[1]
            (x, y, w, h), (nx, ny, nw, nh) = _box(face.outline), _box(now.outline)
            return nx + (p[0] - x) * nw / (w or 1), ny + (p[1] - y) * nh / (h or 1)
        near = min(shared, key=lambda c: math.dist(old.corners[c], p), default=None)
        if near is None or math.dist(old.corners[near], p) > 3000:
            return p[0], p[1]
        (ax, ay), (bx, by) = old.corners[near], new.corners[near]
        return p[0] + bx - ax, p[1] + by - ay

    return moved


def _round(p: Sequence[float]) -> Mm:
    return round(p[0]), round(p[1])


def _carried(old: Floor, new: Floor, but: Collection[str] = ()) -> Floor:
    """What stands in the rooms, moved along with them. ``but``: what already moved by itself."""
    if old.corners == new.corners:
        return _named(old, new)
    where = carrier(old, new)

    def at(part: Any) -> Any:
        return part if part.id in but else replace(part, at=_round(where(part.at)))

    return _named(old, replace(
        new,
        devices=tuple(at(d) for d in new.devices),
        things=tuple(at(t) for t in new.things),
        notes=tuple(at(n) for n in new.notes),
        rooms=tuple(
            replace(r, inside=_round(where(r.inside)),
                    label=None if r.label is None else _round(where(r.label)))
            for r in new.rooms
        ),
        dimensions=tuple(
            replace(d, a=_round(where(d.a)), b=_round(where(d.b))) for d in new.dimensions
        ),
    ))  # fmt: skip


def _named(old: Floor, new: Floor) -> Floor:
    """Each name still in its room, even when a wall passed over where it was written."""
    if not new.rooms:
        return new
    faces = shapes.shape(new).faces
    rooms = []
    for room in new.rooms:
        before = next((r for r in old.rooms if r.id == room.id), None)
        face = None if before is None else shapes.face_of(old, before)
        now = None if face is None else _same_face(face, faces)
        if now is not None and not now.has(room.inside):
            room = replace(room, inside=_round(now.middle), label=None)
        elif now is not None and room.label is not None and not now.has(room.label):
            room = replace(room, label=None)
        rooms.append(room)
    return replace(new, rooms=tuple(rooms))


def redrawn(old: Floor, new: Floor) -> frozenset[str]:
    """What looks different when one becomes the other: the parts that changed, and the walls that
    meet a wall that did, whose ends are cut in another way."""
    corners = {
        c for c in {**old.corners, **new.corners} if old.corners.get(c) != new.corners.get(c)
    }
    before, after = {w.id: w for w in old.walls}, {w.id: w for w in new.walls}
    walls = {w for w in {**before, **after} if before.get(w) != after.get(w)}
    every = [*old.walls, *new.walls]
    if corners or walls:
        walls |= {w.id for w in every if w.a in corners or w.b in corners}
        corners |= {c for w in every if w.id in walls for c in (w.a, w.b)}
        walls |= {w.id for w in every if w.a in corners or w.b in corners}
    found = corners | walls | {o.id for f in (old, new) for o in f.openings if o.wall in walls}
    for group in ("openings", *PARTS):
        first = {p.id: p for p in getattr(old, group)}
        last = {p.id: p for p in getattr(new, group)}
        found |= {name for name in {**first, **last} if first.get(name) != last.get(name)}
    return frozenset(found)


# --- new walls ------------------------------------------------------------------------------------


def with_walls(floor: Floor, path: Sequence[Mm], thick: int = THICK, material: str = "") -> Floor:
    """The floor with a wall between each point and the next."""
    sketch = _Sketch(floor)
    fresh = []
    for a, b in pairwise(path):
        if a == b:
            continue
        wall = Wall(sketch.new_id("w"), sketch.corner(a), sketch.corner(b), thick, material)
        sketch.walls[wall.id] = wall
        fresh.append(wall.id)
    return _named(floor, woven(sketch.done(), fresh)) if fresh else floor


def rectangle(a: Mm, b: Mm) -> list[Mm]:
    """The four walls of a room from two opposite corners, back to the first."""
    if a[0] == b[0] or a[1] == b[1]:
        return []
    return [a, (b[0], a[1]), b, (a[0], b[1]), a]


def with_room(floor: Floor, inside: Mm, name: str) -> Floor:
    """The name of the place where ``inside`` is: a new one, or in the place of the old."""
    name = " ".join(name.split())
    face = shapes.face_at(floor, inside)
    here = [r for r in floor.rooms if face is not None and face.has(r.inside)]
    if not name:
        return replace(floor, rooms=tuple(r for r in floor.rooms if r not in here))
    if here:
        return replace(floor, rooms=tuple(
            replace(r, name=name) if r is here[0] else r for r in floor.rooms if r not in here[1:]
        ))  # fmt: skip
    return replace(floor, rooms=(*floor.rooms, Room(floor.new_id("r"), name, inside)))


def with_finish(floor: Floor, inside: Mm, finish: str, name: str) -> Floor:
    """What covers the floor of the place where ``inside`` is. It belongs to the name of the room,
    so a place without one gets ``name``."""
    room = shapes.room_at(floor, inside)
    if room is None:
        if not finish or shapes.face_at(floor, inside) is None:
            return floor
        floor = with_room(floor, inside, name)
        room = floor.rooms[-1]
    return replace(floor, rooms=tuple(
        replace(r, finish=finish) if r.id == room.id else r for r in floor.rooms
    ))  # fmt: skip


def from_loose(
    walls: Sequence[Segment],
    doors: Sequence[Segment],
    rooms: Sequence[tuple[str, Mm]],
    router: Mm | None,
) -> Floor:
    """A drawing of the first version: loose lines that only seemed to touch."""
    sketch = _Sketch(Floor(id="f1"))
    for a, b in walls:
        if a != b:
            name = sketch.new_id("w")
            sketch.walls[name] = Wall(name, sketch.corner(a), sketch.corner(b))
    floor = woven(sketch.done())
    openings = []
    for number, (a, b) in enumerate(doors, 1):
        middle = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        near = min(floor.walls, key=lambda w: shapes.off_line(middle, *floor.ends(w)), default=None)
        width = round(math.dist(a, b))
        if near is None or width < 1 or shapes.off_line(middle, *floor.ends(near)) > 50:
            continue
        p, q = floor.ends(near)
        same = (q[0] - p[0]) * (b[0] - a[0]) + (q[1] - p[1]) * (b[1] - a[1]) >= 0
        size = int(floor.length(near))
        width = min(width, size)
        at = round(math.dist(p, shapes.nearest_on(middle, p, q)) - width / 2)
        openings.append(Opening(f"o{number}", near.id, "door", max(0, min(size - width, at)), width,
                                far_hinge=not same, other_side=not same))  # fmt: skip
    return replace(
        floor,
        openings=tuple(openings),
        rooms=tuple(Room(f"r{i}", name, at, at) for i, (name, at) in enumerate(rooms, 1)),
        devices=() if router is None else (Device("d1", "router", router),),
    )


# --- from a hand-drawn stroke to walls ------------------------------------------------------------


def snap(p: Sequence[float], step: int) -> Mm:
    return round(p[0] / step) * step, round(p[1] / step) * step


def _bends(path: Sequence[Sequence[float]]) -> list[tuple[float, float]]:
    """The few points that keep the shape of a stroke (Ramer-Douglas-Peucker)."""
    points = [(float(p[0]), float(p[1])) for p in path]
    if len(points) < 3:
        return points
    keep = {0, len(points) - 1}
    pending = [(0, len(points) - 1)]
    while pending:
        start, end = pending.pop()
        worst, far = 0, 0.0
        for index in range(start + 1, end):
            off = shapes.off_line(points[index], points[start], points[end])
            if off > far:
                worst, far = index, off
        if far > _BEND:
            keep.add(worst)
            pending += [(start, worst), (worst, end)]
    return [points[i] for i in sorted(keep)]


def straighten(path: Sequence[Sequence[float]], step: int = 50) -> list[Mm]:
    """The walls someone meant with a stroke of the mouse: its corners, with nearly level lines
    made level and the ends on the grid. A stroke that comes back to its start closes."""
    corners = _bends(path)
    if len(corners) < 2:
        return []
    closed = len(corners) > 3 and math.dist(corners[0], corners[-1]) <= _CLOSE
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
    found: list[Mm] = []
    for corner in corners:
        at = snap(corner, step)
        if not found or at != found[-1]:
            found.append(at)
    return found if len(found) > 1 else []


def settle(floor: Floor, path: Sequence[Mm], near: int = NEAR) -> list[Mm]:
    """New walls moved a little to meet the ones there are: beside one, onto it; ending near one,
    against it. A gap a hand leaves without noticing would join two rooms on the map."""
    points = [list(p) for p in path]
    closed = len(points) > 2 and points[0] == points[-1]
    if closed:
        points[-1] = points[0]  # the same corner, not a copy of it
    segments = [floor.ends(w) for w in floor.walls]
    for a, b in pairwise(points):
        for axis in (0, 1):
            if a[axis] == b[axis]:
                a[axis] = b[axis] = _line_beside(segments, axis, a, b, near)
    if not closed and len(points) > 1:
        for end, other in ((points[0], points[1]), (points[-1], points[-2])):
            _reach(segments, end, other, near)
    return [(p[0], p[1]) for p in points]


def _line_beside(
    walls: Sequence[Segment], axis: int, a: Sequence[int], b: Sequence[int], near: int
) -> int:
    """Where the wall beside the line from ``a`` to ``b`` is, or the line itself with none."""
    along = 1 - axis
    low, high = sorted((a[along], b[along]))
    best, least = a[axis], near
    for p, q in walls:
        if p[axis] != q[axis]:
            continue
        start, end = sorted((p[along], q[along]))
        off = abs(p[axis] - a[axis])
        if min(high, end) - max(low, start) > -near and off <= least:
            best, least = p[axis], off
    return best


def _reach(walls: Sequence[Segment], end: list[int], other: list[int], near: int) -> None:
    meets = [_round(shapes.nearest_on(end, p, q)) for p, q in walls]
    target = min(meets, key=lambda m: math.dist(m, end), default=None)
    if target is None or math.dist(target, end) > near:
        return
    for axis in (0, 1):
        if end[axis] == other[axis]:
            other[axis] = target[axis]  # a level wall stays level
        end[axis] = target[axis]


# --- moving ---------------------------------------------------------------------------------------


def _kept_openings(
    old: Floor, corners: Mapping[str, Mm], walls: Iterable[Wall]
) -> dict[str, Opening]:
    """The doors of walls that stretched: as far as they were from the end that did not move."""
    found = {}
    sizes = {w.id: (old.length(w), math.dist(corners[w.a], corners[w.b])) for w in walls}
    ends = {w.id: w for w in walls}
    for opening in old.openings:
        before, now = sizes[opening.wall]
        wall = ends[opening.wall]
        at: float = opening.at
        if abs(now - before) > 0.01:
            a_moved = corners[wall.a] != old.corners[wall.a]
            b_moved = corners[wall.b] != old.corners[wall.b]
            if a_moved and not b_moved:
                at = now - (before - opening.at)
            elif a_moved and b_moved:
                at = opening.middle * now / (before or 1) - opening.width / 2
        size = max(1, int(now))
        width = min(opening.width, size)
        found[opening.id] = replace(opening, width=width, at=max(0, min(size - width, round(at))))
    return found


def with_corners(floor: Floor, places: Mapping[str, Mm], *, weave: bool = True,
                 but: Collection[str] = ()) -> Floor:  # fmt: skip
    """The corners in new places, with the walls that end there, their doors, and what is in the
    rooms they close. Without ``weave`` it is only to look at, while the hand is still moving."""
    corners = {k: places.get(k, v) for k, v in floor.corners.items()}
    if corners == dict(floor.corners):
        return floor
    openings = _kept_openings(floor, corners, floor.walls)
    moved = replace(floor, corners=corners, openings=tuple(openings[o.id] for o in floor.openings))
    moved = _carried(floor, moved, but)
    if not weave:
        return moved
    touched = {w.id for w in floor.walls if places.keys() & {w.a, w.b}}
    return _named(moved, woven(moved, touched))


def moved(
    floor: Floor, ids: Collection[str], dx: int, dy: int, *, loose: bool = False,
    weave: bool = True,
) -> Floor:  # fmt: skip
    """The parts chosen, somewhere else. The walls beside a wall come along and stretch; ``loose``
    lets it go alone."""
    if not dx and not dy:
        return floor
    chosen = [w for w in floor.walls if w.id in ids]
    by_hand = {p.id for group in PARTS for p in getattr(floor, group) if p.id in ids}

    def shift(at: Mm) -> Mm:
        return at[0] + dx, at[1] + dy

    result = replace(
        floor,
        devices=tuple(replace(d, at=shift(d.at)) if d.id in ids else d for d in floor.devices),
        things=tuple(replace(t, at=shift(t.at)) if t.id in ids else t for t in floor.things),
        notes=tuple(replace(n, at=shift(n.at)) if n.id in ids else n for n in floor.notes),
        rooms=tuple(replace(r, label=shift(r.at)) if r.id in ids else r for r in floor.rooms),
        dimensions=tuple(
            replace(d, a=shift(d.a), b=shift(d.b)) if d.id in ids else d for d in floor.dimensions
        ),
    )
    corners = {c for w in chosen for c in (w.a, w.b)} | (set(ids) & set(floor.corners))
    if not corners:
        return result
    if loose and chosen:
        return _apart(result, chosen, dx, dy, weave=weave)
    return with_corners(
        result, {c: shift(floor.corners[c]) for c in corners}, weave=weave, but=by_hand
    )


def _apart(floor: Floor, chosen: Sequence[Wall], dx: int, dy: int, *, weave: bool) -> Floor:
    """The walls chosen leave their corners to whoever else is there."""
    sketch = _Sketch(floor)
    names: dict[str, str] = {}
    for wall in chosen:
        ends = []
        for corner in (wall.a, wall.b):
            if corner not in names:
                at = floor.corners[corner]
                names[corner] = sketch.new_id("c")
                sketch.corners[names[corner]] = (at[0] + dx, at[1] + dy)
            ends.append(names[corner])
        sketch.walls[wall.id] = replace(wall, a=ends[0], b=ends[1])
    alone = sketch.done()
    return _named(floor, woven(alone, {w.id for w in chosen})) if weave else alone


# --- exact measures -------------------------------------------------------------------------------


def shown(value: float) -> int:
    """A length as it is written: the nearest millimeter."""
    return math.floor(value + 0.5)


def _level_set(floor: Floor, start: str, way: shapes.Vector, fixed: str) -> set[str]:
    """The corners that have to go along when ``start`` moves in the direction ``way``: the ones on
    the other end of every wall that cannot stretch that way."""
    found, pending = {start}, [start]
    while pending:
        here = pending.pop()
        for wall in floor.walls:
            if here not in (wall.a, wall.b):
                continue
            other = wall.b if wall.a == here else wall.a
            to = shapes.direction(floor.corners[here], floor.corners[other])
            if other not in found and abs(to[0] * way[1] - to[1] * way[0]) > 0.02:
                found.add(other)
                pending.append(other)
    return {start} if fixed in found else found


def with_length(
    floor: Floor, wall_ids: Sequence[str], length: int, *, measure: str = "axis", end: str = "b",
    push: bool = True, now: float | None = None, moving: str | None = None,
) -> Floor:  # fmt: skip
    """A wall, or several in the same line, with the length asked for: exactly that. ``now``: the
    length it has, when it was read from the drawing (``plan_shapes.sides``). ``end`` is the one
    that moves, or ``moving``, by the name of its corner; the walls there go along. ``push``: so
    does everything beyond it, and no other room changes its size; without it, the next room gives
    or takes the difference."""
    walls = [w for w in floor.walls if w.id in wall_ids]
    if not walls or length < 1:
        return floor
    run = _in_line(floor, walls)
    if run is None:
        return floor
    first, last = run
    if now is None:
        now = line_length(floor, wall_ids, measure)
    if moving is None or moving not in run:
        moving = last if end == "b" else first
    fixed = first if moving == last else last
    p, q = floor.corners[fixed], floor.corners[moving]
    way = shapes.direction(p, q)
    wanted = math.dist(p, q) + length - now
    if wanted < 1:
        return floor
    ideal = p[0] + way[0] * wanted, p[1] + way[1] * wanted
    around = [(x, y) for x in {math.floor(ideal[0]), math.ceil(ideal[0])}
              for y in {math.floor(ideal[1]), math.ceil(ideal[1])}]  # fmt: skip
    gap = now - math.dist(p, q)
    place = min(around, key=lambda c: (
        shown(math.dist(p, c) + gap) != length, abs(math.dist(p, c) - wanted), math.dist(c, ideal)
    ))  # fmt: skip
    dx, dy = place[0] - q[0], place[1] - q[1]
    if push:
        beyond = {
            c for c, at in floor.corners.items()
            if (at[0] - q[0]) * way[0] + (at[1] - q[1]) * way[1] >= -1
        } - {fixed}  # fmt: skip
        beyond |= _level_set(floor, moving, way, fixed)
    else:
        beyond = _level_set(floor, moving, way, fixed)
    return with_corners(
        floor, {c: (floor.corners[c][0] + dx, floor.corners[c][1] + dy) for c in beyond}
    )


def closed_loop(floor: Floor, path: Sequence[str]) -> Floor:
    """A row of walls that ends near where it began, closed by giving each corner its part of the
    difference: what a tape and a home a little out of square always leave."""
    places = [floor.corners[c] for c in path if c in floor.corners]
    if len(places) != len(path) or len(path) < 3:
        return floor
    (ax, ay), (bx, by) = places[0], places[-1]
    last = len(path) - 1
    return with_corners(floor, {
        name: (at[0] + round((ax - bx) * i / last), at[1] + round((ay - by) * i / last))
        for i, (name, at) in enumerate(zip(path, places, strict=True))
    })  # fmt: skip


def between(floor: Floor, a: Sequence[float], b: Sequence[float]) -> list[str]:
    """The walls on the line from ``a`` to ``b``."""
    return [w.id for w in floor.walls
            if all(shapes.off_line(p, a, b) <= _ON + 0.5 for p in floor.ends(w))]  # fmt: skip


def reaching(
    floor: Floor, start: Mm, toward: Sequence[float], size: int, measure: str = "inside"
) -> Mm:
    """Where a wall that leaves ``start`` has to end for a tape to read ``size``. From a wall the
    tape starts at its face, and what ends against another goes on to the middle of it."""
    way = shapes.direction(start, toward)

    def across(p: Sequence[float], more: float) -> list[Wall]:
        """The walls that cross the line there, and not the ones along it."""
        found = []
        for wall in floor.walls:
            a, b = floor.ends(wall)
            along = shapes.direction(a, b)
            if abs(along[0] * way[1] - along[1] * way[0]) > 0.1 and shapes.off_line(
                p, a, b
            ) <= more + (wall.thick / 2 if more > _ON else 0):
                found.append(wall)
        return found

    sign = {"inside": 1, "outside": -1}.get(measure, 0)
    here = max((w.thick for w in across(start, _ON)), default=0)
    far = size + sign * here / 2
    end = start[0] + way[0] * far, start[1] + way[1] * far
    if sign:
        for wall in across(end, 2 * _ON):
            a, b = floor.ends(wall)
            turn = way[0] * (b[1] - a[1]) - way[1] * (b[0] - a[0])
            meets = ((a[0] - start[0]) * (b[1] - a[1]) - (a[1] - start[1]) * (b[0] - a[0])) / turn
            if abs(meets - far) <= wall.thick / 2 + 2 * _ON:
                return _round((start[0] + way[0] * meets, start[1] + way[1] * meets))
    around = [(x, y) for x in {math.floor(end[0]), math.ceil(end[0])}
              for y in {math.floor(end[1]), math.ceil(end[1])}]  # fmt: skip
    return min(around, key=lambda c: (
        shown(math.dist(start, c) - sign * here / 2) != size, math.dist(c, end)
    ))  # fmt: skip


def against_wall(floor: Floor, size: Mm, p: Sequence[float], reach: float) -> tuple[Mm, int] | None:
    """Where furniture this big goes to have its back to the wall beside ``p``, and how much it
    turns."""
    best: tuple[float, Mm, int] | None = None
    for wall in floor.walls:
        a, b = floor.ends(wall)
        foot = shapes.nearest_on(p, a, b)
        off = math.dist(p, foot)
        face = off - wall.thick / 2
        if off < 1 or abs(face - size[1] / 2) > reach or (best is not None and face > best[0]):
            continue
        way = (p[0] - foot[0]) / off, (p[1] - foot[1]) / off
        along = shapes.direction(a, b)
        if abs(way[0] * along[0] + way[1] * along[1]) > 0.05:
            continue  # past the end of the wall
        far = (wall.thick + size[1]) / 2
        angle = round(math.degrees(math.atan2(-way[0], way[1]))) % 360
        best = face, _round((foot[0] + way[0] * far, foot[1] + way[1] * far)), angle
    return None if best is None else (best[1], best[2])


def _in_line(floor: Floor, walls: Sequence[Wall]) -> tuple[str, str] | None:
    """The two extremes of walls that go on in one line, the first of them where ``a`` of the first
    wall looks to; ``None`` when they do not."""
    if len(walls) == 1:
        return walls[0].a, walls[0].b
    run = shapes.run_of(floor, walls[0])
    names = [w.id for w in run]
    places = sorted(names.index(w.id) for w in walls if w.id in names)
    if len(places) != len(walls) or places[-1] - places[0] != len(places) - 1:
        return None
    part = run[places[0] : places[-1] + 1]
    ends = [c for w in part for c in (w.a, w.b)]
    lone = [c for c in dict.fromkeys(ends) if ends.count(c) == 1]
    if len(lone) != 2:
        return None
    return (lone[0], lone[1]) if lone[0] in (part[0].a, part[0].b) else (lone[1], lone[0])


def line_length(floor: Floor, wall_ids: Sequence[str], measure: str = "axis") -> float:
    """Of a wall, or of several that go on in one line, as the person measures it."""
    walls = [w for w in floor.walls if w.id in wall_ids]
    if len(walls) == 1:
        return shapes.clear_length(floor, walls[0], measure)
    run = _in_line(floor, walls) if walls else None
    if run is None:
        return 0.0
    total = math.dist(floor.corners[run[0]], floor.corners[run[1]])
    if measure == "axis":
        return total
    past = 0.0
    for wall in walls:
        if {wall.a, wall.b} & set(run):
            past += _end_gap(floor, wall, run, measure)
    return total + past


def _end_gap(floor: Floor, wall: Wall, run: tuple[str, str], measure: str) -> float:
    """What the thickness of the walls at the end of a line takes from it, or adds."""
    gap = 0.0
    for corner in {wall.a, wall.b} & set(run):
        thick = max((w.thick for w in floor.walls if corner in (w.a, w.b) and w.id != wall.id),
                    default=0)  # fmt: skip
        gap += thick / 2 if measure == "outside" else -thick / 2
    return gap


def with_angle(floor: Floor, wall_id: str, degrees: float, *, end: str = "b") -> Floor:
    """The wall turned around its other end. The angle is as on a protractor: up is 90."""
    wall = floor.wall(wall_id)
    if wall is None:
        return floor
    fixed, moving = (wall.a, wall.b) if end == "b" else (wall.b, wall.a)
    p, size = floor.corners[fixed], floor.length(wall)
    turn = math.radians(degrees)
    way = (math.cos(turn), -math.sin(turn))
    if end != "b":
        way = -way[0], -way[1]  # told from ``a`` to ``b`` all the same
    return with_corners(floor, {moving: _round((p[0] + way[0] * size, p[1] + way[1] * size))})


def angle_of(floor: Floor, wall: Wall) -> float:
    (ax, ay), (bx, by) = floor.ends(wall)
    return round(math.degrees(math.atan2(ay - by, bx - ax)) % 360, 1) % 360


def scaled(plan: FloorPlan, factor: float) -> FloorPlan:
    """A plan drawn by eye brought to its real size. Walls keep their thickness, and doors and
    beds their size: those were right already."""

    def grown(at: Sequence[float]) -> Mm:
        return _round((at[0] * factor, at[1] * factor))

    def one(floor: Floor) -> Floor:
        corners = {k: grown(v) for k, v in floor.corners.items()}
        lengths = {w.id: math.dist(corners[w.a], corners[w.b]) for w in floor.walls}
        openings = []
        for o in floor.openings:
            size = max(1, int(lengths[o.wall]))
            width = min(o.width, size)
            at = round(o.middle * factor - width / 2)
            openings.append(replace(o, width=width, at=max(0, min(size - width, at))))
        return woven(replace(
            floor, corners=corners, openings=tuple(openings),
            rooms=tuple(replace(r, inside=grown(r.inside),
                                label=None if r.label is None else grown(r.label))
                        for r in floor.rooms),
            devices=tuple(
                replace(d, at=grown(d.at),
                        before=tuple(replace(s, at=grown(s.at)) for s in d.before))
                for d in floor.devices
            ),
            things=tuple(replace(t, at=grown(t.at)) for t in floor.things),
            notes=tuple(replace(n, at=grown(n.at)) for n in floor.notes),
            dimensions=tuple(replace(d, a=grown(d.a), b=grown(d.b), off=round(d.off * factor))
                             for d in floor.dimensions),
        ))  # fmt: skip

    return replace(plan, floors=tuple(one(f) for f in plan.floors))


# --- the properties of what is chosen -------------------------------------------------------------


def changed(floor: Floor, ids: Collection[str], **values: object) -> Floor:
    """The same field of every part chosen that has it."""
    data: Any = values

    def each(parts: Iterable[Any]) -> tuple[Any, ...]:
        fields = list(values)
        return tuple(
            replace(p, **data) if p.id in ids and all(hasattr(p, f) for f in fields) else p
            for p in parts
        )

    result = replace(floor, **{group: each(getattr(floor, group)) for group in PARTS})  # type: ignore[arg-type]
    sketch = _Sketch(result)
    for opening in result.openings:
        if opening.id in ids:
            sketch.settle(opening)
    return sketch.done() if any(o.id in ids for o in result.openings) else result


def with_opening(floor: Floor, wall_id: str, kind: str, at: float, width: int = 0) -> Floor:
    """A door or a window with its middle at ``at`` from the start of the wall."""
    wall = floor.wall(wall_id)
    if wall is None or kind not in OPENINGS:
        return floor
    size = int(floor.length(wall))
    width = min(width or WIDTHS[kind], size)
    if width < 1:
        return floor
    start = max(0, min(size - width, round(at - width / 2)))
    opening = Opening(floor.new_id("o"), wall_id, kind, start, width)
    return replace(floor, openings=(*floor.openings, opening))


def opening_to(floor: Floor, opening_id: str, p: Sequence[float], step: int = 1) -> Floor:
    """A door dragged along its wall, or to another one that is under the pointer."""
    opening = next((o for o in floor.openings if o.id == opening_id), None)
    if opening is None or not floor.walls:
        return floor
    wall = min(floor.walls, key=lambda w: (
        round(max(0.0, shapes.off_line(p, *floor.ends(w)) - w.thick / 2)), w.id != opening.wall
    ))  # fmt: skip
    a, b = floor.ends(wall)
    size = int(floor.length(wall))
    width = min(opening.width, size)
    at = math.dist(a, shapes.nearest_on(p, a, b)) - width / 2
    start = max(0, min(size - width, round(at / step) * step))
    done = replace(opening, wall=wall.id, at=start, width=width)
    return replace(floor, openings=tuple(done if o.id == opening_id else o for o in floor.openings))


def with_device(floor: Floor, kind: str, at: Mm, name: str = "") -> Floor:
    return replace(floor, devices=(*floor.devices, Device(floor.new_id("d"), kind, at, name)))


def with_thing(floor: Floor, kind: str, at: Mm, angle: int = 0, color: str = "") -> Floor:
    size = SIZES.get(kind, (600, 600))
    thing = Thing(floor.new_id("t"), kind, at, size, angle % 360, color)
    return replace(floor, things=(*floor.things, thing))


def with_note(floor: Floor, text: str, at: Mm) -> Floor:
    return replace(floor, notes=(*floor.notes, Note(floor.new_id("n"), text.strip(), at)))


def with_dimension(floor: Floor, a: Mm, b: Mm, off: int = 0) -> Floor:
    if a == b:
        return floor
    return replace(floor, dimensions=(*floor.dimensions, Dimension(floor.new_id("m"), a, b, off)))


# --- taking out, cutting and joining --------------------------------------------------------------


def _only(floor: Floor, wanted: Callable[[str], bool]) -> Floor:
    """Without the loose parts whose names are not wanted."""
    return replace(
        floor,
        rooms=tuple(r for r in floor.rooms if wanted(r.id)),
        devices=tuple(d for d in floor.devices if wanted(d.id)),
        things=tuple(t for t in floor.things if wanted(t.id)),
        notes=tuple(n for n in floor.notes if wanted(n.id)),
        dimensions=tuple(d for d in floor.dimensions if wanted(d.id)),
    )


def without(floor: Floor, ids: Collection[str]) -> Floor:
    """The floor without these parts. A door goes with its wall. Where the wall that was taken out
    had cut another in two, that one is whole again, and of two rooms that became one the name that
    stays is that of the bigger."""
    gone = [w for w in floor.walls if w.id in ids]
    lost = {w.id for w in gone}
    left = _only(
        replace(
            floor,
            walls=tuple(w for w in floor.walls if w.id not in lost),
            openings=tuple(o for o in floor.openings if o.id not in ids and o.wall not in lost),
        ),
        lambda name: name not in ids,
    )
    if not gone:
        return left
    left = _healed(left, {c for w in gone for c in (w.a, w.b)})
    sizes = {r.id: f.area for r in floor.rooms if (f := shapes.face_of(floor, r)) is not None}
    extra = set()
    for face in shapes.shape(left).faces:
        names = [r for r in left.rooms if face.has(r.inside)]
        names.sort(key=lambda r: -sizes.get(r.id, 0.0))
        extra |= {r.id for r in names[1:] if r.id in sizes}
    return replace(left, rooms=tuple(r for r in left.rooms if r.id not in extra))


def _healed(floor: Floor, corners: Collection[str]) -> Floor:
    """Two stretches of the same wall that nothing separates any more are one again."""
    sketch = _Sketch(floor)
    for corner in corners:
        if corner in sketch.corners:
            _join_at(sketch, corner)
    return sketch.done()


def _join_at(sketch: _Sketch, corner: str, *, alike: bool = True) -> bool:
    here = [w for w in sketch.walls.values() if corner in (w.a, w.b)]
    if len(here) != 2:
        return False
    one, two = here
    if alike and (one.thick, one.material) != (two.thick, two.material):
        return False
    start = one.a if one.b == corner else one.b
    end = two.a if two.b == corner else two.b
    if (
        start == end
        or shapes.off_line(sketch.corners[corner], sketch.corners[start], sketch.corners[end]) > _ON
    ):
        return False
    size_one, size_two = sketch.length(one), sketch.length(two)
    keep = one if size_one >= size_two else two
    openings = []
    for wall, size, turned, offset in (
        (one, size_one, one.a != start, 0.0), (two, size_two, two.a != corner, size_one),
    ):  # fmt: skip
        for opening in sketch.on(wall.id):
            if turned:
                opening = sketch.turned(opening, round(size))
            openings.append(replace(opening, wall=keep.id, at=round(opening.at + offset)))
    for wall in here:
        del sketch.walls[wall.id]
    sketch.walls[keep.id] = replace(keep, a=start, b=end)
    for opening in openings:
        sketch.settle(opening)
    return True


def joined(floor: Floor, ids: Collection[str]) -> Floor:
    """Walls that go on in the same line, made one."""
    sketch = _Sketch(floor)
    chosen = [w for w in floor.walls if w.id in ids]
    shared = [c for c in floor.corners if sum(c in (w.a, w.b) for w in chosen) == 2]
    for corner in shared:
        _join_at(sketch, corner, alike=False)
    return sketch.done()


def joined_all(floor: Floor) -> Floor:
    """Without the corners where nothing turns nor meets."""
    return _healed(floor, tuple(floor.corners))


def split(floor: Floor, wall_id: str, at: float) -> Floor:
    """A wall in two, with a corner that can be moved."""
    wall = floor.wall(wall_id)
    if wall is None:
        return floor
    a, b = floor.ends(wall)
    size = floor.length(wall)
    if not 1 < at < size - 1:
        return floor
    way = shapes.direction(a, b)
    sketch = _Sketch(floor)
    name = sketch.new_id("c")
    sketch.corners[name] = _round((a[0] + way[0] * at, a[1] + way[1] * at))
    pieces = _cut(sketch, wall_id, [name])
    return woven(sketch.done(), pieces)  # rounding a slanted one may take it over a corner


# --- copying, turning and mirroring ---------------------------------------------------------------


def taken(floor: Floor, ids: Collection[str]) -> Floor:
    """Only these parts, as a floor of their own: what goes to the clipboard. With the walls go
    their doors."""
    walls = tuple(w for w in floor.walls if w.id in ids)
    names = {w.id for w in walls}
    return _only(
        replace(
            floor,
            id="copy",
            corners={c: floor.corners[c] for w in walls for c in (w.a, w.b)},
            walls=walls,
            openings=tuple(o for o in floor.openings if o.wall in names),
        ),
        lambda name: name in ids,
    )


def room_parts(floor: Floor, room_id: str) -> set[str]:
    """A room with everything in it: its walls, its name and what stands there."""
    room = next((r for r in floor.rooms if r.id == room_id), None)
    face = None if room is None else shapes.face_of(floor, room)
    if room is None or face is None:
        return {room_id}
    inside = {
        p.id for group in ("devices", "things", "notes") for p in getattr(floor, group)
        if face.has(p.at)
    }  # fmt: skip
    return {room.id, *face.walls, *inside}


def center_of(piece: Floor) -> Mm:
    """The middle of what was taken."""
    points = [
        *piece.corners.values(),
        *(p.at for p in piece.placed),
        *(p for d in piece.dimensions for p in (d.a, d.b)),
    ] or [r.at for r in piece.rooms]
    if not points:
        return 0, 0
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2


def turned(piece: Floor, degrees: int, around: Mm | None = None) -> Floor:
    """Clockwise, as seen on the screen."""
    middle = around or center_of(piece)
    turn = math.radians(degrees)
    cos, sin = math.cos(turn), math.sin(turn)

    def at(p: Sequence[float]) -> Mm:
        x, y = p[0] - middle[0], p[1] - middle[1]
        return _round((middle[0] + x * cos - y * sin, middle[1] + x * sin + y * cos))

    return _placed(piece, at, angle=lambda a: a + degrees)


def mirrored(piece: Floor, axis: str = "x", around: Mm | None = None) -> Floor:
    """``x``: left and right change places. The doors open to the other side too."""
    middle = around or center_of(piece)

    def at(p: Sequence[float]) -> Mm:
        x, y = p[0], p[1]
        return _round((2 * middle[0] - x, y) if axis == "x" else (x, 2 * middle[1] - y))

    done = _placed(piece, at, angle=lambda a: -a if axis == "x" else 180 - a)
    return replace(
        done, openings=tuple(replace(o, other_side=not o.other_side) for o in done.openings),
        things=tuple(replace(t, flip=not t.flip) for t in done.things),
    )  # fmt: skip


def _placed(
    piece: Floor, at: Callable[[Sequence[float]], Mm], angle: Callable[[int], int]
) -> Floor:
    return replace(
        piece,
        corners={k: at(v) for k, v in piece.corners.items()},
        rooms=tuple(replace(r, inside=at(r.inside), label=None if r.label is None else at(r.label))
                    for r in piece.rooms),
        devices=tuple(replace(d, at=at(d.at)) for d in piece.devices),
        things=tuple(replace(t, at=at(t.at), angle=angle(t.angle) % 360) for t in piece.things),
        notes=tuple(replace(n, at=at(n.at)) for n in piece.notes),
        dimensions=tuple(replace(d, a=at(d.a), b=at(d.b)) for d in piece.dimensions),
    )  # fmt: skip


def pasted(floor: Floor, piece: Floor, dx: int = 0, dy: int = 0) -> tuple[Floor, set[str]]:
    """The floor with the piece on it, and the names its parts got."""
    last = {
        letter: max((int(i[1:]) for i in floor.ids() if i[:1] == letter and i[1:].isdecimal()),
                    default=0)
        for letter in "cwordtnm"
    }  # fmt: skip

    def fresh(letter: str) -> str:
        last[letter] += 1
        return f"{letter}{last[letter]}"

    def at(p: Mm) -> Mm:
        return p[0] + dx, p[1] + dy

    corners = {old: fresh("c") for old in piece.corners}
    walls = {w.id: fresh("w") for w in piece.walls}
    new: Any = {
        "walls": tuple(replace(w, id=walls[w.id], a=corners[w.a], b=corners[w.b])
                       for w in piece.walls),
        "openings": tuple(replace(o, id=fresh("o"), wall=walls[o.wall]) for o in piece.openings),
        "rooms": tuple(replace(r, id=fresh("r"), inside=at(r.inside),
                               label=None if r.label is None else at(r.label))
                       for r in piece.rooms),
        "devices": tuple(  # a copy is a new one: it was never anywhere else
            replace(d, id=fresh("d"), at=at(d.at), before=()) for d in piece.devices
        ),
        "things": tuple(replace(t, id=fresh("t"), at=at(t.at)) for t in piece.things),
        "notes": tuple(replace(n, id=fresh("n"), at=at(n.at)) for n in piece.notes),
        "dimensions": tuple(replace(d, id=fresh("m"), a=at(d.a), b=at(d.b))
                            for d in piece.dimensions),
    }  # fmt: skip
    parts: Any = {group: (*getattr(floor, group), *added) for group, added in new.items()}
    corners_too = {**floor.corners, **{corners[k]: at(v) for k, v in piece.corners.items()}}
    joined_ = replace(floor, corners=corners_too, **parts)
    done = woven(joined_, set(walls.values())) if walls else joined_
    names = {p.id for added in new.values() for p in added}
    alive = done.ids()
    return _named(floor, done), {n for n in names if n in alive}


def reworked(
    floor: Floor, ids: Collection[str], change: Callable[[Floor], Floor]
) -> tuple[Floor, set[str]]:
    """What was chosen, turned or mirrored where it is."""
    piece = taken(floor, ids)
    return pasted(without(floor, ids), change(piece))


# --- lining up ------------------------------------------------------------------------------------

SIDES = ("left", "center", "right", "top", "middle", "bottom")


def _reach_of(part: Placed) -> tuple[float, float, float, float]:
    if isinstance(part, Thing):
        ring = shapes.thing_corners(part)
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        return min(xs), min(ys), max(xs), max(ys)
    return part.at[0], part.at[1], part.at[0], part.at[1]


def aligned(floor: Floor, ids: Collection[str], side: str) -> Floor:
    parts = [p for p in floor.placed if p.id in ids]
    if len(parts) < 2 or side not in SIDES:
        return floor
    boxes = {p.id: _reach_of(p) for p in parts}
    low, high = (0, 2) if side in ("left", "center", "right") else (1, 3)
    start, end = min(b[low] for b in boxes.values()), max(b[high] for b in boxes.values())
    result = floor
    for name, box in boxes.items():
        if side in ("left", "top"):
            by = start - box[low]
        elif side in ("right", "bottom"):
            by = end - box[high]
        else:
            by = (start + end) / 2 - (box[low] + box[high]) / 2
        result = moved(result, {name}, round(by) if low == 0 else 0, round(by) if low == 1 else 0)
    return result


def spread(floor: Floor, ids: Collection[str], axis: str) -> Floor:
    """The same space between each one and the next."""
    index = 0 if axis == "x" else 1
    parts = sorted(
        (p for p in floor.placed if p.id in ids),
        key=lambda p: p.at[index],
    )
    if len(parts) < 3:
        return floor
    first, last = parts[0].at[index], parts[-1].at[index]
    result = floor
    for number, part in enumerate(parts):
        by = round(first + (last - first) * number / (len(parts) - 1)) - part.at[index]
        result = moved(result, {part.id}, by if index == 0 else 0, by if index == 1 else 0)
    return result


# --- what looks wrong -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Issue:
    """A warning, never a refusal: homes do have odd corners."""

    kind: str
    """``gap``: a wall that almost arrives; ``double``: two walls almost in the same place;
    ``overlap``: a door on top of another."""
    ids: tuple[str, ...]
    at: Mm
    size: float = 0.0


def issues(floor: Floor) -> list[Issue]:
    found = []
    counts: dict[str, int] = defaultdict(int)
    for wall in floor.walls:
        counts[wall.a] += 1
        counts[wall.b] += 1
    for wall in floor.walls:
        for corner in (wall.a, wall.b):
            if counts[corner] != 1:
                continue
            at = floor.corners[corner]
            others = [w for w in floor.walls if w.id != wall.id]
            near = min(others, key=lambda w: shapes.off_line(at, *floor.ends(w)), default=None)
            if near is None:
                continue
            gap = shapes.off_line(at, *floor.ends(near))
            if _ON < gap <= NEAR and gap < floor.length(wall) / 2:
                found.append(Issue("gap", (corner, near.id), at, gap))
    for i, one in enumerate(floor.walls):
        a, b = floor.ends(one)
        way = shapes.direction(a, b)
        for two in floor.walls[i + 1 :]:
            c, d = floor.ends(two)
            other = shapes.direction(c, d)
            if abs(way[0] * other[1] - way[1] * other[0]) > 0.05:
                continue
            middle = (c[0] + d[0]) / 2, (c[1] + d[1]) / 2
            off = shapes.off_line(middle, a, b)
            if _ON * 2 < off < 60 and not {one.a, one.b} & {two.a, two.b}:
                found.append(Issue("double", (one.id, two.id), _round(middle), off))
    by_wall: dict[str, list[Opening]] = defaultdict(list)
    for opening in floor.openings:
        by_wall[opening.wall].append(opening)
    for openings in by_wall.values():
        openings.sort(key=lambda o: o.at)
        for one_, two_ in pairwise(openings):
            if two_.at < one_.at + one_.width:
                place = shapes.opening_ends(floor, two_)[0]
                found.append(Issue("overlap", (one_.id, two_.id), _round(place),
                                   one_.at + one_.width - two_.at))  # fmt: skip
    return found


def fixed(floor: Floor, issue: Issue) -> Floor:
    """One click to put it right."""
    if issue.kind == "gap":
        corner, wall_id = issue.ids
        wall = floor.wall(wall_id)
        if wall is None or corner not in floor.corners:
            return floor
        a, b = floor.ends(wall)
        at = floor.corners[corner]
        ends = [p for p in (a, b) if math.dist(p, at) <= issue.size + 1]
        target = ends[0] if ends else _round(shapes.nearest_on(at, a, b))
        return with_corners(floor, {corner: target})
    if issue.kind == "double":
        one, two = (floor.wall(i) for i in issue.ids)
        if one is None or two is None:
            return floor
        a, b = floor.ends(one)
        middle = [(p + q) / 2 for p, q in zip(*floor.ends(two), strict=True)]
        onto = shapes.nearest_on(middle, a, b)
        dx, dy = round(onto[0] - middle[0]), round(onto[1] - middle[1])
        return moved(floor, {two.id}, dx, dy)
    if issue.kind == "overlap":
        return without(floor, {issue.ids[1]})
    return floor


__all__ = [
    "NEAR",
    "SIDES",
    "Issue",
    "against_wall",
    "aligned",
    "angle_of",
    "between",
    "carrier",
    "center_of",
    "changed",
    "closed_loop",
    "fixed",
    "from_loose",
    "issues",
    "joined",
    "line_length",
    "mirrored",
    "moved",
    "opening_to",
    "pasted",
    "reaching",
    "rectangle",
    "reworked",
    "room_parts",
    "scaled",
    "settle",
    "shown",
    "snap",
    "split",
    "spread",
    "straighten",
    "taken",
    "turned",
    "with_angle",
    "with_corners",
    "with_device",
    "with_dimension",
    "with_length",
    "with_note",
    "with_opening",
    "with_room",
    "with_thing",
    "with_walls",
    "without",
    "woven",
]  # fmt: skip
