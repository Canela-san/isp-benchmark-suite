"""What the map of a home shows: the places measured, the number of each one, the scale of the
colors, and what comes out of them: where there is enough for a call, how much of the home is known
and where measuring once more would help (docs/metodologia.md, "Mapa da casa"). All of it is about
the Wi-Fi: a run by the cable is nowhere here. No Qt: the screen only draws it."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace

from ispbench import textfmt
from ispbench.analysis.heatmap import (
    FAR_M,
    STOREY_M,
    Ground,
    Heat,
    Sample,
    gathered,
    guess,
    heat,
    materials_help,
)
from ispbench.analysis.materials import weight
from ispbench.analysis.stability import stability
from ispbench.analysis.verdicts import Rule, aggregates, builtin_thresholds, evaluate
from ispbench.calm import unhurried
from ispbench.domain import FloorPlan, Medium, RunStatus
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Point, to_m, to_mm
from ispbench.domain.furniture import IN_THE_WAY
from ispbench.i18n import N_, tr
from ispbench.services import Measured

SAME_SPOT_M = 0.35
"""Two measurements this close are of the same place."""
MINUS = "\N{MINUS SIGN}"
FAR_FROM_ALL_M = 4.0
"""From here on the colors begin to fade: one more spot would tell something."""
KNOWN = 0.5
"""From this certainty on a place counts as covered."""


def _dbm(value: float | None) -> str:
    if value is None:
        return textfmt.DASH
    return textfmt.number(value, 0).replace("-", MINUS) + " dBm"


def _score(value: float | None) -> str:
    return textfmt.DASH if value is None else textfmt.number(value, 0)


def _per_minute(value: float | None) -> str:
    return textfmt.DASH if value is None else tr("{n}/min").format(n=textfmt.number(value, 1))


@dataclass(frozen=True, slots=True)
class MapMetric:
    id: str
    name: str
    of: Callable[[Measured], float | None]
    text: Callable[[float | None], str]
    ends: tuple[float, float] | None = None
    """The worst and the best of the scale, when they are always the same."""
    less_is_better: bool = False
    apart: float = 0.25
    """A difference between two places that matters: a share of the bigger, or the number itself
    when the scale is fixed."""

    @property
    def title(self) -> str:
        return tr(self.name)

    def scale(self, values: Sequence[float]) -> tuple[float, float]:
        """The worst and the best end. A speed starts from zero: a home where every room is fast
        has to look like one."""
        if self.ends is not None:
            return self.ends
        top = max(values, default=0.0)
        return (max(top, 10.0), 0.0) if self.less_is_better else (0.0, max(top, 1.0))

    def end(self, value: float) -> str:
        """An end of the scale in words: ``0 Mbps``, not ``0,0 Mbps``."""
        said = self.text(0.0).split()
        return f"0 {said[-1]}" if value == 0 and len(said) > 1 else self.text(value)

    def change(self, value: float) -> str:
        """How much it went up or down: ``+12 dB``."""
        size = self.text(abs(value))
        if self.id == "signal":
            size = size.replace("dBm", "dB")
        return f"{'+' if value > 0 else MINUS if value < 0 else ''}{size}"

    def matters(self, values: Sequence[float]) -> float:
        """The smallest difference between two of these numbers that people notice."""
        return self.apart if self.ends else self.apart * max(map(abs, values), default=0.0)

    def share(self, value: float, scale: tuple[float, float]) -> float:
        worst, best = scale
        return max(0.0, min(1.0, (value - worst) / (best - worst)))


def _stability(m: Measured) -> float | None:
    found = stability(m.metrics)
    return None if found is None else found.score


METRICS = (
    MapMetric("signal", N_("Sinal do Wi-Fi"), lambda m: m.seen.signal_dbm, _dbm, (-85.0, -45.0),
              apart=12.0),
    MapMetric("download", N_("Download"), lambda m: m.metrics.download_mbps, textfmt.mbps),
    MapMetric("upload", N_("Upload"), lambda m: m.metrics.upload_mbps, textfmt.mbps),
    MapMetric("gateway", N_("Latência até o roteador"), lambda m: m.metrics.gateway_ms,
              textfmt.ms, less_is_better=True),
    MapMetric("stability", N_("Estabilidade"), _stability, _score, (0.0, 100.0), apart=20.0),
    MapMetric("cuts", N_("Microcortes"), lambda m: m.metrics.micro_per_min, _per_minute,
              (6.0, 0.0), less_is_better=True, apart=1.0),
    MapMetric("lan", N_("Velocidade na rede local"), lambda m: m.metrics.lan_download_mbps,
              textfmt.mbps),
)  # fmt: skip
"""The last three only show up when something in the home was measured with them."""
USUAL = ("signal", "download", "upload", "gateway")


def metric_of(key: str) -> MapMetric:
    return next((m for m in METRICS if m.id == key), METRICS[0])


# --- the places -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Place:
    """Somewhere in the home, with the runs made there, newest first."""

    at: Point
    room: str | None
    exact: bool
    """False: the person only said the room, so it stands where its name is."""
    items: tuple[Measured, ...]
    floor: str = "f1"

    def value(self, metric: MapMetric) -> float | None:
        known = [v for m in self.items if (v := metric.of(m)) is not None]
        return statistics.median(known) if known else None

    @property
    def key(self) -> str:
        """The same one after measuring there again."""
        return f"{self.floor}|{self.at[0]:.2f}|{self.at[1]:.2f}"


def places(plan: FloorPlan, items: Sequence[Measured]) -> tuple[list[Place], dict[str, int]]:
    """Where on the plan each run (newest first) was made, and how many are of rooms the plan does
    not have. A room with a spot measured does not need the ones that only say its name. Only the
    ones by Wi-Fi: the cable is the same in the whole home, wherever the computer was."""
    floors = {f.id for f in plan.floors}
    first = plan.floors[0].id
    groups: list[tuple[str, Point, list[Measured]]] = []
    tiles: dict[tuple[str, int, int], list[int]] = defaultdict(list)
    """The groups by where they are, so that each spot is only compared with the ones around it."""
    by_room: dict[str, list[Measured]] = defaultdict(list)
    for item in unhurried(items, 256):
        run = item.run
        if run.iface_kind is not Medium.WIFI:
            continue
        if run.status in (RunStatus.CANCELLED, RunStatus.FAILED):
            continue
        floor = run.floor or first
        if run.spot is not None and run.plan_id == plan.id and floor in floors:
            spot = run.spot
            x, y = int(spot[0] // SAME_SPOT_M), int(spot[1] // SAME_SPOT_M)
            beside = [n for i in (x - 1, x, x + 1) for j in (y - 1, y, y + 1)
                      for n in tiles.get((floor, i, j), ())
                      if math.dist(groups[n][1], spot) <= SAME_SPOT_M]  # fmt: skip
            if beside:
                groups[min(beside)][2].append(item)
            else:
                tiles[floor, x, y].append(len(groups))
                groups.append((floor, spot, [item]))
        elif run.room is not None:
            by_room[run.room].append(item)
    found = [Place(at, runs[0].run.room, True, tuple(runs), floor) for floor, at, runs in groups]
    covered = {p.room.casefold() for p in found if p.room}
    names = {r.name.casefold(): (f.id, r) for f in reversed(plan.floors) for r in reversed(f.rooms)}
    missing: dict[str, int] = {}
    for name, runs in by_room.items():
        known = names.get(name.casefold())
        if known is None:
            missing[name] = len(runs)
        elif name.casefold() not in covered:
            floor, room = known
            found.append(Place(to_m(room.at), room.name, False, tuple(runs), floor))
    return found, missing


def room_at(floor: Floor, point: Point) -> str | None:
    """The room of a place: the one its walls close, or else the nearest name."""
    at = (point[0] * 1000, point[1] * 1000)
    find = shapes.room_at if shapes.closes(floor) else shapes.nearest_room
    near = find(floor, at)
    return near.name if near else None


# --- colors ---------------------------------------------------------------------------------------


def _between(plan: FloorPlan, one: str, other: str) -> float | None:
    """Meters of way from a floor to another: the height and the slabs. ``None`` when it is more
    than what the map reaches."""
    names = [f.id for f in plan.floors]
    low, high = sorted((names.index(one), names.index(other)))
    away = sum(STOREY_M + weight(f.slab or "concrete") for f in plan.floors[low + 1 : high + 1])
    return away if away < FAR_M else None


def samples(
    plan: FloorPlan, floor: str, found: Iterable[Place], value: Callable[[Place], float | None]
) -> list[Sample]:
    """What is known of a floor: its own places, and the ones just above or below when only a
    light slab is in between."""
    known = []
    for place in found:
        number = value(place)
        if number is None:
            continue
        away = 0.0 if place.floor == floor else _between(plan, place.floor, floor)
        if away is not None:
            known.append(Sample(place.at, number, away))
    return known


@dataclass(slots=True)
class Grounds:
    """A floor on a grid, with and without what its walls are made of. Which one paints is decided
    by the spots: see ``materials_help``."""

    plan: FloorPlan
    floor: str
    plain: Ground
    heavy: Ground | None
    """``None`` when nobody said what any wall is made of."""
    _chosen: dict[tuple[Sample, ...], Ground] = field(default_factory=dict)

    @classmethod
    def of(cls, plan: FloorPlan, floor: str, others: Iterable[Point] = ()) -> Grounds | None:
        points = list(others)
        plain = Ground.of(plan, points, floor=floor, materials=False)
        if plain is None:
            return None
        drawn = plan.floor(floor)
        said = plan.material or any(
            [*(w.material for w in drawn.walls), *(o.material for o in drawn.openings),
             *(o.is_window for o in drawn.openings),
             *(t.kind in IN_THE_WAY for t in drawn.things)]
        )  # fmt: skip
        heavy = Ground.of(plan, points, floor=floor) if said else None
        return cls(plan, floor, plain, heavy)

    def best(self, known: Sequence[Sample]) -> Ground:
        if self.heavy is None:
            return self.plain
        name = tuple(known)
        if name not in self._chosen:
            better = materials_help(self.plain, self.heavy, known)
            self._chosen[name] = self.heavy if better else self.plain
        return self._chosen[name]

    def weighs(self, known: Sequence[Sample]) -> bool | None:
        """Whether the materials count on this map; ``None`` when there are none to count."""
        return None if self.heavy is None else self.best(known) is self.heavy


def color(grounds: Grounds, found: Sequence[Place], metric: MapMetric) -> Heat | None:
    known = samples(grounds.plan, grounds.floor, found, lambda p: p.value(metric))
    return heat(grounds.best(known), known) if known else None


def difference(before: Heat, after: Heat) -> Heat:
    """After minus before, sure only where both are."""
    values = tuple(
        None if a is None or b is None else b - a
        for a, b in zip(before.values, after.values, strict=True)
    )
    sure = tuple(min(a, b) for a, b in zip(before.certainty, after.certainty, strict=True))
    return replace(after, values=values, certainty=sure)


# --- where there is enough for --------------------------------------------------------------------

ZONES = (N_("Não dá"), N_("No limite"), N_("Dá bem"))
USES = ("calls", "streaming", "games", "remote_work")
_LIMITS = (0.5, 1.5)
"""Of the level, that goes from 0 (bad) to 3 (great): "good" is enough."""


def use_of(key: str) -> Rule:
    return next(r for r in builtin_thresholds().uses if r.id == key)


def use_level(place: Place, rule: Rule) -> float | None:
    """How good a place is for a use, by the same limits of the verdicts, with what was measured
    there. ``None`` when nothing the use depends on was."""
    level, _ = evaluate(rule, aggregates([m.metrics for m in place.items]))
    return None if level is None else float(level)


def use_reason(place: Place, rule: Rule) -> str:
    """What holds a place back, in words."""
    from ispbench.analysis.verdicts import describe_value

    level, results = evaluate(rule, aggregates([m.metrics for m in place.items]))
    worst = [r for r in results if r.level is not None and r.level == level]
    if level is None or not worst or worst[0].value is None:
        return ""
    return describe_value(worst[0].criterion.metric, worst[0].value)


def zone(value: float) -> int:
    return sum(value >= limit for limit in _LIMITS)


def paint_use(grounds: Grounds, found: Sequence[Place], rule: Rule) -> Heat | None:
    known = samples(grounds.plan, grounds.floor, found, lambda p: use_level(p, rule))
    return heat(grounds.best(known), known) if known else None


def room_values(found: Sequence[Place], floor: str, plan: FloorPlan,
                value: Callable[[Place], float | None]) -> dict[str, float]:  # fmt: skip
    """The middle of what was measured in each room, by the id of its name."""
    drawn = plan.floor(floor)
    groups: dict[str, list[float]] = {}
    names = {r.name.casefold(): r.id for r in reversed(drawn.rooms)}
    for place in found:
        number = value(place)
        if place.floor != floor or number is None:
            continue
        # Where it is, and not what the run was called: a room may have changed its name.
        at = (place.at[0] * 1000, place.at[1] * 1000)
        room = shapes.room_at(drawn, at)
        name = room.id if room is not None else names.get((place.room or "").casefold())
        if name is not None:
            groups.setdefault(name, []).append(number)
    return {name: statistics.median(numbers) for name, numbers in groups.items()}


def floor_name(floor: Floor, index: int) -> str:
    """As the person called it, or by where it is."""
    if floor.name:
        return floor.name
    return tr("Térreo") if index == 0 else tr("{n}º andar").format(n=index)


# --- what the map says ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reading:
    """The map in a few numbers."""

    covered_pct: float
    """How much of the floor is close enough to something measured."""
    shares: tuple[float, float, float] | None = None
    """Of the part that is known, how much is in each of the ``ZONES``."""
    worst: Place | None = None
    """``None`` too when it is about as good as the best."""
    alike: bool = False
    """Several places, and no difference between them that matters."""
    walls: int | None = None
    """Walls between the worst place and the nearest router."""


def covered(grounds: Grounds, painted: Heat | None) -> float:
    cells = grounds.plain.cells_inside
    if painted is None or not cells:
        return 0.0
    return 100 * sum(painted.certainty[i] >= KNOWN for i in cells) / len(cells)


def shares(grounds: Grounds, painted: Heat) -> tuple[float, float, float] | None:
    counts = [0, 0, 0]
    for index in grounds.plain.cells_inside:
        value = painted.values[index]
        if value is not None and painted.certainty[index] >= KNOWN:
            counts[zone(value)] += 1
    total = sum(counts)
    if not total:
        return None
    return 100 * counts[0] / total, 100 * counts[1] / total, 100 * counts[2] / total


def walls_between(floor: Floor, a: Point, b: Point) -> int:
    """Walls on the straight line from one place to the other, without the ones it goes through by
    a door."""
    p, q = to_mm(a), to_mm(b)
    counted = 0
    for wall in floor.walls:
        if wall.over:
            continue
        r, s = floor.ends(wall)
        turn = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0])
        if turn == 0:
            continue
        t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / turn
        u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / turn
        if not (0 < t < 1 and 0 <= u < 1):
            continue
        along = u * math.dist(r, s)
        doors = [o for o in floor.openings if o.wall == wall.id and not o.is_window]
        if not any(o.at <= along <= o.at + o.width for o in doors):
            counted += 1
    return counted


def nearest_router(floor: Floor, point: Point) -> Point | None:
    return min((to_m(d.at) for d in floor.routers), key=lambda r: math.dist(r, point),
               default=None)  # fmt: skip


def read(
    grounds: Grounds,
    found: Sequence[Place],
    painted: Heat | None,
    value: Callable[[Place], float | None],
    *,
    zones: bool = False,
    less_is_better: bool = False,
    apart: float = 0.0,
) -> Reading:
    """``apart``: the smallest difference between two places that is worth a word."""
    here = [(p, v) for p in found if p.floor == grounds.floor and (v := value(p)) is not None]
    sign = -1 if less_is_better else 1
    ordered = sorted(here, key=lambda pair: sign * pair[1])
    alike = len(here) > 1 and abs(ordered[0][1] - ordered[-1][1]) < apart
    worst = ordered[0][0] if len(here) > 1 and not alike else None
    floor = grounds.plan.floor(grounds.floor)
    router = None if worst is None else nearest_router(floor, worst.at)
    return Reading(
        covered(grounds, painted),
        shares(grounds, painted) if zones and painted is not None else None,
        worst,
        alike,
        None if worst is None or router is None else walls_between(floor, router, worst.at),
    )


# --- where to measure -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Suggestion:
    at: Point
    room: str | None
    why: str
    """``far``: nothing was measured near it; ``apart``: two spots beside it disagree; ``room``: a
    room without any."""


def _clear_of_walls(ground: Ground, index: int) -> bool:
    """Not up against a wall, where nobody puts a computer."""
    columns = ground.columns
    around = (index - 2, index + 2, index - 2 * columns, index + 2 * columns)
    return all(0 <= i < len(ground.room) and ground.room[i] == ground.room[index] for i in around)


def suggestions(
    grounds: Grounds, found: Sequence[Place], metric: MapMetric, most: int = 3
) -> list[Suggestion]:
    """Where one more measurement would tell the most."""
    floor = grounds.plan.floor(grounds.floor)
    ground = grounds.plain
    if ground.inside is None:
        return []
    here = [p for p in found if p.floor == grounds.floor]
    chosen: list[Suggestion] = []
    spots = [p.at for p in here if p.exact]

    def far_enough(at: Point) -> bool:
        return all(math.dist(at, s) > 1.0 for s in (*spots, *(c.at for c in chosen)))

    measured = {i for p in here if p.exact for i in [ground.room[ground.cell(p.at)]]}
    faces = shapes.shape(floor).faces
    for number, face in sorted(enumerate(faces), key=lambda f: -f[1].area):
        if len(chosen) < most and number not in measured and face.area > 1e6:
            at = to_m(face.middle)
            chosen.append(Suggestion(at, room_at(floor, at), "room"))
    known = samples(grounds.plan, grounds.floor, here, lambda p: p.value(metric))
    if known:
        judge = grounds.best(known)
        few = gathered(ground, known)
        reach = judge.reach(few)
        at_cell: dict[int, list[int]] = defaultdict(list)
        for index, one in enumerate(few):
            at_cell[judge.cell(one.at)].append(index)
        pairs = {}
        meters = judge.step / 5
        for cell, spot, way in zip(reach.cells, reach.spots, reach.ways, strict=True):
            for index in at_cell.get(cell, ()):  # the spots that are neighbors of another
                one, two = few[min(index, spot)], few[max(index, spot)]
                off = abs(one.value - two.value)
                bigger = max(abs(one.value), abs(two.value))
                apart = metric.apart if metric.ends else metric.apart * bigger
                if off > 2 * apart and 2.0 < way * meters < FAR_M:
                    pairs[one.at, two.at] = off / apart
        for (a, b), _ in sorted(pairs.items(), key=lambda pair: pair[1], reverse=True):
            middle = _halfway(ground, a, b)
            if len(chosen) < most and middle is not None and far_enough(middle):
                chosen.append(Suggestion(middle, room_at(floor, middle), "apart"))
    nearest = [1 << 30] * len(ground.room)
    reach = ground.reach(gathered(ground, [Sample(at, 0.0) for at in spots]))
    for cell, way in zip(reach.cells, reach.ways, strict=True):
        nearest[cell] = min(nearest[cell], way)
    for each in chosen:
        nearest = list(map(min, nearest, ground.ways(ground.cell(each.at)), strict=True))
    while len(chosen) < most:
        best, most_far = None, FAR_FROM_ALL_M / (ground.step / 5)
        for index in ground.cells_inside:
            if nearest[index] > most_far and _clear_of_walls(ground, index):
                best, most_far = index, nearest[index]
        if best is None:
            break
        at = ground.center(best)
        chosen.append(Suggestion(at, room_at(floor, at), "far"))
        nearest = list(map(min, nearest, ground.ways(ground.cell(at)), strict=True))
    return chosen


def _halfway(ground: Ground, a: Point, b: Point) -> Point | None:
    middle = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    start = ground.cell(middle)
    row, column = divmod(start, ground.columns)
    near = [
        r * ground.columns + c
        for r in range(max(0, row - 4), min(ground.rows, row + 5))
        for c in range(max(0, column - 4), min(ground.columns, column + 5))
    ]
    free = [i for i in near if ground.room[i] >= 0 and _clear_of_walls(ground, i)]
    best = min(free, key=lambda i: math.dist(ground.center(i), middle), default=None)
    return None if best is None else ground.center(best)


def tour(plan: FloorPlan, floor_id: str, start: Point | None = None) -> list[Suggestion]:
    """The way to measure a whole floor: a spot in each room, two in the long ones, from the
    nearest to the farthest, without going back and forth."""
    floor = plan.floor(floor_id)
    stops: list[Point] = []
    for face in shapes.shape(floor).faces:
        if face.area < 1.2e6:
            continue
        xs, ys = [p[0] for p in face.inner], [p[1] for p in face.inner]
        wide, high = max(xs) - min(xs), max(ys) - min(ys)
        middle = face.middle
        longest = max(wide, high)
        parts = 1 if longest < 4500 else 2 if longest < 8000 else 3
        spread = []
        for n in range(parts):
            share = (n + 0.5) / parts
            at = (
                (min(xs) + share * wide, middle[1]) if wide >= high
                else (middle[0], min(ys) + share * high)
            )  # fmt: skip
            spread.append(at if parts > 1 and face.has(at) else middle)
        stops += [to_m(p) for p in dict.fromkeys(spread)]
    here = start or next((to_m(d.at) for d in floor.routers), None) or (stops[0] if stops else None)
    if here is None:
        return []
    ground = Ground.of(plan, stops, floor=floor_id, materials=False)
    ordered: list[Suggestion] = []
    while stops:

        def far(stop: Point, here: Point = here) -> float:
            walked = math.inf if ground is None else ground.distance(here, stop)
            return walked if walked < math.inf else FAR_M + math.dist(here, stop)

        following = min(stops, key=far)
        stops.remove(following)
        ordered.append(Suggestion(following, room_at(floor, following), "room"))
        here = following
    return ordered


# --- moving along with the walls ------------------------------------------------------------------


def carried(
    before: FloorPlan, after: FloorPlan, spots: dict[str, tuple[str | None, Point]]
) -> dict[str, tuple[str | None, Point]]:
    """The spots of the runs in the same part of the same room, after the plan was corrected."""
    first = before.floors[0].id
    moves = {}
    for floor in before.floors:
        now = next((f for f in after.floors if f.id == floor.id), None)
        if now is not None and now.corners != floor.corners:
            moves[floor.id] = edit.carrier(floor, now)
    if not moves:
        return spots
    found = {}
    for run_id, (name, at) in spots.items():
        move = moves.get(name or first)
        if move is None:
            found[run_id] = (name, at)
            continue
        x, y = move((at[0] * 1000, at[1] * 1000))
        found[run_id] = (name, (round(x) / 1000, round(y) / 1000))
    return found


def example() -> tuple[FloorPlan, list[Sample]]:
    """A small home already measured, to show what the map is before there is one. The numbers are
    made up, and the screen says so."""
    rooms = {
        N_("Sala"): ((0, 0), (5000, 4000)),
        N_("Cozinha"): ((0, 4000), (5000, 7000)),
        N_("Quarto"): ((5000, 0), (9000, 7000)),
    }
    floor = Floor(id="f1")
    for a, b in rooms.values():
        floor = edit.with_walls(floor, edit.rectangle(a, b))
    for name, (a, b) in rooms.items():
        floor = edit.with_room(floor, ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2), tr(name))
    for at in ((3400, 4000), (5000, 2600)):
        wall = min(floor.walls, key=lambda w: shapes.off_line(at, *floor.ends(w)))
        floor = edit.with_opening(floor, wall.id, "door", math.dist(floor.ends(wall)[0], at))
    floor = edit.with_device(floor, "router", (900, 800))
    plan = FloorPlan(id="example", title="?", floors=(floor,), created_at="", updated_at="")
    spots = ((1.2, 2.6), (4.0, 1.0), (1.2, 5.9), (6.2, 1.2), (7.9, 5.8))
    known = [Sample(p, v) for p, v in zip(spots, (-44, -52, -63, -66, -80), strict=True)]
    return plan, known


__all__ = [
    "KNOWN", "METRICS", "USES", "USUAL", "ZONES", "Grounds", "MapMetric", "Place", "Reading",
    "Suggestion", "carried", "color", "covered", "difference", "example", "guess", "metric_of",
    "nearest_router", "paint_use", "places", "read", "room_at", "samples", "shares",
    "suggestions", "tour", "use_level", "use_of", "use_reason", "walls_between", "zone",
]  # fmt: skip
