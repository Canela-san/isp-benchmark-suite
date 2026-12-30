"""The plan and the map away from the app: a picture, a drawing in SVG, and a PDF to scale. The same
code as the screen draws them, always on light paper. The picture that was drawn over never goes
along: it may have an address on it."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QMarginsF,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QApplication

from ispbench import textfmt
from ispbench.domain import FloorPlan
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.floorplan import bounds
from ispbench.gui.plan import labels, showing
from ispbench.gui.plan.canvas import MapLayer, PlanCanvas
from ispbench.gui.plan.draft import Draft
from ispbench.gui.plan.drawing import length_text
from ispbench.gui.plan.map_panel import HeatLegend
from ispbench.gui.plan.showing import Showing
from ispbench.gui.plan.view import View, around
from ispbench.gui.theme import LIGHT, Tokens
from ispbench.i18n import tr

EDGE = 28.0
AROUND = 18.0
"""Around the walls."""
LONGEST = 1000.0
"""The bigger side of the home, in a picture."""
SCALES = (50, 75, 100, 150, 200)
PX_PER_MM = 96 / 25.4
"""Letters have the size of a screen of 96 dots per inch: on paper they come out the same."""
PAPERS = (QPageSize.PageSizeId.A4, QPageSize.PageSizeId.A3)
MARGIN_MM = 12.0
HEAD_PX, FOOT_PX = 56.0, 58.0


@dataclass(slots=True)
class Figure:
    """A floor as it goes out."""

    plan: FloorPlan
    floor: str
    title: str
    about: str = ""
    """What the colors are, of which connection and of when."""
    showing: Showing = field(default_factory=lambda: showing.level("usual"))
    layer: MapLayer = field(default_factory=MapLayer)
    legend: HeatLegend | None = None
    tokens: Tokens = LIGHT

    @property
    def box(self) -> tuple[int, int, int, int] | None:
        floor = self.plan.floor(self.floor)
        return bounds(floor, shapes.reach_of(floor))

    def sheet(self) -> PlanCanvas:
        """The board of the app, without a window."""
        canvas = PlanCanvas(self.tokens, live=False)
        canvas.setFont(QApplication.font())
        draft = Draft(self.plan)
        draft.floor_id = self.floor
        canvas.set_draft(draft)
        canvas.set_showing(self.showing.with_(showing.GRID, False).with_(showing.HINTS, False))
        canvas.set_map(replace(self.layer, stops=[], done=0))
        return canvas

    # --- the pieces -----------------------------------------------------------------------------

    def words(self, painter: QPainter, text: str, at: QRectF, *, size: int = 13, weight: int = 400,
              muted: bool = False, right: bool = False) -> None:  # fmt: skip
        t = self.tokens
        painter.setFont(labels.font(QApplication.font(), size, weight))
        painter.setPen(QColor(t.text_muted if muted else t.text))
        side = Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft
        painter.drawText(at, side | Qt.AlignmentFlag.AlignVCenter, text)

    def head(self, painter: QPainter, width: float) -> None:
        self.words(painter, self.title, QRectF(0, 0, width, 28), size=22, weight=700)
        self.words(painter, self.about, QRectF(0, 28, width, 20), muted=True)

    def foot(self, painter: QPainter, width: float) -> None:
        if self.legend is not None:
            painter.save()
            self.legend.draw(painter, min(280.0, width * 0.5), QApplication.font())
            painter.restore()
        made = tr("ISP Bench, {when}").format(
            when=textfmt.when(datetime.now().astimezone(), year=True)
        )
        self.words(painter, made, QRectF(0, 12, width, 18), size=12, muted=True, right=True)

    @property
    def foot_high(self) -> float:
        return 34.0 if self.legend is None else max(34.0, self.legend.sizeHint().height())


def _hints(painter: QPainter) -> None:
    painter.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
        | QPainter.RenderHint.SmoothPixmapTransform
    )  # fmt: skip


def _measures(figure: Figure) -> tuple[QSize, View, QRectF]:
    """The size of the picture, how close the home is, and where in it."""
    box = figure.box or (0, 0, 8000, 6000)
    wide, high = max(1, box[2] - box[0]), max(1, box[3] - box[1])
    scale = min(LONGEST / max(wide, high), 0.2)
    room = QRectF(EDGE, EDGE + HEAD_PX, max(wide * scale + 2 * AROUND, 480), high * scale
                  + 2 * AROUND)  # fmt: skip
    view = around(box, room.adjusted(AROUND, AROUND, -AROUND, -AROUND), most=1.0)
    size = QSize(math.ceil(room.width() + 2 * EDGE),
                 math.ceil(room.bottom() + 10 + figure.foot_high + EDGE))  # fmt: skip
    return size, view, room


def _paint(painter: QPainter, figure: Figure, size: QSize, view: View, room: QRectF) -> None:
    inside = size.width() - 2 * EDGE
    canvas = figure.sheet()
    canvas.resize(size)
    painter.save()
    painter.translate(EDGE, EDGE - 6)
    figure.head(painter, inside)
    painter.restore()
    canvas.paint_plan(painter, view, room)
    painter.save()
    painter.translate(EDGE, room.bottom() + 10)
    figure.foot(painter, inside)
    painter.restore()
    canvas.deleteLater()


def picture(figure: Figure, *, clear: bool = False, ratio: float = 2.0) -> QImage:
    """``clear``: with nothing behind it, to put over something else."""
    size, view, room = _measures(figure)
    kind = QImage.Format.Format_ARGB32_Premultiplied if clear else QImage.Format.Format_RGB32
    image = QImage(size * ratio, kind)
    image.setDevicePixelRatio(ratio)
    image.fill(QColor(0, 0, 0, 0) if clear else QColor(figure.tokens.surface))
    painter = QPainter(image)
    _hints(painter)
    _paint(painter, figure, size, view, room)
    painter.end()
    return image


def png(image: QImage) -> bytes:
    held = QByteArray()
    buffer = QBuffer(held)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")  # type: ignore[call-overload]
    buffer.close()
    return bytes(held.data())


def svg(figure: Figure) -> bytes:
    size, view, room = _measures(figure)
    held = QByteArray()
    buffer = QBuffer(held)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    generator = QSvgGenerator()
    generator.setOutputDevice(buffer)
    generator.setSize(size)
    generator.setViewBox(QRect(0, 0, size.width(), size.height()))
    generator.setTitle(figure.title)
    generator.setDescription(figure.about)
    painter = QPainter(generator)
    _hints(painter)
    painter.fillRect(QRect(0, 0, size.width(), size.height()), QColor(figure.tokens.surface))
    _paint(painter, figure, size, view, room)
    painter.end()
    buffer.close()
    return bytes(held.data())


# --- paper ----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Paper:
    """A sheet where the home fits at a scale."""

    scale: int
    size: QPageSize.PageSizeId
    landscape: bool

    @property
    def name(self) -> str:
        paper = "A4" if self.size == QPageSize.PageSizeId.A4 else "A3"
        way = tr("deitado") if self.landscape else tr("em pé")
        return tr("1:{scale} em {paper} {way}").format(scale=self.scale, paper=paper, way=way)


def papers(figures: Sequence[Figure]) -> list[Paper]:
    """Every scale at which all the floors fit, each on the smallest sheet."""
    boxes = [b for f in figures if (b := f.box) is not None]
    if not boxes:
        return []
    wide = max(b[2] - b[0] for b in boxes)
    high = max(b[3] - b[1] for b in boxes)
    around_mm = 2 * AROUND / PX_PER_MM
    found = []
    for scale in SCALES:
        for size in PAPERS:
            whole = QPageSize(size).size(QPageSize.Unit.Millimeter)
            fits = None
            for landscape in (False, True):
                across, down = whole.width(), whole.height()
                if landscape:
                    across, down = down, across
                room_w = across - 2 * MARGIN_MM - around_mm
                room_h = down - 2 * MARGIN_MM - around_mm - (HEAD_PX + FOOT_PX) / PX_PER_MM
                if wide / scale <= room_w and high / scale <= room_h:
                    fits = Paper(scale, size, landscape)
                    break
            if fits is not None:
                found.append(fits)
                break
    return found


def write_pdf(figures: Sequence[Figure], path: Path, paper: Paper) -> None:
    """A page for each floor. A meter of the home is the same everywhere on it, and a ruler on the
    page says how much, so a print that shrank it is noticed."""
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(paper.size))
    if paper.landscape:
        writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    margin = MARGIN_MM
    writer.setPageMargins(QMarginsF(margin, margin, margin, margin), QPageLayout.Unit.Millimeter)
    writer.setResolution(600)
    writer.setTitle(figures[0].title if figures else "ISP Bench")
    writer.setCreator("ISP Bench")
    painter = QPainter(writer)
    if not painter.isActive():
        raise OSError(tr("Não deu para escrever em {path}").format(path=path))
    _hints(painter)
    dots = writer.resolution() / 96
    painter.scale(dots, dots)
    width, height = writer.width() / dots, writer.height() / dots
    for index, figure in enumerate(figures):
        if index:
            writer.newPage()
        room = QRectF(0, HEAD_PX, width, height - HEAD_PX - FOOT_PX)
        box = figure.box or (0, 0, 0, 0)
        scale = PX_PER_MM / paper.scale
        middle = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        view = View(middle[0] - room.center().x() / scale, middle[1] - room.center().y() / scale,
                    scale)  # fmt: skip
        canvas = figure.sheet()
        canvas.resize(math.ceil(width), math.ceil(height))
        figure.head(painter, width)
        painter.save()
        canvas.paint_plan(painter, view, room)
        painter.restore()
        painter.save()
        painter.translate(0, height - FOOT_PX + 14)
        figure.foot(painter, width)
        painter.restore()
        _ruler(painter, figure, paper, width, height)
        canvas.deleteLater()
    painter.end()


def _ruler(painter: QPainter, figure: Figure, paper: Paper, width: float, height: float) -> None:
    """One meter, or more, drawn at the scale of the page."""
    meters = 1 if paper.scale <= 75 else 2
    long = meters * 1000 * PX_PER_MM / paper.scale
    right, y = width, height - 8
    painter.setPen(QPen(QColor(figure.tokens.text), 1.4))
    painter.drawLine(QPointF(right - long, y), QPointF(right, y))
    for x in (right - long, right):
        painter.drawLine(QPointF(x, y - 4), QPointF(x, y + 4))
    text = f"1:{paper.scale}   {length_text(meters * 1000)}"
    figure.words(painter, text, QRectF(right - long - 200, y - 9, 192, 18), size=12, weight=600,
                 right=True)  # fmt: skip


__all__ = ["Figure", "Paper", "papers", "picture", "png", "svg", "write_pdf"]
