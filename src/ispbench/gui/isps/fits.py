"""O plano serve?: what the home does at the same time, against what arrives."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolButton, QWidget

from ispbench import textfmt
from ispbench.analysis.needs import MOST, NEEDS, Fit, Need, hours_to_download
from ispbench.analysis.verdicts import Level
from ispbench.deciding import Side
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.isps.rulers import RoomBar
from ispbench.gui.theme import Tokens, level_color
from ispbench.gui.widgets import Card, clear_layout, column, hline, label, row, tabular
from ispbench.i18n import N_, tr

GAME_GB = 100
ANSWERS = {
    Level.GREAT: N_("Serve com folga"),
    Level.GOOD: N_("Serve"),
    Level.FAIR: N_("Serve no limite"),
    Level.POOR: N_("Não dá conta"),
}


class Stepper(QWidget):
    """How many of one thing at the same time."""

    def __init__(self, tokens: Tokens, need: Need, count: int,
                 changed: Callable[[str, int], None]) -> None:  # fmt: skip
        super().__init__()
        self.need, self.count, self.changed = need, count, changed
        picture = QLabel()
        picture.setPixmap(icons.pixmap(need.icon, tokens.text, 20))
        picture.setFixedWidth(26)
        name = tr(need.name)
        self.less = self._button(tokens, "minus", tr("Menos: {name}").format(name=name), -1)
        self.more = self._button(tokens, "plus", tr("Mais: {name}").format(name=name), 1)
        self.number = tabular(label("", "strong", wrap=False))
        self.number.setFixedWidth(26)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        line = row(picture, spacing=8)
        line.addLayout(column(label(name, "strong"), label(tr(need.source), "small"), spacing=0), 1)
        for part in (self.less, self.number, self.more):
            line.addWidget(part)
        self.setLayout(line)
        self._show()

    def _button(self, tokens: Tokens, icon_name: str, name: str, step: int) -> QToolButton:
        made = QToolButton()
        made.setProperty("role", "pick")
        made.setIcon(icons.icon(icon_name, tokens.text, 14))
        made.setIconSize(icons.size(14))
        made.setFixedSize(34, 34)
        made.setStyleSheet("padding: 0;")
        made.setAccessibleName(name)
        made.setToolTip(name)
        made.setCursor(Qt.CursorShape.PointingHandCursor)
        made.clicked.connect(partial(self._step, step))
        return made

    def _show(self) -> None:
        self.number.setText(str(self.count))
        self.number.setAccessibleName(f"{tr(self.need.name)}: {self.count}")
        self.less.setEnabled(self.count > 0)
        self.more.setEnabled(self.count < MOST)

    def _step(self, by: int) -> None:
        self.count = max(0, min(MOST, self.count + by))
        self._show()
        self.changed(self.need.key, self.count)


def needs_card(ctx: AppContext, needs: dict[str, int],
               changed: Callable[[str, int], None]) -> Card:  # fmt: skip
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("Ao mesmo tempo, nesta casa"), "h3"))
    card.add(label(tr("Conte a pior hora: à noite, com todo mundo em casa."), "muted"))
    for index, need in enumerate(NEEDS):
        if index:
            card.add(hline())
        card.add(Stepper(ctx.tokens, need, needs.get(need.key, 0), changed))
    return card


class Answer(Card):
    """Whether it fits, drawn again at each change."""

    def __init__(self, tokens: Tokens) -> None:
        super().__init__(margins=(22, 18, 22, 18))
        self.tokens = tokens
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def show_fit(self, side: Side, fit: Fit) -> None:
        clear_layout(self.body)
        t = self.tokens
        self.add(label(side.name, "label"))
        level = fit.level
        if fit.down is None or level is None:
            self.add(label(tr("Falta medir a velocidade"), "h3"))
            self.add(label(tr("Faça uma medição para ver se o plano dá conta."), "muted"))
            self.add(self._need(fit))
            return
        if fit.need_down <= 0 and fit.need_up <= 0:
            self.add(label(tr("Diga o que a casa usa ao mesmo tempo"), "h3"))
            return
        title = label(tr(ANSWERS[level]), "h2")
        title.setStyleSheet(f"color: {level_color(t, level)};")
        self.add(title)
        self.add(label(self._why(side, fit, level), "lead"))
        self.add(RoomBar(t, tr("Download"), fit.need_down, fit.down))
        self.add(RoomBar(t, tr("Upload"), fit.need_up, fit.up))
        when = tr("no horário de pico, das 19h às 23h") if fit.at_peak else tr("a qualquer hora")
        self.add(label(tr(
            "Chegam: a velocidade que 9 em cada 10 medições alcançam {when} ({runs})."
        ).format(when=when, runs=textfmt.runs(fit.runs)), "small"))  # fmt: skip
        hours = hours_to_download(GAME_GB, fit.down)
        if hours is not None:
            time = textfmt.seconds(60 * max(1, round(60 * hours)))
            self.add(label(tr("Um jogo de {n} GB baixa em cerca de {time}.").format(
                n=GAME_GB, time=time), "muted"))  # fmt: skip
        self.body.addStretch(1)

    def _need(self, fit: Fit) -> QLabel:
        return label(tr("A casa pede {down} para baixar e {up} para enviar.").format(
            down=textfmt.mbps(fit.need_down), up=textfmt.mbps(fit.need_up)))  # fmt: skip

    def _why(self, side: Side, fit: Fit, level: Level) -> str:
        plan = side.scenario.plan_down_mbps
        if level in (Level.GREAT, Level.GOOD):
            if plan and fit.smallest and fit.smallest < plan and not fit.upload_is_short:
                return tr(
                    "Um plano de {small} já bastaria para isso, se a operadora continuasse "
                    "entregando a mesma parte do que vende."
                ).format(small=textfmt.mbps(fit.smallest))  # fmt: skip
            return tr("Todos usam ao mesmo tempo, e ainda sobra.")
        if fit.upload_is_short:
            return tr("O que aperta é o upload: chamadas, câmeras e transmissões dependem dele.")
        if plan and fit.down is not None and fit.down < 0.8 * plan:
            return tr("O plano é maior do que isso, mas não chega inteiro nessa hora.")
        if fit.smallest:
            return tr("Um plano de {small} daria conta.").format(small=textfmt.mbps(fit.smallest))
        return tr("Com tudo ligado, alguém vai esperar.")


__all__ = ["Answer", "Stepper", "needs_card"]
