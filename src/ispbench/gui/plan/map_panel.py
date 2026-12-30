"""Beside the map: where the computer is and the button that measures there; what the colors are;
and what they say about the home."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QFrame,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench import homemap, textfmt
from ispbench.gui import icons
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import colors
from ispbench.gui.plan.colorist import NODE_COLORS, Painted, use_in
from ispbench.gui.plan.panel import WIDTH
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import (
    Card,
    Combo,
    button,
    clear_layout,
    column,
    hline,
    label,
    link,
    row,
    tabular,
)
from ispbench.homemap import ZONES
from ispbench.i18n import N_, tr, trn

PERIODS = (
    (1, N_("Últimas 24 horas")), (7, N_("Últimos 7 dias")), (30, N_("Últimos 30 dias")),
    (None, N_("Qualquer data")),
)  # fmt: skip
USE_NAMES = {
    "calls": N_("Dá para chamadas de vídeo?"), "streaming": N_("Dá para vídeo em 4K?"),
    "games": N_("Dá para jogar online?"), "remote_work": N_("Dá para trabalhar e enviar arquivos?"),
}  # fmt: skip
USE_WORDS = {
    "calls": N_("Serve bem para chamadas em"), "streaming": N_("Serve bem para vídeo em 4K em"),
    "games": N_("Serve bem para jogos em"), "remote_work": N_("Serve bem para trabalhar em"),
}  # fmt: skip
NODES = N_("Qual aparelho atende")


class HeatLegend(QWidget):
    """The scale of the map: what the colors are worth."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.table: Sequence[QColor] = colors.ramp(dark=tokens.dark)
        self.ends = ("", "")
        self.names: list[tuple[QColor, str]] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def show_scale(self, low: str, high: str, *, change: bool = False) -> None:
        self.names = []
        self.ends = (low, high)
        self.table = colors.ramp(dark=self.tokens.dark, change=change)
        self.setAccessibleName(tr("Escala: de {low} a {high}").format(low=low, high=high))
        self.updateGeometry()
        self.update()

    def show_names(self, names: Sequence[tuple[QColor, str]]) -> None:
        self.names = list(names)
        self.setAccessibleName(", ".join(text for _, text in names))
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt
        return QSize(200, 22 * len(self.names) if self.names else 34)

    minimumSizeHint = sizeHint  # noqa: N815 - Qt

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(painter, self.width(), self.font())

    def draw(self, painter: QPainter, width: float, base: QFont) -> None:
        """On the screen, on a picture and on paper."""
        t = self.tokens
        font = QFont(base)
        font.setPixelSize(12)
        painter.setFont(font)
        middle = Qt.AlignmentFlag.AlignVCenter
        if self.names:
            for index, (color, text) in enumerate(self.names):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(QRectF(0, 22 * index + 4, 18, 14), 4, 4)
                painter.setPen(QColor(t.text_muted))
                painter.drawText(QRectF(26, 22 * index, width - 26, 22), middle, text)
            return
        bar = QLinearGradient(0, 0, width, 0)
        for index in range(33):
            bar.setColorAt(index / 32, self.table[round(index / 32 * (len(self.table) - 1))])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bar)
        painter.drawRoundedRect(QRectF(0, 1, width, 10), 5, 5)
        painter.setPen(QColor(t.text_muted))
        line = QRectF(0, 14, width, 18)
        painter.drawText(line, Qt.AlignmentFlag.AlignLeft | middle, self.ends[0])
        painter.drawText(line, Qt.AlignmentFlag.AlignRight | middle, self.ends[1])


def fill_legend(legend: HeatLegend, painted: Painted, nodes: Sequence[str]) -> None:
    """What the colors of this map are worth."""
    question, dark = painted.question, legend.tokens.dark
    use, metric = use_in(question.what), homemap.metric_of(question.what)
    worst, best = painted.scale
    if question.what == "nodes":
        shades = NODE_COLORS[dark]
        legend.show_names([(QColor(shades[i % 4]), name) for i, name in enumerate(nodes)])
    elif question.change and question.before is not None:
        ends = (tr("piorou"), tr("melhorou")) if use else (
            metric.change(worst), metric.change(best))  # fmt: skip
        legend.show_scale(*ends, change=True)
    elif use:
        legend.show_names([(colors.zone_color(i, dark=dark), tr(ZONES[i])) for i in (2, 1, 0)])
    else:
        legend.show_scale(metric.end(worst), metric.end(best))


class RoomBar(QToolButton):
    """A room with its number and how full its color is. A click goes there."""

    def __init__(self, tokens: Tokens, name: str, value: str, share: float, color: QColor) -> None:
        super().__init__()
        self.tokens, self.name, self.value = tokens, name, value
        self.share, self.color = share, color
        self.setProperty("role", "bare")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{name}: {value}")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(36)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt
        super().paintEvent(event)
        t = self.tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(QColor(t.text))
        middle = Qt.AlignmentFlag.AlignVCenter
        wide = painter.fontMetrics().horizontalAdvance(self.value) + 10
        room = QRectF(3, 2, self.width() - 6 - wide, 20)
        name = painter.fontMetrics().elidedText(
            self.name, Qt.TextElideMode.ElideRight, round(room.width())
        )
        painter.drawText(room, middle, name)
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        painter.drawText(QRectF(0, 2, self.width() - 3, 20),
                         Qt.AlignmentFlag.AlignRight | middle, self.value)  # fmt: skip
        track = QRectF(3, 26, self.width() - 6, 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.surface_alt))
        painter.drawRoundedRect(track, 3, 3)
        painter.setBrush(self.color)
        track.setWidth(max(6.0, track.width() * self.share))
        painter.drawRoundedRect(track, 3, 3)


@dataclass(slots=True)
class Standing:
    """What the card at the top says."""

    name: str = ""
    text: str = ""
    busy: bool = False
    can: bool = False
    measured: bool = False
    again: bool = False
    walking: str = ""
    """``2 de 9``, on the guided walk."""
    away: bool = False
    """The map shows a guess: there is nothing to measure in it."""


class MapPanel(QScrollArea):
    measure = Signal()
    cancel = Signal()
    see = Signal()
    care = Signal()
    """What else can be done with the place chosen."""
    walk = Signal(bool)
    skip = Signal()
    changed = Signal()
    """Another number, connection or period."""
    connection_changed = Signal()
    compare = Signal(str)
    """``time``, ``connection``, or nothing to stop."""
    change_mode = Signal(bool)
    best_wanted = Signal()
    room_wanted = Signal(str)
    air_wanted = Signal()
    """The channels around and the devices of the home."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__()
        self.tokens = tokens
        self.setObjectName("planPanel")
        self.setFixedWidth(WIDTH)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAccessibleName(tr("O que o mapa diz"))
        holder = QWidget()
        holder.setObjectName("planPanelBody")
        self.body = QVBoxLayout(holder)
        self.body.setContentsMargins(18, 18, 16, 20)
        self.body.setSpacing(12)
        self.setWidget(holder)
        self._build()

    def _build(self) -> None:
        t = self.tokens
        card = Card(margins=(14, 12, 14, 14))
        card.setProperty("role", "standing")
        self.standing = card
        self.place_name = label("", "h3")
        self.place_text = label("", "muted")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setAccessibleName(tr("Progresso da medição"))
        self.go = button(tr("Medir aqui"), "primary", icon_name="map-pin", tokens=t,
                         on_click=self.measure.emit)  # fmt: skip
        self.cancel_button = button(tr("Cancelar"), on_click=self.cancel.emit)
        self.see_link = link(tr("Abrir a última"), self.see.emit)
        self.care_link = link(tr("Mais"), self.care.emit)
        self.care_link.setAccessibleName(tr("O que fazer com este ponto"))
        self.skip_link = link(tr("Pular"), self.skip.emit)
        self.walk_button = button(tr("Medir a casa toda"), icon_name="footprints", tokens=t,
                                  on_click=lambda: self.walk.emit(True))  # fmt: skip
        self.walk_button.setToolTip(
            tr("O app diz a ordem dos lugares, cômodo por cômodo, e você só leva o computador.")
        )
        self.stop_link = link(tr("Parar o passeio"), lambda: self.walk.emit(False))
        card.add(self.place_name)
        card.add(self.place_text)
        card.add(self.progress)
        card.add(self.go)
        card.add(self.cancel_button)
        card.add(row(self.see_link, self.care_link, self.skip_link, self.stop_link, None,
                     spacing=14))  # fmt: skip
        self.body.addWidget(card)
        self.body.addWidget(self.walk_button)

        self.metric_combo = Combo()
        self.metric_combo.setAccessibleName(tr("O que o mapa mostra"))
        self.connection_combo = Combo()
        self.connection_combo.setAccessibleName(tr("De qual conexão"))
        self.period_combo = Combo()
        self.period_combo.setAccessibleName(tr("De quando"))
        for days, text in PERIODS:
            self.period_combo.addItem(tr(text), days)
        self.period_combo.setCurrentIndex(2)
        for combo in (self.metric_combo, self.period_combo):
            combo.activated.connect(lambda _: self.changed.emit())
        self.connection_combo.activated.connect(lambda _: self.connection_changed.emit())
        self.legend = HeatLegend(t)
        self.choices = QWidget()
        inside = column(
            label(tr("O que o mapa mostra"), "small"), self.metric_combo, self.legend,
            label(tr("De qual conexão"), "small"), self.connection_combo, self.period_combo,
            spacing=6,
        )  # fmt: skip
        inside.insertSpacing(3, 6)
        self.choices.setLayout(inside)
        self.body.addWidget(self.choices)
        self.said = QWidget()
        self._said = QVBoxLayout(self.said)
        self._said.setContentsMargins(0, 0, 0, 0)
        self._said.setSpacing(10)
        self.body.addWidget(self.said)
        self.air = QWidget()
        self.air.setLayout(column(
            hline(), label(tr("O que mais dá para mudar"), "strong"),
            row(button(tr("Canais e aparelhos"), icon_name="radio-tower", tokens=t,
                       on_click=self.air_wanted.emit), None), spacing=10,
        ))  # fmt: skip
        self.body.addWidget(self.air)
        self.body.addStretch(1)

    # --- choosing -------------------------------------------------------------------------------

    @property
    def what(self) -> str:
        return str(self.metric_combo.currentData() or "signal")

    def offer(self, metrics: Sequence[str], *, nodes: bool) -> None:
        """The numbers there are to show, and the questions the map answers."""
        now = self.what
        self.metric_combo.clear()
        for key in metrics:
            self.metric_combo.addItem(homemap.metric_of(key).title, key)
        self.metric_combo.insertSeparator(self.metric_combo.count())
        for use, name in USE_NAMES.items():
            self.metric_combo.addItem(tr(name), f"use:{use}")
        if nodes:
            self.metric_combo.insertSeparator(self.metric_combo.count())
            self.metric_combo.addItem(tr(NODES), "nodes")
        self.metric_combo.setCurrentIndex(max(0, self.metric_combo.findData(now)))

    def choose(self, what: str) -> None:
        index = self.metric_combo.findData(what)
        if index >= 0:
            self.metric_combo.setCurrentIndex(index)
            self.changed.emit()

    # --- the card at the top --------------------------------------------------------------------

    def show_standing(self, now: Standing) -> None:
        self.standing.setVisible(not now.away)
        name = f"{now.walking} · {now.name}" if now.walking else now.name
        self.place_name.setText(name)
        self.place_text.setText(now.text)
        self.progress.setVisible(now.busy)
        self.cancel_button.setVisible(now.busy)
        self.go.setVisible(not now.busy)
        self.go.setEnabled(now.can)
        self.go.setText(" " + (tr("Medir de novo") if now.again else tr("Medir aqui")))
        self.go.setAccessibleName(self.go.text().strip())
        for each in (self.see_link, self.care_link):
            each.setVisible(now.measured and not now.busy)
        walking = bool(now.walking)
        self.skip_link.setVisible(walking and not now.busy)
        self.stop_link.setVisible(walking and not now.busy)
        self.walk_button.setVisible(not walking and not now.busy and not now.away)

    # --- what the colors say --------------------------------------------------------------------

    def show_painted(
        self,
        painted: Painted,
        rooms: Sequence[tuple[str, str, float]],
        nodes: Sequence[str],
        sides: tuple[str, str],
        notes: Sequence[str],
        both: Sequence[tuple[str, str, str]] = (),
    ) -> None:
        """``rooms``: ``(id, name, number)`` of each measured one, the best first. ``both``: the
        ones measured on the two sides, with the two numbers in words."""
        clear_layout(self._said)
        question = painted.question
        use = use_in(question.what)
        comparing = question.before is not None
        guessing = question.router is not None
        self.metric_combo.setEnabled(not guessing)
        self.legend.setVisible(bool(painted.colors) or painted.picture is not None)
        fill_legend(self.legend, painted, nodes)
        if guessing:
            self._guessed(painted)
        elif comparing:
            self._compared(painted, sides, both, change=question.change)
        elif painted.reading is not None:
            self._read(painted, use)
        if rooms and question.what != "nodes" and not comparing:
            self._rooms(painted, rooms, use)
        for text in notes:
            self._said.addWidget(label(text, "small"))
        if guessing:
            return
        self._said.addWidget(hline())
        self._comparisons(comparing=comparing)

    def _read(self, painted: Painted, use: str) -> None:
        reading = painted.reading
        if reading is None or not (reading.worst or reading.alike or reading.shares):
            return
        card = Card(margins=(14, 12, 14, 12))
        card.setProperty("role", "quiet")
        if use and reading.shares is not None:
            card.add(label(tr(USE_WORDS[use]), "small"))
            whole = textfmt.number(reading.shares[2], 0)
            card.add(tabular(label(tr("{n}% da casa").format(n=whole), "value-small", wrap=False)))
        worst = reading.worst
        if worst is not None:
            where = worst.room or tr("um ponto sem cômodo")
            text = tr("Pior lugar: {where}").format(where=where)
            if use and (reason := homemap.use_reason(worst, homemap.use_of(use))):
                text += f". {reason[:1].upper()}{reason[1:]}"
            elif reading.walls:
                text += ", " + trn("atrás de {n} parede", "atrás de {n} paredes",
                                   reading.walls).format(n=reading.walls)  # fmt: skip
            card.add(label(f"{text}.", "muted"))
        elif reading.alike:
            card.add(label(tr("Quase igual em todos os lugares medidos."), "muted"))
        covered = textfmt.number(reading.covered_pct, 0)
        card.add(label(tr("{n}% da casa já foi medida de perto.").format(n=covered), "small"))
        self._said.addWidget(card)

    def _rooms(self, painted: Painted, rooms: Sequence[tuple[str, str, float]], use: str) -> None:
        metric, t = homemap.metric_of(painted.question.what), self.tokens
        self._said.addWidget(label(tr("Por cômodo"), "strong"))
        bars = QVBoxLayout()
        bars.setSpacing(4)
        for name_id, name, value in rooms:
            if use:
                level = homemap.zone(value)
                text, share = tr(ZONES[level]), value / 3
                color = colors.zone_color(level, dark=t.dark)
            else:
                text, share = metric.text(value), metric.share(value, painted.scale)
                color = colors.heat_color(share, dark=t.dark)
            bar = RoomBar(t, name, text, share, color)
            bar.clicked.connect(partial(self.room_wanted.emit, name_id))
            bars.addWidget(bar)
        self._said.addLayout(bars)

    def _guessed(self, painted: Painted) -> None:
        """The router somewhere else: always said to be a guess, and by how much it misses."""
        guess, card = painted.guess, Card(margins=(14, 12, 14, 14))
        card.setProperty("role", "quiet")
        card.add(label(tr("Estimativa"), "strong"))
        if guess is not None:
            good = tr("Sinal bom em {n}% da casa.").format(n=textfmt.number(guess.good_pct, 0))
            card.add(label(good, "h3"))
            now = textfmt.number(guess.now_pct, 0)
            card.add(label(tr("Onde ele está hoje: {n}%.").format(n=now), "muted"))
        card.add(label(tr("Arraste o roteador amarelo, ou clique onde ele ficaria."), "small"))
        card.add(button(tr("Melhor lugar"), icon_name="crosshair", tokens=self.tokens,
                        on_click=self.best_wanted.emit))  # fmt: skip
        self._said.addWidget(card)
        if guess is not None:
            text = tr(
                "Calculado pelos pontos medidos nesta casa. Testado neles mesmos, errou {n} dB na "
                "maioria e até {m} dB em alguns. Depois de mudar o roteador, meça de novo para "
                "confirmar."
            ).format(n=textfmt.number(guess.error, 0), m=textfmt.number(guess.worst, 0))
            self._said.addWidget(label(text, "small"))
        back = button(tr("Voltar ao mapa medido"), on_click=partial(self.compare.emit, ""))
        self._said.addLayout(row(back, None))

    def _compared(
        self, painted: Painted, sides: tuple[str, str], both: Sequence[tuple[str, str, str]], *,
        change: bool,
    ) -> None:  # fmt: skip
        self._said.addWidget(label(tr("{a} contra {b}").format(a=sides[0], b=sides[1]), "strong"))
        mode = Segments(
            self.tokens, tr("Como comparar"),
            [("", tr("Lado a lado"), ""), ("change", tr("Diferença"), "")],
            "change" if change else "",
        )  # fmt: skip
        mode.chosen.connect(lambda key: self.change_mode.emit(bool(key)))
        self._said.addWidget(mode)
        if painted.better_pct is None or painted.worse_pct is None:
            text = tr("Falta medir um dos lados neste andar.")
        else:
            text = tr("Em “{b}”, {up}% da casa ficou melhor e {down}% ficou pior. O resto mudou "
                      "pouco.").format(b=sides[1], up=textfmt.number(painted.better_pct, 0),
                                       down=textfmt.number(painted.worse_pct, 0))  # fmt: skip
        self._said.addWidget(label(text, "muted"))
        for name_id, name, words in both:
            line = row(link(name, partial(self.room_wanted.emit, name_id)), None,
                       tabular(label(words, "small", wrap=False)))  # fmt: skip
            self._said.addLayout(line)

    def _comparisons(self, *, comparing: bool) -> None:
        t = self.tokens
        self._said.addWidget(label(tr("Comparar"), "strong"))
        if comparing:
            self._said.addLayout(
                row(button(tr("Parar de comparar"), on_click=partial(self.compare.emit, "")), None)
            )
            return
        for key, icon_name, text in (
            ("time", "git-compare-arrows", tr("Antes e depois")),
            ("connection", "wifi", tr("Duas conexões")),
            ("router", "router", tr("Mover o roteador")),
        ):
            each = button(text, icon_name=icon_name, tokens=t,
                          on_click=partial(self.compare.emit, key))  # fmt: skip
            if key == "router":
                each.setToolTip(tr("Uma estimativa do sinal com ele em outro lugar"))
            self._said.addLayout(row(each, None))

    def show_nothing(self, text: str) -> None:
        clear_layout(self._said)
        self.legend.hide()
        self._said.addWidget(label(text, "muted"))


def round_icon(tokens: Tokens, icon_name: str, name: str, then: Callable[[], object], *,
               checkable: bool = False) -> QToolButton:  # fmt: skip
    """A square button of the bars around the drawing."""
    each = QToolButton()
    each.setProperty("role", "square")
    each.setIcon(icons.icon(icon_name, tokens.text, 17, active=tokens.accent_text))
    each.setIconSize(icons.size(17))
    each.setToolTip(name)
    each.setAccessibleName(name)
    each.setCheckable(checkable)
    each.setCursor(Qt.CursorShape.PointingHandCursor)
    each.clicked.connect(lambda: then())
    return each


__all__ = [
    "NODES", "PERIODS", "USE_NAMES", "HeatLegend", "MapPanel", "RoomBar", "Standing", "fill_legend",
    "round_icon",
]  # fmt: skip
