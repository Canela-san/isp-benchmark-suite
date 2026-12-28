"""When the app tells a person to change the DNS: the rule, the words, and which runs count."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from ispbench.analysis.dns_advice import Problem, dns_advice, worth_changing
from ispbench.analysis.metrics import RunMetrics
from ispbench.domain import LatencySeries, Phase, ProbeKind, RunBundle
from ispbench.domain import flags as run_flags
from ispbench.netinfo import NetContext
from ispbench.probes.names import LESS_VISITED, less_visited
from ispbench.probes.net import DNS_NAMES
from ispbench.services import DNS_MIN_RUNS, Measured, dns_notice
from ispbench.targets import DNS_SYSTEM_NEW
from tests.factories import make_run


def run(**dns: float | None) -> RunMetrics:
    """A run whose DNS is as good as the public one, except for what is given."""
    values: dict[str, Any] = {
        "dns_system_ms": 10.0,
        "dns_public_ms": 10.0,
        "dns_system_new_ms": 20.0,
        "dns_public_new_ms": 15.0,
        "dns_system_new_loss_pct": 0.0,
        "dns_public_new_loss_pct": 0.0,
    }
    return RunMetrics(
        run_id="r",
        scenario_id="s",
        started_at="2026-12-26T12:00:00Z",
        local_time=datetime(2026, 12, 26, 9, tzinfo=UTC),
        method_version=1,
        **{**values, **dns},
    )


SLOW = run(dns_system_ms=4.0, dns_system_new_ms=191.0, dns_public_new_ms=13.0)


@pytest.mark.parametrize(
    ("known", "new", "lost", "worth"),
    [
        (0.0, 0.0, 0.0, False),
        (-7.0, 178.0, 30.0, True),  # a real one: quick for famous names, slow for the others
        (-7.0, 38.0, 0.0, False),
        (25.0, 0.0, 0.0, True),
        (0.0, 0.0, 30.0, True),
        (0.0, 0.0, 20.0, False),  # two of ten: may be chance
        (25.0, -80.0, 0.0, False),  # better at one thing, worse at another
        (-30.0, 90.0, 0.0, False),
        (None, None, None, False),
        (None, None, 100.0, True),
    ],
)
def test_only_a_difference_people_feel_counts(
    known: float | None, new: float | None, lost: float | None, worth: bool
) -> None:
    assert worth_changing(known, new, lost) is worth


@pytest.mark.parametrize(
    ("metrics", "problem", "words"),
    [
        (SLOW, Problem.NEW, ("191 ms", "13,0 ms", "os outros")),
        (run(dns_system_ms=60.0), Problem.KNOWN, ("60,0 ms", "10,0 ms")),
        (run(dns_system_new_loss_pct=40.0), Problem.LOST, ("40%", "0%")),
        (
            run(dns_system_ms=None, dns_system_new_ms=None, dns_system_new_loss_pct=100.0),
            Problem.SILENT,
            ("não respondeu 100%",),
        ),
    ],
)
def test_the_words_match_the_problem(
    metrics: RunMetrics, problem: Problem, words: tuple[str, ...]
) -> None:
    advice = dns_advice([metrics])
    assert advice is not None and advice.problem is problem
    assert all(word in advice.text for word in words), advice.text
    assert "—" not in advice.text  # no number missing


def test_slow_and_losing_says_both() -> None:
    advice = dns_advice([replace(SLOW, dns_system_new_loss_pct=35.0)])
    assert advice is not None and "35% das perguntas sem resposta" in advice.text


def test_one_bad_moment_among_many_is_not_a_reason() -> None:
    assert dns_advice([SLOW, run(), run(), run(), run()]) is None
    assert dns_advice([SLOW, run(), SLOW, SLOW, run()]) is not None


def test_runs_that_did_not_compare_say_nothing() -> None:
    old = run(dns_system_ms=90.0, dns_system_new_loss_pct=None, dns_public_new_loss_pct=None)
    assert dns_advice([old]) is None
    assert dns_advice([]) is None


# --- which runs count -----------------------------------------------------------------------------


def measured(metrics: RunMetrics, server: str | None = "10.0.0.1", *flags: str) -> Measured:
    series = LatencySeries(
        target_id=DNS_SYSTEM_NEW, address=server, probe=ProbeKind.DNS, ip_version=4,
        phase=Phase.IDLE, sent=10,
        received=10, loss_pct=0.0,
    )  # fmt: skip
    record = make_run(flags=flags)
    bundle = RunBundle(run=record, latency=(series,) if server else ())
    return replace(Measured.of(bundle), metrics=metrics)


def test_the_notice_needs_it_to_repeat() -> None:
    assert dns_notice([measured(SLOW)] * (DNS_MIN_RUNS - 1)) is None
    found = dns_notice([measured(SLOW)] * DNS_MIN_RUNS)
    assert found is not None and found.server == "10.0.0.1"


def test_the_notice_goes_away_with_a_new_dns() -> None:
    before = [measured(SLOW)] * 5
    assert dns_notice([measured(run(), "1.1.1.1"), *before]) is None
    # Changed on the router: the address stays, and the last runs tell.
    assert dns_notice([measured(run())] * 3 + before) is None


def test_other_networks_do_not_count() -> None:
    vpn = measured(SLOW, "10.8.0.1", run_flags.VPN)
    old = measured(SLOW, None)
    assert dns_notice([vpn, vpn, vpn]) is None
    found = dns_notice([vpn, *[measured(SLOW)] * 2, old, measured(SLOW)])
    assert found is not None and found.server == "10.0.0.1"


# --- the names and the server ---------------------------------------------------------------------


def test_the_sites_are_real_names_and_not_the_famous_ones() -> None:
    # Many: a campaign asks ten an hour, and the DNS remembers what was asked in the last day.
    assert len(LESS_VISITED) == len(set(LESS_VISITED)) > 900
    assert all(name.startswith("www.") and name.isascii() for name in LESS_VISITED)
    famous = {f"www.{name}" for name in DNS_NAMES}
    assert not famous & set(LESS_VISITED)


@pytest.mark.parametrize("servers", [1, 2, 4])
def test_every_server_gets_the_same_sites_and_its_share_of_first_times(servers: int) -> None:
    drawn = less_visited(12, servers)
    assert len(drawn) == servers
    assert all(sorted(names) == sorted(drawn[0]) for names in drawn)
    seen: set[str] = set()
    first = [0] * servers
    for turn in zip(*drawn, strict=True):
        for who, name in enumerate(turn):
            first[who] += name not in seen
        seen.update(turn)
    assert first == [12 // servers] * servers


def test_the_dns_in_use_is_the_first_ipv4() -> None:
    def in_use(*servers: str) -> str | None:
        return NetContext(os="x", dns_servers=servers).dns_in_use

    assert in_use("2001:db8::1", "10.0.0.1", "10.0.0.2") == "10.0.0.1"
    assert in_use("2001:db8::1") == "2001:db8::1"
    assert in_use() is None
