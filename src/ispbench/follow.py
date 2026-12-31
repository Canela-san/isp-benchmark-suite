"""Following a game or a meeting while it lasts: one probe a second and nothing heavy, so as not to
be the one that spoils it. What happened is kept when it ends, and every minute until then."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any

from ispbench.analysis.sitting import WARM_S, Kind, Moment, packed, stumbles
from ispbench.domain import Session, new_id
from ispbench.domain.clock import utc_now
from ispbench.storage import Database

EVERY_S = 1.0
ANSWER_S = 0.95
KEEP_S = 60.0
SIGNAL_S = 5.0
MOST_S = 8 * 3600.0
SHORT_S = 30.0
"""Less than this and there was nothing to follow."""
OTHER = "1.1.1.1"


@dataclass(slots=True)
class World:
    """What it touches outside of itself, so the tests can hand it another."""

    echo: Callable[[str], Awaitable[float | None]]
    """How long an address took, in milliseconds; ``None`` without an answer."""
    router: str | None
    server: str
    server_name: str
    signal: Callable[[], float | None] = lambda: None
    traffic: Callable[[], int | None] = lambda: None
    """Bytes in and out of the network card since it was turned on."""
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep


@dataclass(slots=True)
class Follower:
    world: World
    kind: Kind
    on_event: Callable[[str, dict[str, Any]], object] = lambda *_: None
    moments: list[Moment] = field(default_factory=list)
    told: int = 0
    """Stumbles already told."""
    _last_end: float = -1.0

    async def run(self, stop: asyncio.Event, most_s: float = MOST_S,
                  keep: Callable[[], object] = lambda: None) -> None:  # fmt: skip
        world, began, kept = self.world, self.world.clock(), 0.0
        signal, looked = None, -SIGNAL_S
        before = world.traffic()
        while not stop.is_set():
            start = world.clock()
            at = start - began
            if at > most_s:
                break
            asked = [world.echo(world.server), world.echo(OTHER)]
            if world.router is not None:
                asked.append(world.echo(world.router))
            answers = await asyncio.gather(*asked)
            if at - looked >= SIGNAL_S:
                signal, looked = await asyncio.to_thread(world.signal), at
            now = world.traffic()
            size = now - before if now is not None and before is not None else 0
            before = now
            router = answers[2] if world.router is not None else None
            self.moments.append(Moment(
                round(at, 1), router, answers[0], answers[1], signal,
                max(0.0, size * 8 / 1e6 / EVERY_S),
            ))  # fmt: skip
            self._tell()
            if at - kept >= KEEP_S:
                kept = at
                keep()
            left = EVERY_S - (world.clock() - start)
            if left > 0:
                await world.sleep(left)
        keep()

    def _tell(self) -> None:
        last = self.moments[-1]
        self.on_event("tick", {"at": last.at, "server": last.server, "router": last.router,
                               "signal": last.signal, "mbps": round(last.mbps, 1)})  # fmt: skip
        if len(self.moments) < WARM_S:
            return
        # Only the last minutes: the older stumbles were already told.
        found = [s for s in stumbles(self.moments[-600:], self.kind)
                 if last.at - s.end > 3 and s.start > self._last_end]  # fmt: skip
        for each in found:
            self._last_end = each.end
            self.told += 1
            self.on_event("stumble", {"start": each.start, "end": each.end, "text": each.text,
                                      "why": str(each.why)})  # fmt: skip


async def follow(
    db: Database, scenario_id: str, world: World, kind: Kind, stop: asyncio.Event, *,
    title: str = "", most_s: float = MOST_S,
    on_event: Callable[[str, dict[str, Any]], object] = lambda *_: None,
) -> Session | None:  # fmt: skip
    """Until ``stop``, or for ``most_s``. ``None`` when it was too short to keep."""
    now = utc_now()
    made = Session(id=new_id(), scenario_id=scenario_id, kind=str(kind), title=title,
                   started_at=now, created_at=now)  # fmt: skip
    follower = Follower(world, kind, on_event)

    def keep() -> None:
        nonlocal made
        if follower.moments and follower.moments[-1].at >= SHORT_S:
            data = packed(follower.moments, kind, world.server_name)
            made = replace(made, ended_at=utc_now(), data=data)
            db.sessions.save(made)

    db.sessions.save(made)  # so that a campaign knows, and leaves the speed test out
    await follower.run(stop, most_s, keep)
    if made.data:
        return made
    db.sessions.delete(made.id)
    return None


__all__ = ["OTHER", "Follower", "World", "follow"]
