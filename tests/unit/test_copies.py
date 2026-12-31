"""The copies of the database, and going back to one."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ispbench.cli import app
from ispbench.domain import RunBundle
from ispbench.measured import measured
from ispbench.storage import Database, copies, transaction
from ispbench.storage.copies import BadCopyError, Kind
from tests.factories import make_run, make_scenario
from tests.plans import make_plan

NOW = datetime(2026, 12, 28, 12, tzinfo=UTC)


@pytest.fixture
def filled(tmp_path: Path) -> Iterator[Database]:
    db = Database.open(tmp_path / "x.db")
    scenario = make_scenario()
    db.scenarios.add(scenario)
    for _ in range(3):
        db.runs.add(RunBundle(run=make_run(scenario.id)))
    yield db
    db.close()


def add_run(db: Database) -> None:
    db.runs.add(RunBundle(run=make_run(db.scenarios.list()[0].id)))


def test_one_a_week_and_the_last_four_stay(filled: Database) -> None:
    folder = filled.copies_folder
    made = [
        copies.make_if_due(filled, folder, NOW + timedelta(days=day)) is not None
        for day in range(50)
    ]
    assert [day for day, was in enumerate(made) if was] == [0, 7, 14, 21, 28, 35, 42, 49]
    found = copies.copies(folder)
    assert [c.made_at for c in found] == [NOW + timedelta(days=d) for d in (49, 42, 35, 28)]
    assert {(c.kind, c.scenarios, c.runs) for c in found} == {(Kind.AUTO, 1, 3)}
    assert not list(folder.glob("*.tmp"))


def test_an_empty_database_needs_no_copy(tmp_path: Path) -> None:
    with Database.open(tmp_path / "x.db") as db:
        assert copies.make_if_due(db, db.copies_folder, NOW) is None
        assert copies.copies(db.copies_folder) == []
        db.plans.save(make_plan())  # drawn by hand, before the first measurement
        assert copies.make_if_due(db, db.copies_folder, NOW) is not None


def test_go_back_and_undo(filled: Database) -> None:
    folder = filled.copies_folder
    copies.make(filled.conn, folder, Kind.AUTO, NOW)
    add_run(filled)
    assert len(measured(filled)) == 4
    undo = copies.restore(filled, copies.copies(folder)[0].path, folder)
    assert len(measured(filled)) == 3
    assert filled.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert filled.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    copies.restore(filled, undo, folder)
    assert len(measured(filled)) == 4
    assert {c.kind for c in copies.copies(folder)} == {Kind.AUTO, Kind.UNDO}


def test_a_copy_of_an_older_version_is_brought_up_to_date(tmp_path: Path) -> None:
    from ispbench.storage import connect, migrations
    from tests.factories import add_old_run, add_old_scenario

    folder = tmp_path / "backups"
    folder.mkdir()
    old = folder / "ispbench-schema2-20261201T100000Z.db"
    scenario = make_scenario()
    with closing(connect(old)) as conn:
        migrations.migrate(conn, backup_dir=None, up_to=2)
        add_old_scenario(conn, scenario)
        add_old_run(conn, make_run(scenario.id))
        conn.execute("PRAGMA journal_mode = DELETE")
    with Database.open(tmp_path / "x.db") as db:
        [copy] = copies.copies(folder)
        assert (copy.kind, copy.runs) == (Kind.UPDATE, 1)
        copies.restore(db, copy.path, folder)
        assert db.schema_version == migrations.latest_version()
        assert db.runs.count() == 1


@pytest.mark.parametrize("damage", ["garbage", "newer", "other"])
def test_a_bad_copy_changes_nothing(filled: Database, damage: str) -> None:
    folder = filled.copies_folder
    path = copies.make(filled.conn, folder, Kind.AUTO, NOW)
    if damage == "garbage":
        path.write_bytes(b"isto nao e um banco" * 500)
    else:
        path.unlink()
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("CREATE TABLE coisa (x)")
            conn.execute(f"PRAGMA user_version = {99 if damage == 'newer' else 1}")
    with pytest.raises(BadCopyError):
        copies.restore(filled, path, folder)
    assert filled.runs.count() == 3


def test_from_the_command_line(filled: Database, tmp_path: Path) -> None:
    filled.close()
    cli, db = CliRunner(), ("--db", str(tmp_path / "x.db"))
    assert "Nenhuma cópia" in cli.invoke(app, ["backup", "list", *db]).output
    assert cli.invoke(app, ["backup", "make", *db]).exit_code == 0
    with Database.open(tmp_path / "x.db") as again:
        add_run(again)
    assert cli.invoke(app, ["backup", "restore", "1", *db], input="n\n").exit_code == 1
    assert cli.invoke(app, ["backup", "restore", "9", "--yes", *db]).exit_code != 0
    done = cli.invoke(app, ["backup", "restore", "1", "--yes", *db])
    assert done.exit_code == 0, done.output
    with Database.open(tmp_path / "x.db") as again:
        assert again.runs.count() == 3


def test_the_plain_ones_become_small(filled: Database) -> None:
    folder = filled.copies_folder
    folder.mkdir()
    old = folder / "ispbench-schema7-20261201T100000Z.db"
    with closing(sqlite3.connect(old)) as target:
        filled.conn.backup(target)
    broken = folder / "ispbench-schema6-20261101T100000Z.db"
    broken.write_bytes(b"x" * 5000)
    mine = folder / "minha-copia.db"
    mine.write_bytes(old.read_bytes())
    before = copies.size(folder)
    assert copies.shrink(folder) > 0 and copies.size(folder) < before
    assert not old.exists() and broken.exists() and mine.exists()  # only what it understands
    [copy] = copies.copies(folder)
    assert (copy.kind, copy.runs, copy.made_at.day) == (Kind.UPDATE, 3, 1)
    add_run(filled)
    copies.restore(filled, copy.path, folder)
    assert filled.runs.count() == 3


def test_a_copy_goes_to_another_place_when_it_is_there(filled: Database, tmp_path: Path) -> None:
    folder, away = filled.copies_folder, tmp_path / "pendrive"
    copies.make(filled.conn, folder, Kind.AUTO, NOW)
    assert copies.send(folder, away) is None  # not plugged in
    away.mkdir()
    (away / "ispbench-beef-20200101T000000Z.ispbackup").write_bytes(b"de outro computador")
    first = copies.send(folder, away)
    assert first is not None and copies.send(folder, away) is None
    for week in range(1, 7):
        copies.make(filled.conn, folder, Kind.AUTO, NOW + timedelta(days=7 * week))
        assert copies.send(folder, away) is not None
    assert len(list(away.iterdir())) == copies.KEEP + 1 and not first.exists()
    assert (away / "ispbench-beef-20200101T000000Z.ispbackup").exists()


def test_two_in_the_same_second_are_two(filled: Database) -> None:
    """The second one must not take the place of the first: it may be the one being read."""
    folder = filled.copies_folder
    first = copies.make(filled.conn, folder, Kind.UNDO, NOW)
    add_run(filled)
    second = copies.make(filled.conn, folder, Kind.UNDO, NOW)
    assert first != second
    assert [c.runs for c in copies.copies(folder)] == [4, 3]


def test_an_old_copy_in_use_only_leaves_later(
    filled: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows does not delete an open file, and the oldest may be the one being gone back to."""
    folder = filled.copies_folder
    for _ in range(copies.KEEP_UNDO):
        copies.make(filled.conn, folder, Kind.UNDO, NOW)

    def busy(path: Path, missing_ok: bool = False) -> None:
        if path.suffix == ".ispbackup":
            raise PermissionError(5, "Access is denied")

    with monkeypatch.context() as held:
        held.setattr(Path, "unlink", busy)
        copies.make(filled.conn, folder, Kind.UNDO, NOW)
    assert len(copies.copies(folder)) == copies.KEEP_UNDO + 1
    copies.make(filled.conn, folder, Kind.UNDO, NOW)
    assert len(copies.copies(folder)) == copies.KEEP_UNDO


def test_a_commit_that_fails_leaves_nothing_open(filled: Database) -> None:
    """Or everything written after it would fail too."""
    with pytest.raises(sqlite3.IntegrityError), transaction(filled.conn):
        filled.conn.execute("PRAGMA defer_foreign_keys = ON")
        filled.conn.execute("UPDATE run SET scenario_id = 'ninguem'")
    assert not filled.conn.in_transaction
    add_run(filled)
    assert filled.runs.count() == 4
