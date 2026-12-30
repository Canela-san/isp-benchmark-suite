"""The Wi-Fi channels around the home: how busy each one is, and whether another would be better.

Every access point in sight takes a share of the time of its channel, and more of it the louder it
is heard: a radio waits for whoever it hears above about -82 dBm. A channel is only worth changing
for one that is much freer, because what is around changes from one day to the next."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from ispbench.netinfo.wifi import Heard, band_of, channel_block, channel_of, freq_of

LOUD = ((-67.0, 1.0), (-75.0, 0.6), (-82.0, 0.3), (-200.0, 0.1))
"""How much of the air a network takes, by how loud it is."""
SPREAD_MHZ = 20
"""In 2.4 GHz the channels are 5 MHz apart and each one takes 20."""
BY_BAND: dict[float, tuple[int, ...]] = {
    2.4: (1, 6, 11),
    5.0: (36, 52, 100, 116, 132, 149),
    6.0: tuple(range(5, 230, 32)),
}
"""One channel of each place where an access point fits. In 5 and 6 GHz each stands for its block
of 80 MHz."""
RADAR = range(52, 145)
"""Shared with weather radars: a router that hears one has to leave, and drops everybody."""
MUCH_LESS, BY_AT_LEAST = 0.5, 0.6
"""Only a channel with half the load, and clearly less of it, is worth the change."""
BLOCK_MHZ = 80


@dataclass(frozen=True, slots=True)
class Busy:
    """What is heard on one channel."""

    channel: int
    networks: int
    strongest_dbm: float


@dataclass(frozen=True, slots=True)
class Option:
    """Somewhere the network could be."""

    channel: int
    channels: str
    """``36 a 48``: where it is with the usual width; the same number when it is only one."""
    networks: int
    load: float
    """1 is one loud neighbor all the time."""
    strongest_dbm: float | None = None

    @property
    def radar(self) -> bool:
        return self.channel in RADAR


@dataclass(frozen=True, slots=True)
class BandAir:
    band: float
    networks: int
    busy: tuple[Busy, ...] = ()
    options: tuple[Option, ...] = ()
    """In the order of the channels."""
    channel: int | None = None
    """The one in use here, when this is the band of the connection."""
    now: Option | None = None
    best: Option | None = None
    """Where to go; ``None`` when it is not worth it."""


@dataclass(frozen=True, slots=True)
class Air:
    bands: tuple[BandAir, ...] = field(default_factory=tuple)
    connected: float | None = None
    """The band in use."""


def loudness(signal_dbm: float) -> float:
    return next(weight for floor, weight in LOUD if signal_dbm >= floor)


def _shares(one: int, other: int, width: int) -> bool:
    """Whether an access point in the frequency ``other`` takes air from one in ``one``."""
    if band_of(one) != band_of(other):
        return False
    if band_of(one) == 2.4:
        return abs(one - other) < SPREAD_MHZ
    return channel_block(one, width) == channel_block(other, width)


def _option(band: float, channel: int, others: Sequence[Heard], width: int) -> Option:
    freq = freq_of(channel, band) or 0
    around = [h.signal_dbm for h in others if _shares(freq, h.freq_mhz, width)]
    text = str(channel)
    if band != 2.4 and width >= 40:
        step = max(20, width) // 5
        first = 1 if band == 6.0 else (149 if channel >= 149 else 36)
        start = first + (channel - first) // step * step
        text = f"{start} a {start + step - 4}"
    return Option(channel, text, len(around), round(sum(map(loudness, around)), 2),
                  max(around, default=None))  # fmt: skip


def read_air(heard: Sequence[Heard]) -> Air:
    """``heard``: every access point in sight. The ones of the home are known, and do not count
    as somebody in the way."""
    own = next((h for h in heard if h.connected), None)
    others = [h for h in heard if not h.mine]
    bands = []
    for band, candidates in BY_BAND.items():
        here = [h for h in others if band_of(h.freq_mhz) == band]
        mine = next((h for h in heard if h.mine and band_of(h.freq_mhz) == band), None)
        if own is not None and band_of(own.freq_mhz) == band:
            mine = own
        if not here and mine is None:
            continue
        by_channel: dict[int, list[float]] = defaultdict(list)
        for each in here:
            by_channel[channel_of(each.freq_mhz) or 0].append(each.signal_dbm)
        busy = tuple(Busy(c, len(v), max(v)) for c, v in sorted(by_channel.items()))
        width = 20 if band == 2.4 else BLOCK_MHZ
        options = tuple(_option(band, c, others, width) for c in candidates)
        channel = channel_of(mine.freq_mhz) if mine is not None else None
        now = None if channel is None else _option(band, channel, others, width)
        bands.append(BandAir(band, len(here), busy, options, channel, now, _better(now, options)))
    return Air(tuple(bands), None if own is None else band_of(own.freq_mhz))


def _better(now: Option | None, options: Sequence[Option]) -> Option | None:
    """The freest one, when it is much freer. Among equals, one without radar."""
    if now is None or not options:
        return None
    best = min(options, key=lambda o: (o.load, o.radar, o.networks))
    calm = min((o for o in options if not o.radar), key=lambda o: o.load, default=best)
    if calm.load <= best.load + 0.3:
        best = calm
    worth = best.load <= now.load * MUCH_LESS and now.load - best.load >= BY_AT_LEAST
    return best if worth and best.channels != now.channels else None


# --- going from one device of the mesh to another -------------------------------------------------


@dataclass(frozen=True, slots=True)
class Roam:
    """The computer left one device of the home for another."""

    at_s: float
    before: int
    after: int
    stopped_ms: float
    """How long nothing answered around the change."""
    signal_before: float | None = None
    signal_after: float | None = None


STUCK_DBM, STUCK_BY_DB, STUCK_S = -70.0, 12.0, 8.0
"""With a weak signal, for some seconds, and another device of the home much louder."""


class RoamWatch:
    """Fed once in a while with what the card is connected to and with each answer of the router.
    The addresses of the devices stay in here: outside they are 1, 2, 3."""

    def __init__(self) -> None:
        self.nodes: list[str] = []
        self.roams: list[Roam] = []
        self._node: int | None = None
        self._signal: float | None = None
        self._last_answer: float | None = None
        self._pending: tuple[float, int, float | None] | None = None
        """A change whose stop is not over yet."""
        self._gap_from: float | None = None
        self._weak_since: float | None = None
        self.stuck = False

    def name(self, bssid: str) -> int:
        if bssid not in self.nodes:
            self.nodes.append(bssid)
        return self.nodes.index(bssid) + 1

    @property
    def node(self) -> int | None:
        return self._node

    def answered(self, at: float) -> Roam | None:
        """The router answered. Closes the stop of a change, when there is one open."""
        before, self._last_answer = self._last_answer, at
        if self._pending is None:
            return None
        began, old, signal = self._pending
        self._pending = None
        since = self._gap_from if self._gap_from is not None else before
        stopped = max(0.0, at - (since if since is not None else began)) * 1000
        roam = Roam(began, old, self._node or 0, stopped, signal, self._signal)
        self.roams.append(roam)
        return roam

    def seen(self, at: float, bssid: str | None, signal: float | None,
             louder: float | None = None) -> None:  # fmt: skip
        """What the card says now. ``louder``: the signal of the best other device of the home."""
        if bssid is None:
            return
        node = self.name(bssid)
        if self._node is not None and node != self._node:
            self._pending = (at, self._node, self._signal)
            self._gap_from = self._last_answer
        self._node, self._signal = node, signal
        far = signal is not None and signal <= STUCK_DBM and louder is not None \
            and louder - signal >= STUCK_BY_DB  # fmt: skip
        if not far:
            self._weak_since = None
        elif self._weak_since is None:
            self._weak_since = at
        self.stuck = self._weak_since is not None and at - self._weak_since >= STUCK_S


__all__ = [
    "BLOCK_MHZ", "LOUD", "Air", "BandAir", "Busy", "Option", "Roam", "RoamWatch", "loudness",
    "read_air",
]  # fmt: skip
