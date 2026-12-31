"""Beside the simulation: how much of the home gets a good signal, the devices to try, the band, and
how far the numbers can be trusted."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QScrollArea, QToolButton, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.analysis.propagation import GOOD_DBM, Air, speed_of
from ispbench.domain import FloorPlan
from ispbench.domain.floorplan import to_m
from ispbench.gui import icons
from ispbench.gui.lines_bar import Segments
from ispbench.gui.plan import colors, names
from ispbench.gui.plan.colorist import Painted
from ispbench.gui.plan.map_panel import HeatLegend, RoomBar, round_icon
from ispbench.gui.plan.panel import WIDTH
from ispbench.gui.plan.sim_desk import MOST, SimDesk
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import Card, Combo, button, clear_layout, hline, label, row
from ispbench.homemap import metric_of, room_at
from ispbench.i18n import N_, tr, trn
from ispbench.simulation import Advice, Ideal

BAND_NAMES = {"2.4": N_("2,4 GHz"), "5": "5 GHz", "6": "6 GHz"}
BAND_WORDS = {
    "2.4": N_("Atravessa melhor as paredes, e é a mais lenta e a mais disputada pelos vizinhos."),
    "5": N_("A mais usada: rápida, e perde bastante em cada parede."),
    "6": N_("A mais rápida, só em aparelhos novos (Wi-Fi 6E e 7) e perto do roteador."),
}
LAYERS = (("signal", N_("Sinal do Wi-Fi")), ("speed", N_("Velocidade esperada")),
          ("nodes", N_("Qual aparelho atende")),
          ("holds", N_("O que segura o sinal")))  # fmt: skip
TELLS = 8
"""Spots, for the walls to start saying what they hold."""
MOST_SECRETS = 4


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
    keep = Signal(bool)
    """``True``: the devices were really taken there, and are not only drawn in another place."""
    spot_wanted = Signal(object)
    """Go and measure at the place that teaches most."""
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
        self.more = button(tr("Mais um aparelho"), icon_name="plus", tokens=t, on_click=desk.add)
        self.more.setToolTip(tr("Um repetidor ou outro ponto de uma rede mesh, onde ajuda mais"))
        self.body.addWidget(self.more)

        self.kept = Card(margins=(14, 12, 14, 14))
        self.kept.add(label(tr("Mudou de verdade ou só no desenho?"), "strong"))
        self.moved_button = button(tr("Já mudei de lugar"), "primary",
                                   icon_name="check", tokens=t,
                                   on_click=partial(self.keep.emit, True))  # fmt: skip
        self.keep_button = button(tr("Só corrigir a planta"),
                                  on_click=partial(self.keep.emit, False))  # fmt: skip
        self.kept.add(self.moved_button)
        self.kept.add(self.keep_button)
        self.kept.add(label(tr("Se você já mudou, o que foi medido antes continua valendo para o "
                               "lugar antigo."), "small"))  # fmt: skip
        self.back_button = button(tr("Desfazer o que mudei"), on_click=desk.back)
        self.body.addWidget(self.kept)
        self.body.addWidget(self.back_button)

        ideal = Card(margins=(14, 12, 14, 14))
        self.ideal_title = label("", "strong")
        self.ideal_text = label("", "muted")
        self.ideal_margin = label("", "small")
        self.best = button(tr("Levar para lá"), icon_name="crosshair", tokens=t,
                           on_click=desk.to_best)  # fmt: skip
        self.best.setToolTip(tr("Só na simulação: nada muda na planta"))
        for part in (self.ideal_title, self.ideal_text, self.ideal_margin, self.best):
            ideal.add(part)
        self.body.addWidget(ideal)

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

        self.body.addWidget(label(tr("O que a planta não mostra"), "strong"))
        self.secrets = QVBoxLayout()
        self.secrets.setSpacing(6)
        self.body.addLayout(self.secrets)
        self.spot = button(tr("Medir onde falta"), icon_name="map-pin", tokens=t,
                           on_click=self._go_measure)  # fmt: skip
        self.body.addWidget(self.spot)
        self.spot_text = label("", "small")
        self.body.addWidget(self.spot_text)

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
        self.more.setEnabled(len(desk.sources) < MOST and not desk.adding)
        self.more.setText(" " + (tr("Procurando o lugar…") if desk.adding
                                 else tr("Mais um aparelho")))  # fmt: skip
        self.kept.setVisible(desk.moved)
        self.moved_button.setVisible(not desk.guessed)
        self.back_button.setVisible(desk.moved and not desk.guessed)
        self.show_advice()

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

    # --- where it would be best -----------------------------------------------------------------

    def show_advice(self) -> None:
        """What comes after the colors: until it is ready, the last one is of something else."""
        desk, advice = self.desk, self.desk.advice
        source = next((s for s in desk.sources if s.id == desk.chosen), None)
        name = "" if source is None else desk.name(source)
        self.ideal_title.setText(tr("Melhor lugar: {name}").format(name=name))
        ideal = advice.ideal if advice is not None else None
        text, margin = ideal_text(ideal) if advice is not None else (tr("Procurando…"), "")
        self.ideal_text.setText(text)
        if desk.plan is not None and (outlet := outlet_text(ideal, desk.plan)):
            margin = f"{margin} {outlet}".strip()
        self.ideal_margin.setText(margin)
        self.ideal_margin.setVisible(bool(margin))
        self.best.setVisible(ideal is not None and ideal.worth_it)
        clear_layout(self.secrets)
        self.spot.setVisible(advice is not None and advice.spot is not None)
        self.spot_text.setVisible(advice is not None)
        if advice is None or desk.plan is None:
            return
        for line in secret_lines(advice, desk.plan, len(desk.found)):
            self.secrets.addWidget(label(line, "small"))
        self.spot_text.setText(teaching(advice, len(desk.found)))

    def _go_measure(self) -> None:
        advice = self.desk.advice
        if advice is not None and advice.spot is not None:
            self.spot_wanted.emit(advice.spot[0])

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
            "holds": tr("O que as medições mostram a mais do que a planta diz: ferragem, um "
                        "armário de metal, um espelho. As paredes marcadas fogem do material "
                        "delas."),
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


def outlet_text(ideal: Ideal | None, plan: FloorPlan) -> str:
    """The network outlet where a device would do most: often there is nowhere else to put it."""
    if ideal is None or not ideal.outlets:
        return ""
    name, good = max(ideal.outlets, key=lambda pair: pair[1])
    for floor in plan.floors:
        for device in floor.devices:
            if device.id == name:
                where = room_at(floor, to_m(device.at)) or device.name or tr("Casa")
                return tr("Das tomadas de rede, a melhor é a de {room}: {good}% da casa.").format(
                    room=where, good=textfmt.number(good, 0)
                )
    return ""


def ideal_text(ideal: Ideal | None) -> tuple[str, str]:
    """What the best place gives, and how sure that is."""
    if ideal is None:
        return tr("Feche as paredes da planta para o app procurar."), ""
    n = partial(textfmt.number, digits=0)
    if not ideal.worth_it:
        return tr("Ele já está num dos melhores lugares: mudar quase não ajudaria."), ""
    text = tr("Lá, {good}% da casa teria sinal bom. Onde está, são {now}%.").format(
        good=n(ideal.good), now=n(ideal.good - ideal.gain)
    )
    low, high = n(max(0.0, ideal.gain_low)), n(ideal.gain_high)
    if ideal.gain_low < 0:
        margin = tr("O ganho pode ir de quase nada a {high} pontos.").format(high=high)
    else:
        margin = tr("O ganho pode ir de {low} a {high} pontos.").format(low=low, high=high)
    margin += " " + tr("A linha pontilhada marca onde ele serve quase tão bem.")
    return text, margin


def secret_lines(advice: Advice, plan: FloorPlan, spots: int) -> list[str]:
    """What the walls hold besides what they are made of, in words."""
    if spots < TELLS and not advice.secrets:
        return [tr("Com {n} lugares medidos, o app começa a descobrir o que as paredes escondem, "
                   "como ferragem e armários de metal.").format(n=TELLS)]  # fmt: skip
    lines: dict[str, str] = {}
    for secret in advice.secrets:
        floor = plan.floor(secret.floor)
        wall = floor.wall(secret.wall) if secret.wall else None
        low = max(1.0, abs(secret.extra) - secret.doubt)
        high = abs(secret.extra) + secret.doubt
        span = tr("de {low} a {high} dB").format(
            low=textfmt.number(low, 0), high=textfmt.number(high, 0)
        )
        if wall is not None:
            where = names.wall_between(floor, wall)
            text = tr("{where}: segura {span} a mais do que o material diz.") if (
                secret.extra > 0) else tr(
                "{where}: segura {span} a menos do que o material diz.")  # fmt: skip
        else:
            where = room_at(floor, secret.at) or tr("Casa")
            text = tr("{where}: algo ali segura {span}.")
        lines.setdefault(where, text.format(where=where, span=span))
    found = list(lines.values())[:MOST_SECRETS]
    return found or [tr("Nada estranho: as paredes seguram o que se espera delas.")]


def teaching(advice: Advice, spots: int) -> str:
    """What would make all of this surer."""
    if spots >= TELLS and advice.places == 1:
        return tr("Para o app ver a casa por outro lado, leve o roteador a outro canto por alguns "
                  "minutos, diga aqui onde ele ficou e meça de novo.")  # fmt: skip
    if advice.spot is not None:
        off = textfmt.number(advice.spot[1], 0)
        return tr("É o lugar em que a conta mais pode errar: uns {off} dB.").format(off=off)
    return ""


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
    if asked.layer == "holds":
        dark = legend.tokens.dark
        legend.show_names([(colors.change_color(0.0, dark=dark), tr("Segura mais")),
                           (colors.change_color(1.0, dark=dark), tr("Segura menos"))])  # fmt: skip
    elif asked.layer == "nodes":
        shades = colors.node_colors(dark=legend.tokens.dark)
        legend.show_names([(shades[i % len(shades)], name) for i, name in enumerate(names)])
    elif asked.layer == "speed":
        legend.show_scale("0 Mbps", about(fastest(asked.band)))
    else:
        metric = metric_of("signal")
        worst, best = metric.scale(())
        legend.show_scale(metric.end(worst), metric.end(best))


__all__ = ["BAND_NAMES", "SimPanel", "about", "band_text", "fill_sim_legend", "room_text"]
