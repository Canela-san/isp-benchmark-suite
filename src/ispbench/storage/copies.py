"""Copies of the database made by themselves, and the way back (docs/plano/13, 13.1).

Once a week, when the app opens or a campaign measures, a copy goes to ``backups/``; the last four
stay. Going back to one first copies what is there now, so it can be undone too. Copies made
before an update (``storage.migrations``) are in the same folder and work the same way.

They are ``.ispbackup`` files (``storage.archive``), a tenth of the size of the database. The ones
made before an update are plain databases until ``shrink`` finds them. A copy may also go to
another place, such as a pen drive: the ones here go away together with the computer.
"""

from __future__ import annotations

import contextlib
import hashlib
import platform
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from ispbench import __version__
from ispbench.domain.clock import format_utc
from ispbench.i18n import tr
from ispbench.storage import archive, migrations

if TYPE_CHECKING:
    from ispbench.storage.database import Database

EVERY = timedelta(days=7)
KEEP = 4
KEEP_UNDO = 3
_STAMP = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"ispbench-(auto|undo|schema\d+)-(\d{8}T\d{6}Z)\.(?:db|ispbackup)")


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
    if path.suffix == archive.SUFFIX:
        said = archive.peek(path)
        if said is None:
            return None
        return Copy(path, kind, made_at, said.scenarios, said.runs, said.last_run_at)
    try:
        with closing(_open(path)) as conn:
            found = archive.count(conn)
    except sqlite3.Error:
        return None
    return Copy(path, kind, made_at, found.scenarios, found.runs, found.last_run_at)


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


def _free_name(folder: Path, kind: str, at: datetime) -> Path:
    """Two in one second: the other may even be the one being read."""
    while True:
        name = f"ispbench-{kind}-{at.strftime(_STAMP)}"
        if not any((folder / f"{name}{end}").exists() for end in (".db", archive.SUFFIX)):
            return folder / f"{name}{archive.SUFFIX}"
        at += timedelta(seconds=1)


def _tidy_up(folder: Path, kind: Kind) -> None:
    """The oldest of a kind leave."""
    same = [p for p in folder.iterdir() if (named := _named(p)) and named[0] is kind]
    most = KEEP_UNDO if kind is Kind.UNDO else KEEP
    for old in sorted(same, key=lambda p: p.name, reverse=True)[most:]:
        with contextlib.suppress(OSError):  # in use, on Windows: it leaves the next time
            old.unlink(missing_ok=True)


def make(conn: sqlite3.Connection, folder: Path, kind: Kind, now: datetime | None = None) -> Path:
    """A consistent copy, even with someone writing. It only gets its name when it is whole. The
    oldest of the same kind leave."""
    folder.mkdir(parents=True, exist_ok=True)
    at = (now or datetime.now(UTC)).astimezone(UTC)
    destination = _free_name(folder, str(kind), at)
    picture = destination.with_suffix(".tmp")
    try:
        archive.snapshot(conn, picture)
        with closing(_open(picture)) as copied:
            inside = archive.count(copied, made_at=format_utc(at), app_version=__version__)
        archive.pack(picture, destination, inside)
    finally:
        picture.unlink(missing_ok=True)
    _tidy_up(folder, kind)
    return destination


def shrink(folder: Path) -> int:
    """Turn the plain databases among the copies into small files. Each is opened again and
    compared before the plain one leaves. Returns how many bytes were given back."""
    saved = 0
    for path in sorted(folder.glob("ispbench-*.db")) if folder.is_dir() else ():
        named = _named(path)
        if named is None or path.with_suffix(archive.SUFFIX).exists():
            continue
        small, again = path.with_suffix(archive.SUFFIX), path.with_suffix(".tmp")
        try:
            with closing(_open(path)) as conn:
                inside = archive.count(conn, made_at=format_utc(named[1]))
            archive.pack(path, small, inside)
            archive.unpack(small, again)
            if not _same(path, again):
                small.unlink(missing_ok=True)
                continue
            saved += path.stat().st_size - small.stat().st_size
            path.unlink()
        except sqlite3.Error, OSError, archive.BadArchiveError:
            continue  # a damaged one stays as it is: there may be something to save in it
        finally:
            with contextlib.suppress(OSError):
                again.unlink(missing_ok=True)
    return saved


def _same(one: Path, other: Path) -> bool:
    if one.stat().st_size != other.stat().st_size:
        return False
    with one.open("rb") as a, other.open("rb") as b:
        while chunk := a.read(1024 * 1024):
            if chunk != b.read(1024 * 1024):
                return False
    return True


def send(folder: Path, away: Path) -> Path | None:
    """The newest weekly copy to the other place the person chose, when it is there: a pen drive
    comes and goes. The same number of them stays there."""
    mine = [p for p in folder.glob(f"ispbench-{Kind.AUTO}-*{archive.SUFFIX}") if _named(p)]
    if not mine or not away.is_dir():
        return None
    newest = max(mine, key=lambda p: p.name)
    # Two computers may share the folder, and each one only clears away what is its own.
    whose = hashlib.sha256(platform.node().encode()).hexdigest()[:4]
    stamp = newest.stem.rpartition("-")[2]
    destination = away / f"ispbench-{whose}-{stamp}{archive.SUFFIX}"
    if destination.exists():
        return None
    temporary = destination.with_suffix(".tmp")
    try:
        shutil.copyfile(newest, temporary)
        temporary.replace(destination)
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
    ours = sorted(away.glob(f"ispbench-{whose}-*{archive.SUFFIX}"), reverse=True)
    for old in ours[KEEP:]:
        with contextlib.suppress(OSError):
            old.unlink()
    return destination


def size(folder: Path) -> int:
    """What the copies take of the disk."""
    return sum(p.stat().st_size for p in folder.iterdir() if _named(p)) if folder.is_dir() else 0


def make_if_due(db: Database, folder: Path, now: datetime | None = None) -> Path | None:
    """The weekly copy, when the last one is a week old. An empty database needs none, but a home
    drawn by hand does, even before the first measurement. One made by an update this week will
    do."""
    at = now or datetime.now(UTC)
    made = [named[1] for p in folder.iterdir() if (named := _named(p))] if folder.is_dir() else []
    has = archive.count(db.conn)
    if (made and at - max(made) < EVERY) or not (has.runs or has.plans):
        return None
    return make(db.conn, folder, Kind.AUTO, at)


def weekly(db: Database, away: str = "") -> None:
    """All there is to do about the copies once in a while."""
    folder = db.copies_folder
    make_if_due(db, folder)
    shrink(folder)
    if away:
        send(folder, Path(away))


def restore(db: Database, copy: Path, folder: Path, undo: Path | None = None) -> Path:
    """Put what a copy has in the place of what there is now. Returns the copy of what there was,
    made here unless ``undo`` is already it. Nothing changes when the copy is damaged or of a newer
    version."""
    with tempfile.TemporaryDirectory(prefix="ispbench-copy-") as room:
        if archive.is_archive(copy):
            opened = Path(room) / "copy.db"
            try:
                archive.unpack(copy, opened)
            except archive.BadArchiveError as exc:
                raise BadCopyError(str(exc)) from exc
            copy = opened
        try:
            with closing(_open(copy)) as source:
                source.execute("PRAGMA trusted_schema = OFF")
                if source.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise BadCopyError(tr("a cópia está danificada"))
                version = migrations.user_version(source)
                if 0 < version < migrations.BASE:
                    raise BadCopyError(str(migrations.SchemaTooOldError(version)))
                if not migrations.BASE <= version <= migrations.latest_version():
                    raise BadCopyError(tr("a cópia é de outra versão do app"))
                source.execute("SELECT count(*) FROM run, scenario WHERE 0")
                undo = undo or make(db.conn, folder, Kind.UNDO)
                source.backup(db.conn)
        except sqlite3.Error as exc:
            raise BadCopyError(tr("não deu para ler a cópia: {exc}").format(exc=exc)) from exc
    db.conn.execute("PRAGMA journal_mode = WAL")
    migrations.migrate(db.conn, backup_dir=None)
    db.forget()
    return undo
