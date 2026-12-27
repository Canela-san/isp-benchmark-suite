"""What the map shows at each place, before any drawing."""

from __future__ import annotations

from dataclasses import replace

import pytest

from ispbench import homemap
from ispbench.analysis.heatmap import Ground
from ispbench.analysis.metrics import run_metrics
from ispbench.domain import Medium, RunBundle, RunStatus, Scenario
from ispbench.homemap import METRICS
from ispbench.services import Measured
from tests.factories import make_scenario
from tests.homes import draw_home, measure_at

SIGNAL, DOWNLOAD, _, PING = METRICS


@pytest.fixture(scope="module")
def scenario() -> Scenario:
    return make_scenario(title="Claro · Casa", medium=Medium.ANY, plan_id="casa")


@pytest.fixture(scope="module")
def swept(scenario: Scenario) -> list[RunBundle]:
    spots = [((1.0, 2.0), "Sala"), ((1.2, 2.1), "Sala"), ((8.6, 5.0), "Escritório")]
    return measure_at(scenario, spots)  # type: ignore[arg-type]


def newest_first(bundles: list[RunBundle]) -> list[Measured]:
    return [Measured(b.run, run_metrics(b), b) for b in reversed(bundles)]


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


def test_near_the_router_is_better_in_every_number(swept: list[RunBundle]) -> None:
    found, _ = homemap.places(draw_home(), newest_first(swept))
    near, far = sorted(found, key=lambda p: p.at)
    for metric in METRICS:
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
    ground = Ground.of(draw_home())
    assert ground is not None
    bare = [replace(b, run=replace(b.run, wifi_rssi_dbm=None, context={})) for b in swept]
    found, _ = homemap.places(draw_home(), newest_first(bare))
    assert homemap.color(ground, found, SIGNAL) is None
    assert homemap.color(ground, found, DOWNLOAD) is not None


def test_the_example_is_a_whole_map() -> None:
    plan, samples = homemap.example()
    ground = Ground.of(plan)
    assert ground is not None and ground.inside is not None and len(plan.doors) == 2
    assert {homemap.room_at(ground, s.at) for s in samples} == {r.name for r in plan.rooms}
