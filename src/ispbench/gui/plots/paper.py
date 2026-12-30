"""The analysis away from the app: a picture of a chart or of the whole panel, a PDF and a web page,
drawn by the same code as the screen. Each one says which filters were on and how many runs are in
it: a picture travels alone (docs/plano/12, 12.10, rule 7)."""

from __future__ import annotations

import html
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QMarginsF,
    QRect,
    QRectF,
    QSize,
    QSizeF,
    Qt,
)
from PySide6.QtGui import (
    QFont,
    QFontMetricsF,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
)  # fmt: skip
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QApplication

from ispbench import textfmt
from ispbench.analysis.compare import DEFAULT_METRICS, Outcome, sample
from ispbench.explore import metrics
from ispbench.explore.answer import Answer
from ispbench.explore.maker import ChartAnswer
from ispbench.gui import icons, palette
from ispbench.gui.plots import plot_for
from ispbench.gui.plots.base import CENTER, LEFT, RIGHT, Look, Plot
from ispbench.gui.theme import LIGHT, Tokens
from ispbench.i18n import language, tr

EDGE = 24.0
GAP = 20.0
PART = 250.0
"""The least width of one of several charts of the same card."""
WRAP = int(Qt.TextFlag.TextWordWrap)


@dataclass(slots=True)
class Sheet:
    """Draws the pieces of one answer, telling how tall each is."""

    answer: Answer
    tokens: Tokens
    font: QFont

    @classmethod
    def of(cls, answer: Answer, tokens: Tokens = LIGHT) -> Sheet:
        return cls(answer, tokens, QApplication.font())

    @property
    def colors(self) -> list[str]:
        return [palette.shade(self.tokens, s.color) for s in self.answer.sides]

    def _face(self, size: int, weight: int) -> QFont:
        font = QFont(self.font)
        font.setPixelSize(size)
        font.setWeight(QFont.Weight(weight))
        return font

    def words(self, painter: QPainter | None, text: str, x: float, y: float, width: float, *,
              size: int = 13, weight: int = 400, color: str = "") -> float:  # fmt: skip
        """Text over as many lines as it needs. Returns how tall it is."""
        if not text:
            return 0.0
        font = self._face(size, weight)
        flags = WRAP | int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop)
        space = QRect(round(x), round(y), round(width), 10_000)
        high = QFontMetricsF(font).boundingRect(QRectF(space), flags, text).height()
        if painter is not None:
            painter.setFont(font)
            painter.setPen(Look(painter, self.tokens, font, ()).ink(color or self.tokens.text))
            painter.drawText(QRectF(x, y, width, high + 4), flags, text)
        return high

    def _plots(self, chart: ChartAnswer) -> list[Plot]:
        found = []
        for part in chart.parts:
            plot = plot_for(self.tokens, part.data, chart.view, self.colors, chart.scale)
            plot.compact = len(chart.parts) > 1
            plot.setFont(self.font)
            found.append(plot)
        return found

    def card(self, painter: QPainter | None, chart: ChartAnswer, x: float, y: float, width: float,
             *, frame: bool = True) -> float:  # fmt: skip
        """A chart with its title, what it shows and its notes; without a painter, only how tall."""
        t, pad = self.tokens, 18.0 if frame else 0.0
        inside, top = width - 2 * pad, y + pad
        if painter is not None and frame:
            high = self.card(None, chart, x, y, width)
            look = Look(painter, t, self.font, ())
            painter.setPen(look.ink(t.border))
            painter.setBrush(look.ink(t.surface))
            painter.drawRoundedRect(QRectF(x, y, width, high), 12, 12)
        left = x + pad
        top += self.words(painter, chart.title, left, top, inside, size=16, weight=600) + 4
        said = chart.finding or chart.empty or chart.question
        top += self.words(painter, said, left, top, inside, color=t.text_muted) + 12
        plots = self._plots(chart)
        columns = 1 if len(plots) < 2 else max(1, min(3, int((inside + GAP) // (PART + GAP))))
        if len(plots) > 1 and len(self.answer.sides) > 1 and painter is not None:
            painter.save()
            painter.translate(left, top)
            look = Look(painter, t, self.font, self.colors)
            used = look.legend([(s.name, i) for i, s in enumerate(self.answer.sides)], 0, inside)
            painter.restore()
            top += used
        elif len(plots) > 1 and len(self.answer.sides) > 1:
            top += self._legend_high(inside)
        wide = (inside - GAP * (columns - 1)) / columns
        for start in range(0, len(plots), columns):
            line = plots[start : start + columns]
            high = max(p.height_at(round(wide)) for p in line)
            for place, plot in enumerate(line):
                name = chart.parts[start + place].name
                head = 18.0 if name else 0.0
                if painter is not None:
                    px = left + place * (wide + GAP)
                    self.words(painter, name, px, top, wide, size=12, weight=600)
                    painter.save()
                    painter.translate(px, top + head)
                    plot.draw(Look(painter, t, self.font, self.colors), wide,
                              plot.height_at(round(wide)))  # fmt: skip
                    painter.restore()
            top += high + 10 + (18 if chart.parts[start].name else 0)
        for note in chart.notes():
            top += self.words(painter, note, left, top, inside, size=12, color=t.text_muted) + 4
        for plot in plots:
            plot.deleteLater()
        return top + pad - y

    def _legend_high(self, width: float) -> float:
        x, lines = 0.0, 1
        metrics_ = QFontMetricsF(self._face(12, 500))
        for side in self.answer.sides:
            wide = min(metrics_.horizontalAdvance(side.name), width - 18)
            if x and x + 18 + wide > width:
                x, lines = 0.0, lines + 1
            x += wide + 36
        return 18.0 * lines + 6

    def head(self, painter: QPainter | None, y: float, width: float) -> float:
        """The name of the panel, the conclusion and what to know about it."""
        t, answer, top = self.tokens, self.answer, y
        top += self.words(painter, answer.board.name or tr("Análise"), 0, top, width, size=26,
                          weight=700) + 4  # fmt: skip
        top += self.words(painter, answer.trail, 0, top, width, color=t.text_muted) + 14
        if answer.board.note:
            top += self.words(painter, answer.board.note, 0, top, width, size=14) + 14
        if answer.headline:
            top += self.words(painter, answer.headline, 0, top, width, size=18, weight=600) + 4
            top += self.words(painter, answer.detail, 0, top, width, color=t.text_muted) + 8
        for notice in answer.notices:
            top += self.words(painter, notice.text, 0, top, width, color=t.text_muted) + 4
        if answer.left_out:
            text = tr("Ficaram fora da comparação: {what}.").format(what="; ".join(answer.left_out))
            top += self.words(painter, text, 0, top, width, color=t.text_muted) + 4
        return top + 10 - y

    def foot(self, painter: QPainter, y: float, width: float, text: str = "") -> None:
        look = Look(painter, self.tokens, self.font, ())
        when = datetime.now().astimezone()
        made = tr("ISP Bench, {when}").format(when=textfmt.when(when, year=True))
        look.text(QRectF(0, y, width * 0.75, 18), text or self.answer.trail, LEFT)
        look.text(QRectF(width * 0.6, y, width * 0.4, 18), made, RIGHT)

    # --- the whole panel ------------------------------------------------------------------------

    def lines(self, width: float, columns: int) -> list[list[tuple[ChartAnswer, float, float]]]:
        """The charts side by side: ``(chart, x, width)`` of each line."""
        wide = (width - GAP * (columns - 1)) / columns
        found: list[list[tuple[ChartAnswer, float, float]]] = [[]]
        for chart in self.answer.charts:
            alone = chart.view.wide or len(chart.parts) > 1 or columns == 1
            if found[-1] and (alone or len(found[-1]) == columns or found[-1][0][2] == width):
                found.append([])
            if alone:
                found[-1].append((chart, 0.0, width))
            else:
                found[-1].append((chart, len(found[-1]) * (wide + GAP), wide))
        return [line for line in found if line]


def _painter(device: QImage | QSvgGenerator | QPdfWriter) -> QPainter:
    painter = QPainter(device)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    return painter


def _blank(width: float, height: float, tokens: Tokens, ratio: float, *, card: bool) -> QImage:
    image = QImage(QSize(round(width * ratio), round(height * ratio)), QImage.Format.Format_RGB32)
    image.setDevicePixelRatio(ratio)
    image.fill(tokens.surface if card else tokens.background)
    return image


def chart_picture(answer: Answer, chart: ChartAnswer, tokens: Tokens = LIGHT, *,
                  width: float = 960, ratio: float = 2.0) -> QImage:  # fmt: skip
    sheet = Sheet.of(answer, tokens)
    inside = width - 2 * EDGE
    high = sheet.card(None, chart, 0, 0, inside, frame=False)
    image = _blank(width, high + 2 * EDGE + 26, tokens, ratio, card=True)
    painter = _painter(image)
    painter.translate(EDGE, EDGE)
    sheet.card(painter, chart, 0, 0, inside, frame=False)
    sheet.foot(painter, high + 10, inside)
    painter.end()
    return image


def chart_svg(answer: Answer, chart: ChartAnswer, tokens: Tokens = LIGHT, *,
              width: float = 960, foot: bool = True) -> bytes:  # fmt: skip
    sheet = Sheet.of(answer, tokens)
    inside = width - 2 * EDGE if foot else width
    edge = EDGE if foot else 0.0
    high = sheet.card(None, chart, 0, 0, inside, frame=False)
    held = QByteArray()
    buffer = QBuffer(held)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    generator = QSvgGenerator()
    generator.setOutputDevice(buffer)
    size = QSizeF(width, high + 2 * edge + (26 if foot else 0)).toSize()
    generator.setSize(size)
    generator.setViewBox(QRect(0, 0, size.width(), size.height()))
    generator.setTitle(chart.title)
    generator.setDescription(answer.trail)
    painter = _painter(generator)
    if foot:
        painter.fillRect(QRect(0, 0, size.width(), size.height()), tokens.surface)
    painter.translate(edge, edge)
    sheet.card(painter, chart, 0, 0, inside, frame=False)
    if foot:
        sheet.foot(painter, high + 10, inside)
    painter.end()
    buffer.close()
    return bytes(held.data())


def board_picture(answer: Answer, tokens: Tokens = LIGHT, *, width: float = 1280,
                  ratio: float = 2.0) -> QImage:  # fmt: skip
    sheet = Sheet.of(answer, tokens)
    inside = width - 2 * EDGE
    head = sheet.head(None, 0, inside)
    lines = sheet.lines(inside, answer.board.columns)
    heights = [max(sheet.card(None, c, x, 0, w) for c, x, w in line) for line in lines]
    whole = head + sum(heights) + GAP * len(lines) + 2 * EDGE + 22
    ratio = min(ratio, 30_000 / whole)  # what a picture may have
    image = _blank(width, whole, tokens, ratio, card=False)
    painter = _painter(image)
    painter.translate(EDGE, EDGE)
    top = sheet.head(painter, 0, inside)
    for line, high in zip(lines, heights, strict=True):
        for chart, x, wide in line:
            sheet.card(painter, chart, x, top, wide)
        top += high + GAP
    sheet.foot(painter, top, inside)
    painter.end()
    return image


PAGE_WIDTH = 900.0
"""What a page of paper is taken to have across, so the letters come out at a size to read."""


def write_pdf(answers: Sequence[Answer], path: Path, title: str = "") -> None:
    """One panel or several, each beginning on a page of its own."""
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(14, 14, 14, 14), QPageLayout.Unit.Millimeter)
    writer.setTitle(title or (answers[0].board.name if answers else "") or "ISP Bench")
    writer.setCreator("ISP Bench")
    painter = _painter(writer)
    if not painter.isActive():
        raise OSError(tr("Não deu para escrever em {path}").format(path=path))
    scale = writer.width() / PAGE_WIDTH
    painter.scale(scale, scale)
    page_high = writer.height() / scale - 30
    number = 1

    def foot(sheet: Sheet) -> None:
        sheet.foot(painter, page_high + 10, PAGE_WIDTH)
        look = Look(painter, sheet.tokens, sheet.font, ())
        look.text(QRectF(0, page_high + 24, PAGE_WIDTH, 14), str(number), CENTER, size=10)

    for place, answer in enumerate(answers):
        sheet = Sheet.of(answer, LIGHT)
        if place:
            writer.newPage()
            number += 1
        top = sheet.head(painter, 0, PAGE_WIDTH)
        foot(sheet)
        for line in sheet.lines(PAGE_WIDTH, min(2, answer.board.columns)):
            high = max(sheet.card(None, c, x, 0, w) for c, x, w in line)
            if top + high > page_high and top > 0:
                writer.newPage()
                number += 1
                foot(sheet)
                top = 0.0
            fit = min(1.0, page_high / high)
            for chart, x, wide in line:
                painter.save()
                painter.translate(x, top)
                painter.scale(fit, fit)
                sheet.card(painter, chart, 0, 0, wide)
                painter.restore()
            top += high * fit + GAP
    painter.end()


def share_card(answer: Answer, tokens: Tokens = LIGHT) -> QImage:
    """A small picture with only the conclusion, for a message or a social network."""
    width, height = 1200.0, 630.0
    image = _blank(width, height, replace(tokens, background=tokens.sidebar), 1.0, card=False)
    painter = _painter(image)
    ink = replace(tokens, text=tokens.sidebar_text, text_muted=tokens.sidebar_muted,
                  chart_grid=tokens.sidebar_hover)  # fmt: skip
    sheet = Sheet.of(answer, ink)
    painter.translate(60, 52)
    icons.app_icon().paint(painter, QRect(0, 0, 44, 44))
    sheet.words(painter, "ispbench", 58, 5, 400, size=28, weight=600)
    inside = width - 120
    top = 84.0
    top += sheet.words(painter, answer.headline or answer.board.name, 0, top, inside, size=32,
                       weight=700)  # fmt: skip
    top = max(top + 30, 232.0)
    look = Look(painter, ink, sheet.font, [palette.shade(tokens, s.color) for s in answer.sides])
    sides = answer.sides[:3]
    names = 250.0
    wide = (inside - names) / max(1, len(sides))
    for place, side in enumerate(sides):
        x = names + place * wide
        look.key(x, top + 10, place, line=False)
        look.text(QRectF(x + 20, top, wide - 30, 22), side.name, size=18, weight=600,
                  color=ink.text)  # fmt: skip
    top += 38
    shown = [m for m in ("download_mbps", "upload_mbps", "latency_ms", "loss_pct")
             if m in DEFAULT_METRICS]  # fmt: skip
    results = answer.comparisons[0].metrics if len(sides) == 2 and answer.comparisons else ()
    won = {m.metric: m.outcome for m in results}
    for key in shown:
        metric = metrics.named(key)
        look.pen(ink.chart_grid)
        painter.drawLine(0, round(top), round(inside), round(top))
        look.text(QRectF(0, top, names, 58), metric.title, size=20, color=ink.text)
        for place, side in enumerate(sides):
            value = textfmt.unit(sample(side.points(key), key).value, metric.unit)
            better = {Outcome.A_BETTER: 0, Outcome.B_BETTER: 1}.get(won.get(key, Outcome.SAME))
            x = names + place * wide
            if better == place:
                look.fill(tokens.accent)
                painter.drawRoundedRect(
                    QRectF(x - 4, top + 10, look.width_of(value, 24, 700) + 28, 38), 10, 10
                )
            look.text(QRectF(x + 10, top, wide - 20, 58), value, size=24, weight=700,
                      color=tokens.accent_text if better == place else ink.text)  # fmt: skip
        top += 58
    sheet.foot(painter, height - 104 - 16, inside, answer.detail)
    painter.end()
    return image


STYLE = """
body{margin:0;background:#F6F7F9;color:#18223A;font:15px/1.5 "Instrument Sans",system-ui,sans-serif}
main{max-width:1080px;margin:0 auto;padding:32px 20px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:26px;margin:48px 0 4px}
.muted{color:#4A5468}.lead{font-size:19px;font-weight:600;margin:16px 0 4px}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:18px;margin-top:20px}
figure{margin:0;padding:18px;background:#fff;border:1px solid #E1E5EC;border-radius:14px}
figure{min-width:0}figure.wide{grid-column:1/-1}figure svg{width:100%;height:auto;display:block}
details{margin-top:8px}summary{cursor:pointer;color:#0072B2;font-weight:600}
.scroll{overflow-x:auto;max-height:420px}
table{border-collapse:collapse;font-size:13px;margin-top:8px}
th,td{text-align:left;padding:4px 12px 4px 0;border-bottom:1px solid #E1E5EC;white-space:nowrap}
@media(max-width:520px){.charts{grid-template-columns:1fr}}
@media print{body{background:#fff}details{display:none}figure{break-inside:avoid}}
"""


def _svg_inline(data: bytes) -> str:
    text = data.decode("utf-8")
    return text[text.index("<svg") :]


def page(answers: Sequence[Answer], title: str = "") -> str:
    """One file that opens in any browser, with the drawings and their tables inside."""
    said = html.escape
    parts = []
    for place, answer in enumerate(answers):
        level = "h1" if place == 0 and not title else "h2"
        name = answer.board.name or tr("Análise")
        parts.append(f"<section><{level}>{said(name)}</{level}>")
        parts.append(f"<p class=muted>{said(answer.trail)}</p>")
        if answer.board.note:
            parts.append(f"<p>{said(answer.board.note)}</p>")
        if answer.headline:
            parts.append(f"<p class=lead>{said(answer.headline)}</p>")
            parts.append(f"<p class=muted>{said(answer.detail)}</p>")
        parts += [f"<p class=muted>{said(n.text)}</p>" for n in answer.notices]
        if answer.left_out:
            text = tr("Ficaram fora da comparação: {what}.").format(what="; ".join(answer.left_out))
            parts.append(f"<p class=muted>{said(text)}</p>")
        parts.append("<div class=charts>")
        for chart in answer.charts:
            wide = chart.view.wide or len(chart.parts) > 1
            drawn = _svg_inline(
                chart_svg(answer, chart, LIGHT, width=1000 if wide else 480, foot=False)
            )
            parts.append(f"<figure{' class=wide' if wide else ''}>{drawn}")
            head, body = chart.rows()
            if body:
                heads = "".join(f"<th>{said(h)}</th>" for h in head)
                lines = "".join(
                    "<tr>" + "".join(f"<td>{said(c)}</td>" for c in line) + "</tr>"
                    for line in body[:2000]
                )
                parts.append(
                    f"<details><summary>{said(tr('Ver como tabela'))}</summary><div class=scroll>"
                    f"<table><tr>{heads}</tr>{lines}</table></div></details>"
                )
            parts.append("</figure>")
        parts.append("</div></section>")
    name = title or (answers[0].board.name if answers else "") or "ISP Bench"
    top = f"<h1>{said(title)}</h1>" if title else ""
    made = tr("ISP Bench, {when}").format(when=textfmt.when(datetime.now().astimezone(), year=True))
    return (
        f"<!DOCTYPE html><html lang='{language().replace('_', '-')}'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{said(name)}</title><style>{STYLE}</style></head><body><main>{top}"
        f"{''.join(parts)}<p class=muted>{said(made)}</p></main></body></html>"
    )


__all__ = [
    "Sheet",
    "board_picture",
    "chart_picture",
    "chart_svg",
    "page",
    "share_card",
    "write_pdf",
]
