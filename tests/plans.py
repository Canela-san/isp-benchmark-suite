"""Plans to draw, change and measure in the tests."""

from __future__ import annotations

from dataclasses import replace

from ispbench.domain import plan_edit as edit
from ispbench.domain.floorplan import Floor, FloorPlan
from tests.factories import NOW


def two_rooms() -> Floor:
    """A bedroom and a living room side by side, 4 by 4 meters each, with a door between them."""
    floor = Floor(id="f1")
    for a, b in (((0, 0), (4000, 4000)), ((4000, 0), (8000, 4000))):
        floor = edit.with_walls(floor, edit.rectangle(a, b))
    floor = edit.with_room(edit.with_room(floor, (2000, 2000), "Quarto"), (6000, 2000), "Sala")
    middle = next(w for w in floor.walls if {floor.corners[c][0] for c in (w.a, w.b)} == {4000})
    return edit.with_opening(floor, middle.id, "door", 1000)


def make_plan(floor: Floor | None = None, **changes: object) -> FloorPlan:
    floors = {"floors": (floor,)} if floor else {}
    plan = FloorPlan(id="p", title="Casa", created_at=NOW, updated_at=NOW, **floors)  # type: ignore[arg-type]
    return replace(plan, **changes)  # type: ignore[arg-type]


def grid_home(columns: int, rows: int, wide: int = 5000, high: int = 4000) -> Floor:
    """Many rooms the same, to see how it does with a big one."""
    floor = Floor(id="f1")
    for column in range(columns + 1):
        floor = edit.with_walls(floor, [(column * wide, 0), (column * wide, rows * high)])
    for row in range(rows + 1):
        floor = edit.with_walls(floor, [(0, row * high), (columns * wide, row * high)])
    return floor
