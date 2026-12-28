"""Mapa: the plan of the home, drawn by hand, and on it where the internet is good. The person
walks with the computer, clicks where it is, and measures there (docs/plano/06-aplicativo.md)."""

from __future__ import annotations

import time
from dataclasses import replace
from functools import partial
from typing import Any

from PySide6.QtCore import QStandardPaths, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QFileDialog,
    QMenu,
    QProgressBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench import homemap, textfmt
from ispbench.analysis.heatmap import Ground, heat
from ispbench.domain import FloorPlan, Medium, Profile, Scenario, new_id
from ispbench.domain.clock import utc_now
from ispbench.domain.floorplan import Point
from ispbench.environment import signal_word
from ispbench.gui import dialogs, icons, library
from ispbench.gui.context import AppContext
from ispbench.gui.measure import MeasureProcess, failure_text, run_arguments
from ispbench.gui.plan_canvas import HeatLegend, PlanCanvas, Spot, Tool
from ispbench.gui.rooms import ask_room
from ispbench.gui.widgets import (
    Card,
    Combo,
    Page,
    button,
    clear_layout,
    column,
    empty_state,
    label,
    link,
    more,
    row,
)
from ispbench.homemap import METRICS, MapMetric, Place
from ispbench.i18n import N_, tr, trn
from ispbench.services import Measured, connections, known_rooms, measured, room_as_place

PERIODS = (
    (1, N_("Últimas 24 horas")),
    (7, N_("Últimos 7 dias")),
    (30, N_("Últimos 30 dias")),
    (None, N_("Qualquer data")),
)
SIDE_BY_SIDE = 760
TOOLS = (
    (Tool.ROOM, "vector-square", N_("Cômodo"),
     N_("Arraste de um canto ao outro do cômodo e dê o nome dele. É o jeito mais rápido.")),
    (Tool.WALL, "pen-line", N_("Parede"),
     N_("Rabisque as paredes de uma vez só: o app endireita os riscos e fecha os cantos.")),
    (Tool.DOOR, "door-open", N_("Porta"), N_("Clique na parede, no lugar da porta.")),
    (Tool.ROUTER, "router", N_("Roteador"), N_("Clique onde o roteador fica.")),
    (Tool.NAME, "type", N_("Nome"), N_("Clique dentro de um cômodo para dizer o nome dele.")),
    (Tool.ERASE, "eraser", N_("Apagar"), N_("Clique no que quer tirar.")),
)  # fmt: skip


class MapPage(Page):
    open_run = Signal(str)
    create_scenario = Signal()
    over = Signal()
    """A measurement made here ended."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.editing = False
        self.scenario: Scenario | None = None
        self.plan: FloorPlan | None = None
        self.ground: Ground | None = None
        self.found: list[Place] = []
        self.missing: dict[str, int] = {}
        self.shown: MapMetric = METRICS[0]
        self.closed = False
        self._connection: str | None = None
        self._started = 0.0
        self._planned = 20.0
        self._live = ""
        self._note = ""
        self.process = MeasureProcess()
        self.process.progress.connect(self._event)
        self.process.ended.connect(self._ended)
        self._clock = QTimer(self)
        self._clock.setInterval(200)
        self._clock.timeout.connect(self._tick)
        ctx.connected.changed.connect(self._say)
        self._build()

    @property
    def running(self) -> bool:
        return self.process.running

    # --- layout ---------------------------------------------------------------------------------

    def _build(self) -> None:
        t = self.ctx.tokens
        self.edit_button = button(
            tr("Editar a planta"), icon_name="pencil", tokens=t, on_click=partial(self.edit, True)
        )
        self.done_button = button(
            tr("Pronto"), "primary", icon_name="check", tokens=t, on_click=partial(self.edit, False)
        )
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._fill_menu)
        self.more = more(self.menu, tr("Mais ações para o mapa"), t)
        self.title = label("", "h2")
        self.subtitle = label("", "muted")
        top = row(self.edit_button, self.more, self.done_button)
        top.insertLayout(0, column(self.title, self.subtitle, spacing=4), 1)
        for each in (self.edit_button, self.more, self.done_button):
            top.setAlignment(each, Qt.AlignmentFlag.AlignBottom)
        self.add(top)
        self.notice = library.NoticeBar(t)
        self.add(self.notice)

        self.welcome = QWidget()
        self._welcome = QVBoxLayout(self.welcome)
        self._welcome.setContentsMargins(0, 0, 0, 0)
        self.add(self.welcome)
        self.toolbar = self._tool_line()
        self.add(self.toolbar)
        self.bar = self._measure_bar()
        self.add(self.bar)

        self.board = Card(margins=(14, 14, 14, 14))
        self.filters = self._filter_line()
        self.board.add(self.filters)
        self.canvas = PlanCanvas(t)
        self.canvas.ask_name = self._ask_name
        self.canvas.edited.connect(self._edited)
        self.canvas.placed.connect(self._placed)
        self.canvas.confirmed.connect(self._confirmed)
        self.board.add(self.canvas, 1)
        self.left_out = label("", "small")
        self.board.add(self.left_out)
        self.add(self.board, 1)
        self.body.addStretch(0)

    def _tool_line(self) -> QWidget:
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.tool_group = QButtonGroup(self)
        self.tools: dict[Tool, QToolButton] = {}
        for tool, icon_name, name, _ in TOOLS:
            each = self._tool_button(icon_name, tr(name))
            each.setCheckable(True)
            each.clicked.connect(partial(self._use, tool))
            self.tool_group.addButton(each)
            self.tools[tool] = each
        self.undo = self._tool_button("undo-2", tr("Desfazer"), words=False)
        self.undo.setShortcut("Ctrl+Z")
        self.redo = self._tool_button("redo-2", tr("Refazer"), words=False)
        self.redo.setShortcut("Ctrl+Shift+Z")
        line = row(*self.tools.values(), self.undo, self.redo, None, spacing=8)
        layout.addLayout(line)

        def arrange(room: int) -> None:
            """Without room for the words, the pictures; the hint below says the name."""
            words = sum(b.fontMetrics().horizontalAdvance(b.text()) + 62 for b in
                        self.tools.values())  # fmt: skip
            style = (
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
                if words + 100 <= room
                else Qt.ToolButtonStyle.ToolButtonIconOnly
            )
            for each in self.tools.values():
                each.setToolButtonStyle(style)

        self.fit(line, arrange)
        self.hint = label("", "muted")
        layout.addWidget(self.hint)
        self.undo.clicked.connect(lambda: self.canvas.undo())
        self.redo.clicked.connect(lambda: self.canvas.redo())
        return holder

    def _tool_button(self, icon_name: str, name: str, *, words: bool = True) -> QToolButton:
        t = self.ctx.tokens
        each = QToolButton()
        each.setProperty("role", "tool")
        each.setIcon(icons.icon(icon_name, t.text, 18, active=t.accent_text))
        each.setIconSize(icons.size(18))
        each.setText(f" {name}")
        each.setToolTip(name)
        each.setAccessibleName(name)
        each.setCursor(Qt.CursorShape.PointingHandCursor)
        if words:
            each.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        return each

    def _measure_bar(self) -> Card:
        """Where the computer is, and the button that measures there."""
        t = self.ctx.tokens
        card = Card(margins=(20, 14, 20, 14))
        self.place_name = label("", "h3")
        self.place_text = label("", "muted")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setAccessibleName(tr("Progresso da medição"))
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(self.place_name)
        words.addWidget(self.place_text)
        words.addWidget(self.progress)
        self.see = link(tr("Abrir a última"), self._see_last)
        self.drop = link(tr("Apagar"), self._drop)
        self.drop.setAccessibleName(tr("Apagar as medições deste ponto"))
        self.go = button(
            tr("Medir aqui"), "primary", icon_name="map-pin", tokens=t, on_click=self.measure
        )
        self.cancel_button = button(tr("Cancelar"), on_click=self._cancel)
        line = row(self.see, self.drop, self.go, self.cancel_button, spacing=16)
        line.insertLayout(0, words, 1)
        card.add(line)
        return card

    def _filter_line(self) -> QWidget:
        holder = QWidget()
        self.metric_combo = Combo()
        self.metric_combo.setAccessibleName(tr("O que o mapa mostra"))
        for metric in METRICS:
            self.metric_combo.addItem(tr(metric.name), metric.id)
        self.connection_combo = Combo()
        self.connection_combo.setAccessibleName(tr("De qual conexão"))
        self.period_combo = Combo()
        self.period_combo.setAccessibleName(tr("De quando"))
        for days, text in PERIODS:
            self.period_combo.addItem(tr(text), days)
        self.period_combo.setCurrentIndex(2)
        self.legend = HeatLegend(self.ctx.tokens)
        self.metric_combo.activated.connect(lambda _: self._show_metric())
        self.connection_combo.activated.connect(self._connection_chosen)
        self.period_combo.activated.connect(lambda _: self.refresh())
        choices = row(self.metric_combo, self.connection_combo, self.period_combo, None, spacing=8)
        line = row(choices, self.legend, spacing=16)
        line.setStretch(0, 1)
        line.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(line)
        self.fold(line, inside=28)
        return holder

    # --- what it shows --------------------------------------------------------------------------

    def refresh(self) -> None:
        ctx = self.ctx
        scenario = ctx.active_scenario()
        if self.scenario is None or scenario is None or scenario.id != self.scenario.id:
            self.editing = False
            self._connection = None
            self._note = ""
            self.canvas.set_here(None)
        self.scenario = scenario
        self.plan = ctx.db.plans.get(scenario.plan_id) if scenario is not None else None
        drawn = self.plan is not None and (self.editing or not self.plan.empty)
        self.welcome.setVisible(not drawn)
        self.toolbar.setVisible(drawn and self.editing)
        self.done_button.setVisible(drawn and self.editing)
        for part in (self.edit_button, self.more, self.bar, self.filters):
            part.setVisible(drawn and not self.editing)
        self.board.setVisible(drawn)
        self.title.setText(tr("Planta da casa") if self.editing else tr("Mapa da casa"))
        self.subtitle.setText(
            tr("Um esboço basta. Cada quadrado entre os pontos tem 1 metro.")
            if self.editing
            else tr("Ande com o computador, clique onde está e meça. O app pinta o resto.")
        )
        self.left_out.hide()
        if not drawn or self.plan is None or scenario is None:
            self._show_welcome()
            return
        self.canvas.show_plan(self.plan, editing=self.editing)
        if self.editing:
            self._show_tools()
            return
        items = measured(ctx.db, scenario_id=scenario.id, days=self.period_combo.currentData())
        items = self._of_connection(items)
        self.found, self.missing = homemap.places(self.plan, items)
        spots = [p.at for p in self.found]
        if self.ground is None or self.ground.plan != self.plan:
            self.ground = Ground.of(self.plan, spots)
        self._show_metric()

    def _of_connection(self, items: list[Measured]) -> list[Measured]:
        """The runs of one connection: the cable in the living room says nothing about the Wi-Fi
        in the bedroom."""
        found = connections([m for m in items if m.run.room is not None or m.run.spot is not None])
        keys = [c.key for c in found]
        if self._connection not in keys:
            newest = max(found, key=lambda c: c.items[0].run.started_at, default=None)
            self._connection = newest.key if newest is not None else None
        self.connection_combo.clear()
        for connection in found:
            self.connection_combo.addItem(connection.name, connection.key)
        self.connection_combo.setCurrentIndex(
            max(0, self.connection_combo.findData(self._connection))
        )
        self.connection_combo.setVisible(len(found) > 1)
        chosen = next((c for c in found if c.key == self._connection), None)
        return list(chosen.items) if chosen is not None else []

    def _connection_chosen(self, _: int) -> None:
        self._connection = str(self.connection_combo.currentData())
        self.refresh()

    def _show_metric(self) -> None:
        wanted = self.metric_combo.currentData()
        self.shown = next(m for m in METRICS if m.id == wanted)
        metric = self.shown
        values = [v for p in self.found if (v := p.value(metric)) is not None]
        scale = metric.scale(values)
        spots = []
        for place in self.found:
            value = place.value(metric)
            if value is None and not place.exact:
                continue
            spots.append(
                Spot(place.at, value, metric.text(value), self._tip(place), exact=place.exact)
            )
        painted = None
        if self.ground is not None:
            painted = homemap.color(self.ground, self.found, metric)
        self.canvas.show_map(spots, painted, lambda value: metric.share(value, scale))
        self.legend.set_ends(
            tr("pior: {value}").format(value=metric.end(scale[0])),
            tr("melhor: {value}").format(value=metric.end(scale[1])),
        )
        self.legend.setVisible(bool(values))
        summary = ", ".join(f"{p.room or tr('ponto')}: {metric.text(p.value(metric))}"
                            for p in self.found)  # fmt: skip
        self.canvas.setAccessibleDescription(f"{tr(metric.name)}. {summary}" if summary else "")
        words = []
        if self.found and not values:
            words.append(tr("Nenhuma destas medições tem este número."))
        if self.missing:
            names = ", ".join(self.missing)
            words.append(
                tr("Medido, mas fora da planta: {rooms}. Dê estes nomes aos cômodos em Editar a "
                   "planta.").format(rooms=names)
            )  # fmt: skip
        self.left_out.setText(" ".join(words))
        self.left_out.setVisible(bool(words))
        self._say()

    def _tip(self, place: Place) -> str:
        count = trn("{n} medição", "{n} medições", len(place.items)).format(n=len(place.items))
        lines = [f"{place.room or tr('Ponto')} · {count}"]
        for metric in METRICS:
            value = place.value(metric)
            if value is not None:
                lines.append(f"{tr(metric.name)}: {metric.text(value)}")
        return "\n".join(lines)

    # --- before there is a plan -----------------------------------------------------------------

    def _show_welcome(self) -> None:
        clear_layout(self._welcome)
        t = self.ctx.tokens
        scenario = self.scenario
        if scenario is None:
            self._welcome.addWidget(
                empty_state(
                    "map",
                    tr("Nenhum cenário ainda"),
                    tr("Crie o primeiro para dizer o que está medindo."),
                    t,
                    button(tr("Criar cenário"), "primary", on_click=self.create_scenario.emit),
                )
            )
            return
        draw = button(
            tr("Desenhar a planta"),
            "primary",
            icon_name="pen-line",
            tokens=t,
            on_click=self.draw,
        )
        words = column(
            label(tr("Descubra onde a internet é boa em casa"), "h2"),
            label(
                tr(
                    "Rabisque a planta: paredes, portas e o roteador. Não precisa de medidas "
                    "certas."
                ),
                "muted",
            ),
            label(
                tr("Depois ande com o computador e meça em cada cômodo: o mapa se pinta sozinho."),
                "muted",
            ),
            row(draw, None),
            None,
            spacing=12,
        )
        words.insertStretch(0, 1)
        picture = column(self._example(), label(tr("Exemplo, com números inventados"), "small"))
        card = Card(margins=(32, 26, 26, 22))
        line = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        line.setSpacing(32)
        line.addLayout(words, 1)
        line.addLayout(picture, 1)
        card.add(line)

        def arrange(room: int) -> None:
            line.setDirection(
                QBoxLayout.Direction.LeftToRight
                if room >= SIDE_BY_SIDE
                else QBoxLayout.Direction.TopToBottom
            )

        self.fit(card, arrange)
        self._welcome.addWidget(card)
        others = [p for p in self.ctx.db.plans.list() if not p.empty]
        if others:
            line = row(label(tr("Já desenhou esta casa?"), "muted", wrap=False), spacing=8)
            for plan in others[:3]:
                line.addWidget(
                    link(
                        tr("Usar a planta “{title}”").format(title=plan.title),
                        partial(self._use_plan, plan.id),
                    )
                )
            line.addStretch(1)
            self._welcome.addLayout(self.fold(line))

    def _example(self) -> PlanCanvas:
        plan, samples = homemap.example()
        metric = METRICS[0]
        picture = PlanCanvas(self.ctx.tokens)
        picture.setMinimumHeight(300)
        picture.setMaximumHeight(330)
        picture.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        picture.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        picture.setAccessibleName(tr("Exemplo de mapa de uma casa"))
        picture.show_plan(plan, editing=False)
        ground = Ground.of(plan)
        scale = metric.scale(())
        spots = [Spot(s.at, s.value, metric.text(s.value), "") for s in samples]
        picture.show_map(
            spots,
            heat(ground, samples) if ground is not None else None,
            lambda value: metric.share(value, scale),
        )
        return picture

    def draw(self) -> None:
        """A blank sheet for the home of this scenario."""
        scenario = self.scenario
        if scenario is None:
            return
        if self.plan is None:
            now = utc_now()
            plan = FloorPlan(
                id=new_id(),
                title=tr("Casa")
                if room_as_place(scenario)
                else scenario.location_label or scenario.title,
                created_at=now,
                updated_at=now,
            )
            self.ctx.db.plans.save(plan)
            self._use_plan(plan.id)
        self.edit(True)

    def _use_plan(self, plan_id: str | None) -> None:
        if self.scenario is None:
            return
        self.ctx.db.scenarios.update(replace(self.scenario, plan_id=plan_id, updated_at=utc_now()))
        self.ctx.data_changed.emit()
        self.refresh()

    # --- drawing --------------------------------------------------------------------------------

    def edit(self, on: bool) -> None:
        if self.running:
            return
        self.editing = on
        self.notice.hide()
        if on:
            blank = self.plan is None or self.plan.empty
            self._use(Tool.ROOM if blank or self.canvas.tool is Tool.ERASE else self.canvas.tool)
        self.ground = None
        self.refresh()
        self.canvas.setFocus()

    def _use(self, tool: Tool) -> None:
        self.canvas.set_tool(tool)
        self._show_tools()

    def _show_tools(self) -> None:
        self.tools[self.canvas.tool].setChecked(True)
        self.hint.setText(next(tr(hint) for tool, _, _, hint in TOOLS if tool is self.canvas.tool))
        self.undo.setEnabled(self.canvas.can_undo)
        self.redo.setEnabled(self.canvas.can_redo)

    def _edited(self, plan: FloorPlan) -> None:
        """Saved at each stroke: a drawing is not something to lose."""
        self.plan = replace(plan, updated_at=utc_now())
        self.ctx.db.plans.save(self.plan)
        self._show_tools()

    def _ask_name(self, current: str | None) -> str | None:
        if self.scenario is None:
            return None
        drawn = {r.name.casefold() for r in self.plan.rooms} if self.plan is not None else set()
        known = [r for r in known_rooms(self.ctx.db, self.scenario) if r.casefold() not in drawn]
        title = tr("Que cômodo é este?") if current is None else tr("Novo nome para “{name}”")
        _, name = ask_room(self, title.format(name=current), known)
        return name

    # --- measuring ------------------------------------------------------------------------------

    def _here(self) -> Place | None:
        return next((p for p in self.found if p.exact and p.at == self.canvas.here), None)

    def _room_here(self) -> str | None:
        here = self.canvas.here
        if here is None or self.ground is None:
            return None
        return homemap.room_at(self.ground, here)

    def _placed(self, _: Point | None) -> None:
        self._note = ""
        self._say()

    def _confirmed(self) -> None:
        if self.go.isEnabled() and self.go.isVisible():
            self.measure()

    def _say(self, *_: object) -> None:
        """The bar above the map: where the computer is and what to do next."""
        if self.editing or self.plan is None or self.closed:
            return
        busy = self.running
        here, place = self.canvas.here, self._here()
        self.progress.setVisible(busy)
        self.cancel_button.setVisible(busy)
        self.go.setVisible(not busy)
        for each in (self.see, self.drop):
            each.setVisible(not busy and place is not None)
        elsewhere = not busy and self.ctx.measuring()
        self.go.setEnabled(here is not None and not elsewhere)
        room = self._room_here() or tr("Ponto sem cômodo")
        if busy:
            self.place_name.setText(tr("Medindo em: {room}").format(room=room))
            self.place_text.setText(self._live or tr("Preparando…"))
            return
        self.go.setText(" " + (tr("Medir de novo") if place is not None else tr("Medir aqui")))
        self.go.setAccessibleName(self.go.text().strip())
        if here is None:
            self.place_name.setText(tr("Onde o computador está?"))
            text = tr("Clique nesse lugar da planta. Medir leva cerca de 20 segundos.")
        else:
            self.place_name.setText(room)
            text = self._numbers(place) if place is not None else self._about_to_measure()
        if elsewhere:
            text = tr("Outra medição está em andamento. Espere ela terminar.")
        self.place_text.setText(f"{self._note} {text}".strip())

    def _numbers(self, place: Place) -> str:
        parts = []
        download = METRICS[1].text(place.value(METRICS[1]))
        if download != textfmt.DASH:
            parts.append(tr("{speed} de download").format(speed=download))
        signal = place.value(METRICS[0])
        if signal is not None:
            parts.append(
                tr("sinal {dbm} ({word})").format(
                    dbm=METRICS[0].text(signal), word=signal_word(signal)
                )
            )
        count = trn("{n} medição", "{n} medições", len(place.items)).format(n=len(place.items))
        return " · ".join([*parts, count])

    def _about_to_measure(self) -> str:
        now = self.ctx.connected.now
        if now is not None and not any(c.iface_kind is Medium.WIFI for c in now):
            return tr("O computador não está no Wi-Fi. No cabo, o mapa sai igual em toda parte.")
        return tr("Deixe o computador parado neste lugar por cerca de 20 segundos.")

    def _via(self) -> str:
        """With the cable plugged in too, the map is still of the Wi-Fi."""
        now = self.ctx.connected.now or []
        wifi = any(c.iface_kind is Medium.WIFI for c in now)
        one = self.scenario is not None and self.scenario.only_one_medium
        return "wifi" if wifi and len(now) > 1 and not one else "auto"

    def measure(self) -> None:
        ctx, scenario, here = self.ctx, self.scenario, self.canvas.here
        if scenario is None or here is None or ctx.measuring():
            return
        room = self._room_here()
        self._note = self._live = ""
        self.notice.hide()
        arguments = run_arguments(
            scenario_id=scenario.id,
            profile=Profile.SWEEP,
            db_path=ctx.db_path,
            via=self._via(),
            room=room,
            spot=here,
            simulate=ctx.simulate,
            sim_preset=ctx.sim_preset,
            sim_scale=ctx.sim_scale,
        )
        try:
            self.process.start(arguments)
        except OSError as exc:
            dialogs.inform(self, tr("A medição não começou"), str(exc), error=True)
            return
        if room is not None:
            ctx.go_to_room(scenario, room)
        self._started = time.monotonic()
        self._clock.start()
        self.canvas.set_busy(True)
        self._lock(True)
        self._tick()
        self._say()

    def _lock(self, busy: bool) -> None:
        for part in (self.edit_button, self.more, self.period_combo, self.connection_combo):
            part.setEnabled(not busy)
        self.cancel_button.setEnabled(True)

    def _tick(self) -> None:
        part = min(0.98, (time.monotonic() - self._started) / max(1.0, self._planned))
        self.progress.setValue(round(1000 * part))

    def _event(self, event: dict[str, Any]) -> None:
        kind = event.get("event")
        if kind == "run_started":
            self._planned = float(event.get("planned_s") or self._planned)
        elif kind == "phase_started":
            self._live = {
                "idle": tr("Vendo a resposta do roteador e da internet…"),
                "download": tr("Medindo o download…"),
                "upload": tr("Medindo o upload…"),
            }.get(str(event.get("phase")), self._live)
        elif kind == "throughput" and event.get("mbps") is not None:
            down = event.get("direction") == "download"
            text = tr("Download agora: {speed}") if down else tr("Upload agora: {speed}")
            self._live = text.format(speed=textfmt.mbps(event["mbps"]))
        else:
            return
        self._say()

    def _cancel(self) -> None:
        self.cancel_button.setEnabled(False)
        self.process.cancel()

    def _ended(self, code: int, errors: str) -> None:
        if self.closed:
            return
        self._clock.stop()
        self.canvas.set_busy(False)
        self._lock(False)
        status = self.process.status
        if status in ("ok", "partial"):
            self._note = tr("Pronto. Leve o computador ao próximo lugar e clique nele.")
        elif status == "failed":
            self._note = tr("A internet não respondeu aqui.")
        elif status is None:
            self._note = failure_text(code, errors)
        self.ctx.data_changed.emit()
        self._say()
        self.over.emit()

    # --- a spot already measured ----------------------------------------------------------------

    def _see_last(self) -> None:
        place = self._here()
        if place is not None:
            self.open_run.emit(place.items[0].run.id)

    def _drop(self) -> None:
        """To the trash, with the way back in the bar."""
        place = self._here()
        if place is None:
            return
        ids = [m.run.id for m in place.items]
        library.discard(self.ctx, ids)
        self.refresh()
        self.notice.say(library.discarded_text(len(ids)), partial(self._put_back, ids))

    def _put_back(self, ids: list[str]) -> None:
        library.restore(self.ctx, ids)
        self.refresh()

    # --- the menu -------------------------------------------------------------------------------

    def _fill_menu(self) -> None:
        menu = self.menu
        menu.clear()
        table = menu.addAction(tr("Ver como tabela"), self._table)
        table.setEnabled(bool(self.found))
        menu.addAction(tr("Salvar como imagem…"), self._save_image)
        menu.addSeparator()
        others = [p for p in self.ctx.db.plans.list() if self.plan and p.id != self.plan.id]
        for plan in [p for p in others if not p.empty][:5]:
            menu.addAction(
                tr("Usar a planta “{title}”").format(title=plan.title),
                partial(self._use_plan, plan.id),
            )
        menu.addAction(tr("Apagar a planta…"), self._delete_plan)

    def rows(self) -> tuple[list[str], list[list[str]]]:
        head = [tr("Lugar"), tr("Medições"), *(tr(m.name) for m in METRICS), tr("Última")]
        body = []
        numbered = 0
        for place in self.found:
            name = place.room
            if name is None:
                numbered += 1
                name = tr("Ponto {n}").format(n=numbered)
            body.append(
                [
                    name,
                    str(len(place.items)),
                    *(m.text(place.value(m)) for m in METRICS),
                    textfmt.when(place.items[0].metrics.local_time, year=True),
                ]
            )
        return head, body

    def _table(self) -> None:
        dialogs.show_table(self, tr("Mapa da casa"), self)

    def _save_image(self) -> None:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Salvar o mapa como imagem"),
            f"{folder}/{tr('mapa-da-casa')}.png",
            tr("Imagem PNG (*.png)"),
        )
        if path and not self.board.grab().save(path if path.endswith(".png") else f"{path}.png"):
            dialogs.inform(self, tr("A imagem não foi salva"), path, error=True)

    def _delete_plan(self) -> None:
        plan = self.plan
        if plan is None or not dialogs.confirm(
            self,
            tr("Apagar a planta “{title}”?").format(title=plan.title),
            tr(
                "O desenho não volta. As medições ficam no histórico, cada uma com o seu cômodo, "
                "mas sem o ponto no mapa."
            ),
            tr("Apagar a planta"),
            destructive=True,
        ):
            return
        self.canvas.set_here(None)
        self.ctx.db.plans.delete(plan.id)
        self.ctx.data_changed.emit()
        self.refresh()

    def shut_down(self) -> None:
        """The window goes away. What was measured until now is kept."""
        self.closed = True
        self._clock.stop()
        self.process.cancel()


__all__ = ["MapPage"]
