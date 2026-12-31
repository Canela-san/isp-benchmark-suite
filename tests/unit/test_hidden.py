"""What the measurements say that the plan does not: iron in a wall, a metal wardrobe; where the
router would be best, and how sure that is."""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from functools import cache

import pytest

from ispbench import simulation as sim
from ispbench.analysis import tomography
from ispbench.analysis.heatmap import Ground
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.propagation import BANDS, BLIND_DB, GOOD_DBM, Law, usual, way
from ispbench.analysis.tomography import Crossing, Link, Tomography
from ispbench.domain import FloorPlan, Medium, Profile, Run, RunStatus, Trigger
from ispbench.domain.floorplan import Device, Point, Stay, from_drawing, to_mm
from ispbench.homemap import Place
from ispbench.measured import Measured, Seen
from ispbench.simulation import Source
from tests.factories import NOW
from tests.homes import draw_home

ROUTER = Source("d1", (1.0, 0.7), "f1")
TRUTH = Law(-38.0, 23.0, 0.45)
CABINET = (6.2, 5.2, 0.0, 2.4)
"""Of metal, in the office, and on no plan: where it starts and which way it goes."""


def ground_of(plan: FloorPlan) -> Ground:
    ground = Ground.of(plan, materials=False)
    assert ground is not None
    return ground


def real(plan: FloorPlan, *, iron: float = 0.0, cabinet: float = 0.0) -> Callable[..., float]:
    """How the signal falls in this home, whatever the plan says: with iron in the wall between
    the living room and the kitchen, and with the cabinet."""
    wall = kitchen_wall(plan)
    walls = [(*w[:4], w[4] * TRUTH.walls + (iron if w[6] == wall else 0.0),
              tuple((a, b, 0.0) for a, b, _ in w[5]), w[6])
             for w in sim._walls(plan.floors[0], "", "5")]  # fmt: skip
    if cabinet:
        walls.append((*CABINET, cabinet, (), ""))
    shadows = cache(lambda at: sim.Shadows(walls, at))

    def signal(at: Point, router: Point = ROUTER.at) -> float:
        there = way(math.dist(router, at), shadows(router).lost(*at))
        return Law(TRUTH.base, TRUTH.slope, 1.0).signal((there,))

    return signal


def kitchen_wall(plan: FloorPlan) -> str:
    floor = plan.floors[0]
    return min(floor.walls, key=lambda w: math.dist(to_mm((2.6, 4.5)), middle(plan, w.id))).id


def middle(plan: FloorPlan, wall: str) -> Point:
    floor = plan.floors[0]
    found = floor.wall(wall)
    assert found is not None
    a, b = floor.ends(found)
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def place(at: Point, signal: float, moment: str = NOW, freq: int = 5180) -> Place:
    name = f"{at[0]:.2f}-{at[1]:.2f}-{moment}-{freq}"
    run = Run(id=name, scenario_id="s", profile=Profile.SWEEP, trigger=Trigger.MANUAL,
              status=RunStatus.OK, started_at=moment, local_tz="UTC", app_version="0",
              method_version=1, iface_kind=Medium.WIFI, wifi_freq_mhz=freq)  # fmt: skip
    metrics = RunMetrics(name, "s", moment, datetime(2026, 12, 1, tzinfo=UTC), 1)
    item = Measured(run, metrics, Seen(signal_dbm=signal))
    return Place(at, None, True, (item,), "f1")


def spots(plan: FloorPlan, count: int, seed: int = 5) -> list[Point]:
    ground = ground_of(plan)
    chance = random.Random(seed)  # noqa: S311
    return chance.sample([ground.center(i) for i in ground.cells_inside], count)


def heard(plan: FloorPlan, signal: Callable[..., float], count: int = 40) -> list[Place]:
    chance = random.Random(9)  # noqa: S311
    return [place(at, signal(at) + chance.gauss(0, 1.0)) for at in spots(plan, count)]


# --- the numbers ----------------------------------------------------------------------------------


def links(count: int, *, walls: int = 6, seed: int = 3) -> list[Link]:
    chance = random.Random(seed)  # noqa: S311
    made = []
    for _ in range(count):
        crossed = tuple((k, 1.0) for k in range(walls) if chance.random() < 0.4)
        cells = tuple((k, chance.uniform(0.2, 1.5)) for k in range(4) if chance.random() < 0.5)
        there = Crossing(chance.uniform(0, 1.1), 17.5 * len(crossed), crossed, cells)
        value = -40 - 22 * there.far - 0.4 * there.lost - 9 * ((2, 1.0) in crossed)
        made.append(Link("5", (there,), value + chance.gauss(0, 1)))
    return made


CENTERS = [(0.5, 0.5, 0), (1.5, 0.5, 0), (0.5, 1.5, 0), (1.5, 1.5, 0)]


def test_nothing_measured_is_the_usual_home() -> None:
    empty = Tomography([], 6, CENTERS)
    for band in BANDS:
        assert empty.home.law(band) == usual(band)
    assert set(empty.home.walls) == set(empty.home.cells) == {0.0}
    homes = empty.draws(12)
    assert len({h.law("5").base for h in homes}) == 12  # and nobody knows which one


def test_the_wall_with_iron_stands_out() -> None:
    found = Tomography(links(40), 6, CENTERS)
    assert max(range(6), key=lambda k: found.home.walls[k]) == 2
    doubt = found.wall_doubts()[2]
    assert found.home.walls[2] == pytest.approx(9, abs=3.5) and doubt < 3


def test_leaving_one_out_is_never_having_it() -> None:
    every = links(14)
    whole = Tomography(every, 6, CENTERS)
    errors = whole.errors()
    for index, link in enumerate(every):
        rest = Tomography([o for i, o in enumerate(every) if i != index], 6, CENTERS)
        rest.fit = next(f for f in rest.fits if (f.walls, f.cells, f.noise)
                        == (whole.fit.walls, whole.fit.cells, whole.fit.noise))  # fmt: skip
        guess = rest._from(rest.fit, rest.fit.alpha).signal(link.ways[0], "5")
        assert abs(guess - link.value) == pytest.approx(errors[index], abs=1e-6)


def test_the_other_homes_say_what_the_doubt_says() -> None:
    found = Tomography(links(20), 6, CENTERS)
    found.fits = [found.fit]  # the doubt is of one leeway, and the homes are of all
    there = Crossing(0.9, 35.0, ((1, 1.0), (4, 1.0)), ((0, 1.0), (3, 1.0)))
    values = [h.signal(there, "5") for h in found.draws(400)]
    mean = sum(values) / len(values)
    spread = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
    assert mean == pytest.approx(found.home.signal(there, "5"), abs=0.6)
    assert spread == pytest.approx(found.doubt(there, "5"), rel=0.15)
    assert found.draws(5) == found.draws(5)


# --- the home -------------------------------------------------------------------------------------


def test_what_is_hidden_is_found_and_told() -> None:
    plan = draw_home()
    known = sim.study(plan, heard(plan, real(plan, iron=14.0)))
    told = sim.secrets(known)
    assert told and told[0].wall == kitchen_wall(plan) and told[0].extra > 5
    # With the walls as they are said to be, there is nothing to tell.
    assert not [s for s in sim.secrets(sim.study(plan, heard(plan, real(plan))))
                if abs(s.extra) > 6]  # fmt: skip


def test_it_guesses_better_where_nothing_was_measured() -> None:
    plan = draw_home()
    signal = real(plan, iron=14.0, cabinet=16.0)
    found, ground = heard(plan, signal, 30), ground_of(plan)
    air = sim.air_of(plan, found, "5", ())
    assert air.count == 30 and air.tested and not air.borrowed
    made = sim.simulate(plan, "f1", ground, air, (ROUTER,))
    plain = Law(TRUTH.base, TRUTH.slope, TRUTH.walls)  # even who knew the rule by heart
    paths = sim.Paths(plan, "f1", (ROUTER,), "5")
    off = {"new": 0.0, "plain": 0.0}
    for index in ground.cells_inside:
        at, value = ground.center(index), made.heat.values[index]
        assert value is not None
        off["new"] += abs(value - signal(at))
        off["plain"] += abs(plain.signal(paths(*at)) - signal(at))
    assert off["new"] < 0.75 * off["plain"]


def test_with_few_spots_it_does_not_pretend() -> None:
    plan = draw_home()
    signal = real(plan)
    nothing = sim.air_of(plan, [], "5", (ROUTER,))
    assert nothing.count == 0 and nothing.error == BLIND_DB and not nothing.tested
    errors = [sim.air_of(plan, heard(plan, signal, n), "5", ()).error for n in (1, 2, 4)]
    assert errors == sorted(errors, reverse=True) and errors[-1] > 5
    other = sim.air_of(plan, heard(plan, signal, 20), "2.4", ())
    assert other.borrowed == "5" and other.error >= 6 and not other.tested


def test_many_spots_side_by_side_count_as_one() -> None:
    plan = draw_home()
    signal = real(plan)
    many = [place((round(x, 2), round(y, 2)), signal((x, y)))
            for x, y in spots(plan, 400)]  # fmt: skip
    known = sim.study(plan, many)
    assert 40 < len(known.learned.links) <= tomography.MOST_LINKS
    assert known.error < 2


# --- the best place -------------------------------------------------------------------------------


def good(plan: FloorPlan, signal: Callable[..., float], router: Point) -> float:
    ground = ground_of(plan)
    cells = ground.cells_inside[::7]
    return 100 * sum(signal(ground.center(i), router) >= GOOD_DBM for i in cells) / len(cells)


def weak(plan: FloorPlan) -> Callable[..., float]:
    """A router that does not reach the whole home from its corner."""
    signal = real(plan, iron=14.0, cabinet=16.0)
    return lambda at, router=ROUTER.at: signal(at, router) - 9


def test_the_best_place_is_better_for_real() -> None:
    plan = draw_home()
    signal, ground = weak(plan), ground_of(plan)
    found = heard(plan, signal, 25)
    advice = sim.advice(plan, "f1", ground, found, "5", (ROUTER,), "d1")
    assert advice is not None and advice.ideal is not None and advice.places == 1
    ideal = advice.ideal
    assert ideal.worth_it and ideal.sure > 0.8
    assert ideal.gain_low <= ideal.gain <= ideal.gain_high
    now, then = good(plan, signal, ROUTER.at), good(plan, signal, ideal.at)
    assert then > now + 10
    everywhere = [good(plan, signal, at) for at in sim._clear(plan.floors[0], ground, 40)]
    assert then > max(everywhere) - 12
    # The place is in the area where it does as well, and the corner it was in is not.
    zone, most = ideal.zone.values, max(v or 0 for v in ideal.zone.values)
    assert (zone[ground.cell(ideal.at)] or 0) > 0.5 * most
    assert (zone[ground.cell(ROUTER.at)] or 0) < 0.5 * most
    # Already there, there is nothing to win.
    again = sim.advice(plan, "f1", ground, found, "5", (replace(ROUTER, at=ideal.at),), "d1",
                       today=(ROUTER,))  # fmt: skip
    assert again is not None and again.ideal is not None and not again.ideal.worth_it


def test_one_more_device_goes_where_the_other_does_not_reach() -> None:
    plan = draw_home()
    found = heard(plan, weak(plan), 25)
    advice = sim.advice(plan, "f1", ground_of(plan), found, "5", (ROUTER,), "new1")
    assert advice is not None and advice.ideal is not None
    assert math.dist(advice.ideal.at, ROUTER.at) > 3 and advice.ideal.gain > 5


def test_it_stops_when_told_and_goes_on_from_there() -> None:
    plan = draw_home("other")
    ground, calls = ground_of(plan), 0

    def stop() -> bool:
        nonlocal calls
        calls += 1
        return calls > 5

    assert sim.advice(plan, "f1", ground, [], "5", (ROUTER,), "d1", stop=stop) is None
    maker = sim._choosers[0]
    assert len(maker.heard) == 5
    done = sim.advice(plan, "f1", ground, [], "5", (ROUTER,), "d1")
    assert done is not None and sim._choosers[0] is maker


def test_the_network_outlets_have_their_number() -> None:
    plan = draw_home()
    floor = plan.floors[0]
    sockets = (Device("s1", "socket", (5200, 3000)), Device("s2", "socket", (200, 200)))
    plan = plan.with_floor(replace(floor, devices=(*floor.devices, *sockets)))
    advice = sim.advice(plan, "f1", ground_of(plan), [], "5", (ROUTER,), "d1")
    assert advice is not None and advice.ideal is not None
    values = dict(advice.ideal.outlets)
    assert values["s1"] > values["s2"]


def test_the_places_to_try_are_all_over_the_home() -> None:
    """One of each so many cells in a row used to line them all up in the same column."""
    plan = draw_home()
    ground = ground_of(plan)
    for most in (40, 90, 150):
        chosen = [ground.center(i) for i in sim._spread(ground, most)]
        assert 0.4 * most < len(chosen) < 2 * most
        assert len({x for x, _ in chosen}) > 4 and len({y for _, y in chosen}) > 4


# --- the router that moved ------------------------------------------------------------------------


def test_each_measurement_remembers_where_the_router_was() -> None:
    plan = draw_home()
    signal = real(plan)
    before, after = "2026-12-01T10:00:00.000Z", "2026-12-20T10:00:00.000Z"
    moved = "2026-12-10T00:00:00.000Z"
    there = (8.4, 6.6)
    floor = plan.floors[0]
    router = replace(floor.devices[0], at=to_mm(there), before=(Stay(moved, (1000, 700), "f1"),))
    now = plan.with_floor(replace(floor, devices=(router,)))
    assert from_drawing("p", "Casa", now.drawing(), NOW, NOW).floors[0].devices == (router,)
    assert [s.at for s in sim.sources_of(now, before)] == [ROUTER.at]
    assert [s.at for s in sim.sources_of(now, after)] == [there] == [
        s.at for s in sim.sources_of(now)
    ]  # fmt: skip
    points = spots(plan, 24)
    found = [place(at, signal(at), before) for at in points[:12]]
    found += [place(at, signal(at, there), after) for at in points[12:]]
    known = sim.study(now, found)
    assert known.places == 2 and known.error < 1.5
    # Read as if it had always been there, nothing fits.
    always = plan.with_floor(replace(floor, devices=(replace(router, before=()),)))
    assert sim.study(always, found).error > 3 * known.error
    assert sim.moves_of(now) == [moved] and sim.moves_of(plan) == []
    assert sim.trend_of(now, "f1", ground_of(now), found) is None  # of two homes at once


def test_a_device_that_was_not_there_yet() -> None:
    plan = draw_home()
    floor = plan.floors[0]
    new = Device("d9", "repeater", (8000, 6000), since="2026-12-10T00:00:00.000Z")
    plan = plan.with_floor(replace(floor, devices=(*floor.devices, new)))
    assert len(sim.sources_of(plan, "2026-12-01T00:00:00.000Z")) == 1
    assert len(sim.sources_of(plan, "2026-12-11T00:00:00.000Z")) == 2 == len(sim.sources_of(plan))
