"""The floor plan of a home: its floors, and on each one the walls, what opens in them, the rooms
they close and the things that stand there (docs/plano/14-planta-e-mapa.md).

Everything is in whole **millimeters**: what the person types is what is kept, and no sum changes
it. Walls share their corners: moving a corner moves every wall that ends there, and that is what
lets a plan be corrected without opening gaps. No wall crosses another except at a corner (see
``plan_edit.woven``).

Only data here: the shapes it makes are in ``plan_shapes``, and the ways to change it in
``plan_edit``. The map of the home (``analysis.heatmap``) works in meters.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from ispbench.domain.clock import format_utc, parse_utc
from ispbench.domain.furniture import FINISHES, SIZES, THINGS, TONES

Point = tuple[float, float]
"""Meters to the right and down from the corner of the drawing: where a run was made."""
Mm = tuple[int, int]
"""The same place in the drawing, in millimeters."""

MAX_PARTS = 4000
MAX_FLOORS = 12
MAX_STAYS = 60
MAX_MM = 1_000_000
MAX_NAME = 60
MAX_TEXT = 400
THICK = 150
"""A wall of brick with plaster on both sides, the usual one here."""
SLAB = "concrete"

MATERIALS = (
    "", "drywall", "wood", "brick", "brick2", "block", "concrete", "concrete2", "reinforced",
    "glass", "metal", "open", "low", "rail",
)  # fmt: skip
"""What a wall is made of; the first is "do not know". The last three are no wall for the signal: a
line that only parts two rooms, a low wall and a railing."""
OVER = ("open", "low", "rail")
LEAVES = ("", "wood", "glass", "metal", "low_e")
"""What a door or a window is made of. ``low_e``: the metallized glass that saves energy."""
DOORS = ("door", "double", "sliding", "folding", "gap", "garage")
WINDOWS = ("window", "wide_window")
OPENINGS = (*DOORS, *WINDOWS)
WIDTHS = {
    "door": 800, "double": 1400, "sliding": 1600, "folding": 800, "gap": 900, "garage": 2600,
    "window": 1200, "wide_window": 2000,
}  # fmt: skip
DEVICES = ("router", "repeater", "socket", "computer")
SLABS = ("concrete", "wood", "")
MEASURES = ("axis", "inside", "outside")


@dataclass(frozen=True, slots=True)
class Wall:
    id: str
    a: str
    b: str
    """The corners it goes between."""
    thick: int = THICK
    material: str = ""
    """Empty: that of the whole home."""

    @property
    def over(self) -> bool:
        """The signal goes over it, and so does the eye."""
        return self.material in OVER


@dataclass(frozen=True, slots=True)
class Opening:
    """A door or a window. It belongs to its wall: goes along with it, and never out of it."""

    id: str
    wall: str
    kind: str
    at: int
    """From the corner ``a`` of the wall to where it starts."""
    width: int
    far_hinge: bool = False
    """The leaf turns on the end closer to ``b``."""
    other_side: bool = False
    """It opens to the right of who goes from ``a`` to ``b``, instead of to the left."""
    material: str = ""

    @property
    def is_window(self) -> bool:
        return self.kind in WINDOWS

    @property
    def middle(self) -> float:
        return self.at + self.width / 2


@dataclass(frozen=True, slots=True)
class Room:
    """A name for the place some walls close: the one ``inside`` is in."""

    id: str
    name: str
    inside: Mm
    label: Mm | None = None
    """Where the name is written, when the person moved it."""
    finish: str = ""
    """What its floor is covered with."""

    @property
    def at(self) -> Mm:
        return self.label or self.inside


@dataclass(frozen=True, slots=True)
class Stay:
    """Where a device was before it was taken to another place."""

    until: str
    """The moment it left, in UTC."""
    at: Mm
    floor: str


@dataclass(frozen=True, slots=True)
class Device:
    id: str
    kind: str
    at: Mm
    name: str = ""
    before: tuple[Stay, ...] = ()
    """The oldest first. What was measured then was measured with it there."""
    since: str = ""
    """When it came to the home, in UTC; nothing for one that was always there."""

    def place(self, moment: str, floor: str) -> tuple[Mm, str] | None:
        """Where it was at a moment, and on which floor; ``floor`` is the one it is on now."""
        if self.since and moment < self.since:
            return None
        for stay in self.before:
            if moment < stay.until:
                return stay.at, stay.floor
        return self.at, floor


@dataclass(frozen=True, slots=True)
class Thing:
    """Furniture, to know where one is; some of it also stands in the way of the signal."""

    id: str
    kind: str
    at: Mm
    """Its center."""
    size: Mm
    angle: int = 0
    color: str = ""
    """Empty: the usual one of its kind."""
    flip: bool = False
    """Its left and its right changed places."""


@dataclass(frozen=True, slots=True)
class Note:
    id: str
    text: str
    at: Mm


@dataclass(frozen=True, slots=True)
class Dimension:
    """A measure that stays on the drawing."""

    id: str
    a: Mm
    b: Mm
    off: int = 0
    """How far beside the two points its line is drawn."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Floor:
    id: str
    name: str = ""
    corners: Mapping[str, Mm] = field(default_factory=dict)
    walls: tuple[Wall, ...] = ()
    openings: tuple[Opening, ...] = ()
    rooms: tuple[Room, ...] = ()
    devices: tuple[Device, ...] = ()
    things: tuple[Thing, ...] = ()
    notes: tuple[Note, ...] = ()
    dimensions: tuple[Dimension, ...] = ()
    slab: str = SLAB
    """What is between this floor and the one below."""

    @property
    def empty(self) -> bool:
        return not (self.walls or self.rooms or self.devices or self.things or self.notes)

    def wall(self, wall_id: str) -> Wall | None:
        return next((w for w in self.walls if w.id == wall_id), None)

    def ends(self, wall: Wall) -> tuple[Mm, Mm]:
        return self.corners[wall.a], self.corners[wall.b]

    def length(self, wall: Wall) -> float:
        """Along its middle, from corner to corner."""
        return math.dist(*self.ends(wall))

    @property
    def routers(self) -> tuple[Device, ...]:
        """What the Wi-Fi comes out of."""
        return tuple(d for d in self.devices if d.kind in ("router", "repeater"))

    @property
    def placed(self) -> list[Placed]:
        return [*self.devices, *self.things, *self.notes]

    def ids(self) -> set[str]:
        return {
            *self.corners,
            *(p.id for group in PARTS for p in getattr(self, group)),
        }

    def new_id(self, letter: str) -> str:
        """The next name with this letter: ``w12``."""
        taken = [int(i[1:]) for i in self.ids() if i[:1] == letter and i[1:].isdecimal()]
        return f"{letter}{max(taken, default=0) + 1}"


Placed = Device | Thing | Note
"""What stands at one place, by itself."""
PARTS = ("walls", "openings", "rooms", "devices", "things", "notes", "dimensions")


@dataclass(frozen=True, slots=True, kw_only=True)
class FloorPlan:
    id: str
    title: str
    floors: tuple[Floor, ...] = (Floor(id="f1"),)
    thick: int = THICK
    """Of the next wall."""
    material: str = ""
    """Of the walls that do not say theirs."""
    measure: str = "inside"
    """How the person measures a wall: a tape goes from face to face, inside the room."""
    created_at: str
    updated_at: str

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("a floor plan needs a title")
        if not self.floors or len(self.floors) > MAX_FLOORS:
            raise ValueError("a floor plan has from one to a dozen floors")
        if len({f.id for f in self.floors}) != len(self.floors):
            raise ValueError("two floors with the same id")
        _check_sizes((self.thick,))
        for floor in self.floors:
            _check(floor)

    @property
    def empty(self) -> bool:
        return all(f.empty for f in self.floors)

    def floor(self, floor_id: str | None) -> Floor:
        """The one asked for, or the first: runs made before there were floors do not say one."""
        return next((f for f in self.floors if f.id == floor_id), self.floors[0])

    def with_floor(self, floor: Floor) -> FloorPlan:
        return replace(self, floors=tuple(floor if f.id == floor.id else f for f in self.floors))

    def room_names(self) -> list[str]:
        """Without repeating the ones written twice."""
        found: dict[str, str] = {}
        for room in (r for f in self.floors for r in f.rooms):
            found.setdefault(room.name.casefold(), room.name)
        return list(found.values())

    def drawing(self) -> str:
        """The drawing as stored. What is as usual is left out."""
        data = {
            "version": 2,
            "unit": "mm",
            "thick": self.thick,
            "material": self.material,
            "measure": self.measure,
            "floors": [_written(f) for f in self.floors],
        }
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


# --- what is accepted -----------------------------------------------------------------------------


def _check(floor: Floor) -> None:
    parts = [p for group in PARTS for p in getattr(floor, group)]
    if len(parts) + len(floor.corners) > MAX_PARTS:
        raise ValueError("the floor plan has too many parts")
    ids = [*floor.corners, *(p.id for p in parts)]
    if len(set(ids)) != len(ids):
        raise ValueError("two parts of the floor plan with the same id")
    if len(floor.name) > MAX_NAME:
        raise ValueError("the name of the floor is too long")
    places = [
        *floor.corners.values(),
        *(p.at for p in floor.placed),
        *(p for r in floor.rooms for p in (r.inside, r.at)),
        *(p for d in floor.dimensions for p in (d.a, d.b)),
    ]
    if any(abs(v) > MAX_MM for p in places for v in p):
        raise ValueError("the floor plan has a point out of place")
    if any(w.a not in floor.corners or w.b not in floor.corners or w.a == w.b
           for w in floor.walls):  # fmt: skip
        raise ValueError("a wall goes from one corner to another")
    walls = {w.id for w in floor.walls}
    if any(o.wall not in walls for o in floor.openings):
        raise ValueError("a door needs a wall")
    _check_sizes(w.thick for w in floor.walls)
    _check_sizes(o.width for o in floor.openings)
    _check_sizes(v for t in floor.things for v in t.size)
    if any(abs(v) > MAX_MM for v in (*(o.at for o in floor.openings),
                                     *(d.off for d in floor.dimensions))):  # fmt: skip
        raise ValueError("the floor plan has a point out of place")
    if any(not r.name.strip() or len(r.name) > MAX_NAME for r in floor.rooms):
        raise ValueError("a room needs a name")
    if any(len(d.name) > MAX_NAME for d in floor.devices):
        raise ValueError("the name of a device is too long")
    if any(not n.text.strip() or len(n.text) > MAX_TEXT for n in floor.notes):
        raise ValueError("a note needs a text")


def _moment(value: Any) -> str:
    return format_utc(parse_utc(str(value)))


def _stays(found: Any) -> tuple[Stay, ...]:
    if len(found) > MAX_STAYS:
        raise ValueError("a device did not move that many times")
    stays = (Stay(_moment(s["until"]), _place(s["at"]), str(s.get("floor", ""))) for s in found)
    return tuple(sorted(stays, key=lambda s: s.until))


def _check_sizes(sizes: Iterable[int]) -> None:
    if any(not 1 <= size <= MAX_MM for size in sizes):
        raise ValueError("the floor plan has a size out of place")


# --- written and read -----------------------------------------------------------------------------


def _written(floor: Floor) -> dict[str, Any]:
    def spare(data: dict[str, Any]) -> dict[str, Any]:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in data.items()
                if v is not None and v is not False and v != "" and v != []}  # fmt: skip

    return {
        "id": floor.id,
        "name": floor.name,
        "slab": floor.slab,
        "corners": {k: list(v) for k, v in floor.corners.items()},
        "walls": [
            spare({"id": w.id, "from": w.a, "to": w.b, "thick": w.thick, "material": w.material})
            for w in floor.walls
        ],
        "openings": [
            spare({"id": o.id, "wall": o.wall, "kind": o.kind, "at": o.at, "width": o.width,
                   "far_hinge": o.far_hinge, "other_side": o.other_side, "material": o.material})
            for o in floor.openings
        ],
        "rooms": [
            spare({"id": r.id, "name": r.name, "inside": r.inside, "label": r.label,
                   "finish": r.finish})
            for r in floor.rooms
        ],
        "devices": [
            spare({"id": d.id, "kind": d.kind, "at": d.at, "name": d.name, "since": d.since,
                   "before": [{"until": s.until, "at": s.at, "floor": s.floor} for s in d.before]})
            for d in floor.devices
        ],
        "things": [
            spare({"id": t.id, "kind": t.kind, "at": t.at, "size": t.size, "angle": t.angle,
                   "color": t.color, "flip": t.flip})
            for t in floor.things
        ],
        "notes": [{"id": n.id, "text": n.text, "at": list(n.at)} for n in floor.notes],
        "dimensions": [
            {"id": d.id, "a": list(d.a), "b": list(d.b), "off": d.off} for d in floor.dimensions
        ],
    }  # fmt: skip


def _mm(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"not in millimeters: {value!r}")
    return value


def _place(value: Any) -> Mm:
    x, y = value
    return _mm(x), _mm(y)


def _one_of(value: Any, choices: Sequence[str]) -> str:
    """A word this version does not know is as good as none."""
    return value if value in choices else choices[0]


def _read(data: Mapping[str, Any]) -> Floor:
    return Floor(
        id=str(data["id"]),
        name=str(data.get("name", "")),
        slab=_one_of(data.get("slab", ""), SLABS),
        corners={str(k): _place(v) for k, v in data["corners"].items()},
        walls=tuple(
            Wall(str(w["id"]), str(w["from"]), str(w["to"]), _mm(w.get("thick", THICK)),
                 _one_of(w.get("material", ""), MATERIALS))
            for w in data["walls"]
        ),
        openings=tuple(
            Opening(str(o["id"]), str(o["wall"]), _one_of(o["kind"], OPENINGS), _mm(o["at"]),
                    _mm(o["width"]), bool(o.get("far_hinge")), bool(o.get("other_side")),
                    _one_of(o.get("material", ""), LEAVES))
            for o in data.get("openings", ())
        ),
        rooms=tuple(
            Room(str(r["id"]), str(r["name"]), _place(r["inside"]),
                 _place(r["label"]) if r.get("label") else None,
                 _one_of(r.get("finish", ""), FINISHES))
            for r in data.get("rooms", ())
        ),
        devices=tuple(
            Device(str(d["id"]), d["kind"] if d["kind"] in DEVICES else "socket",
                   _place(d["at"]), str(d.get("name", "")), _stays(d.get("before", ())),
                   _moment(d["since"]) if d.get("since") else "")
            for d in data.get("devices", ())
        ),
        things=tuple(
            Thing(str(t["id"]), t["kind"] if t["kind"] in THINGS else "box", _place(t["at"]),
                  _place(t["size"]), _mm(t.get("angle", 0)) % 360,
                  _one_of(t.get("color", ""), TONES), bool(t.get("flip")))
            for t in data.get("things", ())
        ),
        notes=tuple(
            Note(str(n["id"]), str(n["text"]), _place(n["at"])) for n in data.get("notes", ())
        ),
        dimensions=tuple(
            Dimension(str(d["id"]), _place(d["a"]), _place(d["b"]), _mm(d.get("off", 0)))
            for d in data.get("dimensions", ())
        ),
    )  # fmt: skip


def from_drawing(
    plan_id: str, title: str, text: str, created_at: str, updated_at: str
) -> FloorPlan:
    """The plan of a stored drawing, of any version. ``ValueError`` when the text is not one."""
    from ispbench.domain import plan_edit

    try:
        data = json.loads(text)
        version = data["version"]
        if version == 1:
            floor = plan_edit.from_loose(
                [_loose(w) for w in data["walls"]],
                [_loose(d) for d in data["doors"]],
                [(str(r["name"]), to_mm(_loose_point(r["at"]))) for r in data["rooms"]],
                None if data.get("router") is None else to_mm(_loose_point(data["router"])),
            )
            # That screen said the length of the line itself: the numbers stay the ones they saw.
            return FloorPlan(id=plan_id, title=title, floors=(floor,), measure="axis",
                             created_at=created_at, updated_at=updated_at)  # fmt: skip
        if version != 2:
            raise ValueError(f"unknown drawing version: {version!r}")
        return FloorPlan(
            id=plan_id,
            title=title,
            floors=tuple(_read(f) for f in data["floors"][: MAX_FLOORS + 1]),
            thick=_mm(data.get("thick", THICK)),
            material=_one_of(data.get("material", ""), MATERIALS),
            measure=_one_of(data.get("measure", ""), ("inside", "axis", "outside")),
            created_at=created_at,
            updated_at=updated_at,
        )
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"not a floor plan: {exc}") from exc


def _loose_point(value: Any) -> Point:
    x, y = (float(v) for v in value)
    if not all(math.isfinite(v) and abs(v) <= MAX_MM / 1000 for v in (x, y)):
        raise ValueError("the floor plan has a point out of place")
    return x, y


def _loose(row: Any) -> tuple[Mm, Mm]:
    """A wall of the first version: two loose ends in meters."""
    return to_mm(_loose_point(row[:2])), to_mm(_loose_point(row[2:]))


# --- millimeters and meters -----------------------------------------------------------------------


def to_mm(point: Point) -> Mm:
    return round(point[0] * 1000), round(point[1] * 1000)


def to_m(point: Sequence[float]) -> Point:
    return point[0] / 1000, point[1] / 1000


def bounds(floor: Floor, others: Iterable[Mm] = ()) -> tuple[int, int, int, int] | None:
    """``(left, top, right, bottom)`` of everything drawn, and of ``others``."""
    points = [
        *(floor.corners[c] for w in floor.walls for c in (w.a, w.b)),
        *(r.at for r in floor.rooms),
        *(d.at for d in floor.devices),
        *(n.at for n in floor.notes),
        *(p for d in floor.dimensions for p in (d.a, d.b)),
        *others,
    ]
    for thing in floor.things:
        half = max(thing.size) // 2
        points += [(thing.at[0] - half, thing.at[1] - half),
                   (thing.at[0] + half, thing.at[1] + half)]  # fmt: skip
    if not points:
        return None
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


__all__ = [
    "DEVICES",
    "DOORS",
    "LEAVES",
    "MATERIALS",
    "MAX_FLOORS",
    "MAX_MM",
    "MAX_NAME",
    "MAX_PARTS",
    "MAX_STAYS",
    "MAX_TEXT",
    "MEASURES",
    "OPENINGS",
    "OVER",
    "PARTS",
    "SIZES",
    "SLABS",
    "THICK",
    "THINGS",
    "WIDTHS",
    "WINDOWS",
    "Device",
    "Dimension",
    "Floor",
    "FloorPlan",
    "Mm",
    "Note",
    "Opening",
    "Placed",
    "Point",
    "Room",
    "Stay",
    "Thing",
    "Wall",
    "bounds",
    "from_drawing",
    "to_m",
    "to_mm",
]
