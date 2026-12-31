"""The screen of the plan and the map: drawing a home, saving it, measuring in it and reading it."""

from __future__ import annotations

import itertools
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import QAbstractButton, QApplication, QCheckBox, QLabel, QMenu, QWidget
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench.analysis.heatmap import Ground, Sample, heat
from ispbench.domain import Medium, Profile, RunStatus, Scenario
from ispbench.domain import plan_edit as edit
from ispbench.domain import plan_shapes as shapes
from ispbench.domain.clock import format_utc
from ispbench.domain.floorplan import MATERIALS, Point, Room
from ispbench.gui import dialogs, fonts
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import NARROW_WIDTH, SIDE_WIDTH, MainWindow
from ispbench.gui.pages.home_map import MapPage
from ispbench.gui.plan import colors, drawing, labels, names, picture, showing
from ispbench.gui.plan.air_view import AirDialog, ChannelChart
from ispbench.gui.plan.drawing import heat_picture
from ispbench.gui.plan.panel import LengthField
from ispbench.gui.plan.view import View
from ispbench.gui.plan.walls_table import WallsDialog
from ispbench.gui.theme import LIGHT
from ispbench.homemap import USES
from tests.factories import make_scenario
from tests.gui.hand import CTRL, SHIFT, Hand
from tests.homes import SWEEP, by_cable, draw_home, measure_at
from tests.plans import make_plan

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


def settle(page: MapPage) -> None:
    for _ in range(3):
        page.colorist.wait()
        QApplication.processEvents()


def shown(window: MainWindow) -> MapPage:
    window.show_screen("map")
    settle(window.map)
    return window.map


def pick(page: MapPage, what: str) -> None:
    page.side.choose(what)
    settle(page)


def words(page: MapPage) -> str:
    """Everything written beside the map."""

    return " ".join(w.text() for w in page.side.said.findChildren(QLabel))


def said(panel: QWidget) -> str:
    """Everything in sight on a panel."""
    return " ".join(w.text() for w in panel.findChildren(QLabel) if w.isVisibleTo(panel))


def field(page: MapPage, name: str) -> LengthField:
    QApplication.processEvents()
    found = page.properties.findChildren(LengthField)
    return next(f for f in found if f.accessibleName() == name)


# --- drawing --------------------------------------------------------------------------------------


def test_drawing_a_home_from_nothing(window: MainWindow, ctx: AppContext) -> None:
    scenario = make_scenario(title="Claro · Casa", location_label="Casa", medium=Medium.ANY)
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    page = shown(window)
    assert page.welcome.isVisible() and not page.board.isVisible()
    assert window.sidebar.width() == SIDE_WIDTH
    page.draw()
    settle(page)
    assert page.editing and page.canvas.tool is page.canvas.tools["room"]
    assert window.sidebar.width() == NARROW_WIDTH and window.switch_small.isVisible()

    hand = Hand(page.canvas)
    hand.click((1, 1))
    hand.over((4, 4))
    hand.write("3,543", enter=False)
    hand.key(Qt.Key.Key_Tab)
    hand.write("4")
    hand.write("Sala")
    plan = ctx.db.plans.list()[0]
    assert plan.title == "Casa" and plan.room_names() == ["Sala"]
    read = {edit.shown(s.length) for s in shapes.sides(plan.floors[0])}
    assert read == {3543, 4000}  # already saved, and to the millimeter

    page.top.done.click()
    settle(page)
    assert not page.editing and page.side.isVisible() and not page.properties.isVisible()
    kept = ctx.db.scenarios.get(scenario.id)
    assert kept is not None and kept.plan_id == plan.id
    window.show_screen("home")
    assert window.sidebar.width() == SIDE_WIDTH and window.switch.isVisible()


def test_the_way_back_survives_leaving_the_screen(
    window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    page = shown(window)
    page.edit(True)
    settle(page)
    hand = Hand(page.canvas)
    hand.click((2.7, 0))
    field(page, "Comprimento").setText("4,2")
    field(page, "Comprimento").editingFinished.emit()
    page.edit(False)
    window.show_screen("history")
    page = shown(window)
    page.edit(True)
    assert page.top.undo_button.isEnabled()
    window.undo()
    assert ctx.db.plans.list()[0].floors == draw_home().floors
    hand.key(Qt.Key.Key_Z, CTRL)
    assert ctx.db.plans.list()[0].floors == draw_home().floors  # there is nothing before that


def test_what_was_measured_goes_along_with_the_walls(
    window: MainWindow, ctx: AppContext, swept: Scenario
) -> None:
    page = shown(window)
    before = ctx.db.runs.spots("casa")
    page.edit(True)
    settle(page)
    Hand(page.canvas).click((2.7, 0))
    page.properties.fill()
    length = field(page, "Comprimento")
    length.setText("6,35")  # the living room is a meter wider
    length.editingFinished.emit()
    after = ctx.db.runs.spots("casa")
    old, new = (sorted(x for _, (x, _) in s.values()) for s in (before, after))
    assert new[-1] == pytest.approx(old[-1] + 1, abs=0.01)
    assert new[0] == pytest.approx(old[0], abs=0.4)
    window.undo()
    assert ctx.db.runs.spots("casa") == before


def test_the_panel_says_what_was_not_understood(window: MainWindow, home: Scenario) -> None:
    page = shown(window)
    page.edit(True)
    settle(page)
    Hand(page.canvas).click((2.7, 0))
    length = field(page, "Comprimento")
    length.setText("três metros")
    length.textEdited.emit(length.text())
    length.editingFinished.emit()
    assert length.property("wrong") and page.draft is not None and not page.draft.past


def test_every_tool_and_every_thing_has_its_properties(window: MainWindow, home: Scenario) -> None:
    page = shown(window)
    page.edit(True)
    draft = page.draft
    assert draft is not None
    floor = edit.with_thing(draft.floor, "fridge", (3000, 7000))
    floor = edit.with_note(floor, "Quadro", (1000, 7000))
    floor = edit.with_dimension(floor, (0, 9000), (2000, 9000))
    draft.do(edit.with_opening(floor, floor.walls[0].id, "window", 2000))
    for key, *_ in names.TOOLS:
        page.use(key)
        page.properties.fill()
        assert page.strip.buttons[key].isChecked()
    parts = [*draft.floor.openings, *draft.floor.rooms, *draft.floor.devices, *draft.floor.things,
             *draft.floor.notes, *draft.floor.dimensions, *draft.floor.walls]  # fmt: skip
    for part in parts:
        draft.choose({part.id})
        page.properties.fill()
        menu = QMenu()
        page._fill_edit_menu(menu)
        assert len(menu.actions()) > 5
    draft.everything()
    page.properties.fill()
    assert {key for key, *_ in names.MATERIALS} == {"", *MATERIALS}


def test_the_walls_in_a_table(qtbot: QtBot, window: MainWindow, home: Scenario) -> None:
    page = shown(window)
    page.edit(True)
    draft = page.draft
    assert draft is not None
    dialog = WallsDialog(page, draft)
    qtbot.addWidget(dialog)
    assert dialog.table.rowCount() == len(draft.floor.walls)
    length = dialog.table.cellWidget(0, 1)
    assert isinstance(length, LengthField)
    length.setText("3,543")
    length.editingFinished.emit()
    read = shapes.clear_length(draft.floor, draft.floor.walls[0], "inside")
    assert edit.shown(read) == 3543
    dialog.accept()


def test_floors(window: MainWindow, ctx: AppContext, swept: Scenario,
                monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    page = shown(window)
    page.edit(True)
    monkeypatch.setattr(dialogs, "ask", lambda *_, **__: 1)
    page._add_floor()
    draft = page.draft
    assert draft is not None and len(draft.plan.floors) == 2 and len(draft.floor.walls) == 4
    tabs = [b.text() for b in page.top.group.buttons()]
    assert tabs == ["Térreo", "1º andar"]
    monkeypatch.setattr(dialogs, "ask_text", lambda *_, **__: "Sótão")
    page._rename_floor(draft.floor.id)
    page.edit(False)
    settle(page)
    assert not page.canvas.map.pins  # nothing was measured up there
    page.show_floor("f1")
    settle(page)
    assert len(page.canvas.map.pins) == len(SWEEP)
    page.edit(True)
    page._drop_floor(ctx.db.plans.list()[0].floors[1].id)
    assert len(ctx.db.plans.list()[0].floors) == 1 and window.toast.isVisible()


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


def test_a_deleted_plan_comes_back_with_its_picture_and_points(
    window: MainWindow, ctx: AppContext, swept: Scenario, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    page = shown(window)
    page.edit(True)
    image = page._read_picture(photo(tmp_path / "planta.png"))
    assert image is not None
    page._put_backdrop(image)
    page.edit(False)
    before, pictures = ctx.db.plans.get("casa"), ctx.db.plans.backdrops("casa")
    monkeypatch.setattr(dialogs, "confirm", lambda *_, **__: True)
    page._delete_plan()
    assert window.toast.isVisible() and not ctx.db.plans.list()
    window.undo()
    settle(page)
    assert ctx.db.plans.get("casa") == before and ctx.db.plans.backdrops("casa") == pictures != {}
    assert page.board.isVisible() and len(page.canvas.map.pins) == len(SWEEP)


@pytest.mark.parametrize("keep", [True, False])
def test_erasing_everything_asks_about_the_plan(
    window: MainWindow, ctx: AppContext, swept: Scenario, monkeypatch: pytest.MonkeyPatch,
    keep: bool,
) -> None:  # fmt: skip
    """The person once lost hours of drawing here: the question did not even name the plan."""
    page = shown(window)
    before = ctx.db.plans.get("casa")

    def answer(*asked: object) -> bool:
        choice = asked[-1]
        assert isinstance(choice, QWidget)
        [box] = choice.findChildren(QCheckBox)
        assert box.isChecked() and "Casa" in box.text()
        box.setChecked(keep)
        return True

    monkeypatch.setattr(dialogs, "confirm_typed", answer)
    window.settings._erase()
    assert ctx.db.runs.select() == [] and ctx.db.scenarios.count() == 0 and not ctx.plan_drafts
    assert ctx.db.plans.list() == ([before] if keep else [])
    ctx.db.scenarios.add(new := make_scenario(title="Claro · Casa", medium=Medium.ANY))
    ctx.set_active(new.id)
    settle(page)
    offers = [b for b in page.welcome.findChildren(QAbstractButton) if "Usar a planta" in b.text()]
    assert len(offers) == keep
    if keep:
        offers[0].click()
        settle(page)
        assert page.board.isVisible() and page.plan is not None and page.plan.id == "casa"


# --- the picture under the drawing ----------------------------------------------------------------


def photo(path: Path, kind: str = "PNG") -> Path:
    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("#ddccbb"))
    image.setText("GPSLatitude", "-23.5")
    image.setText("Comment", "Rua das Flores, 10")
    assert image.save(str(path), kind)  # type: ignore[call-overload]
    return path


def test_a_picture_to_draw_over(
    window: MainWindow, ctx: AppContext, home: Scenario, tmp_path: Path
) -> None:
    page = shown(window)
    page.edit(True)
    image = page._read_picture(photo(tmp_path / "planta.png"))
    assert image is not None
    page._put_backdrop(image)
    kept = ctx.db.plans.backdrops("casa")["f1"]
    assert b"Flores" not in kept.image and b"GPS" not in kept.image
    # Two points of it and the real distance: the picture gets its size.
    hand = Hand(page.canvas)
    assert page.canvas.tool is page.canvas.tools["scale"]
    x, y = page.canvas.view.to_plan(QPointF(200, 300))
    a = (x / 1000, y / 1000)
    b = (a[0] + 2, a[1])
    hand.click(a)
    hand.click(b)
    hand.write("8,00")
    now = ctx.db.plans.backdrops("casa")["f1"].place
    assert now.scale == pytest.approx(kept.place.scale * 4, rel=0.02)
    page.edit(False)
    assert page.canvas.backdrop is None  # it is for drawing, and the map does not show it
    page.edit(True)
    assert page.canvas.backdrop is not None
    page._drop_backdrop()
    assert not ctx.db.plans.backdrops("casa")
    window.toast.act.click()
    assert ctx.db.plans.backdrops("casa")


def test_what_is_not_an_image_is_refused(tmp_path: Path) -> None:
    false = tmp_path / "planta.png"
    false.write_bytes(b"MZ\x90\x00 not an image")
    with pytest.raises(picture.PictureError):
        picture.read_picture(false)


def test_a_crooked_photo_is_made_straight() -> None:
    image = QImage(400, 400, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setBrush(QColor("red"))
    corners = [QPointF(100, 60), QPointF(320, 100), QPointF(300, 330), QPointF(60, 300)]
    painter.drawPolygon(corners)
    painter.end()
    shuffled = [corners[2], corners[0], corners[3], corners[1]]
    made = picture.straightened(image, picture.in_order(shuffled))
    for x, y in ((8, 8), (made.width() - 8, 8), (8, made.height() - 8)):
        assert made.pixelColor(x, y).red() > 200 and made.pixelColor(x, y).green() < 60


def test_a_pasted_picture(window: MainWindow, home: Scenario, tmp_path: Path) -> None:
    page = shown(window)
    page.edit(True)
    QGuiApplication.clipboard().setImage(QImage(str(photo(tmp_path / "x.png"))))
    assert page._paste_picture() and page.canvas.backdrop is not None


# --- the map --------------------------------------------------------------------------------------


def test_the_map_shows_what_was_measured(window: MainWindow, swept: Scenario) -> None:
    page = shown(window)
    layer = page.canvas.map
    assert len(layer.pins) == len(SWEEP) and layer.picture is not None
    assert page.side.legend.isVisible() and "dBm" in page.side.legend.ends[1]
    assert len(layer.values) == 5  # a number for each room
    pick(page, "download")
    assert all("Mbps" in p.text for p in page.canvas.map.pins)
    assert page.side.legend.ends[0].endswith("0 Mbps")
    head, rows = page.rows()
    assert len(rows) == len(SWEEP) and len(rows[0]) == len(head)
    assert "Quarto" in page.canvas.accessibleDescription()
    assert "Pior lugar" in words(page) and "já foi medida" in words(page)


@pytest.mark.parametrize("use", USES)
def test_what_each_place_is_good_for(window: MainWindow, swept: Scenario, use: str) -> None:
    page = shown(window)
    pick(page, f"use:{use}")
    assert page.canvas.map.picture is not None and len(page.side.legend.names) == 3
    assert "% da casa" in words(page)


def test_runs_that_only_say_the_room_are_on_the_map(
    window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    """What was measured from the home screen before there was a plan is not lost."""
    for bundle in measure_at(home, [(None, "quarto"), (None, "Sala"), (None, "Garagem")]):
        ctx.db.runs.add(bundle)
    page = shown(window)
    assert len([p for p in page.canvas.map.pins if not p.exact]) == 2
    assert "Garagem" in words(page)


def test_each_connection_has_its_map(window: MainWindow, ctx: AppContext, home: Scenario) -> None:
    runs = measure_at(home, SWEEP[:4])
    old = replace(runs[0].run, wifi_standard=None, wifi_freq_mhz=2437, wifi_channel=6)
    for bundle in [replace(runs[0], run=old), *runs[1:]]:
        ctx.db.runs.add(bundle)
    page = shown(window)
    combo = page.side.connection_combo
    assert combo.isEnabled() and combo.count() == 2
    assert len(page.canvas.map.pins) == 3  # of the last one measured
    other = 1 - combo.currentIndex()
    key = str(combo.itemData(combo.currentIndex()))
    combo.setCurrentIndex(other)
    combo.activated.emit(other)
    settle(page)
    assert len(page.canvas.map.pins) == 1
    page._against_connection(key)
    settle(page)
    layer = page.canvas.map
    assert layer.divided and len(layer.other_pins) == 3 and len(layer.pins) == 1
    page._compare("")
    settle(page)
    assert not page.canvas.map.divided


def test_before_and_after(window: MainWindow, ctx: AppContext, home: Scenario) -> None:
    before = measure_at(home, SWEEP, hours=72)
    after = measure_at(home, SWEEP[:5], hours=1)
    for bundle in (*before, *after):
        ctx.db.runs.add(bundle)
    page = shown(window)
    page._against_time(format_utc(datetime.now(UTC) - timedelta(hours=24)))
    settle(page)
    layer = page.canvas.map
    assert layer.divided and len(layer.other_pins) == 9 and len(layer.pins) == 5
    assert layer.sides[1] == "Depois" and not layer.values
    page.canvas.grab()
    page._show_change(True)
    settle(page)
    assert not page.canvas.map.divided and page.canvas.map.picture is not None
    assert "ficou melhor" in words(page) and "→" in words(page)
    assert "dB" in page.side.legend.ends[0]


def test_who_answers_each_place(window: MainWindow, ctx: AppContext, home: Scenario) -> None:
    for index, bundle in enumerate(measure_at(home, SWEEP)):
        assert bundle.private is not None
        address = f"02:00:00:00:00:0{index % 2 + 1}"
        ctx.db.runs.add(replace(bundle, private=replace(bundle.private, bssid=address)))
    page = shown(window)
    pick(page, "nodes")
    assert [text for _, text in page.side.legend.names] == ["Aparelho 1", "Aparelho 2"]
    assert not any("02:00" in p.tip + p.text for p in page.canvas.map.pins)


def test_a_point_marked_at_the_wrong_place(
    window: MainWindow, ctx: AppContext, swept: Scenario
) -> None:
    page = shown(window)
    hand = Hand(page.canvas)
    hand.drag([(1.2, 2.2), (4, 3), (7.0, 2.0)])
    moved = [r for r in ctx.db.runs.select() if r.spot == pytest.approx((7.0, 2.0), abs=0.02)]
    assert len(moved) == 1 and moved[0].room == "Quarto"
    window.toast.act.click()
    assert {r.spot for r in ctx.db.runs.select()} == {s for s, _ in SWEEP}


def test_measuring_at_a_spot(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    ctx.simulate = True
    ctx.sim_scale = "0.02"
    page = shown(window)
    side = page.side
    assert not side.go.isEnabled()
    hand = Hand(page.canvas)
    hand.click((7.5, 2))
    assert side.place_name.text() == "Quarto" and side.go.isEnabled()
    with qtbot.waitSignal(window.measurement_over, timeout=30_000):
        side.go.click()
        assert ctx.measuring() and side.cancel_button.isVisible()
        page.edit(True)
        assert not page.editing
        window.start_measurement("test")  # one at a time
        assert window.pages.currentWidget() is page
    settle(page)
    (run,) = ctx.db.runs.select()
    assert (run.profile, run.status, run.room) == (Profile.SWEEP, RunStatus.OK, "Quarto")
    assert run.spot == pytest.approx((7.5, 2), abs=0.05)
    assert (run.plan_id, run.floor) == ("casa", "f1")
    assert len(page.canvas.map.pins) == 1
    assert "próximo lugar" in side.place_text.text()
    assert ctx.room_of(home) == "Quarto"  # the home screen follows
    # A click on the dot is the same spot again, and there it can be thrown away.
    page.canvas.set_here(None)
    hand.click((7.55, 2.05))
    assert side.see_link.isVisible() and side.go.text().strip() == "Medir de novo"
    menu = QMenu()
    page._fill_place_menu(menu)
    next(a for a in menu.actions() if a.text() == "Apagar este ponto").trigger()
    settle(page)
    assert not page.canvas.map.pins and window.toast.isVisible()
    window.toast.act.click()
    settle(page)
    assert len(page.canvas.map.pins) == 1


def test_the_guided_walk(qtbot: QtBot, window: MainWindow, ctx: AppContext, home: Scenario) -> None:
    ctx.simulate = True
    ctx.sim_scale = "0.02"
    page = shown(window)
    page.side.walk_button.click()
    settle(page)
    assert page.walk is not None
    stops = len(page.walk)
    assert stops >= 5 and page.side.place_name.text().startswith(f"1 de {stops}")
    assert page.canvas.here == page.canvas.map.stops[0]
    with qtbot.waitSignal(window.measurement_over, timeout=30_000):
        page.measure()
    settle(page)
    assert page.side.place_name.text().startswith(f"2 de {stops}")
    assert len(page.canvas.map.pins) == 1 and len(page.canvas.map.stops) == stops - 1
    for _ in range(stops - 1):
        page.side.skip_link.click()
    settle(page)
    assert page.walk is None and page.side.walk_button.isVisible()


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


def test_the_map_is_only_measured_by_wifi(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, home: Scenario,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    from ispbench.netinfo import NetContext

    cable = NetContext(os="x", interface="eth0", iface_kind=Medium.ETHERNET)
    wifi = NetContext(os="x", interface="wlan0", iface_kind=Medium.WIFI)

    def plugged(*now: NetContext) -> None:
        ctx.connected._reader = lambda: list(now)
        with qtbot.waitSignal(ctx.connected.looked):
            page._look_at_connections()

    page = shown(window)
    asked: list[list[str]] = []
    monkeypatch.setattr(page.measuring, "start", asked.append)
    qtbot.waitUntil(lambda: not ctx.connected._busy)
    plugged(cable)
    assert "não está no Wi-Fi" in page.side.place_text.text()  # before walking to the place
    Hand(page.canvas).click((2, 2))
    assert "não está no Wi-Fi" in page.side.place_text.text() and not page.side.go.isEnabled()
    page.measure()
    assert not asked
    plugged(cable, wifi)  # with both on, by the one that walks around
    assert page.side.go.isEnabled() and "não está" not in page.side.place_text.text()
    page.measure()
    assert asked[0][asked[0].index("--via") + 1] == "wifi"


def test_what_was_measured_by_the_cable_is_not_on_the_map(
    window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    """The cable is plugged in the bedroom, and that says nothing of the Wi-Fi of the bedroom."""
    first, second, other = measure_at(home, [(None, "Quarto"), ((8.4, 2.9), "Quarto"), SWEEP[0]])
    for bundle in (first, second):
        ctx.db.runs.add(by_cable(bundle))
    page = shown(window)
    assert not page.canvas.map.pins and page.canvas.map.picture is None
    assert page.side.connection_combo.count() == 0
    assert "2 medições por cabo ficaram de fora" in words(page)
    ctx.db.runs.add(other)
    page._load_map()
    settle(page)
    assert len(page.canvas.map.pins) == 1 and page.side.connection_combo.count() == 1
    page.show_mode("sim")
    settle(page)
    assert [i.run.id for p in page.desk.found for i in p.items] == [other.run.id]


# --- what the person prefers ----------------------------------------------------------------------


def test_what_appears_is_remembered(window: MainWindow, ctx: AppContext, swept: Scenario) -> None:
    page = shown(window)
    page._set_showing(showing.level("clean", size=1.25))
    page.edit(True)
    assert showing.MEASURES in page.canvas.showing  # the plan has its own choices
    page._key("step", 10)
    kept = config_module.load()
    assert showing.read(kept.map_show) == showing.level("clean", size=1.25)
    assert (kept.plan_step, kept.plan_magnet, kept.plan_show) == (10, True, "")
    page.edit(False)
    assert not page.canvas.showing.on & showing.TEXTS


def test_f11_leaves_only_the_drawing(window: MainWindow, home: Scenario) -> None:
    shown(window)
    window.toggle_full()
    assert window.isFullScreen() and not window.sidebar.isVisible()
    window.show_screen("home")
    assert window.sidebar.isVisible()
    window.toggle_full()
    assert not window.isFullScreen()


def test_the_menu_of_a_floor_and_of_the_home(window: MainWindow, home: Scenario) -> None:
    page = shown(window)
    page._fill_menu()
    assert page.menu.actions()
    page.edit(True)
    page._fill_menu()
    assert any("tabela" in a.text() for a in page.menu.actions())
    assert page.mapToGlobal(QPoint(0, 0)) is not None


# --- how it looks ---------------------------------------------------------------------------------


@pytest.mark.parametrize("dark", [False, True])
def test_the_scale_only_gets_lighter(dark: bool) -> None:
    light = [colors.to_oklab(color)[0] for color in colors.ramp(dark=dark)]
    assert len(light) == colors.STEPS
    assert all(b > a for a, b in itertools.pairwise(light))


def test_the_words_on_the_map_have_no_holes(qtbot: QtBot) -> None:
    """The strokes of an "E" overlap in this font, and where they did the letter was cut."""
    family = fonts.load()
    assert family is not None
    picture_ = QImage(260, 260, QImage.Format.Format_RGB32)
    picture_.fill(QColor(LIGHT.surface))
    painter = QPainter(picture_)
    label = labels.Label(0, (labels.Line("E", 200, 700),), [], at=QPointF(130, 130))
    labels.paint(painter, label, QFont(family), scale=1.0, ink=LIGHT.text, muted=LIGHT.text,
                 behind=LIGHT.surface)  # fmt: skip
    painter.end()
    ink = QColor(LIGHT.text)
    rows = [[picture_.pixelColor(x, y) == ink for x in range(260)] for y in range(260)]
    left = min(x for row in rows for x, on in enumerate(row) if on)
    for x in range(left + 3, left + 26):  # the upright of the letter, from side to side
        column = [row[x] for row in rows]
        first, last = column.index(True), 259 - column[::-1].index(True)
        assert last - first > 120 and all(column[first : last + 1]), x - left


# --- the channels and the devices of the home -----------------------------------------------------


def test_the_channels_around_and_the_walk(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    ctx.simulate = True
    page = shown(window)
    dialog = AirDialog(ctx, page)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.again.isEnabled(), timeout=20_000)
    charts = dialog.findChildren(ChannelChart)
    assert len(charts) == 2 and not dialog.grab().isNull()
    text = " ".join(w.text() for w in dialog.findChildren(QLabel))
    assert "Vale trocar o canal 36 pelo 149" in text and "Vale trocar o canal 6 pelo 11" in text
    dialog.walk_button.click()
    qtbot.waitUntil(lambda: "aparelho 1" in dialog.now.text(), timeout=20_000)
    for stopped in (1240.0, 85.0):
        dialog._walked({"event": "roam", "before": 1, "after": 2, "stopped_ms": stopped})
    dialog._walked({"event": "row", "node": 2, "signal": -75, "ms": None, "stuck": True})
    assert dialog.findChild(QLabel, "stuck") is not None
    dialog.walk_button.click()
    qtbot.waitUntil(lambda: "2 trocas" in dialog.now.text(), timeout=20_000)
    assert "trava ou cai" in dialog.now.text()
    dialog.accept()
    assert not dialog.scan.running and not dialog.walk.running


def test_a_color_stays_on_its_side_of_the_wall() -> None:
    """A room where nothing is known shows nothing, up to the wall it shares with a known one."""
    floor = edit.with_walls(make_plan().floors[0], edit.rectangle((0, 0), (4000, 6000)))
    floor = edit.with_walls(floor, [(0, 3000), (4000, 3000)])
    ground = Ground.of(make_plan(floor, material="metal"))
    assert ground is not None
    painted = heat(ground, [Sample((1.0, 1.0), 1.0)])
    made = heat_picture(painted, painted.values, colors.ramp(dark=False))
    image, area = made.image, made.area

    def alpha(x: float, y: float) -> int:
        column = (x - area.left()) / area.width() * image.width()
        line = (y - area.top()) / area.height() * image.height()
        return image.pixelColor(int(column), int(line)).alpha()

    assert alpha(1000, 2900) > 200
    # Less than a cell goes past the middle of the wall, and the wall hides nearly all of it.
    assert max(alpha(x, 3080) for x in (300, 1000, 2000)) < 60
    assert max(alpha(x, y) for x in (300, 1000, 2000) for y in (3150, 3300, 4000)) < 8


def test_a_name_beside_a_point_in_a_narrow_room(qapp: QApplication) -> None:
    """There is one column where it fits, the one in the middle: it is among the places tried."""
    font = QFont(fonts.load(), 10)
    size = labels.size_of((labels.Line("Banheiro", 13, 650),), font, 1.0)
    view = View(0, 0, 0.05)
    wide = round((size[0] + 14) / view.scale) + 150
    floor = edit.with_walls(make_plan().floors[0], edit.rectangle((0, 0), (wide, 2600)))
    floor = replace(floor, rooms=(Room("r1", "Banheiro", (wide // 2, 1300), (wide // 2, 1300)),))
    point = view.to_screen((wide / 2, 1100))
    words = drawing.floor_labels(view, floor, showing.level("usual"), font)
    labels.arrange(words, font, scale=1.0, room=QRectF(-50, -50, 400, 400),
                   taken=[QRectF(point.x() - 9, point.y() - 9, 18, 18)])  # fmt: skip
    (name,) = [w for w in words if w.kind == labels.NAME]
    assert name.at is not None and name.lines[0].text == "Banheiro"


def test_a_room_full_of_points_still_says_its_name(qapp: QApplication) -> None:
    font = QFont(fonts.load(), 10)
    view = View(0, 0, 0.03)
    floor = edit.with_walls(make_plan().floors[0], edit.rectangle((0, 0), (3600, 1800)))
    floor = replace(floor, rooms=(Room("r1", "Banheiro", (1800, 900), (1800, 900)),))
    points = [view.to_screen((x, y)) for x in range(300, 3500, 500) for y in (300, 900)]
    dots = [QRectF(p.x() - 7, p.y() - 7, 14, 14) for p in points]
    window = QRectF(-50, -50, 400, 400)
    for given, there in (({"taken": dots}, False), ({"dots": dots}, True)):
        words = drawing.floor_labels(view, floor, showing.level("usual"), font)
        left_out = labels.arrange(words, font, scale=1.0, room=window, **given)
        (name,) = [w for w in words if w.kind == labels.NAME]
        assert (name.at is not None) is there and (labels.NAME in left_out) is not there
    assert sum(name.box.intersects(dot) for dot in dots) <= 5  # of one of the rows only


# --- how the Wi-Fi would be -----------------------------------------------------------------------


def test_the_simulation_before_and_after_measuring(
    window: MainWindow, home: Scenario, ctx: AppContext
) -> None:
    page = shown(window)
    page.show_mode("sim")
    settle(page)
    assert page.side.isHidden() and page.sim.isVisible() and page.strip.isHidden()
    assert "Nada foi medido" in said(page.sim) and "% da casa" in page.sim.good.text()
    assert not page.canvas.map.pins and page.canvas.map.picture is not None
    assert page.canvas.map.line is not None and not page.canvas.map.line.isEmpty()
    assert [(g.at, g.chosen) for g in page.canvas.map.ghosts] == [((1.0, 0.7), True)]
    for bundle in measure_at(home, SWEEP):
        ctx.db.runs.add(bundle)
    page.refresh()
    settle(page)
    assert "Testada neles mesmos" in said(page.sim)
    assert page.desk.band == "6"  # the one the home was measured in
    page.sim.band.buttons["2.4"].click()
    settle(page)
    assert "Tirada dos" in said(page.sim) and "lenta" in page.sim.band_words.text()
    page.refresh()
    settle(page)
    assert page.desk.band == "2.4"  # who chose, chose
    page.show_mode("map")
    settle(page)
    assert page.canvas.map.pins and not page.canvas.map.ghosts and page.sim.isHidden()


def test_trying_the_router_in_another_place(
    window: MainWindow, home: Scenario, ctx: AppContext
) -> None:
    for bundle in measure_at(home, SWEEP):
        ctx.db.runs.add(bundle)
    page = shown(window)
    page.show_mode("sim")
    settle(page)
    before = page.sim.good.text()
    assert page.sim.kept.isHidden()
    hand = Hand(page.canvas)
    hand.drag([(1.0, 0.7), (4.0, 3.0), (6.2, 4.6)])
    settle(page)
    assert page.desk.sources[0].at == pytest.approx((6.2, 4.6), abs=0.06)
    assert page.sim.good.text() != before
    assert page.sim.against.isVisible() and before.split("%")[0] in page.sim.against.text()
    assert router_at(ctx) == (1000, 700)  # only tried
    here = page.desk.sources[0].at
    hand.key(Qt.Key.Key_Left)
    assert page.desk.sources[0].at == (round(here[0] - 0.25, 2), here[1])  # without a mouse too
    hand.click((3.0, 2.0))
    assert page.desk.sources[0].at == pytest.approx((3.0, 2.0), abs=0.06)
    page.show_mode("map")
    page.show_mode("sim")
    assert page.desk.sources[0].at == pytest.approx((3.0, 2.0), abs=0.06)  # still in hand
    page.sim.back_button.click()
    assert page.desk.sources[0].at == (1.0, 0.7) and not page.desk.moved


def router_at(ctx: AppContext) -> tuple[int, int]:
    return ctx.db.plans.list()[0].floors[0].routers[0].at


def test_what_was_tried_goes_to_the_plan_and_comes_back(
    window: MainWindow, home: Scenario, ctx: AppContext
) -> None:
    del home
    page = shown(window)
    page.show_mode("sim")
    page.sim.more.click()
    assert page.desk.adding and not page.sim.more.isEnabled()  # its place is being looked for
    settle(page)
    assert len(page.desk.sources) == 2 and page.sim.layer.findData("nodes") > 0
    page.sim.layer.setCurrentIndex(2)
    page.sim.layer.activated.emit(2)
    settle(page)
    assert [name for _, name in page.sim.legend.names] == ["Roteador", "Aparelho 2"]
    assert page.canvas.map.line is None
    page.desk.move(page.desk.sources[0].id, (4.0, 3.0))
    page.sim.keep_button.click()
    kinds = [d.kind for d in ctx.db.plans.list()[0].floors[0].devices]
    assert router_at(ctx) == (4000, 3000) and kinds == ["router", "repeater"]
    settle(page)
    assert page.sim.kept.isHidden() and not page.desk.moved
    assert not any(d.before or d.since for d in ctx.db.plans.list()[0].floors[0].devices)
    window.toast.act.click()
    assert router_at(ctx) == (1000, 700)
    assert len(ctx.db.plans.list()[0].floors[0].devices) == 1


def test_a_plan_without_a_router_gets_one_to_try(
    window: MainWindow, home: Scenario, ctx: AppContext
) -> None:
    del home
    plan = ctx.db.plans.list()[0]
    ctx.db.plans.save(plan.with_floor(replace(plan.floors[0], devices=())))
    page = shown(window)
    page.show_mode("sim")
    settle(page)
    assert "não tem roteador" in said(page.sim) and page.sim.keep_button.isVisible()
    assert page.sim.moved_button.isHidden()  # it did not move: nobody had said where it is
    page.sim.keep_button.click()
    assert len(ctx.db.plans.list()[0].floors[0].routers) == 1


def test_the_best_place_is_on_the_map_and_one_click_away(
    window: MainWindow, home: Scenario, ctx: AppContext
) -> None:
    for bundle in measure_at(home, SWEEP):
        ctx.db.runs.add(bundle)
    page = shown(window)
    page.show_mode("sim")
    settle(page)
    advice = page.desk.advice
    assert advice is not None and advice.ideal is not None and advice.ideal.worth_it
    ideal = advice.ideal
    assert page.canvas.map.target == ideal.at and page.canvas.map.zone is not None
    assert "sinal bom" in page.sim.ideal_text.text() and "ganho" in page.sim.ideal_margin.text()
    page.grab()
    page.sim.best.click()
    assert page.desk.advice is None and "Procurando" in page.sim.ideal_text.text()
    settle(page)
    assert page.desk.sources[0].at == ideal.at
    assert page.canvas.map.target is None and page.sim.best.isHidden()
    assert "melhores lugares" in page.sim.ideal_text.text()
    page.desk.show(layer="holds")
    settle(page)
    assert "ferragem" in page.sim.legend_text.text() and page.canvas.map.target is None
    page.grab()
    spot = advice.spot
    if spot is not None:
        page.desk.back()
        settle(page)
        page.sim.spot.click()
        assert page.mode == "map" and page.canvas.here == spot[0]


def test_the_router_was_really_taken_somewhere_else(
    window: MainWindow, home: Scenario, ctx: AppContext
) -> None:
    """What was measured before is of the old place; the map waits for something new."""
    for bundle in measure_at(home, SWEEP):
        ctx.db.runs.add(bundle)
    page = shown(window)
    page.show_mode("sim")
    settle(page)
    page.desk.move("d1", (8.4, 6.6))
    page.sim.moved_button.click()
    router = ctx.db.plans.list()[0].floors[0].routers[0]
    assert router.at == (8400, 6600) and [s.at for s in router.before] == [(1000, 700)]
    (event,) = ctx.db.milestones.list()
    assert event.title == "Roteador em outro lugar" and event.scenario_id == home.id
    page.show_mode("map")
    settle(page)
    assert len(page.found) == len(SWEEP) and "meça de novo" in words(page)
    for bundle in measure_at(home, SWEEP[:2], hours=-0.01):
        ctx.db.runs.add(bundle)
    page.refresh()
    settle(page)
    assert len(page.found) == 2 and f"{len(SWEEP)} medições de antes" in words(page)
    window.toast.act.click()
    assert router_at(ctx) == (1000, 700) and not ctx.db.milestones.list()


def test_the_tape_beside_the_marker(window: MainWindow, home: Scenario) -> None:
    """Level and upright, to the face of the nearest wall."""
    del home
    page = shown(window)
    floor = page.canvas.floor
    ends = shapes.to_walls(floor, (1200, 900))
    far = sorted(round(math.dist((1200, 900), e)) for e in ends)
    thick = floor.walls[0].thick / 2
    assert far == [900 - thick, 1200 - thick]
    assert shapes.to_walls(floor, (-5000, 0)) == []
    page.canvas.set_here((1.2, 0.9))
    hand = Hand(page.canvas)
    hand.key(Qt.Key.Key_Right, SHIFT)
    assert page.canvas.here == (1.25, 0.9)
