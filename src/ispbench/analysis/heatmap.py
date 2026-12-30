"""The map of a home: from what was measured at a few spots to a color for every place between them
(docs/metodologia.md, "Mapa da casa").

A signal does not go through a wall as it goes through a door. So the distance between a spot and
another place is the length of the way there, and each wall crossed counts as some meters more. The
value of a place is the average of the spots, each weighing less the farther it is. Far from every
spot nothing is known, and the map says so by fading out: it does not guess.

Plain Python on a grid (docs/adr/0011): the screen smooths it when drawing. The ways are counted in
fifths of a cell, so the shortest one is found by going through lists, without comparing numbers.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from ispbench.analysis.materials import WALL_M, weight
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, FloorPlan, Point, bounds, to_m, to_mm

NEAR_M = 3.0
FAR_M = 7.0
"""Up to ``NEAR_M`` from a spot the color is full; from ``FAR_M`` on there is none."""
MARGIN_M = 0.75
STEP_M = 0.125
MAX_CELLS = 16_000
"""A home of 200 square meters in the finest cells; a bigger one gets bigger cells."""
SMOOTH = 8
STOREY_M = 2.8
"""From one floor to the next."""
ENOUGH_TO_JUDGE = 5
"""Spots needed to know whether the materials help this map."""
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
        left, top = around[0] / 1000 - MARGIN_M, around[1] / 1000 - MARGIN_M
        width, height = around[2] / 1000 + MARGIN_M - left, around[3] / 1000 + MARGIN_M - top
        step = max(STEP_M, math.sqrt(width * height / MAX_CELLS))
        ground = cls(drawn, left, top, step, math.ceil(width / step), math.ceil(height / step))
        ground._find_rooms()
        ground._raise_walls(plan.material if materials else "", materials)
        ground._join()
        return ground

    def cell(self, point: Sequence[float]) -> int:
        """The cell of a place. Beside a wall, the closest one on the same side of it."""
        column = min(self.columns - 1, max(0, int((point[0] - self.left) / self.step)))
        row = min(self.rows - 1, max(0, int((point[1] - self.top) / self.step)))
        index = row * self.columns + column
        if self.inside is None:
            return index
        place = (point[0] * 1000, point[1] * 1000)
        faces = shapes.shape(self.floor).faces
        here = next((i for i, face in enumerate(faces) if face.has(place)), -1)
        if self.room[index] == here:
            return index
        beside = [
            r * self.columns + c
            for r in range(max(0, row - 1), min(self.rows, row + 2))
            for c in range(max(0, column - 1), min(self.columns, column + 2))
        ]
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
            a, b = self.floor.ends(wall)
            heavy = weight(wall.material or usual) if materials else WALL_M
            self._raise(to_m(a), to_m(b), heavy, openings[wall.id])
        if materials:
            for thing in self.floor.things:
                self._stand(thing.kind, [to_m(p) for p in shapes.thing_corners(thing)])

    def _stand(self, kind: str, ring: Sequence[Point]) -> None:
        """A fridge, a big mirror, a tank of water: they are in the way like a wall. Its diagonals,
        and not its sides: what is measured beside one says nothing of the inside of it."""
        if kind not in ("fridge", "mirror", "aquarium"):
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
        self._ways[start, first] = far
        return far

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


def merged(samples: Iterable[Sample]) -> list[Sample]:
    """One for each spot: the median of what was measured there."""
    at: dict[tuple[Point, float], list[float]] = defaultdict(list)
    for sample in samples:
        at[sample.at, sample.away].append(sample.value)
    return [Sample(p, statistics.median(values), away) for (p, away), values in at.items()]


def smoothed(
    ground: Ground, values: list[float | None], certainty: list[float]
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
    for _ in range(SMOOTH):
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
    # What each length weighs, once: there are far fewer lengths than cells.
    most = round(FAR_M / unit)
    table = [1.0 / ((n * unit) ** 2 + 0.15) for n in range(most + 1)]
    totals, weights, nearest = [0.0] * size, [0.0] * size, [_FAR] * size
    inside = ground.inside
    for sample in merged(samples):
        ways, value = ground.ways(ground.cell(sample.at), sample.away), sample.value
        for index, way in enumerate(ways):
            if way > most or (inside is not None and not inside[index]):
                continue
            share = table[way]
            totals[index] += share * value
            weights[index] += share
            if way < nearest[index]:
                nearest[index] = way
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


def guess(ground: Ground, samples: Sequence[Sample], at: Point) -> float | None:
    """What the others say of one place, without coloring the whole home."""
    unit = ground.step / 5
    ways = ground.ways(ground.cell(at))
    total = weights = 0.0
    for sample in samples:
        way = ways[ground.cell(sample.at)]
        if way == _FAR:
            continue
        share = 1.0 / ((way * unit + sample.away) ** 2 + 0.15)
        total += share * sample.value
        weights += share
    return total / weights if weights else None


def left_out(ground: Ground, samples: Sequence[Sample]) -> list[float]:
    """Each spot taken away in turn: how wrong the others are about it. Empty for the ones no other
    says anything about."""
    alone = merged(samples)
    errors = []
    for index, sample in enumerate(alone):
        said = guess(ground, alone[:index] + alone[index + 1 :], sample.at)
        if said is not None:
            errors.append(abs(said - sample.value))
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
    "STOREY_M",
    "WALL_M",
    "Ground",
    "Heat",
    "Sample",
    "guess",
    "heat",
    "left_out",
    "materials_help",
    "merged",
    "smoothed",
    "typical_error",
]
