"""Says when the window is busy, so that the calculations of the other threads wait: see
``ispbench.calm``."""

from __future__ import annotations

import contextlib
import sys
import threading
import time
from collections.abc import Iterator

from PySide6.QtCore import QAbstractEventDispatcher, QObject

from ispbench import calm

SLICE_S = 0.001
"""How often a calculation that waits looks again."""
SWITCH_S = SLICE_S if sys.platform == "win32" else 0.0002
"""How long a calculation may keep Python for itself once the window asks for it. The window lets go
of it at nearly every call to Qt or to the database, hundreds of times for a screen, and waits this
much each time. Windows counts such waits in whole milliseconds."""
LONGEST_S = 0.25
"""A window busy for longer than this is waiting for something, maybe for the calculation itself."""


class ScreenFirst(QObject):
    """The screen is busy while the event loop hands out what was asked of it, like drawing, and
    while the code of some click or timer is running.

    The loop tells the first, by ``awake`` and ``aboutToBlock``. Clicks and timers come after it
    says that it will rest, so for them each calculation looks at where the thread of the window
    is: in another place than a moment ago, it is working."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._since: float | None = None
        self._main = threading.main_thread().ident
        self._spot: object = None
        loop = QAbstractEventDispatcher.instance()
        if loop is not None:
            loop.awake.connect(self._awake)
            loop.aboutToBlock.connect(self._rest)
        self._before = sys.getswitchinterval()
        sys.setswitchinterval(SWITCH_S)
        calm.set_hold(self._hold)

    def _awake(self) -> None:
        if self._since is None:
            self._since = time.monotonic()

    def drawing(self) -> None:
        """A picture is about to be made: it is worth waiting for, whatever came before."""
        self._since = time.monotonic()

    def _rest(self) -> None:
        self._since = None

    def _hold(self) -> None:
        """Called by the other threads."""
        if threading.get_ident() == self._main:
            return
        began = time.monotonic()
        while True:
            now, since = time.monotonic(), self._since
            drawing = since is not None and now - since < LONGEST_S
            if not drawing and (not self._moved() or now - began > LONGEST_S):
                return
            time.sleep(SLICE_S)

    def _moved(self) -> bool:
        """Whether the thread of the window is in another line of some function since the last
        look. Waiting for an event, it stays in the line that started the loop."""
        frame = sys._current_frames().get(self._main or 0)
        spot = None if frame is None else (frame.f_code, frame.f_lasti)
        del frame  # it holds what the function holds, like a painter that has to end
        before, self._spot = self._spot, spot
        return spot != before

    def stop(self) -> None:
        calm.set_hold(None)
        sys.setswitchinterval(self._before)


_now: ScreenFirst | None = None


def start(parent: QObject | None = None) -> ScreenFirst:
    """One for the whole app."""
    global _now
    if _now is not None:
        _now.stop()
    _now = ScreenFirst(parent)
    return _now


def drawing() -> None:
    """To be said by who paints something large."""
    if _now is not None:
        _now.drawing()


@contextlib.contextmanager
def waiting() -> Iterator[None]:
    """The window itself waits for a calculation: it has to go on."""
    if _now is not None:
        _now._since = None
    yield


__all__ = ["ScreenFirst", "drawing", "start", "waiting"]
