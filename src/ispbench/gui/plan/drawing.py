"""How each thing of a plan is drawn. The same for the screen, for a picture and for a sheet of
paper: everything takes a painter and a view, and nothing here knows about the pointer."""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache, partial

from PySide6.QtCore import QLineF, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QPaintEngine,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTransform,
)

from ispbench import textfmt
from ispbench.analysis.heatmap import Ground, Heat
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Device, Dimension, Floor, Opening, Room, Thing, Wall
from ispbench.domain.furniture import kind_of
from ispbench.domain.plan_measures import digits
from ispbench.gui import icons
from ispbench.gui.plan import finishes, furniture
from ispbench.gui.plan import labels as words
from ispbench.gui.plan.labels import Label, Line
from ispbench.gui.plan.showing import (
    AREAS,
    DEVICES,
    MEASURES,
    NAMES,
    NOTES,
    OPENINGS,
    PLAIN,
    THINGS,
    Showing,
)
from ispbench.gui.plan.view import View, grid_steps, ruler_step, ticks
from ispbench.gui.theme import Tokens

RULER = 24
FLAT_MM = 20
"""What is no taller than this lies on the floor: a rug, the water of a pool."""
LIGHT_WALLS = frozenset({"drywall", "wood", "glass"})
"""Drawn lighter: the signal goes through them well."""
_FLAT, _ROUND = Qt.PenCapStyle.FlatCap, Qt.PenCapStyle.RoundCap
_BEVEL = Qt.PenJoinStyle.BevelJoin
_NO_PEN, _NO_BRUSH = Qt.PenStyle.NoPen, Qt.BrushStyle.NoBrush


def length_text(size: float, *, unit: bool = True) -> str:
    """In meters, with a millimeter only when there is one: ``3,50 m``, ``3,543 m``."""
    value, places = digits(size)
    return textfmt.number(value, places) + (" m" if unit else "")


def area_text(square_mm: float) -> str:
    return textfmt.number(square_mm / 1e6, 1) + " m²"


def mixed(one: str, other: str, share: float) -> QColor:
    a, b = QColor(one), QColor(other)
    return QColor.fromRgbF(
        a.redF() + (b.redF() - a.redF()) * share, a.greenF() + (b.greenF() - a.greenF()) * share,
        a.blueF() + (b.blueF() - a.blueF()) * share,
    )  # fmt: skip


def pen(color: QColor | str, width: float, *, flat: bool = False) -> QPen:
    """As thick on the screen as it says, however close one is."""
    made = QPen(QColor(color), width, Qt.PenStyle.SolidLine, _FLAT if flat else _ROUND,
                Qt.PenJoinStyle.RoundJoin)  # fmt: skip
    made.setCosmetic(True)
    return made


@dataclass(frozen=True, slots=True)
class Draws:
    """Which parts to draw, by name. While something moves, the others stay in a picture."""

    names: frozenset[str] = frozenset()
    moving: bool = False
    """Only these; otherwise, all but these."""

    def __call__(self, name: str) -> bool:
        return (name in self.names) is self.moving

    def word(self, about: Iterable[str]) -> bool:
        """With any part of what it is about moving, a word moves too."""
        return any(name in self.names for name in about) is self.moving


ALL = Draws()


# --- walls ----------------------------------------------------------------------------------------


def _polygon(points: Iterable[Sequence[float]], *, forward: bool = True) -> QPolygonF:
    ring = [QPointF(p[0], p[1]) for p in points]
    if ring and (shapes.area_of([(p.x(), p.y()) for p in ring]) < 0) is forward:
        ring.reverse()  # all turning to the same side: painted together they make one shape
    ring.append(ring[0])
    return QPolygonF(ring)


class _Walls:
    """The outlines in millimeters, kept while the walls are the same."""

    __slots__ = ("floor", "key", "usual")

    def __init__(self, floor: Floor, usual: str) -> None:
        self.floor, self.usual = floor, usual
        self.key = (floor.walls, floor.openings, tuple(floor.corners.items()), usual)

    def __hash__(self) -> int:
        return hash(self.key)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Walls) and self.key == other.key


type _Pieces = list[tuple[str, QPolygonF]]


@lru_cache(maxsize=24)
def _wall_pieces(walls: _Walls) -> tuple[_Pieces, _Pieces]:
    """Each with the name of its wall, or of its corner."""
    solid: _Pieces = []
    light: _Pieces = []
    floor, made = walls.floor, shapes.shape(walls.floor)
    arms: dict[str, list[bool]] = {}
    for wall in floor.walls:
        if wall.over:
            continue
        thin = (wall.material or walls.usual) in LIGHT_WALLS
        (light if thin else solid).extend((wall.id, _polygon(p)) for p in made.pieces[wall.id])
        for corner in (wall.a, wall.b):
            arms.setdefault(corner, []).append(thin)
    for corner, joint in made.joints.items():
        here = arms.get(corner)
        if here is None:
            continue
        (light if 2 * sum(here) > len(here) else solid).append((corner, _polygon(joint)))
    return solid, light


def _one_path(pieces: Iterable[QPolygonF]) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    for piece in pieces:
        path.addPolygon(piece)
        path.closeSubpath()
    return path


@lru_cache(maxsize=24)
def _wall_paths(walls: _Walls) -> tuple[QPainterPath, QPainterPath]:
    solid, light = _wall_pieces(walls)
    return _one_path(p for _, p in solid), _one_path(p for _, p in light)


def wall_paths(floor: Floor, usual: str, draws: Draws) -> tuple[QPainterPath, QPainterPath]:
    """The heavy ones and the light ones, each in one stroke: hundreds of small ones take longer,
    and much longer while a calculation runs in another thread (docs/adr/0022)."""
    walls = _Walls(floor, usual)
    if draws == ALL:
        return _wall_paths(walls)
    solid, light = _wall_pieces(walls)
    return (_one_path(p for name, p in solid if draws(name)),
            _one_path(p for name, p in light if draws(name)))  # fmt: skip


@lru_cache(maxsize=24)
def _rooms_path(walls: _Walls) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    for face in shapes.shape(walls.floor).faces:
        path.addPolygon(_polygon(face.outline))
        for hole in face.holes:
            path.addPolygon(_polygon(hole, forward=False))
    return path


def rooms_path(floor: Floor) -> QPainterPath:
    """Everything the walls close, up to the middle of them."""
    return _rooms_path(_Walls(floor, ""))


def face_path(face: shapes.Face) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(_polygon(face.inner))
    for hole in face.holes:
        path.addPolygon(_polygon(hole))
    return path


def paint_walls(
    painter: QPainter, view: View, floor: Floor, t: Tokens, *, usual: str = "",
    behind: str | None = None, faint: float = 1.0, draws: Draws = ALL,
) -> None:  # fmt: skip
    """``behind``: a line of the background around them, to stand out from the colors of the map.
    ``faint``: for the floor below, that is there only to draw by."""
    solid, light = wall_paths(floor, usual, draws)
    painter.save()
    painter.setTransform(view.transform, combine=True)
    if behind is not None:
        painter.setBrush(_NO_BRUSH)
        painter.setPen(pen(behind, 3.0))
        painter.drawPath(solid)
        painter.drawPath(light)
    # Mixed with the paper instead of transparent: the pieces of a wall touch, and would show.
    ink = mixed(t.text, t.surface, 1 - faint)
    pale = mixed(t.text, t.surface, 1 - 0.45 * faint)
    for path, color in ((light, pale), (solid, ink)):
        # The line covers where two pieces touch, and keeps a thin wall in sight from far away.
        painter.setPen(pen(color, 1.2))
        painter.setBrush(color)
        painter.drawPath(path)
    painter.restore()
    for wall in floor.walls:
        if wall.over and draws(wall.id):
            _paint_over(painter, view, floor, wall, ink, QColor(behind or t.surface))


def _paint_over(
    painter: QPainter, view: View, floor: Floor, wall: Wall, ink: QColor, paper: QColor
) -> None:
    """What the eye goes over: a dashed line that parts two rooms, a low wall, a railing."""
    a, b = (view.to_screen(p) for p in floor.ends(wall))
    size = QLineF(a, b).length()
    if size < 3:
        return
    half = max(1.5, wall.thick * view.scale / 2)
    painter.save()
    painter.translate(a)
    painter.rotate(math.degrees(math.atan2(b.y() - a.y(), b.x() - a.x())))
    if wall.material == "open":
        dashed = pen(ink, 1.5, flat=True)
        dashed.setDashPattern([7, 5])
        painter.setPen(dashed)
        painter.drawLine(QPointF(0, 0), QPointF(size, 0))
    elif wall.material == "low":
        painter.setPen(pen(ink, 1.4))
        painter.setBrush(paper)
        painter.drawRect(QRectF(-half, -half, size + 2 * half, 2 * half))
    else:
        painter.setPen(pen(ink, 1.3))
        for y in (-min(half, 3.0), min(half, 3.0)):
            painter.drawLine(QPointF(0, y), QPointF(size, y))
        posts = max(1, round(size / max(9.0, 600 * view.scale)))
        painter.setBrush(ink)
        for i in range(posts + 1):
            painter.drawEllipse(QPointF(size * i / posts, 0), 2.2, 2.2)
    painter.restore()


# --- doors and windows ----------------------------------------------------------------------------


def paint_opening(
    painter: QPainter, view: View, floor: Floor, opening: Opening, t: Tokens, *,
    color: QColor | None = None, behind: str | None = None,
) -> None:  # fmt: skip
    """As architects draw them: a leaf with the arc it sweeps, or the glass between two lines."""
    wall = floor.wall(opening.wall)
    if wall is None:
        return
    first, last = shapes.opening_ends(floor, opening)
    a, b = view.to_screen(first), view.to_screen(last)
    size = QLineF(a, b).length()
    if size < 3:
        return
    ink = color or QColor(t.text)
    half = max(1.6, wall.thick * view.scale / 2)
    painter.save()
    painter.translate(a)
    painter.rotate(math.degrees(math.atan2(b.y() - a.y(), b.x() - a.x())))
    if opening.other_side:
        painter.scale(1, -1)
    if opening.far_hinge:
        painter.translate(size, 0)
        painter.scale(-1, 1)
    painter.setBrush(_NO_BRUSH)
    thin = QColor(ink)
    thin.setAlphaF(ink.alphaF() * 0.5)
    leaf_pen, arc_pen = pen(ink, 1.9, flat=True), pen(thin, 1.1, flat=True)
    if opening.is_window:
        if behind is not None:
            painter.fillRect(QRectF(0, -half, size, 2 * half), QColor(behind))
        painter.setPen(pen(ink, 1.3, flat=True))
        painter.drawRect(QRectF(0, -half, size, 2 * half))
        if opening.kind == "wide_window":  # two sheets of glass, one in front of the other
            painter.setPen(pen(ink, 1.9, flat=True))
            painter.drawLine(QPointF(0, -half * 0.35), QPointF(size * 0.55, -half * 0.35))
            painter.drawLine(QPointF(size * 0.45, half * 0.35), QPointF(size, half * 0.35))
        else:
            painter.drawLine(QPointF(0, 0), QPointF(size, 0))
    elif opening.kind == "sliding":
        painter.setPen(pen(ink, 1.3, flat=True))
        leaf = max(1.5, half * 0.5)
        painter.drawRect(QRectF(0, -leaf - 0.5, size * 0.56, leaf))
        painter.drawRect(QRectF(size * 0.44, 0.5, size * 0.56, leaf))
    elif opening.kind == "folding":
        painter.setPen(leaf_pen)
        folds, reach = 4, min(size * 0.22, half * 2.6 + 4)
        zigzag = [QPointF(size * i / folds, -reach if i % 2 else 0) for i in range(folds + 1)]
        painter.drawPolyline(zigzag)
    elif opening.kind == "garage":
        painter.setPen(pen(ink, 1.3, flat=True))
        painter.drawRect(QRectF(0, -half, size, 2 * half))
        panels = max(2, round(size / max(6.0, 450 * view.scale)))
        for i in range(1, panels):
            painter.drawLine(QPointF(size * i / panels, -half), QPointF(size * i / panels, half))
        dashed = pen(thin, 1.1, flat=True)
        dashed.setDashPattern([5, 4])
        painter.setPen(dashed)
        painter.drawRect(QRectF(0, -min(size * 0.9, 2200 * view.scale), size,
                                min(size * 0.9, 2200 * view.scale)))  # fmt: skip
    elif opening.kind == "gap":
        dashed = pen(thin, 1.2, flat=True)
        dashed.setDashPattern([4, 3])
        painter.setPen(dashed)
        for y in (-half, half):
            painter.drawLine(QPointF(0, y), QPointF(size, y))
    else:
        leaves = [(0.0, 1, size)]
        if opening.kind == "double":
            leaves = [(0.0, 1, size / 2), (size, -1, size / 2)]
        for hinge, way, reach in leaves:
            painter.setPen(leaf_pen)
            painter.drawLine(QPointF(hinge, 0), QPointF(hinge, -reach))
            painter.setPen(arc_pen)
            sweep = QRectF(hinge - reach, -reach, 2 * reach, 2 * reach)
            painter.drawArc(sweep, 0 if way > 0 else 90 * 16, 90 * 16)
    painter.restore()


# --- furniture and devices ------------------------------------------------------------------------


def paint_thing(
    painter: QPainter, view: View, thing: Thing, t: Tokens, *, color: QColor | None = None,
    solid: bool = True, plain: bool = False,
) -> None:  # fmt: skip
    """``solid``: over the paper; without it, only the lines, over the colors of the map.
    ``plain``: without its colors, as an architect draws it."""
    w, h = thing.size[0] * view.scale, thing.size[1] * view.scale
    if max(w, h) < 5:
        return
    ink = color or mixed(t.text_muted, t.surface, 0.15)
    painter.save()
    painter.translate(view.to_screen(thing.at))
    painter.rotate(thing.angle)
    if thing.flip:
        painter.scale(-1, 1)
    painter.translate(-w / 2, -h / 2)
    furniture.paint(painter, thing.kind, w, h, t, tone=thing.color, ink=ink, colored=not plain,
                    filled=solid)  # fmt: skip
    painter.restore()


DEVICE_ICONS = {
    "router": "wifi", "repeater": "radio-tower", "socket": "plug", "computer": "monitor",
}  # fmt: skip


def device_box(view: View, device: Device) -> QRectF:
    at = view.to_screen(device.at)
    half = 13 if device.kind in ("router", "repeater") else 10
    return QRectF(at.x() - half, at.y() - half, 2 * half, 2 * half)


def paint_device(painter: QPainter, view: View, device: Device, t: Tokens, *,
                 faint: bool = False, ghost: bool = False, held: bool = False) -> None:  # fmt: skip
    """``held``: something to take and move around; ``ghost``: the one that is chosen."""
    box = device_box(view, device)
    main = device.kind in ("router", "repeater")
    painter.save()
    painter.setOpacity(painter.opacity() * (0.4 if faint else 1))
    painter.setPen(QPen(QColor(t.surface), 2))
    painter.setBrush(QColor(t.accent if ghost else t.text if main else t.text_muted))
    if ghost or held:
        box = box.adjusted(-3, -3, 3, 3)
        painter.setPen(QPen(QColor(t.text), 2))
    painter.drawRoundedRect(box, box.width() * 0.3, box.width() * 0.3)
    side = box.width() * 0.62
    mark = (t.accent_text if t.dark or ghost else t.accent) if main else t.surface
    inner = QRectF(0, 0, side, side)
    inner.moveCenter(box.center())
    picture = icons.pixmap(DEVICE_ICONS[device.kind], mark, 32)
    painter.drawPixmap(inner, picture, QRectF(picture.rect()))
    painter.restore()


# --- measures -------------------------------------------------------------------------------------


def paint_dimension(
    painter: QPainter, view: View, a: Sequence[float], b: Sequence[float], off: float,
    color: QColor | str, *, width: float = 1.1,
) -> tuple[QPointF, float]:  # fmt: skip
    """The line of a measure, with a tick at each end. Gives the place of the number and its
    angle."""
    p, q = shapes.dimension_line(a, b, off)
    start, end = view.to_screen(p), view.to_screen(q)
    painter.save()
    painter.setPen(pen(color, width))
    painter.drawLine(start, end)
    for tip in (start, end):
        painter.drawLine(tip + QPointF(-4, 4), tip + QPointF(4, -4))
    if off:
        soft = QColor(color)
        soft.setAlphaF(0.4)
        painter.setPen(pen(soft, 1.0))
        for corner, tip in ((view.to_screen(a), start), (view.to_screen(b), end)):
            painter.drawLine(corner, tip)
    painter.restore()
    return (start + end) / 2, upright(math.degrees(math.atan2(end.y() - start.y(),
                                                              end.x() - start.x())))  # fmt: skip


def upright(angle: float) -> float:
    """So that nothing is written upside down."""
    angle = (angle + 180) % 360 - 180
    if angle > 89.5:
        return angle - 180  # a vertical one is read from the right, as on any drawing
    return angle + 180 if angle <= -90.5 else angle


# --- the paper ------------------------------------------------------------------------------------


def paint_grid(painter: QPainter, view: View, area: QRectF, t: Tokens) -> None:
    thin, strong = grid_steps(view.scale)
    left, top = view.to_plan(area.topLeft())
    right, bottom = view.to_plan(area.bottomRight())
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, on=False)
    for step, share in ((thin, 0.55), (strong, 0.0)):
        painter.setPen(QPen(mixed(t.chart_grid, t.surface, share), 1))
        lines = [
            QLineF(x_, area.top(), x_, area.bottom())
            for x in ticks(left, right, step) if step == strong or x % strong
            for x_ in [round(view.to_screen((x, 0)).x())]
        ]  # fmt: skip
        lines += [
            QLineF(area.left(), y_, area.right(), y_)
            for y in ticks(top, bottom, step) if step == strong or y % strong
            for y_ in [round(view.to_screen((0, y)).y())]
        ]  # fmt: skip
        painter.drawLines(lines)
    painter.restore()


def paint_rulers(
    painter: QPainter, view: View, wide: float, high: float, t: Tokens, base: QFont,
    here: Sequence[float] | None = None, chosen: Sequence[float] | None = None,
) -> None:  # fmt: skip
    """Along the top and the left, in meters. ``here``: where the pointer is; ``chosen``: the
    reach of what is selected (left, top, right, bottom)."""
    step = ruler_step(view.scale)
    minor = max(1, step // (4 if step in (2000, 20_000) else 5))
    left, top = view.to_plan(QPointF(0, 0))
    right, bottom = view.to_plan(QPointF(wide, high))
    places = 0 if step >= 1000 else 1 if step % 100 == 0 else 2 if step % 10 == 0 else 3
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, on=False)
    painter.fillRect(QRectF(0, 0, wide, RULER), QColor(t.background))
    painter.fillRect(QRectF(0, 0, RULER, high), QColor(t.background))
    if chosen is not None:
        a, b = view.to_screen(chosen[:2]), view.to_screen(chosen[2:])
        soft = QColor(t.info)
        soft.setAlphaF(0.22)
        painter.fillRect(QRectF(a.x(), 0, b.x() - a.x(), RULER), soft)
        painter.fillRect(QRectF(0, a.y(), RULER, b.y() - a.y()), soft)
    painter.setFont(words.font(base, 10.5, 500))
    line, text = QColor(t.outline), QColor(t.text_muted)
    for x in ticks(left, right, minor):
        at = round(view.to_screen((x, 0)).x())
        if at < RULER:
            continue
        major = x % step == 0
        painter.setPen(line)
        painter.drawLine(at, RULER - (9 if major else 4), at, RULER - 1)
        if major:
            painter.setPen(text)
            painter.drawText(QRectF(at - 40, 1, 80, 13), Qt.AlignmentFlag.AlignCenter,
                             textfmt.number(x / 1000, places))  # fmt: skip
    for y in ticks(top, bottom, minor):
        at = round(view.to_screen((0, y)).y())
        if at < RULER:
            continue
        major = y % step == 0
        painter.setPen(line)
        painter.drawLine(RULER - (9 if major else 4), at, RULER - 1, at)
        if major:
            painter.save()
            painter.setPen(text)
            painter.translate(7.5, at)
            painter.rotate(-90)
            painter.drawText(QRectF(-40, -7, 80, 13), Qt.AlignmentFlag.AlignCenter,
                             textfmt.number(y / 1000, places))  # fmt: skip
            painter.restore()
    painter.setPen(QColor(t.border))
    painter.drawLine(0, RULER, round(wide), RULER)
    painter.drawLine(RULER, 0, RULER, round(high))
    if here is not None:
        at_ = view.to_screen(here)
        painter.setPen(QPen(QColor(t.info), 1))
        painter.drawLine(QPointF(at_.x(), 0), QPointF(at_.x(), RULER))
        painter.drawLine(QPointF(0, at_.y()), QPointF(RULER, at_.y()))
    painter.fillRect(QRectF(0, 0, RULER, RULER), QColor(t.background))
    painter.restore()


# --- the colors of the map ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HeatPicture:
    """The colors, ready to be drawn under the walls."""

    image: QImage
    area: QRectF
    """Where on the plan, in millimeters."""
    bare: bool = False
    """Where there is no color, there is nothing to tell; and not that nothing is known."""


_FINER = 8
_WIDEST = 2000


def heat_picture(
    heat: Heat, share: Sequence[float | None], table: Sequence[QColor]
) -> HeatPicture:  # fmt: skip
    """``share``: for each cell, where on ``table`` its color is, from 0 to 1. The numbers are made
    smooth before they become colors: a border between two areas is a line, not steps."""
    columns, rows = heat.columns, heat.rows
    values, known = list(share), [round(255 * c) for c in heat.certainty]
    for _ in range(2):  # up to the middle of the walls, that the last cells do not reach
        values, known = _spread(values, known, columns, rows, heat.inside)
    seen = [v for v in values if v is not None]
    usual = sum(seen) / len(seen) if seen else 0.0
    top = len(table) - 1
    stops = [table[round(i / 255 * top)].rgb() for i in range(256)]
    finer = max(1, min(_FINER, _WIDEST // max(columns, rows)))
    size = columns * finer, rows * finer
    smooth, fill = Qt.TransformationMode.SmoothTransformation, Qt.AspectRatioMode.IgnoreAspectRatio
    layers = []
    for numbers in (
        bytes(round(255 * max(0.0, min(1.0, usual if v is None else v))) for v in values),
        bytes(known),
    ):
        small = QImage(numbers, columns, rows, columns, QImage.Format.Format_Grayscale8)
        big = small.scaled(size[0], size[1], fill, smooth)
        layers.append(big.convertToFormat(QImage.Format.Format_Grayscale8))
    shades, alpha = layers
    made = QImage(shades.constBits(), size[0], size[1], shades.bytesPerLine(),
                  QImage.Format.Format_Indexed8)  # fmt: skip
    made.setColorTable(stops)
    picture = made.convertToFormat(QImage.Format.Format_ARGB32)
    picture.setAlphaChannel(alpha)
    mm = heat.step * 1000
    area = QRectF(heat.left * 1000, heat.top * 1000, columns * mm, rows * mm)
    return HeatPicture(picture.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), area)


def names_picture(
    heat: Heat, names: Sequence[int | None], table: Sequence[QColor]
) -> HeatPicture:  # fmt: skip
    """Areas that have a name and not a number: nothing between one and the next, and the border is
    a line that turns, not the steps of the grid."""
    columns, rows = heat.columns, heat.rows
    finer = max(1, min(_FINER, _WIDEST // max(columns, rows)))
    size = QSize(columns * finer, rows * finer)
    smooth, fill = Qt.TransformationMode.SmoothTransformation, Qt.AspectRatioMode.IgnoreAspectRatio
    gray = QImage.Format.Format_Grayscale8

    def larger(numbers: bytes) -> QImage:
        small = QImage(numbers, columns, rows, columns, gray)
        return small.scaled(size, fill, smooth).convertToFormat(gray)

    shares: list[float | None] = [None if n is None else float(n) for n in names]
    known = [round(255 * c) for c in heat.certainty]
    for _ in range(2):
        shares, known = _spread(shares, known, columns, rows, heat.inside)
    whole = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    whole.fill(Qt.GlobalColor.transparent)
    painter = QPainter(whole)
    for number in sorted({round(s) for s in shares if s is not None}):
        big = larger(bytes(255 if s is not None and round(s) == number else 0 for s in shares))
        shade = QColor(table[number % len(table)])
        stops = []
        for level in range(256):  # from the middle on it is inside, with a soft edge
            shade.setAlpha(max(0, min(255, (level - 100) * 10)))
            stops.append(shade.rgba())
        one = QImage(big.constBits(), size.width(), size.height(), big.bytesPerLine(),
                     QImage.Format.Format_Indexed8)  # fmt: skip
        one.setColorTable(stops)
        painter.drawImage(0, 0, one)
    painter.end()
    made = whole.convertToFormat(QImage.Format.Format_ARGB32)
    made.setAlphaChannel(larger(bytes(known)))
    mm = heat.step * 1000
    area = QRectF(heat.left * 1000, heat.top * 1000, columns * mm, rows * mm)
    return HeatPicture(made.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), area)


def contour(ground: Ground, heat: Heat, level: float) -> QPainterPath:
    """The line where the numbers go through ``level``, in millimeters and in every room apart: it
    never crosses a wall."""
    path, columns = QPainterPath(), heat.columns
    values, right, down = heat.values, ground.right, ground.down
    half, step = heat.step / 2, heat.step
    for row in range(heat.rows - 1):
        for column in range(columns - 1):
            i = row * columns + column
            a, b, d, c = values[i], values[i + 1], values[i + columns], values[i + columns + 1]
            if a is None or b is None or c is None or d is None:
                continue
            over = (a >= level) + 2 * (b >= level) + 4 * (c >= level) + 8 * (d >= level)
            if over in (0, 15) or right[i] or down[i] or right[i + columns] or down[i + 1]:
                continue
            x, y = heat.left + column * step + half, heat.top + row * step + half
            cut = {
                "up": (x + step * (level - a) / (b - a) if a != b else x, y),
                "right": (x + step, y + step * (level - b) / (c - b) if b != c else y),
                "down": (x + step * (level - d) / (c - d) if c != d else x, y + step),
                "left": (x, y + step * (level - a) / (d - a) if a != d else y),
            }
            for one, other in _CUTS[over]:
                path.moveTo(cut[one][0] * 1000, cut[one][1] * 1000)
                path.lineTo(cut[other][0] * 1000, cut[other][1] * 1000)
    return path


_CUTS: dict[int, tuple[tuple[str, str], ...]] = {
    1: (("left", "up"),), 2: (("up", "right"),), 3: (("left", "right"),), 4: (("right", "down"),),
    5: (("left", "up"), ("right", "down")), 6: (("up", "down"),), 7: (("left", "down"),),
    8: (("down", "left"),), 9: (("up", "down"),), 10: (("up", "right"), ("down", "left")),
    11: (("right", "down"),), 12: (("left", "right"),), 13: (("up", "right"),),
    14: (("left", "up"),),
}  # fmt: skip
"""Which sides of a square the line goes through, by the corners that are over it."""


def paint_contour(painter: QPainter, view: View, path: QPainterPath, t: Tokens) -> None:
    painter.save()
    painter.setTransform(view.transform, combine=True)
    painter.setBrush(_NO_BRUSH)
    painter.setPen(pen(t.surface, 3.4))
    painter.drawPath(path)
    painter.setPen(pen(t.text, 1.5))
    painter.drawPath(path)
    painter.restore()


def paint_zone(painter: QPainter, view: View, path: QPainterPath, t: Tokens) -> None:
    """A dashed line, for it is not to be taken for the one of the good signal."""
    painter.save()
    painter.setBrush(_NO_BRUSH)
    shown = view.transform.map(path)
    painter.setPen(pen(t.surface, 4.2))
    painter.drawPath(shown)
    dots = pen(t.text, 2.4)
    dots.setDashPattern([0.1, 2.0])  # the line is of many short pieces: dots do not show it
    painter.setPen(dots)
    painter.drawPath(shown)
    painter.restore()


def paint_target(painter: QPainter, at: QPointF, t: Tokens) -> None:
    painter.save()
    painter.setPen(QPen(QColor(t.surface), 7))
    painter.setBrush(_NO_BRUSH)
    painter.drawEllipse(at, 13, 13)
    painter.setPen(QPen(QColor(t.text), 3))
    painter.drawEllipse(at, 13, 13)
    painter.setPen(QPen(QColor(t.surface), 2))
    painter.setBrush(QColor(t.accent))
    painter.drawEllipse(at, 6.5, 6.5)
    painter.restore()


def paint_stripes(
    painter: QPainter, view: View, walls: Sequence[tuple[Sequence[float], Sequence[float], QColor]],
    t: Tokens,
) -> None:  # fmt: skip
    """Along the walls, over them: what each one holds of the signal."""
    painter.save()
    for a, b, color in walls:
        start, end = (view.to_screen((p[0] * 1000, p[1] * 1000)) for p in (a, b))
        for shade, width in ((QColor(t.surface), 9.0), (color, 6.0)):
            painter.setPen(QPen(shade, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(start, end)
    painter.restore()


def _spread(
    values: list[float | None], known: list[int], columns: int, rows: int, inside: Sequence[bool]
) -> tuple[list[float | None], list[int]]:
    """One cell further. A place in a room where nothing is known takes the color, that does not
    show, and not the certainty: what was measured on the other side of the wall is not its."""
    grown, sure = values[:], known[:]
    last = columns * rows
    for index, value in enumerate(values):
        if value is not None:
            continue
        near = [
            i for i in (index - 1, index + 1, index - columns, index + columns)
            if 0 <= i < last and values[i] is not None and abs(i % columns - index % columns) <= 1
        ]  # fmt: skip
        if near:
            grown[index] = sum(values[i] or 0.0 for i in near) / len(near)
            if not inside or not inside[index]:
                sure[index] = max(known[i] for i in near)
    return grown, sure


def paint_heat(
    painter: QPainter, view: View, floor: Floor, picture: HeatPicture | None, t: Tokens, *,
    within: QRectF | None = None,
) -> None:  # fmt: skip
    """Inside the walls only, and ``within`` a part of the window. Where nothing is known there are
    thin lines instead of a color: an empty place is not a bad one."""
    path = view.transform.map(rooms_path(floor))
    engine = painter.paintEngine()
    if engine is not None and engine.type() is QPaintEngine.Type.SVG:
        # Qt writes that format without cutting anything: the colors go in it already cut.
        area = path.boundingRect().toAlignedRect()
        if area.isEmpty():
            return
        image = QImage(area.size() * 2, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        inner = QPainter(image)
        inner.setRenderHint(QPainter.RenderHint.Antialiasing)
        inner.scale(2, 2)
        inner.translate(-area.topLeft())
        paint_heat(inner, view, floor, picture, t, within=within)
        inner.end()
        painter.drawImage(area, image)
        return
    painter.save()
    if within is not None:
        painter.setClipRect(within, Qt.ClipOperation.IntersectClip)
    if not path.isEmpty():
        lines = QColor(t.outline)
        lines.setAlphaF(0.55)
        painter.fillPath(path, QColor(t.surface))
        if picture is None or not picture.bare:
            painter.fillPath(path, QBrush(lines, Qt.BrushStyle.BDiagPattern))
        painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
    if picture is not None:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        corner = view.to_screen((picture.area.left(), picture.area.top()))
        target = QRectF(corner.x(), corner.y(), picture.area.width() * view.scale,
                        picture.area.height() * view.scale)  # fmt: skip
        painter.drawImage(target, picture.image)
    painter.restore()


# --- the picture under the drawing ----------------------------------------------------------------


def backdrop_transform(view: View, image: QImage, placing: object) -> QTransform:
    """From a pixel of the picture to the screen."""
    x, y = getattr(placing, "x", 0.0), getattr(placing, "y", 0.0)
    scale, angle = getattr(placing, "scale", 1.0), getattr(placing, "angle", 0.0)
    made = QTransform()
    center = view.to_screen((x, y))
    made.translate(center.x(), center.y())
    made.rotate(angle)
    made.scale(scale * view.scale, scale * view.scale)
    made.translate(-image.width() / 2, -image.height() / 2)
    return made


# --- everything together --------------------------------------------------------------------------


def paint_finishes(
    painter: QPainter, view: View, floor: Floor, t: Tokens, *, draws: Draws = ALL
) -> None:
    """The floor of each room that has something on it."""
    for room in floor.rooms:
        if not room.finish:
            continue
        face = shapes.face_of(floor, room)
        if face is None or not draws.word((room.id, *face.walls)):
            continue
        painter.setPen(_NO_PEN)
        ratio = painter.device().devicePixelRatioF()
        painter.setBrush(finishes.brush(room.finish, view, dark=t.dark, ratio=ratio))
        # Up to the middle of the walls, that are drawn over it: no gap shows by a door.
        path = QPainterPath()
        path.addPolygon(_polygon(face.outline))
        for hole in face.holes:
            path.addPolygon(_polygon(hole))
        painter.drawPath(view.transform.map(path))


def paint_floor(
    painter: QPainter, view: View, floor: Floor, t: Tokens, showing: Showing, *, usual: str = "",
    behind: str | None = None, draws: Draws = ALL,
) -> None:  # fmt: skip
    """Everything but the words."""
    on_paper, plain = behind is None, PLAIN in showing
    if on_paper and not plain:
        paint_finishes(painter, view, floor, t, draws=draws)
    if THINGS in showing:
        # What lies on the floor goes below what stands on it.
        for thing in sorted(floor.things, key=lambda each: kind_of(each.kind).tall > FLAT_MM):
            if draws(thing.id):
                paint_thing(painter, view, thing, t, solid=on_paper, plain=plain)
    paint_walls(painter, view, floor, t, usual=usual, behind=behind, draws=draws)
    if OPENINGS in showing:
        for opening in floor.openings:
            if draws(opening.id):
                paint_opening(painter, view, floor, opening, t, behind=behind)
    if NOTES in showing:
        for dimension in floor.dimensions:
            if draws(dimension.id):
                paint_dimension(painter, view, dimension.a, dimension.b, dimension.off,
                                t.text_muted)  # fmt: skip
    if DEVICES in showing:
        for device in floor.devices:
            if draws(device.id):
                paint_device(painter, view, device, t)


# --- its words ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Word:
    """What a word on the drawing is about, for a click on it."""

    kind: str
    """``room``, ``side``, ``dimension``, ``note``, ``device``, ``spot``."""
    id: str = ""
    side: shapes.Side | None = None


def floor_labels(
    view: View, floor: Floor, showing: Showing, base: QFont, *, measure: str = "inside",
    values: dict[str, str] | None = None, chosen: Collection[str] = (),
    draws: Draws = ALL, middles: Mapping[str, Sequence[float]] | None = None,
) -> list[Label]:  # fmt: skip
    """``values``: the number of each room, by the id of its name. ``middles``: where each name was
    a moment ago, by the same id; it stays there while it is inside, and is not looked for."""
    found: list[Label] = []
    faces = shapes.shape(floor).faces
    named: set[int] = set()
    for room in floor.rooms:
        index = next((i for i, f in enumerate(faces) if f.has(room.inside)), None)
        face = None if index is None else faces[index]
        if index is not None:
            named.add(index)
        if not draws.word((room.id, *(() if face is None else face.walls))):
            continue
        before = (middles or {}).get(room.id)
        if face is None or before is None or not face.has(before):
            before = None
        found += _room_label(view, room, face, showing, base, values or {}, room.id in chosen,
                             before)  # fmt: skip
    if AREAS in showing:
        for index, face in enumerate(faces):
            if index not in named and draws.word(face.walls):
                at = view.to_screen(face.middle)
                found.append(Label(words.AREA, (Line(area_text(face.area), 12, 500, muted=True),),
                                   [at], within=_inner_size(view, face)))  # fmt: skip
    if MEASURES in showing:
        free = [
            side for side in shapes.sides(floor, measure)
            if (not chosen or not set(side.walls) & set(chosen)) and draws.word(side.walls)
        ]  # fmt: skip
        found += _side_labels(view, free)
    if NOTES in showing:
        for note in floor.notes:
            if not draws(note.id):
                continue
            lines = tuple(Line(ln, 12, 500) for ln in note.text.splitlines()[:4] if ln.strip())
            found.append(Label(words.NOTE, lines, [view.to_screen(note.at)],
                               key=Word("note", note.id), must=note.id in chosen))  # fmt: skip
        found += [dimension_label(view, d) for d in floor.dimensions if draws(d.id)]
    if DEVICES in showing and NAMES in showing:
        for device in floor.devices:
            if device.name and draws(device.id):
                at = view.to_screen(device.at)
                places = [at + QPointF(0, 23), at - QPointF(0, 23)]
                found.append(Label(words.NOTE, (Line(device.name, 11, 500),), places,
                                   key=Word("device", device.id)))  # fmt: skip
    return found


def _inner_size(view: View, face: shapes.Face) -> tuple[float, float]:
    xs, ys = [p[0] for p in face.inner], [p[1] for p in face.inner]
    return (max(xs) - min(xs)) * view.scale - 8, (max(ys) - min(ys)) * view.scale - 4


def _room_label(
    view: View, room: Room, face: shapes.Face | None, showing: Showing, base: QFont,
    values: dict[str, str], chosen: bool, before: Sequence[float] | None = None,
) -> list[Label]:  # fmt: skip
    """The name, with its number and its area below when there is room for them."""
    within = None if face is None else _inner_size(view, face)
    lines: list[Line] = []
    value = values.get(room.id)
    if NAMES in showing:
        head = Line(room.name, 13, 650)
        name: str | None = room.name
        if within is not None:
            name = words.shortened(room.name, within[0], base, head, showing.size)
        if name is not None:
            lines.append(Line(name, 13, 650))
    if value:
        lines.append(Line(value, 14 if lines else 13, 750))
    if AREAS in showing and face is not None and lines:
        lines.append(Line(area_text(face.area), 12, 500, muted=True))
    if not lines:
        return []
    at = view.to_screen(room.at)
    if room.label is None and face is not None:
        at = view.to_screen(before or face.middle)
    kind = words.NAME if NAMES in showing else words.ROOM_VALUE
    label = Label(kind, tuple(lines), [at], within=within, key=Word("room", room.id), must=chosen,
                  shorter=[tuple(lines[:n]) for n in range(len(lines) - 1, 0, -1)])  # fmt: skip
    if face is None:
        step = words.size_of(lines, base, showing.size)[1] * 0.8
        label.places = [at, *(at + QPointF(0, dy * step) for dy in (-1, 1, -2, 2))]
        return [label]
    if before is not None:
        label.inside = None
        return [label]
    label.places = [at, *_around(view, face, at)]
    label.inside = partial(holds, face, view)
    return [label]


def holds(face: shapes.Face, view: View, box: QRectF) -> bool:
    """Whether a box on the screen is all in a room, and over none of its walls."""
    corners = (box.topLeft(), box.topRight(), box.bottomRight(), box.bottomLeft())
    return all(face.has(view.to_plan(p)) for p in corners)


def _around(view: View, face: shapes.Face, at: QPointF) -> list[QPointF]:
    """Other places for the words of a room, the ones nearest to the best first."""
    xs, ys = [p[0] for p in face.inner], [p[1] for p in face.inner]
    a, b = view.to_screen((min(xs), min(ys))), view.to_screen((max(xs), max(ys)))
    # Odd numbers: in a narrow room the words only fit right in the middle of it.
    across = min(9, round((b.x() - a.x()) / 16) | 1)
    down = min(13, round((b.y() - a.y()) / 13) | 1)
    found = [
        QPointF(a.x() + (b.x() - a.x()) * (i + 0.5) / across,
                a.y() + (b.y() - a.y()) * (j + 0.5) / down)
        for i in range(across) for j in range(down)
    ]  # fmt: skip
    return sorted(found, key=lambda p: math.hypot(p.x() - at.x(), 1.6 * (p.y() - at.y())))


def side_label(view: View, side: shapes.Side, *, strong: bool = False, gap: float = 11) -> Label:
    """The length of a side, written along it: inside the room it is seen from, or beside the
    wall."""
    a, b = view.to_screen(side.a), view.to_screen(side.b)
    size = QLineF(a, b).length()
    way = shapes.direction((a.x(), a.y()), (b.x(), b.y()))
    inward = QPointF(way[1], -way[0]) * gap
    middle = (a + b) / 2
    along = QPointF(way[0], way[1]) * size
    places = [middle + inward, middle + along * 0.22 + inward, middle - along * 0.22 + inward]
    if side.face is None:
        places += [middle - inward, middle + along * 0.22 - inward]
    angle = upright(math.degrees(math.atan2(way[1], way[0])))
    line = Line(length_text(side.length), 12 if not strong else 14, 500 if not strong else 750,
                muted=not strong)  # fmt: skip
    return Label(words.MEASURE, (line,), places, angle, within=(size - 6, 1e9),
                 key=Word("side", side=side), must=strong)  # fmt: skip


def _side_labels(view: View, sides: Sequence[shapes.Side]) -> list[Label]:
    """One number for the two equal sides of a room, on whichever has more room for it."""
    made: list[Label] = []
    waiting: dict[tuple[int, int, int], Label] = {}
    for side in sides:
        label = side_label(view, side)
        if side.face is None:
            made.append(label)
            continue
        way = shapes.direction(side.a, side.b)
        turn = round(math.degrees(math.atan2(way[1], way[0]))) % 180
        name = side.face, round(side.length), turn
        twin = waiting.pop(name, None)
        if twin is None:
            label.keys = [label.key] * len(label.places)
            waiting[name] = label
            made.append(label)
        else:
            twin.keys = [*twin.keys, *([label.key] * len(label.places))]
            twin.places = [*twin.places, *label.places]
    return made


def dimension_label(view: View, dimension: Dimension) -> Label:
    p, q = shapes.dimension_line(dimension.a, dimension.b, dimension.off)
    a, b = view.to_screen(p), view.to_screen(q)
    way = shapes.direction((a.x(), a.y()), (b.x(), b.y()))
    beside = QPointF(way[1], -way[0]) * 10
    angle = upright(math.degrees(math.atan2(way[1], way[0])))
    middle = (a + b) / 2
    text = length_text(math.dist(dimension.a, dimension.b))
    return Label(words.NOTE, (Line(text, 12, 600),), [middle + beside, middle - beside], angle,
                 key=Word("dimension", dimension.id))  # fmt: skip


def taken_by(view: View, floor: Floor, showing: Showing) -> list[QRectF]:
    """Where no word may go."""
    return [device_box(view, d) for d in floor.devices] if DEVICES in showing else []


def light_things(view: View, floor: Floor, showing: Showing) -> list[QRectF]:
    """What a word only covers when it has nowhere else to go: the way of a door, furniture."""
    found = []
    if OPENINGS in showing:
        for opening in floor.openings:
            corners = [view.to_screen(p) for p in shapes.swept(floor, opening)]
            if corners:
                found.append(QPolygonF(corners).boundingRect())
    if THINGS in showing:
        for thing in floor.things:
            corners = [view.to_screen(p) for p in shapes.thing_corners(thing)]
            found.append(QPolygonF(corners).boundingRect())
    return found


__all__ = [
    "ALL",
    "RULER",
    "Draws",
    "HeatPicture",
    "Word",
    "area_text",
    "backdrop_transform",
    "contour",
    "device_box",
    "dimension_label",
    "face_path",
    "floor_labels",
    "heat_picture",
    "holds",
    "length_text",
    "light_things",
    "mixed",
    "names_picture",
    "paint_contour",
    "paint_device",
    "paint_dimension",
    "paint_floor",
    "paint_grid",
    "paint_heat",
    "paint_opening",
    "paint_rulers",
    "paint_thing",
    "paint_walls",
    "pen",
    "rooms_path",
    "side_label",
    "taken_by",
    "upright",
    "wall_paths",
]  # fmt: skip
