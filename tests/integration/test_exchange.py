"""``.ispbench``, CSV and JSON: what goes out, comes back the same; what is tampered with, is
refused before it touches the user's data."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest

from ispbench import events
from ispbench.domain import (
    Campaign,
    Computer,
    Outage,
    Place,
    PortDrop,
    Profile,
    RunBundle,
    RunPrivate,
    Scenario,
    WatchSpan,
    new_id,
)
from ispbench.domain import plan_edit as edit
from ispbench.domain.backdrop import Backdrop, Placing
from ispbench.domain.floorplan import Floor
from ispbench.exchange.ispbench_file import (
    ExportOptions,
    InvalidExportError,
    export_file,
    import_file,
    read_file,
)
from ispbench.exchange.tables import CsvStyle, iter_json_lines, schema_path, write_csv
from ispbench.legacy import import_files
from ispbench.reports.html import build
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.services import move_runs
from ispbench.simnet import SimNetwork
from ispbench.storage import Database, migrations
from ispbench.storage.database import connect
from tests.conftest import LEGACY
from tests.factories import NOW, add_old_run, add_old_scenario, make_run, make_scenario
from tests.homes import draw_home
from tests.plans import make_plan

EXACT = ExportOptions(trim_route_hops=0)


async def _two_runs(scenario: Scenario) -> list[RunBundle]:
    spec = PROFILES[Profile.STANDARD].scaled(0.006)
    runners = [
        Runner(SimNetwork().toolkit(), spec, scenario, local_tz="America/Sao_Paulo")
        for _ in range(2)
    ]
    return await asyncio.gather(*(runner.run() for runner in runners))


@pytest.fixture(scope="module")
def source_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Old-tool runs and two simulated runs, built once for the whole module."""
    path = tmp_path_factory.mktemp("exchange") / "source.db"
    with Database.open(path) as db:
        import_files(sorted(LEGACY.glob("Dataset_*.jsonl")), db)
        scenario = make_scenario(title="Simulado · Wi-Fi 6E")
        db.scenarios.add(scenario)
        for bundle in asyncio.run(_two_runs(scenario)):
            db.runs.add(bundle)
    return path


@pytest.fixture
def filled(source_db: Path, tmp_path: Path) -> Iterator[Database]:
    copy = tmp_path / "source.db"
    shutil.copyfile(source_db, copy)
    with Database.open(copy) as db:
        yield db


def _everything(db: Database) -> list[RunBundle]:
    ids = [r.id for r in db.runs.select(newest_first=False)]
    return sorted(db.runs.bundles(ids, samples=True), key=lambda b: b.run.id)


def test_export_then_import_is_exact(filled: Database, tmp_path: Path) -> None:
    target = tmp_path / "dados.ispbench"
    report = export_file(filled, target, EXACT)
    assert report.runs == filled.runs.count()
    with Database.open(tmp_path / "other.db") as other:
        result = import_file(other, target)
        assert result.runs_added == report.runs
        assert sorted(s.id for s in other.scenarios.list(include_archived=True)) == sorted(
            s.id for s in filled.scenarios.list(include_archived=True)
        )
        assert other.scenarios.list(include_archived=True) == filled.scenarios.list(
            include_archived=True
        )
        expected = [_without_private(b) for b in _everything(filled)]
        assert _everything(other) == expected
        again = import_file(other, target)
        assert again.runs_added == 0
        assert again.runs_existing == report.runs


def _without_private(bundle: RunBundle) -> RunBundle:
    from dataclasses import replace

    return replace(bundle, private=None)


def test_export_leaves_out_private_data(filled: Database, tmp_path: Path) -> None:
    target = tmp_path / "dados.ispbench"
    export_file(filled, target)
    with closing(sqlite3.connect(target)) as conn:
        assert conn.execute("SELECT count(*) FROM run_private").fetchone()[0] == 0
    raw = target.read_bytes()
    assert b"Rede simulada" not in raw
    assert b"02:00:00:00:00:01" not in raw
    # By default the first public hops of the routes lose their address.
    bundles = read_file(target).bundles
    edge_hidden = [
        hop
        for bundle in bundles
        for trace in bundle.routes
        for hop in trace.hops
        if hop.address == "200.200.0.1"
    ]
    assert not edge_hidden


def test_dry_run_changes_nothing(filled: Database, tmp_path: Path) -> None:
    target = tmp_path / "dados.ispbench"
    export_file(filled, target, EXACT)
    with Database.open(tmp_path / "other.db") as other:
        report = import_file(other, target, dry_run=True)
        assert report.runs_added == filled.runs.count()
        assert other.runs.count() == 0


# --- tampered files ----------------------------------------------------------------------------


def _tampered(filled: Database, tmp_path: Path, *statements: str) -> Path:
    original = tmp_path / "original.ispbench"
    export_file(filled, original, EXACT)
    changed = tmp_path / "changed.ispbench"
    shutil.copyfile(original, changed)
    conn = sqlite3.connect(changed)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("PRAGMA foreign_keys = OFF")
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()
    return changed


@pytest.mark.parametrize(
    "statements",
    [
        ("CREATE TABLE extra (x INTEGER)",),
        ("CREATE VIEW sneaky AS SELECT 1",),
        ("CREATE TRIGGER t AFTER INSERT ON scenario BEGIN SELECT 1; END",),
        ("PRAGMA user_version = 999",),
        ("UPDATE export_meta SET value = '99' WHERE key = 'format_version'",),
        ("DELETE FROM scenario",),
        ("UPDATE latency_series SET loss_pct = 250",),
        ("UPDATE run SET status = 'bogus'",),
        ("CREATE INDEX unknown_index ON run(notes)",),
    ],
    ids=[
        "extra_table",
        "view",
        "trigger",
        "user_version",
        "format_version",
        "orphan_runs",
        "invalid_value",
        "invalid_enum",
        "unknown_index",
    ],
)
def test_tampered_files_are_refused(
    filled: Database, tmp_path: Path, statements: tuple[str, ...]
) -> None:
    changed = _tampered(filled, tmp_path, *statements)
    with Database.open(tmp_path / "other.db") as other:
        with pytest.raises(InvalidExportError):
            import_file(other, changed)
        assert other.runs.count() == 0
        assert other.scenarios.list(include_archived=True) == []


def test_not_an_export_is_refused(tmp_path: Path) -> None:
    fake = tmp_path / "fake.ispbench"
    fake.write_text("isto não é um banco", encoding="utf-8")
    with Database.open(tmp_path / "other.db") as other, pytest.raises(InvalidExportError):
        import_file(other, fake)


# --- CSV and JSON ------------------------------------------------------------------------------


def _rows(db: Database) -> list[tuple[RunBundle, object]]:
    scenarios = {s.id: s for s in db.scenarios.list(include_archived=True)}
    return [(b, scenarios[b.run.scenario_id]) for b in _everything(db)]


def test_json_lines_follow_the_schema(filled: Database) -> None:
    schema = json.loads(schema_path().read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    lines = list(iter_json_lines(_rows(filled), samples=True))  # type: ignore[arg-type]
    assert len(lines) == filled.runs.count()
    for line in lines:
        document = json.loads(line)
        errors = sorted(validator.iter_errors(document), key=lambda e: list(e.path))
        assert not errors, errors[0].message
        assert "ssid" not in line


def test_csv_in_both_styles(filled: Database) -> None:
    brazilian = io.StringIO()
    count = write_csv(brazilian, _rows(filled), style=CsvStyle.EXCEL_BR)  # type: ignore[arg-type]
    assert count == filled.runs.count()
    rows = list(csv.reader(io.StringIO(brazilian.getvalue()), delimiter=";"))
    assert rows[0][0] != "run_id"  # Portuguese header
    assert any("," in cell for cell in rows[1])  # decimal comma
    international = io.StringIO()
    write_csv(international, _rows(filled), style=CsvStyle.INTERNATIONAL)  # type: ignore[arg-type]
    header = next(csv.reader(io.StringIO(international.getvalue())))
    assert "download_mbps" in header


# --- campaigns and older files -----------------------------------------------------------------


def _with_campaign(db: Database) -> Campaign:
    scenario = db.scenarios.list()[-1]
    campaign = Campaign(
        id=new_id(),
        scenario_id=scenario.id,
        title="Semana",
        times=("08:00", "21:00"),
        speed_tests_per_day=1,
        starts_on="2026-12-01",
        days=7,
        created_at=scenario.created_at,
        updated_at=scenario.created_at,
    )
    db.campaigns.add(campaign)
    db.conn.execute(
        "UPDATE run SET campaign_id = ? WHERE scenario_id = ?", (campaign.id, scenario.id)
    )
    return campaign


def test_campaigns_travel_but_do_not_start_elsewhere(filled: Database, tmp_path: Path) -> None:
    campaign = _with_campaign(filled)
    target = tmp_path / "dados.ispbench"
    export_file(filled, target)
    with Database.open(tmp_path / "other.db") as other:
        report = import_file(other, target)
        assert report.runs_added == filled.runs.count()
        found = other.campaigns.get(campaign.id)
        assert found is not None and not found.active
        assert len(other.campaigns.runs(campaign.id)) == len(filled.campaigns.runs(campaign.id)) > 0
        assert import_file(other, target).runs_added == 0


def test_outages_and_events_travel(filled: Database, tmp_path: Path) -> None:
    scenario = filled.scenarios.list()[0]
    at = "2026-12-20T10:00:00.000Z"
    later = "2026-12-20T10:05:00.000Z"
    filled.outages.save_span(
        WatchSpan(id=new_id(), scenario_id=scenario.id, started_at=at, ended_at=later)
    )
    ended = Outage(
        id=new_id(), scenario_id=scenario.id, started_at=at, ended_at=later, place=Place.ISP
    )
    filled.outages.save(ended)
    filled.outages.save(replace(ended, id=new_id(), started_at=later, ended_at=None))
    slow = PortDrop(id=new_id(), scenario_id=scenario.id, started_at=at, ended_at=later,
                    before_mbps=1000.0, after_mbps=100.0)  # fmt: skip
    filled.ports.save(slow)
    filled.ports.save(replace(slow, id=new_id(), started_at=later, ended_at=None))
    everywhere = events.write(filled, "Mudei de plano", datetime(2026, 12, 20, tzinfo=UTC))
    here = events.write(
        filled, "O técnico veio", datetime(2026, 12, 21, tzinfo=UTC), scenario_id=scenario.id
    )
    target = tmp_path / "dados.ispbench"
    export_file(filled, target)
    with Database.open(tmp_path / "other.db") as other:
        import_file(other, target)
        # The one going on would look like an outage of the other computer, now.
        assert other.outages.list(scenario.id) == [ended]
        assert other.ports.list(scenario.id) == [slow]
        assert len(other.outages.spans(scenario.id)) == 1
        assert other.milestones.list() == [here, everywhere]
        mine = events.write(other, "Do meu jeito", datetime(2026, 12, 20, tzinfo=UTC), old=here)
        import_file(other, target)
        assert mine in other.milestones.list() and len(other.milestones.list()) == 2
    bare = tmp_path / "sem-notas.ispbench"
    export_file(filled, bare, ExportOptions(include_notes=False))
    with Database.open(tmp_path / "third.db") as third:
        import_file(third, bare)
        assert third.milestones.list() == [] and third.outages.list(scenario.id) == [ended]


def test_the_report_tells_the_outages_and_the_events(filled: Database) -> None:
    scenario = filled.scenarios.list()[0]
    at, until = "2026-12-20T10:00:00.000Z", "2026-12-21T10:00:00.000Z"
    fell = Outage(
        id=new_id(), scenario_id=scenario.id, started_at=at,
        ended_at="2026-12-20T10:14:24.000Z", place=Place.ISP,
    )  # fmt: skip
    before = build(filled, [scenario])
    assert "Vigia de quedas" not in before and "<h3>Eventos</h3>" not in before
    filled.outages.save_span(
        WatchSpan(id=new_id(), scenario_id=scenario.id, started_at=at, ended_at=until)
    )
    filled.outages.save(fell)
    events.write(filled, "Troquei o <roteador>", datetime(2026, 12, 20, tzinfo=UTC), notes="AX55")
    text = build(filled, [scenario])
    assert "99,0" in text and "Vigia de quedas" in text and "14 min" in text
    assert "Troquei o &lt;roteador&gt;" in text and "<roteador>" not in text and "AX55" in text


def test_a_run_whose_campaign_did_not_come_is_kept(filled: Database, tmp_path: Path) -> None:
    _with_campaign(filled)
    changed = _tampered(filled, tmp_path, "DELETE FROM campaign")
    with Database.open(tmp_path / "other.db") as other:
        assert import_file(other, changed).runs_added == filled.runs.count()
        assert all(r.campaign_id is None for r in other.runs.select())


@pytest.mark.parametrize("version", range(1, 7), ids=[f"0.{n}" for n in range(2, 8)])
def test_backups_of_older_versions_are_still_read(tmp_path: Path, version: int) -> None:
    """A .ispbench made before campaigns (0.2) or before the computers were known (0.3)."""
    old = tmp_path / "antigo.ispbench"
    scenario = make_scenario(title="De antes")
    run = make_run(scenario.id)
    conn = connect(old)
    try:
        migrations.migrate(conn, backup_dir=None, up_to=version)
        conn.execute("PRAGMA journal_mode = DELETE")
        add_old_scenario(conn, scenario)
        add_old_run(conn, run)
        conn.execute(
            "CREATE TABLE export_meta (key TEXT NOT NULL PRIMARY KEY, value TEXT NOT NULL) STRICT"
        )
        meta = {"format_version": "1", "schema_version": str(version), "app_version": "0.2.1"}
        conn.executemany("INSERT INTO export_meta VALUES (?, ?)", meta.items())
    finally:
        conn.close()
    before = old.read_bytes()
    with Database.open(tmp_path / "new.db") as db:
        assert import_file(db, old).runs_added == 1
        assert db.scenarios.get(scenario.id) == scenario
        assert db.runs.get(run.id) == run
    assert old.read_bytes() == before  # the person's file is never touched


def _with_computer(name: str | None = None) -> Computer:
    return Computer(id="a" * 32, name=name, maker="Exemplo", model="X1", created_at=NOW,
                    updated_at=NOW)  # fmt: skip


def test_the_computer_goes_along_and_the_private_part_does_not(tmp_path: Path) -> None:
    scenario = make_scenario(price_month=123.45, contract_months=12, needs=(("video_4k", 2),))
    run = make_run(scenario.id, computer_id="a" * 32, adapter_name="Placa", router_name="Roteador")
    thrown = make_run(scenario.id)
    private = RunPrivate(run_id=run.id, ssid="Rede da casa", gateway_mac="02:00:00:00:00:77")
    with Database.open(tmp_path / "a.db") as db:
        db.scenarios.add(scenario)
        db.runs.add(RunBundle(run=run, computer=_with_computer("PC da Ana"), private=private))
        db.runs.add(RunBundle(run=thrown))
        db.runs.discard([thrown.id])
        whole = export_file(db, tmp_path / "whole.ispbench")
        export_file(db, tmp_path / "bare.ispbench", ExportOptions(include_notes=False))
        lines = list(iter_json_lines([(db.runs.bundles([run.id])[0], scenario)]))
    assert whole.runs == 1  # what is in the trash stays home
    for name in ("whole", "bare"):
        raw = (tmp_path / f"{name}.ispbench").read_bytes()
        assert b"Rede da casa" not in raw and b"02:00:00:00:00:77" not in raw
    assert "Rede da casa" not in lines[0] and "00:77" not in lines[0] and "123.45" not in lines[0]
    jsonschema.validate(json.loads(lines[0]), json.loads(schema_path().read_text("utf-8")))
    with Database.open(tmp_path / "b.db") as db:
        import_file(db, tmp_path / "bare.ispbench")
        bundle = db.runs.bundle(run.id)
        assert bundle is not None and bundle.computer is not None
        assert bundle.computer.name is None and bundle.computer.model == "X1"
        assert (bundle.run.adapter_name, bundle.run.router_name) == ("Placa", "Roteador")
        (shared,) = db.scenarios.list()
        assert shared == scenario.to_share() and shared.price_month is None and not shared.needs


def test_a_run_moved_out_of_its_campaign_can_be_exported(tmp_path: Path) -> None:
    """Its campaign belongs to a scenario that is not going along."""
    first, second = make_scenario(title="Antes"), make_scenario(title="Depois")
    campaign = Campaign(id=new_id(), scenario_id=first.id, title="Semana", times=("08:00",),
                        speed_tests_per_day=1, starts_on="2026-12-01", days=7, created_at=NOW,
                        updated_at=NOW)  # fmt: skip
    run = make_run(first.id, campaign_id=campaign.id)
    with Database.open(tmp_path / "a.db") as db:
        db.scenarios.add(first)
        db.scenarios.add(second)
        db.campaigns.add(campaign)
        db.runs.add(RunBundle(run=run))
        assert move_runs(db, [run.id], second) == 1
        only = ExportOptions(scenario_ids=(second.id,))
        assert export_file(db, tmp_path / "x.ispbench", only).runs == 1
        assert db.campaigns.runs(campaign.id)  # the campaign still knows that hour was measured


def test_the_home_goes_along_only_with_the_notes(tmp_path: Path) -> None:
    scenario = make_scenario(plan_id="casa")
    run = make_run(scenario.id, room="Quarto", spot=(6.0, 1.5), plan_id="casa")
    with Database.open(tmp_path / "a.db") as db:
        db.plans.save(draw_home())
        db.scenarios.add(scenario)
        db.runs.add(RunBundle(run=run))
        export_file(db, tmp_path / "whole.ispbench")
        export_file(db, tmp_path / "bare.ispbench", ExportOptions(include_notes=False))
    raw = (tmp_path / "bare.ispbench").read_bytes()
    assert b"Banheiro" not in raw and b"Quarto" not in raw
    with Database.open(tmp_path / "b.db") as db:
        import_file(db, tmp_path / "bare.ispbench")
        kept = db.runs.get(run.id)
        assert kept is not None and (kept.room, kept.spot, kept.plan_id) == (None, None, None)
        assert not db.plans.list()
    with Database.open(tmp_path / "c.db") as db:
        import_file(db, tmp_path / "whole.ispbench")
        assert db.runs.get(run.id) == run
        assert db.scenarios.get(scenario.id) == scenario
        assert [p.drawing() for p in db.plans.list()] == [draw_home().drawing()]


def test_two_floors_to_the_millimeter_and_no_picture_of_the_building(tmp_path: Path) -> None:
    ground = edit.with_walls(Floor(id="f1"), edit.rectangle((0, 0), (3543, 2871)))
    above = edit.with_walls(Floor(id="f2", name="Em cima"), edit.rectangle((0, 0), (3543, 1999)))
    plan = make_plan(ground, floors=(ground, above), material="brick", thick=140)
    scenario = make_scenario(plan_id=plan.id)
    run = make_run(scenario.id, room="Quarto", spot=(3.417, 1.003), plan_id=plan.id, floor="f2")
    with Database.open(tmp_path / "a.db") as db:
        db.plans.save(plan)
        db.plans.set_backdrop(Backdrop(plan.id, "f1", b"Rua das Flores, 12", Placing()))
        db.scenarios.add(scenario)
        db.runs.add(RunBundle(run=run))
        export_file(db, tmp_path / "home.ispbench")
    assert b"Rua das Flores" not in (tmp_path / "home.ispbench").read_bytes()
    with Database.open(tmp_path / "b.db") as db:
        import_file(db, tmp_path / "home.ispbench")
        assert db.plans.get(plan.id) == plan
        assert db.runs.get(run.id) == run
        assert not db.plans.backdrops(plan.id)
