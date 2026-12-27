"""The scene of a run in words, what changed between two, and which runs belong together."""

from __future__ import annotations

from typing import Any

import pytest

from ispbench.domain import Computer, Medium, RunBundle, RunPrivate, RunStatus, WifiStandard
from ispbench.domain import flags as run_flags
from ispbench.environment import Trait, changes, computer_name, scene
from ispbench.services import (
    empty_old_trash,
    measured,
    move_runs,
    new_scene,
    scenes,
    trash,
)
from ispbench.storage import Database
from tests.factories import NOW, make_run, make_scenario

LAPTOP = Computer(id="a" * 32, maker="Toshiba", model="X1", form="laptop", cpu="Intel Core i7",
                  cores=4, memory_gb=16, created_at=NOW, updated_at=NOW)  # fmt: skip
DESKTOP = Computer(id="b" * 32, maker="Dell", model="D1", created_at=NOW, updated_at=NOW)


def bundle(
    scenario_id: str | None = None,
    *,
    computer: Computer | None = LAPTOP,
    mac: str | None = "02:00:00:00:00:01",
    ssid: str | None = "Casa",
    context: dict[str, Any] | None = None,
    **run: Any,
) -> RunBundle:
    values: dict[str, Any] = {
        "computer_id": computer.id if computer else None,
        "iface_kind": Medium.WIFI,
        "wifi_standard": WifiStandard.WIFI5,
        "wifi_freq_mhz": 5180,
        "wifi_channel": 36,
        "wifi_width_mhz": 80,
        "wifi_rssi_dbm": -71.0,
        "adapter_key": "pci:168c:003e",
        "adapter_name": "Qualcomm QCA6174",
        "router_name": "TP-Link AX55",
        "context": context or {"dns": "router", "around": {"networks": 9, "overlapping": 1}},
    }
    values.update(run)
    made = make_run(scenario_id, **values)
    return RunBundle(
        run=made,
        computer=computer,
        private=RunPrivate(run_id=made.id, ssid=ssid, gateway_mac=mac),
    )


def told(item: RunBundle) -> dict[str, str]:
    return {f.key: f.text for f in scene(item)}


def test_a_scene_in_words() -> None:
    context = {
        "dns": "cloudflare",
        "computer": {"system": "Pop!_OS 24.04 LTS", "power": "saver", "battery_pct": 40,
                     "cpu_idle_pct": 12.0, "cpu_load_pct": 97.0},
        "netinfo": {"on_battery": True, "wifi": {"streams": 1, "power_save": True}},
        "adapter": {"driver": "ath10k_pci", "firmware": "2.1", "mtu": 1500, "bus": "usb",
                    "bus_mbps": 480.0, "errors": 3},
        "around": {"networks": 9, "overlapping": 1},
        "ipv6": {"route": True, "works": False},
        "path": {"read": True, "cgnat": True},
    }  # fmt: skip
    facts = told(bundle(context=context))
    assert facts["computer"] == "Toshiba X1"
    assert facts["cpu"] == "Intel Core i7, 4 núcleos"
    assert facts["system"] == "Pop!_OS 24.04 LTS"
    assert facts["power"] == "na bateria (40%), economia de energia"
    assert facts["cpu_use"] == "12% em repouso, 97% no teste de velocidade"
    assert facts["bus"] == "USB, até 480 Mbps"
    assert facts["signal"] == "-71 dBm (fraco)"
    assert facts["around"] == "9 à vista, 1 dividindo o canal"
    assert facts["dns"] == "Cloudflare"
    assert facts["ipv6"] == "configurado, sem resposta"
    assert facts["errors"] == "3"


def test_an_old_run_only_says_what_it_knows() -> None:
    old = RunBundle(run=make_run(iface_kind=Medium.ETHERNET, link_mbps=1000.0, os="Linux 7"))
    assert set(told(old)) == {"system", "medium", "link"}
    assert not changes(scene(old), scene(bundle()))[1:]  # only the medium is known on both sides


def test_what_changed() -> None:
    before = bundle()
    assert changes(scene(before), scene(bundle(wifi_rssi_dbm=-50.0))) == []
    after = bundle(wifi_channel=100, wifi_freq_mhz=5500, wifi_width_mhz=160, mac="02:00:00:00:00:9")
    found = {c.key: c for c in changes(scene(before), scene(after))}
    assert set(found) == {"channel", "width", "router"}
    assert found["channel"].sentence == "Canal: de 36 para 100"
    assert found["router"].after == "outro TP-Link AX55"  # the same model, another device
    assert [k for k, c in found.items() if c.another_scene] == ["width", "router"]


def test_a_router_that_was_shy_once_is_not_another_router() -> None:
    silent = bundle(router_name=None)
    assert not changes(scene(bundle()), scene(silent))


def test_a_vpn_dns_is_not_a_change() -> None:
    vpn = bundle(flags=(run_flags.VPN,), context={"dns": "other"})
    assert not [c for c in changes(scene(bundle()), scene(vpn)) if c.key == "dns"]


def test_the_person_names_the_computer(db: Database) -> None:
    db.computers.save(LAPTOP)
    db.computers.rename(LAPTOP.id, "  Notebook do quarto ")
    newer = Computer(id=LAPTOP.id, maker="Toshiba", model="X1", memory_gb=32, created_at="2027",
                     updated_at="2027-01-01T00:00:00.000Z")  # fmt: skip
    db.computers.save(newer)  # what each run does
    db.computers.save(LAPTOP)  # an old file, imported later
    known = db.computers.get(LAPTOP.id)
    assert known is not None
    assert (computer_name(known), known.memory_gb) == ("Notebook do quarto", 32)
    assert known.created_at == NOW
    with pytest.raises(KeyError):
        db.computers.rename("nenhum", "x")


def filled(db: Database, *bundles_by_hour: dict[str, Any]) -> tuple[str, list[str]]:
    scenario = make_scenario(title="Casa", wifi_band_ghz=5.0)
    db.scenarios.add(scenario)
    ids = []
    for hour, values in enumerate(bundles_by_hour):
        at = f"2026-12-17T{hour:02d}:00:00.000Z"
        made = bundle(scenario.id, started_at=at, **values)
        db.runs.add(made)
        ids.append(made.run.id)
    return scenario.id, ids


def test_a_new_router_starts_a_new_scene(db: Database) -> None:
    new: dict[str, Any] = {"mac": "02:00:00:00:00:99", "router_name": "TP-Link AX55"}
    scenario_id, ids = filled(db, {}, {}, {"wifi_channel": 48}, new, new)
    found = new_scene(db, measured(db, scenario_id=scenario_id))
    assert found is not None
    assert found.first.run.id == ids[3]
    assert [m.run.id for m in found.runs] == [ids[4], ids[3]]
    assert [c.key for c in found.changes] == ["router"]


def test_the_same_connection_is_one_scene(db: Database) -> None:
    scenario_id, _ = filled(db, {}, {"wifi_channel": 48}, {"router_name": None})
    assert new_scene(db, measured(db, scenario_id=scenario_id)) is None


def test_traits(db: Database) -> None:
    _, _ids = filled(db, {}, {"computer": DESKTOP, "adapter_key": None, "ssid": None},
                     {"computer": None, "adapter_name": None, "adapter_key": None})  # fmt: skip
    runs = db.runs.select(newest_first=False)
    where = scenes(db, runs)
    assert [where.of(r, Trait.COMPUTER) for r in runs] == [
        (LAPTOP.id, "Toshiba X1"), (DESKTOP.id, "Dell D1"), None,
    ]  # fmt: skip
    assert where.of(runs[0], Trait.ADAPTER) == ("pci:168c:003e", "Qualcomm QCA6174")
    assert where.of(runs[1], Trait.ADAPTER) == ("Qualcomm QCA6174", "Qualcomm QCA6174")
    assert where.of(runs[2], Trait.ADAPTER) is None
    assert where.of(runs[0], Trait.CONNECTION) == ("Wi-Fi 5 (5 GHz)", "Wi-Fi 5 (5 GHz)")
    names = [found[0] for r in runs if (found := where.of(r, Trait.NETWORK))]
    assert names == ["Casa", "TP-Link AX55", "Casa"]


# --- throwing away, setting aside and moving ------------------------------------------------------


def test_the_trash_and_back(db: Database) -> None:
    scenario_id, ids = filled(db, {}, {}, {})
    assert db.runs.discard([ids[0], ids[1]]) == 2
    assert db.runs.count() == db.runs.count(scenario_id) == 1
    assert [r.id for r in db.runs.select()] == [ids[2]]
    assert [r.id for r in db.runs.list_for_scenario(scenario_id)] == [ids[2]]
    assert db.runs.stats()[scenario_id][0] == 1
    assert not db.runs.find(ids[0])
    assert {d.item.run.id for d in trash(db)} == {ids[0], ids[1]}
    assert db.runs.exists(ids[0])  # importing its file again must not fail nor bring it back
    db.runs.restore([ids[0]])
    assert db.runs.count() == 2
    assert db.runs.purge(run_ids=ids) == 1  # only what is in the trash
    assert db.runs.count() == 2 and db.runs.trash_count() == 0


def test_old_trash_goes_away_by_itself(db: Database) -> None:
    _, ids = filled(db, {}, {})
    db.runs.discard(ids)
    db.conn.execute("UPDATE run SET deleted_at = '2026-01-01T00:00:00.000Z' WHERE id = ?", ids[:1])
    assert empty_old_trash(db) == 1
    assert [d.item.run.id for d in trash(db)] == [ids[1]]


def test_set_aside_runs_count_for_nothing(db: Database) -> None:
    scenario_id, ids = filled(db, {}, {}, {})
    db.runs.set_ignored([ids[1]], True)
    assert [m.run.id for m in measured(db, scenario_id=scenario_id)] == [ids[2], ids[0]]
    everything = measured(db, scenario_id=scenario_id, ignored=True)
    assert [m.run.ignored for m in everything] == [False, True, False]
    db.runs.set_ignored([ids[1]], False)
    assert len(measured(db)) == 3


def test_moving_checks_the_run_against_its_new_scenario(db: Database) -> None:
    _, ids = filled(db, {"flags": (run_flags.VPN,), "status": RunStatus.PARTIAL})
    measured(db)  # fills the cache that must not outlive the move
    cable = make_scenario(title="Cabo", medium=Medium.ETHERNET)
    six = make_scenario(title="6 GHz", medium=Medium.WIFI, wifi_band_ghz=6.0)
    db.scenarios.add(cable)
    db.scenarios.add(six)
    for scenario, mark in ((cable, run_flags.MEDIUM_MISMATCH), (six, run_flags.BAND_MISMATCH)):
        assert move_runs(db, ids, scenario) == 1
        assert move_runs(db, ids, scenario) == 0  # already there
        found = measured(db, scenario_id=scenario.id)[0]
        assert set(found.metrics.flags) == {run_flags.VPN, mark}


def test_the_run_before(db: Database) -> None:
    _, ids = filled(db, {}, {}, {})
    last = db.runs.get(ids[2])
    assert last is not None
    assert db.runs.previous(last) == ids[1]
    db.runs.discard([ids[1]])
    assert db.runs.previous(last) == ids[0]
