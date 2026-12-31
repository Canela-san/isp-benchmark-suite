"""How the Wi-Fi falls inside a home: with the distance, and with each wall on the way
(docs/metodologia.md, "Simulação do Wi-Fi").

It starts from what is usual in homes and leans towards what was measured in this one, more with
each spot: with none it is an educated guess, with a dozen it is this home. Whoever shows it also
shows how far off it was on the spots themselves, each one left out in turn."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

from ispbench.analysis.materials import LOSS_DB

BANDS = ("2.4", "5", "6")
GOOD_DBM = -67.0
"""From here up the signal is called good (``environment.SIGNAL_WORDS``)."""
FAIR_DBM = -75.0
"""From here down, calls break and pages take long."""
STRONGEST_DBM, WEAKEST_DBM = -25.0, -95.0
ENOUGH = 5
"""Spots, to say how far off it is."""
BLIND_DB = 10.0
"""How far off it may be with nothing measured: the power of the routers alone changes that much."""

LOSS_2_4_DB: Mapping[str, float] = {
    "glass": 3.0, "wood": 3.5, "drywall": 4.5, "brick": 9.0, "block": 12.0, "brick2": 13.5,
    "low_e": 20.0, "concrete": 18.5, "metal": 25.0, "concrete2": 24.0, "reinforced": 27.5,
}  # fmt: skip
"""The same table of ``materials``, in 2.4 GHz: the long waves go through walls more easily."""
_HIGHER = 1.1
"""In 6 GHz a wall takes a little more than in 5 GHz."""

Way = tuple[float, float]
"""``(powers of ten of meters, decibels of walls by the table)`` from a device to a place."""
Spot = tuple[tuple[Way, ...], float]
"""The way from each device, and the signal measured."""

_USUAL = {"2.4": (-32.0, 21.0, 0.42), "5": (-36.0, 21.0, 0.42), "6": (-38.0, 21.0, 0.42)}
"""At one meter; for ten times the distance; and how much of the table a wall really takes. The
tables are of walls alone: in a home the waves also go around."""
_FREE = (8.0, 4.0, 0.25)
"""How much each of them changes from home to home."""
_NOISE_DB = 5.0
"""How much a spot strays from any rule: furniture, people, the hand on the computer."""


def loss_db(material: str, band: str) -> float:
    if band == "2.4":
        return LOSS_2_4_DB.get(material, LOSS_2_4_DB["brick"])
    return LOSS_DB.get(material, LOSS_DB["brick"]) * (_HIGHER if band == "6" else 1.0)


def way(meters: float, walls_db: float) -> Way:
    return math.log10(max(1.0, meters)), walls_db


@dataclass(frozen=True, slots=True)
class Law:
    base: float
    slope: float
    walls: float

    def plain(self, there: Way) -> float:
        return self.base - self.slope * there[0] - self.walls * there[1]

    def signal(self, ways: Sequence[Way]) -> float:
        """Of the device that gets there best."""
        best = max(self.base - self.slope * far - self.walls * lost for far, lost in ways)
        return max(WEAKEST_DBM, min(STRONGEST_DBM, best))

    def best(self, ways: Sequence[Way]) -> int:
        return min(range(len(ways)),
                   key=lambda i: self.slope * ways[i][0] + self.walls * ways[i][1])  # fmt: skip


@dataclass(frozen=True, slots=True)
class Air:
    """What is known of the Wi-Fi of a home, in one band."""

    band: str
    law: Law
    count: int = 0
    """Spots it leans on."""
    error: float = BLIND_DB
    """How far off it typically is."""
    worst: float | None = None
    borrowed: str = ""
    """The band the spots are of, when it is not this one."""

    @property
    def tested(self) -> bool:
        return self.worst is not None


def usual(band: str) -> Law:
    return Law(*_USUAL[band])


class Leaning:
    """The rule that comes closest to the spots without going far from the usual: three numbers,
    and an exact answer. Taking one spot away costs nothing, and that is what testing it takes."""

    def __init__(self, spots: Sequence[Spot], band: str) -> None:
        self.band = band
        self.mean = _USUAL[band]
        self.rows: list[tuple[tuple[float, float, float], float]] = []
        law = usual(band)
        for _ in range(3):  # which device each spot listens to depends on the rule, and back
            rows = []
            for ways, value in spots:
                far, lost = ways[law.best(ways)]
                rows.append(((1.0, -far, -lost), value))
            if rows == self.rows:
                break
            self.rows = rows
            self._add_up()
            law = self.law()

    def _add_up(self) -> None:
        self.square = [[0.0] * 3 for _ in range(3)]
        self.right = [0.0] * 3
        for i, free in enumerate(_FREE):
            self.square[i][i] = (_NOISE_DB / free) ** 2
        for row, value in self.rows:
            rest = value - sum(a * m for a, m in zip(row, self.mean, strict=True))
            for i in range(3):
                self.right[i] += row[i] * rest
                for j in range(3):
                    self.square[i][j] += row[i] * row[j]

    def law(self, without: int | None = None) -> Law:
        """The rule, or what it would be without one of the spots."""
        if not self.rows:
            return usual(self.band)
        square, right = [line[:] for line in self.square], self.right[:]
        if without is not None:
            row, value = self.rows[without]
            rest = value - sum(a * m for a, m in zip(row, self.mean, strict=True))
            for i in range(3):
                right[i] -= row[i] * rest
                for j in range(3):
                    square[i][j] -= row[i] * row[j]
        base, slope, walls = (m + d for m, d in zip(self.mean, _solved(square, right), strict=True))
        return Law(base, max(8.0, slope), max(0.0, walls))

    def errors(self) -> list[float]:
        found = []
        for index, ((_, far, lost), value) in enumerate(self.rows):
            found.append(abs(self.law(index).signal([(-far, -lost)]) - value))
        return found


def _solved(square: list[list[float]], right: list[float]) -> list[float]:
    """Three equations: the matrix is never singular, for the usual numbers are always in it."""
    size = len(right)
    for i in range(size):
        for k in range(i + 1, size):
            share = square[k][i] / square[i][i]
            for j in range(i, size):
                square[k][j] -= share * square[i][j]
            right[k] -= share * right[i]
    found = [0.0] * size
    for i in reversed(range(size)):
        rest = right[i] - sum(square[i][j] * found[j] for j in range(i + 1, size))
        found[i] = rest / square[i][i]
    return found


@lru_cache(maxsize=32)
def learned(spots: tuple[Spot, ...], band: str) -> Air:
    """The Wi-Fi of a home, from the spots measured in this band."""
    if not spots:
        return Air(band, usual(band))
    leaning = Leaning(spots, band)
    law = leaning.law()
    if len(spots) < ENOUGH:
        # Between not knowing anything and what a few spots usually get to.
        return Air(band, law, len(spots), round(BLIND_DB - 0.8 * len(spots), 1))
    errors = leaning.errors()
    return Air(band, law, len(spots), statistics.median(errors), max(errors))


def carried(air: Air, band: str) -> Air:
    """The same router in another band. How strong it is and how thick the walls are go along;
    what the band itself changes comes from the usual."""
    if band == air.band or not air.count:
        return replace(air, band=band, law=usual(band)) if band != air.band else air
    mine, there = usual(air.band), usual(band)
    law = Law(there.base + (air.law.base - mine.base), there.slope + (air.law.slope - mine.slope),
              there.walls * air.law.walls / mine.walls)  # fmt: skip
    return Air(band, law, air.count, max(air.error + 2.0, 6.0), None, air.band)


# --- what the signal is good for ------------------------------------------------------------------

_NEEDS = (-82, -79, -77, -74, -70, -66, -65, -64, -59, -57, -54, -52)
"""The signal each speed of Wi-Fi 6 asks for, in a channel of 20 MHz: IEEE 802.11ax asks a radio to
listen at least this well."""
_BETTER_DB = 7.0
"""And what is sold listens better than that."""
_SPEEDS = (17.2, 34.4, 51.6, 68.8, 103.2, 137.6, 154.9, 172.1, 206.5, 229.4, 258.1, 286.8)
"""Of the link, with two antennas, in 20 MHz."""
_CHANNEL = {"2.4": (1, 0.45), "5": (4.19, 0.6), "6": (8.38, 0.6)}
"""How much more the usual channel carries (20, 80 and 160 MHz), and how much of the speed of the
link is left for what one downloads. In 2.4 GHz the neighbors take more of it."""


def speed_of(signal: float, band: str) -> float:
    """What the Wi-Fi usually carries with a signal, in Mbps, for a common computer or phone."""
    wider, left = _CHANNEL[band]
    needs = [n + 3.0 * math.log2({"2.4": 1, "5": 4, "6": 8}[band]) - _BETTER_DB for n in _NEEDS]
    if signal <= needs[0]:
        return max(0.0, _SPEEDS[0] * wider * left * (1 - (needs[0] - signal) / 6))
    for low, high, slow, fast in zip(needs, needs[1:], _SPEEDS, _SPEEDS[1:], strict=False):
        if signal < high:
            return (slow + (fast - slow) * (signal - low) / (high - low)) * wider * left
    return _SPEEDS[-1] * wider * left


__all__ = [
    "BANDS", "BLIND_DB", "ENOUGH", "FAIR_DBM", "GOOD_DBM", "Air", "Law", "Leaning", "Spot", "Way",
    "carried", "learned", "loss_db", "speed_of", "usual", "way",
]  # fmt: skip
