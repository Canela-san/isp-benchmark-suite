"""How each piece of furniture looks from above. A piece is a list of marks in shares of its own
size, so it grows and shrinks with what the person says it measures."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF

from ispbench.domain.floorplan import Thing
from ispbench.domain.furniture import kind_of
from ispbench.gui.theme import Tokens

SHADES = {
    False: {
        "wood": "#DDBE93", "dark": "#A27C57", "white": "#FBFBFD", "gray": "#C9CED8",
        "black": "#5B6271", "beige": "#EFE5D3", "red": "#E58E84", "orange": "#F0B07C",
        "yellow": "#F6D983", "green": "#A3CBA0", "blue": "#A9C8E8", "purple": "#C5B4E2",
        "pink": "#F0BFCD",
    },
    True: {
        "wood": "#7D6446", "dark": "#574330", "white": "#9AA3B5", "gray": "#566076",
        "black": "#0F1522", "beige": "#786D59", "red": "#8E4A44", "orange": "#96653A",
        "yellow": "#94793A", "green": "#4B7350", "blue": "#3F678F", "purple": "#655587",
        "pink": "#8A5766",
    },
}  # fmt: skip
"""Soft on purpose: the walls, the names and the measures come first."""


@dataclass(frozen=True, slots=True)
class Mark:
    what: str
    """``rect``, ``round`` (as wide as it is high), ``oval``, ``line`` or ``shape``."""
    at: tuple[float, ...]
    fill: str = ""
    """``base``, ``light``, ``deep``, one of the ``SHADES``, or nothing for only the line."""
    soft: float = 0.0
    """How round the corners are, as a share of the shorter side."""


def rect(x: float, y: float, w: float, h: float, fill: str = "", soft: float = 0.06) -> Mark:
    return Mark("rect", (x, y, w, h), fill, soft)


def circle(x: float, y: float, r: float, fill: str = "") -> Mark:
    """``r`` is a share of the shorter side of the piece."""
    return Mark("round", (x, y, r), fill)


def oval(x: float, y: float, w: float, h: float, fill: str = "") -> Mark:
    return Mark("oval", (x, y, w, h), fill)


def line(*at: float) -> Mark:
    return Mark("line", at)


def shape(*at: float, fill: str = "base") -> Mark:
    return Mark("shape", at, fill)


def _around(count: int, r: float, size: float, fill: str, turn: float = 0.0) -> list[Mark]:
    """The same thing all around the middle."""
    return [
        circle(0.5 + r * math.cos(turn + 2 * math.pi * i / count),
               0.5 + r * math.sin(turn + 2 * math.pi * i / count), size, fill)
        for i in range(count)
    ]  # fmt: skip


def _bed(pillows: int, *, wide: float) -> tuple[Mark, ...]:
    part = 1 / pillows
    return (
        rect(0, 0, 1, 1, "white", 0.05), rect(0, 0, 1, 0.045, "wood", 0.0),
        *(rect(i * part + part * 0.12, 0.08, part * 0.76, 0.15, "light", wide)
          for i in range(pillows)),
        rect(0, 0.3, 1, 0.7, "base", 0.05), rect(0, 0.3, 1, 0.09, "light", 0.0),
    )  # fmt: skip


def _chair(x: float, y: float, w: float, h: float, back: str) -> list[Mark]:
    """A chair around a table, with its back away from it."""
    thin = {"up": (x, y, w, h * 0.22), "down": (x, y + h * 0.78, w, h * 0.22),
            "left": (x, y, w * 0.22, h), "right": (x + w * 0.78, y, w * 0.22, h)}[back]  # fmt: skip
    return [rect(x, y, w, h, "light", 0.05), rect(*thin, "deep", 0.03)]


_WHEEL = "black"
MARKS: Mapping[str, tuple[Mark, ...]] = {
    # living room
    "sofa": (
        rect(0, 0, 1, 1, "base", 0.12), rect(0, 0, 1, 0.26, "deep", 0.12),
        rect(0, 0.1, 0.09, 0.9, "deep", 0.1), rect(0.91, 0.1, 0.09, 0.9, "deep", 0.1),
        rect(0.1, 0.27, 0.395, 0.69, "light", 0.07), rect(0.505, 0.27, 0.395, 0.69, "light", 0.07),
    ),
    "corner_sofa": (
        shape(0, 0, 1, 0, 1, 0.5, 0.34, 0.5, 0.34, 1, 0, 1), rect(0, 0, 1, 0.13, "deep", 0.05),
        rect(0, 0, 0.09, 1, "deep", 0.05), rect(0.93, 0.05, 0.07, 0.45, "deep", 0.05),
        rect(0.1, 0.14, 0.27, 0.35, "light", 0.04), rect(0.38, 0.14, 0.27, 0.35, "light", 0.04),
        rect(0.66, 0.14, 0.26, 0.35, "light", 0.04), rect(0.1, 0.5, 0.235, 0.48, "light", 0.04),
    ),
    "armchair": (
        rect(0, 0, 1, 1, "base", 0.18), rect(0, 0, 1, 0.28, "deep", 0.16),
        rect(0, 0.12, 0.18, 0.86, "deep", 0.12), rect(0.82, 0.12, 0.18, 0.86, "deep", 0.12),
        rect(0.19, 0.29, 0.62, 0.68, "light", 0.1),
    ),
    "coffee_table": (rect(0, 0, 1, 1, "base", 0.14), rect(0.1, 0.16, 0.8, 0.68, "light", 0.1)),
    "tv": (
        rect(0, 0.2, 1, 0.8, "base", 0.06), line(0.33, 0.2, 0.33, 1), line(0.67, 0.2, 0.67, 1),
        rect(0.14, 0.02, 0.72, 0.16, "black", 0.02), rect(0.4, 0.18, 0.2, 0.18, "black", 0.02),
    ),
    "bookcase": (
        rect(0, 0, 1, 1, "base", 0.02),
        *(rect(0.03 + i * 0.079, 0.2, 0.06, 0.62, tone, 0.0) for i, tone in enumerate(
            ("red", "blue", "yellow", "green", "white", "purple", "orange", "blue", "pink",
             "green", "red", "yellow"))),
    ),
    "rug": (
        rect(0, 0, 1, 1, "base", 0.01), rect(0.04, 0.055, 0.92, 0.89, "light", 0.01),
        rect(0.1, 0.14, 0.8, 0.72, "", 0.01),
        shape(0.5, 0.24, 0.72, 0.5, 0.5, 0.76, 0.28, 0.5, fill="base"),
    ),
    "piano": (
        rect(0, 0, 1, 0.66, "base", 0.04), rect(0, 0.62, 1, 0.38, "deep", 0.02),
        rect(0.06, 0.68, 0.88, 0.26, "white", 0.0),
        *(line(0.06 + 0.088 * i, 0.68, 0.06 + 0.088 * i, 0.94) for i in range(1, 10)),
    ),
    "fireplace": (
        rect(0, 0, 1, 1, "base", 0.02), rect(0.2, 0.36, 0.6, 0.64, "black", 0.02),
        shape(0.5, 0.5, 0.62, 0.92, 0.38, 0.92, fill="orange"),
        shape(0.5, 0.68, 0.56, 0.92, 0.44, 0.92, fill="yellow"),
    ),
    "lamp": (circle(0.5, 0.5, 0.5, "base"), circle(0.5, 0.5, 0.3, "light"),
             circle(0.5, 0.5, 0.08, "deep")),
    "plant": (
        *_around(7, 0.27, 0.23, "base"), *_around(5, 0.13, 0.17, "light", 0.4),
        circle(0.5, 0.5, 0.09, "deep"),
    ),
    "aquarium": (
        rect(0, 0, 1, 1, "base", 0.04), rect(0.03, 0.08, 0.94, 0.84, "light", 0.03),
        oval(0.24, 0.32, 0.16, 0.26, "orange"), shape(0.24, 0.45, 0.17, 0.3, 0.17, 0.6,
                                                      fill="orange"),
        oval(0.6, 0.5, 0.13, 0.22, "yellow"), shape(0.73, 0.61, 0.79, 0.48, 0.79, 0.74,
                                                    fill="yellow"),
    ),
    "mirror": (rect(0, 0, 1, 1, "light", 0.0),),
    # bedroom
    "bed": _bed(2, wide=0.04), "king_bed": _bed(2, wide=0.04), "single_bed": _bed(1, wide=0.05),
    "bunk_bed": (
        rect(0, 0, 1, 1, "base", 0.03), rect(0.08, 0.04, 0.72, 0.92, "white", 0.04),
        rect(0.16, 0.08, 0.56, 0.14, "light", 0.05), rect(0.08, 0.32, 0.72, 0.64, "blue", 0.04),
        *(line(0.84, 0.35 + 0.1 * i, 0.98, 0.35 + 0.1 * i) for i in range(6)),
    ),
    "crib": (
        rect(0, 0, 1, 1, "wood", 0.05), rect(0.09, 0.05, 0.82, 0.9, "white", 0.05),
        rect(0.24, 0.1, 0.52, 0.14, "light", 0.05), rect(0.09, 0.4, 0.82, 0.55, "base", 0.05),
        *(line(0, 0.12 + 0.1 * i, 0.09, 0.12 + 0.1 * i) for i in range(8)),
        *(line(0.91, 0.12 + 0.1 * i, 1, 0.12 + 0.1 * i) for i in range(8)),
    ),
    "nightstand": (rect(0, 0, 1, 1, "base", 0.06), circle(0.5, 0.46, 0.26, "yellow"),
                   circle(0.5, 0.46, 0.09, "white")),
    "wardrobe": (
        rect(0, 0, 1, 1, "base", 0.02), line(0, 0.86, 1, 0.86), line(0.333, 0.86, 0.333, 1),
        line(0.667, 0.86, 0.667, 1), line(0.04, 0.42, 0.96, 0.42),
        *(line(0.075 + i * 0.085, 0.2, 0.085 + i * 0.085, 0.66) for i in range(11)),
    ),
    "dresser": (
        rect(0, 0, 1, 1, "base", 0.03), line(0, 0.82, 1, 0.82), line(0.5, 0.82, 0.5, 1),
        rect(0.1, 0.2, 0.22, 0.42, "light", 0.05), circle(0.78, 0.42, 0.18, "green"),
    ),
    "vanity": (
        rect(0, 0, 1, 1, "base", 0.04), oval(0.32, 0.06, 0.36, 0.3, "blue"),
        rect(0.08, 0.46, 0.14, 0.32, "pink", 0.05), circle(0.8, 0.6, 0.11, "red"),
        circle(0.9, 0.5, 0.08, "yellow"),
    ),
    # kitchen
    "stove": (
        rect(0, 0, 1, 1, "base", 0.05), rect(0.07, 0.07, 0.86, 0.74, "black", 0.05),
        *(mark for x in (0.29, 0.71) for y in (0.26, 0.62)
          for mark in (circle(x, y, 0.14, "gray"), circle(x, y, 0.05, "black"))),
        *(circle(0.2 + 0.2 * i, 0.91, 0.032, "black") for i in range(4)),
    ),
    "fridge": (
        rect(0, 0, 1, 1, "base", 0.05), line(0, 0.86, 1, 0.86), rect(0.08, 0.89, 0.05, 0.08,
                                                                     "deep", 0.0),
        *(line(0.5 - 0.17 * math.cos(math.radians(a)), 0.44 - 0.17 * math.sin(math.radians(a)),
               0.5 + 0.17 * math.cos(math.radians(a)), 0.44 + 0.17 * math.sin(math.radians(a)))
          for a in (30, 90, 150)),
    ),
    "sink": (
        rect(0, 0, 1, 1, "base", 0.03), rect(0.07, 0.2, 0.4, 0.62, "light", 0.08),
        circle(0.27, 0.52, 0.05, "deep"), line(0.27, 0.06, 0.27, 0.36),
        *(line(0.56 + 0.07 * i, 0.24, 0.56 + 0.07 * i, 0.8) for i in range(6)),
    ),
    "counter": (rect(0, 0, 1, 1, "base", 0.02), line(0, 0.93, 1, 0.93),
                rect(0.12, 0.2, 0.2, 0.44, "wood", 0.05), circle(0.8, 0.4, 0.14, "red"),
                circle(0.87, 0.52, 0.11, "orange")),
    "island": (rect(0, 0, 1, 1, "base", 0.04), rect(0.03, 0.06, 0.94, 0.88, "light", 0.04),
               circle(0.5, 0.5, 0.2, "white"), circle(0.45, 0.45, 0.08, "red"),
               circle(0.55, 0.47, 0.08, "yellow"), circle(0.5, 0.57, 0.08, "green")),
    "cupboard": (rect(0, 0, 1, 1, "base", 0.02), line(0, 0.8, 1, 0.8), line(0.5, 0.8, 0.5, 1),
                 circle(0.46, 0.9, 0.05, "deep"), circle(0.54, 0.9, 0.05, "deep")),
    "dishwasher": (rect(0, 0, 1, 1, "base", 0.05), line(0, 0.84, 1, 0.84),
                   rect(0.12, 0.12, 0.76, 0.6, "light", 0.05), circle(0.34, 0.42, 0.14, "white"),
                   circle(0.64, 0.42, 0.14, "white"), rect(0.3, 0.89, 0.4, 0.05, "deep", 0.0)),
    "microwave": (rect(0, 0, 1, 1, "base", 0.06), rect(0.08, 0.72, 0.6, 0.2, "gray", 0.04),
                  circle(0.84, 0.82, 0.07, "gray")),
    "dining": (
        *(m for x in (0.17, 0.42, 0.67) for m in _chair(x, 0, 0.16, 0.24, "up")),
        *(m for x in (0.17, 0.42, 0.67) for m in _chair(x, 0.76, 0.16, 0.24, "down")),
        rect(0.08, 0.2, 0.84, 0.6, "base", 0.05), circle(0.5, 0.5, 0.09, "green"),
        circle(0.5, 0.5, 0.04, "white"),
    ),
    "table": (rect(0, 0, 1, 1, "base", 0.06), rect(0.05, 0.08, 0.9, 0.84, "light", 0.05)),
    "round_table": (
        *_chair(0.37, 0, 0.26, 0.27, "up"), *_chair(0.37, 0.73, 0.26, 0.27, "down"),
        *_chair(0, 0.37, 0.27, 0.26, "left"), *_chair(0.73, 0.37, 0.27, 0.26, "right"),
        circle(0.5, 0.5, 0.32, "base"), circle(0.5, 0.5, 0.08, "green"),
    ),
    "chair": (rect(0, 0, 1, 1, "base", 0.14), rect(0, 0, 1, 0.2, "deep", 0.08)),
    "stool": (circle(0.5, 0.5, 0.5, "base"), circle(0.5, 0.5, 0.34, "light")),
    # bathroom
    "toilet": (
        rect(0, 0, 1, 0.3, "base", 0.08), oval(0.06, 0.26, 0.88, 0.74, "base"),
        oval(0.2, 0.38, 0.6, 0.52, "light"), circle(0.5, 0.14, 0.08, "gray"),
    ),
    "bidet": (rect(0.06, 0, 0.88, 0.4, "base", 0.14), oval(0.04, 0.14, 0.92, 0.86, "base"),
              oval(0.2, 0.3, 0.6, 0.58, "light"), circle(0.5, 0.56, 0.06, "gray")),
    "washbasin": (rect(0, 0, 1, 1, "base", 0.08), oval(0.2, 0.26, 0.6, 0.62, "light"),
                  circle(0.5, 0.58, 0.06, "gray"), line(0.5, 0.06, 0.5, 0.38)),
    "shower": (
        rect(0, 0, 1, 1, "light", 0.03), rect(0.05, 0.05, 0.9, 0.9, "", 0.03),
        circle(0.5, 0.5, 0.06, "gray"), circle(0.5, 0.16, 0.1, "white"),
        *(line(0.36 + 0.07 * i, 0.32, 0.34 + 0.08 * i, 0.42) for i in range(5)),
    ),
    "bathtub": (rect(0, 0, 1, 1, "base", 0.12), rect(0.05, 0.11, 0.9, 0.78, "blue", 0.34),
                circle(0.13, 0.5, 0.05, "gray"), line(0.02, 0.38, 0.1, 0.38),
                line(0.02, 0.62, 0.1, 0.62)),
    # laundry
    "washer": (rect(0, 0, 1, 1, "base", 0.06), rect(0.08, 0.07, 0.84, 0.14, "light", 0.03),
               circle(0.2, 0.14, 0.045, "gray"), circle(0.5, 0.6, 0.32, "gray"),
               circle(0.5, 0.6, 0.22, "blue")),
    "dryer": (rect(0, 0, 1, 1, "base", 0.06), rect(0.08, 0.07, 0.84, 0.14, "light", 0.03),
              circle(0.8, 0.14, 0.045, "black"), circle(0.5, 0.6, 0.32, "light"),
              circle(0.5, 0.6, 0.2, "orange")),
    "laundry_sink": (
        rect(0, 0, 1, 1, "base", 0.05), rect(0.1, 0.18, 0.8, 0.72, "light", 0.08),
        *(line(0.18, 0.5 + 0.07 * i, 0.82, 0.5 + 0.07 * i) for i in range(5)),
        circle(0.5, 0.3, 0.05, "gray"),
    ),
    "clothesline": (
        rect(0, 0, 1, 1, "", 0.02), *(line(0, 0.2 * i, 1, 0.2 * i) for i in range(1, 5)),
        rect(0.08, 0.12, 0.18, 0.5, "blue", 0.02), rect(0.34, 0.3, 0.14, 0.56, "red", 0.02),
        rect(0.6, 0.14, 0.26, 0.46, "yellow", 0.02),
    ),
    "water_heater": (circle(0.5, 0.5, 0.5, "base"), circle(0.5, 0.5, 0.36, "light"),
                     circle(0.36, 0.5, 0.06, "red"), circle(0.64, 0.5, 0.06, "blue")),
    "ironing": (
        shape(0, 0.1, 0.72, 0.02, 0.92, 0.26, 1, 0.5, 0.92, 0.74, 0.72, 0.98, 0, 0.9),
        rect(0.1, 0.28, 0.16, 0.44, "gray", 0.08),
    ),
    # office and play
    "desk": (
        rect(0, 0, 1, 1, "base", 0.03), rect(0.3, 0.1, 0.4, 0.09, "black", 0.02),
        rect(0.33, 0.52, 0.3, 0.2, "white", 0.03), circle(0.71, 0.62, 0.05, "white"),
        rect(0.06, 0.3, 0.14, 0.4, "white", 0.0),
    ),
    "corner_desk": (
        shape(0, 0, 1, 0, 1, 0.42, 0.4, 0.42, 0.4, 1, 0, 1),
        rect(0.45, 0.05, 0.32, 0.05, "black", 0.01), rect(0.48, 0.22, 0.24, 0.1, "white", 0.02),
        rect(0.08, 0.6, 0.18, 0.2, "white", 0.0), circle(0.2, 0.2, 0.07, "green"),
    ),
    "office_chair": (
        *_around(5, 0.42, 0.06, _WHEEL, math.pi / 2), circle(0.5, 0.52, 0.34, "base"),
        rect(0.18, 0.08, 0.64, 0.17, "deep", 0.08), rect(0.08, 0.34, 0.1, 0.34, "deep", 0.05),
        rect(0.82, 0.34, 0.1, 0.34, "deep", 0.05),
    ),
    "printer": (rect(0, 0, 1, 1, "base", 0.08), rect(0.2, 0.52, 0.6, 0.44, "white", 0.0),
                line(0.1, 0.48, 0.9, 0.48), circle(0.86, 0.2, 0.05, "green")),
    "cabinet": (rect(0, 0, 1, 1, "base", 0.02), line(0, 0.82, 1, 0.82), line(0.5, 0, 0.5, 1),
                rect(0.18, 0.87, 0.14, 0.06, "deep", 0.0), rect(0.68, 0.87, 0.14, 0.06, "deep",
                                                                0.0)),
    "treadmill": (
        rect(0.06, 0.12, 0.88, 0.88, "gray", 0.05), rect(0.17, 0.2, 0.66, 0.76, "base", 0.03),
        rect(0, 0, 1, 0.16, "deep", 0.05), *(line(0.17, 0.3 + 0.1 * i, 0.83, 0.3 + 0.1 * i)
                                            for i in range(7)),
    ),
    "bike": (rect(0.3, 0.02, 0.4, 0.96, "gray", 0.1), circle(0.5, 0.3, 0.32, "base"),
             circle(0.5, 0.3, 0.16, "light"), oval(0.28, 0.66, 0.44, 0.24, "deep"),
             rect(0.02, 0.1, 0.96, 0.07, "deep", 0.03)),
    "pool_table": (
        rect(0, 0, 1, 1, "wood", 0.05), rect(0.08, 0.045, 0.84, 0.91, "base", 0.01),
        *(circle(x, y, 0.055, "black") for x in (0.08, 0.92) for y in (0.045, 0.5, 0.955)),
        *(circle(0.38 + 0.12 * i, 0.24, 0.03, t) for i, t in enumerate(("red", "yellow", "blue"))),
        circle(0.44, 0.275, 0.03, "purple"), circle(0.56, 0.275, 0.03, "orange"),
        circle(0.5, 0.31, 0.03, "black"), circle(0.5, 0.74, 0.03, "white"),
    ),
    "pet_bed": (oval(0, 0, 1, 1, "base"), oval(0.14, 0.18, 0.72, 0.68, "light"),
                circle(0.5, 0.58, 0.09, "deep"), *(circle(0.38 + 0.08 * i, 0.4 - 0.04 *
                                                         (i in (1, 2)), 0.04, "deep")
                                                 for i in range(4))),
    # outside
    "car": (
        rect(0.02, 0.0, 0.96, 1.0, "base", 0.26), rect(0.0, 0.14, 0.05, 0.14, "black", 0.02),
        rect(0.95, 0.14, 0.05, 0.14, "black", 0.02), rect(0.0, 0.72, 0.05, 0.14, "black", 0.02),
        rect(0.95, 0.72, 0.05, 0.14, "black", 0.02),
        shape(0.14, 0.32, 0.86, 0.32, 0.8, 0.42, 0.2, 0.42, fill="blue"),
        rect(0.18, 0.43, 0.64, 0.3, "light", 0.08),
        shape(0.2, 0.74, 0.8, 0.74, 0.86, 0.83, 0.14, 0.83, fill="blue"),
        oval(0.1, 0.02, 0.18, 0.04, "yellow"), oval(0.72, 0.02, 0.18, 0.04, "yellow"),
    ),
    "motorcycle": (
        rect(0.4, 0.0, 0.2, 0.26, "black", 0.08), rect(0.38, 0.74, 0.24, 0.26, "black", 0.08),
        rect(0.02, 0.2, 0.96, 0.045, "gray", 0.03), oval(0.24, 0.24, 0.52, 0.3, "base"),
        rect(0.32, 0.5, 0.36, 0.34, "dark", 0.12), circle(0.5, 0.17, 0.09, "yellow"),
    ),
    "bicycle": (
        rect(0.44, 0.0, 0.12, 0.38, "black", 0.05), rect(0.44, 0.62, 0.12, 0.38, "black", 0.05),
        rect(0.46, 0.2, 0.08, 0.6, "base", 0.02), rect(0.0, 0.2, 1, 0.04, "gray", 0.03),
        oval(0.36, 0.6, 0.28, 0.16, "dark"), rect(0.22, 0.47, 0.56, 0.04, "gray", 0.02),
    ),
    "pool": (
        rect(0, 0, 1, 1, "white", 0.08), rect(0.06, 0.03, 0.88, 0.94, "base", 0.07),
        *(line(0.2 + 0.1 * (i % 2), 0.16 + 0.15 * i, 0.28 + 0.1 * (i % 2), 0.145 + 0.15 * i,
               0.36 + 0.1 * (i % 2), 0.16 + 0.15 * i, 0.44 + 0.1 * (i % 2), 0.145 + 0.15 * i)
          for i in range(6)),
        *(line(0.66, 0.06 + 0.02 * i, 0.86, 0.06 + 0.02 * i) for i in range(4)),
    ),
    "grill": (rect(0, 0, 1, 1, "base", 0.03), rect(0.14, 0.26, 0.72, 0.66, "black", 0.03),
              *(line(0.2 + 0.075 * i, 0.32, 0.2 + 0.075 * i, 0.86) for i in range(9)),
              oval(0.28, 0.42, 0.16, 0.2, "red"), oval(0.54, 0.54, 0.18, 0.2, "red")),
    "tree": (
        *_around(9, 0.33, 0.17, "base"), circle(0.5, 0.5, 0.36, "base"),
        *_around(6, 0.19, 0.12, "light", 0.5), circle(0.5, 0.5, 0.06, "dark"),
    ),
    "bush": (*_around(6, 0.27, 0.22, "base"), *_around(3, 0.13, 0.15, "light", 0.9),
             circle(0.36, 0.4, 0.05, "pink"), circle(0.62, 0.58, 0.05, "pink"),
             circle(0.6, 0.34, 0.05, "pink")),
    "bench": (rect(0, 0, 1, 1, "base", 0.05), line(0, 0.25, 1, 0.25), line(0, 0.5, 1, 0.5),
              line(0, 0.75, 1, 0.75)),
    "lounger": (rect(0, 0, 1, 1, "base", 0.14), rect(0.1, 0.03, 0.8, 0.3, "light", 0.1),
                rect(0.2, 0.05, 0.6, 0.1, "blue", 0.05), line(0.06, 0.36, 0.94, 0.36),
                line(0.06, 0.56, 0.94, 0.56), line(0.06, 0.76, 0.94, 0.76)),
    "hammock": (
        shape(0.5, 0, 0.92, 0.2, 1, 0.5, 0.92, 0.8, 0.5, 1, 0.08, 0.8, 0, 0.5, 0.08, 0.2),
        line(0.5, 0, 0.34, 0.24, 0.3, 0.5, 0.34, 0.76, 0.5, 1),
        line(0.5, 0, 0.66, 0.24, 0.7, 0.5, 0.66, 0.76, 0.5, 1), line(0.5, 0, 0.5, 1),
    ),
    "parasol": (
        shape(*(v for i in range(8) for v in (0.5 + 0.5 * math.cos(math.pi * (i + 0.5) / 4),
                                             0.5 + 0.5 * math.sin(math.pi * (i + 0.5) / 4)))),
        *(shape(0.5, 0.5, *(v for j in (i, i + 1) for v in (
            0.5 + 0.5 * math.cos(math.pi * (j + 0.5) / 4),
            0.5 + 0.5 * math.sin(math.pi * (j + 0.5) / 4))), fill="white") for i in (0, 2, 4, 6)),
        circle(0.5, 0.5, 0.05, "deep"),
    ),
    "doghouse": (rect(0, 0, 0.5, 1, "base", 0.02), rect(0.5, 0, 0.5, 1, "light", 0.02),
                 line(0.5, 0, 0.5, 1), oval(0.32, 0.9, 0.36, 0.14, "black")),
    # the building itself
    "spiral_stairs": (
        circle(0.5, 0.5, 0.5, "light"),
        *(line(0.5, 0.5, 0.5 + 0.5 * math.cos(math.radians(a)), 0.5 + 0.5 * math.sin(
            math.radians(a))) for a in range(0, 330, 24)),
        circle(0.5, 0.5, 0.09, "base"),
    ),
    "elevator": (rect(0, 0, 1, 1, "base", 0.0), rect(0.1, 0.1, 0.8, 0.76, "light", 0.0),
                 line(0.1, 0.1, 0.9, 0.86), line(0.9, 0.1, 0.1, 0.86), line(0.2, 0.96, 0.8, 0.96),
                 line(0.5, 0.92, 0.5, 1)),
    "column": (rect(0, 0, 1, 1, "deep", 0.0), line(0, 0, 1, 1), line(1, 0, 0, 1)),
    "box": (rect(0, 0, 1, 1, "base", 0.04), line(0, 0.5, 1, 0.5), rect(0.4, 0.42, 0.2, 0.16,
                                                                      "light", 0.0)),
}  # fmt: skip


def _stairs(w: float, h: float) -> tuple[Mark, ...]:
    count = max(3, round(h / max(w, 1) * 3.6))
    return (
        rect(0, 0, 1, 1, "light", 0.0),
        *(line(0, i / count, 1, i / count) for i in range(1, count)),
        line(0.5, 0.95, 0.5, 0.06),
        line(0.36, 0.06 + 0.14 * w / h, 0.5, 0.06, 0.64, 0.06 + 0.14 * w / h),
    )


def marks_of(kind: str, w: float, h: float) -> Sequence[Mark]:
    if kind == "stairs":
        return _stairs(w, h)
    return MARKS.get(kind, MARKS["box"])


@lru_cache(maxsize=256)
def _paints(tone: str, dark: bool) -> dict[str, QColor]:
    shades = SHADES[dark]
    base = QColor(shades[tone])
    return {
        **{name: QColor(value) for name, value in shades.items()},
        "base": base,
        "light": _towards(base, QColor("#FFFFFF"), 0.12 if dark else 0.42),
        "deep": _towards(base, QColor("#1B2338"), 0.34 if dark else 0.16),
    }


def _towards(one: QColor, other: QColor, share: float) -> QColor:
    return QColor(*(round(a + (b - a) * share) for a, b in zip(
        one.getRgb()[:3], other.getRgb()[:3], strict=True)))  # type: ignore[index]  # fmt: skip


def shade(thing: Thing | None, name: str, *, dark: bool) -> QColor:
    """One of the colors of a piece."""
    tone = "gray" if thing is None else thing.color or kind_of(thing.kind).tone
    return _paints(tone, dark)[name]


def paint(
    p: QPainter, kind: str, w: float, h: float, t: Tokens, *, tone: str = "",
    ink: QColor, colored: bool = True, filled: bool = True, width: float = 1.1,
) -> None:  # fmt: skip
    """The piece from the corner of its back, ``w`` by ``h`` on the screen. ``colored``: with its
    colors, or as in a drawing of an architect; ``filled``: or only the lines, over the map."""
    pencil = QPen(ink, width)
    pencil.setCosmetic(True)
    pencil.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    paints = _paints(tone or kind_of(kind).tone, t.dark)
    plain = QColor(t.surface)
    short = min(w, h)
    small = short < 9
    p.setPen(pencil)
    for index, mark in enumerate(marks_of(kind, w, h)):
        if small and index:
            break  # from far away, only what it takes of the floor
        if not mark.fill or not filled:
            p.setBrush(Qt.BrushStyle.NoBrush)
        else:
            p.setBrush(paints[mark.fill] if colored else plain)
        at = mark.at
        if mark.what == "rect":
            box = QRectF(at[0] * w, at[1] * h, at[2] * w, at[3] * h)
            round_ = mark.soft * short
            p.drawRoundedRect(box, round_, round_)
        elif mark.what == "oval":
            p.drawEllipse(QRectF(at[0] * w, at[1] * h, at[2] * w, at[3] * h))
        elif mark.what == "round":
            p.drawEllipse(QPointF(at[0] * w, at[1] * h), at[2] * short, at[2] * short)
        else:
            points = QPolygonF([QPointF(at[i] * w, at[i + 1] * h) for i in range(0, len(at), 2)])
            if mark.what == "line":
                p.drawPolyline(points)
            else:
                p.drawPolygon(points)


def outline(kind: str, w: float, h: float) -> QPainterPath:
    """What it takes of the floor: for the shadow and for the walls of its volume."""
    path = QPainterPath()
    first = marks_of(kind, w, h)[0]
    at = first.at
    if first.what == "shape":
        path.addPolygon(QPolygonF([QPointF(at[i] * w, at[i + 1] * h)
                                   for i in range(0, len(at), 2)]))  # fmt: skip
        path.closeSubpath()
    elif first.what == "round" and at[2] >= 0.49:
        path.addEllipse(QPointF(at[0] * w, at[1] * h), at[2] * min(w, h), at[2] * min(w, h))
    else:
        path.addRect(QRectF(0, 0, w, h))
    return path


__all__ = ["MARKS", "SHADES", "Mark", "marks_of", "outline", "paint", "shade"]
