"""Micro-cuts, the radio of the Wi-Fi and the list of services, from what each one was told."""

from __future__ import annotations

import random

import pytest

from ispbench.analysis.microcuts import Cut, find_cuts
from ispbench.netinfo.radio import Radio, parse_station, summary, with_survey
from ispbench.targets import DEFAULT_SERVICES, Service, parse_service, parse_services


def packets(seconds: float, *, rtt: float = 20.0, jitter: float = 2.0) -> list[tuple[float, int]]:
    rng = random.Random(5)  # noqa: S311 - simulation
    return [
        (n * 40.0, round((rtt + abs(rng.gauss(0, jitter))) * 1000))
        for n in range(int(seconds * 25))
    ]


def lose(sent: list[tuple[float, int]], first: int, count: int) -> list[tuple[float, int | None]]:
    return [(t, None if first <= n < first + count else r) for n, (t, r) in enumerate(sent)]


@pytest.mark.parametrize(("count", "found"), [(1, 0), (2, 0), (3, 1), (5, 1), (25, 1)])
def test_three_lost_in_a_row_are_a_cut(count: int, found: int) -> None:
    cuts = find_cuts(lose(packets(10), 100, count))
    assert len(cuts) == found
    if cuts:
        assert abs(cuts[0].at_ms - 4000) <= 6 and abs(cuts[0].ms - count * 40) <= 12


def test_all_arriving_late_together_is_also_a_cut() -> None:
    """The Wi-Fi stops for 300 ms to look at other channels, and delivers everything after."""
    sent = [(t, r if not 100 <= n < 108 else round((4300 - t + 20) * 1000)) for n, (t, r) in
            enumerate(packets(10))]  # fmt: skip
    [cut] = find_cuts(sent)
    assert abs(cut.ms - 300) <= 12


def test_a_slow_and_steady_line_has_none() -> None:
    assert find_cuts(packets(20, rtt=600, jitter=8)) == []


def test_a_bad_wifi_losing_one_here_and_there_has_none() -> None:
    rng = random.Random(1)  # noqa: S311 - simulation
    assert find_cuts([(t, None if rng.random() < 0.03 else r) for t, r in packets(20)]) == []


def test_at_the_edges_and_with_nothing_at_all() -> None:
    assert len(find_cuts(lose(packets(10), 0, 5))) == 1
    assert len(find_cuts(lose(packets(10), 245, 5))) == 1
    assert find_cuts([(n * 40.0, None) for n in range(250)]) == []
    assert find_cuts([]) == []


def test_a_program_late_to_send_is_not_a_cut() -> None:
    """The computer was busy for half a second and sent nothing: the network did not fail."""
    sent = [(t if n < 100 else t + 500, r) for n, (t, r) in enumerate(packets(10))]
    assert find_cuts(sent) == []


def test_two_packets_in_the_same_millisecond() -> None:
    assert find_cuts([(0, None), (0, 9000), (40, 9000), (80, None), (80, 9000)]) == []


def test_two_paths_cut_together() -> None:
    assert Cut(1000, 200).meets(Cut(1190, 100)) and Cut(1190, 100).meets(Cut(1000, 200))
    assert not Cut(1000, 200).meets(Cut(1400, 100))


# --- the radio ------------------------------------------------------------------------------------

STATION = """Station 02:00:00:00:00:01 (on wlan0)
	inactive time:	16 ms
	tx packets:	{packets}
	tx retries:	{retries}
	signal:  	-71 [-71, -73] dBm
	tx bitrate:	433.3 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 1
	rx bitrate:	325.0 MBit/s VHT-MCS 7 80MHz short GI VHT-NSS 1
"""
SURVEY = """Survey data from wlan0
	frequency:			5180 MHz
	noise:				-90 dBm
	channel active time:		150 ms
	channel busy time:		99 ms
Survey data from wlan0
	frequency:			5220 MHz [in use]
	noise:				-98 dBm
	channel active time:		{active} ms
	channel busy time:		{busy} ms
"""


def reading(packets: int, retries: int, active: int, busy: int) -> Radio:
    station = parse_station(STATION.format(packets=packets, retries=retries))
    return with_survey(station, SURVEY.format(active=active, busy=busy))


def test_what_iw_says() -> None:
    radio = reading(5000, 100, 2000, 300)
    assert radio == Radio(-71.0, 325.0, 433.3, 5000, 100, -98.0, 2000, 300)
    found = summary(
        [
            ("idle", radio),
            ("idle", reading(5100, 110, 4000, 800)),
            ("download", reading(6000, 190, 9000, 5600)),
            ("upload", reading(9000, 500, 15_000, 11_000)),
        ]
    )
    assert found == {
        "noise_dbm": -98.0,
        "busy_pct": 25.0,  # only while this computer was quiet
        "retry_pct": 9.09,
        "rx_load_mbps": 325.0,
        "tx_load_mbps": 433.3,
    }


def test_what_a_driver_does_not_count_is_not_a_zero() -> None:
    silent = [("idle", reading(900_000 + n * 500, 0, 150, 3)) for n in range(4)]
    found = summary(silent)
    assert "retry_pct" not in found and "busy_pct" not in found
    # A scan made it look again, and it counts from zero each time.
    assert summary([*silent, ("surroundings", reading(1, 0, 160, 40))])["busy_pct"] == 25.0
    assert parse_station("") == Radio() and with_survey(Radio(), "") == Radio()
    assert summary([]) == {}


# --- the services ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "name", "host"),
    [
        ("Banco: www.exemplo.com.br", "Banco", "www.exemplo.com.br"),
        ("www.exemplo.com.br", "exemplo.com.br", "www.exemplo.com.br"),
        ("https://Exemplo.com/entrar?x=1", "exemplo.com", "exemplo.com"),
        ("Banco: https://exemplo.com:443/", "Banco", "exemplo.com"),
    ],
)
def test_services_as_people_write_them(line: str, name: str, host: str) -> None:
    assert parse_service(line) == Service(name, host)


@pytest.mark.parametrize("line", ["", "Banco", "Banco:", "10.0.0.1", "a b.com", "-x.com", "x..com"])
def test_what_is_not_an_address(line: str) -> None:
    with pytest.raises(ValueError):
        parse_service(line)


def test_the_list_and_its_ids() -> None:
    found = parse_services(["A: exemplo.com", "", "B: exemplo.com", "C: outro.com"])
    assert [s.name for s in found] == ["A", "C"]
    assert DEFAULT_SERVICES[0].id == "service:youtube"
    # What a person adds is theirs: neither the name nor the address goes in the id.
    assert found[0].id.startswith("service:") and "exemplo" not in found[0].id
