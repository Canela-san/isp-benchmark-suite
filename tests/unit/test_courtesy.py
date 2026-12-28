"""When a campaign holds back, with every moment given: no clock, no network."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from ispbench.campaigns import courtesy, plan, service
from ispbench.campaigns.courtesy import NoSpeed
from ispbench.campaigns.plan import SlotState
from ispbench.config import BY_HAND, Config, load, save
from ispbench.domain import (
    Direction,
    ResultStatus,
    RunStatus,
    SkipReason,
    ThroughputKind,
    ThroughputTest,
)
from ispbench.domain.clock import format_utc, parse_utc
from ispbench.domain.models import RunBundle
from ispbench.storage import Database
from tests.factories import make_run, make_scenario
from tests.unit.test_campaigns import FakeScheduler, at, make_campaign

MONDAY = date(2026, 12, 14)


def on(day: int, clock: str) -> datetime:
    return plan.moment(MONDAY + timedelta(days=day), clock)


# --- the pause ------------------------------------------------------------------------------------


def test_a_pause_ends_by_itself() -> None:
    now = on(0, "15:00")
    config = Config(paused_until=courtesy.for_hours(now, 1))
    assert courtesy.paused(config, now) and courtesy.paused(config, now + timedelta(minutes=59))
    assert not courtesy.paused(config, now + timedelta(hours=1))
    assert courtesy.pause_text(config, now) == "Pausadas até hoje às 16:00"
    assert courtesy.pause_text(config, now + timedelta(hours=2)) is None


@pytest.mark.parametrize(("clock", "day"), [("15:00", 1), ("23:50", 1), ("01:30", 0)])
def test_until_tomorrow_is_after_a_night_of_sleep(clock: str, day: int) -> None:
    until = parse_utc(courtesy.until_tomorrow(on(0, clock)))
    assert until == on(day, "06:00")


def test_until_i_come_back() -> None:
    config = Config(paused_until=BY_HAND)
    assert courtesy.why_not_now(config, on(300, "12:00"), on_battery=False) is SkipReason.PAUSED
    assert courtesy.pause_text(config, on(0, "12:00")) == "Pausadas até você voltar"


def test_a_broken_pause_does_not_stop_the_campaigns_for_good() -> None:
    assert not courtesy.paused(Config(paused_until="ontem"), on(0, "12:00"))


# --- the speed test -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("days", "start", "end", "moment", "inside"),
    [
        ("every", "09:00", "12:00", (0, "09:00"), True),
        ("every", "09:00", "12:00", (0, "12:00"), False),
        ("none", "09:00", "12:00", (0, "10:00"), False),
        ("weekdays", "09:00", "12:00", (4, "10:00"), True),  # Friday
        ("weekdays", "09:00", "12:00", (5, "10:00"), False),  # Saturday
        ("every", "22:00", "07:00", (0, "23:00"), True),
        ("every", "22:00", "07:00", (0, "06:59"), True),
        ("every", "22:00", "07:00", (0, "12:00"), False),
        ("weekdays", "22:00", "07:00", (5, "03:00"), True),  # still the night of Friday
        ("weekdays", "22:00", "07:00", (0, "03:00"), False),  # still the night of Sunday
        ("every", "09:00", "09:00", (0, "09:00"), False),
    ],
)
def test_quiet_hours(
    days: str, start: str, end: str, moment: tuple[int, str], inside: bool
) -> None:
    config = Config(quiet_days=days, quiet_from=start, quiet_to=end)
    assert courtesy.in_quiet_hours(config, on(*moment)) is inside


def why(config: Config, **changes: object) -> NoSpeed | None:
    values: dict[str, object] = {
        "used_mb": 0.0, "test_mb": 500.0, "metered": False, "on_battery": False,
    }  # fmt: skip
    return courtesy.why_no_speed(config, on(0, "10:00"), **(values | changes))  # type: ignore[arg-type]


def test_the_limit_of_the_month_stops_before_it_is_passed() -> None:
    config = Config(monthly_limit_gb=10)
    assert why(config, used_mb=9_400.0) is None
    assert why(config, used_mb=9_600.0) is NoSpeed.MONTHLY_LIMIT
    assert why(config, used_mb=10_100.0, test_mb=None) is NoSpeed.MONTHLY_LIMIT
    assert why(Config(), used_mb=1e9) is None


def test_a_phone_and_the_battery() -> None:
    assert why(Config(), metered=True) is NoSpeed.METERED
    assert why(Config(speed_on_metered=True), metered=True) is None
    assert why(Config(), metered=None, on_battery=True) is None
    assert why(Config(battery="latency"), on_battery=True) is NoSpeed.BATTERY
    waiting = Config(battery="wait")
    now = on(0, "10:00")
    assert courtesy.why_not_now(waiting, now, on_battery=True) is SkipReason.BATTERY
    assert courtesy.why_not_now(waiting, now, on_battery=False) is None
    assert courtesy.why_not_now(waiting, now, on_battery=None) is None  # a desktop has none


def test_the_rules_survive_the_file_and_nonsense_does_not() -> None:
    config = Config(
        paused_until=BY_HAND, wait_when_busy=False, quiet_days="weekdays", quiet_from="13:00",
        quiet_to="18:30", monthly_limit_gb=50.0, speed_on_metered=True, battery="wait",
    )  # fmt: skip
    path = save(config)
    assert load() == config
    path.write_text(
        '[campaigns]\nquiet_days = "sempre"\nquiet_from = "25:00"\nmonthly_limit_gb = "x"\n'
        'battery = 3\npaused_until = ""\n',
        encoding="utf-8",
    )
    assert load() == Config()
    assert courtesy.rules_text(Config(wait_when_busy=False)) == []
    assert len(courtesy.rules_text(config)) == 4


def test_what_the_tests_spent_this_month() -> None:
    def tested(day: int, megabytes: int, kind: ThroughputKind) -> RunBundle:
        run = make_run(scenario.id, started_at=format_utc(on(day, "12:00")))
        test = ThroughputTest(
            kind=kind, provider="cloudflare", direction=Direction.DOWNLOAD,
            status=ResultStatus.OK, bytes=megabytes * 1_000_000,
        )  # fmt: skip
        return RunBundle(run=run, throughput=(test,))

    scenario = make_scenario()
    with Database.open(":memory:") as db:
        db.scenarios.add(scenario)
        db.runs.add(tested(-20, 700, ThroughputKind.INTERNET))  # in November
        db.runs.add(tested(0, 900, ThroughputKind.INTERNET))
        db.runs.add(tested(1, 600, ThroughputKind.INTERNET))
        db.runs.add(tested(1, 9000, ThroughputKind.LAN))
        thrown = tested(2, 100, ThroughputKind.INTERNET)
        db.runs.add(thrown)
        db.runs.discard([thrown.run.id])
        used = service.used_this_month(db, on(10, "12:00"))
        assert used == 1600
        assert service.usage_text(used, 50) == (
            "Os testes de velocidade usaram 1,6 GB de internet neste mês, do limite de 50 GB."
        )


# --- editing --------------------------------------------------------------------------------------


@pytest.fixture
def scheduler() -> FakeScheduler:
    return FakeScheduler()


def test_editing_keeps_what_was_measured(scheduler: FakeScheduler) -> None:
    """Five a day for two days, then one every hour: nothing asked only by the new times counts as
    missed, and what was measured goes on counting."""
    with Database.open(":memory:") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        campaign = make_campaign(scenario_id=scenario.id)
        db.campaigns.add(campaign)
        for day in (0, 1):
            for clock in campaign.times:
                moment = at(day, clock) + timedelta(minutes=3)
                db.runs.add(RunBundle(run=make_run(
                    scenario.id, started_at=format_utc(moment), campaign_id=campaign.id,
                    status=RunStatus.OK,
                )))  # fmt: skip
        now = at(2, "11:30")
        changed = service.edit(
            db, scheduler, campaign, times=plan.TIMES[24], title="Mais vezes", now=now
        )
        assert set(scheduler.tasks) == {campaign.id} and changed.id == campaign.id
        assert db.campaigns.get(campaign.id) == changed
        found = service.info(db, changed, at(2, "13:20")).coverage
        assert found.done == 10
        # From noon on: 12 on that day and 24 in each of the four that follow.
        assert found.planned == 10 + 12 + 4 * 24
        assert found.due == 10 + 2
        states = [found.slots[(MONDAY + timedelta(days=2), t)].state for t in ("12:00", "13:00")]
        assert states == [SlotState.MISSED, SlotState.PENDING]
        assert (MONDAY + timedelta(days=2), "09:00") not in found.slots


def test_only_a_new_schedule_restarts_the_count(scheduler: FakeScheduler) -> None:
    with Database.open(":memory:") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        campaign = make_campaign(scenario_id=scenario.id)
        db.campaigns.add(campaign)
        named = service.edit(db, scheduler, campaign, title="Outro nome", now=at(1, "12:00"))
        assert named.changed_at is None and named.title == "Outro nome"


def test_a_refused_change_leaves_everything_as_it_was() -> None:
    with Database.open(":memory:") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        campaign = make_campaign(scenario_id=scenario.id)
        db.campaigns.add(campaign)
        refusing = FakeScheduler(refuses=True)
        with pytest.raises(service.SchedulerError):
            service.edit(db, refusing, campaign, times=("08:00",), now=at(1, "12:00"),
                         speed_tests_per_day=1)  # fmt: skip
        assert db.campaigns.get(campaign.id) == campaign


def test_an_ended_campaign_goes_on_when_made_longer(scheduler: FakeScheduler) -> None:
    with Database.open(":memory:") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        campaign = make_campaign(scenario_id=scenario.id)
        db.campaigns.add(campaign)
        longer = service.edit(db, scheduler, campaign, days=14, now=at(9, "12:00"))
        assert plan.stage(longer, at(9, "12:00")) is plan.Stage.RUNNING
        assert set(scheduler.tasks) == {campaign.id}


def test_a_paused_campaign_was_not_off(scheduler: FakeScheduler) -> None:
    """The moments of a pause are told as a pause, during it and after it."""
    with Database.open(":memory:") as db:
        scenario = make_scenario()
        db.scenarios.add(scenario)
        campaign = make_campaign(
            scenario_id=scenario.id, active=False, updated_at=format_utc(at(1, "00:00"))
        )
        db.campaigns.add(campaign)
        found = service.info(db, campaign, at(1, "16:30")).coverage
        paused = [k for k, s in found.slots.items() if s.reason is SkipReason.PAUSED]
        assert paused == [(MONDAY + timedelta(days=1), t) for t in ("04:00", "10:00", "15:00")]
        assert found.missed == 5  # the day before the pause
        service.resume(db, scheduler, campaign)
        kept = db.campaigns.skips(campaign.id)
        assert {s.reason for s in kept} == {SkipReason.PAUSED}


@pytest.mark.parametrize(
    ("times", "text"),
    [
        (plan.TIMES[48], "a cada 30 min"),
        (plan.TIMES[24], "a cada hora"),
        (plan.TIMES[5], "5 vezes por dia"),
        (("21:00",), "1 vez por dia"),
        (plan.template("peak").times, "4 vezes por noite"),
    ],
)
def test_the_title_says_how_often(times: tuple[str, ...], text: str) -> None:
    assert plan.often_text(times) == text
