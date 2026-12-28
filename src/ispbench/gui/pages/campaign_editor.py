"""A campaign, new or being changed: which scenario, how often and for how long, with what it costs
in data."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFormLayout,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ispbench import textfmt
from ispbench.campaigns import plan, service
from ispbench.campaigns.schedule import SchedulerError
from ispbench.domain import Campaign, Profile, Scenario
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.rooms import RoomCombo
from ispbench.gui.widgets import Card, Combo, NameCombo, button, grid, label, row
from ispbench.i18n import N_, tr, trn

LENGTHS = (3, 7, 14, 30, 90, None)
PROFILE_TEXT = (
    (Profile.STANDARD, N_("Completa: 4 minutos, com rota")),
    (Profile.QUICK, N_("Rápida: 1 minuto")),
)


class CampaignEditor(QDialog):
    def __init__(
        self,
        ctx: AppContext,
        parent: QWidget,
        template_id: str = "week",
        *,
        campaign: Campaign | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.campaign = campaign
        self.created: Campaign | None = None
        title = tr("Nova campanha") if campaign is None else tr("Editar campanha")
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(title, "h2"))
        layout.addWidget(
            label(
                tr(
                    "O computador mede sozinho nos horários escolhidos, mesmo com o app fechado. "
                    "Ele precisa estar ligado, sem suspender, e com você conectado à sua conta. Se "
                    "não estiver, mede uma vez quando voltar e segue nos próximos horários."
                )
                if campaign is None
                else tr(
                    "O que ela já mediu continua dela. Horários novos valem a partir de agora."
                ),
                "muted",
            )
        )

        self.templates = QButtonGroup(self)
        choices = grid(2, 10)
        for index, item in enumerate(plan.TEMPLATES if campaign is None else ()):
            radio = QRadioButton(tr(item.title))
            radio.setProperty("template", item.id)
            radio.setAccessibleDescription(tr(item.detail))
            self.templates.addButton(radio, index)
            choices.addWidget(radio, index // 2, index % 2)
        layout.addLayout(choices)
        self.detail = label("", "muted")
        self.detail.setVisible(campaign is None)
        layout.addWidget(self.detail)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.name = QLineEdit(campaign.title if campaign else "")
        self.name.setAccessibleName(tr("Título"))
        self.name.setMaxLength(80)
        form.addRow(tr("Título"), self.name)
        self.scenario = NameCombo()
        self.scenario.setAccessibleName(tr("Cenário"))
        for scenario in ctx.db.scenarios.list():
            self.scenario.addItem(scenario.title, scenario.id)
        active = ctx.active_scenario()
        chosen = campaign.scenario_id if campaign else active.id if active else None
        if chosen is not None:
            self.scenario.setCurrentIndex(max(0, self.scenario.findData(chosen)))
        # Its measurements are in that scenario: another place is another campaign.
        self.scenario.setEnabled(campaign is None)
        form.addRow(tr("Cenário"), self.scenario)
        self.room = RoomCombo(ctx)
        self.room.setAccessibleName(tr("Em que cômodo o computador vai ficar"))
        form.addRow(tr("Onde"), self.room)
        self.scenario.currentIndexChanged.connect(self._fill_rooms)
        self._fill_rooms()
        self.times = QLineEdit()
        self.times.setAccessibleName(tr("Horários"))
        self.times.setToolTip(
            tr(
                "Separe por vírgula, ou escreva “a cada hora” ou “a cada 30 min”. Cada medição "
                "começa até 15 minutos depois."
            )
        )
        form.addRow(tr("Horários"), self.times)
        self.length = Combo()
        self.length.setAccessibleName(tr("Duração"))
        for days in _lengths(campaign):
            text = tr("Até eu parar") if days is None else _days(days)
            self.length.addItem(text, days)
        form.addRow(tr("Duração"), self.length)
        self.profile = Combo()
        self.profile.setAccessibleName(tr("Cada medição"))
        for profile, text in PROFILE_TEXT:
            self.profile.addItem(tr(text), str(profile))
        form.addRow(tr("Cada medição"), self.profile)
        self.speed = Combo()
        self.speed.setAccessibleName(tr("Testes de velocidade por dia"))
        form.addRow(tr("Testes de velocidade"), self.speed)
        self.every_link = QCheckBox(tr("Medir por todas, uma depois da outra"))
        self.every_link.setAccessibleName(
            tr("Com mais de uma conexão ligada, medir por todas, uma depois da outra")
        )
        self.every_link.setToolTip(
            tr(
                "Com o cabo e o Wi-Fi ligados ao mesmo tempo, cada horário mede pelos dois e "
                "mostra a diferença."
            )
        )
        self.every_link.setChecked(
            campaign.every_link if campaign else len(ctx.connected.now or ()) > 1
        )
        form.addRow(tr("Conexões"), self.every_link)
        self.form = form
        layout.addLayout(form)

        cost = Card(role="quiet", margins=(16, 12, 16, 12))
        self.summary = label("")
        self.cost = label("", "small")
        self.limit = label("", "small")
        cost.add(self.summary)
        cost.add(self.cost)
        cost.add(self.limit)
        layout.addWidget(cost)

        self.start = button(
            tr("Começar a campanha") if campaign is None else tr("Salvar"),
            "primary",
            on_click=self._accept,
        )
        self.start.setDefault(True)
        self.error = label("", "error")
        layout.addLayout(
            row(self.error, None, button(tr("Cancelar"), on_click=self.reject), self.start)
        )

        self.templates.buttonToggled.connect(self._template_chosen)
        self.times.textChanged.connect(self._times_changed)
        for combo in (self.scenario, self.length, self.profile, self.speed):
            combo.currentIndexChanged.connect(self._describe)
        self.every_link.toggled.connect(self._describe)
        for option in self.templates.buttons():
            if option.property("template") == template_id:
                option.setChecked(True)
        if campaign is not None:
            self._show(campaign)
        self.resize(560, self.sizeHint().height())
        self._grow()

    def _grow(self) -> None:
        """As tall as the words need: the fields are the first to be squeezed when they do not
        fit, and the notes about the cost come and go."""
        layout = self.layout()
        if layout is not None:
            layout.activate()
            needed = layout.totalHeightForWidth(self.width())
            if needed > self.height():
                self.resize(self.width(), needed)

    # --- choices --------------------------------------------------------------------------------

    def _fill_rooms(self, *_: object) -> None:
        scenario = self.ctx.db.scenarios.get(str(self.scenario.currentData()))
        room = self.ctx.room_of(scenario) if scenario else None
        self.room.fill(scenario, self.campaign.room if self.campaign else room)

    def _show(self, campaign: Campaign) -> None:
        self.length.setCurrentIndex(max(0, self.length.findData(campaign.days)))
        self.profile.setCurrentIndex(max(0, self.profile.findData(str(campaign.profile))))
        self.times.setText(plan.times_text(campaign.times))
        self._fill_speed(len(campaign.times), campaign.speed_tests_per_day)
        self._describe()

    def _template(self) -> plan.Template:
        checked = self.templates.checkedButton()
        return plan.template(str(checked.property("template")) if checked else "week")

    def _template_chosen(self, _button: object, checked: bool) -> None:
        if not checked:
            return
        chosen = self._template()
        self.detail.setText(tr(chosen.detail))
        self.times.setText(plan.times_text(chosen.times))
        self.length.setCurrentIndex(max(0, self.length.findData(chosen.days)))
        self._fill_speed(len(chosen.times), chosen.speed_tests_per_day)
        self._describe()

    def _chosen_times(self) -> tuple[str, ...]:
        """What was typed, or nothing while it does not make sense."""
        try:
            found = plan.parse_times(self.times.text())
        except ValueError as exc:
            self.error.setText(tr("“{text}” não é um horário.").format(text=exc))
            return ()
        if len(found) > plan.MAX_TIMES:
            self.error.setText(
                tr("No máximo {n} horários por dia, um a cada {minutes} minutos.").format(
                    n=plan.MAX_TIMES, minutes=plan.SHORTEST
                )
            )
            return ()
        self.error.setText("")
        return found

    def _fill_speed(self, count: int, chosen: int) -> None:
        self.speed.blockSignals(True)
        self.speed.clear()
        for number in range(count, -1, -1):
            text = trn("{n} por dia", "{n} por dia", number).format(n=number)
            if number == count and count > 0:
                text = tr("Em todas as medições")
            elif number == 0:
                text = tr("Nenhum: só latência, perda e DNS")
            self.speed.addItem(text, number)
        self.speed.setCurrentIndex(max(0, self.speed.findData(min(chosen, count))))
        self.speed.blockSignals(False)

    def _times_changed(self, _text: str) -> None:
        count = len(self._chosen_times())
        if count and count != self.speed.count() - 1:
            current = self.speed.currentData()
            self._fill_speed(count, count if current is None else int(current))
        self._describe()

    def _describe(self, *_: object) -> None:
        times = self._chosen_times()
        scenario = self.ctx.db.scenarios.get(str(self.scenario.currentData()))
        self.start.setEnabled(bool(times) and scenario is not None)
        self.form.setRowVisible(
            self.every_link, scenario is not None and not scenario.only_one_medium
        )
        if not times or scenario is None:
            self.summary.setText(tr("Escolha pelo menos um horário."))
            self.cost.setText("")
            self.limit.setVisible(False)
            return
        self.name.setPlaceholderText(self._usual_title(scenario, times))
        days = self.length.currentData()
        first = plan.moment(service.first_useful_day(times), times[0])
        now = datetime.now().astimezone()
        today = [m for t in times if (m := plan.moment(now.date(), t)) > now]
        first = today[0] if today else first
        count = trn("{n} medição por dia", "{n} medições por dia", len(times)).format(n=len(times))
        text = tr("{count}, a partir de {when}.").format(count=count, when=textfmt.soon(first))
        if self.campaign is not None and days is not None:
            last = plan.first_day(self.campaign) + timedelta(days=days - 1)
            if last < first.date():
                self.start.setEnabled(False)
                text = tr("Com esta duração ela já teria terminado: começou em {day}.").format(
                    day=textfmt.day(plan.first_day(self.campaign))
                )
            else:
                text += " " + tr("Termina em {day}.").format(day=textfmt.day(last))
        self.summary.setText(text)
        wanted, provider = int(self.speed.currentData() or 0), self.ctx.config.provider
        links = 2 if self._measures_all(scenario) else 1
        use = service.estimate(
            self.ctx.db,
            scenario,
            profile=Profile(self.profile.currentData()),
            speed_tests_per_day=wanted,
            days=days,
            links=links,
            provider=provider,
        )
        self.cost.setText(service.data_text(use))
        limit = service.speed_limit_text(wanted, provider, links)
        self.limit.setText(limit or "")
        self.limit.setVisible(limit is not None)
        self._grow()

    @staticmethod
    def _usual_title(scenario: Scenario, times: Sequence[str]) -> str:
        return f"{scenario.title} · {plan.often_text(times)}"

    def _measures_all(self, scenario: Scenario) -> bool:
        return self.every_link.isChecked() and not scenario.only_one_medium

    # --- saving ---------------------------------------------------------------------------------

    def _accept(self) -> None:
        ctx = self.ctx
        scenario = ctx.db.scenarios.get(str(self.scenario.currentData()))
        times = self._chosen_times()
        if scenario is None or not times:
            return
        chosen: dict[str, Any] = {
            "title": self.name.text().strip() or self._usual_title(scenario, times),
            "times": times,
            "days": self.length.currentData(),
            "speed_tests_per_day": int(self.speed.currentData() or 0),
            "profile": Profile(self.profile.currentData()),
            "every_link": self._measures_all(scenario),
            "room": self.room.room,
            "db_path": ctx.db_path,
        }
        try:
            if self.campaign is None:
                self.created = service.create(ctx.db, ctx.scheduler(), scenario, **chosen)
            else:
                service.edit(ctx.db, ctx.scheduler(), self.campaign, **chosen)
        except SchedulerError as exc:
            dialogs.inform(self, tr("O sistema não aceitou o agendamento"), str(exc), error=True)
            return
        ctx.data_changed.emit()
        self.accept()


def _lengths(campaign: Campaign | None) -> list[int | None]:
    """The usual lengths, and the one the campaign has when it is another."""
    known = {n for n in LENGTHS if n is not None}
    if campaign is not None and campaign.days is not None:
        known.add(campaign.days)
    return [*sorted(known), None]


def _days(days: int) -> str:
    return trn("{n} dia", "{n} dias", days).format(n=days)


__all__ = ["CampaignEditor"]
