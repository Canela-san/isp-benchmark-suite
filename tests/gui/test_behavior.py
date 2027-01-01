"""How the app behaves under a real pair of hands: scrolling over a field, typing in it, pressing
Enter, changing the theme halfway through a run, reading something else when a run ends."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench.domain import Medium, Scenario
from ispbench.domain import plan_edit as edit
from ispbench.gui import desktop, dialogs, theme
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import LEAST_WIDTH, MainWindow
from ispbench.gui.theme import LIGHT
from ispbench.gui.widgets import Combo, SpeedBox
from ispbench.netinfo import NetContext
from ispbench.watch.autostart import MemoryAutostart
from tests.factories import make_scenario
from tests.gui.conftest import WIDE, no_loose_windows, settle
from tests.homes import SWEEP, draw_home, measure_at

pytestmark = pytest.mark.gui


def scroll(widget: QWidget, steps: int = -3) -> None:
    middle = QPointF(widget.rect().center())
    event = QWheelEvent(
        middle,
        QPointF(widget.mapToGlobal(widget.rect().center())),
        QPoint(0, 0),
        QPoint(0, 120 * steps),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


def test_scrolling_the_page_never_changes_a_value(
    window: MainWindow, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    """The mouse passes over the language, the theme and the test length on the way down."""
    for key in ("home", "campaigns", "scenarios", "history", "compare", "lan", "tools", "settings"):
        window.show_screen(key)
    settle(window).adjust(1)
    window.show_wizard(3)
    fields = window.findChildren(QComboBox) + window.findChildren(QDoubleSpinBox)
    assert len(fields) > 8
    before = [f.currentIndex() if isinstance(f, QComboBox) else f.value() for f in fields]
    for field in fields:
        scroll(field)
    after = [f.currentIndex() if isinstance(f, QComboBox) else f.value() for f in fields]
    assert after == before


@pytest.mark.parametrize("letters", ["", WIDE], ids=["usual", "wide"])
def test_every_screen_fits_the_smallest_window(
    qapp: QApplication, window: MainWindow, ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario], letters: str, request: pytest.FixtureRequest,
) -> None:  # fmt: skip
    """Nothing scrolls sideways: what does not fit is cut, and nobody knows it is there. The
    letters of another system may be wider than the ones of this one."""
    request.addfinalizer(lambda: qapp.setStyleSheet(""))
    qapp.setStyleSheet(theme.stylesheet(LIGHT) + letters)
    window.show_screen("history")
    window.history.more.click()
    window.history.pick([ctx.db.runs.select(limit=1)[0].id])
    window.open_run(ctx.db.runs.select(limit=1)[0].id, "detail")
    cut = []
    smallest = window.minimumSize()
    # As narrow as it goes, and with the whole menu, which leaves even less room.
    for width in (smallest.width(), LEAST_WIDTH):
        window.resize(width, smallest.height())
        for name, screen in window.screens.items():
            window.show_screen(name)
            page = settle(window).page if name == "compare" else screen
            page = window.map.welcome if name == "map" else page
            for _ in range(3):
                QApplication.processEvents()
            assert isinstance(page, QScrollArea)
            needed = page.widget().minimumSizeHint().width()
            if needed > page.viewport().width():
                cut.append(f"{name}, {width} px: {needed} of {page.viewport().width()} px")
    assert not cut


@pytest.mark.parametrize("letters", ["", WIDE], ids=["usual", "wide"])
def test_the_plan_and_the_map_fit_the_smallest_window(
    qapp: QApplication, window: MainWindow, ctx: AppContext, letters: str,
    request: pytest.FixtureRequest,
) -> None:  # fmt: skip
    request.addfinalizer(lambda: qapp.setStyleSheet(""))
    qapp.setStyleSheet(theme.stylesheet(LIGHT) + letters)
    ctx.db.plans.save(draw_home())
    scenario = make_scenario(title="Casa", medium=Medium.ANY, plan_id="casa")
    ctx.db.scenarios.add(scenario)
    for bundle in measure_at(scenario, SWEEP):
        ctx.db.runs.add(bundle)
    ctx.set_active(scenario.id)
    window.resize(window.minimumSize())
    window.show_screen("map")
    page, cut = window.map, []

    def check(name: str, panel: QScrollArea) -> None:
        for _ in range(3):
            page.colorist.wait()
            QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            QApplication.processEvents()
        needed, there = panel.widget().minimumSizeHint().width(), panel.viewport().width()
        if needed > there:
            cut.append(f"{name}: {needed} of {there} px")
        for bar in (page.top, page.status):
            if bar.minimumSizeHint().width() > bar.width():
                cut.append(f"{name}: {bar.objectName()} {bar.minimumSizeHint().width()}")

    page.canvas.set_here((2, 2))
    page._say()
    for what in ("signal", "use:remote_work"):
        page.side.choose(what)
        check(what, page.side)
    page.show_mode("sim")
    page.desk.add()
    for layer in ("signal", "speed", "nodes"):
        page.desk.show(layer=layer)
        check(f"simulação: {layer}", page.sim)
    page.show_mode("map")
    page.edit(True)
    draft = page.draft
    assert draft is not None
    draft.do(edit.with_thing(draft.floor, "aquarium", (3000, 7000)))
    for key in page.strip.buttons:
        page.use(key)
        check(key, page.properties)
    floor = draft.floor
    for part in (floor.walls[0], floor.openings[0], floor.rooms[0], floor.devices[0],
                 floor.things[0]):  # fmt: skip
        draft.choose({part.id})
        check(part.id, page.properties)
    draft.everything()
    check("tudo", page.properties)
    draft.add_floor("")
    page._bars()
    check("dois andares", page.properties)
    assert not cut


def test_parts_that_come_and_go_leave_nothing_behind(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    """The invitation of the map and the state of the watch are drawn again by themselves, without
    the rest of the screen: what adapted the old one to the width must go with it."""
    watch = MemoryAutostart()
    watch.install(["run"])
    ctx.autostart = lambda: watch
    for key in ("map", "outages"):
        window.show_screen(key)
    for _ in range(3):
        window.map._show_welcome()
        window.outages._show_state()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    for page in (window.map.welcome, window.outages):
        page._arrange_again()
        assert len(page._fits) <= 8


def test_every_field_is_the_apps_own(window: MainWindow) -> None:
    """Plain Qt combo and spin boxes bring back the unreadable list and the wheel."""
    window.show_wizard(0)
    for combo in window.findChildren(QComboBox):
        assert isinstance(combo, Combo), combo.accessibleName()
    for box in window.findChildren(QDoubleSpinBox):
        assert isinstance(box, SpeedBox), box.accessibleName()


def test_typing_a_speed_replaces_what_is_there(qtbot: QtBot) -> None:
    box = SpeedBox("Download do plano")
    qtbot.addWidget(box)
    box.show()
    qtbot.waitExposed(box)
    assert box.text() == "não sei"
    field = box.lineEdit()
    qtbot.mouseClick(field, Qt.MouseButton.LeftButton, pos=field.rect().center())
    qtbot.waitUntil(lambda: field.hasSelectedText(), timeout=1000)
    qtbot.keyClicks(field, "500")
    assert box.value() == 500


def test_enter_never_deletes(qtbot: QtBot) -> None:
    parent = QWidget()
    qtbot.addWidget(parent)
    parent.show()

    def press_enter() -> None:
        dialog = QApplication.activeModalWidget()
        assert dialog is not None
        focused = dialog.focusWidget()
        assert isinstance(focused, QPushButton)
        assert focused.text() == "Cancelar"
        qtbot.keyClick(focused, Qt.Key.Key_Return)

    QTimer.singleShot(50, press_enter)
    assert not dialogs.confirm(parent, "Apagar?", "Não volta.", "Apagar", destructive=True)


def run_ends(window: MainWindow, run_id: str) -> None:
    window.measuring.done.emit(run_id, "ok", "test")


def test_a_run_that_ends_does_not_interrupt(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    """Someone writing a note on another run keeps the screen, and the text."""
    done, open_now = ctx.db.runs.select(limit=2)
    window.open_run(open_now.id, "detail")
    notes = window.run_page.findChildren(QPlainTextEdit)[0]
    notes.setPlainText("Chovendo muito")
    run_ends(window, done.id)
    assert window.run_page.run_id == open_now.id
    assert window.run_page.findChildren(QPlainTextEdit)[0].toPlainText() == "Chovendo muito"
    assert "Resultado pronto" in window.live.text()
    assert window.live.isVisible()
    window.live.click()
    assert window.run_page.run_id == done.id
    assert not window.live.isVisible()


def test_waiting_for_the_run_shows_its_result(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    done = ctx.db.runs.select(limit=1)[0]
    window.show_screen("measuring")
    run_ends(window, done.id)
    assert window.pages.currentWidget() is window.run_page
    assert window.run_page.run_id == done.id


def test_test_again_measures_the_same_scenario(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cable, wifi = two_scenarios
    measured: list[str] = []
    monkeypatch.setattr(window.measuring, "start", lambda s, *_, **__: measured.append(s.id))
    window.open_run(ctx.db.runs.select(scenario_id=wifi.id, limit=1)[0].id, "detail")
    assert ctx.active_scenario() == cable
    window.run_page.test_again.emit("test")
    assert measured == [wifi.id]


def test_a_run_from_the_command_line_shows_up(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    from ispbench.storage import Database

    window.show_screen("history")
    window.history.period_filter.setCurrentIndex(window.history.period_filter.count() - 1)
    assert window.history.model.rowCount() == 10
    with Database.open(ctx.db_path) as other:
        other.runs.discard([other.runs.select(limit=1)[0].id])
    if ctx._tidying is not None:  # it only looks after the database was put in order
        ctx._tidying.join()
    ctx._look_outside()
    assert window.history.model.rowCount() == 9


def test_an_answer_after_the_app_closed_is_for_nobody(
    tmp_path: Path, qtbot: QtBot, isolated_data_dir: Path
) -> None:
    """The connections are read out of the way: the answer may come with the database closed."""
    context = AppContext(LIGHT, config_module.Config(onboarded=True), tmp_path / "x.db")
    main = MainWindow(context)
    qtbot.addWidget(main)
    heard: list[object] = []
    context.connected.changed.connect(lambda: heard.append("connections"))
    context.connected.provider_found.connect(heard.append)
    context.close()
    context.connected._read.emit([NetContext(os="Linux")])
    context.connected._asked.emit(None)
    QApplication.processEvents()
    assert not heard


def test_the_place_survives_a_new_window(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], qtbot: QtBot
) -> None:
    run, just_done = ctx.db.runs.select(limit=2)
    window.open_run(run.id, "detail")
    other = MainWindow(ctx)
    qtbot.addWidget(other)
    window.ready = (just_done.id, "result")
    other.take_over(window)
    assert other.pages.currentWidget() is other.run_page
    assert other.run_page.run_id == run.id
    assert "Resultado pronto" in other.live.text()


def test_the_archived_scenario_has_a_report(
    window: MainWindow,
    ctx: AppContext,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ispbench.gui import reports

    cable, _ = two_scenarios
    window.scenarios.set_archived(cable, True)
    window.show_screen("history")
    picker = window.history.scenario_filter
    picker.setCurrentIndex(picker.findData(cable.id))
    asked: list[list[str]] = []
    monkeypatch.setattr(reports, "save_report", lambda p, ctx, s: asked.append([x.id for x in s]))
    window.history.make_report()
    assert asked == [[cable.id]]


def test_qts_own_texts_follow_the_language(qtbot: QtBot, qapp: QApplication) -> None:
    """The copy and paste menu of every text field comes from Qt, in English by default."""
    from PySide6.QtWidgets import QLineEdit

    assert desktop.translate_qt(qapp, "pt_BR")
    field = QLineEdit("texto")
    qtbot.addWidget(field)
    menu = field.createStandardContextMenu()
    assert isinstance(menu, QMenu)
    names = " ".join(action.text().replace("&", "") for action in menu.actions())
    menu.deleteLater()
    assert "Copiar" in names and "Copy" not in names
    assert desktop.translate_qt(qapp, "en")


def test_the_portal_answers_for_unknown_desktops(monkeypatch: pytest.MonkeyPatch) -> None:
    """On COSMIC Qt cannot tell light from dark by itself: "Igual ao sistema" was always light."""
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nowhere")
    for name, expected in (("COSMIC", "xdgdesktopportal"), ("KDE", None)):
        monkeypatch.delenv(desktop.PLATFORM_THEME, raising=False)
        monkeypatch.setenv("XDG_CURRENT_DESKTOP", name)
        desktop.use_the_portal("linux")
        assert os.environ.get(desktop.PLATFORM_THEME) == expected
        monkeypatch.delenv(desktop.PLATFORM_THEME, raising=False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "COSMIC")
    for asked, expected in (
        ("gnome", "gnome"),  # the person's own choice stays
        ("qt5ct", "xdgdesktopportal"),  # unless this Qt does not have it
        ("qt6ct:generic", "qt6ct:generic"),
    ):
        monkeypatch.setenv(desktop.PLATFORM_THEME, asked)
        desktop.use_the_portal("linux")
        assert os.environ[desktop.PLATFORM_THEME] == expected


def test_other_programs_get_the_systems_libraries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[str | None] = []
    monkeypatch.setattr(
        desktop.QDesktopServices,
        "openUrl",
        lambda _: seen.append(os.environ.get("LD_LIBRARY_PATH")) or True,
    )
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/ispbench/_internal")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    assert desktop.open_path(tmp_path)
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    assert desktop.open_path(tmp_path)
    assert seen == [None, "/usr/local/lib"]
    assert os.environ["LD_LIBRARY_PATH"] == "/opt/ispbench/_internal"


def test_no_piece_of_a_screen_shows_up_as_a_window(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    del two_scenarios
    with no_loose_windows():
        for name in window.screens:
            if name not in ("run", "measuring"):
                window.show_screen(name)
                settle(window)
                QApplication.processEvents()
        for _ in range(2):
            for run in ctx.db.runs.select(limit=4):
                window.open_run(run.id)
                QApplication.processEvents()
            ctx.data_changed.emit()
            window.show_screen("home")
            QApplication.processEvents()
