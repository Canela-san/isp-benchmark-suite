"""Thousands of rows in a single answer.

SQLite lets go of the interpreter at every row it gives. With another thread of the app working, the
one of the window has to wait for it again each time, and a list that takes 50 ms to read was
stopping the screen for a second or more. Asked for as one text, it is let go only once.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence


def lines(
    conn: sqlite3.Connection, line: str, rest: str, params: Sequence[object] = ()
) -> list[str]:
    """One text for each row of ``SELECT … rest``, in its order. ``line`` is the SQL of the text: a
    ``json_array`` of the columns, or anything else with no line break in it. JSON never has one,
    and gives back every number exactly as it was."""
    found = conn.execute(
        f"SELECT group_concat(line, char(10)) FROM (SELECT {line} AS line {rest})",  # noqa: S608
        params,
    ).fetchone()[0]
    return found.split("\n") if found else []


__all__ = ["lines"]
