"""The Wi-Fi of a home worked out from its plan: where the devices are, what the walls are made of
and, when there are any, the spots measured. It answers "and if the router were there?", and it
also helps the measured map between one spot and the next (docs/adr/0023)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from dataclasses import field as made_of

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
    BLIND_DB,
    ENOUGH,
    FAIR_DBM,
    GOOD_DBM,
    STRONGEST_DBM,
    WEAKEST_DBM,
    Air,
    Law,
    Leaning,
    Way,
    loss_db,
    way,
)
from ispbench.analysis.tomography import (
    MOST_LINKS,
    SCALE,
    Crossing,
    Field,
    Held,
    Home,
    Link,
    Tomography,
    typical,
)
from ispbench.calm import breathe
from ispbench.domain import FloorPlan, Medium, Run
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Device, Floor, Point, bounds, to_m, to_mm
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


def sources_of(plan: FloorPlan, moment: str = "") -> tuple[Source, ...]:
    """The ones drawn, the router first; with ``moment``, where they were then."""
    found = []
    for floor in plan.floors:
        for device in floor.devices:
            if device.kind not in ("router", "repeater"):
                continue
            place = device.place(moment, floor.id) if moment else (device.at, floor.id)
            if place is not None:
                at, name = place
                found.append(Source(device.id, to_m(at), name, device.kind, device.name))
    return tuple(sorted(found, key=lambda s: s.kind != "router"))


def moves_of(plan: FloorPlan) -> list[str]:
    """The moments when a device came or went to another place, in order."""
    found = set()
    for floor in plan.floors:
        for device in floor.devices:
            if device.kind in ("router", "repeater"):
                found |= {s.until for s in device.before} | ({device.since} - {""})
    return sorted(found)


# --- the way through the walls --------------------------------------------------------------------

type _Wall = tuple[float, float, float, float, float, tuple[tuple[float, float, float], ...], str]


def _walls(floor: Floor, usual: str, band: str, held: Held | None = None) -> list[_Wall]:
    """Where each one starts, where it goes, what it takes, its doors and windows, and its name.
    With ``held``, what it takes in this home instead of by the table."""

    def takes(material: str, name: str = "") -> float:
        table = loss_db(material, band)
        return table if held is None else held.wall(table, (floor.id, name))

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
                lost = takes(each.material or "glass")
            else:  # a door of which nothing was said stays open
                lost = takes(each.material) if each.material else 0.0
            gaps.append((each.at / 1000 / size, (each.at + each.width) / 1000 / size, lost))
        made.append((*a, b[0] - a[0], b[1] - a[1], takes(wall.material or usual, wall.id),
                     tuple(gaps), wall.id))  # fmt: skip
    for thing in floor.things:
        if thing.kind in IN_THE_WAY:  # as a sheet of metal along its longest side
            p, q, r, s = (to_m(c) for c in shapes.thing_corners(thing))
            if math.dist(p, q) < math.dist(q, r):
                p, q, r, s = q, r, s, p
            a, b = ((p[0] + s[0]) / 2, (p[1] + s[1]) / 2), ((q[0] + r[0]) / 2, (q[1] + r[1]) / 2)
            made.append((*a, b[0] - a[0], b[1] - a[1], takes("metal"), (), ""))
    return made


class Shadows:
    """What the walls take on the straight way from one place to any other. Asked thousands of
    times, so each direction already knows the few walls that are in it."""

    def __init__(self, walls: Sequence[_Wall], at: Point) -> None:
        self.at = at
        self.bins: list[list[_Wall]] = [[] for _ in range(_BINS)]
        ox, oy = at
        unit = 2 * math.pi / _BINS
        for x, y, wx, wy, lost, gaps, name in walls:
            rx, ry = x - ox, y - oy
            start = math.atan2(ry, rx)
            turn = math.remainder(math.atan2(ry + wy, rx + wx) - start, 2 * math.pi)
            low, high = min(start, start + turn), max(start, start + turn)
            first, last = math.floor((low + math.pi) / unit), math.floor((high + math.pi) / unit)
            each = (rx, ry, wx, wy, lost, gaps, name)
            for index in range(first, min(last, first + _BINS - 1) + 1):
                self.bins[index % _BINS].append(each)

    def crossed(self, x: float, y: float) -> tuple[float, list[str]]:
        """The same, and which walls, without the ones it goes through by an opening."""
        dx, dy = x - self.at[0], y - self.at[1]
        total, names = 0.0, []
        for rx, ry, wx, wy, lost, gaps, name in self.bins[
            int((math.atan2(dy, dx) + math.pi) * _BINS / (2 * math.pi)) % _BINS
        ]:
            turn = dx * wy - dy * wx
            if turn == 0 or not 0 < (rx * wy - ry * wx) / turn < 1:
                continue
            u = (rx * dy - ry * dx) / turn
            if 0 <= u < 1:
                for low, high, less in gaps:
                    if low <= u <= high:
                        lost, name = less, ""
                        break
                total += lost
                if name:
                    names.append(name)
        return total, names

    def lost(self, x: float, y: float) -> float:
        dx, dy = x - self.at[0], y - self.at[1]
        total = 0.0
        for rx, ry, wx, wy, lost, gaps, _ in self.bins[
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
    """From each device to any place of one floor. With ``held``, the walls already come with what
    they take in this home, and the rule has nothing to add to them."""

    def __init__(
        self, plan: FloorPlan, floor_id: str, sources: Sequence[Source], band: str,
        held: Held | None = None,
    ) -> None:  # fmt: skip
        floor = plan.floor(floor_id)
        walls = _walls(floor, plan.material, band, held)
        self.field = held.fields.get(floor.id) if held is not None else None
        took = 1.0 if held is None else held.share
        names = [f.id for f in plan.floors]
        here = names.index(floor.id)
        self.parts = []
        for each in sources:
            there = names.index(each.floor) if each.floor in names else here
            low, high = sorted((here, there))
            slabs = took * sum(
                loss_db(f.slab or "concrete", band) for f in plan.floors[low + 1 : high + 1]
            )
            # Coming from above, only the last stretch goes through the walls of this floor.
            share = 1.0 if here == there else 0.5
            self.parts.append((Shadows(walls, each.at), each.at, STOREY_M * (high - low), slabs,
                               share))  # fmt: skip

    def __call__(self, x: float, y: float) -> tuple[Way, ...]:
        if (field := self.field) is not None:
            return tuple(
                way(math.hypot(x - at[0], y - at[1], up),
                    slabs + share * max(0.0, shadows.lost(x, y) + field.along(at, (x, y))))
                for shadows, at, up, slabs, share in self.parts
            )  # fmt: skip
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


def _thinned(spots: list[_Heard], most: int) -> list[_Heard]:
    """The ones side by side count as one, until there are few enough."""
    apart = 1.0
    while len(spots) > most:
        groups: dict[tuple[object, ...], list[_Heard]] = {}
        for each in spots:
            key = (each.band, each.moment, each.floor, int(each.at[0] / apart),
                   int(each.at[1] / apart))  # fmt: skip
            groups.setdefault(key, []).append(each)
        if len(groups) <= most or apart > 8:
            spots = [
                replace(g[0], value=statistics.fmean(s.value for s in g),
                        at=(statistics.fmean(s.at[0] for s in g),
                            statistics.fmean(s.at[1] for s in g)))
                for g in groups.values()
            ]  # fmt: skip
            break
        apart *= 1.3
    return spots[:most]


@dataclass(frozen=True, slots=True)
class _Heard:
    """The signal at a place, in one band, with the devices where they were at a moment."""

    band: str
    moment: str
    floor: str
    at: Point
    value: float


def _heard(plan: FloorPlan, found: Iterable[Place]) -> tuple[_Heard, ...]:
    metric, moves = metric_of("signal"), moves_of(plan)
    groups: dict[tuple[str, int, str, Point], list[float]] = {}
    moments: dict[int, str] = {}
    for place in found:
        if not place.exact:
            continue
        for item in place.items:
            value, band = metric.of(item), band_name(item.run)
            if value is None or not band:
                continue
            age = sum(moment <= item.run.started_at for moment in moves)
            moments.setdefault(age, item.run.started_at if moves else "")
            groups.setdefault((band, age, place.floor, place.at), []).append(value)
    return tuple(
        _Heard(band, moments[age], floor, at, statistics.median(values))
        for (band, age, floor, at), values in groups.items()
    )


@dataclass(frozen=True, slots=True, eq=False)
class Study:
    """Everything the measurements say of a home: made once, and asked many times."""

    maze: Maze
    heard: tuple[_Heard, ...]
    learned: Tomography
    homes: tuple[Home, ...]
    error: float
    worst: float | None
    places: int
    """From how many places a device was heard: with more than one, the walls show from more
    sides."""


type _Name = tuple[object, ...]
_studies: list[tuple[_Name, Study]] = []


def _drawn(plan: FloorPlan) -> tuple[object, ...]:
    """What of a plan matters to the signal."""
    return plan.material, tuple(
        (f.id, f.slab, f.corners, f.walls, f.openings,
         tuple(t for t in f.things if t.kind in IN_THE_WAY))
        for f in plan.floors
    )  # fmt: skip


def study(plan: FloorPlan, found: Iterable[Place], extra: Sequence[Source] = ()) -> Study:
    """What the spots say of the walls and the floors. ``extra``: for a plan without a device
    drawn, where it seems to be."""
    heard = _heard(plan, found)
    drawn = {h.moment: sources_of(plan, h.moment) or tuple(extra) for h in heard}
    name: _Name = (_drawn(plan), heard, tuple(sorted(drawn.items())))
    for known, made in _studies:
        if known == name:
            return made
    maze, links, used = Maze(plan), [], set()
    for each in _thinned(list(heard), MOST_LINKS):
        sources = drawn[each.moment]
        if sources:
            used |= {(s.at, s.floor) for s in sources}
            ways = tuple(maze.crossing(s, each.floor, each.at, each.band) for s in sources)
            links.append(Link(each.band, ways, each.value))
    learned = Tomography(links, len(maze.walls), maze.centers)
    count = len(links)
    error, worst = BLIND_DB - 0.8 * count, None
    if count >= ENOUGH:
        error, worst = typical(learned.errors())
    made = Study(maze, heard, learned, tuple(learned.draws(_HOMES)), round(error, 1), worst,
                 len(used))  # fmt: skip
    _studies[:] = [(name, made), *_studies[:3]]
    return made


def air_of(
    plan: FloorPlan, found: Sequence[Place], band: str, sources: Sequence[Source]
) -> Air:  # fmt: skip
    """The Wi-Fi of this home in a band, from where the devices are and the spots measured. Without
    spots in this band, from the band that was measured. ``sources``: where they seem to be, on a
    plan without any."""
    known = study(plan, found, sources)
    home, count = known.learned.home, len(known.learned.links)
    law = home.law(band)
    bands = {link.band for link in known.learned.links}
    air = Air(band, Law(law.base, law.slope, 1.0), count, known.error, known.worst,
              held=known.maze.held(home, band), homes=known.homes)  # fmt: skip
    if count and band not in bands:
        return replace(air, error=max(air.error + 2.0, 6.0), worst=None, borrowed=max(bands))
    return air


# --- what the plan does not show ------------------------------------------------------------------

_PIECES = 170
"""Pieces the floors are cut in: small enough for a wardrobe, few enough to be quick."""


class Maze:
    """The walls and the pieces of floor of a home, each with its number."""

    def __init__(self, plan: FloorPlan) -> None:
        self.plan = plan
        self.floors = [f.id for f in plan.floors]
        self.walls: list[tuple[str, str]] = []
        self.fields: dict[str, Field] = {}
        self.pieces: dict[str, dict[tuple[int, int], int]] = {}
        self.centers: list[tuple[float, float, int]] = []
        area = 0.0
        boxes = {}
        for floor in plan.floors:
            self.walls += [(floor.id, w.id) for w in floor.walls if not w.over]
            box = bounds(floor)
            if box is not None:
                boxes[floor.id] = left, top, right, bottom = tuple(v / 1000 for v in box)
                area += (right - left) * (bottom - top)
        step = max(1.0, math.sqrt(area / _PIECES))
        for storey, floor in enumerate(plan.floors):
            if floor.id not in boxes:
                continue
            left, top, right, bottom = boxes[floor.id]
            closed = shapes.closes(floor)
            numbers = {}
            for i in range(math.ceil((right - left) / step)):
                for j in range(math.ceil((bottom - top) / step)):
                    x, y = left + (i + 0.5) * step, top + (j + 0.5) * step
                    if not closed or shapes.face_at(floor, to_mm((x, y))) is not None:
                        numbers[i, j] = len(self.centers)
                        self.centers.append((x, y, storey))
            self.pieces[floor.id] = numbers
            self.fields[floor.id] = Field(left, top, step, dict.fromkeys(numbers, 0.0))
        self.number = {name: i for i, name in enumerate(self.walls)}
        self._shadows: dict[tuple[str, str, Point], Shadows] = {}

    def crossing(self, source: Source, floor_id: str, at: Point, band: str) -> Crossing:
        """The way from a device to a place, with all that is on it."""
        plan = self.plan
        here = self.floors.index(floor_id) if floor_id in self.floors else 0
        there = self.floors.index(source.floor) if source.floor in self.floors else here
        floor = plan.floors[here]
        key = floor.id, band, source.at
        shadows = self._shadows.get(key)
        if shadows is None:
            shadows = Shadows(_walls(floor, plan.material, band), source.at)
            self._shadows[key] = shadows
        low, high = sorted((here, there))
        slabs = sum(loss_db(f.slab or "concrete", band) for f in plan.floors[low + 1 : high + 1])
        share = 1.0 if here == there else 0.5
        lost, names = shadows.crossed(*at)
        up = STOREY_M * (high - low)
        far, total = way(math.hypot(at[0] - source.at[0], at[1] - source.at[1], up),
                         slabs + share * lost)  # fmt: skip
        field, pieces = self.fields.get(floor.id), self.pieces.get(floor.id, {})
        cells = field.pieces(source.at, at) if field is not None else {}
        return Crossing(
            far, total, tuple((self.number[floor.id, n], share) for n in names),
            tuple((pieces[c], share * m) for c, m in cells.items()),
        )  # fmt: skip

    def held(self, home: Home, band: str) -> Held:
        """What a home takes, ready to be asked thousands of times."""
        scale = SCALE[band]
        walls = {name: scale * home.walls[i] for i, name in enumerate(self.walls)}
        fields = {}
        for name, field in self.fields.items():
            if any(home.cells[k] for k in self.pieces[name].values()):
                values = {c: scale * home.cells[k] for c, k in self.pieces[name].items()}
                fields[name] = Field(field.left, field.top, field.step, values)
        return Held(home.law(band).walls, walls, fields)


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
    rooms: dict[str, float] = made_of(default_factory=dict)
    """The middle of each room, by the id of its name."""


def simulate(
    plan: FloorPlan, floor_id: str, ground: Ground, air: Air, sources: Sequence[Source]
) -> Simulated:
    floor, cells = plan.floor(floor_id), ground.cells_inside
    size = len(ground.room)
    values: list[float | None] = [None] * size
    sure, nodes = [0.0] * size, [-1] * size
    paths, law = Paths(plan, floor_id, sources, air.band, air.held), air.law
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


def _spread(ground: Ground, most: int) -> list[int]:
    """Some of the cells of the home, as far from each other across as down. Taking one of each so
    many in a row would line them all up in a column, maybe inside a wall."""
    cells = ground.cells_inside
    apart = max(1, round(math.sqrt(len(cells) / most)))
    half = apart // 2
    wide = ground.columns
    found = [i for i in cells if i % wide % apart == half and i // wide % apart == half]
    return found or cells[:: max(1, math.ceil(len(cells) / most))]


def _clear(floor: Floor, ground: Ground, most: int = _CANDIDATES) -> list[Point]:
    """Places where a device could stand."""
    walls = [floor.ends(w) for w in floor.walls]
    found = []
    for index in _spread(ground, most):
        at = to_mm(ground.center(index))
        if shapes.face_at(floor, at) is not None and all(
            shapes.off_line(at, *ends) >= _FROM_WALL_MM for ends in walls
        ):
            found.append(ground.center(index))
    return found


# --- what it learned that the plan does not say ---------------------------------------------------

_TELLING_DB = 3.0
_CERTAIN = 1.3
"""Times its own doubt: under this, it could be nothing."""


@dataclass(frozen=True, slots=True)
class Secret:
    """Something that holds the signal more than the plan says, or less."""

    floor: str
    at: Point
    extra: float
    """In dB, at 5 GHz; under zero, it holds less."""
    doubt: float
    wall: str = ""
    """Nothing for something in the middle of a room."""


def secrets(known: Study) -> list[Secret]:
    """What the measurements are sure of, the strongest first."""
    home, maze, learned = known.learned.home, known.maze, known.learned
    found = []
    if learned.links:
        for (floor_id, name), extra, doubt in zip(maze.walls, home.walls, learned.wall_doubts(),
                                                  strict=True):  # fmt: skip
            if abs(extra) >= _TELLING_DB and abs(extra) >= _CERTAIN * doubt:
                floor = maze.plan.floor(floor_id)
                wall = floor.wall(name)
                if wall is not None:
                    a, b = (to_m(p) for p in floor.ends(wall))
                    middle = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                    found.append(Secret(floor_id, middle, extra, doubt, name))
        found += _patches(known)
    return sorted(found, key=lambda s: -abs(s.extra))


def _patches(known: Study) -> list[Secret]:
    """The heart of each place that holds the signal, wherever it is on the floor."""
    home, maze = known.learned.home, known.maze
    found = []
    across = 2.0  # meters of it that a signal usually goes through
    for floor_id, pieces in maze.pieces.items():
        for (i, j), k in pieces.items():
            value = home.cells[k]
            if value * across < _TELLING_DB:
                continue
            near = (pieces.get((i + a, j + b)) for a in (-1, 0, 1) for b in (-1, 0, 1))
            if any(n is not None and home.cells[n] > value for n in near):
                continue
            doubt = known.learned.cell_doubt(k)
            if value >= _CERTAIN * doubt:
                x, y, _ = maze.centers[k]
                found.append(Secret(floor_id, (x, y), value * across, doubt * across))
    return found


# --- the best place, in every home that explains the measurements ---------------------------------

_HOMES = 20
_TRIED, _HEARD = 110, 90
_FROM_DBM, _TO_DBM = -73.0, -61.0
"""Between these two a place goes from useless to as good as it needs. A hard line at -67 would
make the choice hang on half a decibel nobody can measure."""
_DARK_DB = 4.0
_AS_GOOD = 0.06
"""Doing this much less than the best is doing as well as it."""


def _worth(signal: float) -> float:
    return min(1.0, max(0.0, (signal - _FROM_DBM) / (_TO_DBM - _FROM_DBM)))


@dataclass(frozen=True, slots=True)
class Ideal:
    """Where a device does most for the home, and how sure that is."""

    at: Point
    good: float
    good_low: float
    good_high: float
    """How much of the home gets a good signal with it there, in 8 of each 10 homes that explain
    the measurements."""
    gain: float
    gain_low: float
    gain_high: float
    """Against where it is now."""
    sure: float
    """In how many of those homes it does better there than where it is, from 0 to 1."""
    zone: Heat
    """In how many of them a device at each place does about as well as in the best one."""
    outlets: tuple[tuple[str, float], ...] = ()
    """Of each network outlet of the plan, by its id: what a device there would give."""

    @property
    def worth_it(self) -> bool:
        return self.gain >= WORTH_PCT and self.sure >= 0.6


class Chooser:
    """Every place where a device could stand on a floor, heard from all over the home. What takes
    long is done once; with it, moving the other devices is quick."""

    def __init__(self, known: Study, floor_id: str, ground: Ground, band: str) -> None:
        self.known, self.floor, self.ground, self.band = known, floor_id, ground, band
        self.homes, self.maze = known.homes, known.maze
        self.plan = plan = known.maze.plan
        self.places = _clear(plan.floor(floor_id), ground, _TRIED)
        grounds = {floor_id: ground}
        for each in plan.floors:
            if each.id != floor_id and shapes.closes(each):
                other = Ground.of(plan, floor=each.id, materials=False)
                if other is not None:
                    grounds[each.id] = other
        areas = {name: len(g.cells_inside) * g.step**2 for name, g in grounds.items()}
        total = sum(areas.values())
        self.ears = [
            (name, g.center(i)) for name, g in grounds.items()
            for i in _spread(g, max(12, round(_HEARD * areas[name] / total)))
        ]  # fmt: skip
        self.heard: list[list[list[float]]] = []

    def listen(self, stop: Callable[[], bool] = lambda: False) -> bool:
        """The part that takes long. It may be stopped, and goes on from there the next time."""
        while len(self.heard) < len(self.places):
            if stop():
                return False
            self.heard.append(self.signals(self.places[len(self.heard)], self.floor))
        return True

    def signals(self, at: Point, floor_id: str) -> list[list[float]]:
        """In each of the homes, at each ear."""
        breathe()
        source = Source("", at, floor_id)
        ways = [self.maze.crossing(source, name, ear, self.band) for name, ear in self.ears]
        return [[home.signal(w, self.band) for w in ways] for home in self.homes]

    def best(
        self, sources: Sequence[Source], name: str, outlets: Sequence[Device] = ()
    ) -> Ideal | None:
        self.listen()
        if not self.places or not self.ears:
            return None
        silent = [[-math.inf] * len(self.ears) for _ in self.homes]
        others = silent
        now = None
        for source in sources:
            mine = self.signals(source.at, source.floor)
            if source.id == name:
                now = mine
            else:
                others = [
                    list(map(max, a, b, strict=True)) for a, b in zip(others, mine, strict=True)
                ]
        size = len(self.ears)
        worth: list[list[float]] = []
        for heard in self.heard:
            breathe()
            worth.append([math.fsum(map(_worth, map(max, a, b, strict=True))) / size
                          for a, b in zip(heard, others, strict=True)])  # fmt: skip
        tops = [max(column) for column in zip(*worth, strict=True)]
        middles = [math.fsum(w) for w in worth]
        chosen = max(range(len(worth)), key=lambda i: middles[i])

        def good(heard: Sequence[Sequence[float]]) -> list[float]:
            return [100 * sum(max(a, b) >= GOOD_DBM for a, b in zip(one, two, strict=True)) / size
                    for one, two in zip(heard, others, strict=True)]  # fmt: skip

        there, here = good(self.heard[chosen]), good(now if now is not None else silent)
        gains = sorted(a - b for a, b in zip(there, here, strict=True))
        shares = sorted(there)
        often = [sum(v >= top - _AS_GOOD for v, top in zip(w, tops, strict=True)) / len(tops)
                 for w in worth]  # fmt: skip
        low, high = 0, len(tops) - 1  # all of them: see the docstring of Ideal
        plugs = [(d.id, statistics.fmean(good(self.signals(to_m(d.at), self.floor))))
                 for d in outlets]  # fmt: skip
        at = self.places[chosen]
        return Ideal(
            (round(at[0], 2), round(at[1], 2)), statistics.fmean(there), shares[low], shares[high],
            statistics.fmean(gains), gains[low], gains[high],
            sum(g > 0 for g in gains) / len(gains), self._zone(often), tuple(plugs),
        )  # fmt: skip

    def next_spot(self, sources: Sequence[Source]) -> tuple[Point, float] | None:
        """Where a measurement would teach most, and how far off the signal may be there. ``None``
        when nowhere is much in the dark."""
        law, found = self.known.learned.home.law(self.band), []
        for name, ear in self.ears:
            if name == self.floor and sources:
                breathe()
                ways = [self.maze.crossing(s, name, ear, self.band) for s in sources]
                heard = ways[law.best([(w.far, w.lost) for w in ways])]
                found.append((self.known.learned.doubt(heard, self.band), ear))
        if not found:
            return None
        doubt, at = max(found)
        return (at, doubt) if doubt >= _DARK_DB else None

    def _zone(self, often: Sequence[float]) -> Heat:
        """Each cell takes the answer of the places around it."""
        ground = self.ground
        apart = math.sqrt(len(ground.cells_inside) / max(1, _TRIED)) * ground.step
        values: list[float | None] = [None] * len(ground.room)
        tiles: dict[tuple[int, int], list[int]] = {}
        for k, (x, y) in enumerate(self.places):
            tiles.setdefault((int(x // (2 * apart)), int(y // (2 * apart))), []).append(k)
        for count, index in enumerate(ground.cells_inside):
            if count % 64 == 0:
                breathe()
            x, y = ground.center(index)
            i, j = int(x // (2 * apart)), int(y // (2 * apart))
            total = weight = 0.0
            for near in ((a, b) for a in (i - 1, i, i + 1) for b in (j - 1, j, j + 1)):
                for k in tiles.get(near, ()):
                    far = math.dist(self.places[k], (x, y)) / apart
                    share = math.exp(-1.5 * far * far)
                    total += share * often[k]
                    weight += share
            values[index] = total / weight if weight > 1e-3 else 0.0
        return Heat(ground.left, ground.top, ground.step, ground.columns, ground.rows,
                    tuple(values), tuple(float(v is not None) for v in values),
                    tuple(ground.inside or ()))  # fmt: skip


@dataclass(frozen=True, slots=True)
class Advice:
    """What the simulation has to say besides the colors."""

    ideal: Ideal | None
    secrets: tuple[Secret, ...]
    spot: tuple[Point, float] | None
    """Where to measure next, and how far off the signal may be there."""
    places: int
    """From how many places a device was heard."""


_choosers: list[Chooser] = []


def advice(
    plan: FloorPlan, floor_id: str, ground: Ground, found: Sequence[Place], band: str,
    sources: Sequence[Source], chosen: str, *, today: Sequence[Source] = (),
    stop: Callable[[], bool] = lambda: False,
) -> Advice | None:  # fmt: skip
    """``today``: the devices as the plan has them, or where they seem to be. ``None`` when it was
    stopped halfway."""
    known = study(plan, found, today or sources)
    maker = next((c for c in _choosers if c.known is known and c.band == band
                  and c.floor == floor_id and c.ground is ground), None)  # fmt: skip
    if maker is None:
        maker = Chooser(known, floor_id, ground, band)
        _choosers[:] = [maker, *_choosers[:2]]
    if not maker.listen(stop):
        return None
    floor = plan.floor(floor_id)  # the one of the chooser may be of before a device was drawn
    sockets = [d for d in floor.devices if d.kind == "socket"]
    ideal = maker.best(sources, chosen, sockets) if shapes.closes(floor) else None
    return Advice(ideal, tuple(secrets(known)), maker.next_spot(today or sources), known.places)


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
    here = [p for p in found if p.floor == floor_id]
    moves = moves_of(plan)
    ages = {sum(m <= item.run.started_at for m in moves) for p in here for item in p.items}
    if len(ages) > 1:
        return None  # of before and after a device was moved: no rule is of both
    sources = sources_of(plan, here[0].items[0].run.started_at if moves and here else "")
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
    "Advice", "Chooser", "Ideal", "Maze", "Paths", "Secret", "Shadows", "Simulated", "Source",
    "Study", "Trend", "advice", "air_of", "band_name", "band_of_place", "likely_router", "moves_of",
    "painted", "simulate", "sources_of", "study", "trend_of",
]  # fmt: skip
