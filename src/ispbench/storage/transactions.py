"""Explicit transactions on autocommit connections."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """``BEGIN IMMEDIATE`` ... ``COMMIT``, or ``ROLLBACK`` on any error.

    IMMEDIATE takes the write lock at the start, so a second writer waits (``busy_timeout``)
    instead of failing halfway through.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")  # it may fail too, and a transaction left open stops every other
    except BaseException:
        if conn.in_transaction:  # with the disk full, SQLite may have undone it already
            conn.execute("ROLLBACK")
        raise
