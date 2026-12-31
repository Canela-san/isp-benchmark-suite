"""The window, its screens and what they show (docs/plano/06-aplicativo.md, 6.4)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QLabel
from pytestqt.qtbot import QtBot

from ispbench import i18n
from ispbench.domain import Scenario
from ispbench.gui import app as gui_app
from ispbench.gui import charts
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.theme import DARK, LIGHT, Tokens, stylesheet
from tests.gui.conftest import settle

ICON = Path(gui_app.__file__).parent / "resources" / "icon.svg"

pytestmark = pytest.mark.gui


def texts(widget: object) -> str:
    from PySide6.QtWidgets import QWidget

    assert isinstance(widget, QWidget)
    return "\n".join(label.text() for label in widget.findChildren(QLabel))


def test_first_run_shows_the_assistant(qtbot: QtBot, isolated_data_dir: Path) -> None:
    from ispbench import config as config_module
    from ispbench import paths

    ctx = AppContext(LIGHT, config_module.Config(), paths.database_path())
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    assert window.wizard is not None
    assert window.top.currentWidget() is window.wizard


def test_someone_who_used_the_command_line_skips_the_assistant(
    qtbot: QtBot, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    ctx.config = ctx.config.with_(onboarded=False)
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    assert window.wizard is None
    assert ctx.config.onboarded


@pytest.mark.parametrize("tokens", [LIGHT, DARK], ids=["light", "dark"])
def test_every_screen_paints(
    qtbot: QtBot, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario], tokens: Tokens
) -> None:
    ctx.tokens = tokens
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    for key in ("home", "scenarios", "history", "compare", "settings"):
        window.show_screen(key)
        assert not window.grab().isNull()
    run = ctx.db.runs.select(limit=1)[0]
    for mode in ("result", "diagnosis", "detail"):
        window.open_run(run.id, mode)
        assert window.pages.currentWidget() is window.run_page
        assert not window.grab().isNull()


def test_home_shows_the_last_run_and_the_verdicts(
    window: MainWindow, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    window.home.refresh()
    shown = texts(window.home)
    assert "Cabo" in shown
    assert "Mbps" in shown
    assert "do plano" in shown  # the cable scenario has a plan
    for use in ("Navegação", "Vídeo em 4K", "Chamadas de vídeo", "Jogos online"):
        assert use in shown
    assert "Com base em 5 medições" in shown


def test_switching_the_active_scenario(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    _, wifi = two_scenarios
    index = window.switch.findData(wifi.id)
    window.switch.activated.emit(index)
    assert ctx.active_scenario() == wifi
    assert ctx.config.active_scenario == wifi.id
    assert "Wi-Fi da sala" in texts(window.home)


def test_result_page_explains_the_run(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    cable, _ = two_scenarios
    run = ctx.db.runs.select(scenario_id=cable.id, limit=1)[0]
    window.open_run(run.id, "result")
    shown = texts(window.run_page)
    assert "Sua conexão está boa" in shown
    assert "Onde está o gargalo" in shown
    for name in ("Download", "Upload", "Latência", "Estabilidade", "Perda", "Bufferbloat"):
        assert name in shown


def test_notes_are_saved(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QPushButton

    run = ctx.db.runs.select(limit=1)[0]
    window.open_run(run.id, "detail")
    title = window.run_page.findChildren(QLineEdit)[0]
    notes = window.run_page.findChildren(QPlainTextEdit)[0]
    title.setText("Depois de trocar o roteador")
    notes.setPlainText("Chovendo")
    save = next(b for b in window.run_page.findChildren(QPushButton) if b.text() == "Salvar")
    save.click()
    saved = ctx.db.runs.get(run.id)
    assert saved is not None
    assert saved.title == "Depois de trocar o roteador"
    assert saved.notes == "Chovendo"


def test_history_lists_every_run_and_opens_one(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    window.show_screen("history")
    page = window.history
    page.period_filter.setCurrentIndex(page.period_filter.count() - 1)  # Tudo
    assert page.model.rowCount() == 10
    page.scenario_filter.setCurrentIndex(page.scenario_filter.findData(two_scenarios[1].id))
    assert page.model.rowCount() == 5
    index = page.model.index(0, 1)
    page.table.doubleClicked.emit(index)
    assert window.pages.currentWidget() is window.run_page
    window.run_page.back.emit()
    assert window.pages.currentWidget() is window.history


def test_compare_concludes_and_warns(
    window: MainWindow, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    window.show_screen("compare")
    page = settle(window)
    assert page.answer is not None
    assert {s.name for s in page.answer.sides} == {"Cabo", "Wi-Fi da sala"}
    shown = texts(page)
    assert "Ainda é cedo para concluir" in shown  # both were measured on fewer than 5 days
    assert "Para que cada um serve" in shown


def test_compare_needs_two_scenarios(window: MainWindow, ctx: AppContext) -> None:
    from tests.factories import make_scenario

    ctx.db.scenarios.add(make_scenario(title="Só um"))
    window.show_screen("compare")
    assert "segundo cenário" in texts(settle(window))


def test_language_switch_rebuilds_in_english(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    from PySide6.QtWidgets import QComboBox

    reasons: list[str] = []
    window.rebuild_requested.connect(reasons.append)
    window.show_screen("settings")
    language = window.settings.findChildren(QComboBox)[0]
    language.setCurrentIndex(language.findData("en"))
    assert reasons == ["language"]
    assert ctx.config.language == "en"
    i18n.set_language("en")
    english = MainWindow(ctx)
    english.home.refresh()
    shown = texts(english.home)
    assert "What your internet is good for" in shown
    assert "Para que a sua internet serve" not in shown
    english.deleteLater()


def test_charts_can_be_read_as_tables(qtbot: QtBot) -> None:
    line = charts.LineChart(LIGHT, "ms", x_format=lambda x: f"{x:.0f} s")
    line.set_series([charts.Series("Internet", [(0, 10.0), (1, None), (2, 12.5)], "#000")])
    head, rows = line.rows()
    assert head == ["Quando", "Internet (ms)"]
    assert rows[1] == ["1 s", "—"]  # a lost probe is a dash, never 0
    grid = charts.WeekGrid(LIGHT)
    grid.set_cells({(0, 20): (0.5, 3)})
    assert grid.rows()[1] == [["Seg", "20h", "50%", "3"]]
    strip = charts.DotStrip(LIGHT, "Mbps")
    strip.set_groups([charts.Group("A", "#000", [1.0, 3.0, 2.0])])
    assert strip.rows()[1][0][3] == "2,0 Mbps"
    for widget in (line, grid, strip):
        qtbot.addWidget(widget)
        widget.resize(400, 220)
        assert not widget.grab().isNull()


def test_stylesheet_uses_the_tokens() -> None:
    css = stylesheet(DARK)
    assert DARK.background in css
    assert DARK.accent in css


def test_icon_is_a_valid_svg() -> None:
    assert ICON.read_text(encoding="utf-8").lstrip().startswith("<svg")
    assert not QIcon(str(ICON)).isNull()


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert gui_app.main(["--version"]) == 0
    assert "ISP Bench" in capsys.readouterr().out


def test_the_identity_font_loads(qtbot: QtBot) -> None:
    from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF

    from ispbench.gui import fonts

    assert fonts.load() == fonts.FAMILY
    assert {"Regular", "Medium", "SemiBold", "Bold"} <= set(QFontDatabase.styles(fonts.FAMILY))
    widths = []
    for weight in (QFont.Weight.Normal, QFont.Weight.Bold):
        font = QFont(fonts.FAMILY)
        font.setPixelSize(40)
        font.setWeight(weight)
        widths.append(QFontMetricsF(font).horizontalAdvance("ispbench"))
    assert widths[1] > widths[0]  # the weights really are different files


def test_single_window(tmp_path: Path) -> None:
    from ispbench.gui.single_instance import InstanceGuard

    first = InstanceGuard(tmp_path / "instance.json")
    assert not first.another_is_running()
    first.listen()
    knocked: list[bool] = []
    first.activate.connect(lambda: knocked.append(True))
    try:
        assert InstanceGuard(tmp_path / "instance.json").another_is_running()
    finally:
        first.close()
    assert not (tmp_path / "instance.json").exists()
    assert not InstanceGuard(tmp_path / "instance.json").another_is_running()


__all__ = ["Qt"]
