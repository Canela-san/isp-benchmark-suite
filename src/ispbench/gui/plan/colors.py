"""The colors of the map. Each scale only gets lighter: it reads the same for who does not tell the
colors apart, and in a black and white print."""

from __future__ import annotations

import math
from functools import cache

from PySide6.QtGui import QColor


def to_oklab(color: QColor) -> tuple[float, float, float]:
    def linear(v: float) -> float:
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(v) for v in (color.redF(), color.greenF(), color.blueF()))
    lms = (
        math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b),
        math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b),
        math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b),
    )
    return (
        0.2104542553 * lms[0] + 0.7936177850 * lms[1] - 0.0040720468 * lms[2],
        1.9779984951 * lms[0] - 2.4285922050 * lms[1] + 0.4505937099 * lms[2],
        0.0259040371 * lms[0] + 0.7827717662 * lms[1] - 0.8086757660 * lms[2],
    )


def _from_oklab(lab: tuple[float, float, float]) -> QColor:
    light, a, b = lab
    l3 = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m3 = (light - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s3 = (light - 0.0894841775 * a - 1.2914855480 * b) ** 3

    def shown(v: float) -> float:
        v = max(0.0, min(1.0, v))
        return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055

    return QColor.fromRgbF(
        shown(4.0767416621 * l3 - 3.3077115913 * m3 + 0.2309699292 * s3),
        shown(-1.2684380046 * l3 + 2.6097574011 * m3 - 0.3413193965 * s3),
        shown(-0.0041960863 * l3 - 0.7034186147 * m3 + 1.7076147010 * s3),
    )


STEPS = 256
HEAT = {
    False: ("#2B2F6B", "#7A3E8E", "#CB4F72", "#F4893D", "#FFC933"),
    True: ("#444A96", "#8A4A9E", "#D25A7B", "#F6914A", "#FFD04A"),
}
"""From where the internet barely arrives to where it is at its best, in the light and in the dark
theme."""
CHANGE = {
    False: ("#3B3F9E", "#A3A8DA", "#ECECEE", "#F5B878", "#D9720F"),
    True: ("#7C84E8", "#4B5194", "#2C3854", "#9A5E26", "#F6914A"),
}
"""Worse, the same, better: two hues that everybody tells apart, and nothing in the middle."""
NODES = {
    False: ("#F4893D", "#2B6CB0", "#7A3E8E", "#2F855A"),
    True: ("#F6914A", "#56B4E9", "#B794F4", "#33C29A"),
}
"""One for each device of the home."""
ZONES = {False: (0.02, 0.5, 1.0), True: (0.02, 0.5, 1.0)}
"""Where on ``HEAT`` each of the three areas of a use is."""


def node_colors(*, dark: bool) -> list[QColor]:
    return [QColor(c) for c in NODES[dark]]


@cache
def _ramp(stops: tuple[str, ...]) -> tuple[QColor, ...]:
    known = [to_oklab(QColor(c)) for c in stops]
    steps = []
    for index in range(STEPS):
        place = index / (STEPS - 1) * (len(known) - 1)
        low = min(int(place), len(known) - 2)
        a, b, c = (
            x + (y - x) * (place - low) for x, y in zip(known[low], known[low + 1], strict=True)
        )
        steps.append(_from_oklab((a, b, c)))
    return tuple(steps)


def ramp(*, dark: bool, change: bool = False) -> tuple[QColor, ...]:
    return _ramp((CHANGE if change else HEAT)[dark])


def heat_color(share: float, *, dark: bool) -> QColor:
    """``share``: 0 is the worst of the scale, 1 the best."""
    return ramp(dark=dark)[round(max(0.0, min(1.0, share)) * (STEPS - 1))]


def change_color(share: float, *, dark: bool) -> QColor:
    """0 is as much worse as the scale goes, 0.5 the same, 1 as much better."""
    return ramp(dark=dark, change=True)[round(max(0.0, min(1.0, share)) * (STEPS - 1))]


def zone_color(zone: int, *, dark: bool) -> QColor:
    return heat_color(ZONES[dark][zone], dark=dark)


__all__ = [
    "CHANGE", "HEAT", "STEPS", "change_color", "heat_color", "ramp", "to_oklab", "zone_color",
]  # fmt: skip
