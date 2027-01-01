"""What a run tells while it goes on, for whoever did not start it (docs/adr/0026).

A campaign measures with no window, started by the system. So that the app can show it as it
happens, the process that holds the lock writes each event of the run in ``run.live``, beside the
lock, and whoever wants to follow reads the end of that file. It is a file and not a connection on
purpose: nobody has to be listening, whoever arrives late reads from the start, and a reader that
dies or is slow never disturbs the measurement.

``run.stop``, written by the app, asks for the run to end; what was measured until then is kept.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import IO, Any, Self

from ispbench.runner.lock import RunLock

FLUSH_S = 0.25
"""Many answers a second do not need one writing to the disk each."""
STOP_LOOK_S = 0.5
READ_BYTES = 1 << 18
"""At most this much of the story in one reading: an hour of it must not freeze the window."""
OFTEN = ("latency", "throughput", "signal")


def live_path(lock: Path) -> Path:
    return lock.with_name("run.live")


def stop_path(lock: Path) -> Path:
    return lock.with_name("run.stop")


class Broadcast:
    """Writes what the run tells. Following a run is a comfort: if the disk refuses, the run goes
    on without it."""

    def __init__(self, lock: RunLock, about: Mapping[str, Any]) -> None:
        self.key = lock.key
        self._about = dict(about)
        self._live, self._stop = live_path(lock.path), stop_path(lock.path)
        self._file: IO[str] | None = None
        self._flushed = 0.0
        self._over = threading.Event()

    def __enter__(self) -> Self:
        with contextlib.suppress(OSError):
            self._stop.unlink(missing_ok=True)
        try:
            self._file = self._live.open("w", encoding="utf-8", newline="\n")
        except OSError:
            return self
        self.tell({"event": "about", "key": self.key, **self._about})
        return self

    def tell(self, event: Mapping[str, Any]) -> None:
        if self._file is None:
            return
        kind, now = event.get("event"), time.monotonic()
        often = kind in OFTEN
        # The hour of the computer: whoever starts to follow in the middle knows how long ago.
        line = event if often else {**event, "at": time.time()}
        try:
            self._file.write(json.dumps(line, ensure_ascii=False) + "\n")
            if not often or now - self._flushed >= FLUSH_S:
                self._file.flush()
                self._flushed = now
        except OSError, ValueError:
            self._give_up()

    def when_asked_to_stop(self, stop: Callable[[], object]) -> None:
        """Calls ``stop``, from another thread, if the app asks for this run to end."""

        def watch() -> None:
            while not self._over.wait(STOP_LOOK_S):
                with contextlib.suppress(OSError):
                    if self._stop.read_text(encoding="utf-8").strip() == self.key:
                        self._stop.unlink(missing_ok=True)
                        with contextlib.suppress(RuntimeError):  # it ended by itself meanwhile
                            stop()
                        return

        threading.Thread(target=watch, name="ispbench-stop", daemon=True).start()

    def _give_up(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            with contextlib.suppress(OSError, ValueError):
                file.close()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._over.set()
        self._give_up()


@dataclass(slots=True)
class Heard:
    events: list[dict[str, Any]] = field(default_factory=list)
    over: bool = False
    """The run that was being followed ended, or its process died."""


class Listener:
    """Follows whichever run holds the lock, one after the other."""

    def __init__(self, lock: Path, *, not_by: str | None = None) -> None:
        """``not_by``: the app that is asking. The runs it started it already hears."""
        self._lock = RunLock(lock)
        self._not_by = not_by
        self.key: str | None = None
        self._at = 0

    def poll(self) -> Heard:
        """What was told since the last time."""
        holder = self._lock.standing()
        ours = holder is not None and self._not_by is not None and holder.get("by") == self._not_by
        key = None if holder is None or ours else str(holder.get("key"))
        if self.key is not None and key != self.key:
            last = Heard(self._read(), over=True)
            self.key, self._at = None, 0
            return last
        if self.key is None:
            self.key, self._at = key, 0
        return Heard(self._read() if self.key is not None else [])

    def again(self) -> list[dict[str, Any]]:
        """The story from the start, up to where it was read already."""
        until, told = self._at, []
        self._at = 0
        while self._at < until and (part := self._read(until)):
            told += part
        self._at = until
        return told

    def ask_to_stop(self) -> bool:
        if self.key is None:
            return False
        try:
            stop_path(self._lock.path).write_text(self.key, encoding="utf-8")
        except OSError:
            return False
        return True

    def _read(self, until: int | None = None) -> list[dict[str, Any]]:
        try:
            with live_path(self._lock.path).open("rb") as file:
                head = _parsed(file.readline())
                if head is None or head.get("key") != self.key:
                    return []  # of the run before, or already of the next one
                file.seek(self._at)
                size = READ_BYTES if until is None else min(READ_BYTES, until - self._at)
                block = file.read(size)
        except OSError:
            return []
        whole = block[: block.rfind(b"\n") + 1]  # the last line may still be on its way
        self._at += len(whole)
        return [event for line in whole.splitlines() if (event := _parsed(line)) is not None]


def _parsed(line: bytes) -> dict[str, Any] | None:
    try:
        found = json.loads(line)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def forget(lock: Path) -> None:
    """Nothing of the last run stays behind when the person erases everything."""
    for path in (live_path(lock), stop_path(lock)):
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


class Pace:
    """How far a run is, from what it tells. A test through two connections is two runs, one after
    the other, and counts as one thing."""

    def __init__(self, *, planned_s: float = 260.0, legs: int = 1) -> None:
        self.planned_s = planned_s
        self.legs = legs
        self.leg = 1
        self._begun = 0
        self.phase = "prepare"
        self._waited = 0.0
        self._waited_before = 0.0
        self._started = time.monotonic()

    def hear(self, event: Mapping[str, Any]) -> None:
        kind = event.get("event")
        if kind == "connection_started":
            self.legs = int(event.get("of") or self.legs)
            self._begun += 1
            self.leg = int(event.get("index") or self._begun)
            self._begin(event)
        elif kind == "run_started":
            self.planned_s = float(event.get("planned_s") or self.planned_s)
            self._begin(event)
        elif kind == "phase_started":
            self.phase = str(event.get("phase") or self.phase)
        elif kind == "waiting":
            self.phase = "waiting"
            self._waited = float(event.get("waited_s") or 0.0)

    def _begin(self, event: Mapping[str, Any]) -> None:
        told = event.get("at")
        ago = max(0.0, time.time() - float(told)) if told is not None else 0.0
        self._started = time.monotonic() - ago
        self._waited_before += self._waited
        self._waited, self.phase = 0.0, "prepare"

    @property
    def total_s(self) -> float:
        return self.planned_s * self.legs + self._waited_before + self._waited

    @property
    def elapsed_s(self) -> float:
        before = self.planned_s * (self.leg - 1) + self._waited_before
        most = self.planned_s + self._waited
        return before + min(most, time.monotonic() - self._started)

    @property
    def left_s(self) -> float:
        return max(0.0, self.total_s - self.elapsed_s)

    @property
    def part(self) -> float:
        """Never whole before the run itself says that it ended."""
        return min(0.98, self.elapsed_s / max(1.0, self.total_s))


__all__ = ["Broadcast", "Heard", "Listener", "Pace", "forget", "live_path", "stop_path"]
