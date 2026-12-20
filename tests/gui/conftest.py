from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench import i18n, paths
from ispbench.domain import Medium, Profile, Scenario
from ispbench.domain.clock import format_utc
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.theme import LIGHT
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import SimConfig, SimNetwork
from tests.factories import make_scenario

QUICK = PROFILES[Profile.QUICK].scaled(0.006)


@pytest.fixture(autouse=True)
def portuguese() -> Iterator[None]:
    """Each test starts in Portuguese, whatever the last one switched to."""
    i18n.set_language("pt_BR")
    yield
    i18n.set_language("pt_BR")


@pytest.fixture
def ctx(isolated_data_dir: Path) -> Iterator[AppContext]:
    settings = config_module.Config(onboarded=True)
    context = AppContext(LIGHT, settings, paths.database_path())
    yield context
    context.close()


def add_runs(
    ctx: AppContext, scenario: Scenario, count: int, config: SimConfig | None = None
) -> None:
    start = datetime.now(UTC) - timedelta(days=5)
    for index in range(count):
        network = SimNetwork(replace(config or SimConfig(), seed=index))
        runner = Runner(network.toolkit(), QUICK, scenario, local_tz="America/Sao_Paulo")
        bundle = asyncio.run(runner.run())
        moment = format_utc(start + timedelta(hours=7 * index))
        ctx.db.runs.add(replace(bundle, run=replace(bundle.run, started_at=moment)))


@pytest.fixture
def two_scenarios(ctx: AppContext) -> tuple[Scenario, Scenario]:
    cable = make_scenario(
        title="Cabo", medium=Medium.ETHERNET, plan_down_mbps=500.0, plan_up_mbps=50.0
    )
    wifi = make_scenario(title="Wi-Fi da sala", medium=Medium.WIFI, wifi_band_ghz=5.0)
    ctx.db.scenarios.add(cable)
    ctx.db.scenarios.add(wifi)
    add_runs(ctx, cable, 5, SimConfig(medium=Medium.ETHERNET, bufferbloat_ms=4.0))
    add_runs(ctx, wifi, 5, SimConfig(bufferbloat_ms=45.0, download_mbps=180.0))
    ctx.set_active(cable.id)
    return cable, wifi


@pytest.fixture
def window(qtbot: QtBot, ctx: AppContext) -> MainWindow:
    main = MainWindow(ctx)
    qtbot.addWidget(main)
    main.resize(1200, 800)
    main.show()
    qtbot.waitExposed(main)
    return main
