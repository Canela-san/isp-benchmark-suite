"""The home-network screen: being the partner, and the guided rounds between two scenarios."""

from __future__ import annotations

import threading
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from ispbench.domain import (
    Direction,
    Medium,
    Profile,
    ResultStatus,
    RunBundle,
    Scenario,
    ThroughputKind,
    ThroughputTest,
    WifiStandard,
)
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.lan import LanPage
from ispbench.lan import guide
from ispbench.lan.client import Partner
from ispbench.netinfo import NetContext
from ispbench.netinfo.wifi import WifiInfo
from tests.factories import make_run, make_scenario
from tests.gui.conftest import settle

pytestmark = pytest.mark.gui

WIFI5 = NetContext(
    os="Linux",
    interface="wlan0",
    iface_kind=Medium.WIFI,
    wifi=WifiInfo(standard=WifiStandard.WIFI5, freq_mhz=5180, rssi_dbm=-60.0),
)
WIFI6E = replace(WIFI5, wifi=WifiInfo(standard=WifiStandard.WIFI6E, freq_mhz=6135))
CABLE = NetContext(os="Linux", interface="eth0", iface_kind=Medium.ETHERNET, link_mbps=1000.0)


@pytest.fixture
def pair(ctx: AppContext) -> tuple[Scenario, Scenario]:
    old = make_scenario(
        title="Wi-Fi 5", medium=Medium.WIFI, wifi_standard=WifiStandard.WIFI5, wifi_band_ghz=5.0
    )
    new = make_scenario(
        title="Wi-Fi 6E", medium=Medium.WIFI, wifi_standard=WifiStandard.WIFI6E, wifi_band_ghz=6.0
    )
    ctx.db.scenarios.add(old)
    ctx.db.scenarios.add(new)
    ctx.set_active(old.id)
    return old, new


@pytest.fixture
def page(
    window: MainWindow, pair: tuple[Scenario, Scenario], monkeypatch: pytest.MonkeyPatch
) -> LanPage:
    """The screen with a partner found and its code typed; nothing touches the network."""
    found = window.lan
    monkeypatch.setattr(found.background, "search", lambda: None)
    monkeypatch.setattr(found.background, "look", lambda: None)
    window.show_screen("lan")
    found._partners_found([Partner("192.168.0.10", 47815, "sala", "ethernet")])
    found.code.setText("482 913")
    return found


class FakeRounds:
    """Stands for the measuring process: each start saves a run, faster on the newer Wi-Fi."""

    def __init__(self, page: LanPage, monkeypatch: pytest.MonkeyPatch, *, works: bool = True):
        self.page = page
        self.works = works
        self.asked: list[list[str]] = []
        monkeypatch.setattr(page.process, "start", self.start)

    def start(self, arguments: list[str]) -> None:
        self.asked.append(arguments)
        page = self.page
        scenario = page.ctx.db.scenarios.get(arguments[arguments.index("--scenario") + 1])
        assert scenario is not None
        if not self.works:
            page.process.run_id = None
            page._run_ended(5, "Erro: o código não confere")
            return
        speed = (900.0 if scenario.wifi_band_ghz == 6.0 else 420.0) + len(self.asked)
        tests = tuple(
            ThroughputTest(
                kind=ThroughputKind.LAN,
                provider="lan",
                direction=direction,
                status=ResultStatus.OK,
                mbps_p50=speed,
            )
            for direction in Direction
        )
        run = make_run(scenario.id, profile=Profile.LAN)
        page.ctx.db.runs.add(RunBundle(run=run, throughput=tests))
        page.process.run_id = run.id
        page._run_ended(0, "")


def test_nothing_starts_without_a_partner_and_a_code(page: LanPage) -> None:
    assert page.start_button.isEnabled()
    page.code.setText("48")
    assert not page.start_button.isEnabled()
    page.code.setText("482-913")
    assert page.start_button.isEnabled()
    page._partners_found([])
    assert not page.address.isHidden() and not page.start_button.isEnabled()
    page.address.setText("192.168.0.77")
    assert page.start_button.isEnabled()


def test_the_rounds_alternate_and_wait_for_the_right_wifi(
    window: MainWindow,
    page: LanPage,
    pair: tuple[Scenario, Scenario],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rounds = FakeRounds(page, monkeypatch)
    page.second.setCurrentIndex(page.second.findData(pair[1].id))
    page.start()
    assert page.running and window.ctx.measuring()
    page._connection_seen(WIFI6E)  # still on the other network
    assert rounds.asked == []
    assert "Wi-Fi 5 (5 GHz)" in page.round_text.text()
    assert page.go.isHidden()
    for _ in range(guide.ROUNDS_EACH):
        page._connection_seen(WIFI5)
        page._connection_seen(WIFI5)  # the second look asks to change, it does not measure
        page._connection_seen(WIFI6E)
        page._connection_seen(WIFI6E)
    order = [a[a.index("--scenario") + 1] for a in rounds.asked]
    assert order == [pair[0].id, pair[1].id] * guide.ROUNDS_EACH
    assert rounds.asked[0][-4:] == ["--partner", "192.168.0.10:47815", "--code", "482913"]
    assert not page.running
    assert "Wi-Fi 6E é melhor" in page.round_text.text()
    page.see.click()
    assert window.pages.currentWidget() is window.compare
    found = settle(window).answer
    assert found is not None and [s.key for s in found.sides] == [pair[0].id, pair[1].id]


def test_two_rooms_on_the_same_wifi_ask_the_person(
    page: LanPage, ctx: AppContext, pair: tuple[Scenario, Scenario], monkeypatch: pytest.MonkeyPatch
) -> None:
    rounds = FakeRounds(page, monkeypatch)
    room = replace(pair[0], id=make_scenario().id, title="Quarto")
    ctx.db.scenarios.add(room)
    page.refresh()
    page.second.setCurrentIndex(page.second.findData(room.id))
    page.start()
    page._connection_seen(WIFI5)
    assert rounds.asked == [] and not page.go.isHidden()
    page.go.click()
    page._connection_seen(WIFI5)
    assert len(rounds.asked) == 1
    page._connection_seen(WIFI5)
    assert len(rounds.asked) == 1  # each round asks again
    page.stop()
    assert not page.running


def test_one_measurement_and_its_page(
    window: MainWindow, page: LanPage, monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeRounds(page, monkeypatch)
    page.start()
    page._connection_seen(WIFI5)
    assert "Dentro de casa" in page.round_text.text()
    run = window.ctx.db.runs.select()[0]
    window.open_run(run.id, "detail")
    texts = [w.text() for w in window.run_page.findChildren(type(page.round_text))]
    assert any("Dentro de casa" in t for t in texts)
    assert not any("exceto" in t or "Para que esta conexão serve" in t for t in texts)
    window.show_screen("home")
    assert not any("Dentro de casa" in t for t in texts if t in window.home.findChildren(LanPage))


def test_a_refusal_is_told_and_ends_it(page: LanPage, monkeypatch: pytest.MonkeyPatch) -> None:
    FakeRounds(page, monkeypatch, works=False)
    page.start()
    page._connection_seen(WIFI5)
    assert page.round_text.text() == "O código não confere"
    assert not page.running and page.start_button.isEnabled()


def test_being_the_partner(page: LanPage, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real ``ispbench serve``, on a free port, on and off."""
    start = page.server.start
    monkeypatch.setattr(page.server, "start", lambda a: start([*a, "--port", "0"]))
    page.server_button.click()
    qtbot.waitUntil(lambda: len(page.server_code.text()) == 7, timeout=15_000)
    assert page.server_button.text() == "Desligar"
    page.server_button.click()
    qtbot.waitUntil(lambda: not page.server.running, timeout=15_000)
    qtbot.waitUntil(lambda: page.server_button.text() == "Ligar", timeout=5_000)
    assert page.server_code.text() == ""


def test_what_the_computer_can_tell() -> None:
    old = make_scenario(medium=Medium.WIFI, wifi_band_ghz=5.0)
    cable = make_scenario(medium=Medium.ETHERNET)
    anything = make_scenario(medium=Medium.OTHER)
    assert guide.mismatch(old, WIFI5) is None
    assert guide.mismatch(old, WIFI6E) is not None
    assert guide.mismatch(old, CABLE) is not None
    assert guide.mismatch(cable, CABLE) is None
    assert guide.mismatch(anything, CABLE) is None
    assert guide.mismatch(cable, NetContext(os="Linux")) is not None
    assert guide.tells_apart(old, cable) and not guide.tells_apart(old, replace(old, title="x"))


def test_a_late_answer_finds_a_closed_window(
    window: MainWindow, qtbot: QtBot, pair: tuple[Scenario, Scenario]
) -> None:
    """Both ways to be late: still in Qt's queue when the window closes, and sent after it."""
    page = window.lan
    page._searched = True
    window.show_screen("lan")

    def answer() -> None:
        page.background.partners.emit([Partner("192.168.0.10", name="sala")])
        page.background.connection.emit(WIFI5)

    sender = threading.Thread(target=answer)  # from another thread: queued, not called
    sender.start()
    sender.join()
    window.close()
    answer()
    qtbot.wait(20)
    assert page.partner.count() == 0
