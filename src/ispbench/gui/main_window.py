"""The window: the ink sidebar with the active scenario and the sections, and the screens
(docs/plano/06-aplicativo.md, 6.2). The first time, the assistant takes the whole window."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cached_property, partial
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QMouseEvent,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from ispbench import __version__, textfmt, updates
from ispbench.analysis.compare import lowered
from ispbench.config import Config
from ispbench.domain import Profile
from ispbench.domain.clock import parse_utc, utc_now
from ispbench.domain.models import Arranged
from ispbench.environment import connection_of
from ispbench.gui import dialogs, icons, motion, news, threads
from ispbench.gui.context import AppContext
from ispbench.gui.going import Over
from ispbench.gui.measure import BUSY, failure_text
from ispbench.gui.pages.home import HomePage
from ispbench.gui.pages.measuring import MeasuringPage
from ispbench.gui.toast import Toast
from ispbench.gui.widgets import NameCombo, announce, button, label, row
from ispbench.i18n import N_, tr
from ispbench.meanwhile import LEAST_AWAY
from ispbench.measured import measured

if TYPE_CHECKING:  # each of them is only read from the disk when it is first shown
    from ispbench.gui.finder import Finder, Place
    from ispbench.gui.help import HelpDialog
    from ispbench.gui.pages.analysis import AnalysisPage
    from ispbench.gui.pages.campaigns import CampaignsPage
    from ispbench.gui.pages.history import HistoryPage
    from ispbench.gui.pages.home_map import MapPage
    from ispbench.gui.pages.isps import IspsPage
    from ispbench.gui.pages.lan import LanPage
    from ispbench.gui.pages.outages import OutagesPage
    from ispbench.gui.pages.run import RunPage
    from ispbench.gui.pages.scenarios import ScenariosPage
    from ispbench.gui.pages.settings import SettingsPage
    from ispbench.gui.pages.sitting import SittingPage
    from ispbench.gui.pages.tools import ToolsPage
    from ispbench.gui.pages.wizard import Wizard
    from ispbench.gui.update_notice import UpdateDialog

NAV = (
    ("home", "house", N_("Início")),
    ("map", "map", N_("Mapa")),
    ("campaigns", "calendar-days", N_("Campanhas")),
    ("outages", "unplug", N_("Quedas")),
    ("scenarios", "layers", N_("Cenários")),
    ("history", "rotate-ccw-clock", N_("Histórico")),
    ("compare", "chart-column", N_("Análise")),
    ("isps", "scale", N_("Operadoras")),
    ("lan", "router", N_("Rede local")),
    ("tools", "wrench", N_("Ferramentas")),
)
SCREENS = (*(key for key, _, _ in NAV), "sitting", "settings", "measuring", "run")
SIDE_WIDTH, NARROW_WIDTH = 248, 68
LEAST_WIDTH = 980
"""Of the window with the whole menu; narrower than this, it is only pictures."""
TIGHT_WIDTH = 908
"""With them, what the tools of the plan need."""
THINK_MS = 1500
"""How long after the last change the window looks for the next step of the comparison."""
MOST_TRAIL = 30
FINDER_RUNS = 400
"""How many of the last runs can be found by name."""


class MainWindow(QMainWindow):
    rebuild_requested = Signal(str)
    """``language`` or ``theme``: the app rebuilds the window with the new choice. ``size``: the
    app opens again. ``example`` or ``mine``: with the made-up data, or back with the person's
    own."""
    _looked = Signal(object)
    _asked = Signal(str)
    tray_changed = Signal()
    left = Signal()
    """The window closed for good, and not only to the icon near the clock."""
    measurement_over = Signal()
    """The run ended and its result is on screen or one click away."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("ISP Bench")
        self.setWindowIcon(icons.app_icon())
        # On a small screen, or with everything bigger, less has to do: the menu gives its words.
        screen = self.screen().availableSize()
        self.setMinimumSize(max(TIGHT_WIDTH, min(LEAST_WIDTH, screen.width() - 8)),
                            min(640, screen.height() - 60))  # fmt: skip
        self.setAcceptDrops(True)
        self.top = QStackedWidget()
        self.top.setObjectName("pages")
        self.setCentralWidget(self.top)
        self.wizard: Wizard | None = None
        self.stays: Callable[[], bool] = lambda: False
        """Whether closing the window leaves the app near the clock."""
        self._leaving = False
        self._help: HelpDialog | None = None
        self.made: dict[str, QWidget] = {}
        """The screens somebody asked for already: opening the app only pays for the first one."""
        self.measuring = MeasuringPage(ctx)
        self.measuring.done.connect(self._measured)
        self.measuring.failed.connect(self._measure_failed)
        self.measuring.late.connect(self._too_late)
        self.measuring.instead.connect(self._instead)
        self.measuring.given_up.connect(self._give_up_turn)
        self._turn: str | None = None
        """What the person asked to measure, when somebody else was measuring: it is next."""
        self._closed = False
        ctx.going.began.connect(self._other_began)
        ctx.going.told.connect(self.measuring.hear)
        ctx.going.moved.connect(self._other_moved)
        ctx.going.ended.connect(self._other_ended)
        if ctx.going.on:  # it began with the window that this one replaces
            self.measuring.follow()
            self.measuring.hear(ctx.going.story())
        ctx.measuring = lambda: any(self._running(key) for key in ("measuring", "lan", "map"))
        self.toast = Toast(self)
        ctx.said.connect(self.toast.say)
        self.ready: tuple[str, str] | None = None
        self.shell = self._build_shell()
        self.top.addWidget(self.shell)
        ctx.data_changed.connect(self._data_changed)
        ctx.active_changed.connect(self._data_changed)
        if not ctx.config.onboarded and ctx.db.scenarios.count() == 0:
            self.show_wizard()
        elif not ctx.config.onboarded:
            # Someone who used the command line first already has scenarios.
            ctx.save_config(ctx.config.with_(onboarded=True))

    # --- shell ----------------------------------------------------------------------------------

    def _build_shell(self) -> QWidget:
        t = self.ctx.tokens
        shell = QWidget()
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = self.sidebar = QFrame()
        sidebar.setObjectName("appSidebar")  # "sidebar" is the name of a part of QFileDialog
        sidebar.setFixedWidth(SIDE_WIDTH)
        side = self._side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 22, 18, 18)
        side.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(34, 34))
        logo.setAccessibleName("ISP Bench")
        brand = label("ispbench", wrap=False)
        brand.setStyleSheet("font-size: 21px; font-weight: 600; letter-spacing: -0.8px;")
        find = QToolButton()
        find.setProperty("role", "onDark")
        find.setIcon(icons.icon("search", t.sidebar_text, 18))
        find.setIconSize(icons.size(18))
        find.setAccessibleName(tr("Ir para, fazer ou achar"))
        find.setToolTip(tr("Ir para, fazer ou achar (Ctrl+K)"))
        find.setCursor(Qt.CursorShape.PointingHandCursor)
        find.clicked.connect(self.open_finder)
        for keys, act in ((QKeySequence("Ctrl+K"), self.open_finder),
                          (QKeySequence("F1"), self.open_help),
                          (QKeySequence("F11"), self.toggle_full),
                          (QKeySequence("Ctrl+B"), self.toggle_menu),
                          (QKeySequence("Ctrl+T"), self.test_now),
                          (QKeySequence("Alt+Left"), self.go_back),
                          (QKeySequence(Qt.Key.Key_Back), self.go_back),
                          (QKeySequence(QKeySequence.StandardKey.Undo), self.undo)):  # fmt: skip
            QShortcut(keys, self).activated.connect(act)
        side.addLayout(row(logo, brand, None, find, spacing=10))
        side.addSpacing(22)
        switch_name = label(tr("Cenário ativo"), "small")
        side.addWidget(switch_name)
        self.switch = NameCombo(on_dark=True)
        self.switch.setAccessibleName(tr("Cenário ativo"))
        self.switch.activated.connect(self._switch_scenario)
        side.addWidget(self.switch)
        self.switch_small = QToolButton()
        self.switch_small.setProperty("nav", True)
        self.switch_small.setIcon(icons.icon("map-pin", t.sidebar_text, 18))
        self.switch_small.setIconSize(icons.size(18))
        self.switch_small.setCursor(Qt.CursorShape.PointingHandCursor)
        self.switch_small.clicked.connect(self._open_switch)
        self.switch_small.hide()
        side.addWidget(self.switch_small)
        side.addSpacing(18)

        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        self.home = HomePage(self.ctx, running=lambda: self.measuring.running)
        self.home.test_requested.connect(self.start_measurement)
        self.home.see_example.connect(lambda: self.rebuild_requested.emit("example"))
        self.home.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        self.home.create_scenario.connect(self._create_scenario)
        self.home.open_campaigns.connect(lambda: self.show_screen("campaigns"))
        self.home.compare_dns.connect(self._compare_dns)
        self.home.discarded.connect(self._run_discarded)
        self.home.open_map.connect(lambda: self.show_screen("map"))
        self.home.open_outages.connect(lambda: self.show_screen("outages"))
        self.home.open_isps.connect(self._open_isps)
        self.home.follow.connect(self.follow)
        self.home.go.connect(self._go)
        self.home.watch.connect(self.watch)
        self.home.compare_sides.connect(self._compare_pair)
        self.home.compare_rooms.connect(self._compare_rooms)
        self._think = QTimer(self, singleShot=True, interval=THINK_MS)
        self._think.timeout.connect(self._think_ahead)
        self.ctx.closing.connect(self._think.stop)
        self._think.start()
        self._looked.connect(self._updates_known)
        self._asked.connect(self._answered)
        self._minutes = 0
        self.ctx.config_changed.connect(self._say_version)
        self._minute = QTimer(self, interval=60_000)
        self._minute.timeout.connect(self._each_minute)
        self._minute.start()
        self.ctx.closing.connect(self._minute.stop)
        self._add("home", self.home)
        self._add("measuring", self.measuring)
        # And each one is filled when first shown, or when the data changed since then.
        self._dirty = {key for key in SCREENS if key not in ("home", "measuring", "run")}
        self._run_origin = "home"
        self._trail: list[tuple[str, ...]] = []
        """The places the person was in, to go back to."""
        self._left_at = ""
        """Since when another program is in front."""

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons: dict[str, QToolButton] = {}
        entries = [*NAV]
        for index, (key, icon_name, text) in enumerate(entries):
            digit = str((index + 1) % 10)  # after 9 comes 0, as on the keyboard
            side.addWidget(self._nav_button(key, icon_name, tr(text), digit))
        side.addStretch(1)
        self.live = QToolButton()
        self.live.setProperty("nav", True)
        self.live.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.live.setIcon(icons.icon("activity", t.accent, 18))
        self.live.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live.setMinimumWidth(212)
        self.live.clicked.connect(self._live_clicked)
        self.live.hide()
        side.addWidget(self.live)
        self.update_button = QToolButton()
        self.update_button.setProperty("nav", True)
        self.update_button.setProperty("update", True)
        self.update_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.update_button.setIcon(icons.icon("sparkles", t.accent, 18))
        self.update_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_button.setMinimumWidth(212)
        self.update_button.clicked.connect(self.show_update)
        side.addWidget(self.update_button)
        self._say_version()
        side.addWidget(self._nav_button("settings", "settings", tr("Configurações"), ","))
        side.addSpacing(8)
        version = label(tr("Versão {v}").format(v=__version__), "small", wrap=False)
        self.fold_menu = QToolButton()
        self.fold_menu.setProperty("role", "onDark")
        self.fold_menu.setIconSize(icons.size(18))
        self.fold_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fold_menu.clicked.connect(self.toggle_menu)
        self.help_button = QToolButton()
        self.help_button.setProperty("role", "onDark")
        self.help_button.setIcon(icons.icon("circle-question-mark", t.sidebar_text, 18))
        self.help_button.setIconSize(icons.size(18))
        self.help_button.setAccessibleName(tr("Ajuda"))
        self.help_button.setToolTip(tr("Ajuda (F1)"))
        self.help_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.help_button.clicked.connect(self.open_help)
        self._foot = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._foot.setSpacing(6)
        self._foot.addWidget(self.help_button)
        self._foot.addWidget(version, 1)
        self._foot.addWidget(self.fold_menu)
        side.addLayout(self._foot)
        self._name_fold()
        self._words_of_side: tuple[QWidget, ...] = (brand, find, switch_name, self.switch, version)
        self.narrow = False
        layout.addWidget(sidebar)
        content = QVBoxLayout()
        content.setSpacing(0)
        if self.ctx.example:
            content.addWidget(self._example_bar())
        content.addWidget(self.pages, 1)
        layout.addLayout(content, 1)
        self._fill_switch()
        self.show_screen("home")
        return shell

    # --- the screens, each one made when somebody first asks for it -----------------------------

    def _add[W: QWidget](self, key: str, page: W) -> W:
        self.made[key] = page
        self.pages.addWidget(page)
        return page

    def _screen(self, key: str) -> QWidget:
        page: QWidget = getattr(self, "run_page" if key == "run" else key)
        return page

    def make(self, key: str) -> None:
        """Ready for the first click, without showing it."""
        if not self._closed:
            self._screen(key)

    @property
    def screens(self) -> dict[str, QWidget]:
        """All of them, even the ones not made yet."""
        return {key: self._screen(key) for key in SCREENS}

    def _running(self, key: str) -> bool:
        return bool(getattr(self.made.get(key), "running", False))

    def _current(self) -> str:
        current = self.pages.currentWidget()
        return next((key for key, page in self.made.items() if page is current), "home")

    @cached_property
    def map(self) -> MapPage:
        from ispbench.gui.pages.home_map import MapPage

        page = self._add("map", MapPage(self.ctx))
        page.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        page.create_scenario.connect(self._create_scenario)
        page.over.connect(self.measurement_over.emit)
        page.spread.connect(lambda _: self._make_room())
        return page

    @cached_property
    def campaigns(self) -> CampaignsPage:
        from ispbench.gui.pages.campaigns import CampaignsPage

        page = self._add("campaigns", CampaignsPage(self.ctx))
        page.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        page.create_scenario.connect(self._create_scenario)
        page.open_rules.connect(self._show_rules)
        page.watch.connect(self.watch)
        return page

    @cached_property
    def outages(self) -> OutagesPage:
        from ispbench.gui.pages.outages import OutagesPage

        return self._add("outages", OutagesPage(self.ctx))

    @cached_property
    def scenarios(self) -> ScenariosPage:
        from ispbench.gui.pages.scenarios import ScenariosPage

        return self._add("scenarios", ScenariosPage(self.ctx))

    @cached_property
    def history(self) -> HistoryPage:
        from ispbench.gui.pages.history import HistoryPage

        page = self._add("history", HistoryPage(self.ctx))
        page.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        page.compare_event.connect(self._compare_event)
        return page

    @cached_property
    def compare(self) -> AnalysisPage:
        from ispbench.gui.pages.analysis import AnalysisPage

        page = self._add("compare", AnalysisPage(self.ctx))
        page.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        page.show_runs.connect(self._show_runs)
        page.see_example.connect(lambda: self.rebuild_requested.emit("example"))
        return page

    @cached_property
    def isps(self) -> IspsPage:
        from ispbench.gui.pages.isps import IspsPage

        page = self._add("isps", IspsPage(self.ctx))
        page.compare_requested.connect(self._compare_pair)
        page.measure_requested.connect(self.start_measurement)
        page.open_campaigns.connect(lambda: self.show_screen("campaigns"))
        page.create_scenario.connect(self._create_scenario)
        page.known.connect(self.home.show_known)
        return page

    @cached_property
    def sitting(self) -> SittingPage:
        from ispbench.gui.pages.sitting import SittingPage

        page = self._add("sitting", SittingPage(self.ctx))
        page.over.connect(self.measurement_over.emit)
        page.over.connect(lambda: self._show_live(""))
        return page

    @cached_property
    def lan(self) -> LanPage:
        from ispbench.gui.pages.lan import LanPage

        page = self._add("lan", LanPage(self.ctx))
        page.compare_requested.connect(self._compare_pair)
        page.over.connect(self.measurement_over.emit)
        return page

    @cached_property
    def tools(self) -> ToolsPage:
        from ispbench.gui.pages.tools import ToolsPage

        return self._add("tools", ToolsPage(self.ctx))

    @cached_property
    def settings(self) -> SettingsPage:
        from ispbench.gui.pages.settings import SettingsPage

        page = self._add("settings", SettingsPage(self.ctx))
        page.language_changed.connect(lambda: self.rebuild_requested.emit("language"))
        page.theme_changed.connect(lambda: self.rebuild_requested.emit("theme"))
        page.size_changed.connect(lambda: self.rebuild_requested.emit("size"))
        page.see_example.connect(lambda: self.rebuild_requested.emit("example"))
        page.look_for_updates.connect(self.look_now)
        page.tray_changed.connect(self.tray_changed.emit)
        return page

    @cached_property
    def run_page(self) -> RunPage:
        from ispbench.gui.pages.run import RunPage

        page = self._add("run", RunPage(self.ctx))
        page.test_again.connect(self._test_again)
        page.back.connect(self._back_from_run)
        page.compare_dns.connect(self._compare_dns)
        page.compare_sides.connect(self._compare_pair)
        page.deleted.connect(self._run_discarded)
        return page

    # --- the menu -------------------------------------------------------------------------------

    def _make_room(self) -> None:
        """The drawing of the home takes the window: the menu keeps only its pictures."""
        drawing = self._current() == "map" and self.map.stack.currentWidget() is self.map.board
        self.sidebar.setVisible(not (drawing and self.isFullScreen()))
        tight = self.width() < LEAST_WIDTH
        narrow = drawing or tight or self.ctx.config.menu == "narrow"
        self.fold_menu.setVisible(not (drawing or tight))
        if narrow == self.narrow:
            return
        self.narrow = narrow
        for each in self._words_of_side:
            each.setVisible(not narrow)
        self.switch_small.setVisible(narrow)
        self.sidebar.setFixedWidth(NARROW_WIDTH if narrow else SIDE_WIDTH)
        way = QBoxLayout.Direction
        self._foot.setDirection(way.TopToBottom if narrow else way.LeftToRight)
        for each in (self.help_button, self.fold_menu):
            self._foot.setAlignment(
                each, Qt.AlignmentFlag.AlignHCenter if narrow else Qt.AlignmentFlag.AlignVCenter
            )
        edge = 12 if narrow else 18
        self._side.setContentsMargins(edge, 22, edge, 18)
        style = Qt.ToolButtonStyle
        for each in (*self.nav_buttons.values(), self.live, self.update_button):
            each.setMinimumWidth(NARROW_WIDTH - 24 if narrow else 212)
            each.setToolButtonStyle(
                style.ToolButtonIconOnly if narrow else style.ToolButtonTextBesideIcon
            )

    def _name_fold(self) -> None:
        wide = self.ctx.config.menu != "narrow"
        text = tr("Recolher o menu") if wide else tr("Abrir o menu")
        name = "panel-left-close" if wide else "panel-left-open"
        self.fold_menu.setIcon(icons.icon(name, self.ctx.tokens.sidebar_muted, 18))
        self.fold_menu.setAccessibleName(text)
        self.fold_menu.setToolTip(f"{text} (Ctrl+B)")

    def toggle_menu(self) -> None:
        wide = self.ctx.config.menu != "narrow"
        self.ctx.save_config(self.ctx.config.with_(menu="narrow" if wide else "wide"))
        self._name_fold()
        self._make_room()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt
        super().resizeEvent(event)
        if self.wizard is None and hasattr(self, "fold_menu"):
            self._make_room()

    def toggle_full(self) -> None:
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)
        self._make_room()

    def _open_switch(self) -> None:
        """The scenarios, while the menu has only its pictures."""
        menu = QMenu(self)
        for index in range(self.switch.count()):
            action = menu.addAction(self.switch.itemText(index))
            action.setCheckable(True)
            action.setChecked(index == self.switch.currentIndex())
            action.triggered.connect(partial(self._switch_to, index))
        menu.exec(self.switch_small.mapToGlobal(QPoint(self.switch_small.width() + 8, 0)))
        menu.deleteLater()

    def _switch_to(self, index: int, *_: object) -> None:
        self.switch.setCurrentIndex(index)
        self._switch_scenario(index)

    def _example_bar(self) -> QWidget:
        """Always in sight: nobody should take these numbers for their own."""
        bar = QFrame()
        bar.setProperty("role", "exampleBar")
        back = button(tr("Voltar aos meus dados"), "primary",
                      on_click=lambda: self.rebuild_requested.emit("mine"))  # fmt: skip
        line = row(
            label(tr("Dados de exemplo: nada aqui é da sua internet, e nada do que você mexer "
                     "fica.")),
            back, spacing=16,
        )  # fmt: skip
        line.setStretch(0, 1)
        line.setContentsMargins(36, 10, 36, 10)
        bar.setLayout(line)
        return bar

    # --- going anywhere -------------------------------------------------------------------------

    def undo(self) -> None:
        """Of the screen, when it has a way back of its own; else the last thing done anywhere."""
        current = self._current()
        if current == "compare" and self.compare.undo():
            return
        if current == "map" and self.map.undo():
            return
        if not self.ctx.undo():
            self.ctx.say(tr("Não há nada para desfazer"))
        elif current == "run":
            self.run_page.refresh()

    def open_finder(self) -> Finder | None:
        if self.wizard is not None:
            return None
        from ispbench.gui.finder import Finder

        finder = Finder(self, self.ctx.tokens, self._places, self._many_places)
        finder.open_over(self)
        return finder

    def open_help(self) -> HelpDialog | None:
        """The questions of the screen the person is on. It stays open beside the window."""
        from ispbench.gui.help import HelpDialog

        if self.wizard is not None:
            return None
        screen = self._current()
        if self._help is not None and isValid(self._help):
            self._help.about(screen)
        else:
            self._help = HelpDialog(self, self.ctx.tokens, screen)
        self._help.show()
        self._help.raise_()
        self._help.activateWindow()
        return self._help

    def _answer(self, ask: str) -> None:
        found = self.open_help()
        if found is not None:
            found.search.setText(ask)

    def _places(self) -> list[Place]:
        from ispbench.gui.events import note as note_event
        from ispbench.gui.finder import Place
        from ispbench.gui.pages.settings import SECTIONS, THEMES

        ctx, does, screens = self.ctx, tr("Fazer"), tr("Telas")
        places = [
            Place(tr("Testar agora"), does, lambda: self.start_measurement("test"), usual=True,
                  words=tr("medir velocidade teste")),
            Place(tr("Está lento agora?"), does, lambda: self.start_measurement("diagnosis"),
                  usual=True, words=tr("diagnóstico problema")),
            Place(tr("Anotar um evento"), does, lambda: note_event(ctx, self), usual=True,
                  words=tr("troquei roteador plano técnico")),
            Place(tr("Criar um cenário"), does, self._create_scenario,
                  words=tr("casa operadora novo")),
            Place(tr("Gerar relatório"), does, lambda: self.history.make_report(),
                  words="html pdf"),
            Place(tr("Abrir a lixeira"), does, self._open_trash, words=tr("apagadas")),
        ]  # fmt: skip
        if self.ctx.example:
            places.append(Place(tr("Voltar aos meus dados"), does,
                                lambda: self.rebuild_requested.emit("mine")))  # fmt: skip
        else:
            places.append(Place(tr("Ver com dados de exemplo"), does,
                                lambda: self.rebuild_requested.emit("example"),
                                words=tr("demonstração")))  # fmt: skip
        for code, name in THEMES:
            places.append(Place(tr("Tema: {name}").format(name=lowered(tr(name))), does,
                                partial(self._use_theme, code)))  # fmt: skip
        for key, name, words in SECTIONS:
            title = tr("Configurações: {name}").format(name=lowered(tr(name)))
            places.append(Place(title, tr("Configurações"), partial(self._open_settings, key),
                                words=tr(words)))  # fmt: skip
        entries = [*NAV, ("settings", "settings", N_("Configurações"))]
        places += [
            Place(tr(name), screens, partial(self.show_screen, key),
                  f"Ctrl+{(i + 1) % 10 if key != 'settings' else ','}", usual=True)
            for i, (key, _, name) in enumerate(entries)
        ]  # fmt: skip
        return places

    def _many_places(self) -> list[Place]:
        """The homes, the rooms, the analyses, the charts and the last runs."""
        from ispbench.explore import metrics
        from ispbench.explore.panels import READY
        from ispbench.gui.finder import Place
        from ispbench.gui.help import QUESTIONS

        ctx = self.ctx
        places: list[Place] = []
        looks = tr("Análise")
        for panel in READY:
            places.append(Place(panel.title, looks, partial(self._analyze, panel.key),
                                tr(panel.question)))  # fmt: skip
        for item in ctx.db.boards.list():
            places.append(Place(item.name, looks, partial(self._analyze_mine, item),
                                tr("painel seu")))  # fmt: skip
        for metric in metrics.CATALOG.values():
            places.append(Place(metric.title, tr("Gráficos"), partial(self._look_at, metric.key),
                                words=tr("gráfico métrica")))  # fmt: skip
        for question in QUESTIONS:
            ask = tr(question.ask)
            places.append(Place(ask, tr("Ajuda"), partial(self._answer, ask),
                                words=tr(question.words) if question.words else ""))  # fmt: skip
        active = ctx.active_scenario()
        for scenario in ctx.db.scenarios.list():
            now = active is not None and scenario.id == active.id
            places.append(Place(scenario.title, tr("Cenários"),
                                partial(self._go_home, scenario.id),
                                tr("ativo") if now else ""))  # fmt: skip
        titles = {s.id: s.title for s in ctx.db.scenarios.list(include_archived=True)}
        runs = measured(ctx.db, limit=FINDER_RUNS, lan=True, ignored=True)
        rooms = Counter(m.run.room for m in runs if m.run.room)
        for room, n in rooms.most_common():
            places.append(Place(room, tr("Cômodos"), partial(self._runs_with, room),
                                textfmt.runs(n)))  # fmt: skip
        for m in runs:
            kind = connection_of(m.run)
            when = textfmt.when(m.metrics.local_time)
            name = " · ".join(x for x in (when, m.run.title or "", kind.short if kind else "") if x)
            words = " ".join((titles.get(m.run.scenario_id, ""), m.run.room or "", m.run.notes,
                              *m.run.tags))  # fmt: skip
            places.append(Place(name, tr("Medições"), partial(self.open_run, m.run.id),
                                textfmt.mbps(m.metrics.download_mbps), words))  # fmt: skip
        return places

    def tell_trouble(self, details: str) -> None:
        """Something broke, and the rest goes on."""
        damaged = "malformed" in details or "not a database" in details
        if damaged:
            self.ctx.damaged = True
        self.ctx.say(
            tr("O arquivo dos seus dados tem um defeito. Feche e abra o app para consertar.")
            if damaged else tr("Algo deu errado aqui. O resto do app continua."),
            tr("Copiar os detalhes"), lambda: QApplication.clipboard().setText(details),
        )  # fmt: skip

    def _go(self, where: str) -> None:
        screen, _, part = where.partition(":")
        if where == "update":
            self.show_update()
        elif part:
            self._open_settings(part)
        else:
            self.show_screen(screen)

    def _each_minute(self) -> None:
        self._minutes += 1
        if self._minutes % 60 == 0:
            self.look_for_updates()
        if self._minutes % 10 == 0 and self.isActiveWindow():
            self.ctx.was_here()  # in case the app does not get to say goodbye
        self._say_version()

    def _say_version(self) -> None:
        """Always in sight while there is a version to get, or one installed under this window."""
        if self._closed:
            return
        found, here = updates.newer(self.ctx.config), updates.replaced()
        text = tr("Abrir a versão nova") if here else tr("Versão {v} saiu").format(v=found)
        self.update_button.setText(f"  {text}")
        self.update_button.setAccessibleName(text)
        self.update_button.setToolTip(
            tr("O app foi atualizado. Abra de novo para usar a versão nova.")
            if here else tr("Como atualizar")
        )  # fmt: skip
        self.update_button.setVisible(bool(found or here) and not self.ctx.example)

    def show_update(self) -> UpdateDialog | None:
        from ispbench.gui.update_notice import UpdateDialog

        version = "" if updates.replaced() else updates.newer(self.ctx.config)
        if not version and not updates.replaced():
            return None
        dialog = UpdateDialog(
            self.ctx, self, version, lambda: self.rebuild_requested.emit("size")
        )  # the way a new size of everything opens the app again
        dialog.finished.connect(lambda _: self._version_answered())
        dialog.open()
        return dialog

    def _version_answered(self) -> None:
        self._say_version()
        self.home.refresh()

    def look_for_updates(self) -> None:
        """What apt knows, always; GitHub, once a day for who said yes."""
        ctx = self.ctx
        if ctx.simulate or updates.brought_by_the_system():
            return
        threads.start(lambda: self._looked.emit(news.look(ctx)), "updates")

    def look_now(self) -> None:
        """The person asked: GitHub is asked once, whatever the choice about every day."""
        self.ctx.say(tr("Procurando…"))

        def work() -> None:
            self._asked.emit(max(updates.ask_github(), updates.from_apt(), key=updates.number))

        threads.start(work, "updates")

    def _answered(self, version: str) -> None:
        ctx = self.ctx
        if not version:
            ctx.say(tr("Não deu para saber agora. Tente mais tarde."))
        elif updates.number(version) <= updates.number(__version__):
            ctx.say(tr("Você já tem a versão mais nova, a {v}.").format(v=__version__))
        else:
            # Asked for, even one that was skipped before.
            look = ctx.config.updates if ctx.config.updates != "no" else ""
            ctx.save_config(ctx.config.with_(updates=look, updates_found=version, updates_off=""))
            self._say_version()
            self.show_update()

    def _updates_known(self, found: object) -> None:
        if isinstance(found, Config):
            now = self.ctx.config  # it may have changed meanwhile
            self.ctx.save_config(now.with_(updates_at=found.updates_at,
                                           updates_found=found.updates_found))  # fmt: skip
            self._say_version()
            if updates.newer(self.ctx.config):
                self.home.refresh()

    def _open_settings(self, section: str) -> None:
        self.show_screen("settings")
        self.settings.show_section(section)

    def _use_theme(self, code: str) -> None:
        self.ctx.save_config(self.ctx.config.with_(theme=code))
        self.rebuild_requested.emit("theme")

    def _open_trash(self) -> None:
        self.show_screen("history")
        self.history.show_trash(True)

    def _analyze(self, key: str) -> None:
        self.show_screen("compare")
        self.compare.open_ready(key)

    def _analyze_mine(self, item: Arranged) -> None:
        self.show_screen("compare")
        self.compare.open_saved(item)

    def _look_at(self, metric: str) -> None:
        self.show_screen("compare")
        self.compare.show_metric(metric)

    def _go_home(self, scenario_id: str) -> None:
        self.ctx.set_active(scenario_id)
        self.show_screen("home")

    def _runs_with(self, text: str) -> None:
        self.show_screen("history")
        self.history.show_everything()
        self.history.search.setText(text)

    def _nav_button(self, key: str, icon_name: str, text: str, keyed: str) -> QToolButton:
        t = self.ctx.tokens
        nav = QToolButton()
        nav.setProperty("nav", True)
        nav.setCheckable(True)
        nav.setText(f"  {text}")
        nav.setIcon(icons.icon(icon_name, t.sidebar_text, 18, active=t.accent_text))
        nav.setIconSize(icons.size(18))
        nav.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        nav.setCursor(Qt.CursorShape.PointingHandCursor)
        nav.setMinimumWidth(212)
        nav.setToolTip(f"{text} (Ctrl+{keyed})")
        nav.setAccessibleName(text)
        nav.clicked.connect(lambda: self.show_screen(key))
        self.nav.addButton(nav)
        self.nav_buttons[key] = nav
        shortcut = QShortcut(QKeySequence(f"Ctrl+{keyed}"), self)
        shortcut.activated.connect(lambda: self.show_screen(key))
        return nav

    def _fill_switch(self) -> None:
        self.switch.blockSignals(True)
        self.switch.clear()
        active = self.ctx.active_scenario()
        for scenario in self.ctx.db.scenarios.list():
            self.switch.addItem(scenario.title, scenario.id)
        self.switch.addItem(tr("+ Novo cenário…"), "__new__")
        if active is not None:
            self.switch.setCurrentIndex(max(0, self.switch.findData(active.id)))
        self.switch.blockSignals(False)

    def _switch_scenario(self, index: int) -> None:
        value = self.switch.itemData(index)
        if value == "__new__":
            self._create_scenario()
            return
        self.ctx.set_active(str(value))

    def _create_scenario(self) -> None:
        from ispbench.gui.pages.scenarios import edit_scenario

        saved = edit_scenario(self.ctx, self)
        if saved is not None:
            self.ctx.set_active(saved.id)
        self._fill_switch()

    # --- navigation -----------------------------------------------------------------------------

    def show_screen(self, key: str) -> None:
        here = self.place()
        widget = self._screen(key)
        if here[0] != key and self.wizard is None:
            self._trail = [*(p for p in self._trail[-MOST_TRAIL:]), here]
        if key in self._dirty:
            self._dirty.discard(key)
            refresh = getattr(widget, "refresh", None)
            if refresh is not None and key not in ("run", "measuring"):
                refresh()
        motion.show(self.pages, widget)
        parent = {"measuring": "home", "sitting": "home", "run": self._run_origin}.get(key, key)
        nav = self.nav_buttons.get(parent)
        if nav is not None:
            nav.setChecked(True)
        self._show_live(key)
        self._make_room()
        widget.setFocus()

    def _show_rules(self) -> None:
        self._open_settings("campaigns")

    def _show_live(self, key: str) -> None:
        """The sidebar's way back to a run that is going, whoever started it, or to a result that
        just came out."""
        going, text, tip = self.ctx.going, "", ""
        where: str | None = None
        if self.measuring.running:
            text, where = tr("Medindo… ver"), "measuring"
        elif self.ready is not None:
            text = tr("Resultado pronto: ver")
        elif going.on:
            campaign = going.about is not None and going.about.campaign_id is not None
            text = tr("Campanha medindo") if campaign else tr("Medindo… ver")
            tip, where = f"{going.who()}. {going.doing()}", "measuring"
        elif self._running("sitting"):
            text, where = tr("Acompanhando… ver"), "sitting"
        self.live.setText(f"  {text}")
        self.live.setAccessibleName(text)
        self.live.setToolTip(tip or text)
        self.live.setVisible(bool(text) and where != key)

    def _live_clicked(self) -> None:
        if self.ready is not None and not self.measuring.running:
            self.open_run(*self.ready)
        elif self.measuring.running or self.ctx.going.on:
            self.watch()
        else:
            self.show_screen("sitting")

    def place(self) -> tuple[str, ...]:
        """Where the person is, for the window that replaces this one."""
        if self.wizard is not None:
            return ("wizard", str(self.wizard.step))
        key = self._current()
        if key == "run" and self.run_page.run_id is not None:
            return ("run", self.run_page.run_id, self.run_page.mode)
        return ("home",) if key in ("run", "measuring") else (key,)

    def take_over(self, old: MainWindow) -> None:
        """Continue from the window this one replaces."""
        self.ready = old.ready
        self._turn = old._turn
        self.measuring.wait_turn(self._turn is not None)
        self.go_to(old.place())

    def go_back(self) -> None:
        """To the screen of before, like in a browser."""
        if self.wizard is not None:
            return
        here = self._current()
        while self._trail:
            place = self._trail.pop()
            if place[0] not in (here, "wizard"):
                trail = self._trail
                self.go_to(place)
                self._trail = trail  # going back is not one more place
                return

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt
        """What no part of the screen wanted: the button of the side of the mouse."""
        if event.button() is Qt.MouseButton.BackButton:
            self.go_back()
            return
        super().mouseReleaseEvent(event)

    def test_now(self) -> None:
        if self.wizard is None:
            self.start_measurement()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() is not QEvent.Type.ActivationChange or self._closed:
            return
        if not self.isActiveWindow():
            self._left_at = utc_now()
            return
        left, self._left_at = self._left_at, ""
        if left and datetime.now(UTC) - parse_utc(left) >= LEAST_AWAY:
            self.ctx.came_back(left)
            self._data_changed()

    def go_to(self, place: tuple[str, ...]) -> None:
        if place[0] == "wizard":
            self.show_wizard(int(place[1]))
        elif place[0] == "run":
            self.open_run(place[1], place[2])
        else:
            self.show_screen(place[0])

    def open_run(self, run_id: str, mode: str = "detail") -> None:
        origin = self._current()
        self._run_origin = (
            origin if origin in ("home", "map", "history", "campaigns", "compare") else "home"
        )
        self.run_page.among = self.history.shown() if origin == "history" else ()
        if self.ready is not None and self.ready[0] == run_id:
            self.ready = None
        if self.run_page.show_run(run_id, mode):
            self.show_screen("run")

    def _compare_pair(self, first: str, second: str) -> None:
        self.show_screen("compare")
        self.compare.choose(first, second)

    def _compare_rooms(self, scenario_id: str, first: str, second: str) -> None:
        self.show_screen("compare")
        self.compare.choose_rooms(scenario_id, first, second)

    def _show_runs(self, run_ids: list[str], what: str) -> None:
        self.show_screen("history")
        self.history.show_only(run_ids, what)

    def _compare_dns(self) -> None:
        self.show_screen("tools")
        self.tools.compare_dns()

    def _back_from_run(self) -> None:
        self.show_screen(self._run_origin)

    def _run_discarded(self, run_id: str) -> None:
        """The history shows that it is gone; the notice brings it back."""
        self.show_screen("history")
        self.history.discarded([run_id])

    def _data_changed(self) -> None:
        self._fill_switch()
        current = self._current()
        for key in SCREENS:
            if key == current and key not in ("measuring", "run"):
                refresh = getattr(self.made[key], "refresh", None)
                if refresh is not None:
                    refresh()
            elif key != "measuring":
                self._dirty.add(key)
        self._think.start()

    def follow(self, kind: str) -> None:
        from ispbench.analysis.sitting import Kind

        self.show_screen("sitting")
        if kind:
            self.sitting.begin(Kind(kind))

    def _open_isps(self, tab: str) -> None:
        self.show_screen("isps")
        self.isps.show_tab(tab)

    def _think_ahead(self) -> None:
        """What the home screen shows of the ISPs, once the window has nothing else to do."""
        if self.pages.currentWidget() is self.home and self.ctx.db.runs.count():
            self.isps.ask()

    def _compare_event(self, event_id: str) -> None:
        self.show_screen("compare")
        self.compare.choose_event(event_id)

    # --- measuring ------------------------------------------------------------------------------

    def _test_again(self, purpose: str) -> None:
        """Again means the same scenario, not whichever is active now."""
        scenario = self.run_page.scenario
        if scenario is not None and not scenario.archived and not self.measuring.running:
            self.ctx.set_active(scenario.id)
        self.start_measurement(purpose)

    def start_measurement(self, purpose: str = "test", *, show: bool = True) -> None:
        """``show``: go to the screen of the run. Not when the person is elsewhere and it is the
        turn of theirs."""
        if self.measuring.running:
            self.show_screen("measuring")
            return
        for key in ("lan", "map"):
            if self._running(key):
                self.show_screen(key)
                return
        self.ready = None
        if self.ctx.going.look():
            self._wait_turn(purpose)
            return
        scenario = self.ctx.active_scenario()
        if scenario is None:
            from ispbench.gui.pages.scenarios import edit_scenario

            saved = edit_scenario(self.ctx, self)
            if saved is None:
                return
            self.ctx.set_active(saved.id)
            scenario = saved
        profile = Profile.QUICK if purpose == "diagnosis" else Profile(self.ctx.config.profile)
        try:
            # "Is it slow now?" is about the connection in use, whichever it is.
            via, legs = ("auto", 1) if purpose == "diagnosis" else self.home.via()
            room = self.ctx.room_of(scenario)
            self.measuring.start(scenario, profile, purpose, via=via, legs=legs, room=room)
        except OSError as exc:
            dialogs.inform(self, tr("A medição não começou"), str(exc), error=True)
            return
        self.home.refresh()
        if show:
            self.show_screen("measuring")
        else:
            self._show_live(self._current())

    def _measured(self, run_id: str, status: str, purpose: str) -> None:
        self.ctx.data_changed.emit()
        waiting_here = self.pages.currentWidget() in (self.measuring, self.home)
        if status == "cancelled" and not self.ctx.db.runs.exists(run_id):
            if waiting_here:
                self.show_screen("home")
        else:
            mode = "diagnosis" if purpose == "diagnosis" else "result"
            if waiting_here and QApplication.activeModalWidget() is None:
                self._run_origin = "home"
                self.show_screen("run" if self.run_page.show_run(run_id, mode) else "home")
            else:
                # Busy elsewhere, perhaps writing: say it is ready instead of changing the screen.
                self.ready = (run_id, mode)
        self._show_live(self._current())
        announce(self, tr("A medição terminou."))
        self.measurement_over.emit()

    def _measure_failed(self, message: str) -> None:
        self.home.refresh()
        if self.pages.currentWidget() is self.measuring:
            self.show_screen("home")
        self._show_live(self._current())
        dialogs.inform(self, tr("A medição não aconteceu"), message, error=True)
        self.measurement_over.emit()

    # --- the run of somebody else ---------------------------------------------------------------

    def watch(self) -> None:
        """Follow what is being measured now, by whoever it is."""
        self.show_screen("measuring" if self.measuring.running or self.ctx.going.on else "home")

    def _other_began(self) -> None:
        self.measuring.follow()
        self._show_live(self._current())

    def _other_moved(self) -> None:
        self._show_live(self._current())

    def _wait_turn(self, purpose: str) -> None:
        self._turn = purpose
        self.show_screen("measuring")
        self.measuring.wait_turn(True)

    def _give_up_turn(self) -> None:
        self._turn = None
        self.measuring.wait_turn(False)

    def _instead(self) -> None:
        """The campaign loses this moment; what it measured until now is kept."""
        self.measuring.cancel()

    def _too_late(self, purpose: str) -> None:
        """Somebody else began in the same second: wait for the turn instead of an error."""
        self.home.refresh()
        if self.ctx.going.look():
            self._wait_turn(purpose)
        else:
            self._measure_failed(failure_text(BUSY, ""))

    def _other_ended(self, over: Over) -> None:
        if self._closed:
            return  # the turn of the person went to the window that replaced this one
        here = self.pages.currentWidget() is self.measuring and not self.measuring.running
        self.measuring.over()
        purpose, self._turn = self._turn, None
        if purpose is not None:
            self.start_measurement(purpose, show=here)
            return
        known = over.run_id is not None and self.ctx.db.runs.exists(over.run_id)
        if here and known and over.run_id is not None:
            self._run_origin = "home"
            self.show_screen("run" if self.run_page.show_run(over.run_id, "result") else "home")
        elif here:
            self.show_screen("home")
        self._show_live(self._current())
        if not here or not known:
            self._tell_ended(over, known=known)
        announce(self, tr("A medição terminou."))
        self.measurement_over.emit()

    def _tell_ended(self, over: Over, *, known: bool) -> None:
        campaign = over.about.campaign
        if over.run_id is None or not known:
            self.ctx.say(tr("A medição em andamento parou antes do fim."))
            return
        text = (
            tr("A campanha “{title}” terminou de medir.").format(title=campaign)
            if campaign
            else tr("A medição terminou.")
        )
        self.ctx.say(text, tr("Ver o resultado"), partial(self.open_run, over.run_id, "result"))

    # --- assistant ------------------------------------------------------------------------------

    def show_wizard(self, step: int = 0) -> None:
        if self.wizard is not None:
            self.top.removeWidget(self.wizard)
            self.wizard.deleteLater()
        from ispbench.gui.pages.wizard import Wizard

        self.wizard = Wizard(self.ctx, start_at=step)
        self.wizard.finished.connect(self._wizard_done)
        self.wizard.language_changed.connect(lambda: self.rebuild_requested.emit("wizard-language"))
        self.top.addWidget(self.wizard)
        self.top.setCurrentWidget(self.wizard)

    def _wizard_done(self, test_now: bool) -> None:
        if self.wizard is not None:
            self.top.removeWidget(self.wizard)
            self.wizard.deleteLater()
            self.wizard = None
        self.top.setCurrentWidget(self.shell)
        self._fill_switch()
        self.home.refresh()
        self.show_screen("home")
        if test_now:
            self.start_measurement("test")

    def shut_down(self) -> None:
        """This window goes away (closed, or replaced by one in another language)."""
        self._think.stop()
        self._minute.stop()
        self._closed = True
        for page in self.made.values():
            end = getattr(page, "shut_down", None)
            if end is not None:
                end()

    # --- opening and closing --------------------------------------------------------------------

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt
        super().showEvent(event)
        page = self.pages.currentWidget()
        if page is not None and self.focusWidget() is None and self.wizard is None:
            # Else Qt picks the first field, and the app opens with a ring around the scenario.
            page.setFocus()

    @staticmethod
    def _dragged(event: QDropEvent) -> list[Path]:
        """The files of the app among what is being dragged."""
        found = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        return [path for path in found if path.suffix.casefold() in (".ispbench", ".ispbackup")]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt
        if self._dragged(event) and self.wizard is None and not self.ctx.example:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt
        event.acceptProposedAction()
        for path in self._dragged(event):
            self.settings.bring(path)

    def leave(self) -> bool:
        """Close for good, whatever there is near the clock."""
        self._leaving = True
        self.show()  # there may be something to ask
        closed = self.close()
        self._leaving = False
        return closed

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt
        app = QApplication.instance()
        ending = isinstance(app, QApplication) and app.isSavingSession()  # the computer turns off
        if self.stays() and not self._leaving and not ending:
            event.ignore()
            self._remember_size()
            self.ctx.was_here(self._left_at)
            self.hide()
            return
        if self.measuring.running:
            choice = dialogs.ask(
                self,
                tr("Uma medição está em andamento"),
                tr(
                    "Ela pode continuar sem a janela e fica guardada no histórico. Ou você pode "
                    "interromper agora; o que já foi medido também fica guardado."
                ),
                [
                    (tr("Interromper e fechar"), "danger"),
                    (tr("Voltar"), None),
                    (tr("Fechar e continuar medindo"), "primary"),
                ],
                icon_name="timer",
                tone="info",
            )
            if choice == 0:
                self.measuring.process.cancel()
            elif choice == 2:
                self.measuring.process.detach()
            else:
                event.ignore()
                return
        self._remember_size()
        self.ctx.was_here(self._left_at)
        self.shut_down()
        self.ctx.close()
        event.accept()
        self.left.emit()

    def _remember_size(self) -> None:
        if self.isFullScreen():
            return
        now = "max" if self.isMaximized() else f"{self.width()}x{self.height()}"
        if now != self.ctx.config.window and not self.ctx.example:
            self.ctx.save_config(self.ctx.config.with_(window=now))
