"""The plan in millimeters: what is typed is what is kept, and nothing done to it opens a gap."""

from __future__ import annotations

import itertools
import math
import random
import time
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, Mm, Wall
from tests.plans import grid_home, make_plan, two_rooms


def wall_between(floor: Floor, a: Mm, b: Mm) -> Wall:
    return next(w for w in floor.walls if {*floor.ends(w)} == {a, b})


def areas(floor: Floor) -> dict[str, float]:
    found = {}
    for room in floor.rooms:
        face = shapes.face_of(floor, room)
        found[room.name] = 0.0 if face is None else round(face.area / 1e6, 2)
    return found


def in_order(floor: Floor) -> None:
    """What every plan has to be after any change."""
    ends = [frozenset((w.a, w.b)) for w in floor.walls]
    assert len(set(ends)) == len(ends)
    assert len(set(floor.corners.values())) == len(floor.corners)
    assert {c for w in floor.walls for c in (w.a, w.b)} == set(floor.corners)
    for wall in floor.walls:
        a, b = floor.ends(wall)
        for name, at in floor.corners.items():
            if name not in (wall.a, wall.b):
                assert shapes.off_line(at, a, b) > 0.5, (wall, name)
    for opening in floor.openings:
        wall = floor.wall(opening.wall)
        assert wall is not None
        assert opening.at >= 0 and opening.at + opening.width <= floor.length(wall) + 1
    make_plan(floor)  # and it can be saved


# --- walls ----------------------------------------------------------------------------------------


def test_neighbors_share_the_wall_between_them() -> None:
    floor = two_rooms()
    assert len(floor.walls) == 7  # not 8: the one in the middle is drawn once
    assert len(floor.corners) == 6
    in_order(floor)


def test_a_wall_across_another_makes_a_corner() -> None:
    floor = edit.with_walls(Floor(id="f"), [(0, 0), (4000, 0)])
    floor = edit.with_walls(floor, [(2000, -1000), (2000, 1000)])
    assert len(floor.walls) == 4 and (2000, 0) in floor.corners.values()
    slanted = edit.with_walls(floor, [(100, -900), (3777, 850)])
    in_order(slanted)


def test_a_wall_over_part_of_another_is_one() -> None:
    floor = edit.with_walls(Floor(id="f"), [(0, 0), (4000, 0)])
    floor = edit.with_walls(floor, [(3000, 0), (6000, 0)])
    assert sorted(floor.length(w) for w in floor.walls) == [1000, 2000, 3000]
    in_order(floor)


def test_the_rooms_close_themselves_and_have_an_area() -> None:
    floor = two_rooms()
    # Between the faces of 15 cm walls: 3,85 by 3,85 m.
    assert areas(floor) == {"Quarto": 14.82, "Sala": 14.82}
    assert shapes.total_area(floor) == pytest.approx(2 * 3850 * 3850)
    thick = edit.changed(floor, {w.id for w in floor.walls}, thick=250)
    assert areas(thick)["Sala"] == pytest.approx(3.75 * 3.75, abs=0.01)


def test_a_block_in_the_middle_is_not_part_of_the_room() -> None:
    floor = edit.with_walls(Floor(id="f"), edit.rectangle((0, 0), (6000, 6000)))
    alone = shapes.total_area(floor)
    floor = edit.with_walls(floor, edit.rectangle((2000, 2000), (3000, 3000)))
    around = shapes.face_at(floor, (500, 500))
    inside = shapes.face_at(floor, (2500, 2500))
    assert around is not None and inside is not None and around != inside
    assert around.area == pytest.approx(alone - 1150 * 1150)
    assert not around.has((2500, 2500))
    assert around.has(around.middle)


# --- exact measures -------------------------------------------------------------------------------


@pytest.mark.parametrize("measure", ["axis", "inside", "outside"])
@pytest.mark.parametrize("push", [True, False])
@pytest.mark.parametrize("end", ["a", "b"])
def test_a_wall_gets_the_length_that_was_typed(measure: str, push: bool, end: str) -> None:
    floor = two_rooms()
    top = wall_between(floor, (0, 0), (4000, 0))
    done = edit.with_length(floor, [top.id], 3543, measure=measure, end=end, push=push)
    in_order(done)
    assert edit.shown(edit.line_length(done, [top.id], measure)) == 3543
    assert set(areas(done)) == {"Quarto", "Sala"} and all(areas(done).values())
    # The wall across goes along, and stays level.
    assert all(a[0] == b[0] or a[1] == b[1] for a, b in map(done.ends, done.walls))


def test_the_next_room_keeps_its_size_or_gives_the_difference() -> None:
    floor = two_rooms()
    top = wall_between(floor, (0, 0), (4000, 0))
    pushed = edit.with_length(floor, [top.id], 5000)
    assert areas(pushed)["Sala"] == areas(floor)["Sala"]
    given_ = edit.with_length(floor, [top.id], 5000, push=False)
    left, _, right, _ = _box(given_)
    assert (left, right) == (0, 8000)  # the house is as big as it was
    assert areas(given_)["Sala"] < areas(floor)["Sala"]


def _box(floor: Floor) -> tuple[int, int, int, int]:
    xs, ys = zip(*floor.corners.values(), strict=True)
    return min(xs), min(ys), max(xs), max(ys)


def test_two_stretches_in_line_get_one_length() -> None:
    floor = two_rooms()
    top = wall_between(floor, (0, 0), (4000, 0))
    next_ = wall_between(floor, (4000, 0), (8000, 0))
    done = edit.with_length(floor, [top.id, next_.id], 9001)
    assert edit.shown(edit.line_length(done, [top.id, next_.id])) == 9001
    across = wall_between(floor, (4000, 0), (4000, 4000))
    assert edit.with_length(floor, [top.id, across.id], 9001) == floor  # not in line


def test_each_side_of_a_room_is_one_length() -> None:
    floor = edit.with_walls(two_rooms(), [(2000, 4000), (2000, 6000)])  # it cuts the wall below
    sides = shapes.sides(floor)
    room = next(i for i, f in enumerate(shapes.shape(floor).faces) if f.has((2000, 2000)))
    mine = [s for s in sides if s.face == room]
    assert [round(s.length) for s in mine] == [3850] * 4
    below = next(s for s in mine if len(s.walls) == 2)
    assert {round(below.a[1]), round(below.b[1])} == {3925}
    loose = [s for s in sides if s.face is None]
    assert [round(s.length) for s in loose] == [1925]  # from the face of the wall it leaves
    for push in (True, False):
        done = edit.with_length(floor, below.walls, 3543, now=below.length, push=push)
        in_order(done)
        assert 3543 in {edit.shown(s.length) for s in shapes.sides(done)}
    assert len(shapes.sides(floor, "axis")) == len(floor.walls)


@given(st.integers(300, 30_000), st.integers(-7000, 7000), st.integers(-7000, 7000))
@settings(max_examples=150, deadline=None)
def test_a_slanted_wall_gets_its_length_too(length: int, x: int, y: int) -> None:
    if math.hypot(x, y) < 10:
        return
    floor = edit.with_walls(Floor(id="f"), [(0, 0), (x, y)])
    done = edit.with_length(floor, ["w1"], length)
    assert edit.shown(done.length(done.walls[0])) == length


def test_the_angle_that_was_typed() -> None:
    floor = edit.with_walls(Floor(id="f"), [(0, 0), (4000, 0)])
    done = edit.with_angle(floor, "w1", 45)
    assert done.corners["c2"] == (2828, -2828)  # up is 90
    assert edit.angle_of(done, done.walls[0]) == 45
    back = edit.with_angle(done, "w1", 0, end="a")
    assert edit.angle_of(back, back.walls[0]) == 0 and back.corners["c2"] == (2828, -2828)


def test_a_wall_typed_from_face_to_face_reaches_the_other() -> None:
    floor = edit.with_walls(Floor(id="f"), edit.rectangle((0, 0), (4000, 6000)))
    # Inside there are 3,85 m from wall to wall: typed, it goes from the middle of one to the other.
    assert edit.reaching(floor, (0, 3000), (500, 3000), 3850) == (4000, 3000)
    assert edit.reaching(floor, (0, 3000), (500, 3000), 3543) == (3618, 3000)
    assert edit.reaching(floor, (0, 3000), (500, 3000), 3543, "axis") == (3543, 3000)
    assert edit.reaching(Floor(id="f"), (0, 0), (0, 9), 3543) == (0, 3543)


def test_a_tape_that_does_not_close() -> None:
    path = [(0, 0), (4000, 0), (4000, 3000), (24, 3000), (24, 0)]
    floor = edit.with_walls(Floor(id="f"), path[:-1])
    floor = edit.with_walls(floor, [(24, 3000), (24, 16)])
    names = [next(k for k, v in floor.corners.items() if v == p) for p in [*path[:-1], (24, 16)]]
    assert not shapes.closes(floor)
    done = edit.closed_loop(floor, names)
    in_order(done)
    assert shapes.closes(done) and len(done.walls) == 4
    assert max(math.dist(floor.corners[n], done.corners[n]) for n in names[:-1]) < 24


def test_furniture_with_its_back_to_the_wall() -> None:
    floor = edit.with_walls(Floor(id="f"), edit.rectangle((0, 0), (4000, 4000)))
    assert edit.against_wall(floor, (2100, 900), (2000, 600), 200) == ((2000, 525), 0)
    assert edit.against_wall(floor, (2100, 900), (3400, 2000), 200) == ((3475, 2000), 90)
    assert edit.against_wall(floor, (2100, 900), (2000, 2000), 200) is None


# --- moving ---------------------------------------------------------------------------------------


def test_a_wall_takes_its_neighbors_along() -> None:
    floor = two_rooms()
    middle = wall_between(floor, (4000, 0), (4000, 4000))
    done = edit.moved(floor, {middle.id}, 500, 0)
    in_order(done)
    assert areas(done)["Quarto"] > areas(floor)["Quarto"] > areas(done)["Sala"]
    door = done.openings[0]
    assert door.wall == middle.id and door.at == floor.openings[0].at
    loose = edit.moved(floor, {middle.id}, 500, 0, loose=True)
    in_order(loose)
    assert len(loose.walls) == 9  # the top and the bottom are cut where it lands now


def test_what_is_in_a_room_goes_with_it() -> None:
    floor = edit.with_device(two_rooms(), "router", (6000, 1000))
    left = wall_between(floor, (0, 0), (0, 4000))
    done = edit.with_length(floor, [wall_between(floor, (0, 0), (4000, 0)).id], 6000)
    assert done.devices[0].at == (8000, 1000)  # its room was pushed two meters
    assert shapes.room_at(done, done.devices[0].at) == shapes.room_at(done, (8000, 2000))
    moved = edit.moved(floor, {left.id}, -1000, 0)
    assert moved.devices[0].at == (6000, 1000)  # the other room did not move


def test_a_door_stays_where_it_was_on_the_wall() -> None:
    floor = edit.with_walls(Floor(id="f"), [(0, 0), (5000, 0)])
    floor = edit.with_opening(floor, "w1", "door", 1000)
    assert (floor.openings[0].at, floor.openings[0].width) == (600, 800)
    longer = edit.moved(floor, {"c2"}, 1000, 0)
    assert longer.openings[0].at == 600
    other = edit.moved(floor, {"c1"}, -1000, 0)
    assert other.openings[0].at == 1600  # as far from the end that stayed
    short = edit.moved(floor, {"c2"}, -4500, 0)
    assert (short.openings[0].at, short.openings[0].width) == (0, 500)


def test_a_door_only_on_a_wall() -> None:
    floor = two_rooms()
    assert edit.with_opening(floor, "nada", "door", 0) == floor
    corner = edit.with_opening(floor, floor.walls[0].id, "door", 0)
    assert corner.openings[-1].at == 0 and corner.openings[-1].width == 800
    to = wall_between(floor, (0, 0), (4000, 0))
    dragged = edit.opening_to(floor, floor.openings[0].id, (1234, 40), 50)
    assert dragged.openings[0].wall == to.id and dragged.openings[0].at == 850


# --- taking out and putting together --------------------------------------------------------------


def test_the_wall_between_two_rooms_goes_and_the_bigger_gives_the_name() -> None:
    floor = two_rooms()
    wider = edit.with_length(floor, [wall_between(floor, (4000, 0), (8000, 0)).id], 6000)
    middle = next(w for w in wider.walls if w.id == wider.openings[0].wall)
    done = edit.without(wider, {middle.id})
    in_order(done)
    assert [r.name for r in done.rooms] == ["Sala"] and not done.openings
    assert len(done.walls) == 4  # the ones it had cut in two are whole again


def test_a_wall_in_two_and_in_one_again() -> None:
    floor = edit.with_walls(Floor(id="f"), [(0, 0), (5000, 0)])
    for at in (1000, 4000):
        floor = edit.with_opening(floor, "w1", "window", at)
    apart = edit.split(floor, "w1", 2500)
    in_order(apart)
    assert sorted(o.at for o in apart.openings) == [400, 900]
    whole = edit.joined(apart, {w.id for w in apart.walls})
    assert len(whole.walls) == 1 and sorted(o.at for o in whole.openings) == [400, 3400]


def test_a_room_is_copied_turned_and_mirrored_with_its_door() -> None:
    floor = edit.with_thing(two_rooms(), "bed", (1500, 1500))
    room = next(r for r in floor.rooms if r.name == "Quarto")
    piece = edit.taken(floor, edit.room_parts(floor, room.id))
    assert (len(piece.walls), len(piece.openings), len(piece.things)) == (4, 1, 1)
    done, names = edit.pasted(floor, piece, 0, 10_000)
    in_order(done)
    assert len(done.walls) == 11 and len(names) == 7
    assert areas(done)["Quarto"] == 14.82
    turned = edit.turned(piece, 90)
    assert turned.things[0].angle == 90
    mirror = edit.mirrored(piece)
    assert mirror.openings[0].other_side != piece.openings[0].other_side
    assert edit.mirrored(mirror) == piece
    again, _ = edit.reworked(floor, edit.room_parts(floor, room.id), edit.mirrored)
    in_order(again)
    assert {n: round(a, 1) for n, a in areas(again).items()} == {"Quarto": 14.8, "Sala": 14.8}


def test_things_in_line_and_spread() -> None:
    floor = Floor(id="f")
    for at in ((100, 0), (900, 50), (3000, 70)):
        floor = edit.with_device(floor, "socket", at)
    ids = {d.id for d in floor.devices}
    assert {d.at[1] for d in edit.aligned(floor, ids, "top").devices} == {0}
    assert [d.at[0] for d in edit.spread(floor, ids, "x").devices] == [100, 1550, 3000]


def test_what_looks_wrong_is_said_and_put_right() -> None:
    floor = edit.with_walls(Floor(id="f"), edit.rectangle((0, 0), (6000, 4000)))
    assert edit.issues(floor) == []
    almost = edit.with_walls(floor, [(3000, 0), (3000, 3850)])
    (gap,) = edit.issues(almost)
    assert gap.kind == "gap" and gap.size == 150
    assert len(shapes.shape(almost).faces) == 1
    closed = edit.fixed(almost, gap)
    assert len(shapes.shape(closed).faces) == 2 and edit.issues(closed) == []
    twice = edit.with_walls(floor, [(1000, 30), (4000, 30)])
    assert {i.kind for i in edit.issues(twice)} >= {"double"}


def test_a_plan_drawn_by_eye_gets_its_real_size() -> None:
    plan = make_plan(edit.with_device(two_rooms(), "router", (1000, 1000)))
    done = edit.scaled(plan, 1.25).floors[0]
    in_order(done)
    assert _box(done) == (0, 0, 10_000, 5000)
    assert done.devices[0].at == (1250, 1250) and done.openings[0].width == 800
    assert {w.thick for w in done.walls} == {150}


# --- whatever is done -----------------------------------------------------------------------------

STEP = st.tuples(
    st.sampled_from(["wall", "room", "move", "loose", "length", "erase", "split", "turn", "door"]),
    st.integers(0, 1_000_000),
)


@given(st.lists(STEP, min_size=1, max_size=14))
@settings(max_examples=120, deadline=None)
def test_whatever_is_done_the_plan_stays_in_order(steps: list[tuple[str, int]]) -> None:
    floor = two_rooms()
    for kind, seed in steps:
        rng = random.Random(seed)  # noqa: S311 - only to vary the steps
        wall = rng.choice(floor.walls) if floor.walls else None

        def anywhere(rng: random.Random = rng) -> Mm:
            return rng.randrange(-3000, 11_000), rng.randrange(-3000, 7000)

        if kind == "wall":
            floor = edit.with_walls(floor, [anywhere(), anywhere(), anywhere()])
        elif kind == "room":
            floor = edit.with_walls(floor, edit.rectangle(anywhere(), anywhere()))
        elif wall is None:
            continue
        elif kind in ("move", "loose"):
            by = rng.randrange(-2500, 2500), rng.randrange(-2500, 2500)
            floor = edit.moved(floor, {wall.id}, *by, loose=kind == "loose")
        elif kind == "length":
            floor = edit.with_length(floor, [wall.id], rng.randrange(200, 9000),
                                     measure=rng.choice(["axis", "inside", "outside"]),
                                     end=rng.choice("ab"), push=rng.random() < 0.5)  # fmt: skip
        elif kind == "erase":
            floor = edit.without(floor, {wall.id})
        elif kind == "split":
            floor = edit.split(floor, wall.id, floor.length(wall) * rng.random())
        elif kind == "turn":
            floor, _ = edit.reworked(floor, {wall.id}, lambda f: edit.turned(f, 90))
        else:
            floor = edit.with_opening(floor, wall.id, "door", rng.randrange(0, 5000))
        in_order(floor)
        for face in shapes.shape(floor).faces:
            assert face.area >= 0


# --- strokes --------------------------------------------------------------------------------------


def stroke(*corners: Mm, wobble: float = 80) -> list[tuple[float, float]]:
    """What a hand does between corners: many points, none of them exactly on the line."""
    points: list[tuple[float, float]] = []
    for a, b in itertools.pairwise(corners):
        for n in range(20):
            t = n / 20
            shake = wobble * math.sin(n * 2.1)
            points.append((a[0] + (b[0] - a[0]) * t + shake, a[1] + (b[1] - a[1]) * t - shake))
    return [*points, corners[-1]]


def test_a_shaky_line_becomes_a_straight_wall() -> None:
    assert edit.straighten(stroke((110, 50), (4110, 310)), 250) == [(0, 0), (4000, 0)]


def test_a_whole_house_in_one_stroke() -> None:
    drawn = stroke((0, 0), (6100, 200), (5900, 4100), (200, 3900), (100, 300))
    corners = edit.straighten(drawn)
    assert corners[0] == corners[-1]  # it closes
    assert len(corners) == 5
    assert all(a[0] == b[0] or a[1] == b[1] for a, b in itertools.pairwise(corners))


@pytest.mark.parametrize("path", [[], [(1000, 1000)], [(1000, 1000), (1005, 1002)]])
def test_a_click_is_not_a_wall(path: list[Mm]) -> None:
    assert edit.straighten(path) == []


def test_what_is_drawn_beside_a_wall_joins_it() -> None:
    floor = edit.with_walls(Floor(id="f"), edit.rectangle((0, 0), (4000, 4000)))
    beside = edit.settle(floor, edit.rectangle((4250, 250), (8000, 4000)))
    assert min(x for x, _ in beside) == 4000 and min(y for _, y in beside) == 0
    assert len(shapes.shape(edit.with_walls(floor, beside)).faces) == 2
    assert edit.settle(floor, [(3000, 250), (3000, 3750)]) == [(3000, 0), (3000, 4000)]
    assert edit.settle(floor, [(2000, 1000), (3000, 2500)]) == [(2000, 1000), (3000, 2500)]


# --- big ones -------------------------------------------------------------------------------------


def test_a_big_plan_changes_while_the_hand_moves() -> None:
    floor = grid_home(12, 11)  # 287 stretches of wall
    assert len(floor.walls) == 287 and len(shapes.shape(floor).faces) == 132
    wall = floor.walls[100]
    start = time.perf_counter()
    for step in range(1, 11):
        shapes.shape(edit.moved(floor, {wall.id}, step * 10, step * 10, weave=False))
    assert (time.perf_counter() - start) / 10 < 0.1
    start = time.perf_counter()
    edit.moved(floor, {wall.id}, 100, 100)
    assert time.perf_counter() - start < 0.5


def test_the_ids_are_never_given_twice() -> None:
    floor = two_rooms()
    floor = replace(floor, rooms=())
    floor = edit.with_room(edit.with_room(floor, (2000, 2000), "A"), (6000, 2000), "B")
    floor = edit.with_room(edit.with_room(floor, (2000, 2000), ""), (2000, 2000), "C")
    assert [r.name for r in floor.rooms] == ["B", "C"] and len({r.id for r in floor.rooms}) == 2
    assert [r.name for r in edit.with_room(floor, (1000, 500), "D").rooms] == ["B", "D"]


def test_only_what_changed_is_drawn_again() -> None:
    """While something is pulled, all the rest stays in a picture: nothing that changed may be
    missing from the list, and what is far away is not to be in it."""
    floor = grid_home(4, 4)
    assert edit.redrawn(floor, floor) == frozenset()
    wall = floor.walls[0]
    after = edit.moved(floor, [wall.id], 200, 0)
    names = edit.redrawn(floor, after)
    before_pieces, after_pieces = shapes.shape(floor).pieces, shapes.shape(after).pieces
    for each in {*before_pieces, *after_pieces}:
        if before_pieces.get(each) != after_pieces.get(each):
            assert each in names, each
    for each in after.openings:
        host = after.wall(each.wall)
        assert host is not None
        if floor.ends(floor.wall(each.wall) or host) != after.ends(host):
            assert each.id in names
    assert len(names & {w.id for w in after.walls}) < len(after.walls) / 2
