"""The outage watch without a network: every second is given."""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable

import pytest

from ispbench.domain import Place
from ispbench.watch.detector import CameBack, Detector, Event, Look, Slept, WentDown

START = 1_800_000_000.0


def watch(
    seconds: Iterable[float], look: Callable[[float], Look], detector: Detector | None = None
) -> list[Event]:
    detector = detector or Detector()
    return [event for t in seconds for event in detector.feed(look(t))]


def cut(start: float, end: float, *, router: bool | None = True, connected: bool = True):  # type: ignore[no-untyped-def]
    """A network where the internet goes away from ``start`` to ``end``."""

    def look(t: float) -> Look:
        if start <= t < end:
            return Look(START + t, False, router if connected else None, connected)
        return Look(START + t, True, None if router is None else True)

    return look


@pytest.mark.parametrize("phase", [0.0, 0.2, 0.5, 0.8, 0.99])
@pytest.mark.parametrize("length", [5.0, 6.0, 30.0, 3600.0])
def test_every_outage_of_five_seconds_or_more_is_found(length: float, phase: float) -> None:
    begin = 100 + phase
    events = watch(range(0, 200 + int(length)), cut(begin, begin + length))
    down, back = events
    assert isinstance(down, WentDown) and isinstance(back, CameBack)
    assert down.place is back.place is Place.ISP
    assert abs(down.at - START - begin) <= 1
    assert abs((back.at - back.since) - length) <= 1


@pytest.mark.parametrize("length", [1, 2, 3])
def test_a_few_lost_probes_are_not_an_outage(length: float) -> None:
    assert watch(range(200), cut(100, 100 + length)) == []


def test_a_bad_wifi_is_not_a_series_of_outages() -> None:
    """One probe in ten lost, for a day. In doubt, three servers are asked at once."""
    rng, detector = random.Random(3), Detector()  # noqa: S311 - simulation
    events: list[Event] = []
    for t in range(86_400):
        asked = 3 if detector.in_doubt else 1
        answered = any(rng.random() > 0.1 for _ in range(asked))
        events += detector.feed(Look(START + t, answered, rng.random() > 0.1))
    assert events == []


def test_a_silent_router_is_the_home() -> None:
    events = watch(range(200), cut(50, 80, router=False))
    assert [e.place for e in events if not isinstance(e, Slept)] == [Place.HOME, Place.HOME]


def test_the_wifi_gone_is_the_home() -> None:
    events = watch(range(200), cut(50, 80, connected=False))
    assert [e.place for e in events if not isinstance(e, Slept)] == [Place.HOME, Place.HOME]


def test_a_router_that_never_answers_says_nothing() -> None:
    def look(t: float) -> Look:
        return Look(START + t, not 50 <= t < 80, False)

    events = watch(range(200), look)
    assert [e.place for e in events if not isinstance(e, Slept)] == [Place.UNKNOWN] * 2


def test_the_side_is_the_one_of_most_of_it() -> None:
    """The router restarts by itself in the middle of an outage of the ISP."""

    def look(t: float) -> Look:
        return Look(START + t, not 50 <= t < 150, not 60 <= t < 80)

    _, back = watch(range(200), look)
    assert isinstance(back, CameBack) and back.place is Place.ISP


def test_sleeping_is_not_an_outage() -> None:
    """The lid closes for eight hours, and the Wi-Fi takes 20 seconds to come back."""
    asleep = 8 * 3600
    seconds = [*range(100), *range(100 + asleep, 300 + asleep)]
    events = watch(seconds, cut(100 + asleep, 120 + asleep, connected=False))
    assert events == [Slept(START + 99, START + 100 + asleep)]


def test_without_internet_after_waking_up_it_is_one() -> None:
    asleep = 3600
    seconds = [*range(100), *range(100 + asleep, 700 + asleep)]
    slept, down, back = watch(seconds, cut(100 + asleep, 500 + asleep))
    assert isinstance(slept, Slept) and isinstance(down, WentDown) and isinstance(back, CameBack)
    assert (back.since, back.at) == (START + 100 + asleep, START + 500 + asleep)


def test_going_to_sleep_during_an_outage_ends_what_was_seen() -> None:
    seconds = [*range(130), *range(5000, 5100)]
    _, back, slept = watch(seconds, cut(100, 4000))
    assert isinstance(back, CameBack) and back.at == START + 129
    assert isinstance(slept, Slept)


def test_the_clock_set_back_does_not_confuse_it() -> None:
    seconds = [*range(100), *range(40, 200)]
    events = watch(seconds, cut(150, 160))
    assert [type(e) for e in events] == [Slept, WentDown, CameBack]
