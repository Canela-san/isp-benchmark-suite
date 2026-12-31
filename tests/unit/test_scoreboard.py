"""The marks of an ISP: what they are made of, how sure they are, and who is ahead."""

from __future__ import annotations

import random
import statistics
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.outages import Day, Fall
from ispbench.analysis.scoreboard import (
    BY_KEY,
    MARKS,
    MIN_DAYS,
    Board,
    ahead,
    board,
    overall,
)
from ispbench.analysis.verdicts import Level
from ispbench.domain import Outage, Place
from ispbench.domain.clock import format_utc

FIRST = datetime(2026, 11, 2, tzinfo=UTC)


def runs(
    days: int = 10, hours: tuple[int, ...] = (9, 15, 20), *, seed: int = 1,
    change: Callable[[int, int], dict[str, float | None]] = lambda *_: {},
) -> list[RunMetrics]:  # fmt: skip
    """A good ISP with a 500/250 plan, a little different each day."""
    chance = random.Random(seed)  # noqa: S311
    made = []
    for day in range(days):
        mood = chance.gauss(1, 0.01)
        for hour in hours:
            at = FIRST + timedelta(days=day, hours=hour)
            values = {
                "download_mbps": 490 * mood * chance.gauss(1, 0.01),
                "upload_mbps": 245 * mood, "latency_ms": 10 / mood, "latency_p95_ms": 14.0,
                "jitter_ms": 1.0, "loss_pct": 0.0, "bufferbloat_ms": 12.0, "micro_per_min": 0.0,
                "steadiness_pct": 92.0,
            } | change(day, hour)  # fmt: skip
            made.append(RunMetrics(f"{day}-{hour}", "s", format_utc(at), at, 1, **values))
    return made


def of(found: Board, key: str) -> float:
    score = found.of(key).score
    assert score is not None
    return score


def day(number: int, *, falls: int = 0, minutes: float = 5.0, watched: float = 24.0) -> Day:
    start = (FIRST + timedelta(days=number)).astimezone().replace(hour=0)
    made = Day(start.date(), [(0.0, watched)])
    for index in range(falls):
        at = start + timedelta(hours=index + 1)
        end = at + timedelta(minutes=minutes)
        outage = Outage(id=f"{number}-{index}", scenario_id="s", started_at=format_utc(at),
                        ended_at=format_utc(end), place=Place.ISP)  # fmt: skip
        made.falls.append((index + 1, index + 1 + minutes / 60, Fall(outage, at, end)))
    return made


def test_every_scale_goes_one_way_and_stays_from_0_to_100() -> None:
    for mark in MARKS:
        for part in mark.parts:
            xs = [x for x, _ in part.scale]
            assert xs == sorted(xs) and all(0 <= y <= 100 for _, y in part.scale)
            low, high = xs[0] - 1, xs[-1] * 1.1 + 1
            scores = [part.score(low + n / 200 * (high - low)) for n in range(201)]
            assert scores in (sorted(scores), sorted(scores, reverse=True)), part.key
            for x, y in part.scale:
                assert part.score(x) == pytest.approx(y)


def test_a_good_isp_and_a_bad_evening() -> None:
    good = board(runs(), plan_down=500, plan_up=250)
    assert all(of(good, k) > 9 for k in ("delivery", "steady", "response", "live"))
    assert good.of("delivery").level is Level.GREAT and good.days == 10 and good.runs == 30

    def slow_nights(_: int, hour: int) -> dict[str, float | None]:
        return {"download_mbps": 200.0} if hour == 20 else {}

    nights = board(runs(change=slow_nights), plan_down=500, plan_up=250)
    assert of(nights, "delivery") < of(good, "delivery") - 2
    assert of(nights, "steady") < of(good, "steady") - 2
    assert of(nights, "response") == of(good, "response")
    worst = nights.of("delivery").worst
    assert worst is not None and worst.part.key == "peak_share"
    assert worst.value == pytest.approx(40)


def test_what_there_is_no_mark_for_and_why() -> None:
    few = board(runs(MIN_DAYS - 1), plan_down=500)
    assert not few.any and "dias" in few.of("response").why
    no_plan = board(runs())
    assert no_plan.of("delivery").score is None and "contratada" in no_plan.of("delivery").why
    assert "vigia" in no_plan.of("falls").why and no_plan.of("falls").level is None
    held = board([replace(m, limited_by="port") for m in runs()], plan_down=500)
    assert "segurou" in held.of("delivery").why and held.held_back == held.runs


def test_one_bad_day_weighs_as_one_day() -> None:
    """However many times it was measured."""

    def bad(number: int, _: int) -> dict[str, float | None]:
        return {"latency_ms": 90.0, "latency_p95_ms": 150.0} if number == 4 else {}

    calm = runs(change=bad)
    often = calm + [m for m in runs(hours=tuple(range(24)), change=bad)
                    if m.local_time.date() == (FIRST + timedelta(days=4)).date()]  # fmt: skip
    a, b = (of(board(r, plan_down=500), "response") for r in (calm, often))
    assert a == pytest.approx(b, abs=0.05)
    assert board(calm, plan_down=500).of("response").error > 0.3


def test_the_margin_holds_the_true_mark() -> None:
    """Many ISPs just like one another, measured for ten days each: the mark each one gets is
    inside the margin of the others about as often as it says."""

    def noisy(seed: int) -> Board:
        chance = random.Random(seed)  # noqa: S311
        moods = [chance.gauss(0, 6) for _ in range(10)]
        return board(runs(change=lambda d, _: {"latency_ms": 25 + moods[d],
                                               "latency_p95_ms": 45 + 2 * moods[d]}),
                     plan_down=500)  # fmt: skip

    found = [noisy(seed).of("response") for seed in range(120)]
    true = statistics.fmean(m.score or 0 for m in found)
    inside = sum(m.low <= true <= m.high for m in found) / len(found)
    assert 0.88 <= inside <= 1.0
    assert statistics.fmean(m.error for m in found) < 1.0


def test_the_falls() -> None:
    calm = board(runs(), days=[day(n) for n in range(10)]).of("falls")
    assert calm.score == 10
    assert calm.error > 1.0  # ten days without one do not promise a month without one
    often = board(runs(), days=[day(n, falls=1 if n % 3 == 0 else 0) for n in range(10)])
    assert 2 < of(often, "falls") < 7
    values = {p.part.key: p.value for p in often.of("falls").parts}
    assert values["falls_month"] == pytest.approx(12) and values["back_min"] == pytest.approx(5)
    assert values["up_pct"] == pytest.approx(100 - 100 * 4 * 5 / (10 * 1440))
    # A day it hardly looked at says nothing.
    assert board(runs(), days=[day(n, watched=0.5) for n in range(10)]).of("falls").score is None


def test_who_is_ahead_only_when_it_is_for_sure() -> None:
    good = board(runs(), plan_down=500, plan_up=250)
    twin = board(runs(seed=2), plan_down=500, plan_up=250)
    bad = board(runs(change=lambda *_: {"latency_ms": 80.0, "latency_p95_ms": 120.0}),
                plan_down=500, plan_up=250)  # fmt: skip
    assert ahead(good.of("response"), bad.of("response")) == -1
    assert ahead(bad.of("response"), good.of("response")) == 1
    assert all(ahead(good.of(k), twin.of(k)) == 0 for k in ("delivery", "response", "live"))
    assert ahead(good.of("falls"), bad.of("falls")) is None


def test_one_mark_only_when_the_person_says_what_matters() -> None:
    found = board(runs(change=lambda *_: {"latency_ms": 80.0, "latency_p95_ms": 120.0}),
                  plan_down=500, plan_up=250)  # fmt: skip
    assert overall(found, {}) is None and overall(found, {"delivery": 0}) is None
    delivery = overall(found, {"delivery": 1})
    both = overall(found, {"delivery": 1, "response": 3, "falls": 3})
    assert delivery is not None and delivery.score == pytest.approx(of(found, "delivery"))
    assert both is not None and both.missing == ("falls",) and both.score < delivery.score
    assert both.score == pytest.approx((of(found, "delivery") + 3 * of(found, "response")) / 4)
    assert overall(found, {"falls": 1}) is None


def test_the_day_is_the_one_of_the_person() -> None:
    assert date(2026, 11, 2) in {m.local_time.date() for m in runs(1)}
    assert BY_KEY["falls"].parts[0].score(100) == 100
