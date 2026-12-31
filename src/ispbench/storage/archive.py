"""The ``.ispbackup`` file: a whole database in one small file (docs/plano/04-dados.md, 4.10).

First a frame that zstd skips, with a line of JSON saying what is inside, so a list of copies does
not open each of them. Then the SQLite database, compressed with zstd. Any ``zstd -d`` followed by
any SQLite opens it: what a person measured never depends on this app being around.
"""

from __future__ import annotations

import json
import sqlite3
import struct
from collections.abc import Callable, Mapping
from compression import zstd
from contextlib import closing
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from ispbench.i18n import tr

SUFFIX = ".ispbackup"
FORMAT = 1
MOST_BYTES = 4 * 1024**3
"""Of a database out of its file. Ten years of a measurement every half hour take less."""
SQLITE_HEADER = b"SQLite format 3\x00"
_SKIP = struct.Struct("<II")
_SKIP_MAGIC = 0x184D2A50
_FRAME_MAGIC = b"\x28\xb5\x2f\xfd"
_MOST_HEADER = 256 * 1024
_CHUNK = 1024 * 1024
_OPTIONS: Mapping[int, int] = {
    zstd.CompressionParameter.compression_level: 10,
    zstd.CompressionParameter.enable_long_distance_matching: 1,
    zstd.CompressionParameter.window_log: 25,  # 32 MB, also what opening it takes of memory
    zstd.CompressionParameter.checksum_flag: 1,
}


class BadArchiveError(ValueError):
    """The file is not a backup, or it is damaged."""


@dataclass(frozen=True, slots=True)
class Inside:
    """What the file says it has. Only for lists: whoever opens it counts again."""

    made_at: str = ""
    app_version: str = ""
    schema: int = 0
    scenarios: int = 0
    runs: int = 0
    plans: int = 0
    last_run_at: str | None = None
    config: str = ""
    """The choices of the person (``config.toml``), when they went along."""


def count(conn: sqlite3.Connection, **more: Any) -> Inside:
    """What a database has. It may be of an older version, with fewer tables."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    columns = {row[1] for row in conn.execute("PRAGMA table_info(run)")}
    kept = "WHERE deleted_at IS NULL" if "deleted_at" in columns else ""
    runs, last = conn.execute(
        f"SELECT count(*), max(started_at) FROM run {kept}"  # noqa: S608 - fixed text
    ).fetchone()
    scenarios = conn.execute("SELECT count(*) FROM scenario").fetchone()[0]
    plans = 0
    if "floor_plan" in tables:
        plans = conn.execute("SELECT count(*) FROM floor_plan").fetchone()[0]
    schema = int(conn.execute("PRAGMA user_version").fetchone()[0])
    return Inside(schema=schema, scenarios=scenarios, runs=runs, plans=plans, last_run_at=last,
                  **more)  # fmt: skip


def snapshot(conn: sqlite3.Connection, destination: Path) -> None:
    """The database as it is now, without the empty room in it, even with someone writing."""
    destination.unlink(missing_ok=True)
    conn.execute("VACUUM INTO ?", (str(destination),))


def pack(database: Path, destination: Path, inside: Inside,
         on_progress: Callable[[float], object] = lambda _: None) -> None:  # fmt: skip
    """It only gets its name when it is whole."""
    said = {k: v for k, v in asdict(inside).items() if v not in ("", None)}
    head = json.dumps({"format": FORMAT, **said}, ensure_ascii=False).encode()
    if len(head) > _MOST_HEADER:
        raise ValueError(tr("cabeçalho grande demais"))
    size, done = max(1, database.stat().st_size), 0
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        with database.open("rb") as source, temporary.open("wb") as raw:
            raw.write(_SKIP.pack(_SKIP_MAGIC, len(head)) + head)
            with zstd.ZstdFile(raw, "wb", options=_OPTIONS) as packed:
                while chunk := source.read(_CHUNK):
                    packed.write(chunk)
                    done += len(chunk)
                    on_progress(done / size)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def is_archive(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            start = handle.read(_SKIP.size)
    except OSError:
        return False
    skip = len(start) == _SKIP.size and _SKIP.unpack(start)[0] == _SKIP_MAGIC
    return skip or start[:4] == _FRAME_MAGIC


def peek(path: Path) -> Inside | None:
    """What the file says of itself; ``None`` when it says nothing this version understands."""
    try:
        with path.open("rb") as handle:
            start = handle.read(_SKIP.size)
            if len(start) < _SKIP.size:
                return None
            magic, size = _SKIP.unpack(start)
            if magic != _SKIP_MAGIC or size > _MOST_HEADER:
                return None
            said = json.loads(handle.read(size))
    except OSError, ValueError:
        return None
    if not isinstance(said, dict) or said.get("format") != FORMAT:
        return None
    kinds = {"schema": int, "scenarios": int, "runs": int, "plans": int}
    known = {
        f.name: said[f.name] for f in fields(Inside)
        if isinstance(said.get(f.name), kinds.get(f.name, str))
    }  # fmt: skip
    return Inside(**known)


def unpack(path: Path, destination: Path, most: int = MOST_BYTES,
           on_progress: Callable[[float], object] = lambda _: None) -> None:  # fmt: skip
    """The database out of the file. A few bytes may open into gigabytes, so it stops at
    ``most``, and whatever is not a database is refused at its first bytes."""
    size, done = max(1, path.stat().st_size), 0
    try:
        with path.open("rb") as raw, zstd.ZstdFile(raw) as packed, destination.open("wb") as out:
            while chunk := packed.read(_CHUNK):
                if done == 0 and not chunk.startswith(SQLITE_HEADER):
                    raise BadArchiveError(tr("não há um banco de dados do ISP Bench no arquivo"))
                done += len(chunk)
                if done > most:
                    raise BadArchiveError(tr("o arquivo é grande demais para ser um backup"))
                out.write(chunk)
                on_progress(min(1.0, raw.tell() / size))
    except (zstd.ZstdError, EOFError) as exc:
        raise BadArchiveError(tr("o arquivo está danificado ou incompleto")) from exc
    if done == 0:
        raise BadArchiveError(tr("o arquivo está vazio"))


def check(database: Path) -> None:
    """Whether what came out is whole."""
    try:
        with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA trusted_schema = OFF")
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise BadArchiveError(tr("o arquivo está danificado"))
    except sqlite3.Error as exc:
        raise BadArchiveError(tr("o arquivo está danificado: {exc}").format(exc=exc)) from exc


__all__ = ["MOST_BYTES", "SUFFIX", "BadArchiveError", "Inside", "check", "count", "is_archive",
           "pack", "peek", "snapshot", "unpack"]  # fmt: skip
