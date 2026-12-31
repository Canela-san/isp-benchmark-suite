"""The whole backup: everything goes, everything comes back, and nobody else's file gets in."""

from __future__ import annotations

import asyncio
import sqlite3
import struct
from collections.abc import Iterator
from compression import zstd
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ispbench import config as config_module
from ispbench.cli import app
from ispbench.domain import (
    Computer,
    Contact,
    NetworkCheck,
    Profile,
    RunBundle,
    RunPrivate,
    Session,
    new_id,
)
from ispbench.domain.backdrop import Backdrop, Placing
from ispbench.domain.models import Arranged
from ispbench.exchange import whole
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import SimNetwork
from ispbench.storage import Database, archive
from ispbench.storage.archive import BadArchiveError
from tests.factories import NOW, make_campaign, make_run, make_scenario
from tests.plans import make_plan, two_rooms

HAND_MADE = ("scenario", "campaign", "run", "floor_plan", "floor_plan_image", "contact", "session",
             "network_check", "board", "saved_filter", "milestone", "latency_series", "route_hop",
             "throughput_test", "run_private", "computer")  # fmt: skip


@pytest.fixture(scope="module")
def full_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A little of everything the app keeps, measured on a simulated network."""
    path = tmp_path_factory.mktemp("full") / "x.db"
    spec = PROFILES[Profile.STANDARD].scaled(0.006)
    scenario = make_scenario(title="Casa")
    with Database.open(path) as db:
        db.scenarios.add(scenario)
        for number in range(2):
            runner = Runner(SimNetwork().toolkit(), spec, scenario, local_tz="America/Sao_Paulo")
            bundle = asyncio.run(runner.run())
            computer = Computer(id=f"{number}" * 32, created_at=NOW, updated_at=NOW)
            run = replace(bundle.run, computer_id=computer.id)
            private = RunPrivate(run_id=run.id, ssid="Rede da casa")
            db.runs.add(replace(bundle, run=run, computer=computer, private=private))
        db.plans.save(make_plan(two_rooms()))
        db.plans.set_backdrop(Backdrop("p", "f1", b"\x89PNG", Placing()))
        db.scenarios.update(replace(scenario, plan_id="p", price_month=99.9))
        db.campaigns.add(make_campaign(scenario.id))
        db.contacts.save(Contact(id=new_id(), scenario_id=scenario.id, at=NOW, protocol="2026-1",
                                 created_at=NOW, updated_at=NOW))  # fmt: skip
        db.sessions.save(Session(id=new_id(), scenario_id=scenario.id, kind="game", started_at=NOW,
                                 data={"seconds": 60}, created_at=NOW))  # fmt: skip
        db.checks.save(NetworkCheck(id=new_id(), scenario_id=scenario.id, at=NOW,
                                    data={"ipv6": "none"}))  # fmt: skip
        for shelf in (db.boards, db.filters):
            shelf.save(Arranged(id=new_id(), name="Meu", data={}, created_at=NOW, updated_at=NOW))
        db.conn.execute("INSERT INTO milestone (id, scenario_id, at, title, created_at, updated_at)"
                        " VALUES ('m', NULL, ?, 'Troca', ?, ?)", (NOW, NOW, NOW))  # fmt: skip
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


@pytest.fixture
def full(full_db: Path, tmp_path: Path) -> Iterator[Database]:
    path = tmp_path / "x.db"
    path.write_bytes(full_db.read_bytes())
    with Database.open(path) as db:
        yield db


def rows(db: Database) -> dict[str, list[tuple[object, ...]]]:
    tables = [r[0] for r in db.conn.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )]  # fmt: skip
    return {t: sorted((tuple(r) for r in db.conn.execute(f"SELECT * FROM {t}")), key=repr)  # noqa: S608
            for t in tables}  # fmt: skip


def shape(db: Database) -> dict[str, list[tuple[object, ...]]]:
    """The same, without the numbers that belong to one database only."""
    loose = {"id", "series_id", "test_id", "trace_id"}
    found = {}
    for table, kept in rows(db).items():
        info = db.conn.execute(f"PRAGMA table_info({table})").fetchall()
        drop = {i for i, c in enumerate(info) if c[1] in loose and c[2] == "INTEGER"}
        found[table] = sorted((tuple(v for i, v in enumerate(r) if i not in drop) for r in kept),
                              key=repr)  # fmt: skip
    return found


def test_everything_goes_and_comes_back(full: Database, tmp_path: Path) -> None:
    before = rows(full)
    assert all(before[t] for t in HAND_MADE), [t for t in HAND_MADE if not before[t]]
    config_module.save(config_module.Config(theme="dark", currency="US$"))
    seen: list[float] = []
    saved = whole.save(full, tmp_path / "tudo", seen.append)
    assert saved.path.name == "tudo.ispbackup" and saved.size < saved.before / 3
    assert seen[-1] == 1.0 and seen == sorted(seen)
    assert not list(tmp_path.glob("*.new")) and not list(tmp_path.glob("*.tmp"))
    with Database.open(tmp_path / "outro.db") as other, whole.open_backup(saved.path) as opened:
        assert (opened.inside.runs, opened.inside.scenarios, opened.inside.plans) == (2, 1, 1)
        assert opened.config is not None and opened.config.currency == "US$"
        whole.put_in_place(other, opened)
        assert rows(other) == before
        folder = opened.database.parent
    assert not folder.exists()


def test_it_joins_what_is_missing(full: Database, tmp_path: Path) -> None:
    before = shape(full)
    saved = whole.save(full, tmp_path / "tudo.ispbackup")
    with Database.open(tmp_path / "novo.db") as other, whole.open_backup(saved.path) as opened:
        mine = make_scenario(title="O que já estava aqui")
        other.scenarios.add(mine)
        other.runs.add(RunBundle(run=make_run(mine.id)))
        other.conn.execute("INSERT INTO run_event (run_id, t_ms, kind) SELECT id, 0, 'x' FROM run")
        joined = whole.join(other, opened)
        assert (joined.scenarios, joined.runs, joined.plans) == (1, 2, 1)
        assert other.runs.count() == 3 and not any(c.active for c in other.campaigns.list())
        after = shape(other)
        for table in before.keys() - {"campaign"}:
            missing = [r for r in before[table] if r not in after[table]]
            assert not missing, table
        for run in full.runs.select():  # each sample is still of its own run
            assert other.runs.bundle(run.id, samples=True) == full.runs.bundle(run.id, samples=True)
        assert whole.join(other, opened) == whole.Joined()  # twice is the same as once
        assert shape(other) == after
        assert other.conn.execute("PRAGMA foreign_key_check").fetchone() is None


def test_what_was_erased_by_mistake_comes_back(full: Database, tmp_path: Path) -> None:
    """The home that went away with the rest, brought into what was made since."""
    saved = whole.save(full, tmp_path / "tudo.ispbackup")
    [scenario] = full.scenarios.list()
    full.scenarios.update(replace(scenario, plan_id=None, title="Outro nome"))
    full.plans.delete("p")
    with whole.open_backup(saved.path) as opened:
        [plan] = whole.bring_plans(full, opened)
        assert (
            plan.id == "p" and full.plans.backdrops("p") and whole.bring_plans(full, opened) == []
        )
        assert full.scenarios.list()[0].plan_id is None  # only the drawings were asked for
        full.plans.delete("p")
        whole.join(full, opened)
    [scenario] = full.scenarios.list()
    assert scenario.plan_id == "p" and scenario.title == "Outro nome"


# --- files that are not ours ----------------------------------------------------------------------


def packed(database: Path, path: Path) -> Path:
    archive.pack(database, path, archive.Inside(made_at=NOW, runs=1))
    return path


@pytest.mark.parametrize(("statement", "words"), [
    ("CREATE VIEW v AS SELECT 1", "view v"),
    ("CREATE TRIGGER t AFTER INSERT ON run BEGIN DELETE FROM run; END", "trigger t"),
    ("CREATE TABLE outra (x)", "outra"),
    ("ALTER TABLE run ADD COLUMN y TEXT", "run"),
    ("PRAGMA user_version = 99", "versão 99"),
    ("UPDATE run SET profile = 'inventado'", "não reconhece"),
    ("UPDATE floor_plan SET drawing_json = '[1'", "não reconhece"),
    ("DELETE FROM scenario", "não reconhece"),
])  # fmt: skip
def test_a_tampered_one_is_refused(
    full: Database, tmp_path: Path, statement: str, words: str
) -> None:
    picture = tmp_path / "p.db"
    archive.snapshot(full.conn, picture)
    with closing(sqlite3.connect(picture)) as conn:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(statement)
        conn.commit()
    before = rows(full)
    with pytest.raises(BadArchiveError, match=words):
        whole.open_backup(packed(picture, tmp_path / "mau.ispbackup"))
    assert rows(full) == before


def test_a_damaged_one_is_refused(full: Database, tmp_path: Path) -> None:
    good = whole.save(full, tmp_path / "a.ispbackup").path.read_bytes()
    bad = tmp_path / "b.ispbackup"
    for content in (b"", b"texto", good[: len(good) // 2], good[:-200] + bytes(200),
                    zstd.compress(b"nao e um banco" * 99)):  # fmt: skip
        bad.write_bytes(content)
        with pytest.raises(BadArchiveError):
            whole.open_backup(bad)


def test_a_few_bytes_do_not_become_gigabytes(tmp_path: Path) -> None:
    bomb = tmp_path / "bomba.ispbackup"
    bomb.write_bytes(zstd.compress(archive.SQLITE_HEADER + bytes(40_000_000)))
    assert bomb.stat().st_size < 10_000
    with pytest.raises(BadArchiveError, match="grande demais"):
        archive.unpack(bomb, tmp_path / "x.db", most=1_000_000)
    assert (tmp_path / "x.db").stat().st_size <= 1_000_000


def test_what_it_says_of_itself_is_not_believed(full: Database, tmp_path: Path) -> None:
    picture = tmp_path / "p.db"
    archive.snapshot(full.conn, picture)
    path = tmp_path / "a.ispbackup"
    archive.pack(picture, path, archive.Inside(made_at=NOW, runs=999, scenarios=7))
    said = archive.peek(path)
    assert said is not None and said.runs == 999
    with whole.open_backup(path) as opened:
        assert opened.inside.runs == 2 and opened.inside.scenarios == 1
    for head in (b"[]", b"{", b'{"format": 9}'):
        path.write_bytes(struct.pack("<II", 0x184D2A50, len(head)) + head)
        assert archive.peek(path) is None
    path.write_bytes(struct.pack("<II", 0x184D2A50, 2**31))
    assert archive.peek(path) is None


def test_a_plain_database_is_taken_too(full: Database, tmp_path: Path) -> None:
    plain = tmp_path / "copia.db"
    archive.snapshot(full.conn, plain)
    with whole.open_backup(plain) as opened:
        assert opened.inside.runs == 2 and opened.config is None


def test_from_the_terminal(full: Database, tmp_path: Path) -> None:
    runner, db = CliRunner(), ("--db", str(tmp_path / "x.db"))
    other = ("--db", str(tmp_path / "outro.db"))
    file = str(tmp_path / "tudo.ispbackup")
    saved = runner.invoke(app, ["backup", "save", file, *db])
    assert saved.exit_code == 0 and "2 medições" in saved.output, saved.output
    assert runner.invoke(app, ["backup", "load", file, "--how", "replace", *other], input="n\n"
                         ).exit_code == 1  # fmt: skip
    for way, words in (("plans", "1 plantas"), ("join", "2 medições"), ("replace", "Pronto")):
        done = runner.invoke(app, ["backup", "load", file, "--how", way, "--yes", *other])
        assert done.exit_code == 0 and words in done.output, done.output
    with Database.open(tmp_path / "outro.db") as there:
        assert rows(there) == rows(full)
    (tmp_path / "mau.ispbackup").write_bytes(b"texto")
    assert runner.invoke(app, ["backup", "load", str(tmp_path / "mau.ispbackup"), *other]
                         ).exit_code != 0  # fmt: skip


def test_settings_from_anywhere_are_not_trusted(full: Database, tmp_path: Path) -> None:
    picture = tmp_path / "p.db"
    archive.snapshot(full.conn, picture)
    path = tmp_path / "a.ispbackup"
    for text in ("general = 3", "isto nao e toml [", "[app]\nhome_days = 'x'"):
        archive.pack(picture, path, archive.Inside(made_at=NOW, config=text))
        with whole.open_backup(path) as opened:
            assert opened.config is None or opened.config.home_days == 7
