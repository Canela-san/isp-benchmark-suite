"""The Quedas screen: turning the watch on, what it sees now, and what it saw."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QLabel, QToolButton

from ispbench import config as config_module
from ispbench.domain import Medium, Outage, Place, Scenario, WatchSpan, new_id
from ispbench.domain.clock import format_utc
from ispbench.gui import dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.widgets import MetricTile
from ispbench.watch import state as state_module
from ispbench.watch.autostart import MemoryAutostart
from ispbench.watch.state import State, Status

pytestmark = pytest.mark.gui


@pytest.fixture
def autostart(ctx: AppContext) -> MemoryAutostart:
    found = MemoryAutostart()
    ctx.autostart = lambda: found
    return found


def words(window: MainWindow) -> str:
    return " | ".join(w.text() for w in window.outages.findChildren(QLabel))


def fell(
    ctx: AppContext, scenario: Scenario, days_ago: float, seconds: float, place: Place,
    medium: Medium = Medium.ETHERNET,
) -> Outage:  # fmt: skip
    start = datetime.now(UTC) - timedelta(days=days_ago)
    outage = Outage(
        id=new_id(), scenario_id=scenario.id, started_at=format_utc(start),
        ended_at=format_utc(start + timedelta(seconds=seconds)), place=place, medium=medium,
    )  # fmt: skip
    ctx.db.outages.save(outage)
    return outage


@pytest.fixture
def week(ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]) -> Scenario:
    """Ten days watched by the cable, with three falls."""
    scenario = two_scenarios[0]
    now = datetime.now(UTC)
    ctx.db.outages.save_span(
        WatchSpan(
            id=new_id(), scenario_id=scenario.id, started_at=format_utc(now - timedelta(days=10)),
            ended_at=format_utc(now), medium=Medium.ETHERNET,
        )
    )  # fmt: skip
    fell(ctx, scenario, 9, 30, Place.ISP)
    fell(ctx, scenario, 2, 600, Place.ISP)
    fell(ctx, scenario, 1, 90, Place.HOME)
    ctx.set_active(scenario.id)
    ctx.data_changed.emit()
    return scenario


def test_turning_it_on_and_off(
    window: MainWindow, ctx: AppContext, autostart: MemoryAutostart,
    two_scenarios: tuple[Scenario, Scenario],
) -> None:  # fmt: skip
    ctx.set_active(two_scenarios[1].id)
    window.show_screen("outages")
    page = window.outages
    assert "O vigia está desligado" in words(window)
    assert "Vai vigiar: Wi-Fi da sala" in words(window)
    page.turn_on_button.click()
    assert autostart.arguments == ("run",)
    assert config_module.load().watch_scenario == two_scenarios[1].id
    assert "O vigia está começando" in words(window)
    page.notify.setCurrentIndex(page.notify.findData("daily"))
    assert config_module.load().watch_notify == "daily"
    page.turn_off()
    assert not autostart.installed() and "O vigia está desligado" in words(window)


def test_the_screen_follows_what_it_sees(
    window: MainWindow, ctx: AppContext, autostart: MemoryAutostart, week: Scenario
) -> None:
    autostart.install(["run"])
    window.show_screen("outages")
    now = time.time()
    state_module.write(State(Status.OK, now, since=now - 3 * 86_400, scenario_id=week.id))
    window.outages._look()
    assert "Vigiando há 3 dias" in words(window) and "Cabo. A internet está" in words(window)
    state_module.write(
        State(Status.DOWN, now, since=now, scenario_id=week.id, down_since=now - 60, place="isp")
    )
    window.outages._look()
    assert "Sem internet desde" in words(window) and "da operadora ou da linha" in words(window)
    state_module.write(State(Status.OK, now - 500, scenario_id=week.id))  # killed
    window.outages._look()
    assert "O vigia está começando" in words(window)


def test_the_numbers_and_the_days(
    window: MainWindow, ctx: AppContext, autostart: MemoryAutostart, week: Scenario
) -> None:
    window.show_screen("outages")
    page = window.outages
    tiles = [t.value.text() for t in page.findChildren(MetricTile)]
    # 630 seconds of ten days, without the ones the router was down: 99.927%.
    assert tiles == ["99,93%", "3", "12 min", "10 min"]
    assert "2 da operadora, 1 do Wi-Fi ou do roteador" in words(window)
    assert len(page.chart.days) == 11
    found = []
    for index, day in enumerate(page.chart.days):
        for a, b, fall in day.falls:
            at = page.chart._mark(index, a, b, fall.outage.place).center()
            assert page.chart.fall_at(QPointF(at.x() + 3, at.y())) is fall
            found.append(fall.outage.place)
    assert found == [Place.HOME, Place.ISP, Place.ISP]
    head, rows = page.chart.rows()
    assert len(head) == 4 and rows[1][2] == "1"
    page.period_combo.setCurrentIndex(0)
    assert [t.value.text() for t in page.findChildren(MetricTile)][1] == "2"
    window.show_screen("home")
    text = " | ".join(w.text() for w in window.home.findChildren(QLabel))
    assert "2 quedas em 7 dias" in text


def test_only_the_cable_leaves_the_wifi_out(
    window: MainWindow, ctx: AppContext, autostart: MemoryAutostart, week: Scenario
) -> None:
    now = datetime.now(UTC)
    ctx.db.outages.save_span(
        WatchSpan(
            id=new_id(), scenario_id=week.id, started_at=format_utc(now - timedelta(days=12)),
            ended_at=format_utc(now - timedelta(days=11)), medium=Medium.WIFI,
        )
    )  # fmt: skip
    fell(ctx, week, 11.5, 3600, Place.ISP, Medium.WIFI)
    ctx.data_changed.emit()
    window.show_screen("outages")
    page = window.outages
    assert [t.value.text() for t in page.findChildren(MetricTile)][1] == "4"
    ctx.save_config(ctx.config.with_medium(week.id, "ethernet"))
    page.refresh()
    assert [t.value.text() for t in page.findChildren(MetricTile)][1:3] == ["3", "12 min"]


def test_what_was_not_an_outage_goes_away(
    window: MainWindow, ctx: AppContext, autostart: MemoryAutostart, week: Scenario,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    window.show_screen("outages")
    menus = [
        b.menu() for b in window.outages.findChildren(QToolButton)
        if b.accessibleName().startswith("Mais ações para a queda")
    ]  # fmt: skip
    assert len(menus) == 3 and menus[0] is not None
    menus[0].actions()[0].trigger()
    assert [o.place for o in ctx.db.outages.list(week.id)] == [Place.ISP, Place.ISP]
    shown: list[object] = []
    monkeypatch.setattr(dialogs, "show_rows", lambda *args: shown.append(args))
    for hour in range(15):
        fell(ctx, week, 3 + hour / 24, 10, Place.ISP)
    ctx.data_changed.emit()
    [see_all] = [
        b for b in window.outages.findChildren(QToolButton) if b.text().startswith("Ver todas")
    ]
    assert see_all.text() == "Ver todas: 17 quedas"
    see_all.click()
    assert len(shown) == 1
