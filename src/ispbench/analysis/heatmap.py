"""The map of a home: from what was measured at a few spots to a color for every place between them
(docs/metodologia.md, "Mapa da casa").

A signal does not go through a wall as it goes through a door. So the distance between a spot and
another place is the length of the way there, and each wall crossed counts as some meters more. The
value of a place is the average of the nearest spots, each weighing less the farther it is. Far from
every spot nothing is known, and the map says so by fading out: it does not guess.

Plain Python on a grid (docs/adr/0011): the screen smooths it when drawing. The ways are counted in
fifths of a cell, so the shortest one is found by going through lists, without comparing numbers.
What the grid of a home needs is kept while the drawing does not change, and each place only
listens to the few spots nearest to it (docs/adr/0022): the map has to answer at once with thousands
of measurements.
"""

from __future__ import annotations

import math
import statistics
from array import array
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from ispbench.analysis.materials import WALL_M, weight
from ispbench.calm import breathe, unhurried
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, FloorPlan, Point, bounds, to_m, to_mm
from ispbench.domain.furniture import IN_THE_WAY

NEAR_M = 3.0
FAR_M = 7.0
"""Up to ``NEAR_M`` from a spot the color is full; from ``FAR_M`` on there is none."""
MARGIN_M = 0.75
STEP_M = 0.125
MAX_CELLS = 8_000
"""A home of 100 square meters in the finest cells; a bigger one gets bigger cells. Twice as many
take twice as long and guess no better."""
SMOOTH = 8
STOREY_M = 2.8
"""From one floor to the next."""
ENOUGH_TO_JUDGE = 5
"""Spots needed to know whether the materials help this map."""
MOST_SPOTS = 150
"""More than this in a home are less than half a meter apart: neighbors in the same room are then
taken together, by the middle of what they say."""
MOST_JUDGES = 48
"""Of the spots, how many are taken away in turn to see how wrong the others are."""
NEAR_SPOTS = 8
"""How many spots a place listens to. On invented homes with 20 to 150 spots this is never worse
than listening to all of them, and up to a third better with many (docs/adr/0022)."""
TILE_M = 0.4
_KEPT = 64
_STRAIGHT, _SLANTED = 5, 7
"""In fifths of a cell."""
_FAR = 1 << 30


@dataclass(frozen=True, slots=True)
class Sample:
    at: Point
    value: float
    away: float = 0.0
    """Meters of way already done before getting there: from another floor."""


@dataclass(frozen=True, slots=True)
class Heat:
    """A value and a certainty (0 to 1) for each cell, line by line from the top left."""

    left: float
    top: float
    step: float
    columns: int
    rows: int
    values: tuple[float | None, ...]
    certainty: tuple[float, ...]
    inside: tuple[bool, ...] = ()
    """The cells in some room; empty when the walls close nothing."""


@dataclass(frozen=True, slots=True)
class Reach:
    """Which spots speak for each cell, at most ``NEAR_SPOTS``: three lists side by side, from the
    shortest way to the longest."""

    cells: list[int]
    spots: list[int]
    ways: list[int]


@dataclass(slots=True)
class Ground:
    """A floor on a grid: which neighbors have a wall between them. It is the same for every metric
    and every new spot, so it is kept while the drawing does not change."""

    floor: Floor
    left: float
    top: float
    step: float
    columns: int
    rows: int
    inside: list[bool] | None = None
    """``None`` when the walls do not close anything: then there is no outside either."""
    room: list[int] = field(default_factory=list)
    """In which of the places the walls close each cell is; -1 out of all of them."""
    right: list[float] = field(default_factory=list)
    """Meters that the walls add between each cell and the one to its right."""
    down: list[float] = field(default_factory=list)
    under: dict[int, int] = field(default_factory=dict)
    """The cells below a fridge and the like, and the one beside it that speaks for each: nobody
    measures there, and a hole in the colors would look like news."""
    _near: list[list[tuple[int, int]]] = field(default_factory=list)
    _ways: dict[tuple[int, int], list[int]] = field(default_factory=dict)
    _cells: dict[Point, int] = field(default_factory=dict)
    _reaches: dict[tuple[tuple[int, int], ...], Reach] = field(default_factory=dict)

    @classmethod
    def of(
        cls,
        plan: FloorPlan,
        others: Iterable[Point] = (),
        *,
        floor: str | None = None,
        materials: bool = True,
    ) -> Ground | None:
        """``None`` with nothing to stand on: no drawing and no spots. Without ``materials`` every
        wall counts the same."""
        drawn = plan.floor(floor)
        around = bounds(drawn, [to_mm(p) for p in others])
        if around is None:
            return None
        return _made(_Drawn(drawn, around, plan.material if materials else "", materials))

    @classmethod
    def _of(cls, drawn: Floor, around: Sequence[float], usual: str, materials: bool) -> Ground:
        left, top = around[0] / 1000 - MARGIN_M, around[1] / 1000 - MARGIN_M
        width, height = around[2] / 1000 + MARGIN_M - left, around[3] / 1000 + MARGIN_M - top
        step = max(STEP_M, math.sqrt(width * height / MAX_CELLS))
        ground = cls(drawn, left, top, step, math.ceil(width / step), math.ceil(height / step))
        ground._find_rooms()
        ground._raise_walls(usual, materials)
        ground._join()
        return ground

    def cell(self, point: Sequence[float]) -> int:
        """The cell of a place. Beside a wall, the closest one on the same side of it."""
        at = (point[0], point[1])
        known = self._cells.get(at)
        if known is None:
            known = self._cells[at] = self._cell(at)
        return known

    def _cell(self, point: Point) -> int:
        column = min(self.columns - 1, max(0, int((point[0] - self.left) / self.step)))
        row = min(self.rows - 1, max(0, int((point[1] - self.top) / self.step)))
        index = row * self.columns + column
        if self.inside is None:
            return index
        beside = [
            r * self.columns + c
            for r in range(max(0, row - 1), min(self.rows, row + 2))
            for c in range(max(0, column - 1), min(self.columns, column + 2))
        ]
        if len({self.room[i] for i in beside}) == 1:
            return index  # no wall near it: nothing to choose
        place = (point[0] * 1000, point[1] * 1000)
        faces = shapes.shape(self.floor).faces
        here = next((i for i, face in enumerate(faces) if face.has(place)), -1)
        if self.room[index] == here:
            return index
        return min(
            (i for i in beside if self.room[i] == here),
            key=lambda i: math.dist(self.center(i), point),
            default=index,
        )

    def center(self, index: int) -> Point:
        row, column = divmod(index, self.columns)
        return self.left + (column + 0.5) * self.step, self.top + (row + 0.5) * self.step

    # --- rooms and walls ------------------------------------------------------------------------

    def _find_rooms(self) -> None:
        """Each room painted line by line, between the walls it crosses."""
        self.room = [-1] * (self.columns * self.rows)
        faces = shapes.shape(self.floor).faces
        if not faces:
            return
        for number, face in enumerate(faces):
            breathe()
            rings = [[to_m(p) for p in ring] for ring in (face.outline, *face.holes)]
            ys = [p[1] for p in rings[0]]
            first = max(0, int((min(ys) - self.top) / self.step - 0.5))
            last = min(self.rows - 1, int((max(ys) - self.top) / self.step + 0.5))
            for row in range(first, last + 1):
                y = self.top + (row + 0.5) * self.step
                cuts = sorted(
                    ax + (y - ay) * (bx - ax) / (by - ay)
                    for ring in rings
                    for (ax, ay), (bx, by) in zip(ring, [*ring[1:], ring[0]], strict=True)
                    if (ay > y) != (by > y)
                )
                for start, end in zip(cuts[::2], cuts[1::2], strict=False):
                    low = max(0, math.ceil((start - self.left) / self.step - 0.5))
                    high = min(self.columns, math.ceil((end - self.left) / self.step - 0.5))
                    base = row * self.columns
                    self.room[base + low : base + high] = [number] * max(0, high - low)
        self.inside = [room >= 0 for room in self.room]

    def _raise_walls(self, usual: str, materials: bool) -> None:
        size = self.columns * self.rows
        self.right, self.down = [0.0] * size, [0.0] * size
        openings = defaultdict(list)
        for opening in self.floor.openings:
            if opening.is_window:
                leaf = weight(opening.material or "glass") if materials else 0.0
            else:  # a door of which nothing was said stays open
                leaf = weight(opening.material) if materials and opening.material else 0.0
            openings[opening.wall].append(
                (opening.at / 1000, (opening.at + opening.width) / 1000, leaf)
            )
        for wall in self.floor.walls:
            if wall.over:
                continue
            a, b = self.floor.ends(wall)
            heavy = weight(wall.material or usual) if materials else WALL_M
            self._raise(to_m(a), to_m(b), heavy, openings[wall.id])
        if materials:
            for thing in self.floor.things:
                self._stand(thing.kind, [to_m(p) for p in shapes.thing_corners(thing)])

    def _stand(self, kind: str, ring: Sequence[Point]) -> None:
        """A fridge, a big mirror, a tank of water: they are in the way like a wall. Its diagonals,
        and not its sides: what is measured beside one says nothing of the inside of it."""
        if kind not in IN_THE_WAY:
            return
        a, b, c, d = ring
        for p, q in ((a, c), (b, d)):
            self._raise(p, q, weight("metal"), ())
        reach = 2 * self.step
        columns = [int((p[0] - self.left) / self.step) for p in ring]
        rows = [int((p[1] - self.top) / self.step) for p in ring]
        covered, beside = [], []
        for row in range(max(0, min(rows) - 2), min(self.rows, max(rows) + 3)):
            for column in range(max(0, min(columns) - 2), min(self.columns, max(columns) + 3)):
                index = row * self.columns + column
                off = _outside(self.center(index), ring)
                if off <= self.step / 2:
                    covered.append(index)
                elif off <= reach:
                    beside.append(index)
        for index in covered:
            same = [i for i in beside if self.room[i] == self.room[index]]
            if same:
                here = self.center(index)
                self.under[index] = min(same, key=lambda i: math.dist(self.center(i), here))

    def _raise(
        self, a: Point, b: Point, heavy: float, openings: Sequence[tuple[float, float, float]]
    ) -> None:
        """Every step from a cell to the next that goes through the line from ``a`` to ``b``: one
        for each line of cells it passes, to the side, and one for each column, down."""
        size = math.dist(a, b)
        for axis, counts, lines, others in (
            (1, self.right, self.rows, self.columns), (0, self.down, self.columns, self.rows),
        ):  # fmt: skip
            low, high = sorted((a[axis], b[axis]))
            if low == high:
                continue
            origin, side = (self.top, self.left) if axis == 1 else (self.left, self.top)
            first = max(0, math.ceil((low - origin) / self.step - 0.5))
            last = min(lines, math.ceil((high - origin) / self.step - 0.5))
            for line in range(first, last):
                share = (origin + (line + 0.5) * self.step - a[axis]) / (b[axis] - a[axis])
                where = a[1 - axis] + share * (b[1 - axis] - a[1 - axis])
                before = math.ceil((where - side) / self.step - 0.5) - 1
                if not 0 <= before < others - 1:
                    continue
                along = share * size
                here = next((leaf for s, e, leaf in openings if s <= along <= e), heavy)
                index = line * self.columns + before if axis == 1 else before * self.columns + line
                counts[index] = max(counts[index], here)

    def _join(self) -> None:
        """The neighbors of each cell and how far each one is."""
        columns, rows = self.columns, self.rows
        unit = self.step / 5
        right = [round(w / unit) for w in self.right]
        down = [round(w / unit) for w in self.down]
        near: list[list[tuple[int, int]]] = [[] for _ in range(columns * rows)]
        for row in range(rows):
            base = row * columns
            breathe()
            for column in range(columns):
                here = base + column
                if column + 1 < columns:
                    side = _STRAIGHT + right[here]
                    near[here].append((here + 1, side))
                    near[here + 1].append((here, side))
                if row + 1 == rows:
                    continue
                below = here + columns
                straight = _STRAIGHT + down[here]
                near[here].append((below, straight))
                near[below].append((here, straight))
                # Around the corner, by whichever of the two sides has less in the way.
                if column + 1 < columns:
                    far = _SLANTED + min(right[here] + down[here + 1], down[here] + right[below])
                    near[here].append((below + 1, far))
                    near[below + 1].append((here, far))
                    far = _SLANTED + min(right[here] + down[here], down[here + 1] + right[below])
                    near[here + 1].append((below, far))
                    near[below].append((here + 1, far))
        self._near = near

    # --- the way from a spot --------------------------------------------------------------------

    def ways(self, start: int, away: float = 0.0) -> list[int]:
        """How far each cell is from this one by the shortest way, walls included, in fifths of a
        cell, up to ``FAR_M``; ``_FAR`` beyond."""
        unit = self.step / 5
        known = self._ways.get((start, round(away / unit)))
        if known is not None:
            return known
        most = round(FAR_M / unit)
        first = round(away / unit)
        far = [_FAR] * len(self.room)
        near = self._near
        if first <= most:
            rings: list[list[int]] = [[] for _ in range(most + 1)]
            rings[first].append(start)
            far[start] = first
            for so_far in range(first, most + 1):
                for index in rings[so_far]:
                    if far[index] < so_far:
                        continue
                    for other, more in near[index]:
                        total = so_far + more
                        if total < far[other] and total <= most:
                            far[other] = total
                            rings[total].append(other)
        if len(self._ways) >= _KEPT:
            self._ways.clear()
        self._ways[start, first] = far
        return far

    def reach(self, samples: Sequence[Sample]) -> Reach:
        """The nearest spots of every cell, all found in one go: from each spot at the same time,
        and a cell that already has its own does not let the farther ones through."""
        unit = self.step / 5
        starts = tuple((self.cell(s.at), round(s.away / unit)) for s in samples)
        known = self._reaches.get(starts)
        if known is None:
            if len(self._reaches) >= _KEPT // 8:
                self._reaches.clear()
            known = self._reaches[starts] = self._reach(starts, round(FAR_M / unit))
        return known

    def _reach(self, starts: Sequence[tuple[int, int]], most: int) -> Reach:
        count = len(starts)
        size = len(self.room)
        far = array("H", b"\xff\xff") * (size * count)  # of each cell from each spot
        full = [0] * size
        cells: list[int] = []
        spots: list[int] = []
        ways: list[int] = []
        rings: list[list[int]] = [[] for _ in range(most + 1)]
        for spot, (cell, first) in enumerate(starts):
            if first <= most:
                far[cell * count + spot] = first
                rings[first].append(cell * count + spot)
        near = self._near
        for so_far in range(most + 1):
            breathe()
            for both in rings[so_far]:
                if far[both] < so_far:
                    continue
                cell, spot = divmod(both, count)
                if full[cell] >= NEAR_SPOTS:
                    continue
                full[cell] += 1
                cells.append(cell)
                spots.append(spot)
                ways.append(so_far)
                for other, more in near[cell]:
                    total = so_far + more
                    if total <= most and full[other] < NEAR_SPOTS:
                        there = other * count + spot
                        if total < far[there]:
                            far[there] = total
                            rings[total].append(there)
            rings[so_far] = []
        return Reach(cells, spots, ways)

    def nearest(self, start: int, spots: dict[int, list[tuple[int, int]]]) -> list[tuple[int, int]]:
        """The spots nearest to a cell, as (which, how far). ``spots``: for each cell with some,
        which ones and the way each already has behind it. It stops as soon as it has enough."""
        most = round(FAR_M / (self.step / 5))
        far = {start: 0}
        rings: list[list[int]] = [[] for _ in range(most + 1)]
        rings[0].append(start)
        found: list[tuple[int, int]] = []
        near = self._near
        for so_far in range(most + 1):
            if so_far % 4 == 0:
                breathe()
            for index in rings[so_far]:
                if index < 0:
                    found.append((-1 - index, so_far))
                    continue
                if far[index] < so_far:
                    continue
                for which, away in spots.get(index, ()):
                    if away == 0:
                        found.append((which, so_far))
                    elif so_far + away <= most:
                        rings[so_far + away].append(-1 - which)
                for other, more in near[index]:
                    total = so_far + more
                    if total <= most and total < far.get(other, _FAR):
                        far[other] = total
                        rings[total].append(other)
            if len(found) >= NEAR_SPOTS:
                break
        return found[:NEAR_SPOTS]

    def distance(self, a: Sequence[float], b: Sequence[float]) -> float:
        """In meters, walls included; infinite beyond ``FAR_M``."""
        far = self.ways(self.cell(a))[self.cell(b)]
        return math.inf if far == _FAR else far * self.step / 5

    def room_name(self, point: Point) -> str | None:
        """The name written in the room where ``point`` is; the nearest one, in a room with two."""
        room = shapes.room_at(self.floor, (point[0] * 1000, point[1] * 1000))
        return room.name if room else None

    @property
    def cells_inside(self) -> list[int]:
        if self.inside is None:
            return list(range(len(self.room)))
        return [i for i, inside in enumerate(self.inside) if inside]


class _Drawn:
    """What the grid of a floor depends on. Naming a room or moving a sofa changes none of it."""

    __slots__ = ("_hash", "around", "floor", "materials", "parts", "usual")

    def __init__(self, floor: Floor, around: Sequence[float], usual: str, materials: bool) -> None:
        self.floor, self.around, self.usual, self.materials = floor, around, usual, materials
        heavy = tuple(t for t in floor.things if t.kind in IN_THE_WAY) if materials else ()
        self.parts = (floor.walls, floor.openings, tuple(floor.corners.items()), heavy,
                      tuple(around), usual, materials)  # fmt: skip
        self._hash = hash(self.parts)

    def __hash__(self) -> int:
        return self._hash

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Drawn) and self.parts == other.parts


@lru_cache(maxsize=8)
def _made(drawn: _Drawn) -> Ground:
    return Ground._of(drawn.floor, drawn.around, drawn.usual, drawn.materials)


@lru_cache(maxsize=16)
def _table(step: float) -> tuple[float, ...]:
    """What each length weighs, once: there are far fewer lengths than cells."""
    unit = step / 5
    return tuple(1.0 / ((n * unit) ** 2 + 0.15) for n in range(round(FAR_M / unit) + 1))


def merged(samples: Iterable[Sample]) -> list[Sample]:
    """One for each spot: the median of what was measured there."""
    at: dict[tuple[Point, float], list[float]] = defaultdict(list)
    for sample in samples:
        at[sample.at, sample.away].append(sample.value)
    return [Sample(p, statistics.median(values), away) for (p, away), values in at.items()]


def gathered(ground: Ground, samples: Iterable[Sample], most: int = MOST_SPOTS) -> list[Sample]:
    """The spots, one for each place. With too many, the ones close together in the same room
    become one: where most of them are, with the median of what they say."""
    alone = merged(samples)
    tile = TILE_M
    found = alone
    breathe()
    while len(found) > most:
        groups: dict[tuple[int, int, int, float], list[Sample]] = defaultdict(list)
        for each in alone:
            room = ground.room[ground.cell(each.at)]
            at = int(each.at[0] // tile), int(each.at[1] // tile)
            groups[room, at[0], at[1], each.away].append(each)
        found = []
        for (*_, away), together in groups.items():
            x = sum(s.at[0] for s in together) / len(together)
            y = sum(s.at[1] for s in together) / len(together)
            middle = min(together, key=lambda s: math.dist(s.at, (x, y)))
            found.append(Sample(middle.at, statistics.median(s.value for s in together), away))
        tile *= 1.25
    return found


def smoothed(
    ground: Ground, values: list[float | None], certainty: list[float], times: int = SMOOTH
) -> tuple[list[float | None], list[float]]:
    """Each cell with the ones around it, never across a wall. The ways are made of straight and
    slanted steps, and without this the map shows their corners."""
    columns, right, down = ground.columns, ground.right, ground.down
    last = len(values)
    beside: list[tuple[int, ...]] = []
    known = [i for i, v in enumerate(values) if v is not None]
    for index in known:
        found = []
        if (index + 1) % columns and not right[index] and values[index + 1] is not None:
            found.append(index + 1)
        if index % columns and not right[index - 1] and values[index - 1] is not None:
            found.append(index - 1)
        if index + columns < last and not down[index] and values[index + columns] is not None:
            found.append(index + columns)
        if index >= columns and not down[index - columns] and values[index - columns] is not None:
            found.append(index - columns)
        beside.append(tuple(found))
    plain: list[float] = [0.0 if v is None else v for v in values]
    sure = certainty
    for _ in range(times):
        breathe()
        new_plain, new_sure = plain[:], sure[:]
        for index, others in zip(known, beside, strict=True):
            total, certain = plain[index], sure[index]
            for other in others:
                total += plain[other]
                certain += sure[other]
            count = len(others) + 1
            new_plain[index], new_sure[index] = total / count, certain / count
        plain, sure = new_plain, new_sure
    done: list[float | None] = [None] * last
    for index in known:
        done[index] = plain[index]
    return done, sure


def _outside(point: Point, ring: Sequence[Point]) -> float:
    """How far a place is from a rectangle; 0 when it is in it."""
    a, b, _, d = ring
    wide, high = math.dist(a, b) or 1.0, math.dist(a, d) or 1.0
    x = ((point[0] - a[0]) * (b[0] - a[0]) + (point[1] - a[1]) * (b[1] - a[1])) / wide
    y = ((point[0] - a[0]) * (d[0] - a[0]) + (point[1] - a[1]) * (d[1] - a[1])) / high
    return math.hypot(max(0.0, -x, x - wide), max(0.0, -y, y - high))


def heat(ground: Ground, samples: Sequence[Sample]) -> Heat:
    """The color of the home, from what was measured at some of its places."""
    size = len(ground.room)
    unit = ground.step / 5
    table = _table(ground.step)
    known = gathered(ground, samples)
    reach = ground.reach(known)
    numbers = [s.value for s in known]
    totals, weights, nearest = [0.0] * size, [0.0] * size, [_FAR] * size
    heard = zip(reach.cells, reach.spots, reach.ways, strict=True)
    for cell, spot, way in unhurried(heard, 8192):
        share = table[way]
        totals[cell] += share * numbers[spot]
        weights[cell] += share
        if nearest[cell] == _FAR:
            nearest[cell] = way  # the first to get there is the nearest
    inside = ground.inside
    if inside is not None:
        for index, within in enumerate(inside):
            if not within:
                weights[index], nearest[index] = 0.0, _FAR
    values = [t / w if w else None for t, w in zip(totals, weights, strict=True)]
    span = FAR_M - NEAR_M
    certainty = [
        0.0 if n == _FAR else max(0.0, min(1.0, (FAR_M - n * unit) / span)) for n in nearest
    ]
    for index, other in ground.under.items():
        values[index], certainty[index] = values[other], certainty[other]
    smooth, sure = smoothed(ground, values, certainty)
    return Heat(
        ground.left, ground.top, ground.step, ground.columns, ground.rows, tuple(smooth),
        tuple(sure), tuple(inside or ()),
    )  # fmt: skip


# --- how well it does -----------------------------------------------------------------------------


def _by_cell(ground: Ground, samples: Sequence[Sample]) -> dict[int, list[tuple[int, int]]]:
    """Which spots each cell has, and how much way each one already has behind it."""
    unit = ground.step / 5
    found: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for index, sample in enumerate(samples):
        found[ground.cell(sample.at)].append((index, round(sample.away / unit)))
    return dict(found)


def _said(
    ground: Ground, samples: Sequence[Sample], near: Iterable[tuple[int, int]]
) -> float | None:
    table = _table(ground.step)
    total = weights = 0.0
    for index, way in near:
        total += table[way] * samples[index].value
        weights += table[way]
    return total / weights if weights else None


def guess(ground: Ground, samples: Sequence[Sample], at: Point) -> float | None:
    """What the others say of one place, without coloring the whole home."""
    return _said(ground, samples, ground.nearest(ground.cell(at), _by_cell(ground, samples)))


def listeners(
    ground: Ground, alone: Sequence[Sample]
) -> Iterator[tuple[int, list[tuple[int, float]]]]:
    """Each spot taken away in turn: which of the others speak for its place, and how much each one
    weighs. With many spots, some of them all over the home are enough to judge."""
    table = _table(ground.step)
    spots = _by_cell(ground, alone)
    every = max(1, math.ceil(len(alone) / MOST_JUDGES))
    for index in range(0, len(alone), every):
        breathe()
        cell = ground.cell(alone[index].at)
        others = {**spots, cell: [each for each in spots[cell] if each[0] != index]}
        near = [(spot, table[way]) for spot, way in ground.nearest(cell, others)]
        if near:
            yield index, near


def left_out(ground: Ground, samples: Sequence[Sample]) -> list[float]:
    """How wrong the others are about each spot taken away. Nothing for the ones no other says
    anything about."""
    alone = gathered(ground, samples)
    errors = []
    for index, near in listeners(ground, alone):
        said = sum(share * alone[i].value for i, share in near) / sum(share for _, share in near)
        errors.append(abs(said - alone[index].value))
    return errors


def typical_error(ground: Ground, samples: Sequence[Sample]) -> float | None:
    """The median of ``left_out``; ``None`` with too few spots to say."""
    errors = left_out(ground, samples)
    return statistics.median(errors) if len(errors) >= ENOUGH_TO_JUDGE else None


def materials_help(plain: Ground, heavy: Ground, samples: Sequence[Sample]) -> bool:
    """Whether the materials the person chose make this map better, or at least no worse. The
    weights come from a table and homes are not tables: here the spots themselves decide."""
    before, after = typical_error(plain, samples), typical_error(heavy, samples)
    return before is None or after is None or after <= before * 1.05


__all__ = [
    "FAR_M",
    "NEAR_M",
    "NEAR_SPOTS",
    "STOREY_M",
    "WALL_M",
    "Ground",
    "Heat",
    "Reach",
    "Sample",
    "gathered",
    "guess",
    "heat",
    "left_out",
    "listeners",
    "materials_help",
    "merged",
    "smoothed",
    "typical_error",
]
