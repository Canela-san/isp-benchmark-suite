"""One measurement: the result right after a test, the answer of "Está lento agora?", and the
detail opened from the history. Verdict first, number next, detail last (6.1, rule 2)."""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ispbench import events, targets, textfmt
from ispbench.analysis.diagnosis import Culprit, Diagnosis, diagnose
from ispbench.analysis.dns_advice import dns_advice
from ispbench.analysis.metrics import LABELS, REFERENCES, RunMetrics, local_time, run_metrics
from ispbench.analysis.stability import stability, word
from ispbench.campaigns.courtesy import no_speed_text
from ispbench.domain import (
    Direction,
    EventKind,
    Phase,
    ProbeKind,
    Profile,
    ResultStatus,
    Run,
    RunBundle,
    RunStatus,
    Scenario,
)
from ispbench.domain import flags as run_flags
from ispbench.environment import (
    GROUP_TITLES,
    Change,
    changes,
    connection_names,
    connection_of,
    scene,
)
from ispbench.gui import charts, dialogs, icons, library
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import notice_card
from ispbench.gui.events import note as note_event
from ispbench.gui.pages.lan import lan_sentence
from ispbench.gui.palette import star_color
from ispbench.gui.rooms import RoomCombo
from ispbench.gui.run_card import run_picture, run_text
from ispbench.gui.small_drawings import UsualStrip, usual_text
from ispbench.gui.tags import TagsLine
from ispbench.gui.takeaway import ask_path, write_picture
from ispbench.gui.timeline import CutStrip
from ispbench.gui.widgets import (
    CARD_MARGINS,
    Card,
    ChoiceTile,
    HelpButton,
    MetricTile,
    Page,
    button,
    column,
    grid,
    header,
    hline,
    label,
    least_width,
    level_badge,
    link,
    more,
    row,
    show_if,
    tabular,
    titled,
)
from ispbench.i18n import N_, tr
from ispbench.labels import PROFILE_LABELS
from ispbench.services import (
    Measured,
    fastest_sentence,
    limit_sentence,
    micro_side,
    micro_text,
    plan_sentence,
    plan_share,
    run_verdicts,
    service_distance,
    sides,
    summary_parts,
)
from ispbench.usual import usual

STATUS_PILLS = {
    RunStatus.PARTIAL: N_("Concluída em parte"),
    RunStatus.FAILED: N_("Falhou"),
    RunStatus.CANCELLED: N_("Interrompida"),
}
PROFILE_NAMES = {str(profile): name for profile, name in PROFILE_LABELS.items()}
PROVIDER_NAMES = {
    "cloudflare": "Cloudflare",
    "ndt7": "M-Lab",
    "lan": N_("outro computador da casa"),
}
SEGMENT_OF = {
    Culprit.WIFI: 0,
    Culprit.LOCAL_LINK: 0,
    Culprit.SLOW_CABLE: 0,
    Culprit.ISP: 1,
    Culprit.NO_INTERNET: 1,
}

SERVICE_SCALE_MS = 60.0
"""The bars of the services never fill before this: 8 ms against 6 ms is no difference."""


FIRST_THINGS = {
    Culprit.OFFLINE,
    Culprit.NO_INTERNET,
    Culprit.BACKGROUND,
    Culprit.WIFI,
    Culprit.LOCAL_LINK,
}
"""With any of these, the DNS is not what to look at: every number of the run is off."""


class RunPage(Page):
    test_again = Signal(str)
    compare_dns = Signal()
    compare_sides = Signal(str, str)
    back = Signal()
    deleted = Signal(str)
    """This run went to the trash; its id, to offer the way back."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.run_id: str | None = None
        self.among: Sequence[Run] = ()
        """The list the person came from, which is the one to go through; without one, all of the
        scenario."""
        self.scenario: Scenario | None = None
        self.mode = "result"
        self.older: Run | None = None
        self.newer: Run | None = None
        self.title_edit = QLineEdit()
        self.notes_edit = QPlainTextEdit()

    def show_run(self, run_id: str, mode: str = "result") -> bool:
        """``mode``: ``result``, ``diagnosis`` or ``detail``. False if the run is gone."""
        self.run_id = run_id
        self.mode = mode
        return self.refresh()

    def refresh(self) -> bool:
        self.clear()
        if self.run_id is None:
            return False
        db = self.ctx.db
        bundle = db.runs.bundle(self.run_id, samples=True)
        if bundle is None:
            return False
        scenario = self.scenario = db.scenarios.get(bundle.run.scenario_id)
        metrics = run_metrics(bundle)
        plan = scenario.plan_down_mbps if scenario else None
        found = diagnose(bundle, metrics, plan_down_mbps=plan)

        self.add(self._top(bundle, scenario, metrics))
        together = db.runs.together(bundle.run)
        self.older = self.newer = None
        steps = self._steps(bundle.run) if self.mode == "detail" else []
        if scenario is not None:
            line = self._where(bundle.run, scenario, together)
            for step in steps:
                line.addWidget(step)
            self.add(self.fold(line))
        if bundle.run.ignored:
            self.add(self._ignored())
        if together:
            self.add(self._together(together, scenario))
        if bundle.run.profile is Profile.LAN:
            self.add(label(lan_sentence(metrics), "h2"))
            self.add(self._lan_tiles(metrics))
        else:
            if self.mode == "diagnosis":
                self.add(self._diagnosis(found))
            else:
                verdicts = run_verdicts([Measured.of(bundle)])
                headline, missing = summary_parts(verdicts)
                arrived = plan_sentence(metrics, scenario)
                limit = limit_sentence(metrics, scenario) or no_speed_text(bundle.run.context)
                texts = [label(headline, "h2")]
                texts += [label(x, "lead") for x in (arrived, limit, missing) if x]
                self.add(column(*texts))
            self.add(self._tiles(metrics, scenario, bundle))
            if self.mode != "diagnosis":
                self.add(self._uses(metrics, bundle))
            self.add(self._path(metrics, found))
            told = self.mode == "diagnosis" and found.culprit is Culprit.DNS
            advice = dns_advice([metrics])
            if advice is not None and not told and found.culprit not in FIRST_THINGS:
                self.add(notice_card(self.ctx.tokens, advice, self.compare_dns.emit))
        warnings = self._warnings(bundle)
        if warnings is not None:
            self.add(warnings)
        inside = [
            c for c in (self._micro(metrics, bundle), self._services(metrics)) if c is not None
        ]
        if inside:
            self.add(self.flow(inside, most=2, spacing=16))
        self.add(self._charts(bundle))
        route = self._route(bundle)
        if route is not None:
            self.add(route)
        self.add(self._scene(bundle))
        self.add(self._notes(bundle))
        self.body.addStretch(1)
        self.verticalScrollBar().setValue(0)
        return True

    def _together(self, ids: list[str], scenario: Scenario | None) -> QWidget:
        """The same test through each connection. The rest of the screen is about the chosen
        one."""
        bundles = self.ctx.db.runs.bundles(ids, routes=False)
        names = connection_names([b.run for b in bundles])
        found = [run_metrics(b) for b in bundles]
        best = max((m.download_mbps or 0.0 for m in found), default=0.0)
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        compare = link(tr("Comparar com todas as medições"), self._compare_connections)
        show_if(compare, len({n.split(" · ")[0] for n in names}) > 1)
        layout.addLayout(titled(label(tr("Cada conexão, no mesmo teste"), "h3"), compare))
        sentence = fastest_sentence(list(zip(names, found, strict=True)))
        if sentence:
            layout.addWidget(label(sentence, "lead"))
        tiles = []
        for name, m in zip(names, found, strict=True):
            share = plan_share(m.download_mbps, scenario.plan_down_mbps if scenario else None)
            detail = tr("de download")
            if share is not None:
                detail = tr("de download, {pct} do plano").format(pct=textfmt.pct(share, 0))
            tile = ChoiceTile(
                name,
                textfmt.mbps(m.download_mbps),
                detail,
                share=(m.download_mbps or 0.0) / best if best else None,
                facts=(
                    (tr("Upload"), textfmt.mbps(m.upload_mbps)),
                    (tr("Latência"), textfmt.ms(m.latency_ms)),
                    (tr("Perda"), textfmt.pct(m.loss_pct)),
                    (tr("Bufferbloat"), m.bufferbloat_grade or textfmt.DASH),
                ),
            )
            tile.setChecked(m.run_id == self.run_id)
            tile.clicked.connect(partial(self._look_at, m.run_id))
            tiles.append(tile)
        layout.addLayout(self.flow(tiles, most=min(3, len(tiles)), spacing=12))
        layout.addWidget(
            label(
                tr(
                    "Um teste de cada só mostra este momento. O resto desta tela é da conexão "
                    "escolhida."
                ),
                "small",
            )
        )
        return holder

    def _look_at(self, run_id: str) -> None:
        place = self.verticalScrollBar().value()
        self.show_run(run_id, self.mode)
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(place))

    def _compare_connections(self) -> None:
        if self.scenario is None:
            return
        found = sides(self.ctx.db, self.scenario)
        if len(found) > 1:
            self.compare_sides.emit(found[0].key, found[1].key)

    # --- parts ----------------------------------------------------------------------------------

    def _top(self, bundle: RunBundle, scenario: Scenario | None, m: RunMetrics) -> QHBoxLayout:
        t = self.ctx.tokens
        run = bundle.run
        title = {
            "diagnosis": tr("Está lento agora?"),
            "detail": run.title or tr("Medição"),
        }.get(self.mode, tr("Resultado"))
        when = textfmt.when(m.local_time, year=True)
        profile = tr(PROFILE_NAMES.get(str(run.profile), str(run.profile)))
        kind = connection_of(run)
        subtitle = " · ".join(
            part
            for part in (
                scenario.title if scenario else "",
                kind.name if kind else "",
                when,
                profile,
            )
            if part
        )
        actions: list[QWidget] = []
        if self.mode == "detail":
            actions.append(
                button(
                    tr("Voltar"),
                    "ghost",
                    on_click=self.back.emit,
                    icon_name="chevron-left",
                    tokens=t,
                )
            )
        again = button(
            tr("Testar de novo"),
            "primary",
            icon_name="refresh-cw",
            tokens=t,
            on_click=lambda: self.test_again.emit(
                "diagnosis" if self.mode == "diagnosis" else "test"
            ),
        )
        menu = QMenu()
        if run.profile is not Profile.LAN:
            menu.addAction(tr("Copiar como texto"), partial(self._share, bundle, "text"))
            menu.addAction(tr("Copiar como imagem"), partial(self._share, bundle, "picture"))
            menu.addAction(tr("Salvar imagem…"), partial(self._share, bundle, "file"))
            menu.addSeparator()
        menu.addAction(tr("Mover para outro cenário…"), self._move)
        menu.addAction(
            tr("Voltar a considerar") if run.ignored else tr("Desconsiderar"),
            partial(self._set_ignored, not run.ignored),
        )
        menu.addSeparator()
        menu.addAction(tr("Apagar medição"), self._discard)
        actions += [
            self._star(run), more(menu, tr("Mais ações para esta medição"), t), again,
        ]  # fmt: skip
        layout = header(title, subtitle, *actions)
        if run.status in STATUS_PILLS:
            pill = label(tr(STATUS_PILLS[run.status]), "pill-accent", wrap=False)
            layout.insertWidget(1, pill, 0, Qt.AlignmentFlag.AlignVCenter)
        return layout

    def _share(self, bundle: RunBundle, how: str) -> None:
        """To send to somebody: a friend, or the support of the ISP."""
        item = Measured.of(bundle)
        if how == "text":
            QGuiApplication.clipboard().setText(run_text(item, self.scenario))
            self.ctx.say(tr("Resultado copiado"))
        elif how == "picture":
            QGuiApplication.clipboard().setImage(run_picture(item, self.scenario))
            self.ctx.say(tr("Imagem copiada"))
        else:
            kinds = ((tr("Imagem PNG"), ".png"),)
            path = ask_path(self, tr("Salvar imagem"), tr("resultado"), kinds)
            if path is not None:
                picture = run_picture(item, self.scenario)
                write_picture(self.ctx, self, path, picture, show=True)

    def _where(self, run: Run, scenario: Scenario, together: list[str]) -> QHBoxLayout:
        """In which room it was: easy to forget to change before a test, so easy to change after.
        What was measured in the same test was in the same place."""
        combo = self.room = RoomCombo(self.ctx)
        combo.fill(scenario, run.room)
        combo.setAccessibleName(tr("Em que cômodo foi esta medição"))
        combo.setMinimumWidth(220)

        def change(room: str | None) -> None:
            library.set_room(self.ctx, together or [run.id], room)
            if run.room == self.ctx.room_of(scenario):
                self.ctx.go_to_room(scenario, room)  # corrected here, the next one is there too
            self._again()

        combo.chosen.connect(change)
        return row(label(tr("Onde"), "small", wrap=False), combo, None, spacing=8)

    def _beside(self, run: Run) -> tuple[Run | None, Run | None]:
        """The ones right before and right after this one in time."""
        among = self.among if any(r.id == run.id for r in self.among) else ()
        runs = sorted(
            among or self.ctx.db.runs.select(scenario_id=run.scenario_id),
            key=lambda r: (r.started_at, r.id),
        )
        place = next((n for n, r in enumerate(runs) if r.id == run.id), None)
        if place is None:
            return None, None
        return (
            runs[place - 1] if place else None,
            runs[place + 1] if place + 1 < len(runs) else None,
        )

    def _steps(self, run: Run) -> list[QWidget]:
        """To the run before and to the one after, as the arrow keys do."""
        self.older, self.newer = self._beside(run)
        if self.older is None and self.newer is None:
            return []
        steps: list[QWidget] = []
        for other, name, icon_name, key in (
            (self.older, tr("Anterior"), "chevron-left", "←"),
            (self.newer, tr("Próxima"), "chevron-right", "→"),
        ):
            step = button(name, "ghost", icon_name=icon_name, tokens=self.ctx.tokens)
            if other is None:
                step.setEnabled(False)
            else:
                kind = connection_of(other)
                said = [
                    textfmt.when(local_time(other.started_at, other.local_tz)),
                    kind.name if kind else "",
                ]
                step.setToolTip(" · ".join(x for x in (*said, key) if x))
                step.clicked.connect(partial(self._look_at, other.id))
            if other is self.newer:
                step.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            steps.append(step)
        return steps

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        other = {Qt.Key.Key_Left: self.older, Qt.Key.Key_Right: self.newer}.get(Qt.Key(event.key()))
        if other is not None and self.mode == "detail" and not event.modifiers():
            self._look_at(other.id)
            self.setFocus()
            return
        super().keyPressEvent(event)

    def _ignored(self) -> QFrame:
        """Said at the top: otherwise the averages elsewhere seem to have lost a run."""
        bar = QFrame()
        bar.setProperty("role", "noticeBar")
        line = row(
            label(tr("Desconsiderada: não entra nas médias, nos veredictos nem nas comparações.")),
        )
        line.setContentsMargins(16, 10, 10, 10)
        line.addWidget(
            button(
                tr("Voltar a considerar"),
                on_click=partial(self._set_ignored, False),
            )
        )
        line.setStretch(0, 1)
        bar.setLayout(line)
        return bar

    def _again(self) -> None:
        """Show the run as it is now, without losing a note still being written."""
        title, notes = self.title_edit.text(), self.notes_edit.toPlainText()
        self.refresh()
        self.title_edit.setText(title)
        self.notes_edit.setPlainText(notes)

    def _set_ignored(self, ignored: bool) -> None:
        if self.run_id is not None:
            library.ignore(self.ctx, [self.run_id], ignored)
            self._again()

    def _move(self) -> None:
        if self.run_id is not None and library.move(self.ctx, self, [self.run_id]) is not None:
            self._again()

    def _discard(self) -> None:
        if self.run_id is not None:
            run_id = self.run_id
            library.throw_away(self.ctx, [run_id])
            self.deleted.emit(run_id)

    def _diagnosis(self, found: Diagnosis) -> QWidget:
        t = self.ctx.tokens
        card = Card(margins=(24, 22, 24, 22))
        card.body.setSpacing(10)
        doubt = not found.sure or found.culprit in (Culprit.NO_SPEED, Culprit.DNS)
        color = t.ok if found.good else (t.warning if doubt else t.error)
        symbol = "●" if found.good else ("◐" if doubt else "○")
        mark = label(f"<span style='color:{color}; font-size:22px'>{symbol}</span>", rich=True)
        headline = label(found.title, "h2")
        headline.setAccessibleName(found.title)
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(headline, 1)
        card.add(top)
        card.add(label(found.explanation, "lead"))
        if found.suggestions:
            card.add(label(tr("O que fazer"), "label"))
            for number, suggestion in enumerate(found.suggestions, start=1):
                card.add(label(f"{number}. {suggestion}"))
        if found.culprit is Culprit.DNS:
            compare = button(
                tr("Comparar os DNS"), icon_name="gauge", tokens=t, on_click=self.compare_dns.emit
            )
            card.add(row(compare, None))
        if found.evidence:
            card.add(label(tr("O que o teste viu"), "label"))
            facts = grid(4, 16)
            for index, item in enumerate(found.evidence):
                cell = QVBoxLayout()
                cell.setSpacing(0)
                cell.addWidget(label(item.label, "small"))
                cell.addWidget(label(item.value, "value-small", wrap=False))
                facts.addLayout(cell, index // 4, index % 4)
            card.add(facts)
        if not found.sure:
            card.add(
                label(
                    tr(
                        "A evidência deste teste não é forte. Repita mais perto do roteador, "
                        "ou por cabo, para confirmar."
                    ),
                    "small",
                )
            )
        return card

    def _tiles(self, m: RunMetrics, scenario: Scenario | None, bundle: RunBundle) -> QWidget:
        t = self.ctx.tokens
        holder = QWidget()
        down_share = plan_share(m.download_mbps, scenario.plan_down_mbps if scenario else None)
        up_share = plan_share(m.upload_mbps, scenario.plan_up_mbps if scenario else None)
        bloat = m.bufferbloat_grade or textfmt.DASH
        steady = stability(m)

        def speed_note(direction: Direction, share: float | None) -> str:
            """The share of the plan, or why there is no number."""
            if share:
                return tr("{pct} do plano").format(pct=textfmt.pct(share, 0))
            tests = [x for x in bundle.throughput if x.direction is direction]
            if any(x.status is ResultStatus.OK for x in tests):
                return ""
            return tr("o teste falhou") if tests else tr("não medido")

        tiles = [
            MetricTile(
                tr("Download"),
                textfmt.mbps(m.download_mbps),
                speed_note(Direction.DOWNLOAD, down_share),
                tokens=t,
                help_key="download",
            ),
            MetricTile(
                tr("Upload"),
                textfmt.mbps(m.upload_mbps),
                speed_note(Direction.UPLOAD, up_share),
                tokens=t,
                help_key="upload",
            ),
            MetricTile(
                tr("Latência"),
                textfmt.ms(m.latency_ms),
                tr("p95 de {value}").format(value=textfmt.ms(m.latency_p95_ms))
                if m.latency_p95_ms is not None
                else "",
                tokens=t,
                help_key="latency",
            ),
            MetricTile(
                tr("Estabilidade"),
                f"{textfmt.unit(steady.score, textfmt.SCORE)} · {word(steady.score)}"
                if steady is not None
                else textfmt.DASH,
                tr("jitter de {value}").format(value=textfmt.ms(m.jitter_ms)),
                tokens=t,
                help_key="stability",
            ),
            MetricTile(
                tr("Perda"),
                textfmt.pct(m.loss_pct),
                tr("curta demais para medir a perda")
                if bundle.run.profile is Profile.SWEEP
                else tr("das sondas sem resposta"),
                tokens=t,
                help_key="loss",
            ),
            MetricTile(
                tr("Bufferbloat"),
                bloat,
                tr("+{value} com a rede ocupada").format(value=textfmt.ms(m.bufferbloat_ms))
                if m.bufferbloat_ms is not None
                else tr("precisa do teste de velocidade"),
                tokens=t,
                help_key="bufferbloat",
            ),
        ]
        metrics = ("download_mbps", "upload_mbps", "latency_ms", "stability", None,
                   "bufferbloat_ms")  # fmt: skip
        normal = usual(self.ctx.db, bundle.run)
        for tile, metric in zip(tiles, metrics, strict=True):
            value = m.get(metric) if metric else None
            if metric and value is not None and (found := normal.get(metric)) is not None:
                unit = LABELS[metric][1]
                tile.set_usual(UsualStrip(t, found, value, unit), usual_text(found, unit))
        holder.setLayout(self.flow(tiles, most=3))
        return holder

    def _lan_tiles(self, m: RunMetrics) -> QWidget:
        """Between this computer and the partner, nothing of the internet."""
        t = self.ctx.tokens
        holder = QWidget()
        layout = grid(3, 12)
        holder.setLayout(layout)
        p95 = tr("p95 de {value}").format(value=textfmt.ms(m.partner_p95_ms))
        tiles = (
            (tr("Recebendo"), textfmt.mbps(m.lan_download_mbps), "", "mbps"),
            (tr("Enviando"), textfmt.mbps(m.lan_upload_mbps), "", "mbps"),
            (tr("Latência"), textfmt.ms(m.partner_ms), p95, "latency"),
            (tr("Jitter"), textfmt.ms(m.partner_jitter_ms), "", "jitter"),
            (tr("Perda"), textfmt.pct(m.partner_loss_pct), tr("das sondas sem resposta"), "loss"),
            (tr("Até o roteador"), textfmt.ms(m.gateway_ms), "", "gateway"),
        )
        for index, (name, value, detail, key) in enumerate(tiles):
            tile = MetricTile(name, value, detail, tokens=t, help_key=key)
            layout.addWidget(tile, index // 3, index % 3)
        return holder

    def _uses(self, m: RunMetrics, bundle: RunBundle) -> Card:
        card = Card()
        card.add(label(tr("Para que esta conexão serve"), "h3"))
        table = QGridLayout()
        table.setHorizontalSpacing(20)
        table.setVerticalSpacing(12)
        table.setColumnStretch(2, 1)
        for index, verdict in enumerate(run_verdicts([Measured.of(bundle)])):
            name = label(tr(verdict.rule.label), wrap=False)
            name.setAccessibleDescription(verdict.sentence)
            table.addWidget(name, index, 0)
            table.addWidget(level_badge(verdict.level, self.ctx.tokens), index, 1)
            table.addWidget(label(verdict.reason, "muted"), index, 2)
        card.add(table)
        card.add(
            label(
                tr(
                    "Uma medição só mostra este momento. Para um veredicto firme, meça em vários "
                    "horários."
                ),
                "small",
            )
        )
        return card

    def _path(self, m: RunMetrics, found: Diagnosis) -> Card:
        """Computer → router → ISP → internet, with the time each stretch adds (3.1)."""
        t = self.ctx.tokens
        card = Card()
        card.add(label(tr("Onde está o gargalo"), "h3"))
        nodes = [tr("Computador"), tr("Roteador"), tr("Operadora"), tr("Internet")]
        values = [m.gateway_ms, m.isp_edge_ms, m.latency_ms]
        keys = ["gateway", "isp_edge", "latency"]
        bad = SEGMENT_OF.get(found.culprit)
        line = QHBoxLayout()
        line.setSpacing(0)
        pills: list[QLabel] = []
        for index, node in enumerate(nodes):
            pill = label(node, "pill", wrap=False)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pills.append(pill)
            line.addWidget(pill)
            if index < len(values):
                segment = QVBoxLayout()
                segment.setSpacing(2)
                value = values[index]
                text = label(textfmt.ms(value), "value-small", wrap=False)
                text.setAlignment(Qt.AlignmentFlag.AlignCenter)
                problem = bad is not None and (index == bad or (bad == 1 and index == 2))
                color = t.error if problem else t.border
                bar = QFrame()
                bar.setFixedHeight(4)
                bar.setStyleSheet(f"background: {color}; border-radius: 2px;")
                caption = label(
                    tr("até o roteador")
                    if keys[index] == "gateway"
                    else tr("até a operadora")
                    if keys[index] == "isp_edge"
                    else tr("até a internet"),
                    "small",
                )
                caption.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
                segment.addWidget(text)
                segment.addWidget(bar)
                segment.addWidget(caption)
                line.addLayout(segment, 1)

        def arrange(room: int) -> None:
            """With no room, the ends lose their names: the captions already say where to."""
            for pill in pills:
                pill.show()
            if least_width(line) > room - CARD_MARGINS:
                pills[0].hide()
                pills[-1].hide()

        card.add(line)
        self.fit(line, arrange)
        description = found.title
        if not found.good and self.mode != "diagnosis" and found.culprit is not Culprit.DNS:
            description = f"{found.title} {found.explanation}"
        card.add(label(description, "muted"))
        card.setAccessibleName(
            tr("Caminho: até o roteador {a}, até a operadora {b}, até a internet {c}. {d}").format(
                a=textfmt.ms(values[0]),
                b=textfmt.ms(values[1]),
                c=textfmt.ms(values[2]),
                d=found.title,
            )
        )
        return card

    def _warnings(self, bundle: RunBundle) -> Card | None:
        notes = [run_flags.describe(f) for f in bundle.run.flags if f != run_flags.LEGACY_IMPORT]
        for event in bundle.events:
            message = event.detail.get("message") if isinstance(event.detail, dict) else None
            if event.kind.value == "phase_failed" and message:
                notes.append(tr("Uma etapa falhou: {message}").format(message=message))
        if not notes:
            return None
        card = Card(role="quiet")
        card.add(label(tr("Avisos desta medição"), "label"))
        for note in dict.fromkeys(notes):
            card.add(label(f"•  {note}"))
        technical = dict.fromkeys(x.error for x in bundle.throughput if x.error)
        for error in technical:
            card.add(
                label(tr("Detalhe técnico: {error}").format(error=error), "small", selectable=True)
            )
        return card

    def _micro(self, m: RunMetrics, bundle: RunBundle) -> Card | None:
        """What a call and a game would feel, second by second."""
        if m.micro_cuts is None or m.micro_s is None:
            return None
        t = self.ctx.tokens
        card = Card()
        card.add(row(label(tr("Microcortes"), "h3", wrap=False), HelpButton("micro", t), None))
        card.add(label(textfmt.sentence(micro_text(m)), "lead"))
        start = next(
            (s.samples[0][0] for s in bundle.latency if s.phase is Phase.MICRO and s.samples), 0
        )
        cuts = [
            (
                (e.t_ms - start) / 1000,
                (e.duration_ms or 0) / 1000,
                e.detail.get("target") == targets.GATEWAY,
                bool(e.detail.get("home")),
            )
            for e in bundle.events
            if e.kind is EventKind.MICRO_CUT
        ]
        card.add(CutStrip(t, m.micro_s, cuts, title=tr("Microcortes ao longo do teste")))
        side = micro_side(m) or tr("Chamadas e jogos passaram este tempo sem um tropeço.")
        card.add(label(side, "muted"))
        card.body.addStretch(1)
        return card

    def _services(self, m: RunMetrics) -> Card | None:
        """How long each service took to pick up."""
        if not m.services:
            return None
        card = Card()
        card.add(label(tr("Serviços"), "h3"))
        worst = max((ms for _, ms in m.services if ms is not None), default=0.0)
        table = QGridLayout()
        table.setHorizontalSpacing(14)
        table.setVerticalSpacing(9)
        table.setColumnStretch(1, 1)
        for index, (name, ms) in enumerate(m.services):
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(round(1000 * (ms or 0.0) / max(worst, SERVICE_SCALE_MS)))
            bar.setTextVisible(False)
            value = textfmt.ms(ms) if ms is not None else tr("sem resposta")
            where = service_distance(ms, m.latency_ms)
            bar.setAccessibleName(f"{name}: {value}. {where}".strip())
            table.addWidget(label(name, wrap=False), index, 0)
            table.addWidget(bar, index, 1, Qt.AlignmentFlag.AlignVCenter)
            number = tabular(label(value, "strong", wrap=False))
            number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            table.addWidget(number, index, 2)
            table.addWidget(label(where, "small", wrap=False), index, 3)
        card.add(table)
        card.add(
            label(
                tr(
                    "Tempo para o servidor de cada um atender. Quem está longe é atendido em "
                    "outro país, e isso depende da operadora e do DNS."
                ),
                "small",
            )
        )
        card.body.addStretch(1)
        return card

    def _charts(self, bundle: RunBundle) -> QLayout:
        t = self.ctx.tokens
        latency = charts.LineChart(
            t,
            "ms",
            x_format=lambda x: f"{textfmt.number(x, 1)} s",
            x_axis=charts.seconds_axis,
            gap=3,
            title=tr("Latência durante a medição"),
            empty_text=tr("Esta medição não guardou as sondas."),
        )
        wanted = {"gateway": (tr("Roteador"), t.chart_second, True)}
        wanted[targets.PARTNER] = (tr("Parceiro"), t.chart_main, False)
        reference = next(
            (s.target_id for s in bundle.latency if s.target_id in REFERENCES and s.samples),
            None,
        )
        if reference:
            wanted[reference] = (tr("Internet"), t.chart_main, False)
        series = []
        for target_id, (name, color, dashed) in wanted.items():
            points: list[tuple[float, float | None]] = []
            kinds = {s.probe for s in bundle.latency if s.target_id == target_id and s.samples}
            # ICMP and TCP probe side by side; one kind keeps the line honest.
            kind = ProbeKind.ICMP if ProbeKind.ICMP in kinds else next(iter(sorted(kinds)), None)
            for s in bundle.latency:
                if s.phase is Phase.MICRO:
                    continue  # it has its own card
                if s.target_id == target_id and s.ip_version == 4 and s.probe == kind:
                    points += [
                        (ms / 1000, None if rtt is None else rtt / 1000) for ms, rtt in s.samples
                    ]
            if points:
                series.append(
                    charts.Series(
                        name, sorted(points, key=lambda p: p[0]), color, dashed=dashed, dots=False
                    )
                )
        latency.set_series(series)
        ends = [points[-1][0] for s in series if (points := s.points)]
        if ends:
            latency.x_range = (0.0, max(ends))

        speed = charts.LineChart(
            t,
            "Mbps",
            x_format=lambda x: f"{textfmt.number(x, 1)} s",
            x_axis=charts.seconds_axis,
            gap=2,
            title=tr("Velocidade durante a medição"),
            empty_text=tr("Sem curva de velocidade nesta medição."),
        )
        speed_series = []
        for test in bundle.throughput:
            if not test.samples:
                continue
            down = test.direction is Direction.DOWNLOAD
            start = test.samples[0][0] / 1000
            speed_series.append(
                charts.Series(
                    tr("Download") if down else tr("Upload"),
                    [(ms / 1000 - start, mbps) for ms, mbps in test.samples],
                    t.chart_main if down else t.chart_second,
                    dashed=not down,
                    dots=False,
                )
            )
        speed.set_series(speed_series)

        cards = []
        for chart, title in ((latency, tr("Latência")), (speed, tr("Velocidade"))):
            card = Card()
            table = link(tr("Ver como tabela"), partial(dialogs.show_table, self, title, chart))
            if not chart.series:
                table.hide()  # never shown before it has a place, or it is a window for a moment
            card.add(titled(label(title, "h3"), table))
            card.add(chart, 1)
            cards.append(card)
        return self.flow(cards, most=2, spacing=16)

    def _route(self, bundle: RunBundle) -> Card | None:
        traces = [r for r in bundle.routes if r.hops]
        if not traces:
            return None
        trace = next((r for r in traces if r.phase in (Phase.END, Phase.IDLE)), traces[0])
        card = Card()
        name = targets.label(trace.target_id)
        card.add(label(tr("Caminho até {name}").format(name=name), "h3"))
        table = QTableWidget(len(trace.hops), 5)
        table.setHorizontalHeaderLabels(
            [tr("Salto"), tr("Endereço"), tr("Perda"), tr("Média"), tr("Pior")]
        )
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setAccessibleName(tr("Saltos da rota"))
        for r, hop in enumerate(trace.hops):
            values = [
                str(hop.hop),
                hop.hostname or hop.address or "*",
                textfmt.pct(hop.loss_pct),
                textfmt.ms(hop.rtt_avg_ms),
                textfmt.ms(hop.rtt_worst_ms),
            ]
            for c, value in enumerate(values):
                table.setItem(r, c, QTableWidgetItem(value))
        columns = table.horizontalHeader()
        columns.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        columns.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        columns.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.setMinimumHeight(min(360, 44 + 34 * len(trace.hops)))
        card.add(table)
        card.add(
            label(
                tr(
                    "Perda num salto do meio que não continua nos seguintes costuma ser só o "
                    "equipamento ignorando o ping, não um defeito."
                ),
                "small",
            )
        )
        return card

    def _scene(self, bundle: RunBundle) -> Card:
        """With what and where it was measured, and what is different from the time before."""
        run = bundle.run
        db = self.ctx.db
        card = Card()
        card.add(label(tr("Em que condições foi medido"), "h3"))
        previous = db.runs.previous(run)
        ids = [run.id] + ([previous] if previous else [])
        private = db.runs.private(ids)
        facts = scene(bundle, private.get(run.id))
        before = db.runs.bundle(previous, samples=False) if previous else None
        if before is not None:
            found = changes(scene(before, private.get(before.run.id)), facts)
            if found:
                card.add(self._changes(found, run.started_at))
        columns = grid(3, 28)
        for index, (group, title) in enumerate(GROUP_TITLES.items()):
            block = QVBoxLayout()
            block.setSpacing(8)
            block.addWidget(label(tr(title), "label"))
            mine = [f for f in facts if f.group is group and f.listed]
            for fact in mine:
                cell = column(label(fact.label, "small"), label(fact.text, selectable=True))
                cell.setSpacing(0)
                block.addLayout(cell)
            if not mine:
                block.addWidget(label(tr("Sem registro nesta medição."), "small"))
            block.addStretch(1)
            columns.addLayout(block, 0, index)
        card.add(columns)
        technical = []
        used = next((x for x in bundle.throughput if x.server_name), None)
        if used is not None:
            provider = tr(PROVIDER_NAMES.get(used.provider, used.provider))
            place = f" ({used.server_location})" if used.server_location else ""
            technical.append(tr("velocidade medida por {name}").format(name=provider + place))
            if used.server_id and used.server_id != used.server_location:
                technical.append(tr("servidor {name}").format(name=used.server_id))
        if run.context.get("simulated"):
            technical.append(tr("rede simulada"))
        technical.append(tr("ID da medição: {id}").format(id=run.id))
        card.add(hline())
        card.add(label(" · ".join(technical), "small", selectable=True))
        return card

    def _star(self, run: Run) -> QPushButton:
        on, t = run.starred, self.ctx.tokens
        name = tr("Tirar das favoritas") if on else tr("Marcar como favorita")
        star = self.star = button("", "ghost")
        star.setIcon(
            QIcon(icons.pixmap("star", star_color(t) if on else t.text_muted, 20, full=on))
        )
        star.setIconSize(icons.size(20))
        star.setFixedWidth(44)
        star.setAccessibleName(name)
        star.setToolTip(name)
        star.clicked.connect(partial(self._set_star, not on))
        return star

    def _set_star(self, on: bool) -> None:
        if self.run_id is not None:
            library.star(self.ctx, [self.run_id], on)
            self._again()

    def _changes(self, found: list[Change], at: str) -> QFrame:
        box = QFrame()
        box.setProperty("role", "quiet")
        lines = column(label(tr("O que mudou desde a medição anterior"), "label"), spacing=4)
        lines.setContentsMargins(16, 12, 16, 12)
        for change in found:
            lines.addWidget(label(change.sentence))
        if self.scenario is not None:
            scenario = self.scenario
            note = link(
                tr("Anotar como evento, para marcar os gráficos"),
                lambda: note_event(
                    self.ctx, self, scenario=scenario, title=events.from_changes(found), at=at
                ),
            )
            lines.addSpacing(4)
            lines.addLayout(row(note, None))
        box.setLayout(lines)
        return box

    def _notes(self, bundle: RunBundle) -> Card:
        t = self.ctx.tokens
        run = bundle.run
        card = Card()
        card.add(label(tr("Título, notas e etiquetas"), "h3"))
        title = self.title_edit = QLineEdit(run.title or "")
        title.setPlaceholderText(tr("Ex.: Depois de trocar o roteador"))
        title.setAccessibleName(tr("Título da medição"))
        notes = self.notes_edit = QPlainTextEdit(run.notes)
        notes.setPlaceholderText(tr("O que estava acontecendo? Alguém assistindo vídeo, chuva…"))
        notes.setAccessibleName(tr("Notas da medição"))
        notes.setFixedHeight(80)
        saved = label("", "small")

        def save() -> None:
            self.ctx.db.runs.set_notes(run.id, title.text(), notes.toPlainText())
            saved.setText(tr("Salvo."))
            self.ctx.data_changed.emit()

        tags = self.tags = TagsLine(t, run.tags, self.ctx.db.runs.tags())
        tags.changed.connect(lambda tag, on: library.put_tag(self.ctx, [run.id], tag, on))
        card.add(title)
        card.add(notes)
        card.add(tags)
        card.add(
            row(
                button(tr("Salvar"), on_click=save),
                saved,
                None,
                button(
                    tr("Apagar medição"),
                    "danger",
                    icon_name="trash-2",
                    on_click=self._discard,
                    tokens=t,
                ),
            )
        )
        return card
