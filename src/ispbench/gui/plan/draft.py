"""A plan being changed: what is chosen, what was done and what can be taken back. The canvas and
the panel at the side both work on it, and neither knows the other."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from ispbench import homemap
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import (
    PARTS,
    WIDTHS,
    Floor,
    FloorPlan,
    Mm,
    Opening,
    Point,
    Wall,
)
from ispbench.domain.plan_measures import Aids

MOST_STEPS = 300
AUTO = -1
"""The step of the grid follows how close one is."""

Spots = Mapping[str, tuple[str | None, Point]]


@dataclass(frozen=True, slots=True)
class Step:
    """The whole plan, and where in it each run was made, on both sides of a change."""

    plan: FloorPlan
    spots: Spots
    floor: str
    after: Spots
    """Where the change left them. A run that is somewhere else since then (measured later, or
    pulled to another place on the map) stays where it is in its room."""


@dataclass(slots=True)
class Options:
    """What the next thing drawn will be."""

    door: str = "door"
    door_width: int = WIDTHS["door"]
    window_width: int = WIDTHS["window"]
    device: str = "router"
    window: str = "window"
    group: str = "living"
    """Of furniture: the one in sight."""
    thing: str = "sofa"
    color: str = ""
    finish: str = "wood"
    note: bool = False
    """The words written are a note, and not the name of the room."""


@dataclass(slots=True)
class Keys:
    """What is on while drawing. ``step`` in millimeters, 0 for none."""

    step: int = AUTO
    magnet: bool = True
    square: bool = True
    end: str = "b"
    """Which end of a wall goes when its length changes."""
    push: bool = True
    """Whether what is beyond it goes along, or the next room gives the difference."""

    def aids(self, automatic: int, *, off: bool = False) -> Aids:
        step = automatic if self.step == AUTO else self.step
        if off:  # everything lets go while Alt is held
            return Aids(0, magnet=False, square=False)
        return Aids(step, self.magnet, self.square)


@dataclass(slots=True)
class Clip:
    """What was copied. It stays while the app is open, for any home."""

    piece: Floor | None = None
    pasted: int = 0


CLIP = Clip()


class Draft(QObject):
    changed = Signal()
    """Something was done to the plan, or taken back."""
    chosen_changed = Signal()

    def __init__(self, plan: FloorPlan, spots: Spots | None = None) -> None:
        super().__init__()
        self.plan = plan
        self.spots: Spots = spots or {}
        self.floor_id = plan.floors[0].id
        self.chosen: frozenset[str] = frozenset()
        self.side: shapes.Side | None = None
        """The length that was clicked, when it is what chose the walls."""
        self.keys = Keys()
        self.options = Options()
        self.past: list[Step] = []
        self.future: list[Step] = []

    @property
    def floor(self) -> Floor:
        return self.plan.floor(self.floor_id)

    # --- doing and taking back ------------------------------------------------------------------

    def do(self, floor: Floor, choose: Collection[str] | None = None) -> bool:
        """One whole action on the floor in sight. ``False``: nothing changed."""
        return self.do_plan(self.plan.with_floor(floor), choose)

    def do_plan(self, plan: FloorPlan, choose: Collection[str] | None = None) -> bool:
        if plan == self.plan:
            if choose is not None:
                self.choose(choose)
            return False
        spots = homemap.carried(self.plan, plan, dict(self.spots))
        self.past.append(Step(self.plan, self.spots, self.floor_id, spots))
        del self.past[:-MOST_STEPS]
        self.future.clear()
        self.plan, self.spots = plan, spots
        self._settle(choose)
        self.changed.emit()
        return True

    def undo(self) -> bool:
        return self._go(self.past, self.future)

    def redo(self) -> bool:
        return self._go(self.future, self.past)

    def _go(self, steps: list[Step], other: list[Step]) -> bool:
        if not steps:
            return False
        step = steps.pop()
        now = homemap.carried(self.plan, step.plan, dict(self.spots))
        for name, place in self.spots.items():
            if name in step.spots and step.after.get(name) == place:
                now[name] = step.spots[name]
        other.append(Step(self.plan, self.spots, self.floor_id, now))
        self.plan, self.spots = step.plan, now
        self.floor_id = step.floor
        self._settle(None)
        self.changed.emit()
        return True

    def _settle(self, choose: Collection[str] | None) -> None:
        """Only what is still there stays chosen."""
        if self.floor_id not in {f.id for f in self.plan.floors}:
            self.floor_id = self.plan.floors[0].id
        wanted = self.chosen if choose is None else frozenset(choose)
        still = wanted & (self.floor.ids())
        self.side = None
        if still != self.chosen or choose is not None:
            self.chosen = still
            self.chosen_changed.emit()

    def show_floor(self, floor_id: str) -> None:
        if floor_id != self.floor_id:
            self.floor_id = floor_id
            self.side, self.chosen = None, frozenset()
            self.chosen_changed.emit()

    # --- choosing -------------------------------------------------------------------------------

    def choose(self, ids: Collection[str], side: shapes.Side | None = None) -> None:
        wanted = frozenset(ids) & self.floor.ids()
        if wanted == self.chosen and side == self.side:
            return
        self.chosen, self.side = wanted, side
        self.chosen_changed.emit()

    def toggle(self, part: str) -> None:
        self.choose(self.chosen ^ {part})

    def everything(self) -> None:
        floor = self.floor
        self.choose({p.id for group in PARTS for p in getattr(floor, group)})

    def of(self, group: str) -> list[object]:
        """The chosen parts of a kind: ``walls``, ``openings``…"""
        return [p for p in getattr(self.floor, group) if p.id in self.chosen]

    @property
    def walls(self) -> list[Wall]:
        return [w for w in self.floor.walls if w.id in self.chosen]

    @property
    def openings(self) -> list[Opening]:
        return [o for o in self.floor.openings if o.id in self.chosen]

    @property
    def single(self) -> object | None:
        """The only thing chosen."""
        if len(self.chosen) != 1:
            return None
        (name,) = self.chosen
        return next(
            (p for group in PARTS for p in getattr(self.floor, group) if p.id == name), None
        )

    # --- measures -------------------------------------------------------------------------------

    @property
    def length(self) -> float | None:
        """Of the walls chosen, when they make one line."""
        walls = [w.id for w in self.walls]
        if not walls or len(walls) != len(self.chosen):
            return None
        if self.side is not None and set(self.side.walls) == set(walls):
            return self.side.length
        size = edit.line_length(self.floor, walls, self.plan.measure)
        return size or None

    def set_length(self, size: int, *, end: str = "b", push: bool = True) -> bool:
        now, walls = self.length, [w.id for w in self.walls]
        if now is None:
            return False
        side = self.side
        done = self.do(edit.with_length(
            self.floor, walls, size, measure=self.plan.measure, end=end, push=push, now=now
        ))  # fmt: skip
        if side is not None:  # the same side, as long as it is now
            again = next((s for s in shapes.sides(self.floor, self.plan.measure)
                          if set(s.walls) == set(side.walls)
                          and edit.shown(s.length) == size), None)  # fmt: skip
            self.side = again
        return done

    def rescale(self, size: int) -> bool:
        """The whole home, for what is chosen to measure this."""
        now = self.length
        return now is not None and self.do_plan(edit.scaled(self.plan, size / now))

    # --- everyday actions -----------------------------------------------------------------------

    def change(self, **values: object) -> bool:
        """The same field of everything chosen."""
        return self.do(edit.changed(self.floor, self.chosen, **values), self.chosen)

    def nudge(self, dx: int, dy: int) -> bool:
        return self.do(edit.moved(self.floor, self.chosen, dx, dy))

    def erase(self) -> bool:
        return bool(self.chosen) and self.do(edit.without(self.floor, self.chosen), ())

    def whole(self) -> set[str]:
        """What is chosen, with everything inside the rooms chosen by their name."""
        found: set[str] = set()
        rooms = {r.id for r in self.floor.rooms}
        for name in self.chosen:
            found |= edit.room_parts(self.floor, name) if name in rooms else {name}
        return found

    def copy(self) -> bool:
        if not self.chosen:
            return False
        CLIP.piece, CLIP.pasted = edit.taken(self.floor, self.whole()), 0
        return True

    def cut(self) -> bool:
        return self.copy() and self.erase()

    def paste(self, at: Mm | None = None) -> bool:
        """At the pointer, or a little beside the original."""
        piece = CLIP.piece
        if piece is None:
            return False
        CLIP.pasted += 1
        dx = dy = 500 * CLIP.pasted
        if at is not None:
            middle = edit.center_of(piece)
            dx, dy = at[0] - middle[0], at[1] - middle[1]
        floor, names = edit.pasted(self.floor, piece, dx, dy)
        return self.do(floor, names)

    def duplicate(self) -> bool:
        """Beside itself, without touching what was copied."""
        if not self.chosen:
            return False
        piece = edit.taken(self.floor, self.whole())
        floor, names = edit.pasted(self.floor, piece, 500, 500)
        return self.do(floor, names)

    def turn(self, degrees: int) -> bool:
        return self._rework(lambda piece: edit.turned(piece, degrees))

    def mirror(self, axis: str) -> bool:
        return self._rework(lambda piece: edit.mirrored(piece, axis))

    def _rework(self, change: Callable[[Floor], Floor]) -> bool:
        if not self.chosen:
            return False
        openings = self.openings
        if len(openings) == len(self.chosen):  # a door turns on its hinge, not over the wall
            flipped = replace(self.floor, openings=tuple(
                replace(o, far_hinge=not o.far_hinge) if o.id in self.chosen else o
                for o in self.floor.openings
            ))  # fmt: skip
            return self.do(flipped, self.chosen)
        floor, names = edit.reworked(self.floor, self.whole(), change)
        return self.do(floor, names)

    def align(self, side: str) -> bool:
        return self.do(edit.aligned(self.floor, self.chosen, side))

    def spread(self, axis: str) -> bool:
        return self.do(edit.spread(self.floor, self.chosen, axis))

    def split(self, at: float | None = None) -> bool:
        walls = self.walls
        if len(walls) != 1:
            return False
        size = self.floor.length(walls[0])
        before = {w.id for w in self.floor.walls}
        floor = edit.split(self.floor, walls[0].id, size / 2 if at is None else at)
        return self.do(floor, {walls[0].id, *({w.id for w in floor.walls} - before)})

    def join(self) -> bool:
        return self.do(edit.joined(self.floor, self.chosen))

    # --- floors ---------------------------------------------------------------------------------

    def add_floor(self, name: str, *, outer: bool = True) -> str:
        """Above the others, with the outer walls of the last one when asked."""
        last = self.plan.floors[-1]
        number = max((int(f.id[1:]) for f in self.plan.floors if f.id[1:].isdecimal()), default=0)
        floor = Floor(id=f"f{number + 1}", name=name)
        if outer:
            for ring in shapes.silhouette(last):
                corners = [(round(x), round(y)) for x, y in ring]
                floor = edit.with_walls(floor, [*corners, corners[0]], self.plan.thick)
            floor = edit.joined_all(floor)
        self.do_plan(replace(self.plan, floors=(*self.plan.floors, floor)))
        self.show_floor(floor.id)
        return floor.id

    def rename_floor(self, floor_id: str, name: str) -> bool:
        floor = replace(self.plan.floor(floor_id), name=name)
        return self.do_plan(self.plan.with_floor(floor))

    def drop_floor(self, floor_id: str) -> bool:
        if len(self.plan.floors) < 2:
            return False
        left = tuple(f for f in self.plan.floors if f.id != floor_id)
        return self.do_plan(replace(self.plan, floors=left), ())

    def move_floor(self, floor_id: str, by: int) -> bool:
        floors = list(self.plan.floors)
        at = next(i for i, f in enumerate(floors) if f.id == floor_id)
        to = max(0, min(len(floors) - 1, at + by))
        floors.insert(to, floors.pop(at))
        return self.do_plan(replace(self.plan, floors=tuple(floors)))

    def below(self) -> Floor | None:
        """To draw by: the walls and the stairs of the floor under this one."""
        names = [f.id for f in self.plan.floors]
        at = names.index(self.floor.id)
        return self.plan.floors[at - 1] if at else None


__all__ = [
    "AUTO", "CLIP", "Clip", "Draft", "Keys", "Options", "Spots", "Step",
]  # fmt: skip
