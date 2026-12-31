"""The drawing board: it shows a floor, comes closer and moves over it, and gives the pointer to the
tool in use. On the map there is no tool: a click says where the computer is, and pulling moves the
sheet.

What does not change with the pointer is drawn once and kept as a picture. While the sheet moves,
that picture moves along, and it is drawn again when the hand stops."""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import partial

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QEnterEvent,
    QFocusEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QLineEdit, QSizePolicy, QToolTip, QWidget

from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.backdrop import Placing
from ispbench.domain.floorplan import Device, Floor, Mm, Point, bounds, to_mm
from ispbench.domain.plan_measures import Snap, snapped
from ispbench.gui import icons, screen_first
from ispbench.gui.plan import drawing, labels
from ispbench.gui.plan import showing as shows
from ispbench.gui.plan.draft import Draft
from ispbench.gui.plan.drawing import RULER, HeatPicture, Word
from ispbench.gui.plan.entry import Ask, MeasureEntry, NameEntry
from ispbench.gui.plan.showing import Showing
from ispbench.gui.plan.view import View, around, step_for
from ispbench.gui.theme import Tokens
from ispbench.i18n import tr

PAPER = (0, 0, 12_000, 8_000)
"""What an empty plan shows: a small home with room around it."""
MARGIN = 46.0
REACH_PX = 10.0
"""How near is on it."""
DRAG_PX = 5.0
WALK_MM, FINE_MM = 250, 50
"""How far an arrow takes the computer on the map, and how far with Shift."""
SLOW_MS = 9.0
"""A layer that takes longer than this is only drawn again when the hand stops."""
PEEK_S = 0.35
DOT, SMALL_DOT, TINY_DOT = 7.0, 4.5, 2.8
CROWD = 80
"""From this many points in sight on, they are smaller."""


@dataclass(frozen=True, slots=True)
class Pin:
    """A place where something was measured."""

    key: str
    at: Point
    text: str
    """The value as it is read: ``210 Mbps``."""
    tip: str
    color: QColor | None = None
    exact: bool = True


@dataclass(frozen=True, slots=True)
class Ghost:
    """A device where it could be."""

    id: str
    kind: str
    at: Point
    chosen: bool = False


@dataclass(slots=True)
class MapLayer:
    """What the map puts on the plan."""

    picture: HeatPicture | None = None
    pins: list[Pin] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)
    """The number of each room, by the id of its name."""
    hints: list[Point] = field(default_factory=list)
    stops: list[Point] = field(default_factory=list)
    """Of the guided walk, in order; the first is the next one."""
    done: int = 0
    other: HeatPicture | None = None
    """Before, to the left of the divider."""
    other_pins: list[Pin] = field(default_factory=list)
    divided: bool = False
    """There are two maps, even when one of them has nothing on this floor."""
    sides: tuple[str, str] = ("", "")
    split: float = 0.5
    ghosts: list[Ghost] = field(default_factory=list)
    """The devices of the simulation, to be moved around."""
    line: QPainterPath | None = None
    """Up to where the signal is good."""
    walls: list[tuple[Point, Point, QColor]] = field(default_factory=list)
    """The ones that hold more of the signal than the plan says, or less."""
    target: Point | None = None
    """The best place for the device in hand."""
    zone: QPainterPath | None = None
    """Around it, where it does about as well."""


@dataclass(slots=True)
class _Still:
    """What does not move while something else does."""

    floor: Floor
    view: View
    names: frozenset[str]
    """What moves, and is not in the picture."""
    picture: QPixmap
    words: list[labels.Label]
    middles: dict[str, Point]
    """Where each name was before."""


def _on_painted(old: Floor, new: Floor, names: frozenset[str]) -> frozenset[str]:
    """What stands on a floor that is about to be painted again: it goes over it."""
    found: set[str] = set()
    for floor in (old, new):
        for room in floor.rooms:
            face = shapes.face_of(floor, room) if room.finish else None
            if face is None or not names & {room.id, *face.walls}:
                continue
            found |= {room.id, *face.walls}
            found |= {t.id for t in floor.things if face.has(t.at)}
            found |= {d.id for d in floor.devices if face.has(d.at)}
            found |= {o.id for o in floor.openings if o.wall in face.walls}
    return frozenset(found)


class PlanCanvas(QWidget):
    hovered = Signal(object)
    """The place under the pointer, in millimeters; ``None`` when it leaves."""
    viewed = Signal()
    left_out = Signal(int)
    """How many words had no room."""
    placed = Signal(object)
    """The place in the home where the person says the computer is."""
    confirmed = Signal()
    """Enter: measure here."""
    pin_moved = Signal(str, object)
    ghost_moved = Signal(str, object)
    menu_asked = Signal(object)
    offered = Signal(str, str, object)
    """Something to do about what was just drawn: the words, the button and what it does."""
    tool_changed = Signal(str)
    words_toggled = Signal()

    def __init__(self, tokens: Tokens, *, live: bool = True) -> None:
        """``live``: people touch it. Otherwise it is a picture that always shows the whole home."""
        super().__init__()
        self.tokens = tokens
        self.live = live
        self.draft: Draft | None = None
        self.editing = False
        self.showing: Showing = shows.level("usual")
        self.view = View()
        self.wheel = "auto"
        self.letters = True
        """Whether a single letter changes the tool."""
        self.map = MapLayer()
        self.here: Point | None = None
        self.busy = False
        self.backdrop: tuple[QImage, Placing] | None = None
        self.preview: Floor | None = None
        """The floor while something is being moved."""
        self.hidden_words = 0
        self.pointer: tuple[float, float] | None = None
        self._words: list[labels.Label] = []
        self._layer: QPixmap | None = None
        self._still: _Still | None = None
        self._layer_view = View()
        self._layer_ms = 0.0
        self._fitted = True
        self._panning: QPointF | None = None
        self._space = False
        self._pressed: QPointF | None = None
        self._pressed_pin: Pin | None = None
        self._dragging = False
        self._by_keyboard = False
        """Who gets here with Tab needs to see where the focus is; who clicked knows."""
        self._split_drag = False
        self._ghost_drag = ""
        self._peek: float | None = None
        self._beat = 0.0
        self._settle = QTimer(self, singleShot=True, interval=70)
        self._settle.timeout.connect(self._redraw)
        self._pulse = QTimer(self, interval=40)
        self._pulse.timeout.connect(self._tick)
        self.known_rooms: Callable[[], list[str]] = list
        """The names of rooms to offer; whoever holds the canvas says."""
        self.tools: dict[str, Tool] = {}
        self.tool: Tool | None = None
        self.entry = MeasureEntry(self)
        self.entry.given.connect(self._typed)
        self.entry.left.connect(self._escape)
        self.naming = NameEntry(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 260)
        self.setAccessibleName(tr("Planta da casa"))
        if live:
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(760, 520)

    # --- what it shows --------------------------------------------------------------------------

    @property
    def floor(self) -> Floor:
        if self.preview is not None:
            return self.preview
        return self.draft.floor if self.draft is not None else Floor(id="f1")

    def set_draft(self, draft: Draft | None) -> None:
        if draft is self.draft:
            return
        if self.draft is not None:
            self.draft.changed.disconnect(self._drafted)
            self.draft.chosen_changed.disconnect(self._drafted)
        self.draft = draft
        if draft is not None:
            draft.changed.connect(self._drafted)
            draft.chosen_changed.connect(self._drafted)
        self.fit()

    def _drafted(self) -> None:
        self.preview = None
        self._redraw()

    def set_editing(self, on: bool) -> None:
        self.editing = on
        self.preview = None
        if self.tool is not None:
            (self.tool.start if on else self.tool.stop)()
        self._cursor()
        self._redraw()

    def set_showing(self, showing: Showing) -> None:
        self.showing = showing
        self._redraw()

    def set_map(self, layer: MapLayer) -> None:
        self.map = layer
        self._redraw()

    def set_backdrop(self, image: QImage | None, placing: Placing | None) -> None:
        self.backdrop = None if image is None or placing is None else (image, placing)
        self._redraw()

    def set_here(self, here: Point | None) -> None:
        self.here = here
        self.update()

    def set_busy(self, on: bool) -> None:
        self.busy = on
        if on and self._moves():
            self._pulse.start()
        else:
            self._pulse.stop()
        self.update()

    @staticmethod
    def _moves() -> bool:
        from ispbench.gui.plots.base import moves

        return moves()

    def _tick(self) -> None:
        self._beat = (self._beat + 0.025) % 1.0
        self.update()

    # --- the view -------------------------------------------------------------------------------

    @property
    def area(self) -> QRectF:
        """Where there is drawing: without the rulers."""
        edge = RULER if shows.GRID in self.showing else 0
        return QRectF(edge, edge, self.width() - edge, self.height() - edge)

    @property
    def reach(self) -> float:
        """In millimeters, how near the pointer has to be."""
        return REACH_PX / self.view.scale

    def to_screen(self, point: Point) -> QPointF:
        """Of a place in meters, as the runs keep it."""
        return self.view.to_screen((point[0] * 1000, point[1] * 1000))

    def box(self) -> tuple[int, int, int, int]:
        others = [*(to_mm(p.at) for p in self.map.pins), *shapes.reach_of(self.floor)]
        return bounds(self.floor, others) or PAPER

    def fit(self) -> None:
        """The whole home in the window."""
        self._fitted = True
        edge = MARGIN if self.live else 18.0
        self.set_view(around(self.box(), self.area.adjusted(edge, edge, -edge, -edge)), keep=True)

    @property
    def fitted(self) -> bool:
        """The whole home is in sight, and stays so when the window changes."""
        return self._fitted

    def show_box(self, box: tuple[float, float, float, float]) -> None:
        self.set_view(around(box, self.area.adjusted(12, 12, -12, -12), most=0.3))

    def fit_chosen(self) -> None:
        if self.draft is None or not self.draft.chosen:
            self.fit()
            return
        piece = edit.taken(self.floor, self.draft.whole())
        box = bounds(piece)
        if box is not None:
            edge = MARGIN * 2
            self.set_view(around(box, self.area.adjusted(edge, edge, -edge, -edge), most=0.5))

    def set_view(self, view: View, *, keep: bool = False) -> None:
        if not keep:
            self._fitted = False
        if view == self.view and self._layer is not None:
            return
        self.view = view
        if self._layer is not None and self._layer_ms > SLOW_MS:
            self._settle.start()
            self.update()
        else:
            self._redraw()
        self.viewed.emit()

    def zoom(self, by: float, at: QPointF | None = None) -> None:
        self.set_view(self.view.zoomed(by, at or self.area.center()))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        if self._fitted:
            self.fit()
        self._redraw()

    # --- the magnet -----------------------------------------------------------------------------

    @property
    def step(self) -> int:
        if self.draft is None:
            return 50
        return self.draft.keys.aids(step_for(self.view.scale)).step or 1

    def snap(
        self, p: Sequence[float], event: QMouseEvent | None = None, *, start: Mm | None = None,
        others: Sequence[Mm] = (), but: Sequence[str] = (), square: bool | None = None,
    ) -> Snap:  # fmt: skip
        """Where the hand meant to point."""
        if self.draft is None:
            return Snap((round(p[0]), round(p[1])))
        off = event is not None and bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        aids = self.draft.keys.aids(step_for(self.view.scale), off=off)
        if square is False:
            aids = type(aids)(aids.step, aids.magnet, square=False)
        return snapped(self.draft.floor, p, self.reach, aids, start=start, others=others, but=but)

    # --- tools ----------------------------------------------------------------------------------

    def use(self, key: str) -> None:
        tool = self.tools[key]
        if tool is self.tool:
            return
        if self.tool is not None:
            self.tool.stop()
        self.tool = tool
        self.entry.put_away()
        self.naming.put_away()
        self.preview = None
        if self.editing:
            tool.start()
        self._cursor()
        self._redraw()
        self.tool_changed.emit(key)

    def _cursor(self) -> None:
        if not self.live:
            return
        shape = Qt.CursorShape.ArrowCursor
        if self._panning is not None:
            shape = Qt.CursorShape.ClosedHandCursor
        elif self._space:
            shape = Qt.CursorShape.OpenHandCursor
        elif self.editing and self.tool is not None:
            shape = self.tool.cursor
        self.setCursor(shape)

    def ask(self, at: QPointF | None = None) -> None:
        """The fields of the tool in use, when it has something to be told."""
        asks = self.tool.asks() if self.tool is not None and self.editing else []
        if not asks:
            self.entry.put_away()
            return
        place = at or (self.view.to_screen(self.pointer) if self.pointer else self.area.center())
        self.entry.show_for(asks, place)

    def _typed(self, values: tuple[float | None, ...]) -> None:
        if self.tool is not None:
            self.tool.typed(values)
        self.setFocus()

    def _escape(self) -> None:
        if self.tool is None or not self.editing:
            return
        if not self.tool.escape() and self.tool is not self.tools.get("select"):
            self.use("select")
        self.update()

    def word_at(self, at: QPointF) -> Word | None:
        """The word under the pointer, when it is one to click on."""
        for each in reversed(self._words):
            if each.at is not None and isinstance(each.key, Word) and each.box.contains(at):
                return each.key
        return None

    def place_of(self, word_kind: str, name: str) -> QPointF | None:
        for each in self._words:
            key = each.key
            if isinstance(key, Word) and key.kind == word_kind and key.id == name:
                return each.at
        return None

    # --- the pointer ----------------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        at = event.position()
        if not self.live or self.draft is None:
            return
        middle = event.button() is Qt.MouseButton.MiddleButton
        left = event.button() is Qt.MouseButton.LeftButton
        if middle or (left and self._space):
            self._panning = at
            self._cursor()
            return
        if self.editing and self.tool is not None:
            if left:
                self._pressed = at
                self.tool.press(self.view.to_plan(at), event)
                self.update()
            return
        if left:
            self._pressed, self._dragging = at, False
            self._pressed_pin = self.pin_at(at)
            line = self._split_x()
            self._split_drag = line is not None and abs(at.x() - line) < 14
            self._ghost_drag = self._on_ghost(at)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        at = event.position()
        if not self.live or self.draft is None:
            return
        if self._panning is not None:
            step = at - self._panning
            self._panning = at
            self.set_view(self.view.moved(step.x(), step.y()))
            return
        self.pointer = self.view.to_plan(at)
        self.hovered.emit(self.pointer)
        if self.editing and self.tool is not None:
            self.tool.move(self.pointer, event)
            self.update()
            return
        self._move_on_map(event)
        self.update()

    def _move_on_map(self, event: QMouseEvent) -> None:
        at = event.position()
        if self._pressed is None or not event.buttons() & Qt.MouseButton.LeftButton:
            pin = self.pin_at(at)
            line = self._split_x()
            near = line is not None and abs(at.x() - line) < 14
            self.setCursor(
                Qt.CursorShape.OpenHandCursor if self._on_ghost(at)
                else Qt.CursorShape.SplitHCursor if near
                else Qt.CursorShape.PointingHandCursor if pin is not None
                else Qt.CursorShape.ArrowCursor
            )  # fmt: skip
            if pin is not None:
                QToolTip.showText(event.globalPosition().toPoint(), pin.tip, self)
            else:
                QToolTip.hideText()
            return
        if self._ghost_drag:
            self._move_ghost(self._ghost_drag, self.view.to_plan(at))
            return
        if self._split_drag:
            box = self._map_box()
            self.map.split = max(0.02, min(0.98, (at.x() - box.left()) / max(1.0, box.width())))
            self._redraw()
            return
        if not self._dragging:
            if (at - self._pressed).manhattanLength() < DRAG_PX:
                return
            self._dragging = True
            if self._pressed_pin is not None and not self._pressed_pin.exact:
                self._pressed_pin = None  # its place is that of the name of the room
        if self._pressed_pin is None and not self.busy:
            step = at - self._pressed
            self._pressed = at
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.set_view(self.view.moved(step.x(), step.y()))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        at = event.position()
        if self._panning is not None:
            self._panning = None
            self._cursor()
            return
        if not self.live or self.draft is None or event.button() is not Qt.MouseButton.LeftButton:
            return
        if self.editing and self.tool is not None:
            if self._pressed is not None:
                self._pressed = None
                self.tool.release(self.view.to_plan(at), event)
                self.update()
            return
        pressed, self._pressed = self._pressed, None
        pin, self._pressed_pin = self._pressed_pin, None
        if self._split_drag or self._ghost_drag:
            self._split_drag, self._ghost_drag = False, ""
            return
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if pressed is None or self.busy:
            return
        if self._dragging:
            self._dragging = False
            if pin is not None:
                x, y = self.view.to_plan(at)
                self.pin_moved.emit(pin.key, (round(x) / 1000, round(y) / 1000))
            return
        self._place(at, pin)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if self.live and self.editing and self.tool is not None \
                and event.button() is Qt.MouseButton.LeftButton:  # fmt: skip
            self.tool.double(self.view.to_plan(event.position()), event)
            self.update()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802 - Qt
        if not self.live or self.draft is None:
            return
        at = QPointF(event.pos())
        if self.editing and self.tool is not None and self.tool.escape():
            self.update()  # it ends the wall being drawn, as in any other program
            return
        if self.editing:
            word = self.word_at(at)
            part = shapes.part_at(self.floor, self.view.to_plan(at), self.reach)
            name = word.id if word is not None and word.id else part.id if part else None
            if name is not None and name not in self.draft.chosen:
                self.draft.choose({name})
        self.menu_asked.emit(event.globalPos())

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt
        super().leaveEvent(event)
        self.pointer = None
        self.hovered.emit(None)
        self.update()

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt
        super().enterEvent(event)
        if self.editing and not (self.entry.isVisible() or self.naming.isVisible()):
            window = self.window()
            if window.isActiveWindow() and not isinstance(window.focusWidget(), QLineEdit):
                self.setFocus()  # so that the letters work right after picking a tool

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt
        if not self.live:
            event.ignore()
            return
        event.accept()
        turn, pixels, keys = event.angleDelta(), event.pixelDelta(), event.modifiers()
        fingers = (
            event.phase() is not Qt.ScrollPhase.NoScrollPhase
            or (not pixels.isNull() and turn.y() % 120 != 0)
        )  # fmt: skip
        pans = self.wheel == "pan" or (self.wheel == "auto" and fingers)
        if keys & Qt.KeyboardModifier.ControlModifier:
            pans = False
        elif keys & Qt.KeyboardModifier.ShiftModifier:
            pans = True
        if pans:
            step = QPointF(pixels) if not pixels.isNull() else QPointF(turn) / 2
            if keys & Qt.KeyboardModifier.ShiftModifier and not step.x():
                step = QPointF(step.y(), 0)
            self.set_view(self.view.moved(step.x(), step.y()))
            return
        self.zoom(1.0015 ** (turn.y() or turn.x()), event.position())

    def event(self, event: QEvent) -> bool:
        if isinstance(event, QNativeGestureEvent) and self.live \
                and event.gestureType() is Qt.NativeGestureType.ZoomNativeGesture:  # fmt: skip
            self.zoom(1 + event.value(), event.position())
            return True
        if event.type() == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent):
            plain = not event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
            )
            if plain and event.text().strip():
                event.accept()  # a letter here is a tool, and not a shortcut of the window
                return True
        return super().event(event)

    # --- the keyboard ---------------------------------------------------------------------------

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        if not self.live or self.draft is None:
            super().keyPressEvent(event)
            return
        key, text = event.key(), event.text()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space = True
            self._cursor()
        elif not ctrl and text in ("+", "="):
            self.zoom(1.25)
        elif not ctrl and text in ("-", "_") and not self.entry.isVisible():
            self.zoom(0.8)
        elif not ctrl and text == "0" and not self.entry.isVisible():
            self.fit()
        elif self.letters and not ctrl and text.casefold() == "z":
            self.fit_chosen()
        elif self.letters and not ctrl and text.casefold() == "l":
            if not event.isAutoRepeat():
                self._peek = time.monotonic()
                self.words_toggled.emit()
        elif self.editing:
            if not self._key_on_plan(event):
                super().keyPressEvent(event)
        elif not self._key_on_map(event):
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        if event.isAutoRepeat():
            return
        if event.key() == Qt.Key.Key_Space:
            self._space = False
            self._cursor()
        elif event.text().casefold() == "l" and self._peek is not None:
            held, self._peek = time.monotonic() - self._peek, None
            if held > PEEK_S:  # only a look
                self.words_toggled.emit()
        else:
            super().keyReleaseEvent(event)

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt
        super().focusInEvent(event)
        keys = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self._by_keyboard = event.reason() in keys
        self.update()

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt
        super().focusOutEvent(event)
        self._space, self._peek = False, None
        self._cursor()
        self.update()

    def _key_on_plan(self, event: QKeyEvent) -> bool:
        draft, tool = self.draft, self.tool
        if draft is None or tool is None:
            return False
        key, text, keys = event.key(), event.text(), event.modifiers()
        ctrl = bool(keys & Qt.KeyboardModifier.ControlModifier)
        shift = bool(keys & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Escape:
            self._escape()
        elif not ctrl and (text.isdecimal() or (text and text in ",.")) and tool.asks():
            self.ask(tool.ask_place())
            self.entry.begin(text)
        elif tool.key(event):
            pass
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            draft.erase()
        elif key in _ARROWS and draft.chosen:
            dx, dy = _ARROWS[key]
            size = self.step * (10 if shift else 1)
            draft.nudge(dx * size, dy * size)
        elif ctrl and (action := _WITH_CTRL.get(key)) is not None:
            at = self.pointer
            action(draft, (round(at[0]), round(at[1])) if at is not None else None, shift)
        elif not ctrl and self.letters and (wanted := self._by_letter(text)) is not None:
            self.use(wanted)
        elif not ctrl and self.letters and text.casefold() == "g":
            draft.turn(90)
        else:
            return False
        self.update()
        return True

    def _by_letter(self, text: str) -> str | None:
        return next((k for k, t in self.tools.items() if t.letter == text.upper() != ""), None)

    def _key_on_map(self, event: QKeyEvent) -> bool:
        if self.busy:
            return False
        key = event.key()
        if key in _ARROWS:
            fine = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            dx, dy = (way * (FINE_MM if fine else WALK_MM) for way in _ARROWS[key])
            if self.map.ghosts:
                if (ghost := self._chosen_ghost()) is not None:
                    x, y = to_mm(ghost.at)
                    self._move_ghost(ghost.id, (x + dx, y + dy))
                return True
            if self.here is None:
                left, top, right, bottom = self.box()
                x, y = edit.snap(((left + right) / 2, (top + bottom) / 2), WALK_MM)
            else:
                x, y = to_mm(self.here)
                x, y = x + dx, y + dy
            self.here = (x / 1000, y / 1000)
            self.placed.emit(self.here)
            self.update()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.here is not None:
                self.confirmed.emit()
            return True
        if key == Qt.Key.Key_Escape:
            self.here = None
            self.placed.emit(None)
            self.update()
            return True
        return False

    # --- places on the map ----------------------------------------------------------------------

    def pin_at(self, at: QPointF) -> Pin | None:
        x, y = (v / 1000 for v in self.view.to_plan(at))
        reach = (REACH_PX + 6) / self.view.scale / 1000
        near = [p for p in self._pins() if abs(p.at[0] - x) <= reach and abs(p.at[1] - y) <= reach]
        best = min(near, key=lambda p: math.dist(p.at, (x, y)), default=None)
        return best if best is not None and math.dist(best.at, (x, y)) <= reach else None

    def _pins(self) -> list[Pin]:
        """The ones in sight: with two maps, each side has its own."""
        line = self._split_x()
        if line is None:
            return self.map.pins
        return [
            *(p for p in self.map.other_pins if self.to_screen(p.at).x() < line),
            *(p for p in self.map.pins if self.to_screen(p.at).x() >= line),
        ]

    def _on_ghost(self, at: QPointF) -> str:
        """The name of the device there, if any."""
        near = [(math.dist(self.to_screen(g.at).toTuple(), at.toTuple()), g.id)
                for g in self.map.ghosts]  # fmt: skip
        far, name = min(near, default=(math.inf, ""))
        return name if far < 20 else ""

    def _chosen_ghost(self) -> Ghost | None:
        return next((g for g in self.map.ghosts if g.chosen), None)

    def _move_ghost(self, name: str, place: Sequence[float]) -> None:
        """It follows the pointer at once; the colors come as soon as they are ready."""
        at = round(place[0] / 10) / 100, round(place[1] / 10) / 100
        floor = self.floor
        if shapes.closes(floor) and shapes.face_at(floor, to_mm(at)) is None:
            return
        self.map.ghosts = [replace(g, at=at, chosen=True) if g.id == name
                           else replace(g, chosen=False) for g in self.map.ghosts]  # fmt: skip
        self.ghost_moved.emit(name, at)
        self.update()

    def _place(self, at: QPointF, pin: Pin | None) -> None:
        if self.map.ghosts:
            ghost = self._chosen_ghost()
            if ghost is not None:
                self._move_ghost(ghost.id, self.view.to_plan(at))
            return
        if pin is not None and pin.exact:
            self.here = pin.at
        else:
            targets = [*self.map.stops[:1], *self.map.hints]
            near = min(targets, key=lambda p: (self.to_screen(p) - at).manhattanLength(),
                       default=None)  # fmt: skip
            if near is not None and (self.to_screen(near) - at).manhattanLength() < 26:
                self.here = near
            else:
                x, y = self.view.to_plan(at)
                self.here = (round(x / 10) / 100, round(y / 10) / 100)
        self.placed.emit(self.here)
        self.update()

    # --- drawing --------------------------------------------------------------------------------

    def _redraw(self) -> None:
        """The still layer is not good any more."""
        self._settle.stop()
        self._layer = None
        self.update()

    def refresh(self) -> None:
        self._redraw()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        screen_first.drawing()
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        painter.fillRect(self.rect(), QColor(self.tokens.surface))
        if self.draft is None:
            return
        if self.preview is not None and self.editing:
            self._paint_moving(painter)
        elif self._layer is None:
            self._still = None
            self._layer = self._draw_layer()
        if self.preview is not None and self.editing:
            pass  # already there
        elif self._layer is None:
            return
        elif self._layer_view == self.view:
            painter.drawPixmap(0, 0, self._layer)
        else:
            old, by = self._layer_view, self.view.scale / self._layer_view.scale
            corner = self.view.to_screen((old.x, old.y))
            painter.setTransform(QTransform(by, 0, 0, by, corner.x(), corner.y()))
            painter.drawPixmap(0, 0, self._layer)
            painter.resetTransform()
        if self.editing and self.tool is not None:
            self.tool.paint(painter)
        else:
            self._paint_split(painter)
            if self.map.target is not None:
                drawing.paint_target(painter, self.to_screen(self.map.target), self.tokens)
            for ghost in sorted(self.map.ghosts, key=lambda g: g.chosen):
                device = Device(ghost.id, ghost.kind, to_mm(ghost.at))
                drawing.paint_device(painter, self.view, device, self.tokens, ghost=ghost.chosen,
                                     held=True)  # fmt: skip
            if self.here is not None and not self.map.ghosts:
                self.paint_here(painter, self.to_screen(self.here))
        if shows.GRID in self.showing:
            chosen = self.draft.chosen
            box = bounds(edit.taken(self.floor, chosen)) if chosen and self.editing else None
            drawing.paint_rulers(painter, self.view, self.width(), self.height(), self.tokens,
                                 self.font(), self.pointer, box)  # fmt: skip
        if self.hasFocus() and self.live and self._by_keyboard:
            painter.setPen(QPen(QColor(self.tokens.accent), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))

    def _paint_moving(self, painter: QPainter) -> None:
        """While something is pulled, only what it changes is drawn at each step."""
        draft, preview, t = self.draft, self.preview, self.tokens
        if draft is None or preview is None:
            return
        names, still = edit.redrawn(draft.floor, preview), self._still
        names |= _on_painted(draft.floor, preview, names)
        if still is not None and (still.floor is not draft.floor or still.view != self.view
                                  or still.picture.devicePixelRatio() != self.devicePixelRatioF()
                                  or still.picture.deviceIndependentSize().toSize() != self.size()
                                  ):  # fmt: skip
            still = None
        if still is None or not names <= still.names:
            if still is not None:
                names |= still.names
            middles = {
                word.key.id: self.view.to_plan(word.at)
                for word in self._words
                if isinstance(word.key, Word) and word.key.kind == "room" and word.at is not None
            }
            self.preview = None  # it starts from how everything was
            picture = self._draw_layer(drawing.Draws(names))
            self.preview = preview
            self._layer = None
            still = self._still = _Still(draft.floor, self.view, names, picture, self._words,
                                         middles)  # fmt: skip
        painter.drawPixmap(0, 0, still.picture)
        draws = drawing.Draws(still.names, moving=True)
        drawing.paint_floor(painter, self.view, preview, t, self.showing,
                            usual=draft.plan.material, draws=draws)  # fmt: skip
        base = self.font()
        words = drawing.floor_labels(self.view, preview, self.showing, base,
                                     measure=draft.plan.measure, chosen=draft.chosen,
                                     draws=draws, middles=still.middles)  # fmt: skip
        labels.arrange(words, base, scale=self.showing.size, room=self.area.adjusted(2, 2, -2, -2),
                       taken=[w.box for w in still.words if w.at is not None])  # fmt: skip
        for each in words:
            labels.paint(painter, each, base, scale=self.showing.size, ink=t.text,
                         muted=t.text_muted, behind=t.surface,
                         quick=each.kind == labels.MEASURE)  # fmt: skip
        self._words = [*still.words, *words]

    def _draw_layer(self, draws: drawing.Draws = drawing.ALL) -> QPixmap:
        start = time.perf_counter()
        ratio = self.devicePixelRatioF()
        layer = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
        layer.setDevicePixelRatio(ratio)
        layer.fill(Qt.GlobalColor.transparent)
        painter = QPainter(layer)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.paint_plan(painter, self.view, self.area, draws)
        painter.end()
        self._layer_view = self.view
        self._layer_ms = (time.perf_counter() - start) * 1000
        return layer

    def paint_plan(
        self, painter: QPainter, view: View, area: QRectF, draws: drawing.Draws = drawing.ALL
    ) -> None:
        """Everything but what follows the pointer."""
        if not self.live:
            self.view = view
        draft, t, showing = self.draft, self.tokens, self.showing
        if draft is None:
            return
        floor, plan = self.floor, draft.plan
        if self.backdrop is not None and self.editing and self.backdrop[1].shown:
            image, placing = self.backdrop
            painter.save()
            painter.setOpacity(placing.fade / 100)
            painter.setTransform(drawing.backdrop_transform(view, image, placing), combine=True)
            painter.drawImage(0, 0, image)
            painter.restore()
        if shows.GRID in showing:
            drawing.paint_grid(painter, view, area, t)
        below = draft.below() if self.editing else None
        if below is not None:
            drawing.paint_walls(painter, view, below, t, faint=0.16)
            for thing in below.things:
                if thing.kind == "stairs":
                    drawing.paint_thing(painter, view, thing, t, solid=False,
                                        color=drawing.mixed(t.text, t.surface, 0.8))  # fmt: skip
        if not self.editing:
            self._paint_heat(painter, view, floor)
        elif chosen := [r for r in floor.rooms if r.id in draft.chosen]:
            soft = QColor(t.info)
            soft.setAlphaF(0.1)
            for face in {shapes.face_of(floor, r) for r in chosen} - {None}:
                if face is not None:
                    painter.fillPath(view.transform.map(drawing.face_path(face)), soft)
        drawing.paint_floor(painter, view, floor, t, showing, usual=plan.material,
                            behind=None if self.editing else t.surface, draws=draws)  # fmt: skip
        if not self.editing:
            drawing.paint_stripes(painter, view, self.map.walls, t)
            if self.map.zone is not None:
                drawing.paint_zone(painter, view, self.map.zone, t)
        self._write(painter, view, area, floor, draws)

    def _paint_heat(self, painter: QPainter, view: View, floor: Floor) -> None:
        layer, t = self.map, self.tokens
        if not layer.divided:
            drawing.paint_heat(painter, view, floor, layer.picture, t)
            if layer.line is not None:
                drawing.paint_contour(painter, view, layer.line, t)
            return
        line = self._split_x() or 0.0
        for picture, left, right in (
            (layer.other, 0.0, line), (layer.picture, line, float(self.width())),
        ):  # fmt: skip
            part = QRectF(left, 0, right - left, self.height())
            drawing.paint_heat(painter, view, floor, picture, t, within=part)

    def _write(
        self, painter: QPainter, view: View, area: QRectF, floor: Floor, draws: drawing.Draws
    ) -> None:
        """The points and then the words, that leave room for them."""
        draft, t, showing = self.draft, self.tokens, self.showing
        if draft is None:
            return
        base = self.font()
        taken = drawing.taken_by(view, floor, showing)
        dots: list[QRectF] = []
        words = drawing.floor_labels(
            view, floor, showing, base, measure=draft.plan.measure,
            values=None if self.editing or shows.ROOM_VALUES not in showing else self.map.values,
            chosen=draft.chosen if self.editing else (), draws=draws,
        )  # fmt: skip
        if self.editing:
            if not draws.names and (strong := self._strong(view)) is not None:
                words.append(strong)
        else:
            dots = self._paint_pins(painter, words)
            taken += self._paint_hints(painter, words)
            if (target := self.map.target) is not None:
                at = self.to_screen(target)
                taken.append(QRectF(at.x() - 18, at.y() - 18, 36, 36))
                line_ = (labels.Line(tr("Melhor lugar"), 12, 700),)
                places = [at + QPointF(0, 29), at - QPointF(0, 29)]
                words.append(labels.Label(labels.HINT, line_, places, key=Word("target", "")))
            if (line := self._split_x()) is not None:
                taken.append(QRectF(line - 4, 0, 8, self.height()))
        room = area.adjusted(2, 2, -2, -2)
        left_out = labels.arrange(words, base, scale=showing.size, room=room, taken=taken,
                                  soft=drawing.light_things(view, floor, showing),
                                  dots=dots)  # fmt: skip
        for each in words:
            strong_one = isinstance(each.key, Word) and each.must and each.kind == labels.MEASURE
            labels.paint(painter, each, base, scale=showing.size,
                         ink=t.info if strong_one else t.text, muted=t.text_muted,
                         behind=t.surface)  # fmt: skip
        self._words = words
        hidden = sum(left_out.values())
        if hidden != self.hidden_words and not draws.names:
            self.hidden_words = hidden
            QTimer.singleShot(0, self, lambda: self.left_out.emit(self.hidden_words))

    def _strong(self, view: View) -> labels.Label | None:
        """The length of what is chosen, always in sight."""
        draft = self.draft
        if draft is None or draft.length is None or self.preview is not None:
            return None
        side = draft.side
        if side is None:
            names = {w.id for w in draft.walls}
            sides = shapes.sides(self.floor, draft.plan.measure)
            size = edit.shown(draft.length)
            same = (s for s in sides if set(s.walls) == names and edit.shown(s.length) == size)
            side = next(same, None)
        if side is None:
            walls = draft.walls
            points = [p for w in walls for p in self.floor.ends(w)]
            a = min(points)
            b = max(points, key=lambda p: math.dist(a, p))
            way = shapes.direction(a, b)
            cut = (math.dist(a, b) - draft.length) / 2
            side = shapes.Side(
                tuple(w.id for w in walls), (a[0] + way[0] * cut, a[1] + way[1] * cut),
                (b[0] - way[0] * cut, b[1] - way[1] * cut),
            )  # fmt: skip
            return drawing.side_label(view, side, strong=True,
                                      gap=16 + walls[0].thick / 2 * view.scale)  # fmt: skip
        return drawing.side_label(view, side, strong=True, gap=15)

    def _paint_pins(self, painter: QPainter, words: list[labels.Label]) -> list[QRectF]:
        t, showing = self.tokens, self.showing
        if shows.SPOTS not in showing and not self.busy:
            return []
        sheet = QRectF(self.rect()).adjusted(-DOT, -DOT, DOT, DOT)
        pins = [(p, at) for p in self._pins() if p.exact
                if sheet.contains(at := self.to_screen(p.at))]  # fmt: skip
        full = shows.SPOT_VALUES in showing
        # A home measured hundreds of times is not to disappear below its points.
        size = (DOT if full else SMALL_DOT) if len(pins) <= CROWD else TINY_DOT
        ring, ink, plain = QPen(QColor(t.surface), 1.6), QColor(t.text), QColor(t.outline)
        taken = []
        for pin, at in pins:
            painter.setPen(ring)
            painter.setBrush(ink)
            painter.drawEllipse(at, size + 2, size + 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(pin.color or plain)
            painter.drawEllipse(at, size - 0.5, size - 0.5)
            edge = size + 3
            taken.append(QRectF(at.x() - edge, at.y() - edge, 2 * edge, 2 * edge))
            if full and pin.text:
                wide = labels.size_of((labels.Line(pin.text, 12, 700),), self.font(),
                                      showing.size)[0]  # fmt: skip
                far, off = wide / 2 + size + 9, size + 14
                around_it = ((0, off), (0, -off), (far, 0), (-far, 0))
                places = [at + QPointF(dx, dy) for dx, dy in around_it]
                words.append(labels.Label(labels.SPOT_VALUE, (labels.Line(pin.text, 12, 700),),
                                          places, key=Word("spot", pin.key)))  # fmt: skip
        return taken

    def _paint_hints(self, painter: QPainter, words: list[labels.Label]) -> list[QRectF]:
        """Where measuring once more would help, and the stops of the walk."""
        layer, t = self.map, self.tokens
        taken = []
        if layer.stops:
            for number, stop in enumerate(layer.stops):
                at = self.to_screen(stop)
                following = number == 0
                size = 14.0 if following else 10.0
                painter.setPen(QPen(QColor(t.surface), 2))
                painter.setBrush(QColor(t.accent) if following else QColor(t.text_muted))
                painter.drawEllipse(at, size, size)
                painter.setPen(QColor(t.accent_text if following else t.surface))
                painter.setFont(labels.font(self.font(), 13 if following else 11, 750))
                box = QRectF(at.x() - size, at.y() - size, 2 * size, 2 * size)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(layer.done + number + 1))
                taken.append(box.adjusted(-2, -2, 2, 2))
            return taken
        if shows.HINTS not in self.showing:
            return taken
        for index, hint in enumerate(layer.hints):
            at = self.to_screen(hint)
            dashed = QPen(QColor(t.text), 2)
            dashed.setDashPattern([2.6, 1.8])
            painter.setPen(dashed)
            soft = QColor(t.surface)
            soft.setAlphaF(0.75)
            painter.setBrush(soft)
            painter.drawEllipse(at, 11, 11)
            painter.setPen(QPen(QColor(t.text), 2))
            painter.drawLine(at - QPointF(4.5, 0), at + QPointF(4.5, 0))
            painter.drawLine(at - QPointF(0, 4.5), at + QPointF(0, 4.5))
            taken.append(QRectF(at.x() - 13, at.y() - 13, 26, 26))
            if index == 0:
                line = (labels.Line(tr("Meça aqui"), 12, 700),)
                far = labels.size_of(line, self.font(), self.showing.size)[0] / 2 + 20
                places = [at + QPointF(0, 23), at - QPointF(0, 23), at - QPointF(far, 0),
                          at + QPointF(far, 0)]  # fmt: skip
                face = shapes.face_at(self.floor, to_mm(hint))
                words.append(labels.Label(
                    labels.HINT, line, places,
                    inside=None if face is None else partial(drawing.holds, face, self.view),
                ))  # fmt: skip
        return taken

    # --- before and after -----------------------------------------------------------------------

    def _map_box(self) -> QRectF:
        left, top, right, bottom = self.box()
        return QRectF(self.view.to_screen((left, top)), self.view.to_screen((right, bottom)))

    def _split_x(self) -> float | None:
        if self.editing or not self.map.divided:
            return None
        box = self._map_box()
        return box.left() + box.width() * self.map.split

    def _paint_split(self, painter: QPainter) -> None:
        line = self._split_x()
        if line is None:
            return
        t, box = self.tokens, self._map_box()
        top, bottom = max(6.0, box.top() - 26), min(self.height() - 6.0, box.bottom() + 14)
        for color, width in ((t.surface, 5.0), (t.text, 2.0)):
            painter.setPen(QPen(QColor(color), width))
            painter.drawLine(QPointF(line, top), QPointF(line, bottom))
        middle = QPointF(line, (top + bottom) / 2)
        painter.setPen(QPen(QColor(t.surface), 2))
        painter.setBrush(QColor(t.accent))
        painter.drawEllipse(middle, 15, 15)
        picture = icons.pixmap("chevrons-left-right", t.accent_text, 18)
        painter.drawPixmap(round(middle.x() - 9), round(middle.y() - 9), 18, 18, picture)
        base = self.font()
        for text, side in zip(self.map.sides, (-1, 1), strict=True):
            tag = labels.Label(0, (labels.Line(text, 12, 700),), [])
            wide = labels.size_of(tag.lines, base, 1.0)[0]
            tag.at = QPointF(line + side * (wide / 2 + 12), top + 9)
            labels.paint(painter, tag, base, scale=1.0, ink=t.text, muted=t.text_muted,
                         behind=t.surface)  # fmt: skip

    def paint_here(self, painter: QPainter, at: QPointF) -> None:
        """A pin with its point on the place; while measuring, waves come out of it. Before that,
        how far it is from the walls: with a tape, the place is found again."""
        t = self.tokens
        if not self.busy and self.live and self.here is not None:
            self._paint_tape(painter, at, to_mm(self.here))
        if self.busy:
            for shift in (0.0, 0.5):
                beat = (self._beat + shift) % 1.0
                wave = QColor(t.text)
                wave.setAlphaF(0.45 * (1 - beat))
                painter.setPen(QPen(wave, 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(at, 6 + 34 * beat, 6 + 34 * beat)
        pin = QPainterPath(at)
        head = QPointF(at.x(), at.y() - 24)
        pin.cubicTo(at + QPointF(-3, -9), at + QPointF(-12, -14), at + QPointF(-12, -24))
        pin.arcTo(QRectF(head.x() - 12, head.y() - 12, 24, 24), 180, -180)
        pin.cubicTo(at + QPointF(12, -14), at + QPointF(3, -9), at)
        painter.setPen(QPen(QColor(t.surface), 2.2))
        painter.setBrush(QColor(t.text))
        painter.drawPath(pin)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent))
        painter.drawEllipse(head, 5, 5)

    def _paint_tape(self, painter: QPainter, at: QPointF, here: Mm) -> None:
        t = self.tokens
        for wall in shapes.to_walls(self.floor, here):
            end = self.to_screen((wall[0] / 1000, wall[1] / 1000))
            if (end - at).manhattanLength() < 34:
                continue  # on the wall, there is no room to say it
            painter.setPen(QPen(QColor(t.surface), 3.4))
            painter.drawLine(at, end)
            dashed = QPen(QColor(t.text), 1.4)
            dashed.setDashPattern([4, 3])
            painter.setPen(dashed)
            painter.drawLine(at, end)
            text = drawing.length_text(round(math.dist(here, wall) / 10) * 10)
            label = labels.Label(labels.MEASURE, (labels.Line(text, 12, 700),), [],
                                 at=(at + end) / 2)  # fmt: skip
            labels.paint(painter, label, self.font(), scale=self.showing.size, ink=t.text,
                         muted=t.text_muted, behind=t.surface, quick=True)  # fmt: skip


class Tool:
    """What the pointer does. Each one has the same moments: press, move, release, a key; and says
    what can be typed now."""

    letter = ""
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, canvas: PlanCanvas) -> None:
        self.canvas = canvas

    @property
    def draft(self) -> Draft:
        assert self.canvas.draft is not None  # noqa: S101 - there are tools only with a plan
        return self.canvas.draft

    def start(self) -> None:
        """It was picked."""

    def stop(self) -> None:
        self.escape()

    def press(self, at: tuple[float, float], event: QMouseEvent) -> None: ...

    def move(self, at: tuple[float, float], event: QMouseEvent) -> None: ...

    def release(self, at: tuple[float, float], event: QMouseEvent) -> None: ...

    def double(self, at: tuple[float, float], event: QMouseEvent) -> None:
        self.press(at, event)

    def key(self, event: QKeyEvent) -> bool:
        del event
        return False

    def escape(self) -> bool:
        """Leave what is half done. ``False``: there was nothing."""
        return False

    def asks(self) -> list[Ask]:
        return []

    def ask_place(self) -> QPointF | None:
        return None

    def typed(self, values: tuple[float | None, ...]) -> None: ...

    def paint(self, painter: QPainter) -> None: ...


def _redo_or_undo(draft: Draft, _: Mm | None, shift: bool) -> None:
    (draft.redo if shift else draft.undo)()


_ARROWS: dict[int, tuple[int, int]] = {
    Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1),
    Qt.Key.Key_Down: (0, 1),
}  # fmt: skip
_WITH_CTRL: dict[int, Callable[[Draft, Mm | None, bool], object]] = {
    Qt.Key.Key_Z: _redo_or_undo,
    Qt.Key.Key_Y: lambda d, _, __: d.redo(),
    Qt.Key.Key_C: lambda d, _, __: d.copy(),
    Qt.Key.Key_X: lambda d, _, __: d.cut(),
    Qt.Key.Key_V: lambda d, at, _: d.paste(at),
    Qt.Key.Key_D: lambda d, _, __: d.duplicate(),
    Qt.Key.Key_A: lambda d, _, __: d.everything(),
}


__all__ = ["DRAG_PX", "MapLayer", "Pin", "PlanCanvas", "Tool"]
