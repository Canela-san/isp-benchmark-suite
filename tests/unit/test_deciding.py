"""Choosing an ISP: the price, what is missing for a fair comparison, whether the plan fits, what
changed, and all of it together."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest

from ispbench import deciding
from ispbench.analysis import changes, needs
from ispbench.analysis.fairness import GOOD_DAYS, Facts, State, guide
from ispbench.analysis.periods import Period
from ispbench.analysis.price import Price, change, peak_download, price
from ispbench.analysis.verdicts import Level
from ispbench.deciding import Decider, Question
from ispbench.domain import Medium, Profile
from ispbench.example import create
from ispbench.storage import Database
from tests.factories import make_campaign, make_scenario
from tests.unit.test_scoreboard import FIRST, runs

# --- the price ------------------------------------------------------------------------------------


def test_what_each_mbps_costs_is_of_what_arrives_at_the_peak() -> None:
    nights = runs(change=lambda _, h: {"download_mbps": 250.0 if h == 20 else 500.0})
    assert peak_download(nights) == 250
    found = price(100, None, nights)
    assert found is not None and found.of_each_mbps == pytest.approx(0.4)
    assert found.first_year == 1200 and price(None, 50, nights) is None
    never = price(100, 0, runs(hours=(9,)))
    assert never is not None and never.of_each_mbps is None


@pytest.mark.parametrize(("now", "then", "months"), [
    (Price(100), Price(80, 100), 5), (Price(100), Price(80, 101), 6), (Price(100), Price(80), None),
    (Price(80), Price(100, 50), None),
])  # fmt: skip
def test_when_the_installation_pays_for_itself(now: Price, then: Price, months: int | None) -> None:
    found = change(now, then)
    assert found.pays_off_in == months
    assert found.first_year == pytest.approx(12 * found.month + then.setup)


# --- fair -----------------------------------------------------------------------------------------

EVEN = tuple((p, 0.25) for p in Period)
SIDE = Facts("A", 60, 12, 60, 0, frozenset({"pc"}), frozenset({"cloudflare"}), frozenset({1}),
             EVEN, True, 0.0, "2026-11-01", "2026-11-12")  # fmt: skip


def test_two_sides_measured_alike_are_fair() -> None:
    found = guide(SIDE, replace(SIDE, name="B"))
    assert found.fair and found.ready and found.step.kind == "done" and found.left == (0, 0)
    more = guide(SIDE, replace(SIDE, name="B"), settle=20)
    assert more.step.kind == "settle" and "20 dias" in more.step.text


@pytest.mark.parametrize(("other", "key"), [
    ({"cable": 0, "wifi": 60}, "cable"),
    ({"computers": frozenset({"other"})}, "computer"),
    ({"providers": frozenset({"ndt7"})}, "method"),
    ({"versions": frozenset({2})}, "method"),
    ({"hours": ((Period.EVENING, 1.0), *((p, 0.0) for p in Period if p is not Period.EVENING))},
     "hours"),
    ({"held_back": 0.5}, "free"),
    ({"first": "2027-02-01", "last": "2027-02-10"}, "apart"),
])  # fmt: skip
def test_each_thing_that_could_explain_the_difference(other: dict[str, object], key: str) -> None:
    found = guide(SIDE, replace(SIDE, name="B", **other))  # type: ignore[arg-type]
    assert [c.key for c in found.checks if c.state is not State.OK] == [key]
    assert found.ready and not found.fair  # it can go on, knowing it


def test_whose_turn_it_is() -> None:
    nothing = Facts("B")
    found = guide(SIDE, nothing)
    assert (found.step.kind, found.step.side) == ("measure", 1) and "B" in found.step.text
    assert found.of("days").state is State.MISSING and not found.ready
    short = replace(SIDE, name="B", days=6)
    found = guide(SIDE, short)
    assert (found.step.kind, found.step.days) == ("week", GOOD_DAYS - 6)
    assert "mais 1 dia por cabo em B" in found.step.text and found.ready
    # The one with the most to go comes first.
    assert guide(replace(SIDE, days=3), short).step.side == 0


# --- whether it fits ------------------------------------------------------------------------------


def test_the_home_against_what_arrives() -> None:
    nights = runs(change=lambda _, h: {"download_mbps": 60.0 if h == 20 else 500.0})
    found = needs.fit({"video_4k": 2}, nights, plan_down=500)
    assert found.at_peak and found.down == pytest.approx(60) and found.level is Level.FAIR
    # The ISP delivers 12% of the plan at the peak: only a much larger one would do.
    assert found.smallest == 600
    assert needs.fit({"video_4k": 3}, nights).level is Level.POOR
    assert needs.fit({"phone": 1}, nights).level is Level.GREAT
    up = needs.fit({"live": 40}, runs())
    assert up.upload_is_short and up.level is Level.POOR
    assert needs.fit({"live": 1}, []).level is None
    assert needs.total({"camera": 3, "who knows": 9}) == (0, 6)
    assert needs.hours_to_download(100, 100) == pytest.approx(2.22, abs=0.01)


# --- what changed ---------------------------------------------------------------------------------


def test_the_day_it_changed() -> None:
    def slower(day: int, _: int) -> dict[str, float | None]:
        return {"download_mbps": 300.0 + day} if day >= 12 else {}

    (found, *others) = changes.changes(runs(24, change=slower))
    assert found.metric == "download_mbps" and found.since == date(2026, 11, 14)
    assert found.sure and not found.better and found.after < 330 < found.before
    assert not others


def test_what_only_varies_did_not_change() -> None:
    quiet = [changes.changes(runs(30, seed=seed)) for seed in range(40)]
    assert sum(bool(c) for c in quiet) <= 2
    assert changes.changes(runs(7)) == []
    # A single bad day is not a new time.
    odd = runs(20, change=lambda d, _: {"latency_ms": 200.0} if d == 9 else {})
    assert changes.last_change(odd, "latency_ms") is None


def test_today_and_the_month() -> None:
    items = runs(20, change=lambda d, _: {"latency_ms": 60.0} if d == 19 else {})
    last = (FIRST + timedelta(days=19)).date()
    now = changes.today(items, "latency_ms", last)
    assert now is not None and now.odd and not now.better and now.usual == pytest.approx(10, abs=1)
    calm = changes.today(items, "download_mbps", last)
    assert calm is not None and not calm.odd
    assert changes.today(items, "latency_ms", last + timedelta(days=1)) is None
    month = changes.month_of(runs(40), "2026-12")
    assert month is not None and month.days == 11 and month.was("download_mbps") is not None
    assert month.best is not None and month.worst is not None and month.best[1] >= month.worst[1]
    assert changes.month_of(runs(5), "2026-01") is None


# --- all together ---------------------------------------------------------------------------------


def test_the_example_from_end_to_end(tmp_path: Path) -> None:
    create(tmp_path / "e.db", per_day=4)
    with Database.open(tmp_path / "e.db") as db:
        scenarios = db.scenarios.list()
        decider = Decider()
        found = decider.answer(db, Question(active=scenarios[0].id))
        assert {s.name for s in found.sides} == {s.title for s in scenarios}
        side = found.active
        assert side is not None and side.medium is Medium.ETHERNET and side.left_out > 0
        assert side.board.any and side.watched and found.fit is not None
        assert found.versus is not None and found.versus.guide.of("cable").state is State.OK
        assert set(found.versus.wins.values()) <= {-1, 0, 1, None}
        assert found.news is not None and found.news.month is not None
        # The same marks while nothing changed; the Wi-Fi alone when the person asks for it.
        again = decider.answer(db, Question(active=scenarios[0].id))
        assert again.sides[0] is found.sides[0]
        wifi = decider.answer(db, Question(scenarios[0].id, only={scenarios[0].id: "wifi"}))
        assert wifi.active is not None and wifi.active.medium is Medium.WIFI
        turned = decider.answer(db, Question(
            pair=(scenarios[1].id, scenarios[0].id), month="2020-01"))  # fmt: skip
        assert turned.versus is not None and turned.versus.a.scenario.id == scenarios[1].id
        assert turned.active is None and turned.news is None


def test_nothing_measured_and_alone(tmp_path: Path) -> None:
    with Database.open(tmp_path / "e.db") as db:
        assert deciding.find(db, Question()).sides == ()
        scenario = make_scenario(price_month=99.9, needs=(("call", 2),))
        db.scenarios.add(scenario)
        assert db.scenarios.get(scenario.id) == scenario
        found = deciding.find(db, Question(active=scenario.id))
        assert found.versus is None and found.active is not None and not found.active.board.any
        assert found.fit is not None and found.fit.level is None and found.fit.need_up == 7.6
        assert found.news == deciding.News()


def test_the_schedule_goes_to_the_other_home(tmp_path: Path) -> None:
    with Database.open(tmp_path / "e.db") as db:
        here, there = make_scenario(title="Aqui"), make_scenario(title="Lá")
        for each in (here, there):
            db.scenarios.add(each)
        assert deciding.campaign_for(db, there, here) is None
        own = make_campaign(here.id, times=("09:00", "21:00"), profile=Profile.STANDARD)
        db.campaigns.add(own)
        made = deciding.campaign_for(db, there, here)
        assert made is not None and made.times == own.times and made.scenario_id == there.id
        assert not made.active and made.id != own.id
        assert deciding.campaign_for(db, here, there) == own
