"""What the first click of each screen would wait for, done before it, while nobody is waiting: the
modules that were not read yet, the screens that were not made and the runs that were not loaded.
A little at a time, and never while the person moves the mouse or something is being measured."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtGui import QCursor, QGuiApplication

from ispbench import reading
from ispbench.measured import warm_up

if TYPE_CHECKING:
    from ispbench.gui.main_window import MainWindow

START_MS = 400
SLICE_S = 0.008
"""How long it works each time: half of the time between two frames."""
GAP_MS = 16
LATER_MS = 250
"""When somebody is using the window, or a measurement is going on."""
ORDER = ("map", "history", "campaigns", "compare", "isps", "settings", "lan", "tools", "outages",
         "scenarios", "sitting")  # fmt: skip


class Warm(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        self._steps: Iterator[object] | None = self._work()
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._next)
        self._mouse = QPoint()
        self.then: Callable[[], object] = lambda: None
        window.ctx.closing.connect(self.stop)

    def start(self) -> None:
        self._timer.start(START_MS)

    def stop(self) -> None:
        self._timer.stop()
        self._steps = None

    @property
    def done(self) -> bool:
        return self._steps is None

    def _work(self) -> Iterator[object]:
        yield from reading.rest(all_of_it=True)
        for key in ORDER:
            self._window.make(key)
            yield key
        yield from warm_up(self._window.ctx.db)

    def _in_use(self) -> bool:
        mouse, before = QCursor.pos(), self._mouse
        self._mouse = mouse
        ctx = self._window.ctx
        return (
            mouse != before
            or QGuiApplication.mouseButtons().value != 0
            or ctx.measuring()
            or ctx.going.on
        )

    def _next(self) -> None:
        if self._steps is None:
            return
        if self._in_use():
            self._timer.start(LATER_MS)
            return
        until = time.perf_counter() + SLICE_S
        for _ in self._steps:
            if time.perf_counter() >= until:
                self._timer.start(GAP_MS)
                return
        self._steps = None
        self.then()

    def all_at_once(self) -> None:
        """For the tests."""
        for _ in self._steps or ():
            pass
        self._steps = None


__all__ = ["Warm"]
