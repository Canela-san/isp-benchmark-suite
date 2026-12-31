"""The Wi-Fi of a home worked out from the plan: it learns from the spots, says how far off it is,
and only helps the measured map where the spots themselves say it does."""

from __future__ import annotations

import math
import random
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ispbench import homemap
from ispbench import simulation as sim
from ispbench.analysis import propagation as wave
from ispbench.analysis.heatmap import Ground, Sample
from ispbench.analysis.propagation import BANDS, Law, Leaning, learned, speed_of, usual
from ispbench.domain import FloorPlan
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Point, to_mm
from ispbench.homemap import Place
from ispbench.simulation import Source
from tests.homes import draw_home, spots_with_signal

TRUTH = Law(base=-41.0, slope=26.0, walls=0.55)


def ground_of(plan: FloorPlan) -> Ground:
    ground = Ground.of(plan, materials=False)
    assert ground is not None
    return ground


def measured_with(plan: FloorPlan, law: Law, noise: float = 0.0) -> list[Place]:
    paths = sim.Paths(plan, plan.floors[0].id, sim.sources_of(plan), "5")
    chance = random.Random(4)  # noqa: S311
    return spots_with_signal(plan, lambda at: law.signal(paths(*at)) + chance.gauss(0, noise))


# --- the rule -------------------------------------------------------------------------------------


def spots(law: Law, count: int, noise: float = 0.0, seed: int = 3) -> tuple[wave.Spot, ...]:
    chance = random.Random(seed)  # noqa: S311
    made = []
    for _ in range(count):
        ways = (wave.way(chance.uniform(1, 14), chance.choice((0.0, 17.5, 35.0, 52.5))),)
        made.append((ways, law.signal(ways) + chance.gauss(0, noise)))
    return tuple(made)


def test_with_nothing_measured_it_is_the_usual_home() -> None:
    air = learned((), "5")
    assert air.law == usual("5") and air.count == 0 and not air.tested
    assert air.error == wave.BLIND_DB


def test_it_leans_on_what_was_measured_more_with_each_spot() -> None:
    there = (wave.way(9.0, 35.0),)
    off = [abs(learned(spots(TRUTH, n), "5").law.signal(there) - TRUTH.signal(there))
           for n in (0, 2, 12, 60)]  # fmt: skip
    assert off[0] > off[2] > off[3] and off[3] < 1.0
    air = learned(spots(TRUTH, 60), "5")
    assert air.law.slope == pytest.approx(TRUTH.slope, abs=2)
    assert air.law.walls == pytest.approx(TRUTH.walls, abs=0.05)
    assert air.tested and air.error < 1.0 and air.worst is not None and air.worst >= air.error


def test_a_few_spots_do_not_pretend_to_be_a_test() -> None:
    errors = [learned(spots(TRUTH, n), "5").error for n in range(wave.ENOUGH)]
    assert errors == sorted(errors, reverse=True) and errors[-1] > 5
    assert not learned(spots(TRUTH, wave.ENOUGH - 1), "5").tested


@given(st.lists(st.tuples(st.floats(0.1, 40), st.floats(0, 200), st.floats(-94, -26)),
                min_size=1, max_size=12))  # fmt: skip
def test_leaving_one_out_is_the_same_as_never_having_it(
    given_: list[tuple[float, float, float]],
) -> None:
    known = [((wave.way(m, w),), v) for m, w, v in given_]
    whole = Leaning(known, "5")
    for index in range(len(known)):
        rest = Leaning([s for i, s in enumerate(known) if i != index], "5")
        a, b = whole.law(index), rest.law()
        assert (a.base, a.slope, a.walls) == pytest.approx((b.base, b.slope, b.walls), abs=1e-3)
        for there in ((wave.way(3, 0),), (wave.way(12, 60),)):
            assert wave.WEAKEST_DBM <= a.signal(there) <= wave.STRONGEST_DBM


def test_the_strongest_device_is_the_one_heard() -> None:
    far, near = wave.way(12, 35), wave.way(2, 0)
    assert TRUTH.signal((far, near)) == TRUTH.signal((near,)) and TRUTH.best((far, near)) == 1
    # Spots near a repeater do not make the walls look like paper.
    chance = random.Random(2)  # noqa: S311
    two = []
    for _ in range(40):
        ways = tuple(wave.way(chance.uniform(1, 14), chance.choice((0.0, 17.5, 35.0)))
                     for _ in range(2))  # fmt: skip
        two.append((ways, TRUTH.signal(ways)))
    assert learned(tuple(two), "5").error < 1.5


def test_what_one_band_teaches_another() -> None:
    air = learned(spots(TRUTH, 30), "5")
    other = wave.carried(air, "2.4")
    assert other.borrowed == "5" and other.error > air.error and not other.tested
    # This router is weaker than the usual one, and it is so in every band.
    assert other.law.base < usual("2.4").base
    assert wave.carried(air, "5") is air
    assert wave.carried(learned((), "5"), "6").law == usual("6")
    # Longer waves lose less in a wall.
    ways = {b: (wave.way(8.0, 2 * wave.loss_db("brick", b)),) for b in BANDS}
    signals = [usual(b).signal(ways[b]) for b in BANDS]
    assert signals == sorted(signals, reverse=True)


def test_more_signal_never_means_less_speed() -> None:
    for band in BANDS:
        speeds = [speed_of(-95 + n / 2, band) for n in range(140)]
        assert speeds == sorted(speeds) and speeds[0] == 0.0
    assert speed_of(-45, "2.4") < speed_of(-45, "5") < speed_of(-45, "6")
    assert 100 < speed_of(-67, "5") < 500


# --- through the walls ----------------------------------------------------------------------------


def test_the_walls_in_the_way_are_the_ones_a_line_crosses() -> None:
    plan = draw_home()
    floor, chance = plan.floors[0], random.Random(8)  # noqa: S311
    walls = [(*w[:4], 1.0, tuple((a, b, 0.0) for a, b, _ in w[5]))
             for w in sim._walls(floor, "", "5")]  # fmt: skip
    for _ in range(60):
        a = chance.uniform(-1, 11), chance.uniform(-1, 9)
        shadows = sim.Shadows(walls, a)
        for _ in range(12):
            b = chance.uniform(-1, 11), chance.uniform(-1, 9)
            assert shadows.lost(*b) == homemap.walls_between(floor, a, b)


def test_what_the_wall_is_made_of_and_what_stands_in_the_way() -> None:
    floor = edit.with_walls(Floor(id="f1"), [(0, 0), (0, 4000), (4000, 4000), (4000, 0), (0, 0)])
    plan = replace(draw_home(), floors=(floor,))

    def lost(floor: Floor, band: str = "5") -> float:
        shadows = sim.Shadows(sim._walls(floor, plan.material, band), (2.0, 2.0))
        return shadows.lost(6.0, 2.0)

    wall = next(w for w in floor.walls if {p[0] for p in floor.ends(w)} == {4000})
    assert lost(floor) == wave.loss_db("brick", "5") > lost(floor, "2.4")
    metal = replace(floor, walls=tuple(
        replace(w, material="metal") if w.id == wall.id else w for w in floor.walls))  # fmt: skip
    assert lost(metal) == wave.loss_db("metal", "5")
    door = edit.with_opening(floor, wall.id, "door", 2000)
    window = edit.with_opening(floor, wall.id, "window", 2000)
    assert lost(door) == 0 and lost(window) == wave.loss_db("glass", "5")
    fridge = edit.with_thing(floor, "fridge", (3000, 2000), angle=90)
    assert lost(fridge) == wave.loss_db("brick", "5") + wave.loss_db("metal", "5")


def test_the_floor_above_hears_through_the_slab() -> None:
    plan = draw_home()
    above = replace(plan.floors[0], id="f2", devices=())
    tall = replace(plan, floors=(plan.floors[0], above))
    sources = sim.sources_of(tall)
    here, there = (sim.Paths(tall, f, sources, "5")(1.0, 0.7)[0] for f in ("f1", "f2"))
    assert here == (0.0, 0.0)
    assert there[0] == pytest.approx(math.log10(2.8)) and there[1] == wave.loss_db("concrete", "5")
    wood = replace(tall, floors=(tall.floors[0], replace(above, slab="wood")))
    assert sim.Paths(wood, "f2", sources, "5")(1.0, 0.7)[0][1] < there[1]


# --- the whole home -------------------------------------------------------------------------------


def test_moving_the_router_moves_the_signal() -> None:
    plan = draw_home()
    ground, air = ground_of(plan), learned((), "5")
    today = sim.sources_of(plan)
    before = sim.simulate(plan, "f1", ground, air, today)
    after = sim.simulate(plan, "f1", ground, air, (replace(today[0], at=(8.5, 6.5)),))
    names = {r.id: r.name for r in plan.floors[0].rooms}
    office = next(i for i, name in names.items() if name == "Escritório")
    assert set(before.rooms) == set(names) and after.rooms[office] > before.rooms[office] + 10
    assert 0 < before.good_pct <= before.fair_pct <= 100
    near, far = after.heat.values[ground.cell((8.5, 6.4))], after.heat.values[ground.cell((1, 1))]
    assert near is not None and far is not None and near > far + 10
    assert {n for i, n in enumerate(after.nodes) if ground.room[i] >= 0} == {0}


def test_the_best_place_and_a_second_device() -> None:
    plan = draw_home()
    ground, today = ground_of(plan), sim.sources_of(plan)
    air = learned(spots(Law(-46.0, 30.0, 0.6), 30), "5")  # a weak router
    before = sim.simulate(plan, "f1", ground, air, today).good_pct
    found = sim.best_place(plan, "f1", ground, air, today, today[0].id)
    assert found is not None
    best, more = found
    moved = (replace(today[0], at=best),)
    assert more >= sim.WORTH_PCT
    assert sim.simulate(plan, "f1", ground, air, moved).good_pct > before
    floor = plan.floors[0]
    assert min(shapes.off_line(to_mm(best), *floor.ends(w)) for w in floor.walls) >= 300
    assert sim.best_place(plan, "f1", ground, air, moved, today[0].id) is None  # already there
    second = sim.best_place(plan, "f1", ground, air, today, "new")
    assert second is not None
    both = (*today, Source("new", second[0], "f1", "repeater"))
    made = sim.simulate(plan, "f1", ground, air, both)
    assert made.good_pct > before and set(made.nodes) == {-1, 0, 1}


def test_what_is_known_comes_from_the_band_that_was_measured() -> None:
    plan = draw_home()
    found, sources = measured_with(plan, TRUTH), sim.sources_of(plan)
    air = sim.air_of(plan, found, "5", sources)
    assert air.count == len(found) and not air.borrowed and air.error < 1
    assert sim.air_of(plan, found, "2.4", sources).borrowed == "5"
    assert sim.air_of(plan, found, "5", ()).count == 0


def test_the_router_nobody_drew_is_where_the_spots_say() -> None:
    plan = draw_home()
    found = measured_with(plan, TRUTH)
    without = plan.with_floor(replace(plan.floors[0], devices=()))
    at = sim.likely_router(without, "f1", ground_of(without), found)
    assert math.dist(at, (1.0, 0.7)) < 2.5
    middle = sim.likely_router(without, "f1", ground_of(without), [])
    assert math.dist(middle, (4.75, 4.0)) < 1.2


# --- helping the measured map ---------------------------------------------------------------------


def test_the_router_helps_the_map_when_the_spots_agree() -> None:
    plan = draw_home()
    ground, found = ground_of(plan), measured_with(plan, TRUTH, noise=1.0)
    trend = sim.trend_of(plan, "f1", ground, found)
    assert trend is not None and trend.error < trend.before
    metric = homemap.metric_of("signal")
    known = [Sample(p.at, v) for p in found if (v := p.value(metric)) is not None]
    made = sim.painted(ground, known, trend)
    for sample in known:  # what was measured is what is shown
        value = made.values[ground.cell(sample.at)]
        assert value is not None and abs(value - sample.value) < 4
    paths = sim.Paths(plan, "f1", sim.sources_of(plan), "5")
    plain = homemap.heat(ground, known)

    def off(values: tuple[float | None, ...]) -> float:
        cells = [i for i in ground.cells_inside if plain.certainty[i] > 0.2]
        return sum(abs((values[i] or 0) - TRUTH.signal(paths(*ground.center(i))))
                   for i in cells) / len(cells)  # fmt: skip

    assert off(made.values) < off(plain.values) * 0.8


def test_the_map_stays_as_it_was_when_the_rule_does_not_fit() -> None:
    plan = draw_home()
    ground = ground_of(plan)

    def odd(at: Point) -> float:
        """Better the farther from the router drawn: it is somewhere else, or it is not it."""
        return -80 + 5 * math.dist(at, (1.0, 0.7))

    assert sim.trend_of(plan, "f1", ground, spots_with_signal(plan, odd)) is None
    found = measured_with(plan, TRUTH)
    assert sim.trend_of(plan, "f1", ground, found[:3]) is None
    without = plan.with_floor(replace(plan.floors[0], devices=()))
    assert sim.trend_of(without, "f1", ground, found) is None
