"""How much each material takes from the signal (docs/metodologia.md, "Mapa da casa").

The losses are the middle of the ranges installers work with, in 5 GHz, and only the order of
magnitude is to be trusted: a brick wall takes some 17 dB, a sheet of glass a few. The map does not
subtract them from anything. It uses them to know how much a wall keeps two places apart: through a
drywall the numbers of one side say a lot about the other; through a slab, almost nothing.
"""

from __future__ import annotations

from collections.abc import Mapping

WALL_M = 4.0
"""What going through a wall of unknown material adds to the way, in meters: as one of brick."""

LOSS_DB: Mapping[str, float] = {
    "glass": 3.5,
    "wood": 5.0,
    "drywall": 7.5,
    "brick": 17.5,
    "block": 18.0,
    "brick2": 22.5,
    "low_e": 25.0,
    "concrete": 28.0,
    "metal": 30.0,
    "concrete2": 45.0,
    "reinforced": 50.0,
}


def weight(material: str) -> float:
    """In meters of way."""
    return WALL_M * LOSS_DB.get(material, LOSS_DB["brick"]) / LOSS_DB["brick"]


__all__ = ["LOSS_DB", "WALL_M", "weight"]
