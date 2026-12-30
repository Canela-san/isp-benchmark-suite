"""The plan drawn with the mouse, and the map measured on it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

import itertools

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from ispbench.domain import Medium, Profile, RunStatus, Scenario
from ispbench.domain.floorplan import Point
from ispbench.gui import dialogs, fonts
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages import home_map
from ispbench.gui.pages.home_map import MapPage
from ispbench.gui.plan_canvas import RAMP_STEPS, PlanCanvas, Tool, _ramp, _to_oklab
from ispbench.gui.theme import LIGHT
from tests.factories import make_scenario
from tests.homes import SWEEP, draw_home, measure_at

pytestmark = pytest.mark.gui


@pytest.fixture
def home(ctx: AppContext) -> Scenario:
    """A scenario with its plan drawn, still to be measured."""
    ctx.db.plans.save(draw_home())
    scenario = make_scenario(title="Claro · Casa", medium=Medium.ANY, plan_id="casa")
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    return scenario


@pytest.fixture
def swept(ctx: AppContext, home: Scenario) -> Scenario:
    for bundle in measure_at(home, SWEEP):
        ctx.db.runs.add(bundle)
    return home


def shown(window: MainWindow) -> MapPage:
    window.show_screen("map")
    for _ in range(3):
        QApplication.processEvents()
    return window.map


def _send(canvas: PlanCanvas, kind: QEvent.Type, point: Point) -> None:
    at = canvas.to_screen(point)
    left = Qt.MouseButton.LeftButton
    event = QMouseEvent(
        kind, at, QPointF(canvas.mapToGlobal(at.toPoint())), left, left,
        Qt.KeyboardModifier.NoModifier,
    )  # fmt: skip
    QApplication.sendEvent(canvas, event)


def drag(canvas: PlanCanvas, path: Sequence[Point]) -> None:
    _send(canvas, QEvent.Type.MouseButtonPress, path[0])
    for point in path[1:]:
        _send(canvas, QEvent.Type.MouseMove, point)
    _send(canvas, QEvent.Type.MouseButtonRelease, path[-1])


def click(canvas: PlanCanvas, point: Point) -> None:
    drag(canvas, [point])


# --- drawing --------------------------------------------------------------------------------------


def test_drawing_a_home_from_nothing(
    window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = make_scenario(title="Claro · Casa", location_label="Casa", medium=Medium.ANY)
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    page = shown(window)
    assert page.welcome.isVisible() and not page.board.isVisible()
    page.draw()
    QApplication.processEvents()
    canvas = page.canvas
    assert page.editing and canvas.tool is Tool.ROOM

    names = iter(["Sala", "Quarto"])
    monkeypatch.setattr(home_map, "ask_room", lambda *_, **__: (True, next(names)))
    drag(canvas, [(2, 1), (4, 3), (6, 5)])
    drag(canvas, [(6.2, 1.1), (8, 3), (10, 5)])  # beside the first: they share a wall
    plan = ctx.db.plans.list()[0]
    assert plan.title == "Casa"
    assert [r.name for r in plan.rooms] == ["Sala", "Quarto"]
    assert len(plan.walls) == 7

    page.tools[Tool.DOOR].click()
    click(canvas, (6, 3))
    page.tools[Tool.ROUTER].click()
    click(canvas, (3, 2))
    page.tools[Tool.WALL].click()
    drag(canvas, [(4, 1.1), (4.05, 2), (3.95, 2.6), (4, 3)])  # a stroke that shakes
    plan = ctx.db.plans.list()[0]
    assert len(plan.doors) == 1 and plan.router is not None
    wall = plan.walls[-1]
    assert (wall.a, wall.b) == ((4.0, 1.0), (4.0, 3.0))  # straight, and against the outer wall

    page.undo.click()
    assert len(ctx.db.plans.list()[0].walls) == 7
    page.redo.click()
    assert len(ctx.db.plans.list()[0].walls) == 8
    page.tools[Tool.ERASE].click()
    click(canvas, (4, 2.4))
    assert len(ctx.db.plans.list()[0].walls) == 7

    page.done_button.click()
    assert not page.editing and page.bar.isVisible() and not page.toolbar.isVisible()
    kept = ctx.db.scenarios.get(scenario.id)
    assert kept is not None and kept.plan_id == plan.id


def test_a_room_without_a_name_is_still_a_room(
    window: MainWindow, home: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = shown(window)
    page.edit(True)
    QApplication.processEvents()
    page.tools[Tool.ROOM].click()
    before = page.canvas.plan
    assert before is not None
    monkeypatch.setattr(home_map, "ask_room", lambda *_, **__: (False, None))
    drag(page.canvas, [(9.5, 0), (11, 2), (12, 4)])
    after = page.canvas.plan
    assert after is not None
    assert len(after.walls) > len(before.walls) and after.rooms == before.rooms


def test_the_same_home_with_another_isp(
    window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    other = make_scenario(title="Vivo · Casa", medium=Medium.ANY)
    ctx.db.scenarios.add(other)
    ctx.set_active(other.id)
    page = shown(window)
    assert page.welcome.isVisible()
    page._use_plan("casa")
    assert page.board.isVisible() and page.plan is not None and page.plan.id == "casa"


def test_deleting_the_plan_keeps_the_runs(
    window: MainWindow, ctx: AppContext, swept: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = shown(window)
    monkeypatch.setattr(dialogs, "confirm", lambda *_, **__: True)
    page._delete_plan()
    assert page.welcome.isVisible() and not ctx.db.plans.list()
    runs = ctx.db.runs.select()
    assert len(runs) == len(SWEEP) and all(r.room for r in runs)


# --- the map --------------------------------------------------------------------------------------


def test_the_map_shows_what_was_measured(window: MainWindow, swept: Scenario) -> None:
    page = shown(window)
    assert len(page.canvas.spots) == len(SWEEP)
    assert page.legend.isVisible() and "dBm" in page.legend.high
    page.metric_combo.setCurrentIndex(1)
    page._show_metric()
    assert all("Mbps" in s.text for s in page.canvas.spots)
    assert page.legend.low.endswith("0 Mbps")
    head, rows = page.rows()
    assert len(rows) == len(SWEEP) and len(rows[0]) == len(head)
    assert "Quarto" in page.canvas.accessibleDescription()


def test_runs_that_only_say_the_room_are_on_the_map(
    window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    """What was measured from the home screen before there was a plan is not lost."""
    for bundle in measure_at(home, [(None, "quarto"), (None, "Sala"), (None, "Garagem")]):
        ctx.db.runs.add(bundle)
    page = shown(window)
    assert {s.at for s in page.canvas.spots if not s.exact} == {
        r.at for r in draw_home().rooms if r.name in ("Quarto", "Sala")
    }
    assert "Garagem" in page.left_out.text()


def test_each_connection_has_its_map(window: MainWindow, ctx: AppContext, home: Scenario) -> None:
    runs = measure_at(home, SWEEP[:4])
    old = replace(runs[0].run, wifi_standard=None, wifi_freq_mhz=2437, wifi_channel=6)
    for bundle in [replace(runs[0], run=old), *runs[1:]]:
        ctx.db.runs.add(bundle)
    page = shown(window)
    assert page.connection_combo.isVisible() and page.connection_combo.count() == 2
    assert len(page.canvas.spots) == 3  # of the last one measured
    other = 1 - page.connection_combo.currentIndex()
    page.connection_combo.setCurrentIndex(other)
    page.connection_combo.activated.emit(other)
    assert len(page.canvas.spots) == 1


def test_measuring_at_a_spot(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    ctx.simulate = True
    ctx.sim_scale = "0.02"
    page = shown(window)
    assert not page.go.isEnabled()
    click(page.canvas, (7.5, 2))
    assert page.place_name.text() == "Quarto" and page.go.isEnabled()
    with qtbot.waitSignal(window.measurement_over, timeout=30_000):
        page.go.click()
        assert ctx.measuring() and page.cancel_button.isVisible()
        window.start_measurement("test")  # one at a time
        assert window.pages.currentWidget() is page
    (run,) = ctx.db.runs.select()
    assert (run.profile, run.status, run.room) == (Profile.SWEEP, RunStatus.OK, "Quarto")
    assert run.spot == pytest.approx((7.5, 2), abs=0.05) and run.plan_id == "casa"
    assert len(page.canvas.spots) == 1
    assert "próximo lugar" in page.place_text.text()
    assert ctx.room_of(home) == "Quarto"  # the home screen follows
    # A click on the dot is the same spot again, and there it can be thrown away.
    page.canvas.set_here(None)
    click(page.canvas, (7.55, 2.05))
    assert page.see.isVisible() and page.go.text().strip() == "Medir de novo"
    page.drop.click()
    assert not page.canvas.spots and window.toast.isVisible()
    window.toast.act.click()
    assert len(page.canvas.spots) == 1


def test_the_keyboard_walks_and_measures(
    qtbot: QtBot, window: MainWindow, home: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = shown(window)
    asked: list[Point | None] = []
    monkeypatch.setattr(page, "measure", lambda: asked.append(page.canvas.here))
    qtbot.keyClick(page.canvas, Qt.Key.Key_Return)
    assert not asked  # nowhere yet
    qtbot.keyClick(page.canvas, Qt.Key.Key_Right)
    first = page.canvas.here
    assert first is not None
    qtbot.keyClick(page.canvas, Qt.Key.Key_Down)
    qtbot.keyClick(page.canvas, Qt.Key.Key_Return)
    assert asked == [(first[0], first[1] + 0.25)]


def test_the_cable_does_not_make_a_map(window: MainWindow, ctx: AppContext, home: Scenario) -> None:
    from ispbench.netinfo import NetContext

    page = shown(window)
    ctx.connected.now = [NetContext(os="x", interface="eth0", iface_kind=Medium.ETHERNET)]
    click(page.canvas, (2, 2))
    assert "não está no Wi-Fi" in page.place_text.text()
    wifi = NetContext(os="x", interface="wlan0", iface_kind=Medium.WIFI)
    ctx.connected.now = [*ctx.connected.now, wifi]
    assert page._via() == "wifi"  # with both on, the one that walks around


@pytest.mark.parametrize("dark", [False, True])
def test_the_scale_only_gets_lighter(dark: bool) -> None:
    light = [_to_oklab(color)[0] for color in _ramp(dark)]
    assert len(light) == RAMP_STEPS
    assert all(b > a for a, b in itertools.pairwise(light))


def test_the_words_on_the_map_have_no_holes(qtbot: QtBot) -> None:
    """The strokes of an "E" overlap in this font, and where they did the letter was cut."""
    canvas = PlanCanvas(LIGHT)
    qtbot.addWidget(canvas)
    family = fonts.load()
    assert family is not None
    font = QFont(family)
    font.setPixelSize(200)
    font.setWeight(QFont.Weight.Bold)
    picture = QImage(260, 260, QImage.Format.Format_RGB32)
    picture.fill(QColor(LIGHT.surface))
    painter = QPainter(picture)
    canvas._halo(painter, QPointF(130, 130), "E", font)
    painter.end()
    ink = QColor(LIGHT.text)
    rows = [[picture.pixelColor(x, y) == ink for x in range(260)] for y in range(260)]
    left = min(x for row in rows for x, on in enumerate(row) if on)
    for x in range(left + 3, left + 26):  # the upright of the letter, from side to side
        column = [row[x] for row in rows]
        first, last = column.index(True), 259 - column[::-1].index(True)
        assert last - first > 120 and all(column[first : last + 1]), x - left
