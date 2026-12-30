"""The floor plan as it is stored, the lengths people type, and where the hand meant to point."""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import MAX_PARTS, Floor, FloorPlan, Mm, bounds, from_drawing
from ispbench.domain.plan_measures import (
    Aids,
    at_distance,
    read_angle,
    read_length,
    snapped,
)
from ispbench.domain.plan_shapes import Part, part_at
from tests.factories import NOW
from tests.plans import make_plan, two_rooms


def everything() -> FloorPlan:
    """One of each thing a plan can have."""
    floor = two_rooms()
    wall = floor.walls[0].id
    floor = edit.changed(floor, {wall}, thick=123, material="drywall")
    floor = edit.with_opening(floor, wall, "window", 2000, 1234)
    floor = edit.changed(floor, {floor.openings[-1].id}, far_hinge=True, material="low_e")
    floor = edit.with_device(floor, "router", (7000, 3000), "O da sala")
    floor = edit.with_thing(floor, "fridge", (500, 500), 90)
    floor = edit.with_note(floor, "Quadro de luz", (100, 3000))
    floor = edit.with_dimension(floor, (0, 0), (3543, 0), 400)
    room = replace(floor.rooms[0], label=(1500, 1600))
    floor = replace(floor, name="Térreo", rooms=(room, *floor.rooms[1:]))
    above = replace(two_rooms(), id="f2", name="Em cima", slab="wood")
    return make_plan(floor, floors=(floor, above), thick=90, material="block", measure="axis")


def read(text: str) -> FloorPlan:
    return from_drawing("p", "Casa", text, NOW, NOW)


# --- stored ---------------------------------------------------------------------------------------


def test_the_drawing_comes_back_as_it_was_saved() -> None:
    plan = everything()
    assert read(plan.drawing()) == plan
    assert read(plan.drawing()).drawing() == plan.drawing()
    assert plan.room_names() == ["Quarto", "Sala"]
    assert plan.floor(None).name == "Térreo" and plan.floor("f2").name == "Em cima"
    assert bounds(two_rooms()) == (0, 0, 8000, 4000) and bounds(Floor(id="f")) is None


@pytest.mark.parametrize(
    "change",
    [
        {"version": 9},
        {"floors": []},
        {"floors": [{"id": "f1"}]},
        {"floors": [{"id": str(n), "corners": {}, "walls": []} for n in range(20)]},
        {"thick": 0},
        {"thick": 1.5},
    ],
)
def test_a_drawing_made_to_do_harm_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        read(json.dumps({**json.loads(everything().drawing()), **change}))


@pytest.mark.parametrize(
    ("group", "rows"),
    [
        ("corners", {"c1": [0, 10**9]}),
        ("corners", {"c1": [0, 0.5]}),
        ("corners", {"c1": [0]}),
        ("walls", [{"id": "w1", "from": "c1", "to": "c99"}]),
        ("walls", [{"id": "w1", "from": "c1", "to": "c1"}]),
        ("walls", [{"id": "w1", "from": "c1", "to": "c2", "thick": -3}]),
        ("walls", [{"id": f"w{n}", "from": "c1", "to": "c2"} for n in range(MAX_PARTS)]),
        ("openings", [{"id": "o1", "wall": "w99", "kind": "door", "at": 0, "width": 800}]),
        ("openings", [{"id": "o1", "wall": "w1", "kind": "door", "at": 0, "width": 0}]),
        ("rooms", [{"id": "r1", "name": " ", "inside": [0, 0]}]),
        ("rooms", [{"id": "r1", "inside": [0, 0]}]),
        ("rooms", [{"id": "w1", "name": "Sala", "inside": [0, 0]}]),  # the id of a wall
        ("notes", [{"id": "n1", "text": "x" * 5000, "at": [0, 0]}]),
        ("things", [{"id": "t1", "kind": "bed", "at": [0, 0], "size": [0, 0]}]),
    ],
)
def test_a_floor_made_to_do_harm_is_refused(group: str, rows: object) -> None:
    data = json.loads(everything().drawing())
    data["floors"][0][group] = rows
    with pytest.raises(ValueError):
        read(json.dumps(data))


def test_what_a_later_version_adds_does_not_stop_this_one() -> None:
    data = json.loads(everything().drawing())
    data["floors"][0]["things"][0]["kind"] = "piano"
    data["floors"][0]["walls"][0]["material"] = "bambu"
    floor = read(json.dumps(data)).floors[0]
    assert floor.things[0].kind == "box" and floor.walls[0].material == ""


OLD = {
    "version": 1,
    "walls": [[0, 0, 5.5, 0], [5.5, 0, 5.5, 4.5], [5.5, 4.5, 0, 4.5], [0, 4.5, 0, 0],
              [2.25, 0, 2.25, 4.5], [5.5, 2, 9.5, 2]],
    "doors": [[2.25, 1.2, 2.25, 2.0], [0, 3.1, 0, 2.3], [20, 20, 20.8, 20]],
    "rooms": [{"name": "Sala", "at": [4, 2]}, {"name": "Quarto", "at": [1, 1.5]}],
    "router": [0.75, 0.73],
}  # fmt: skip


def test_a_plan_of_the_first_version_opens_the_same() -> None:
    plan = read(json.dumps(OLD))
    (floor,) = plan.floors
    # The same lines, now cut where they meet.
    assert bounds(floor) == (0, 0, 9500, 4500)
    assert sum(floor.length(w) for w in floor.walls) == 2 * 5500 + 3 * 4500 + 4000
    assert len(floor.walls) == 9 and len(shapes.shape(floor).faces) == 2
    assert [d.at for d in floor.devices] == [(750, 730)]
    assert [(r.name, r.at) for r in floor.rooms] == [
        ("Sala", (4000, 2000)),
        ("Quarto", (1000, 1500)),
    ]
    # Each door where it was, and the one that was on no wall is gone.
    assert len(floor.openings) == 2
    first, second = (sorted(shapes.opening_ends(floor, o)) for o in floor.openings)
    assert first == [(2250, 1200), (2250, 2000)] and second == [(0, 2300), (0, 3100)]
    assert plan.measure == "axis"  # that screen said the length of the line
    assert read(plan.drawing()) == plan
    assert json.loads(plan.drawing())["version"] == 2


@pytest.mark.parametrize(
    "change",
    [
        {"walls": [[0, 0, 1]]},
        {"walls": [[0, 0, 1, "Infinity"]]},
        {"walls": [[0, 0, 1, 1e9]]},
        {"rooms": [{"name": " ", "at": [0, 0]}]},
        {"router": 3},
    ],
)
def test_an_old_drawing_made_to_do_harm_is_refused(change: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        read(json.dumps({**OLD, **change}))


# --- typed lengths --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "size"),
    [
        ("3,543", 3543), ("3.543", 3543), (" 3,543 m ", 3543), ("354,3 cm", 3543),
        ("354,3cm", 3543), ("3543 mm", 3543), ("3543mm", 3543), ("3m54", 3540), ("3m543", 3543),
        ("3 m 54 cm", 3540), ("2,10+1,443", 3543), ("4 - 0,457", 3543), ("1m20+80 cm", 2000),
        ("3", 3000), ("3,", 3000), (",9", 900), ("354", 3540), ("3543", 3543), ("0,15", 150),
        ("12,5", 12500), ("0,001", 1),
    ],
)  # fmt: skip
def test_a_length_is_read_the_way_people_write_it(text: str, size: int) -> None:
    assert read_length(text) == size


@pytest.mark.parametrize(
    "text", ["", "abc", "3 4", "3,5,4", "+", "3+", "3 cm 4", "-2", "0", "1e9", "3x", "9999999999"]
)
def test_what_is_not_a_length_is_not_guessed(text: str) -> None:
    assert read_length(text) is None


@given(st.integers(1, 999_999))
def test_any_millimeter_can_be_typed(size: int) -> None:
    assert read_length(f"{size / 1000:.3f}".replace(".", ",")) == size
    assert read_length(f"{size} mm") == size
    assert read_length(f"{size / 10:.1f} cm") == size


def test_the_unit_the_person_works_in() -> None:
    assert read_length("354,3", "cm") == 3543 and read_length("3543", "mm") == 3543
    assert read_length("3,543 m", "cm") == 3543
    assert (read_angle("45°"), read_angle("-90"), read_angle("22,5")) == (45, 270, 22.5)
    assert read_angle("x") is None and read_angle("nan") is None


@given(st.integers(1, 40_000), st.floats(0, 360))
def test_a_wall_typed_while_drawing_has_that_length(size: int, angle: float) -> None:
    turn = math.radians(angle)
    toward = (1000 + 5000 * math.cos(turn), 1000 + 5000 * math.sin(turn))
    end = at_distance((1000, 1000), toward, size)
    assert size < 30 or math.floor(math.dist((1000, 1000), end) + 0.5) == size


# --- the magnet -----------------------------------------------------------------------------------


def held(p: tuple[float, float], start: Mm | None = None, **aids: object) -> tuple[Mm, str]:
    found = snapped(two_rooms(), p, 100, replace(Aids(), **aids), start=start)  # type: ignore[arg-type]
    return found.at, found.kind


def test_the_hand_holds_on_to_what_is_near() -> None:
    assert held((4030, -40)) == ((4000, 0), "corner")
    assert held((2030, 40)) == ((2000, 0), "middle")
    assert held((1234, 40)) == ((1250, 0), "wall")
    assert held((1234, 1567)) == ((1250, 1550), "grid")
    assert held((1234.4, 1567.2), step=0) == ((1234, 1567), "")
    assert held((4030, -40), magnet=False) == ((4050, -50), "grid")
    assert held((1234, 4990)) == ((1250, 5000), "grid")
    assert held((4020, 5005)) == ((4000, 5000), "line")  # level with the corner above


def test_a_wall_being_drawn_goes_straight_and_stops_at_the_next() -> None:
    assert held((3000, 1100), start=(1000, 1000)) == ((3000, 1000), "grid")
    assert held((3950, 1100), start=(1000, 1000)) == ((4000, 1000), "wall")
    assert held((2000, 1900), start=(1000, 1000), magnet=False)[0] == (1955, 1955)  # at 45 degrees
    at, _ = held((3000, 1100), start=(1000, 1000), square=False)
    assert at == (3000, 1100)
    guide = snapped(two_rooms(), (8040, 5010), 100, Aids(), start=(1000, 5000))
    assert guide.at == (8000, 5000) and guide.guides  # level with the end of the house


# --- under the pointer ----------------------------------------------------------------------------


def test_what_is_under_the_pointer() -> None:
    floor = everything().floors[0]
    kinds = {
        (7000, 3080): "device", (110, 3010): "note", (4040, 1100): "opening",
        (4040, 3000): "wall", (500, 700): "thing", (1700, -400): "dimension",
    }  # fmt: skip
    for at, kind in kinds.items():
        part = part_at(floor, at, 50)
        assert part is not None and part.kind == kind, (at, part)
    assert part_at(floor, (2500, 2500), 50) is None
    door = part_at(floor, (4000, 1000), 50)
    assert isinstance(door, Part)
    assert not [o for o in edit.without(floor, {door.id}).openings if o.id == door.id]
