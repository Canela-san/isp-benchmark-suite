"""The whole backup, and the three ways back from it (docs/plano/04-dados.md, 4.10).

``ispbench_file`` is for sending: it leaves out what is private. This one is for the person, and
leaves nothing out: the plans with the picture under them, the panels, the saved filters, what the
ISP costs, the contacts, the games and meetings, and the choices of the app.

A backup may come from anywhere, so it is not trusted. Its database is opened read-only with
SQLite's defensive mode, its tables and columns are compared with the ones this app creates, and
its rows are copied into a new database made here, whose own rules refuse what does not fit. Only
that one, never the file's, gets near the person's data.
"""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from types import TracebackType
from typing import Self

from ispbench import __version__
from ispbench import config as config_module
from ispbench.config import Config
from ispbench.domain import FloorPlan
from ispbench.domain.clock import utc_now
from ispbench.exchange.ispbench_file import InvalidExportError, bring_up_to_date, open_untrusted
from ispbench.exchange.ispbench_file import check_schema as same_schema
from ispbench.i18n import tr
from ispbench.storage import Database, archive, copies, migrations, transaction
from ispbench.storage.archive import SUFFIX, BadArchiveError, Inside

_CHILDREN = (
    ("latency_series", "run_id", None),
    ("latency_sample", "series_id", "latency_series"),
    ("throughput_test", "run_id", None),
    ("throughput_sample", "test_id", "throughput_test"),
    ("route_trace", "run_id", None),
    ("route_hop", "trace_id", "route_trace"),
    ("run_event", "run_id", None),
    ("run_private", "run_id", None),
    ("run_summary", "run_id", None),
)
"""What hangs from a run: the table, the column that ties it, and the table it is tied to when that
is not the run. Their numbers are only of one database, so they change on the way."""
_BY_SCENARIO = ("watch_span", "outage", "port_drop", "contact", "session", "network_check")
_ALONE = ("board", "saved_filter", "milestone")
_NUMBERED = ("latency_series", "throughput_test", "route_trace", "route_hop", "run_event",
             "campaign_skip")  # fmt: skip


# --- making one -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Saved:
    path: Path
    size: int
    before: int
    """What the same data takes in the database."""
    inside: Inside


def save(db: Database, path: Path, on_progress: Callable[[float], object] = lambda _: None,
         ) -> Saved:  # fmt: skip
    """Everything, in one file. It is opened again and checked before it is called ready."""
    path = path if path.suffix == SUFFIX else path.with_name(path.name + SUFFIX)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ispbench-backup-") as folder:
        picture, again = Path(folder) / "all.db", Path(folder) / "again.db"
        archive.snapshot(db.conn, picture)
        with closing(sqlite3.connect(picture)) as conn:
            inside = archive.count(conn, made_at=utc_now(), app_version=__version__,
                                   config=config_module.text())  # fmt: skip
        fresh = path.with_name(path.name + ".new")
        try:
            archive.pack(picture, fresh, inside, lambda share: on_progress(0.8 * share))
            archive.unpack(fresh, again)
            archive.check(again)
            with closing(sqlite3.connect(again)) as conn:
                if archive.count(conn).runs != inside.runs:
                    raise BadArchiveError(tr("o arquivo não ficou igual ao banco"))
            fresh.replace(path)
        finally:
            fresh.unlink(missing_ok=True)
        on_progress(1.0)
        return Saved(path, path.stat().st_size, picture.stat().st_size, inside)


# --- opening one ----------------------------------------------------------------------------------


@dataclass(slots=True)
class Opened:
    """A backup, checked and copied into a database made here. Its folder goes away with it."""

    path: Path
    database: Path
    inside: Inside
    config: Config | None
    _folder: Path

    def close(self) -> None:
        shutil.rmtree(self._folder, ignore_errors=True)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()


def _copy_rows(source: Path, target: Database) -> None:
    """Into tables of ours: their rules look at each row."""
    conn = target.conn
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    conn.execute("ATTACH ? AS theirs", (str(source),))
    try:
        with transaction(conn):
            conn.execute("PRAGMA defer_foreign_keys = ON")
            for table in _tables(conn):
                names = ", ".join(_columns(conn, table))
                conn.execute(
                    f"INSERT INTO main.{table} ({names}) SELECT {names} FROM theirs.{table}"  # noqa: S608
                )
    finally:
        conn.execute("DETACH theirs")


def _tables(conn: sqlite3.Connection) -> list[str]:
    """Of this app, in the order they were made: who is pointed at comes first."""
    rows = conn.execute(
        "SELECT name FROM main.sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
        "ORDER BY rowid"
    )
    return [row[0] for row in rows]


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA main.table_info({table})")]


def _read_all(db: Database) -> None:
    """Every row through the classes of the app: they refuse what the tables cannot."""
    db.scenarios.list(include_archived=True)
    db.campaigns.list()
    for plan in db.plans.list():
        db.plans.get(plan.id)
    for _ in db.runs.select():
        pass
    db.milestones.list()
    db.sessions.list()
    db.checks.list()
    db.boards.list()
    db.filters.list()
    for scenario in db.scenarios.list(include_archived=True):
        db.outages.list(scenario.id)
        db.ports.list(scenario.id)
        db.contacts.list(scenario.id)


def open_backup(path: Path, on_progress: Callable[[float], object] = lambda _: None) -> Opened:
    """Raises ``BadArchiveError`` for whatever is not a backup this version can use. It also takes
    a database that is not compressed, such as the copies older versions made."""
    path = Path(path)
    said = archive.peek(path)
    folder = Path(tempfile.mkdtemp(prefix="ispbench-restore-"))
    try:
        received, mine = folder / "received.db", folder / "mine.db"
        if archive.is_archive(path):
            archive.unpack(path, received, on_progress=lambda share: on_progress(0.5 * share))
        else:
            with path.open("rb") as handle:
                if handle.read(len(archive.SQLITE_HEADER)) != archive.SQLITE_HEADER:
                    raise BadArchiveError(tr("não é um backup do ISP Bench"))
            if path.stat().st_size > archive.MOST_BYTES:
                raise BadArchiveError(tr("o arquivo é grande demais para ser um backup"))
            shutil.copyfile(path, received)
        _checked(received)
        on_progress(0.7)
        with Database.open(mine) as db:
            _copy_rows(received, db)
            _read_all(db)
            found = archive.count(db.conn)
            db.conn.execute("PRAGMA journal_mode = DELETE")
        received.unlink()
        on_progress(1.0)
        inside = replace(found, made_at=said.made_at if said else "",
                         app_version=said.app_version if said else "")  # fmt: skip
        return Opened(path, mine, inside, _choices(said, folder), folder)
    except BaseException as exc:
        shutil.rmtree(folder, ignore_errors=True)
        if isinstance(exc, BadArchiveError) or not isinstance(
            exc, (sqlite3.Error, InvalidExportError, ValueError, KeyError, TypeError)
        ):
            raise
        raise BadArchiveError(
            tr("o arquivo tem dados que o app não reconhece: {exc}").format(exc=exc)
        ) from exc


def _checked(received: Path) -> None:
    conn = open_untrusted(received)
    try:
        same_schema(conn, extra={})
        old = migrations.user_version(conn) < migrations.latest_version()
    finally:
        conn.close()
    if old:
        bring_up_to_date(received)


def _choices(said: Inside | None, folder: Path) -> Config | None:
    if said is None or not said.config:
        return None
    file = folder / "config.toml"
    file.write_text(said.config, encoding="utf-8")
    try:
        return config_module.load(file)
    except AttributeError, TypeError, ValueError:  # it came from outside, and may be anything
        return None


# --- the ways back --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Joined:
    scenarios: int = 0
    runs: int = 0
    plans: int = 0


def put_in_place(db: Database, opened: Opened) -> Path:
    """The backup in the place of what there is, of which a copy is made first."""
    return copies.restore(db, opened.database, db.copies_folder)


def join(db: Database, opened: Opened) -> Joined:
    """What the backup has and is missing here. Nothing that is here changes, except a scenario
    that lost its plan: it gets it back."""
    conn = db.conn
    conn.execute("ATTACH ? AS theirs", (str(opened.database),))
    try:
        with transaction(conn):
            conn.execute("PRAGMA defer_foreign_keys = ON")
            for table in ("computer", "target"):
                _bring(conn, table)
            plans = _bring_plans(conn)
            scenarios = _bring(conn, "scenario")
            conn.execute(
                """UPDATE main.scenario SET plan_id =
                       (SELECT t.plan_id FROM theirs.scenario t WHERE t.id = main.scenario.id)
                   WHERE plan_id IS NULL AND id IN
                       (SELECT id FROM theirs.scenario WHERE plan_id IS NOT NULL)"""
            )
            # Known here, and measuring only when the person turns it on again.
            _bring(conn, "campaign", {"active": "0"})
            for table in (*_BY_SCENARIO, *_ALONE):
                _bring(conn, table)
            runs = _bring_runs(conn)
    finally:
        conn.execute("DETACH theirs")
    db.forget()
    return Joined(scenarios, runs, plans)


def bring_plans(db: Database, opened: Opened) -> list[FloorPlan]:
    """Only the drawings of the home, with the picture under them. Returns the ones that came."""
    known = {plan.id for plan in db.plans.list()}
    conn = db.conn
    conn.execute("ATTACH ? AS theirs", (str(opened.database),))
    try:
        with transaction(conn):
            _bring_plans(conn)
    finally:
        conn.execute("DETACH theirs")
    db.forget()
    return [plan for plan in db.plans.list() if plan.id not in known]


def _bring(conn: sqlite3.Connection, table: str, fixed: dict[str, str] | None = None,
           where: str = "1") -> int:  # fmt: skip
    """The rows whose key is not here yet."""
    names = _columns(conn, table)
    values = ", ".join((fixed or {}).get(name, name) for name in names)
    cursor = conn.execute(
        f"INSERT OR IGNORE INTO main.{table} ({', '.join(names)}) "  # noqa: S608 - our own names
        f"SELECT {values} FROM theirs.{table} WHERE {where}"
    )
    return cursor.rowcount


def _bring_plans(conn: sqlite3.Connection) -> int:
    here = "plan_id NOT IN (SELECT id FROM main.floor_plan)"
    conn.execute("DROP TABLE IF EXISTS temp.new_pictures")
    conn.execute(
        f"CREATE TEMP TABLE new_pictures AS SELECT DISTINCT plan_id FROM theirs.floor_plan_image "  # noqa: S608
        f"WHERE {here}"
    )
    came = _bring(conn, "floor_plan")
    _bring(conn, "floor_plan_image", where="plan_id IN (SELECT plan_id FROM temp.new_pictures)")
    conn.execute("DROP TABLE temp.new_pictures")
    return came


def _bring_runs(conn: sqlite3.Connection) -> int:
    conn.execute("DROP TABLE IF EXISTS temp.new_runs")
    conn.execute(
        "CREATE TEMP TABLE new_runs AS SELECT id FROM theirs.run "
        "WHERE id NOT IN (SELECT id FROM main.run)"
    )
    new = "(SELECT id FROM temp.new_runs)"
    came = _bring(conn, "run", where=f"id IN {new}")
    # Read before anything goes in: each table moves by what it had.
    moved = {
        table: conn.execute(f"SELECT coalesce(max(id), 0) FROM main.{table}").fetchone()[0]  # noqa: S608
        for table in _NUMBERED
    }
    for table, tie, parent in _CHILDREN:
        fixed = {"id": f"id + {moved[table]}"} if table in moved else {}
        if parent is None:
            where = f"{tie} IN {new}"
        else:
            fixed[tie] = f"{tie} + {moved[parent]}"
            where = f"{tie} IN (SELECT id FROM theirs.{parent} WHERE run_id IN {new})"  # noqa: S608
        _bring(conn, table, fixed, where)
    conn.execute("DROP TABLE temp.new_runs")
    return came


__all__ = ["SUFFIX", "BadArchiveError", "Joined", "Opened", "Saved", "bring_plans", "join",
           "open_backup", "put_in_place", "save"]  # fmt: skip
