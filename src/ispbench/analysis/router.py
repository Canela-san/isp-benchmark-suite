"""The signal of the home with the router somewhere else, from how it fell with the distance and
the walls in this same home (docs/metodologia.md, "Mapa da casa").

It is a guess, and the spots measured are what says whether it is a good one: each is left out in
turn and guessed from the others. When it does not come close, there is no guess to show."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

GOOD_DBM = -67.0
"""From here up the signal is called good (``environment.SIGNAL_WORDS``)."""
FEWEST = 8
"""Spots, to dare."""
WORST_TYPICAL_DB = 6.0
STRONGEST_DBM = -25.0
Point = tuple[float, float, float]
"""``(meters from the router, walls in between, dBm)`` of a spot."""

_SLOPES = tuple(2.5 * i for i in range(21))
_WALLS = tuple(float(i) for i in range(31))
_USUAL_SLOPE, _USUAL_WALL = 20.0, 12.0
"""Decibels for ten times the distance, in the open, and for a wall, between drywall and brick at
5 GHz. The answer leans on them a little: in homes made up to know the right one, with 8 spots, it
was closer that way than without."""
_FOLDS = 12


@dataclass(frozen=True, slots=True)
class RouterModel:
    base: float
    """At one meter."""
    slope: float
    wall: float
    error: float = 0.0
    """How far off it typically is, on spots it did not see."""
    worst: float = 0.0
    """The same, on the one it missed the most."""

    def signal(self, meters: float, walls: float) -> float:
        lost = self.slope * math.log10(max(1.0, meters)) + self.wall * walls
        return min(STRONGEST_DBM, self.base - lost)


def fit(points: Sequence[Point]) -> RouterModel:
    """The numbers that come closest to every spot."""
    size = len(points)
    fars = [math.log10(max(1.0, meters)) for meters, _, _ in points]
    best: tuple[float, float, float, float] | None = None
    for slope in _SLOPES:
        for wall in _WALLS:
            bases = [v + slope * far + wall * walls
                     for far, (_, walls, v) in zip(fars, points, strict=True)]  # fmt: skip
            base = sum(bases) / size
            off = sum((b - base) ** 2 for b in bases)
            off += 16 * (((slope - _USUAL_SLOPE) / 10) ** 2 + ((wall - _USUAL_WALL) / 5) ** 2)
            if best is None or off < best[0]:
                best = (off, base, slope, wall)
    assert best is not None  # noqa: S101 - there is always a slope to try
    return RouterModel(*best[1:])


@lru_cache(maxsize=16)
def judged(points: tuple[Point, ...]) -> tuple[RouterModel | None, float | None]:
    """The model, or nothing when it does not guess the spots it did not see; and how far off it
    typically was, when there were enough of them to tell."""
    if len(points) < FEWEST:
        return None, None
    errors, plain = [], []
    for fold in range(min(_FOLDS, len(points))):
        rest = [p for i, p in enumerate(points) if i % _FOLDS != fold]
        model, usual = fit(rest), statistics.mean(v for _, _, v in rest)
        for meters, walls, value in points[fold::_FOLDS]:
            errors.append(abs(model.signal(meters, walls) - value))
            plain.append(abs(usual - value))
    typical = statistics.median(errors)
    if typical > WORST_TYPICAL_DB or typical > statistics.median(plain):
        return None, typical
    whole = fit(points)
    return RouterModel(whole.base, whole.slope, whole.wall, typical, max(errors)), typical


__all__ = ["FEWEST", "GOOD_DBM", "WORST_TYPICAL_DB", "RouterModel", "fit", "judged"]
