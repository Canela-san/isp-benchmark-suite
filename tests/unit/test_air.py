"""The channels around the home, and the passage from one device of the mesh to another."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from ispbench.analysis.air import RoamWatch, read_air
from ispbench.cli import app
from ispbench.netinfo.wifi import Heard, parse_nmcli_heard, without_names
from ispbench.simnet import simulated_air


def mine(freq: int, signal: float = -50) -> Heard:
    return Heard(freq, signal, mine=True, connected=True)


def test_a_full_channel_is_worth_leaving() -> None:
    crowd = [Heard(2437, -55), Heard(2437, -60), Heard(2432, -64), Heard(2412, -80)]
    (band,) = read_air([mine(2437), *crowd]).bands
    assert (band.channel, band.networks) == (6, 4)
    assert band.best is not None and band.best.channel == 11
    assert band.now is not None and band.now.networks == 3


def test_a_good_channel_stays() -> None:
    (band,) = read_air([mine(2462), Heard(2437, -55), Heard(2412, -60), Heard(2462, -88)]).bands
    assert band.best is None


def test_every_channel_full_is_no_reason_to_change() -> None:
    crowd = [Heard(f, s) for f in (2412, 2437, 2462) for s in (-55, -60, -70)]
    (band,) = read_air([mine(2437), *crowd]).bands
    assert band.best is None


def test_among_equals_the_one_without_radar() -> None:
    crowd = [Heard(5180, -55), Heard(5200, -60)]
    (band,) = read_air([mine(5180), *crowd]).bands
    assert band.best is not None
    assert band.best.channel == 149 and not band.best.radar and band.best.channels == "149 a 161"
    # With that one full too, one with radar is still better than staying.
    crowd += [Heard(5745, -50), Heard(5765, -52)]
    (band,) = read_air([mine(5180), *crowd]).bands
    assert band.best is not None and band.best.radar


def test_the_devices_of_the_home_are_not_in_the_way() -> None:
    (band,) = read_air([mine(5180), Heard(5180, -40, mine=True)]).bands
    assert band.networks == 0 and band.best is None


def test_both_bands_of_the_router_are_looked_at() -> None:
    air = read_air(simulated_air())
    assert air.connected == 5.0 and [b.band for b in air.bands] == [2.4, 5.0]
    assert all(b.channel is not None and b.best is not None for b in air.bands)


@given(st.lists(st.tuples(st.sampled_from([2412, 2417, 2437, 2462, 5180, 5260, 5500, 5745, 5975]),
                          st.floats(-95, -30)), max_size=40))  # fmt: skip
def test_the_advice_is_never_a_busier_channel(crowd: list[tuple[int, float]]) -> None:
    for freq in (2437, 5180):
        for band in read_air([mine(freq), *(Heard(f, s) for f, s in crowd)]).bands:
            assert sum(b.networks for b in band.busy) == band.networks
            if band.best is not None:
                assert band.now is not None and band.best.load <= band.now.load / 2


LIST = """\
*:436173612D3547:AA\\:11\\:22\\:33\\:44\\:51:5180 MHz:90
 :43617361:A8\\:11\\:22\\:33\\:44\\:50:2437 MHz:95
 :436173612D3547:0C\\:99\\:88\\:77\\:66\\:55:5745 MHz:60
 :56697A696E686F:10\\:20\\:30\\:40\\:50\\:60:2437 MHz:40
 ::10\\:20\\:30\\:40\\:50\\:61:2437 MHz:30
not a line
"""


def test_the_list_of_the_system_loses_its_names() -> None:
    found = parse_nmcli_heard(LIST)
    assert [h.mine for h in found] == [True, True, True, False, False]
    assert [h.connected for h in found] == [True, False, False, False, False]
    assert found[0] == Heard(5180, -55.0, mine=True, connected=True)
    assert "10:20" not in repr(found) and "5669" not in repr(found)


def test_nobody_is_mine_without_a_connection() -> None:
    assert not without_names([])
    text = LIST.replace("*", " ")
    assert not any(h.mine for h in parse_nmcli_heard(text))


# --- the mesh -------------------------------------------------------------------------------------


def test_a_passage_from_one_device_to_another() -> None:
    watch = RoamWatch()
    for step in range(10):
        at = step * 0.25
        watch.seen(at, "a", -60 - step)
        assert watch.answered(at + 0.01) is None
    watch.seen(2.5, "b", -48)  # the last answer was at 2.26
    roam = watch.answered(3.46)
    assert roam is not None and (roam.before, roam.after) == (1, 2)
    assert roam.stopped_ms == pytest.approx(1200)
    assert (roam.signal_before, roam.signal_after) == (-69, -48)
    assert watch.answered(3.7) is None and len(watch.roams) == 1
    watch.seen(4.0, "a", -50)
    back = watch.answered(4.05)
    assert back is not None and back.after == 1  # the same number as before


def test_a_computer_that_holds_on_to_a_far_device() -> None:
    watch = RoamWatch()
    for step in range(40):
        watch.seen(step * 0.25, "a", -76, louder=-55)
    assert watch.stuck
    watch.seen(10.0, "b", -55)
    assert not watch.stuck
    for step in range(60):  # weak, but there is nothing better around
        watch.seen(11 + step * 0.25, "b", -78, louder=-74)
    assert not watch.stuck


# --- the command ----------------------------------------------------------------------------------


def test_the_command_says_and_does_not_tell_names() -> None:
    runner = CliRunner()
    said = runner.invoke(app, ["tool", "channels", "--simulate"])
    assert said.exit_code == 0 and "Vale trocar do canal 36 para o 149" in said.output
    told = runner.invoke(app, ["tool", "channels", "--simulate", "--json"])
    event = json.loads(told.stdout)
    assert event["event"] == "done" and len(event["bands"]) == 2
    assert not {"ssid", "bssid"} & set(told.stdout.lower().split('"'))
