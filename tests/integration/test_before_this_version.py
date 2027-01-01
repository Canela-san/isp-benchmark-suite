"""What people have from ISP Bench 0.9 opens here, whole; and what is from before it says how to
come. The files in tests/fixtures/v0.9 were written by 0.9.1 itself."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from ispbench.cli import main
from ispbench.doctor import Level, check_database
from ispbench.domain import Profile
from ispbench.exchange import whole
from ispbench.exchange.ispbench_file import InvalidExportError, import_file
from ispbench.measured import measured
from ispbench.storage import Database, SchemaTooOldError, archive, copies, migrations, salvage
from tests.conftest import V09, shared_by_09

GONE = {"latency_sample", "throughput_sample", "target"}
"""Empty since 0.6: nothing of anyone was in them."""
EVERYTHING = V09 / "everything.ispbackup"


@pytest.fixture
def old_db(tmp_path: Path) -> Path:
    """The database as 0.9.1 left it on the disk."""
    path = tmp_path / "home" / "ispbench.db"
    path.parent.mkdir()
    archive.unpack(EVERYTHING, path)
    return path


def counts(path: Path) -> dict[str, int]:
    with closing(sqlite3.connect(path)) as conn:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )]  # fmt: skip
        return {n: conn.execute(f"SELECT count(*) FROM {n}").fetchone()[0] for n in names}  # noqa: S608


def test_the_database_of_09_opens_with_everything(old_db: Path) -> None:
    before = counts(old_db)
    assert {t for t, n in before.items() if not n} == GONE | {"campaign_skip"}
    with Database.open(old_db) as db:
        assert (db.migration.from_version, db.schema_version) == (8, migrations.latest_version())
        assert db.migration.backup is not None and counts(db.migration.backup) == before
        assert not db.conn.execute("PRAGMA foreign_key_check").fetchall()
        runs = measured(db, lan=True, ignored=True)
        assert len(runs) == before["run"]
        assert Profile.LEGACY in {m.run.profile for m in runs}  # brought by 0.9 from the old tool
        whole_runs = db.runs.bundles([m.run.id for m in runs], samples=True)
        assert any(series.samples for b in whole_runs for series in b.latency)
        assert any(test.samples for b in whole_runs for test in b.throughput)
        assert db.campaigns.list() and db.plans.list()[0].floors
    assert counts(old_db) == {t: n for t, n in before.items() if t not in GONE}


def test_a_new_database_is_the_same_as_one_that_came_from_09(old_db: Path, tmp_path: Path) -> None:
    def shape(db: Database) -> dict[str, list[tuple[object, ...]]]:
        names = [r[0] for r in db.conn.execute("SELECT name FROM sqlite_schema ORDER BY name")]
        return {n: [tuple(c) for c in db.conn.execute(f"PRAGMA table_info({n})")] for n in names}

    with Database.open(old_db) as came, Database.open(tmp_path / "new.db") as new:
        assert shape(came) == shape(new)


def test_a_backup_and_a_shared_file_of_09(tmp_path: Path) -> None:
    with Database.open(tmp_path / "a.db") as db, whole.open_backup(EVERYTHING) as opened:
        joined = whole.join(db, opened)
        assert (joined.scenarios, joined.runs, joined.plans) == (2, 14, 1)
    with Database.open(tmp_path / "b.db") as db, whole.open_backup(EVERYTHING) as opened:
        whole.put_in_place(db, opened)
        assert db.runs.count() == 14 and db.schema_version == migrations.latest_version()
    with Database.open(tmp_path / "c.db") as db:
        assert import_file(db, shared_by_09(tmp_path)).runs_added == 14


def test_a_damaged_database_of_09_is_rescued(old_db: Path, tmp_path: Path) -> None:
    found = salvage.rescue(old_db, tmp_path / "new.db")
    assert (found.runs, found.plans, found.broken) == (14, 1, [])


# --- from before 0.9 ------------------------------------------------------------------------------


@pytest.fixture
def older_db(old_db: Path) -> Path:
    with closing(sqlite3.connect(old_db)) as conn:
        conn.execute("PRAGMA user_version = 7")
        conn.execute("PRAGMA journal_mode = WAL")  # as every one in use is
    return old_db


def test_older_data_is_left_as_it_is(older_db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = older_db.read_bytes()
    with pytest.raises(SchemaTooOldError, match=r"0\.9\.1"):
        Database.open(older_db)
    assert main(["history", "--db", str(older_db)]) == 2
    assert migrations.BRIDGE in capsys.readouterr().err.replace("\n", "")
    assert older_db.read_bytes() == before and not (older_db.parent / "backups").exists()


def test_the_check_of_the_computer_says_it_too(
    older_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ISPBENCH_DATA_DIR", str(older_db.parent))
    found = check_database()
    assert found.level is Level.ERROR and "0.9.1" in found.hint


def test_an_older_copy_and_an_older_shared_file(older_db: Path, tmp_path: Path) -> None:
    shared = shared_by_09(tmp_path)
    with closing(sqlite3.connect(shared)) as conn:
        conn.execute("PRAGMA user_version = 7")
    with Database.open(tmp_path / "x.db") as db:
        with pytest.raises(copies.BadCopyError, match=r"0\.9\.1"):
            copies.restore(db, older_db, tmp_path / "backups")
        with pytest.raises(InvalidExportError, match=r"0\.9\.1"):
            import_file(db, shared)
        assert db.runs.count() == 0
