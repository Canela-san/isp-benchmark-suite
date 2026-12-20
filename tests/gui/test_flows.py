"""Whole flows through the app: the assistant, a measurement through ``ispbench run`` on the
simulated network, the guided diagnosis, cancelling, and the scenario editor."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench import paths
from ispbench.domain import Medium, RunStatus, Scenario
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.scenario_editor import ScenarioEditor
from ispbench.gui.theme import LIGHT
from ispbench.netinfo import NetContext, WifiInfo
from tests.factories import make_scenario

pytestmark = pytest.mark.gui
RUN_TIMEOUT_MS = 90_000


@pytest.fixture
def simulated(ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """Measure the simulated network, never the real one."""
    monkeypatch.setattr(ctx, "simulate", True)
    monkeypatch.setattr(ctx, "sim_scale", "0.03")


def test_assistant_creates_the_first_scenario(qtbot: QtBot, isolated_data_dir: Path) -> None:
    ctx = AppContext(LIGHT, config_module.Config(), paths.database_path())
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    wizard = window.wizard
    assert wizard is not None
    wizard._next()  # welcome
    wizard._next()  # privacy, M-Lab left unchecked
    assert ctx.config.provider == "cloudflare"
    assert not ctx.config.ndt7_consent
    wizard._detected(
        NetContext(
            os="Teste",
            interface="wlan0",
            iface_kind=Medium.WIFI,
            wifi=WifiInfo(freq_mhz=5180, rssi_dbm=-60.0),
        )
    )
    assert "sinal bom" in wizard.connection.text()
    wizard._next()  # connection
    wizard.isp.setText("Claro")
    wizard.down.setValue(500)
    wizard._next()  # plan
    wizard.location.setText("Sala")
    assert wizard.title.text() == "Claro 500 Mega · Wi-Fi 5 GHz · Sala"
    wizard._next()
    assert wizard.step == 5
    wizard._finish(False)
    assert window.wizard is None
    scenario = ctx.active_scenario()
    assert scenario is not None
    assert scenario.title == "Claro 500 Mega · Wi-Fi 5 GHz · Sala"
    assert scenario.plan_down_mbps == 500
    assert scenario.medium is Medium.WIFI
    assert scenario.wifi_band_ghz == 5.0
    assert config_module.load().onboarded


def test_a_measurement_from_start_to_result(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, simulated: None
) -> None:
    scenario = make_scenario(title="Simulado")
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    events: list[dict[str, object]] = []
    window.measuring.process.progress.connect(events.append)
    window.start_measurement("test")
    assert window.pages.currentWidget() is window.measuring
    qtbot.waitUntil(lambda: window.pages.currentWidget() is window.run_page, timeout=RUN_TIMEOUT_MS)
    kinds = {e["event"] for e in events}
    assert {"run_started", "phase_started", "latency", "throughput", "finished"} <= kinds
    runs = ctx.db.runs.select(scenario_id=scenario.id)
    assert len(runs) == 1
    assert runs[0].status is RunStatus.OK
    assert window.run_page.mode == "result"


def test_is_it_slow_points_at_the_wifi(
    qtbot: QtBot,
    window: MainWindow,
    ctx: AppContext,
    simulated: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ctx, "sim_preset", "weak-wifi")
    scenario = make_scenario(title="Quarto")
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    window.start_measurement("diagnosis")
    qtbot.waitUntil(lambda: window.pages.currentWidget() is window.run_page, timeout=RUN_TIMEOUT_MS)
    assert window.run_page.mode == "diagnosis"
    from PySide6.QtWidgets import QLabel

    shown = "\n".join(label.text() for label in window.run_page.findChildren(QLabel))
    assert "Wi-Fi" in shown
    assert "O que fazer" in shown


def test_cancelling_keeps_what_was_measured(
    qtbot: QtBot, window: MainWindow, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ctx, "simulate", True)
    monkeypatch.setattr(ctx, "sim_scale", "0.5")  # slow enough to cancel midway
    scenario = make_scenario(title="Cancelado")
    ctx.db.scenarios.add(scenario)
    ctx.set_active(scenario.id)
    started: list[dict[str, object]] = []
    window.measuring.process.progress.connect(started.append)
    window.start_measurement("test")
    qtbot.waitUntil(lambda: any(e["event"] == "latency" for e in started), timeout=RUN_TIMEOUT_MS)
    window.measuring.cancel()
    qtbot.waitUntil(lambda: not window.measuring.running, timeout=RUN_TIMEOUT_MS)
    qtbot.waitUntil(lambda: window.pages.currentWidget() is not window.measuring, timeout=10_000)
    runs = ctx.db.runs.select(scenario_id=scenario.id)
    assert len(runs) == 1
    assert runs[0].status is RunStatus.CANCELLED


def test_editor_suggests_a_title_and_saves(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QWidget

    parent = QWidget()
    qtbot.addWidget(parent)
    editor = ScenarioEditor(LIGHT, parent)
    qtbot.addWidget(editor)
    editor.isp.setText("Vivo")
    editor.down.setValue(300)
    for radio in editor.medium_group.buttons():
        radio.setChecked(radio.property("medium") == "ethernet")
    editor.location.setText("Escritório")
    assert editor.title.text() == "Vivo 300 Mega · Cabo · Escritório"
    assert not editor.wifi_row.isEnabled()
    editor.title.setText("")
    editor._accept()
    assert editor.result() != QDialog.DialogCode.Accepted
    assert editor.error.text()
    editor.title.setText("Meu cabo")
    editor._accept()
    saved = editor.result_scenario
    assert saved is not None
    assert saved.title == "Meu cabo"
    assert saved.medium is Medium.ETHERNET
    assert saved.plan_down_mbps == 300
    assert saved.wifi_band_ghz is None
    assert saved.color is not None


def test_editor_keeps_what_it_edits(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QWidget

    original = make_scenario(title="Original", wifi_band_ghz=6.0, location_label="Sala")
    parent = QWidget()
    qtbot.addWidget(parent)
    editor = ScenarioEditor(LIGHT, parent, original)
    qtbot.addWidget(editor)
    assert editor.title.text() == "Original"
    editor.isp.setText("Claro")  # a typed title is never replaced by the suggestion
    assert editor.title.text() == "Original"
    editor._accept()
    saved = editor.result_scenario
    assert isinstance(saved, Scenario)
    assert saved.id == original.id
    assert saved.wifi_band_ghz == 6.0
    assert saved.isp_name == "Claro"
