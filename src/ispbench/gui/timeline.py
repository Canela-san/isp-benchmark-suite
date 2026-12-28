"""The days of the outage watch, one line each: when it was looking and when the internet fell.

A fall of the ISP takes the whole height of the line and one inside the house only its lower half:
the side reads without the color."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from ispbench import textfmt
from ispbench.analysis.outages import Day, Fall
from ispbench.domain import Place
from ispbench.gui.charts import WEEKDAYS, _color, _small_font
from ispbench.gui.theme import Tokens
from ispbench.i18n import N_, tr
from ispbench.watch.service import PLACE_NAME, falls_text

LEGEND = (
    (Place.ISP, N_("caiu a operadora")),
    (Place.HOME, N_("caiu o Wi-Fi ou o roteador")),
    ("watched", N_("vigiando")),
    ("off", N_("sem vigiar")),
)


def place_color(tokens: Tokens, place: Place) -> str:
    return {
        Place.ISP: tokens.error,
        Place.HOME: tokens.warning,
        Place.UNKNOWN: tokens.text_muted,
    }[place]


def fall_text(fall: Fall) -> str:
    start, end = fall.start.astimezone(), fall.end.astimezone()
    where = tr(PLACE_NAME[fall.outage.place])
    if fall.outage.ended_at is None:
        return tr("Desde {time}, ainda fora · {place}").format(
            time=textfmt.clock(start), place=where
        )
    return tr("{start} às {end}: {time} fora · {place}").format(
        start=textfmt.clock(start), end=textfmt.clock(end),
        time=textfmt.seconds(fall.seconds), place=where,
    )  # fmt: skip


class OutageDays(QWidget):
    LEFT = 78.0
    RIGHT = 118.0
    TOP = 22.0
    ROW = 26.0
    BAR = 16.0
    THIN = 3.0
    """Four seconds of a day would be invisible: every fall takes at least this many pixels."""

    def __init__(self, tokens: Tokens, days: Sequence[Day], *, title: str = "") -> None:
        super().__init__()
        self.tokens = tokens
        self.days = list(days)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setAccessibleName(title)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(620, round(self.TOP + self.ROW * max(1, len(self.days)) + 26))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(360, self.sizeHint().height())

    def rows(self) -> tuple[list[str], list[list[str]]]:
        head = [tr("Dia"), tr("Vigiando"), tr("Quedas"), tr("Tempo fora")]
        return head, [
            [
                textfmt.day(d.day),
                textfmt.seconds(sum(b - a for a, b in d.watched) * 3600),
                str(len(d.falls)),
                textfmt.seconds(d.down_s) if d.falls else "—",
            ]
            for d in self.days
        ]

    def _x(self, hour: float) -> float:
        return self.LEFT + hour / 24 * (self.width() - self.LEFT - self.RIGHT)

    def _y(self, index: int) -> float:
        return self.TOP + index * self.ROW + (self.ROW - self.BAR) / 2

    def _mark(self, index: int, a: float, b: float, place: Place) -> QRectF:
        x, end = self._x(a), self._x(b)
        if end - x < self.THIN:
            x = min(x, self._x(24) - self.THIN)
            end = x + self.THIN
        half = self.BAR / 2 if place is Place.HOME else 0.0
        return QRectF(x, self._y(index) + half, end - x, self.BAR - half)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(_small_font(self))
        bottom = self.TOP + len(self.days) * self.ROW
        step = 6 if self._x(3) - self._x(0) < 44 else 3
        for hour in range(0, 25, step):
            x = self._x(hour)
            painter.setPen(QPen(_color(t.chart_grid), 1))
            painter.drawLine(QPointF(x, self.TOP - 2), QPointF(x, bottom + 2))
            painter.setPen(_color(t.text_muted))
            painter.drawText(
                QRectF(x - 24, 0, 48, 16), Qt.AlignmentFlag.AlignHCenter, f"{hour % 24:02d}h"
            )
        for index, day in enumerate(self.days):
            y = self._y(index)
            painter.setPen(_color(t.text_muted))
            name = f"{tr(WEEKDAYS[day.day.weekday()])} {textfmt.day(day.day)}"
            painter.drawText(
                QRectF(0, y - 2, self.LEFT - 12, self.BAR + 4),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                name,
            )
            painter.setPen(QPen(_color(t.border), 2))
            middle = y + self.BAR / 2
            painter.drawLine(QPointF(self._x(0), middle), QPointF(self._x(24), middle))
            painter.setPen(Qt.PenStyle.NoPen)
            for a, b in day.watched:
                rect = QRectF(self._x(a), y, max(1.0, self._x(b) - self._x(a)), self.BAR)
                painter.fillRect(rect, _color(t.surface))  # the line of "not watching" ends here
                painter.setBrush(self._watched_color())
                painter.drawRoundedRect(rect, 3, 3)
            for a, b, fall in day.falls:
                painter.setBrush(_color(place_color(t, fall.outage.place)))
                painter.drawRect(self._mark(index, a, b, fall.outage.place))
            if day.falls:
                painter.setPen(_color(t.text))
                text = f"{len(day.falls)} · {textfmt.seconds(day.down_s)}"
            else:
                painter.setPen(_color(t.text_muted))
                text = tr("nenhuma") if day.watched else ""
            painter.drawText(
                QRectF(self._x(24) + 12, y - 2, self.RIGHT - 12, self.BAR + 4),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
        self._legend(painter, bottom + 8)

    def _watched_color(self) -> QColor:
        return _color(self.tokens.ok, 0.30 if self.tokens.dark else 0.20)

    def _legend(self, painter: QPainter, y: float) -> None:
        t, x = self.tokens, self.LEFT
        for kind, name in LEGEND:
            text = tr(name)
            painter.setPen(Qt.PenStyle.NoPen)
            if isinstance(kind, Place):
                painter.setBrush(_color(place_color(t, kind)))
                low = 6.0 if kind is Place.HOME else 0.0
                painter.drawRect(QRectF(x + 3, y + 2 + low, 5, 12 - low))
            elif kind == "watched":
                painter.setBrush(self._watched_color())
                painter.drawRoundedRect(QRectF(x, y + 2, 12, 12), 3, 3)
            else:
                painter.setPen(QPen(_color(t.border), 2))
                painter.drawLine(QPointF(x, y + 8), QPointF(x + 12, y + 8))
            painter.setPen(_color(t.text_muted))
            width = painter.fontMetrics().horizontalAdvance(text) + 4
            painter.drawText(QRectF(x + 18, y, width, 16), Qt.AlignmentFlag.AlignVCenter, text)
            x += width + 38

    def fall_at(self, position: QPointF) -> Fall | None:
        index = int((position.y() - self.TOP) // self.ROW)
        if not 0 <= index < len(self.days):
            return None
        found = [
            (abs(self._mark(index, a, b, f.outage.place).center().x() - position.x()), f)
            for a, b, f in self.days[index].falls
            if self._mark(index, a, b, f.outage.place).adjusted(-4, -12, 4, 6).contains(position)
        ]
        return min(found, key=lambda pair: pair[0])[1] if found else None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        fall = self.fall_at(event.position())
        if fall is not None:
            text = f"{textfmt.day(fall.start.astimezone().date())}, {fall_text(fall)}"
            QToolTip.showText(event.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()


__all__ = ["OutageDays", "fall_text", "falls_text", "place_color"]
