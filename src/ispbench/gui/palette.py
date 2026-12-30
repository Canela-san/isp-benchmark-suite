"""The colors of the charts: one for each side, the same hue in both themes, and the ramps of the
heat maps. How far apart two of them look, also to who is color-blind, is worked out, not guessed
(tests/gui/test_plots.py)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from functools import lru_cache

from ispbench.explore.sides import COLORS
from ispbench.gui.theme import Tokens

LIGHT = ("#005FB7", "#CE8500", "#007E65", "#CC79AA", "#5096F3", "#BF3203")
DARK = ("#2A78D0", "#E09B00", "#00916F", "#DC83B2", "#6DBDF5", "#D4550C")
"""The steps of each of ``explore.sides.COLORS`` for each background."""
BAD_LIGHT = ("#FFF6DC", "#FFD978", "#F0A21C", "#C65A0B", "#7C2A0B")
BAD_DARK = ("#26324D", "#6B4A22", "#B96E10", "#F0A92B", "#FFE6A0")
"""From the good hours, close to the background, to the ones to avoid."""

Rgb = tuple[float, float, float]
# Machado, Oliveira and Fernandes (2009), full deficiency, on linear RGB.
DEFICIENT = {
    "protan": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
               (-0.003882, -0.048116, 1.051998)),
    "deutan": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
               (-0.011820, 0.042940, 0.968881)),
}  # fmt: skip
CLOSE = 8.0
"""Under this distance, in OKLab times 100, two colors are easily taken for one another."""


def star_color(t: Tokens) -> str:
    """A golden that is seen on both backgrounds."""
    return shade(t, COLORS[1])


def shade(t: Tokens, color: str) -> str:
    """The step of a side's color for the theme. One the person chose stays as it is."""
    try:
        place = COLORS.index(color.upper())
    except ValueError:
        return color
    return (DARK if t.dark else LIGHT)[place]


def rgb(color: str) -> Rgb:
    return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def text_of(color: Rgb) -> str:
    return "#" + "".join(f"{round(255 * max(0.0, min(1.0, c))):02X}" for c in color)


def blend(a: str, b: str, share: float) -> str:
    """``share`` of the way from ``a`` to ``b``."""
    x, y = rgb(a), rgb(b)
    return text_of(tuple(p + (q - p) * share for p, q in zip(x, y, strict=True)))  # type: ignore[arg-type]


@lru_cache(maxsize=1024)
def _step(ramp: tuple[str, ...], place: int) -> str:
    reach = place / 64 * (len(ramp) - 1)
    low = min(int(reach), len(ramp) - 2)
    return blend(ramp[low], ramp[low + 1], reach - low)


def bad(t: Tokens, share: float) -> str:
    """0 for the best, 1 for the worst."""
    place = round(64 * max(0.0, min(1.0, share)))
    return _step(BAD_DARK if t.dark else BAD_LIGHT, place)


def between(t: Tokens, below: str, above: str, share: float) -> str:
    """Of a difference: ``below`` at -1, nothing at 0, ``above`` at 1."""
    middle = t.surface_alt if t.dark else "#EDEFF3"
    share = max(-1.0, min(1.0, share))
    return blend(middle, above if share > 0 else below, abs(share))


def _linear(color: str) -> Rgb:
    return tuple(  # type: ignore[return-value]
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb(color)
    )


def contrast(a: str, b: str) -> float:
    """WCAG 2: from 1 to 21."""

    def light(color: str) -> float:
        r, g, b_ = _linear(color)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_

    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _oklab(color: Rgb) -> Rgb:
    r, g, b = color
    long = math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    medium = math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    short = math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short,
        1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short,
        0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short,
    )


def distance(a: str, b: str) -> float:
    """How different two colors look to whoever tells them apart the worst, among full color vision
    and the two common deficiencies."""
    x, y = _linear(a), _linear(b)
    seen = [(x, y)]
    for matrix in DEFICIENT.values():

        def look(color: Rgb, m: tuple[Rgb, ...] = matrix) -> Rgb:
            return tuple(  # type: ignore[return-value]
                max(0.0, min(1.0, sum(k * c for k, c in zip(line, color, strict=True))))
                for line in m
            )

        seen.append((look(x), look(y)))
    return min(100 * math.dist(_oklab(p), _oklab(q)) for p, q in seen)


def too_close(colors: Sequence[str]) -> tuple[int, int] | None:
    """The first two that are easily taken for one another."""
    for i, a in enumerate(colors):
        for j in range(i + 1, len(colors)):
            if distance(a, colors[j]) < CLOSE:
                return i, j
    return None


__all__ = ["bad", "between", "blend", "contrast", "distance", "shade", "too_close"]
