"""Medindo: the run as it happens. Of this window, read from the events of ``ispbench run --progress
json``; of a campaign, or of another terminal, from what it tells (``ispbench.gui.going``)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QVBoxLayout

from ispbench import textfmt
from ispbench.domain import Profile, Scenario, WifiStandard
from ispbench.gui import charts
from ispbench.gui.context import AppContext
from ispbench.gui.measure import BUSY, MeasureProcess, failure_text, run_arguments
from ispbench.gui.widgets import Card, HeroFrame, Page, announce, button, label, row, tabular
from ispbench.i18n import N_, tr
from ispbench.labels import STANDARD_LABELS
from ispbench.runner.live import Pace
from ispbench.services import band_text, signal_word

STEPS = {
    "prepare": N_("Preparação"),
    "idle": N_("Latência"),
    "download": N_("Download"),
    "upload": N_("Upload"),
    "dns": N_("DNS"),
    "route": N_("Rota"),
    "micro": N_("Microcortes"),
    "services": N_("Serviços"),
    "surroundings": N_("Redes em volta"),
}
APART = "&nbsp;&nbsp;&nbsp; "
"""Between two steps. The last space lets the line break, in a window that is not wide."""
PHASE_TO_STEP = {**{step: step for step in STEPS}, "stability": "idle"}
STATUS_TEXT = {
    "ok": N_("concluída"),
    "partial": N_("concluída em parte"),
    "failed": N_("falhou"),
    "cancelled": N_("interrompida"),
}


class MeasuringPage(Page):
    done = Signal(str, str, str)
    """Run id, status and purpose (``test`` or ``diagnosis``)."""
    failed = Signal(str)
    late = Signal(str)
    """Somebody else took the turn first. The purpose of the run that did not begin."""
    instead = Signal()
    """End the run on the screen, and measure for the person now."""
    given_up = Signal()
    """The person no longer wants to measure after the run on the screen."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.process = MeasureProcess()
        self.process.progress.connect(self._on_event)
        self.process.ended.connect(self._on_ended)
        self.purpose = "test"
        self.scenario: Scenario | None = None
        self.following = False
        """The run on the screen is of somebody else."""
        self.pace = Pace()
        self._quiet = False
        """Taking in many events at once: only what is left at the end is drawn."""
        self._shown = "latency"
        self._now = "—"
        self._phase = "prepare"
        self._done_steps: set[str] = set()
        self._probes: dict[str, list[tuple[float, float | None]]] = {}
        self._speed: dict[str, list[tuple[float, float | None]]] = {"download": [], "upload": []}
        self._last: dict[str, float | None] = {}
        self._lost = 0
        self._run_id: str | None = None
        self._status: str | None = None
        self._on_wifi = False
        self._names: list[str] = []
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._tick)
        self._build()

    @property
    def running(self) -> bool:
        return self.process.running

    # --- layout ---------------------------------------------------------------------------------

    def _build(self) -> None:
        t = self.ctx.tokens
        hero = HeroFrame(self.ctx.tokens)
        layout = QVBoxLayout(hero)
        layout.setContentsMargins(32, 26, 200, 26)
        layout.setSpacing(14)
        self.kicker = label(tr("Medindo"), "small")
        self.heading = label("", "h3")
        self.cancel_button = button(tr("Cancelar"))
        self.cancel_button.setObjectName("ctaSecondary")
        self.cancel_button.clicked.connect(self.cancel)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(self.kicker)
        titles.addWidget(self.heading)
        top = QHBoxLayout()
        top.addLayout(titles, 1)
        top.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(top)

        self.legs_line = label("", rich=True)
        self.legs_line.hide()
        layout.addWidget(self.legs_line)
        self.steps = label("", rich=True)
        self.steps.setAccessibleName(tr("Etapas da medição"))
        layout.addWidget(self.steps)

        self.value = tabular(label("—", "live", wrap=False))
        self.value.setAccessibleName(tr("Valor medido agora"))
        self.caption = label("", "muted")
        layout.addSpacing(6)
        layout.addWidget(self.value)
        layout.addWidget(self.caption)
        layout.addSpacing(6)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setAccessibleName(tr("Progresso da medição"))
        layout.addWidget(self.bar)
        self.time_left = label("", "small")
        layout.addWidget(self.time_left)
        self.add(hero)

        self.turn = Card(role="noticeBar", margins=(20, 14, 20, 14))
        self.turn_text = label(tr("A sua medição começa sozinha quando esta terminar."), "strong")
        self.turn_note = label("", "small")
        self.instead_button = button(tr("Medir agora"), "primary", on_click=self._instead)
        self.instead_button.setToolTip(
            tr("Interrompe esta medição e começa a sua. O que ela já mediu fica guardado.")
        )
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self.turn_text)
        words.addWidget(self.turn_note)
        line = row(
            button(tr("Desistir da minha"), on_click=self.given_up.emit), self.instead_button
        )
        line.insertLayout(0, words, 1)
        self.turn.add(self.fold(line, inside=40))
        self.turn.hide()
        self.add(self.turn)

        card = Card()
        self.chart_title = label(tr("Ao vivo"), "h3")
        card.add(self.chart_title)
        self.chart = charts.LineChart(
            t,
            "ms",
            x_format=lambda x: f"{textfmt.number(x, 1)} s",
            x_axis=charts.seconds_axis,
            gap=3,
            empty_text=tr("Aguardando as primeiras respostas…"),
            min_height=230,
            title=tr("Gráfico ao vivo"),
        )
        card.add(self.chart, 1)
        self.facts = label("", "muted")
        card.add(self.facts)
        self.add(card)

        info = Card(role="quiet", margins=(16, 12, 16, 12))
        self.context_line = label("", wrap=True)
        info.add(self.context_line)
        self.tip = label("", "small")
        info.add(self.tip)
        self.add(info)
        self.body.addStretch(1)

    # --- running --------------------------------------------------------------------------------

    def start(
        self,
        scenario: Scenario,
        profile: Profile,
        purpose: str,
        *,
        via: str = "auto",
        legs: int = 1,
        room: str | None = None,
    ) -> None:
        """``via``: by which connection, or ``all``, in ``legs`` runs, one after the other."""
        ctx = self.ctx
        self.scenario = scenario
        self.purpose = purpose
        self._begin(profile, legs)
        self.following = False
        self.wait_turn(False)
        self.kicker.setText(
            tr("Descobrindo o que está lento") if purpose == "diagnosis" else tr("Medindo")
        )
        self.heading.setText(f"{scenario.title} · {room}" if room else scenario.title)
        self.cancel_button.setText(tr("Cancelar"))
        self.cancel_button.setToolTip("")
        self.tip.setText(tr("Dica: durante o teste, evite usar a internet em outros aparelhos."))
        arguments = run_arguments(
            scenario_id=scenario.id,
            profile=profile,
            db_path=ctx.db_path,
            via=via,
            room=room,
            simulate=ctx.simulate,
            sim_preset=ctx.sim_preset,
            sim_scale=ctx.sim_scale,
        )
        self.process.start(arguments)
        self._timer.start()

    def _begin(self, profile: Profile, legs: int) -> None:
        self.profile = profile
        self.pace = Pace(planned_s=75.0 if profile is Profile.QUICK else 260.0, legs=legs)
        self._run_id = self._status = None
        self._names = []
        self._new_leg()
        self.legs_line.hide()
        self.cancel_button.setEnabled(True)

    def follow(self) -> None:
        """Show the run of somebody else from now on. What it tells arrives by ``hear``."""
        about = self.ctx.going.about
        if about is None or self.running:
            return
        self.scenario = self.ctx.db.scenarios.get(about.scenario_id)
        self.purpose = "test"
        profile = Profile(about.profile) if about.profile in set(Profile) else Profile.STANDARD
        self._begin(profile, about.legs)
        self.following = True
        self.kicker.setText(self.ctx.going.who())
        self.heading.setText(" · ".join(x for x in (about.scenario, about.room) if x))
        self.cancel_button.setText(tr("Interromper"))
        self.cancel_button.setToolTip(
            tr("O que já foi medido fica guardado. A campanha continua no próximo horário.")
            if about.campaign_id else tr("O que já foi medido fica guardado.")
        )  # fmt: skip
        self.tip.setText(
            tr("Vai medir à vontade? Em Campanhas dá para pausar todas por 1 hora.")
            if about.campaign_id
            else tr("Dica: durante o teste, evite usar a internet em outros aparelhos.")
        )
        self._timer.start()

    def hear(self, events: list[dict[str, Any]]) -> None:
        """What the run being followed told. Hours of it may come at once, when the app opens in
        the middle: everything is taken in, and only how it is now is drawn."""
        if not self.following:
            return
        self._quiet = True
        try:
            for event in events:
                self._on_event(event)
        finally:
            self._quiet = False
        if self.isVisible():
            self._draw()

    def over(self) -> None:
        """The run being followed ended."""
        self.following = False
        self._timer.stop()
        self.wait_turn(False)

    def wait_turn(self, waiting: bool) -> None:
        """Whether the person's own run begins when this one ends."""
        self.turn.setVisible(waiting)
        self.cancel_button.setHidden(waiting)  # "Medir agora" is what ends it then
        if waiting:
            self.instead_button.setEnabled(True)
            self._tick()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        super().showEvent(event)
        if self.following:
            self._draw()
            self._tick()

    def _draw(self) -> None:
        self._render_steps()
        self.value.setText(self._now)
        if self._shown == "latency":
            self._chart_latency()
        else:
            self._chart_speed(self._shown)
        self._facts()

    def _say(self, value: str) -> None:
        self._now = value
        if not self._quiet:
            self.value.setText(value)

    def _new_leg(self) -> None:
        """A run starts from nothing: the first one, or the next connection of the same test."""
        self._shown = "latency"
        self._phase = "prepare"
        self._done_steps = set()
        self._probes = {}
        self._speed = {"download": [], "upload": []}
        self._last = {}
        self._lost = 0
        self._on_wifi = False
        self._say("—")
        self.caption.setText(tr("Preparando: vendo a conexão e escolhendo o servidor…"))
        self.context_line.setText(tr("Lendo a conexão deste computador…"))
        self.facts.setText("")
        self.chart.unit = "ms"
        self.chart.set_series([])
        self._render_steps()

    def _next_connection(self, event: dict[str, Any]) -> None:
        t = self.ctx.tokens
        self._names.append(tr(str(event.get("name") or "")))
        self._new_leg()
        now = len(self._names)
        parts = [f"<span style='color:{t.sidebar_muted}'>✓&nbsp;{n}</span>"
                 for n in self._names[:-1]]  # fmt: skip
        parts.append(
            f"<span style='color:{t.accent}; font-weight:700'>●&nbsp;{self._names[-1]}</span>"
        )
        count = tr("conexão {n} de {total}").format(n=now, total=self.pace.legs)
        parts.append(f"<span style='color:{t.sidebar_muted}'>{count}</span>")
        self.legs_line.setText(APART.join(parts))
        self.legs_line.setAccessibleName(f"{self._names[-1]}, {count}")
        self.legs_line.show()

    def _instead(self) -> None:
        self.instead_button.setEnabled(False)
        self.instead.emit()

    def cancel(self) -> None:
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText(tr("Cancelando…"))
        self.caption.setText(tr("Interrompendo; o que já foi medido fica guardado."))
        if self.following:
            self.ctx.going.stop()
        else:
            self.process.cancel()

    def _steps_for_profile(self) -> list[str]:
        steps = ["prepare", "idle", "download", "upload", "dns"]
        if getattr(self, "profile", Profile.QUICK) is not Profile.QUICK:
            steps.append("route")
        steps.append("micro")
        if self.ctx.config.services_on:
            steps.append("services")
        if self._on_wifi:
            steps.append("surroundings")
        return steps

    def _render_steps(self) -> None:
        if self._quiet:
            return
        t = self.ctx.tokens
        parts = []
        current = PHASE_TO_STEP.get(self._phase)
        for step in self._steps_for_profile():
            name = tr(STEPS[step]).replace(" ", "&nbsp;")
            if step in self._done_steps:
                parts.append(f"<span style='color:{t.sidebar_muted}'>✓&nbsp;{name}</span>")
            elif step == current:
                parts.append(
                    f"<span style='color:{t.accent}; font-weight:700'>●&nbsp;{name}</span>"
                )
            else:
                parts.append(f"<span style='color:{t.sidebar_muted}'>○&nbsp;{name}</span>")
        self.steps.setText(APART.join(parts))
        done = [tr(STEPS[s]) for s in self._steps_for_profile() if s in self._done_steps]
        now = tr(STEPS[current]) if current else ""
        self.steps.setAccessibleDescription(
            tr("Concluídas: {done}. Agora: {now}.").format(done=", ".join(done) or "—", now=now)
        )

    def _on_event(self, event: dict[str, Any]) -> None:
        kind = event.get("event")
        seconds = event.get("t_ms", 0) / 1000
        self.pace.hear(event)
        if kind == "connection_started":
            self._next_connection(event)
        elif kind == "run_started":
            self._run_id = self._run_id or event.get("run_id")
        elif kind == "phase_started":
            phase = str(event.get("phase"))
            if phase in PHASE_TO_STEP:
                self._phase = phase
                self._render_steps()
                self._phase_caption(phase)
        elif kind == "waiting":
            self.caption.setText(
                tr("Esperando a internet deste computador ficar livre: {speed} em uso").format(
                    speed=textfmt.mbps(event.get("mbps"))
                )
            )
            self._say("—")
        elif kind == "phase_finished":
            step = PHASE_TO_STEP.get(str(event.get("phase")))
            if step:
                self._done_steps.add(step)
                self._render_steps()
        elif kind == "latency":
            rtt = event.get("rtt_ms")
            target = event.get("target")
            if rtt is None:
                self._lost += 1
            if event.get("ip_version") == 4 and target in ("gateway", "cloudflare"):
                self._last[str(target)] = rtt
            if target == "cloudflare" and event.get("ip_version") == 4:
                probe = str(event.get("probe") or "icmp")
                self._probes.setdefault(probe, []).append((seconds, rtt))
                if self._phase in ("idle", "stability", "prepare", "route", "micro") and probe == (
                    "icmp" if "icmp" in self._probes else probe
                ):
                    self._show_latency(rtt)
            elif target == "dns-system" and self._phase == "dns":
                self._say(textfmt.ms(rtt) if rtt is not None else tr("sem resposta"))
            self._facts()
        elif kind == "throughput":
            direction = str(event.get("direction"))
            mbps = event.get("mbps")
            if direction in self._speed:
                self._speed[direction].append((seconds, mbps))
                self._say(textfmt.mbps(mbps))
                self._chart_speed(direction)
        elif kind == "context":
            self._show_context(event)
        elif kind == "finished":
            # Of a test through several connections, the first run speaks for all: its result
            # shows the others beside it.
            self._status = self._status or event.get("status")
            self._run_id = self._run_id or event.get("run_id")

    @property
    def _latency(self) -> list[tuple[float, float | None]]:
        """The reference target's probes of one kind: ICMP when the system allows it, else TCP
        (both run side by side, and mixing them would draw a zigzag)."""
        return self._probes.get("icmp") or self._probes.get("tcp") or []

    def _phase_caption(self, phase: str) -> None:
        captions = {
            "prepare": tr("Preparando: vendo a conexão e escolhendo o servidor…"),
            "idle": tr("Latência agora, com a conexão parada"),
            "stability": tr("Latência agora, com a conexão parada"),
            "download": tr("Download agora"),
            "upload": tr("Upload agora"),
            "dns": tr("Tempo de resposta do DNS agora"),
            "route": tr("Traçando o caminho até a internet…"),
            "micro": tr("Procurando cortes curtos, que travam chamadas e jogos"),
            "services": tr("Vendo se os serviços do dia a dia atendem de perto…"),
            "surroundings": tr("Contando as redes Wi-Fi em volta…"),
        }
        self.caption.setText(captions.get(phase, ""))
        if not self._quiet:
            announce(self, self.caption.text())
        if phase in ("download", "upload", "dns", "route", "services", "surroundings"):
            self._say("—")
        if phase in ("download", "upload"):
            self._chart_speed(phase)
        elif phase in ("idle", "stability", "micro"):
            self._chart_latency()

    def _show_latency(self, rtt: float | None) -> None:
        self._say(textfmt.ms(rtt) if rtt is not None else tr("sem resposta"))
        self._chart_latency()

    def _chart_latency(self) -> None:
        self._shown = "latency"
        if self._quiet:
            return
        self.chart_title.setText(tr("Latência até a internet"))
        self.chart.unit = "ms"
        self.chart.set_series(
            [charts.Series(tr("Latência"), list(self._latency), self.ctx.tokens.chart_main)]
        )

    def _chart_speed(self, direction: str) -> None:
        self._shown = direction
        if self._quiet:
            return
        t = self.ctx.tokens
        self.chart.unit = "Mbps"
        self.chart_title.setText(tr("Velocidade"))
        series = [charts.Series(tr("Download"), list(self._speed["download"]), t.chart_main)]
        if self._speed["upload"] or direction == "upload":
            series.append(
                charts.Series(
                    tr("Upload"), list(self._speed["upload"]), t.chart_second, dashed=True
                )
            )
        for item in series:
            item.dots = False
        self.chart.set_series(series)

    def _facts(self) -> None:
        if self._quiet:
            return
        parts = [
            tr("Roteador {value}").format(value=textfmt.ms(self._last.get("gateway"))),
            tr("Internet {value}").format(value=textfmt.ms(self._last.get("cloudflare"))),
        ]
        if self._lost:
            parts.append(tr("{n} sem resposta").format(n=self._lost))
        self.facts.setText(" · ".join(parts))

    def _show_context(self, event: dict[str, Any]) -> None:
        wifi = event.get("wifi")
        if isinstance(wifi, dict):
            self._on_wifi = True
            self._render_steps()
            parts = []
            standard = wifi.get("standard")
            parts.append(STANDARD_LABELS[WifiStandard(standard)] if standard else tr("Wi-Fi"))
            if wifi.get("band_ghz"):
                parts.append(band_text(float(wifi["band_ghz"])))
            if wifi.get("channel"):
                parts.append(tr("canal {n}").format(n=wifi["channel"]))
            if wifi.get("width_mhz"):
                parts.append(f"{wifi['width_mhz']} MHz")
            rssi = wifi.get("rssi_dbm")
            if rssi is not None:
                word = signal_word(float(rssi))
                parts.append(
                    tr("sinal {dbm} dBm ({word})").format(
                        dbm=textfmt.number(float(rssi), 0).replace("-", "\N{MINUS SIGN}"), word=word
                    )
                )
            self.context_line.setText(" · ".join(parts))
        elif event.get("iface_kind") == "ethernet":
            speed = event.get("link_mbps")
            text = tr("Cabo de rede")
            if speed:
                text += " · " + tr("{speed} negociados com o roteador").format(
                    speed=textfmt.mbps(float(speed))
                )
            self.context_line.setText(text)
        elif event.get("interface"):
            self.context_line.setText(tr("Conexão: {name}").format(name=event["interface"]))
        else:
            self.context_line.setText(tr("Sem conexão de rede ativa."))
        if event.get("vpn"):
            self.context_line.setText(
                self.context_line.text() + " · " + tr("VPN ativa: os números incluem a VPN.")
            )

    def _tick(self) -> None:
        self.bar.setValue(round(self.pace.part * 1000))
        left = self.pace.left_s
        text = (
            tr("Cerca de {time} restantes").format(time=textfmt.seconds(left))
            if left > 2
            else tr("Terminando…")
        )
        self.time_left.setText(text)
        self.turn_note.setText(f"{text}.".replace("….", "…"))

    def _on_ended(self, code: int, errors: str) -> None:
        self._timer.stop()
        self.bar.setValue(1000)
        run_id = self._run_id or self.process.run_id
        status = self._status or self.process.status
        if run_id and status:
            self.done.emit(run_id, status, self.purpose)
            return
        if code == BUSY:
            self.late.emit(self.purpose)
            return
        self.failed.emit(failure_text(code, errors))
