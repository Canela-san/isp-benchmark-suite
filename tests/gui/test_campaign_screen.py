"""The campaign screen: choosing, creating, watching, pausing and deleting."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QPushButton,
    QToolButton,
)
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench.campaigns import plan, service
from ispbench.campaigns.schedule import MemoryScheduler, SchedulerError
from ispbench.domain import Campaign, Scenario
from ispbench.gui import charts, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.campaign_editor import CampaignEditor
from ispbench.watch.autostart import MemoryAutostart

pytestmark = pytest.mark.gui


@pytest.fixture
def scheduler(ctx: AppContext) -> MemoryScheduler:
    found = MemoryScheduler()
    ctx.scheduler = lambda: found
    return found


@pytest.fixture
def campaign(
    ctx: AppContext, scheduler: MemoryScheduler, two_scenarios: tuple[Scenario, Scenario]
) -> Campaign:
    """Started five days ago, like the measurements of the seeds."""
    start = datetime.now().astimezone().date() - timedelta(days=5)
    made = service.create(
        ctx.db,
        scheduler,
        two_scenarios[0],
        title="Semana do cabo",
        times=plan.TIMES[3],
        days=14,
        speed_tests_per_day=1,
        starts_on=start.isoformat(),
    )
    ctx.db.conn.execute(
        "UPDATE run SET campaign_id = ? WHERE scenario_id = ?", (made.id, two_scenarios[0].id)
    )
    ctx.db.conn.execute(
        "UPDATE campaign SET created_at = ?", (f"{start - timedelta(days=1)}T12:00:00Z",)
    )
    found = ctx.db.campaigns.get(made.id)
    assert found is not None
    return found


def press(window: MainWindow, name: str) -> None:
    buttons = window.campaigns.findChildren(QPushButton)
    next(b for b in buttons if b.accessibleName() == name).click()


def test_the_first_campaign_is_one_choice_away(
    window: MainWindow,
    ctx: AppContext,
    scheduler: MemoryScheduler,
    two_scenarios: tuple[Scenario, Scenario],
) -> None:
    window.show_screen("campaigns")

    def accept() -> None:
        editor = QApplication.activeModalWidget()
        assert isinstance(editor, CampaignEditor)
        assert plan.parse_times(editor.times.text()) == plan.template("peak").times
        assert "GB" in editor.cost.text() or "MB" in editor.cost.text()
        editor.start.click()

    QTimer.singleShot(100, accept)
    press(window, "Escolher: Só o horário de pico")
    made = ctx.db.campaigns.list()
    assert len(made) == 1 and made[0].days == 14
    assert set(scheduler.tasks) == {made[0].id}
    assert window.campaigns.findChildren(charts.CoverageGrid)
    window.show_screen("home")
    assert any("0 de" in w.text() for w in window.home.findChildren(type(window.history.count)))


def test_the_editor_explains_what_it_cannot_accept(
    ctx: AppContext, window: MainWindow, qtbot: QtBot, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    editor = CampaignEditor(ctx, window)
    qtbot.addWidget(editor)
    editor.times.setText("8, 25")
    assert "25" in editor.error.text() and not editor.start.isEnabled()
    editor.times.setText("8, 20")
    assert editor.error.text() == "" and editor.start.isEnabled()
    assert editor.speed.count() == 3  # all, one, none
    assert "2 medições por dia" in editor.summary.text()


def test_every_half_hour_in_one_click(
    ctx: AppContext, window: MainWindow, qtbot: QtBot, scheduler: MemoryScheduler,
    two_scenarios: tuple[Scenario, Scenario],
) -> None:  # fmt: skip
    editor = CampaignEditor(ctx, window, "half-hour")
    qtbot.addWidget(editor)
    editor.show()
    assert editor.times.text() == "a cada 30 min"
    assert "48 medições por dia" in editor.summary.text()
    assert editor.speed.currentData() == 8 and not editor.limit.isVisible()
    ctx.save_config(ctx.config.with_(provider="ndt7"))
    editor._describe()
    assert editor.limit.isVisible() and "M-Lab" in editor.limit.text()
    # The note made the window taller, instead of squeezing the fields.
    QApplication.processEvents()
    assert editor.length.height() >= editor.length.sizeHint().height()
    assert editor.times.height() >= editor.times.sizeHint().height()
    editor.times.setText(", ".join([*plan.TIMES[48], "08:10"]))
    assert "48" in editor.error.text() and not editor.start.isEnabled()
    editor.times.setText("a cada hora")
    assert editor.error.text() == ""
    editor.start.click()
    assert editor.created is not None and editor.created.times == plan.TIMES[24]
    window.show_screen("campaigns")
    grid = window.campaigns.findChildren(charts.CoverageGrid)[0]
    assert not grid.grab().isNull()


def test_a_refused_schedule_is_told(
    ctx: AppContext,
    window: MainWindow,
    qtbot: QtBot,
    two_scenarios: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse() -> MemoryScheduler:
        raise SchedulerError("sem systemd")

    ctx.scheduler = refuse
    shown: list[str] = []
    monkeypatch.setattr(dialogs, "inform", lambda *a, **k: shown.append(a[2]))
    editor = CampaignEditor(ctx, window)
    qtbot.addWidget(editor)
    editor.start.click()
    assert shown == ["sem systemd"]
    assert ctx.db.campaigns.list() == [] and editor.created is None


def test_pause_continue_and_delete(
    window: MainWindow,
    ctx: AppContext,
    scheduler: MemoryScheduler,
    campaign: Campaign,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.show_screen("campaigns")
    press(window, "Pausar")
    assert scheduler.tasks == {}
    press(window, "Continuar")
    assert set(scheduler.tasks) == {campaign.id}
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    window.campaigns.delete(service.info(ctx.db, campaign))
    assert scheduler.tasks == {} and ctx.db.campaigns.list() == []
    assert ctx.db.runs.count() == 10  # what was measured stays


def test_a_dot_opens_its_run(window: MainWindow, campaign: Campaign, qtbot: QtBot) -> None:
    window.show_screen("campaigns")
    grid = window.campaigns.findChildren(charts.CoverageGrid)[0]
    slot = next(s for s in grid.found.slots.values() if s.run_id)
    wide, high = grid._cell()
    column, row = grid.found.days.index(slot.day), grid.found.times.index(slot.time)
    spot = QPointF(grid.LEFT + (column + 0.5) * wide, grid.TOP + (row + 0.5) * high)
    qtbot.mouseClick(grid, Qt.MouseButton.LeftButton, pos=spot.toPoint())
    assert window.run_page.run_id == slot.run_id
    window.run_page.back.emit()
    assert window.pages.currentWidget() is window.campaigns
    head, rows = grid.rows()
    assert len(head) == 3 and any("medida" in r[2] for r in rows)


@pytest.mark.parametrize("erase", ["scenario", "everything"])
def test_erasing_takes_the_timers_too(
    window: MainWindow,
    ctx: AppContext,
    scheduler: MemoryScheduler,
    campaign: Campaign,
    monkeypatch: pytest.MonkeyPatch,
    erase: str,
) -> None:
    monkeypatch.setattr(dialogs, "confirm_typed", lambda *a, **k: True)
    monkeypatch.setattr(dialogs, "inform", lambda *a, **k: None)
    scenario = ctx.db.scenarios.get(campaign.scenario_id)
    assert scenario is not None
    actions: dict[str, Callable[[], None]] = {
        "scenario": lambda: window.scenarios.delete(scenario, 5),
        "everything": window.settings._erase,
    }
    watch = MemoryAutostart()
    watch.install(["run"])
    ctx.autostart = lambda: watch
    alone = len(ctx.db.scenarios.list()) == 1
    actions[erase]()
    assert watch.installed() == (erase == "scenario" and not alone)
    assert scheduler.tasks == {}
    assert ctx.db.campaigns.list() == []


# --- all of them together -------------------------------------------------------------------------


def test_pause_everything_for_a_while(
    window: MainWindow, ctx: AppContext, campaign: Campaign, qtbot: QtBot
) -> None:
    window.show_screen("campaigns")
    [menu] = [
        b.menu() for b in window.campaigns.findChildren(QToolButton) if b.text() == "Pausar todas"
    ]
    assert menu is not None
    assert [a.text() for a in menu.actions()] == [
        "Por 1 hora", "Por 3 horas", "Até amanhã", "Até eu voltar",
    ]  # fmt: skip
    menu.actions()[-1].trigger()
    assert config_module.load().paused_until == config_module.BY_HAND  # what the timer reads
    texts = [w.text() for w in window.campaigns.findChildren(QLabel)]
    assert "Pausadas até você voltar" in texts
    assert not any("próxima" in t for t in texts)
    window.show_screen("home")
    assert any("pausadas até você voltar" in w.text() for w in window.home.findChildren(QLabel))
    window.show_screen("campaigns")
    press(window, "Voltar a medir")
    assert ctx.config.paused_until == ""
    assert any("próxima" in w.text() for w in window.campaigns.findChildren(QLabel))


def test_change_a_campaign_and_keep_what_it_measured(
    window: MainWindow, ctx: AppContext, scheduler: MemoryScheduler, campaign: Campaign,
    qtbot: QtBot,
) -> None:  # fmt: skip
    editor = CampaignEditor(ctx, window, campaign=campaign)
    qtbot.addWidget(editor)
    assert editor.name.text() == "Semana do cabo"
    assert editor.times.text() == "09:00, 15:00, 21:00"
    assert (editor.length.currentData(), editor.speed.currentData()) == (14, 1)
    assert not editor.scenario.isEnabled() and "Termina em" in editor.summary.text()
    editor.length.setCurrentIndex(editor.length.findData(3))
    assert not editor.start.isEnabled() and "já teria terminado" in editor.summary.text()
    editor.length.setCurrentIndex(editor.length.findData(30))
    editor.times.setText("a cada hora")
    editor.name.setText("")
    assert editor.name.placeholderText() == "Cabo · a cada hora"
    editor.start.click()
    changed = ctx.db.campaigns.get(campaign.id)
    assert changed is not None
    assert (len(changed.times), changed.days, changed.title) == (24, 30, "Cabo · a cada hora")
    assert set(scheduler.tasks) == {campaign.id}
    assert service.info(ctx.db, changed).coverage.done == 5


def test_the_rules_are_in_the_settings(
    window: MainWindow, ctx: AppContext, campaign: Campaign
) -> None:
    window.show_screen("campaigns")
    [rules] = [b for b in window.campaigns.findChildren(QToolButton) if "Regras" in b.text()]
    rules.click()
    page = window.settings
    assert window.pages.currentWidget() is page
    choices = {c.accessibleName(): c for c in page.findChildren(QComboBox)}
    quiet, start = choices["Horário sem teste de velocidade"], choices["Desde"]
    assert start.isHidden() or not start.parentWidget().isVisibleTo(page)
    quiet.setCurrentIndex(1)
    assert start.parentWidget().isVisibleTo(page)
    start.setCurrentIndex(start.findData("08:30"))
    limit = choices["Limite de internet por mês"]
    limit.setCurrentIndex(limit.findData(50.0))
    choices["Na bateria"].setCurrentIndex(2)
    [busy] = [b for b in page.findChildren(QCheckBox) if "usando a internet" in b.text()]
    busy.click()
    saved = config_module.load()
    assert (saved.quiet_days, saved.quiet_from, saved.monthly_limit_gb) == ("weekdays", "08:30", 50)
    assert (saved.battery, saved.wait_when_busy) == ("wait", False)


def test_the_window_follows_what_the_command_line_chose(
    window: MainWindow, ctx: AppContext, campaign: Campaign
) -> None:
    window.show_screen("campaigns")
    config_module.save(ctx.config.with_(paused_until=config_module.BY_HAND))
    ctx._look_outside()
    assert ctx.config.paused_until == config_module.BY_HAND
    assert any("Pausadas" in w.text() for w in window.campaigns.findChildren(QLabel))
