"""The analysis screen: panels, filters, sides, charts linked to each other, what is saved and what
is taken out. The numbers themselves are checked in tests/unit/test_explore.py."""

from __future__ import annotations

import csv
import io
import json
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent, QGuiApplication, QImage
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from ispbench import events
from ispbench.analysis.cable import is_below
from ispbench.explore import Board, Chart, Filter, Side, View
from ispbench.explore.data import Steady
from ispbench.explore.export import document
from ispbench.explore.filters import WHEN
from ispbench.gui import chart_card, dialogs, takeaway
from ispbench.gui.choosers import ListPopup, RangePopup, ValuesPopup
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.analysis import AnalysisPage
from ispbench.gui.pages.analysis_dialogs import AssembleDialog, PanelsDialog, SideDialog
from ispbench.gui.plots import CurvesPlot
from ispbench.gui.theme import LIGHT
from ispbench.gui.widgets import LeaderTile
from tests.gui.conftest import settle


@pytest.fixture
def page(six_weeks: AppContext, window: MainWindow) -> AnalysisPage:
    window.show_screen("compare")
    return settle(window)


def words(widget: QWidget) -> str:
    return "\n".join(x.text() for x in widget.findChildren(QLabel) if not x.isHidden())


def names(page: AnalysisPage) -> list[str]:
    assert page.answer is not None
    return [s.name for s in page.answer.sides]


def shown(page: AnalysisPage) -> str:
    """The name of the panel, when it is not one of the four comparisons."""
    assert not page.tabs.key and page.tabs.more.isChecked()
    return page.tabs.more.text().strip()


def test_it_opens_with_the_conclusion(page: AnalysisPage) -> None:
    assert page.answer is not None and page.answer.headline in words(page)
    assert names(page) == ["Operadora A", "Operadora B"]
    assert page.tabs.key == "isps" and page.board is not None and page.board.medium == "ethernet"
    assert len(page.cards) == len(page.answer.charts) == 9
    assert "medições" in page.count.text()


def test_each_comparison_in_its_own_place(page: AnalysisPage, window: MainWindow) -> None:
    """ISPs, cable against Wi-Fi, and rooms: never in the same list."""

    def go(key: str) -> list[str]:
        page.tabs.buttons[key].click()
        settle(window)
        assert page.tabs.key == key and page.tabs.buttons[key].isChecked()
        assert window.ctx.config.panel == key
        return names(page)

    assert go("medium") == ["Cabo", "Wi-Fi"]
    assert page.by.value == "medium" and page.home_choice.text().startswith("Operadora")
    page.by.buttons["connection"].click()
    settle(window)
    assert names(page) == ["Cabo", "Wi-Fi 6 (5 GHz)"] and page.tabs.key == "medium"
    assert go("home") == ["Cozinha", "Escritório", "Quarto", "Sala"]
    assert page.board is not None and page.board.medium == "wifi"
    assert len(go("one")) == 1 and page.even.isHidden()
    assert go("isps") == ["Operadora A", "Operadora B"]
    page.by.buttons[""].click()
    settle(window)
    assert names(page) == ["Operadora A · Cabo", "Operadora A · Wi-Fi 6 (5 GHz)",
                           "Operadora B · Cabo", "Operadora B · Wi-Fi 6 (5 GHz)"]  # fmt: skip


def test_one_connection_at_a_time_or_several_together(
    page: AnalysisPage, window: MainWindow
) -> None:
    page.open_ready("one")
    settle(window)
    assert page.answer is not None
    # Of the home it opened with: with two just as measured, it may be the second.
    first, second = (c.key for c in page.answer.choices if c.count)
    page.switch_line(second)
    settle(window)
    assert [s.key for s in page.answer.sides] == [second] and len(page.cards) == 10
    page.open_ready("isps")
    settle(window)
    page._isps_by("")
    settle(window)
    for key in [c.key for c in page.answer.choices][1:]:
        page.switch_line(key)
        settle(window)
    assert len(names(page)) == 1  # what is left, by itself in the same charts
    chart = page.cards[0].chart
    assert chart is not None and len(chart.parts[0].data.curves) == 1  # type: ignore[union-attr]
    assert first


def test_the_other_internet_in_the_same_comparison(page: AnalysisPage, window: MainWindow) -> None:
    page.open_ready("home")
    settle(window)
    before = page.home_choice.text()
    popup = page._pick_home()
    assert popup is not None and page.answer is not None
    other = next(k for k, n in page.answer.table.names("scenario").items() if n not in before)
    popup.pick(other)
    settle(window)
    assert page.home_choice.text() != before and page.tabs.key == "home"
    assert page.board is not None and page.board.filter("scenario") == Filter("scenario", (other,))


def test_the_four_main_numbers(page: AnalysisPage, window: MainWindow) -> None:
    tiles = {t.accessibleName().split(". ")[0]: t for t in page.findChildren(LeaderTile)}
    assert list(tiles) == ["Menor latência", "Maior download", "Maior upload", "Mais estável"]
    assert "Operadora A" in tiles["Menor latência"].accessibleName()
    assert "Operadora B" in tiles["Maior download"].accessibleName()
    assert [c.title.text() for c in page.cards[:4]] == [
        "Latência ao longo do dia", "Download ao longo do dia", "Upload ao longo do dia",
        "Estabilidade",
    ]  # fmt: skip
    steady = page.cards[3].chart
    assert steady is not None and isinstance(steady.parts[0].data, Steady)
    assert len(steady.parts[0].data.groups) == 2


def test_runs_with_the_cable_slow_are_told_and_can_go(
    page: AnalysisPage, window: MainWindow
) -> None:
    assert page.answer is not None

    def slow() -> int:
        assert page.answer is not None
        items = page.answer.table.items
        return sum(is_below(items[i].run) for s in page.answer.sides for i in s.rows)

    assert slow() > 0
    assert "porta do cabo mais lenta que o normal (Operadora B)" in words(page)
    next(b for b in page.findChildren(QPushButton) if b.text() == "Tirar estas medições").click()
    settle(window)
    assert slow() == 0 and "porta do cabo mais lenta" not in words(page)


def test_the_window_answers_while_the_numbers_are_worked_out(
    page: AnalysisPage, window: MainWindow
) -> None:
    """The last choice wins, and the ones before are thrown away."""
    seen: list[str] = []
    page.analyst.answered.connect(lambda a: seen.append(a.board.split))
    began = time.perf_counter()
    for split in ("room", "isp", "medium", "hour", "isp"):
        page.split_by(split)
    assert time.perf_counter() - began < 0.5
    settle(window)
    assert seen[-1] == "isp" and names(page) == ["Operadora A", "Operadora B"]
    assert len(seen) < 5


def test_only_the_cable(page: AnalysisPage, window: MainWindow) -> None:
    page.open_ready("free")
    settle(window)
    page.medium.buttons["ethernet"].click()
    settle(window)
    assert names(page) == ["Operadora A", "Operadora B"]
    assert window.ctx.config.medium(None) == "ethernet"
    window.show_screen("history")
    assert window.history.medium.value == "ethernet"


def test_filters_come_and_go(page: AnalysisPage, window: MainWindow) -> None:
    page.open_ready("free")
    settle(window)
    assert page.board is not None and page.answer is not None
    everything = page.answer.shown
    popup = page._edit_filter(Filter("room"), page.add_filter)
    assert isinstance(popup, ValuesPopup)
    popup.choose("Sala", "Quarto")
    settle(window)
    found = page.board.filter("room")
    assert found is not None and set(found.values) == {"Sala", "Quarto"}
    assert "Quarto ou Sala" in [c.name.text() for c in page.findChildren(type(page.when_chip))]
    assert page.answer.shown < everything
    popup._tell(exclude=True)
    settle(window)
    assert page.answer.table.rows(page.board.filters) and page.board.filters[0].exclude
    popup.close()
    ranged = page._edit_filter(Filter("metric:download_mbps"), page.add_filter)
    assert isinstance(ranged, RangePopup)
    ranged.low.setText("300,5")
    ranged.low.editingFinished.emit()
    ranged.close()
    settle(window)
    limit = page.board.filter("metric:download_mbps")
    assert limit is not None and limit.low == 300.5
    page._without("room")
    page._without("metric:download_mbps")
    settle(window)
    assert page.board.filters == () and page.answer.shown == everything


def test_the_list_of_filters_is_searched(page: AnalysisPage, window: MainWindow) -> None:
    popup = page._pick_filter(page.add_filter)
    assert isinstance(popup, ListPopup)
    popup.search.setText("comodo")
    visible = [
        popup.list.item(i).text()
        for i in range(popup.list.count())
        if not popup.list.isRowHidden(i) and popup.list.item(i).data(Qt.ItemDataRole.UserRole)
    ]
    assert visible == ["Cômodo"]
    popup.search.setText("não existe")
    assert popup.list.first() is None
    popup.close()


def test_when(page: AnalysisPage, window: MainWindow) -> None:
    popup = page._pick_when(page.when_chip)
    assert popup is not None
    popup.pick("last:7")
    settle(window)
    assert page.board is not None and page.board.when == "last:7"
    assert page.when_chip.name.text() == "Últimos 7 dias"


def test_undo_and_redo(page: AnalysisPage, window: MainWindow) -> None:
    before = page.board
    page.split_by("room")
    page.change(even=False)
    page.undo()
    page.undo()
    settle(window)
    assert page.board == before
    page.redo()
    settle(window)
    assert page.board is not None and page.board.split == "room" and page.board.even


def test_sides(page: AnalysisPage, window: MainWindow) -> None:
    page.open_ready("home")
    settle(window)
    assert names(page) == ["Cozinha", "Escritório", "Quarto", "Sala"]
    colors = {s.key: s.color for s in page.answer.sides}  # type: ignore[union-attr]
    page._drop_side("Escritório")
    settle(window)
    assert names(page) == ["Cozinha", "Quarto", "Sala"]
    assert all(colors[s.key] == s.color for s in page.answer.sides)  # type: ignore[union-attr]
    page.name_side("Sala", "Sala de estar")
    page.color_side("Sala", "#D55E00")
    page.change(picked=("Cozinha", "Quarto", "Sala"), reference="Sala")
    settle(window)
    assert names(page)[0] == "Sala de estar"
    assert page.answer is not None and page.answer.sides[0].color == "#D55E00"
    texts = [a.text() for a in page.side_menu("Quarto").actions()]
    assert "Comparar as outras com esta" in texts and "Tirar esta linha" in texts
    page.switch_line("Escritório")
    settle(window)
    assert len(names(page)) == 4
    page.only_line("Sala")
    settle(window)
    assert names(page) == ["Sala de estar"]
    page.switch_line("Sala")  # a chart without any line says nothing
    settle(window)
    assert names(page) == ["Sala de estar"] and "pelo menos uma linha" in window.toast.text.text()


def test_a_side_with_its_own_filters(page: AnalysisPage, window: MainWindow) -> None:
    assert page.answer is not None
    dialog = SideDialog(window.ctx, page, page.answer.table, None)
    dialog.put(Filter("hour", ("20", "21", "22")))
    dialog.put(Filter("medium", ("ethernet",)))
    assert dialog.name.text() == "Cabo · 20h às 23h" and dialog.done_button.isEnabled()
    dialog._done()
    assert dialog.side is not None
    page.change(sides=(dialog.side, Side("Madrugada", (Filter("hour", ("0", "2", "4")),))))
    settle(window)
    assert names(page)[1] == "Madrugada" and "Voltar às linhas" in page.split_button.text()
    page.name_side("side:1", "Tarde da noite")
    settle(window)
    assert names(page)[1] == "Tarde da noite"
    page._drop_side("side:0")
    settle(window)
    assert names(page) == ["Tarde da noite"]


def test_colors_that_look_alike_are_told(page: AnalysisPage, window: MainWindow) -> None:
    page.split_by("isp")
    page.color_side("Operadora B", "#0062B5")
    settle(window)
    assert "se parecem" in words(page)


# --- charts ---------------------------------------------------------------------------------------


def test_adjusting_a_chart_changes_it_in_place(page: AnalysisPage, window: MainWindow) -> None:
    page.adjust(1)
    card, plot = page.cards[1], page.cards[1].plots[0]
    assert page.drawer.isVisible()
    page.drawer._set(metric="latency_ms", summary="p90")
    settle(window)
    assert page.cards[1] is card and card.plots[0] is plot  # it did not blink
    assert card.title.text() == "Latência ao longo do dia"
    page.drawer._set(chart=Chart.SPREAD)
    settle(window)
    assert card.plots[0] is not plot and "Distribuição" in card.title.text()
    page.drawer._set(title="Meu título", note="Medi na sala")
    settle(window)
    assert card.title.text() == "Meu título" and "Medi na sala" in card.notes.text()
    page.drawer._usual()
    settle(window)
    assert card.title.text() == "Distribuição: Latência"


@pytest.mark.parametrize("chart", list(Chart))
def test_every_chart_can_be_adjusted(page: AnalysisPage, window: MainWindow, chart: Chart) -> None:
    page.show_board(Board(split="isp", views=(View(chart),), even=chart is Chart.DIFFERENCE))
    settle(window)
    page.adjust(0)
    assert page.drawer.view.chart is chart and len(page.cards) == 1
    assert page.cards[0].plots, page.cards[0].said.text()


def test_adding_moving_and_removing(page: AnalysisPage, window: MainWindow) -> None:
    popup = page._pick_chart(page.add_chart)
    assert popup is not None
    popup.pick("calendar")
    settle(window)
    assert page.board is not None and page.board.views[-1].chart is Chart.CALENDAR
    page._chart_asked(9, "before")
    assert page.board.views[8].chart is Chart.CALENDAR
    page._chart_asked(8, "again")
    assert [v.chart for v in page.board.views[8:10]] == [Chart.CALENDAR] * 2
    settle(window)
    said: list[object] = []
    window.ctx.said.connect(said.append)
    page._chart_asked(8, "remove")
    settle(window)
    assert len(page.cards) == 10 and window.toast.isVisible()
    window.toast.act.click()
    settle(window)
    assert len(page.cards) == 11


def test_dropping_a_chart_on_another(page: AnalysisPage, window: MainWindow) -> None:
    assert page.board is not None
    first = page.board.views[0]
    data = QMimeData()
    data.setData(chart_card.MIME, b"0")
    page.cards[2].dropEvent(
        QDropEvent(QPointF(5, 5), Qt.DropAction.MoveAction, data, Qt.MouseButton.LeftButton,
                   Qt.KeyboardModifier.NoModifier)
    )  # fmt: skip
    assert page.board.views[2] == first


def test_charts_are_linked(page: AnalysisPage, window: MainWindow) -> None:
    """21h in one is 21h in all the others that have hours; the zoom of the time too."""
    views = (View(Chart.DAY), View(Chart.DAY, "latency_ms"), View(Chart.WEEK),
             View(Chart.TIME), View(Chart.TIME, "latency_ms"))  # fmt: skip
    page.change(split="isp", views=views)
    settle(window)
    day, other, week, line, later = (c.plots[0] for c in page.cards)
    day.pointed.emit("hour", 21.0)
    assert (day.other_place, other.other_place, week.other_place) == (None, 21.0, 21.0)
    assert line.other_place is None
    day.pointed.emit("hour", None)
    assert other.other_place is None
    assert isinstance(line, CurvesPlot) and isinstance(later, CurvesPlot)
    line.grab()
    line.zoom(0.5)
    assert line.stretch is not None and later.stretch == line.stretch
    page.cards[3].whole.click()
    assert line.stretch is None and later.stretch is None


def test_choosing_in_a_chart(page: AnalysisPage, window: MainWindow) -> None:
    page.split_by("isp")
    settle(window)
    actions = dict(page.pick_actions(1, ("hour", "19.8", "22.1")))
    only = next(act for text, act in actions.items() if text.startswith("Ver só isto"))
    only()
    settle(window)
    assert page.board is not None and page.board.filter("hour") == Filter(
        "hour", ("20", "21", "22")
    )
    page.undo()
    dict(page.pick_actions(1, ("hour", "20", "22")))["Tirar isto"]()
    settle(window)
    found = page.board.filter("hour")
    assert found is not None and found.exclude
    # What is taken out later joins what already was.
    dict(page.pick_actions(1, ("group", "hour", "3")))["Tirar isto"]()
    found = page.board.filter("hour")
    assert found is not None and found.values == ("20", "21", "22", "3")
    page.change(filters=())
    settle(window)
    day = page.answer.table.days[40]  # type: ignore[union-attr]
    noon = datetime(day.year, day.month, day.day, 12).astimezone().timestamp()
    texts = [t for t, _ in page.pick_actions(2, ("time", str(noon), str(noon + 86_400)))]
    assert texts[0] == "Aproximar" and texts[-1].startswith("Ver as medições (")
    cell = page.pick_actions(3, ("cell", "0", "12"))
    assert "Tirar isto" not in dict(cell)
    charts = page.pick_actions(0, ("metric", "jitter_ms"))
    charts[0][1]()
    assert page.board.views[1] == View(Chart.DAY, "jitter_ms")


def test_from_a_dot_to_the_run_and_back(page: AnalysisPage, window: MainWindow) -> None:
    page.cards[1].opened.emit(5)
    assert window.pages.currentWidget() is window.run_page
    window.run_page.back.emit()
    assert window.pages.currentWidget() is page


def test_from_a_group_to_the_history(page: AnalysisPage, window: MainWindow) -> None:
    assert page.answer is not None
    side = page.answer.sides[0]
    page._runs_of(side.rows[:7], side.name)
    history = window.history
    assert window.pages.currentWidget() is history and history.model.rowCount() == 7
    assert side.name in words(history) or history.only is not None
    history.show_everything()
    assert history.model.rowCount() > 100 and history.only_line.isHidden()


def test_explaining_a_difference(page: AnalysisPage, window: MainWindow) -> None:
    page.split_by("isp")
    settle(window)
    page.toggle_explanation()
    shown = words(page)
    assert "O que mudou junto com o resultado" in shown and "Roteador" in shown
    assert "não quer dizer que foi a causa" in shown


def test_events_from_the_empty_panel(page: AnalysisPage, window: MainWindow) -> None:
    for event in window.ctx.db.milestones.list():
        window.ctx.db.milestones.delete(event.id)
    page.open_ready("event")
    window.ctx.data_changed.emit()
    settle(window)
    assert "Nenhum evento anotado ainda" in words(page) and not page.cards
    events.write(window.ctx.db, "Troquei o cabo", datetime.now(UTC))
    window.ctx.data_changed.emit()
    settle(window)
    assert "Nenhum evento anotado ainda" not in words(page) and page.cards


def test_filters_that_leave_nothing(page: AnalysisPage, window: MainWindow) -> None:
    page.change(filters=(Filter("room", ("Garagem",)),))
    settle(window)
    assert "Nenhuma medição passa por estes filtros" in words(page)
    next(b for b in page.findChildren(QPushButton) if b.text() == "Tirar os filtros").click()
    settle(window)
    assert page.cards


# --- panels ---------------------------------------------------------------------------------------


def test_a_panel_of_mine(page: AnalysisPage, window: MainWindow) -> None:
    ctx = window.ctx
    page.open_ready("free")
    settle(window)
    page.split_by("room")
    page.keep_as("Minha casa")
    settle(window)
    assert shown(page) == "Minha casa" and ctx.config.panel == page.saved
    page.change(columns=1)
    settle(window)
    assert shown(page) == "Minha casa •"  # not saved yet
    page.save()
    settle(window)
    assert shown(page) == "Minha casa"
    page.open_ready("isps")
    settle(window)
    assert page.tabs.key == "isps" and page.saved is None
    popup = page._pick_panel()
    popup.pick(f"mine:{ctx.db.boards.list()[0].id}")
    settle(window)
    assert page.board is not None and (page.board.split, page.board.columns) == ("room", 1)


def test_organizing_the_panels(page: AnalysisPage, window: MainWindow, qtbot: QtBot) -> None:
    ctx = window.ctx
    for name in ("Um", "Dois"):
        page.keep_as(name)
    dialog = PanelsDialog(ctx, page)
    qtbot.addWidget(dialog)
    dialog.copy_item(ctx.db.boards.list()[0])
    assert [b.name for b in ctx.db.boards.list()] == ["Um", "Dois", "Um (cópia)"]
    dialog.move_item(2, 0)
    dialog.remove(ctx.db.boards.list()[1])
    assert [b.name for b in ctx.db.boards.list()] == ["Um (cópia)", "Dois"]
    assert ctx.undo()
    assert [b.name for b in ctx.db.boards.list()] == ["Um (cópia)", "Um", "Dois"]


def test_a_broken_panel_does_not_stop_the_screen(six_weeks: AppContext, window: MainWindow) -> None:
    now = "2026-01-01T00:00:00.000Z"
    from ispbench.domain.models import Arranged

    broken = Arranged(id="x", name="Quebrado", data={"format": 99}, created_at=now, updated_at=now)
    six_weeks.db.boards.save(broken)
    six_weeks.save_config(six_weeks.config.with_(panel="x"))
    window.show_screen("compare")
    assert settle(window).tabs.key == "isps"


def test_saved_filters(
    page: AnalysisPage, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    page.change(filters=(Filter("room", ("Sala",)), Filter(WHEN, ("last:30",))))
    settle(window)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Só a sala", True))
    page.save_filters()
    page.change(filters=())
    settle(window)
    popup = page._pick_filter(page.add_filter)
    assert popup is not None
    popup.pick(f"saved:{window.ctx.db.filters.list()[0].id}")
    assert page.board is not None and page.board.filter("room") == Filter("room", ("Sala",))


# --- out of the app -------------------------------------------------------------------------------


@pytest.fixture
def saved_as(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Every "where to save" answers with a file of this folder."""

    def answer(_: object, __: str, name: str, kinds: tuple[tuple[str, str], ...]) -> Path:
        return tmp_path / f"{name}{kinds[0][1]}"

    monkeypatch.setattr(takeaway, "ask_path", answer)
    monkeypatch.setattr("ispbench.gui.desktop.open_path", lambda _: True)
    monkeypatch.setattr(dialogs, "inform", lambda *a, **k: pytest.fail(str(a)))
    return tmp_path


def test_everything_can_be_taken_out(
    page: AnalysisPage, window: MainWindow, saved_as: Path
) -> None:
    page.split_by("isp")
    settle(window)
    found = page.answer
    assert found is not None
    for action in page._export_menu().actions()[:4]:
        action.trigger()
    page._chart_asked(1, "image")
    page._chart_asked(1, "data")
    takeaway.save_card(window.ctx, page, found)
    takeaway.save_data(window.ctx, page, found)
    takeaway.save_board_file(window.ctx, page, found)
    page.ctx.chores.settle()
    made = {p.name: p for p in saved_as.iterdir() if p.is_file()}
    assert {p.suffix for p in made.values()} == {".pdf", ".png", ".html", ".csv", ".json"}
    chart = made["download-ao-longo-do-dia.csv"].read_text("utf-8-sig")
    head, *lines = csv.reader(io.StringIO(chart), delimiter=";")
    assert head[:2] == ["Hora", "Operadora A (Mbps)"]
    assert float(lines[0][1].replace(",", ".")) > 100
    runs = made["operadoras.csv"].read_text("utf-8-sig").splitlines()
    assert len(runs) == 1 + sum(len(s.rows) for s in found.sides)
    assert Board.from_dict(json.loads(made["operadoras.json"].read_text("utf-8"))) == found.board
    page._chart_asked(1, "copy")
    assert not QGuiApplication.clipboard().image().isNull()
    page._chart_asked(1, "copy_data")
    assert QGuiApplication.clipboard().text().startswith("Hora\tOperadora A\t")


def test_the_picture_has_the_theme_of_the_window(page: AnalysisPage, saved_as: Path) -> None:
    page._chart_asked(1, "image")
    page.ctx.chores.settle()
    image = QImage(str(saved_as / "download-ao-longo-do-dia.png"))
    assert image.pixelColor(3, 3).name().upper() == LIGHT.surface


def test_a_report_of_several_panels(
    page: AnalysisPage, window: MainWindow, qtbot: QtBot, saved_as: Path
) -> None:
    assert page.answer is not None
    dialog = AssembleDialog(window.ctx, page, page.answer)
    qtbot.addWidget(dialog)
    checks = {check.text(): (check, note) for check, note, _ in dialog.boards}
    check, note = checks["Cômodos"]
    check.setChecked(True)
    note.setText("O quarto é o pior.")
    card = dialog._cards[[b[0] for b in dialog.boards].index(check)]
    while dialog._cards[0] is not card:
        dialog.move_card(card, -1)
    assert [a.board.name for a in dialog.answers()] == ["Cômodos", "Operadoras"]
    dialog._save(pdf=False)
    html = (saved_as / "relatório-da-internet.html").read_text("utf-8")
    assert html.index("O quarto é o pior.") < html.index(">Operadoras<")


def test_a_panel_from_a_file(
    page: AnalysisPage, window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(dialogs, "inform", lambda _, title, text, **k: said.append(title))
    monkeypatch.setattr(takeaway, "open_board_file", lambda _: "nada disso")
    page.open_file()
    assert said == ["Não deu para abrir"]
    text = Board("De um amigo", split="room", views=(View(Chart.DAY),)).dumps()
    monkeypatch.setattr(takeaway, "open_board_file", lambda _: text)
    page.open_file()
    settle(window)
    assert shown(page) == "De um amigo" and len(page.cards) == 1


def test_the_numbers_are_the_same_as_the_answer(page: AnalysisPage) -> None:
    """What programs get is what the screen shows."""
    assert page.answer is not None
    found = document(page.answer)
    assert found["headline"] == page.answer.headline and found["filters"] == page.answer.trail
    assert json.loads(json.dumps(found)) == found
    first = found["comparisons"][0]["metrics"][0]
    shown = page.answer.comparisons[0].metrics[0]
    assert first["other"] == pytest.approx(shown.value_b, abs=1e-3)


def test_the_screen_never_stops_for_long(page: AnalysisPage, window: MainWindow) -> None:
    """The goal is 0,05 s; ten times that, for a slow computer with other tests running."""
    page.open_ready("free")
    settle(window)
    longest = 0.0
    page.split_by("room")
    end = time.perf_counter() + 20
    while (page.analyst.busy or page._pending is not None) and time.perf_counter() < end:
        began = time.perf_counter()
        QApplication.processEvents()
        longest = max(longest, time.perf_counter() - began)
        time.sleep(0.002)
    assert names(page) == ["Cozinha", "Escritório", "Quarto", "Sala"]
    assert longest < 0.5
