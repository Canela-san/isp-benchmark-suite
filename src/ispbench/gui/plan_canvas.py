"""The floor plan on the screen: where it is drawn by hand, and where the map of the home is
colored on it (docs/plano/06-aplicativo.md, "Mapa").

Two uses, one drawing. While editing, the pointer draws: a stroke becomes straight walls. On the
map, the pointer says where the computer is. It never scrolls nor zooms: the home always fits.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import cache

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ispbench import textfmt
from ispbench.analysis.heatmap import Heat
from ispbench.domain import FloorPlan
from ispbench.domain.floorplan import (
    GRID_M,
    Part,
    Point,
    RoomLabel,
    Segment,
    bounds,
    door_at,
    part_at,
    rectangle,
    settle,
    snap,
    standing,
    straighten,
    with_walls,
    without,
)
from ispbench.gui import icons
from ispbench.gui.theme import Tokens
from ispbench.i18n import tr

PAPER = (14.0, 9.0)
"""The least there is to draw on, in meters: a small home with room around it."""
DOT = 7.0
NEAR_PX = 16.0
"""A click this close to a dot is on it."""
UNDO_STEPS = 100


class Tool(StrEnum):
    WALL = "wall"
    ROOM = "room"
    DOOR = "door"
    ROUTER = "router"
    NAME = "name"
    ERASE = "erase"


@dataclass(frozen=True, slots=True)
class Spot:
    """A place where something was measured."""

    at: Point
    value: float | None
    text: str
    """The value as it is read: ``210 Mbps``."""
    tip: str
    exact: bool = True
    """False: only the room is known, and the value goes under its name."""


# --- colors ---------------------------------------------------------------------------------------


def _to_oklab(color: QColor) -> tuple[float, float, float]:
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


RAMP_STEPS = 64
HEAT = {
    False: ("#2B2F6B", "#7A3E8E", "#CB4F72", "#F4893D", "#FFC933"),
    True: ("#444A96", "#8A4A9E", "#D25A7B", "#F6914A", "#FFD04A"),
}
"""From where the internet barely arrives to where it is at its best, in the light and in the dark
theme. Each step is as much lighter than the one before it: the map reads the same for who does not
tell the colors apart, and in a black and white print."""


@cache
def _ramp(dark: bool) -> tuple[QColor, ...]:
    stops = [_to_oklab(QColor(c)) for c in HEAT[dark]]
    steps = []
    for index in range(RAMP_STEPS):
        place = index / (RAMP_STEPS - 1) * (len(stops) - 1)
        low = min(int(place), len(stops) - 2)
        a, b, c = (
            x + (y - x) * (place - low) for x, y in zip(stops[low], stops[low + 1], strict=True)
        )
        steps.append(_from_oklab((a, b, c)))
    return tuple(steps)


def heat_color(share: float, *, dark: bool) -> QColor:
    """``share``: 0 is the worst of the scale, 1 the best."""
    return _ramp(dark)[round(max(0.0, min(1.0, share)) * (RAMP_STEPS - 1))]


class HeatLegend(QWidget):
    """The scale of the map: what the two ends of the color are worth."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.low = self.high = ""
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_ends(self, low: str, high: str) -> None:
        self.low, self.high = low, high
        self.setAccessibleName(tr("Escala: de {low} a {high}").format(low=low, high=high))
        self.updateGeometry()
        self.update()

    def _font(self) -> QFont:
        return _font(self, 12)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        metrics = QFontMetricsF(self._font())
        words = metrics.horizontalAdvance(self.low) + metrics.horizontalAdvance(self.high)
        return QSize(round(words) + 150, 22)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return self.sizeHint() - QSize(60, 0)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self._font())
        metrics = QFontMetricsF(self._font())
        left = metrics.horizontalAdvance(self.low) + 10
        right = self.width() - metrics.horizontalAdvance(self.high) - 10
        center = Qt.AlignmentFlag.AlignVCenter
        painter.setPen(QColor(t.text_muted))
        painter.drawText(QRectF(0, 0, left, self.height()), center, self.low)
        painter.drawText(QRectF(right + 10, 0, left + 200, self.height()), center, self.high)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(left, self.height() / 2 - 5, right - left, 10), 5, 5)
        painter.setClipPath(clip)
        width = (right - left) / RAMP_STEPS
        for index, color in enumerate(_ramp(t.dark)):
            painter.fillRect(QRectF(left + index * width, 0, width + 1, self.height()), color)


def _font(widget: QWidget, size: int, weight: int = 600) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    return font


# --- the canvas -----------------------------------------------------------------------------------


class PlanCanvas(QWidget):
    edited = Signal(object)
    """The plan after something was drawn, erased or undone."""
    placed = Signal(object)
    """The place in the home where the person says the computer is."""
    confirmed = Signal()
    """Enter: measure here."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.plan: FloorPlan | None = None
        self.editing = False
        self.tool = Tool.WALL
        self.ask_name: Callable[[str | None], str | None] = lambda _: None
        """Asks the person for the name of a room; ``None`` when they gave up."""
        self.spots: list[Spot] = []
        self.here: Point | None = None
        self.busy = False
        self.share: Callable[[float], float] = lambda _: 0.0
        """Where in the scale of colors a value is, from 0 (worst) to 1."""
        self._heat: QImage | None = None
        self._heat_place = QRectF()
        self._heat_inside = QPainterPath()
        """The cells of the home, in cells: the color stops at the walls."""
        self._undo: list[FloorPlan] = []
        self._redo: list[FloorPlan] = []
        self._frame = QRectF(0, 0, *PAPER)
        self._stroke: list[Point] = []
        self._hover: Point | None = None
        self._beat = 0.0
        self._pulse = QTimer(self)
        self._pulse.setInterval(40)
        self._pulse.timeout.connect(self._tick)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(360)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("Planta da casa"))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(760, 480)

    # --- what it shows --------------------------------------------------------------------------

    def show_plan(self, plan: FloorPlan, *, editing: bool) -> None:
        """Another plan, or the other use of the same one."""
        other = self.plan is None or self.plan.id != plan.id or editing != self.editing
        self.plan = plan
        self.editing = editing
        if other:
            self._undo, self._redo = [], []
            self._stroke = []
        self._fit(again=other)
        self._point()
        self.update()

    def show_map(
        self, spots: Sequence[Spot], heat: Heat | None, share: Callable[[float], float]
    ) -> None:
        self.spots = list(spots)
        self.share = share
        self._heat = None
        if heat is not None:
            self._heat = self._paint_heat(heat)
            self._heat_place = QRectF(
                heat.left, heat.top, heat.columns * heat.step, heat.rows * heat.step
            )
        self._fit(again=True)
        self.update()

    def set_here(self, point: Point | None) -> None:
        self.here = point
        self.update()

    def set_busy(self, busy: bool) -> None:
        """Measuring: the mark of where the computer is beats, and does not move."""
        self.busy = busy
        self._beat = 0.0
        if busy:
            self._pulse.start()
        else:
            self._pulse.stop()
        self._point()
        self.update()

    def set_tool(self, tool: Tool) -> None:
        self.tool = tool
        self._stroke = []
        self._point()
        self.update()

    def _tick(self) -> None:
        self._beat = (self._beat + 0.025) % 1.0
        self.update()

    def _point(self) -> None:
        shape = Qt.CursorShape.CrossCursor
        if self.busy:
            shape = Qt.CursorShape.ArrowCursor
        elif not self.editing or self.tool in (Tool.ERASE, Tool.NAME):
            shape = Qt.CursorShape.PointingHandCursor
        self.setCursor(shape)

    def _paint_heat(self, heat: Heat) -> QImage:
        """One pixel for each cell. The cells just outside take the color of the ones beside them:
        the picture is smoothed when it grows, and without them it would pale along the walls."""
        columns, rows = heat.columns, heat.rows
        image = QImage(columns, rows, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        self._heat_inside = QPainterPath()
        for row in range(rows):
            start = None
            for column in range(columns + 1):
                index = row * columns + column
                known = column < columns and heat.values[index] is not None
                if known and start is None:
                    start = column
                elif not known and start is not None:
                    self._heat_inside.addRect(QRectF(start, row, column - start, 1))
                    start = None
                if column == columns:
                    continue
                source = index if known else self._beside(heat, row, column)
                value = heat.values[source] if source is not None else None
                if source is None or value is None or heat.certainty[source] <= 0:
                    continue
                color = QColor(heat_color(self.share(value), dark=self.tokens.dark))
                color.setAlphaF(0.94 * heat.certainty[source])
                image.setPixelColor(column, row, color)
        return image

    @staticmethod
    def _beside(heat: Heat, row: int, column: int) -> int | None:
        for down, right in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            r, c = row + down, column + right
            if 0 <= r < heat.rows and 0 <= c < heat.columns:
                index = r * heat.columns + c
                if heat.values[index] is not None:
                    return index
        return None

    # --- meters and pixels ----------------------------------------------------------------------

    def _fit(self, *, again: bool) -> None:
        """The part of the world on the screen. While drawing it only grows: what is under the
        hand must not move."""
        if self.plan is None:
            return
        found = bounds(self.plan, [s.at for s in self.spots])
        margin = 1.5 if self.editing else 0.7
        frame = QRectF()
        if found is not None:
            frame = QRectF(found[0], found[1], found[2] - found[0], found[3] - found[1])
            frame.adjust(-margin, -margin, margin, margin)
        if self.editing or found is None:
            center = frame.center() if found is not None else QPointF(PAPER[0] / 2, PAPER[1] / 2)
            wide, high = max(PAPER[0], frame.width()), max(PAPER[1], frame.height())
            frame = QRectF(center.x() - wide / 2, center.y() - high / 2, wide, high)
            if not again and self._frame.contains(frame.adjusted(margin, margin, -margin, -margin)):
                return
            if not again:
                frame = frame.united(self._frame)
        self._frame = frame

    def _view(self) -> tuple[float, float, float]:
        """Pixels in a meter, and where the corner of the frame is."""
        area = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        scale = min(area.width() / self._frame.width(), area.height() / self._frame.height())
        left = area.center().x() - self._frame.width() * scale / 2
        top = area.center().y() - self._frame.height() * scale / 2
        return scale, left - self._frame.left() * scale, top - self._frame.top() * scale

    def to_screen(self, point: Point) -> QPointF:
        scale, dx, dy = self._view()
        return QPointF(point[0] * scale + dx, point[1] * scale + dy)

    def to_plan(self, position: QPointF) -> Point:
        scale, dx, dy = self._view()
        return (position.x() - dx) / scale, (position.y() - dy) / scale

    # --- drawing with the pointer ---------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        self._go_back(self._undo, self._redo)

    def redo(self) -> None:
        self._go_back(self._redo, self._undo)

    def _go_back(self, steps: list[FloorPlan], other: list[FloorPlan]) -> None:
        if self.plan is None or not steps:
            return
        other.append(self.plan)
        self.plan = steps.pop()
        self._fit(again=False)
        self.update()
        self.edited.emit(self.plan)

    def _change(self, plan: FloorPlan) -> None:
        if self.plan is None or plan == self.plan:
            return
        self._undo = [*self._undo[-UNDO_STEPS:], self.plan]
        self._redo = []
        self.plan = plan
        self._fit(again=False)
        self.update()
        self.edited.emit(plan)

    def _draw_walls(self, corners: Sequence[Point]) -> None:
        plan = self.plan
        if plan is None or len(corners) < 2:
            return
        self._change(with_walls(plan, settle(plan, corners)))

    def _draw_room(self, a: Point, b: Point) -> None:
        plan = self.plan
        corners = rectangle(a, b)
        if plan is None or not corners:
            return
        corners = settle(plan, corners)
        drawn = with_walls(plan, corners)
        self._change(drawn)
        name = self.ask_name(None)
        if name is not None and self.plan == drawn:
            xs, ys = [p[0] for p in corners], [p[1] for p in corners]
            center = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            self.plan = replace(drawn, rooms=(*drawn.rooms, RoomLabel(name, center)))
            self.update()  # one step to undo, not two: the room with its name
            self.edited.emit(self.plan)

    def _click(self, point: Point) -> None:
        plan = self.plan
        if plan is None:
            return
        if self.tool is Tool.DOOR:
            door = door_at(plan, point)
            if door is not None:
                self._change(replace(plan, doors=(*plan.doors, door)))
        elif self.tool is Tool.ROUTER:
            self._change(replace(plan, router=point))
        elif self.tool is Tool.ERASE:
            part = self._part(point)
            if part is not None:
                self._change(without(plan, part))
        elif self.tool is Tool.NAME:
            part = self._part(point)
            index = part.index if part is not None and part.kind == "room" else None
            name = self.ask_name(None if index is None else plan.rooms[index].name)
            if name is None:
                return
            rooms = list(plan.rooms)
            if index is None:
                rooms.append(RoomLabel(name, point))
            else:
                rooms[index] = replace(rooms[index], name=name)
            self._change(replace(plan, rooms=tuple(rooms)))

    def _part(self, point: Point) -> Part | None:
        reach = max(0.15, 12 / self._view()[0])
        return part_at(self.plan, point, reach) if self.plan is not None else None

    def _spot_at(self, position: QPointF) -> Spot | None:
        def far(spot: Spot) -> float:
            at = self.to_screen(spot.at)
            return math.hypot(at.x() - position.x(), at.y() - position.y())

        near = min((s for s in self.spots if s.exact), key=far, default=None)
        return near if near is not None and far(near) <= NEAR_PX else None

    def _inside(self, point: Point) -> Point:
        frame = self._frame
        return (
            max(frame.left(), min(frame.right(), point[0])),
            max(frame.top(), min(frame.bottom(), point[1])),
        )

    # --- events ---------------------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if event.button() != Qt.MouseButton.LeftButton or self.plan is None or self.busy:
            return
        point = self._inside(self.to_plan(event.position()))
        if not self.editing:
            spot = self._spot_at(event.position())
            self.set_here(spot.at if spot is not None else point)
            self.placed.emit(self.here)
        elif self.tool in (Tool.WALL, Tool.ROOM):
            self._stroke = [point]
        else:
            self._click(point)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        point = self._inside(self.to_plan(event.position()))
        self._hover = point
        if self._stroke:
            self._stroke.append(point)
        elif not self.editing:
            spot = self._spot_at(event.position())
            if spot is not None:
                QToolTip.showText(event.globalPosition().toPoint(), spot.tip, self)
            else:
                QToolTip.hideText()
            return
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        stroke, self._stroke = self._stroke, []
        if event.button() != Qt.MouseButton.LeftButton or not stroke:
            return
        if self.tool is Tool.ROOM:
            self._draw_room(stroke[0], stroke[-1])
        else:
            self._draw_walls(straighten(stroke))
        self.update()

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        step = {
            Qt.Key.Key_Left: (-GRID_M, 0.0),
            Qt.Key.Key_Right: (GRID_M, 0.0),
            Qt.Key.Key_Up: (0.0, -GRID_M),
            Qt.Key.Key_Down: (0.0, GRID_M),
        }.get(Qt.Key(event.key()))
        if self.editing and event.key() == Qt.Key.Key_Escape and self._stroke:
            self._stroke = []
            self.update()
        elif not self.editing and not self.busy and step is not None:
            x, y = self.here or (self._frame.center().x(), self._frame.center().y())
            self.set_here(self._inside((x + step[0], y + step[1])))
            self.placed.emit(self.here)
        elif not self.editing and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.confirmed.emit()
        else:
            super().keyPressEvent(event)

    # --- painting -------------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.plan is None:
            return
        if self.editing:
            self._paint_paper(painter)
        elif self._heat is not None:
            corner = self.to_screen((self._heat_place.left(), self._heat_place.top()))
            step = self._view()[0] * self._heat_place.width() / self._heat.width()
            painter.save()
            painter.translate(corner)
            painter.scale(step, step)
            painter.setClipPath(self._heat_inside)
            painter.drawImage(QRectF(0, 0, self._heat.width(), self._heat.height()), self._heat)
            painter.restore()
        self._paint_plan(painter, self.plan)
        if self.editing:
            self._paint_hand(painter, self.plan)
            return
        taken = self._paint_rooms(painter, self.plan)
        self._paint_spots(painter, taken)
        if self.here is not None:
            self._paint_here(painter, self.to_screen(self.here))

    def _paint_paper(self, painter: QPainter) -> None:
        """A dot in each meter, to draw by."""
        t = self.tokens
        scale, _, _ = self._view()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.outline))
        left, top = self.to_plan(QPointF(0, 0))
        right, bottom = self.to_plan(QPointF(self.width(), self.height()))
        for x in range(math.floor(left), math.ceil(right) + 1):
            for y in range(math.floor(top), math.ceil(bottom) + 1):
                painter.drawEllipse(self.to_screen((x, y)), 1.1, 1.1)
        # How long a meter is, in the corner.
        base = QPointF(16, self.height() - 16)
        painter.setPen(QPen(QColor(t.text_muted), 1.6))
        end = base + QPointF(scale, 0)
        painter.drawLine(base, end)
        for tick in (base, end):
            painter.drawLine(tick - QPointF(0, 4), tick + QPointF(0, 4))
        painter.setFont(_font(self, 12))
        painter.drawText(end + QPointF(8, 4), tr("1 metro"))

    def _wall_px(self) -> float:
        return max(3.0, min(7.0, 0.12 * self._view()[0]))

    def _paint_plan(self, painter: QPainter, plan: FloorPlan) -> None:
        t = self.tokens
        thick = self._wall_px()
        flat, round_ = Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin
        walls = [(self.to_screen(s.a), self.to_screen(s.b)) for s in standing(plan)]
        # A line of the background around them: on the map they stand out from any color.
        for color, extra in ((t.surface, 3.0), (t.text, 0.0)):
            pen = QPen(QColor(color), thick + extra, Qt.PenStyle.SolidLine, flat, round_)
            painter.setPen(pen)
            for a, b in walls:
                painter.drawLine(a, b)
        for door in plan.doors:
            self._paint_door(painter, door, t.text)
        if plan.router is not None:
            self._paint_router(painter, self.to_screen(plan.router))
        if self.editing:
            self._paint_rooms(painter, plan)

    def _paint_door(self, painter: QPainter, door: Segment, color: str) -> None:
        """As architects draw it: the leaf, open, and the arc it sweeps."""
        a, b = self.to_screen(door.a), self.to_screen(door.b)
        size = math.hypot(b.x() - a.x(), b.y() - a.y())
        angle = -math.degrees(math.atan2(b.y() - a.y(), b.x() - a.x()))
        turn = math.radians(-(angle + 90))
        leaf = a + QPointF(math.cos(turn) * size, math.sin(turn) * size)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(color), 1.8))
        painter.drawLine(a, leaf)
        thin = QColor(color)
        thin.setAlphaF(0.55)
        painter.setPen(QPen(thin, 1.2))
        around = QRectF(a.x() - size, a.y() - size, 2 * size, 2 * size)
        painter.drawArc(around, round(angle * 16), 90 * 16)

    def _paint_router(self, painter: QPainter, at: QPointF) -> None:
        t = self.tokens
        box = QRectF(at.x() - 13, at.y() - 13, 26, 26)
        mark = t.accent_text if t.dark else t.accent  # on a light box, the ink
        painter.setPen(QPen(QColor(t.surface), 2))
        painter.setBrush(QColor(t.text))
        painter.drawRoundedRect(box, 8, 8)
        painter.drawPixmap(box.adjusted(5, 5, -5, -5).toRect(), icons.pixmap("wifi", mark, 16))

    def _halo(self, painter: QPainter, at: QPointF, text: str, font: QFont) -> QRectF:
        """Words centered on a point, with an outline of the background, over any color."""
        t = self.tokens
        metrics = QFontMetricsF(font)
        width = metrics.horizontalAdvance(text)
        base = QPointF(at.x() - width / 2, at.y() + metrics.capHeight() / 2)
        path = QPainterPath()
        # The strokes of a letter of this font overlap: painted the usual way, they cut holes.
        path.setFillRule(Qt.FillRule.WindingFill)
        path.addText(base, font, text)
        halo = QColor(t.surface)
        halo.setAlphaF(0.92)
        painter.setPen(QPen(halo, 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))  # fmt: skip
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.text))
        painter.drawPath(path)
        return QRectF(at.x() - width / 2 - 3, at.y() - 9, width + 6, 18)

    def _paint_rooms(self, painter: QPainter, plan: FloorPlan) -> list[QRectF]:
        """The names, each with its number when only the room of the measurement is known."""
        taken = []
        known = {s.at: s for s in self.spots if not s.exact} if not self.editing else {}
        for room in plan.rooms:
            at = self.to_screen(room.at)
            spot = known.get(room.at)
            if spot is not None:
                taken.append(
                    self._halo(painter, at + QPointF(0, 9), spot.text, _font(self, 14, 700))
                )
                at -= QPointF(0, 8)
            taken.append(self._halo(painter, at, room.name, _font(self, 13)))
        return taken

    def _paint_spots(self, painter: QPainter, taken: list[QRectF]) -> None:
        """The dots, then their numbers where there is room for them: the tip has them all."""
        t = self.tokens
        dots = [(s, self.to_screen(s.at)) for s in self.spots if s.exact]
        for spot, at in dots:
            painter.setPen(QPen(QColor(t.surface), 2))
            painter.setBrush(QColor(t.text))
            painter.drawEllipse(at, DOT + 2.5, DOT + 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                QColor(t.outline)
                if spot.value is None
                else heat_color(self.share(spot.value), dark=t.dark)
            )
            painter.drawEllipse(at, DOT - 0.5, DOT - 0.5)
            taken.append(QRectF(at.x() - DOT, at.y() - DOT, 2 * DOT, 2 * DOT))
        font = _font(self, 12, 700)
        metrics = QFontMetricsF(font)
        for spot, at in dots:
            width = metrics.horizontalAdvance(spot.text)
            for dx, dy in ((0, 21), (0, -21), (width / 2 + 15, 0), (-width / 2 - 15, 0)):
                center = at + QPointF(dx, dy)
                box = QRectF(center.x() - width / 2 - 2, center.y() - 8, width + 4, 16)
                if QRectF(self.rect()).contains(box) and not any(box.intersects(x) for x in taken):
                    taken.append(self._halo(painter, center, spot.text, font))
                    break

    def _paint_here(self, painter: QPainter, at: QPointF) -> None:
        """A pin with its point on the place; while measuring, waves come out of it."""
        t = self.tokens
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

    def _paint_hand(self, painter: QPainter, plan: FloorPlan) -> None:
        """What the pointer is drawing, or would do with a click."""
        t = self.tokens
        ghost = QColor(t.info)
        round_ = Qt.PenCapStyle.RoundCap
        thick = self._wall_px()
        if self._stroke:
            if self.tool is Tool.ROOM:
                corners = rectangle(self._stroke[0], self._stroke[-1])
            else:
                corners = straighten(self._stroke)
                raw = QPainterPath(self.to_screen(self._stroke[0]))
                for point in self._stroke[1:]:
                    raw.lineTo(self.to_screen(point))
                faint = QColor(t.text_muted)
                faint.setAlphaF(0.45)
                painter.setPen(QPen(faint, 2, Qt.PenStyle.SolidLine, round_))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(raw)
            painter.setPen(QPen(ghost, thick, Qt.PenStyle.SolidLine, round_))
            sides = list(itertools.pairwise(corners))
            for a, b in sides:
                painter.drawLine(self.to_screen(a), self.to_screen(b))
            for a, b in sides[:2] if self.tool is Tool.ROOM else sides:
                self._paint_length(painter, Segment(a, b))
            return
        over = self._hover
        if over is None:
            return
        if self.tool in (Tool.WALL, Tool.ROOM):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ghost)
            painter.drawEllipse(self.to_screen(snap(over)), 3.5, 3.5)
        elif self.tool is Tool.DOOR:
            door = door_at(plan, over)
            if door is not None:
                painter.setPen(QPen(ghost, thick, Qt.PenStyle.SolidLine, round_))
                painter.drawLine(self.to_screen(door.a), self.to_screen(door.b))
                self._paint_door(painter, door, t.info)
        elif self.tool is Tool.ERASE:
            self._paint_doomed(painter, plan, self._part(over))

    def _paint_doomed(self, painter: QPainter, plan: FloorPlan, part: Part | None) -> None:
        if part is None:
            return
        red = QColor(self.tokens.error)
        painter.setPen(
            QPen(red, self._wall_px() + 1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if part.kind in ("wall", "door"):
            segment = (plan.walls if part.kind == "wall" else plan.doors)[part.index]
            painter.drawLine(self.to_screen(segment.a), self.to_screen(segment.b))
            return
        painter.setPen(QPen(red, 2.5))
        place = plan.router if part.kind == "router" else plan.rooms[part.index].at
        if place is not None:
            painter.drawEllipse(self.to_screen(place), 22, 22)

    def _paint_length(self, painter: QPainter, side: Segment) -> None:
        if side.length < 0.5:
            return
        text = tr("{n} m").format(n=textfmt.number(side.length, 1))
        across = abs(side.a[0] - side.b[0]) >= abs(side.a[1] - side.b[1])
        off = QPointF(0, -15) if across else QPointF(-26, 0)
        self._halo(painter, self.to_screen(side.middle) + off, text, _font(self, 12, 700))


__all__ = ["HeatLegend", "PlanCanvas", "Spot", "Tool", "heat_color"]
