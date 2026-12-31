"""What a home holds back that its plan does not show: iron inside a wall, a metal wardrobe, a
mirror (docs/metodologia.md, "O que a planta não mostra").

Each spot measured is a straight line from the router. What is missing in its signal was lost
somewhere along it, and lines that cross each other tell where. This is what radio engineers call
tomography: the loss is shared between the walls and the square meters each line goes through, as
far as the usual home allows (Agrawal and Patwari, 2009; Hamilton and others, 2014).

It is one linear rule with a usual value and a leeway for each unknown, so the answer is exact:
what is most likely, how sure it is, and other homes that would explain the same measurements. Few
spots move it little; without any it is the usual home.
"""

from __future__ import annotations

import math
import random
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property

from ispbench.analysis.propagation import _FREE, _USUAL, Law, usual
from ispbench.calm import breathe
from ispbench.domain.floorplan import Point

SCALE = {"2.4": 0.75, "5": 1.0, "6": 1.1}
"""What is hidden takes less from the long waves, as the walls do."""
_REACH_M = 1.8
"""How far a piece of the home looks like the one beside it."""
_TRIES = (
    (0.0, 0.0), (3.0, 0.0), (6.0, 0.0), (0.0, 0.6), (3.0, 0.6), (6.0, 0.6), (3.0, 1.4), (6.0, 1.4),
    (3.0, 2.4),
)  # fmt: skip
"""How much a wall may stray from what it is made of, in dB, and a meter of room, in dB per meter.
The measurements themselves say which one explains them without making things up."""
_UNTOLD = (3.0, 0.6)
"""The same, for a home where nothing was measured."""
_NOISES = (2.5, 4.5)
"""How much a spot strays by itself, in dB: people, the way the computer was turned."""
MOST_LINKS = 140
_STRIDE_M = 0.5
"""How often the way to a place is looked at, to know which pieces of floor it goes over."""


@dataclass(frozen=True, slots=True)
class Crossing:
    """The way from a device to a place."""

    far: float
    """Powers of ten of meters."""
    lost: float
    """Decibels of the walls, by the table."""
    walls: tuple[tuple[int, float], ...] = ()
    """The walls in the way, and how much each one counts."""
    cells: tuple[tuple[int, float], ...] = ()
    """The pieces of floor in the way, and how many meters of each."""


@dataclass(frozen=True, slots=True)
class Link:
    """A spot measured."""

    band: str
    ways: tuple[Crossing, ...]
    """From each device that was on."""
    value: float


@dataclass(frozen=True, slots=True)
class Home:
    """One home that explains the measurements."""

    laws: Mapping[str, Law]
    walls: tuple[float, ...]
    """What each wall takes besides the table, in dB at 5 GHz; under zero, it takes less."""
    cells: tuple[float, ...]
    """The same for each piece of floor, in dB per meter."""

    def law(self, band: str) -> Law:
        """In a band nobody measured, the one of the band that was, moved by what is usual."""
        found = self.laws.get(band)
        if found is not None or not self.laws:
            return found or usual(band)
        known, law = max(self.laws.items())
        mine, there = usual(known), usual(band)
        return Law(there.base + law.base - mine.base, there.slope + law.slope - mine.slope,
                   there.walls * law.walls / mine.walls)  # fmt: skip

    def signal(self, there: Crossing, band: str) -> float:
        law, scale = self.law(band), SCALE[band]
        lost = law.walls * there.lost
        lost += scale * sum(self.walls[i] * w for i, w in there.walls)
        lost += scale * sum(self.cells[i] * w for i, w in there.cells)
        return law.base - law.slope * there.far - max(0.0, lost)


def _factor(square: list[list[float]]) -> list[list[float]]:
    """The lower half whose product with itself gives ``square`` back (Cholesky)."""
    lower: list[list[float]] = []
    for i, line in enumerate(square):
        if i % 16 == 0:
            breathe()
        made: list[float] = []
        for j in range(i):
            other = lower[j]
            rest = line[j] - math.sumprod(made, other[:j])
            made.append(rest / other[j])
        made.append(math.sqrt(max(1e-9, line[i] - math.sumprod(made, made))))
        lower.append(made)
    return lower


def _down(lower: list[list[float]], right: Sequence[float]) -> list[float]:
    found: list[float] = []
    for i, line in enumerate(lower):
        found.append((right[i] - math.sumprod(found, line[:i])) / line[i])
    return found


def _up(lower: list[list[float]], right: Sequence[float]) -> list[float]:
    rest = list(right)
    for i in reversed(range(len(lower))):
        line = lower[i]
        rest[i] = share = rest[i] / line[i]
        for j in range(i):
            rest[j] -= line[j] * share
    return rest


@dataclass(frozen=True, slots=True)
class Fit:
    walls: float
    cells: float
    noise: float
    lower: list[list[float]] = field(repr=False)
    alpha: list[float] = field(repr=False)
    evidence: float


class Tomography:
    """``centers``: of the pieces of floor, in meters; none of two different floors come close."""

    def __init__(
        self, links: Sequence[Link], walls: int, centers: Sequence[tuple[float, float, int]]
    ) -> None:
        self.links = tuple(links)
        self.count = walls
        self.centers = centers
        self.used: list[Crossing] = []
        laws = {link.band: usual(link.band) for link in links}
        for _ in range(3):  # which device a spot listens to depends on the rule, and back
            used = [link.ways[laws[link.band].best([(w.far, w.lost) for w in link.ways])]
                    for link in links]  # fmt: skip
            if used == self.used and used:
                break
            self.used = used
            self._add_up()
            laws = dict(self.home.laws)

    # --- what each pair of spots has in common --------------------------------------------------

    def _add_up(self) -> None:
        self.__dict__.pop("home", None)
        size = len(self.links)
        scale = [SCALE[link.band] for link in self.links]
        self.rest = [link.value - usual(link.band).plain((w.far, w.lost))
                     for link, w in zip(self.links, self.used, strict=True)]  # fmt: skip
        by_wall = [dict(w.walls) for w in self.used]
        self.spread = [self._spread_out(w) for w in self.used]
        rule = [[0.0] * (i + 1) for i in range(size)]
        solid = [[0.0] * (i + 1) for i in range(size)]
        room = [[0.0] * (i + 1) for i in range(size)]
        for i, one in enumerate(self.used):
            breathe()
            for j in range(i + 1):
                other, both = self.used[j], scale[i] * scale[j]
                if self.links[i].band == self.links[j].band:
                    rule[i][j] = (_FREE[0] ** 2 + _FREE[1] ** 2 * one.far * other.far
                                  + _FREE[2] ** 2 * one.lost * other.lost)  # fmt: skip
                solid[i][j] = both * sum(w * by_wall[j].get(k, 0.0) for k, w in one.walls)
                room[i][j] = both * sum(w * self.spread[j][k] for k, w in one.cells)
        tries = _TRIES if self.links else (_UNTOLD,)
        fits = [self._fit(rule, solid, room, walls, cells, noise)
                for walls, cells in tries for noise in _NOISES]  # fmt: skip
        self.fits = sorted(fits, key=lambda f: f.evidence, reverse=True)
        self.fit = self.fits[0]

    def _spread_out(self, there: Crossing) -> list[float]:
        """The way through the pieces of floor, as felt by every other piece."""
        if not there.cells:
            return [0.0] * len(self.centers)
        parts = [(self.centers[k], w) for k, w in there.cells]
        found = []
        for x, y, storey in self.centers:
            total = 0.0
            for (cx, cy, other), meters in parts:
                if other == storey:
                    total += meters * math.exp(-math.hypot(x - cx, y - cy) / _REACH_M)
            found.append(total)
        return found

    def _fit(self, rule: list[list[float]], solid: list[list[float]], room: list[list[float]],
             walls: float, cells: float, noise: float) -> Fit:  # fmt: skip
        square = [[a + walls**2 * b + cells**2 * c for a, b, c in zip(*lines, strict=True)]
                  for lines in zip(rule, solid, room, strict=True)]  # fmt: skip
        for i, line in enumerate(square):
            line[i] += noise**2
        lower = _factor(square)
        half = _down(lower, self.rest)
        evidence = -0.5 * math.sumprod(half, half) - sum(math.log(line[-1]) for line in lower)
        return Fit(walls, cells, noise, lower, _up(lower, half), evidence)

    # --- the home -------------------------------------------------------------------------------

    def _from(self, fit: Fit, alpha: Sequence[float], base: Home | None = None) -> Home:
        """What the spots say of each unknown; ``base`` is what is taken for granted before."""
        laws: dict[str, list[float]] = {}
        if base and not self.links:
            return base
        walls = list(base.walls) if base else [0.0] * self.count
        cells = list(base.cells) if base else [0.0] * len(self.centers)
        for band in {link.band for link in self.links}:
            law = base.laws[band] if base else usual(band)
            laws[band] = [law.base, law.slope, law.walls]
        for link, there, weight, spread in zip(self.links, self.used, alpha, self.spread,
                                               strict=True):  # fmt: skip
            law_, scale = laws[link.band], SCALE[link.band]
            law_[0] += _FREE[0] ** 2 * weight
            law_[1] -= _FREE[1] ** 2 * there.far * weight
            law_[2] -= _FREE[2] ** 2 * there.lost * weight
            if fit.walls:
                for k, w in there.walls:
                    walls[k] -= fit.walls**2 * scale * w * weight
            if fit.cells:
                share = fit.cells**2 * scale * weight
                cells = [c - share * s for c, s in zip(cells, spread, strict=True)]
        made = {b: Law(v[0], max(8.0, v[1]), max(0.0, v[2])) for b, v in laws.items()}
        return Home(made, tuple(walls), tuple(cells))

    @cached_property
    def home(self) -> Home:
        """The most likely one."""
        return self._from(self.fit, self.fit.alpha)

    def errors(self) -> list[float]:
        """How far off each spot would be, had it never been measured."""
        lower = self.fit.lower
        size = len(lower)
        found = []
        for i in range(size):
            unit = [0.0] * size
            unit[i] = 1.0
            half = _down(lower, unit)
            found.append(abs(self.fit.alpha[i] / math.sumprod(half, half)))
        return found

    def doubt(self, there: Crossing, band: str) -> float:
        """How far off the signal of any other way may be, in dB, besides the noise."""
        fit, scale = self.fit, SCALE[band]
        lost = dict(there.walls)
        mine = self._spread_out(there) if fit.cells else []
        alone = fit.walls**2 * sum(w * w for w in lost.values())
        if fit.cells:
            alone += fit.cells**2 * sum(w * mine[k] for k, w in there.cells)
        alone *= scale**2
        same = band in {link.band for link in self.links}
        alone += _FREE[0] ** 2 + (_FREE[1] * there.far) ** 2 + (_FREE[2] * there.lost) ** 2
        shared = []
        for link, other in zip(self.links, self.used, strict=True):
            both = scale * SCALE[link.band]
            value = fit.walls**2 * both * sum(lost.get(k, 0.0) * w for k, w in other.walls)
            if fit.cells:
                value += fit.cells**2 * both * sum(mine[k] * w for k, w in other.cells)
            if same and link.band == band:
                value += (_FREE[0] ** 2 + _FREE[1] ** 2 * there.far * other.far
                          + _FREE[2] ** 2 * there.lost * other.lost)  # fmt: skip
            shared.append(value)
        half = _down(fit.lower, shared)
        return math.sqrt(max(0.0, alone - math.sumprod(half, half)))

    def wall_doubts(self) -> list[float]:
        """How sure each wall's number is, in dB."""
        fit = self.fit
        if not fit.walls:
            return [0.0] * self.count
        touched: dict[int, list[float]] = {}
        size = len(self.links)
        for i, (link, there) in enumerate(zip(self.links, self.used, strict=True)):
            for k, w in there.walls:
                touched.setdefault(k, [0.0] * size)[i] = fit.walls**2 * SCALE[link.band] * w
        found = [fit.walls] * self.count
        for k, shared in touched.items():
            half = _down(fit.lower, shared)
            found[k] = math.sqrt(max(0.0, fit.walls**2 - math.sumprod(half, half)))
        return found

    def cell_doubt(self, piece: int) -> float:
        """The same for a piece of floor, in dB per meter."""
        fit = self.fit
        if not fit.cells or not self.links:
            return fit.cells
        shared = [fit.cells**2 * SCALE[link.band] * spread[piece]
                  for link, spread in zip(self.links, self.spread, strict=True)]  # fmt: skip
        half = _down(fit.lower, shared)
        return math.sqrt(max(0.0, fit.cells**2 - math.sumprod(half, half)))

    # --- other homes that would do --------------------------------------------------------------

    def draws(self, count: int, seed: int = 7) -> list[Home]:
        """Homes as likely as this one: a usual home by chance, put right by what the spots say of
        it (Matheron's rule). Always the same ones for the same measurements."""
        chance = random.Random(seed)  # noqa: S311 - not a secret
        # Few spots cannot tell one leeway from the other: each takes part as much as it explains.
        shares = [math.exp(f.evidence - self.fit.evidence) for f in self.fits]
        bands = sorted({link.band for link in self.links}) or ["5"]
        close = self._close()
        found = []
        for _ in range(count):
            breathe()
            (fit,) = chance.choices(self.fits, shares)
            laws = {}
            for band in bands:
                three = [m + s * chance.gauss()
                         for m, s in zip(_USUAL[band], _FREE, strict=True)]  # fmt: skip
                laws[band] = Law(*three)
            walls = tuple(fit.walls * chance.gauss() for _ in range(self.count))
            loose = [chance.gauss() for _ in self.centers]
            cells = tuple(fit.cells * math.sumprod(line, loose[: len(line)]) for line in close)
            guess = Home(laws, walls, cells)
            rest = []
            for link, there in zip(self.links, self.used, strict=True):
                law, scale = laws[link.band], SCALE[link.band]
                lost = law.walls * there.lost + scale * (
                    sum(walls[k] * w for k, w in there.walls)
                    + sum(cells[k] * w for k, w in there.cells)
                )
                rest.append(link.value - (law.base - law.slope * there.far - lost)
                            - fit.noise * chance.gauss())  # fmt: skip
            alpha = _up(fit.lower, _down(fit.lower, rest))
            found.append(self._from(fit, alpha, guess))
        return found

    def _close(self) -> list[list[float]]:
        centers = self.centers
        return _factor([
            [math.exp(-math.hypot(x - centers[j][0], y - centers[j][1]) / _REACH_M)
             if centers[j][2] == storey else 0.0 for j in range(i)] + [1.0 + 1e-6]
            for i, (x, y, storey) in enumerate(centers)
        ])  # fmt: skip


@dataclass(frozen=True, slots=True)
class Field:
    """What each piece of a floor takes, in dB for each meter of way."""

    left: float
    top: float
    step: float
    values: Mapping[tuple[int, int], float]

    def at(self, x: float, y: float) -> float:
        """Between one piece and the next, a bit of each."""
        x, y = (x - self.left) / self.step - 0.5, (y - self.top) / self.step - 0.5
        i, j = math.floor(x), math.floor(y)
        dx, dy = x - i, y - j
        total = weight = 0.0
        for a, b, share in ((i, j, (1 - dx) * (1 - dy)), (i + 1, j, dx * (1 - dy)),
                            (i, j + 1, (1 - dx) * dy), (i + 1, j + 1, dx * dy)):  # fmt: skip
            value = self.values.get((a, b))
            if value is not None:
                total += share * value
                weight += share
        return total / weight if weight > 1e-6 else 0.0

    def pieces(self, a: Point, b: Point) -> dict[tuple[int, int], float]:
        """The ones on the way, and how many meters of each."""
        far = math.dist(a, b)
        steps = max(1, math.ceil(far / _STRIDE_M))
        found: dict[tuple[int, int], float] = {}
        x, y = (a[0] - self.left) / self.step, (a[1] - self.top) / self.step
        dx, dy = (b[0] - a[0]) / self.step / steps, (b[1] - a[1]) / self.step / steps
        for n in range(steps):
            place = int(x + dx * (n + 0.5)), int(y + dy * (n + 0.5))
            if place in self.values:
                found[place] = found.get(place, 0.0) + far / steps
        return found

    def along(self, a: Point, b: Point) -> float:
        far = math.dist(a, b)
        steps = max(1, math.ceil(far / _STRIDE_M))
        x, y = (a[0] - self.left) / self.step, (a[1] - self.top) / self.step
        dx, dy = (b[0] - a[0]) / self.step / steps, (b[1] - a[1]) / self.step / steps
        get = self.values.get
        total = 0.0
        for n in range(steps):
            total += get((int(x + dx * (n + 0.5)), int(y + dy * (n + 0.5))), 0.0)
        return total * far / steps


@dataclass(frozen=True, slots=True)
class Held:
    """What was learned of a home, for one band."""

    share: float
    """How much of the table a wall takes here."""
    walls: Mapping[tuple[str, str], float]
    """By floor and wall: what it takes besides that, in dB."""
    fields: Mapping[str, Field]

    def wall(self, table: float, name: tuple[str, str]) -> float:
        return max(0.0, self.share * table + self.walls.get(name, 0.0))


def typical(errors: Sequence[float]) -> tuple[float, float]:
    return statistics.median(errors), max(errors)


__all__ = [
    "MOST_LINKS", "SCALE", "Crossing", "Field", "Fit", "Held", "Home", "Link", "Tomography",
    "typical",
]  # fmt: skip
