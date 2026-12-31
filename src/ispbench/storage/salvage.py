"""Getting out of a damaged database whatever can still be read (docs/plano/13, 13.8).

SQLite survives a power cut, but not a disk that lies or a file cut in half. A damaged page only
takes the rows on it: each table is read from the start until it breaks, and then from the end, and
what comes out goes into a new database, whose rules refuse what is not whole.
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ispbench.storage.database import Database


@dataclass(slots=True)
class Rescued:
    runs: int = 0
    scenarios: int = 0
    plans: int = 0
    broken: list[str] = field(default_factory=list)
    """Tables with something that could not be read."""


def open_mark(path: Path) -> Path:
    """There while the app has the database open. Found when it opens, the last time did not end
    well: a power cut, or the process killed."""
    return path.with_name(path.name + ".open")


def is_whole(path: Path) -> bool:
    """A quick look at every page; a second or so for each 300 MB."""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            return bool(conn.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok")
    except sqlite3.OperationalError:
        return True  # in use, or not there: it says nothing about damage
    except sqlite3.DatabaseError:
        return False


def set_aside(path: Path, now: datetime | None = None) -> Path:
    """The damaged file with another name, and never erased: somebody else may do better."""
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    kept = path.with_name(f"{path.stem}-danificado-{stamp}{path.suffix}")
    path.rename(kept)
    for end in ("-wal", "-shm"):
        with contextlib.suppress(OSError):
            path.with_name(path.name + end).rename(kept.with_name(kept.name + end))
    return kept


def _keys(conn: sqlite3.Connection, table: str) -> list[str]:
    """What tells one row from another: its number or, in a table without it, its key."""
    try:
        conn.execute(f"SELECT rowid FROM {table} LIMIT 0")  # noqa: S608
    except sqlite3.OperationalError:
        info = [(r[5], r[1]) for r in conn.execute(f"PRAGMA table_info({table})") if r[5]]
        return [name for _, name in sorted(info)]
    return ["rowid"]


def _rows(conn: sqlite3.Connection, table: str, names: str, broken: list[str]
          ) -> Iterator[tuple[object, ...]]:  # fmt: skip
    """All there is; around a damaged piece, what is before and what is after it."""
    seen: set[tuple[object, ...]] = set()
    keys = _keys(conn, table)
    for way in ("ASC", "DESC"):
        order = ", ".join(f"{key} {way}" for key in keys)
        try:
            for row in conn.execute(
                f"SELECT {', '.join(keys)}, {names} FROM {table} ORDER BY {order}"  # noqa: S608
            ):
                which = row[: len(keys)]
                if which in seen:
                    return  # the two ends met
                seen.add(which)
                yield row[len(keys) :]
        except sqlite3.DatabaseError:
            if table not in broken:
                broken.append(table)
        else:
            return


def rescue(damaged: Path, destination: Path) -> Rescued:
    """Into ``destination``, that must not exist yet. Raises ``sqlite3.DatabaseError`` when not even
    the list of tables can be read."""
    found = Rescued()
    source = sqlite3.connect(f"{damaged.resolve().as_uri()}?mode=ro", uri=True)
    with closing(source), Database.open(destination) as db:
        there = {r[0] for r in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        conn = db.conn
        conn.execute("PRAGMA foreign_keys = OFF")
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY rowid"
        )]  # fmt: skip
        for table in tables:
            if table not in there:
                continue
            had = {r[1] for r in source.execute(f"PRAGMA table_info({table})")}
            columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})") if r[1] in had]
            names, marks = ", ".join(columns), ", ".join("?" * len(columns))
            conn.execute("BEGIN IMMEDIATE")
            for row in _rows(source, table, names, found.broken):
                with contextlib.suppress(sqlite3.IntegrityError):  # a value the page garbled
                    conn.execute(
                        f"INSERT OR IGNORE INTO {table} ({names}) VALUES ({marks})",  # noqa: S608
                        row,
                    )
            conn.execute("COMMIT")
        _drop_orphans(conn)
        conn.execute("PRAGMA foreign_keys = ON")
        found.runs, found.scenarios = db.runs.count(), db.scenarios.count()
        found.plans = len(db.plans.list())
    return found


def _drop_orphans(conn: sqlite3.Connection) -> None:
    """A row whose owner was on the damaged page. Without it, taking one may leave others alone."""
    while found := {(r[0], r[1]) for r in conn.execute("PRAGMA foreign_key_check") if r[1]}:
        conn.execute("BEGIN IMMEDIATE")
        for table, rowid in found:
            conn.execute(f"DELETE FROM {table} WHERE rowid = ?", (rowid,))  # noqa: S608
        conn.execute("COMMIT")


__all__ = ["Rescued", "is_whole", "open_mark", "rescue", "set_aside"]
