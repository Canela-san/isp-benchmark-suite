"""A game or a meeting, second by second: what counts as a stumble, and whose fault it is."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ispbench.analysis.sitting import (
    MOST_POINTS,
    Kind,
    Moment,
    Why,
    packed,
    stumbles,
    summary,
    unpacked,
)
from ispbench.analysis.verdicts import Level
from ispbench.domain.clock import format_utc
from ispbench.follow import OTHER, World, follow
from ispbench.storage import Database
from tests.factories import make_scenario


def evening(seconds: int = 600, change: Callable[[int], dict[str, Any]] = lambda _: {},
            ) -> list[Moment]:  # fmt: skip
    chance = random.Random(4)  # noqa: S311
    made = []
    for at in range(seconds):
        calm = Moment(at, 2 * chance.uniform(0.8, 1.3), 14 * chance.uniform(0.9, 1.2),
                      9 * chance.uniform(0.9, 1.2), -55.0, 0.2)  # fmt: skip
        made.append(replace(calm, **change(at)))
    return made


def between(first: int, last: int, **values: Any) -> Callable[[int], dict[str, Any]]:
    return lambda at: values if first <= at <= last else {}


def test_a_calm_evening_has_none() -> None:
    found = summary(evening(), Kind.GAME)
    assert found.stumbles == () and found.level is Level.GREAT and "Nenhuma" in found.text
    assert found.latency_ms == pytest.approx(14.7, abs=1) and found.lost_pct == 0
    assert summary([], Kind.GAME).latency_ms is None


@pytest.mark.parametrize(("values", "why", "words"), [
    ({"server": 200.0, "router": 190.0, "other": 195.0, "signal": -80.0}, Why.WEAK, "-80 dBm"),
    ({"server": 200.0, "router": 190.0, "other": 195.0}, Why.HOME, "dentro de casa"),
    ({"server": None, "router": None, "other": None}, Why.HOME, "sem resposta"),
    ({"server": 200.0, "other": 195.0}, Why.ISP, "operadora"),
    ({"server": None, "other": None}, Why.ISP, "Ficou 5 s sem resposta"),
    ({"server": 200.0}, Why.FAR, "Só o servidor"),
    ({"server": 200.0, "other": 195.0, "mbps": 80.0}, Why.BUSY, "80,0 Mbps"),
    ({"server": None, "router": None, "other": None, "connected": False}, Why.AWAY, "saiu da rede"),
])  # fmt: skip
def test_whose_fault_it_is(values: dict[str, Any], why: Why, words: str) -> None:
    (found,) = stumbles(evening(change=between(300, 304, **values)), Kind.GAME)
    assert found.why is why and found.seconds == 5 and found.start == 300
    assert words in found.text


def test_what_nobody_feels_is_not_told() -> None:
    late = evening(change=between(300, 304, server=90.0))
    assert len(stumbles(late, Kind.GAME)) == 1 and stumbles(late, Kind.MEETING) == []
    # A single packet lost, with the rest of the internet fine, goes by unnoticed.
    assert stumbles(evening(change=between(300, 300, server=None)), Kind.GAME) == []
    assert len(stumbles(evening(change=between(300, 300, server=None, other=None)),
                        Kind.GAME)) == 1  # fmt: skip


def test_two_bad_moments_together_are_one() -> None:
    near = evening(change=lambda at: {"server": 200.0} if at in (300, 301, 303, 304) else {})
    apart = evening(change=lambda at: {"server": 200.0} if at in (300, 301, 320, 321) else {})
    assert len(stumbles(near, Kind.GAME)) == 1 and len(stumbles(apart, Kind.GAME)) == 2


def test_a_far_server_has_its_own_usual() -> None:
    """Playing in another continent is slow all the time, and that is not a stumble."""
    far = [replace(m, server=(m.server or 0) + 180) for m in evening()]
    assert stumbles(far, Kind.GAME) == []


def test_how_the_evening_was() -> None:
    bad = summary(evening(3600, lambda at: {"server": None, "other": None} if at % 60 < 5
                          else {}), Kind.GAME)  # fmt: skip
    assert bad.level is Level.POOR and bad.main_reason is Why.ISP
    fair = summary(evening(3600, lambda at: {"server": 200.0} if at in (900, 901, 2000, 2001)
                           else {}), Kind.GAME)  # fmt: skip
    assert fair.level is Level.GOOD and "2 travadas" in fair.text


def test_what_is_kept_is_small_and_comes_back() -> None:
    moments = evening(4 * 3600, between(300, 330, server=None, other=None))
    data = packed(moments, Kind.GAME, "São Paulo")
    assert len(data["line"]) <= MOST_POINTS
    back, whole = unpacked(data), summary(moments, Kind.GAME)
    assert back.stumbles == whole.stumbles and back.level is whole.level
    assert unpacked({}).seconds == 0
    with pytest.raises(ValueError, match="unpack"):
        unpacked({"stumbles": [[1, 2]]})


# --- following ------------------------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        await asyncio.sleep(0)


def world(clock: Clock, broken: Callable[[float], bool] = lambda _: False) -> World:
    async def echo(address: str) -> float | None:
        if broken(clock.now) and address != "r":
            return None
        return {"r": 2.0, OTHER: 9.0}.get(address, 14.0)

    return World(echo=echo, router="r", server="s", server_name="São Paulo",
                 clock=lambda: clock.now, sleep=clock.sleep)  # fmt: skip


def test_it_is_followed_told_and_kept(tmp_path: Path) -> None:
    told: list[tuple[str, dict[str, Any]]] = []
    clock = Clock()
    with Database.open(tmp_path / "a.db") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        made = asyncio.run(follow(
            db, scenario.id, world(clock, lambda now: 100 <= now < 106), Kind.GAME, asyncio.Event(),
            title="Partida", most_s=200, on_event=lambda name, fields: told.append((name, fields)),
        ))  # fmt: skip
        assert made is not None and db.sessions.list(scenario.id) == [made]
        assert [n for n, _ in told].count("tick") == 201
        (stumble,) = [f for n, f in told if n == "stumble"]
        assert stumble["start"] == 100 and "operadora" in stumble["text"]
        assert len(unpacked(made.data).stumbles) == 1
        assert db.sessions.delete(made.id) and db.sessions.list() == []


def test_campaigns_leave_the_speed_out_meanwhile(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    with Database.open(tmp_path / "a.db") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        clock, seen, stop = Clock(), [], asyncio.Event()

        def look(name: str, _: dict[str, Any]) -> None:
            if name == "tick":
                seen.append(db.sessions.going_on(format_utc(now - timedelta(minutes=2))))
                if len(seen) == 10:
                    stop.set()

        made = asyncio.run(follow(db, scenario.id, world(clock), Kind.MEETING, stop, on_event=look))
        assert made is None and all(seen)  # ten seconds are not worth keeping
        assert db.sessions.list() == []
        assert not db.sessions.going_on(format_utc(now - timedelta(minutes=2)))
