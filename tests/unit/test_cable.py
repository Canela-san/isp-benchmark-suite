"""How steady a connection is, and the port of the cable: when it drops from a gigabit to 100 Mbps,
what is said and what is compared."""

from __future__ import annotations

import struct
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ispbench import netinfo
from ispbench.analysis.cable import cable, episode_text, says
from ispbench.analysis.diagnosis import Culprit, diagnose
from ispbench.analysis.metrics import RunMetrics, run_metrics
from ispbench.analysis.stability import ITEMS, PORT, level, stability, word
from ispbench.analysis.verdicts import Level
from ispbench.domain import Medium, PortDrop, Run, RunBundle, WatchSpan, new_id
from ispbench.domain.flags import PORT_BELOW, PORT_SLOWED
from ispbench.storage import Database
from ispbench.watch.ports import Blinked, Dropped, PortWatch, Recovered
from tests.factories import make_run, make_scenario

LINUX = pytest.mark.skipif(sys.platform != "linux", reason="reads what the Linux kernel says")
GOOD = {
    "loss_pct": 0.0, "jitter_ms": 0.8, "latency_ms": 10.0, "latency_p95_ms": 12.0,
    "micro_per_min": 0.0, "steadiness_pct": 95.0,
}  # fmt: skip


def metrics(**changes: object) -> RunMetrics:
    values: dict[str, object] = {**GOOD, **changes}
    return RunMetrics("r", "s", "", datetime(2026, 12, 1, 12, tzinfo=UTC), 1, **values)  # type: ignore[arg-type]


def score(**changes: object) -> float:
    found = stability(metrics(**changes))
    assert found is not None
    return found.score


# --- the score ------------------------------------------------------------------------------------


def test_a_connection_without_any_fault_has_everything() -> None:
    assert score() == 100
    assert word(100) == "Muito estável" and level(100) is Level.GREAT


@pytest.mark.parametrize(
    ("worse", "worst"),
    [
        ({"loss_pct": 4.0}, "loss_pct"),
        ({"jitter_ms": 35.0}, "jitter_ms"),
        ({"latency_p95_ms": 95.0}, "peaks_ms"),
        ({"micro_per_min": 7.0}, "micro_per_min"),
        ({"steadiness_pct": 25.0}, "steadiness_pct"),
        ({"flags": (PORT_SLOWED,)}, PORT),
    ],
)
def test_one_thing_going_wrong_is_enough(worse: dict[str, object], worst: str) -> None:
    """The average of the others must not hide it: a call drops all the same."""
    found = stability(metrics(**worse))
    assert found is not None and found.worst == worst
    assert found.score < 55
    average = sum(found.items.values()) / len(found.items)
    assert found.score == pytest.approx((average + found.items[worst]) / 2, abs=0.06)


def test_worse_is_never_a_better_score() -> None:
    for item in ITEMS:
        values = [x / 4 for x in range(500)]
        scores = [item.score(v) for v in values]
        assert all(0 <= s <= 100 for s in scores)
        assert scores == sorted(scores, reverse=item.key != "steadiness_pct"), item.key


def test_without_the_probes_there_is_no_score() -> None:
    assert stability(metrics(loss_pct=None, jitter_ms=None)) is None
    assert stability(metrics(loss_pct=None, latency_p95_ms=None, micro_per_min=None,
                             steadiness_pct=None)) is None  # fmt: skip


def test_the_words_cover_every_score() -> None:
    assert [word(s) for s in (90, 75, 50, 0)] == ["Muito estável", "Estável", "Oscila", "Instável"]
    assert [level(s) for s in (89.9, 74.9, 49.9)] == [Level.GOOD, Level.FAIR, Level.POOR]


# --- what the system says of the port -------------------------------------------------------------


@LINUX
def test_the_modes_of_both_ends() -> None:
    from ispbench.netinfo.linux import fastest, parse_modes

    answer = bytearray(44)
    struct.pack_into("I", answer, 4, 0b10_1111)  # up to 1000 full
    struct.pack_into("I", answer, 32, 0b00_1111)  # the router does 100
    assert parse_modes(bytes(answer)) == (1000.0, 100.0)
    assert fastest(0) is None and fastest(1 << 12) == 10_000.0


@LINUX
def test_only_the_cables_of_the_computer(tmp_path: Path) -> None:
    from ispbench.netinfo.linux import ports_linux

    def card(name: str, speed: str, *, wifi: bool = False, real: bool = True) -> None:
        base = tmp_path / name
        base.mkdir()
        (base / "type").write_text("1\n")
        (base / "speed").write_text(speed)
        (base / "operstate").write_text("up")
        if real:
            (base / "device").mkdir()
        if wifi:
            (base / "wireless").mkdir()

    card("eth0", "100\n")
    card("eth1", "-1\n")  # no cable
    card("wlan0", "0\n", wifi=True)
    found = ports_linux(tmp_path)
    assert found["eth0"] == 100.0 and found["eth1"] == 0.0 and "wlan0" not in found


def test_the_ports_of_this_computer_can_be_read() -> None:
    """On the real system, whichever it is: a computer may have no cable, never a broken answer."""
    found = netinfo.ports()
    assert all(name and speed >= 0.0 for name, speed in found.items())


# --- second by second -----------------------------------------------------------------------------


def watched(*changes: tuple[float, float], until: float, best: float = 0.0) -> list[object]:
    """``(at, speed)``, in order, looked at every 2 seconds."""
    watch, found, now = PortWatch(best), [], 0.0
    while now <= until:
        speed = next(s for at, s in reversed(changes) if at <= now)
        found += watch.feed(now, {"eth0": speed})
        now += 2
    return found


def test_from_a_gigabit_to_a_hundred_and_back() -> None:
    found = watched((0, 1000), (100, 0), (104, 100), (500, 0), (504, 1000), until=600)
    assert found == [Dropped("eth0", 104, 1000, 100), Recovered("eth0", 504)]


def test_settling_on_a_speed_is_not_a_drop() -> None:
    """Two ends agree on a speed going through the lower ones."""
    assert watched((0, 1000), (100, 0), (102, 10), (104, 100), (106, 1000), until=200) == []


def test_a_loose_plug_and_a_plug_that_was_pulled() -> None:
    assert watched((0, 1000), (100, 0), (108, 1000), until=200) == [
        Blinked("eth0", 100, 108, 1000)
    ]  # fmt: skip
    assert watched((0, 1000), (100, 0), (700, 1000), until=800) == []


def test_starting_already_below_what_it_did_here() -> None:
    assert watched((0, 100), until=60, best=1000) == [Dropped("eth0", 0, 1000, 100)]
    assert watched((0, 100), until=60) == []  # a card that only does 100 is not a problem


def test_sleeping_is_not_a_problem_of_the_cable() -> None:
    watch = PortWatch()
    for now in range(0, 20, 2):
        assert watch.feed(now, {"eth0": 1000}) == []
    watch.forget()
    found = []
    for now in range(5000, 5030, 2):
        found += watch.feed(now, {"eth0": 10 if now < 5003 else 1000})
    assert found == []


# --- the story of a cable -------------------------------------------------------------------------


def at(hour: float) -> str:
    return f"2026-12-20T{int(hour):02d}:{round(hour % 1 * 60):02d}:00.000Z"


def wired(hour: float, speed: float, *flags: str) -> Run:
    return make_run("s", started_at=at(hour), iface_kind=Medium.ETHERNET, link_mbps=speed,
                    flags=flags)  # fmt: skip


def drop(start: float, end: float | None, after: float = 100.0) -> PortDrop:
    return PortDrop(id=new_id(), scenario_id="s", started_at=at(start), before_mbps=1000.0,
                    ended_at=None if end is None else at(end), after_mbps=after)  # fmt: skip


def test_a_good_cable_says_so() -> None:
    found = cable([wired(h, 1000) for h in range(5)])
    assert found is not None and not found.episodes and found.runs == 5
    assert says(found)[0] == "O cabo mantém 1 Gbps"
    assert cable([make_run("s", iface_kind=Medium.WIFI)]) is None


def test_from_the_runs_alone() -> None:
    runs = [wired(1, 1000), wired(2, 100, PORT_BELOW), wired(3, 100, PORT_BELOW), wired(4, 1000)]
    found = cable(runs)
    assert found is not None and found.down is None and found.below == 2
    (episode,) = found.slowed
    assert (episode.runs, episode.seconds, episode.after) == (2, 7200, 100)
    assert says(found)[0] == "O cabo caiu para 100 Mbps 1 vez"
    still = cable(runs[:3])
    assert still is not None and still.down is not None and still.last == 100
    assert says(still)[0] == "O cabo está a 100 Mbps"
    assert episode_text(still.down) == "1 Gbps para 100 Mbps"


def test_what_the_watch_saw_and_the_runs_during_it_are_one() -> None:
    runs = [wired(1, 1000), wired(3, 100, PORT_BELOW), wired(9, 1000)]
    found = cable(runs, [drop(2, 5), drop(6, 6.1, after=0)])
    assert found is not None and len(found.slowed) == 1 and len(found.blinks) == 1
    assert found.slowed[0].runs == 1 and found.slowed[0].seconds == 3 * 3600


def test_turning_the_computer_off_does_not_split_a_drop() -> None:
    off = [WatchSpan(id="a", scenario_id="s", started_at=at(1), ended_at=at(4)),
           WatchSpan(id="b", scenario_id="s", started_at=at(8), ended_at=at(10))]  # fmt: skip
    found = cable([], [drop(2, 4), drop(8, None)], off)
    assert found is not None and len(found.episodes) == 1 and found.down is not None
    # Watched and well in between: those are two.
    on = [WatchSpan(id="a", scenario_id="s", started_at=at(1), ended_at=at(10))]
    twice = cable([], [drop(2, 4), drop(8, None)], on)
    assert twice is not None and len(twice.episodes) == 2


# --- in the database ------------------------------------------------------------------------------


def speeds(db: Database) -> dict[float, bool]:
    return {r.link_mbps or 0: PORT_BELOW in r.flags for r in db.runs.select()}


def test_a_faster_run_marks_the_slow_ones_of_before(db: Database) -> None:
    here, there = make_scenario(title="Casa"), make_scenario(title="Amigo")
    db.scenarios.add(here)
    db.scenarios.add(there)
    db.runs.add(RunBundle(run=make_run(there.id, iface_kind=Medium.ETHERNET, link_mbps=10.0)))
    db.runs.add(RunBundle(run=make_run(here.id, iface_kind=Medium.ETHERNET, link_mbps=100.0)))
    assert db.runs.mark_ports(here.id) == 0
    db.runs.add(RunBundle(run=make_run(here.id, iface_kind=Medium.ETHERNET, link_mbps=1000.0)))
    assert db.runs.mark_ports(here.id) == 1 and db.runs.best_port(here.id) == 1000
    assert speeds(db) == {10.0: False, 100.0: True, 1000.0: False}
    assert db.runs.mark_ports(here.id) == 0  # nothing left to change


def test_each_card_has_its_own_best_in_one_pass(db: Database) -> None:
    """Twice the runs, twice the work: it is asked after every measurement. Counted in steps of
    the database, and not in time."""
    scenario = make_scenario()
    db.scenarios.add(scenario)
    steps, done = [0], []

    def step() -> int:
        steps[0] += 1
        return 0

    cards, speeds_of = (None, "a", "b"), (100.0, 1000.0, 2500.0, None)
    for size in (200, 400):
        have = len(db.runs.select())
        for n in range(have, size):
            db.runs.add(RunBundle(run=make_run(
                scenario.id, iface_kind=Medium.ETHERNET, adapter_key=cards[n % 3],
                link_mbps=speeds_of[n * 7 % 4] if n % 3 else 100.0,
            )))  # fmt: skip
        steps[0] = 0
        db.conn.set_progress_handler(step, 100)
        db.runs.mark_ports(scenario.id)
        db.conn.set_progress_handler(None, 100)
        done.append(steps[0])
    assert done[1] < 3 * done[0]
    runs = db.runs.select()
    best = {c: max(r.link_mbps or 0 for r in runs if r.adapter_key == c) for c in cards}
    for run in runs:
        slow = run.link_mbps is not None and run.link_mbps < best[run.adapter_key]
        assert (PORT_BELOW in run.flags) is slow


def test_a_port_that_never_did_its_best_is_known_by_both_ends(db: Database) -> None:
    """The first run ever is already at 100: the card and the router say they do a gigabit."""
    scenario = make_scenario()
    db.scenarios.add(scenario)
    both = {"port_max_mbps": 1000.0, "port_peer_mbps": 1000.0}
    db.runs.add(RunBundle(run=make_run(scenario.id, iface_kind=Medium.ETHERNET, link_mbps=100.0,
                                   context=both)))  # fmt: skip
    assert db.runs.mark_ports(scenario.id) == 1
    old_router = {"port_max_mbps": 1000.0, "port_peer_mbps": 100.0}
    db.runs.add(RunBundle(run=make_run(scenario.id, iface_kind=Medium.ETHERNET, link_mbps=99.0,
                                   adapter_key="x", context=old_router)))  # fmt: skip
    db.runs.mark_ports(scenario.id)
    assert speeds(db)[100.0]


def test_the_result_blames_the_cable() -> None:
    run = wired(1, 100, PORT_BELOW)
    bundle = RunBundle(run=run)
    found = diagnose(bundle, run_metrics(bundle))
    assert found.culprit is Culprit.SLOW_CABLE and "já foi mais rápida" in found.explanation
