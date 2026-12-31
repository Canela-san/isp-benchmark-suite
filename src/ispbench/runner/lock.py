"""One run at a time on this computer (docs/plano/05-arquitetura.md, 5.2, rule 4).

The lock is an operating-system lock on a file (``flock`` on Linux, ``msvcrt.locking`` on Windows):
when the process dies, the system releases it, so an abandoned lock cannot block the next run.
The file also says who holds it, for the message the second run shows.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from types import TracebackType
from typing import IO, Self

from ispbench import paths
from ispbench.domain.clock import utc_now
from ispbench.i18n import tr


class RunInProgressError(RuntimeError):
    def __init__(self, holder: dict[str, object]) -> None:
        self.holder = holder
        pid = holder.get("pid", "?")
        since = holder.get("started_at", "?")
        super().__init__(
            tr("já há uma medição em andamento (processo {pid}, desde {since})").format(
                pid=pid, since=since
            )
        )


if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: IO[str]) -> bool:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[str]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle: IO[str]) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: IO[str]) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class RunLock:
    """``with RunLock(): ...``. ``wait_s`` waits in line for the current run to end."""

    def __init__(self, path: Path | None = None, *, wait_s: float = 0.0) -> None:
        self.path = path or paths.data_dir() / "run.lock"
        self.wait_s = wait_s
        self._handle: IO[str] | None = None

    def holder(self) -> dict[str, object]:
        try:
            # Byte 0 is locked (and unreadable on Windows); the details start at byte 1.
            with self.path.open("rb") as handle:
                handle.seek(1)
                data = json.loads(handle.read().decode("utf-8") or "{}")
        except OSError, ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+", encoding="utf-8")
        deadline = time.monotonic() + self.wait_s
        while not _try_lock(handle):
            if time.monotonic() >= deadline:
                handle.close()
                raise RunInProgressError(self.holder())
            time.sleep(1.0)
        # Byte 0 is the locked byte on Windows; the details follow it.
        handle.seek(0)
        handle.truncate()
        handle.write(" " + json.dumps({"pid": os.getpid(), "started_at": utc_now()}))
        handle.flush()
        self._handle = handle

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            self._handle.seek(0)
            self._handle.truncate()
            self._handle.flush()
            _unlock(self._handle)
        finally:
            self._handle.close()
            self._handle = None

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()
