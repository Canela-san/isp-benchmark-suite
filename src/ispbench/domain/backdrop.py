"""The picture under the drawing: the plan of the building, a screenshot or a photo of it."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from ispbench.domain.floorplan import MAX_MM

MAX_BYTES = 24_000_000


@dataclass(frozen=True, slots=True, kw_only=True)
class Placing:
    """Where the picture is on the plan. A pixel of it is ``scale`` millimeters."""

    x: float = 0.0
    y: float = 0.0
    """Its center, in millimeters."""
    scale: float = 10.0
    angle: float = 0.0
    fade: int = 50
    """How much of it shows, from 5 to 100."""
    locked: bool = True
    shown: bool = True

    def __post_init__(self) -> None:
        numbers = (self.x, self.y, self.scale, self.angle)
        if not all(math.isfinite(v) for v in numbers) or abs(self.x) > 2 * MAX_MM \
                or abs(self.y) > 2 * MAX_MM or not 0.01 <= self.scale <= 2000:  # fmt: skip
            raise ValueError("the picture is out of place")
        if not 5 <= self.fade <= 100:
            raise ValueError("the picture shows from 5 to 100 percent")

    def text(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))

    def rescaled(self, a: Sequence[float], b: Sequence[float], size: float) -> Placing:
        """The picture as big as needed for ``a`` and ``b``, two places on it, to be ``size``
        apart. ``a`` stays where it is."""
        now = math.dist(a, b)
        if now <= 0 or size <= 0:
            return self
        by = size / now
        return Placing(
            x=a[0] + (self.x - a[0]) * by, y=a[1] + (self.y - a[1]) * by, scale=self.scale * by,
            angle=self.angle, fade=self.fade, locked=self.locked, shown=self.shown,
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class Backdrop:
    plan_id: str
    floor: str
    image: bytes
    place: Placing


def read_placing(text: str) -> Placing:
    data = json.loads(text)
    return Placing(
        x=float(data["x"]), y=float(data["y"]), scale=float(data["scale"]),
        angle=float(data.get("angle", 0)), fade=int(data.get("fade", 50)),
        locked=bool(data.get("locked", True)), shown=bool(data.get("shown", True)),
    )  # fmt: skip


__all__ = ["MAX_BYTES", "Backdrop", "Placing", "read_placing"]
