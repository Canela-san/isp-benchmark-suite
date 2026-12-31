"""Work away from the screen: one thread, with a connection of its own to the database, answers the
last question asked. An answer to a question that already changed is thrown away."""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ispbench.gui import screen_first
from ispbench.storage import Database

log = logging.getLogger(__name__)


class Away[Q, A](QObject):
    answered = Signal(object)
    failed = Signal(str)
    _done = Signal(int, object)
    _broke = Signal(int, str)

    def __init__(
        self, db_path: Path, answer: Callable[[Database, Q], A], parent: QObject | None = None,
        *, name: str = "ispbench-away",
    ) -> None:  # fmt: skip
        super().__init__(parent)
        self.db_path = db_path
        self._answer = answer
        self._name = name
        self._wake = threading.Condition()
        self._question: Q | None = None
        self._number = 0
        self._closing = False
        self._idle = threading.Event()
        self._idle.set()
        self._thread: threading.Thread | None = None
        self._done.connect(self._deliver)
        self._broke.connect(self._complain)

    def ask(self, question: Q) -> None:
        with self._wake:
            if self._closing:
                return
            self._number += 1
            self._question = question
            self._idle.clear()
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name=self._name, daemon=True)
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

    def _work(self) -> None:
        db: Database | None = None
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
                found = self._answer(db, question)
            except (sqlite3.Error, OSError, ValueError, ArithmeticError, LookupError) as exc:
                log.exception("the question was not answered")
                self._broke.emit(number, str(exc))
                continue
            self._done.emit(number, found)
        if db is not None:
            with contextlib.suppress(sqlite3.Error):
                db.close()
        self._idle.set()

    def _deliver(self, number: int, found: A) -> None:
        if number == self._number and not self._closing:
            self.answered.emit(found)

    def _complain(self, number: int, text: str) -> None:
        if number == self._number and not self._closing:
            self.failed.emit(text)


__all__ = ["Away"]
