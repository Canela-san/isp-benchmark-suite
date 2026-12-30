"""What if the router were there? The map of a floor with it in another place, and the best one."""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from ispbench import textfmt
from ispbench.analysis.heatmap import Ground, Heat, smoothed
from ispbench.analysis.router import FEWEST, GOOD_DBM, RouterModel, judged
from ispbench.domain import FloorPlan, Medium
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Point, to_m, to_mm
from ispbench.homemap import Place, metric_of
from ispbench.i18n import tr

_MOST_WORK = 900_000
"""Walls to look at while searching for the best place: about a quarter of a second."""
_SOFTER = 6
"""The waves go round the edge of a door: without this it would throw a beam, as light does."""
_FROM_WALL_MM = 300
"""Nobody puts a router inside a wall, where it would seem to be in the two rooms."""
WORTH_PCT = 3.0
"""More of the home with a good signal, for moving the router to be worth it."""


@dataclass(slots=True)
class Guess:
    """The home with the router at ``at``."""

    at: Point
    error: float
    worst: float
    """How far off it is, typically and at worst, on the spots measured."""
    good_pct: float
    """Of the floor, with a good signal."""
    now_pct: float
    """The same, worked out in the same way, where the router is today."""
    rooms: dict[str, float] = field(default_factory=dict)
    """The signal in each room, by the id of its name."""


def walls_counter(floor: Floor) -> Callable[[Point, Point], int]:
    """``homemap.walls_between``, for asking thousands of times."""
    walls = []
    for wall in floor.walls:
        (rx, ry), (sx, sy) = (to_m(p) for p in floor.ends(wall))
        size = math.dist((rx, ry), (sx, sy))
        gaps = tuple(
            (o.at / 1000 / size, (o.at + o.width) / 1000 / size)
            for o in floor.openings if o.wall == wall.id and not o.is_window
        )  # fmt: skip
        walls.append((rx, ry, sx - rx, sy - ry, gaps))

    def count(a: Point, b: Point) -> int:
        ax, ay = a
        dx, dy = b[0] - ax, b[1] - ay
        found = 0
        for rx, ry, wx, wy, gaps in walls:
            turn = dx * wy - dy * wx
            if turn == 0:
                continue
            ox, oy = rx - ax, ry - ay
            t = (ox * wy - oy * wx) / turn
            if not 0 < t < 1:
                continue
            u = (ox * dy - oy * dx) / turn
            if 0 <= u < 1 and not any(low <= u <= high for low, high in gaps):
                found += 1
        return found

    return count


def router_of(plan: FloorPlan, floor: Floor) -> Point | None:
    """The only one there is. With a repeater, nobody knows which of them each place heard."""
    every = [d for f in plan.floors for d in f.routers]
    return to_m(every[0].at) if len(every) == 1 and every[0] in floor.routers else None


def model_of(
    plan: FloorPlan, floor_id: str, found: Sequence[Place]
) -> tuple[RouterModel | None, str]:
    """How the signal falls in this home, or why there is no telling."""
    floor, metric = plan.floor(floor_id), metric_of("signal")
    router = router_of(plan, floor)
    if router is None:
        return None, tr("A conta precisa de um roteador só na planta, e neste andar.")
    count = walls_counter(floor)
    points = tuple(
        (round(math.dist(p.at, router), 3), float(count(router, p.at)), value)
        for p in found
        if p.exact and p.floor == floor_id and p.items[0].run.iface_kind is not Medium.ETHERNET
        and (value := p.value(metric)) is not None
    )  # fmt: skip
    if len(points) < FEWEST:
        return None, tr(
            "Meça o sinal em pelo menos {n} lugares deste andar. Por enquanto são {m}."
        ).format(n=FEWEST, m=len(points))
    model, error = judged(points)
    if model is None:
        return None, tr(
            "Nesta casa a conta não acerta o sinal dos lugares já medidos: erra {n} dB. Por isso "
            "ela não aparece."
        ).format(n=textfmt.number(error or 0.0, 0))
    return model, ""


def _signals(
    ground: Ground, model: RouterModel, router: Point, count: Callable[[Point, Point], int],
    cells: Sequence[int],
) -> list[float]:  # fmt: skip
    found = []
    for index in cells:
        at = ground.center(index)
        found.append(model.signal(math.dist(router, at), count(router, at)))
    return found


def _good(signals: Sequence[float]) -> float:
    return 100 * sum(s >= GOOD_DBM for s in signals) / max(1, len(signals))


def guess(
    plan: FloorPlan, floor_id: str, ground: Ground, model: RouterModel, at: Point
) -> tuple[Heat, Guess]:
    """The colors of a floor with the router at a place, and what they say."""
    floor, cells = plan.floor(floor_id), ground.cells_inside
    count = walls_counter(floor)
    signals = _signals(ground, model, at, count, cells)
    values: list[float | None] = [None] * len(ground.room)
    sure = [0.0] * len(ground.room)
    for index, signal in zip(cells, signals, strict=True):
        values[index], sure[index] = signal, 1.0
    for _ in range(_SOFTER):
        values, sure = smoothed(ground, values, sure)
    today = router_of(plan, floor)
    # A quarter of the cells is plenty for a percentage.
    now = _good(_signals(ground, model, today, count, cells[::4])) if today else 0.0
    made = Guess(at, model.error, model.worst, _good(signals), now)
    by_face: dict[int, list[float]] = {}
    for index, signal in zip(cells, signals, strict=True):
        by_face.setdefault(ground.room[index], []).append(signal)
    faces = shapes.shape(floor).faces
    for room in floor.rooms:
        number = next((i for i, f in enumerate(faces) if f.has(room.inside)), None)
        if number is not None and number in by_face:
            made.rooms[room.id] = statistics.median(by_face[number])
    heat = Heat(ground.left, ground.top, ground.step, ground.columns, ground.rows, tuple(values),
                tuple(sure), tuple(ground.inside or ()))  # fmt: skip
    return heat, made


def best_place(plan: FloorPlan, floor_id: str, ground: Ground, model: RouterModel) -> Point | None:
    """Where most of the floor would have a good signal; ``None`` when where it is will do."""
    floor = plan.floor(floor_id)
    today, count = router_of(plan, floor), walls_counter(floor)
    if today is None or not shapes.closes(floor):
        return None
    inside = ground.cells_inside
    # As many places as cells to judge each one by, within what can be done while one waits.
    each = max(12, min(220, int(math.sqrt(_MOST_WORK / max(1, len(floor.walls))))))
    cells = inside[:: max(1, len(inside) // each)]
    places = [ground.center(i) for i in inside[:: max(1, len(inside) // min(each, 140))]]
    walls = [floor.ends(w) for w in floor.walls]
    clear = [
        p for p in places
        if shapes.face_at(floor, to_mm(p)) is not None
        and all(shapes.off_line(to_mm(p), *ends) >= _FROM_WALL_MM for ends in walls)
    ]  # fmt: skip

    def score(at: Point) -> tuple[float, float]:
        signals = sorted(_signals(ground, model, at, count, cells))
        return _good(signals), signals[len(signals) // 10]

    now = score(today)
    best = max(clear, key=score, default=None)
    if best is None or score(best)[0] < now[0] + WORTH_PCT:
        return None
    return round(best[0], 2), round(best[1], 2)


__all__ = ["Guess", "best_place", "guess", "model_of", "router_of", "walls_counter"]
