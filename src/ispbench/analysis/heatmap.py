"""The map of a home: from what was measured at a few spots to a color for every place between them
(docs/metodologia.md, "Mapa da casa").

A signal does not go through a wall as it goes through a door. So the distance between a spot and
another place is the length of the way there, and each wall crossed counts as some meters more. The
value of a place is the average of the spots, each weighing less the farther it is. Far from every
spot nothing is known, and the map says so by fading out: it does not guess.

Plain Python on a coarse grid (docs/adr/0011): the screen smooths it when drawing.
"""

from __future__ import annotations

import heapq
import math
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from ispbench.domain.floorplan import GRID_M, FloorPlan, Point, Segment, bounds

WALL_M = 4.0
"""What going through a wall adds to the way: about what it takes from a 5 GHz signal."""
NEAR_M = 3.0
FAR_M = 7.0
"""Up to ``NEAR_M`` from a spot the color is full; from ``FAR_M`` on there is none."""
MARGIN_M = 0.75
MAX_CELLS = 7000
SMOOTH = 8
_DOOR_SLACK = 0.12


@dataclass(frozen=True, slots=True)
class Sample:
    at: Point
    value: float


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


@dataclass(slots=True)
class Ground:
    """The home on a grid: which neighbors have a wall between them. It is the slow part, and the
    same for every metric and every new spot, so it is kept while the drawing does not change."""

    plan: FloorPlan
    left: float
    top: float
    step: float
    columns: int
    rows: int
    right_walls: list[int] = field(default_factory=list)
    """Walls between each cell and the one to its right, where there is no door."""
    down_walls: list[int] = field(default_factory=list)
    right_closed: list[bool] = field(default_factory=list)
    """The same with every door shut: what makes a room a room."""
    down_closed: list[bool] = field(default_factory=list)
    inside: list[bool] | None = None
    """``None`` when the walls do not close anything: then there is no outside either."""
    room: list[int] = field(default_factory=list)
    """Cells with the same number can be reached from each other without opening a door."""
    _ways: dict[int, list[float]] = field(default_factory=dict)

    @classmethod
    def of(cls, plan: FloorPlan, others: Iterable[Point] = ()) -> Ground | None:
        """``None`` with nothing to stand on: no drawing and no spots."""
        around = bounds(plan, others)
        if around is None:
            return None
        # Walls are on a grid of their own (``GRID_M``): the cells follow it, so that a wall falls
        # between two of them and never through the middle of one.
        left, top = (math.floor((v - MARGIN_M) / GRID_M) * GRID_M for v in around[:2])
        width, height = around[2] + MARGIN_M - left, around[3] + MARGIN_M - top
        step = GRID_M / 2
        while width * height / step**2 > MAX_CELLS:
            step *= 2
        ground = cls(plan, left, top, step, math.ceil(width / step), math.ceil(height / step))
        ground._raise_walls()
        ground._find_rooms()
        return ground

    def cell(self, point: Point) -> int:
        column = min(self.columns - 1, max(0, int((point[0] - self.left) / self.step)))
        row = min(self.rows - 1, max(0, int((point[1] - self.top) / self.step)))
        return row * self.columns + column

    def center(self, index: int) -> Point:
        row, column = divmod(index, self.columns)
        return self.left + (column + 0.5) * self.step, self.top + (row + 0.5) * self.step

    # --- walls ----------------------------------------------------------------------------------

    def _raise_walls(self) -> None:
        size = self.columns * self.rows
        self.right_walls, self.down_walls = [0] * size, [0] * size
        self.right_closed, self.down_closed = [False] * size, [False] * size
        for wall in self.plan.walls:
            low = self.cell((min(wall.a[0], wall.b[0]), min(wall.a[1], wall.b[1])))
            high = self.cell((max(wall.a[0], wall.b[0]), max(wall.a[1], wall.b[1])))
            first_row, first_column = divmod(low, self.columns)
            last_row, last_column = divmod(high, self.columns)
            for row in range(max(0, first_row - 1), last_row + 1):
                for column in range(max(0, first_column - 1), last_column + 1):
                    self._wall_beside(row * self.columns + column, wall)

    def _wall_beside(self, index: int, wall: Segment) -> None:
        here = self.center(index)
        row, column = divmod(index, self.columns)
        for there, counts, closed, exists in (
            ((here[0] + self.step, here[1]), self.right_walls, self.right_closed,
             column + 1 < self.columns),
            ((here[0], here[1] + self.step), self.down_walls, self.down_closed,
             row + 1 < self.rows),
        ):  # fmt: skip
            where = _crossing(here, there, wall) if exists else None
            if where is None:
                continue
            closed[index] = True
            if not any(_on(where, door) for door in self.plan.doors):
                counts[index] = 1  # two walls drawn one over the other are one

    def steps(self, index: int, *, doors_open: bool) -> list[tuple[int, int]]:
        """The four neighbors of a cell and the walls on the way."""
        row, column = divmod(index, self.columns)
        right = self.right_walls if doors_open else self.right_closed
        down = self.down_walls if doors_open else self.down_closed
        found = []
        if column + 1 < self.columns:
            found.append((index + 1, int(right[index])))
        if column:
            found.append((index - 1, int(right[index - 1])))
        if row + 1 < self.rows:
            found.append((index + self.columns, int(down[index])))
        if row:
            found.append((index - self.columns, int(down[index - self.columns])))
        return found

    def _find_rooms(self) -> None:
        self.room = [-1] * (self.columns * self.rows)
        number = 0
        for start in range(len(self.room)):
            if self.room[start] >= 0:
                continue
            self.room[start] = number
            pending = [start]
            while pending:
                for other, walls in self.steps(pending.pop(), doors_open=False):
                    if not walls and self.room[other] < 0:
                        self.room[other] = number
                        pending.append(other)
            number += 1
        outside = self.room[0]  # the margin goes all around
        if number > 1:
            self.inside = [room != outside for room in self.room]

    def room_name(self, point: Point) -> str | None:
        """The name written in the room where ``point`` is; the nearest one, in a room with two."""
        here = self.room[self.cell(point)]
        if self.inside is None or not self.inside[self.cell(point)]:
            return None
        names = [r for r in self.plan.rooms if self.room[self.cell(r.at)] == here]
        best = min(names, key=lambda r: math.dist(r.at, point), default=None)
        return best.name if best else None

    # --- the way from a spot --------------------------------------------------------------------

    def ways(self, start: int) -> list[float]:
        """The length of the shortest way from a cell to each other one, walls included, up to
        ``FAR_M``; infinite beyond."""
        known = self._ways.get(start)
        if known is not None:
            return known
        far = [math.inf] * len(self.room)
        far[start] = 0.0
        queue = [(0.0, start)]
        straight, slanted = self.step, self.step * math.sqrt(2)
        columns, right, down = self.columns, self.right_walls, self.down_walls
        while queue:
            so_far, index = heapq.heappop(queue)
            if so_far > far[index]:
                continue
            for other, walls in self.steps(index, doors_open=True):
                total = so_far + straight + walls * WALL_M
                if total < far[other] and total <= FAR_M:
                    far[other] = total
                    heapq.heappush(queue, (total, other))
            row, column = divmod(index, columns)
            for down_too, right_too in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                r, c = row + down_too, column + right_too
                if not (0 <= r < self.rows and 0 <= c < columns):
                    continue
                other = r * columns + c
                side, below = row * columns + c, r * columns + column
                # Around the corner, by whichever of the two sides has fewer walls.
                along = right[min(index, side)] + down[min(side, other)]
                across = down[min(index, below)] + right[min(below, other)]
                total = so_far + slanted + min(along, across) * WALL_M
                if total < far[other] and total <= FAR_M:
                    far[other] = total
                    heapq.heappush(queue, (total, other))
        self._ways[start] = far
        return far


def _crossing(p: Point, q: Point, wall: Segment) -> Point | None:
    """Where the step from ``p`` to ``q`` goes through ``wall``."""
    rx, ry = q[0] - p[0], q[1] - p[1]
    sx, sy = wall.b[0] - wall.a[0], wall.b[1] - wall.a[1]
    turn = rx * sy - ry * sx
    if turn == 0:
        return None
    dx, dy = wall.a[0] - p[0], wall.a[1] - p[1]
    t = (dx * sy - dy * sx) / turn
    u = (dx * ry - dy * rx) / turn
    if not (0 <= t < 1 and 0 <= u <= 1):
        return None
    return p[0] + t * rx, p[1] + t * ry


def _on(point: Point, door: Segment) -> bool:
    size = door.length
    along = math.dist(door.a, point) + math.dist(point, door.b)
    return along <= size + 2 * _DOOR_SLACK


def merged(samples: Iterable[Sample]) -> list[Sample]:
    """One for each spot: the median of what was measured there."""
    at: dict[Point, list[float]] = defaultdict(list)
    for sample in samples:
        at[sample.at].append(sample.value)
    return [Sample(point, statistics.median(values)) for point, values in at.items()]


def _smoothed(
    ground: Ground, values: list[float | None], certainty: list[float]
) -> tuple[list[float | None], list[float]]:
    """Each cell with the ones around it, never across a wall. The ways are made of straight and
    slanted steps, and without this the map shows their corners."""
    new_values, new_certainty = list(values), list(certainty)
    for index, value in enumerate(values):
        if value is None:
            continue
        total, sure, count = value, certainty[index], 1
        for other, walls in ground.steps(index, doors_open=True):
            beside = values[other]
            if not walls and beside is not None:
                total, sure, count = total + beside, sure + certainty[other], count + 1
        new_values[index], new_certainty[index] = total / count, sure / count
    return new_values, new_certainty


def heat(ground: Ground, samples: Sequence[Sample]) -> Heat:
    """The color of the home, from what was measured at some of its places."""
    spots = [(ground.ways(ground.cell(s.at)), s.value) for s in merged(samples)]
    values: list[float | None] = []
    certainty: list[float] = []
    for index in range(len(ground.room)):
        total = weights = 0.0
        nearest = math.inf
        if ground.inside is None or ground.inside[index]:
            for far, value in spots:
                way = far[index]
                if way == math.inf:
                    continue
                nearest = min(nearest, way)
                weight = 1.0 / (way * way + 0.15)
                total += weight * value
                weights += weight
        values.append(total / weights if weights else None)
        known = (FAR_M - nearest) / (FAR_M - NEAR_M) if weights else 0.0
        certainty.append(max(0.0, min(1.0, known)))
    for _ in range(SMOOTH):
        values, certainty = _smoothed(ground, values, certainty)
    return Heat(
        ground.left,
        ground.top,
        ground.step,
        ground.columns,
        ground.rows,
        tuple(values),
        tuple(certainty),
    )


__all__ = ["FAR_M", "NEAR_M", "WALL_M", "Ground", "Heat", "Sample", "heat", "merged"]
