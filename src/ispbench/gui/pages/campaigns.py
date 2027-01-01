"""Campanhas: what the computer measures by itself, and what is still missing
(docs/plano/06-aplicativo.md)."""

from __future__ import annotations

from datetime import datetime
from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QProgressBar, QWidget

from ispbench import textfmt
from ispbench.campaigns import courtesy, plan, service
from ispbench.campaigns.plan import Stage
from ispbench.campaigns.schedule import SchedulerError
from ispbench.config import BY_HAND
from ispbench.gui import charts, dialogs, reports
from ispbench.gui.context import AppContext
from ispbench.gui.going_card import GoingCard
from ispbench.gui.pages.campaign_editor import CampaignEditor
from ispbench.gui.theme import scenario_color
from ispbench.gui.widgets import Card, Page, button, column, header, label, link, more, row
from ispbench.i18n import tr, trn

SHORT_DAYS = 14
"""Up to here the map leaves room for its legend on the side."""


class CampaignsPage(Page):
    open_run = Signal(str)
    create_scenario = Signal()
    open_rules = Signal()
    watch = Signal()
    """Follow the run that is going on now."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx

    def refresh(self) -> None:
        self.clear()
        t = self.ctx.tokens
        items = [service.info(self.ctx.db, c) for c in self.ctx.db.campaigns.list()]
        actions = []
        if items:
            actions.append(
                button(
                    tr("Nova campanha"),
                    "primary",
                    icon_name="plus",
                    tokens=t,
                    on_click=self.new_campaign,
                )
            )
        self.add(
            header(
                tr("Campanhas"),
                tr(
                    "O computador mede sozinho, em horários marcados. É assim que se vê como a "
                    "internet se comporta de verdade."
                ),
                *actions,
            )
        )
        if not items:
            self.add(self._choices())
        current = [i for i in items if i.stage is not Stage.ENDED]
        if items:
            self.add(self._together(bool(current)))
        ended = [i for i in items if i.stage is Stage.ENDED]
        for item in current:
            self.add(self._card(item))
        if ended:
            self.add(label(tr("Terminadas"), "h3"))
            for item in ended:
                self.add(self._card(item))
        self.body.addStretch(1)

    # --- parts ----------------------------------------------------------------------------------

    def _choices(self) -> QWidget:
        """Without campaigns, the screen is the choice of the first one."""
        holder = QWidget()
        found = []
        for index, item in enumerate(plan.TEMPLATES):
            card = Card(margins=(20, 18, 20, 18))
            card.add(label(tr(item.title), "h3"))
            card.add(label(tr(item.detail), "muted"))
            card.body.addStretch(1)
            choose = button(
                tr("Escolher"),
                "primary" if index == 0 else None,
                on_click=partial(self.new_campaign, item.id),
            )
            choose.setAccessibleName(tr("Escolher: {title}").format(title=tr(item.title)))
            card.add(row(choose, None))
            found.append(card)
        holder.setLayout(self.flow(found, most=3, spacing=14))
        return holder

    def _together(self, going: bool) -> Card:
        """What is about all of them: the pause and what the tests take from the internet."""
        ctx = self.ctx
        t, config = ctx.tokens, ctx.config
        now = datetime.now().astimezone()
        used = service.used_this_month(ctx.db, now)
        pause = courtesy.pause_text(config, now) if going else None
        card = Card(role="quiet", margins=(20, 14, 20, 14))
        words = column(spacing=2)
        if pause:
            words.addWidget(label(pause, "h3"))
        words.addWidget(
            label(service.usage_text(used, config.monthly_limit_gb), None if pause else "muted")
        )
        if config.monthly_limit_gb:
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(min(1000, round(used / config.monthly_limit_gb)))
            bar.setAccessibleName(tr("Limite de internet do mês"))
            bar.setFixedWidth(280)
            words.addSpacing(4)
            words.addLayout(row(bar, None))
        rules = link(tr("Regras para não atrapalhar"), self.open_rules.emit)
        action: QWidget | None = None
        if pause:
            action = button(
                tr("Voltar a medir"), "primary", icon_name="play", tokens=t,
                on_click=lambda: self._pause_all(""),
            )  # fmt: skip
        elif going:
            menu = QMenu()
            for text, until in (
                (tr("Por 1 hora"), courtesy.for_hours(now, 1)),
                (tr("Por 3 horas"), courtesy.for_hours(now, 3)),
                (tr("Até amanhã"), courtesy.until_tomorrow(now)),
                (tr("Até eu voltar"), BY_HAND),
            ):
                menu.addAction(text, partial(self._pause_all, until))
            action = more(menu, tr("Pausar todas as campanhas"), t)
            action.setText(tr("Pausar todas"))
        line = row(rules, action, spacing=16)
        line.insertLayout(0, words, 1)
        card.add(self.fold(line, inside=40))
        return card

    def _pause_all(self, until: str) -> None:
        self.ctx.save_config(self.ctx.config.with_(paused_until=until))
        self.ctx.data_changed.emit()

    def _card(self, item: service.CampaignInfo) -> Card:
        t = self.ctx.tokens
        c, found = item.campaign, item.coverage
        card = Card(margins=(22, 18, 22, 18))
        card.body.setSpacing(12)
        dot = QLabel()
        dot.setFixedSize(12, 12)
        color = scenario_color(item.scenario.color, 0)
        dot.setStyleSheet(f"background: {color}; border-radius: 6px;")
        now = datetime.now().astimezone()
        held = item.stage is Stage.RUNNING and courtesy.paused(self.ctx.config, now)
        stage = Stage.PAUSED if held else item.stage
        pill = "pill-accent" if stage is Stage.RUNNING else "pill"
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(label(c.title, "h3"), 1)
        top.addWidget(label(tr(service.STAGE_TEXT[stage]), pill, wrap=False))
        count = trn("{n} medição por dia", "{n} medições por dia", len(c.times)).format(
            n=len(c.times)
        )
        tests = plan.speed_tests(
            c.speed_tests_per_day, self.ctx.config.provider, 2 if c.every_link else 1
        )
        speed = tr("{n} com teste de velocidade").format(n=tests)
        card.add(column(top, label(f"{count}, {speed}", "muted"), spacing=4))
        card.add(GoingCard(self.ctx, self.watch.emit, campaign=c.id))

        progress = service.progress_text(item)
        following = service.next_time(c, self.ctx.config)
        if following is not None:
            progress += " · " + tr("próxima {when}").format(when=textfmt.soon(following))
        lines = [label(progress)]
        if found.planned:
            bar = QProgressBar()
            bar.setRange(0, found.planned)
            bar.setValue(min(found.planned, found.done))
            bar.setAccessibleName(service.progress_text(item))
            card.add(bar)
        card.add(lines[0])

        chart = charts.CoverageGrid(t, found, title=c.title)
        chart.run_clicked.connect(self.open_run.emit)
        long = len(found.days) > SHORT_DAYS
        legend = charts.CoverageLegend(t, across=long)
        if long:
            card.add(chart)
            card.add(legend)
        else:
            chart.setMaximumWidth(chart.natural_width())
            card.add(row(chart, legend, None, spacing=24))
        note = self._note(item)
        if note:
            card.add(label(note, "small"))

        actions = QHBoxLayout()
        actions.setSpacing(8)
        if found.done:
            first = "primary" if item.stage is Stage.ENDED else None
            actions.addWidget(
                button(
                    tr("Gerar relatório"),
                    first,
                    icon_name="file-text",
                    tokens=t,
                    on_click=lambda: reports.save_report(self, self.ctx, [item.scenario]),
                )
            )
        if item.stage in (Stage.RUNNING, Stage.WAITING):
            actions.addWidget(
                button(tr("Pausar"), icon_name="pause", tokens=t, on_click=lambda: self.pause(item))
            )
        elif item.stage is Stage.PAUSED:
            actions.addWidget(
                button(
                    tr("Continuar"),
                    "primary",
                    icon_name="play",
                    tokens=t,
                    on_click=lambda: self.resume(item),
                )
            )
        menu = QMenu()
        menu.addAction(tr("Editar campanha…"), lambda: self.edit(item))
        menu.addAction(
            tr("Excluir campanha…"),
            lambda: self.delete(item),
        )
        actions.addWidget(more(menu, tr("Mais ações para {title}").format(title=c.title), t))
        actions.addStretch(1)
        actions.addWidget(
            link(tr("Ver como tabela"), lambda: dialogs.show_table(self, c.title, chart))
        )
        card.add(actions)
        return card

    def _note(self, item: service.CampaignInfo) -> str:
        """What went wrong, in words: the map shows it, this says what to do."""
        found = item.coverage
        parts = []
        if found.missed:
            parts.append(
                trn(
                    "{n} medição perdida: o computador estava desligado.",
                    "{n} medições perdidas: o computador estava desligado.",
                    found.missed,
                ).format(n=found.missed)
            )
        reasons = [s.reason for s in found.slots.values() if s.reason is not None]
        if reasons:
            common = max(set(reasons), key=reasons.count)
            parts.append(
                trn("{n} pulada: {reason}.", "{n} puladas: {reason}.", len(reasons)).format(
                    n=len(reasons), reason=tr(plan.SKIP_TEXT[common])
                )
            )
        return " ".join(parts)

    # --- actions --------------------------------------------------------------------------------

    def new_campaign(self, template_id: str = "week") -> None:
        if not self.ctx.db.scenarios.list():
            self.create_scenario.emit()
            if not self.ctx.db.scenarios.list():
                return
        CampaignEditor(self.ctx, self, template_id).exec()

    def edit(self, item: service.CampaignInfo) -> None:
        CampaignEditor(self.ctx, self, campaign=item.campaign).exec()

    def pause(self, item: service.CampaignInfo) -> None:
        try:
            service.pause(self.ctx.db, self.ctx.scheduler(), item.campaign)
        except SchedulerError as exc:
            self._refused(exc)
        self.ctx.data_changed.emit()

    def resume(self, item: service.CampaignInfo) -> None:
        ctx = self.ctx
        try:
            service.resume(ctx.db, ctx.scheduler(), item.campaign, db_path=ctx.db_path)
        except SchedulerError as exc:
            self._refused(exc)
        ctx.data_changed.emit()

    def delete(self, item: service.CampaignInfo) -> None:
        if not dialogs.confirm(
            self,
            tr("Excluir a campanha “{title}”?").format(title=item.campaign.title),
            tr("O computador para de medir sozinho. As medições já feitas continuam no cenário."),
            tr("Excluir"),
            destructive=True,
        ):
            return
        try:
            service.remove(self.ctx.db, self.ctx.scheduler(), item.campaign)
        except SchedulerError as exc:
            self._refused(exc)
        self.ctx.data_changed.emit()

    def _refused(self, exc: SchedulerError) -> None:
        dialogs.inform(
            self, tr("O sistema não aceitou a mudança do agendamento"), str(exc), error=True
        )


__all__ = ["CampaignsPage"]
