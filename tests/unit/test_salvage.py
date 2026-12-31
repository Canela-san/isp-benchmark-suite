"""A damaged database: what can be read comes out, and the file itself is never thrown away."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from ispbench.domain import RunBundle
from ispbench.storage import Database, salvage
from tests.factories import make_run, make_scenario
from tests.plans import make_plan, two_rooms

RUNS = 400


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "ispbench.db"
    with Database.open(path) as db:
        scenario = make_scenario()
        db.plans.save(make_plan(two_rooms()))
        db.scenarios.add(replace(scenario, plan_id="p"))
        for _ in range(RUNS):
            db.runs.add(RunBundle(run=make_run(scenario.id, notes="x" * 300)))
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.conn.execute("PRAGMA journal_mode = DELETE")
    return path


def page_of(path: Path, table: str, share: float) -> tuple[int, int]:
    """Where a page of the table's rows is in the file: around ``share`` of the way through it."""
    conn = sqlite3.connect(path)
    size = conn.execute("PRAGMA page_size").fetchone()[0]
    pages = [r[0] for r in conn.execute(
        "SELECT pageno FROM dbstat WHERE name = ? AND pagetype = 'leaf' ORDER BY pageno", (table,)
    )]  # fmt: skip
    conn.close()
    return (pages[int(share * (len(pages) - 1))] - 1) * size, size


def damage(path: Path, at: int, size: int) -> None:
    raw = bytearray(path.read_bytes())
    raw[at : at + size] = b"\xa5" * size
    path.write_bytes(raw)


def has_dbstat() -> bool:
    with closing(sqlite3.connect(":memory:")) as conn:
        try:
            conn.execute("SELECT * FROM dbstat")
        except sqlite3.OperationalError:
            return False
    return True


@pytest.mark.skipif(not has_dbstat(), reason="this SQLite does not say where the pages are")
@pytest.mark.parametrize("share", [0.0, 0.5, 1.0])
def test_only_the_damaged_piece_is_lost(path: Path, tmp_path: Path, share: float) -> None:
    assert salvage.is_whole(path)
    damage(path, *page_of(path, "run", share))
    assert not salvage.is_whole(path)
    kept = salvage.set_aside(path)
    assert kept.exists() and not path.exists() and "danificado" in kept.name
    found = salvage.rescue(kept, path)
    assert RUNS - 40 <= found.runs < RUNS and found.scenarios == 1 and found.plans == 1
    assert found.broken == ["run"] and salvage.is_whole(path) and kept.exists()
    with Database.open(path) as db:
        assert len(db.runs.select()) == found.runs
        assert db.conn.execute("PRAGMA foreign_key_check").fetchone() is None
        assert db.scenarios.list()[0].plan_id == "p"


@pytest.mark.skipif(not has_dbstat(), reason="this SQLite does not say where the pages are")
def test_what_lost_its_owner_leaves_too(path: Path) -> None:
    damage(path, *page_of(path, "scenario", 0))
    found = salvage.rescue(salvage.set_aside(path), path)
    assert found.scenarios == 0 and found.runs == 0 and found.plans == 1  # the home is still there


def test_a_file_that_is_nothing(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    path.write_bytes(b"nada" * 5000)
    assert not salvage.is_whole(path)
    with pytest.raises(sqlite3.DatabaseError):
        salvage.rescue(path, tmp_path / "y.db")


def test_a_file_that_is_not_there_is_not_damaged(tmp_path: Path) -> None:
    assert salvage.is_whole(tmp_path / "nenhum.db")
