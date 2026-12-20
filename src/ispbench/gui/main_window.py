"""The window: the ink sidebar with the active scenario and the sections, and the screens
(docs/plano/06-aplicativo.md, 6.2). The first time, the assistant takes the whole window."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench import __version__
from ispbench.domain import Profile
from ispbench.gui import dialogs, icons
from ispbench.gui.context import AppContext
from ispbench.gui.pages.compare import ComparePage
from ispbench.gui.pages.history import HistoryPage
from ispbench.gui.pages.home import HomePage
from ispbench.gui.pages.measuring import MeasuringPage
from ispbench.gui.pages.run import RunPage
from ispbench.gui.pages.scenarios import ScenariosPage, edit_scenario
from ispbench.gui.pages.settings import SettingsPage
from ispbench.gui.pages.wizard import Wizard
from ispbench.gui.widgets import NameCombo, label, row
from ispbench.i18n import N_, tr

NAV = (
    ("home", "house", N_("Início")),
    ("scenarios", "layers", N_("Cenários")),
    ("history", "rotate-ccw-clock", N_("Histórico")),
    ("compare", "git-compare-arrows", N_("Comparar")),
)


class MainWindow(QMainWindow):
    rebuild_requested = Signal(str)
    """``language`` or ``theme``: the app rebuilds the window with the new choice."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("ISP Bench")
        self.setWindowIcon(icons.app_icon())
        self.setMinimumSize(980, 640)
        self.top = QStackedWidget()
        self.top.setObjectName("pages")
        self.setCentralWidget(self.top)
        self.wizard: Wizard | None = None
        self.measuring = MeasuringPage(ctx)
        self.measuring.done.connect(self._measured)
        self.measuring.failed.connect(self._measure_failed)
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

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(248)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 22, 18, 18)
        side.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(icons.app_icon().pixmap(34, 34))
        logo.setAccessibleName("ISP Bench")
        brand = label("ispbench", wrap=False)
        brand.setStyleSheet("font-size: 21px; font-weight: 600; letter-spacing: -0.8px;")
        side.addLayout(row(logo, brand, None, spacing=10))
        side.addSpacing(22)
        side.addWidget(label(tr("Cenário ativo"), "small"))
        self.switch = NameCombo()
        self.switch.setObjectName("scenarioSwitch")
        self.switch.setAccessibleName(tr("Cenário ativo"))
        self.switch.activated.connect(self._switch_scenario)
        side.addWidget(self.switch)
        side.addSpacing(18)

        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        self.home = HomePage(self.ctx, running=lambda: self.measuring.running)
        self.home.test_requested.connect(self.start_measurement)
        self.home.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        self.home.create_scenario.connect(self._create_scenario)
        self.scenarios = ScenariosPage(self.ctx)
        self.history = HistoryPage(self.ctx)
        self.history.open_run.connect(lambda run_id: self.open_run(run_id, "detail"))
        self.compare = ComparePage(self.ctx)
        self.settings = SettingsPage(self.ctx)
        self.settings.language_changed.connect(lambda: self.rebuild_requested.emit("language"))
        self.settings.theme_changed.connect(lambda: self.rebuild_requested.emit("theme"))
        self.run_page = RunPage(self.ctx)
        self.run_page.test_again.connect(self.start_measurement)
        self.run_page.back.connect(self._back_from_run)
        self.run_page.deleted.connect(self._back_from_run)
        self.screens: dict[str, QWidget] = {
            "home": self.home,
            "scenarios": self.scenarios,
            "history": self.history,
            "compare": self.compare,
            "settings": self.settings,
            "measuring": self.measuring,
            "run": self.run_page,
        }
        for widget in self.screens.values():
            self.pages.addWidget(widget)
        self._dirty: set[str] = set()
        self._run_origin = "home"

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons: dict[str, QToolButton] = {}
        entries = [*NAV]
        for index, (key, icon_name, text) in enumerate(entries):
            side.addWidget(self._nav_button(key, icon_name, tr(text), index + 1))
        side.addStretch(1)
        self.live = QToolButton()
        self.live.setProperty("nav", True)
        self.live.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.live.setIcon(icons.icon("activity", t.accent, 18))
        self.live.setText(tr("Medindo… ver"))
        self.live.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live.setMinimumWidth(212)
        self.live.clicked.connect(lambda: self.show_screen("measuring"))
        self.live.hide()
        side.addWidget(self.live)
        side.addWidget(self._nav_button("settings", "settings", tr("Configurações"), 5))
        side.addSpacing(8)
        side.addWidget(label(tr("Versão {v}").format(v=__version__), "small"))
        layout.addWidget(sidebar)
        layout.addWidget(self.pages, 1)
        self._fill_switch()
        self.show_screen("home")
        return shell

    def _nav_button(self, key: str, icon_name: str, text: str, number: int) -> QToolButton:
        t = self.ctx.tokens
        nav = QToolButton()
        nav.setProperty("nav", True)
        nav.setCheckable(True)
        nav.setText(text)
        nav.setIcon(icons.icon(icon_name, t.sidebar_text, 18, active=t.accent_text))
        nav.setIconSize(icons.size(18))
        nav.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        nav.setCursor(Qt.CursorShape.PointingHandCursor)
        nav.setMinimumWidth(212)
        nav.setToolTip(f"{text} (Ctrl+{number})")
        nav.setAccessibleName(text)
        nav.clicked.connect(lambda: self.show_screen(key))
        self.nav.addButton(nav)
        self.nav_buttons[key] = nav
        shortcut = QShortcut(QKeySequence(f"Ctrl+{number}"), self)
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
        saved = edit_scenario(self.ctx, self)
        if saved is not None:
            self.ctx.set_active(saved.id)
        self._fill_switch()

    # --- navigation -----------------------------------------------------------------------------

    def show_screen(self, key: str) -> None:
        widget = self.screens[key]
        if key in self._dirty:
            self._dirty.discard(key)
            refresh = getattr(widget, "refresh", None)
            if refresh is not None and key not in ("run", "measuring"):
                refresh()
        self.pages.setCurrentWidget(widget)
        parent = {"measuring": "home", "run": self._run_origin}.get(key, key)
        button = self.nav_buttons.get(parent)
        if button is not None:
            button.setChecked(True)
        self.live.setVisible(self.measuring.running and key != "measuring")
        widget.setFocus()

    def open_run(self, run_id: str, mode: str = "detail") -> None:
        current = self.pages.currentWidget()
        origin = next((k for k, w in self.screens.items() if w is current), "home")
        self._run_origin = origin if origin in ("home", "history") else "home"
        if self.run_page.show_run(run_id, mode):
            self.show_screen("run")

    def _back_from_run(self) -> None:
        self.show_screen(self._run_origin)

    def _data_changed(self) -> None:
        self._fill_switch()
        current = self.pages.currentWidget()
        for key, widget in self.screens.items():
            if key in ("measuring",):
                continue
            if widget is current and key != "run":
                refresh = getattr(widget, "refresh", None)
                if refresh is not None:
                    refresh()
            else:
                self._dirty.add(key)

    # --- measuring ------------------------------------------------------------------------------

    def start_measurement(self, purpose: str = "test") -> None:
        if self.measuring.running:
            self.show_screen("measuring")
            return
        scenario = self.ctx.active_scenario()
        if scenario is None:
            saved = edit_scenario(self.ctx, self)
            if saved is None:
                return
            self.ctx.set_active(saved.id)
            scenario = saved
        profile = Profile.QUICK if purpose == "diagnosis" else Profile(self.ctx.config.profile)
        try:
            self.measuring.start(scenario, profile, purpose)
        except OSError as exc:
            dialogs.inform(self, tr("A medição não começou"), str(exc), error=True)
            return
        self.home.refresh()
        self.show_screen("measuring")

    def _measured(self, run_id: str, status: str, purpose: str) -> None:
        self.live.hide()
        self.ctx.data_changed.emit()
        if status == "cancelled" and not self.ctx.db.runs.exists(run_id):
            self.show_screen("home")
            return
        self._run_origin = "home"
        mode = "diagnosis" if purpose == "diagnosis" else "result"
        if self.run_page.show_run(run_id, mode):
            self.show_screen("run")
        else:
            self.show_screen("home")

    def _measure_failed(self, message: str) -> None:
        self.live.hide()
        self.show_screen("home")
        self.home.refresh()
        dialogs.inform(self, tr("A medição não aconteceu"), message, error=True)

    # --- assistant ------------------------------------------------------------------------------

    def show_wizard(self, step: int = 0) -> None:
        if self.wizard is not None:
            self.top.removeWidget(self.wizard)
            self.wizard.deleteLater()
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

    # --- closing --------------------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt
        if self.measuring.running:
            box = QMessageBox(self)
            box.setWindowTitle(tr("Uma medição está em andamento"))
            box.setText(f"<b>{tr('Uma medição está em andamento')}</b>")
            box.setInformativeText(
                tr(
                    "Ela pode continuar sem a janela e fica guardada no histórico. Ou você pode "
                    "interromper agora; o que já foi medido também fica guardado."
                )
            )
            box.addButton(tr("Fechar e continuar medindo"), QMessageBox.ButtonRole.AcceptRole)
            stop = box.addButton(tr("Interromper e fechar"), QMessageBox.ButtonRole.DestructiveRole)
            stay = box.addButton(tr("Voltar"), QMessageBox.ButtonRole.RejectRole)
            box.setEscapeButton(stay)
            box.exec()
            clicked = box.clickedButton()
            if clicked is stay:
                event.ignore()
                return
            if clicked is stop:
                self.measuring.process.cancel()
            else:
                self.measuring.process.detach()
        self.ctx.close()
        event.accept()
