"""Schema migrations: ``NNNN_name.sql`` files applied in order (``PRAGMA user_version``).

Rules: a released migration never changes; a new schema version is a new file. Each file runs in
its own transaction, and the database is copied to ``backups/`` before an existing one migrates.
The first file is version 8, the one of ISP Bench 0.9: 1.0 knows nothing of what came before.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from ispbench.i18n import tr

_NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
BASE = 8
"""The oldest schema that opens here."""
BRIDGE = "https://github.com/Canela-san/isp-benchmark-suite/releases/tag/v0.9.1"
"""The last app that opens the older ones, and leaves them in a schema known here."""


class SchemaTooNewError(RuntimeError):
    """The database was written by a newer ISP Bench; this version must not touch it."""

    def __init__(self, found: int, supported: int) -> None:
        super().__init__(
            tr(
                "o banco de dados é da versão {found} do esquema, e esta versão do ISP Bench "
                "só conhece até a {supported}: atualize o aplicativo"
            ).format(found=found, supported=supported)
        )
        self.found = found
        self.supported = supported


class SchemaTooOldError(RuntimeError):
    """The database is from before ``BASE``. Nothing is lost: the app of then brings it here."""

    def __init__(self, found: int) -> None:
        super().__init__(
            tr(
                "estes dados são de uma versão do ISP Bench anterior à 0.9. Abra-os uma vez com a "
                "0.9.1, que os atualiza, e volte para esta versão: {page}"
            ).format(page=BRIDGE)
        )
        self.found = found


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    sql: str


@dataclass(frozen=True, slots=True)
class MigrationReport:
    from_version: int
    to_version: int
    backup: Path | None

    @property
    def migrated(self) -> bool:
        return self.to_version != self.from_version


def available() -> list[Migration]:
    """Every migration shipped with the package, in order, checked for gaps."""
    found: list[Migration] = []
    for entry in resources.files(__name__).iterdir():
        match = _NAME.match(entry.name)
        if match:
            found.append(Migration(int(match[1]), match[2], entry.read_text(encoding="utf-8")))
    found.sort(key=lambda m: m.version)
    for expected, migration in enumerate(found, start=BASE):
        if migration.version != expected:
            raise RuntimeError(
                f"migration {expected:04d} is missing (found {migration.version:04d})"
            )
    return found


def latest_version() -> int:
    migrations = available()
    return migrations[-1].version if migrations else 0


def user_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def backup(conn: sqlite3.Connection, folder: Path, version: int) -> Path:
    """A consistent copy of the live database (the SQLite online backup API)."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = folder / f"ispbench-schema{version}-{stamp}.db"
    target = sqlite3.connect(destination)
    try:
        conn.backup(target)
    finally:
        target.close()
    return destination


def migrate(
    conn: sqlite3.Connection, *, backup_dir: Path | None, up_to: int | None = None
) -> MigrationReport:
    """Bring the database to the latest schema, or to version ``up_to``.

    ``conn`` must be in autocommit mode (``autocommit=True``): each migration opens its own
    ``BEGIN IMMEDIATE`` transaction, so two processes starting together migrate only once.
    ``backup_dir`` is where the copy of an existing database goes; ``None`` skips it (in-memory
    databases, tests).
    """
    migrations = [m for m in available() if up_to is None or m.version <= up_to]
    latest = migrations[-1].version if migrations else 0
    start = user_version(conn)
    if start > latest:
        raise SchemaTooNewError(start, latest)
    if 0 < start < BASE:
        raise SchemaTooOldError(start)
    if start == latest:
        return MigrationReport(start, start, None)

    copy = backup(conn, backup_dir, start) if start > 0 and backup_dir is not None else None
    for migration in migrations:
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Re-read inside the lock: another process may have migrated meanwhile.
            if user_version(conn) >= migration.version:
                conn.execute("ROLLBACK")
                continue
            conn.executescript(migration.sql)
            conn.execute(f"PRAGMA user_version = {migration.version:d}")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    return MigrationReport(start, user_version(conn), copy)
