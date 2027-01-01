"""How steady each side is: a score, a word and, under it, what the score is made of."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFont, QFontMetricsF

from ispbench import textfmt
from ispbench.analysis.stability import level, word
from ispbench.explore.data import Steady
from ispbench.gui.plots.base import Look, Plot, Spot
from ispbench.gui.theme import LEVEL_SYMBOLS, level_color
from ispbench.i18n import tr, trn

STEPS = (50, 75, 90)
"""Where one word gives place to the next."""


class SteadyPlot(Plot):
    HEAD = 26.0
    ROW = 62.0
    CELL = 98.0
    """The least width of a column."""
    SCORE = 250.0
    """The least width of the score and its bar."""
    LINE = 23.0

    @property
    def steady(self) -> Steady:
        assert isinstance(self.data, Steady)  # noqa: S101 - for the type checker
        return self.data

    # --- where things go ------------------------------------------------------------------------

    def _longest(self) -> float:
        """What the names need, with the mark before them and the space after."""
        longest = max(
            (max(self._wide(g.name, 13, 600), self._wide(self._note(g), 11))
             for g in self.steady.groups), default=0.0,
        )  # fmt: skip
        return longest + 32

    def _names(self, width: float) -> float:
        return min(max(self._longest(), 150.0), 0.24 * width)

    def _column(self) -> float:
        """As wide as the longest of what goes in the columns."""
        titles = [self._wide(title, 11, 600) + 10 for title, _ in self.steady.items]
        cells = [self._wide(c.text, 12, 600) + 25 for g in self.steady.groups for c in g.cells if c]
        return max([self.CELL, *titles, *cells])

    @staticmethod
    def _note(group: Steady.Group) -> str:
        """``245 medições, 3 ruins``."""
        text = textfmt.runs(group.runs)
        if group.unsteady:
            text = trn("{runs}, {n} ruim", "{runs}, {n} ruins", group.unsteady).format(
                runs=text, n=group.unsteady
            )
        return text

    def _wide(self, text: str, size: int, weight: int = 500) -> float:
        font = QFont(self.font())
        font.setPixelSize(size)
        font.setWeight(QFont.Weight(weight))
        return QFontMetricsF(font).horizontalAdvance(text)

    def _in_columns(self, width: float) -> bool:
        return width >= self._names(width) + self.SCORE + self._column() * len(self.steady.items)

    def _cells(self, group: Steady.Group, width: float) -> list[tuple[float, int, int]]:
        """Without room for columns: ``(x, line, which)`` of each thing, in as many lines as it
        takes."""
        found, x, line = [], 0.0, 0
        for place, cell in enumerate(group.cells):
            if cell is None:
                continue
            wide = 18 + self._wide(f"{self.steady.items[place][0]} {cell.text}", 12, 600) + 22
            if x and x + wide > width - 22:
                x, line = 0.0, line + 1
            found.append((x, line, place))
            x += wide
        return found

    def _block(self, group: Steady.Group, width: float) -> float:
        lines = max((line for _, line, _ in self._cells(group, width)), default=0) + 1
        return 54 + self.LINE * lines + 12

    def height_at(self, width: int) -> int:
        if self._in_columns(width):
            return round(self.HEAD + self.ROW * len(self.steady.groups) + 4)
        return round(sum(self._block(g, width) for g in self.steady.groups))

    # --- drawing --------------------------------------------------------------------------------

    def draw(self, look: Look, width: float, height: float) -> None:
        del height
        self._places: list[tuple[QRectF, int, int]] = []
        """``(where, side, thing)``; -1 for the score itself."""
        if self._in_columns(width):
            self._columns(look, width)
        else:
            self._stacked(look, width)

    def _columns(self, look: Look, width: float) -> None:
        steady, t = self.steady, look.t
        names = self._names(width)
        room = width - names - self._column() * len(steady.items)
        score = max(self.SCORE, min(0.30 * width, room))
        left = names + score
        wide = (width - left) / max(1, len(steady.items))
        for place, (title, _) in enumerate(steady.items):
            rect = QRectF(left + place * wide, 0, wide - 8, 18)
            look.text(rect, title, weight=600)
            self._places.append((rect, -1, place))
        for index, group in enumerate(steady.groups):
            y = self.HEAD + index * self.ROW
            look.pen(t.chart_grid)
            look.painter.drawLine(QPointF(0, y), QPointF(width, y))
            self._name(look, group, 0, y + 12, names - 10)
            self._score(look, group, index, QRectF(names, y + 8, score - 34, self.ROW - 16))
            for place, cell in enumerate(group.cells):
                rect = QRectF(left + place * wide, y, wide - 6, self.ROW)
                if cell is None:
                    look.text(rect, "—", size=12)
                    continue
                self._cell(look, cell, rect, cell.text)
                self._places.append((rect, index, place))

    def _stacked(self, look: Look, width: float) -> None:
        t, y = look.t, 0.0
        for index, group in enumerate(self.steady.groups):
            if index:
                look.pen(t.chart_grid)
                look.painter.drawLine(QPointF(0, y), QPointF(width, y))
            half = min(max(min(0.42 * width, 230.0), self._longest()), 0.55 * width)
            self._name(look, group, 0, y + 10, half - 12)
            self._score(look, group, index, QRectF(half, y + 8, width - half - 4, 40))
            for x, line, place in self._cells(group, width):
                cell = group.cells[place]
                if cell is None:
                    continue
                title = self.steady.items[place][0]
                rect = QRectF(18 + x, y + 54 + line * self.LINE, width - 18 - x, self.LINE)
                self._cell(look, cell, rect, f"{title} {cell.text}")
                rect.setWidth(18 + self._wide(f"{title} {cell.text}", 12, 600))
                self._places.append((rect, index, place))
            y += self._block(group, width)

    def _name(self, look: Look, group: Steady.Group, x: float, y: float, width: float) -> None:
        look.key(x, y + 9, group.side, line=False)
        look.text(QRectF(x + 18, y, width - 18, 18), group.name, size=13, weight=600,
                  color=look.t.text)  # fmt: skip
        look.text(QRectF(x + 18, y + 19, width - 18, 15), self._note(group))

    def _score(self, look: Look, group: Steady.Group, index: int, rect: QRectF) -> None:
        """The number, the word and the bar, which also shows how sure the number is."""
        t = look.t
        number = textfmt.unit(group.score, textfmt.SCORE)
        wide = look.width_of("100", 22, 650) + 10
        look.text(QRectF(rect.left(), rect.top(), wide, 28), number, size=22, weight=650,
                  color=t.text)  # fmt: skip
        step = level(group.score)
        look.text(QRectF(rect.left() + wide, rect.top() + 5, 16, 18), LEVEL_SYMBOLS[step],
                  size=13, weight=700, color=level_color(t, step))  # fmt: skip
        look.text(QRectF(rect.left() + wide + 17, rect.top() + 5, rect.width() - wide - 17, 18),
                  word(group.score), size=13, weight=600, color=t.text)  # fmt: skip
        track = QRectF(rect.left(), rect.top() + 33, rect.width(), 7)
        look.fill(t.surface_alt)
        look.painter.drawRoundedRect(track, 3.5, 3.5)
        look.fill(look.color(group.side))
        filled = max(7.0, track.width() * group.score / 100)
        look.painter.drawRoundedRect(QRectF(track.left(), track.top(), filled, 7), 3.5, 3.5)
        for value in STEPS:
            x = track.left() + track.width() * value / 100
            look.pen(t.surface, 1.6)
            look.painter.drawLine(QPointF(x, track.top()), QPointF(x, track.bottom()))
        if group.low is not None and group.high is not None and group.high - group.low > 1:
            y = track.bottom() + 4.5
            a, b = (track.left() + track.width() * v / 100 for v in (group.low, group.high))
            look.pen(t.text_muted, 1.6, 0.8)
            look.painter.drawLine(QPointF(a, y), QPointF(b, y))
        self._places.append((rect, index, -1))

    def _cell(self, look: Look, cell: Steady.Cell, rect: QRectF, text: str) -> None:
        step = None if cell.score is None else level(cell.score)
        symbol = LEVEL_SYMBOLS[step] if step is not None else "·"
        look.text(QRectF(rect.left(), rect.top(), 16, rect.height()), symbol, size=12, weight=700,
                  color=level_color(look.t, step))  # fmt: skip
        look.text(QRectF(rect.left() + 17, rect.top(), rect.width() - 17, rect.height()), text,
                  size=12, weight=600, color=look.t.text)  # fmt: skip

    # --- the mouse ------------------------------------------------------------------------------

    def spot_at(self, x: float, y: float) -> Spot | None:
        for rect, index, place in self._places:
            if not rect.contains(QPointF(x, y)):
                continue
            if place < 0:
                return self._about(self.steady.groups[index])
            title, about = self.steady.items[place]
            if index < 0:
                return Spot([("", about, None)], title)
            group = self.steady.groups[index]
            cell = group.cells[place]
            if cell is None:
                return None
            lines: list[tuple[str, str, int | None]] = [(cell.text, group.name, group.side)]
            if cell.score is not None and cell.counted:
                worth = textfmt.unit(cell.score, textfmt.SCORE)
                lines.append((tr("vale {n} de 100 na nota").format(n=worth), "", None))
            lines.append(("", about, None))
            return Spot(lines, title)
        return None

    def _about(self, group: Steady.Group) -> Spot:
        score = textfmt.unit(group.score, textfmt.SCORE)
        lines: list[tuple[str, str, int | None]] = [
            (tr("{score} de 100").format(score=score), group.name, group.side)
        ]
        if group.low is not None and group.high is not None:
            text = tr("margem: {low} a {high}").format(
                low=textfmt.unit(group.low, textfmt.SCORE),
                high=textfmt.unit(group.high, textfmt.SCORE),
            )
            lines.append(("", text, None))
        lines.append(("", textfmt.runs_and_days(group.runs, group.days), None))
        if group.unsteady:
            text = trn(
                "{n} medição ficou abaixo de 50", "{n} medições ficaram abaixo de 50",
                group.unsteady,
            ).format(n=group.unsteady)  # fmt: skip
            lines.append(("", text, None))
        return Spot(lines)


__all__ = ["SteadyPlot"]
