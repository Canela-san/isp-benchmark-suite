"""The screen comes first (docs/adr/0022).

Python runs one thread at a time. While a map or an analysis is being worked out, every stroke of a
drawing would wait for its turn, and a picture that takes 17 ms would take 270. So the long
calculations stop for a moment at each step while the window has something to do: ``breathe`` in
their loops is all they need, and it costs nothing in the command line, where nobody set it."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Iterator

_hold: Callable[[], None] | None = None


def breathe() -> None:
    """Let the screen go first. To be called every millisecond or two of work."""
    if _hold is not None:
        _hold()


def unhurried[T](items: Iterable[T], every: int = 128) -> Iterator[T]:
    """The same items, stopping to ``breathe`` at each ``every`` of them."""
    for place, item in enumerate(items):
        if place % every == 0:
            breathe()
        yield item


def set_hold(hold: Callable[[], None] | None) -> None:
    """What waits while the screen is busy; ``None`` for nothing at all."""
    global _hold
    _hold = hold


def on_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


__all__ = ["breathe", "on_main_thread", "set_hold", "unhurried"]
