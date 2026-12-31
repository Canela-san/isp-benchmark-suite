"""How well the simulation finds the place for the router, in homes made up by chance.

The plan says every wall is of brick. The home does not agree: each wall is of whatever came out,
some have iron inside, and there are metal wardrobes that nobody drew. Some places are measured,
with noise, and the simulation has to say how the signal is everywhere else and where the router
would do most. As the truth is known, so is how far off it was.

    python scripts/simulated_homes.py --homes 24 --spots 25 --first 0

The numbers in docs/metodologia.md come from here."""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
from collections.abc import Callable, Sequence

from ispbench import simulation as sim
from ispbench.analysis.heatmap import Ground
from ispbench.analysis.propagation import GOOD_DBM, Law, Leaning, way
from ispbench.analysis.tomography import Link, Tomography
from ispbench.domain import FloorPlan
from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import Floor, Point, to_mm
from ispbench.simulation import Source

Box = tuple[float, float, float, float]
NOISE_DB = 3.0
MOMENT = "2026-12-31T00:00:00.000Z"


def made_up(chance: random.Random) -> FloorPlan:
    def cut(box: Box, left: int) -> list[Box]:
        x0, y0, x1, y1 = box
        wide, high = x1 - x0, y1 - y0
        if left == 0 or max(wide, high) < 4.2:
            return [box]
        if wide > high:
            at = x0 + wide * chance.uniform(0.38, 0.62)
            return cut((x0, y0, at, y1), left - 1) + cut((at, y0, x1, y1), left - 1)
        at = y0 + high * chance.uniform(0.38, 0.62)
        return cut((x0, y0, x1, at), left - 1) + cut((x0, at, x1, y1), left - 1)

    floor = Floor(id="f1")
    for x0, y0, x1, y1 in cut((0, 0, chance.uniform(8, 13), chance.uniform(7, 11)), 3):
        floor = edit.with_walls(floor, edit.rectangle(to_mm((x0, y0)), to_mm((x1, y1))))
    for wall in list(floor.walls):
        if chance.random() < 0.45 and floor.length(wall) > 1200:
            at = floor.length(wall) * chance.uniform(0.3, 0.7)
            floor = edit.with_opening(floor, wall.id, "door", at)
    return FloorPlan(id="p", title="p", floors=(floor,), created_at=MOMENT, updated_at=MOMENT)


def as_it_is(plan: FloorPlan, chance: random.Random) -> Callable[[Point, Point], float]:
    """The signal from a router to a place, in the home as it really is."""
    floor = plan.floors[0]
    law = Law(chance.gauss(-36, 6), chance.gauss(21, 3), max(0.2, chance.gauss(0.42, 0.12)))
    walls = []
    for x, y, wx, wy, _, gaps, name in sim._walls(floor, "brick", "5"):
        material = chance.choice(("drywall", "brick", "brick", "brick2", "block"))
        takes = law.walls * sim.loss_db(material, "5")
        if chance.random() < 0.15:
            takes += chance.uniform(8, 14)  # iron
        walls.append((x, y, wx, wy, takes, tuple((a, b, 0.0) for a, b, _ in gaps), name))
    right, bottom = (max(c[i] for c in floor.corners.values()) / 1000 for i in (0, 1))
    for _ in range(chance.randint(1, 3)):  # wardrobes
        size, turned = chance.uniform(1.2, 2.4), chance.random() < 0.5
        at = chance.uniform(0.5, right - 0.5), chance.uniform(0.5, bottom - 0.5)
        walls.append((*at, 0.0 if turned else size, size if turned else 0.0,
                      chance.uniform(10, 20), (), ""))  # fmt: skip
    known: dict[Point, sim.Shadows] = {}

    def signal(router: Point, at: Point) -> float:
        if router not in known:
            known[router] = sim.Shadows(walls, router)
        far, lost = way(math.dist(router, at), known[router].lost(*at))
        return max(-95.0, min(-25.0, law.base - law.slope * far - lost))

    return signal


def one(seed: int, spots: int) -> dict[str, float] | None:
    chance = random.Random(seed)  # noqa: S311
    plan = made_up(chance)
    signal, ground = as_it_is(plan, chance), Ground.of(plan, materials=False)
    if ground is None:
        return None
    places = sim._clear(plan.floors[0], ground, 110)
    if len(places) < 40:
        return None
    router = chance.choice(places)
    source, maze = Source("r", router, "f1"), sim.Maze(plan)
    links = []
    for at in chance.sample([ground.center(i) for i in ground.cells_inside], spots):
        there = maze.crossing(source, "f1", at, "5")
        value = max(-95.0, signal(router, at) + chance.gauss(0, NOISE_DB))
        links.append(Link("5", (there,), value))
    learned = Tomography(links, len(maze.walls), maze.centers)
    known = sim.Study(maze, (), learned, tuple(learned.draws(sim._HOMES)), 0.0, None, 1)
    chooser = sim.Chooser(known, "f1", ground, "5")
    ideal = chooser.best((source,), "r")
    if ideal is None:
        return None
    plain = Leaning([(((e.ways[0].far, e.ways[0].lost),), e.value) for e in links], "5").law()
    ears = [at for _, at in chooser.ears]

    def off(guess: Callable[[Point, Point], float], routers: Sequence[Point]) -> float:
        errors = [guess(r, at) - signal(r, at) for r in routers for at in ears]
        return math.sqrt(statistics.fmean(e * e for e in errors))

    def before(router: Point, at: Point) -> float:
        there = maze.crossing(Source("r", router, "f1"), "f1", at, "5")
        return plain.signal(((there.far, there.lost),))

    def now(router: Point, at: Point) -> float:
        return learned.home.signal(maze.crossing(Source("r", router, "f1"), "f1", at, "5"), "5")

    def good(router: Point) -> float:
        return 100 * sum(signal(router, at) >= GOOD_DBM for at in ears) / len(ears)

    values = [good(at) for at in places]
    best, here = max(values), good(router)
    chosen = values[min(range(len(places)), key=lambda k: math.dist(places[k], ideal.at))]
    zone = [ideal.zone.values[ground.cell(at)] or 0.0 for at in places]
    inside = [v for v, share in zip(values, zone, strict=True) if share >= 0.5 * max(zone)]
    others = chance.sample(places, 6)
    return {
        "erro antes, dB": off(before, [router]), "erro, dB": off(now, [router]),
        "erro antes, roteador em outro lugar": off(before, others),
        "erro, roteador em outro lugar": off(now, others),
        "melhor possível, %": best, "onde estava perde": best - here,
        "escolhido perde": best - chosen, "área, % da casa": 100 * len(inside) / len(values),
        "área tem um dos melhores, %": 100.0 * any(v >= best - 3 for v in inside),
        "ganho dentro da margem, %": 100.0 * (ideal.gain_low <= chosen - here <= ideal.gain_high),
    }  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description="Homes made up by chance, to test the simulation")
    parser.add_argument("--homes", type=int, default=24)
    parser.add_argument("--spots", type=int, default=25)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--json", action="store_true")
    asked = parser.parse_args()
    seeds = range(asked.first, asked.first + asked.homes)
    found = [made for seed in seeds if (made := one(seed, asked.spots)) is not None]
    if asked.json:
        print(json.dumps(found))
        return
    print(f"{len(found)} casas, {asked.spots} lugares medidos em cada uma")
    for name in found[0]:
        each = [f[name] for f in found]
        error = statistics.stdev(each) / math.sqrt(len(each))
        print(f"  {name}: {statistics.fmean(each):.1f} ± {error:.1f}")


if __name__ == "__main__":
    main()
