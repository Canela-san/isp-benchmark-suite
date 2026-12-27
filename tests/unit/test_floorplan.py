"""The floor plan drawn by hand, and the map colored on it."""

from __future__ import annotations

import itertools
import json
import math
import time
from dataclasses import replace

import pytest

from ispbench.analysis.heatmap import Ground, Sample, heat
from ispbench.domain import FloorPlan
from ispbench.domain.floorplan import (
    MAX_PARTS,
    Part,
    Point,
    RoomLabel,
    Segment,
    bounds,
    door_at,
    from_drawing,
    part_at,
    rectangle,
    settle,
    standing,
    straighten,
    with_walls,
    without,
)
from tests.factories import NOW


def make_plan(**changes: object) -> FloorPlan:
    return replace(FloorPlan(id="p", title="Casa", created_at=NOW, updated_at=NOW), **changes)  # type: ignore[arg-type]


def two_rooms() -> FloorPlan:
    """A bedroom and a living room side by side, 4 by 4 metres each, with a door between them."""
    plan = make_plan(rooms=(RoomLabel("Quarto", (2, 2)), RoomLabel("Sala", (6, 2))))
    for corners in (rectangle((0, 0), (4, 4)), rectangle((4, 0), (8, 4))):
        plan = with_walls(plan, corners)
    door = door_at(plan, (4.1, 1.0))
    assert door is not None
    return replace(plan, doors=(door,))


# --- drawing --------------------------------------------------------------------------------------


def stroke(*corners: Point, wobble: float = 0.08) -> list[Point]:
    """What a hand does between corners: many points, none of them exactly on the line."""
    points = []
    for a, b in itertools.pairwise(corners):
        for n in range(20):
            t = n / 20
            shake = wobble * math.sin(n * 2.1)
            points.append((a[0] + (b[0] - a[0]) * t + shake, a[1] + (b[1] - a[1]) * t - shake))
    return [*points, corners[-1]]


def test_a_shaky_line_becomes_a_straight_wall() -> None:
    assert straighten(stroke((0.1, 0.05), (4.1, 0.3))) == [(0.0, 0.0), (4.0, 0.0)]


def test_a_whole_house_in_one_stroke() -> None:
    drawn = stroke((0, 0), (6.1, 0.2), (5.9, 4.1), (0.2, 3.9), (0.1, 0.3))
    corners = straighten(drawn)
    assert corners[0] == corners[-1]  # it closes
    assert len(corners) == 5
    for (ax, ay), (bx, by) in itertools.pairwise(corners):
        assert ax == bx or ay == by  # nothing is crooked


def test_a_slanted_wall_stays_slanted() -> None:
    (ax, ay), (bx, by) = straighten(stroke((0, 0), (3, 3)))
    assert abs((bx - ax) - (by - ay)) <= 0.25


@pytest.mark.parametrize("path", [[], [(1, 1)], [(1, 1), (1.05, 1.02)]])
def test_a_click_is_not_a_wall(path: list[Point]) -> None:
    assert straighten(path) == []


def test_neighbors_share_the_wall_between_them() -> None:
    plan = two_rooms()
    assert len(plan.walls) == 7  # not 8: the one in the middle is drawn once


def test_what_is_drawn_beside_a_wall_joins_it() -> None:
    plan = with_walls(make_plan(), rectangle((0, 0), (4, 4)))
    beside = settle(plan, rectangle((4.25, 0.25), (8, 4)))
    assert min(x for x, _ in beside) == 4.0 and min(y for _, y in beside) == 0.0
    ground = ground_of(with_walls(plan, beside))
    assert len({ground.room[ground.cell((x, 2))] for x in (2, 6)}) == 2


def test_a_wall_that_almost_arrives_arrives() -> None:
    plan = with_walls(make_plan(), rectangle((0, 0), (6, 4)))
    assert settle(plan, [(3.0, 0.25), (3.0, 3.75)]) == [(3.0, 0.0), (3.0, 4.0)]
    assert settle(plan, [(2.0, 1.0), (3.0, 2.5)]) == [(2.0, 1.0), (3.0, 2.5)]  # far from any


def test_the_door_opens_the_wall_it_is_on() -> None:
    plan = two_rooms()
    middle = [s for s in standing(plan) if s.a[0] == s.b[0] == 4]
    assert len(middle) == 2
    assert sum(s.length for s in middle) == pytest.approx(4 - 0.8)
    assert len(standing(plan)) == len(plan.walls) + 1


def test_a_door_only_on_a_wall() -> None:
    plan = two_rooms()
    assert door_at(plan, (2, 2)) is None
    corner = door_at(plan, (0.0, 0.05))
    assert corner is not None
    assert corner.length == pytest.approx(0.8)  # near a corner it moves instead of shrinking
    assert min(*corner.a, *corner.b) >= 0


def test_erasing_what_is_under_the_pointer() -> None:
    plan = replace(two_rooms(), router=(7, 3))
    assert part_at(plan, (7.1, 3.1)) == Part("router")
    assert part_at(plan, (2.5, 2.1)) == Part("room", 0)
    assert part_at(plan, (3, 3)) is None
    part = part_at(plan, (4, 1))
    assert part == Part("door", 0)
    assert not without(plan, part).doors
    wall = part_at(plan, (4, 3))
    assert wall is not None and wall.kind == "wall"
    opened = without(plan, wall)
    assert len(opened.walls) == 6 and not opened.doors  # the door goes with its wall


def test_the_drawing_comes_back_as_it_was_saved() -> None:
    plan = replace(two_rooms(), router=(7, 3))
    assert from_drawing(plan.id, plan.title, plan.drawing(), NOW, NOW) == plan
    assert bounds(plan) == (0, 0, 8, 4)
    assert bounds(make_plan()) is None


@pytest.mark.parametrize(
    "change",
    [
        {"version": 9},
        {"walls": [[0, 0, 1]]},
        {"walls": [[0, 0, 1, "Infinity"]]},
        {"walls": [[0, 0, 1, 1e9]]},
        {"walls": [[0, 0, 1, 1]] * (MAX_PARTS + 1)},
        {"rooms": [{"name": " ", "at": [0, 0]}]},
        {"rooms": [{"at": [0, 0]}]},
        {"router": 3},
    ],
)
def test_a_drawing_made_to_do_harm_is_refused(change: dict[str, object]) -> None:
    text = json.dumps({**json.loads(two_rooms().drawing()), **change})
    with pytest.raises(ValueError):
        from_drawing("p", "Casa", text, NOW, NOW)


# --- the map --------------------------------------------------------------------------------------


def ground_of(plan: FloorPlan) -> Ground:
    ground = Ground.of(plan)
    assert ground is not None
    return ground


def test_each_place_knows_its_room() -> None:
    ground = ground_of(two_rooms())
    assert ground.room_name((1, 3.5)) == "Quarto"
    assert ground.room_name((7.5, 0.5)) == "Sala"
    assert ground.room_name((-0.5, 2)) is None  # the street


def test_a_plan_that_does_not_close_has_no_outside() -> None:
    plan = make_plan(walls=(Segment((0, 0), (4, 0)),))
    ground = ground_of(plan)
    assert ground.inside is None
    assert ground.room_name((1, 1)) is None


def test_a_wall_is_a_longer_way_than_a_door() -> None:
    open_plan = two_rooms()
    ways = ground_of(open_plan)
    far = ways.ways(ways.cell((3.5, 1.0)))
    through_the_door = far[ways.cell((4.5, 1.0))]
    shut = ground_of(replace(open_plan, doors=()))
    through_the_wall = shut.ways(shut.cell((3.5, 1.0)))[shut.cell((4.5, 1.0))]
    assert through_the_door < 1.6
    assert through_the_wall == pytest.approx(through_the_door + 4.0, abs=0.5)


def test_the_map_follows_the_walls() -> None:
    plan = replace(two_rooms(), doors=())
    ground = ground_of(plan)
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
    plan = with_walls(make_plan(), rectangle((0, 0), (20, 3)))
    ground = ground_of(plan)
    found = heat(ground, [Sample((1, 1.5), 100.0)])
    assert found.certainty[ground.cell((2, 1.5))] == 1.0
    assert 0 < found.certainty[ground.cell((6, 1.5))] < 1
    assert found.certainty[ground.cell((15, 1.5))] == 0.0


def test_the_same_spot_twice_counts_once() -> None:
    ground = ground_of(two_rooms())
    here = [Sample((2, 2), v) for v in (100.0, 110.0, 400.0)]
    found = heat(ground, here)
    assert found.values[ground.cell((2, 2))] == pytest.approx(110.0)


def test_a_big_house_is_colored_in_no_time() -> None:
    plan = make_plan()
    for column in range(6):
        for row in range(4):
            corners = rectangle((column * 5, row * 4), (column * 5 + 5, row * 4 + 4))
            plan = with_walls(plan, corners)
    samples = [Sample((c * 5 + 2.5, r * 4 + 2), float(c * r)) for c in range(6) for r in range(4)]
    start = time.perf_counter()
    heat(ground_of(plan), samples)
    assert time.perf_counter() - start < 3.0
