"""How often the comparison is wrong, with simulated ISPs (docs/plano/12-analise-e-graficos.md,
12.10 and 12.15). Runs of one day look alike: that is what these ISPs do, and what a margin of
error by run gets wrong."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from ispbench.analysis.compare import MIN_DAYS, Outcome, _t975, compare_metric
from ispbench.analysis.metrics import RunMetrics

SP = ZoneInfo("America/Sao_Paulo")
START = datetime(2026, 12, 1, tzinfo=SP)
DECIDED = (Outcome.A_BETTER, Outcome.B_BETTER)


def isp(
    rng: random.Random, *, days: int, per_day: int, varies: float, speed: float = 500.0
) -> list[RunMetrics]:
    """An ISP whose days differ by ``varies`` and whose runs differ by 8% within the day, with one
    run in four at a slow hour."""
    found = []
    for day in range(days):
        today = speed * rng.gauss(1, varies)
        for index in range(per_day):
            when = START + timedelta(days=day, minutes=index * 24 * 60 / per_day)
            slow = 0.85 if rng.random() < 0.25 else 1.0
            found.append(
                RunMetrics(
                    run_id=f"{day}-{index}",
                    scenario_id="s",
                    started_at="",
                    local_time=when,
                    method_version=1,
                    download_mbps=max(1.0, today * slow * rng.gauss(1, 0.08)),
                )
            )
    return found


@pytest.mark.parametrize("varies", [0.02, 0.08, 0.15])
@pytest.mark.parametrize(("per_day", "tries"), [(1, 600), (5, 600), (48, 150)])
def test_equal_isps_are_rarely_called_different(per_day: int, tries: int, varies: float) -> None:
    rng = random.Random(f"{per_day}|{varies}")  # noqa: S311 - statistics
    wrong = 0
    for index in range(tries):
        days = (MIN_DAYS, 7, 14)[index % 3]
        a, b = (isp(rng, days=days, per_day=per_day, varies=varies) for _ in "ab")
        wrong += compare_metric("download_mbps", a, b).outcome in DECIDED
    assert wrong / tries <= 0.07


@pytest.mark.parametrize("per_day", [5, 48])
def test_two_weeks_find_a_difference_twice_the_threshold(per_day: int) -> None:
    rng = random.Random(per_day)  # noqa: S311 - statistics
    tries, found = 120, 0
    for _ in range(tries):
        a = isp(rng, days=14, per_day=per_day, varies=0.10)
        b = isp(rng, days=14, per_day=per_day, varies=0.10, speed=600.0)
        found += compare_metric("download_mbps", a, b).outcome is Outcome.B_BETTER
    assert found / tries >= 0.80


def test_many_runs_in_few_days_are_still_few_data() -> None:
    rng = random.Random(1)  # noqa: S311 - statistics
    a, b = (isp(rng, days=4, per_day=48, varies=0.02, speed=v) for v in (100.0, 900.0))
    result = compare_metric("download_mbps", a, b)
    assert result.outcome is Outcome.FEW_DATA
    assert (result.days_a, result.n_a) == (4, 192)
    assert "4 dias" in result.sentence("Cabo", "Wi-Fi")


def test_a_day_with_many_runs_does_not_outweigh_the_others() -> None:
    rng = random.Random(2)  # noqa: S311 - statistics
    week = isp(rng, days=7, per_day=2, varies=0.0, speed=500.0)
    busy = isp(rng, days=1, per_day=48, varies=0.0, speed=100.0)
    value = compare_metric("download_mbps", week + busy, week).value_a
    assert value is not None and value > 400


def test_inconclusive_says_how_many_days_are_missing() -> None:
    one = isp(random.Random(0), days=5, per_day=1, varies=0.0)  # noqa: S311 - statistics
    speeds = (450.0, 500.0, 550.0, 480.0, 520.0)
    a = [replace(m, download_mbps=v) for m, v in zip(one, speeds, strict=True)]
    b = [replace(m, download_mbps=v + 55) for m, v in zip(one, speeds, strict=True)]
    result = compare_metric("download_mbps", a, b)
    assert result.outcome is Outcome.INCONCLUSIVE
    assert result.days_needed is not None and result.days_needed > 5
    assert str(result.days_needed) in result.what_is_missing()


@pytest.mark.parametrize(
    ("freedom", "expected"), [(4, 2.7764), (6, 2.4469), (10, 2.2281), (30, 2.0423), (1000, 1.9623)]
)
def test_student_t_matches_the_tables(freedom: int, expected: float) -> None:
    assert _t975(freedom) == pytest.approx(expected, abs=0.001)
