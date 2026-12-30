"""Charts with a line for each thing: the sides, the metrics, the groups, the days."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from PySide6.QtCore import QPointF, QRectF

from ispbench import textfmt
from ispbench.analysis.compare import MetricComparison, Outcome, signed
from ispbench.analysis.metrics import HIGHER_IS_BETTER
from ispbench.analysis.verdicts import Level
from ispbench.domain import Place
from ispbench.explore.data import LEGS, PLACES, Bars, Falls, Forest, Legs, Spread, Uses
from ispbench.explore.findings import FEW
from ispbench.gui.plots.base import CENTER, LEFT, RIGHT, Look, Plot, Spot, nice_ticks, tick_text
from ispbench.gui.theme import LEVEL_SYMBOLS, Tokens, level_color
from ispbench.i18n import tr


def _names_width(look: Look, names: list[str], width: float, *, size: int = 12) -> float:
    return min(max((look.width_of(n, size, 600) for n in names), default=0) + 14, 0.36 * width)


class SpreadPlot(Plot):
    """Each run is a dot; the box has the middle half, and the tick is the median."""

    ROW = 58.0

    @property
    def spread(self) -> Spread:
        assert isinstance(self.data, Spread)  # noqa: S101 - for the type checker
        return self.data

    def height_at(self, width: int) -> int:
        del width
        return round(self.ROW * max(1, len(self.spread.groups)) + 34)

    def _range(self) -> tuple[float, float]:
        if self.scale is not None:
            low, high = self.scale
        else:
            values = [v for g in self.spread.groups for v, _ in g.dots]
            low, high = min(values), max(values)
        for value, _ in self.spread.lines:
            low, high = min(low, value), max(high, value)
        room = (high - low) or max(1.0, abs(high) * 0.2)
        axis = self.view.axis
        fit = axis == "fit" or low < 0 or (axis == "auto" and low > 0.5 * high)
        found = (low - 0.05 * room if fit else 0.0), high + 0.05 * room
        return (self.view.low if self.view.low is not None else found[0],
                self.view.high if self.view.high is not None else found[1])  # fmt: skip

    def draw(self, look: Look, width: float, height: float) -> None:
        del height
        spread, t = self.spread, look.t
        low, high = self._range()
        left, right = 8.0, width - 16.0
        self._map = lambda v: left + (v - low) / ((high - low) or 1.0) * (right - left)
        bottom = self.ROW * len(spread.groups)
        ticks = nice_ticks(low, high, max(3, int((right - left) // 80)))
        gap = ticks[1] - ticks[0] if len(ticks) > 1 else 1.0
        for value in ticks:
            x = self._map(value)
            look.pen(t.chart_grid)
            look.painter.drawLine(QPointF(x, 20), QPointF(x, bottom))
            look.text(QRectF(x - 40, bottom + 4, 80, 16), tick_text(value, gap), CENTER)
        look.text(QRectF(right - 90, bottom + 18, 100, 14), spread.unit, RIGHT)
        for value, name in spread.lines:
            x = self._map(value)
            look.dashed(QPointF(x, 18), QPointF(x, bottom), t.text_muted)
            text = f"{name}: {textfmt.unit(value, spread.unit)}"
            wide = look.width_of(text, 11, 600) + 4
            place = x + 5 if x + wide < right else x - wide - 5
            look.text(QRectF(place, bottom + 18, wide, 14), text, weight=600)
        self._places: list[tuple[float, float, int, int]] = []
        for index, group in enumerate(spread.groups):
            top = index * self.ROW
            look.key(left, top + 9, group.side, line=False)
            note = f"{textfmt.unit(group.middle, spread.unit)}" if group.count else "—"
            wide = look.width_of(note, 12, 700) + 4
            look.text(QRectF(left + 18, top, right - left - 24 - wide, 18), group.name, size=12,
                      weight=600, color=t.text)  # fmt: skip
            look.text(QRectF(right - wide, top, wide, 18), note, RIGHT, size=12, weight=700,
                      color=t.text)  # fmt: skip
            if not group.dots:
                continue
            y = top + 37
            color = look.color(group.side)
            start, end = self._map(group.quarter), self._map(group.three_quarters)
            box = QRectF(start, y - 11, max(2.0, end - start), 22)
            look.fill(color, 0.16)
            look.painter.drawRoundedRect(box, 5, 5)
            every = max(1, len(group.dots) // 1500)
            look.fill(color, 0.35 if len(group.dots) > 200 else 0.6)
            radius = 2.0 if len(group.dots) > 200 else 3.4
            for order, (value, row) in enumerate(group.dots[::every]):
                x, dy = self._map(value), ((order * 7919) % 17 - 8) * 1.1
                look.painter.drawEllipse(QPointF(x, y + dy), radius, radius)
                self._places.append((x, y + dy, row, index))
            middle = self._map(group.middle)
            look.pen(t.text, 3.0)
            look.painter.drawLine(QPointF(middle, y - 13), QPointF(middle, y + 13))

    def spot_at(self, x: float, y: float) -> Spot | None:
        spread = self.spread
        near = min(
            ((math.hypot(px - x, py - y), row, index) for px, py, row, index in self._places),
            default=None,
        )
        if near is not None and near[0] < 7:
            _, row, index = near
            group = spread.groups[index]
            value = next(v for v, r in group.dots if r == row)
            return Spot([(textfmt.unit(value, spread.unit), group.name, group.side)], row=row)
        index = int(y // self.ROW)
        if not 0 <= index < len(spread.groups) or not spread.groups[index].count:
            return None
        group = spread.groups[index]
        half = tr("{a} a {b}").format(
            a=textfmt.unit(group.quarter, spread.unit),
            b=textfmt.unit(group.three_quarters, spread.unit),
        )
        return Spot(
            [
                (textfmt.unit(group.middle, spread.unit), tr("na mediana"), group.side),
                (half, tr("na metade central"), None),
            ],
            f"{group.name}, {textfmt.runs(group.count)}",
        )


class ForestPlot(Plot):
    """The difference in every metric, on the scale of what people notice: inside the band in the
    middle, nobody would."""

    ROW = 34.0
    REACH = 6.0
    """How many times what people notice fits on each side, at most."""

    @property
    def forest(self) -> Forest:
        assert isinstance(self.data, Forest)  # noqa: S101 - for the type checker
        return self.data

    @property
    def _high(self) -> float:
        return max(self.ROW, 15.0 * len(self.forest.others) + 14)

    def height_at(self, width: int) -> int:
        legend = self.legend_high([name for name, _ in self.forest.others], width)
        return round(legend + 26 + self._high * len(self.forest.lines) + 6)

    def _place(self, value: float, item: MetricComparison) -> float:
        """In steps of what people notice, to the right when the other is better."""
        steps = value / (item.threshold or 1.0)
        steps = steps if item.metric in HIGHER_IS_BETTER else -steps
        # Close ones to scale, far ones squeezed: twice as far still looks further.
        size = abs(steps)
        size = size if size <= 2 else 2 + 4 * (1 - math.exp(-(size - 2) / 6))
        return math.copysign(min(size, self.REACH), steps)

    def _reach(self) -> float:
        """As far as the furthest one goes: close results use the whole width."""
        far = [2.0]
        for _, found in self.forest.lines:
            for item in found:
                values = (item.diff, item.ci_low, item.ci_high)
                far += [abs(self._place(v, item)) for v in values if v is not None]
        return min(self.REACH, 1.12 * max(far))

    def draw(self, look: Look, width: float, height: float) -> None:
        forest, t = self.forest, look.t
        one = len(forest.others) == 1
        self._top = top = 26.0
        names = _names_width(look, [name for name, _ in forest.lines], width)
        values = 210.0 if one and width > 560 else 0.0
        left, right = names, width - values - 8
        center, reach = (left + right) / 2, (right - left) / 2 - 8
        if not one:
            self._top = top = 26 + look.legend(forest.others, 0, width, line=False)
        most = self._reach()
        x = lambda steps: center + steps / most * reach  # noqa: E731 - a formula
        self._x = x
        bottom = top + self._high * len(forest.lines)
        look.fill(t.surface_alt)
        look.painter.drawRect(QRectF(x(-1), top, x(1) - x(-1), bottom - top))
        other = forest.others[0][0] if one else tr("o outro")
        better = tr("{name} melhor")
        first = "\N{BLACK LEFT-POINTING SMALL TRIANGLE} " + better.format(name=forest.reference)
        second = better.format(name=other) + " \N{BLACK RIGHT-POINTING SMALL TRIANGLE}"
        look.text(QRectF(left, top - 22, center - left - 12, 16), first, RIGHT, weight=600)
        look.text(QRectF(center + 12, top - 22, right - center - 12, 16), second, weight=600)
        for index, (name, found) in enumerate(forest.lines):
            y = top + index * self._high
            look.pen(t.chart_grid)
            look.painter.drawLine(QPointF(0, y), QPointF(width, y))
            look.text(QRectF(0, y, names - 10, self._high), name, size=12, weight=600,
                      color=t.text)  # fmt: skip
            for place, item in enumerate(found):
                middle = y + self._high / 2 + (place - (len(found) - 1) / 2) * 15
                self._mark(look, item, forest.others[place][1], middle)
            if values:
                self._numbers(look, found[0], QRectF(right + 14, y, values - 10, self._high))
        look.pen(t.text_muted, 1.2)
        look.painter.drawLine(QPointF(center, top - 4), QPointF(center, bottom))
        del height

    def _mark(self, look: Look, item: MetricComparison, side: int, y: float) -> None:
        if item.diff is None:
            return
        place = self._x
        decided = item.outcome in (Outcome.A_BETTER, Outcome.B_BETTER)
        color = look.color(side)
        if item.outcome is Outcome.A_BETTER and len(self.forest.others) == 1:
            color = look.color(0)
        if item.ci_low is not None and item.ci_high is not None:
            ends = sorted((place(self._place(item.ci_low, item)),
                           place(self._place(item.ci_high, item))))  # fmt: skip
            look.pen(color if decided else look.t.text_muted, 2.4, 0.55)
            look.painter.drawLine(QPointF(ends[0], y), QPointF(ends[1], y))
        here = QPointF(place(self._place(item.diff, item)), y)
        look.fill(look.t.surface)
        look.painter.drawEllipse(here, 7, 7)
        if decided:
            look.fill(color)
            look.painter.drawEllipse(here, 5.4, 5.4)
        else:  # hollow: nothing to conclude from it
            look.pen(look.t.text_muted, 2.0)
            look.painter.drawEllipse(here, 4.4, 4.4)

    def _numbers(self, look: Look, item: MetricComparison, rect: QRectF) -> None:
        a, b = (textfmt.unit(v, item.unit) for v in (item.value_a, item.value_b))
        half = (rect.width() - 24) / 2
        ahead = {Outcome.A_BETTER: 0, Outcome.B_BETTER: 1}.get(item.outcome)
        for place, text in enumerate((a, b)):
            left = rect.left() + place * (half + 24)
            look.text(QRectF(left, rect.top(), half, rect.height()), text,
                      RIGHT if place == 0 else LEFT, size=12, weight=700 if ahead == place else 500,
                      color=look.t.text if ahead in (None, place) else "")  # fmt: skip
        look.text(QRectF(rect.left() + half, rect.top(), 24, rect.height()), tr("ou"), CENTER)

    def spot_at(self, x: float, y: float) -> Spot | None:
        index = int((y - self._top) // self._high)
        if not 0 <= index < len(self.forest.lines) or y < self._top:
            return None
        del x
        name, found = self.forest.lines[index]
        lines: list[tuple[str, str, int | None]] = []
        for (other, side), item in zip(self.forest.others, found, strict=True):
            lines.append((item.verdict(self.forest.reference, other), "", side))
            if item.diff is not None:
                text = tr("{a} contra {b}, diferença de {diff}").format(
                    a=textfmt.unit(item.value_b, item.unit),
                    b=textfmt.unit(item.value_a, item.unit),
                    diff=signed(item.diff, item.unit),
                )
                if item.ci_low is not None and item.ci_high is not None:
                    text += tr(" (margem: {low} a {high})").format(
                        low=signed(item.ci_low, item.unit), high=signed(item.ci_high, item.unit)
                    )
                lines.append((text, "", None))
            if missing := item.what_is_missing():
                lines.append((missing, "", None))
        where = QRectF(0, self._top + index * self._high, self.width(), self._high)
        return Spot(lines, name, where=where, pick=("metric", found[0].metric))

    def overlay(self, look: Look) -> None:
        if self.spot is not None:
            look.fill(look.t.text, 0.05)
            look.painter.drawRect(self.spot.where)


class BarsPlot(Plot):
    ROW = 34.0

    @property
    def bars(self) -> Bars:
        assert isinstance(self.data, Bars)  # noqa: S101 - for the type checker
        return self.data

    def height_at(self, width: int) -> int:
        legend = self.legend_high(self.bars.sides, width)
        lines = 20 if self.bars.lines else 0
        return round(legend + self.ROW * max(1, len(self.bars.bars)) + 8 + lines)

    def draw(self, look: Look, width: float, height: float) -> None:
        del height
        bars, t = self.bars, look.t
        self._top = top = 0.0
        if len(bars.sides) > 1:
            named = [(name, side) for side, name in enumerate(bars.sides)]
            self._top = top = look.legend(named, 0, width, line=False)
        names = _names_width(look, [b.name for b in bars.bars], width)
        texts = [textfmt.unit(b.value, bars.unit) for b in bars.bars]
        side = max((look.width_of(text, 12, 700) for text in texts), default=0) + 16
        left, right = names, width - side
        values = [b.value for b in bars.bars]
        ends = [v for b in bars.bars for v in (b.low, b.high) if v is not None]
        low, high = min([0.0, *values, *ends]), max([0.0, *values, *ends])
        for value, _ in bars.lines:
            high = max(high, value)
        if all(v < 0 for v in values):  # dBm: the strongest is the longest
            low, high = min(values) - 10, max(values)
        low = self.view.low if self.view.low is not None else low
        high = self.view.high if self.view.high is not None else high
        x = lambda v: left + (min(max(v, low), high) - low) / ((high - low) or 1) * (right - left)  # noqa: E731
        zero = x(0.0) if low <= 0 <= high and not all(v < 0 for v in values) else left
        for value, name in bars.lines:
            place = x(value)
            bottom = top + self.ROW * len(bars.bars)
            look.dashed(QPointF(place, top), QPointF(place, bottom + 2), t.text_muted)
            wide = look.width_of(name, 11, 600) + 4
            rect = QRectF(min(place - wide / 2, width - wide), bottom + 4, wide, 15)
            look.text(rect, name, CENTER, weight=600)
        for index, (bar, text) in enumerate(zip(bars.bars, texts, strict=True)):
            y = top + index * self.ROW
            few = bar.count < FEW
            again = index > 0 and bars.bars[index - 1].key == bar.key
            if not again:
                look.text(QRectF(0, y, names - 10, self.ROW), bar.name, size=12, weight=600,
                          color=t.text)  # fmt: skip
            end = x(bar.value)
            color = look.color(bar.side)
            rect = QRectF(min(zero, end), y + 8, max(2.0, abs(end - zero)), self.ROW - 16)
            look.fill(color, 0.35 if few else 0.92)
            look.bar(rect, from_left=end >= zero)
            reach = end
            if bar.low is not None and bar.high is not None:
                a, b = x(bar.low), x(bar.high)
                look.pen(t.text, 1.6, 0.75)
                middle = y + self.ROW / 2
                look.painter.drawLine(QPointF(a, middle), QPointF(b, middle))
                for tip in (a, b):
                    look.painter.drawLine(QPointF(tip, middle - 3.5), QPointF(tip, middle + 3.5))
                reach = max(end, b)
            look.text(QRectF(reach + 8, y, side, self.ROW), text, size=12, weight=700,
                      color=t.text)  # fmt: skip

    def spot_at(self, x: float, y: float) -> Spot | None:
        del x
        index = int((y - self._top) // self.ROW)
        if y < self._top or not 0 <= index < len(self.bars.bars):
            return None
        bar = self.bars.bars[index]
        side = self.bars.sides[bar.side] if len(self.bars.sides) > 1 else self.bars.metric
        lines: list[tuple[str, str, int | None]] = [
            (textfmt.unit(bar.value, self.bars.unit), side, bar.side)
        ]
        if bar.low is not None and bar.high is not None:
            margin = tr("{a} a {b}").format(a=textfmt.unit(bar.low, self.bars.unit),
                                            b=textfmt.unit(bar.high, self.bars.unit))  # fmt: skip
            lines.append((margin, tr("de margem"), None))
        lines.append((textfmt.runs_and_days(bar.count, bar.days), "", None))
        where = QRectF(0, self._top + index * self.ROW, self.width(), self.ROW)
        return Spot(lines, bar.name, where=where, pick=("group", self.bars.by_key, bar.key))

    def overlay(self, look: Look) -> None:
        if self.spot is not None:
            look.fill(look.t.text, 0.05)
            look.painter.drawRoundedRect(self.spot.where, 6, 6)


class LegsPlot(Plot):
    """The way from the computer to the server, one side under the other, on the same scale."""

    ROW = 56.0

    @property
    def legs(self) -> Legs:
        assert isinstance(self.data, Legs)  # noqa: S101 - for the type checker
        return self.data

    @staticmethod
    def leg_colors(t: Tokens) -> tuple[str, str, str, str]:
        """The home in the brand's yellow, and the rest in ink: they are places, not sides."""
        far = "#8FA0C2" if t.dark else "#9AA6BC"
        return t.accent, ("#C9D3E8" if t.dark else "#34405C"), far, far

    def height_at(self, width: int) -> int:
        del width
        return round(self.ROW * max(1, len(self.legs.sides)) + 30)

    def draw(self, look: Look, width: float, height: float) -> None:
        del height
        legs, t = self.legs, look.t
        colors = self.leg_colors(t)
        used = sorted({leg for _, _, found, _ in legs.sides for leg, _ in found})
        x = 0.0
        for leg in used:
            look.fill(colors[leg])
            look.painter.drawRoundedRect(QRectF(x, 4, 12, 12), 3, 3)
            text = tr(LEGS[leg])
            wide = look.width_of(text, 12)
            look.text(QRectF(x + 18, 2, wide + 4, 16), text, size=12, color=t.text)
            x += wide + 40
        most = max(sum(v for _, v in found) for _, _, found, _ in legs.sides) or 1.0
        room = width - 84
        self._parts: list[tuple[QRectF, Spot]] = []
        for index, (name, side, found, count) in enumerate(legs.sides):
            y = 30 + index * self.ROW
            look.key(0, y + 8, side, line=False)
            look.text(QRectF(18, y, width - 20, 16), name, size=12, weight=600, color=t.text)
            left = 0.0
            total = sum(v for _, v in found)
            for leg, value in found:
                wide = max(3.0, value / most * room)
                rect = QRectF(left, y + 20, wide - 2, 24)
                look.fill(colors[leg])
                look.painter.drawRoundedRect(rect, 4, 4)
                text = textfmt.ms(value)
                if look.width_of(text, 11, 700) + 10 < rect.width():
                    dark = leg == 1 and not t.dark
                    look.text(
                        rect, text, CENTER, weight=700, color="#FFFFFF" if dark else "#18223A"
                    )
                share = textfmt.pct(100 * value / (total or 1), 0)
                self._parts.append(
                    (rect, Spot([(text, tr(LEGS[leg]), None),
                                 (share, tr("do caminho"), None)],
                                f"{name}, {textfmt.runs(count)}", where=rect))
                )  # fmt: skip
                left += wide
            look.text(QRectF(left + 6, y + 20, 84, 24), textfmt.ms(total), size=12, weight=700,
                      color=t.text)  # fmt: skip

    def spot_at(self, x: float, y: float) -> Spot | None:
        return next((spot for rect, spot in self._parts if rect.contains(x, y)), None)

    def overlay(self, look: Look) -> None:
        if self.spot is not None:
            look.pen(look.t.text, 1.8)
            look.painter.drawRoundedRect(self.spot.where, 4, 4)


class UsesPlot(Plot):
    ROW = 34.0

    @property
    def uses(self) -> Uses:
        assert isinstance(self.data, Uses)  # noqa: S101 - for the type checker
        return self.data

    def height_at(self, width: int) -> int:
        del width
        return round(self.ROW * len(self.uses.lines) + self._head)

    @property
    def _head(self) -> float:
        """The names of the sides, a line for each part: there may be six of them."""
        parts = max((len(name.split(" · ")) for name, _ in self.uses.names), default=1)
        return 16.0 * min(parts, 3) + 14 if len(self.uses.names) > 1 else 0.0

    def draw(self, look: Look, width: float, height: float) -> None:
        del height
        uses, t = self.uses, look.t
        names = _names_width(look, [name for name, _ in uses.lines], width)
        self._left = names
        self._wide = wide = (width - names) / max(1, len(uses.names))
        for place, (name, side) in enumerate(uses.names):
            x = names + place * wide
            if len(uses.names) > 1:
                look.key(x, 12, side, line=False)
                for line, part in enumerate(name.split(" · ")[:3]):
                    look.text(QRectF(x + 18, 4 + 16 * line, wide - 22, 16), part, size=12,
                              weight=600 if line == 0 else 500, color=t.text)  # fmt: skip
        for index, (use, found) in enumerate(uses.lines):
            y = self._head + index * self.ROW
            look.pen(t.chart_grid)
            look.painter.drawLine(QPointF(0, y), QPointF(width, y))
            look.text(QRectF(0, y, names - 10, self.ROW), use, size=12, weight=600, color=t.text)
            for place, verdict in enumerate(found):
                level: Level | None = verdict.level if verdict else None
                x = names + place * wide
                symbol = LEVEL_SYMBOLS[level] if level is not None else "-"
                look.text(QRectF(x, y, 16, self.ROW), symbol, size=13, weight=700,
                          color=level_color(t, level))  # fmt: skip
                look.text(QRectF(x + 18, y, wide - 22, self.ROW),
                          level.label if level is not None else tr("Sem dados"), size=12,
                          weight=600, color=t.text)  # fmt: skip

    def spot_at(self, x: float, y: float) -> Spot | None:
        index = int((y - self._head) // self.ROW)
        place = int((x - self._left) // max(1.0, self._wide))
        if not 0 <= index < len(self.uses.lines) or not 0 <= place < len(self.uses.names):
            return None
        verdict = self.uses.lines[index][1][place]
        if verdict is None or x < self._left:
            return None
        return Spot([(verdict.sentence, "", None)], self.uses.names[place][0])


class FallsPlot(Plot):
    """A line for each day. A fall of the ISP takes the whole height, one inside the home only the
    lower half: the shape says it without the color."""

    @property
    def _day(self) -> float:
        """A month fits without scrolling; more days are thinner."""
        longest = max((self._days(s) for s in self.falls.strips), default=1)
        return max(4.0, min(9.0, 250 / longest))

    @property
    def falls(self) -> Falls:
        assert isinstance(self.data, Falls)  # noqa: S101 - for the type checker
        return self.data

    def _days(self, strip: Falls.Strip) -> int:
        return (strip.last - strip.first).days + 1

    def height_at(self, width: int) -> int:
        del width
        return round(sum(30 + self._day * self._days(s) + 14 for s in self.falls.strips) + 18 + 20)

    @staticmethod
    def place_color(t: Tokens, place: Place) -> str:
        return {Place.ISP: t.error, Place.HOME: t.warning, Place.UNKNOWN: t.text_muted}[place]

    def draw(self, look: Look, width: float, height: float) -> None:
        t, left, x = look.t, 52.0, 0.0
        self._left, self._hour = left, (width - left - 14) / 24
        for place in (Place.ISP, Place.HOME):
            size = 12.0 if place is Place.ISP else 6.0
            look.fill(self.place_color(t, place))
            look.painter.drawRect(QRectF(x, 16 - size, 4, size))
            text = tr(PLACES[place])
            wide = look.width_of(text, 12)
            look.text(QRectF(x + 10, 2, wide + 4, 16), text, size=12, color=t.text)
            x += wide + 34
        self._rows: list[tuple[QRectF, Falls.Strip, date]] = []
        thick = self._day
        y = 24.0
        for strip in self.falls.strips:
            look.key(0, y + 8, strip.side, line=False)
            pct = ""
            if strip.isp_pct is not None:
                up = 100.0 if strip.isp_pct >= 100 else min(strip.isp_pct, 99.99)
                pct = tr("operadora no ar {pct} do tempo").format(pct=textfmt.pct(up, 2))
            wide = look.width_of(pct, 12) + 6
            look.text(QRectF(18, y, width - wide - 24, 16), strip.name, size=12, weight=600,
                      color=t.text)  # fmt: skip
            look.text(QRectF(width - wide, y, wide, 16), pct, RIGHT, size=12)
            y += 24
            days = self._days(strip)
            by_day: dict[date, list[Any]] = {}
            for fall in strip.falls:
                by_day.setdefault(fall.day, []).append(fall)
            for number in range(days):
                day = date.fromordinal(strip.first.toordinal() + number)
                top = y + number * thick
                if number % max(1, math.ceil(14 / thick)) == 0:
                    look.text(QRectF(0, top - 3, left - 8, 14), textfmt.day(day), size=10)
                for a, b in strip.watched.get(day, ()):
                    look.fill(t.chart_grid)
                    look.painter.drawRect(
                        QRectF(
                            left + a * self._hour,
                            top + 1,
                            (b - a) * self._hour,
                            thick - (2 if thick > 6 else 1),
                        )
                    )
                self._rows.append((QRectF(left, top, 24 * self._hour, thick), strip, day))
            for fall in strip.falls:
                number = (fall.day - strip.first).days
                top = y + number * thick
                whole = fall.place is not Place.HOME
                look.fill(self.place_color(t, fall.place))
                tall = thick if whole else thick / 2
                wide = max(3.0, fall.seconds / 3600 * self._hour)
                rect = QRectF(left + fall.start * self._hour, top + thick - tall, wide, tall)
                look.painter.drawRect(rect)
            y += thick * days + 20
        for hour in range(0, 25, 3 if width > 420 else 6):
            across = left + hour * self._hour
            look.text(QRectF(across - 20, height - 18, 40, 14), f"{hour}h", CENTER)

    def spot_at(self, x: float, y: float) -> Spot | None:
        for rect, strip, day in self._rows:
            if not rect.contains(x, y):
                continue
            hour = (x - self._left) / self._hour
            lines: list[tuple[str, str, int | None]] = []
            for fall in strip.falls:
                reach = max(fall.seconds / 3600, 6 / self._hour)
                if fall.day == day and fall.start - 3 / self._hour <= hour <= fall.start + reach:
                    minutes = round(fall.start * 60)
                    when = tr("às {time}").format(time=f"{minutes // 60:02d}:{minutes % 60:02d}")
                    lines.append(
                        (textfmt.seconds(fall.seconds), f"{when} · {tr(PLACES[fall.place])}", None)
                    )
            seen = any(a <= hour <= b for a, b in strip.watched.get(day, ()))
            if not lines:
                lines = [(tr("sem quedas") if seen else tr("sem vigiar"), "", None)]
            return Spot(lines, day.strftime("%d/%m/%Y"), where=rect, pick=("day", day.isoformat()))
        return None

    def overlay(self, look: Look) -> None:
        if self.spot is not None:
            look.pen(look.t.text_muted, 1.2)
            look.painter.drawRect(self.spot.where)


__all__ = [
    "BarsPlot",
    "FallsPlot",
    "ForestPlot",
    "LegsPlot",
    "SpreadPlot",
    "UsesPlot",
]
