"""The picture under the drawing: brought in without what a photo carries hidden (where it was
taken, with which phone), brought to its real size with two points, and straightened."""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import (
    QColor,
    QImage,
    QImageReader,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygonF,
    QTransform,
)

from ispbench.domain.backdrop import MAX_BYTES, Placing
from ispbench.domain.plan_measures import read_length
from ispbench.gui.plan import drawing
from ispbench.gui.plan.canvas import PlanCanvas, Tool
from ispbench.gui.plan.drawing import length_text
from ispbench.i18n import tr

MOST_SIDE = 4000
"""In pixels: enough to read the smallest number of a plan, and light to draw."""
KINDS = ("png", "jpg", "jpeg", "webp", "bmp")


def unreadable() -> list[str]:
    """The kinds this Qt cannot open: each one is a file of its own, that may miss a package."""
    known = {bytes(f.data()).decode("ascii") for f in QImageReader.supportedImageFormats()}
    return [kind for kind in KINDS if kind not in known]


class PictureError(ValueError):
    """What to say to the person."""


def read_picture(path: Path) -> QImage:
    """Only an image, whatever the name of the file says."""
    try:
        if path.stat().st_size > 4 * MAX_BYTES:
            raise PictureError(tr("Esta imagem é grande demais."))
    except OSError as exc:
        raise PictureError(str(exc)) from exc
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)  # a photo taken with the phone on its side
    reader.setDecideFormatFromContent(True)
    if bytes(reader.format().data()).decode("ascii", "ignore") not in KINDS:
        raise PictureError(tr("Não deu para abrir como imagem. Use PNG, JPG ou WebP."))
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > MOST_SIDE:
        reader.setScaledSize(size.scaled(MOST_SIDE, MOST_SIDE, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise PictureError(tr("Não deu para abrir como imagem. Use PNG, JPG ou WebP."))
    return image


def packed(image: QImage) -> bytes:
    """Only the pixels: nothing of what the file said about where and when it was made."""
    size = image.size()
    if max(size.width(), size.height()) > MOST_SIDE:
        size = size.scaled(MOST_SIDE, MOST_SIDE, Qt.AspectRatioMode.KeepAspectRatio)
    clear = image.hasAlphaChannel()
    # On a new image: converting or cleaning the one of the file takes its hidden words along.
    plain = QImage(size, QImage.Format.Format_ARGB32 if clear else QImage.Format.Format_RGB32)
    plain.fill(Qt.GlobalColor.transparent if clear else Qt.GlobalColor.white)
    painter = QPainter(plain)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(QRect(QPoint(0, 0), size), image)
    painter.end()
    best = b""
    for kind, quality in (("PNG", -1), ("JPG", 88)):
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        plain.save(buffer, kind, quality)  # type: ignore[call-overload]
        buffer.close()
        found = bytes(data.data())
        if found and (not best or (len(found) < len(best) and not clear)):
            best = found
    if not best or len(best) > MAX_BYTES:
        raise PictureError(tr("Esta imagem é grande demais."))
    return best


def placed_for(image: QImage, wide_mm: float, center: tuple[float, float]) -> Placing:
    """As wide as the home, in its middle: close enough to be moved from there."""
    scale = max(0.05, min(500.0, wide_mm / max(1, image.width())))
    return Placing(x=center[0], y=center[1], scale=scale)


def straightened(image: QImage, corners: list[QPointF]) -> QImage:
    """The part between four corners marked on a crooked photo, as if taken from the front."""
    a, b, c, d = corners

    def far(p: QPointF, q: QPointF) -> float:
        return math.hypot(q.x() - p.x(), q.y() - p.y())

    wide, high = (far(a, b) + far(d, c)) / 2, (far(a, d) + far(b, c)) / 2
    target = QPolygonF([QPointF(0, 0), QPointF(wide, 0), QPointF(wide, high), QPointF(0, high)])
    change: Any = QTransform.quadToQuad(QPolygonF(corners), target)
    if change is None or wide < 20 or high < 20:
        raise PictureError(tr("Marque os quatro cantos em volta da planta."))
    made = QImage(round(wide), round(high), QImage.Format.Format_RGB32)
    made.fill(QColor("white"))
    painter = QPainter(made)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.setTransform(change)
    painter.drawImage(0, 0, image)
    painter.end()
    return made


def in_order(points: list[QPointF]) -> list[QPointF]:
    """The four corners clockwise from the top left, however they were marked."""
    middle = QPointF(sum(p.x() for p in points) / 4, sum(p.y() for p in points) / 4)
    around = sorted(points, key=lambda p: math.atan2(p.y() - middle.y(), p.x() - middle.x()))
    first = min(range(4), key=lambda i: around[i].x() + around[i].y())
    return around[first:] + around[:first]


class PictureTool(Tool):
    """Pulls the picture, while it is not locked."""

    cursor = Qt.CursorShape.SizeAllCursor

    def __init__(self, canvas: PlanCanvas, moved: Callable[[Placing], object]) -> None:
        super().__init__(canvas)
        self.moved = moved
        self.last: tuple[float, float] | None = None

    def press(self, at: tuple[float, float], event: QMouseEvent) -> None:
        self.last = at

    def move(self, at: tuple[float, float], event: QMouseEvent) -> None:
        if self.last is None or self.canvas.backdrop is None:
            return
        image, placing = self.canvas.backdrop
        dx, dy = at[0] - self.last[0], at[1] - self.last[1]
        self.last = at
        from dataclasses import replace

        self.canvas.set_backdrop(image, replace(placing, x=placing.x + dx, y=placing.y + dy))

    def release(self, at: tuple[float, float], event: QMouseEvent) -> None:
        self.last = None
        if self.canvas.backdrop is not None:
            self.moved(self.canvas.backdrop[1])


class ScaleTool(Tool):
    """Two points on the picture and how far one is from the other in the real home."""

    def __init__(self, canvas: PlanCanvas, done: Callable[[Placing], object]) -> None:
        super().__init__(canvas)
        self.done = done
        self.points: list[tuple[float, float]] = []

    def start(self) -> None:
        self.points = []

    def press(self, at: tuple[float, float], event: QMouseEvent) -> None:
        self.points = [at] if len(self.points) == 2 else [*self.points, at]
        if len(self.points) == 2:
            a, b = (self.canvas.view.to_screen(p) for p in self.points)
            self.canvas.naming.ask(
                tr("Quanto isto mede de verdade? Ex.: 9,50"), (a + b) / 2, self._given, most=20
            )

    def _given(self, text: str) -> None:
        size = read_length(text)
        if size is None or self.canvas.backdrop is None or len(self.points) < 2:
            self.points = []
            self.canvas.update()
            return
        _, placing = self.canvas.backdrop
        a, b = self.points
        self.points = []
        self.done(placing.rescaled(a, b, size))

    def escape(self) -> bool:
        busy, self.points = bool(self.points), []
        return busy

    def paint(self, painter: QPainter) -> None:
        view, t = self.canvas.view, self.canvas.tokens
        points = list(self.points)
        if len(points) == 1 and self.canvas.pointer is not None:
            points.append(self.canvas.pointer)
        if len(points) == 2:
            drawing.paint_dimension(painter, view, points[0], points[1], 0, t.info, width=2.4)
            size = math.dist(points[0], points[1])
            self.canvas.setToolTip("" if len(self.points) == 2 else length_text(size))


class CornersTool(Tool):
    """The four corners of a plan photographed from the side."""

    def __init__(self, canvas: PlanCanvas, done: Callable[[list[QPointF]], object]) -> None:
        super().__init__(canvas)
        self.done = done
        self.points: list[tuple[float, float]] = []

    def start(self) -> None:
        self.points = []

    def press(self, at: tuple[float, float], event: QMouseEvent) -> None:
        self.points.append(at)
        if len(self.points) < 4 or self.canvas.backdrop is None:
            return
        image, placing = self.canvas.backdrop
        back, ok = drawing.backdrop_transform(self.canvas.view, image, placing).inverted()
        points = [back.map(self.canvas.view.to_screen(p)) for p in self.points] if ok else []
        self.points = []
        if points:
            self.done(in_order(points))

    def escape(self) -> bool:
        busy, self.points = bool(self.points), []
        return busy

    def paint(self, painter: QPainter) -> None:
        view, t = self.canvas.view, self.canvas.tokens
        marked = [view.to_screen(p) for p in self.points]
        if self.canvas.pointer is not None and marked:
            marked.append(view.to_screen(self.canvas.pointer))
        painter.setPen(QPen(QColor(t.info), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(marked))
        painter.setBrush(QColor(t.surface))
        for at in marked[: len(self.points)]:
            painter.drawEllipse(at, 5.5, 5.5)


__all__ = [
    "CornersTool", "PictureError", "PictureTool", "ScaleTool", "packed", "placed_for",
    "read_picture", "straightened",
]  # fmt: skip
