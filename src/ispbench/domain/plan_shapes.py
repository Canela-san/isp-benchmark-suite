"""The shapes a floor plan makes: the outline of each wall, with its corners mitered and its doors
cut out; the places the walls close, with the area inside them; and what is where the pointer is.

A floor is a graph in the plane: corners, and walls between them that only meet there. Around each
corner the walls are sorted by their angle, and between one and the next there is a **notch**, where
the faces of the two meet. The notches give everything here: the outline of a wall goes from notch
to notch, and the inside of a room is the line that joins the notches around it.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from ispbench.domain.floorplan import Floor, Mm, Opening, Room, Thing, Wall
from ispbench.domain.furniture import kind_of

Vector = tuple[float, float]
Polygon = tuple[Vector, ...]

_PARALLEL = 1e-3
"""Sines under this are of walls that go on in the same line."""
_LONGEST_MITER = 3.0
"""In thicknesses: a very sharp corner is cut instead of ending in a needle."""


def direction(a: Sequence[float], b: Sequence[float]) -> Vector:
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = math.hypot(dx, dy) or 1.0
    return dx / size, dy / size


def nearest_on(p: Sequence[float], a: Sequence[float], b: Sequence[float]) -> Vector:
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dy * dy
    if size == 0:
        return float(a[0]), float(a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size))
    return a[0] + t * dx, a[1] + t * dy


def off_line(p: Sequence[float], a: Sequence[float], b: Sequence[float]) -> float:
    """How far ``p`` is from the stretch between ``a`` and ``b``."""
    return math.dist(p, nearest_on(p, a, b))


def area_of(polygon: Sequence[Sequence[float]]) -> float:
    """Positive for one drawn clockwise on the screen (y goes down)."""
    total = 0.0
    for (ax, ay), (bx, by) in zip(polygon, [*polygon[1:], polygon[0]], strict=True):
        total += ax * by - bx * ay
    return total / 2


def contains(polygon: Sequence[Sequence[float]], p: Sequence[float]) -> bool:
    x, y = p[0], p[1]
    found = False
    j = len(polygon) - 1
    for i, (ax, ay) in enumerate(polygon):
        bx, by = polygon[j]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            found = not found
        j = i
    return found


# --- around the corners ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Arm:
    """A wall seen from one of its corners."""

    wall: Wall
    other: str
    way: Vector
    """The direction it leaves the corner in."""
    angle: float


@dataclass(slots=True)
class Shape:
    """Everything the walls of a floor make, calculated once for each drawing of them."""

    pieces: dict[str, list[Polygon]] = field(default_factory=dict)
    """The outline of each wall, in as many pieces as its doors and windows leave."""
    joints: dict[str, Polygon] = field(default_factory=dict)
    """What is left in the middle of the corners where three walls or more meet."""
    faces: list[Face] = field(default_factory=list)
    outside: list[Polygon] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Face:
    """A place closed by walls."""

    corners: tuple[str, ...]
    walls: tuple[str, ...]
    """The one that leaves each corner. One that ends inside the place is there twice."""
    outline: Polygon
    """Along the middle of the walls."""
    inner: Polygon
    """Along their faces: what a tape measures."""
    holes: tuple[Polygon, ...] = ()
    """What stands inside without touching: the outer faces of a loose block."""
    area: float = 0.0
    """In square millimeters, without the walls."""

    def has(self, p: Sequence[float]) -> bool:
        return contains(self.outline, p) and not any(contains(h, p) for h in self.holes)

    @property
    def middle(self) -> Vector:
        """The point of the place farthest from its walls, where a name fits best."""
        return _deepest(self.inner, self.holes)


def _arms(floor: Floor) -> dict[str, list[_Arm]]:
    found: dict[str, list[_Arm]] = defaultdict(list)
    for wall in floor.walls:
        a, b = floor.ends(wall)
        for here, there, p, q in ((wall.a, wall.b, a, b), (wall.b, wall.a, b, a)):
            way = direction(p, q)
            found[here].append(_Arm(wall, there, way, math.atan2(way[1], way[0])))
    for arms in found.values():
        arms.sort(key=lambda arm: arm.angle)
    return found


def _notch(corner: Mm, first: _Arm, second: _Arm) -> tuple[Vector, Vector]:
    """Where the face of ``first`` meets that of ``second``, going round from one to the other. The
    same point twice, or one for each when they do not meet in a corner."""
    # The side of ``first`` that looks at the next arm, and the side of ``second`` that looks back.
    n1 = (-first.way[1], first.way[0])
    n2 = (second.way[1], -second.way[0])
    h1, h2 = first.wall.thick / 2, second.wall.thick / 2
    p = corner[0] + n1[0] * h1, corner[1] + n1[1] * h1
    q = corner[0] + n2[0] * h2, corner[1] + n2[1] * h2
    turn = first.way[0] * second.way[1] - first.way[1] * second.way[0]
    if first.wall is second.wall or abs(turn) < _PARALLEL:
        return p, q
    t = ((q[0] - p[0]) * second.way[1] - (q[1] - p[1]) * second.way[0]) / turn
    met = p[0] + first.way[0] * t, p[1] + first.way[1] * t
    if math.dist(met, corner) > _LONGEST_MITER * max(first.wall.thick, second.wall.thick):
        return p, q
    return met, met


@lru_cache(maxsize=64)
def _shape(key: _Key) -> Shape:
    return _shaped(key.floor)


class _Key:
    """A floor by its walls and doors only: moving a sofa does not calculate the walls again."""

    __slots__ = ("_hash", "floor", "parts")

    def __init__(self, floor: Floor) -> None:
        self.floor = floor
        self.parts = (floor.walls, floor.openings, tuple(floor.corners.items()))
        self._hash = hash(self.parts)

    def __hash__(self) -> int:
        return self._hash

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Key) and self.parts == other.parts


def shape(floor: Floor) -> Shape:
    return _shape(_Key(floor))


def _shaped(floor: Floor) -> Shape:
    arms = _arms(floor)
    notches: dict[tuple[str, str, str], tuple[Vector, Vector]] = {}
    joints: dict[str, Polygon] = {}
    for corner, around in arms.items():
        at = floor.corners[corner]
        ring: list[Vector] = []
        for index, arm in enumerate(around):
            following = around[(index + 1) % len(around)]
            pair = _notch(at, arm, following)
            notches[corner, arm.wall.id, following.wall.id] = pair
            ring += [pair[0]] if pair[0] == pair[1] else [*pair]
        if len(ring) > 2:
            joints[corner] = tuple(ring)
    result = Shape(joints=joints)
    by_wall: dict[str, list[Opening]] = defaultdict(list)
    for opening in floor.openings:
        by_wall[opening.wall].append(opening)
    for wall in floor.walls:
        result.pieces[wall.id] = _pieces(floor, wall, arms, notches, by_wall[wall.id])
    result.faces, result.outside = _faces(floor, arms, notches)
    return result


def _pieces(
    floor: Floor,
    wall: Wall,
    arms: dict[str, list[_Arm]],
    notches: dict[tuple[str, str, str], tuple[Vector, Vector]],
    openings: Sequence[Opening],
) -> list[Polygon]:
    a, b = floor.ends(wall)
    way = direction(a, b)
    left = (way[1], -way[0])  # y goes down: the left of who walks from a to b
    half, size = wall.thick / 2, math.dist(a, b)

    def end(corner: str) -> tuple[Vector, Vector]:
        """The two points where the wall ends there: one on each side, as seen leaving it."""
        around = arms[corner]
        index = next(i for i, arm in enumerate(around) if arm.wall.id == wall.id)
        before, after = around[index - 1], around[(index + 1) % len(around)]
        return (
            notches[corner, before.wall.id, wall.id][1],
            notches[corner, wall.id, after.wall.id][0],
        )

    def across(at: float) -> tuple[Vector, Vector]:
        x, y = a[0] + way[0] * at, a[1] + way[1] * at
        return (x + left[0] * half, y + left[1] * half), (x - left[0] * half, y - left[1] * half)

    a_left, a_right = end(wall.a)
    b_right, b_left = end(wall.b)
    found: list[Polygon] = []
    start = (a_left, a_right)
    done = 0.0
    for opening in sorted(openings, key=lambda o: o.at):
        low, high = max(0.0, opening.at), min(size, opening.at + opening.width)
        if low - done > 0.5:
            cut = across(low)
            found.append((start[0], cut[0], cut[1], start[1]))
        done = max(done, high)
        start = across(done)
    if size - done > 0.5 or not openings:
        found.append((start[0], b_left, b_right, start[1]))
    return found


# --- the places the walls close -------------------------------------------------------------------


def _faces(
    floor: Floor,
    arms: dict[str, list[_Arm]],
    notches: dict[tuple[str, str, str], tuple[Vector, Vector]],
) -> tuple[list[Face], list[Polygon]]:
    """Every way around, always turning to the same side at each corner."""
    order = {
        (corner, arm.wall.id): index
        for corner, around in arms.items()
        for index, arm in enumerate(around)
    }
    seen: set[tuple[str, str]] = set()
    rooms: list[Face] = []
    outsides: list[tuple[Polygon, Polygon]] = []
    for corner, around in arms.items():
        for arm in around:
            if (corner, arm.wall.id) in seen:
                continue
            corners, walls, inner = [], [], []
            here, step = corner, arm
            while (here, step.wall.id) not in seen:
                seen.add((here, step.wall.id))
                corners.append(here)
                walls.append(step.wall.id)
                there = step.other
                # The next wall round the corner from the one we came by, always on the same side.
                turn = arms[there]
                back = order[there, step.wall.id]
                following = turn[(back + 1) % len(turn)]
                pair = notches[there, step.wall.id, following.wall.id]
                inner += [pair[0]] if pair[0] == pair[1] else [*pair]
                here, step = there, following
            outline = tuple((float(floor.corners[c][0]), float(floor.corners[c][1]))
                            for c in corners)  # fmt: skip
            size = area_of(outline) if len(outline) > 2 else 0.0
            if size < -1.0:
                rooms.append(Face(tuple(corners), tuple(walls), outline, tuple(inner)))
            else:
                outsides.append((outline, tuple(inner)))
    blocks = [outline for outline, _ in outsides if len(outline) > 2 and area_of(outline) > 1.0]
    return _with_holes(rooms, outsides), blocks


def _with_holes(rooms: list[Face], outsides: list[tuple[Polygon, Polygon]]) -> list[Face]:
    holes: dict[int, list[Polygon]] = defaultdict(list)
    sizes = [abs(area_of(r.outline)) for r in rooms]
    for outline, outer in outsides:
        around = [
            i for i, room in enumerate(rooms)
            if outline[0] not in room.outline
            and contains(room.outline, outline[0])
            and sizes[i] > abs(area_of(outline))
        ]  # fmt: skip
        if around:
            holes[min(around, key=lambda i: sizes[i])].append(outer)
    found = []
    for index, room in enumerate(rooms):
        inside = holes.get(index, [])
        area = abs(area_of(room.inner)) - sum(abs(area_of(h)) for h in inside)
        found.append(
            Face(room.corners, room.walls, room.outline, room.inner, tuple(inside), max(0.0, area))
        )
    return found


def _is_rectangle(polygon: Polygon) -> bool:
    if len(polygon) != 4:
        return False
    ways = [direction(polygon[i - 1], polygon[i]) for i in range(4)]
    return all(abs(a[0] * b[0] + a[1] * b[1]) < 1e-6
               for a, b in zip(ways, [*ways[1:], ways[0]], strict=True))  # fmt: skip


@lru_cache(maxsize=2048)
def _deepest(polygon: Polygon, holes: tuple[Polygon, ...]) -> Vector:
    """A grid, and then a finer one around the best place."""
    xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    best = (left + right) / 2, (top + bottom) / 2
    if not holes and _is_rectangle(polygon):
        return best  # most rooms: there is nothing to look for
    edges = [(ring[i - 1], ring[i]) for ring in (polygon, *holes) for i in range(len(ring))]

    def room(p: Vector, enough: float = 0.0) -> float:
        """How far from the walls; -1 when it is outside, or no farther than ``enough``."""
        if not contains(polygon, p) or any(contains(h, p) for h in holes):
            return -1.0
        least = math.inf
        for a, b in edges:
            least = min(least, off_line(p, a, b))
            if least <= enough:
                return -1.0
        return least

    most = room(best)
    wide, high = right - left, bottom - top
    center = best
    for _ in range(2):  # the whole place, and then closer around the best point
        for i in range(-5, 6):
            for j in range(-5, 6):
                p = center[0] + wide * i / 11, center[1] + high * j / 11
                if (depth := room(p, max(0.0, most * 1.02 + 1))) > most * 1.02 + 1:
                    best, most = p, depth
        center, wide, high = best, wide / 8, high / 8
    return best


def face_at(floor: Floor, p: Sequence[float]) -> Face | None:
    return next((f for f in shape(floor).faces if f.has(p)), None)


def face_of(floor: Floor, room: Room) -> Face | None:
    """The place with this name, when the walls close one around it."""
    return face_at(floor, room.inside)


def room_at(floor: Floor, p: Sequence[float]) -> Room | None:
    """The name of the place where ``p`` is; the nearest one, in a place with two names."""
    face = face_at(floor, p)
    if face is None:
        return None
    inside = [r for r in floor.rooms if face.has(r.inside)]
    return min(inside, key=lambda r: math.dist(r.inside, p), default=None)


def nearest_room(floor: Floor, p: Sequence[float]) -> Room | None:
    """The closest name: for a plan whose walls do not close a room around ``p``."""
    return min(floor.rooms, key=lambda r: math.dist(r.at, p), default=None)


def to_walls(floor: Floor, p: Sequence[float]) -> list[Vector]:
    """Where a tape held level, and one held upright, would touch the nearest wall: what it takes to
    find a place in the home again."""
    face = face_at(floor, p)
    if face is None:
        return []
    x, y = p[0], p[1]
    sides: list[Vector] = []
    rises: list[Vector] = []
    for ring in (face.inner, *face.holes):
        for i in range(len(ring)):
            (ax, ay), (bx, by) = ring[i - 1], ring[i]
            if (ay > y) != (by > y):
                sides.append((ax + (y - ay) * (bx - ax) / (by - ay), y))
            if (ax > x) != (bx > x):
                rises.append((x, ay + (x - ax) * (by - ay) / (bx - ax)))
    return [min(found, key=lambda q: math.dist(p, q)) for found in (sides, rises) if found]


def closes(floor: Floor) -> bool:
    return bool(shape(floor).faces)


def total_area(floor: Floor) -> float:
    return sum(f.area for f in shape(floor).faces)


def silhouette(floor: Floor) -> list[Polygon]:
    """The outer edge of each block of walls, along their middle: the shape of the home."""
    return shape(floor).outside


# --- lengths --------------------------------------------------------------------------------------


def clear_length(floor: Floor, wall: Wall, measure: str = "axis") -> float:
    """The length of a wall as the person measures it: along its middle, from face to face inside
    the room, or on the outside."""
    size = floor.length(wall)
    if measure == "axis":
        return size
    a, b = floor.ends(wall)
    way = direction(a, b)
    arms = _arms(floor)
    found = []
    for side in (1, -1):
        total = size
        for corner, sign in ((wall.a, -1), (wall.b, 1)):
            total += _past(floor, arms[corner], wall, corner, way, side, sign)
        found.append(total)
    return min(found) if measure == "inside" else max(found)


def _past(
    floor: Floor, around: list[_Arm], wall: Wall, corner: str, way: Vector, side: int, sign: int
) -> float:
    """How much the face of a wall on one side goes past its corner (more) or stops short of it."""
    index = next(i for i, arm in enumerate(around) if arm.wall.id == wall.id)
    # Leaving ``a`` the next arm round is on the right; leaving ``b`` it is on the left.
    step = 1 if (side > 0) == (sign > 0) else -1
    other = around[(index + step) % len(around)]
    if other.wall.id == wall.id:
        return 0.0
    here = around[index]
    first, second = (here, other) if step == 1 else (other, here)
    pair = _notch(floor.corners[corner], first, second)
    point = pair[0] if step == 1 else pair[1]
    at = floor.corners[corner]
    return sign * ((point[0] - at[0]) * way[0] + (point[1] - at[1]) * way[1])


def run_of(floor: Floor, wall: Wall) -> list[Wall]:
    """The walls that go on in the same line, end to end, from one extreme to the other."""
    arms = _arms(floor)

    def follow(corner: str, came: Wall) -> list[Wall]:
        found: list[Wall] = []
        while True:
            back = next(a for a in arms[corner] if a.wall.id == came.id)
            ahead = next(
                (a for a in arms[corner] if a.wall.id != came.id
                 and abs(a.way[0] * back.way[1] - a.way[1] * back.way[0]) < _PARALLEL * 4
                 and a.way[0] * back.way[0] + a.way[1] * back.way[1] < 0),
                None,
            )  # fmt: skip
            if ahead is None or ahead.wall in found or ahead.wall is wall:
                return found
            found.append(ahead.wall)
            corner, came = ahead.other, ahead.wall

    return [*reversed(follow(wall.a, wall)), wall, *follow(wall.b, wall)]


@dataclass(frozen=True, slots=True)
class Side:
    """What a tape measures: from a corner to the next, along a wall. Inside a room it is the face
    of the wall, and one that others meet on the far side is still a single length."""

    walls: tuple[str, ...]
    a: Vector
    b: Vector
    face: int | None = None
    """The room it is seen from."""

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)


def sides(floor: Floor, measure: str = "inside") -> tuple[Side, ...]:
    """Every length there is to write on the drawing. Measuring inside, the sides of each room, and
    the walls that close none; any other way, each line of walls once."""
    return _sides(_Key(floor), measure)


@lru_cache(maxsize=64)
def _sides(key: _Key, measure: str) -> tuple[Side, ...]:
    floor = key.floor
    found: list[Side] = []
    seen: set[str] = set()
    if measure == "inside":
        for number, face in enumerate(shape(floor).faces):
            found += _face_sides(floor, face, number)
            seen |= set(face.walls)
    for wall in floor.walls:
        if wall.id in seen:
            continue
        a, b = floor.ends(wall)
        extra = (clear_length(floor, wall, measure) - floor.length(wall)) / 2
        way = direction(a, b)
        found.append(Side((wall.id,), (a[0] - way[0] * extra, a[1] - way[1] * extra),
                          (b[0] + way[0] * extra, b[1] + way[1] * extra)))  # fmt: skip
    return tuple(found)


def _face_sides(floor: Floor, face: Face, number: int) -> list[Side]:
    """The inner outline, with the points where it goes straight on taken out."""
    count = len(face.corners)
    ends = [floor.corners[c] for c in face.corners]
    ways = [direction(ends[i], ends[(i + 1) % count]) for i in range(count)]

    def straight(i: int) -> bool:
        """Whether the wall ``i`` goes on in the line of the one before it."""
        (ax, ay), (bx, by) = ways[i - 1], ways[i]
        return abs(ax * by - ay * bx) < _PARALLEL * 4 and ax * bx + ay * by > 0

    starts = [i for i in range(count) if not straight(i)]
    found = []
    for place, start in enumerate(starts):
        stop = starts[(place + 1) % len(starts)]
        steps = (stop - start) % count or count
        run = [(start + k) % count for k in range(steps)]
        walls = [floor.wall(face.walls[i]) for i in run]
        a, way = ends[start], ways[start]
        # Along the face of the wall, from where it meets the one before to where it meets the next.
        half = max((w.thick for w in walls if w is not None), default=0) / 2
        near = [p for p in face.inner if abs(_beside(p, a, way) - half) < 1.5]
        along = [(p[0] - a[0]) * way[0] + (p[1] - a[1]) * way[1] for p in near]
        size = math.dist(a, ends[stop])
        inside = [t for t in along if -4 * half - 1 <= t <= size + 4 * half + 1]
        if len(inside) < 2:
            continue
        low, high = min(inside), max(inside)
        side = way[1], -way[0]
        first = a[0] + way[0] * low + side[0] * half, a[1] + way[1] * low + side[1] * half
        last = a[0] + way[0] * high + side[0] * half, a[1] + way[1] * high + side[1] * half
        found.append(Side(tuple(dict.fromkeys(face.walls[i] for i in run)), first, last, number))
    return found


def _beside(p: Sequence[float], a: Sequence[float], way: Vector) -> float:
    """How far to the left of the line from ``a`` in the direction ``way``."""
    return (p[0] - a[0]) * way[1] - (p[1] - a[1]) * way[0]


# --- doors, windows and furniture -----------------------------------------------------------------


def swept(floor: Floor, opening: Opening) -> list[Mm]:
    """The square a door goes through as it opens; nothing for what does not swing."""
    if opening.kind not in ("door", "double"):
        return []
    a, b = opening_ends(floor, opening)
    way = direction(a, b)
    reach = opening.width / (2 if opening.kind == "double" else 1)
    reach *= -1 if opening.other_side else 1
    out = way[1] * reach, -way[0] * reach
    corners = (a, b, (b[0] + out[0], b[1] + out[1]), (a[0] + out[0], a[1] + out[1]))
    return [(round(x), round(y)) for x, y in corners]


def reach_of(floor: Floor) -> list[Mm]:
    """How far the doors go, that may open outwards: to show the whole home with them."""
    return [p for opening in floor.openings for p in swept(floor, opening)]


def opening_ends(floor: Floor, opening: Opening) -> tuple[Vector, Vector]:
    """Where it starts and ends, along the middle of its wall."""
    wall = floor.wall(opening.wall)
    if wall is None:
        raise ValueError("a door needs a wall")
    a, b = floor.ends(wall)
    way = direction(a, b)
    return (
        (a[0] + way[0] * opening.at, a[1] + way[1] * opening.at),
        (
            a[0] + way[0] * (opening.at + opening.width),
            a[1] + way[1] * (opening.at + opening.width),
        ),
    )


def thing_corners(thing: Thing) -> Polygon:
    half_w, half_h = thing.size[0] / 2, thing.size[1] / 2
    turn = math.radians(thing.angle)
    cos, sin = math.cos(turn), math.sin(turn)
    return tuple(
        (thing.at[0] + x * cos - y * sin, thing.at[1] + x * sin + y * cos)
        for x, y in ((-half_w, -half_h), (half_w, -half_h), (half_w, half_h), (-half_w, half_h))
    )


# --- what is at a place ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Part:
    kind: str
    """``corner``, ``opening``, ``wall``, ``device``, ``thing``, ``note``, ``dimension``."""
    id: str


def part_at(floor: Floor, p: Sequence[float], reach: float) -> Part | None:
    """What is drawn at ``p``, the smallest things first: a door comes before the wall it is on."""
    for device in reversed(floor.devices):
        if math.dist(device.at, p) <= max(reach * 1.6, 180):
            return Part("device", device.id)
    for note in reversed(floor.notes):
        if abs(note.at[0] - p[0]) <= reach * 4 and abs(note.at[1] - p[1]) <= reach:
            return Part("note", note.id)
    best, near = None, reach
    for opening in floor.openings:
        wall = floor.wall(opening.wall)
        off = off_line(p, *opening_ends(floor, opening))
        if wall is not None and off <= max(near, wall.thick / 2):
            best, near = Part("opening", opening.id), min(near, off)
    if best is not None:
        return best
    for wall in floor.walls:
        off = off_line(p, *floor.ends(wall)) - wall.thick / 2
        if off <= near:
            best, near = Part("wall", wall.id), max(0.0, off)
    if best is not None:
        return best
    for dimension in floor.dimensions:
        if off_line(p, *dimension_line(dimension.a, dimension.b, dimension.off)) <= reach:
            return Part("dimension", dimension.id)
    on_top = list(reversed(floor.things))
    on_top.sort(key=lambda t: kind_of(t.kind).tall < 20)  # a rug only when nothing is on it
    for thing in on_top:
        ring = thing_corners(thing)
        if (
            contains(ring, p)
            or min(off_line(p, ring[i - 1], ring[i]) for i in range(len(ring))) <= reach / 2
        ):
            return Part("thing", thing.id)
    return None


def corner_at(floor: Floor, p: Sequence[float], reach: float) -> str | None:
    used = {c for w in floor.walls for c in (w.a, w.b)}
    best = min(used, key=lambda c: math.dist(floor.corners[c], p), default=None)
    return best if best is not None and math.dist(floor.corners[best], p) <= reach else None


def dimension_line(a: Sequence[float], b: Sequence[float], off: float) -> tuple[Vector, Vector]:
    """A measure is drawn beside what it measures."""
    way = direction(a, b)
    dx, dy = way[1] * off, -way[0] * off
    return (a[0] + dx, a[1] + dy), (b[0] + dx, b[1] + dy)


__all__ = [
    "Face",
    "Part",
    "Polygon",
    "Shape",
    "Side",
    "Vector",
    "area_of",
    "clear_length",
    "closes",
    "contains",
    "corner_at",
    "dimension_line",
    "direction",
    "face_at",
    "face_of",
    "nearest_on",
    "nearest_room",
    "off_line",
    "opening_ends",
    "part_at",
    "room_at",
    "run_of",
    "shape",
    "sides",
    "silhouette",
    "thing_corners",
    "to_walls", "total_area",
]  # fmt: skip
