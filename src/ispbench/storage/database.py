"""Opening the database: connection settings, migrations and the repositories."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from ispbench import paths
from ispbench.i18n import tr
from ispbench.storage import migrations
from ispbench.storage.arranged import ArrangedRepository
from ispbench.storage.observations import (
    ContactRepository,
    MilestoneRepository,
    NetworkCheckRepository,
    OutageRepository,
    PortRepository,
    SessionRepository,
)
from ispbench.storage.repositories import (
    CampaignRepository,
    ComputerRepository,
    FloorPlanRepository,
    RunRepository,
    ScenarioRepository,
)
from ispbench.storage.transactions import transaction

__all__ = ["MIN_SQLITE", "Database", "SQLiteTooOldError", "connect", "transaction"]

MIN_SQLITE = (3, 37, 0)
"""STRICT tables arrived in SQLite 3.37."""


class SQLiteTooOldError(RuntimeError):
    pass


def check_sqlite_version() -> None:
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        wanted = ".".join(map(str, MIN_SQLITE))
        raise SQLiteTooOldError(
            tr(
                "o ISP Bench precisa do SQLite {wanted} ou mais novo; este sistema tem o "
                "{sqlite_version}"
            ).format(wanted=wanted, sqlite_version=sqlite3.sqlite_version)
        )


def connect(path: Path | str) -> sqlite3.Connection:
    """A connection with the settings every part of the app relies on.

    Autocommit mode: transactions are explicit (``transaction()``), never implicit.
    """
    check_sqlite_version()
    in_memory = str(path) == ":memory:"
    if not in_memory:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, autocommit=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        if not in_memory:
            # WAL: the app reads while the measuring process writes (docs/plano/05-arquitetura.md).
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
    except BaseException:
        conn.close()  # not a database, or no room for it: nobody else would close it
        raise
    return conn


class Database:
    """The user's database, migrated and ready.

    >>> with Database.open(":memory:") as db:
    ...     db.scenarios.count()
    0
    """

    def __init__(self, conn: sqlite3.Connection, report: migrations.MigrationReport) -> None:
        self.conn = conn
        self.migration = report
        self.copies_folder = paths.backup_dir()
        """Where the copies of this database go (``storage.copies``)."""
        self.scenarios = ScenarioRepository(conn)
        self.plans = FloorPlanRepository(conn)
        self.campaigns = CampaignRepository(conn)
        self.computers = ComputerRepository(conn)
        self.runs = RunRepository(conn)
        self.outages = OutageRepository(conn)
        self.ports = PortRepository(conn)
        self.milestones = MilestoneRepository(conn)
        self.contacts = ContactRepository(conn)
        self.sessions = SessionRepository(conn)
        self.checks = NetworkCheckRepository(conn)
        self.boards = ArrangedRepository(conn, "board")
        self.filters = ArrangedRepository(conn, "saved_filter")
        self.summaries: dict[str, Any] = {}
        """The numbers of the runs already read (``ispbench.measured``)."""
        self.ready: dict[str, Any] = {}
        """The same runs, ready for the screens."""

    @classmethod
    def open(cls, path: Path | str | None = None, *, backup_dir: Path | None = None) -> Self:
        """Open (creating if needed) and migrate. ``None`` is the user's database."""
        target: Path | str = paths.database_path() if path is None else path
        conn = connect(target)
        try:
            if str(target) == ":memory:":
                folder = None
            else:
                folder = backup_dir or Path(target).parent / "backups"
            report = migrations.migrate(conn, backup_dir=folder)
        except BaseException:
            conn.close()
            raise
        db = cls(conn, report)
        if folder is not None:
            db.copies_folder = folder
        return db

    def forget(self) -> None:
        """Everything kept in memory: the database is another one now."""
        self.runs.forget()
        self.summaries.clear()
        self.ready.clear()

    @property
    def schema_version(self) -> int:
        return migrations.user_version(self.conn)

    def erase_all(self, *, keep_plans: bool = False) -> None:
        """Delete every scenario, campaign and run (with what hangs from them), then rewrite the
        file so the deleted rows do not linger in free pages or in the write-ahead log. The plans
        of the home may stay: they are drawn by hand, and no measurement brings them back."""
        self.forget()
        with transaction(self.conn):
            self.conn.execute("DELETE FROM run")
            self.conn.execute("DELETE FROM campaign")
            self.conn.execute("DELETE FROM scenario")
            self.conn.execute("DELETE FROM computer")
            if not keep_plans:
                self.conn.execute("DELETE FROM floor_plan")
            self.conn.execute("DELETE FROM milestone")
            self.conn.execute("DELETE FROM board")
            self.conn.execute("DELETE FROM saved_filter")
        self.conn.execute("VACUUM")
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
