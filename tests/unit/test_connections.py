"""Several connections in one scenario: which one to measure, and numbers that never mix."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ispbench.campaigns import plan, service
from ispbench.detect import isp_label
from ispbench.domain import Medium, RunBundle, RunStatus, Scenario, SkipReason, WifiStandard, flags
from ispbench.domain.clock import format_utc
from ispbench.egress import Link, current, through
from ispbench.labels import describe
from ispbench.runner.connections import NoSuchConnectionError, pick
from ispbench.services import connections, fastest_sentence, measured, recheck_marks, sides
from ispbench.simnet import PRESETS, SimNetwork
from ispbench.storage import Database
from tests.factories import make_campaign, make_run, make_scenario

CABLE = Link("enp1s0", Medium.ETHERNET, 1, simulated=True)
RADIO = Link("wlan0", Medium.WIFI, 2, simulated=True)
BOTH = [CABLE, RADIO]


@pytest.fixture
def db(tmp_path: Path) -> Any:
    with Database.open(tmp_path / "x.db") as database:
        yield database


# --- which one to measure -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("medium", "links", "via", "expected"),
    [
        (Medium.ANY, BOTH, "auto", [None]),
        (Medium.ANY, BOTH, "all", BOTH),
        (Medium.OTHER, BOTH, "all", BOTH),
        (Medium.ANY, [CABLE], "all", [None]),
        (Medium.ANY, [], "all", [None]),
        (Medium.ANY, BOTH, "wifi", [RADIO]),
        (Medium.ANY, BOTH, "Cabo", [CABLE]),
        (Medium.ANY, BOTH, "wlan0", [RADIO]),
        (Medium.ANY, [RADIO], "wifi", [None]),
        # A scenario about the Wi-Fi is measured by it, even with the cable plugged in.
        (Medium.WIFI, BOTH, "auto", [RADIO]),
        (Medium.ETHERNET, BOTH, "auto", [None]),
        (Medium.CELLULAR, BOTH, "auto", [None]),
    ],
)
def test_pick(medium: Medium, links: list[Link], via: str, expected: list[Link | None]) -> None:
    assert pick(links, make_scenario(medium=medium), via) == expected


@pytest.mark.parametrize(
    ("medium", "via", "says"),
    [(Medium.ANY, "celular", "Ligadas: enp1s0, wlan0"), (Medium.WIFI, "all", "uma conexão só")],
)
def test_pick_explains_what_it_cannot_do(medium: Medium, via: str, says: str) -> None:
    with pytest.raises(NoSuchConnectionError, match=says):
        pick(BOTH, make_scenario(medium=medium), via)


def test_a_chosen_connection_lasts_only_inside() -> None:
    assert current() is None
    with through(RADIO):
        assert current() is RADIO
    assert current() is None


# --- numbers that never mix -----------------------------------------------------------------------

WIFI6: dict[str, Any] = {
    "iface_kind": Medium.WIFI, "wifi_standard": WifiStandard.WIFI6, "wifi_freq_mhz": 5180,
}  # fmt: skip
WIFI5: dict[str, Any] = {**WIFI6, "wifi_standard": WifiStandard.WIFI5}
RESTING: dict[str, Any] = {**WIFI6, "wifi_standard": None}
WIRED: dict[str, Any] = {"iface_kind": Medium.ETHERNET}
UNKNOWN: dict[str, Any] = {"iface_kind": None}


def fill(db: Database, scenario: Scenario, *runs: dict[str, Any]) -> list[str]:
    """Runs one hour apart, oldest first."""
    db.scenarios.add(scenario)
    start = datetime.now(UTC) - timedelta(hours=len(runs))
    ids = []
    for hour, values in enumerate(runs):
        at = format_utc(start + timedelta(hours=hour))
        run = make_run(scenario.id, started_at=at, **values)
        db.runs.add(RunBundle(run=run))
        ids.append(run.id)
    return ids


def grouped(db: Database, scenario: Scenario) -> dict[str, int]:
    return {c.name: len(c.items) for c in connections(measured(db, scenario_id=scenario.id))}


def test_each_connection_has_its_own_runs_in_a_fixed_order(db: Database) -> None:
    scenario = make_scenario(medium=Medium.ANY)
    fill(db, scenario, WIFI5, WIFI6, WIRED, WIFI6)
    found = grouped(db, scenario)
    assert found == {"Cabo": 1, "Wi-Fi 6 (5 GHz)": 2, "Wi-Fi 5 (5 GHz)": 1}
    assert list(found) == ["Cabo", "Wi-Fi 6 (5 GHz)", "Wi-Fi 5 (5 GHz)"]


def test_a_wifi_that_does_not_say_its_standard_is_the_only_one_it_can_be(db: Database) -> None:
    scenario = make_scenario(medium=Medium.ANY)
    fill(db, scenario, WIFI6, RESTING, WIRED)
    assert grouped(db, scenario) == {"Cabo": 1, "Wi-Fi 6 (5 GHz)": 2}


def test_between_two_standards_it_stays_apart(db: Database) -> None:
    scenario = make_scenario(medium=Medium.ANY)
    fill(db, scenario, WIFI5, WIFI6, RESTING)
    assert grouped(db, scenario)["Wi-Fi 5 GHz"] == 1


def test_a_run_with_the_network_down_goes_with_the_one_before(db: Database) -> None:
    scenario = make_scenario(medium=Medium.ANY)
    fill(db, scenario, UNKNOWN, WIRED, UNKNOWN, WIFI6)
    assert grouped(db, scenario) == {"Cabo": 3, "Wi-Fi 6 (5 GHz)": 1}


def test_runs_that_never_knew_are_one_group(db: Database) -> None:
    scenario = make_scenario(medium=Medium.ANY)
    fill(db, scenario, UNKNOWN, UNKNOWN)
    assert grouped(db, scenario) == {"Conexão não registrada": 2}


def test_sides_of_a_scenario(db: Database) -> None:
    several, single = make_scenario(title="Casa", medium=Medium.ANY), make_scenario(title="Avó")
    fill(db, several, WIRED, WIFI6)
    fill(db, single, WIFI6)
    assert [s.name for s in sides(db, several)] == ["Casa · Cabo", "Casa · Wi-Fi 6 (5 GHz)"]
    assert [(s.name, s.key) for s in sides(db, single)] == [("Avó", single.id)]


def test_accepting_every_connection_takes_the_marks_off(db: Database) -> None:
    from dataclasses import replace

    scenario = make_scenario(medium=Medium.WIFI)
    run_id, _ = fill(db, scenario, {**WIRED, "flags": (flags.MEDIUM_MISMATCH, flags.VPN)}, WIFI6)
    anything = replace(scenario, medium=Medium.ANY)
    db.scenarios.update(anything)
    assert recheck_marks(db, anything) == 1
    run = db.runs.get(run_id)
    assert run is not None
    assert run.flags == (flags.VPN,)


def test_the_connection_measured_says_more_than_the_declared() -> None:
    scenario = make_scenario(isp_name="Claro", medium=Medium.ANY)
    assert describe(scenario).endswith("Todas as conexões")
    assert describe(scenario, "Cabo").endswith("Cabo")


def test_which_was_faster(db: Database) -> None:
    from dataclasses import replace

    scenario = make_scenario(medium=Medium.ANY)
    fill(db, scenario, WIRED)
    base = measured(db, scenario_id=scenario.id)[0].metrics
    fast, slow = (replace(base, download_mbps=v) for v in (500.0, 315.0))
    said = fastest_sentence([("Wi-Fi 6", slow), ("Cabo", fast)])
    assert said == "Mais rápida nesta coleta: Cabo, com 500 Mbps. Wi-Fi 6 ficou em 63% disso."
    assert "empataram" in fastest_sentence([("Cabo", fast), ("Wi-Fi 6", fast)])
    assert fastest_sentence([("Cabo", fast), ("Wi-Fi 6", replace(base, download_mbps=None))]) == ""


# --- campaigns ------------------------------------------------------------------------------------


def test_a_moment_measured_by_two_connections_counts_once(db: Database) -> None:
    scenario = make_scenario(medium=Medium.ANY)
    db.scenarios.add(scenario)
    campaign = make_campaign(scenario.id, every_link=True)
    db.campaigns.add(campaign)
    for status, values in ((RunStatus.OK, WIRED), (RunStatus.FAILED, WIFI6)):
        run = make_run(
            scenario.id, campaign_id=campaign.id, status=status, context={"collection": "x"},
            **values,
        )  # fmt: skip
        db.runs.add(RunBundle(run=run))
    assert db.campaigns.get(campaign.id) == campaign
    assert len(db.campaigns.runs(campaign.id)) == 1
    found = plan.coverage(campaign, db.campaigns.runs(campaign.id), (), datetime.now().astimezone())
    assert found.done == 1


@pytest.mark.parametrize(("every", "count"), [(True, 2), (False, 1)])
def test_a_campaign_measures_every_connection_when_told_to(
    db: Database, every: bool, count: int
) -> None:
    kit = SimNetwork(PRESETS["cable-and-wifi"]()).toolkit()
    scenario = make_scenario(medium=Medium.ANY)
    db.scenarios.add(scenario)
    campaign = make_campaign(scenario.id, every_link=every)
    links, reason = service.links_to_measure(db, campaign, scenario, kit, kit.context())
    assert (len(links), reason) == (count, None)


def test_a_campaign_about_the_wifi_uses_it_with_the_cable_plugged_in(db: Database) -> None:
    kit = SimNetwork(PRESETS["cable-and-wifi"]()).toolkit()
    scenario = make_scenario(medium=Medium.WIFI)
    db.scenarios.add(scenario)
    campaign = make_campaign(scenario.id)
    links, reason = service.links_to_measure(db, campaign, scenario, kit, kit.context())
    assert reason is None
    assert [link.medium for link in links if link] == [Medium.WIFI]
    cable_only = SimNetwork(PRESETS["slow-cable"]()).toolkit()
    links, reason = service.links_to_measure(
        db, campaign, scenario, cable_only, cable_only.context()
    )
    assert (links, reason) == ([], SkipReason.OTHER_MEDIUM)


@pytest.mark.parametrize(
    ("seen", "label"),
    [
        ("TELEFONICA BRASIL S.A", "Vivo"),
        ("Claro NXT Telecomunicacoes Ltda", "Claro"),
        ("FIBRA DO BAIRRO TELECOM LTDA - ME", "Fibra Do Bairro Telecom"),
        ("Provedor Exemplo S/A", "Provedor Exemplo"),
        ("NET1", "NET1"),
    ],
)
def test_isp_label(seen: str, label: str) -> None:
    assert isp_label(seen) == label
