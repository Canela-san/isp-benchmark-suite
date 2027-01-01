"""Rede local: the Wi-Fi measured against another computer of the house, without the ISP in the
way (docs/plano/03-metodologia.md, 3.7)."""

from __future__ import annotations

import asyncio
import contextlib
import threading
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QProgressBar

from ispbench import netinfo, textfmt
from ispbench.analysis.compare import compare
from ispbench.analysis.metrics import RunMetrics, run_metrics
from ispbench.domain import Direction, Profile, RunStatus, Scenario
from ispbench.gui import charts
from ispbench.gui.context import AppContext
from ispbench.gui.measure import BUSY, MeasureProcess, run_arguments
from ispbench.gui.rooms import RoomCombo
from ispbench.gui.theme import scenario_color
from ispbench.gui.widgets import (
    Card,
    Combo,
    NameCombo,
    Page,
    button,
    grid,
    header,
    label,
    link,
    row,
    tabular,
)
from ispbench.i18n import tr
from ispbench.lan import guide, protocol
from ispbench.lan.client import Partner, discover
from ispbench.netinfo import NetContext
from ispbench.runner.profiles import PROFILES

CHECK_MS = 3000
"""How often the connection is looked at while the person changes networks."""


class _Background(QObject):
    """What talks to the network or the system happens in threads and comes back as signals."""

    partners = Signal(list)
    connection = Signal(object)

    def search(self) -> None:
        def work() -> None:
            found: list[Partner] = []
            with contextlib.suppress(OSError):
                found = asyncio.run(discover())
            with contextlib.suppress(RuntimeError):  # the window closed before the answer
                self.partners.emit(found)

        threading.Thread(target=work, daemon=True).start()

    def look(self) -> None:
        def work() -> None:
            try:
                context: NetContext | None = netinfo.collect()
            except Exception:  # what the system refuses to tell must not stop the comparison
                context = None
            with contextlib.suppress(RuntimeError):
                self.connection.emit(context)

        threading.Thread(target=work, daemon=True).start()


class LanPage(Page):
    compare_requested = Signal(str, str)
    over = Signal()
    """The rounds ended, one way or another."""
    create_scenario = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.background = _Background()
        self.background.partners.connect(self._partners_found)
        self.background.connection.connect(self._connection_seen)
        self._held: Scenario | None = None
        """The round that waits for somebody else to finish measuring."""
        ctx.going.moved.connect(self._other_moved)
        ctx.going.ended.connect(self._other_ended)
        self.server = MeasureProcess()
        self.server.progress.connect(self._server_event)
        self.server.ended.connect(self._server_ended)
        self.process = MeasureProcess()
        self.process.progress.connect(self._run_event)
        self.process.ended.connect(self._run_ended)
        self.plan: list[Scenario] = []
        self.position = 0
        self.confirmed = False
        self.results: dict[str, list[RunMetrics]] = {}
        self._mbps: float | None = None
        self._searched = False
        self.closed = False
        self._check = QTimer(self)
        self._check.setInterval(CHECK_MS)
        self._check.timeout.connect(self.background.look)
        self._build()

    @property
    def running(self) -> bool:
        """A comparison is going on, even between two rounds."""
        return self.position < len(self.plan)

    # --- layout ---------------------------------------------------------------------------------

    def _build(self) -> None:
        self.add(
            header(
                tr("Rede local"),
                tr(
                    "Meça o seu Wi-Fi sem a operadora no meio. Outro computador, no cabo, serve de "
                    "parceiro, e este mede contra ele."
                ),
            )
        )
        sides = grid(2, 14)
        sides.addWidget(self._measure_card(), 0, 0)
        sides.addWidget(self._server_card(), 0, 1)
        self.add(sides)
        self.add(self._round_card())
        self.body.addStretch(1)
        self._show_server(None)

    def _measure_card(self) -> Card:
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(tr("Medir deste computador"), "h3"))
        card.add(label(tr("Parceiro"), "label"))
        self.partner = Combo()
        self.partner.setAccessibleName(tr("Computador parceiro"))
        self.partner.setMinimumWidth(220)
        self.search = button(tr("Procurar"), on_click=self._search)
        card.add(row(self.partner, self.search, None))
        self.partner_note = label("", "small")
        card.add(self.partner_note)
        self.address = QLineEdit()
        self.address.setPlaceholderText(tr("Endereço, ex.: 192.168.0.10"))
        self.address.setAccessibleName(tr("Endereço do parceiro"))
        self.address.hide()
        self.address.textChanged.connect(self._ready)
        card.add(self.address)
        card.add(label(tr("Código mostrado no parceiro"), "label"))
        self.code = QLineEdit()
        self.code.setAccessibleName(tr("Código mostrado no parceiro"))
        self.code.setPlaceholderText("482 913")
        self.code.setMaximumWidth(140)
        self.code.textChanged.connect(self._ready)
        card.add(self.code)
        card.add(label(tr("Cenário"), "label"))
        self.first = NameCombo()
        self.first.setAccessibleName(tr("Cenário a medir"))
        card.add(self.first)
        card.add(label(tr("Onde"), "label"))
        self.room = RoomCombo(self.ctx)
        self.room.chosen.connect(self._room_chosen)
        card.add(self.room)
        card.add(label(tr("Comparar com"), "label"))
        self.second = NameCombo()
        self.second.setAccessibleName(tr("Comparar com"))
        card.add(self.second)
        self.plan_note = label("", "small")
        card.add(self.plan_note)
        for combo in (self.first, self.second, self.partner):
            combo.currentIndexChanged.connect(self._ready)
        self.start_button = button(tr("Começar"), "primary", on_click=self.start)
        card.body.addStretch(1)
        card.add(row(self.start_button, None))
        return card

    def _server_card(self) -> Card:
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(tr("Ser o parceiro"), "h3"))
        self.server_text = label("", "muted")
        card.add(self.server_text)
        self.server_code = tabular(label("", "live", wrap=False))
        self.server_code.setAccessibleName(tr("Código deste parceiro"))
        card.add(self.server_code)
        self.server_note = label("", "small")
        card.add(self.server_note)
        card.body.addStretch(1)
        self.server_button = button(tr("Ligar"), on_click=self._toggle_server)
        card.add(row(self.server_button, None))
        return card

    def _round_card(self) -> Card:
        card = self.round_card = Card(margins=(24, 20, 24, 20))
        self.round_title = label("", "h3")
        self.round_text = label("", "lead")
        self.round_note = label("", "muted")
        self.round_bar = QProgressBar()
        self.round_bar.setAccessibleName(tr("Progresso da comparação"))
        self.go = button(tr("Estou pronto"), "primary", on_click=self._confirm)
        self.stop_button = button(tr("Parar"), on_click=self.stop)
        self.see = button(tr("Ver a comparação"), "primary", on_click=self._see_comparison)
        self.chart = charts.DotStrip(
            self.ctx.tokens, "Mbps", title=tr("Velocidade na rede local em cada rodada")
        )
        self.table_link = link(tr("Ver como tabela"), self._table)
        for item in (self.round_title, self.round_bar, self.round_text, self.round_note):
            card.add(item)
        card.add(self.chart)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        for button_ in (self.go, self.see, self.stop_button):
            actions.addWidget(button_)
        actions.addStretch(1)
        actions.addWidget(self.table_link)
        card.add(actions)
        card.hide()
        return card

    # --- choices --------------------------------------------------------------------------------

    def refresh(self) -> None:
        if self.running:
            return
        scenarios = self.ctx.db.scenarios.list()
        chosen = self.first.currentData(), self.second.currentData()
        active = self.ctx.active_scenario()
        for combo in (self.first, self.second):
            combo.blockSignals(True)
            combo.clear()
        self.second.addItem(tr("Nada: só medir uma vez"), None)
        for scenario in scenarios:
            self.first.addItem(scenario.title, scenario.id)
            self.second.addItem(scenario.title, scenario.id)
        self.first.setCurrentIndex(
            max(0, self.first.findData(chosen[0] or (active.id if active else None)))
        )
        self.second.setCurrentIndex(max(0, self.second.findData(chosen[1])))
        for combo in (self.first, self.second):
            combo.blockSignals(False)
        self._ready()
        if not self._searched:
            self._search()

    def _search(self) -> None:
        self._searched = True
        self.search.setEnabled(False)
        self.partner_note.setText(tr("Procurando na rede…"))
        self.partner_note.show()
        self.background.search()

    def _partners_found(self, found: list[Partner]) -> None:
        if self.closed:
            return
        self.search.setEnabled(True)
        self.partner.blockSignals(True)
        self.partner.clear()
        for partner in found:
            place = tr("no cabo") if partner.medium == "ethernet" else tr("no Wi-Fi")
            text = f"{partner.name}, {place}" if partner.medium else partner.name
            self.partner.addItem(text, f"{partner.address}:{partner.port}")
        self.partner.addItem(tr("Digitar o endereço…"), None)
        self.partner.blockSignals(False)
        if not found:
            note = tr(
                "Nenhum parceiro ligado na rede. No outro computador, abra esta tela e clique em "
                "Ligar."
            )
        elif found[0].medium == "wifi":
            note = tr("O parceiro está no Wi-Fi: ligue-o por cabo, ou o teste mistura os dois.")
        else:
            note = ""
        self.partner_note.setText(note)
        self.partner_note.setVisible(bool(note))
        self._ready()

    def _where(self) -> str:
        return str(self.partner.currentData() or self.address.text().strip())

    def _chosen(self) -> tuple[Scenario | None, Scenario | None]:
        db = self.ctx.db
        first = db.scenarios.get(str(self.first.currentData()))
        second = db.scenarios.get(str(self.second.currentData()))
        return first, None if second is None or second == first else second

    def _room_chosen(self, room: str | None) -> None:
        scenario = self._chosen()[0]
        if scenario is not None:
            self.ctx.go_to_room(scenario, room)

    def _ready(self, *_: object) -> None:
        self.address.setVisible(self.partner.count() > 0 and self.partner.currentData() is None)
        first, second = self._chosen()
        self.room.fill(first, self.ctx.room_of(first) if first else None)
        code = protocol.clean_code(self.code.text())
        fits = len(code) == protocol.CODE_DIGITS and bool(self._where()) and first is not None
        self.start_button.setEnabled(fits and not self.running and not self.ctx.measuring())
        if first is None or second is None:
            self.plan_note.setText(tr("Uma medição de menos de um minuto."))
            return
        total = 2 * guide.ROUNDS_EACH
        minutes = round(total * (PROFILES[Profile.LAN].planned_s + 25) / 60)
        self.plan_note.setText(
            tr(
                "{n} rodadas alternadas, uns {minutes} minutos. A cada rodada o app espera você "
                "trocar de conexão."
            ).format(n=total, minutes=minutes)
        )

    # --- being the partner ----------------------------------------------------------------------

    def _toggle_server(self) -> None:
        if self.server.running:
            self.server.cancel()
            return
        self.server_button.setEnabled(False)
        self.server.start(["serve", "--json", "--control"])

    def _server_event(self, event: dict[str, Any]) -> None:
        match event.get("event"):
            case "serving":
                self._show_server(str(event["code"]))
            case "client":
                self.server_note.setText(
                    tr("Atendendo {address}.").format(address=event["address"])
                )
            case "wrong_code":
                self.server_note.setText(tr("Alguém digitou um código errado."))
            case "stopped":
                self._stop_reason = event.get("reason")

    _stop_reason: object = None

    def _server_ended(self, code: int, errors: str) -> None:
        if self.closed:
            return
        self._show_server(None)
        if self._stop_reason == "wrong_codes":
            self.server_note.setText(tr("Desligado: muitos códigos errados. Ligue de novo."))
        elif self._stop_reason == "idle":
            self.server_note.setText(tr("Desligado: ninguém usou por meia hora."))
        elif code != 0 and errors:
            self.server_note.setText(errors.splitlines()[-1].removeprefix("Erro: "))
        self._stop_reason = None

    def _show_server(self, code: str | None) -> None:
        on = code is not None
        self.server_button.setEnabled(True)
        self.server_button.setText(tr("Desligar") if on else tr("Ligar"))
        self.server_code.setText(f"{code[:3]} {code[3:]}" if code else "")
        self.server_code.setVisible(on)
        self.server_text.setText(
            tr("Digite este código no outro computador e deixe esta janela aberta.")
            if on
            else tr(
                "Para o computador ligado ao roteador por cabo. Ele fica esperando, só dentro da "
                "sua rede, e desliga sozinho se for esquecido."
            )
        )
        self.server_note.setText(tr("Esperando o outro computador…") if on else "")

    # --- the rounds -----------------------------------------------------------------------------

    def start(self) -> None:
        first, second = self._chosen()
        if first is None or self.running or self.ctx.measuring():
            return
        self.plan = guide.rounds(first, second)
        self.position = 0
        self.confirmed = second is None
        self.results = {first.id: []}
        if second is not None:
            self.results[second.id] = []
        self.round_bar.setRange(0, len(self.plan))
        self.round_card.show()
        self.see.hide()
        self._ready()
        self._next_round()
        QTimer.singleShot(0, self.round_card, lambda: self.ensureWidgetVisible(self.round_card))

    def _next_round(self) -> None:
        self.round_bar.setValue(self.position)
        if self.position >= len(self.plan):
            self._finished()
            return
        scenario = self.plan[self.position]
        if len(self.plan) > 1:
            self.round_title.setText(
                tr("Rodada {n} de {total}: {title}").format(
                    n=self.position + 1, total=len(self.plan), title=scenario.title
                )
            )
        else:
            self.round_title.setText(scenario.title)
        self.round_text.setText(tr("Conferindo a conexão…"))
        self.round_note.setText("")
        self.stop_button.show()
        self.go.hide()
        self._draw()
        self.background.look()
        self._check.start()

    def _other_moved(self, *_: object) -> None:
        """A campaign measures in the middle of the rounds: this one waits for it."""
        if self._held is not None:
            self.round_note.setText(f"{self.ctx.going.doing()}.")

    def _other_ended(self, _: object) -> None:
        held, self._held = self._held, None
        if held is not None and self.plan:
            self._measure(held)

    def _connection_seen(self, context: NetContext | None) -> None:
        if self.closed or not self.running or self.process.running:
            return
        scenario = self.plan[self.position]
        problem = None if context is None else guide.mismatch(scenario, context)
        name = guide.connection_name(scenario)
        if problem is not None:
            self.round_text.setText(tr("Conecte este computador a: {name}.").format(name=name))
            self.round_note.setText(
                problem + " " + tr("O app continua sozinho quando a conexão mudar.")
            )
            self.go.hide()
            return
        if not self._sure(context):
            self.round_text.setText(
                tr("Prepare “{title}” e clique em Estou pronto.").format(title=scenario.title)
            )
            self.round_note.setText(
                tr("O app não consegue ver sozinho a diferença entre os dois cenários.")
            )
            self.go.show()
            return
        self._check.stop()
        self._measure(scenario)

    def _sure(self, context: NetContext | None) -> bool:
        """Whether the computer is known to be where this round needs it."""
        if self.confirmed or len(self.plan) < 2:
            return True
        return context is not None and guide.tells_apart(self.plan[0], self.plan[1])

    def _confirm(self) -> None:
        self.confirmed = True
        self.go.hide()
        self.background.look()

    def _measure(self, scenario: Scenario) -> None:
        self.go.hide()
        self._mbps = None
        if self.ctx.going.look():
            self._held = scenario
            self.round_text.setText(
                tr("{who}. Esta rodada começa em seguida.").format(who=self.ctx.going.who())
            )
            self._other_moved()
            return
        self.round_text.setText(tr("Medindo contra o parceiro…"))
        self.round_note.setText("")
        arguments = run_arguments(
            scenario_id=scenario.id,
            profile=Profile.LAN,
            db_path=self.ctx.db_path,
            room=self.room.room,
            simulate=self.ctx.simulate,
            sim_preset=self.ctx.sim_preset,
            sim_scale=self.ctx.sim_scale,
        )
        code = protocol.clean_code(self.code.text())
        self.process.start([*arguments, "--partner", self._where(), "--code", code])

    def _run_event(self, event: dict[str, Any]) -> None:
        if event.get("event") != "throughput":
            return
        down = event.get("direction") == str(Direction.DOWNLOAD)
        speed = textfmt.mbps(event.get("mbps"))
        text = tr("Recebendo a {speed}") if down else tr("Enviando a {speed}")
        self.round_note.setText(text.format(speed=speed))

    def _run_ended(self, code: int, errors: str) -> None:
        if self.closed or not self.plan:
            return  # stopped by the person
        if code == BUSY and self.ctx.going.look():
            self._measure(self.plan[self.position])  # somebody else began in the same second
            return
        run_id = self.process.run_id
        bundle = self.ctx.db.runs.bundle(run_id, samples=False) if run_id else None
        if bundle is None or bundle.run.status is not RunStatus.OK:
            reason = errors.splitlines()[-1].removeprefix("Erro: ") if errors else ""
            self._failed(reason or tr("O parceiro parou de responder."))
            return
        self.results[bundle.run.scenario_id].append(run_metrics(bundle))
        self.position += 1
        self.confirmed = len(self.plan) < 2
        self.ctx.data_changed.emit()
        self._next_round()

    def _failed(self, reason: str) -> None:
        self._end()
        self.round_title.setText(tr("O teste parou"))
        self.round_text.setText(reason[:1].upper() + reason[1:])
        self.round_note.setText(tr("O que já foi medido ficou guardado."))

    def stop(self) -> None:
        self.process.cancel()
        self._failed(tr("Você parou o teste."))

    def _end(self) -> None:
        self._check.stop()
        self._held = None
        self.plan = []
        self.position = 0
        self.stop_button.hide()
        self.go.hide()
        self._ready()
        self.over.emit()

    def _finished(self) -> None:
        plan = self.plan
        self._draw()
        self._end()
        first = plan[0]
        if len(plan) == 1:
            m = self.results[first.id][0]
            self.round_title.setText(first.title)
            self.round_text.setText(lan_sentence(m))
            self.round_note.setText(tr("A medição está no histórico, como Rede local."))
            return
        second = plan[1]
        self._pair = (first.id, second.id)
        found = compare(
            self.results[first.id],
            self.results[second.id],
            name_a=first.title,
            name_b=second.title,
        )
        self.round_title.setText(tr("Pronto"))
        self.round_text.setText(found.summary(first.title, second.title))
        speeds = found.metrics[0]
        self.round_note.setText(speeds.sentence(first.title, second.title))
        self.see.show()

    _pair: tuple[str, str] = ("", "")

    def _see_comparison(self) -> None:
        self.compare_requested.emit(*self._pair)

    # --- what was measured ----------------------------------------------------------------------

    def _draw(self) -> None:
        groups = []
        for index, (scenario_id, items) in enumerate(self.results.items()):
            scenario = self.ctx.db.scenarios.get(scenario_id)
            values = [m.lan_download_mbps for m in items if m.lan_download_mbps is not None]
            if scenario is not None:
                color = scenario_color(scenario.color, index)
                groups.append(charts.Group(scenario.title, color, values))
        self.chart.set_groups(groups)
        anything = any(g.values for g in groups) and len(groups) > 1
        self.chart.setVisible(anything)
        self.table_link.setVisible(anything)

    def _table(self) -> None:
        from ispbench.gui import dialogs

        dialogs.show_table(self, tr("Velocidade na rede local em cada rodada"), self.chart)

    def shut_down(self) -> None:
        """The window is closing: neither the server nor a round outlives it, and an answer still
        on its way finds nobody."""
        self.closed = True  # what is already in Qt's queue still gets here
        self._check.stop()
        self.plan = []
        self.process.cancel()
        self.server.cancel()


def lan_sentence(m: RunMetrics) -> str:
    """``Dentro de casa, este computador recebe a 640 Mbps e envia a 580 Mbps.``"""
    if m.lan_download_mbps is None and m.lan_upload_mbps is None:
        return tr("O teste contra o parceiro não chegou ao fim.")
    return tr("Dentro de casa, este computador recebe a {down} e envia a {up}.").format(
        down=textfmt.mbps(m.lan_download_mbps), up=textfmt.mbps(m.lan_upload_mbps)
    )


__all__ = ["LanPage", "lan_sentence"]
