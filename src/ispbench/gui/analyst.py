"""The analysis away from the screen: another thread reads the runs, with a connection of its own,
and works out the answers. While it does, the window keeps following the mouse; an answer to a
question that already changed is thrown away (docs/plano/12, 12.12)."""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from collections.abc import Callable
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ispbench.explore import Board, Table, load
from ispbench.explore.answer import Answer, answer
from ispbench.explore.table import speed_samples
from ispbench.gui import screen_first
from ispbench.storage import Database

log = logging.getLogger(__name__)
Question = Board | Callable[[Table], Board]
"""A panel, or how to make one from the runs there are."""


class Analyst(QObject):
    answered = Signal(object)
    """An ``Answer``, always of the last question."""
    failed = Signal(str)
    _done = Signal(int, object)
    _broke = Signal(int, str)

    def __init__(self, db_path: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.db_path = db_path
        self._wake = threading.Condition()
        self._question: Question | None = None
        self._number = 0
        """Of the last question asked."""
        self._closing = False
        self._idle = threading.Event()
        self._idle.set()
        self._thread: threading.Thread | None = None
        self._done.connect(self._deliver)
        self._broke.connect(self._complain)

    def ask(self, question: Question) -> None:
        with self._wake:
            if self._closing:
                return
            self._number += 1
            self._question = question
            self._idle.clear()
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._work, name="ispbench-analysis", daemon=True
                )
                self._thread.start()
            self._wake.notify()

    @property
    def busy(self) -> bool:
        return not self._idle.is_set()

    def wait(self, timeout_s: float = 20.0) -> bool:
        """Until the thread has nothing to do. The answer still has to be delivered by the event
        loop of the window."""
        with screen_first.waiting():
            return self._idle.wait(timeout_s)

    def close(self) -> None:
        with self._wake:
            self._closing = True
            self._question = None
            self._wake.notify()
        if self._thread is not None:
            self._thread.join(timeout=10)

    # --- the thread -----------------------------------------------------------------------------

    def _work(self) -> None:
        db: Database | None = None
        table: Table | None = None
        version = -1
        while True:
            with self._wake:
                while self._question is None and not self._closing:
                    self._idle.set()
                    self._wake.wait()
                if self._closing:
                    break
                question, number = self._question, self._number
                self._question = None
            assert question is not None  # noqa: S101 - for the type checker
            try:
                if db is None:
                    db = Database.open(self.db_path)
                # The number changes with every write of another connection: the window's, the
                # command line's, the campaigns'.
                now = int(db.conn.execute("PRAGMA data_version").fetchone()[0])
                if table is None or now != version:
                    table, version = load(db), now
                board = question if isinstance(question, Board) else question(table)
                found = answer(table, board, samples=partial(speed_samples, db))
            except (sqlite3.Error, OSError, ValueError, ArithmeticError, LookupError) as exc:
                log.exception("the analysis failed")
                table = None
                self._broke.emit(number, str(exc))
                continue
            self._done.emit(number, found)
        if db is not None:
            with contextlib.suppress(sqlite3.Error):
                db.close()
        self._idle.set()

    # --- back in the window ---------------------------------------------------------------------

    def _deliver(self, number: int, found: Answer) -> None:
        if number == self._number and not self._closing:
            self.answered.emit(found)

    def _complain(self, number: int, text: str) -> None:
        if number == self._number and not self._closing:
            self.failed.emit(text)


__all__ = ["Analyst", "Question"]
