"""Vou jogar, vou entrar numa reunião: the connection followed second by second while it lasts, each
stumble explained, and the ones of before (docs/plano/11-expansao.md, 11.5)."""

from __future__ import annotations

from functools import partial
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QMenu, QWidget

from ispbench import textfmt
from ispbench.analysis.sitting import KIND_TEXT, WHY_TEXT, Kind, Summary, Why, unpacked
from ispbench.domain import Session
from ispbench.domain.clock import parse_utc
from ispbench.gui import charts, icons
from ispbench.gui.context import AppContext
from ispbench.gui.measure import MeasureProcess
from ispbench.gui.widgets import (
    Card,
    Page,
    button,
    clear_layout,
    column,
    dots,
    header,
    hline,
    label,
    level_badge,
    link,
    row,
    tabular,
)
from ispbench.i18n import N_, tr

SHOWN_S = 300
"""Of the live chart: the last five minutes."""
MOST_TOLD = 6
BEFORE = 8
"""Sessions in the list before "Ver todas"."""
SHORT_WHY = {
    Why.WEAK: N_("Wi-Fi fraco"),
    Why.HOME: N_("dentro de casa"),
    Why.BUSY: N_("este computador ocupado"),
    Why.ISP: N_("operadora"),
    Why.FAR: N_("servidor"),
    Why.AWAY: N_("fora da rede"),
}
assert set(SHORT_WHY) == set(WHY_TEXT)  # noqa: S101 - a reason without a name would be a blank


def reason_text(found: Summary) -> str:
    """``3 travadas em 2 h, 40 s no total. A maior parte: operadora.``"""
    text = found.text
    if (why := found.main_reason) is not None:
        text += " " + tr("Quase sempre: {why}.").format(why=tr(SHORT_WHY[why]))
    return text


class SittingPage(Page):
    over = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.process = MeasureProcess()
        self.process.progress.connect(self._event)
        self.process.ended.connect(self._ended)
        self.kind = Kind.GAME
        self.server: list[tuple[float, float | None]] = []
        self.router: list[tuple[float, float | None]] = []
        self.told: list[tuple[float, str]] = []
        self.everything = False
        t = ctx.tokens
        self.add(header(tr("Jogos e reuniões"), tr(
            "O app acompanha a conexão de forma leve, sem teste de velocidade, e explica cada "
            "travada."
        )))  # fmt: skip
        self.place = QWidget()
        self.inside = column(spacing=16)
        self.place.setLayout(self.inside)
        self.add(self.place)
        self.body.addStretch(1)
        self.chart = charts.LineChart(
            t, "ms", x_format=textfmt.elapsed, x_axis=charts.seconds_axis,
            empty_text=tr("O gráfico aparece em instantes."), title=tr("Latência ao vivo"),
            min_height=220,
        )  # fmt: skip
        self._redraw = QTimer(self, singleShot=True, interval=250)
        self._redraw.timeout.connect(self._show_line)

    @property
    def running(self) -> bool:
        return self.process.running

    # --- starting and ending --------------------------------------------------------------------

    def begin(self, kind: Kind) -> None:
        scenario = self.ctx.active_scenario()
        if self.running or scenario is None:
            self.refresh()
            return
        self.kind = kind
        self.server, self.router, self.told = [], [], []
        arguments = ["tool", "follow", "--scenario", scenario.id, "--db", str(self.ctx.db_path),
                     "--json"]  # fmt: skip
        if kind is Kind.MEETING:
            arguments.append("--meeting")
        if self.ctx.simulate:
            arguments.append("--simulate")
        self.process.start(arguments)
        self.refresh()

    def finish(self) -> None:
        self.process.cancel()

    def shut_down(self) -> None:
        """The end of the input is an end too: what was seen is kept."""
        self.process.blockSignals(True)
        self.process.detach()

    def _event(self, event: dict[str, Any]) -> None:
        name = event.get("event")
        if name == "tick":
            at = float(event["at"])
            self.server.append((at, event.get("server")))
            self.router.append((at, event.get("router")))
            if not self._redraw.isActive():
                self._redraw.start()
        elif name == "stumble":
            self.told.insert(0, (float(event["start"]), str(event["text"])))
            self._show_told()

    def _ended(self, code: int, errors: str) -> None:
        if code != 0 and errors:
            self.ctx.say(errors.splitlines()[-1].removeprefix("Erro: "))
        elif self.server and self.server[-1][0] < 30:
            self.ctx.say(tr("Foi curto demais para guardar: são precisos 30 segundos."))
        self.refresh()
        self.over.emit()

    # --- the screen -----------------------------------------------------------------------------

    def refresh(self) -> None:
        self.chart.setParent(None)
        clear_layout(self.inside)
        if self.running:
            self._live()
        else:
            self._start()
            self._sessions()

    def _start(self) -> None:
        t = self.ctx.tokens
        able = self.ctx.active_scenario() is not None
        cards = []
        for kind, icon_name, title, text in (
            (Kind.GAME, "gamepad-2", tr("Vou jogar"),
             tr("Acompanha o caminho até os servidores de jogos em São Paulo.")),
            (Kind.MEETING, "video", tr("Vou entrar numa reunião"),
             tr("Acompanha o caminho até a internet e perdoa atrasos que a chamada disfarça.")),
        ):  # fmt: skip
            card = Card(margins=(22, 20, 22, 20))
            picture = QLabel()
            picture.setPixmap(icons.pixmap(icon_name, t.text, 30, stroke=1.6))
            card.add(picture)
            card.add(label(title, "h3"))
            card.add(label(text, "muted"))
            card.body.addStretch(1)
            go = button(tr("Começar"), "primary", on_click=partial(self.begin, kind))
            go.setAccessibleName(f"{tr('Começar')}: {title}")
            go.setEnabled(able)
            card.add(row(go, None))
            cards.append(card)
        self.inside.addLayout(self.flow(cards, most=2))
        self.inside.addWidget(label(tr(
            "Uma sonda por segundo, menos de 2 MB por hora. Pode deixar o app minimizado: ele "
            "guarda tudo quando você terminar, ou se a janela fechar."
        ), "small"))  # fmt: skip

    def _live(self) -> None:
        t = self.ctx.tokens
        card = Card(margins=(22, 18, 22, 18))
        self.clock = tabular(label("", "h2", wrap=False))
        self.words = label("", "muted")
        line = row(spacing=12)
        line.addLayout(column(label(tr(KIND_TEXT[self.kind]), "label"), self.clock, self.words,
                              spacing=2), 1)  # fmt: skip
        stop = button(tr("Terminei"), "primary", icon_name="check", tokens=t, on_click=self.finish)
        line.addWidget(stop, 0, Qt.AlignmentFlag.AlignTop)
        card.add(line)
        card.add(self.chart)
        self.chart.show()
        self.inside.addWidget(card)
        self.told_card = Card(margins=(22, 18, 22, 18))
        self.inside.addWidget(self.told_card)
        self._show_line()
        self._show_told()

    def _show_line(self) -> None:
        if not self.running and not self.server:
            return
        t = self.ctx.tokens
        now = self.server[-1][0] if self.server else 0.0
        since = max(0.0, now - SHOWN_S)
        shown = [(x, y) for x, y in self.server[-SHOWN_S - 5 :] if x >= since]
        home = [(x, y) for x, y in self.router[-SHOWN_S - 5 :] if x >= since]
        self.chart.set_series([
            charts.Series(tr("Roteador"), home, t.chart_second, dots=False),
            charts.Series(tr("Servidor"), shown, t.chart_main, dots=False),
        ])  # fmt: skip
        self.chart.set_marks([(at, tr("travada")) for at, _ in self.told if at >= since])
        if self.running and hasattr(self, "clock"):
            self.clock.setText(textfmt.elapsed(now))
            last = shown[-1][1] if shown else None
            self.words.setText(
                tr("Agora: {ms} até o servidor.").format(ms=textfmt.ms(last)) if last is not None
                else tr("Sem resposta do servidor neste instante.") if shown
                else tr("Conhecendo a conexão…")
            )  # fmt: skip

    def _show_told(self) -> None:
        card = self.told_card
        clear_layout(card.body)
        card.add(label(tr("Travadas até agora: {n}").format(n=len(self.told)), "h3"))
        if not self.told:
            card.add(label(tr("Nenhuma. Quando acontecer, a explicação aparece aqui."), "muted"))
        for index, (at, text) in enumerate(self.told[:MOST_TOLD]):
            if index:
                card.add(hline())
            when = tabular(label(textfmt.elapsed(at), "strong", wrap=False))
            when.setMinimumWidth(84)
            line = row(when, spacing=12)
            line.setAlignment(when, Qt.AlignmentFlag.AlignTop)
            line.addWidget(label(text), 1)
            card.add(line)

    # --- the ones of before ---------------------------------------------------------------------

    def _sessions(self) -> None:
        scenario = self.ctx.active_scenario()
        if scenario is None:
            return
        found = self.ctx.db.sessions.list(scenario.id, None if self.everything else BEFORE + 1)
        if not found:
            return
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(tr("As últimas"), "h3"))
        shown = found if self.everything else found[:BEFORE]
        for index, session in enumerate(shown):
            if index:
                card.add(hline())
            card.add(self._session(session))
        if len(found) > len(shown):
            card.add(row(link(tr("Ver todas"), self._see_all), None))
        self.inside.addWidget(card)

    def _see_all(self) -> None:
        self.everything = True
        self.refresh()

    def _session(self, session: Session) -> QWidget:
        t = self.ctx.tokens
        holder = QWidget()
        began = parse_utc(session.started_at).astimezone()
        kind = Kind(session.kind) if session.kind in set(Kind) else Kind.GAME
        try:
            found = unpacked(session.data)
        except ValueError:
            found = Summary(0, None, None, None, 0, 0)
        words = column(
            label(f"{tr(KIND_TEXT[kind])}, {textfmt.when(began)}", "strong"),
            label(reason_text(found), "muted"), spacing=2,
        )  # fmt: skip
        numbers = tr("Latência {ms}, {worst} nos piores momentos, {lost} de perda.").format(
            ms=textfmt.ms(found.latency_ms), worst=textfmt.ms(found.worst_ms),
            lost=textfmt.pct(found.lost_pct),
        )  # fmt: skip
        words.addWidget(label(numbers, "small"))
        details = QWidget()
        lines = column(spacing=6)
        details.setLayout(lines)
        for each in found.stumbles[:60]:
            at = textfmt.clock(began.fromtimestamp(began.timestamp() + each.start, began.tzinfo))
            when = tabular(label(at, "strong", wrap=False))
            when.setMinimumWidth(52)
            line = row(when, spacing=10)
            line.setAlignment(when, Qt.AlignmentFlag.AlignTop)
            line.addWidget(label(each.text), 1)
            lines.addLayout(line)
        details.hide()
        words.addWidget(details)
        if found.stumbles:
            more = link(tr("Ver cada travada"), lambda: None)
            more.setStyleSheet("padding: 2px 0; margin: 0;")

            def unfold() -> None:
                details.setVisible(details.isHidden())
                more.setText(tr("Esconder") if details.isVisible() else tr("Ver cada travada"))

            more.clicked.connect(unfold)
            words.addWidget(more, 0, Qt.AlignmentFlag.AlignLeft)
        menu = QMenu()
        menu.addAction(tr("Apagar"), partial(self._delete, session))
        line = row(spacing=12)
        line.addLayout(words, 1)
        top = Qt.AlignmentFlag.AlignTop
        line.addWidget(level_badge(found.level if found.seconds else None, t), 0, top)
        name = tr("Mais ações de {name}").format(name=textfmt.when(began))
        line.addWidget(dots(menu, name, t), 0, top)
        holder.setLayout(line)
        return holder

    def _delete(self, session: Session) -> None:
        self.ctx.db.sessions.delete(session.id)
        self.refresh()

        def back() -> None:
            self.ctx.db.sessions.save(session)
            self.refresh()

        self.ctx.did(tr("Sessão apagada"), back)


__all__ = ["SittingPage", "reason_text"]
