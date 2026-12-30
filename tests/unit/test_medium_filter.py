"""Only the cable, or only the Wi-Fi: no number may come from the other. And whose limit it was."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ispbench import config
from ispbench.analysis.ceiling import ceiling_mbps, limited_by
from ispbench.analysis.metrics import run_metrics
from ispbench.cli import app
from ispbench.domain import (
    Direction,
    Medium,
    ResultStatus,
    RunBundle,
    ThroughputKind,
    ThroughputTest,
    WifiStandard,
)
from ispbench.domain.clock import format_utc
from ispbench.environment import medium_named
from ispbench.services import (
    by_medium,
    limit_sentence,
    measured,
    media_count,
    plan_sentence,
    sides,
)
from ispbench.storage import Database
from tests.factories import make_run, make_scenario

CABLE = {"iface_kind": Medium.ETHERNET, "link_mbps": 1000.0}
WIFI5 = {"iface_kind": Medium.WIFI, "wifi_standard": WifiStandard.WIFI5, "wifi_freq_mhz": 5180}
WIFI6 = {"iface_kind": Medium.WIFI, "wifi_standard": WifiStandard.WIFI6, "wifi_freq_mhz": 5180}


def bundle(scenario_id: str, mbps: float, days_ago: float = 0.0, **run: object) -> RunBundle:
    at = format_utc(datetime.now(UTC) - timedelta(days=days_ago))
    test = ThroughputTest(
        kind=ThroughputKind.INTERNET,
        provider="simulated",
        direction=Direction.DOWNLOAD,
        status=ResultStatus.OK,
        mbps_p50=mbps,
    )
    return RunBundle(run=make_run(scenario_id, started_at=at, **run), throughput=(test,))


@pytest.fixture
def filled(tmp_path: Path) -> tuple[Path, str]:
    path = tmp_path / "x.db"
    scenario = make_scenario(title="Claro · Casa", medium=Medium.ANY, plan_down_mbps=1000.0)
    with Database.open(path) as db:
        db.scenarios.add(scenario)
        for day in range(6):
            db.runs.add(bundle(scenario.id, 900.0 + day, day, **CABLE))
            db.runs.add(bundle(scenario.id, 300.0 + day, day + 0.1, **WIFI5))
            db.runs.add(bundle(scenario.id, 500.0 + day, day + 0.2, **WIFI6))
        db.runs.add(bundle(scenario.id, 10.0))  # it does not know by what it was measured
    return path, scenario.id


def test_only_the_cable_has_nothing_of_the_wifi(filled: tuple[Path, str]) -> None:
    path, scenario_id = filled
    with Database.open(path) as db:
        scenario = db.scenarios.get(scenario_id)
        assert scenario is not None
        everything = measured(db, scenario_id=scenario_id)
        assert media_count(everything) == {None: 19, Medium.ETHERNET: 6, Medium.WIFI: 12}
        for medium, low, high in ((Medium.ETHERNET, 900, 906), (Medium.WIFI, 300, 506)):
            for items in (
                by_medium(everything, medium),
                measured(db, scenario_id=scenario_id, medium=medium),
                [m for side in sides(db, scenario, medium=medium) for m in side.items],
            ):
                speeds = [m.metrics.download_mbps or 0.0 for m in items]
                assert speeds and all(low <= s <= high for s in speeds)
        [cable] = sides(db, scenario, medium=Medium.ETHERNET)
        assert (cable.name, cable.connection) == ("Claro · Casa", None)
        assert len(sides(db, scenario, medium=Medium.WIFI)) == 2  # Wi-Fi 5 and 6 still apart


def test_the_command_line_takes_the_whole_medium(filled: tuple[Path, str]) -> None:
    path, _ = filled
    cli = CliRunner()

    def run(*args: str) -> str:
        done = cli.invoke(app, [*args, "--db", str(path)])
        assert done.exit_code == 0, done.output
        return done.output

    for name, count in (("cabo", 6), ("wifi", 12), ("Wi-Fi", 12), ("Wi-Fi 6", 6)):
        rows = json.loads(run("history", "--connection", name, "--json"))
        assert len(rows) == count, name
    found = json.loads(run("compare", "Claro", "-c", "cabo", "--against", "wifi", "--json"))
    assert (found["a"]["connection"], found["b"]["connection"]) == ("Cabo", "Wi-Fi")
    speed = next(m for m in found["metrics"] if m["metric"] == "download_mbps")
    assert speed["value_a"] > 900 > 510 > speed["value_b"]
    assert "Claro · Casa · Wi-Fi" in run("verdict", "--connection", "wifi")


def test_names_people_write() -> None:
    assert medium_named("Cabo") is medium_named("ethernet") is Medium.ETHERNET
    assert medium_named("wi-fi") is medium_named("WiFi") is Medium.WIFI
    assert medium_named("Wi-Fi 6") is None


def test_the_choice_is_of_each_scenario(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    settings = config.Config().with_medium("a", "ethernet").with_medium(None, "wifi")
    config.save(settings, path)
    again = config.load(path)
    assert (again.medium("a"), again.medium("b"), again.medium(None)) == ("ethernet", "", "wifi")
    config.save(again.with_medium("a", ""), path)
    assert config.load(path).medium("a") == ""
    path.write_text('[only]\na = "sinal de fumaça"\n', encoding="utf-8")
    assert config.load(path).medium("a") == ""


# --- whose limit it was ---------------------------------------------------------------------------


def test_the_port_has_a_ceiling_and_the_isp_is_not_blamed() -> None:
    plan = make_scenario(plan_down_mbps=1000.0)
    m = run_metrics(bundle(plan.id, 938.0, **CABLE))
    assert (m.ceiling_mbps, m.limited_by) == (941.0, "port")
    assert "máximo que a porta de rede" in limit_sentence(m, plan)
    assert plan_sentence(m, plan) == "Chegaram 938 Mbps, 94% dos 1.000 Mbps do plano."
    # The plan arrived whole: there is nothing to explain.
    small = make_scenario(plan_down_mbps=900.0)
    assert limit_sentence(m, small) == ""
    slow = run_metrics(bundle(plan.id, 500.0, **CABLE))
    assert slow.limited_by is None and limit_sentence(slow, plan) == ""
    assert plan_sentence(m, make_scenario()) == ""


def test_the_wifi_has_one_too_when_its_rate_is_of_the_test() -> None:
    plan = make_scenario(plan_down_mbps=1000.0)
    busy = {**WIFI5, "wifi_rx_mbps": 780.0, "wifi_tx_mbps": 866.0}
    m = run_metrics(bundle(plan.id, 520.0, **busy))
    assert (m.ceiling_mbps, m.limited_by) == (562.9, "wifi")
    assert "Pelo cabo dá para saber" in limit_sentence(m, plan)
    assert run_metrics(bundle(plan.id, 200.0, **busy)).limited_by is None
    # A card at rest agrees on a few Mbps: that is not a ceiling.
    resting = {**WIFI5, "wifi_rx_mbps": 6.0, "wifi_tx_mbps": 24.0}
    m = run_metrics(bundle(plan.id, 520.0, **resting))
    assert (m.ceiling_mbps, m.limited_by) == (None, None)


@pytest.mark.parametrize(
    ("medium", "port", "wifi", "speed", "ceiling", "limit"),
    [
        (Medium.ETHERNET, 100.0, None, 93.8, 94.1, "port"),
        (Medium.ETHERNET, None, None, 93.8, None, None),
        (Medium.WIFI, None, 866.0, None, 562.9, None),
        (Medium.CELLULAR, 100.0, 100.0, 50.0, None, None),
        (None, 1000.0, 866.0, 900.0, None, None),
    ],
)
def test_ceilings(
    medium: Medium | None,
    port: float | None,
    wifi: float | None,
    speed: float | None,
    ceiling: float | None,
    limit: str | None,
) -> None:
    found = ceiling_mbps(medium, port, wifi, speed)
    assert found == ceiling
    assert limited_by(medium, speed, found) == limit


def test_old_runs_have_it_as_well(filled: tuple[Path, str]) -> None:
    """It comes from what every run already keeps, not from something new in it."""
    path, scenario_id = filled
    with Database.open(path) as db:
        cable = measured(db, scenario_id=scenario_id, medium=Medium.ETHERNET)
        assert {m.metrics.ceiling_mbps for m in cable} == {941.0}
        moved = replace(cable[0].run, link_mbps=None)
        assert run_metrics(RunBundle(run=moved)).ceiling_mbps is None
