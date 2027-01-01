"""Mapa: the plan of the home and, on it, where the internet is good. The same sheet is drawn and
read: ``Planta`` to draw it, ``Mapa`` to walk with the computer and measure (docs/plano/14)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, QPointF, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QImage,
    QPainterPath,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QFileDialog,
    QHBoxLayout,
    QMenu,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ispbench import events, homemap, textfmt
from ispbench.analysis.heatmap import heat
from ispbench.domain import FloorPlan, Medium, Profile, Scenario, new_id
from ispbench.domain.backdrop import Backdrop, Placing
from ispbench.domain.clock import parse_utc, utc_now
from ispbench.domain.floorplan import MAX_NAME, Point
from ispbench.environment import signal_word
from ispbench.gui import desktop, dialogs, library
from ispbench.gui.connected import LOOK_MS
from ispbench.gui.context import AppContext
from ispbench.gui.measure import run_arguments
from ispbench.gui.plan import colors, names, output, picture
from ispbench.gui.plan import showing as shows
from ispbench.gui.plan.air_view import AirDialog
from ispbench.gui.plan.bars import NoticeBar, StatusBar, ToolStrip, TopBar
from ispbench.gui.plan.canvas import Ghost, MapLayer, Pin, PlanCanvas
from ispbench.gui.plan.colorist import Advised, Colorist, Painted, Question, paint
from ispbench.gui.plan.draft import CLIP, Draft
from ispbench.gui.plan.drawing import heat_picture
from ispbench.gui.plan.map_panel import HeatLegend, MapPanel, Standing, fill_legend
from ispbench.gui.plan.model_view import ModelDialog
from ispbench.gui.plan.panel import PlanPanel
from ispbench.gui.plan.popups import BackdropPopup, ShowPopup
from ispbench.gui.plan.reading import Read, read_painted
from ispbench.gui.plan.sim_desk import SimDesk
from ispbench.gui.plan.sim_panel import SimPanel, band_text, fill_sim_legend
from ispbench.gui.plan.spot_run import SpotRun
from ispbench.gui.plan.tools import all_tools
from ispbench.gui.plan.view import View
from ispbench.gui.plan.walls_table import WallsDialog
from ispbench.gui.theme import LIGHT
from ispbench.gui.widgets import Card, Page, button, column, empty_state, label, link
from ispbench.gui.widgets import row as in_row
from ispbench.homemap import METRICS, Grounds, Place, Suggestion, metric_of
from ispbench.i18n import tr, trn
from ispbench.services import (
    Connection,
    Measured,
    by_medium,
    connections,
    known_rooms,
    measured,
    room_as_place,
)
from ispbench.simulation import band_name, moves_of

SIDE_BY_SIDE = 1000
MOST_IN_MENU = 6
OFF_WIFI_MS = 3_000
"""How often to look again while there is no Wi-Fi to measure: the person is connecting to it."""


class MapPage(QWidget):
    open_run = Signal(str)
    create_scenario = Signal()
    over = Signal()
    """A measurement made here ended."""
    spread = Signal(bool)
    """The drawing wants the room of the side menu."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.editing = False
        self.scenario: Scenario | None = None
        self.draft: Draft | None = None
        self.found: list[Place] = []
        self.missing: dict[str, int] = {}
        self.closed = False
        self.walk: list[tuple[str, Suggestion]] | None = None
        """The floors and the places still to measure on the guided walk."""
        self.walked = 0
        self.quiet = False
        """The words are hidden for now, with the key L."""
        self.against = ""
        """``time`` or ``connection`` while two maps are compared."""
        self.simulating = False
        self.since = ""
        """When the "after" begins."""
        self.other_connection = ""
        self.change = False
        self._before: tuple[Place, ...] | None = None
        self._sides = ("", "")
        self._nodes: dict[str, int] = {}
        self._node_names: list[str] = []
        self._connection: str | None = None
        self._note = ""
        self._stored: FloorPlan | None = None
        self._refreshed = 0
        self._views: dict[tuple[str, str, bool], View] = {}
        self._backdrops: dict[str, tuple[QImage, Placing]] = {}
        self._backdrops_of: str | None = None
        self.measuring = SpotRun(self)
        self.measuring.said.connect(self._progress)
        self.measuring.ended.connect(self._ended)
        self.colorist = Colorist(self)
        self.colorist.painted.connect(self._painted)
        self.colorist.advised.connect(self._advised)
        self._zone: QPainterPath | None = None
        self._left_behind = 0
        """Runs of before the router went to another place, that are not in the colors."""
        self.desk = SimDesk(self)
        self.desk.changed.connect(self._tried)
        self._by_cable = 0
        """Runs of the rooms that are not on the map, for having been made by the cable."""
        self._turn = False
        """Somebody else is measuring, like a campaign, and this place is next."""
        ctx.connected.changed.connect(self._say)
        for signal in (ctx.going.began, ctx.going.moved):
            signal.connect(self._say)
        ctx.going.ended.connect(self._my_turn)
        self._build()
        self._look_again = QTimer(self, interval=LOOK_MS)
        self._look_again.timeout.connect(self._look_at_connections)
        self._look_again.start()

    @property
    def running(self) -> bool:
        return self.measuring.running

    @property
    def plan(self) -> FloorPlan | None:
        return self.draft.plan if self.draft is not None else None

    # --- layout ---------------------------------------------------------------------------------

    def _build(self) -> None:
        t = self.ctx.tokens
        self.stack = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.stack)
        self.welcome = Page()
        self.stack.addWidget(self.welcome)

        self.board = QWidget()
        self.stack.addWidget(self.board)
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._fill_menu)
        self.top = TopBar(t, self.menu)
        self.notice = NoticeBar(t)
        self.strip = ToolStrip(t)
        self.canvas = PlanCanvas(t)
        self.canvas.known_rooms = self._known_rooms
        self.canvas.tools = {
            **all_tools(self.canvas),
            "picture": picture.PictureTool(self.canvas, self._place_backdrop),
            "scale": picture.ScaleTool(self.canvas, self._scaled_backdrop),
            "corners": picture.CornersTool(self.canvas, self._straighten),
        }
        self.canvas.use("select")
        self.properties = PlanPanel(t)
        self.side = MapPanel(t)
        self.sim = SimPanel(t, self.desk)
        self.status = StatusBar(t)
        middle = QHBoxLayout()
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        sheet = QVBoxLayout()
        sheet.setSpacing(0)
        sheet.addWidget(self.notice)
        sheet.addWidget(self.canvas, 1)
        middle.addWidget(self.strip)
        middle.addLayout(sheet, 1)
        middle.addWidget(self.properties)
        middle.addWidget(self.side)
        middle.addWidget(self.sim)
        whole = QVBoxLayout(self.board)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        whole.addWidget(self.top)
        whole.addLayout(middle, 1)
        whole.addWidget(self.status)
        self.setAcceptDrops(True)
        self._connect()
        self._use_settings()

    def _connect(self) -> None:
        canvas, top, status, side = self.canvas, self.top, self.status, self.side
        top.renamed.connect(self._rename_home)
        top.floor_wanted.connect(self.show_floor)
        top.floor_added.connect(self._add_floor)
        top.floor_menu.connect(self._floor_menu)
        top.mode_wanted.connect(self.show_mode)
        top.show_wanted.connect(self._open_showing)
        top.backdrop_wanted.connect(self._open_backdrop)
        top.model_wanted.connect(self._open_model)
        top.undo.connect(lambda: self.draft and self.draft.undo())
        top.redo.connect(lambda: self.draft and self.draft.redo())
        self.strip.wanted.connect(self.use)
        canvas.tool_changed.connect(self._tool_changed)
        canvas.hovered.connect(status.show_place)
        canvas.viewed.connect(lambda: status.show_ratio(canvas.view.ratio))
        canvas.left_out.connect(status.show_hidden)
        canvas.offered.connect(self.notice.offer)
        canvas.menu_asked.connect(self._context_menu)
        canvas.words_toggled.connect(self._toggle_words)
        canvas.placed.connect(self._placed)
        canvas.confirmed.connect(self._confirmed)
        canvas.pin_moved.connect(self._move_pin)
        canvas.ghost_moved.connect(self.desk.move)
        status.step_wanted.connect(partial(self._key, "step"))
        status.magnet_wanted.connect(partial(self._key, "magnet"))
        status.square_wanted.connect(partial(self._key, "square"))
        status.zoom_wanted.connect(canvas.zoom)
        status.fit_wanted.connect(canvas.fit)
        status.words_wanted.connect(partial(canvas.zoom, 1.5))
        self.properties.asked_table.connect(self._walls_table)
        side.measure.connect(self.measure)
        side.cancel.connect(self._cancel)
        side.instead.connect(self._instead)
        side.see.connect(self._see_last)
        side.care.connect(self._care)
        side.walk.connect(self.guide)
        side.skip.connect(self._skip)
        side.changed.connect(self._load_map)
        side.connection_changed.connect(self._connection_chosen)
        side.compare.connect(self._compare)
        side.change_mode.connect(self._show_change)
        side.simulate.connect(partial(self.show_mode, "sim"))
        self.sim.keep.connect(self._keep_tried)
        self.sim.room_wanted.connect(self._go_to_room)
        self.sim.said.connect(self.ctx.say)
        self.sim.spot_wanted.connect(self._measure_there)
        side.room_wanted.connect(self._go_to_room)
        side.air_wanted.connect(self._open_air)

    def _use_settings(self) -> None:
        settings = self.ctx.config
        self.canvas.wheel, self.canvas.letters = settings.plan_wheel, settings.plan_letters

    # --- what it shows --------------------------------------------------------------------------

    def refresh(self) -> None:
        self._refreshed += 1
        ctx = self.ctx
        self._use_settings()
        scenario = ctx.active_scenario()
        if self.scenario is None or scenario is None or scenario.id != self.scenario.id:
            self._other_home()
        self.scenario = scenario
        plan = ctx.db.plans.get(scenario.plan_id) if scenario is not None else None
        self._take(plan)
        drawn = plan is not None and (self.editing or not plan.empty)
        self.stack.setCurrentWidget(self.board if drawn else self.welcome)
        self.spread.emit(drawn)
        self.setFocusProxy(self.canvas if drawn else self.welcome)
        if not drawn or self.draft is None:
            self._show_welcome()
            return
        self.properties.setVisible(self.editing)
        self.strip.setVisible(self.editing)
        self.side.setVisible(self.mode == "map")
        self.sim.setVisible(self.mode == "sim")
        self.canvas.setAccessibleDescription("")
        if self.canvas.editing != self.editing:
            self.canvas.set_editing(self.editing)
        self._apply_showing()
        self._show_backdrop()
        self._bars()
        if not self.editing:
            self._load_map()

    @property
    def mode(self) -> str:
        return "plan" if self.editing else "sim" if self.simulating else "map"

    def show_mode(self, key: str) -> None:
        """Drawing the home, what was measured in it, or how the Wi-Fi would be."""
        if self.running:
            self._bars()  # the button goes back to where it was
            return
        self.simulating = key == "sim"
        self.edit(key == "plan")

    def _other_home(self) -> None:
        self.editing = self.simulating = False
        self._connection = None
        self._note = ""
        self.walk = None
        self.against = ""
        self.canvas.set_here(None)
        self.notice.hide()

    def _take(self, plan: FloorPlan | None) -> None:
        """The work in hand of this plan, or a new one when the plan was changed elsewhere."""
        if plan is None:
            self.draft = self._stored = None
            self.canvas.set_draft(None)
            self.properties.set_draft(None)
            return
        kept = self.ctx.plan_drafts.get(plan.id)
        spots = self.ctx.db.runs.spots(plan.id)
        if kept is None or replace(kept.plan, updated_at=plan.updated_at) != plan:
            kept = Draft(plan)
            settings = self.ctx.config
            kept.keys.step = settings.plan_step
            kept.keys.magnet, kept.keys.square = settings.plan_magnet, settings.plan_square
            self.ctx.plan_drafts[plan.id] = kept
        kept.spots = spots
        self._stored = plan
        if kept is not self.draft:
            if self.draft is not None:
                self.draft.changed.disconnect(self._edited)
            self.draft = kept
            kept.changed.connect(self._edited)
            self.canvas.set_draft(kept)
            self.properties.set_draft(kept)
            self._look()

    def _bars(self) -> None:
        draft = self.draft
        if draft is None:
            return
        self.top.show_plan(draft.plan, draft.floor.id, self.mode)
        self.top.undo_button.setEnabled(bool(draft.past))
        self.top.redo_button.setEnabled(bool(draft.future))
        self.status.show_keys(draft.keys, editing=self.editing)
        self.status.show_ratio(self.canvas.view.ratio)
        self.status.show_hidden(self.canvas.hidden_words)

    # --- what appears on the drawing ------------------------------------------------------------

    @property
    def showing(self) -> shows.Showing:
        settings = self.ctx.config
        text = settings.plan_show if self.editing else settings.map_show
        return shows.read(text, plan=self.editing)

    def _apply_showing(self) -> None:
        showing = self.showing
        self.canvas.set_showing(showing.quiet if self.quiet else showing)

    def _open_showing(self) -> None:
        popup = ShowPopup(self, self.ctx.tokens, self.showing, plan=self.editing)
        popup.changed.connect(self._set_showing)
        popup.open_under(self.top.show_button)

    def _set_showing(self, showing: shows.Showing) -> None:
        self.quiet = False
        name = "plan_show" if self.editing else "map_show"
        self.ctx.save_config(self.ctx.config.with_(**{name: showing.text()}))
        self._apply_showing()

    def _toggle_words(self) -> None:
        self.quiet = not self.quiet
        self._apply_showing()

    def _key(self, name: str, value: object) -> None:
        if self.draft is not None and getattr(self.draft.keys, name) != value:
            setattr(self.draft.keys, name, value)
            self.ctx.save_config(self.ctx.config.with_(**{f"plan_{name}": value}))
            self.canvas.refresh()

    # --- floors ---------------------------------------------------------------------------------

    def _look(self) -> None:
        """Where this floor was left."""
        draft = self.draft
        if draft is None:
            return
        view = self._views.get((draft.plan.id, draft.floor.id, self.editing))
        if view is None:
            self.canvas.fit()
        else:
            self.canvas.set_view(view)

    def _leave_view(self) -> None:
        draft = self.draft
        if draft is None:
            return
        key = draft.plan.id, draft.floor.id, self.editing
        if self.canvas.fitted:
            self._views.pop(key, None)
        else:
            self._views[key] = self.canvas.view

    def show_floor(self, floor_id: str) -> None:
        if self.draft is None or self.running or floor_id == self.draft.floor.id:
            return
        self._leave_view()
        self.canvas.set_here(None)
        self.draft.show_floor(floor_id)
        self._look()
        self._show_backdrop()
        self._bars()
        if not self.editing:
            self._load_map()

    def _add_floor(self) -> None:
        draft = self.draft
        if draft is None:
            return
        answer = dialogs.ask(
            self, tr("Mais um andar"),
            tr("O andar novo fica em cima dos outros. O de baixo aparece apagado, ao fundo, para "
               "você alinhar as paredes e a escada."),
            [(tr("Começar vazio"), None), (tr("Copiar as paredes de fora"), "primary")],
            icon_name="layers",
        )  # fmt: skip
        if answer is not None:
            self._leave_view()
            draft.add_floor("", outer=answer == 1)
            self._look()
            self._show_backdrop()
            self._bars()

    def _floor_menu(self, floor_id: str, at: QPoint) -> None:
        draft = self.draft
        if draft is None or self.running:
            return
        floors = [f.id for f in draft.plan.floors]
        index = floors.index(floor_id)
        menu = QMenu(self)
        menu.addAction(tr("Mudar o nome…"), partial(self._rename_floor, floor_id))
        up = menu.addAction(tr("Subir um andar"), partial(draft.move_floor, floor_id, 1))
        up.setEnabled(index < len(floors) - 1)
        down = menu.addAction(tr("Descer um andar"), partial(draft.move_floor, floor_id, -1))
        down.setEnabled(index > 0)
        menu.addSeparator()
        menu.addAction(tr("Apagar o andar"), partial(self._drop_floor, floor_id))
        menu.exec(at)
        menu.deleteLater()

    def _rename_floor(self, floor_id: str) -> None:
        draft = self.draft
        if draft is None:
            return
        floor = draft.plan.floor(floor_id)
        now = names.floor_name(floor, draft.plan.floors.index(floor))
        name = dialogs.ask_text(self, tr("Nome do andar"), "", now, tr("Guardar"), most=MAX_NAME)
        if name is not None:
            draft.rename_floor(floor_id, name)

    def _drop_floor(self, floor_id: str) -> None:
        draft = self.draft
        if draft is None:
            return
        name = names.floor_name(draft.plan.floor(floor_id),
                                [f.id for f in draft.plan.floors].index(floor_id))  # fmt: skip
        if draft.drop_floor(floor_id):
            self._look()
            self.ctx.did(tr("Andar “{name}” apagado").format(name=name), draft.undo)

    def _rename_home(self) -> None:
        draft = self.draft
        if draft is None:
            return
        name = dialogs.ask_text(self, tr("Nome da casa"), "", draft.plan.title, tr("Guardar"),
                                most=MAX_NAME)  # fmt: skip
        if name:
            draft.do_plan(replace(draft.plan, title=name))

    # --- before there is a plan -----------------------------------------------------------------

    def _show_welcome(self) -> None:
        page = self.welcome
        page.clear()
        t = self.ctx.tokens
        page.add(column(
            label(tr("Mapa da casa"), "h2"),
            label(tr("Ande com o computador, clique onde está e meça. O app pinta o resto."),
                  "muted"), spacing=4,
        ))  # fmt: skip
        if self.scenario is None:
            page.add(
                empty_state(
                    "map",
                    tr("Nenhum cenário ainda"),
                    tr("Crie o primeiro para dizer o que está medindo."),
                    t,
                    button(tr("Criar cenário"), "primary", on_click=self.create_scenario.emit),
                )
            )
            page.body.addStretch(1)
            return
        draw = button(tr("Desenhar a planta"), "primary", icon_name="pen-line", tokens=t,
                      on_click=self.draw)  # fmt: skip
        over = button(tr("Tenho uma imagem da planta"), icon_name="image", tokens=t,
                      on_click=self._draw_over)  # fmt: skip
        acts = in_row(draw, over, None)
        words = column(
            label(tr("Descubra onde a internet é boa em casa"), "h2"),
            label(tr("Desenhe a planta com as medidas da trena, ou no olho mesmo: dá para acertar "
                     "depois."), "muted"),
            label(tr("Depois ande com o computador e meça em cada cômodo: o mapa se pinta "
                     "sozinho."), "muted"),
            acts, None, spacing=12,
        )  # fmt: skip
        words.insertStretch(0, 1)
        example = column(self._example(), label(tr("Exemplo, com números inventados"), "small"))
        card = Card(margins=(32, 26, 26, 22))
        line = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        line.setSpacing(32)
        line.addLayout(words, 1)
        line.addLayout(example, 1)
        card.add(line)
        side, below = QBoxLayout.Direction.LeftToRight, QBoxLayout.Direction.TopToBottom
        page.fit(card, lambda room: line.setDirection(side if room >= SIDE_BY_SIDE else below))
        page.add(card)
        others = [p for p in self.ctx.db.plans.list() if not p.empty]
        if others:
            known = in_row(label(tr("Já desenhou esta casa?"), "muted", wrap=False), spacing=8)
            for plan in others[:3]:
                text = tr("Usar a planta “{title}”").format(title=plan.title)
                known.addWidget(link(text, partial(self._use_plan, plan.id)))
            known.addStretch(1)
            page.add(page.fold(known))
        page.body.addStretch(1)

    def _example(self) -> PlanCanvas:
        plan, samples = homemap.example()
        t, metric = self.ctx.tokens, METRICS[0]
        sheet = PlanCanvas(t, live=False)
        sheet.setMinimumHeight(300)
        sheet.setMaximumHeight(330)
        sheet.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        sheet.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        sheet.setAccessibleName(tr("Exemplo de mapa de uma casa"))
        sheet.set_draft(Draft(plan))
        grounds = Grounds.of(plan, plan.floors[0].id)
        scale, dark = metric.scale(()), t.dark
        layer = MapLayer(pins=[
            Pin(str(n), s.at, metric.text(s.value), "",
                colors.heat_color(metric.share(s.value, scale), dark=dark))
            for n, s in enumerate(samples)
        ])  # fmt: skip
        if grounds is not None:
            painted = heat(grounds.plain, samples)
            shares = [None if v is None else metric.share(v, scale) for v in painted.values]
            layer.picture = heat_picture(painted, shares, colors.ramp(dark=dark))
        sheet.set_showing(shows.level("usual").with_(shows.SPOT_VALUES, True))
        sheet.set_map(layer)
        return sheet

    def draw(self) -> None:
        """A blank sheet for the home of this scenario."""
        scenario = self.scenario
        if scenario is None:
            return
        if self.plan is None:
            now = utc_now()
            title = scenario.location_label or scenario.title
            plan = FloorPlan(id=new_id(), title=tr("Casa") if room_as_place(scenario) else title,
                             created_at=now, updated_at=now)  # fmt: skip
            self.ctx.db.plans.save(plan)
            self._use_plan(plan.id)
        self.edit(True)

    def _draw_over(self) -> None:
        image = self._ask_picture()
        if image is not None:
            self.draw()
            self._put_backdrop(image)

    def _use_plan(self, plan_id: str | None) -> None:
        if self.scenario is None:
            return
        self.ctx.db.scenarios.update(replace(self.scenario, plan_id=plan_id, updated_at=utc_now()))
        self.ctx.data_changed.emit()
        self.refresh()

    # --- drawing --------------------------------------------------------------------------------

    def edit(self, on: bool) -> None:
        if self.running:
            self._bars()
            return
        if on != self.editing:
            self._leave_view()
        self.editing = on
        if on:
            self.simulating = False
        self.quiet = False
        self.notice.hide()
        self.canvas.set_here(None)
        before = self._refreshed
        if not on:
            self.ctx.data_changed.emit()  # the rooms there are to choose may be others
        if self._refreshed == before:  # the window did not get here first
            self.refresh()
        if on:
            blank = self.plan is None or self.plan.empty
            self.use("room" if blank else "select")
        self._look()
        self.canvas.setFocus()

    def use(self, key: str) -> None:
        self.canvas.use(key)
        self._tool_changed(key)
        self.canvas.setFocus()

    def _tool_changed(self, key: str) -> None:
        if key in self.strip.buttons:
            self.strip.select(key)
            self.properties.set_tool(key)

    def _edited(self) -> None:
        """Saved at each action: a drawing is not something to lose."""
        draft, db = self.draft, self.ctx.db
        if draft is None or self.closed:
            return
        plan = replace(draft.plan, updated_at=utc_now())
        if self._stored is None or replace(self._stored, updated_at="") != replace(
            plan, updated_at=""
        ):
            db.plans.save(plan)
            self._stored = plan
        kept = db.runs.spots(plan.id)
        moved = {i: at for i, (_, at) in draft.spots.items() if i in kept and kept[i][1] != at}
        if moved:
            db.runs.move_spots(moved)
        self._bars()
        self._show_backdrop()
        if not self.editing:
            self._load_map()

    def _known_rooms(self) -> list[str]:
        """The names to offer: of the rooms measured before, and not on the plan yet."""
        if self.scenario is None or self.plan is None:
            return []
        drawn = {name.casefold() for name in self.plan.room_names()}
        return [r for r in known_rooms(self.ctx.db, self.scenario) if r.casefold() not in drawn]

    def undo(self) -> bool:
        """Of the drawing, while it is what is in front."""
        if self.editing and self.draft is not None:
            self.draft.undo()
            return True
        return False

    def _walls_table(self) -> None:
        if self.draft is not None:
            WallsDialog(self, self.draft).exec()

    def _context_menu(self, at: QPoint) -> None:
        menu = QMenu(self)
        if self.editing:
            self._fill_edit_menu(menu)
        else:
            self._fill_place_menu(menu)
        if not menu.isEmpty():
            menu.exec(at)
        menu.deleteLater()

    def _fill_edit_menu(self, menu: QMenu) -> None:
        draft, canvas = self.draft, self.canvas
        if draft is None:
            return
        chosen = bool(draft.chosen)

        def add(text: str, keys: str, act: Callable[[], object], *, on: bool = True) -> QAction:
            action = menu.addAction(f"{text}\t{keys}" if keys else text)
            action.triggered.connect(lambda: act())
            action.setEnabled(on)
            return action

        if chosen:
            add(tr("Copiar"), "Ctrl+C", draft.copy)
            add(tr("Recortar"), "Ctrl+X", draft.cut)
            add(tr("Duplicar"), "Ctrl+D", draft.duplicate)
        where = canvas.pointer
        spot = None if where is None else (round(where[0]), round(where[1]))
        add(tr("Colar"), "Ctrl+V", partial(draft.paste, spot), on=CLIP.piece is not None)
        if chosen:
            menu.addSeparator()
            add(tr("Girar 90°"), "G", partial(draft.turn, 90))
            add(tr("Espelhar para os lados"), "", partial(draft.mirror, "x"))
            add(tr("Espelhar de cima para baixo"), "", partial(draft.mirror, "y"))
            walls = draft.walls
            if walls and len(walls) == len(draft.chosen):
                menu.addSeparator()
                if len(walls) == 1:
                    add(tr("Dividir ao meio"), "", draft.split)
                else:
                    add(tr("Juntar as que seguem na mesma linha"), "", draft.join)
            menu.addSeparator()
            add(tr("Ver de perto"), "Z", canvas.fit_chosen)
            add(tr("Apagar"), "Delete", draft.erase)
        menu.addSeparator()
        add(tr("Selecionar tudo"), "Ctrl+A", draft.everything)
        add(tr("Ver tudo"), "0", canvas.fit)

    # --- the picture under the drawing ----------------------------------------------------------

    def _load_backdrops(self) -> None:
        plan = self.plan
        if plan is None or self._backdrops_of == plan.id:
            return
        self._backdrops_of = plan.id
        self._backdrops = {}
        for floor, kept in self.ctx.db.plans.backdrops(plan.id).items():
            image = QImage.fromData(kept.image)
            if not image.isNull():
                self._backdrops[floor] = (image, kept.place)

    def _show_backdrop(self) -> None:
        if not self.editing or self.draft is None:
            self.canvas.set_backdrop(None, None)
            return
        self._load_backdrops()
        image, placing = self._backdrops.get(self.draft.floor.id, (None, None))
        if self.canvas.backdrop != (image, placing):
            self.canvas.set_backdrop(image, placing)

    def _open_backdrop(self) -> None:
        if self.draft is None:
            return
        self._load_backdrops()
        now = self._backdrops.get(self.draft.floor.id)
        board = QGuiApplication.clipboard().mimeData()
        paste = self._paste_picture if board is not None and board.hasImage() else None
        popup = BackdropPopup(
            self, self.ctx.tokens, now[1] if now else None, open_file=self._open_picture,
            paste=paste, tool=self._picture_tool, drop=self._drop_backdrop,
        )  # fmt: skip
        popup.changed.connect(self._place_backdrop)
        popup.open_under(self.top.backdrop)

    def _picture_tool(self, key: str) -> None:
        self.canvas.use(key)
        said = {
            "scale": tr("Clique em dois pontos da imagem e diga quanto há entre eles. Quanto maior "
                        "a distância, menor o erro."),
            "corners": tr("Clique nos quatro cantos da planta na foto."),
            "picture": tr("Arraste a imagem para o lugar. Trave de novo quando terminar."),
        }.get(key)  # fmt: skip
        if said is not None:
            self.ctx.say(said)
        self.canvas.setFocus()

    def _ask_picture(self) -> QImage | None:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Abrir a imagem da planta"), folder,
            tr("Imagens (*.png *.jpg *.jpeg *.webp *.bmp)"),
        )  # fmt: skip
        return self._read_picture(Path(path)) if path else None

    def _read_picture(self, path: Path) -> QImage | None:
        try:
            return picture.read_picture(path)
        except picture.PictureError as exc:
            dialogs.inform(self, tr("A imagem não foi aberta"), str(exc), error=True)
            return None

    def _open_picture(self) -> None:
        image = self._ask_picture()
        if image is not None:
            self._put_backdrop(image)

    def _paste_picture(self) -> bool:
        image = QGuiApplication.clipboard().image()
        if image.isNull():
            return False
        self._put_backdrop(image)
        return True

    def _put_backdrop(self, image: QImage, placing: Placing | None = None) -> None:
        draft = self.draft
        if draft is None:
            return
        try:
            data = picture.packed(image)
        except picture.PictureError as exc:
            dialogs.inform(self, tr("A imagem não foi aberta"), str(exc), error=True)
            return
        left, top, right, bottom = self.canvas.box()
        first = placing is None
        place = placing or picture.placed_for(
            image, right - left, ((left + right) / 2, (top + bottom) / 2)
        )
        floor = draft.floor.id
        self.ctx.db.plans.set_backdrop(Backdrop(draft.plan.id, floor, data, place))
        self._load_backdrops()
        self._backdrops[floor] = (QImage.fromData(data), place)
        self._show_backdrop()
        if first:
            self._picture_tool("scale")

    def _place_backdrop(self, placing: Placing) -> None:
        draft = self.draft
        if draft is None or draft.floor.id not in self._backdrops:
            return
        image, _ = self._backdrops[draft.floor.id]
        self._backdrops[draft.floor.id] = (image, placing)
        self.ctx.db.plans.move_backdrop(draft.plan.id, draft.floor.id, placing)
        self._show_backdrop()

    def _scaled_backdrop(self, placing: Placing) -> None:
        self._place_backdrop(placing)
        self.use("wall")

    def _straighten(self, corners: list[QPointF]) -> None:
        if self.canvas.backdrop is None:
            return
        image, placing = self.canvas.backdrop
        try:
            made = picture.straightened(image, corners)
        except picture.PictureError as exc:
            self.ctx.say(str(exc))
            return
        self._put_backdrop(made, replace(placing, angle=0.0))
        self._picture_tool("scale")

    def _drop_backdrop(self) -> None:
        draft = self.draft
        if draft is None or draft.floor.id not in self._backdrops:
            return
        plan_id, floor = draft.plan.id, draft.floor.id
        image, placing = self._backdrops.pop(floor)
        self.ctx.db.plans.drop_backdrop(plan_id, floor)
        self._show_backdrop()

        def back() -> None:
            self.ctx.db.plans.set_backdrop(Backdrop(plan_id, floor, picture.packed(image), placing))
            self._backdrops_of = None
            self._show_backdrop()

        self.ctx.did(tr("Imagem de fundo tirada"), back)

    @staticmethod
    def _dropped(data: QMimeData) -> Path | None:
        files = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()]
        return next((p for p in files if p.suffix.lower().lstrip(".") in picture.KINDS), None)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt
        if self.scenario is not None and not self.running and (
            event.mimeData().hasImage() or self._dropped(event.mimeData())
        ):  # fmt: skip
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt
        data = event.mimeData()
        path = self._dropped(data)
        image = self._read_picture(path) if path is not None else QImage(data.imageData())
        if image is None or image.isNull():
            return
        event.acceptProposedAction()
        if not self.editing:
            self.draw()
        self._put_backdrop(image)

    # --- the map --------------------------------------------------------------------------------

    def _load_map(self) -> None:
        """The places measured, and the question the colors answer."""
        ctx, scenario, draft = self.ctx, self.scenario, self.draft
        if scenario is None or draft is None:
            return
        if self.simulating:
            self._load_simulation()
            return
        plan = draft.plan
        days = None if self.against == "time" else self.side.period_combo.currentData()
        items = [m for m in measured(ctx.db, scenario_id=scenario.id, days=days)
                 if m.run.room is not None or m.run.spot is not None]  # fmt: skip
        self._by_cable = len(by_medium(items, Medium.ETHERNET))
        groups = connections(by_medium(items, Medium.WIFI))
        mine = self._of_connection(groups)
        before = self._split(groups, mine)
        if before is not None and self.against == "time":
            mine = [m for m in mine if m.run.started_at >= self.since]
        mine = self._since_the_move(plan, mine)
        self.found, self.missing = homemap.places(plan, mine)
        self._before = None if before is None else tuple(homemap.places(plan, before)[0])
        self._find_nodes()
        seen = [*self.found, *(self._before or ())]
        known = [m.id for m in METRICS if any(p.value(m) is not None for p in seen)]
        usual = [m.id for m in METRICS if m.id != "lan"]
        self.side.offer(known or usual, nodes=len(self._node_names) > 1)
        self.side.period_combo.setVisible(self.against != "time")
        self.colorist.ask(self._question())
        self._say()

    def _since_the_move(self, plan: FloorPlan, mine: list[Measured]) -> list[Measured]:
        """What was measured with the router somewhere else says nothing of how it is now. Until
        something is measured again, it is all there is."""
        moves = moves_of(plan)
        self._left_behind = 0
        if not moves or self.against:
            return mine
        fresh = [m for m in mine if m.run.started_at >= moves[-1]]
        self._left_behind = len(mine) - len(fresh) if fresh else -1
        return fresh or mine

    def _question(self) -> Question:
        assert self.draft is not None  # noqa: S101 - for the type checker
        return Question(
            self.draft.plan, self.draft.floor.id, tuple(self.found), self.side.what,
            self.ctx.tokens.dark, self._before, self.change, self._nodes,
        )  # fmt: skip

    # --- how it would be ------------------------------------------------------------------------

    def _load_simulation(self) -> None:
        """The devices as they are, or as they were being tried, and all that was measured by
        Wi-Fi: each band teaches something about the walls."""
        scenario, draft = self.scenario, self.draft
        if scenario is None or draft is None:
            return
        by_band: dict[str, list[Measured]] = {}
        for item in measured(self.ctx.db, scenario_id=scenario.id):
            if item.run.spot is not None and (band := band_name(item.run)):
                by_band.setdefault(band, []).append(item)
        found = [p for items in by_band.values() for p in homemap.places(draft.plan, items)[0]]
        self.desk.take(draft.plan, draft.floor.id, found)
        self._tried()

    def _tried(self) -> None:
        if self.draft is None or not self.simulating:
            return
        self.sim.show_desk()
        self.colorist.ask(self._sim_question())

    def _sim_question(self) -> Question:
        assert self.draft is not None  # noqa: S101 - for the type checker
        return Question(self.draft.plan, self.draft.floor.id, (), "signal", self.ctx.tokens.dark,
                        sim=self.desk.asked())  # fmt: skip

    def _keep_tried(self, really: bool) -> None:
        """In the plan. When they were ``really`` taken there, it is also something that happened
        in the home: the charts and the map know what was before and what came after."""
        ctx, draft = self.ctx, self.draft
        moment = utc_now() if really else ""
        plan = self.desk.kept(moved=moment)
        if draft is None or plan is None or self.scenario is None:
            return
        draft.do_plan(plan)
        if not really:
            ctx.did(tr("Aparelhos guardados na planta"), draft.undo)
            return
        event = events.write(ctx.db, tr("Roteador em outro lugar"), at=parse_utc(moment),
                             scenario_id=self.scenario.id)  # fmt: skip

        def back() -> None:
            ctx.db.milestones.delete(event.id)
            draft.undo()
            ctx.data_changed.emit()

        ctx.did(tr("Guardado. Meça de novo para conferir."), back)

    def _advised(self, found: Advised) -> None:
        asked = found.question.sim
        if self.closed or not self.simulating or asked is None or asked != self.desk.asked():
            return
        helps = self.desk.take_advice(found.advice, asked.chosen)
        if helps is not None:  # a new device came in, and the colors are on their way
            if not helps:
                self.ctx.say(tr("Nesta casa, mais um aparelho quase não ajudaria."))
            return
        self._zone = found.zone
        self._mark_best(self.canvas.map)
        self.canvas.refresh()
        self.sim.show_advice()

    def _mark_best(self, layer: MapLayer) -> None:
        advice = self.desk.advice
        ideal = advice.ideal if advice is not None else None
        if ideal is not None and ideal.worth_it and self.desk.layer != "holds":
            layer.target, layer.zone = ideal.at, self._zone

    def _measure_there(self, at: Point) -> None:
        self.show_mode("map")
        self._placed(at)
        self.canvas.here = at
        self.canvas.update()

    def _of_connection(self, groups: Sequence[Connection]) -> list[Measured]:
        """The runs of one kind of Wi-Fi: 2.4 GHz and 5 GHz do not reach the same places."""
        keys = [c.key for c in groups]
        if self._connection not in keys:
            newest = max(groups, key=lambda c: c.items[0].run.started_at, default=None)
            self._connection = newest.key if newest is not None else None
        combo = self.side.connection_combo
        combo.clear()
        for group in groups:
            combo.addItem(group.name, group.key)
        combo.setCurrentIndex(max(0, combo.findData(self._connection)))
        for part in (self.side.connection_name, combo):
            part.setVisible(len(groups) > 0)
        combo.setEnabled(len(groups) > 1)
        chosen = next((c for c in groups if c.key == self._connection), None)
        return list(chosen.items) if chosen is not None else []

    def _split(
        self, groups: Sequence[Connection], mine: Sequence[Measured]
    ) -> list[Measured] | None:
        """The other side of the comparison, and the names of both."""
        if self.against == "time" and self.since:
            day = textfmt.day(parse_utc(self.since).astimezone().date())
            self._sides = (tr("Antes de {day}").format(day=day), tr("Depois"))
            return [m for m in mine if m.run.started_at < self.since]
        if self.against == "connection":
            other = next((c for c in groups if c.key == self.other_connection), None)
            this = next((c for c in groups if c.key == self._connection), None)
            if other is not None and this is not None and other is not this:
                self._sides = (other.name, this.name)
                return list(other.items)
        self.against = ""
        return None

    def _find_nodes(self) -> None:
        """Which device of the home answered at each place: the addresses never leave this
        computer, and here they are only "ponto 1" and "ponto 2"."""
        newest = {p.key: p.items[0].run.id for p in self.found}
        private = self.ctx.db.runs.private(newest.values())
        seen = {k: private[i].bssid for k, i in newest.items() if i in private}
        order = sorted({b for b in seen.values() if b})
        self._nodes = {k: order.index(b) for k, b in seen.items() if b}
        self._node_names = [tr("Aparelho {n}").format(n=n + 1) for n in range(len(order))]

    def _connection_chosen(self) -> None:
        self._connection = str(self.side.connection_combo.currentData())
        self._load_map()

    def _painted(self, painted: Painted) -> None:
        draft, question = self.draft, painted.question
        if draft is None or self.closed or self.editing or question.floor != draft.floor.id:
            return
        if (question.sim is not None) is not self.simulating:
            return  # of the screen that was here a moment ago
        if question.sim is not None:
            self._simulated(painted)
            return
        read = self._read(painted)
        layer = replace(read.layer, split=self.canvas.map.split)
        layer.hints = [s.at for s in painted.hints]
        layer.stops = [s.at for floor, s in self.walk or () if floor == question.floor]
        layer.done = self.walked
        self.canvas.set_map(layer)
        if self.found or self._before:
            self.side.show_painted(painted, read.rooms, self._node_names, self._sides,
                                   self._remarks(painted), read.both)  # fmt: skip
        else:
            self.side.show_nothing(self._nothing_yet())
        summary = ", ".join(f"{name}: {read.text(v)}" for _, name, v in read.rooms)
        title = metric_of(question.what).title
        self.canvas.setAccessibleDescription(f"{title}. {summary}" if summary else "")

    def _simulated(self, painted: Painted) -> None:
        read = self._read(painted)
        # The hand may already be ahead of the colors.
        read.layer.ghosts = [Ghost(s.id, s.kind, s.at, s.id == self.desk.chosen)
                             for s in self.desk.here]  # fmt: skip
        self._mark_best(read.layer)
        self.canvas.set_map(read.layer)
        self.sim.show_painted(painted)
        summary = ", ".join(f"{name}: {read.text(v)}" for _, name, v in read.rooms)
        title = tr("Simulação do Wi-Fi")
        self.canvas.setAccessibleDescription(f"{title}. {summary}" if summary else title)

    def _read(self, painted: Painted) -> Read:
        return read_painted(painted, self._node_names, self._sides)

    def _nothing_yet(self) -> str:
        words = [tr("Nada medido por Wi-Fi ainda com estas escolhas. Clique na planta, no lugar em "
                    "que o computador está, e meça.")]  # fmt: skip
        if self._by_cable:
            words.append(trn(
                "{n} medição por cabo ficou de fora: o cabo é igual na casa toda.",
                "{n} medições por cabo ficaram de fora: o cabo é igual na casa toda.",
                self._by_cable,
            ).format(n=self._by_cable))  # fmt: skip
        return " ".join([*words, *self._out_of_plan()])

    def _out_of_plan(self) -> list[str]:
        if not self.missing:
            return []
        text = tr("Medido, mas fora da planta: {rooms}. Dê estes nomes aos cômodos em Planta.")
        return [text.format(rooms=", ".join(self.missing))]

    def _remarks(self, painted: Painted) -> list[str]:
        words = self._out_of_plan()
        if self._left_behind > 0:
            words.append(trn(
                "{n} medição de antes de mudar o roteador ficou de fora.",
                "{n} medições de antes de mudar o roteador ficaram de fora.", self._left_behind,
            ).format(n=self._left_behind))  # fmt: skip
        elif self._left_behind < 0 and self.found:
            words.append(tr("O roteador mudou de lugar depois destas medições: meça de novo."))
        if self.found and not painted.colors:
            words.append(tr("Nenhuma destas medições tem este número."))
        elif painted.weighs:
            words.append(tr("O material das paredes entra na conta das cores."))
        elif painted.weighs is False:
            words.append(tr("Por enquanto, todas as paredes pesam o mesmo nas cores: com os pontos "
                            "que há, o material não melhora o mapa."))  # fmt: skip
        return words

    def _open_model(self) -> None:
        if self.draft is None:
            return
        heat = None if self.editing else self.canvas.map.picture
        dialog = ModelDialog(self.draft.plan, self.draft.floor.id, heat, self.ctx.tokens, self)
        dialog.exec()
        dialog.deleteLater()

    def _open_air(self) -> None:
        dialog = AirDialog(self.ctx, self)
        dialog.exec()
        dialog.deleteLater()

    def _go_to_room(self, room_id: str) -> None:
        draft = self.draft
        if draft is None:
            return
        room = next((r for r in draft.floor.rooms if r.id == room_id), None)
        if room is not None:
            x, y = room.at
            half = 2600
            self.canvas.show_box((x - half, y - half, x + half, y + half))

    # --- two maps -------------------------------------------------------------------------------

    def _compare(self, how: str) -> None:
        if not how:
            self.against = ""
            self.change = False
            self._load_map()
            return
        menu = QMenu(self)
        if how == "connection":
            combo = self.side.connection_combo
            others = [(combo.itemText(i), str(combo.itemData(i))) for i in range(combo.count())
                      if combo.itemData(i) != self._connection]  # fmt: skip
            for name, key in others[:12]:
                menu.addAction(name, partial(self._against_connection, key))
            if not others:
                menu.addAction(tr("Só há medições de uma conexão")).setEnabled(False)
        else:
            mine = self.scenario.id if self.scenario is not None else None
            for event in self.ctx.db.milestones.list():
                if event.scenario_id in (None, mine) and len(menu.actions()) < MOST_IN_MENU:
                    text = f"{event.title} ({events.when_text(event)})"
                    menu.addAction(text, partial(self._against_time, event.at))
            menu.addSeparator()
            menu.addAction(tr("Escolher a data…"), self._ask_date)
        menu.exec(self.side.mapToGlobal(QPoint(20, self.side.height() // 2)))
        menu.deleteLater()

    def _against_connection(self, key: str) -> None:
        self.against, self.other_connection = "connection", key
        self._load_map()

    def _against_time(self, at: str) -> None:
        self.against, self.since = "time", at
        self._load_map()

    def _ask_date(self) -> None:
        at = dialogs.ask_when(
            self, tr("Antes e depois"),
            tr("O que mudou, e quando? O mapa compara o que foi medido antes desta data com o que "
               "foi medido depois."), tr("Comparar"),
        )  # fmt: skip
        if at is not None:
            self._against_time(at)

    def _show_change(self, on: bool) -> None:
        self.change = on
        self._load_map()

    # --- measuring ------------------------------------------------------------------------------

    def _here(self) -> Place | None:
        floor = self.draft.floor.id if self.draft is not None else ""
        return next((p for p in self.found if p.exact and p.at == self.canvas.here
                     and p.floor == floor), None)  # fmt: skip

    def _room_here(self) -> str | None:
        here = self.canvas.here
        if here is None or self.draft is None:
            return None
        return homemap.room_at(self.draft.floor, here)

    def _placed(self, _: Point | None) -> None:
        self._note = ""
        self._say()

    def _confirmed(self) -> None:
        if self.side.go.isEnabled() and not self.running:
            self.measure()

    def _progress(self) -> None:
        self.side.progress.setValue(round(1000 * self.measuring.part))
        self.side.place_text.setText(self.measuring.text)

    def _say(self, *_: object) -> None:
        """The card beside the map: where the computer is and what to do next."""
        if self.mode != "map" or self.draft is None or self.closed:
            return
        going = self.ctx.going
        busy, here, place = self.running, self.canvas.here, self._here()
        elsewhere, off = not busy and self.ctx.measuring(), self._off_wifi()
        wait = OFF_WIFI_MS if off else LOOK_MS
        if self._look_again.interval() != wait:
            self._look_again.setInterval(wait)
        now = Standing(busy=busy, can=here is not None and not elsewhere and not off,
                       measured=place is not None, again=place is not None)  # fmt: skip
        room = self._room_here() or tr("Ponto sem cômodo")
        if self.walk:
            total = self.walked + len(self.walk)
            now.walking = tr("{n} de {total}").format(n=self.walked + 1, total=total)
        if busy:
            now.name = tr("Medindo em: {room}").format(room=room)
            now.text = self.measuring.text
        elif here is None:
            now.name = tr("Onde o computador está?")
            now.text = tr("Clique nesse lugar da planta. Medir leva cerca de 20 segundos.")
        else:
            now.name = room
            now.text = self._numbers(place) if place is not None else tr(
                "Deixe o computador parado neste lugar por cerca de 20 segundos. As setas do "
                "teclado acertam o ponto, e Shift anda de 5 em 5 cm."
            )  # fmt: skip
            if self.walk and place is None:
                now.text = tr("Leve o computador até o ponto marcado, deixe parado e meça.")
        if off and not busy:
            why = tr("O computador não está no Wi-Fi, e este mapa é só dele. Conecte ao Wi-Fi para "
                     "medir.")  # fmt: skip
            now.text = why if place is None else f"{now.text}. {why}"
        if elsewhere:
            now.text = tr("Outra medição está em andamento. Espere ela terminar.")
        elif self._turn and going.on:
            now.busy = now.waiting = busy = True
            now.name = tr("Em seguida: {room}").format(room=room)
            now.text = f"{going.who()}. {going.doing()}."
            self.side.progress.setValue(round(1000 * going.pace.part))
        elif going.on and now.can:
            now.text = " ".join((
                f"{going.who()}: {going.left()}.",
                tr("Pode clicar em Medir: a sua começa quando ela terminar."),
            ))  # fmt: skip
        if not busy:
            now.text = f"{self._note} {now.text}".strip()
        self.side.show_standing(now)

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

    def _off_wifi(self) -> bool:
        """The computer is on, and by something else. When the system does not say by what, the
        run itself finds out."""
        now = self.ctx.connected.now
        return bool(now) and not any(c.iface_kind is Medium.WIFI for c in now or ())

    def _look_at_connections(self) -> None:
        if self.isVisible() and self.mode == "map" and not self.running:
            self.ctx.connected.look()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        super().showEvent(event)
        self._look_at_connections()

    def measure(self) -> None:
        ctx, scenario, here, draft = self.ctx, self.scenario, self.canvas.here, self.draft
        if scenario is None or here is None or draft is None or ctx.measuring() or self._off_wifi():
            return
        if ctx.going.look():
            self._turn = True
            self.side.instead_button.setEnabled(True)
            self._say()
            return
        room = self._room_here()
        self._note = ""
        arguments = run_arguments(
            scenario_id=scenario.id,
            profile=Profile.SWEEP,
            db_path=ctx.db_path,
            via="wifi",  # with the cable plugged in too, the map is still of the Wi-Fi
            room=room,
            spot=here,
            floor=draft.floor.id,
            simulate=ctx.simulate,
            sim_preset=ctx.sim_preset,
            sim_scale=ctx.sim_scale,
        )
        try:
            self.measuring.start(arguments)
        except OSError as exc:
            dialogs.inform(self, tr("A medição não começou"), str(exc), error=True)
            return
        if room is not None:
            ctx.go_to_room(scenario, room)
        self.canvas.fit()
        self.canvas.set_busy(True)
        self._lock(True)
        self._progress()
        self._say()

    def _lock(self, busy: bool) -> None:
        for part in (self.top.mode, self.top.tabs, self.top.more, self.top.name, self.side.choices,
                     self.side.said):  # fmt: skip
            part.setEnabled(not busy)
        self.side.cancel_button.setEnabled(True)

    def _my_turn(self, _: object) -> None:
        turn, self._turn = self._turn, False
        if turn and not self.closed:
            self.measure()
        self._say()

    def _instead(self) -> None:
        self.side.instead_button.setEnabled(False)
        self.ctx.going.stop()

    def _cancel(self) -> None:
        if self._turn:
            self._turn = False
            self._say()
            return
        self.side.cancel_button.setEnabled(False)
        self.measuring.cancel()

    def _ended(self, worked: bool, why: str) -> None:
        self.canvas.set_busy(False)
        self._lock(False)
        self._note = why
        refused = not worked and self.measuring.process.status is None
        if refused and self.ctx.going.look():
            self._turn, self._note = True, ""  # a campaign began in the same second
            self.side.instead_button.setEnabled(True)
        if worked:
            self._note = tr("Pronto. Leve o computador ao próximo lugar e clique nele.")
            if self.walk:
                self._walk_on()
        self.ctx.data_changed.emit()
        self._say()
        self.over.emit()

    # --- the whole home, one place after the other ----------------------------------------------

    def guide(self, on: bool) -> None:
        """The order of the places, room by room, from the one nearest to the router."""
        draft = self.draft
        self.walk, self.walked, self._note = None, 0, ""
        if on and draft is not None and not self.running:
            floors = [draft.floor.id, *(f.id for f in draft.plan.floors if f.id != draft.floor.id)]
            stops = [(f, stop) for f in floors for stop in homemap.tour(draft.plan, f)]
            if not stops:
                self.ctx.say(tr("Feche as paredes de um cômodo na planta para o passeio saber "
                                "aonde ir."))  # fmt: skip
            else:
                self.walk = stops
                self._next_stop()
                return
        self.canvas.set_here(None)
        self._load_map()

    def _next_stop(self) -> None:
        if not self.walk or self.draft is None:
            return
        floor, stop = self.walk[0]
        if floor != self.draft.floor.id:
            self.show_floor(floor)
        self.canvas.fit()
        self.canvas.set_here(stop.at)
        self._load_map()

    def _walk_on(self) -> None:
        if not self.walk:
            return
        self.walk.pop(0)
        self.walked += 1
        if self.walk:
            self._note = ""
            self._next_stop()
        else:
            self.walk, self.walked = None, 0
            self.canvas.set_here(None)
            self._note = tr("A casa toda foi medida.")

    def _skip(self) -> None:
        self._walk_on()
        self._load_map()

    # --- a place already measured ---------------------------------------------------------------

    def _see_last(self) -> None:
        place = self._here()
        if place is not None:
            self.open_run.emit(place.items[0].run.id)

    def _care(self) -> None:
        menu = QMenu(self)
        self._fill_place_menu(menu)
        menu.exec(self.side.care_link.mapToGlobal(QPoint(0, self.side.care_link.height() + 4)))
        menu.deleteLater()

    def _fill_place_menu(self, menu: QMenu) -> None:
        place = self._here()
        if self.running:
            return
        if place is None:
            here = menu.addAction(tr("Medir aqui"), self.measure)
            here.setEnabled(self.canvas.here is not None and self.side.go.isEnabled())
            menu.addAction(tr("Ver tudo"), self.canvas.fit)
            return
        for item in place.items[:MOST_IN_MENU]:
            speed = textfmt.mbps(item.metrics.download_mbps)
            when = textfmt.when(item.metrics.local_time)
            menu.addAction(tr("Abrir {when}: {speed}").format(when=when, speed=speed),
                           partial(self.open_run.emit, item.run.id))  # fmt: skip
        menu.addSeparator()
        ids = [m.run.id for m in place.items]
        menu.addAction(tr("Desconsiderar este ponto"), partial(library.ignore, self.ctx, ids, True))
        menu.addAction(tr("Apagar este ponto"), partial(library.throw_away, self.ctx, ids))

    def _move_pin(self, key: str, to: Point) -> None:
        """It was marked at the wrong place: the runs of that point go along, room and all."""
        place = next((p for p in self.found if p.key == key), None)
        draft = self.draft
        if place is None or draft is None or self.running:
            self.canvas.refresh()
            return
        room = homemap.room_at(draft.floor, to)
        ids = [m.run.id for m in place.items]
        before = library.set_room(self.ctx, ids, room, spot=to, plan_id=draft.plan.id,
                                  floor=draft.floor.id)  # fmt: skip
        self.canvas.set_here(to)
        self._say()
        self.ctx.did(tr("Ponto levado para outro lugar"),
                     partial(library.put_rooms_back, self.ctx, before))  # fmt: skip

    # --- the menu -------------------------------------------------------------------------------

    def _fill_menu(self) -> None:
        menu = self.menu
        menu.clear()
        plan = self.plan
        if self.editing:
            menu.addAction(tr("Paredes numa tabela"), self._walls_table)
        else:
            table = menu.addAction(tr("Ver como tabela"), self._table)
            table.setEnabled(bool(self.found))
        menu.addAction(tr("Salvar como imagem…"), self._save_picture)
        copy = menu.addAction(tr("Copiar a imagem"), self._copy_picture)
        copy.setEnabled(plan is not None and not plan.empty)
        paper = menu.addMenu(tr("Salvar em PDF, na escala"))
        for each in output.papers(self._figures(every=True, painted=False)):
            paper.addAction(each.name, partial(self._save_pdf, each))
        paper.setEnabled(bool(paper.actions()))
        menu.addSeparator()
        others = [p for p in self.ctx.db.plans.list() if plan is not None and p.id != plan.id]
        for other in [p for p in others if not p.empty][:5]:
            text = tr("Usar a planta “{title}”").format(title=other.title)
            menu.addAction(text, partial(self._use_plan, other.id))
        menu.addAction(tr("Apagar a planta…"), self._delete_plan)

    def rows(self) -> tuple[list[str], list[list[str]]]:
        shown = [m for m in METRICS if any(p.value(m) is not None for p in self.found)]
        several = self.plan is not None and len(self.plan.floors) > 1
        head = [tr("Lugar"), tr("Medições"), *(m.title for m in shown), tr("Última")]
        if several:
            head.insert(1, tr("Andar"))
        order = [f.id for f in self.plan.floors] if self.plan is not None else []
        body = []
        numbered = 0
        for place in self.found:
            name = place.room
            if name is None:
                numbered += 1
                name = tr("Ponto {n}").format(n=numbered)
            line = [name, str(len(place.items)), *(m.text(place.value(m)) for m in shown),
                    textfmt.when(place.items[0].metrics.local_time, year=True)]  # fmt: skip
            if several and self.plan is not None:
                index = order.index(place.floor)
                line.insert(1, names.floor_name(self.plan.floors[index], index))
            body.append(line)
        return head, body

    # --- away from the app ----------------------------------------------------------------------

    def _figures(self, *, every: bool = False, painted: bool = True) -> list[output.Figure]:
        """The floor in sight, or all of them, on light paper, with what is on the screen."""
        draft = self.draft
        if draft is None:
            return []
        plan, showing = draft.plan, self.canvas.showing
        combo, period = self.side.connection_combo, self.side.period_combo
        figures = []
        for index, floor in enumerate(plan.floors):
            if not (floor.walls if every else floor.id == draft.floor.id):
                continue
            title = plan.title
            if len(plan.floors) > 1:
                title = f"{title}, {names.floor_name(floor, index)}"
            figure = output.Figure(plan, floor.id, title, showing=showing)
            if painted and self.simulating:
                made = paint(replace(self._sim_question(), floor=floor.id, dark=False))
                figure.layer = self._read(made).layer
                figure.legend = HeatLegend(LIGHT)
                devices = [self.desk.name(s) for s in self.desk.sources]
                fill_sim_legend(figure.legend, made, devices)
                figure.about = tr("Simulação do Wi-Fi em {band}: estimativa, não medição").format(
                    band=band_text(self.desk.band))  # fmt: skip
            elif painted and not self.editing and (self.found or self._before):
                made = paint(replace(self._question(), floor=floor.id, dark=False))
                figure.layer = replace(self._read(made).layer, split=self.canvas.map.split)
                figure.legend = HeatLegend(LIGHT)
                fill_legend(figure.legend, made, self._node_names)
                when = " / ".join(self._sides) if self.against == "time" else period.currentText()
                figure.about = ", ".join((self.side.metric_combo.currentText(),
                                          combo.currentText(), when))  # fmt: skip
            figures.append(figure)
        return figures

    def _ask_path(self, title: str, kinds: str, ending: str) -> tuple[Path, str] | None:
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        name = tr("planta-da-casa") if self.editing else tr("mapa-da-casa")
        path, kind = QFileDialog.getSaveFileName(self, title, f"{folder}/{name}{ending}", kinds)
        return (Path(path), kind) if path else None

    def _save_picture(self) -> None:
        solid, clear = tr("Imagem PNG (*.png)"), tr("Imagem PNG sem fundo (*.png)")
        drawing = tr("Desenho SVG (*.svg)")
        asked = self._ask_path(tr("Salvar como imagem"), ";;".join((solid, clear, drawing)), ".png")
        figures = self._figures()
        if asked is None or not figures:
            return
        path, kind = asked
        if path.suffix.lower() == ".svg" or kind == drawing:
            path, data = path.with_suffix(".svg"), output.svg(figures[0])
        else:
            made = output.picture(figures[0], clear=kind == clear)
            path, data = path.with_suffix(".png"), output.png(made)
        self._keep(path, lambda: path.write_bytes(data))

    def _copy_picture(self) -> None:
        figures = self._figures()
        if figures:
            QGuiApplication.clipboard().setImage(output.picture(figures[0]))
            self.ctx.say(tr("Imagem copiada"))

    def _save_pdf(self, paper: output.Paper) -> None:
        asked = self._ask_path(tr("Salvar em PDF"), tr("Documento PDF (*.pdf)"), ".pdf")
        if asked is None:
            return
        figures = self._figures(every=True)
        for figure in figures:  # a plan on paper is to be measured
            figure.showing = figure.showing.with_(shows.MEASURES, True)
        path = asked[0].with_suffix(".pdf")
        self._keep(path, lambda: output.write_pdf(figures, path, paper))

    def _keep(self, path: Path, write: Callable[[], object]) -> None:
        try:
            write()
        except OSError as exc:
            dialogs.inform(self, tr("O arquivo não foi salvo"), str(exc), error=True)
            return
        self.ctx.say(tr("Guardado em {path}").format(path=path), tr("Abrir"),
                     partial(desktop.open_path, path))  # fmt: skip

    def _table(self) -> None:
        dialogs.show_table(self, tr("Mapa da casa"), self)

    def _delete_plan(self) -> None:
        plan = self.plan
        if plan is None or not dialogs.confirm(
            self,
            tr("Apagar a planta “{title}”?").format(title=plan.title),
            tr(
                "As medições ficam no histórico, cada uma com o seu cômodo, mas sem o ponto no "
                "mapa. Dá para desfazer com Ctrl+Z até fechar o app."
            ),
            tr("Apagar a planta"),
            destructive=True,
        ):
            return
        db = self.ctx.db
        pictures = db.plans.backdrops(plan.id)
        homes = [s.id for s in db.scenarios.list(include_archived=True) if s.plan_id == plan.id]

        def back() -> None:
            db.plans.save(plan)
            for image in pictures.values():
                db.plans.set_backdrop(image)
            for scenario in db.scenarios.list(include_archived=True):
                if scenario.id in homes and scenario.plan_id is None:
                    db.scenarios.update(replace(scenario, plan_id=plan.id, updated_at=utc_now()))
            self._backdrops_of = None
            self.ctx.data_changed.emit()

        self.canvas.set_here(None)
        self.editing = False
        db.plans.delete(plan.id)
        self.ctx.plan_drafts.pop(plan.id, None)
        self._backdrops_of = None
        self.ctx.data_changed.emit()
        self.refresh()
        self.ctx.did(tr("Planta “{title}” apagada").format(title=plan.title), back)

    def shut_down(self) -> None:
        """The window goes away. What was measured until now is kept."""
        self.closed = True
        self._look_again.stop()
        self.measuring.close()
        self.colorist.close()


__all__ = ["MapPage"]
