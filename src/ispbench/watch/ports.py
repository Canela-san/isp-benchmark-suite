"""The speed each cable port agreed on, look after look, and when it went down.

A gigabit needs the four pairs of wires of the cable; 100 Mbps needs two. When a pair loses contact,
the card and the router settle for less, and nothing tells the person: the internet just gets ten
times slower. Nothing here touches the system, so the tests go through a night in an instant.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

HOLD_S = 6.0
"""Two ends agreeing on a speed go through no contact and the lower ones. Only what lasts counts."""
BLINK_S = 60.0
"""Without contact for longer than this, somebody pulled the plug: that is not a bad cable."""


@dataclass(frozen=True, slots=True)
class Dropped:
    """The port stayed at a lower speed since ``at``."""

    port: str
    at: float
    before: float
    after: float


@dataclass(frozen=True, slots=True)
class Blinked:
    """No contact from ``at`` to ``until``, and then the cable was back by itself."""

    port: str
    at: float
    until: float
    before: float


@dataclass(frozen=True, slots=True)
class Recovered:
    """The port is no longer at the lower speed it had: it is back, or the plug was pulled."""

    port: str
    at: float


PortEvent = Dropped | Blinked | Recovered


@dataclass(slots=True)
class _Port:
    best: float
    """What it goes by when it is well."""
    now: float
    since: float
    """When it started to say what it says now."""
    settled: float
    """The last speed that lasted."""
    down: bool = False


class PortWatch:
    def __init__(self, best: float = 0.0) -> None:
        self.best = best
        """The most a port of this computer already did here: starting at less is a drop too."""
        self._ports: dict[str, _Port] = {}

    def feed(self, now: float, speeds: Mapping[str, float]) -> list[PortEvent]:
        events: list[PortEvent] = []
        for name, speed in speeds.items():
            port = self._ports.get(name)
            if port is None:
                self._ports[name] = _Port(self.best, speed, now, 0.0)
                continue
            if speed != port.now:
                if port.now == 0 and speed == port.settled and not port.down:
                    events.append(Blinked(name, port.since, now, speed))
                port.now, port.since = speed, now
            if port.now and port.now != port.settled and now - port.since >= HOLD_S:
                events += self._settle(name, port)
            elif not port.now and port.settled and now - port.since > BLINK_S:
                if port.down:
                    events.append(Recovered(name, port.since))
                port.settled, port.down = 0.0, False  # unplugged: it starts again when it is back
        return events

    def _settle(self, name: str, port: _Port) -> list[PortEvent]:
        port.settled = port.now
        if port.now < port.best:
            if port.down:
                return []
            port.down = True
            return [Dropped(name, port.since, port.best, port.now)]
        port.best = port.now
        if port.down:
            port.down = False
            return [Recovered(name, port.since)]
        return []

    def forget(self) -> None:
        """The computer slept: to save energy, ports go to the lowest speed meanwhile."""
        self._ports = {n: _Port(p.best, -1.0, 0.0, 0.0, p.down) for n, p in self._ports.items()}


__all__ = ["Blinked", "Dropped", "PortEvent", "PortWatch", "Recovered"]
