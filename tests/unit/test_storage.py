from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from ispbench.analysis.metrics import run_metrics
from ispbench.domain import (
    Direction,
    LatencySeries,
    Phase,
    ProbeKind,
    ResultStatus,
    RouteHop,
    RouteTrace,
    RunBundle,
    RunPrivate,
    ThroughputKind,
    ThroughputTest,
)
from ispbench.domain.backdrop import Backdrop, Placing
from ispbench.measured import measured, tidy
from ispbench.storage import Database, SchemaTooNewError, connect
from ispbench.storage import migrations as migrations_module
from ispbench.storage.migrations import Migration
from tests.factories import add_old_run, add_old_scenario, make_run, make_scenario
from tests.homes import draw_home


def _tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall()
    return {r[0] for r in rows}


def test_new_database_has_the_whole_schema(db: Database) -> None:
    assert db.schema_version == migrations_module.latest_version() == 8
    assert {
        "scenario", "campaign", "campaign_skip", "run", "run_private", "target", "latency_series",
        "latency_sample", "throughput_test", "throughput_sample", "route_trace", "route_hop",
        "run_event", "computer", "run_summary", "watch_span", "outage", "milestone",
        "board", "saved_filter", "floor_plan", "floor_plan_image",
    } <= _tables(db.conn)  # fmt: skip
    assert db.migration.from_version == 0
    assert db.migration.backup is None


def test_connection_settings(tmp_path: Path) -> None:
    conn = connect(tmp_path / "x.db")
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    finally:
        conn.close()


def test_strict_tables_refuse_wrong_types(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute(
            "UPDATE scenario SET plan_down_mbps = 'quinhentos' WHERE id = ?", (scenario.id,)
        )


def test_reopening_does_not_migrate_again(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    Database.open(path).close()
    with Database.open(path) as again:
        assert not again.migration.migrated
        assert again.migration.backup is None


def test_existing_database_is_backed_up_before_migrating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "x.db"
    with Database.open(path) as first:
        first.scenarios.add(make_scenario(title="Antes da migração"))

    shipped = migrations_module.available()
    extra = Migration(len(shipped) + 1, "add_note", "ALTER TABLE scenario ADD COLUMN note TEXT;")
    monkeypatch.setattr(migrations_module, "available", lambda: [*shipped, extra])

    with Database.open(path) as migrated:
        assert migrated.schema_version == extra.version
        backup = migrated.migration.backup
        assert backup is not None
        assert backup.parent == tmp_path / "backups"
    copy = sqlite3.connect(backup)
    try:
        assert copy.execute("PRAGMA user_version").fetchone()[0] == len(shipped)
        assert copy.execute("SELECT title FROM scenario").fetchone()[0] == "Antes da migração"
    finally:
        copy.close()


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5], ids=["0.2", "0.3", "0.4", "0.5", "0.6"])
def test_the_measurements_of_older_versions_stay(tmp_path: Path, version: int) -> None:
    path = tmp_path / "x.db"
    scenario = make_scenario()
    run = make_run(scenario.id)
    conn = connect(path)
    migrations_module.migrate(conn, backup_dir=None, up_to=version)
    add_old_scenario(conn, scenario)
    add_old_run(conn, run)
    conn.close()
    with Database.open(path) as db:
        assert db.migration.from_version == version
        assert db.migration.backup is not None
        assert db.runs.select() == [run]  # neither set aside nor in the trash
        assert db.runs.trash_count() == 0
        assert not db.conn.execute("PRAGMA foreign_key_check").fetchall()


def test_failed_migration_leaves_the_database_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "x.db"
    Database.open(path).close()
    shipped = migrations_module.available()
    broken = Migration(
        migrations_module.latest_version() + 1,
        "broken",
        "CREATE TABLE ok (a INTEGER); THIS IS NOT SQL;",
    )
    monkeypatch.setattr(migrations_module, "available", lambda: [*shipped, broken])
    with pytest.raises(sqlite3.OperationalError):
        Database.open(path)
    monkeypatch.undo()
    with Database.open(path) as db:
        assert db.schema_version == migrations_module.latest_version()
        assert "ok" not in _tables(db.conn)


def test_newer_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    Database.open(path).close()
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 99")
    conn.close()
    with pytest.raises(SchemaTooNewError, match="atualize"):
        Database.open(path)


def test_migration_gaps_are_detected(monkeypatch: pytest.MonkeyPatch) -> None:
    class Entry:
        def __init__(self, name: str) -> None:
            self.name = name

        def read_text(self, encoding: str) -> str:
            return ""

    class Folder:
        def iterdir(self) -> list[Entry]:
            return [Entry("0001_a.sql"), Entry("0003_c.sql")]

    monkeypatch.setattr(migrations_module.resources, "files", lambda _: Folder())
    with pytest.raises(RuntimeError, match="0002"):
        migrations_module.available()


def test_scenario_round_trip(db: Database) -> None:
    scenario = make_scenario(tags=("casa", "teste"), plan_down_mbps=500.0, wifi_band_ghz=6.0)
    db.scenarios.add(scenario)
    assert db.scenarios.get(scenario.id) == scenario
    assert db.scenarios.list() == [scenario]
    assert db.scenarios.get("missing") is None


def test_archived_scenarios_are_hidden_by_default(db: Database) -> None:
    kept = make_scenario(title="A")
    archived = make_scenario(title="B", archived=True)
    db.scenarios.add(kept)
    db.scenarios.add(archived)
    assert db.scenarios.list() == [kept]
    assert len(db.scenarios.list(include_archived=True)) == 2


def test_scenario_update(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    renamed = make_scenario(id=scenario.id, title="Novo título", description="com notas")
    db.scenarios.update(renamed)
    assert db.scenarios.get(scenario.id) == renamed
    with pytest.raises(KeyError):
        db.scenarios.update(make_scenario())


def _bundle(scenario_id: str) -> RunBundle:
    run = make_run(scenario_id, title="Depois de trocar o canal", flags=("vpn",), context={"a": 1})
    return RunBundle(
        run=run,
        private=RunPrivate(run_id=run.id, ssid="Minha rede", bssid="aa:bb:cc:dd:ee:ff"),
        latency=(
            LatencySeries(
                target_id="gateway",
                address="192.168.0.1",
                probe=ProbeKind.ICMP,
                ip_version=4,
                phase=Phase.IDLE,
                sent=3,
                received=2,
                loss_pct=33.3,
                rtt_p50_ms=2.0,
                samples=((0, 2100), (1000, None), (2000, 1900)),
            ),
        ),
        throughput=(
            ThroughputTest(
                kind=ThroughputKind.INTERNET,
                provider="cloudflare",
                direction=Direction.DOWNLOAD,
                status=ResultStatus.OK,
                mbps_p50=480.5,
                raw={"colo": "GRU"},
            ),
            ThroughputTest(
                kind=ThroughputKind.INTERNET,
                provider="cloudflare",
                direction=Direction.UPLOAD,
                status=ResultStatus.FAILED,
                error="timeout",
            ),
        ),
        routes=(
            RouteTrace(
                target_id="cloudflare",
                address="1.1.1.1",
                phase=Phase.IDLE,
                tool="icmp",
                reached=True,
                hops=(RouteHop(hop=1, address="192.168.0.1"), RouteHop(hop=2)),
            ),
        ),
    )


def test_run_bundle_is_saved_whole(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    bundle = _bundle(scenario.id)
    db.runs.add(bundle)

    assert db.runs.get(bundle.run.id) == bundle.run
    assert db.runs.list_for_scenario(scenario.id) == [bundle.run]
    assert db.runs.count() == db.runs.count(scenario.id) == 1
    whole = db.runs.bundle(bundle.run.id, samples=True)
    assert whole is not None
    assert whole.latency[0].samples == ((0, 2100), (1000, None), (2000, 1900))
    assert whole.throughput[0].samples == bundle.throughput[0].samples
    light = db.runs.bundle(bundle.run.id, samples=False)
    assert light is not None and light.latency[0].samples == ()
    statuses = db.conn.execute("SELECT direction, status, error FROM throughput_test").fetchall()
    assert {tuple(r) for r in statuses} == {
        ("download", "ok", None),
        ("upload", "failed", "timeout"),
    }
    assert db.conn.execute("SELECT count(*) FROM route_hop").fetchone()[0] == 2
    assert db.conn.execute("SELECT ssid FROM run_private").fetchone()[0] == "Minha rede"


def test_run_needs_an_existing_scenario(db: Database) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.runs.add(_bundle("no-such-scenario"))
    assert db.runs.count() == 0


def test_a_failing_bundle_leaves_nothing_behind(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    good = _bundle(scenario.id)
    db.runs.add(good)
    duplicate = RunBundle(run=good.run)  # same id: the insert fails
    fresh = _bundle(scenario.id)
    with pytest.raises(sqlite3.IntegrityError):
        db.runs.add_many([fresh, duplicate])
    assert db.runs.count() == 1
    assert not db.runs.exists(fresh.run.id)


def test_deleting_a_run_removes_its_results(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    bundle = _bundle(scenario.id)
    db.runs.add(bundle)
    db.conn.execute("DELETE FROM run WHERE id = ?", (bundle.run.id,))
    for table in (
        "run_private",
        "latency_series",
        "latency_sample",
        "throughput_test",
        "route_hop",
    ):
        assert db.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0  # noqa: S608


def test_samples_of_older_versions_are_read_and_then_packed(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    bundle = _bundle(scenario.id)
    db.runs.add(bundle)
    series = db.conn.execute("SELECT id FROM latency_series").fetchone()[0]
    test = db.conn.execute("SELECT id FROM throughput_test ORDER BY id").fetchone()[0]
    db.conn.execute("UPDATE latency_series SET samples = NULL")
    db.conn.execute("UPDATE throughput_test SET samples = NULL")
    for seq, (t, rtt) in enumerate(bundle.latency[0].samples):
        db.conn.execute("INSERT INTO latency_sample VALUES (?, ?, ?, ?)", (series, seq, t, rtt))
    for t, mbps in bundle.throughput[0].samples:
        db.conn.execute("INSERT INTO throughput_sample VALUES (?, ?, ?)", (test, t, mbps))

    before = db.runs.bundle(bundle.run.id, samples=True)
    assert before is not None and before.latency == bundle.latency
    assert db.runs.old_samples()
    assert not tidy(db)
    assert not db.runs.old_samples()
    after = db.runs.bundle(bundle.run.id, samples=True)
    assert after is not None
    assert (after.latency, after.throughput) == (bundle.latency, bundle.throughput)


def test_numbers_are_computed_once_and_follow_the_run(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    scenario, other = make_scenario(), make_scenario()
    with Database.open(path) as db:
        db.scenarios.add(scenario)
        db.scenarios.add(other)
        bundle = _bundle(scenario.id)
        db.runs.add(bundle)
        [first] = measured(db)
        assert db.conn.execute("SELECT count(*) FROM run_summary").fetchone()[0] == 1
    with Database.open(path) as db:
        # Without its series the run would have no numbers: they come from the summary.
        db.conn.execute("DELETE FROM latency_series")
        [again] = measured(db)
        assert again.metrics == first.metrics
        assert again.metrics.latency_ms == run_metrics(bundle).latency_ms
        db.runs.move({bundle.run.id: ("vpn",)}, other.id)
        [moved] = measured(db, scenario_id=other.id)
        assert moved.metrics.scenario_id == other.id
        assert "vpn" in moved.metrics.flags
        # Another formula: everything is made again.
        db.conn.execute("UPDATE run_summary SET formulas = 1")
    with Database.open(path) as db:
        [fresh] = measured(db)
        assert fresh.metrics.latency_ms is None


# --- the home -------------------------------------------------------------------------------------


def test_the_picture_under_a_plan(db: Database) -> None:
    db.plans.save(draw_home())
    first = Backdrop("casa", "f1", b"png", Placing(x=1000, y=2000.5, scale=4.25, angle=-3, fade=30))
    db.plans.set_backdrop(first)
    db.plans.set_backdrop(Backdrop("casa", "f2", b"other", Placing()))
    assert db.plans.backdrops("casa")["f1"] == first
    moved = Placing(x=1, y=2, scale=3, locked=False)
    db.plans.move_backdrop("casa", "f1", moved)
    assert db.plans.backdrops("casa")["f1"] == Backdrop("casa", "f1", b"png", moved)
    db.plans.save(draw_home())  # changing the drawing does not lose it
    db.plans.drop_backdrop("casa", "f2")
    assert set(db.plans.backdrops("casa")) == {"f1"}
    db.plans.delete("casa")
    assert not db.conn.execute("SELECT COUNT(*) FROM floor_plan_image").fetchone()[0]


def test_a_spot_goes_along_with_the_wall_and_knows_its_floor(db: Database) -> None:
    scenario = make_scenario(plan_id="casa")
    db.plans.save(draw_home())
    db.scenarios.add(scenario)
    placed = make_run(scenario.id, room="Sala", spot=(1.5, 2.0), plan_id="casa", floor="f2")
    named = make_run(scenario.id, room="Sala")
    for run in (placed, named):
        db.runs.add(RunBundle(run=run))
    assert db.runs.get(placed.id) == placed
    assert db.runs.spots("casa") == {placed.id: ("f2", (1.5, 2.0))}
    db.runs.discard([placed.id])  # it may come back
    assert set(db.runs.spots("casa")) == {placed.id}
    db.runs.move_spots({placed.id: (3.543, 2.0), named.id: (9.0, 9.0)})
    moved, still = db.runs.get(placed.id), db.runs.get(named.id)
    assert moved is not None and (moved.spot, moved.floor) == ((3.543, 2.0), "f2")
    assert still is not None and still.spot is None
    db.runs.set_room([placed.id], "Quarto")  # said by hand: another place, of no known spot
    moved = db.runs.get(placed.id)
    assert moved is not None and (moved.spot, moved.plan_id, moved.floor) == (None, None, None)
