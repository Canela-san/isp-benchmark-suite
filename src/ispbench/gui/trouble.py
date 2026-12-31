"""When something goes wrong inside the app: written to a file, told on the screen, and never in
silence. The rest of the app goes on: Qt survives an error in one click."""

from __future__ import annotations

import contextlib
import faulthandler
import logging
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import IO

from PySide6.QtCore import QMessageLogContext, QObject, QtMsgType, Signal, qInstallMessageHandler

from ispbench import __version__, paths

log = logging.getLogger("ispbench.gui")
NAME = "app.log"
CRASHES = "crash.log"
MOST_BYTES = 512 * 1024
QUIET_S = 20.0
"""The same error over and over, as in something that draws, is told once in a while."""

type Raised = tuple[type[BaseException], BaseException, TracebackType | None]


def without_name(text: str) -> str:
    """The home folder has the person's name in it, and this may be pasted in a public place."""
    home = str(Path.home())
    return text.replace(home, "~").replace(home.replace("\\", "/"), "~")


class Trouble(QObject):
    happened = Signal(str)
    """The details, ready to copy. It may come from another thread: Qt hands it over."""

    def __init__(self) -> None:
        super().__init__()
        self.last = ""
        self._told: dict[str, float] = {}
        self._crashes: IO[str] | None = None

    def start(self) -> None:
        folder = paths.log_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(folder / NAME, maxBytes=MOST_BYTES, backupCount=2,
                                          encoding="utf-8", delay=True)  # fmt: skip
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: "
                                                   "%(message)s"))  # fmt: skip
            handler.setLevel(logging.WARNING)
            logging.getLogger().addHandler(handler)
            # What kills the process at once, as in a driver: only this can write it down.
            self._crashes = (folder / CRASHES).open("a", encoding="utf-8")
            faulthandler.enable(self._crashes)
        except OSError:
            pass  # a full disk is no reason not to open
        sys.excepthook = lambda kind, error, trace: self.caught((kind, error, trace))
        threading.excepthook = lambda args: self.caught(
            (args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback)
        )
        qInstallMessageHandler(_from_qt)

    def stop(self) -> None:
        if self._crashes is not None:
            faulthandler.disable()
            self._crashes.close()
            self._crashes = None

    def caught(self, raised: Raised) -> None:
        kind, error, trace = raised
        if issubclass(kind, KeyboardInterrupt):
            return
        log.error("not handled", exc_info=raised)
        text = "".join(traceback.format_exception(kind, error, trace))
        with contextlib.suppress(OSError, ValueError, AttributeError):  # there may be no console
            sys.stderr.write(text)
        self.last = without_name(f"ISP Bench {__version__}\n{text}")
        frames = traceback.extract_tb(trace)
        where = (
            f"{kind.__name__} {frames[-1].filename}:{frames[-1].lineno}" if frames else str(kind)
        )
        now = time.monotonic()
        if now - self._told.get(where, -QUIET_S) >= QUIET_S:
            self._told[where] = now
            with contextlib.suppress(RuntimeError):  # the app is ending
                self.happened.emit(self.last)


def _from_qt(kind: QtMsgType, context: QMessageLogContext, text: str | None) -> None:
    level = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
             QtMsgType.QtWarningMsg: logging.WARNING}.get(kind, logging.ERROR)  # fmt: skip
    logging.getLogger("qt").log(level, "%s (%s)", text, context.category)


def tail(lines: int = 40) -> str:
    """The end of the file, for the diagnosis the person copies."""
    try:
        text = (paths.log_dir() / NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return without_name("\n".join(text.splitlines()[-lines:]))


__all__ = ["Trouble", "tail", "without_name"]
