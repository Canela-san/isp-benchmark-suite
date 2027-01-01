"""Somebody else measures, like a campaign: the app says so, follows it, and the person's own run
waits for its turn instead of being refused."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton, QWidget
from pytestqt.qtbot import QtBot

from ispbench.domain import Profile, RunBundle, Scenario
from ispbench.gui.context import AppContext
from ispbench.gui.going_card import GoingCard
from ispbench.gui.main_window import MainWindow
from ispbench.gui.measure import BUSY
from ispbench.gui.tray import Tray
from ispbench.runner import live
from ispbench.runner.live import Broadcast
from ispbench.runner.lock import RunLock
from tests.factories import make_campaign, make_run
from tests.gui.hand import Hand
from tests.gui.test_lan_screen import WIFI5, FakeRounds, page, pair
from tests.gui.test_map_screen import home, shown
from tests.homes import draw_home

__all__ = ["home", "page", "pair"]  # fixtures
pytestmark = pytest.mark.gui


class Somebody:
    """Another process that measures: the lock and what it tells, without the measuring."""

    def __init__(self, ctx: AppContext, scenario: Scenario, *, campaign: str | None = "Semana"):
        self.ctx, self.scenario = ctx, scenario
        self.lock = RunLock(ctx.db_path.with_name("run.lock"))
        self.campaign_id: str | None = None
        if campaign is not None:
            made = make_campaign(scenario.id, title=campaign)
            ctx.db.campaigns.add(made)
            self.campaign_id = made.id
        self.about = {
            "campaign_id": self.campaign_id, "campaign": campaign, "scenario_id": scenario.id,
            "scenario": scenario.title, "room": "Sala", "profile": "standard", "legs": 1,
        }  # fmt: skip
        self.run_id = make_run(scenario.id).id
        self.told: Broadcast | None = None

    def begin(self, **about: object) -> None:
        self.lock.acquire()
        self.told = Broadcast(self.lock, {**self.about, **about}).__enter__()
        self.tell("run_started", run_id=self.run_id, planned_s=240, profile="standard")

    def tell(self, event: str, **fields: Any) -> None:
        assert self.told is not None
        self.told.tell({"event": event, "t_ms": 1000, **fields})
        self.ctx.going.look()

    def answers(self, *milliseconds: float) -> None:
        for rtt in milliseconds:
            self.tell("latency", target="cloudflare", probe="icmp", ip_version=4, rtt_ms=rtt)
        self.tell("phase_started", phase="idle")  # a story with something new is written at once

    def end(self, status: str | None = "ok", *, kept: bool = True) -> None:
        if kept:
            run = make_run(self.scenario.id, id=self.run_id, campaign_id=self.campaign_id)
            self.ctx.db.runs.add(RunBundle(run=run))
        if status is not None:
            self.tell("finished", run_id=self.run_id, status=status)
        self.leave()
        self.ctx.going.look()

    def leave(self) -> None:
        if self.told is not None:
            self.told.__exit__(None, None, None)
            self.told = None
        self.lock.release()


@pytest.fixture
def somebody(ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]) -> Iterator[Somebody]:
    found = Somebody(ctx, two_scenarios[0])
    yield found
    found.leave()


@pytest.fixture
def started(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """What the window asks to measure, without measuring."""
    asked: list[list[str]] = []
    monkeypatch.setattr(window.measuring.process, "start", asked.append)
    return asked


def card(screen: QWidget) -> GoingCard:
    return next(c for c in screen.findChildren(GoingCard) if c.isVisibleTo(screen))


def press(screen: QWidget, text: str) -> None:
    next(b for b in screen.findChildren(QPushButton)
         if b.text().strip() == text and b.isVisibleTo(screen)).click()  # fmt: skip


def test_the_app_says_that_a_campaign_is_measuring(window: MainWindow, somebody: Somebody) -> None:
    assert not window.live.isVisible()
    assert not any(c.isVisible() for c in window.home.findChildren(GoingCard))
    somebody.begin()
    somebody.answers(7.0)
    told = card(window.home)
    assert told.who.text() == "A campanha “Semana” está medindo"
    assert told.doing.text() == "Medindo a latência, faltam cerca de 4 min"
    assert window.live.isVisible() and "Campanha medindo" in window.live.text()
    assert "Semana" in window.live.toolTip()
    somebody.end()
    assert not told.isVisible() and not window.live.isVisible()
    assert "“Semana” terminou de medir" in window.toast.text.text()


def test_following_it_until_the_result(window: MainWindow, somebody: Somebody) -> None:
    somebody.begin(legs=2)
    somebody.tell("connection_started", index=1, of=2, name="Cabo")
    somebody.answers(7.0, 8.0)
    assert card(window.home).doing.text().startswith("Cabo (1 de 2), medindo a latência")
    press(window.home, "Acompanhar")
    screen = window.measuring
    assert window.pages.currentWidget() is screen
    assert not window.live.isVisible()  # already there
    assert "Semana" in screen.kicker.text() and "Sala" in screen.heading.text()
    assert screen.value.text() == "8,0 ms"
    assert [y for _, y in screen.chart.series[0].points] == [7.0, 8.0]
    somebody.tell("phase_started", phase="download")
    somebody.tell("throughput", direction="download", mbps=310.0)
    somebody.tell("phase_finished", phase="download")
    assert screen.value.text() == "310 Mbps" and "Download" in screen.steps.text()
    somebody.tell("waiting", mbps=12.0, waited_s=5)
    assert "ficar livre: 12,0 Mbps" in screen.caption.text()
    somebody.end()
    assert window.pages.currentWidget() is window.run_page
    assert window.run_page.run_id == somebody.run_id


def test_nothing_is_cut_in_a_narrow_window(window: MainWindow, somebody: Somebody) -> None:
    """By Wi-Fi there are nine steps, and the line with them breaks."""
    window.resize(980, 700)
    somebody.begin()
    somebody.tell("context", wifi={"standard": "wifi6", "band_ghz": 5.0}, interface="wlan0")
    window.watch()
    window.start_measurement("test")
    QApplication.processEvents()
    screen = window.measuring
    assert "Redes" in screen.steps.text()
    assert screen.widget().width() <= screen.viewport().width()


def test_a_window_that_opens_in_the_middle_shows_it_all(
    qtbot: QtBot, ctx: AppContext, somebody: Somebody
) -> None:
    somebody.begin()
    somebody.answers(7.0, 9.0)
    other = MainWindow(ctx)
    qtbot.addWidget(other)
    other.show()
    other.watch()
    assert other.measuring.value.text() == "9,0 ms"
    assert len(other.measuring.chart.series[0].points) == 2
    somebody.answers(11.0)
    assert len(other.measuring.chart.series[0].points) == 3  # and nothing twice
    other.shut_down()


def test_the_persons_run_waits_for_its_turn(
    window: MainWindow, somebody: Somebody, started: list[list[str]]
) -> None:
    somebody.begin()
    window.start_measurement("test")
    assert started == [] and window.pages.currentWidget() is window.measuring
    assert window.measuring.turn.isVisible()
    assert "começa sozinha" in window.measuring.turn_text.text()
    somebody.end()
    assert len(started) == 1 and "--scenario" in started[0]
    assert (
        window.pages.currentWidget() is window.measuring and not window.measuring.turn.isVisible()
    )
    assert window.measuring.cancel_button.isVisible()


def test_waiting_somewhere_else_does_not_pull_the_person_back(
    window: MainWindow, somebody: Somebody, started: list[list[str]]
) -> None:
    somebody.begin()
    window.start_measurement("diagnosis")
    window.show_screen("history")
    somebody.end()
    assert started[0][started[0].index("--profile") + 1] == str(Profile.QUICK)
    assert window.pages.currentWidget() is window.history


def test_giving_up_the_turn(
    window: MainWindow, somebody: Somebody, started: list[list[str]]
) -> None:
    somebody.begin()
    window.start_measurement("test")
    press(window.measuring, "Desistir da minha")
    assert not window.measuring.turn.isVisible()
    somebody.end()
    assert started == [] and window.pages.currentWidget() is window.run_page


def test_measuring_in_the_place_of_the_campaign(
    window: MainWindow, somebody: Somebody, started: list[list[str]]
) -> None:
    somebody.begin()
    window.start_measurement("test")
    press(window.measuring, "Medir agora")
    asked = live.stop_path(somebody.lock.path)
    assert asked.read_text(encoding="utf-8") == somebody.lock.key
    assert not window.measuring.instead_button.isEnabled()
    somebody.end("cancelled")
    assert len(started) == 1


def test_somebody_else_began_in_the_same_second(
    window: MainWindow, somebody: Somebody, started: list[list[str]]
) -> None:
    """The command line refuses, and instead of an error the person gets the turn."""
    window.start_measurement("test")
    assert len(started) == 1
    somebody.begin()
    window.measuring._on_ended(BUSY, "Erro: já há uma medição em andamento")
    assert window.measuring.turn.isVisible() and window.measuring.following
    somebody.end()
    assert len(started) == 2


def test_one_that_died_is_told(window: MainWindow, somebody: Somebody) -> None:
    somebody.begin()
    window.watch()
    somebody.end(None, kept=False)
    assert window.pages.currentWidget() is window.home
    assert "parou antes do fim" in window.toast.text.text()


def test_a_run_of_the_command_line_has_no_campaign(
    window: MainWindow, ctx: AppContext, two_scenarios: tuple[Scenario, Scenario]
) -> None:
    other = Somebody(ctx, two_scenarios[1], campaign=None)
    other.begin()
    try:
        assert card(window.home).who.text() == "Uma medição está em andamento"
        assert window.live.text().strip() == "Medindo… ver"
        window.show_screen("campaigns")
        assert not any(c.isVisible() for c in window.campaigns.findChildren(GoingCard))
    finally:
        other.leave()


def test_each_campaign_says_it_is_the_one(window: MainWindow, somebody: Somebody) -> None:
    other = make_campaign(somebody.scenario.id, title="Outra")
    somebody.ctx.db.campaigns.add(other)
    window.show_screen("campaigns")
    somebody.begin()
    seen = [c for c in window.campaigns.findChildren(GoingCard) if c.isVisible()]
    assert [c.campaign for c in seen] == [somebody.campaign_id]
    assert seen[0].who.text() == "Medindo agora"


def test_what_erases_waits_too(
    window: MainWindow, somebody: Somebody, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[str] = []
    monkeypatch.setattr("ispbench.gui.dialogs.inform", lambda *a, **_: told.append(a[1]))
    somebody.begin()
    window.settings._erase()
    assert told == ["Uma medição está em andamento"]
    assert somebody.ctx.db.scenarios.count() == 2


def test_a_place_of_the_map_waits_for_its_turn(
    window: MainWindow, ctx: AppContext, home: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Somebody(ctx, home)
    found = shown(window)
    asked: list[list[str]] = []
    monkeypatch.setattr(found.measuring, "start", asked.append)
    Hand(found.canvas).click((7.5, 2))
    try:
        other.begin()
        assert found.side.go.isEnabled()
        assert "a sua começa quando ela terminar" in found.side.place_text.text()
        found.side.go.click()
        assert asked == [] and found.side.place_name.text().startswith("Em seguida: ")
        assert found.side.instead_button.isVisible() and not found.side.go.isVisible()
        found.side.cancel_button.click()
        assert found.side.go.isVisible() and not found.side.instead_button.isVisible()
        found.side.go.click()
        other.end()
        assert len(asked) == 1
        assert not found.side.instead_button.isVisible()
    finally:
        other.leave()


def test_the_campaign_was_faster_than_the_map(
    window: MainWindow, ctx: AppContext, home: Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Somebody(ctx, home)
    found = shown(window)
    asked: list[list[str]] = []
    monkeypatch.setattr(found.measuring, "start", asked.append)
    Hand(found.canvas).click((7.5, 2))
    found.side.go.click()
    try:
        other.begin()
        found.measuring._ended(BUSY, "Erro: já há uma medição em andamento")
        assert found.side.place_name.text().startswith("Em seguida: ")
        found.side.instead_button.click()
        assert live.stop_path(other.lock.path).exists()
        other.end("cancelled")
        assert len(asked) == 2
    finally:
        other.leave()


def test_a_round_of_the_home_network_waits(
    page: Any, pair: tuple[Scenario, Scenario], ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Somebody(ctx, pair[0])
    rounds = FakeRounds(page, monkeypatch)
    page.start()
    try:
        other.begin()
        page._connection_seen(WIFI5)
        assert rounds.asked == [] and "começa em seguida" in page.round_text.text()
        other.end()
        assert len(rounds.asked) == 1
    finally:
        other.leave()


def test_the_icon_near_the_clock_says_it_too(
    window: MainWindow, ctx: AppContext, somebody: Somebody
) -> None:
    tray = Tray(lambda: ctx)
    tray.listen(ctx)
    assert "Semana" not in tray.icon.toolTip()
    somebody.begin()
    assert "A campanha “Semana” está medindo" in tray.icon.toolTip()
    tray.fill()
    assert "Acompanhar a medição em andamento" in [a.text() for a in tray.menu.actions()]
    somebody.end()
    assert "Semana" not in tray.icon.toolTip()
    tray.close()


def test_erasing_everything_with_the_real_question(
    window: MainWindow, ctx: AppContext, somebody: Somebody
) -> None:
    """The box about the plan goes away with the window of the question; the answer stays."""
    ctx.db.plans.save(draw_home())
    somebody.begin()
    somebody.end()
    window.show_screen("settings")

    def answer() -> None:
        dialog = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog))
        assert dialog.findChildren(QLabel)
        field = dialog.findChild(QLineEdit)
        assert field is not None
        field.setText("apagar")
        press(dialog, "Apagar tudo")

    QTimer.singleShot(0, answer)
    window.settings._erase()
    assert ctx.db.scenarios.count() == 0 and len(ctx.db.plans.list()) == 1
    assert not live.live_path(somebody.lock.path).exists()


def test_the_choices_follow_a_replaced_window(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, somebody: Somebody,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Another theme is another window, and the turn goes along."""
    somebody.begin()
    window.start_measurement("test")
    other = MainWindow(ctx)
    qtbot.addWidget(other)
    other.show()
    other.take_over(window)
    window.shut_down()  # and it only goes away on the next turn of the event loop
    asked: list[list[str]] = []
    for each in (window, other):
        monkeypatch.setattr(each.measuring.process, "start", asked.append)
    assert other.measuring.turn.isVisibleTo(other.measuring)
    somebody.end()
    assert len(asked) == 1
    other.shut_down()
