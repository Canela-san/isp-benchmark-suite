"""What makes the app pleasant (docs/plano/13): going anywhere with Ctrl+K, taking anything back
with Ctrl+Z, stars and labels, columns at choice, a longer history, and trying it with made-up
data."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench.config import Config
from ispbench.domain import Scenario
from ispbench.domain.clock import utc_now
from ispbench.domain.models import Arranged
from ispbench.gui import motion
from ispbench.gui.context import AppContext
from ispbench.gui.finder import Place, found
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.history import KEYS, RUN_ROLE, SETS, STAR, HistoryPage
from ispbench.gui.theme import LIGHT
from ispbench.gui.widgets import LeaderTile
from tests.gui.conftest import settle


@pytest.fixture
def history(two_scenarios: tuple[Scenario, Scenario], window: MainWindow) -> HistoryPage:
    window.show_screen("history")
    return window.history


def undo(qtbot: QtBot, window: MainWindow) -> None:
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    qtbot.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)


def ids(history: HistoryPage) -> list[str]:
    rows = range(history.model.rowCount())
    return [str(history.model.index(r, 0).data(RUN_ROLE)) for r in rows]


# --- stars and labels -----------------------------------------------------------------------------


def test_a_star_is_a_click_away(ctx: AppContext, window: MainWindow, history: HistoryPage) -> None:
    first, second, *_ = ids(history)
    index = next(
        history.model.index(r, STAR)
        for r in range(history.model.rowCount())
        if history.model.index(r, STAR).data(RUN_ROLE) == first
    )
    history.table.clicked.emit(index)
    assert [r.id for r in ctx.db.runs.select() if r.starred] == [first]
    history.pick([first, second])
    history.star_selected()  # one of them is not yet: both are now
    assert {r.id for r in ctx.db.runs.select() if r.starred} == {first, second}
    history.state_filter.setCurrentIndex(history.state_filter.findData("starred"))
    assert set(ids(history)) == {first, second}
    window.undo()
    assert not any(r.starred for r in ctx.db.runs.select() if r.id == second)


def test_labels_on_several_runs_at_once(
    ctx: AppContext, window: MainWindow, history: HistoryPage
) -> None:
    first, second, third, *_ = ids(history)
    ctx.db.runs.set_tags({first: ["chuva"]})
    ctx.data_changed.emit()
    history.pick([first, second])
    popup = history.tags_of_selected()
    assert popup is not None
    assert popup.boxes["chuva"].checkState() is Qt.CheckState.PartiallyChecked
    popup.boxes["chuva"].click()
    popup.new.setText("  dia de   festa ")
    popup.new.returnPressed.emit()
    popup.new.setText("CHUVA")  # the same one, however it is typed
    popup.new.returnPressed.emit()
    popup.close()

    def tags() -> dict[str, tuple[str, ...]]:
        return {r.id: r.tags for r in ctx.db.runs.select() if r.tags}

    assert tags() == {first: ("chuva", "dia de festa"), second: ("chuva", "dia de festa")}
    assert set(ctx.db.runs.tags()) == {"chuva", "dia de festa"} and third not in tags()
    history.tag_filter.setCurrentIndex(history.tag_filter.findData("chuva"))
    assert set(ids(history)) == {first, second}
    window.undo()
    window.undo()
    assert tags() == {first: ("chuva",)}  # as it was, not without any


def test_the_star_and_the_labels_of_a_result(ctx: AppContext, window: MainWindow,
                                             history: HistoryPage) -> None:  # fmt: skip
    run_id = ids(history)[0]
    window.open_run(run_id)
    page = window.run_page
    page.star.click()
    assert page.star.accessibleName() == "Tirar das favoritas"
    page.tags.put("chuva", on=True)
    run = ctx.db.runs.get(run_id)
    assert run is not None and run.starred and run.tags == ("chuva",)
    window.undo()
    run = ctx.db.runs.get(run_id)
    assert run is not None and run.tags == () and page.tags.tags == []


# --- taking back ----------------------------------------------------------------------------------


def test_ctrl_z_takes_back_from_any_screen(
    qtbot: QtBot, ctx: AppContext, window: MainWindow, history: HistoryPage
) -> None:
    history.pick(ids(history)[:3])
    history.discard_selected()
    assert ctx.db.runs.trash_count() == 3
    window.show_screen("home")
    undo(qtbot, window)
    assert ctx.db.runs.trash_count() == 0
    assert window.toast.text.text().startswith("Desfeito: 3 medições foram para a lixeira")
    undo(qtbot, window)
    assert window.toast.text.text() == "Não há nada para desfazer"


def test_the_analysis_has_its_own_steps_first(six_weeks: AppContext, window: MainWindow) -> None:
    window.show_screen("compare")
    page = settle(window)
    before = page.board
    page.open_ready("isps")
    settle(window)
    page.change(columns=1)
    page.change(columns=3)
    window.undo()
    window.undo()
    settle(window)
    assert before is not None and page.board is not None
    assert page.board.columns == before.columns


# --- the columns ----------------------------------------------------------------------------------


def test_the_columns_are_the_persons(
    ctx: AppContext, window: MainWindow, history: HistoryPage
) -> None:
    usual = history.table.order()
    assert "scenario" in usual and "signal" not in usual and "tags" not in usual
    popup = history.pick_columns()
    popup.sets.buttons["wifi"].click()
    assert history.table.order() == SETS[1][2] == ctx.config.history_columns
    popup.boxes["jitter"].click()
    assert "jitter" in history.table.order()
    popup.boxes["upload" if "upload" in popup.boxes else "up"].click()
    assert "up" not in history.table.order()
    popup.close()
    header = history.table.horizontalHeader()
    header.moveSection(header.visualIndex(KEYS.index("down")), 1)
    assert ctx.config.history_columns[0] == "down" == config_module.load().history_columns[0]
    ctx.data_changed.emit()  # filled again, the order stays
    assert history.table.order()[0] == "down"
    popup = history.pick_columns()
    popup.sets.buttons[""].click()
    popup.close()
    assert history.table.order() == usual and ctx.config.history_columns == ()


def test_the_same_width_shows_the_same_columns(window: MainWindow, history: HistoryPage) -> None:
    """Whatever was on the screen before: a column must not come and go each time it is filled."""
    seen = set()
    for width in range(1300, 970, -6):
        window.resize(width, 760)
        QApplication.processEvents()
        first = history.table.order()
        history.table.fit_columns()
        assert history.table.order() == first, width
        seen.add(first)
    assert len(seen) > 2  # it did hide some on the way


def test_every_column_has_something_to_say(six_weeks: AppContext, window: MainWindow) -> None:
    window.show_screen("history")
    history = window.history
    history._keep_columns(SETS[2][2])
    silent = {"rate"}  # the example does not say it
    model = history.model
    for column, key in enumerate(KEYS):
        texts = {model.index(r, column).data() for r in range(model.rowCount())}
        if key not in {"pick", "star", *silent}:
            assert texts - {"", "—"}, key


def test_the_filters_of_the_analysis_serve_here(six_weeks: AppContext, window: MainWindow) -> None:
    now = utc_now()
    data = {"filters": [{"field": "room", "values": ["Sala"]}]}
    six_weeks.db.filters.save(
        Arranged(id="f", name="Só a sala", data=data, created_at=now, updated_at=now)
    )
    window.show_screen("history")
    history = window.history
    everything = history.model.rowCount()
    history.saved_filter.setCurrentIndex(history.saved_filter.findData("f"))
    assert 0 < history.model.rowCount() < everything
    rooms = {r.room for i in ids(history) if (r := six_weeks.db.runs.get(i))}
    assert rooms == {"Sala"} and history.more.text().endswith("(1)")


# --- going anywhere -------------------------------------------------------------------------------


def test_what_is_found_first() -> None:
    def place(name: str, group: str, words: str = "", *, usual: bool = False) -> Place:
        return Place(name, group, lambda: None, words=words, usual=usual)

    places = [place("Testar agora", "Fazer", "velocidade", usual=True), place("Mapa", "Telas"),
              place("Histórico", "Telas"), place("O mapa da casa", "Telas"),
              *(place(f"Medição {n}", "Medições") for n in range(20))]  # fmt: skip
    assert [p.name for p in found(places, "  ")] == ["Testar agora"]
    assert [p.name for p in found(places, "MAPA")] == ["Mapa", "O mapa da casa"]
    assert [p.name for p in found(places, "historico")] == ["Histórico"]
    assert [p.name for p in found(places, "velocidade agora")] == ["Testar agora"]
    assert len(found(places, "medicao")) == 6 and not found(places, "xyz")


def test_ctrl_k_goes_anywhere(qtbot: QtBot, six_weeks: AppContext, window: MainWindow) -> None:
    def go(text: str) -> None:
        window.activateWindow()
        qtbot.waitUntil(window.isActiveWindow)
        qtbot.keyClick(window, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        finder = QApplication.activePopupWidget()
        assert finder is not None
        field = finder.findChild(QLineEdit)
        assert field is not None
        field.setText(text)
        qtbot.keyClick(field, Qt.Key.Key_Return)

    go("quedas")
    assert window.pages.currentWidget() is window.outages
    go("comodos")
    assert window.pages.currentWidget() is window.compare
    assert settle(window).tabs.key == "home"
    go("operadora b")
    active = six_weeks.active_scenario()
    assert active is not None and active.title.startswith("Operadora B")
    go("jitter")
    page = settle(window)
    assert page.cards[0].title.text() == "Jitter ao longo do dia"
    go("cozinha")
    assert window.pages.currentWidget() is window.history
    assert window.history.search.text() == "Cozinha"


# --- a longer history -----------------------------------------------------------------------------


def test_the_chart_of_the_home_goes_back_a_year(six_weeks: AppContext, window: MainWindow) -> None:
    newest = six_weeks.db.runs.select(limit=1)[0]
    six_weeks.set_active(newest.scenario_id)
    window.show_screen("home")
    chart = window.home.chart
    assert chart.title.text() == "Download, 7 dias"
    week = len(chart.chart.series[0].points)
    chart.period.buttons["365"].click()
    window.home.chart._pick().pick("latency_ms")
    chart = window.home.chart
    assert chart.title.text() == "Latência, 1 ano" and chart.chart.unit == "ms"
    days = {round(x // 86_400) for x, _ in chart.chart.series[0].points}
    assert week > 7 and len(days) == len(chart.chart.series[0].points) > 15  # one a day
    assert (six_weeks.config.home_days, six_weeks.config.home_metric) == (365, "latency_ms")
    window.home.refresh()
    assert window.home.chart.title.text() == "Latência, 1 ano"


# --- movement -------------------------------------------------------------------------------------


def test_one_screen_fades_into_the_other(
    qtbot: QtBot, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(motion, "moves", lambda: True)
    window.show_screen("tools")
    window.show_screen("settings")  # faster than the first one takes
    assert window.pages.currentWidget() is window.settings  # there from the first moment

    def over() -> bool:
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return not window.pages.findChildren(motion._Veil)

    qtbot.waitUntil(over, timeout=2000)
    assert motion.FADE_MS <= 200


# --- made-up data ---------------------------------------------------------------------------------


def test_the_example_does_not_touch_what_is_the_persons(
    qtbot: QtBot, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], tmp_path: Path
) -> None:
    mine = Config(onboarded=True, active_scenario=two_scenarios[0].id, theme="light")
    config_module.save(mine)
    example = AppContext.of_example(LIGHT, mine)
    window = MainWindow(example)
    qtbot.addWidget(window)
    try:
        assert example.db.runs.count() > 900 and ctx.db.runs.count() == 10
        asked: list[str] = []
        window.rebuild_requested.connect(asked.append)
        text = " ".join(x.text() for x in window.findChildren(QLabel))
        assert "Dados de exemplo" in text
        window.show_screen("compare")
        page = settle(window)
        assert page.cards and window.findChildren(LeaderTile)
        example.save_config(example.config.with_(theme="dark", panel="home"))
        kept = config_module.load()
        assert (kept.theme, kept.panel, kept.active_scenario) == ("dark", "", mine.active_scenario)
        next(
            b for b in window.findChildren(QPushButton) if b.text() == "Voltar aos meus dados"
        ).click()
        assert asked == ["mine"]
    finally:
        window.shut_down()
        example.close()
    again = AppContext.of_example(LIGHT, mine)  # made again: nothing of before is left
    try:
        assert again.config.panel == ""
    finally:
        again.close()


def test_the_way_into_the_example(qtbot: QtBot, window: MainWindow) -> None:
    """With nothing measured yet, it is one click from the first screen."""

    def button(where: QWidget) -> QPushButton:
        return next(
            b for b in where.findChildren(QPushButton) if b.text() == "Ver com dados de exemplo"
        )

    asked: list[str] = []
    window.rebuild_requested.connect(asked.append)
    button(window.home).click()
    window.show_screen("compare")
    button(settle(window)).click()
    window.show_screen("settings")
    button(window.settings).click()
    assert asked == ["example"] * 3
