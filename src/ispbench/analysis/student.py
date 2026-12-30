"""Student's t distribution, for the margin of error of a comparison with few days on each side.

Written here because the project has no numerical library (ADR 0011). Checked in the tests against
published tables."""

from __future__ import annotations

import math
from functools import lru_cache
from statistics import NormalDist

_NORMAL = NormalDist()


def _continued_fraction(a: float, b: float, x: float) -> float:
    """Of the incomplete beta function, by the method of Lentz."""
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    total = d
    for m in range(1, 300):
        for step in (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        ):
            d = 1.0 + step * d
            c = 1.0 + step / c
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = c if abs(c) > tiny else tiny
            total *= d * c
        if abs(d * c - 1.0) < 1e-12:
            break
    return total


def _incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0 or x >= 1:
        return 0.0 if x <= 0 else 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1) / (a + b + 2):
        return front * _continued_fraction(a, b, x) / a
    return 1.0 - front * _continued_fraction(b, a, 1 - x) / b


def both_tails(t: float, freedom: float) -> float:
    """How often chance alone gives a value at least as far from zero as ``t``."""
    return _incomplete_beta(freedom / 2, 0.5, freedom / (freedom + t * t))


@lru_cache(maxsize=4096)
def t_point(freedom: float, alpha: float = 0.05) -> float:
    """The value chance passes, for either side, only a share ``alpha`` of the times."""
    z = _NORMAL.inv_cdf(1 - alpha / 2)
    guess = z + (z**3 + z) / (4 * freedom) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * freedom**2)
    constant = math.lgamma((freedom + 1) / 2) - math.lgamma(freedom / 2)
    constant -= 0.5 * math.log(freedom * math.pi)
    for _ in range(20):
        density = math.exp(constant - (freedom + 1) / 2 * math.log1p(guess * guess / freedom))
        step = (both_tails(guess, freedom) - alpha) / (2 * density)
        guess = max(guess + step, guess / 2)
        if abs(step) < 1e-9 * guess:
            break
    return guess
