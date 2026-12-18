from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ispbench.domain import (
    Direction,
    LatencySeries,
    Phase,
    ProbeKind,
    ResultStatus,
    RouteHop,
    Run,
    RunBundle,
    RunPrivate,
    Scenario,
    ThroughputKind,
    ThroughputTest,
)
from ispbench.domain.clock import format_utc, parse_utc
from tests.factories import make_run, make_scenario


def test_scenario_needs_a_title() -> None:
    with pytest.raises(ValueError, match="title"):
        make_scenario(title="   ")


def test_scenario_refuses_unknown_band() -> None:
    with pytest.raises(ValueError, match="band"):
        make_scenario(wifi_band_ghz=3.0)


def test_scenario_refuses_negative_plan() -> None:
    with pytest.raises(ValueError, match="plan_down_mbps"):
        make_scenario(plan_down_mbps=-1)


def test_run_context_must_be_json() -> None:
    with pytest.raises(TypeError):
        make_run(context={"when": datetime.now(UTC)})


@given(sent=st.integers(0, 10_000), data=st.data())
def test_latency_series_accepts_consistent_counts(sent: int, data: st.DataObject) -> None:
    received = data.draw(st.integers(0, sent))
    loss = data.draw(st.floats(0, 100))
    series = LatencySeries(
        target_id="cloudflare",
        address="1.1.1.1",
        probe=ProbeKind.ICMP,
        ip_version=4,
        phase=Phase.IDLE,
        sent=sent,
        received=received,
        loss_pct=loss,
    )
    assert 0 <= series.received <= series.sent


@pytest.mark.parametrize(
    ("sent", "received", "loss", "ip_version"),
    [(10, 11, 0.0, 4), (10, -1, 0.0, 4), (10, 5, 100.1, 4), (10, 5, -0.1, 4), (10, 5, 50.0, 5)],
)
def test_latency_series_refuses_impossible_values(
    sent: int, received: int, loss: float, ip_version: int
) -> None:
    with pytest.raises(ValueError):
        LatencySeries(
            target_id="x",
            address=None,
            probe=ProbeKind.ICMP,
            ip_version=ip_version,
            phase=Phase.IDLE,
            sent=sent,
            received=received,
            loss_pct=loss,
        )


def test_successful_test_has_no_error() -> None:
    with pytest.raises(ValueError, match="error"):
        ThroughputTest(
            kind=ThroughputKind.INTERNET,
            provider="cloudflare",
            direction=Direction.DOWNLOAD,
            status=ResultStatus.OK,
            error="boom",
        )


def test_hops_start_at_one() -> None:
    with pytest.raises(ValueError, match="hop"):
        RouteHop(hop=0)


def test_private_data_must_match_its_run() -> None:
    run: Run = make_run()
    with pytest.raises(ValueError, match="another run"):
        RunBundle(run=run, private=RunPrivate(run_id="someone-else", ssid="x"))


def test_utc_text_round_trip() -> None:
    moment = datetime(2026, 4, 26, 18, 10, 11, 123000, tzinfo=timezone(timedelta(hours=-3)))
    text = format_utc(moment)
    assert text == "2026-04-26T21:10:11.123Z"
    assert parse_utc(text) == moment


def test_naive_times_are_refused() -> None:
    with pytest.raises(ValueError, match="naive"):
        format_utc(datetime(2026, 1, 1))  # noqa: DTZ001
    with pytest.raises(ValueError, match="zone"):
        parse_utc("2026-01-01T00:00:00")


def test_scenario_defaults_are_empty_not_zero() -> None:
    scenario: Scenario = make_scenario()
    assert scenario.plan_down_mbps is None
    assert scenario.isp_asn is None
