"""The Wi-Fi of a home worked out from its plan: where the devices are, what the walls are made of
and, when there are any, the spots measured. It answers "and if the router were there?", and it
also helps the measured map between one spot and the next (docs/adr/0023)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

from ispbench.analysis.heatmap import (
    STOREY_M,
    Ground,
    Heat,
    Sample,
    gathered,
    heat,
    listeners,
    smoothed,
)
from ispbench.analysis.propagation import (
    BANDS,
    ENOUGH,
    FAIR_DBM,
    GOOD_DBM,
    STRONGEST_DBM,
    WEAKEST_DBM,
    Air,
    Leaning,
    Spot,
    Way,
    carried,
    learned,
    loss_db,
    way,
)
from ispbench.calm import breathe
from ispbench.domain import FloorPlan, Medium, Run
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Point, to_m, to_mm
from ispbench.domain.furniture import IN_THE_WAY
from ispbench.homemap import Place, metric_of
from ispbench.netinfo.wifi import band_of

_SOFTER = 14
"""The waves go round the edge of a door: without this it would throw a beam, as light does."""
_FROM_WALL_MM = 300
"""Nobody puts a router inside a wall, where it would seem to be in the two rooms."""
WORTH_PCT = 3.0
"""More of the home with a good signal, for moving a device to be worth it."""
_CANDIDATES, _JUDGES = 150, 160
_BINS = 180
_HELPS = 0.93
"""The router goes into the map when the spots are guessed at least this much better with it."""


@dataclass(frozen=True, slots=True)
class Source:
    """Something that gives Wi-Fi."""

    id: str
    at: Point
    floor: str
    kind: str = "router"
    name: str = ""


def sources_of(plan: FloorPlan) -> tuple[Source, ...]:
    """The ones drawn, the router first."""
    found = [
        Source(d.id, to_m(d.at), f.id, d.kind, d.name)
        for f in plan.floors for d in f.devices if d.kind in ("router", "repeater")
    ]  # fmt: skip
    return tuple(sorted(found, key=lambda s: s.kind != "router"))


# --- the way through the walls --------------------------------------------------------------------

type _Wall = tuple[float, float, float, float, float, tuple[tuple[float, float, float], ...]]


def _walls(floor: Floor, usual: str, band: str) -> list[_Wall]:
    """Where each one starts, where it goes, what it takes, and its doors and windows."""
    made: list[_Wall] = []
    for wall in floor.walls:
        a, b = (to_m(p) for p in floor.ends(wall))
        size = math.dist(a, b)
        if not size or wall.over:
            continue
        gaps = []
        for each in floor.openings:
            if each.wall != wall.id:
                continue
            if each.is_window:
                lost = loss_db(each.material or "glass", band)
            else:  # a door of which nothing was said stays open
                lost = loss_db(each.material, band) if each.material else 0.0
            gaps.append((each.at / 1000 / size, (each.at + each.width) / 1000 / size, lost))
        made.append((*a, b[0] - a[0], b[1] - a[1], loss_db(wall.material or usual, band),
                     tuple(gaps)))  # fmt: skip
    for thing in floor.things:
        if thing.kind in IN_THE_WAY:  # as a sheet of metal along its longest side
            p, q, r, s = (to_m(c) for c in shapes.thing_corners(thing))
            if math.dist(p, q) < math.dist(q, r):
                p, q, r, s = q, r, s, p
            a, b = ((p[0] + s[0]) / 2, (p[1] + s[1]) / 2), ((q[0] + r[0]) / 2, (q[1] + r[1]) / 2)
            made.append((*a, b[0] - a[0], b[1] - a[1], loss_db("metal", band), ()))
    return made


class Shadows:
    """What the walls take on the straight way from one place to any other. Asked thousands of
    times, so each direction already knows the few walls that are in it."""

    def __init__(self, walls: Sequence[_Wall], at: Point) -> None:
        self.at = at
        self.bins: list[list[_Wall]] = [[] for _ in range(_BINS)]
        ox, oy = at
        unit = 2 * math.pi / _BINS
        for x, y, wx, wy, lost, gaps in walls:
            rx, ry = x - ox, y - oy
            start = math.atan2(ry, rx)
            turn = math.remainder(math.atan2(ry + wy, rx + wx) - start, 2 * math.pi)
            low, high = min(start, start + turn), max(start, start + turn)
            first, last = math.floor((low + math.pi) / unit), math.floor((high + math.pi) / unit)
            each = (rx, ry, wx, wy, lost, gaps)
            for index in range(first, min(last, first + _BINS - 1) + 1):
                self.bins[index % _BINS].append(each)

    def lost(self, x: float, y: float) -> float:
        dx, dy = x - self.at[0], y - self.at[1]
        total = 0.0
        for rx, ry, wx, wy, lost, gaps in self.bins[
            int((math.atan2(dy, dx) + math.pi) * _BINS / (2 * math.pi)) % _BINS
        ]:
            turn = dx * wy - dy * wx
            if turn == 0 or not 0 < (rx * wy - ry * wx) / turn < 1:
                continue
            u = (rx * dy - ry * dx) / turn
            if 0 <= u < 1:
                for low, high, less in gaps:
                    if low <= u <= high:
                        lost = less
                        break
                total += lost
        return total


class Paths:
    """From each device to any place of one floor."""

    def __init__(
        self, plan: FloorPlan, floor_id: str, sources: Sequence[Source], band: str
    ) -> None:
        floor = plan.floor(floor_id)
        walls = _walls(floor, plan.material, band)
        names = [f.id for f in plan.floors]
        here = names.index(floor.id)
        self.parts = []
        for each in sources:
            there = names.index(each.floor) if each.floor in names else here
            low, high = sorted((here, there))
            slabs = sum(
                loss_db(f.slab or "concrete", band) for f in plan.floors[low + 1 : high + 1]
            )
            # Coming from above, only the last stretch goes through the walls of this floor.
            share = 1.0 if here == there else 0.5
            self.parts.append((Shadows(walls, each.at), each.at, STOREY_M * (high - low), slabs,
                               share))  # fmt: skip

    def __call__(self, x: float, y: float) -> tuple[Way, ...]:
        return tuple(
            way(math.hypot(x - at[0], y - at[1], up), slabs + share * shadows.lost(x, y))
            for shadows, at, up, slabs, share in self.parts
        )


# --- what is known of this home -------------------------------------------------------------------


def band_name(run: Run) -> str:
    """The band a run was made in; the most common one when the system does not say, and nothing for
    the cable."""
    if run.iface_kind is not Medium.WIFI:
        return ""
    return {2.4: "2.4", 5: "5", 6: "6"}.get(band_of(run.wifi_freq_mhz) or 5, "5")


def band_of_place(place: Place) -> str:
    """By its newest run."""
    return band_name(place.items[0].run)


def spots_of(
    plan: FloorPlan, sources: Sequence[Source], found: Iterable[Place], band: str
) -> tuple[Spot, ...]:
    metric = metric_of("signal")
    paths: dict[str, Paths] = {}
    spots: list[Spot] = []
    for place in found:
        value = place.value(metric)
        if not place.exact or value is None or band_of_place(place) != band:
            continue
        if place.floor not in paths:
            paths[place.floor] = Paths(plan, place.floor, sources, band)
        ways = paths[place.floor](*place.at)
        spots.append((tuple((round(f, 4), round(w, 2)) for f, w in ways), value))
    return tuple(spots)


def air_of(
    plan: FloorPlan, found: Sequence[Place], band: str, sources: Sequence[Source]
) -> Air:  # fmt: skip
    """The Wi-Fi of this home in a band, from where the devices are and the spots measured. Without
    spots in this band, from the band that has the most."""
    if not sources:
        return learned((), band)
    counts = {b: sum(band_of_place(p) == b for p in found if p.exact) for b in BANDS}
    known = band if counts[band] else max(BANDS, key=lambda b: counts[b])
    return carried(learned(spots_of(plan, sources, found, known), known), band)


# --- the simulation -------------------------------------------------------------------------------


@dataclass(slots=True)
class Simulated:
    heat: Heat
    """The signal at each cell, in dBm."""
    nodes: list[int]
    """Which of the devices serves each cell; -1 out of the home."""
    good_pct: float = 0.0
    fair_pct: float = 0.0
    """Of the floor: with a good signal, and with one that will do."""
    rooms: dict[str, float] = field(default_factory=dict)
    """The middle of each room, by the id of its name."""


def simulate(
    plan: FloorPlan, floor_id: str, ground: Ground, air: Air, sources: Sequence[Source]
) -> Simulated:
    floor, cells = plan.floor(floor_id), ground.cells_inside
    size = len(ground.room)
    values: list[float | None] = [None] * size
    sure, nodes = [0.0] * size, [-1] * size
    paths, law = Paths(plan, floor_id, sources, air.band), air.law
    for count, index in enumerate(cells):
        if count % 64 == 0:
            breathe()
        ways = paths(*ground.center(index))
        values[index], sure[index] = law.signal(ways), 1.0
        nodes[index] = law.best(ways) if len(ways) > 1 else 0
    values, sure = smoothed(ground, values, sure, times=_SOFTER)
    made = Simulated(
        Heat(ground.left, ground.top, ground.step, ground.columns, ground.rows, tuple(values),
             tuple(sure), tuple(ground.inside or ())), nodes,
    )  # fmt: skip
    signals = [v for i in cells if (v := values[i]) is not None]
    if signals:
        made.good_pct = 100 * sum(s >= GOOD_DBM for s in signals) / len(signals)
        made.fair_pct = 100 * sum(s >= FAIR_DBM for s in signals) / len(signals)
    by_face: dict[int, list[float]] = {}
    for index in cells:
        value = values[index]
        if value is not None:
            by_face.setdefault(ground.room[index], []).append(value)
    faces = shapes.shape(floor).faces
    for room in floor.rooms:
        number = next((i for i, f in enumerate(faces) if f.has(room.inside)), None)
        if number is not None and number in by_face:
            made.rooms[room.id] = statistics.median(by_face[number])
    return made


def _spread(cells: Sequence[int], most: int) -> Sequence[int]:
    return cells[:: max(1, math.ceil(len(cells) / most))]


def _clear(floor: Floor, ground: Ground) -> list[Point]:
    """Places where a device could stand."""
    walls = [floor.ends(w) for w in floor.walls]
    found = []
    for index in _spread(ground.cells_inside, _CANDIDATES):
        at = to_mm(ground.center(index))
        if shapes.face_at(floor, at) is not None and all(
            shapes.off_line(at, *ends) >= _FROM_WALL_MM for ends in walls
        ):
            found.append(ground.center(index))
    return found


def best_place(
    plan: FloorPlan, floor_id: str, ground: Ground, air: Air, sources: Sequence[Source], name: str
) -> tuple[Point, float] | None:
    """Where one of the devices does most for the floor, the others staying where they are, and how
    much more of it gets a good signal. ``None`` when where it is will do."""
    floor = plan.floor(floor_id)
    if not shapes.closes(floor):
        return None
    mine = next((s for s in sources if s.id == name), None)
    others = [s for s in sources if s.id != name]
    points = [ground.center(i) for i in _spread(ground.cells_inside, _JUDGES)]
    law = air.law
    fixed = [-math.inf] * len(points)
    if others:
        paths = Paths(plan, floor_id, others, air.band)
        fixed = [law.signal(paths(*p)) for p in points]
    walls = _walls(floor, plan.material, air.band)

    def score(at: Point) -> tuple[float, float]:
        breathe()
        shadows = Shadows(walls, at)
        signals = sorted(
            max(before, law.signal((way(math.dist(at, p), shadows.lost(*p)),)))
            for before, p in zip(fixed, points, strict=True)
        )
        good = 100 * sum(s >= GOOD_DBM for s in signals) / len(signals)
        return good, signals[len(signals) // 10]

    now = score(mine.at) if mine is not None and mine.floor == floor_id else (
        (100 * sum(s >= GOOD_DBM for s in fixed) / max(1, len(fixed)), -math.inf))  # fmt: skip
    best = max(((score(p), p) for p in _clear(floor, ground)), default=None)
    if best is None or best[0][0] < now[0] + WORTH_PCT:
        return None
    (good, _), at = best
    return (round(at[0], 2), round(at[1], 2)), good - now[0]


def likely_router(plan: FloorPlan, floor_id: str, ground: Ground, found: Sequence[Place]) -> Point:
    """Where the router seems to be, on a plan without one: where the spots fit best, or the middle
    of the home when there are too few."""
    floor = plan.floor(floor_id)
    here = [p for p in found if p.floor == floor_id]
    counts = {b: sum(band_of_place(p) == b for p in here if p.exact) for b in BANDS}
    band = max(BANDS, key=lambda b: counts[b])
    places = _clear(floor, ground) or [ground.center(i) for i in ground.cells_inside[:1]]
    left, right = min(p[0] for p in places), max(p[0] for p in places)
    top, bottom = min(p[1] for p in places), max(p[1] for p in places)
    middle = min(places, key=lambda p: math.dist(p, ((left + right) / 2, (top + bottom) / 2)))
    if counts[band] < ENOUGH:
        return middle
    metric = metric_of("signal")
    known = [(p.at, v) for p in here if p.exact and band_of_place(p) == band
             and (v := p.value(metric)) is not None]  # fmt: skip
    walls = _walls(floor, plan.material, band)

    def missed(at: Point) -> float:
        breathe()
        shadows = Shadows(walls, at)
        spots = [((way(math.dist(at, p), shadows.lost(*p)),), v) for p, v in known]
        law = Leaning(spots, band).law()
        return sum(abs(law.signal(ways) - v) for ways, v in spots)

    return min(places, key=missed)


# --- helping the measured map ---------------------------------------------------------------------


@dataclass(slots=True)
class Trend:
    """How the signal falls in this home, for the map to paint with it between the spots."""

    values: list[float | None]
    """At each cell."""
    at_spots: dict[Sample, float]
    error: float
    before: float
    """How far off the map typically is with it, and without it."""


def trend_of(
    plan: FloorPlan, floor_id: str, ground: Ground, found: Sequence[Place]
) -> Trend | None:
    """``None`` when there is no device on the plan, too few spots, or when the spots themselves say
    that the map does better without it."""
    sources = sources_of(plan)
    here = [p for p in found if p.floor == floor_id]
    bands = {band_of_place(p) for p in here}
    if not sources or len(bands) != 1 or "" in bands:
        return None
    (band,) = bands
    metric = metric_of("signal")
    samples = [Sample(p.at, v) for p in here if (v := p.value(metric)) is not None]
    alone = gathered(ground, samples)
    if len(alone) < ENOUGH:
        return None
    paths = Paths(plan, floor_id, sources, band)
    leaning = Leaning([(paths(*s.at), s.value) for s in alone], band)
    with_it, without = [], []
    for index, near in listeners(ground, alone):
        law = leaning.law(index)
        ways = [((-row[1], -row[2]),) for row, _ in leaning.rows]
        total = sum(share for _, share in near)
        value = alone[index].value
        without.append(abs(sum(share * alone[i].value for i, share in near) / total - value))
        rest = sum(share * (alone[i].value - law.signal(ways[i])) for i, share in near) / total
        with_it.append(abs(law.signal(ways[index]) + rest - value))
    if len(with_it) < ENOUGH or statistics.mean(with_it) > _HELPS * statistics.mean(without):
        return None
    law = leaning.law()
    values: list[float | None] = [None] * len(ground.room)
    for count, index in enumerate(ground.cells_inside):
        if count % 64 == 0:
            breathe()
        values[index] = law.signal(paths(*ground.center(index)))
    values, _ = smoothed(ground, values, [1.0] * len(values), times=_SOFTER // 2)
    at_spots = {}
    for sample in samples:
        shown = values[ground.cell(sample.at)]
        at_spots[sample] = law.signal(paths(*sample.at)) if shown is None else shown
    return Trend(values, at_spots, statistics.median(with_it), statistics.median(without))


def painted(ground: Ground, samples: Sequence[Sample], trend: Trend) -> Heat:
    """The measured map: each spot says how much it strays from the rule, and the rule gives the
    shape in between. At the spots, the numbers are the measured ones."""
    strays = [replace(s, value=s.value - trend.at_spots.get(s, s.value)) for s in samples
              if s in trend.at_spots]  # fmt: skip
    made = heat(ground, strays)
    values = tuple(
        None if v is None or t is None else max(WEAKEST_DBM, min(STRONGEST_DBM, t + v))
        for t, v in zip(trend.values, made.values, strict=True)
    )
    return replace(made, values=values)


__all__ = [
    "Paths", "Shadows", "Simulated", "Source", "Trend", "air_of", "band_name", "band_of_place",
    "best_place", "likely_router", "painted", "simulate", "sources_of", "spots_of", "trend_of",
]  # fmt: skip
