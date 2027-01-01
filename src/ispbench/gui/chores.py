"""Files that take seconds to make or to read: done away from the window, one after the other, with
a connection of their own to the database. The window says that it began and how it ended, and is
free meanwhile."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, Signal

from ispbench.gui.away import Away
from ispbench.storage import Database

log = logging.getLogger(__name__)
STEP_S = 0.05
"""How often who waits for a drawing of the window looks whether the app is closing."""


@dataclass(slots=True)
class _Chore:
    work: Callable[[Database], Any]
    done: Callable[[Any], object]
    failed: Callable[[str], object]


@dataclass(slots=True)
class _Drawing:
    """Something that only the thread of the window may do."""

    draw: Callable[[], Any]
    ready: threading.Event
    made: Any = None
    error: Exception | None = None


class ClosingError(OSError):
    """The app is being closed: what was not ready stays undone."""


class Chores(QObject):
    _asked = Signal(object)

    def __init__(self, db_path: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._line: deque[_Chore] = deque()
        self._closing = False
        self._away: Away[_Chore, Any] = Away(db_path, self._do, self, name="chores")
        self._away.answered.connect(self._over)
        self._away.failed.connect(self._broke)
        self._asked.connect(self._draw)

    @property
    def busy(self) -> bool:
        return bool(self._line)

    def add[R](
        self, work: Callable[[Database], R], done: Callable[[R], object],
        failed: Callable[[str], object],
    ) -> None:  # fmt: skip
        """``work`` in the other thread; then ``done`` with what it gave, or ``failed`` with what
        to say, in the one of the window."""
        self._line.append(_Chore(work, done, failed))
        if len(self._line) == 1:
            self._away.ask(self._line[0])

    def on_window[R](self, draw: Callable[[], R]) -> R:
        """For the work to ask the window for a drawing: widgets and pictures of the screen belong
        to its thread. Short ones, each in its turn, so that the window goes on answering."""
        if threading.current_thread() is threading.main_thread():
            return draw()
        asked = _Drawing(draw, threading.Event())
        self._asked.emit(asked)
        while not asked.ready.wait(STEP_S):
            if self._closing:
                raise ClosingError
        if asked.error is not None:
            raise asked.error
        return asked.made  # type: ignore[no-any-return]

    def settle(self) -> None:
        """Until there is nothing left to do. For who cannot go on without it."""
        while self._line and not self._closing:
            QCoreApplication.processEvents()
            time.sleep(0.005)

    def close(self) -> None:
        """What is being written is finished; what was waiting its turn is not begun."""
        self._closing = True
        self._line.clear()
        self._away.close()

    # --- inside ---------------------------------------------------------------------------------

    @staticmethod
    def _do(db: Database, chore: _Chore) -> Any:
        try:
            return chore.work(db)
        except OSError, ValueError, ArithmeticError, LookupError:
            raise
        except Exception as exc:
            # The thread must not die of it: the next ones would wait forever.
            log.exception("a file was not made")
            raise ValueError(str(exc)) from exc

    @staticmethod
    def _draw(asked: _Drawing) -> None:
        try:
            asked.made = asked.draw()
        except Exception as exc:
            asked.error = exc
        asked.ready.set()

    def _next(self) -> _Chore | None:
        if self._closing or not self._line:
            return None
        chore = self._line.popleft()
        if self._line:
            self._away.ask(self._line[0])
        return chore

    def _over(self, found: object) -> None:
        if (chore := self._next()) is not None:
            chore.done(found)

    def _broke(self, text: str) -> None:
        if (chore := self._next()) is not None:
            chore.failed(text)


__all__ = ["Chores", "ClosingError"]
