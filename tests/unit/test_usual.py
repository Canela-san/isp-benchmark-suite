"""What is normal here, and what happened while nobody was looking."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from ispbench.domain import (
    Direction,
    Medium,
    Outage,
    Place,
    Profile,
    ResultStatus,
    RunBundle,
    Scenario,
    ThroughputKind,
    ThroughputTest,
    new_id,
)
from ispbench.domain.clock import format_utc
from ispbench.meanwhile import meanwhile
from ispbench.storage import Database
from ispbench.usual import LEAST, Side, before, spread, usual
from tests.factories import make_run, make_scenario

NOW = datetime(2026, 12, 31, 12, tzinfo=UTC)


@pytest.fixture
def home(db: Database) -> Scenario:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    return scenario


def add(db: Database, home: Scenario, hours: float, mbps: float, **run: object) -> str:
    """A run so many hours ago."""
    started = format_utc(NOW - timedelta(hours=hours))
    made = make_run(home.id, **{"started_at": started, "iface_kind": Medium.ETHERNET, **run})
    test = ThroughputTest(
        kind=ThroughputKind.INTERNET, provider="cloudflare", direction=Direction.DOWNLOAD,
        status=ResultStatus.OK, mbps_p50=mbps,
    )  # fmt: skip
    db.runs.add(RunBundle(run=made, throughput=(test,)))
    return made.id


def test_where_half_of_them_are() -> None:
    assert spread("download_mbps", [100.0] * (LEAST - 1)) is None
    found = spread("download_mbps", [float(x) for x in range(101)])
    assert found is not None and (found.least, found.low, found.high, found.most) == (5, 25, 75, 95)
    assert [found.side(v) for v in (10, 25, 50, 75, 90)] == [
        Side.BELOW, Side.INSIDE, Side.INSIDE, Side.INSIDE, Side.ABOVE
    ]  # fmt: skip
    assert found.worse(10) and not found.worse(90)
    slow = replace(found, metric="latency_ms")
    assert slow.worse(90) and not slow.worse(10)


def test_a_run_is_compared_with_the_ones_of_the_same_connection_before_it(
    db: Database, home: Scenario
) -> None:
    for n in range(8):
        add(db, home, 24 + n, 500 + n)
        add(db, home, 24 + n, 90, iface_kind=Medium.WIFI)
    add(db, home, 24 * 40, 10)  # another month
    add(db, home, 30, 10, profile=Profile.LAN)
    ignored = add(db, home, 30, 10)
    db.runs.set_ignored([ignored], True)
    add(db, home, 1, 10)  # it came later
    asked = db.runs.get(add(db, home, 2, 300))
    assert asked is not None
    assert len(before(db, asked)) == 8
    found = usual(db, asked)["download_mbps"]
    assert found.runs == 8 and 501 <= found.low <= found.high <= 506 and found.worse(300)
    assert "latency_ms" not in usual(db, asked)  # nobody measured it


def test_by_wifi_the_room_counts_when_there_are_enough(db: Database, home: Scenario) -> None:
    for n in range(LEAST):
        add(db, home, 24 + n, 400, iface_kind=Medium.WIFI, room="Sala")
    for n in range(LEAST - 1):
        add(db, home, 24 + n, 50, iface_kind=Medium.WIFI, room="Cozinha")
    by_room = {}
    for room in ("Sala", "Cozinha"):
        run = db.runs.get(add(db, home, 1, 100, iface_kind=Medium.WIFI, room=room))
        assert run is not None
        by_room[room] = usual(db, run)["download_mbps"]
    assert by_room["Sala"].low == 400 and by_room["Sala"].runs == LEAST
    assert by_room["Cozinha"].runs == 2 * LEAST - 1  # of the whole home


def test_while_the_app_was_closed(db: Database, home: Scenario) -> None:
    for n in range(20):
        add(db, home, 24 * 3 + n, 500 + n)
    for n in range(5):
        add(db, home, 1 + n, 200 + n)
        add(db, home, 1 + n, 50, iface_kind=Medium.WIFI) if n < 2 else None
    fell = NOW - timedelta(hours=5)
    db.outages.save(Outage(id=new_id(), scenario_id=home.id, started_at=format_utc(fell),
                           ended_at=format_utc(fell + timedelta(minutes=14)),
                           place=Place.ISP))  # fmt: skip
    found = meanwhile(db, home, format_utc(NOW - timedelta(hours=12)), NOW)
    assert found is not None
    assert (found.runs, found.connection, found.download_mbps) == (7, "Cabo", 202)
    assert found.download_side is Side.BELOW
    assert (found.falls, found.down_s) == (1, 14 * 60)


def test_when_there_is_nothing_to_tell(db: Database, home: Scenario) -> None:
    add(db, home, 5, 500)
    for since in ("", "ontem"):
        assert meanwhile(db, home, since, NOW) is None
    for hours in (1, 12, 24 * 90):  # a moment ago, with a single run, and too long ago
        assert meanwhile(db, home, format_utc(NOW - timedelta(hours=hours)), NOW) is None
