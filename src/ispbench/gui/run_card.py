"""One result to send to somebody: in words, or as a picture. Neither says the name of the home nor
the room: a picture goes further than who it was sent to."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from ispbench import textfmt
from ispbench.analysis.stability import stability, word
from ispbench.domain import Scenario
from ispbench.environment import connection_of
from ispbench.gui import icons
from ispbench.gui.charts import DotField
from ispbench.gui.theme import LIGHT
from ispbench.i18n import tr
from ispbench.services import Measured, plan_share

WIDTH, HEIGHT = 1200, 630
EDGE = 64.0
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def _whose(scenario: Scenario | None) -> str:
    """The ISP; without it, what every internet is."""
    return (scenario.isp_name if scenario else None) or tr("Minha internet")


def _what(item: Measured, scenario: Scenario | None) -> str:
    parts = []
    if scenario and scenario.plan_down_mbps:
        parts.append(tr("plano de {speed}").format(speed=textfmt.mbps(scenario.plan_down_mbps)))
    if (kind := connection_of(item.run)) is not None:
        parts.append(kind.name)
    return " · ".join(parts)


def _numbers(item: Measured) -> list[tuple[str, str]]:
    m = item.metrics
    steady = stability(m)
    told = [
        (tr("Upload"), textfmt.mbps(m.upload_mbps) if m.upload_mbps is not None else ""),
        (tr("Latência"), textfmt.ms(m.latency_ms) if m.latency_ms is not None else ""),
        (tr("Perda"), textfmt.pct(m.loss_pct) if m.loss_pct is not None else ""),
        (tr("Estabilidade"), word(steady.score) if steady is not None else ""),
    ]
    return [(name, value) for name, value in told if value]


def run_text(item: Measured, scenario: Scenario | None) -> str:
    """For a message: what it is, the numbers, and when."""
    m = item.metrics
    lines = [" · ".join(x for x in (_whose(scenario), _what(item, scenario)) if x)]
    numbers = _numbers(item)
    if m.download_mbps is not None:
        down = textfmt.mbps(m.download_mbps)
        share = plan_share(m.download_mbps, scenario.plan_down_mbps if scenario else None)
        if share is not None:
            down += " " + tr("({pct} do plano)").format(pct=textfmt.pct(share, 0))
        numbers.insert(0, (tr("Download"), down))
    lines += [f"{name}: {value}" for name, value in numbers]
    lines.append(tr("Medido em {when} com o ISP Bench").format(
        when=textfmt.when(m.local_time, year=True)))  # fmt: skip
    return "\n".join(lines)


def _face(size: int, weight: int) -> QFont:
    font = QFont(QApplication.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight(weight))
    font.setFeature(QFont.Tag("tnum"), 1)
    if size > 60:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -size / 40)
    return font


def run_picture(item: Measured, scenario: Scenario | None) -> QImage:
    """Always with the ink of the brand, whatever the theme of the app is."""
    t, m = LIGHT, item.metrics
    image = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(t.sidebar))
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    dots = DotField(t)
    dots.resize(330, HEIGHT)
    painter.save()
    dots.render(painter, QPoint(WIDTH - 330, 0), QRegion(), QWidget.RenderFlag(0))
    painter.restore()

    def words(text: str, box: QRectF, size: int, weight: int, color: str,
              where: Qt.AlignmentFlag = LEFT) -> float:  # fmt: skip
        """How wide they came out."""
        font = _face(size, weight)
        metrics = QFontMetricsF(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, box.width())
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(box, where, text)
        return metrics.horizontalAdvance(text)

    bright, quiet = t.sidebar_text, t.sidebar_muted
    icons.app_icon().paint(painter, QRect(int(EDGE), 54, 44, 44))
    words("ispbench", QRectF(EDGE + 58, 54, 300, 44), 28, 600, bright)
    words(_whose(scenario), QRectF(EDGE, 134, 800, 48), 38, 700, bright)
    words(_what(item, scenario), QRectF(EDGE, 184, 800, 32), 22, 500, quiet)

    fast = m.download_mbps is not None
    big = textfmt.mbps(m.download_mbps) if fast else textfmt.ms(m.latency_ms)
    number, _, unit = big.partition(" ")
    wide = words(number, QRectF(EDGE - 4, 232, 800, 140), 136, 700, bright)
    words(unit, QRectF(EDGE + wide + 14, 286, 300, 74), 44, 600, quiet)
    share = plan_share(m.download_mbps, scenario.plan_down_mbps if scenario else None)
    if fast:
        caption = tr("de download")
        if share is not None:
            caption = tr("de download, {pct} do plano").format(pct=textfmt.pct(share, 0))
    else:
        caption = tr("de latência")
    words(caption, QRectF(EDGE, 376, 800, 34), 24, 500, quiet)
    if share is not None:
        bar = QRectF(EDGE, 426, 760, 10)
        for color, part in ((t.sidebar_hover, 1.0), (t.accent, min(1.0, share / 100))):
            path = QPainterPath()
            path.addRoundedRect(QRectF(bar.x(), bar.y(), max(10.0, bar.width() * part), 10), 5, 5)
            painter.fillPath(path, QColor(color))
    x = EDGE
    for name, value in _numbers(item):
        if name == tr("Latência") and not fast:
            continue  # it is the big one
        room = max(QFontMetricsF(_face(30, 700)).horizontalAdvance(value),
                   QFontMetricsF(_face(20, 500)).horizontalAdvance(name)) + 4  # fmt: skip
        words(name, QRectF(x, 462, room, 28), 20, 500, quiet)
        words(value, QRectF(x, 490, room, 40), 30, 700, bright)
        x += room + 44
    when = textfmt.when(m.local_time, year=True)
    words(when, QRectF(EDGE, HEIGHT - 66, 500, 28), 20, 500, quiet)
    painter.end()
    return image


__all__ = ["run_picture", "run_text"]
