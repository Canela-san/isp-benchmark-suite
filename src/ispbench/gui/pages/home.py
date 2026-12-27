"""Início: the active scenario, one button to test, the last result, what the connection is good
for, and the last days (docs/plano/06-aplicativo.md, 6.4)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from ispbench import labels, textfmt
from ispbench.analysis.verdicts import Verdict
from ispbench.campaigns import plan, service
from ispbench.campaigns.plan import Stage
from ispbench.domain import Profile, Scenario
from ispbench.gui import charts, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import notice_card
from ispbench.gui.widgets import (
    Card,
    Combo,
    HeroFrame,
    Page,
    button,
    column,
    grid,
    label,
    level_badge,
    link,
    row,
    tabular,
)
from ispbench.i18n import N_, tr, trn
from ispbench.services import (
    Measured,
    daily,
    dns_notice,
    measured,
    plan_share,
    run_verdicts,
    week_cells,
)

VERDICT_DAYS = 30
PROFILE_TEXT = {
    Profile.QUICK: (Profile.QUICK, N_("Rápido"), N_("cerca de 1 minuto")),
    Profile.STANDARD: (Profile.STANDARD, N_("Padrão"), N_("cerca de 4 minutos, com rota")),
}


def _midnight(day: date) -> float:
    return datetime.combine(day, datetime.min.time()).astimezone().timestamp()


def _days_axis(x0: float, x1: float, count: int) -> list[tuple[float, str]]:
    """One label per day, at noon; every other day when they would not fit."""
    first = datetime.fromtimestamp(x0).astimezone().date()
    days = [first + timedelta(days=n) for n in range(round((x1 - x0) / 86400))]
    every = 1 if count >= len(days) - 1 else 2
    return [(_midnight(d) + 12 * 3600, textfmt.day(d)) for d in days[::every]]


class HomePage(Page):
    test_requested = Signal(str)
    """``test`` or ``diagnosis``."""
    open_run = Signal(str)
    create_scenario = Signal()
    open_campaigns = Signal()
    compare_dns = Signal()

    def __init__(self, ctx: AppContext, *, running: Callable[[], bool]) -> None:
        super().__init__()
        self.ctx = ctx
        self._running = running
        self.refresh()

    def refresh(self) -> None:
        self.clear()
        ctx = self.ctx
        scenario = ctx.active_scenario()
        if scenario is None:
            self._welcome()
            return
        recent = measured(ctx.db, scenario_id=scenario.id, days=VERDICT_DAYS)
        last_any = recent[0] if recent else None
        if last_any is None:
            older = measured(ctx.db, scenario_id=scenario.id, limit=1)
            last_any = older[0] if older else None
        self.add(self._hero(scenario.title, labels.describe(scenario), last_any, scenario))
        self.add(self._verdicts(recent))
        notice = self._dns_notice(recent)
        if notice is not None:
            self.add(notice)
        campaign = self._campaign(scenario, last_any is not None)
        if campaign is not None:
            self.add(campaign)
        self.add(self._days(recent, scenario.plan_down_mbps))
        self.body.addStretch(1)

    # --- parts ----------------------------------------------------------------------------------

    def _welcome(self) -> None:
        t = self.ctx.tokens
        hero = HeroFrame(self.ctx.tokens)
        layout = QVBoxLayout(hero)
        layout.setContentsMargins(36, 36, 36, 36)
        layout.setSpacing(12)
        layout.addWidget(label(tr("Vamos medir a sua internet"), "h1"))
        layout.addWidget(
            label(
                tr(
                    "Crie um cenário para dizer o que está medindo: a operadora, o plano e se é "
                    "por cabo ou Wi-Fi. Depois, um clique faz o teste."
                ),
                "muted",
            )
        )
        action = button(tr("Criar o primeiro cenário"), "primary", icon_name="plus", tokens=t)
        action.setObjectName("cta")
        action.clicked.connect(self.create_scenario.emit)
        layout.addLayout(row(action, None))
        self.add(hero)
        self.body.addStretch(1)

    def _hero(
        self, title: str, description: str, last: Measured | None, scenario: Scenario
    ) -> HeroFrame:
        t = self.ctx.tokens
        hero = HeroFrame(self.ctx.tokens)
        outer = QHBoxLayout(hero)
        outer.setContentsMargins(32, 28, 170, 28)
        outer.setSpacing(32)

        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(label(tr("Cenário ativo"), "small"))
        heading = label(title, "h2")
        heading.setAccessibleName(tr("Cenário ativo: {title}").format(title=title))
        left.addWidget(heading)
        left.addWidget(label(description, "muted"))
        left.addSpacing(14)
        test = button(tr("Testar agora"))
        test.setObjectName("cta")
        test.setEnabled(not self._running())
        test.setToolTip(tr("Mede a conexão agora e guarda o resultado neste cenário."))
        test.clicked.connect(lambda: self.test_requested.emit("test"))
        slow = button(tr("Está lento agora?"))
        slow.setObjectName("ctaSecondary")
        slow.setEnabled(not self._running())
        slow.setToolTip(
            tr(
                "Em cerca de um minuto, descobre se o problema é o Wi-Fi, a operadora ou outra "
                "coisa."
            )
        )
        slow.clicked.connect(lambda: self.test_requested.emit("diagnosis"))
        left.addLayout(row(test, slow, None, spacing=14))
        left.addSpacing(4)
        left.addLayout(self._profile_line())
        left.addStretch(1)
        outer.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(4)
        if last is not None:
            m = last.metrics
            right.addWidget(
                label(tr("Última medição, {when}").format(when=textfmt.ago(m.local_time)), "small")
            )
            if m.download_mbps is not None:
                big = textfmt.mbps(m.download_mbps)
                spoken = tr("Download: {value}").format(value=big)
                caption = tr("de download")
                share = plan_share(m.download_mbps, scenario.plan_down_mbps)
                if share is not None:
                    caption = tr("de download, {pct} do plano").format(pct=textfmt.pct(share, 0))
                pairs = [
                    (tr("Upload"), textfmt.mbps(m.upload_mbps)),
                    (tr("Ping"), textfmt.ms(m.latency_ms)),
                    (tr("Perda"), textfmt.pct(m.loss_pct)),
                ]
            else:
                # No speed this time: lead with what there is, and say why.
                big = textfmt.ms(m.latency_ms)
                spoken = tr("Ping: {value}").format(value=big)
                caption = (
                    tr("de ping; o teste de velocidade falhou")
                    if last.bundle.throughput
                    else tr("de ping; a velocidade não foi medida")
                )
                pairs = [
                    (tr("Jitter"), textfmt.ms(m.jitter_ms)),
                    (tr("Perda"), textfmt.pct(m.loss_pct)),
                ]
            value = tabular(label(big, "h1", wrap=False))
            value.setAccessibleName(spoken)
            right.addWidget(value)
            right.addWidget(label(caption, "muted"))
            right.addSpacing(10)
            facts = QGridLayout()
            facts.setHorizontalSpacing(22)
            facts.setVerticalSpacing(2)
            for index, (name, text) in enumerate(pairs):
                facts.addWidget(label(name, "small"), 0, index)
                facts.addWidget(tabular(label(text, "value-small", wrap=False)), 1, index)
            right.addLayout(facts)
            right.addSpacing(8)
            details = link(tr("Ver o resultado completo"), lambda: self.open_run.emit(m.run_id))
            details.setStyleSheet(f"color: {t.accent}; padding: 0; margin-left: -4px;")
            right.addWidget(details, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            right.addWidget(label(tr("Ainda sem medições"), "h3"))
            right.addWidget(
                label(
                    tr(
                        "Faça o primeiro teste: leva cerca de um minuto e não precisa configurar "
                        "nada."
                    ),
                    "muted",
                )
            )
        right.addStretch(1)
        outer.addLayout(right, 2)
        return hero

    def _profile_line(self) -> QHBoxLayout:
        ctx = self.ctx
        combo = Combo(on_dark=True)
        combo.setAccessibleName(tr("Duração do teste"))
        for profile, name, detail in PROFILE_TEXT.values():
            combo.addItem(f"{tr(name)}: {tr(detail)}", str(profile))
        current = combo.findData(ctx.config.profile)
        combo.setCurrentIndex(max(0, current))

        def changed(index: int) -> None:
            ctx.save_config(ctx.config.with_(profile=str(combo.itemData(index))))

        combo.currentIndexChanged.connect(changed)
        return row(label(tr("Teste"), "small"), combo, None, spacing=8)

    def _verdicts(self, items: list[Measured]) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        count = len(items)
        caption = trn(
            "Com base em {n} medição dos últimos 30 dias.",
            "Com base em {n} medições dos últimos 30 dias.",
            count,
        ).format(n=count)
        if 0 < count < 10:
            caption += " " + tr("Ainda são poucas: os veredictos firmam com 10 ou mais.")
        layout.addWidget(label(tr("Para que a sua internet serve"), "h3"))
        layout.addWidget(label(caption, "small"))
        found: list[Verdict] = (
            run_verdicts([m.metrics for m in items], [m.bundle for m in items]) if items else []
        )
        cards = grid(5, 10)
        if not found:
            empty = Card()
            empty.add(
                label(
                    tr("Os veredictos aparecem depois da primeira medição neste cenário."),
                    "muted",
                )
            )
            layout.addWidget(empty)
            return holder
        for index, verdict in enumerate(found):
            card = Card(margins=(14, 12, 14, 12))
            card.body.setSpacing(6)
            card.add(label(tr(verdict.rule.label), "label"))
            card.add(level_badge(verdict.level, self.ctx.tokens))
            reason = label(
                verdict.short_reason if verdict.level is not None else tr("Sem dados."), "small"
            )
            card.add(reason)
            card.body.addStretch(1)
            card.setToolTip(verdict.sentence)
            card.setAccessibleName(verdict.sentence)
            cards.addWidget(card, 0, index)
        layout.addLayout(cards)
        return holder

    def _dns_notice(self, recent: list[Measured]) -> Card | None:
        found = dns_notice(recent)
        ctx = self.ctx
        if found is None or found.server == ctx.config.dns_notice_off:
            return None

        def hide() -> None:
            ctx.save_config(ctx.config.with_(dns_notice_off=found.server))
            self.refresh()

        return notice_card(ctx.tokens, found.advice, self.compare_dns.emit, hide)

    def _campaign(self, scenario: Scenario, measured_once: bool) -> Card | None:
        """The campaign going on in this scenario; without any, why to start one."""
        t = self.ctx.tokens
        now = datetime.now().astimezone()
        running = [
            c
            for c in self.ctx.db.campaigns.list(scenario_id=scenario.id)
            if plan.stage(c, now) in (Stage.RUNNING, Stage.WAITING)
        ]
        if running:
            item = service.info(self.ctx.db, running[0], now)
            text = service.progress_text(item)
            if item.next_at is not None:
                text += " · " + tr("próxima {when}").format(when=textfmt.soon(item.next_at))
            card = Card(margins=(20, 14, 20, 16))
            see = link(tr("Ver a campanha"), self.open_campaigns.emit)
            card.add(row(label(tr("Medindo sozinho"), "h3"), None, see))
            if item.coverage.planned:
                bar = QProgressBar()
                bar.setRange(0, item.coverage.planned)
                bar.setValue(min(item.coverage.done, item.coverage.planned))
                bar.setAccessibleName(service.progress_text(item))
                card.add(bar)
            card.add(label(text, "muted"))
            return card
        if not measured_once or self.ctx.db.campaigns.list():
            return None
        card = Card(role="quiet", margins=(20, 14, 20, 14))
        words = column(
            label(tr("Um teste só mostra um momento"), "h3"),
            label(
                tr(
                    "Deixe o computador medir sozinho por uma semana e veja quando a "
                    "internet piora."
                ),
                "muted",
            ),
        )
        go = button(
            tr("Criar uma campanha"),
            icon_name="calendar-days",
            tokens=t,
            on_click=self.open_campaigns.emit,
        )
        line = row(go)
        line.insertLayout(0, words, 1)
        card.add(line)
        return card

    def _days(self, recent: list[Measured], plan: float | None) -> QWidget:
        t = self.ctx.tokens
        items = [m.metrics for m in recent]
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        first = datetime.now().astimezone().date() - timedelta(days=6)
        week = [m for m in items if m.local_time.date() >= first]
        chart = charts.LineChart(
            t,
            "Mbps",
            x_format=lambda x: textfmt.when(datetime.fromtimestamp(x).astimezone()),
            x_axis=_days_axis,
            gap=12 * 3600,
            title=tr("Download nos últimos 7 dias"),
            empty_text=tr("Sem medições nos últimos 7 dias."),
        )
        points: list[tuple[float, float | None]] = sorted(
            (m.local_time.timestamp(), m.download_mbps) for m in week if m.download_mbps is not None
        )
        days = daily(week)
        chart.x_range = (_midnight(days[0].day), _midnight(days[-1].day + timedelta(days=1)))
        series = [
            charts.Series(
                tr("Download"),
                points,
                t.chart_main,
                band=[
                    (
                        _midnight(d.day) + 12 * 3600,
                        d.download_low,
                        d.download_high,
                    )
                    for d in days
                    if d.download_low is not None and d.download_high is not None and d.runs > 1
                ],
            )
        ]
        if plan and points:
            series.append(
                charts.Series(
                    tr("Plano"),
                    [(chart.x_range[0], plan), (chart.x_range[1], plan)],
                    t.chart_second,
                    dashed=True,
                    dots=False,
                    reference=True,
                )
            )
        chart.set_series(series)
        left = Card()
        left.add(
            row(
                label(tr("Últimos 7 dias"), "h3"),
                None,
                link(
                    tr("Ver como tabela"),
                    lambda: dialogs.show_table(self, tr("Últimos 7 dias"), chart),
                ),
            )
        )
        left.add(chart, 1)
        layout.addWidget(left, 1)

        cells, _ = week_cells(items, plan)
        grid_chart = charts.WeekGrid(t)
        grid_chart.set_cells(cells)
        right = Card()
        right.add(
            row(
                label(tr("Sua semana, hora a hora"), "h3"),
                None,
                link(
                    tr("Ver como tabela"),
                    lambda: dialogs.show_table(self, tr("Sua semana, hora a hora"), grid_chart),
                ),
            )
        )
        right.add(grid_chart, 1)
        right.add(
            label(
                tr(
                    "Cada ponto é uma hora da semana. Cheio: download no plano (ou entre os "
                    "melhores, sem plano). Apagado: abaixo. Só o contorno: ainda sem medição."
                ),
                "small",
            )
        )
        layout.addWidget(right, 1)
        return holder


__all__ = ["HomePage"]
