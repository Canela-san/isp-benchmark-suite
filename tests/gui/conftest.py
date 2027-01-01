from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

# No window of a test on the desktop of whoever runs it, whatever the session asks for. To watch:
# ISPBENCH_TEST_DISPLAY=wayland (or xcb).
os.environ["QT_QPA_PLATFORM"] = os.environ.get("ISPBENCH_TEST_DISPLAY", "offscreen")
if sys.platform == "linux":
    os.environ["QT_NO_GLIB"] = "1"  # the event loop the app uses (gui/desktop.py)
if sys.platform == "win32":
    # Without a window Qt finds no font there, and draws every letter as a wide box.
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.expandvars(r"%WINDIR%\Fonts"))

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMainWindow, QWidget
from pytestqt.qtbot import QtBot

from ispbench import config as config_module
from ispbench import i18n, paths
from ispbench.detect import Provider
from ispbench.domain import Medium, Profile, RunBundle, Scenario
from ispbench.domain.clock import format_utc
from ispbench.gui.context import AppContext
from ispbench.gui.main_window import MainWindow
from ispbench.gui.pages.analysis import AnalysisPage
from ispbench.gui.theme import LIGHT
from ispbench.lan.client import Partner
from ispbench.runner.core import Runner
from ispbench.runner.profiles import PROFILES
from ispbench.simnet import PRESETS, SimConfig, SimNetwork
from ispbench.storage import Database
from tests.factories import make_scenario

os.environ["ISPBENCH_MOTION"] = "0"  # what a test looks at is already in its place

WIDE = "* { letter-spacing: 1.5px; font-family: 'DejaVu Sans'; }"
"""The font of a bare Ubuntu, wider than most, with even more room between the letters."""
QUICK = PROFILES[Profile.QUICK].scaled(0.006)


@pytest.fixture(autouse=True)
def portuguese() -> Iterator[None]:
    """Each test starts in Portuguese, whatever the last one switched to."""
    i18n.set_language("pt_BR")
    yield
    i18n.set_language("pt_BR")


@pytest.fixture(autouse=True)
def quiet_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks the real network for partners."""

    async def nobody(*_: object) -> list[Partner]:
        return []

    monkeypatch.setattr("ispbench.gui.pages.lan.discover", nobody)


@pytest.fixture(autouse=True)
def simulated_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nor is the computer of whoever runs the tests read: the screens show the simulated one."""
    network = SimNetwork()
    monkeypatch.setattr("ispbench.netinfo.hardware.read_computer", network.computer)
    monkeypatch.setattr("ispbench.netinfo.collect", network.context)
    monkeypatch.setattr("ispbench.netinfo.links", network.links)
    monkeypatch.setattr("ispbench.detect.find_provider", lambda *_, **__: Provider())


@pytest.fixture
def ctx(isolated_data_dir: Path) -> Iterator[AppContext]:
    settings = config_module.Config(onboarded=True)
    context = AppContext(LIGHT, settings, paths.database_path())
    yield context
    context.close()


async def _runs(scenario: Scenario, count: int, config: SimConfig) -> list[RunBundle]:
    """``count`` runs over the last days. They mostly wait, so they go together."""
    runners = [
        Runner(
            SimNetwork(replace(config, seed=index)).toolkit(),
            QUICK,
            scenario,
            local_tz="America/Sao_Paulo",
        )
        for index in range(count)
    ]
    bundles = await asyncio.gather(*(runner.run() for runner in runners))
    start = datetime.now(UTC) - timedelta(days=5)
    return [
        replace(b, run=replace(b.run, started_at=format_utc(start + timedelta(hours=7 * i))))
        for i, b in enumerate(bundles)
    ]


@pytest.fixture(scope="session")
def seeds(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Scenario, Scenario]:
    """A database with two measured scenarios, made once; each test gets its own copy."""
    path = tmp_path_factory.mktemp("seeds") / "seeds.db"
    cable = make_scenario(
        title="Cabo", medium=Medium.ETHERNET, plan_down_mbps=500.0, plan_up_mbps=50.0
    )
    wifi = make_scenario(title="Wi-Fi da sala", medium=Medium.WIFI, wifi_band_ghz=5.0)
    with Database.open(path) as db:
        db.scenarios.add(cable)
        db.scenarios.add(wifi)
        for scenario, config in (
            (cable, SimConfig(medium=Medium.ETHERNET, bufferbloat_ms=4.0)),
            (wifi, SimConfig(bufferbloat_ms=45.0, download_mbps=180.0)),
        ):
            for bundle in asyncio.run(_runs(scenario, 5, config)):
                db.runs.add(bundle)
    return path, cable, wifi


@pytest.fixture
def two_scenarios(
    ctx: AppContext, seeds: tuple[Path, Scenario, Scenario]
) -> tuple[Scenario, Scenario]:
    path, cable, wifi = seeds
    with Database.open(path) as source:
        source.conn.backup(ctx.db.conn)
    ctx.set_active(cable.id)
    return cable, wifi


@pytest.fixture
def six_weeks(ctx: AppContext, example_path: Path) -> AppContext:
    with Database.open(example_path) as source:
        source.conn.backup(ctx.db.conn)
    return ctx


def settle(window: MainWindow) -> AnalysisPage:
    """The analysis works in another thread: wait for its last answer to be on the screen."""
    page = window.compare
    for _ in range(100):
        assert page.analyst.wait()
        QApplication.processEvents()
        if not page.analyst.busy and page._pending is None:
            QApplication.processEvents()  # Qt shows a new widget on the next turn
            return page
    raise AssertionError("no answer")


@pytest.fixture
def slow_dns(ctx: AppContext) -> list[str]:
    """Three runs of a good connection whose DNS is slow for sites few people open; their ids."""
    scenario = make_scenario(title="Fibra", medium=Medium.WIFI)
    ctx.db.scenarios.add(scenario)
    bundles = asyncio.run(_runs(scenario, 3, PRESETS["dns-new"]()))
    for bundle in bundles:
        ctx.db.runs.add(bundle)
    ctx.set_active(scenario.id)
    return [bundle.run.id for bundle in bundles]


@pytest.fixture
def window(qtbot: QtBot, ctx: AppContext) -> MainWindow:
    main = MainWindow(ctx)
    qtbot.addWidget(main)
    main.resize(1200, 800)
    main.show()
    qtbot.waitExposed(main)
    return main


@contextmanager
def no_loose_windows() -> Iterator[None]:
    """A widget shown before it has a place, or after it lost it, blinks as a window of its own."""
    app = QApplication.instance()
    assert app is not None
    loose = []

    class Watch(QObject):
        def eventFilter(self, seen: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt
            if (
                event.type() is QEvent.Type.Show and isinstance(seen, QWidget) and seen.isWindow()
                and not isinstance(seen, (QMainWindow, QDialog))
                and seen.windowType() not in (Qt.WindowType.Popup, Qt.WindowType.ToolTip)
            ):  # fmt: skip
                words = [x.text() for x in (seen, *seen.findChildren(QLabel)) if hasattr(x, "text")]
                loose.append((type(seen).__name__, words[:2]))
            return False

    watch = Watch()
    app.installEventFilter(watch)
    try:
        yield
    finally:
        app.removeEventFilter(watch)
    assert not loose, loose
