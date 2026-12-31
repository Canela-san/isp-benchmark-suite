"""One scenario for the whole home, and the room as a detail of each run."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ispbench.analysis.metrics import run_metrics
from ispbench.cli import app
from ispbench.domain import FloorPlan, Medium, Profile, RunBundle, Scenario
from ispbench.domain.floorplan import Floor, Room
from ispbench.environment import Trait, signal_of
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.services import (
    clean_room,
    known_rooms,
    measured,
    room_as_place,
    room_sides,
    same_room,
    scenes,
    set_room,
)
from ispbench.simnet import SimConfig, SimNetwork
from ispbench.storage import Database
from tests.factories import NOW, make_run, make_scenario
from tests.homes import by_cable, measure_at

SWEEP = PROFILES[Profile.SWEEP].scaled(0.02)


@pytest.fixture
def home() -> Scenario:
    return make_scenario(title="Claro · Casa", medium=Medium.ANY)


def sweep(scenario: Scenario, config: SimConfig | None = None, **where: object) -> RunBundle:
    kit = SimNetwork(config or SimConfig()).toolkit()
    kept: list[RunBundle] = []
    asyncio.run(Runner(kit, SWEEP, scenario, **where).run(kept.append))  # type: ignore[arg-type]
    return kept[0]


def test_a_room_as_it_is_written() -> None:
    assert clean_room("  quarto   da Ana ") == "quarto da Ana"
    assert clean_room(" ") is None and clean_room(None) is None
    assert len(clean_room("a" * 200) or "") == 60


def test_the_last_room_comes_first_and_the_plan_offers_the_others(home: Scenario) -> None:
    with Database.open(":memory:") as db:
        rooms = (Room("r1", "quarto", (1000, 1000)), Room("r2", "Cozinha", (5000, 1000)))
        floors = (Floor(id="f1", rooms=rooms),)
        plan = FloorPlan(id="p", title="Casa", floors=floors, created_at=NOW, updated_at=NOW)
        db.plans.save(plan)
        scenario = replace(home, plan_id="p")
        db.scenarios.add(scenario)
        for hour, room in ((10, "Quarto"), (11, "Sala"), (12, None)):
            db.runs.add(
                RunBundle(
                    run=make_run(scenario.id, room=room, started_at=f"2026-05-01T{hour}:00:00.000Z")
                )
            )
        assert known_rooms(db, scenario) == ["Sala", "Quarto", "Cozinha"]
        assert same_room(db, scenario.id, " SALA ") == "Sala"
        assert same_room(db, scenario.id, "Varanda") == "Varanda"
        assert db.runs.last_room(scenario.id) is None  # the last one did not say


def test_a_sweep_is_short_and_reads_the_signal_all_along(home: Scenario) -> None:
    bundle = sweep(home, room="Quarto")
    run, metrics = bundle.run, run_metrics(bundle)
    assert PROFILES[Profile.SWEEP].planned_s <= 25
    assert run.room == "Quarto" and run.spot is None
    assert metrics.download_mbps and metrics.upload_mbps and metrics.gateway_ms
    assert metrics.loss_pct is None  # a dozen probes do not say how much is lost
    assert not bundle.routes and "around" not in run.context
    signal = run.context["signal"]
    assert signal["min_dbm"] <= signal["median_dbm"] <= signal["max_dbm"]
    assert signal_of(run) == signal["median_dbm"]


def test_the_cable_has_no_signal(home: Scenario) -> None:
    run = sweep(home, SimConfig(medium=Medium.ETHERNET)).run
    assert "signal" not in run.context and signal_of(run) is None


def test_a_spot_only_with_a_plan(home: Scenario) -> None:
    assert sweep(home, spot=(2.0, 3.0)).run.spot is None
    run = sweep(replace(home, plan_id="p"), spot=(2.0, 3.0)).run
    assert (run.spot, run.plan_id) == ((2.0, 3.0), "p")


def test_each_room_with_its_numbers(home: Scenario) -> None:
    with Database.open(":memory:") as db:
        db.scenarios.add(home)
        for room, speed in (("Quarto", 80.0), ("Sala", 300.0), (None, 500.0)):
            config = SimConfig()
            config.download_mbps = speed
            db.runs.add(sweep(home, config, room=room))
        found = room_sides(measured(db, scenario_id=home.id))
        assert [side.room for side in found] == ["Sala", "Quarto", None]
        assert all(side.signal_dbm for side in found)
        runs = db.runs.select()
        where = scenes(db, runs)
        assert {where.of(r, Trait.ROOM) for r in runs} == {
            ("Quarto", "Quarto"), ("Sala", "Sala"), None,
        }  # fmt: skip


def test_the_cable_is_of_no_room(home: Scenario, tmp_path: Path) -> None:
    """The fastest room of a home is not the one where the cable happens to be."""
    from ispbench.reports.html import build

    cable, wifi = measure_at(home, [(None, "Quarto"), (None, "Sala")])
    path = tmp_path / "a.db"
    with Database.open(path) as db:
        db.scenarios.add(home)
        db.runs.add(by_cable(cable))
        assert room_sides(measured(db, scenario_id=home.id)) == []
        assert "Cômodo por cômodo" not in build(db, [home])
    said = CliRunner().invoke(app, ["room", "list", "--db", str(path)])
    assert said.exit_code == 0 and "sem fio" in said.output
    with Database.open(path) as db:
        db.runs.add(wifi)
        assert [s.room for s in room_sides(measured(db, scenario_id=home.id))] == ["Sala"]
        page = build(db, [home])
        assert "<td>Sala</td>" in page and "<td>Quarto</td>" not in page


def test_saying_the_room_afterwards(home: Scenario) -> None:
    with Database.open(":memory:") as db:
        db.scenarios.add(home)
        runs = [make_run(home.id, room="Sala", spot=(1.0, 1.0), plan_id="p") for _ in range(3)]
        for run in runs:
            db.runs.add(RunBundle(run=run))
        assert set_room(db, [r.id for r in runs[:2]], "Cozinha") == 2
        after = [db.runs.get(r.id) for r in runs]
        assert [r.room for r in after if r] == ["Cozinha", "Cozinha", "Sala"]
        assert [r.spot for r in after if r] == [None, None, (1.0, 1.0)]  # another place


def test_the_command_line_knows_the_rooms(tmp_path: Path) -> None:
    db_path = str(tmp_path / "x.db")
    cli = CliRunner()

    def run(*args: str) -> str:
        done = cli.invoke(app, [*args, "--db", db_path])
        assert done.exit_code == 0, done.output
        return done.output

    run("scenario", "add", "Claro · Casa")
    measure = ("run", "--simulate", "--time-scale", "0.01", "--profile", "sweep")
    run(*measure, "--room", "Quarto")
    run(*measure, "--room", "quarto")
    run(*measure)
    rows = json.loads(run("history", "--room", "quarto", "--json"))
    assert len(rows) == 2
    everyone = json.loads(run("history", "--json"))
    alone = next(r["run_id"] for r in everyone if r["run_id"] not in {x["run_id"] for x in rows})
    assert "Sala" in run("room", "set", "Sala", alone)
    listed = json.loads(run("room", "list", "--json"))
    assert {(x["room"], x["runs"]) for x in listed} == {("Quarto", 2), ("Sala", 1)}
    assert "Quarto" in run("room", "list")
    assert "Sala" in run("show", alone)
    assert "Claro · Casa · Quarto" in run("verdict", "--room", "quarto")
    lost = cli.invoke(app, ["verdict", "--room", "Sótão", "--db", db_path])
    assert lost.exit_code != 0


def test_the_report_has_a_line_for_each_room(tmp_path: Path) -> None:
    from ispbench.reports.html import build

    scenario = make_scenario(title="Claro · Casa", medium=Medium.ANY)
    with Database.open(tmp_path / "a.db") as db:
        db.scenarios.add(scenario)
        for bundle in measure_at(scenario, [(None, "Sala"), (None, "Quarto"), (None, None)]):
            db.runs.add(bundle)
        page = build(db, [scenario])
        assert page.index("Cômodo por cômodo") < page.index("<td>Sala</td>")
        assert "<td>Quarto</td>" in page and "<td>Sem cômodo</td>" in page
        db.runs.set_room([r.id for r in db.runs.select()], None)
        assert "Cômodo por cômodo" not in build(db, [scenario])


@pytest.mark.parametrize(
    ("place", "room"),
    [
        ("Quarto", "Quarto"),
        ("escritório, mesa", "escritório"),
        ("Quarto da Ana", "Quarto da Ana"),
        ("Casa", None),
        ("Casa do João", None),
        (None, None),
    ],
)
def test_the_room_written_as_the_place_before(
    tmp_path: Path, place: str | None, room: str | None
) -> None:
    scenario = make_scenario(location_label=place)
    with Database.open(tmp_path / "a.db") as db:
        db.scenarios.add(scenario)
        assert room_as_place(scenario) == room
        assert known_rooms(db, scenario) == ([room] if room else [])
        run = make_run(scenario.id, room="Quarto")
        db.runs.add(RunBundle(run=run))
        assert known_rooms(db, scenario).count("Quarto") == 1
