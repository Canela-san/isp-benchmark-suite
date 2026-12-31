"""The room is a detail of each measurement: said before, corrected after, compared later."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel
from pytestqt.qtbot import QtBot

from ispbench.domain import Medium, Scenario
from ispbench.gui import rooms
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages import history as history_module
from ispbench.gui.pages.campaign_editor import CampaignEditor
from ispbench.gui.pages.home import WHOLE_HOME
from ispbench.gui.pages.scenario_editor import ScenarioEditor, duplicate
from ispbench.gui.rooms import RoomCombo, RoomDialog
from ispbench.gui.widgets import ChoiceTile
from ispbench.services import connections, measured
from tests.factories import make_scenario
from tests.gui.conftest import settle
from tests.homes import by_cable, measure_at

pytestmark = pytest.mark.gui


@pytest.fixture
def home(ctx: AppContext) -> Scenario:
    scenario = make_scenario(title="Claro · Casa", medium=Medium.ANY)
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    places = [(None, "Quarto"), (None, "Sala"), (None, None), (None, "Escritório")]
    for bundle in measure_at(scenario, places):  # type: ignore[arg-type]
        ctx.db.runs.add(bundle)
    return scenario


def pick(combo: RoomCombo, text: str) -> None:
    index = combo.findText(text)
    assert index >= 0, [combo.itemText(i) for i in range(combo.count())]
    combo.setCurrentIndex(index)
    combo.activated.emit(index)


def test_the_room_of_the_next_test(
    home: Scenario, window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[object] = []
    monkeypatch.setattr(window.measuring, "start", lambda *_, **how: asked.append(how["room"]))
    combo = window.home.where
    assert combo.room == "Escritório"  # where the last one was
    window.start_measurement("test")
    pick(window.home.where, "Sala")
    window.start_measurement("test")
    monkeypatch.setattr(rooms, "ask_room", lambda *_, **__: (True, "Varanda"))
    pick(window.home.where, "Outro cômodo…")
    assert window.home.where.currentText() == "Varanda"
    window.start_measurement("test")
    monkeypatch.setattr(rooms, "ask_room", lambda *_, **__: (False, None))
    pick(window.home.where, "Outro cômodo…")
    assert window.home.where.currentText() == "Varanda"  # gave up: nothing changes
    pick(window.home.where, "Sem dizer o cômodo")
    window.start_measurement("test")
    assert asked == ["Escritório", "Sala", "Varanda", None]


def test_each_room_on_the_home_screen(home: Scenario, window: MainWindow) -> None:
    page = window.home

    def tiles() -> dict[str, bool]:
        QApplication.processEvents()
        found = page.widget().findChildren(ChoiceTile)
        return {t.accessibleName().split(".")[0]: t.isChecked() for t in found if t.isVisible()}

    # The fastest first, and the one of the last test is what the rest of the screen is about.
    assert tiles() == {"Casa toda": False, "Sala": False, "Quarto": False, "Escritório": True}
    assert list(tiles())[1] == "Sala"
    page._choose_room(home.id, WHOLE_HOME)
    assert tiles()["Casa toda"]
    page._choose_room(home.id, "Quarto")
    assert tiles()["Quarto"] and not tiles()["Casa toda"]


def test_the_cable_has_no_rooms_on_the_home_screen(
    window: MainWindow, ctx: AppContext, home: Scenario
) -> None:
    for bundle in measure_at(home, [(None, "Quarto"), (None, "Sala")], hours=0.5):
        ctx.db.runs.add(by_cable(bundle))
    page = window.home
    page.refresh()
    words = {w.text() for w in page.widget().findChildren(QLabel)}
    assert "Por conexão" in words and "Por cômodo" not in words
    wifi = next(c.key for c in connections(measured(ctx.db)) if c.key.startswith("wifi"))
    page._choose(home.id, wifi)
    assert "Por cômodo" in {w.text() for w in page.widget().findChildren(QLabel)}


def test_the_room_of_several_at_once(
    home: Scenario, window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.show_screen("history")
    history = window.history
    before = {r.id: r.room for r in ctx.db.runs.select()}
    ids = list(before)[:3]
    history.pick(ids)
    monkeypatch.setattr(history_module, "ask_room", lambda *_, **__: (True, "Cozinha"))
    history.tools["room"].click()
    assert {ctx.db.runs.get(i).room for i in ids} == {"Cozinha"}  # type: ignore[union-attr]
    assert "Cozinha" in window.toast.text.text()
    window.toast.act.click()
    assert {r.id: r.room for r in ctx.db.runs.select()} == before


def test_the_wrong_room_is_corrected_on_the_result(
    home: Scenario, window: MainWindow, ctx: AppContext
) -> None:
    last = ctx.db.runs.select(limit=1)[0]
    window.open_run(last.id, "result")
    page = window.run_page
    page.notes_edit.setPlainText("ainda escrevendo")
    assert page.room.currentText() == "Escritório"
    pick(page.room, "Sala")
    saved = ctx.db.runs.get(last.id)
    assert saved is not None and saved.room == "Sala"
    assert page.room.currentText() == "Sala"
    assert page.notes_edit.toPlainText() == "ainda escrevendo"
    assert ctx.room_of(home) == "Sala"


def test_two_rooms_side_by_side(home: Scenario, window: MainWindow) -> None:
    window.home.compare_rooms.emit(home.id, "Sala", "Quarto")
    page = window.compare
    assert window.pages.currentWidget() is page
    found = settle(window).answer
    assert found is not None and [s.name for s in found.sides] == ["Sala", "Quarto"]
    wanted = found.board.filter("scenario")
    assert wanted is not None and wanted.values == (home.id,)


def test_only_the_cable_has_no_rooms_to_compare(window: MainWindow, ctx: AppContext) -> None:
    scenario = make_scenario(title="Claro · Casa", medium=Medium.ANY)
    ctx.db.scenarios.add(scenario)
    for bundle in measure_at(scenario, [(None, "Quarto"), (None, "Sala")]):
        ctx.db.runs.add(by_cable(bundle))
    window.show_screen("compare")
    page = settle(window)
    for board in ("home", "free"):
        page.open_ready(board)
        settle(window)
        page.change(split="room")
        settle(window)
        said = " ".join(w.text() for w in page.findChildren(QLabel) if w.isVisible())
        assert "2 medições por cabo, que é igual na casa toda" in said, board


def test_a_campaign_stays_in_a_room(
    home: Scenario, qtbot: QtBot, window: MainWindow, ctx: AppContext
) -> None:
    editor = CampaignEditor(ctx, window)
    qtbot.addWidget(editor)
    assert editor.room.currentText() == "Escritório"
    pick(editor.room, "Sala")
    assert editor.room.room == "Sala"


def test_asking_for_a_room(qtbot: QtBot, window: MainWindow) -> None:
    dialog = RoomDialog(window, "Onde?", ["Quarto", "Garagem"], can_clear=True)
    qtbot.addWidget(dialog)
    assert not dialog.accept_button.isEnabled()
    dialog.name.setText("  quarto ")
    dialog.accept_button.click()
    assert dialog.room == "Quarto"  # the one already there
    dialog = RoomDialog(window, "Onde?", [])
    qtbot.addWidget(dialog)
    dialog.name.setText("Sótão  novo")
    dialog.accept_button.click()
    assert dialog.room == "Sótão novo"


def test_a_copy_for_another_home_has_no_plan(
    qtbot: QtBot, window: MainWindow, ctx: AppContext
) -> None:
    mine = make_scenario(title="Claro · Casa", location_label="Casa", plan_id="casa")
    for place, plan in (("Casa", "casa"), ("Casa do João", None)):
        editor = ScenarioEditor(ctx.tokens, window, duplicate(mine), copied=True)
        qtbot.addWidget(editor)
        editor.location.setText(place)
        editor._accept()
        assert editor.result_scenario is not None
        assert editor.result_scenario.plan_id == plan
