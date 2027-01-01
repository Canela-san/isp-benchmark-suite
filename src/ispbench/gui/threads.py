"""Starting a thread from the window.

What a thread uses, it holds: the page that asked, the context of the app. If the window is closed
or made again meanwhile (another theme, another language), the thread is the last to let go of
them, and Qt objects destroyed outside the thread of the window bring the whole program down. So
what each thread holds is also held here, and let go here, in the thread of the window."""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, QObject, QTimer

LOOK_MS = 500


class _Keeper(QObject):
    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self.held: list[tuple[threading.Thread, Callable[[], object]]] = []
        self._timer = QTimer(self, interval=LOOK_MS)
        self._timer.timeout.connect(self.let_go)

    def keep(self, thread: threading.Thread, work: Callable[[], object]) -> None:
        self.held.append((thread, work))
        if not self._timer.isActive():  # starting it again would put off its time, maybe forever
            self._timer.start()

    def let_go(self) -> None:
        self.held = [(thread, work) for thread, work in self.held if thread.is_alive()]
        if not self.held:
            self._timer.stop()


_keeper: _Keeper | None = None


def start(work: Callable[[], object], name: str) -> threading.Thread:
    """``work`` in a thread of its own. It speaks to the window only by signals."""
    global _keeper
    app = QCoreApplication.instance()
    if app is not None and _keeper is None:
        _keeper = _Keeper(app)
        _keeper.destroyed.connect(_forget)
    thread = threading.Thread(target=work, name=f"ispbench-{name}", daemon=True)
    if _keeper is not None:
        _keeper.keep(thread, work)
    thread.start()
    return thread


def _forget() -> None:
    global _keeper
    _keeper = None


__all__ = ["start"]
