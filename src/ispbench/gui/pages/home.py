"""Início: the active scenario, one button to test, the last result, what the connection is good
for, and the last days (docs/plano/06-aplicativo.md, 6.4)."""

from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from datetime import datetime
from functools import partial

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QShowEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ispbench import labels, textfmt
from ispbench.analysis.verdicts import Verdict
from ispbench.campaigns import courtesy, plan, service
from ispbench.campaigns.plan import Stage
from ispbench.deciding import Found
from ispbench.domain import Medium, Profile, Scenario
from ispbench.environment import signal_word
from ispbench.gui import charts, dialogs, icons, library, news
from ispbench.gui.cable_card import cable_notice
from ispbench.gui.connected import LOOK_MS
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import notice_card
from ispbench.gui.going_card import GoingCard
from ispbench.gui.home_chart import HomeChart
from ispbench.gui.isps.lately import today_text
from ispbench.gui.meanwhile_card import meanwhile_card
from ispbench.gui.rooms import RoomCombo
from ispbench.gui.small_drawings import usual_text
from ispbench.gui.widgets import (
    Card,
    ChoiceTile,
    Combo,
    HeroFrame,
    MediumPicker,
    Page,
    button,
    clear_layout,
    column,
    dots,
    label,
    level_badge,
    link,
    row,
    show_if,
    tabular,
    titled,
)
from ispbench.i18n import N_, tr, trn
from ispbench.netinfo import NetContext
from ispbench.services import (
    ONLY,
    Connection,
    Measured,
    RoomSide,
    by_medium,
    connections,
    dns_notice,
    listed,
    measured,
    media_count,
    move_runs,
    new_scene,
    plan_share,
    room_sides,
    run_verdicts,
    week_cells,
)
from ispbench.usual import usual
from ispbench.watch import service as watching
from ispbench.watch.state import Status

VERDICT_DAYS = 30
CABLE_DAYS = 7
"""For how long a drop of the cable that is over is still news."""
HERO_SIDE_BY_SIDE = 860
"""Room for the last result beside the buttons."""
PARTS = (
    ("follow", N_("Vou jogar e Vou entrar numa reunião")),
    ("connections", N_("Por conexão")),
    ("rooms", N_("Por cômodo")),
    ("verdicts", N_("Para o que serve")),
    ("next", N_("Próximo passo e novidades")),
    ("away", N_("Enquanto você esteve fora")),
    ("falls", N_("Quedas dos últimos dias")),
    ("campaign", N_("Campanhas")),
    ("days", N_("O gráfico dos dias")),
)
"""What the person may take off this screen. What is wrong right now always shows."""
WHOLE_HOME = ""
Same = tuple[Medium | None, str | None, str | None]
"""The medium, the connection and the room that the screen is about."""
PROFILE_TEXT = {
    Profile.QUICK: (Profile.QUICK, N_("Rápido"), N_("cerca de 1 minuto")),
    Profile.STANDARD: (Profile.STANDARD, N_("Padrão"), N_("cerca de 4 minutos, com rota")),
}


def _field_name(text: str) -> QLabel:
    """The names of the choices of the test take the same width, so the fields line up."""
    name = label(text, "small", wrap=False)
    metrics = name.fontMetrics()
    name.setMinimumWidth(
        max(metrics.horizontalAdvance(tr(x)) for x in ("Teste", "Por", "Onde")) + 6
    )
    return name


def _median(values: Sequence[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return statistics.median(known) if known else None


def _name(context: NetContext) -> str:
    """``Cabo``, ``Wi-Fi 6 (5 GHz)``."""
    wifi = context.wifi
    return labels.medium_text(
        context.iface_kind, wifi.standard if wifi else None, wifi.band_ghz if wifi else None
    )


class HomePage(Page):
    test_requested = Signal(str)
    """``test`` or ``diagnosis``."""
    open_run = Signal(str)
    create_scenario = Signal()
    open_campaigns = Signal()
    compare_dns = Signal()
    compare_sides = Signal(str, str)
    """Two connections of the scenario, as the compare screen calls them."""
    compare_rooms = Signal(str, str, str)
    """A scenario and two of its rooms."""
    open_map = Signal()
    open_outages = Signal()
    follow = Signal(str)
    """``game`` or ``meeting``: follow it from now on; empty to see the ones of before."""
    go = Signal(str)
    """A screen, or a part of the settings (``settings:backup``)."""
    open_isps = Signal(str)
    """The tab of the ISPs to open."""
    see_example = Signal()
    discarded = Signal(str)
    """The last run went to the trash."""
    watch = Signal()
    """Follow the run that somebody else, like a campaign, is doing now."""

    def __init__(self, ctx: AppContext, *, running: Callable[[], bool]) -> None:
        super().__init__()
        self.ctx = ctx
        self._running = running
        self._chosen: dict[str, str] = {}
        """Of each scenario, the connection whose numbers are on the screen."""
        self._chosen_room: dict[str, str] = {}
        """The same for the room; ``WHOLE_HOME`` for all of them together."""
        self._known: Found | None = None
        self.next_place: QWidget | None = None
        self._via = QWidget()
        ctx.connected.changed.connect(self._show_via)
        self._look = QTimer(self)
        self._look.setInterval(LOOK_MS)
        self._look.timeout.connect(self._look_at_connections)
        self._look.start()
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        super().showEvent(event)
        self._look_at_connections()

    def _look_at_connections(self) -> None:
        """A cable plugged in now is offered now."""
        if self.isVisible() and not self._running():
            self.ctx.connected.look()

    def refresh(self) -> None:
        self.clear()
        ctx = self.ctx
        scenario = ctx.active_scenario()
        if scenario is None:
            self._welcome()
            return
        everything = measured(ctx.db, scenario_id=scenario.id, days=VERDICT_DAYS)
        only = ctx.config.medium(scenario.id)
        medium = Medium(only) if only else None
        counts = media_count(everything)
        recent = by_medium(everything, medium)
        found = connections(recent)
        shown = self._shown(scenario, found, recent)
        if shown is not None:
            recent = list(shown.items)
        rooms = room_sides(recent)
        place = self._shown_room(scenario, rooms, recent)
        everywhere = recent
        if place is not None:
            recent = list(place.items)
        last_any = recent[0] if recent else None
        if last_any is None:
            older = measured(ctx.db, scenario_id=scenario.id, limit=1, medium=medium)
            last_any = older[0] if older else None
        several = shown is not None and len(found) > 1
        named = shown is not None and (several or medium is not None)
        what = [shown.name if shown and named else None, last_any.run.room if last_any else None]
        self.add(self._hero(scenario, last_any, " · ".join(w for w in what if w) or None))
        self.add(GoingCard(ctx, self.watch.emit))
        since = ctx.meanwhile(scenario) if self._shows("away") else None
        if since is not None:
            self.add(meanwhile_card(since, self.go.emit, self._seen_it))
        told = news.card(ctx, self.go.emit, self._refresh_here, measured_once=last_any is not None)
        if told is not None:
            self.add(told)
        falls = self._falls(scenario, medium)
        state = watching.current()
        if falls is not None and state is not None and state.status is Status.DOWN:
            self.add(falls)  # it is happening now: before any number
            falls = None
        wire = None if medium is Medium.WIFI else self._cable(scenario)
        if wire is not None:
            self.add(wire)
        if medium is not None or all(counts[m] for m in ONLY):
            self.add(self._medium_line(scenario, only, counts))
        if medium is not None and not recent:
            self.add(self._none_by(scenario, medium, counts))
            self.body.addStretch(1)
            return
        if several and self._shows("connections"):
            self.add(self._by_connection(scenario, found, shown))
        if len(rooms) > 1 and self._shows("rooms"):
            self.add(self._by_room(scenario, rooms, place, everywhere))
        if self._shows("verdicts"):
            self.add(self._verdicts(recent, place.room if place else None))
        changed = self._scene_notice(recent, scenario)
        if changed is not None:
            self.add(changed)
        self.next_place = QWidget()
        self.next_place.setLayout(column(spacing=16))
        self.add(self.next_place)
        self.next_place.setVisible(self._shows("next"))
        self._show_next()
        notice = self._dns_notice(recent)
        if notice is not None:
            self.add(notice)
        if falls is not None and self._shows("falls"):
            self.add(falls)
        campaign = self._campaign(scenario, last_any is not None)
        if campaign is not None and self._shows("campaign"):
            self.add(campaign)
        same = (medium, shown.key if shown else None, place.room if place else None)
        if self._shows("days"):
            self.add(self._days(recent, scenario.plan_down_mbps, same))
        self.add(row(None, link(tr("Escolher o que aparece aqui"), self._choose_parts)))
        self.body.addStretch(1)

    # --- parts ----------------------------------------------------------------------------------

    def _seen_it(self) -> None:
        self.ctx.came_back("")
        self.ctx.was_here()
        self._refresh_here()

    def _shows(self, part: str) -> bool:
        return part not in self.ctx.config.home_hidden

    def _choose_parts(self) -> None:
        menu = self.parts_menu()
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def parts_menu(self) -> QMenu:
        menu = QMenu(self)
        for key, name in PARTS:
            action = menu.addAction(tr(name))
            action.setCheckable(True)
            action.setChecked(self._shows(key))
            action.toggled.connect(partial(self._show_part, key))
        return menu

    def _show_part(self, part: str, shown: bool) -> None:
        hidden = [key for key, _ in PARTS if not (shown if key == part else self._shows(key))]
        self.ctx.save_config(self.ctx.config.with_(home_hidden=tuple(hidden)))
        self._refresh_here()

    def _medium_line(
        self, scenario: Scenario, only: str, counts: dict[Medium | None, int]
    ) -> QBoxLayout:
        """Everything below is of the cable, of the Wi-Fi, or of both. The choice is of each
        scenario, and it stays."""
        picker = self.medium = MediumPicker(self.ctx.tokens)
        picker.select(only)
        picker.show_counts(counts)
        picker.chosen.connect(partial(self._look_only_at, scenario.id))
        return self.fold(row(label(tr("Mostrar"), "small", wrap=False), picker, None))

    def _look_only_at(self, scenario_id: str, medium: str) -> None:
        self.ctx.save_config(self.ctx.config.with_medium(scenario_id, medium))
        self._refresh_here()
        self.medium.buttons[medium].setFocus()

    def _none_by(
        self, scenario: Scenario, medium: Medium, counts: dict[Medium | None, int]
    ) -> Card:
        """Nothing by the cable yet: what there is, and what to do to have it."""
        cable = medium is Medium.ETHERNET
        other = counts[Medium.WIFI if cable else Medium.ETHERNET]
        card = Card()
        card.add(
            label(
                tr("Nenhuma medição por cabo nos últimos 30 dias")
                if cable
                else tr("Nenhuma medição por Wi-Fi nos últimos 30 dias"),
                "h3",
            )
        )
        if cable:
            text = tr(
                "Há {n} por Wi-Fi. Ligue o cabo e teste de novo: as próximas da campanha também "
                "já contam."
            )
        else:
            text = tr("Há {n} por cabo. Solte o cabo e teste de novo pelo Wi-Fi.")
        card.add(label(text.format(n=other), "muted"))
        show = button(tr("Mostrar tudo"), on_click=partial(self._look_only_at, scenario.id, ""))
        card.add(row(show, None))
        return card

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
                    "Crie um cenário para a sua casa: a operadora e o plano. O app descobre "
                    "sozinho se é cabo ou Wi-Fi. Depois, diga em que cômodo está e um clique faz "
                    "o teste."
                ),
                "muted",
            )
        )
        action = button(tr("Criar o primeiro cenário"), "primary", icon_name="plus", tokens=t)
        action.setObjectName("cta")
        action.clicked.connect(self.create_scenario.emit)
        layout.addLayout(row(action, None))
        self.add(hero)
        look = Card(margins=(24, 20, 24, 20))
        look.add(label(tr("Quer só olhar?"), "h3"))
        look.add(
            label(
                tr("Veja o app com dados de exemplo: duas operadoras inventadas, seis semanas de "
                   "medições. Sai com um clique."),
                "muted",
            )
        )  # fmt: skip
        look.add(row(button(tr("Ver com dados de exemplo"), on_click=self.see_example.emit), None))
        self.add(look)
        self.body.addStretch(1)

    def _shown(
        self, scenario: Scenario, found: list[Connection], recent: list[Measured]
    ) -> Connection | None:
        """The connection the person chose, or else the one of the last test; of the ones measured
        together, the first."""
        if not found:
            return None
        wanted = self._chosen.get(scenario.id)
        last = recent[0]
        together = last.seen.collection
        ids = {
            m.run.id for m in recent if m is last or (together and m.seen.collection == together)
        }
        return next(
            (c for c in found if c.key == wanted),
            next(c for c in found if any(m.run.id in ids for m in c.items)),
        )

    def _shown_room(
        self, scenario: Scenario, rooms: list[RoomSide], recent: list[Measured]
    ) -> RoomSide | None:
        """The room the person chose, or else the one of the last test; ``None`` is all of them,
        which is also what there is with a single one."""
        wanted = self._chosen_room.get(scenario.id)
        if len(rooms) < 2 or wanted == WHOLE_HOME:
            return None
        last = recent[0].run.room
        chosen = next((r for r in rooms if r.room is not None and r.room == wanted), None)
        return chosen or next((r for r in rooms if r.room is not None and r.room == last), None)

    def _by_room(
        self,
        scenario: Scenario,
        rooms: list[RoomSide],
        shown: RoomSide | None,
        everywhere: list[Measured],
    ) -> QWidget:
        """Where in the home the internet is good: each room, the fastest first."""
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        head = row(label(tr("Por cômodo"), "h3"), None, spacing=18)
        named = [r.room for r in rooms if r.room is not None]
        if len(named) > 1:
            first = shown.room if shown is not None and shown.room else named[0]
            other = next(r for r in named if r != first)
            compare = link(
                tr("Comparar"), partial(self.compare_rooms.emit, scenario.id, first, other)
            )
            compare.setAccessibleName(tr("Comparar os cômodos deste cenário"))
            head.addWidget(compare)
        head.addWidget(link(tr("Ver no mapa"), self.open_map.emit))
        layout.addLayout(head)
        best = max((r.download_mbps or 0.0 for r in rooms), default=0.0)
        whole = _median([m.metrics.download_mbps for m in everywhere])
        tile = ChoiceTile(
            tr("Casa toda"),
            textfmt.mbps(whole),
            textfmt.runs(len(everywhere)),
            share=(whole or 0.0) / best if best else None,
        )
        tile.setChecked(shown is None)
        tile.clicked.connect(partial(self._choose_room, scenario.id, WHOLE_HOME))
        tiles = [tile]
        for room in rooms:
            if room.room is None:
                continue
            signal = room.signal_dbm
            detail = (
                tr("latência de {ms} · {count}").format(
                    ms=textfmt.ms(room.latency_ms), count=textfmt.runs(len(room.items))
                )
                if signal is None
                else tr("sinal {word} · {count}").format(
                    word=signal_word(signal), count=textfmt.runs(len(room.items))
                )
            )
            speed = room.download_mbps
            tile = ChoiceTile(
                room.room,
                textfmt.mbps(speed),
                detail,
                share=(speed or 0.0) / best if best else None,
            )
            tile.setChecked(room is shown)
            tile.clicked.connect(partial(self._choose_room, scenario.id, room.room))
            tiles.append(tile)
        layout.addLayout(self.flow(tiles, most=min(4, max(2, len(tiles))), spacing=12))
        layout.addWidget(
            label(
                tr(
                    "Do download mais rápido ao mais lento. O que vem abaixo é do cômodo escolhido."
                ),
                "small",
            )
        )
        return holder

    def _by_connection(
        self, scenario: Scenario, found: list[Connection], shown: Connection | None
    ) -> QWidget:
        """The connections of the scenario side by side. Each has its own numbers: choosing one
        changes what the rest of the screen is about."""
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        head = row(label(tr("Por conexão"), "h3"), None)
        if len(found) > 1:
            others = [c for c in found if c is not shown]
            pair = [f"{scenario.id}|{c.key}" for c in ((shown or found[0]), others[0])]
            compare = link(tr("Comparar"), lambda: self.compare_sides.emit(*pair))
            compare.setAccessibleName(tr("Comparar as conexões deste cenário"))
            head.addWidget(compare)
        layout.addLayout(head)
        speeds = [_median([m.metrics.download_mbps for m in c.items]) for c in found]
        best = max((s for s in speeds if s is not None), default=None)
        tiles = []
        for connection, speed in zip(found, speeds, strict=True):
            latency = _median([m.metrics.latency_ms for m in connection.items])
            count = textfmt.runs(len(connection.items))
            tile = ChoiceTile(
                connection.name,
                textfmt.mbps(speed),
                tr("latência de {ms} · {count}").format(ms=textfmt.ms(latency), count=count),
                share=speed / best if speed is not None and best else None,
            )
            tile.setChecked(connection is shown)
            tile.clicked.connect(partial(self._choose, scenario.id, connection.key))
            tiles.append(tile)
        layout.addLayout(self.flow(tiles, most=min(4, max(2, len(tiles))), spacing=12))
        layout.addWidget(
            label(
                tr("Medianas dos últimos 30 dias. O que vem abaixo é da conexão escolhida."),
                "small",
            )
        )
        return holder

    def _choose(self, scenario_id: str, key: str) -> None:
        self._chosen[scenario_id] = key
        self._refresh_here()

    def _choose_room(self, scenario_id: str, room: str) -> None:
        self._chosen_room[scenario_id] = room
        self._refresh_here()

    def _refresh_here(self) -> None:
        place = self.verticalScrollBar().value()
        self.refresh()
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(place))

    def _follow_line(self) -> QHBoxLayout:
        """For who is about to play or to talk, one click away."""
        t = self.ctx.tokens
        made = []
        choices = (("game", "gamepad-2", tr("Vou jogar")),
                   ("meeting", "video", tr("Vou entrar numa reunião")))  # fmt: skip
        for kind, icon_name, text in choices:
            each = QToolButton()
            each.setProperty("role", "onDark")
            each.setText(f" {text}")
            each.setAccessibleName(text)
            each.setIcon(icons.icon(icon_name, t.sidebar_text, 16))
            each.setIconSize(icons.size(16))
            each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            each.setCursor(Qt.CursorShape.PointingHandCursor)
            each.setToolTip(tr("Acompanha a conexão enquanto durar e explica cada travada."))
            each.clicked.connect(partial(self.follow.emit, kind))
            made.append(each)
        line = row(*made, None, spacing=6)
        line.setContentsMargins(-10, 0, 0, 0)  # the pictures under the button, not their edge
        return line

    def _hero(self, scenario: Scenario, last: Measured | None, connection: str | None) -> HeroFrame:
        t = self.ctx.tokens
        title, description = scenario.title, labels.describe(scenario)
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
        actions = row(test, slow, None, spacing=14)
        actions_width = test.minimumSizeHint().width() + slow.minimumSizeHint().width() + 14
        left.addLayout(actions)
        if self._shows("follow"):
            left.addLayout(self._follow_line())
        left.addSpacing(4)
        left.addLayout(self._where_line(scenario))
        left.addLayout(self._profile_line())
        self._via = QWidget()
        left.addWidget(self._via)
        self._show_via()
        left.addStretch(1)
        outer.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(4)
        if last is not None:
            m = last.metrics
            when = textfmt.ago(m.local_time)
            right.addWidget(
                label(
                    tr("{connection}, {when}").format(connection=connection, when=when)
                    if connection
                    else tr("Última medição, {when}").format(when=when),
                    "small",
                )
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
                    (tr("Latência"), textfmt.ms(m.latency_ms)),
                    (tr("Perda"), textfmt.pct(m.loss_pct)),
                ]
            else:
                # No speed this time: lead with what there is, and say why.
                big = textfmt.ms(m.latency_ms)
                spoken = tr("Latência: {value}").format(value=big)
                caption = (
                    tr("de latência; o teste de velocidade falhou")
                    if last.bundle.throughput
                    else tr("de latência; a velocidade não foi medida")
                )
                pairs = [
                    (tr("Jitter"), textfmt.ms(m.jitter_ms)),
                    (tr("Perda"), textfmt.pct(m.loss_pct)),
                ]
            value = tabular(label(big, "h1", wrap=False))
            value.setAccessibleName(spoken)
            right.addWidget(value)
            right.addWidget(label(caption, "muted"))
            if m.download_mbps is not None:
                normal = usual(self.ctx.db, last.run).get("download_mbps")
                if normal is not None:
                    right.addWidget(label(usual_text(normal, "Mbps"), "small"))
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
            details.setStyleSheet(f"color: {t.accent}; padding: 0;")
            menu = QMenu()
            menu.addAction(tr("Apagar esta medição"), partial(self._discard, m.run_id))
            others = dots(menu, tr("Mais ações para a última medição"), t, on_dark=True)
            right.addLayout(row(details, others, None, spacing=10))
        else:
            only = self.ctx.config.medium(scenario.id)
            right.addWidget(
                label(
                    {
                        "ethernet": tr("Ainda sem medições por cabo"),
                        "wifi": tr("Ainda sem medições por Wi-Fi"),
                    }.get(only, tr("Ainda sem medições")),
                    "h3",
                )
            )
            if not only:
                right.addWidget(
                    label(
                        tr(
                            "Faça o primeiro teste: leva cerca de um minuto e não precisa "
                            "configurar nada."
                        ),
                        "muted",
                    )
                )
        right.addStretch(1)
        outer.addLayout(right, 2)

        def arrange(room: int) -> None:
            parts = [left.minimumSize().width(), right.minimumSize().width()]
            narrow = room < max(HERO_SIDE_BY_SIDE, sum(parts) + 32 + 170 + 32)
            tight = room < max(parts) + 32 + 170
            outer.setDirection(
                QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
            )
            outer.setSpacing(22 if narrow else 32)
            outer.setContentsMargins(32, 28, 32 if tight else 170, 28)
            hero.field.setVisible(not tight)
            actions.setDirection(
                QBoxLayout.Direction.TopToBottom
                if room < actions_width + 64
                else QBoxLayout.Direction.LeftToRight
            )

        self.fit(hero, arrange)
        return hero

    def _show_via(self) -> None:
        """By which connection the next test goes, and the choice when there is more than one."""
        holder = self._via
        old = holder.layout()
        if old is not None:
            clear_layout(old)
            QWidget().setLayout(old)
        scenario = self.ctx.active_scenario()
        now = self.ctx.connected.now
        line = row(spacing=8)
        line.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(line)
        show_if(holder, scenario is not None and now is not None)
        if scenario is None or now is None:
            return
        if not now:
            line.addWidget(label(tr("Este computador está sem rede agora."), "small"), 1)
            return
        names = [_name(c) for c in now]
        if scenario.only_one_medium:
            here = next((n for c, n in zip(now, names, strict=True)
                         if c.iface_kind is scenario.medium), None)  # fmt: skip
            strangers = any(c.iface_kind is not scenario.medium for c in now)
            text = (
                tr("Mede por: {name}").format(name=here)
                if here
                else tr("Agora: {name}. O cenário é só de {medium}.").format(
                    name=names[0], medium=tr(labels.MEDIUM_LABELS[scenario.medium])
                )
            )
            line.addWidget(label(text, "small", wrap=not here))
            if strangers:
                every = link(tr("Aceitar todas as conexões"), partial(self._accept_all, scenario))
                every.setToolTip(
                    tr(
                        "O cenário passa a guardar cabo e Wi-Fi, cada um com os seus próprios "
                        "números, para comparar."
                    )
                )
                every.setStyleSheet(f"color: {self.ctx.tokens.accent}; padding: 0;")
                line.addWidget(every)
            line.addStretch(1)
            return
        if len(now) == 1:
            line.addWidget(label(tr("Mede por: {name}").format(name=names[0]), "small"), 1)
            return
        combo = Combo(on_dark=True)
        combo.setAccessibleName(tr("Por qual conexão medir"))
        kinds = [str(c.iface_kind) for c in now]
        short = [tr(labels.MEDIUM_LABELS[c.iface_kind]) for c in now if c.iface_kind]
        together = listed(short if len(set(short)) == len(now) else names)
        combo.addItem(tr("{names}, um por vez").format(names=together), "all")
        for context, name, kind in zip(now, names, kinds, strict=True):
            data = kind if kinds.count(kind) == 1 else context.interface
            combo.addItem(tr("Só {name}").format(name=name), data)
        combo.setCurrentIndex(max(0, combo.findData(self.ctx.config.via)))
        combo.currentIndexChanged.connect(
            lambda index: self.ctx.save_config(
                self.ctx.config.with_(via=str(combo.itemData(index)))
            )
        )
        line.addWidget(_field_name(tr("Por")))
        line.addWidget(combo)
        line.addStretch(1)

    def via(self) -> tuple[str, int]:
        """What the next test measures: the choice, and by how many connections."""
        now, scenario = self.ctx.connected.now or [], self.ctx.active_scenario()
        if scenario is None or scenario.only_one_medium or len(now) < 2:
            return "auto", 1
        wanted = self.ctx.config.via
        known = {str(c.iface_kind) for c in now} | {c.interface for c in now}
        return (wanted, 1) if wanted in known else ("all", len(now))

    def _accept_all(self, scenario: Scenario) -> None:
        library.accept_every_connection(self.ctx, scenario)

    def _where_line(self, scenario: Scenario) -> QHBoxLayout:
        """The room is of each measurement: walk with the computer, change it here and test."""
        ctx = self.ctx
        combo = self.where = RoomCombo(ctx, on_dark=True)
        combo.setToolTip(tr("Em que cômodo o computador está agora."))
        combo.fill(scenario, ctx.room_of(scenario))
        combo.chosen.connect(partial(ctx.go_to_room, scenario))
        return row(_field_name(tr("Onde")), combo, None, spacing=8)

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
        return row(_field_name(tr("Teste")), combo, None, spacing=8)

    def _verdicts(self, items: list[Measured], room: str | None = None) -> QWidget:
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
        if room is not None and count:
            caption = f"{room} · {caption}"
        layout.addWidget(label(tr("Para que a sua internet serve"), "h3"))
        layout.addWidget(label(caption, "small"))
        found: list[Verdict] = run_verdicts(items) if items else []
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
        cards: list[QWidget] = []
        for verdict in found:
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
            cards.append(card)
        layout.addLayout(self.flow(cards, most=5, spacing=10))
        return holder

    def _discard(self, run_id: str) -> None:
        library.throw_away(self.ctx, [run_id])
        self.discarded.emit(run_id)

    def show_known(self, found: Found) -> None:
        """What the screen of the ISPs worked out: it only lands here, without anything being read
        again."""
        self._known = found
        if self.next_place is not None and isValid(self.next_place):
            self._show_next()

    def _show_next(self) -> None:
        """A day out of the usual, and the next step of the comparison."""
        place, found, ctx = self.next_place, self._known, self.ctx
        layout = place.layout() if place is not None else None
        if place is None or layout is None:
            return
        clear_layout(layout)
        active = ctx.active_scenario()
        cards = []
        if found is not None and active is not None and found.question.active == active.id:
            if found.news is not None and any(t.odd for t in found.news.today):
                cards.append(self._odd_day(today_text(found.news.today)))
            step = self._next_step(found)
            if step is not None:
                cards.append(step)
        for card in cards:
            layout.addWidget(card)
        place.setVisible(bool(cards))

    def _odd_day(self, text: str) -> Card:
        card = Card(role="quiet", margins=(20, 14, 20, 14))
        card.setObjectName("oddDay")
        line = row(label(text), spacing=12)
        line.setStretch(0, 1)
        line.addWidget(link(tr("Ver o que mudou"), partial(self.open_isps.emit, "news")))
        card.add(line)
        return card

    def _next_step(self, found: Found) -> Card | None:
        between, ctx = found.versus, self.ctx
        if between is None or between.guide.step.kind == "done":
            return None
        step = between.guide.step
        key = f"{between.a.scenario.id}:{between.b.scenario.id}:{step.kind}"
        if key == ctx.config.step_off:
            return None
        card = Card(role="quiet", margins=(20, 14, 20, 14))
        card.setObjectName("nextStep")

        def hide() -> None:
            ctx.save_config(ctx.config.with_(step_off=key))
            self._show_next()

        words = column(label(tr("Próximo passo para comparar"), "label"), label(step.text),
                       spacing=1)  # fmt: skip
        line = row(spacing=12)
        line.addLayout(words, 1)
        line.addWidget(link(tr("Abrir a comparação"), partial(self.open_isps.emit, "versus")))
        line.addWidget(link(tr("Esconder"), hide))
        card.add(line)
        return card

    def _scene_notice(self, recent: list[Measured], scenario: Scenario) -> Card | None:
        """Another router or another computer in the middle of a scenario: offer to split it."""
        ctx = self.ctx
        found = new_scene(ctx.db, recent)
        if found is None or found.first.run.id == ctx.config.scene_notice_off:
            return None
        when = textfmt.when(found.first.metrics.local_time)
        ids = [m.run.id for m in found.runs]
        card = Card(margins=(22, 18, 22, 18))
        card.setObjectName("sceneNotice")
        card.add(label(tr("A conexão deste cenário mudou"), "h3"))
        lines = [change.sentence for change in found.changes]
        card.add(label("\n".join(lines)))
        card.add(
            label(
                trn(
                    "Vale para {n} medição, a de {when}. Num cenário separado, dá para comparar o "
                    "antes e o depois; juntas, as médias misturam duas conexões.",
                    "Vale para {n} medições, desde {when}. Num cenário separado, dá para comparar "
                    "o antes e o depois; juntas, as médias misturam duas conexões.",
                    len(ids),
                ).format(n=len(ids), when=when),
                "muted",
            )
        )

        def split() -> None:
            target = library.new_scenario_from(ctx, self, scenario)
            if target is not None:
                move_runs(ctx.db, ids, target)
                ctx.data_changed.emit()
                ctx.set_active(target.id)

        def hide() -> None:
            ctx.save_config(ctx.config.with_(scene_notice_off=found.first.run.id))
            self.refresh()

        card.add(
            row(
                button(
                    tr("Separar em outro cenário"),
                    icon_name="layers",
                    tokens=ctx.tokens,
                    on_click=split,
                ),
                link(tr("Está certo assim"), hide),
                None,
            )
        )
        return card

    def _cable(self, scenario: Scenario) -> Card | None:
        """The cable is at a lower speed than it can, or was this week. Until the person says it is
        solved: only they know they changed the cable."""
        ctx = self.ctx
        found = watching.cable(ctx.db, scenario.id, days=CABLE_DAYS)
        newest = found.slowed[0] if found is not None and found.slowed else None
        if found is None or newest is None:
            return None
        start = newest.start.isoformat()
        if start <= ctx.config.cable_notice_off:
            return None

        def hide() -> None:
            ctx.save_config(ctx.config.with_(cable_notice_off=start))
            self.refresh()

        return cable_notice(ctx.tokens, found, self.open_outages.emit, hide)

    def _dns_notice(self, recent: list[Measured]) -> Card | None:
        found = dns_notice(recent)
        ctx = self.ctx
        if found is None or found.server == ctx.config.dns_notice_off:
            return None

        def hide() -> None:
            ctx.save_config(ctx.config.with_(dns_notice_off=found.server))
            self.refresh()

        return notice_card(ctx.tokens, found.advice, self.compare_dns.emit, hide)

    def _falls(self, scenario: Scenario, medium: Medium | None) -> Card | None:
        """What the outage watch saw this week; nothing when all went well, or it is off."""
        state = watching.current()
        down = state is not None and state.status is Status.DOWN
        found = watching.seen(self.ctx.db, scenario.id, days=7, state=state).by(medium)
        total = found.availability(7)
        if total is None or not total.falls:
            return None
        see = link(tr("Ver as quedas"), self.open_outages.emit)
        card = Card(margins=(20, 14, 20, 16))
        title = trn("{n} queda em 7 dias", "{n} quedas em 7 dias", len(total.falls)).format(
            n=len(total.falls)
        )
        if down and state is not None:
            title = watching.state_text(state)[0]
        card.add(row(label(title, "h3", wrap=False), None, see))
        text = tr("{time} sem internet: {split}.").format(
            time=textfmt.seconds(total.down_s), split=watching.split_text(total)
        )
        card.add(label(text, "muted"))
        return card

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
            config = self.ctx.config
            if (pause := courtesy.pause_text(config, now)) is not None:
                text += " · " + pause.lower()
            elif (following := service.next_time(item.campaign, config, now)) is not None:
                text += " · " + tr("próxima {when}").format(when=textfmt.soon(following))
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

    def _last(self, recent: list[Measured], same: Same, days: int) -> list[Measured]:
        """The runs of the last days, of the same connection and room as the rest of the screen."""
        if days <= VERDICT_DAYS:
            return recent
        medium, connection, room = same
        scenario = self.ctx.active_scenario()
        found = by_medium(
            measured(self.ctx.db, scenario_id=scenario.id if scenario else None, days=days), medium
        )
        if connection is not None:
            found = [m for c in connections(found) if c.key == connection for m in c.items]
        if room is not None:
            found = [m for m in found if m.run.room == room]
        return found

    def _days(self, recent: list[Measured], plan: float | None, same: Same) -> QWidget:
        t = self.ctx.tokens
        items = [m.metrics for m in recent]
        holder = QWidget()
        layout = QHBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)

        scenario = self.ctx.active_scenario()
        assert scenario is not None  # noqa: S101 - for the type checker
        left = self.chart = HomeChart(self.ctx, self, scenario, partial(self._last, recent, same))

        cells, _ = week_cells(items, plan)
        grid_chart = charts.WeekGrid(t)
        grid_chart.set_cells(cells)
        right = Card()
        right.add(
            titled(
                label(tr("Sua semana, hora a hora"), "h3"),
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
        layout.addLayout(self.flow([left, right], most=2, spacing=16))
        return holder


__all__ = ["HomePage"]
