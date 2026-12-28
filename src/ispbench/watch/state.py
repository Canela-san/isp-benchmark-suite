"""What the watch is seeing now, in a small file: the window reads it every few seconds, and a
watch that starts again learns from it until when the last one looked. The database only hears of
what is worth keeping."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from enum import StrEnum
from pathlib import Path

from ispbench import paths

FRESH_S = 100.0
"""Written every 30 seconds: older than this, nobody is watching."""


class Status(StrEnum):
    OK = "ok"
    DOWN = "down"
    ELSEWHERE = "elsewhere"
    """On a network that is not the one of the scenario, or on none."""


@dataclass(frozen=True, slots=True)
class State:
    status: Status
    seen_at: float
    """Seconds since 1970, like every time here."""
    since: float | None = None
    """When this stretch of watching started."""
    scenario_id: str | None = None
    span_id: str | None = None
    down_since: float | None = None
    place: str | None = None
    summary_on: str | None = None
    """The local date of the last daily summary."""
    pid: int = 0

    def alive(self, now: float) -> bool:
        return -FRESH_S < now - self.seen_at < FRESH_S


def read(path: Path | None = None) -> State | None:
    try:
        data = json.loads((path or paths.watch_state_path()).read_text(encoding="utf-8"))
        known = {f.name for f in fields(State)}
        found = {k: v for k, v in data.items() if k in known}
        return State(**{**found, "status": Status(found["status"]),
                        "seen_at": float(found["seen_at"])})  # fmt: skip
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        return None


def write(state: State, path: Path | None = None) -> None:
    target = path or paths.watch_state_path()
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({**asdict(state), "pid": os.getpid()}), encoding="utf-8")
    temporary.replace(target)
