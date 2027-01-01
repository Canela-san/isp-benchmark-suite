"""The home as a small model, to turn around with the hand."""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import Floor, FloorPlan, bounds
from ispbench.domain.furniture import kind_of
from ispbench.gui import screen_first
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import drawing, finishes, furniture, names, volumes
from ispbench.gui.plan.drawing import HeatPicture
from ispbench.gui.plan.view import View
from ispbench.gui.plan.volumes import Block, Piece
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import button, label, show_if, within_screen
from ispbench.i18n import tr

SLAB_MM = 220
_FLATTEST, _STEEPEST = math.radians(22), math.radians(88)


class ModelView(QWidget):
    """Drag to turn it, the wheel to come closer."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.floor = Floor(id="f1")
        self.heat: HeatPicture | None = None
        self.azimuth, self.tilt = math.radians(28), math.radians(46)
        self.zoom = 1.0
        self.whole = False
        self.furnished = True
        self._pieces: list[Piece] = []
        self._shades: dict[tuple[int, int], QColor] = {}
        self._held: QPointF | None = None
        self._spin = QTimer(self, interval=30)
        self._spin.timeout.connect(lambda: self.turn(0.012))
        self.setMinimumSize(560, 400)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("A casa em 3D. Setas giram, + e - aproximam"))

    def show_floor(self, floor: Floor, heat: HeatPicture | None) -> None:
        self.floor, self.heat = floor, heat
        self._again()

    def set_whole(self, on: bool) -> None:
        self.whole = on
        self._again()

    def set_furnished(self, on: bool) -> None:
        self.furnished = on
        self._again()

    def spin(self, on: bool) -> None:
        if on:
            self._spin.start()
        else:
            self._spin.stop()

    def _again(self) -> None:
        self._pieces = volumes.pieces_of(self.floor, whole=self.whole, things=self.furnished)
        self.update()

    def turn(self, by: float, tilt: float = 0.0) -> None:
        self.azimuth = (self.azimuth + by) % (2 * math.pi)
        self.tilt = max(_FLATTEST, min(_STEEPEST, self.tilt + tilt))
        self.update()

    # --- the hand -------------------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        self._held = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        if self._held is not None:
            step = event.position() - self._held
            self._held = event.position()
            self.turn(-step.x() * 0.008, step.y() * 0.006)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        del event
        self._held = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt
        self.closer(1.0015 ** event.angleDelta().y())
        event.accept()

    def closer(self, by: float) -> None:
        self.zoom = max(0.4, min(5.0, self.zoom * by))
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        way = {Qt.Key.Key_Left: (0.1, 0.0), Qt.Key.Key_Right: (-0.1, 0.0),
               Qt.Key.Key_Up: (0.0, 0.06), Qt.Key.Key_Down: (0.0, -0.06)}.get(
                   Qt.Key(event.key()))  # fmt: skip
        if way is not None:
            self.turn(*way)
        elif event.text() in ("+", "="):
            self.closer(1.2)
        elif event.text() in ("-", "_"):
            self.closer(1 / 1.2)
        else:
            super().keyPressEvent(event)

    # --- painting -------------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        screen_first.drawing()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.tokens.surface_alt))
        self.paint(painter, QRectF(self.rect()))

    def picture(self, width: int = 2400) -> QImage:
        high = round(width * self.height() / max(1, self.width()))
        image = QImage(width, high, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(self.tokens.surface_alt))
        painter = QPainter(image)
        self.paint(painter, QRectF(0, 0, width, high))
        painter.end()
        return image

    def paint(self, painter: QPainter, room: QRectF) -> None:
        painter.setRenderHints(QPainter.RenderHint.Antialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)  # fmt: skip
        box = bounds(self.floor)
        if box is None:
            return
        cos, sin = self._cos, self._sin = math.cos(self.azimuth), math.sin(self.azimuth)
        flat, up = math.sin(self.tilt), math.cos(self.tilt)
        middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        across = math.hypot(box[2] - box[0], box[3] - box[1])
        scale = min(room.width() / (across * 1.12), room.height() / (across * flat * 1.02
                    + 2200 * up)) * self.zoom  # fmt: skip
        ground = QTransform(cos * scale, sin * flat * scale, -sin * scale, cos * flat * scale, 0, 0)
        at = ground.map(QPointF(*middle))
        self._ground = QTransform(
            ground.m11(), ground.m12(), ground.m21(), ground.m22(),
            room.center().x() - at.x(), room.center().y() - at.y() + 500 * up * scale,
        )  # fmt: skip
        self._up, self._scale = up * scale, scale
        self._light = look = self._lights()
        self._line = QPen(look["line"], 0.8)
        self._paint_ground(painter)
        for piece in volumes.in_order(self._pieces, self.azimuth):
            for block in self._inside(piece):
                self._paint_block(painter, block)
        self._paint_devices(painter)

    def _lights(self) -> dict[str, QColor]:
        t = self.tokens
        dark = t.dark
        return {
            "wall": QColor("#8E99B5" if dark else "#F7F8FB"),
            "top": QColor("#E7ECF7" if dark else "#18223A"),
            "line": QColor("#0F1626" if dark else "#7C879E"),
            "pane": QColor(130, 185, 235, 95),
            "ground": QColor("#1E2A45" if dark else "#FFFFFF"),
            "slab": QColor("#131C30" if dark else "#C9D0DD"),
        }

    def _at(self, x: float, y: float, z: float) -> QPointF:
        p = self._ground.map(QPointF(x, y))
        return QPointF(p.x(), p.y() - z * self._up)

    def _upright(
        self, a: Sequence[float], b: Sequence[float], low: float, high: float
    ) -> QPolygonF:  # fmt: skip
        return QPolygonF([self._at(a[0], a[1], low), self._at(b[0], b[1], low),
                          self._at(b[0], b[1], high), self._at(a[0], a[1], high)])  # fmt: skip

    def _raised(self, z: float) -> QTransform:
        g = self._ground
        return QTransform(g.m11(), g.m12(), g.m21(), g.m22(), g.dx(), g.dy() - z * self._up)

    def _paint_ground(self, p: QPainter) -> None:
        """The slab the home stands on, its floors, what lies on them and the colors of the map."""
        look, t, floor = self._light, self.tokens, self.floor
        for outline in shapes.silhouette(floor):
            ring = volumes.around(outline)
            p.setPen(QPen(look["line"], 1))
            for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
                if self._faces(a, b):
                    p.setBrush(look["slab"])
                    p.drawPolygon(self._upright(a, b, -SLAB_MM, 0))
        p.save()
        p.setTransform(self._ground, combine=True)
        p.setPen(Qt.PenStyle.NoPen)
        flat = View(0.0, 0.0, 1.0)
        for outline in shapes.silhouette(floor):
            p.setBrush(look["ground"])
            p.drawPolygon(QPolygonF([QPointF(*q) for q in outline]))
        for room in floor.rooms:
            face = shapes.face_of(floor, room)
            if face is None or not room.finish:
                continue
            path = QPainterPath()
            path.addPolygon(QPolygonF([QPointF(*q) for q in (*face.outline, face.outline[0])]))
            brush = finishes.brush(room.finish, View(0, 0, self._scale), dark=t.dark)
            back = 1 / self._scale  # it comes in pixels, and here everything is in millimeters
            brush.setTransform(brush.transform() * QTransform.fromScale(back, back))
            p.fillPath(path, brush)
        if self.heat is not None:
            p.setOpacity(0.82)
            p.setClipPath(drawing.rooms_path(floor))
            p.drawImage(self.heat.area, self.heat.image)
            p.setClipping(False)
            p.setOpacity(1.0)
        if self.furnished:
            for thing in floor.things:
                if kind_of(thing.kind).tall <= 20:
                    drawing.paint_thing(p, flat, thing, t)
        p.restore()

    def _faces(self, a: Sequence[float], b: Sequence[float]) -> bool:
        """Whether this side looks to the viewer. Every ring goes around the same way."""
        return (b[1] - a[1]) * self._sin - (b[0] - a[0]) * self._cos > 1e-6

    def _inside(self, piece: Piece) -> list[Block]:
        """The parts of one thing: the ones behind first, and what is under before what is over."""
        if len(piece.blocks) < 2:
            return piece.blocks
        sin, cos = math.sin(self.azimuth), math.cos(self.azimuth)

        def far(block: Block) -> float:
            size = len(block.ring)
            return sum(x * sin + y * cos for x, y in block.ring) / size

        spread = max(map(far, piece.blocks)) - min(map(far, piece.blocks))
        if spread < 1:
            return sorted(piece.blocks, key=lambda b: b.low)
        return sorted(piece.blocks, key=lambda b: (b.low * 1.6 + far(b), b.low))

    def _paint_block(self, p: QPainter, block: Block) -> None:
        look, t, thing = self._light, self.tokens, block.thing
        if block.what in ("wall", "pane"):
            color, top = look[block.what], look["top" if block.what == "wall" else "pane"]
        else:
            color = top = furniture.shade(thing, block.what, dark=t.dark)
        ring = block.ring
        # Each point of the ring on the screen, on the floor; what is higher goes up from there.
        g = self._ground
        ax, bx, ay, by, dx, dy = g.m11(), g.m21(), g.m12(), g.m22(), g.dx(), g.dy()
        on = [(ax * x + bx * y + dx, ay * x + by * y + dy) for x, y in ring]
        low, high = block.low * self._up, block.high * self._up
        bare = block.what == "wall" or (thing is not None and thing.kind in volumes.ROUND)
        p.setPen(self._line)
        for i in range(len(ring)):
            a, b = ring[i - 1], ring[i]
            if not self._faces(a, b):
                continue
            side = color
            if block.what != "pane":
                turn = math.atan2(b[1] - a[1], b[0] - a[0]) + self.azimuth
                side = self._shaded(color, round(18 * abs(math.sin(turn)) / 2) * 2)
            (x0, y0), (x1, y1) = on[i - 1], on[i]
            p.setBrush(side)
            if bare:  # of its own color, for the pieces of a wall to look like one
                p.setPen(QPen(side, 0.8))
            p.drawPolygon((QPointF(x0, y0 - low), QPointF(x1, y1 - low),
                           QPointF(x1, y1 - high), QPointF(x0, y0 - high)))  # fmt: skip
        p.setBrush(top)
        if bare:
            p.setPen(QPen(top, 0.8))
        p.drawPolygon([QPointF(x, y - high) for x, y in on])
        if thing is not None and block.marked:
            p.save()
            p.setTransform(self._raised(block.high), combine=True)
            drawing.paint_thing(p, View(0.0, 0.0, 1.0), thing, t)
            p.restore()

    def _shaded(self, color: QColor, by: int) -> QColor:
        key = color.rgba(), by
        found = self._shades.get(key)
        if found is None:
            found = self._shades[key] = color.darker(103 + by)
        return found

    def _paint_devices(self, p: QPainter) -> None:
        """Always in sight, over everything: where the Wi-Fi comes from."""
        t = self.tokens
        for device in self.floor.devices:
            foot, head = self._at(*device.at, 0), self._at(*device.at, 1500)
            p.setPen(QPen(QColor(t.text), 1.4))
            p.drawLine(foot, head)
            view = View(device.at[0] - head.x(), device.at[1] - head.y(), 1.0)
            drawing.paint_device(p, view, device, t, held=True)


class ModelDialog(QDialog):
    def __init__(self, plan: FloorPlan, floor_id: str, heat: HeatPicture | None, tokens: Tokens,
                 parent: QWidget | None = None) -> None:  # fmt: skip
        super().__init__(parent)
        self.plan, self.heat, self.start = plan, heat, floor_id
        self.setWindowTitle(tr("A casa em 3D"))
        within_screen(self, 1080, 760)
        self.view = ModelView(tokens)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.view, 1)
        line = QHBoxLayout()
        line.setContentsMargins(16, 12, 16, 12)
        line.setSpacing(14)
        if len(plan.floors) > 1:
            floors = Segments(tokens, tr("Andares"), [
                (f.id, names.floor_name(f, i), "") for i, f in enumerate(plan.floors)
            ], floor_id)  # fmt: skip
            floors.chosen.connect(self._show)
            line.addWidget(floors)
        whole = QCheckBox(tr("Paredes inteiras"))
        whole.toggled.connect(self.view.set_whole)
        inside = QCheckBox(tr("Móveis"))
        inside.setChecked(True)
        inside.toggled.connect(self.view.set_furnished)
        self.colors = QCheckBox(tr("Cores do sinal"))
        show_if(self.colors, heat is not None)
        self.colors.setChecked(heat is not None)
        self.colors.toggled.connect(lambda _: self._show(self.view.floor.id))
        spin = QCheckBox(tr("Girar sozinha"))
        spin.toggled.connect(self.view.spin)
        for each in (whole, inside, self.colors, spin):
            line.addWidget(each)
        line.addStretch(1)
        line.addWidget(label(tr("Arraste para girar. A roda aproxima."), "small", wrap=False))
        line.addWidget(button(tr("Salvar imagem"), icon_name="download", tokens=tokens,
                              on_click=self._save))  # fmt: skip
        body.addLayout(line)
        self._show(floor_id)

    def _show(self, floor_id: str) -> None:
        heat = self.heat if self.colors.isChecked() and floor_id == self.start else None
        self.view.show_floor(self.plan.floor(floor_id), heat)

    def _save(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Salvar como imagem"),
                                              tr("casa-em-3d") + ".png",
                                              tr("Imagem PNG (*.png)"))  # fmt: skip
        if path:
            self.view.picture().save(path if path.lower().endswith(".png") else f"{path}.png")


__all__ = ["ModelDialog", "ModelView"]
