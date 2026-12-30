"""The colors of the map: what separates two places, and what is not known."""

from __future__ import annotations

import time
from dataclasses import replace

import pytest

from ispbench.analysis.heatmap import (
    Ground,
    Sample,
    heat,
    materials_help,
    typical_error,
)
from ispbench.domain import FloorPlan
from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import Floor, Point
from tests.plans import grid_home, make_plan, two_rooms


def ground_of(plan: FloorPlan, *, materials: bool = True) -> Ground:
    ground = Ground.of(plan, materials=materials)
    assert ground is not None
    return ground


def without_doors(floor: Floor) -> Floor:
    return replace(floor, openings=())


def test_each_place_knows_its_room() -> None:
    ground = ground_of(make_plan(two_rooms()))
    assert ground.room_name((1, 3.5)) == "Quarto"
    assert ground.room_name((7.5, 0.5)) == "Sala"
    assert ground.room_name((-0.5, 2)) is None  # the street
    inside = len(ground.cells_inside) * ground.step**2
    assert inside == pytest.approx(32, rel=0.05)


def test_a_plan_that_does_not_close_has_no_outside() -> None:
    ground = ground_of(make_plan(edit.with_walls(Floor(id="f1"), [(0, 0), (4000, 0)])))
    assert ground.inside is None
    assert ground.room_name((1, 1)) is None


def test_a_wall_is_a_longer_way_than_a_door() -> None:
    floor = two_rooms()
    through_the_door = ground_of(make_plan(floor)).distance((3.5, 1.0), (4.5, 1.0))
    shut = ground_of(make_plan(without_doors(floor)))
    through_the_wall = shut.distance((3.5, 1.0), (4.5, 1.0))
    assert through_the_door < 1.6
    assert through_the_wall == pytest.approx(through_the_door + 4.0, abs=0.2)


@pytest.mark.parametrize("shift", [0, 3, 37, 63, 91, 124])
def test_a_wall_anywhere_is_never_a_gap(shift: int) -> None:
    """Walls are at any millimeter, and the cells are not: none may leave a way through."""
    floor = edit.with_walls(Floor(id="f1"), edit.rectangle((0, 0), (4000 + shift, 4000)))
    floor = edit.with_walls(floor, edit.rectangle((4000 + shift, 0), (8000, 4000)))
    floor = edit.with_walls(floor, [(shift, 4000), (4000 + shift, 0)])  # and a slanted one
    ground = ground_of(make_plan(floor))
    assert ground.distance((3.8, 3.0), (4.4, 3.0)) > 4
    assert ground.distance((1.0, 2.0), (3.0, 2.0)) > 4


def test_a_spot_beside_a_wall_stays_on_its_side() -> None:
    ground = ground_of(make_plan(without_doors(two_rooms())))
    for x in (3.99, 3.95, 4.01, 4.05):
        cell = ground.cell((x, 2.0))
        assert (ground.center(cell)[0] < 4) == (x < 4)


def test_the_map_follows_the_walls() -> None:
    ground = ground_of(make_plan(without_doors(two_rooms())))
    found = heat(ground, [Sample((3, 2), -40.0), Sample((7, 2), -80.0)])

    def at(point: Point) -> float:
        value = found.values[ground.cell(point)]
        assert value is not None
        return value

    # One step to each side of the wall: near in the air, each with the value of its own room.
    assert at((3.7, 2)) > -50
    assert at((4.4, 2)) < -65
    assert found.values[ground.cell((-0.5, 2))] is None  # nothing is painted on the street


def test_far_from_what_was_measured_the_map_fades() -> None:
    floor = edit.with_walls(Floor(id="f1"), edit.rectangle((0, 0), (20_000, 3000)))
    ground = ground_of(make_plan(floor))
    found = heat(ground, [Sample((1, 1.5), 100.0)])
    assert found.certainty[ground.cell((2, 1.5))] == pytest.approx(1.0)
    assert 0 < found.certainty[ground.cell((6, 1.5))] < 1
    assert found.certainty[ground.cell((15, 1.5))] == 0.0


def test_the_same_spot_twice_counts_once() -> None:
    ground = ground_of(make_plan(two_rooms()))
    found = heat(ground, [Sample((2, 2), v) for v in (100.0, 110.0, 400.0)])
    assert found.values[ground.cell((2, 2))] == pytest.approx(110.0)


# --- materials ------------------------------------------------------------------------------------


def across(floor: Floor, **options: str) -> float:
    return ground_of(make_plan(floor, **options)).distance((3.5, 3.0), (4.5, 3.0))


def test_each_material_keeps_apart_as_much_as_it_takes() -> None:
    floor = without_doors(two_rooms())
    walls = {w.id for w in floor.walls}
    of = {m: across(edit.changed(floor, walls, material=m)) for m in ("drywall", "brick", "glass")}
    assert of["glass"] < of["drywall"] < of["brick"] == across(floor)
    assert across(floor, material="drywall") == of["drywall"]  # what was said of the whole home
    assert ground_of(
        make_plan(edit.changed(floor, walls, material="glass")), materials=False
    ).distance((3.5, 3.0), (4.5, 3.0)) == across(floor)


def test_a_window_is_lighter_than_its_wall_and_a_shut_door_heavier_than_an_open_one() -> None:
    floor = without_doors(two_rooms())
    middle = next(w for w in floor.walls if {floor.corners[c][0] for c in (w.a, w.b)} == {4000})
    window = edit.with_opening(floor, middle.id, "window", 3000, 1500)
    assert across(edit.with_opening(floor, middle.id, "door", 3000)) < across(window)
    assert across(window) < across(floor)
    shut = edit.with_opening(floor, middle.id, "door", 3000)
    shut = edit.changed(shut, {shut.openings[0].id}, material="wood")
    assert across(edit.with_opening(floor, middle.id, "door", 3000)) < across(shut) < across(floor)


def test_the_spots_say_whether_the_materials_help() -> None:
    floor = without_doors(two_rooms())
    glass = make_plan(edit.changed(floor, {w.id for w in floor.walls}, material="glass"))
    plain, light = ground_of(glass, materials=False), ground_of(glass)
    spots = ((1.0, 1.0), (3.4, 1.0), (3.4, 3.2), (4.6, 1.0), (4.6, 3.2), (7.0, 1.0))
    same = [Sample(at, -50.0 - 3 * at[0]) for at in spots]  # the wall takes nothing
    split = [Sample(at, -40.0 if at[0] < 4 else -85.0) for at in spots]  # it takes a lot
    assert materials_help(plain, light, same)
    assert not materials_help(plain, light, split)
    assert typical_error(plain, same[:3]) is None  # too few to say


# --- fast enough to follow the hand ---------------------------------------------------------------


def test_a_big_home_is_colored_in_no_time() -> None:
    plan = make_plan(grid_home(6, 4))
    samples = [
        Sample((c * 5 + 2.5, r * 4 + y), float(c * r)) for c in range(6) for r in range(4)
        for y in (1, 3)
    ]  # fmt: skip
    start = time.perf_counter()
    heat(ground_of(plan), samples)
    assert time.perf_counter() - start < 3.0
