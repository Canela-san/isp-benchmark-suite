"""The connections this computer is on right now, read off the main thread."""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from ispbench.detect import Provider
from ispbench.netinfo import NetContext

LOOK_MS = 15_000
"""A cable plugged in now is noticed now: how often the screens that depend on it look again."""
Reader = Callable[[], list[NetContext]]
Asker = Callable[[NetContext | None, bool], Provider]


class Connected(QObject):
    """``now``: one context for each connection that is on, the one the system prefers first."""

    changed = Signal()
    looked = Signal()
    """``now`` was read again, the same or not."""
    provider_found = Signal(object)
    _read = Signal(object)
    _asked = Signal(object)

    def __init__(self, read: Reader, ask: Asker) -> None:
        super().__init__()
        self._reader = read
        self._asker = ask
        self._busy = False
        self.now: list[NetContext] | None = None
        """``None`` until the first answer."""
        self._closed = False
        self._read.connect(self._answered)
        self._asked.connect(self._provided)

    def close(self) -> None:
        """An answer still on its way is for nobody: the database of the screens is closed."""
        self._closed = True

    def look(self) -> None:
        """Read again; ``changed`` when something is different."""
        if self._busy:
            return
        self._busy = True

        def work() -> None:
            try:
                found = [c for c in self._reader() if c.connected]
            except Exception:  # what the system refuses to tell must not stop the app
                found = []
            with contextlib.suppress(RuntimeError):  # the app closed before the answer
                self._read.emit(found)

        threading.Thread(target=work, name="ispbench-connections", daemon=True).start()

    def _answered(self, found: list[NetContext]) -> None:
        self._busy = False
        if self._closed:
            return
        before = None if self.now is None else [c.signature() for c in self.now]
        self.now = found  # the signal of the Wi-Fi is always a little different
        if before != [c.signature() for c in found]:
            self.changed.emit()
        self.looked.emit()

    def ask_provider(self, *, ask_internet: bool) -> None:
        """The router and the ISP of the preferred connection, in ``provider_found``."""
        context = self.now[0] if self.now else None

        def work() -> None:
            try:
                found = self._asker(context, ask_internet)
            except Exception:  # only a help to fill in a form
                found = Provider()
            with contextlib.suppress(RuntimeError):
                self._asked.emit(found)

        threading.Thread(target=work, name="ispbench-provider", daemon=True).start()

    def _provided(self, found: Provider) -> None:
        if not self._closed:
            self.provider_found.emit(found)


__all__ = ["LOOK_MS", "Connected"]
