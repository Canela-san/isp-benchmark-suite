"""Throwing measurements away and taking them back, setting them aside, moving them, and finding
them by the computer, the card and the network."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QToolButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench.domain import Medium, RunBundle, Scenario
from ispbench.environment import Trait
from ispbench.gui import dialogs, library
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.history import PICK, UNKNOWN, WHEN, HistoryPage
from ispbench.netinfo.hardware import Adapter
from ispbench.netinfo.router import Router
from ispbench.services import measured
from ispbench.simnet import SimConfig
from tests.factories import make_run, make_scenario
from tests.gui.conftest import _runs, settle

pytestmark = pytest.mark.gui


@pytest.fixture
def history(window: MainWindow, two_scenarios: tuple[Scenario, Scenario]) -> HistoryPage:
    window.show_screen("history")
    page = window.history
    page.period_filter.setCurrentIndex(page.period_filter.count() - 1)
    assert page.model.rowCount() == 10
    return page


@pytest.fixture
def two_computers(ctx: AppContext) -> Scenario:
    """One scenario measured by two computers, and since then with another router."""
    scenario = make_scenario(title="Casa", medium=Medium.WIFI)
    ctx.db.scenarios.add(scenario)
    old = asyncio.run(_runs(scenario, 3, SimConfig()))
    card = Adapter(key="usb:0bda:c811", maker="Realtek", model="RTL8811CU", bus="usb", mtu=1500)
    other = SimConfig(computer="Computador de Mesa X", adapter=card,
                      router=Router("Outra", "BE7200"), router_mac="02:00:00:00:00:77")  # fmt: skip
    new = asyncio.run(_runs(scenario, 2, other))
    for index, bundle in enumerate([*old, *new]):
        at = f"2026-12-{10 + index:02d}T12:00:00.000Z"
        ctx.db.runs.add(replace(bundle, run=replace(bundle.run, started_at=at)))
    ctx.set_active(scenario.id)
    return scenario


def ids(page: HistoryPage) -> list[str]:
    page.table.selectAll()
    found = page.selected()
    page.table.clearSelection()
    return found


def click(qtbot: QtBot, page: HistoryPage, row: int, column: int) -> None:
    where = page.table.visualRect(page.model.index(row, column)).center()
    qtbot.mouseClick(page.table.viewport(), Qt.MouseButton.LeftButton, pos=where)


# --- picking --------------------------------------------------------------------------------------


def test_marking_all_and_some(history: HistoryPage) -> None:
    """In the order of the list, whichever the stretches they are in."""
    shown = [run.id for run in history.shown()]
    history.table.selectAll()
    assert history.selected() == shown
    some = [shown[i] for i in (0, 2, 3, 7, 9)]
    history.pick(some[::-1])
    assert history.selected() == some
    history.table.clearSelection()
    assert history.selected() == []


def test_the_boxes_add_up(qtbot: QtBot, history: HistoryPage) -> None:
    assert history.count.text() == "10 medições"
    assert not any(b.isVisible() for b in history.tools.values())
    click(qtbot, history, 0, PICK)
    click(qtbot, history, 2, PICK)
    assert len(history.selected()) == 2
    assert history.count.text() == "2 marcadas"
    assert {n for n, b in history.tools.items() if b.isVisible()} == {
        "room",
        "move",
        "tags",
        "ignore",
        "delete",
    }
    click(qtbot, history, 0, PICK)  # again: takes it out
    assert history.count.text() == "1 marcada"
    click(qtbot, history, 1, WHEN)  # elsewhere on the row: only that one
    assert len(history.selected()) == 1
    qtbot.keyClick(history.table, Qt.Key.Key_Escape)
    assert history.selected() == []


def test_the_box_does_not_open_the_run(
    qtbot: QtBot, window: MainWindow, history: HistoryPage
) -> None:
    index = history.model.index(0, PICK)
    history.table.doubleClicked.emit(index)
    assert window.pages.currentWidget() is history


# --- throwing away --------------------------------------------------------------------------------


def test_delete_and_undo(
    qtbot: QtBot, ctx: AppContext, window: MainWindow, history: HistoryPage
) -> None:
    first = ids(history)[:2]
    history.pick(first)
    qtbot.keyClick(history.table, Qt.Key.Key_Delete)
    assert history.model.rowCount() == 8
    assert window.toast.isVisible()
    assert window.toast.text.text().startswith("2 medições foram para a lixeira")
    assert history.trash_link.text() == "Lixeira (2)"
    window.toast.act.click()
    assert history.model.rowCount() == 10
    assert window.toast.text.text().startswith("Desfeito")
    assert ctx.db.runs.trash_count() == 0


def test_the_trash(ctx: AppContext, history: HistoryPage, monkeypatch: pytest.MonkeyPatch) -> None:
    thrown = ids(history)[:3]
    history.pick(thrown)
    history.tools["delete"].click()
    history.trash_link.click()
    assert history.title.text() == "Lixeira"
    assert history.model.rowCount() == 3
    assert not history.filters.isVisible() and not history.report.isVisible()
    history.pick(thrown[:1])
    assert {n for n, b in history.tools.items() if b.isVisible()} == {"restore", "purge"}
    history.tools["restore"].click()
    assert ctx.db.runs.trash_count() == 2

    asked: list[str] = []
    answers = iter([False, True])

    def confirm(_parent: object, title: str, *_: object, **__: object) -> bool:
        asked.append(title)
        return next(answers)

    monkeypatch.setattr(dialogs, "confirm", confirm)
    history.purge_all.click()
    assert ctx.db.runs.trash_count() == 2  # said no
    history.purge_all.click()
    assert asked == ["Apagar 2 medições de vez?"] * 2
    assert ctx.db.runs.trash_count() == 0
    assert history.empty_trash.isVisible()
    history.leave.click()
    assert history.title.text() == "Histórico" and history.model.rowCount() == 8


def test_delete_from_the_result(window: MainWindow, ctx: AppContext, history: HistoryPage) -> None:
    run_id = ids(history)[0]
    window.open_run(run_id, "detail")
    remove = next(
        b
        for b in window.run_page.findChildren(QAbstractButton)
        if b.accessibleName() == "Apagar medição"
    )
    remove.click()
    assert window.pages.currentWidget() is history
    assert window.toast.isVisible()
    assert ctx.db.runs.trash_count() == 1
    window.toast.act.click()
    assert run_id in ids(history)


def test_delete_from_the_home_screen(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    window.show_screen("home")
    last = ctx.db.runs.select(scenario_id=two_scenarios[0].id, limit=1)[0]
    others = next(
        b
        for b in window.home.findChildren(QToolButton)
        if b.accessibleName() == "Mais ações para a última medição"
    )
    others.menu().actions()[0].trigger()
    assert [r.id for r, _ in ctx.db.runs.trash()] == [last.id]
    assert window.toast.isVisible()


# --- setting aside and moving ---------------------------------------------------------------------


def test_set_aside_and_back(ctx: AppContext, window: MainWindow, history: HistoryPage) -> None:
    chosen = ids(history)[:1]
    history.pick(chosen)
    assert history.tools["ignore"].text() == "Desconsiderar"
    history.tools["ignore"].click()
    assert len(measured(ctx.db)) == 9
    assert history.model.rowCount() == 10  # still in sight
    assert history.selected() == chosen
    assert history.tools["ignore"].text() == "Voltar a considerar"
    history.state_filter.setCurrentIndex(history.state_filter.findData("ignored"))
    assert history.model.rowCount() == 1
    window.toast.act.click()
    assert len(measured(ctx.db)) == 10


def test_the_result_says_it_is_set_aside_and_keeps_the_note(
    window: MainWindow, ctx: AppContext, history: HistoryPage
) -> None:
    run_id = ids(history)[0]
    window.open_run(run_id, "detail")
    page = window.run_page
    page.findChildren(QPlainTextEdit)[0].setPlainText("A luz piscou")
    page._set_ignored(True)
    said = [w.text() for w in page.findChildren(QLabel) if w.text().startswith("Desconsiderada")]
    assert len(said) == 1
    assert page.notes_edit.toPlainText() == "A luz piscou"
    back = next(
        b for b in page.findChildren(QAbstractButton) if b.text().strip() == "Voltar a considerar"
    )
    back.click()
    run = ctx.db.runs.get(run_id)
    assert run is not None and not run.ignored


def test_move_and_undo(
    ctx: AppContext,
    window: MainWindow,
    history: HistoryPage,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cable, wifi = two_scenarios

    def choose(dialog: library.MoveDialog) -> int:
        dialog.combo.setCurrentIndex(dialog.combo.findData(wifi.id))
        dialog.accept_button.click()
        return 1

    monkeypatch.setattr(library.MoveDialog, "exec", choose)
    chosen = [r.id for r in ctx.db.runs.select(scenario_id=cable.id, limit=2)]
    history.pick(chosen)
    history.tools["move"].click()
    assert ctx.db.runs.count(wifi.id) == 7
    assert window.toast.text.text() == "2 medições passaram para “Wi-Fi da sala”."
    assert len(measured(ctx.db, scenario_id=wifi.id)) == 7
    window.toast.act.click()
    assert ctx.db.runs.count(wifi.id) == 5


# --- finding --------------------------------------------------------------------------------------


def test_filters_by_computer_card_and_network(
    window: MainWindow, ctx: AppContext, two_computers: Scenario
) -> None:
    window.show_screen("history")
    page = window.history
    page.clear_filters()
    assert page.model.rowCount() == 5
    page.more.click()
    assert page.panel.isVisible()
    for trait, name, expected in (
        (Trait.COMPUTER, "Exemplo Computador de Mesa X", 2),
        (Trait.ADAPTER, "Realtek RTL8811CU", 2),
        (Trait.ADAPTER, "Intel Wi-Fi 6E AX211", 3),
        (Trait.NETWORK, "Rede simulada", 5),
    ):
        page.clear_filters()
        combo = page.trait_filters[trait]
        combo.setCurrentIndex(combo.findText(name))
        assert combo.currentText() == name
        assert page.model.rowCount() == expected, name
        assert "(1)" in page.more.text()
    page.clear_filters()
    page.search.setText("mesa BE7200")  # words from the computer and from the router
    assert page.model.rowCount() == 2
    page.search.setText("nada disso")
    assert page.nothing.isVisible() and not page.table.isVisible()
    page.nothing.findChildren(QAbstractButton)[0].click()
    assert page.model.rowCount() == 5


def test_runs_from_before_the_record(
    window: MainWindow, ctx: AppContext, two_computers: Scenario
) -> None:
    ctx.db.runs.add(RunBundle(run=make_run(two_computers.id)))
    window.show_screen("history")
    page = window.history
    page.clear_filters()
    combo = page.trait_filters[Trait.COMPUTER]
    combo.setCurrentIndex(combo.findData(UNKNOWN))
    assert combo.currentText() == "Sem registro"
    assert page.model.rowCount() == 1


def test_compare_two_computers(
    window: MainWindow, ctx: AppContext, two_computers: Scenario
) -> None:
    window.show_screen("compare")
    page = settle(window)
    page.split_by("computer")
    settle(window)
    assert page.answer is not None
    names = {s.name for s in page.answer.sides}
    assert names == {"Exemplo Notebook Simulado 14", "Exemplo Computador de Mesa X"}
    page.split_by("network")
    settle(window)
    texts = [w.text() for w in page.findChildren(QLabel)]
    assert "Todas as medições foram na mesma rede." in texts


# --- the scene ------------------------------------------------------------------------------------


@pytest.fixture
def notice(window: MainWindow) -> Callable[[], list[str]]:
    def texts() -> list[str]:
        window.show_screen("home")
        card = window.home.findChild(QWidget, "sceneNotice")
        return [w.text() for w in card.findChildren(QLabel)] if card is not None else []

    return texts


def test_the_home_screen_offers_to_split(
    window: MainWindow,
    ctx: AppContext,
    two_computers: Scenario,
    notice: Callable[[], list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said = " ".join(notice())
    assert "Roteador: de Simulada AX3000 para Outra BE7200" in said
    assert "Vale para 2 medições" in said
    target = make_scenario(title="Casa, roteador novo", medium=Medium.WIFI)

    def create(context: AppContext, *_: object) -> Scenario:
        context.db.scenarios.add(target)
        return target

    monkeypatch.setattr(library, "new_scenario_from", create)
    split = next(
        b
        for b in window.home.findChildren(QAbstractButton)
        if b.text().strip() == "Separar em outro cenário"
    )
    split.click()
    assert ctx.db.runs.count(target.id) == 2
    assert ctx.db.runs.count(two_computers.id) == 3
    assert ctx.active_scenario() == target
    assert notice() == []


def test_the_split_can_be_refused(
    window: MainWindow,
    ctx: AppContext,
    two_computers: Scenario,
    notice: Callable[[], list[str]],
) -> None:
    assert notice()
    keep = next(
        b
        for b in window.home.findChildren(QAbstractButton)
        if b.text().strip() == "Está certo assim"
    )
    keep.click()
    assert notice() == []


def test_the_result_shows_the_scene_and_what_changed(
    window: MainWindow, ctx: AppContext, two_computers: Scenario
) -> None:
    first_new = ctx.db.runs.select(limit=2)[1]
    window.open_run(first_new.id, "detail")
    texts = " ".join(w.text() for w in window.run_page.findChildren(QLabel))
    for expected in (
        "Em que condições foi medido", "Realtek RTL8811CU", "Rede simulada", "9 à vista",
        "O que mudou desde a medição anterior",
        "Computador: de Exemplo Notebook Simulado 14 para Exemplo Computador de Mesa X",
    ):  # fmt: skip
        assert expected in texts, expected


def test_the_computer_gets_a_name(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, two_computers: Scenario
) -> None:
    window.show_screen("settings")
    field = next(
        f
        for f in window.screens["settings"].findChildren(QLineEdit)
        if f.accessibleName() == "Nome deste computador"
    )
    field.setText("Notebook do quarto")
    field.editingFinished.emit()
    window.show_screen("history")
    combo = window.history.trait_filters[Trait.COMPUTER]
    assert combo.findText("Notebook do quarto") > 0


def test_the_right_click_menu_picks_the_row(
    window: MainWindow, history: HistoryPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ispbench.gui.pages import history as module

    offered: list[str] = []

    class Menu(module.QMenu):  # type: ignore[misc]
        def exec(self, *_: object) -> None:  # type: ignore[override]
            offered.extend(a.text() for a in self.actions() if a.text())

    monkeypatch.setattr(module, "QMenu", Menu)
    where: QPoint = history.table.visualRect(history.model.index(3, WHEN)).center()
    history._menu(where)
    assert len(history.selected()) == 1
    assert offered == [
        "Abrir",
        "Dizer o cômodo…",
        "Mover para outro cenário…",
        "Etiquetas…",
        "Favorita, ou não mais",
        "Desconsiderar",
        "Apagar",
    ]
