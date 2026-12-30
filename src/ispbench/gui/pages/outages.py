"""Quedas: the outage watch, on or off, and each time the internet fell
(docs/plano/06-aplicativo.md)."""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import QTimer
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import QGridLayout, QLabel, QMenu, QWidget

from ispbench import textfmt
from ispbench.analysis.cable import Cable, Episode
from ispbench.analysis.outages import Availability, Fall
from ispbench.campaigns.schedule import SchedulerError
from ispbench.domain import Medium, Place, Scenario
from ispbench.gui import dialogs, icons
from ispbench.gui.cable_card import cable_card
from ispbench.gui.context import AppContext
from ispbench.gui.timeline import OutageDays, fall_text, place_color
from ispbench.gui.widgets import (
    Card,
    Combo,
    MediumPicker,
    MetricTile,
    Page,
    button,
    clear_layout,
    column,
    dots,
    header,
    label,
    link,
    row,
    tabular,
)
from ispbench.i18n import N_, tr, trn
from ispbench.watch import service
from ispbench.watch.autostart import run_arguments
from ispbench.watch.state import State, Status

LIVE_MS = 5000
"""How often the state is read while the screen is open."""
PERIODS = ((7, N_("7 dias")), (30, N_("30 dias")), (90, N_("90 dias")), (365, N_("Um ano")))
SHOWN = 12
"""Falls in the list before "Ver todas"."""
NOTIFY_TEXT = (
    ("each", N_("A cada queda de mais de 20 s")),
    ("daily", N_("Um resumo por dia")),
    ("none", N_("Nunca")),
)


class OutagesPage(Page):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.period = 30
        self._live = QTimer(self)
        self._live.setInterval(LIVE_MS)
        self._live.timeout.connect(self._look)
        self._shown_state: tuple[str, str] | None = None

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        super().showEvent(event)
        self._live.start()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 - Qt
        self._live.stop()
        super().hideEvent(event)

    # --- the screen -----------------------------------------------------------------------------

    def refresh(self) -> None:
        self.clear()
        ctx = self.ctx
        self.add(
            header(
                tr("Quedas"),
                tr(
                    "O vigia confere a internet a cada segundo, mesmo com o app fechado. Anota "
                    "cada vez que ela cai, e quando o cabo cai de gigabit para 100 Mbps."
                ),
            )
        )
        self.state_card = Card(margins=(22, 18, 22, 18))
        self.add(self.state_card)
        self._show_state()
        scenario = ctx.active_scenario()
        if scenario is None:
            self.body.addStretch(1)
            return
        found = service.seen(ctx.db, scenario.id, days=self.period, state=service.current())
        everything = service.seen(ctx.db, scenario.id)
        wire = service.cable(ctx.db, scenario.id, days=max(self.period, 30))
        if not everything.spans and not everything.outages:
            if wire is not None:
                self.add(self._cable(wire))
            self.body.addStretch(1)
            return
        media = found.media
        only = ctx.config.medium(scenario.id)
        chosen = Medium(only) if only else None
        self.add(self._controls(scenario, media, only))
        found = found.by(chosen)
        total = found.availability(self.period)
        if total is None:
            self.add(self._nothing())
        else:
            self.add(self._tiles(total))
            if wire is not None and wire.slowed and chosen is not Medium.WIFI:
                self.add(self._cable(wire))
                wire = None
            self.add(self._days(found))
            if total.falls:
                self.add(self._list(total))
        if wire is not None and chosen is not Medium.WIFI:
            self.add(self._cable(wire))
        self.body.addStretch(1)

    def _cable(self, wire: Cable) -> Card:
        def delete(episode: Episode) -> None:
            self.ctx.db.ports.delete(episode.drops)
            self.ctx.data_changed.emit()

        return cable_card(self.ctx.tokens, wire, delete=delete)

    def _controls(self, scenario: Scenario, media: dict[Medium | None, int], only: str):  # type: ignore[no-untyped-def]
        period = Combo()
        period.setAccessibleName(tr("Período"))
        for days, name in PERIODS:
            period.addItem(tr(name), days)
        period.setCurrentIndex(max(0, period.findData(self.period)))

        def change(index: int) -> None:
            self.period = int(period.itemData(index))
            self.refresh()

        period.currentIndexChanged.connect(change)
        self.period_combo = period
        parts: list[QWidget | None] = [label(scenario.title, "h3", wrap=False), None]
        if len(media) > 2 or only:
            picker = MediumPicker(self.ctx.tokens)
            picker.show_counts(media)
            picker.select(only)

            def pick(value: str) -> None:
                self.ctx.save_config(self.ctx.config.with_medium(scenario.id, value))
                self.ctx.data_changed.emit()

            picker.chosen.connect(pick)
            parts.append(picker)
        parts.append(period)
        return self.fold(row(*parts))

    def _nothing(self) -> Card:
        card = Card(role="quiet", margins=(20, 14, 20, 14))
        card.add(label(tr("O vigia não olhou esta conexão neste período."), "muted"))
        return card

    # --- on or off ------------------------------------------------------------------------------

    def _look(self) -> None:
        state = service.current()
        now = service.state_text(state) if state is not None else ("", "")
        if now != self._shown_state:
            self._show_state()

    def _installed(self) -> bool:
        try:
            return self.ctx.autostart().installed()
        except SchedulerError:
            return False

    def _show_state(self) -> None:
        card, t = self.state_card, self.ctx.tokens
        clear_layout(card.body)
        state = service.current()
        self._shown_state = service.state_text(state) if state is not None else ("", "")
        on = state is not None or self._installed()
        if not on:
            self._show_off(card)
            return
        if state is None:
            title, text = tr("O vigia está começando"), tr("Ele aparece aqui em alguns segundos.")
            color = t.text_muted
        else:
            title, text = self._shown_state
            color = {Status.OK: t.ok, Status.DOWN: t.error, Status.ELSEWHERE: t.text_muted}[
                state.status
            ]
        dot = QLabel()
        dot.setFixedSize(12, 12)
        dot.setStyleSheet(f"background: {color}; border-radius: 6px;")
        head = row(dot, label(title, "h3"), spacing=10)
        head.setStretch(1, 1)
        words = column(head, label(self._where(state, text), "muted"), spacing=4)
        notify = Combo()
        notify.setAccessibleName(tr("Avisos do vigia"))
        for value, name in NOTIFY_TEXT:
            notify.addItem(tr(name), value)
        config = self.ctx.config
        notify.setCurrentIndex(max(0, notify.findData(config.watch_notify)))
        notify.currentIndexChanged.connect(
            lambda i: self.ctx.save_config(
                self.ctx.config.with_(watch_notify=str(notify.itemData(i)))
            )
        )
        notify.setToolTip(tr("Entre 23h e 7h ele anota, mas não avisa."))
        self.notify = notify
        menu = QMenu()
        active = self.ctx.active_scenario()
        watched = service.watched_scenario(self.ctx.db, config)
        if active is not None and watched is not None and active.id != watched.id:
            menu.addAction(tr("Vigiar “{title}”").format(title=active.title), self.turn_on)
        menu.addAction(tr("Desligar o vigia"), self.turn_off)
        caption = label(tr("Avisar"), wrap=False)
        caption.setBuddy(notify)
        line = row(caption, notify, dots(menu, tr("Mais ações do vigia"), t))
        line.insertLayout(0, words, 1)
        card.add(self.fold(line, inside=44))

    def _where(self, state: State | None, text: str) -> str:
        known = state.scenario_id if state is not None else None
        scenario = (
            self.ctx.db.scenarios.get(known) if known else None
        ) or service.watched_scenario(self.ctx.db, self.ctx.config)
        return text if scenario is None else f"{scenario.title}. {text}"

    def _show_off(self, card: Card) -> None:
        scenario = self.ctx.active_scenario()
        card.add(label(tr("O vigia está desligado"), "h3"))
        card.add(
            label(
                tr(
                    "Uma campanha mede de tempos em tempos e pode não ver uma queda curta. O vigia "
                    "vê todas as de 5 segundos ou mais, diz quanto duraram e se foi a operadora "
                    "ou o Wi-Fi daqui."
                ),
                "muted",
            )
        )
        card.add(
            label(
                tr(
                    "Ele usa cerca de 20 MB de internet por dia e quase nada do computador. Só "
                    "olha a rede deste cenário: num café ou na casa de alguém, espera."
                ),
                "muted",
            )
        )
        go = button(
            tr("Ligar o vigia"), "primary", icon_name="zap", tokens=self.ctx.tokens,
            on_click=self.turn_on,
        )  # fmt: skip
        go.setEnabled(scenario is not None)
        self.turn_on_button = go
        watched = (
            tr("Vai vigiar: {title}").format(title=scenario.title)
            if scenario is not None
            else tr("Crie um cenário primeiro: ele diz qual internet vigiar.")
        )
        card.add(row(go, label(watched, "small", wrap=False), None, spacing=14))

    def turn_on(self) -> None:
        ctx, scenario = self.ctx, self.ctx.active_scenario()
        if scenario is None:
            return
        ctx.save_config(ctx.config.with_(watch_scenario=scenario.id))
        try:
            ctx.autostart().install(run_arguments(ctx.db_path))
        except SchedulerError as exc:
            dialogs.inform(self, tr("O sistema não aceitou o vigia"), str(exc), error=True)
        self.refresh()

    def turn_off(self) -> None:
        try:
            self.ctx.autostart().remove()
        except SchedulerError as exc:
            dialogs.inform(self, tr("O sistema não desligou o vigia"), str(exc), error=True)
        self.refresh()

    # --- the numbers ----------------------------------------------------------------------------

    def _tiles(self, total: Availability) -> QGridLayout:
        t = self.ctx.tokens
        longest = total.longest
        isp_down = sum(f.seconds for f in total.of(Place.ISP, Place.UNKNOWN))
        tiles = [
            MetricTile(
                tr("Operadora no ar"),
                service.percent_text(total.isp_pct),
                tr("em {time} de vigia").format(time=textfmt.span(total.watched_s)),
                tokens=t,
                help_key="availability",
            ),
            MetricTile(
                tr("Quedas"),
                textfmt.number(len(total.falls), 0),
                service.split_text(total) or tr("nenhuma neste período"),
                tokens=t,
            ),
            MetricTile(
                tr("Tempo sem internet"),
                textfmt.seconds(total.down_s),
                tr("{time} da operadora").format(time=textfmt.seconds(isp_down))
                if total.falls
                else "",
                tokens=t,
            ),
            MetricTile(
                tr("Maior queda"),
                textfmt.seconds(longest.seconds) if longest else textfmt.DASH,
                tr("{when}. Metade durou menos de {time}.").format(
                    when=textfmt.when(longest.start.astimezone()),
                    time=textfmt.seconds(total.typical_s),
                )
                if longest and len(total.falls) > 2
                else textfmt.when(longest.start.astimezone())
                if longest
                else "",
                tokens=t,
            ),
        ]
        return self.flow(tiles, most=4)

    def _days(self, found: service.Seen) -> Card:
        card = Card(margins=(22, 18, 22, 18))
        days = found.days(min(self.period, 31))
        chart = OutageDays(self.ctx.tokens, days, title=tr("As quedas de cada dia"))
        self.chart = chart
        see = link(
            tr("Ver como tabela"),
            lambda: dialogs.show_table(self, tr("As quedas de cada dia"), chart),
        )
        card.add(row(label(tr("Dia a dia"), "h3"), None, see))
        card.add(chart)
        return card

    def _list(self, total: Availability) -> Card:
        t = self.ctx.tokens
        card = Card(margins=(22, 18, 22, 14))
        card.add(label(tr("Cada queda"), "h3"))
        table = QGridLayout()
        table.setHorizontalSpacing(18)
        table.setVerticalSpacing(8)
        table.setColumnStretch(3, 1)
        for index, fall in enumerate(total.falls[:SHOWN]):
            going = fall.outage.ended_at is None
            table.addWidget(
                tabular(label(textfmt.when(fall.start.astimezone()), wrap=False)), index, 0
            )
            lasted = textfmt.seconds(fall.seconds)
            table.addWidget(
                tabular(label(tr("{time}, ainda fora").format(time=lasted) if going else lasted,
                              "strong", wrap=False)),
                index, 1,
            )  # fmt: skip
            table.addLayout(self._place(fall), index, 2)
            if not going:
                menu = QMenu()
                menu.addAction(tr("Não foi queda: apagar"), partial(self._delete, fall))
                name = tr("Mais ações para a queda de {when}").format(
                    when=textfmt.when(fall.start.astimezone())
                )
                table.addWidget(dots(menu, name, t), index, 4)
        card.add(table)
        if len(total.falls) > SHOWN:
            rest = len(total.falls)
            card.add(
                row(
                    link(
                        trn("Ver todas: {n} queda", "Ver todas: {n} quedas", rest).format(n=rest),
                        lambda: dialogs.show_rows(
                            self,
                            tr("Cada queda"),
                            [tr("Dia"), tr("Queda")],
                            [
                                [textfmt.day(f.start.astimezone().date()), fall_text(f)]
                                for f in total.falls
                            ],
                        ),
                    ),
                    None,
                )
            )
        return card

    def _place(self, fall: Fall):  # type: ignore[no-untyped-def]
        t, place = self.ctx.tokens, fall.outage.place
        mark = QLabel()
        mark.setFixedSize(8, 14 if place is not Place.HOME else 7)
        mark.setStyleSheet(f"background: {place_color(t, place)};")
        text = tr(service.PLACE_NAME[place])
        parts = [mark, label(text, wrap=False)]
        if fall.outage.medium in (Medium.ETHERNET, Medium.WIFI):
            by = QLabel()
            name = "ethernet-port" if fall.outage.medium is Medium.ETHERNET else "wifi"
            by.setPixmap(icons.icon(name, t.text_muted, 15).pixmap(15, 15))
            by.setToolTip(
                tr("Vista pelo cabo") if fall.outage.medium is Medium.ETHERNET
                else tr("Vista pelo Wi-Fi")
            )  # fmt: skip
            parts.append(by)
        return row(*parts, None, spacing=8)

    def _delete(self, fall: Fall) -> None:
        """The person knows better: they turned the router off themselves."""
        self.ctx.db.outages.delete([fall.outage.id])
        self.ctx.data_changed.emit()


__all__ = ["OutagesPage"]
