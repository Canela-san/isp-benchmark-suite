"""From one probe a second to outages: when each started and ended, and on which side it was.

Nothing here touches the network, the clock or the database: a week goes by in a second in the
tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ispbench.domain import Place

LOST_IN_A_ROW = 4
"""The first may be bad luck and each goes to another server; from the second on, all of them are
asked at once. Four seconds without anyone answering is an outage."""
GAP_S = 10.0
"""Between two looks. More than this and the computer was asleep: nothing is known of that time."""
SETTLE_S = 60.0
"""Just awake, or just started, the computer takes a while to get back on its network."""


@dataclass(frozen=True, slots=True)
class Look:
    """One second of the watch."""

    at: float
    """Seconds since 1970, by the clock on the wall."""
    internet: bool
    gateway: bool | None = None
    """``None``: there was no router to ask."""
    connected: bool = True
    """Whether the computer was on some network."""


@dataclass(frozen=True, slots=True)
class WentDown:
    at: float
    place: Place


@dataclass(frozen=True, slots=True)
class CameBack:
    at: float
    since: float
    place: Place


@dataclass(frozen=True, slots=True)
class Slept:
    """The computer was asleep or off from ``since`` to ``at``."""

    since: float
    at: float


@dataclass(frozen=True, slots=True)
class NeverMind:
    """The outage from ``since`` was the computer leaving the network, on its way to sleep."""

    since: float


Event = WentDown | CameBack | NeverMind | Slept


@dataclass(slots=True)
class _Lost:
    """The seconds without an answer, counted: an outage may last for days."""

    looks: int = 0
    offline: int = 0
    asked: int = 0
    """How many times there was a router to ask, and how many it answered."""
    answered: int = 0
    last_offline: bool = False

    def add(self, look: Look) -> None:
        self.looks += 1
        self.last_offline = not look.connected
        self.offline += not look.connected
        if look.connected and look.gateway is not None:
            self.asked += 1
            self.answered += look.gateway


@dataclass(slots=True)
class Detector:
    router_talks: bool = False
    """It answered at least once. A router that never does says nothing by staying silent."""
    down_since: float | None = None
    _first_lost: float | None = None
    _lost: _Lost = field(default_factory=_Lost)
    _last_at: float | None = None
    _settled: bool = False
    _started_at: float = 0.0

    @property
    def in_doubt(self) -> bool:
        """The last probe was lost: ask everyone, and quickly."""
        return self._first_lost is not None

    @property
    def was_offline(self) -> bool:
        """The computer itself was off the network a moment ago."""
        return self._lost.last_offline

    @property
    def place(self) -> Place:
        lost = self._lost
        if 2 * lost.offline >= lost.looks > 0:
            return Place.HOME
        if not self.router_talks or not lost.asked:
            return Place.UNKNOWN
        return Place.ISP if 2 * lost.answered >= lost.asked else Place.HOME

    def feed(self, look: Look) -> list[Event]:
        """What this second changed; usually nothing."""
        events: list[Event] = []
        if self._last_at is None or look.at - self._last_at > GAP_S or look.at < self._last_at:
            if self._last_at is not None:
                events += self._sleep(look)
            self._settled, self._started_at = False, look.at
        self._last_at = look.at
        self.router_talks = self.router_talks or look.gateway is True

        if look.internet:
            if self.down_since is not None:
                events.append(CameBack(look.at, self.down_since, self.place))
            self._settled = True
            self.forget()
            return events
        self._lost.add(look)
        if self._first_lost is None:
            self._first_lost = look.at
        settling = not self._settled and look.at - self._started_at < SETTLE_S
        if self.down_since is None and self._lost.looks >= LOST_IN_A_ROW and not settling:
            self.down_since = self._first_lost
            events.append(WentDown(self._first_lost, self.place))
        return events

    def _sleep(self, look: Look) -> list[Event]:
        assert self._last_at is not None  # noqa: S101 - the caller looked
        events: list[Event] = []
        if self.down_since is not None:
            if 2 * self._lost.offline >= self._lost.looks:
                events.append(NeverMind(self.down_since))
            else:  # it may have gone on, but nobody saw
                events.append(CameBack(self._last_at, self.down_since, self.place))
        events.append(Slept(self._last_at, look.at))
        self.forget()
        return events

    def forget(self) -> None:
        """Whatever was being suspected is over."""
        self.down_since = self._first_lost = None
        self._lost = _Lost()
