"""The router somewhere else: a guess that has to prove itself on the spots measured."""

from __future__ import annotations

import math
import random
from dataclasses import replace

import pytest

from ispbench import homemap, whatif
from ispbench.analysis.heatmap import Ground
from ispbench.analysis.router import FEWEST, RouterModel, fit, judged
from ispbench.domain import FloorPlan
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import to_mm
from ispbench.homemap import Place
from tests.homes import draw_home, spots_with_signal

TRUTH = RouterModel(base=-38.0, slope=27.5, wall=7.0)


def points(noise: float, size: int = 14, seed: int = 3) -> tuple[tuple[float, float, float], ...]:
    chance = random.Random(seed)  # noqa: S311
    made = []
    for _ in range(size):
        meters, walls = chance.uniform(1, 14), float(chance.randrange(4))
        made.append((meters, walls, TRUTH.signal(meters, walls) + chance.gauss(0, noise)))
    return tuple(made)


def test_it_finds_how_the_signal_falls() -> None:
    model = fit(points(0.0, 30))
    assert (model.slope, model.wall) == pytest.approx((TRUTH.slope, TRUTH.wall), abs=2.5)
    assert model.signal(8, 2) == pytest.approx(TRUTH.signal(8, 2), abs=1.5)
    assert model.signal(0.1, 0) == model.signal(1, 0)  # nobody is inside the router


def test_it_is_shown_only_where_it_guesses_right() -> None:
    model, error = judged(points(2.0))
    assert model is not None and error is not None and error < 4 and model.error == error
    chance = random.Random(1)  # noqa: S311
    wild = tuple((m, w, chance.uniform(-85, -35)) for m, w, _ in points(0.0))
    assert judged(wild)[0] is None
    assert judged(points(0.0, FEWEST - 1)) == (None, None)
    # The same everywhere: the average is as good a guess, and the walls explain nothing.
    flat = tuple((m, w, -50.0) for m, w, _ in points(0.0))
    assert judged(flat)[0] is None


def test_counting_walls_fast_is_the_same_as_counting_them() -> None:
    floor = draw_home().floors[0]
    count, chance = whatif.walls_counter(floor), random.Random(8)  # noqa: S311
    for _ in range(400):
        a = chance.uniform(-1, 11), chance.uniform(-1, 9)
        b = chance.uniform(-1, 11), chance.uniform(-1, 9)
        assert count(a, b) == homemap.walls_between(floor, a, b)


def model_and_ground(plan: FloorPlan) -> tuple[RouterModel, Ground, list[Place]]:
    router = whatif.router_of(plan, plan.floors[0])
    assert router is not None
    count = whatif.walls_counter(plan.floors[0])
    found = spots_with_signal(
        plan, lambda at: TRUTH.signal(math.dist(router, at), count(router, at))
    )
    model, why = whatif.model_of(plan, "f1", found)
    ground = Ground.of(plan, materials=False)
    assert model is not None and not why and ground is not None
    return model, ground, found


def test_the_home_with_the_router_in_another_place() -> None:
    plan = draw_home()
    model, ground, _ = model_and_ground(plan)
    today = whatif.router_of(plan, plan.floors[0])
    assert today is not None
    _, same = whatif.guess(plan, "f1", ground, model, today)
    assert same.good_pct == pytest.approx(same.now_pct, abs=3)
    heat, there = whatif.guess(plan, "f1", ground, model, (8.5, 6.5))
    names = {r.id: r.name for r in plan.floors[0].rooms}
    assert len(there.rooms) == len(names)
    office = next(i for i, name in names.items() if name == "Escritório")
    assert there.rooms[office] > same.rooms[office] + 10
    near, far = heat.values[ground.cell((8.5, 6.4))], heat.values[ground.cell((1.0, 1.0))]
    assert near is not None and far is not None and near > far + 10
    assert there.now_pct == same.now_pct


def test_the_best_place_covers_more_of_the_home() -> None:
    plan = draw_home()
    model, ground, _ = model_and_ground(plan)
    best = whatif.best_place(plan, "f1", ground, model)
    assert best is not None
    _, there = whatif.guess(plan, "f1", ground, model, best)
    assert there.good_pct >= there.now_pct + whatif.WORTH_PCT - 1
    floor = plan.floors[0]
    assert min(shapes.off_line(to_mm(best), *floor.ends(w)) for w in floor.walls) >= 300
    router = floor.routers[0]
    moved = replace(floor, devices=(replace(router, at=to_mm(best)),))
    again = whatif.best_place(plan.with_floor(moved), "f1", ground, model)
    assert again is None  # it is already there


def test_why_there_is_no_guess() -> None:
    plan = draw_home()
    _, _, found = model_and_ground(plan)
    assert str(FEWEST) in whatif.model_of(plan, "f1", found[:3])[1]
    floor = edit.with_device(plan.floors[0], "repeater", (8000, 6000))
    assert "um roteador só" in whatif.model_of(plan.with_floor(floor), "f1", found)[1]
