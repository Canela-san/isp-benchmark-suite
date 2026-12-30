"""One scenario measured by the cable and by the Wi-Fi: choosing by which, watching the two runs,
and each connection with its own numbers on every screen."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

from ispbench.detect import Provider
from ispbench.domain import Medium, Profile, RunBundle, Scenario, ThroughputTest, flags
from ispbench.domain.clock import format_utc
from ispbench.egress import through
from ispbench.gui import theme
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.measure import run_arguments
from ispbench.gui.pages.campaign_editor import CampaignEditor
from ispbench.gui.pages.scenario_editor import ScenarioEditor
from ispbench.gui.theme import LIGHT
from ispbench.gui.widgets import ChoiceTile, Combo
from ispbench.netinfo import collect_all
from ispbench.runner.core import Runner
from ispbench.simnet import PRESETS, SimNetwork
from tests.factories import make_scenario
from tests.gui.conftest import QUICK, WIDE, settle

pytestmark = pytest.mark.gui


@pytest.fixture(scope="session")
def pairs() -> list[RunBundle]:
    """Three tests, each through the cable and then the Wi-Fi."""
    kit = SimNetwork(PRESETS["cable-and-wifi"]()).toolkit()

    async def every() -> list[RunBundle]:
        async def one(index: int) -> RunBundle:
            with through(kit.links()[index % 2]):
                return await Runner(kit, QUICK, make_scenario()).run()

        return [await one(i) for i in range(6)]

    def speed(bundle: RunBundle) -> tuple[ThroughputTest, ...]:
        """A busy computer slows the simulation down, and the two would tie."""
        fast = 1.0 if bundle.run.iface_kind is Medium.ETHERNET else 0.5
        return tuple(
            replace(x, mbps_mean=500.0 * fast, mbps_p50=500.0 * fast) for x in bundle.throughput
        )

    start = datetime.now(UTC) - timedelta(days=2)
    return [
        replace(
            b,
            throughput=speed(b),
            run=replace(
                b.run,
                started_at=format_utc(start + timedelta(hours=6 * (i // 2), minutes=i % 2)),
                context={**b.run.context, "collection": f"test-{i // 2}"},
            ),
        )
        for i, b in enumerate(asyncio.run(every()))
    ]


def fill(ctx: AppContext, scenario: Scenario, bundles: list[RunBundle]) -> list[str]:
    ctx.db.scenarios.add(scenario)
    for bundle in bundles:
        run = replace(bundle.run, scenario_id=scenario.id)
        ctx.db.runs.add(replace(bundle, run=run))
    ctx.set_active(scenario.id)
    return [b.run.id for b in bundles]


@pytest.fixture
def home_of_two(ctx: AppContext, pairs: list[RunBundle]) -> tuple[Scenario, list[str]]:
    network = SimNetwork(PRESETS["cable-and-wifi"]())
    ctx.connected.now = collect_all(network.links, network.context)
    ctx.connected._reader = lambda: ctx.connected.now or []
    scenario = make_scenario(title="Casa", medium=Medium.ANY, plan_down_mbps=500.0)
    return scenario, fill(ctx, scenario, pairs)


def tiles(page: QScrollArea) -> dict[str, ChoiceTile]:
    found = page.widget().findChildren(ChoiceTile)
    return {t.accessibleName().split(".")[0]: t for t in found}


def words(page: QScrollArea) -> str:
    return "\n".join(x.text() for x in page.widget().findChildren(QLabel))


def via_combo(window: MainWindow) -> Combo:
    found = [c for c in window.home.findChildren(Combo) if "conexão medir" in c.accessibleName()]
    assert len(found) == 1
    return found[0]


def link(page: QScrollArea, text: str) -> QToolButton:
    return next(b for b in page.widget().findChildren(QToolButton) if b.text() == text)


def test_home_keeps_each_connection_apart(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow
) -> None:
    found = tiles(window.home)
    assert list(found) == ["Cabo", "Wi-Fi 6 (5 GHz)"]
    assert found["Cabo"].isChecked()  # of the last test, the first one measured
    assert "Com base em 3 medições" in words(window.home)
    assert "\nCabo, " in words(window.home)
    found["Wi-Fi 6 (5 GHz)"].click()
    assert tiles(window.home)["Wi-Fi 6 (5 GHz)"].isChecked()
    assert "\nWi-Fi 6 (5 GHz), " in words(window.home)
    assert "A conexão deste cenário mudou" not in words(window.home)


def test_the_next_test_goes_by_every_connection_or_by_one(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow, ctx: AppContext
) -> None:
    combo = via_combo(window)
    assert [combo.itemData(i) for i in range(combo.count())] == ["all", "ethernet", "wifi"]
    assert window.home.via() == ("all", 2)
    combo.setCurrentIndex(2)
    assert ctx.config.via == "wifi"
    assert window.home.via() == ("wifi", 1)
    now = ctx.connected.now
    assert now is not None
    ctx.connected.now = now[:1]  # the Wi-Fi was turned off
    assert window.home.via() == ("auto", 1)


def test_the_diagnosis_is_about_the_connection_in_use(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[dict[str, object]] = []
    monkeypatch.setattr(window.measuring, "start", lambda *_, **options: asked.append(options))
    window.start_measurement("test")
    window.start_measurement("diagnosis")
    assert asked == [
        {"via": "all", "legs": 2, "room": None},
        {"via": "auto", "legs": 1, "room": None},
    ]


def test_a_scenario_about_the_wifi_can_start_accepting_every_connection(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow, ctx: AppContext,
    pairs: list[RunBundle],
) -> None:  # fmt: skip
    only_wifi = make_scenario(title="Só o Wi-Fi", medium=Medium.WIFI, wifi_band_ghz=5.0)
    cable = replace(pairs[0].run, id="0" * 32, flags=(flags.MEDIUM_MISMATCH,))
    fill(ctx, only_wifi, [replace(pairs[0], run=cable, private=None)])
    window.home.refresh()
    assert window.home.via() == ("auto", 1)
    assert "Mede por: Wi-Fi 6 (5 GHz)" in words(window.home)
    link(window.home, "Aceitar todas as conexões").click()
    changed = ctx.db.scenarios.get(only_wifi.id)
    assert changed is not None
    assert (changed.medium, changed.wifi_band_ghz) == (Medium.ANY, None)
    run = ctx.db.runs.get(cable.id)
    assert run is not None
    assert run.flags == ()
    assert window.home.via() == ("all", 2)


def test_the_result_shows_the_connections_side_by_side(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow
) -> None:
    _, ids = home_of_two
    window.open_run(ids[0], "result")
    found = tiles(window.run_page)
    assert list(found) == ["Cabo", "Wi-Fi 6 (5 GHz)"]
    assert "Mais rápida nesta coleta: Cabo" in words(window.run_page)
    found["Wi-Fi 6 (5 GHz)"].click()
    assert window.run_page.run_id == ids[1]
    assert tiles(window.run_page)["Wi-Fi 6 (5 GHz)"].isChecked()
    link(window.run_page, "Comparar com todas as medições").click()
    assert window.pages.currentWidget() is window.compare
    found = settle(window).answer
    assert found is not None
    assert [s.name for s in found.sides] == ["Cabo", "Wi-Fi 6 (5 GHz)"]  # "Casa" says nothing


def test_alone_after_the_other_is_thrown_away(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow, ctx: AppContext
) -> None:
    _, ids = home_of_two
    ctx.db.runs.discard([ids[1]])
    window.open_run(ids[0], "result")
    assert not tiles(window.run_page)


def test_watching_two_connections(
    home_of_two: tuple[Scenario, list[str]], window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = window.measuring
    monkeypatch.setattr(page.process, "start", lambda arguments: None)
    page.start(home_of_two[0], Profile.QUICK, "test", via="all", legs=2)
    leg = {"event": "connection_started", "of": 2}
    page._on_event({**leg, "index": 1, "name": "Cabo", "medium": "ethernet"})
    page._on_event({"event": "run_started", "run_id": "first", "planned_s": 60})
    page._on_event({"event": "phase_finished", "phase": "idle"})
    assert "conexão 1 de 2" in page.legs_line.text()
    page._on_event({"event": "finished", "run_id": "first", "status": "ok"})
    page._on_event({**leg, "index": 2, "name": "Wi-Fi", "medium": "wifi"})
    page._on_event({"event": "run_started", "run_id": "second", "planned_s": 60})
    page._tick()
    assert "✓&nbsp;Cabo" in page.legs_line.text()
    assert page._done_steps == set()  # the second starts from nothing
    assert 480 <= page.bar.value() <= 560
    ended: list[tuple[str, str]] = []
    page.done.disconnect()
    page.done.connect(lambda run, status, _: ended.append((run, status)))
    page._on_event({"event": "finished", "run_id": "second", "status": "cancelled"})
    page._on_ended(130, "")
    assert ended == [("first", "ok")]


def test_the_choice_reaches_the_command_line(ctx: AppContext) -> None:
    options = {"scenario_id": "x", "profile": Profile.QUICK, "db_path": ctx.db_path}
    assert run_arguments(**options, via="all")[-2:] == ["--via", "all"]  # type: ignore[arg-type]
    assert "--via" not in run_arguments(**options)  # type: ignore[arg-type]


@pytest.mark.parametrize("medium", [Medium.ANY, Medium.WIFI])
def test_a_campaign_offers_every_connection(
    qtbot: QtBot, home_of_two: tuple[Scenario, list[str]], window: MainWindow, ctx: AppContext,
    medium: Medium,
) -> None:  # fmt: skip
    ctx.db.scenarios.update(replace(home_of_two[0], medium=medium))
    editor = CampaignEditor(ctx, window)
    qtbot.addWidget(editor)
    editor.show()
    assert editor.every_link.isVisible() == (medium is Medium.ANY)
    twice = editor.cost.text()
    editor.every_link.setChecked(False)  # it starts on: there are two connections now
    assert (editor.cost.text() != twice) == (medium is Medium.ANY)


def test_a_scenario_fills_itself_in(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "ispbench.detect.find_provider", lambda *_, **__: Provider("Claro", "TP-Link AX55")
    )
    editor = ScenarioEditor(ctx.tokens, window, connected=ctx.connected)
    qtbot.addWidget(editor)
    editor.router.setText("O da sala")
    editor.detect.click()
    qtbot.waitUntil(editor.detect.isEnabled, timeout=3000)
    assert editor.isp.text() == "Claro"
    assert editor.router.text() == "O da sala"  # what the person wrote stays
    assert "Preenchi: Claro." in editor.detected.text()
    editor._accept()
    assert editor.result_scenario is not None
    assert editor.result_scenario.medium is Medium.ANY


def test_it_all_fits_the_smallest_window(
    qapp: QApplication, home_of_two: tuple[Scenario, list[str]], window: MainWindow,
    request: pytest.FixtureRequest,
) -> None:  # fmt: skip
    """The letters of another system may be wider than the ones of this one."""
    request.addfinalizer(lambda: qapp.setStyleSheet(""))
    qapp.setStyleSheet(theme.stylesheet(LIGHT) + WIDE)
    window.resize(window.minimumSize())
    window.open_run(home_of_two[1][0], "result")
    window.show_screen("compare")
    window.home.refresh()
    settle(window)
    for page in (window.home, window.run_page, window.compare.page):
        window.pages.setCurrentWidget(window.compare if page is window.compare.page else page)
        QApplication.processEvents()
        needed = page.widget().minimumSizeHint().width()
        widest = sorted(
            (c.minimumSizeHint().width(), type(c).__name__, c.accessibleName())
            for c in page.widget().findChildren(QWidget)
        )[-3:]
        assert needed <= page.viewport().width(), (type(page).__name__, widest)


# --- only the cable, only the Wi-Fi ---------------------------------------------------------------


def _texts(widget: QWidget) -> str:
    return "\n".join(x.text() for x in widget.findChildren(QLabel) if not x.isHidden())


def test_only_the_cable_on_every_screen(
    window: MainWindow, ctx: AppContext, pairs: list[RunBundle]
) -> None:
    scenario = make_scenario(title="Casa", medium=Medium.ANY, plan_down_mbps=600.0)
    fill(ctx, scenario, pairs)
    window.show_screen("home")
    home = window.home
    assert home.medium.buttons[""].isChecked()
    assert home.medium.buttons["ethernet"].text().strip() == "Só cabo · 3"
    assert "Por conexão" in _texts(home)
    home.medium.buttons["ethernet"].click()
    assert home.medium.value == "ethernet"
    shown = _texts(home)
    assert "500 Mbps" in shown and "250 Mbps" not in shown
    assert "Por conexão" not in shown and "Com base em 3 medições" in shown
    assert "ethernet" in ctx.config.only[scenario.id]
    home.medium.buttons["wifi"].click()
    shown = _texts(home)
    assert "250 Mbps" in shown and "500 Mbps" not in shown

    window.show_screen("history")
    history = window.history
    assert history.model.rowCount() == 6
    history.medium.buttons["ethernet"].click()
    assert history.model.rowCount() == 3
    from ispbench.gui.pages.history import LINK

    assert {history.model.item(r, LINK).text() for r in range(3)} == {"Cabo"}
    assert not history.table.isColumnHidden(LINK)
    history.clear_filters()
    assert history.model.rowCount() == 6


def test_nothing_by_the_cable_says_what_to_do(
    window: MainWindow, ctx: AppContext, pairs: list[RunBundle]
) -> None:
    scenario = make_scenario(title="Casa", medium=Medium.ANY)
    fill(ctx, scenario, [b for b in pairs if b.run.iface_kind is Medium.WIFI])
    window.show_screen("home")
    ctx.save_config(ctx.config.with_medium(scenario.id, "ethernet"))
    window.home.refresh()
    shown = _texts(window.home)
    assert "Nenhuma medição por cabo nos últimos 30 dias" in shown and "Há 3 por Wi-Fi" in shown
    assert "Ainda sem medições por cabo" in shown and "250 Mbps" not in shown


def test_comparing_the_cable_with_the_wifi_of_another_home_warns(
    window: MainWindow, ctx: AppContext, pairs: list[RunBundle]
) -> None:
    one = make_scenario(title="Claro", medium=Medium.ANY)
    other = make_scenario(title="Vivo", medium=Medium.ANY)
    fill(ctx, one, pairs)
    copies = [replace(b, run=replace(b.run, id=f"x{b.run.id}"), private=None) for b in pairs]
    fill(ctx, other, copies)
    window.show_screen("compare")
    window.compare.open_ready("free")
    page = settle(window)
    assert page.answer is not None
    keys = [c.key for c in page.answer.choices]
    cable = next(k for k in keys if k.startswith(f"{one.id}|ethernet"))
    wifi = next(k for k in keys if k.startswith(f"{other.id}|wifi"))
    page.choose(cable, wifi)
    settle(window)
    assert "Um lado foi medido por cabo e o outro por Wi-Fi" in _texts(page)
    page.split_by("scenario")
    settle(window)
    assert "6 feitas por outro meio de conexão" in _texts(page)  # the conditions were made equal
    page.change(even=False)
    settle(window)
    assert "Estes lados juntam medições por cabo e por Wi-Fi" in _texts(page)
    next(b for b in page.findChildren(QPushButton) if b.text() == "Usar só cabo").click()
    settle(window)
    assert [s.name for s in page.answer.sides] == ["Claro", "Vivo"]
    assert "juntam medições" not in _texts(page) and page.medium.value == "ethernet"
    # Asked for by its own name, the Wi-Fi comes back whatever the filter.
    page.choose(cable, wifi)
    settle(window)
    assert page.medium.value == "" and [s.key for s in page.answer.sides] == [cable, wifi]
