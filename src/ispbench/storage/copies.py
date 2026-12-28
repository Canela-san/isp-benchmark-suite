"""Copies of the database made by themselves, and the way back (docs/plano/13, 13.1).

Once a week, when the app opens or a campaign measures, a copy goes to ``backups/``; the last four
stay. Going back to one first copies what is there now, so it can be undone too. Copies made
before an update (``storage.migrations``) are in the same folder and work the same way.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from ispbench.storage import migrations

if TYPE_CHECKING:
    from ispbench.storage.database import Database

EVERY = timedelta(days=7)
KEEP = 4
KEEP_UNDO = 3
_STAMP = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"ispbench-(auto|undo|schema\d+)-(\d{8}T\d{6}Z)\.db")


class Kind(StrEnum):
    AUTO = "auto"
    UPDATE = "update"
    """Made by an update of the app, before it changed the database."""
    UNDO = "undo"
    """What there was before going back to another copy."""


@dataclass(frozen=True, slots=True)
class Copy:
    path: Path
    kind: Kind
    made_at: datetime
    scenarios: int
    runs: int
    last_run_at: str | None


class BadCopyError(RuntimeError):
    """The file is not a database this version can use."""


def _named(path: Path) -> tuple[Kind, datetime] | None:
    match = _NAME.fullmatch(path.name)
    if match is None:
        return None
    kind = Kind.UPDATE if match[1].startswith("schema") else Kind(match[1])
    return kind, datetime.strptime(match[2], _STAMP).replace(tzinfo=UTC)


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _read(path: Path, kind: Kind, made_at: datetime) -> Copy | None:
    try:
        with closing(_open(path)) as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(run)")}
            kept = "WHERE deleted_at IS NULL" if "deleted_at" in columns else ""
            runs, last = conn.execute(
                f"SELECT count(*), max(started_at) FROM run {kept}"  # noqa: S608 - fixed text
            ).fetchone()
            scenarios = conn.execute("SELECT count(*) FROM scenario").fetchone()[0]
    except sqlite3.Error:
        return None
    return Copy(path, kind, made_at, scenarios, runs, last)


def copies(folder: Path) -> list[Copy]:
    """What there is to go back to, the newest first, with what each one has."""
    if not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        named = _named(path)
        copy = _read(path, *named) if named else None
        if copy is not None:
            found.append(copy)
    return sorted(found, key=lambda c: c.made_at, reverse=True)


def make(conn: sqlite3.Connection, folder: Path, kind: Kind, now: datetime | None = None) -> Path:
    """A consistent copy, even with someone writing (the SQLite online backup API). It only gets
    its name when it is whole. The oldest of the same kind leave."""
    folder.mkdir(parents=True, exist_ok=True)
    at = (now or datetime.now(UTC)).astimezone(UTC)
    destination = folder / f"ispbench-{kind}-{at.strftime(_STAMP)}.db"
    while destination.exists():  # two in one second: the other may even be the one being read
        at += timedelta(seconds=1)
        destination = folder / f"ispbench-{kind}-{at.strftime(_STAMP)}.db"
    temporary = destination.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(temporary)) as target:
            conn.backup(target)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    same = [p for p in folder.iterdir() if (named := _named(p)) and named[0] is kind]
    most = KEEP_UNDO if kind is Kind.UNDO else KEEP
    for old in sorted(same, key=lambda p: p.name, reverse=True)[most:]:
        with contextlib.suppress(OSError):  # in use, on Windows: it leaves the next time
            old.unlink(missing_ok=True)
    return destination


def make_if_due(db: Database, folder: Path, now: datetime | None = None) -> Path | None:
    """The weekly copy, when the last one is a week old. An empty database needs none, and one
    made by an update this week will do."""
    at = now or datetime.now(UTC)
    made = [named[1] for p in folder.iterdir() if (named := _named(p))] if folder.is_dir() else []
    if (made and at - max(made) < EVERY) or db.runs.count() == 0:
        return None
    return make(db.conn, folder, Kind.AUTO, at)


def restore(db: Database, copy: Path, folder: Path) -> Path:
    """Put what a copy has in the place of what there is now. Returns the copy made of what there
    was. Nothing changes when the copy is damaged or of a newer version."""
    try:
        with closing(_open(copy)) as source:
            source.execute("PRAGMA trusted_schema = OFF")
            if source.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise BadCopyError("a cópia está danificada")
            if not 1 <= migrations.user_version(source) <= migrations.latest_version():
                raise BadCopyError("a cópia é de outra versão do app")
            source.execute("SELECT count(*) FROM run, scenario WHERE 0")
            undo = make(db.conn, folder, Kind.UNDO)
            source.backup(db.conn)
    except sqlite3.Error as exc:
        raise BadCopyError(f"não deu para ler a cópia: {exc}") from exc
    db.conn.execute("PRAGMA journal_mode = WAL")
    migrations.migrate(db.conn, backup_dir=None)
    db.forget()
    return undo
