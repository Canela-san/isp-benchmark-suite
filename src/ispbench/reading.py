"""Reading the modules that were left for when they are needed (see ``ispbench.__init__``).

What was not read yet comes from the disk at the moment of its first use. That makes the first
click of a screen slower, and it breaks when the app is updated while it is open: its files are
then others. So the window reads the rest when it has nothing else to do, and a scheduled run
reads everything before it measures."""

from __future__ import annotations

import importlib
import pkgutil
import sys
from collections.abc import Iterator
from types import LazyImportType

import ispbench

OTHER_PROGRAM = ("ispbench.cli", "ispbench.__main__")
"""The terminal: the window starts it, and never uses its modules."""


def _asked() -> Iterator[str]:
    """What the modules already here ask for and was not read: one import at each step."""
    given_up: set[tuple[str, str]] = set()
    found = True
    while found:
        found = False
        for name, module in list(sys.modules.items()):
            if not name.startswith("ispbench"):
                continue
            for key, value in list(vars(module).items()):
                if type(value) is not LazyImportType or (name, key) in given_up:
                    continue
                found = True
                try:
                    getattr(module, key)
                except ImportError:  # of another system: whoever uses it knows
                    given_up.add((name, key))
                yield f"{name}.{key}"


def _of_the_app() -> Iterator[str]:
    """Every module of the app, even the ones that only a function asks for."""
    for found in pkgutil.walk_packages(ispbench.__path__, "ispbench.", onerror=lambda _: None):
        if found.name.startswith(OTHER_PROGRAM) or found.name in sys.modules:
            continue
        try:
            importlib.import_module(found.name)
        except ImportError, AssertionError:  # of another system: it says so at the top
            continue
        yield found.name


def rest(*, all_of_it: bool = False) -> Iterator[str]:
    """Reads a little at each step, and says what. At the end, what the modules already here use
    is in memory; ``all_of_it``: and every module of the window too."""
    yield from _asked()
    if all_of_it:
        yield from _of_the_app()
        yield from _asked()


def everything() -> None:
    for _ in rest():
        pass


__all__ = ["everything", "rest"]
