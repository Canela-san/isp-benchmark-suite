"""The tools of the plan, a small class for each. They only read the pointer: what changes the plan
is in ``domain.plan_edit``."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen, QPolygonF

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import (
    MAX_NAME,
    MAX_TEXT,
    SIZES,
    Device,
    Dimension,
    Floor,
    Mm,
    Note,
    Opening,
    Room,
    Thing,
)
from ispbench.domain.plan_measures import Snap, at_distance
from ispbench.gui.plan import drawing, finishes, labels
from ispbench.gui.plan.canvas import DRAG_PX, PlanCanvas, Tool
from ispbench.gui.plan.drawing import Word, length_text
from ispbench.gui.plan.entry import Ask
from ispbench.i18n import tr

Place = tuple[float, float]
HANDLE = 5.5


def _mm(at: Sequence[float]) -> Mm:
    return round(at[0]), round(at[1])


class _Drawn(Tool):
    """What the ones that draw share: the lines that show why the pointer held on to something, and
    the length beside it."""

    def _guides(self, painter: QPainter, snap: Snap) -> None:
        view, t = self.canvas.view, self.canvas.tokens
        line = QPen(QColor(t.info), 1)
        line.setDashPattern([4, 4])
        painter.setPen(line)
        for a, b in snap.guides:
            painter.drawLine(view.to_screen(a), view.to_screen(b))
        if snap.kind in ("corner", "middle", "wall"):
            at = view.to_screen(snap.at)
            painter.setPen(QPen(QColor(t.info), 2))
            painter.setBrush(QColor(t.surface))
            if snap.kind == "corner":
                painter.drawEllipse(at, HANDLE, HANDLE)
            elif snap.kind == "middle":
                painter.drawPolygon(QPolygonF([at + QPointF(0, -6), at + QPointF(6, 5),
                                               at + QPointF(-6, 5)]))  # fmt: skip
            else:
                painter.drawRect(QRectF(at.x() - 4.5, at.y() - 4.5, 9, 9))

    def _cross(self, painter: QPainter, at: Mm) -> None:
        """Where a click would start."""
        spot = self.canvas.view.to_screen(at)
        painter.setPen(QPen(QColor(self.canvas.tokens.info), 1.6))
        painter.drawLine(spot - QPointF(7, 0), spot + QPointF(7, 0))
        painter.drawLine(spot - QPointF(0, 7), spot + QPointF(0, 7))

    def _length(self, painter: QPainter, a: Sequence[float], b: Sequence[float], size: float,
                gap: float = 16) -> None:  # fmt: skip
        view = self.canvas.view
        if math.dist(a, b) * view.scale < 24:
            return
        label = drawing.side_label(view, shapes.Side((), _place(a), _place(b)), strong=True,
                                   gap=gap)  # fmt: skip
        label.lines = (labels.Line(length_text(size), 14, 750),)
        label.at = label.places[0]
        t, base = self.canvas.tokens, self.canvas.font()
        labels.paint(painter, label, base, scale=self.canvas.showing.size, ink=t.info,
                     muted=t.text_muted, behind=t.surface, quick=True)  # fmt: skip

    def _ghost(self, painter: QPainter, a: Sequence[float], b: Sequence[float], thick: int) -> None:
        """A wall that is not there yet."""
        way = shapes.direction(a, b)
        side = way[1] * thick / 2, -way[0] * thick / 2
        view = self.canvas.view
        ring = [view.to_screen((p[0] + s * side[0], p[1] + s * side[1]))
                for p, s in ((a, 1), (b, 1), (b, -1), (a, -1))]  # fmt: skip
        color = QColor(self.canvas.tokens.info)
        color.setAlphaF(0.65)
        painter.setPen(QPen(color, 1))
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF(ring))


def _place(p: Sequence[float]) -> Place:
    return float(p[0]), float(p[1])


# --- choosing and moving --------------------------------------------------------------------------


@dataclass(slots=True)
class _Grip:
    """What is being pulled."""

    kind: str
    at: Place
    """Where it was pressed."""
    anchor: Mm = (0, 0)
    ids: frozenset[str] = frozenset()
    part: str = ""


class SelectTool(_Drawn):
    letter = "V"
    cursor = Qt.CursorShape.ArrowCursor

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.grip: _Grip | None = None
        self.moving = False
        self.band: Place | None = None
        self.over: str | None = None
        self.result: Floor | None = None

    # --- what is there --------------------------------------------------------------------------

    def _corner_at(self, at: Place) -> str | None:
        """Only of the walls chosen: the others are held by their middle."""
        floor = self.canvas.floor
        ends = {c for w in self.draft.walls for c in (w.a, w.b)}
        best = min(ends, key=lambda c: math.dist(floor.corners[c], at), default=None)
        if best is not None and math.dist(floor.corners[best], at) <= self.canvas.reach * 1.2:
            return best
        return None

    def press(self, at: Place, event: QMouseEvent) -> None:
        draft, canvas = self.draft, self.canvas
        self.grip, self.band, self.moving = None, None, False
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        corner = None if shift else self._corner_at(at)
        if corner is not None:
            self.grip = _Grip("corner", at, canvas.floor.corners[corner], part=corner)
            return
        word = canvas.word_at(event.position())
        if word is not None and word.kind == "side" and word.side is not None and not shift:
            draft.choose(word.side.walls, word.side)
            return
        name = word.id if word is not None and word.id else None
        if name is None:
            part = shapes.part_at(canvas.floor, at, canvas.reach * 0.8)
            name = part.id if part is not None else None
        if name is None:
            self.band = at
            return
        if shift:
            draft.toggle(name)
            return
        if name not in draft.chosen:
            draft.choose({name})
        self.grip = self._hold(at, name)

    def _hold(self, at: Place, name: str) -> _Grip:
        draft, floor = self.draft, self.canvas.floor
        ids = draft.chosen
        held: list[Any] = [*floor.openings, *floor.rooms, *floor.dimensions, *floor.placed]
        part = next((p for p in held if p.id == name), None)
        if len(ids) == 1:
            if isinstance(part, Opening):
                a, b = shapes.opening_ends(floor, part)
                return _Grip("opening", at, _mm(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)), ids, name)
            if isinstance(part, Room):
                return _Grip("room", at, part.at, ids, name)
            if isinstance(part, Dimension):
                return _Grip("dimension", at, part.a, ids, name)
            if isinstance(part, Thing):
                return _Grip("thing", at, part.at, ids, name)
        if part is not None and not isinstance(part, Opening | Dimension):
            return _Grip("move", at, part.at, ids, name)
        ends = [floor.corners[c] for w in draft.walls for c in (w.a, w.b)]
        anchor = min(ends, key=lambda c: math.dist(c, at), default=_mm(at))
        return _Grip("move", at, anchor, ids, name)

    # --- pulling --------------------------------------------------------------------------------

    def move(self, at: Place, event: QMouseEvent) -> None:
        canvas = self.canvas
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self._hover(at, event)
            return
        if self.band is not None:
            self.moving = True
            return
        grip = self.grip
        if grip is None:
            return
        if not self.moving and math.dist(at, grip.at) * canvas.view.scale < DRAG_PX:
            return
        self.moving = True
        self.result = None
        canvas.preview = self._pulled(grip, at, event, weave=False)
        canvas.refresh()

    def _hover(self, at: Place, event: QMouseEvent) -> None:
        canvas = self.canvas
        word = canvas.word_at(event.position())
        part = shapes.part_at(canvas.floor, at, canvas.reach * 0.8)
        corner = self._corner_at(at)
        self.over = part.id if part is not None and word is None else None
        shape = Qt.CursorShape.ArrowCursor
        if word is not None and word.kind == "side":
            shape = Qt.CursorShape.IBeamCursor
        elif word is not None or part is not None or corner is not None:
            shape = Qt.CursorShape.SizeAllCursor
        canvas.setCursor(shape)

    def _pulled(self, grip: _Grip, at: Place, event: QMouseEvent, *, weave: bool) -> Floor:
        draft, canvas = self.draft, self.canvas
        floor = draft.floor
        dx, dy = at[0] - grip.at[0], at[1] - grip.at[1]
        target = grip.anchor[0] + dx, grip.anchor[1] + dy
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        step = 1 if alt else canvas.step
        if grip.kind == "corner":
            others = [floor.corners[c] for w in floor.walls if grip.part in (w.a, w.b)
                      for c in (w.a, w.b) if c != grip.part]  # fmt: skip
            snap = canvas.snap(target, event, others=others, but=[grip.part])
            return edit.with_corners(floor, {grip.part: snap.at}, weave=weave)
        if grip.kind == "opening":
            return edit.opening_to(floor, grip.part, target, step)
        if grip.kind == "room":
            return replace(floor, rooms=tuple(
                replace(r, label=_mm(target)) if r.id == grip.part else r for r in floor.rooms
            ))  # fmt: skip
        if grip.kind == "dimension":
            return replace(floor, dimensions=tuple(
                self._beside(d, at) if d.id == grip.part else d for d in floor.dimensions
            ))  # fmt: skip
        if grip.kind == "thing" and not alt and draft.keys.magnet:
            thing = next(t for t in floor.things if t.id == grip.part)
            held = edit.against_wall(floor, thing.size, target, canvas.reach * 2)
            if held is not None:
                place, angle = held
                return replace(floor, things=tuple(
                    replace(t, at=place, angle=angle) if t is thing else t for t in floor.things
                ))  # fmt: skip
        if not draft.walls:
            x, y = edit.snap(target, step)
            return edit.moved(floor, grip.ids, x - grip.anchor[0], y - grip.anchor[1])
        by_x, by_y = self._walls_by(grip, target, event, step)
        loose = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        return edit.moved(floor, grip.ids, by_x, by_y, loose=loose, weave=weave)

    def _walls_by(self, grip: _Grip, target: Place, event: QMouseEvent, step: int) -> Mm:
        """Walls in one direction go sideways, as a wall does: along itself it would drag its
        neighbors out of square."""
        draft, canvas = self.draft, self.canvas
        moving = [c for w in draft.walls for c in (w.a, w.b)]
        snap = canvas.snap(target, event, but=moving)
        dx, dy = snap.at[0] - grip.anchor[0], snap.at[1] - grip.anchor[1]
        ways = [shapes.direction(*draft.floor.ends(w)) for w in draft.walls]
        first = ways[0]
        together = all(abs(first[0] * w[1] - first[1] * w[0]) < 0.02 for w in ways)
        free = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        only_walls = len(draft.walls) == len(draft.chosen)
        if not together or free or not only_walls:
            return dx, dy
        across = -first[1], first[0]
        far = dx * across[0] + dy * across[1]
        if abs(first[0]) > 0.001 and abs(first[1]) > 0.001:
            far = round(far / step) * step
        return round(far * across[0]), round(far * across[1])

    @staticmethod
    def _beside(dimension: Dimension, at: Place) -> Dimension:
        way = shapes.direction(dimension.a, dimension.b)
        off = (at[0] - dimension.a[0]) * way[1] - (at[1] - dimension.a[1]) * way[0]
        return replace(dimension, off=round(off / 50) * 50)

    def release(self, at: Place, event: QMouseEvent) -> None:
        draft, canvas = self.draft, self.canvas
        grip, band, moving = self.grip, self.band, self.moving
        self.grip, self.band, self.moving = None, None, False
        canvas.preview = None
        if band is not None:
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if moving and math.dist(band, at) * canvas.view.scale > DRAG_PX:
                found = _inside(draft.floor, band, at)
                draft.choose(found | (draft.chosen if shift else frozenset()))
            elif not shift:
                room = shapes.room_at(draft.floor, at)
                draft.choose({room.id} if room is not None else ())
            return
        if grip is not None and moving:
            done = self._pulled(grip, at, event, weave=True)
            draft.do(done, draft.chosen if grip.kind != "corner" else None)
        canvas.refresh()

    def double(self, at: Place, event: QMouseEvent) -> None:
        """A click on a number or a name, to change it."""
        draft, canvas = self.draft, self.canvas
        word = canvas.word_at(event.position())
        if word is not None and word.kind == "side" and word.side is not None:
            draft.choose(word.side.walls, word.side)
            canvas.ask(event.position())
            canvas.entry.begin("")
            return
        if word is not None and word.id:
            self.rename(word)
            return
        part = shapes.part_at(canvas.floor, at, canvas.reach * 0.8)
        if part is None:
            room = shapes.room_at(canvas.floor, at)
            if room is not None or shapes.face_at(canvas.floor, at) is not None:
                name_room(canvas, _mm(at))
        elif part.kind == "wall":
            draft.choose({part.id})
            canvas.ask(self.ask_place())
            canvas.entry.begin("")
        elif part.kind in ("device", "note"):
            self.rename(Word(part.kind, part.id))

    def rename(self, word: Word) -> None:
        draft, canvas = self.draft, self.canvas
        floor = draft.floor
        named: list[Any] = [*floor.rooms, *floor.devices, *floor.notes]
        part = next((p for p in named if p.id == word.id), None)
        if isinstance(part, Room):
            name_room(canvas, part.inside)
        elif isinstance(part, Device):
            canvas.naming.ask(
                tr("Nome do aparelho"), canvas.view.to_screen(part.at),
                lambda text: draft.do(edit.changed(draft.floor, {part.id}, name=text)),
                text=part.name, most=MAX_NAME,
            )  # fmt: skip
        elif isinstance(part, Note):
            canvas.naming.ask(
                tr("Anotação"), canvas.view.to_screen(part.at),
                lambda text: draft.do(edit.changed(draft.floor, {part.id}, text=text)
                                      if text else edit.without(draft.floor, {part.id})),
                text=part.text, most=MAX_TEXT,
            )  # fmt: skip

    def key(self, event: QKeyEvent) -> bool:
        if event.key() == Qt.Key.Key_F2 and len(self.draft.chosen) == 1:
            (name,) = self.draft.chosen
            self.rename(Word("room", name))
            return True
        return False

    def escape(self) -> bool:
        busy = self.moving or self.grip is not None or self.band is not None
        self.grip, self.band, self.moving = None, None, False
        self.canvas.preview = None
        if busy:
            self.canvas.refresh()
            return True
        if self.draft.chosen:
            self.draft.choose(())
            return True
        return False

    def stop(self) -> None:
        self.grip, self.band, self.moving, self.over = None, None, False, None

    # --- typing ---------------------------------------------------------------------------------

    def asks(self) -> list[Ask]:
        size = self.draft.length
        return [] if size is None else [Ask(tr("Comprimento"), length_text(size))]

    def ask_place(self) -> QPointF | None:
        walls = self.draft.walls
        if not walls:
            return None
        points = [p for w in walls for p in self.draft.floor.ends(w)]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        middle = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        return self.canvas.view.to_screen(middle)

    def typed(self, values: tuple[float | None, ...]) -> None:
        self.canvas.entry.put_away()
        if values and values[0]:
            keys = self.draft.keys
            self.draft.set_length(int(values[0]), end=keys.end, push=keys.push)

    # --- drawing --------------------------------------------------------------------------------

    def paint(self, painter: QPainter) -> None:
        canvas, draft = self.canvas, self.draft
        view, t, floor = canvas.view, canvas.tokens, canvas.floor
        paint_chosen(painter, canvas)
        if self.over is not None and self.over not in draft.chosen and not self.moving:
            _outline(painter, canvas, floor, self.over, 0.45)
        if self.grip is not None and self.moving and canvas.preview is not None:
            touched = (
                [w for w in floor.walls if self.grip.part in (w.a, w.b)]
                if self.grip.kind == "corner"
                else draft.walls and _around(floor, {w.id for w in draft.walls})
            )
            for wall in touched or ():
                a, b = floor.ends(wall)
                size = shapes.clear_length(floor, wall, draft.plan.measure)
                self._length(painter, a, b, size, 14 + wall.thick / 2 * view.scale)
            if self.grip.kind == "opening":
                _paint_beside(painter, self, floor, self.grip.part)
        if self.band is not None and self.moving and canvas.pointer is not None:
            a_, b_ = view.to_screen(self.band), view.to_screen(canvas.pointer)
            soft = QColor(t.info)
            soft.setAlphaF(0.12)
            painter.setPen(QPen(QColor(t.info), 1))
            painter.setBrush(soft)
            painter.drawRect(QRectF(a_, b_).normalized())


def _around(floor: Floor, ids: set[str]) -> list[Any]:
    """The walls that stretch when these move."""
    ends = {c for w in floor.walls if w.id in ids for c in (w.a, w.b)}
    return [w for w in floor.walls if w.id not in ids and {w.a, w.b} & ends][:6]


def _inside(floor: Floor, a: Place, b: Place) -> frozenset[str]:
    """Everything whole inside the rectangle."""
    box = QRectF(QPointF(*a), QPointF(*b)).normalized()

    def has(p: Sequence[float]) -> bool:
        return box.contains(QPointF(p[0], p[1]))

    found = {w.id for w in floor.walls if all(has(p) for p in floor.ends(w))}
    loose = [o for o in floor.openings if o.wall not in found]
    found |= {o.id for o in loose if all(has(p) for p in shapes.opening_ends(floor, o))}
    found |= {p.id for p in floor.placed if has(p.at)}
    found |= {d.id for d in floor.dimensions if has(d.a) and has(d.b)}
    return frozenset(found)


def _outline(
    painter: QPainter, canvas: PlanCanvas, floor: Floor, name: str, strength: float
) -> None:
    """A part in the color of what is chosen."""
    view, t = canvas.view, canvas.tokens
    color = QColor(t.info)
    color.setAlphaF(strength)
    wall = floor.wall(name)
    if wall is not None:
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(color)
        for piece in shapes.shape(floor).pieces.get(wall.id, ()):
            painter.drawPolygon(QPolygonF([view.to_screen(p) for p in piece]))
        for opening in floor.openings:
            if opening.wall == wall.id:
                drawing.paint_opening(painter, view, floor, opening, t, color=color)
        return
    for opening in floor.openings:
        if opening.id == name:
            a, b = shapes.opening_ends(floor, opening)
            host = floor.wall(opening.wall)
            wide = max(6.0, (host.thick if host else 100) * view.scale)
            soft = QColor(color)
            soft.setAlphaF(strength * 0.4)
            painter.setPen(QPen(soft, wide + 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            painter.drawLine(view.to_screen(a), view.to_screen(b))
            drawing.paint_opening(painter, view, floor, opening, t, color=color)
            return
    painter.setPen(QPen(color, 2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for thing in floor.things:
        if thing.id == name:
            ring = [view.to_screen(p) for p in shapes.thing_corners(thing)]
            painter.drawPolygon(QPolygonF(ring))
    for device in floor.devices:
        if device.id == name:
            box = drawing.device_box(view, device).adjusted(-3, -3, 3, 3)
            painter.drawRoundedRect(box, 9, 9)
    for note in floor.notes:
        if note.id == name:
            for each in canvas._words:
                if isinstance(each.key, Word) and each.key.id == name and each.at is not None:
                    painter.drawRoundedRect(each.box.adjusted(-2, 0, 2, 0), 4, 4)
    for dimension in floor.dimensions:
        if dimension.id == name:
            drawing.paint_dimension(painter, view, dimension.a, dimension.b, dimension.off, color,
                                    width=2)  # fmt: skip


def paint_chosen(painter: QPainter, canvas: PlanCanvas) -> None:
    draft, floor = canvas.draft, canvas.floor
    if draft is None:
        return
    for name in draft.chosen:
        _outline(painter, canvas, floor, name, 1.0)
    walls = draft.walls
    if 0 < len(walls) <= 12:
        t, view = canvas.tokens, canvas.view
        painter.setPen(QPen(QColor(t.info), 2.2))
        painter.setBrush(QColor(t.surface))
        for corner in {c for w in walls for c in (w.a, w.b)}:
            painter.drawEllipse(view.to_screen(floor.corners[corner]), HANDLE, HANDLE)


def _paint_beside(painter: QPainter, tool: _Drawn, floor: Floor, name: str) -> None:
    """How far a door is from each end of its wall."""
    opening = next((o for o in floor.openings if o.id == name), None)
    wall = floor.wall(opening.wall) if opening is not None else None
    if opening is None or wall is None:
        return
    a, b = floor.ends(wall)
    start, end = shapes.opening_ends(floor, opening)
    gap = 14 + wall.thick / 2 * tool.canvas.view.scale
    for p, q in ((a, start), (end, b)):
        tool._length(painter, p, q, math.dist(p, q), gap)


def name_room(canvas: PlanCanvas, inside: Mm) -> None:
    """Ask for the name of the room of a place, right there."""
    draft = canvas.draft
    if draft is None:
        return
    face, room = shapes.face_at(draft.floor, inside), shapes.room_at(draft.floor, inside)
    if face is None and room is None:
        return
    at = face.middle if face is not None else inside
    drawn = {n.casefold() for n in draft.plan.room_names()}
    known = [n for n in canvas.known_rooms() if n.casefold() not in drawn]
    canvas.naming.ask(
        tr("Nome do cômodo"), canvas.view.to_screen(at),
        lambda text: draft.do(edit.with_room(draft.floor, _mm(at) if room is None else inside,
                                             text)),
        text=room.name if room is not None else "", known=known, most=MAX_NAME,
    )  # fmt: skip


# --- moving over the sheet ------------------------------------------------------------------------


class HandTool(Tool):
    letter = "H"
    cursor = Qt.CursorShape.OpenHandCursor

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.last: QPointF | None = None

    def press(self, at: Place, event: QMouseEvent) -> None:
        self.last = event.position()
        self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor)

    def move(self, at: Place, event: QMouseEvent) -> None:
        if self.last is not None:
            step = event.position() - self.last
            self.last = event.position()
            self.canvas.set_view(self.canvas.view.moved(step.x(), step.y()))

    def release(self, at: Place, event: QMouseEvent) -> None:
        self.last = None
        self.canvas.setCursor(self.cursor)


# --- walls and rooms ------------------------------------------------------------------------------


class WallTool(_Drawn):
    """One after the other at each click, until Esc. Held down, it follows the hand and straightens
    what it drew."""

    letter = "P"
    SCRIBBLE_PX = 26

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.path: list[str] = []
        """The corners of this row of walls, by name."""
        self.first: Mm | None = None
        """Where it starts, before there is any wall."""
        self.typed_: dict[int, int] = {}
        """The lengths that were typed, by the wall of the row. They are kept while it grows."""
        self.stroke: list[Place] = []
        self.snap: Snap | None = None

    @property
    def last(self) -> Mm | None:
        corners = self.draft.floor.corners
        if self.path and self.path[-1] in corners:
            return corners[self.path[-1]]
        return self.first

    def press(self, at: Place, event: QMouseEvent) -> None:
        self.stroke = [at]

    def move(self, at: Place, event: QMouseEvent) -> None:
        if self.stroke and event.buttons() & Qt.MouseButton.LeftButton:
            self.stroke.append(at)
        self.snap = self.canvas.snap(at, event, start=self.last)
        if self.last is not None and not self._scribbling:
            self.canvas.ask(event.position())

    @property
    def _scribbling(self) -> bool:
        if len(self.stroke) < 2:
            return False
        far = max(math.dist(self.stroke[0], p) for p in self.stroke)
        return far * self.canvas.view.scale > self.SCRIBBLE_PX

    def release(self, at: Place, event: QMouseEvent) -> None:
        stroke, scribbling = self.stroke, self._scribbling
        self.stroke = []
        if scribbling:
            self._scribbled(stroke, event)
            return
        self._click(self.canvas.snap(at, event, start=self.last).at)

    def double(self, at: Place, event: QMouseEvent) -> None:
        self.stroke = []
        self.finish()

    def _scribbled(self, stroke: list[Place], event: QMouseEvent) -> None:
        draft = self.draft
        if self.last is not None:  # pulled from the last corner: a wall like the others
            self._click(self.canvas.snap(stroke[-1], event, start=self.last).at)
            return
        step = max(self.canvas.step, 10)
        path = edit.settle(draft.floor, edit.straighten(stroke, step))
        if path:
            draft.do(edit.with_walls(draft.floor, path, draft.plan.thick), ())
            self._name_new([_place(p) for p in path])

    def _click(self, at: Mm) -> None:
        last = self.last
        if last is None:
            self.first, self.path, self.typed_ = at, [], {}
            return
        if at != last:
            self.add(at)

    def add(self, at: Mm, size: int | None = None) -> None:
        """One more wall, up to ``at``. The ones measured before keep what was typed: a corner has
        its own thickness, and it is only known now."""
        draft, last = self.draft, self.last
        if last is None:
            return
        floor = edit.with_walls(draft.floor, [last, at], draft.plan.thick)
        names = {place: name for name, place in floor.corners.items()}
        if last not in names or at not in names:
            return
        path = [*(self.path or [names[last]]), names[at]]
        if size is not None:
            self.typed_[len(path) - 2] = size
        floor = self._measured(floor, path)
        closed = path[-1] in path[:-1]
        attached = sum(path[-1] in (w.a, w.b) for w in floor.walls) > 1
        draft.do(floor, ())
        self.path, self.first = [c for c in path if c in draft.floor.corners], None
        if closed:
            loop = [_place(draft.floor.corners[c]) for c in self.path]
            self._over()
            self._name_new(loop)
        elif attached and size is None:
            self._over()  # it arrived at a wall that was there
        self.canvas.ask()

    def _measured(self, floor: Floor, path: list[str]) -> Floor:
        """Each wall that was typed with exactly its length, after the corner it made."""
        measure = self.draft.plan.measure
        for _ in range(2):
            for index, size in self.typed_.items():
                a, b = path[index], path[index + 1]
                if a not in floor.corners or b not in floor.corners:
                    continue
                walls = edit.between(floor, floor.corners[a], floor.corners[b])
                now = edit.line_length(floor, walls, measure)
                if walls and edit.shown(now) != size:
                    floor = edit.with_length(floor, walls, size, measure=measure, moving=b,
                                             push=False)  # fmt: skip
        return floor

    def finish(self) -> None:
        """The row ends here. What a tape leaves open is offered to be closed."""
        draft, canvas = self.draft, self.canvas
        path = [c for c in self.path if c in draft.floor.corners]
        self._over()
        if len(path) < 4:
            return
        a, b = draft.floor.corners[path[0]], draft.floor.corners[path[-1]]
        gap = math.dist(a, b)
        if 1 < gap <= edit.NEAR:
            text = tr("Faltam {size} para fechar. As medidas de uma casa quase nunca fecham "
                      "certinho.").format(size=length_text(gap))  # fmt: skip
            canvas.offered.emit(text, tr("Fechar e distribuir"), lambda: self._close(path))

    def _close(self, path: list[str]) -> None:
        done = edit.closed_loop(self.draft.floor, path)
        loop = [_place(done.corners[c]) for c in path if c in done.corners]
        self.draft.do(done, ())
        self._name_new(loop)

    def _name_new(self, loop: Sequence[Place]) -> None:
        """A room that has just closed wants a name."""
        if len(loop) < 3:
            return
        xs, ys = [p[0] for p in loop], [p[1] for p in loop]
        middle = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        face = shapes.face_at(self.draft.floor, middle)
        if face is not None and shapes.room_at(self.draft.floor, middle) is None:
            name_room(self.canvas, _mm(middle))

    def _over(self) -> None:
        self.path, self.first, self.typed_, self.stroke = [], None, {}, []
        self.canvas.entry.put_away()

    def escape(self) -> bool:
        busy = self.last is not None or bool(self.stroke)
        if busy:
            self.finish()
        return busy

    def stop(self) -> None:
        self._over()

    def key(self, event: QKeyEvent) -> bool:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.last is not None:
            self.finish()
            return True
        undo = event.key() == Qt.Key.Key_Z and event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
        )
        if (undo or event.key() == Qt.Key.Key_Backspace) and self.last is not None:
            self._back()
            return True
        return False

    def _back(self) -> None:
        """The last wall goes, and the row goes on from the corner before it."""
        if len(self.path) < 2:
            self._over()
            return
        kept = self.path[:-1]
        start = self.draft.floor.corners.get(kept[0])
        self.draft.undo()
        self.typed_ = {i: s for i, s in self.typed_.items() if i < len(kept) - 1}
        self.path = [c for c in kept if c in self.draft.floor.corners]
        if len(self.path) < 2:
            self.path, self.first = [], start

    # --- typing ---------------------------------------------------------------------------------

    def _reads(self, at: Mm) -> float:
        """What a tape would read up to ``at``."""
        last = self.last
        if last is None:
            return 0.0
        plan, size = self.draft.plan, math.dist(last, at)
        if plan.measure == "axis" or size < 1:
            return size
        sign = -1 if plan.measure == "inside" else 1
        for end, other in ((last, at), (at, last)):
            thick = [w.thick for w in self.draft.floor.walls
                     if shapes.off_line(end, *self.draft.floor.ends(w)) <= 1
                     and shapes.off_line(other, *self.draft.floor.ends(w)) > 1
                     and not _along(self.draft.floor.ends(w), last, at)]  # fmt: skip
            size += sign * max(thick, default=0) / 2
        return max(0.0, size)

    def asks(self) -> list[Ask]:
        if self.last is None:
            return []
        at = self.snap.at if self.snap is not None else self.last
        way = math.degrees(math.atan2(self.last[1] - at[1], at[0] - self.last[0])) % 360
        return [Ask(tr("Comprimento"), length_text(self._reads(at))),
                Ask(tr("Ângulo"), f"{way:.0f}°", angle=True)]  # fmt: skip

    def typed(self, values: tuple[float | None, ...]) -> None:
        last = self.last
        if last is None:
            return
        size, angle = values
        toward: Sequence[float] = self.snap.at if self.snap is not None else (last[0] + 1, last[1])
        if angle is not None:
            turn = math.radians(angle)
            toward = last[0] + 1000 * math.cos(turn), last[1] - 1000 * math.sin(turn)
        elif math.dist(toward, last) < 1:
            toward = last[0] + 1, last[1]
        if size is None:
            if angle is None:
                self.finish()
                return
            reach = math.dist(last, self.snap.at) if self.snap is not None else 1000
            self.add(at_distance(last, toward, max(1, round(reach))))
            return
        end = edit.reaching(self.draft.floor, last, toward, int(size), self.draft.plan.measure)
        self.add(end, int(size))
        self.snap = None if self.last is None else Snap(self.last)

    # --- drawing --------------------------------------------------------------------------------

    def paint(self, painter: QPainter) -> None:
        canvas, last = self.canvas, self.last
        view, t = canvas.view, canvas.tokens
        if self._scribbling and last is None:
            line = QPen(QColor(t.info), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin)  # fmt: skip
            painter.setPen(line)
            painter.drawPolyline(QPolygonF([view.to_screen(p) for p in self.stroke]))
            return
        if self.snap is None or canvas.pointer is None:
            return
        if last is None:
            self._cross(painter, self.snap.at)
        elif self.snap.at != last:
            thick = self.draft.plan.thick
            self._ghost(painter, last, self.snap.at, thick)
            self._length(painter, last, self.snap.at, self._reads(self.snap.at),
                         16 + thick / 2 * view.scale)  # fmt: skip
        self._guides(painter, self.snap)


def _along(ends: tuple[Mm, Mm], a: Sequence[float], b: Sequence[float]) -> bool:
    one, two = shapes.direction(*ends), shapes.direction(a, b)
    return abs(one[0] * two[1] - one[1] * two[0]) < 0.05


class RoomTool(_Drawn):
    """From one corner to the opposite one."""

    letter = "C"

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.first: Mm | None = None
        self.snap: Snap | None = None
        self.held = False

    def press(self, at: Place, event: QMouseEvent) -> None:
        if self.first is None:
            self.first = self.canvas.snap(at, event).at
            self.held = True
        else:
            self.held = False

    def move(self, at: Place, event: QMouseEvent) -> None:
        self.snap = self.canvas.snap(at, event, others=[self.first] if self.first else [])
        if self.first is not None:
            self.canvas.ask(event.position())

    def release(self, at: Place, event: QMouseEvent) -> None:
        if self.first is None:
            return
        far = self.canvas.snap(at, event).at
        pulled = math.dist(self.first, far) * self.canvas.view.scale > 14
        if pulled:
            self._close(far)
        elif not self.held:
            self.escape()  # twice at the same place: never mind

    def double(self, at: Place, event: QMouseEvent) -> None:
        """The second click of someone in a hurry."""
        self.held = False

    def _thick(self) -> int:
        measure = self.draft.plan.measure
        return self.draft.plan.thick * {"inside": 1, "outside": -1}.get(measure, 0)

    def _close(self, far: Mm, sizes: tuple[int | None, int | None] = (None, None)) -> None:
        draft, first = self.draft, self.first
        self.first = None
        self.canvas.entry.put_away()
        if first is None or first[0] == far[0] or first[1] == far[1]:
            return
        floor = edit.with_walls(draft.floor, edit.rectangle(first, far), draft.plan.thick)
        middle = (first[0] + far[0]) // 2, (first[1] + far[1]) // 2
        for axis, size in enumerate(sizes):
            if size is not None:
                floor = self._exact(floor, middle, axis, size, far)
        draft.do(floor, ())
        if shapes.room_at(draft.floor, middle) is None:
            name_room(self.canvas, middle)

    def _exact(self, floor: Floor, inside: Mm, axis: int, size: int, far: Mm) -> Floor:
        """The side of the room with the length typed, whatever the walls around it are like."""
        face = shapes.face_at(floor, inside)
        if face is None or self.draft.plan.measure != "inside":
            return floor
        number = shapes.shape(floor).faces.index(face)
        side = next((s for s in shapes.sides(floor) if s.face == number
                     and abs(s.a[1 - axis] - s.b[1 - axis]) < 1), None)  # fmt: skip
        if side is None or edit.shown(side.length) == size:
            return floor
        corners = {c for w in floor.walls if w.id in side.walls for c in (w.a, w.b)}
        end = min(corners, key=lambda c: abs(floor.corners[c][axis] - far[axis]))
        return edit.with_length(floor, side.walls, size, now=side.length, moving=end, push=False)

    def asks(self) -> list[Ask]:
        if self.first is None:
            return []
        at = self.snap.at if self.snap is not None else self.first
        wide, high = (max(0, abs(at[i] - self.first[i]) - self._thick()) for i in (0, 1))
        return [Ask(tr("Largura"), length_text(wide)), Ask(tr("Altura"), length_text(high))]

    def typed(self, values: tuple[float | None, ...]) -> None:
        if self.first is None:
            return
        at = self.snap.at if self.snap is not None else self.first
        ends = []
        for axis, value in enumerate(values):
            way = -1 if at[axis] < self.first[axis] else 1
            if value is None:
                ends.append(at[axis])
            else:
                ends.append(self.first[axis] + way * (int(value) + self._thick()))
        sizes = tuple(None if v is None else int(v) for v in values)
        self._close((ends[0], ends[1]), (sizes[0], sizes[1]))

    def escape(self) -> bool:
        busy, self.first = self.first is not None, None
        self.canvas.entry.put_away()
        return busy

    def paint(self, painter: QPainter) -> None:
        if self.snap is None or self.canvas.pointer is None:
            return
        first, at = self.first, self.snap.at
        if first is None:
            self._cross(painter, at)
        elif first != at:
            view, thick = self.canvas.view, self.draft.plan.thick
            ring = edit.rectangle(first, at) or [first, at]
            for a, b in pairwise(ring):
                self._ghost(painter, a, b, thick)
            if len(ring) > 2:
                gap = 16 + thick / 2 * view.scale
                left, right = sorted((first[0], at[0]))
                top, bottom = sorted((first[1], at[1]))
                off = self._thick()
                self._length(painter, (left, top), (right, top), max(0, right - left - off), gap)
                self._length(painter, (left, bottom), (left, top), max(0, bottom - top - off), gap)
        self._guides(painter, self.snap)


# --- doors and windows ----------------------------------------------------------------------------


class OpeningTool(_Drawn):
    """It only goes on a wall. It opens to the side the pointer is on."""

    def __init__(self, canvas: PlanCanvas, *, window: bool) -> None:
        super().__init__(canvas)
        self.window = window
        self.letter = "J" if window else "D"
        self.ghost: Floor | None = None

    def _try(self, at: Place, event: QMouseEvent) -> Floor | None:
        floor, options = self.draft.floor, self.draft.options
        reach = max(self.canvas.reach * 2.4, 200)
        wall = min(floor.walls, key=lambda w: shapes.off_line(at, *floor.ends(w)), default=None)
        if wall is None or shapes.off_line(at, *floor.ends(wall)) > reach:
            return None
        a, b = floor.ends(wall)
        kind = options.window if self.window else options.door
        width = options.window_width if self.window else options.door_width
        size = floor.length(wall)
        middle = math.dist(a, shapes.nearest_on(at, a, b))
        free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        step = 1 if free else self.canvas.step
        start = round((middle - min(width, size) / 2) / step) * step
        if not free and abs(middle - size / 2) * self.canvas.view.scale < 9:
            start = round((size - width) / 2)
        made = edit.with_opening(floor, wall.id, kind, start + min(width, size) / 2, width)
        if made is floor:
            return None
        new = made.openings[-1]
        way = shapes.direction(a, b)
        right = (at[0] - a[0]) * -way[1] + (at[1] - a[1]) * way[0] > 0
        far = new.at + new.width / 2 > size / 2
        turned = replace(new, other_side=right, far_hinge=far)
        return replace(made, openings=(*made.openings[:-1], turned))

    def move(self, at: Place, event: QMouseEvent) -> None:
        self.ghost = self._try(at, event)

    def press(self, at: Place, event: QMouseEvent) -> None:
        self.ghost = self._try(at, event)
        if self.ghost is not None:
            new = self.ghost.openings[-1].id
            self.draft.do(self.ghost, {new})
            self.ghost = None

    def double(self, at: Place, event: QMouseEvent) -> None:
        """Already done by the first click."""

    def escape(self) -> bool:
        self.ghost = None
        return False

    def asks(self) -> list[Ask]:
        options = self.draft.options
        width = options.window_width if self.window else options.door_width
        return [Ask(tr("Largura"), length_text(width))]

    def typed(self, values: tuple[float | None, ...]) -> None:
        self.canvas.entry.put_away()
        if values and values[0]:
            if self.window:
                self.draft.options.window_width = int(values[0])
            else:
                self.draft.options.door_width = int(values[0])

    def paint(self, painter: QPainter) -> None:
        paint_chosen(painter, self.canvas)
        if self.ghost is not None:
            name = self.ghost.openings[-1].id
            _outline(painter, self.canvas, self.ghost, name, 0.8)
            _paint_beside(painter, self, self.ghost, name)


# --- measuring ------------------------------------------------------------------------------------


class RulerTool(_Drawn):
    """From one place to another. With Shift the measure stays on the drawing."""

    letter = "M"

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.first: Mm | None = None
        self.second: Mm | None = None
        self.snap: Snap | None = None

    def press(self, at: Place, event: QMouseEvent) -> None:
        here = self.canvas.snap(at, event).at
        if self.first is None or self.second is not None:
            self.first, self.second = here, None

    def move(self, at: Place, event: QMouseEvent) -> None:
        start = self.first if self.second is None else None
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.snap = self.canvas.snap(at, event, start=start, square=None if shift else False)

    def release(self, at: Place, event: QMouseEvent) -> None:
        if self.first is None or self.second is not None or self.snap is None:
            return
        here = self.snap.at
        if math.dist(self.first, here) * self.canvas.view.scale < DRAG_PX:
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.draft.do(edit.with_dimension(self.draft.floor, self.first, here))
            self.first = None
        else:
            self.second = here

    def double(self, at: Place, event: QMouseEvent) -> None: ...

    def keep(self) -> None:
        """What was measured stays."""
        if self.first is not None and self.second is not None:
            self.draft.do(edit.with_dimension(self.draft.floor, self.first, self.second))
            self.first = self.second = None

    def escape(self) -> bool:
        busy, self.first, self.second = self.first is not None, None, None
        return busy

    def paint(self, painter: QPainter) -> None:
        t = self.canvas.tokens
        if self.first is not None:
            end = self.second or (self.snap.at if self.snap is not None else self.first)
            if end != self.first:
                drawing.paint_dimension(painter, self.canvas.view, self.first, end, 0, t.info,
                                        width=2)  # fmt: skip
                self._length(painter, self.first, end, math.dist(self.first, end), 13)
        if self.snap is not None and self.second is None and self.canvas.pointer is not None:
            if self.first is None:
                self._cross(painter, self.snap.at)
            self._guides(painter, self.snap)


# --- things that stand ----------------------------------------------------------------------------


class DeviceTool(_Drawn):
    letter = "R"

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.at: Mm | None = None

    def move(self, at: Place, event: QMouseEvent) -> None:
        free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        self.at = _mm(at) if free else edit.snap(at, max(1, self.canvas.step))

    def press(self, at: Place, event: QMouseEvent) -> None:
        self.move(at, event)
        draft, kind = self.draft, self.draft.options.device
        if self.at is None:
            return
        old = [d for d in draft.floor.devices if d.kind == "router"]
        if kind == "router" and len(old) == 1:
            floor = replace(draft.floor, devices=tuple(
                replace(d, at=self.at) if d is old[0] else d for d in draft.floor.devices
            ))  # fmt: skip
            draft.do(floor, {old[0].id})
            return
        floor = edit.with_device(draft.floor, kind, self.at)
        draft.do(floor, {floor.devices[-1].id})

    def paint(self, painter: QPainter) -> None:
        paint_chosen(painter, self.canvas)
        if self.at is not None and self.canvas.pointer is not None:
            ghost = Device("ghost", self.draft.options.device, self.at)
            drawing.paint_device(painter, self.canvas.view, ghost, self.canvas.tokens, faint=True)


class ThingTool(_Drawn):
    """Furniture goes with its back to the wall that is near. ``G`` turns it."""

    letter = "F"

    def __init__(self, canvas: PlanCanvas) -> None:
        super().__init__(canvas)
        self.ghost: Thing | None = None
        self.angle = 0

    def move(self, at: Place, event: QMouseEvent) -> None:
        kind = self.draft.options.thing
        free = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        place, angle = _mm(at) if free else edit.snap(at, max(1, self.canvas.step)), self.angle
        if not free and self.draft.keys.magnet:
            reach = max(self.canvas.reach * 1.5, 250)
            held = edit.against_wall(self.draft.floor, SIZES[kind], at, reach)
            if held is not None:
                place, angle = held
        self.ghost = Thing("ghost", kind, place, SIZES[kind], angle, self.draft.options.color)

    def press(self, at: Place, event: QMouseEvent) -> None:
        self.move(at, event)
        if self.ghost is not None:
            ghost = self.ghost
            floor = edit.with_thing(self.draft.floor, ghost.kind, ghost.at, ghost.angle,
                                    ghost.color)  # fmt: skip
            self.draft.do(floor, {floor.things[-1].id})

    def key(self, event: QKeyEvent) -> bool:
        if event.text().casefold() == "g":
            self.angle = (self.angle + 90) % 360
            if self.ghost is not None:
                self.ghost = replace(self.ghost, angle=self.angle)
            return True
        return False

    def paint(self, painter: QPainter) -> None:
        paint_chosen(painter, self.canvas)
        if self.ghost is not None and self.canvas.pointer is not None:
            t = self.canvas.tokens
            drawing.paint_thing(painter, self.canvas.view, self.ghost, t, color=QColor(t.info))


class FloorTool(_Drawn):
    """A click covers the floor of a room; one more of the same takes it out."""

    letter = "B"
    cursor = Qt.CursorShape.PointingHandCursor

    def press(self, at: Place, event: QMouseEvent) -> None:
        draft, place = self.draft, _mm(at)
        room = shapes.room_at(draft.floor, place)
        finish = draft.options.finish
        if room is not None and room.finish == finish:
            finish = ""
        taken = {r.name.casefold() for r in draft.floor.rooms}
        count = 1
        while (name := tr("Cômodo {n}").format(n=count)).casefold() in taken:
            count += 1
        draft.do(edit.with_finish(draft.floor, place, finish, name))

    def paint(self, painter: QPainter) -> None:
        canvas = self.canvas
        if canvas.pointer is None:
            return
        face = shapes.face_at(self.draft.floor, canvas.pointer)
        if face is not None:
            t, view = canvas.tokens, canvas.view
            path = view.transform.map(drawing.face_path(face))
            finish = self.draft.options.finish
            if finish:
                soft = finishes.brush(finish, view, dark=t.dark, ratio=canvas.devicePixelRatioF())
                painter.save()
                painter.setOpacity(0.55)
                painter.fillPath(path, soft)
                painter.restore()
            painter.setPen(QPen(QColor(t.info), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)


class TextTool(_Drawn):
    """The name of the room that was clicked, or a note anywhere."""

    letter = "T"
    cursor = Qt.CursorShape.IBeamCursor

    def press(self, at: Place, event: QMouseEvent) -> None:
        draft, canvas = self.draft, self.canvas
        note = draft.options.note or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if not note and shapes.face_at(draft.floor, at) is not None:
            name_room(canvas, _mm(at))
            return

        def write(text: str) -> None:
            if text:
                floor = edit.with_note(draft.floor, text, _mm(at))
                draft.do(floor, {floor.notes[-1].id})

        canvas.naming.ask(tr("Anotação"), event.position(), write, most=MAX_TEXT)

    def double(self, at: Place, event: QMouseEvent) -> None: ...

    def paint(self, painter: QPainter) -> None:
        canvas = self.canvas
        if canvas.pointer is None or self.draft.options.note:
            return
        face = shapes.face_at(self.draft.floor, canvas.pointer)
        if face is not None:
            soft = QColor(canvas.tokens.info)
            soft.setAlphaF(0.12)
            painter.fillPath(canvas.view.transform.map(drawing.face_path(face)), soft)


def all_tools(canvas: PlanCanvas) -> dict[str, Tool]:
    return {
        "select": SelectTool(canvas),
        "hand": HandTool(canvas),
        "wall": WallTool(canvas),
        "room": RoomTool(canvas),
        "door": OpeningTool(canvas, window=False),
        "window": OpeningTool(canvas, window=True),
        "ruler": RulerTool(canvas),
        "device": DeviceTool(canvas),
        "text": TextTool(canvas),
        "thing": ThingTool(canvas),
        "floor": FloorTool(canvas),
    }


__all__ = [
    "DeviceTool", "FloorTool", "HandTool", "OpeningTool", "RoomTool", "RulerTool", "SelectTool",
    "TextTool", "ThingTool", "WallTool", "all_tools", "name_room", "paint_chosen",
]  # fmt: skip
