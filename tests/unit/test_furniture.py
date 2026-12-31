"""The pieces of the catalog, the floors and the walls the eye goes over."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import MATERIALS, OVER, Floor
from ispbench.domain.furniture import BY_ID, FINISHES, KINDS, TONES, kind_of
from ispbench.homemap import walls_between
from tests.plans import make_plan, two_rooms
from tests.unit.test_floorplan import read


def test_every_piece_has_a_size_a_height_and_a_color() -> None:
    assert len(KINDS) == len(BY_ID) > 60
    for kind in KINDS:
        assert all(20 <= side <= 9000 for side in kind.size), kind.id
        assert 0 < kind.tall <= 6000 and kind.tone in TONES, kind.id
    assert kind_of("nave") is BY_ID["box"]


def test_colors_floors_and_sides_come_back_from_the_file() -> None:
    floor = edit.with_thing(two_rooms(), "corner_sofa", (6000, 2000), 90, "green")
    floor = edit.with_finish(floor, (2000, 2000), "wood", "")
    floor = replace(floor, things=(replace(floor.things[0], flip=True),))
    plan = make_plan(floor)
    back = read(plan.drawing()).floors[0]
    assert back.things == floor.things and back.things[0].color == "green"
    assert [r.finish for r in back.rooms] == ["wood", ""]
    odd = json.loads(plan.drawing())
    odd["floors"][0]["things"][0]["color"] = "furta-cor"
    odd["floors"][0]["rooms"][0]["finish"] = "lava"
    there = read(json.dumps(odd)).floors[0]
    assert there.things[0].color == "" and there.rooms[0].finish == ""


def test_a_floor_needs_a_room_and_gives_it_a_name() -> None:
    floor = edit.with_walls(Floor(id="f1"), edit.rectangle((0, 0), (3000, 3000)))
    assert edit.with_finish(floor, (9000, 9000), "wood", "Cômodo 1") is floor
    assert edit.with_finish(floor, (1500, 1500), "", "Cômodo 1") is floor
    made = edit.with_finish(floor, (1500, 1500), "tile", "Cômodo 1")
    assert [(r.name, r.finish) for r in made.rooms] == [("Cômodo 1", "tile")]
    again = edit.with_finish(made, (1000, 1000), "grass", "Cômodo 2")
    assert [(r.name, r.finish) for r in again.rooms] == [("Cômodo 1", "grass")]
    assert "" in FINISHES and "grass" in FINISHES


@pytest.mark.parametrize("material", sorted(OVER))
def test_the_signal_goes_over_what_is_low(material: str) -> None:
    floor = two_rooms()
    middle = next(w for w in floor.walls if {floor.corners[c][0] for c in (w.a, w.b)} == {4000})
    assert material in MATERIALS
    low = replace(floor, walls=tuple(
        replace(w, material=material) if w.id == middle.id else w for w in floor.walls
    ))  # fmt: skip
    a, b = (2.0, 3.0), (6.0, 3.0)
    assert (walls_between(floor, a, b), walls_between(low, a, b)) == (1, 0)
    # They still part one room from the other.
    assert len(shapes.shape(low).faces) == 2


def test_a_mirrored_piece_shows_its_other_side() -> None:
    floor = edit.with_thing(two_rooms(), "corner_sofa", (2000, 2000))
    once = edit.mirrored(floor, {floor.things[0].id})
    assert once.things[0].flip and not edit.mirrored(once, {floor.things[0].id}).things[0].flip


def test_a_click_picks_what_is_on_the_rug() -> None:
    floor = edit.with_thing(two_rooms(), "coffee_table", (2000, 2000))
    floor = edit.with_thing(floor, "rug", (2000, 2000))
    table, rug = floor.things
    on = shapes.part_at(floor, (2000, 2000), 50)
    beside = shapes.part_at(floor, (2000 - rug.size[0] / 2 + 100, 2000), 50)
    assert on is not None and beside is not None
    assert (on.id, beside.id) == (table.id, rug.id) and math.dist(table.at, rug.at) == 0
