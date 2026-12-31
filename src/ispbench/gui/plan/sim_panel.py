"""Beside the simulation: how much of the home gets a good signal, the devices to try, the band, and
how far the numbers can be trusted."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QScrollArea, QToolButton, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.analysis.propagation import GOOD_DBM, Air, speed_of
from ispbench.gui import icons
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import colors
from ispbench.gui.plan.colorist import Painted
from ispbench.gui.plan.map_panel import HeatLegend, RoomBar, round_icon
from ispbench.gui.plan.panel import WIDTH
from ispbench.gui.plan.sim_desk import MOST, SimDesk
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Card, Combo, button, clear_layout, hline, label, row
from ispbench.homemap import metric_of
from ispbench.i18n import N_, tr, trn

BAND_NAMES = {"2.4": N_("2,4 GHz"), "5": "5 GHz", "6": "6 GHz"}
BAND_WORDS = {
    "2.4": N_("Atravessa melhor as paredes, e é a mais lenta e a mais disputada pelos vizinhos."),
    "5": N_("A mais usada: rápida, e perde bastante em cada parede."),
    "6": N_("A mais rápida, só em aparelhos novos (Wi-Fi 6E e 7) e perto do roteador."),
}
LAYERS = (("signal", N_("Sinal do Wi-Fi")), ("speed", N_("Velocidade esperada")),
          ("nodes", N_("Qual aparelho atende")))  # fmt: skip


def band_text(band: str) -> str:
    return tr(BAND_NAMES[band])


def fastest(band: str) -> float:
    """The top of the scale of speed."""
    return speed_of(-45.0, band)


def trust(air: Air, *, guessed: bool) -> str:
    """How far off the simulation may be, and what makes it better."""
    off = textfmt.number(air.error, 0)
    if guessed:
        start = tr("A planta não tem roteador: o app pôs um onde ele parece estar. Arraste até o "
                   "lugar certo.")  # fmt: skip
        return start if not air.count else f"{start} " + trust(air, guessed=False)
    if air.borrowed:
        return tr(
            "Tirada dos {n} lugares medidos em {band}. Nesta faixa pode errar uns {off} dB: meça "
            "nela para acertar."
        ).format(n=air.count, band=band_text(air.borrowed), off=off)
    if not air.count:
        return tr(
            "Nada foi medido por Wi-Fi nesta casa: é a conta de uma casa comum, e pode errar uns "
            "{off} dB. Cada lugar medido no Mapa deixa a simulação mais parecida com a sua."
        ).format(off=off)
    if not air.tested:
        text = trn("Ajustada com {n} lugar medido.", "Ajustada com {n} lugares medidos.", air.count)
        return text.format(n=air.count) + " " + tr(
            "Pode errar uns {off} dB. Com 5 lugares, o app passa a conferir quanto erra."
        ).format(off=off)  # fmt: skip
    text = tr(
        "Ajustada com os {n} lugares medidos nesta casa. Testada neles mesmos, errou {off} dB na "
        "maioria e até {worst} dB em alguns."
    )
    return text.format(n=air.count, off=off, worst=textfmt.number(air.worst or 0.0, 0))


class SimPanel(QScrollArea):
    keep = Signal()
    room_wanted = Signal(str)
    said = Signal(str)

    def __init__(self, tokens: Tokens, desk: SimDesk) -> None:
        super().__init__()
        self.tokens, self.desk = tokens, desk
        self.setObjectName("planPanel")
        self.setFixedWidth(WIDTH)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAccessibleName(tr("Simulação do Wi-Fi"))
        holder = QWidget()
        holder.setObjectName("planPanelBody")
        self.body = QVBoxLayout(holder)
        self.body.setContentsMargins(18, 18, 16, 20)
        self.body.setSpacing(12)
        self.setWidget(holder)
        self._build()

    def _build(self) -> None:
        t, desk = self.tokens, self.desk
        card = Card(margins=(14, 12, 14, 14))
        card.setProperty("role", "standing")
        self.good = label("", "h2")
        self.good_text = label("", "muted")
        self.against = label("", "small")
        card.add(label(tr("Simulação"), "strong"))
        card.add(self.good)
        card.add(self.good_text)
        card.add(self.against)
        self.body.addWidget(card)

        self.devices = QVBoxLayout()
        self.devices.setSpacing(4)
        self.body.addWidget(label(tr("Roteador e repetidores"), "strong"))
        self.body.addLayout(self.devices)
        self.best = button(tr("Melhor lugar"), icon_name="crosshair", tokens=t,
                           on_click=self._best)  # fmt: skip
        self.best.setToolTip(tr("Procura onde o aparelho escolhido dá sinal bom a mais da casa"))
        self.more = button(tr("Mais um aparelho"), icon_name="plus", tokens=t, on_click=self._add)
        self.more.setToolTip(tr("Um repetidor ou outro ponto de uma rede mesh, onde ajuda mais"))
        self.body.addWidget(self.best)
        self.body.addWidget(self.more)
        self.keep_button = button(tr("Guardar na planta"), "primary", icon_name="check", tokens=t,
                                  on_click=self.keep.emit)  # fmt: skip
        self.keep_button.setToolTip(tr("Muda o lugar dos aparelhos na planta"))
        self.back_button = button(tr("Desfazer o que mudei"), on_click=desk.back)
        self.body.addWidget(self.keep_button)
        self.body.addWidget(self.back_button)

        self.body.addWidget(hline())
        self.body.addWidget(label(tr("O que mostrar"), "small"))
        self.layer = Combo()
        self.layer.setAccessibleName(tr("O que mostrar"))
        self.layer.activated.connect(lambda _: desk.show(layer=str(self.layer.currentData())))
        self.body.addWidget(self.layer)
        self.legend = HeatLegend(t)
        self.body.addWidget(self.legend)
        self.legend_text = label("", "small")
        self.body.addWidget(self.legend_text)
        self.body.addWidget(label(tr("Faixa do Wi-Fi, em GHz"), "small"))
        bands = [(b, band_text(b).split()[0], "") for b in BAND_NAMES]
        self.band = Segments(t, tr("Faixa do Wi-Fi"), bands, desk.band)
        for band, each in self.band.buttons.items():
            each.setAccessibleName(band_text(band))
        self.band.chosen.connect(desk.pick_band)
        self.body.addWidget(self.band)
        self.band_words = label("", "small")
        self.body.addWidget(self.band_words)

        self.body.addWidget(label(tr("Por cômodo"), "strong"))
        self.rooms = QVBoxLayout()
        self.rooms.setSpacing(4)
        self.body.addLayout(self.rooms)
        self.trust = label("", "small")
        self.body.addWidget(self.trust)
        self.body.addStretch(1)

    # --- what is being tried --------------------------------------------------------------------

    def show_desk(self) -> None:
        desk = self.desk
        clear_layout(self.devices)
        for number, source in enumerate(desk.sources):
            self.devices.addWidget(self._device(number, source.id))
        several = len(desk.sources) > 1
        self.layer.clear()
        for key, name in LAYERS:
            if several or key != "nodes":
                self.layer.addItem(tr(name), key)
        self.layer.setCurrentIndex(max(0, self.layer.findData(desk.layer)))
        self.band.buttons[desk.band].setChecked(True)
        self.band_words.setText(tr(BAND_WORDS[desk.band]))
        self.more.setEnabled(len(desk.sources) < MOST)
        self.keep_button.setVisible(desk.moved)
        self.back_button.setVisible(desk.moved and not desk.guessed)

    def _device(self, number: int, name: str) -> QWidget:
        t, desk = self.tokens, self.desk
        source = desk.sources[number]
        pick = QToolButton()
        pick.setProperty("role", "device")
        pick.setCheckable(True)
        pick.setChecked(name == desk.chosen)
        text = desk.name(source)
        if source.floor != desk.floor:
            text += " · " + tr("outro andar")
        pick.setText(f" {text}")
        pick.setAccessibleName(text)
        shades = colors.node_colors(dark=t.dark)
        picture = "router" if source.kind == "router" else "radio-tower"
        pick.setIcon(icons.icon(picture, shades[number % len(shades)].name(), 17))
        pick.setIconSize(icons.size(17))
        pick.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        pick.setCursor(Qt.CursorShape.PointingHandCursor)
        pick.setSizePolicy(self.sizePolicy().Policy.Expanding, self.sizePolicy().Policy.Fixed)
        pick.clicked.connect(partial(desk.choose, name))
        line = QWidget()
        parts: list[QWidget | None] = [pick]
        if len(desk.sources) > 1:
            parts.append(round_icon(t, "x", tr("Tirar {name}").format(name=text),
                                    partial(desk.drop, name)))  # fmt: skip
        inside = row(*parts, spacing=4)
        inside.setContentsMargins(0, 0, 0, 0)
        line.setLayout(inside)
        return line

    def _best(self) -> None:
        if not self.desk.to_best():
            self.said.emit(tr("Ele já está num bom lugar: mudar não melhoraria muito."))

    def _add(self) -> None:
        if not self.desk.add():
            self.said.emit(tr("Nesta casa, mais um aparelho quase não ajudaria."))

    # --- what it gives --------------------------------------------------------------------------

    def show_painted(self, painted: Painted) -> None:
        made, today, air = painted.sim, painted.today, painted.air
        if made is None or air is None:
            return
        t, desk = self.tokens, self.desk
        self.good.setText(tr("{n}% da casa").format(n=textfmt.number(made.good_pct, 0)))
        rest = max(0.0, 100 - made.fair_pct)
        text = tr("com sinal bom")
        if rest >= 1:
            text += " · " + tr("{n}% com sinal fraco demais").format(n=textfmt.number(rest, 0))
        self.good_text.setText(text)
        self.against.setVisible(desk.moved and today is not None)
        if today is not None:
            now = textfmt.number(today.good_pct, 0)
            self.against.setText(tr("Como está na planta: {n}%.").format(n=now))
        fill_sim_legend(self.legend, painted, [desk.name(s) for s in desk.sources])
        good = metric_of("signal").text(GOOD_DBM)
        words = {
            "signal": tr("A linha marca até onde o sinal é bom ({dbm}).").format(dbm=good),
            "speed": tr("Quanto o Wi-Fi costuma passar com esse sinal, num aparelho comum. A "
                        "internet contratada pode ser menor."),
            "nodes": tr("Qual aparelho chega mais forte em cada lugar."),
        }  # fmt: skip
        self.legend_text.setText(words[desk.layer])
        clear_layout(self.rooms)
        names = {r.id: r.name for f in painted.question.plan.floors for r in f.rooms}
        for name_id, signal in sorted(made.rooms.items(), key=lambda pair: -pair[1]):
            text, share = room_text(painted, signal)
            bar = RoomBar(t, names.get(name_id, ""), text, share,
                          colors.heat_color(share, dark=t.dark))  # fmt: skip
            bar.clicked.connect(partial(self.room_wanted.emit, name_id))
            self.rooms.addWidget(bar)
        self.trust.setText(trust(air, guessed=desk.guessed and not desk.today))


def room_text(painted: Painted, signal: float) -> tuple[str, float]:
    """The number of a room and how full its bar is."""
    asked = painted.question.sim
    if asked is not None and asked.layer == "speed":
        speed = speed_of(signal, asked.band)
        return about(speed), min(1.0, speed / fastest(asked.band))
    metric = metric_of("signal")
    return metric.text(signal), metric.share(signal, metric.scale(()))


def about(speed: float) -> str:
    """A speed nobody measured has no decimals: ``~350 Mbps``."""
    step = 5 if speed < 50 else 10 if speed < 200 else 50
    return f"~{textfmt.number(step * round(speed / step), 0)} Mbps"


def fill_sim_legend(legend: HeatLegend, painted: Painted, names: list[str]) -> None:
    asked = painted.question.sim
    if asked is None:
        return
    if asked.layer == "nodes":
        shades = colors.node_colors(dark=legend.tokens.dark)
        legend.show_names([(shades[i % len(shades)], name) for i, name in enumerate(names)])
    elif asked.layer == "speed":
        legend.show_scale("0 Mbps", about(fastest(asked.band)))
    else:
        metric = metric_of("signal")
        worst, best = metric.scale(())
        legend.show_scale(metric.end(worst), metric.end(best))


__all__ = ["BAND_NAMES", "SimPanel", "about", "band_text", "fill_sim_legend", "room_text"]
