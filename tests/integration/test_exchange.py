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
from pathlib import Path

import jsonschema
import pytest

from ispbench.domain import Profile, RunBundle, Scenario
from ispbench.exchange.ispbench_file import (
    ExportOptions,
    InvalidExportError,
    export_file,
    import_file,
    read_file,
)
from ispbench.exchange.tables import CsvStyle, iter_json_lines, schema_path, write_csv
from ispbench.legacy import import_files
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import SimNetwork
from ispbench.storage import Database
from tests.conftest import LEGACY
from tests.factories import make_scenario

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
    _meta, _scenarios, bundles = read_file(target)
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
