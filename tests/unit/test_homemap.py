"""What the map shows at each place, before any drawing."""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from ispbench import homemap
from ispbench.analysis.heatmap import heat
from ispbench.analysis.metrics import RunMetrics
from ispbench.domain import (
    FloorPlan,
    Medium,
    Profile,
    Run,
    RunBundle,
    RunStatus,
    Scenario,
    Trigger,
)  # fmt: skip
from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import Point
from ispbench.homemap import METRICS, Grounds, Place
from ispbench.measured import Measured, Seen
from tests.factories import NOW, make_scenario
from tests.homes import ROOMS, by_cable, draw_home, measure_at

SIGNAL, DOWNLOAD, _, PING = METRICS[:4]


@pytest.fixture(scope="module")
def scenario() -> Scenario:
    return make_scenario(title="Claro · Casa", medium=Medium.ANY, plan_id="casa")


@pytest.fixture(scope="module")
def swept(scenario: Scenario) -> list[RunBundle]:
    spots = [((1.0, 2.0), "Sala"), ((1.2, 2.1), "Sala"), ((8.6, 5.0), "Escritório")]
    return measure_at(scenario, spots)  # type: ignore[arg-type]


def newest_first(bundles: list[RunBundle]) -> list[Measured]:
    return [Measured.of(b) for b in reversed(bundles)]


def test_two_runs_at_the_same_spot_are_one_place(swept: list[RunBundle]) -> None:
    found, missing = homemap.places(draw_home(), newest_first(swept))
    assert not missing
    assert sorted(len(p.items) for p in found) == [1, 2]
    assert all(p.exact for p in found)


def test_a_failed_run_and_another_plan_are_not_on_it(swept: list[RunBundle]) -> None:
    failed = replace(swept[0], run=replace(swept[0].run, status=RunStatus.FAILED))
    elsewhere = replace(swept[2], run=replace(swept[2].run, plan_id="outra"))
    found, _ = homemap.places(draw_home(), newest_first([failed, elsewhere]))
    # A spot of another drawing means nothing here, but the room still does.
    assert [(p.room, p.exact) for p in found] == [("Escritório", False)]


def test_the_cable_is_nowhere_on_the_map(swept: list[RunBundle]) -> None:
    """The wall it is plugged in says nothing of the Wi-Fi there, with a spot or only a room."""
    room = by_cable(replace(swept[2], run=replace(swept[2].run, spot=None, plan_id=None)))
    outside = replace(room, run=replace(room.run, room="Garagem"))
    runs = newest_first([by_cable(swept[0]), room, outside])
    assert homemap.places(draw_home(), runs) == ([], {})
    found, _ = homemap.places(draw_home(), newest_first([swept[0], by_cable(swept[1])]))
    assert [len(p.items) for p in found] == [1]  # nor in the middle of a spot of the Wi-Fi


def test_near_the_router_is_better_in_every_number(swept: list[RunBundle]) -> None:
    found, _ = homemap.places(draw_home(), newest_first(swept))
    near, far = sorted(found, key=lambda p: p.at)
    for metric in METRICS[:4]:
        values = [v for p in (near, far) if (v := p.value(metric)) is not None]
        assert len(values) == 2, metric.id
        scale = metric.scale(values)
        assert metric.share(values[0], scale) > metric.share(values[1], scale), metric.id


def test_the_ends_of_the_scale() -> None:
    assert SIGNAL.scale([-60.0]) == (-85.0, -45.0)  # the same colors on every map
    assert SIGNAL.share(-30.0, (-85.0, -45.0)) == 1.0
    assert DOWNLOAD.scale([300.0, 100.0]) == (0.0, 300.0)
    assert PING.scale([40.0, 5.0]) == (40.0, 0.0)
    assert DOWNLOAD.end(0.0) == "0 Mbps"


def test_a_place_without_the_number_has_no_color(swept: list[RunBundle]) -> None:
    grounds = grounds_of(draw_home())
    bare = [replace(b, run=replace(b.run, wifi_rssi_dbm=None, context={})) for b in swept]
    found, _ = homemap.places(draw_home(), newest_first(bare))
    assert homemap.color(grounds, found, SIGNAL) is None
    assert homemap.color(grounds, found, DOWNLOAD) is not None


def test_the_example_is_a_whole_map() -> None:
    plan, known = homemap.example()
    (floor,) = plan.floors
    grounds = grounds_of(plan)
    assert grounds.plain.inside is not None and len(floor.openings) == 2
    assert {homemap.room_at(floor, s.at) for s in known} == {r.name for r in floor.rooms}
    assert homemap.covered(grounds, heat(grounds.plain, known)) > 95


# --- what comes out of it -------------------------------------------------------------------------


def grounds_of(plan: FloorPlan, floor: str = "f1") -> Grounds:
    found = Grounds.of(plan, floor)
    assert found is not None
    return found


def at_places(values: dict[Point, dict[str, float | None]]) -> list[Place]:
    """Places with these numbers, without a whole run behind each one."""
    base = RunMetrics("r", "s", NOW, datetime(2026, 12, 1, tzinfo=UTC), 1)
    run = Run(id="r", scenario_id="s", profile=Profile.SWEEP, trigger=Trigger.MANUAL,
              status=RunStatus.OK, started_at=NOW, local_tz="UTC", app_version="0",
              method_version=1, iface_kind=Medium.WIFI)  # fmt: skip
    floor = draw_home().floors[0]
    return [
        Place(at, homemap.room_at(floor, at), True,
              (Measured(run, replace(base, **numbers), Seen(signal_dbm=-50.0)),))
        for at, numbers in values.items()
    ]  # type: ignore[arg-type]  # fmt: skip


GOOD = {"download_mbps": 300.0, "upload_mbps": 100.0, "latency_ms": 12.0, "latency_p95_ms": 15.0,
        "jitter_ms": 1.0, "loss_pct": 0.0, "bufferbloat_ms": 5.0}  # fmt: skip
BAD = {**GOOD, "download_mbps": 1.0, "upload_mbps": 0.2, "latency_p95_ms": 400.0, "jitter_ms": 90.0}


def test_where_there_is_enough_for_a_call() -> None:
    found = at_places({(1.5, 2.0): GOOD, (4.0, 3.0): GOOD, (8.5, 6.5): BAD})
    calls = homemap.use_of("calls")
    assert [homemap.use_level(p, calls) for p in found] == [3, 3, 0]
    assert "upload" in homemap.use_reason(found[2], calls)
    grounds = grounds_of(draw_home())
    painted = homemap.paint_use(grounds, found, calls)
    assert painted is not None
    said = homemap.read(grounds, found, painted, lambda p: homemap.use_level(p, calls), zones=True)
    assert said.shares is not None and sum(said.shares) == pytest.approx(100)
    assert said.shares[2] > 30 and said.shares[0] > 10
    assert said.worst is found[2] and said.walls == 1  # from the living room to the office
    assert 50 < said.covered_pct <= 100


def test_there_is_no_worst_place_when_they_are_alike() -> None:
    found = at_places({(1.5, 2.0): {"download_mbps": 634.0}, (8.5, 6.5): {"download_mbps": 616.0}})
    speed = homemap.metric_of("download")
    values = [634.0, 616.0]
    said = homemap.read(grounds_of(draw_home()), found, None, lambda p: p.value(speed),
                        apart=speed.matters(values))  # fmt: skip
    assert said.worst is None and said.alike and said.walls is None
    said = homemap.read(grounds_of(draw_home()), found, None, lambda p: p.value(speed), apart=10)
    assert said.worst is found[1] and not said.alike


def test_the_walls_in_the_way_without_the_open_doors() -> None:
    floor = draw_home().floors[0]
    assert homemap.walls_between(floor, (1.0, 0.7), (3.0, 3.0)) == 0
    assert homemap.walls_between(floor, (3.0, 1.0), (8.0, 1.0)) == 1
    assert homemap.walls_between(floor, (3.0, 3.2), (8.0, 3.2)) == 0  # through the door


def test_where_to_measure_next() -> None:
    grounds = grounds_of(draw_home())
    download = homemap.metric_of("download")
    first = homemap.suggestions(grounds, [], download)
    assert len(first) == 3 and {s.why for s in first} == {"room"}
    assert first[0].room == "Sala"  # the biggest one
    every = at_places({(2.5, 2.0): GOOD, (1.7, 6.2): GOOD, (4.5, 6.2): GOOD, (7.5, 2.0): GOOD,
                       (7.5, 6.0): GOOD})  # fmt: skip
    assert homemap.suggestions(grounds, every, download) == []  # nothing left to find out
    split = [*every, *at_places({(4.9, 3.9): BAD})]
    (between,) = homemap.suggestions(grounds, split, download, most=1)
    assert between.why == "apart"


def test_the_walk_goes_through_every_room_once() -> None:
    plan = draw_home()
    stops = homemap.tour(plan, "f1")
    assert {s.room for s in stops} == set(ROOMS)
    assert [s.room for s in stops].count("Sala") == 2  # the long one has two
    assert stops[0].room == "Sala"  # beside the router
    rooms = [s.room for s in stops]
    assert len(list(itertools.groupby(rooms))) == len(ROOMS)  # never back to a room left behind


def test_the_difference_between_two_maps() -> None:
    grounds = grounds_of(draw_home())
    before = homemap.color(grounds, at_places({(2.5, 2.0): {"download_mbps": 100.0}}), DOWNLOAD)
    after = homemap.color(grounds, at_places({(2.5, 2.0): {"download_mbps": 180.0}}), DOWNLOAD)
    assert before is not None and after is not None
    change = homemap.difference(before, after)
    cell = grounds.plain.cell((2.5, 2.0))
    assert change.values[cell] == pytest.approx(80.0)
    assert DOWNLOAD.change(80.0) == "+80,0 Mbps" and SIGNAL.change(-12.0) == "\N{MINUS SIGN}12 dB"


def test_the_floor_above_is_another_map() -> None:
    ground = draw_home().floors[0]
    above = replace(ground, id="f2", name="Em cima")
    plan = replace(draw_home(), floors=(ground, above))
    spot = at_places({(2.5, 2.0): GOOD})
    assert homemap.samples(plan, "f1", spot, lambda _: 1.0)[0].away == 0
    assert homemap.samples(plan, "f2", spot, lambda _: 1.0) == []  # a slab of concrete
    wood = replace(plan, floors=(ground, replace(above, slab="wood")))
    (heard,) = homemap.samples(wood, "f2", spot, lambda _: 1.0)
    assert 3 < heard.away < 5
    lost = replace(spot[0].items[0].run, spot=(1.0, 1.0), plan_id="casa", floor="f9", room="Sala")
    found, _ = homemap.places(plan, [replace(spot[0].items[0], run=lost)])
    assert [(p.room, p.exact) for p in found] == [("Sala", False)]  # of a floor that is gone


def test_what_was_measured_goes_along_with_the_walls() -> None:
    plan = draw_home()
    floor = plan.floors[0]
    top = next(w for w in floor.walls if {*floor.ends(w)} == {(0, 0), (5500, 0)})
    wider = plan.with_floor(edit.with_length(floor, [top.id], 6500))
    spots: dict[str, tuple[str | None, Point]] = {
        "a": (None, (7.5, 2.0)), "b": ("f1", (0.0, 2.0)), "c": ("f7", (7.5, 2.0)),
    }  # fmt: skip
    moved = homemap.carried(plan, wider, spots)
    assert moved["a"] == (None, (8.5, 2.0))  # the bedroom went one meter to the right
    assert moved["c"] == spots["c"]
    assert homemap.carried(plan, plan, spots) is spots
