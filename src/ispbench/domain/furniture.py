"""What there is to put in a home: the size each piece usually has, how tall it is and its usual
color. Only some of them matter to the signal; the rest is for the home to look like the home."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Kind:
    id: str
    group: str
    size: tuple[int, int]
    """Width and depth, in millimeters: its back is at the top."""
    tall: int
    tone: str
    """Its usual color, one of ``TONES``."""


TONES = (
    "", "wood", "dark", "white", "gray", "black", "beige", "red", "orange", "yellow", "green",
    "blue", "purple", "pink",
)  # fmt: skip
"""The colors there are to choose. The empty one is the usual of each piece."""
GROUPS = ("living", "bedroom", "kitchen", "bathroom", "laundry", "office", "outside", "more")


def _group(
    name: str, *rows: tuple[str, tuple[int, int], int, str]
) -> tuple[Kind, ...]:  # fmt: skip
    return tuple(Kind(key, name, size, tall, tone) for key, size, tall, tone in rows)


KINDS: tuple[Kind, ...] = (
    *_group("living",
        ("sofa", (2100, 900), 800, "gray"), ("corner_sofa", (2700, 1800), 800, "gray"),
        ("armchair", (850, 850), 850, "orange"), ("coffee_table", (1100, 600), 400, "wood"),
        ("tv", (1800, 420), 1250, "dark"), ("bookcase", (1200, 350), 1900, "wood"),
        ("rug", (2400, 1700), 10, "beige"), ("piano", (1500, 620), 1200, "black"),
        ("fireplace", (1300, 450), 1200, "red"), ("lamp", (420, 420), 1600, "yellow"),
        ("plant", (500, 500), 900, "green"), ("aquarium", (1000, 400), 1200, "blue"),
        ("mirror", (1200, 60), 1800, "blue"),
    ),
    *_group("bedroom",
        ("bed", (1580, 1980), 550, "blue"), ("king_bed", (1930, 2030), 550, "purple"),
        ("single_bed", (880, 1880), 550, "green"), ("bunk_bed", (980, 1980), 1650, "wood"),
        ("crib", (700, 1300), 950, "pink"), ("nightstand", (450, 400), 550, "wood"),
        ("wardrobe", (1800, 600), 2200, "wood"), ("dresser", (1200, 450), 900, "wood"),
        ("vanity", (1000, 450), 1400, "white"),
    ),
    *_group("kitchen",
        ("stove", (600, 600), 900, "gray"), ("fridge", (700, 700), 1800, "white"),
        ("sink", (1200, 550), 900, "gray"), ("counter", (1800, 600), 900, "beige"),
        ("island", (1800, 900), 900, "beige"), ("cupboard", (1200, 350), 2100, "wood"),
        ("dishwasher", (600, 600), 850, "white"), ("microwave", (500, 380), 1250, "black"),
        ("dining", (1900, 1700), 760, "wood"), ("table", (1400, 900), 760, "wood"),
        ("round_table", (1700, 1700), 760, "wood"), ("chair", (450, 480), 850, "wood"),
        ("stool", (380, 380), 700, "dark"),
    ),
    *_group("bathroom",
        ("toilet", (400, 650), 420, "white"), ("bidet", (380, 580), 400, "white"),
        ("washbasin", (700, 480), 850, "white"), ("shower", (900, 900), 2000, "blue"),
        ("bathtub", (1700, 750), 550, "white"),
    ),
    *_group("laundry",
        ("washer", (600, 600), 850, "white"), ("dryer", (600, 600), 850, "gray"),
        ("laundry_sink", (600, 550), 900, "white"), ("clothesline", (1800, 600), 1100, "gray"),
        ("water_heater", (550, 550), 1500, "white"), ("ironing", (1250, 380), 900, "blue"),
    ),
    *_group("office",
        ("desk", (1200, 600), 750, "wood"), ("corner_desk", (1600, 1400), 750, "wood"),
        ("office_chair", (620, 620), 1000, "black"), ("printer", (450, 400), 900, "gray"),
        ("cabinet", (900, 400), 1300, "gray"), ("treadmill", (850, 1800), 1300, "black"),
        ("bike", (550, 1150), 1200, "black"), ("pool_table", (1500, 2700), 800, "green"),
        ("pet_bed", (750, 600), 200, "beige"),
    ),
    *_group("outside",
        ("car", (1800, 4300), 1450, "red"), ("motorcycle", (780, 2050), 1100, "blue"),
        ("bicycle", (560, 1750), 1050, "orange"), ("pool", (3000, 6000), 10, "blue"),
        ("grill", (1000, 650), 1800, "red"), ("tree", (2600, 2600), 3000, "green"),
        ("bush", (1000, 1000), 700, "green"), ("bench", (1500, 480), 450, "wood"),
        ("lounger", (700, 1900), 400, "white"), ("hammock", (950, 2500), 700, "orange"),
        ("parasol", (2400, 2400), 2300, "yellow"), ("doghouse", (800, 950), 800, "red"),
    ),
    *_group("more",
        ("stairs", (900, 2700), 2700, "wood"), ("spiral_stairs", (1600, 1600), 2700, "gray"),
        ("elevator", (1500, 1500), 2700, "gray"), ("column", (300, 300), 2700, "gray"),
        ("box", (600, 600), 600, "beige"),
    ),
)  # fmt: skip
BY_ID: Mapping[str, Kind] = {k.id: k for k in KINDS}
THINGS = tuple(BY_ID)
SIZES: Mapping[str, tuple[int, int]] = {k.id: k.size for k in KINDS}
IN_THE_WAY = ("fridge", "mirror", "aquarium", "elevator", "water_heater")
"""What stops a signal like a wall: sheets of metal, and tanks of water."""
FINISHES = (
    "", "wood", "herringbone", "tile", "small_tile", "checker", "marble", "stone", "concrete",
    "carpet", "deck", "grass",
)  # fmt: skip
"""What the floor of a room is covered with. The empty one is the plain paper."""


def kind_of(name: str) -> Kind:
    return BY_ID.get(name, BY_ID["box"])


__all__ = [
    "BY_ID", "FINISHES", "GROUPS", "IN_THE_WAY", "KINDS", "SIZES", "THINGS", "TONES", "Kind",
    "kind_of",
]  # fmt: skip
