"""The campaign screen: choosing, creating, watching, pausing and deleting."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtWidgets import QApplication, QPushButton
from pytestqt.qtbot import QtBot

from ispbench.campaigns import plan, service
from ispbench.campaigns.schedule import MemoryScheduler, SchedulerError
from ispbench.domain import Campaign, Scenario
from ispbench.gui import charts, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.campaign_editor import CampaignEditor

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
    actions[erase]()
    assert scheduler.tasks == {}
    assert ctx.db.campaigns.list() == []
