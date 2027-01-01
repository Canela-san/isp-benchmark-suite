"""What tells more at a glance: where a number is among the usual ones, what happened while the
app was closed, how each scenario goes, and the ways from one place to the other."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel, QToolButton, QWidget
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench.domain import Medium, Outage, Place, Profile, Scenario, new_id
from ispbench.domain.clock import format_utc
from ispbench.gui import run_card, takeaway
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.small_drawings import Spark, UsualStrip, usual_text
from ispbench.gui.theme import LIGHT
from ispbench.measured import measured
from ispbench.usual import Usual, pulse

pytestmark = pytest.mark.gui

LATELY = Usual("download_mbps", 380, 430, 470, 500, 40)


def said(root: QWidget) -> str:
    QApplication.processEvents()  # Qt shows a new widget on the next turn
    return "\n".join(x.text() for x in root.findChildren(QLabel) if x.isVisibleTo(root))


def hours_ago(hours: float) -> str:
    return format_utc(datetime.now(UTC) - timedelta(hours=hours))


@pytest.fixture
def busy_home(ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]) -> Scenario:
    """Ten runs before the night, four during it, and a fall of the ISP."""
    cable = two_scenarios[0]
    template = ctx.db.runs.bundle(ctx.db.runs.select(scenario_id=cable.id)[0].id, samples=True)
    assert template is not None
    for hours in (*range(30, 50, 2), 8, 6, 4, 2):
        run = replace(template.run, id=new_id(), started_at=hours_ago(hours), title=f"h{hours}",
                      profile=Profile.STANDARD)  # fmt: skip
        ctx.db.runs.add(replace(template, run=run))
    ctx.db.outages.save(Outage(id=new_id(), scenario_id=cable.id, started_at=hours_ago(5),
                               ended_at=hours_ago(4.75), place=Place.ISP))  # fmt: skip
    return cable


# --- the usual ------------------------------------------------------------------------------------


def test_the_strip_says_where_the_number_is(qtbot: QtBot) -> None:
    assert usual_text(LATELY, "Mbps") == "seu normal: 430 a 470 Mbps"
    assert usual_text(replace(LATELY, high=430.2), "Mbps") == "seu normal: 430 Mbps"
    told = []
    for value in (200.0, 450.0, 700.0):
        strip = UsualStrip(LIGHT, LATELY, value, "Mbps")
        qtbot.addWidget(strip)
        strip.resize(200, 14)
        assert 0 < strip.place(value) < 200 and 0 < strip.place(LATELY.low) < strip.place(470)
        strip.grab()
        told.append(strip.where)
    assert told == ["abaixo do normal daqui", "dentro do normal daqui", "acima do normal daqui"]
    still = UsualStrip(LIGHT, Usual("download_mbps", 9, 9, 9, 9, 8), 9, "Mbps")
    qtbot.addWidget(still)
    assert still.place(9) == still.width() / 2


def test_the_result_says_what_is_usual(window: MainWindow, busy_home: Scenario) -> None:
    ctx = window.ctx
    last = ctx.db.runs.select(scenario_id=busy_home.id)[0]
    window.open_run(last.id)
    strips = window.run_page.findChildren(UsualStrip)
    assert {s.found.metric for s in strips} >= {"download_mbps", "upload_mbps", "latency_ms"}
    assert "seu normal" in said(window.run_page)
    window.home.refresh()
    assert "seu normal" in said(window.home)


def test_a_line_with_the_last_ones(qtbot: QtBot) -> None:
    line = Spark("#0072B2", "#FFFFFF", [500, 510, 490, 505], "Os últimos 4")
    qtbot.addWidget(line)
    line.resize(200, 34)
    points = line.points()
    assert [p.x() for p in points] == sorted(p.x() for p in points)
    # A swing of 4% does not look like a fall.
    assert max(p.y() for p in points) - min(p.y() for p in points) <= 34
    line.grab()
    for few in ([], [3.0]):
        line.values = few
        assert line.points() == []
        line.grab()


def test_each_scenario_says_how_it_goes(window: MainWindow, busy_home: Scenario) -> None:
    window.show_screen("scenarios")
    lately = pulse(window.ctx.db, busy_home.id)
    assert lately is not None and lately.downloads and lately.connection == ""
    assert len(window.scenarios.findChildren(Spark)) == 2
    assert "Latência" in said(window.scenarios)


# --- the time away --------------------------------------------------------------------------------


def test_what_happened_while_the_app_was_closed(
    window: MainWindow, ctx: AppContext, busy_home: Scenario, qtbot: QtBot
) -> None:
    assert "Enquanto você esteve fora" not in said(window.home)
    ctx.came_back(hours_ago(10))
    window.home.refresh()
    text = said(window.home)
    assert "Enquanto você esteve fora" in text and "15 min sem internet" in text
    found = ctx.meanwhile(busy_home)
    assert found is not None and (found.runs, found.falls) == (4, 1)
    done = next(x for x in window.home.findChildren(QToolButton) if x.text() == "Entendi")
    done.click()
    assert "Enquanto você esteve fora" not in said(window.home)
    assert config_module.load().seen_at > hours_ago(1)


def test_a_moment_away_is_not_told(window: MainWindow, busy_home: Scenario) -> None:
    window.ctx.came_back(hours_ago(2.5))
    window.home.refresh()
    assert window.ctx.meanwhile(busy_home) is None


def test_the_app_left_open_overnight_tells_it_too(
    window: MainWindow, busy_home: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    del busy_home
    front = [False]
    monkeypatch.setattr(MainWindow, "isActiveWindow", lambda _: front[0])
    window.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert window._left_at
    window._left_at = hours_ago(10)
    front[0] = True
    window.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert "Enquanto você esteve fora" in said(window.home) and window._left_at == ""


def test_closing_writes_down_when(window: MainWindow, ctx: AppContext) -> None:
    assert ctx.config.seen_at == ""
    window._left_at = left = hours_ago(5)  # the computer turns off hours after the last look
    window.close()
    assert config_module.load().seen_at == left


# --- from one place to the other ------------------------------------------------------------------


def test_from_one_run_to_the_next(window: MainWindow, busy_home: Scenario, qtbot: QtBot) -> None:
    runs = window.ctx.db.runs.select(scenario_id=busy_home.id)
    window.open_run(runs[2].id)
    page = window.run_page
    assert page.older is not None and page.older.id == runs[3].id
    assert page.newer is not None and page.newer.id == runs[1].id
    qtbot.keyClick(page, Qt.Key.Key_Left)
    assert page.run_id == runs[3].id
    for _ in range(9):
        qtbot.keyClick(page, Qt.Key.Key_Right)
    assert page.run_id == runs[0].id and page.newer is None


def test_through_what_the_history_shows(window: MainWindow, busy_home: Scenario) -> None:
    window.show_screen("history")
    wanted = {"h8", "h4", "h2"}
    few = [r for r in window.ctx.db.runs.select(scenario_id=busy_home.id) if r.title in wanted]
    window.history.show_only([r.id for r in few], "três")
    window.open_run(few[1].id)
    page = window.run_page
    assert page.newer is not None and page.newer.title == "h2"
    assert page.older is not None and page.older.title == "h8"


def test_back_to_where_one_was(window: MainWindow, busy_home: Scenario, qtbot: QtBot) -> None:
    run = window.ctx.db.runs.select(scenario_id=busy_home.id)[0]
    window.show_screen("history")
    window.open_run(run.id)
    window.show_screen("outages")
    places = []
    for how in ("key", "mouse", "key", "key"):
        if how == "key":
            window.go_back()
        else:
            qtbot.mouseClick(window.pages.currentWidget(), Qt.MouseButton.BackButton,
                             pos=QPoint(5, 5))  # fmt: skip
        places.append(window._current())
    assert places == ["run", "history", "home", "home"]


def test_testing_from_anywhere(
    window: MainWindow, busy_home: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    del busy_home
    asked = []
    monkeypatch.setattr(window.measuring, "start", lambda *a, **k: asked.append(a[2]))
    window.show_screen("tools")
    window.test_now()
    assert asked == ["test"] and window._current() == "measuring"


# --- to send to somebody --------------------------------------------------------------------------


def test_a_result_in_words_and_as_a_picture(
    window: MainWindow, busy_home: Scenario, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = window.ctx
    named = replace(busy_home, title="Casa da praia", location_label="Rua das Flores",
                    isp_name="Operadora A")  # fmt: skip
    ctx.db.scenarios.update(named)
    item = measured(ctx.db, scenario_id=named.id)[0]
    text = run_card.run_text(item, named)
    assert "Operadora A" in text and "Download" in text and "do plano" in text
    assert "praia" not in text and "Flores" not in text  # the home is nobody's business
    window.open_run(item.metrics.run_id)
    bundle = ctx.db.runs.bundle(item.metrics.run_id, samples=True)
    assert bundle is not None
    window.run_page._share(bundle, "text")
    assert QGuiApplication.clipboard().text() == text
    window.run_page._share(bundle, "picture")
    assert QGuiApplication.clipboard().image().width() == run_card.WIDTH
    target = tmp_path / "resultado.png"
    monkeypatch.setattr("ispbench.gui.pages.run.ask_path", lambda *_: target)
    monkeypatch.setattr(takeaway.desktop, "open_path", lambda _: True)
    window.run_page._share(bundle, "file")
    ctx.chores.settle()
    assert target.read_bytes().startswith(b"\x89PNG")


def test_the_picture_of_a_run_without_speed_nor_isp(
    window: MainWindow, busy_home: Scenario
) -> None:
    item = measured(window.ctx.db, scenario_id=busy_home.id)[0]
    slow = replace(item, metrics=replace(item.metrics, download_mbps=None, upload_mbps=None))
    nameless = replace(busy_home, isp_name=None, plan_down_mbps=None, medium=Medium.ANY)
    for scenario in (nameless, None):
        assert "Download" not in run_card.run_text(slow, scenario)
        assert not run_card.run_picture(slow, scenario).isNull()
