from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from ispbench.analysis import anatel, emodel, stats
from ispbench.analysis.compare import Outcome, compare, compare_metric
from ispbench.analysis.metrics import RunMetrics
from ispbench.analysis.periods import Period, distance, period_of, shares
from ispbench.analysis.verdicts import (
    Criterion,
    Level,
    builtin_thresholds,
    parse_thresholds,
    verdicts,
)

SP = ZoneInfo("America/Sao_Paulo")


# --- stats -------------------------------------------------------------------------------------


def test_percentile_matches_type_7() -> None:
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert stats.percentile(values, 50) == 3.0
    assert stats.percentile(values, 10) == pytest.approx(1.4)
    assert stats.percentile(values, 90) == pytest.approx(4.6)
    assert stats.percentile([], 50) is None
    assert stats.percentile([7.0], 95) == 7.0


def test_jitter_is_mean_consecutive_difference() -> None:
    assert stats.jitter([10.0, 12.0, 11.0, 15.0]) == pytest.approx((2 + 1 + 4) / 3, abs=1e-3)
    assert stats.jitter([10.0]) is None


def test_lost_probes_are_never_zero() -> None:
    summary = stats.summarize_rtts([10_000, None, 12_000, None, None, 11_000])
    assert summary.sent == 6
    assert summary.received == 3
    assert summary.loss_pct == 50.0
    assert summary.min_ms == 10.0
    assert summary.max_loss_burst == 2
    assert summary.p50_ms == 11.0


def test_all_probes_lost_gives_no_latency() -> None:
    summary = stats.summarize_rtts([None, None])
    assert summary.loss_pct == 100.0
    assert summary.p50_ms is None
    assert summary.jitter_ms is None


def test_max_loss_burst() -> None:
    assert stats.max_loss_burst([True, False, False, True, False]) == 2
    assert stats.max_loss_burst([]) == 0


# --- call score --------------------------------------------------------------------------------


def test_call_score_falls_with_loss_and_delay() -> None:
    clean = emodel.call_mos(20, 1, 0)
    lossy = emodel.call_mos(20, 1, 5)
    slow = emodel.call_mos(400, 1, 0)
    assert clean is not None and lossy is not None and slow is not None
    assert clean > 4.3
    assert lossy < clean
    assert slow < clean
    assert emodel.call_mos(None, 1, 0) is None
    assert 1.0 <= emodel.mos_from_r(-5) <= emodel.mos_from_r(50) <= emodel.mos_from_r(120) <= 4.5


# --- periods -----------------------------------------------------------------------------------


def test_periods() -> None:
    assert period_of(datetime(2026, 12, 18, 3, tzinfo=SP)) is Period.DAWN
    assert period_of(datetime(2026, 12, 18, 6, tzinfo=SP)) is Period.MORNING
    assert period_of(datetime(2026, 12, 18, 12, tzinfo=SP)) is Period.AFTERNOON
    assert period_of(datetime(2026, 12, 18, 23, tzinfo=SP)) is Period.EVENING
    night = shares([datetime(2026, 12, 18, 21, tzinfo=SP)] * 4)
    day = shares([datetime(2026, 12, 18, 14, tzinfo=SP)] * 4)
    assert distance(night, night) == 0
    assert distance(night, day) == 1


# --- run metrics for the analysis tests ---------------------------------------------------------

_BASE = datetime(2026, 12, 7, 20, 0, tzinfo=SP)


def metrics(i: int = 0, *, hour: int | None = None, **values: Any) -> RunMetrics:
    moment = _BASE + timedelta(hours=i * 7)
    if hour is not None:
        moment = moment.replace(hour=hour)
    fields: dict[str, Any] = {
        "run_id": f"run-{i}",
        "scenario_id": "s",
        "started_at": moment.astimezone(ZoneInfo("UTC")).isoformat(),
        "local_time": moment,
        "method_version": 1,
        "download_mbps": 300.0,
        "upload_mbps": 30.0,
        "latency_ms": 12.0,
        "latency_p95_ms": 18.0,
        "jitter_ms": 1.0,
        "loss_pct": 0.0,
        "bufferbloat_ms": 20.0,
        "games_ms": 12.0,
        "games_p95_ms": 16.0,
        "games_jitter_ms": 1.0,
        "games_loss_pct": 0.0,
        "loaded_upload_ms": 40.0,
    }
    fields.update(values)
    return RunMetrics(**fields)


def series(n: int, **values: Any) -> list[RunMetrics]:
    return [metrics(i, **values) for i in range(n)]


def daily(n: int, **values: Any) -> list[RunMetrics]:
    """One run on each of ``n`` days: the comparison counts days."""
    return [metrics(4 * i, **values) for i in range(n)]


# --- verdicts ----------------------------------------------------------------------------------


def test_builtin_thresholds_load() -> None:
    thresholds = builtin_thresholds()
    assert thresholds.version >= 1
    assert {r.id for r in thresholds.uses} >= {"browsing", "streaming", "calls", "games"}
    assert thresholds.games and thresholds.calls


def test_criterion_direction() -> None:
    lower = Criterion("latency_p95_ms", great=30, good=60, fair=100)
    assert lower.level(20) is Level.GREAT
    assert lower.level(80) is Level.FAIR
    assert lower.level(500) is Level.POOR
    higher = Criterion("download_p10_mbps", great=100, good=25, fair=10)
    assert higher.level(150) is Level.GREAT
    assert higher.level(5) is Level.POOR


def test_verdict_names_the_deciding_criterion() -> None:
    thresholds = parse_thresholds(
        """
version = 1
[[use]]
id = "games"
label = "Jogos online"
source = "teste"
criteria = [
  { metric = "games_p95_ms", great = 30, good = 60, fair = 100 },
  { metric = "games_loss_pct", great = 0.1, good = 0.5, fair = 2 },
]
"""
    )
    runs = series(12, games_loss_pct=1.2)
    (verdict,) = verdicts(runs, thresholds.uses)
    assert verdict.level is Level.FAIR
    assert "perda até os servidores de jogos de 1,2%" in verdict.reason
    assert verdict.sentence.startswith("Regular para jogos online")
    assert verdict.enough_data


def test_verdict_shows_the_worst_period_and_few_data() -> None:
    rules = builtin_thresholds().uses
    evening = [metrics(i, hour=21, games_p95_ms=120.0) for i in range(3)]
    morning = [metrics(i + 10, hour=9) for i in range(6)]
    games = {v.rule.id: v for v in verdicts(evening + morning, rules)}["games"]
    assert games.level is Level.GOOD
    assert games.worst_period is Period.EVENING
    assert games.worst_period_level is Level.POOR
    assert not games.enough_data
    assert "à noite" in games.sentence
    assert "poucos dados" in games.sentence


def test_unknown_metric_in_thresholds_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown metric"):
        parse_thresholds(
            'version = 1\n[[use]]\nid="x"\nlabel="X"\nsource="s"\n'
            'criteria=[{metric="nope", great=1, good=2, fair=3}]\n'
        )


# --- comparison --------------------------------------------------------------------------------


def test_clear_difference_names_the_better_side() -> None:
    a = daily(10, download_mbps=300.0)
    b = [replace(m, download_mbps=150.0 + i) for i, m in enumerate(daily(10))]
    result = compare_metric("download_mbps", a, b)
    assert result.outcome is Outcome.A_BETTER
    assert result.ci_low is not None and result.ci_high is not None
    assert result.ci_high < 0
    latency = compare_metric("latency_ms", daily(10, latency_ms=30.0), daily(10, latency_ms=10.0))
    assert latency.outcome is Outcome.B_BETTER


def test_small_difference_is_not_relevant() -> None:
    a = [replace(m, latency_ms=12.0 + 0.1 * i) for i, m in enumerate(daily(10))]
    b = [replace(m, latency_ms=12.5 + 0.1 * i) for i, m in enumerate(daily(10))]
    assert compare_metric("latency_ms", a, b).outcome is Outcome.SAME


def test_few_days_say_few_data() -> None:
    result = compare(daily(4), daily(20))
    assert all(m.outcome is Outcome.FEW_DATA for m in result.measured)
    assert result.summary().startswith("Ainda é cedo para concluir")


def test_metric_missing_on_one_side_is_not_measured() -> None:
    result = compare_metric("jitter_ms", daily(10, jitter_ms=None), daily(10))
    assert result.outcome is Outcome.NO_DATA


def test_the_same_data_gives_the_same_answer() -> None:
    a = [replace(m, download_mbps=200.0 + 7 * (i % 4)) for i, m in enumerate(daily(12))]
    b = [replace(m, download_mbps=210.0 + 5 * (i % 3)) for i, m in enumerate(daily(12))]
    assert compare_metric("download_mbps", a, b) == compare_metric("download_mbps", a, b)


def test_different_hours_warn_and_compare_by_period() -> None:
    night = [metrics(4 * i, hour=21) for i in range(8)]
    day = [metrics(4 * i, hour=14) for i in range(8)] + [metrics(80 + i, hour=21) for i in range(3)]
    result = compare(night, day, name_a="Casa", name_b="Trabalho")
    assert result.period_warning is not None
    assert "Casa" in result.period_warning
    assert Period.EVENING in result.by_period


def test_mixed_method_versions_warn() -> None:
    old = [replace(m, method_version=0) for m in daily(6)]
    assert compare(old, daily(6)).method_warning is not None


def test_speeds_of_different_tests_warn() -> None:
    mlab, cloudflare = (daily(6, speed_provider=p) for p in ("ndt7", "cloudflare"))
    text = compare(mlab, cloudflare).method_warning
    assert text is not None and "Cloudflare, M-Lab" in text
    assert compare(mlab, daily(6, speed_provider="ndt7")).method_warning is None
    assert compare(mlab, daily(6)).method_warning is None  # one side has no speed at all


# --- Anatel-style indicators -------------------------------------------------------------------


def test_anatel_needs_a_plan_and_counts_busy_hours_only() -> None:
    assert anatel.monthly(series(12), None) == []
    busy = [metrics(i, hour=15, download_mbps=480.0) for i in range(10)]
    slow = [metrics(30 + i, hour=15, download_mbps=150.0) for i in range(2)]
    night = [metrics(50 + i, hour=23, download_mbps=1.0) for i in range(5)]
    (month,) = anatel.monthly(busy + slow + night, 500)
    assert month.runs == 12
    assert month.instant_ok_share == pytest.approx(10 / 12, abs=1e-4)
    assert month.instant_met is False
    assert month.average_met is True


def test_anatel_with_few_runs_does_not_judge() -> None:
    (month,) = anatel.monthly([metrics(i, hour=15) for i in range(3)], 300)
    assert month.instant_met is None
    assert not month.enough_data
