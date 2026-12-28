"""Campaigns without a clock or a scheduler: every moment is given, the system is a fake."""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from ispbench.campaigns import notify, plan, schedule, service
from ispbench.campaigns.plan import SlotState, Stage
from ispbench.domain import (
    Campaign,
    CampaignSkip,
    Direction,
    Medium,
    Profile,
    ResultStatus,
    RunPrivate,
    RunStatus,
    SkipReason,
    ThroughputKind,
    ThroughputTest,
    Trigger,
    new_id,
)
from ispbench.domain.clock import format_utc
from ispbench.domain.models import RunBundle
from ispbench.netinfo import NetContext
from ispbench.netinfo.wifi import WifiInfo
from ispbench.storage import Database
from tests.factories import make_run, make_scenario

MONDAY = date(2026, 12, 14)


def at(day: int, clock: str) -> datetime:
    """A local time ``day`` days after the campaign started."""
    return plan.moment(MONDAY + timedelta(days=day), clock)


def make_campaign(**changes: object) -> Campaign:
    values: dict[str, object] = {
        "id": new_id(),
        "scenario_id": new_id(),
        "title": "Semana",
        "times": plan.TIMES[5],
        "speed_tests_per_day": 2,
        "starts_on": MONDAY.isoformat(),
        "days": 7,
        "created_at": format_utc(at(0, "00:00") - timedelta(hours=2)),
        "updated_at": format_utc(at(0, "00:00")),
    }
    return Campaign(**(values | changes))  # type: ignore[arg-type]


class FakeScheduler:
    name = "fake"

    def __init__(self, *, refuses: bool = False) -> None:
        self.tasks: dict[str, list[str]] = {}
        self.refuses = refuses

    def install(self, campaign: Campaign, arguments: Sequence[str]) -> None:
        if self.refuses:
            raise schedule.SchedulerError("acesso negado")
        self.tasks[campaign.id] = list(arguments)

    def remove(self, campaign_id: str) -> None:
        self.tasks.pop(campaign_id, None)

    def installed(self) -> set[str]:
        return set(self.tasks)


@pytest.fixture
def db() -> Iterator[Database]:
    with Database.open(":memory:") as opened:
        yield opened


# --- the plan -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "times"),
    [
        ("8, 13h30 21:00", ("08:00", "13:30", "21:00")),
        ("21:00;08:00, 8h", ("08:00", "21:00")),
        ("", ()),
        ("a cada 6 horas", ("00:00", "06:00", "12:00", "18:00")),
        ("A cada 480 min", ("00:00", "08:00", "16:00")),
        ("a cada hora", plan.TIMES[24]),
        ("every hour", plan.TIMES[24]),
        ("a cada 30 minutos", plan.TIMES[48]),
        ("every 30 min", plan.TIMES[48]),
    ],
)
def test_times_are_read_as_people_write_them(text: str, times: tuple[str, ...]) -> None:
    assert plan.parse_times(text) == times


@pytest.mark.parametrize("text", ["25:00", "8:61", "noite", "8:0:0", "a cada 0 min"])
def test_what_is_not_a_time_is_named(text: str) -> None:
    with pytest.raises(ValueError, match=text[:2]):
        plan.parse_times(text)


@pytest.mark.parametrize(
    "changes",
    [
        {"times": ()},
        {"times": ("21:00", "08:00")},
        {"times": ("8:00",)},
        {"speed_tests_per_day": 6},
        {"days": 0},
        {"starts_on": "14/12/2026"},
        {"title": " "},
    ],
)
def test_impossible_campaigns_are_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        make_campaign(**changes)


def test_ready_made_times_cover_the_day_and_the_peak() -> None:
    for count, times in plan.TIMES.items():
        assert len(times) == count
        assert plan.parse_times(" ".join(times)) == times
        if count >= 4:
            hours = [int(t[:2]) for t in times]
            assert min(hours) < 6 and any(19 <= h < 23 for h in hours)
    for item in plan.TEMPLATES:
        assert item.speed_tests_per_day <= len(item.times)


def test_regular_times_are_written_in_words() -> None:
    assert plan.times_text(plan.TIMES[24]) == "a cada hora"
    assert plan.times_text(plan.TIMES[48]) == "a cada 30 min"
    assert plan.times_text(plan.TIMES[12]) == "a cada 2 horas"
    assert plan.times_text(plan.TIMES[5]) == "04:00, 10:00, 15:00, 19:30, 21:30"
    for times in plan.TIMES.values():
        assert plan.parse_times(plan.times_text(times)) == times


@pytest.mark.parametrize("template_id", ["hourly", "half-hour"])
def test_a_week_measures_the_speed_at_every_time_of_the_day(template_id: str) -> None:
    item = plan.template(template_id)
    assert item.days == 7
    campaign = make_campaign(
        times=item.times, speed_tests_per_day=item.speed_tests_per_day, days=item.days
    )
    seen = {
        index
        for day in range(7)
        for index in range(len(item.times))
        if plan.with_speed(campaign, MONDAY + timedelta(days=day), index)
    }
    assert seen == set(range(len(item.times)))


def test_mlab_gets_no_more_than_it_asks_for() -> None:
    campaign = make_campaign(times=plan.TIMES[24], speed_tests_per_day=24)
    for links, most in ((1, 4), (2, 2)):
        with_it = [
            t for t in campaign.times if plan.spec_for(campaign, at(1, t), "ndt7", links).speed_s
        ]
        assert len(with_it) == most
    assert all(plan.spec_for(campaign, at(1, t)).speed_s for t in campaign.times)
    assert service.speed_limit_text(4, "ndt7") is None
    assert "M-Lab" in (service.speed_limit_text(5, "ndt7") or "")
    assert service.speed_limit_text(48, "cloudflare") is None


def test_every_half_hour_a_missed_time_is_missed_when_the_next_comes() -> None:
    campaign = make_campaign(times=plan.TIMES[48], days=1)
    found = plan.coverage(campaign, [], [], at(0, "08:40"))
    assert found.slots[(MONDAY, "08:00")].state is SlotState.MISSED
    assert found.slots[(MONDAY, "08:30")].state is SlotState.PENDING


@pytest.mark.parametrize("count", [3, 4, 5, 6, 8, 12])
@pytest.mark.parametrize("wanted", [0, 1, 2, 3])
def test_speed_tests_go_around_the_clock(count: int, wanted: int) -> None:
    """The right number every day, and in the end every time of the day has some."""
    campaign = make_campaign(times=plan.TIMES[count], speed_tests_per_day=wanted, days=count)
    seen: dict[int, int] = dict.fromkeys(range(count), 0)
    for day in range(count):
        chosen = [
            i for i in range(count) if plan.with_speed(campaign, MONDAY + timedelta(days=day), i)
        ]
        assert len(chosen) == wanted
        for index in chosen:
            seen[index] += 1
    assert set(seen.values()) == {wanted}


def test_a_late_run_stands_for_the_moment_it_replaces() -> None:
    campaign = make_campaign()
    assert plan.current_index(campaign, at(2, "19:30")) == (MONDAY + timedelta(days=2), 3)
    # Timers may fire a few seconds early.
    early = at(2, "19:30") - timedelta(seconds=20)
    assert plan.current_index(campaign, early) == (MONDAY + timedelta(days=2), 3)
    # Off since last night, on at 2 in the morning: it is yesterday's last one.
    assert plan.current_index(campaign, at(2, "02:00")) == (MONDAY + timedelta(days=1), 4)


def test_a_run_without_its_turn_skips_the_speed_test() -> None:
    campaign = make_campaign(speed_tests_per_day=0)
    assert plan.spec_for(campaign, at(0, "10:05")).speed_s is None
    everyone = make_campaign(speed_tests_per_day=5)
    assert plan.spec_for(everyone, at(0, "10:05")).speed_s == 15


def test_stages_and_the_next_run() -> None:
    campaign = make_campaign()
    before = at(-1, "12:00")
    assert plan.stage(campaign, before) is Stage.WAITING
    assert plan.next_run(campaign, before) == at(0, "04:00")
    assert plan.stage(campaign, at(3, "12:00")) is Stage.RUNNING
    assert plan.next_run(campaign, at(3, "12:00")) == at(3, "15:00")
    assert plan.next_run(campaign, at(3, "22:00")) == at(4, "04:00")
    # The last one is still being measured right after its time.
    assert plan.next_run(campaign, at(6, "21:40")) is None
    assert plan.stage(campaign, at(6, "21:40")) is Stage.RUNNING
    assert plan.stage(campaign, at(7, "00:00")) is Stage.ENDED
    assert plan.stage(make_campaign(active=False), at(3, "12:00")) is Stage.PAUSED
    assert plan.stage(make_campaign(days=None), at(400, "12:00")) is Stage.RUNNING


def test_coverage_tells_what_happened_to_each_moment() -> None:
    campaign = make_campaign(times=("08:00", "14:00", "21:00"), speed_tests_per_day=1, days=3)
    runs = [
        ("ok", format_utc(at(0, "08:07")), RunStatus.OK),
        ("late", format_utc(at(0, "18:30")), RunStatus.OK),  # the 14:00 one, computer was off
        ("down", format_utc(at(0, "21:10")), RunStatus.FAILED),
        ("part", format_utc(at(1, "08:01")), RunStatus.PARTIAL),
    ]
    skips = [
        CampaignSkip(
            campaign_id=campaign.id,
            at=format_utc(at(1, "14:03")),
            reason=SkipReason.OTHER_NETWORK,
        )
    ]
    found = plan.coverage(campaign, runs, skips, at(2, "08:20"))
    states = [found.slots[(d, t)].state for d in found.days for t in found.times]
    assert states == [
        SlotState.DONE, SlotState.DONE, SlotState.FAILED,
        SlotState.PARTIAL, SlotState.SKIPPED, SlotState.MISSED,
        SlotState.PENDING, SlotState.FUTURE, SlotState.FUTURE,
    ]  # fmt: skip
    assert found.slots[(MONDAY, "14:00")].run_id == "late"
    assert "outra rede" in found.slots[(MONDAY + timedelta(days=1), "14:00")].describe()
    assert (found.done, found.due, found.planned) == (4, 7, 9)
    assert (found.missed, found.skipped) == (1, 1)


def test_a_repeated_moment_keeps_the_best_run() -> None:
    campaign = make_campaign(times=("08:00",), speed_tests_per_day=1, days=1)
    runs = [
        ("bad", format_utc(at(0, "08:02")), RunStatus.FAILED),
        ("good", format_utc(at(0, "09:00")), RunStatus.OK),
    ]
    found = plan.coverage(campaign, runs, [], at(0, "12:00"))
    assert found.slots[(MONDAY, "08:00")].run_id == "good"


def test_moments_before_the_creation_never_existed() -> None:
    campaign = make_campaign(created_at=format_utc(at(0, "12:00")))
    found = plan.coverage(campaign, [], [], at(0, "12:01"))
    assert (MONDAY, "04:00") not in found.slots
    assert found.planned == 35 - 2
    assert found.due == 0
    assert found.missed == 0


def test_without_an_end_the_map_shows_the_last_weeks() -> None:
    campaign = make_campaign(days=None)
    found = plan.coverage(campaign, [], [], at(100, "12:00"))
    assert len(found.days) == plan.WINDOW_DAYS
    assert found.days[-1] == MONDAY + timedelta(days=100)
    assert found.planned is None


def test_data_use() -> None:
    def use(**changes: object) -> plan.DataUse | None:
        values: dict[str, object] = {
            "profile": Profile.STANDARD,
            "speed_tests_per_day": 2,
            "days": 7,
            "down_mbps": 400.0,
            "up_mbps": 200.0,
        }
        return plan.data_use(**(values | changes))  # type: ignore[arg-type]

    found = use()
    assert found is not None
    assert found.per_day_mb == 2 * 600 * 15 / 8
    assert found.total_mb == 7 * found.per_day_mb
    endless = use(days=None)
    assert endless is not None and endless.total_mb is None
    none = use(speed_tests_per_day=0, down_mbps=None)
    assert none is not None and none.per_day_mb == 0
    assert use(down_mbps=None) is None  # never a guess
    shorter = use(provider="ndt7")
    assert shorter is not None and shorter.per_day_mb == 2 * 600 * 10 / 8


def test_the_traffic_is_not_taken_for_disk_space() -> None:
    for total in (None, 21_700.0):
        text = service.data_text(plan.DataUse(3100.0, total))
        assert text.startswith("Tráfego de internet: cerca de 3,1 GB por dia")
        assert "não ocupa espaço no disco" in text


# --- the schedule ---------------------------------------------------------------------------------


class FakeSystem:
    """Records the commands and answers them."""

    def __init__(self, *, fail_on: str = "", listing: str = "") -> None:
        self.calls: list[list[str]] = []
        self.fail_on = fail_on
        self.listing = listing

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        bad = bool(self.fail_on) and self.fail_on in argv
        return subprocess.CompletedProcess(
            argv, int(bad), stdout=self.listing, stderr="Failed: no bus\n" if bad else ""
        )


def test_systemd_units(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command = ["/opt/meu app/ispbench", "run"]
    monkeypatch.setattr(schedule, "scheduled_command", lambda: command)
    monkeypatch.setenv("ISPBENCH_DATA_DIR", "/dados/100%")
    system = FakeSystem()
    timers = schedule.SystemdScheduler(tmp_path / "user", system)
    campaign = make_campaign(title="Casa 100%\nsala")
    timers.install(campaign, ["--campaign", campaign.id])
    assert timers.installed() == {campaign.id}
    timer = next((tmp_path / "user").glob("*.timer")).read_text()
    service_text = next((tmp_path / "user").glob("*.service")).read_text()
    assert timer.count("OnCalendar=") == 5
    assert "OnCalendar=*-*-* 19:30:00" in timer
    assert "Persistent=true" in timer and "RandomizedDelaySec=900" in timer
    assert "Description=ISP Bench: Casa 100%% sala\n" in service_text
    assert f'ExecStart="/opt/meu app/ispbench" "run" "--campaign" "{campaign.id}"' in service_text
    assert 'Environment="ISPBENCH_DATA_DIR=/dados/100%%"' in service_text
    assert ["systemctl", "--user", "daemon-reload"] in system.calls
    timers.remove(campaign.id)
    assert timers.installed() == set()
    assert list((tmp_path / "user").iterdir()) == []


def test_a_campaign_being_measured_is_not_cut_short(tmp_path: Path) -> None:
    """Without the file of its service, systemd ends the run going on. It stays for now, and the
    next change of any campaign takes it out."""
    system = FakeSystem(listing="activating\n")
    timers = schedule.SystemdScheduler(tmp_path, system)
    measuring, other = make_campaign(), make_campaign()
    timers.install(measuring, [])
    timers.remove(measuring.id)
    assert timers.installed() == set()
    assert [p.suffix for p in tmp_path.iterdir()] == [".service"]
    system.listing = "inactive\n"
    timers.install(other, [])
    assert {p.stem for p in tmp_path.iterdir()} == {schedule.UNIT_PREFIX + other.id}


def test_a_refused_timer_leaves_nothing_behind(tmp_path: Path) -> None:
    timers = schedule.SystemdScheduler(tmp_path, FakeSystem(fail_on="enable"))
    with pytest.raises(schedule.SchedulerError, match="no bus"):
        timers.install(make_campaign(), [])
    assert list(tmp_path.iterdir()) == []


def test_windows_task() -> None:
    campaign = make_campaign(title="Casa & sala <1>", starts_on="2099-01-01")
    tasks = schedule.WindowsScheduler(FakeSystem(), user="CASA\\ana")
    program = r"C:\Users\ana\ISP Bench\ispbench-gui.exe"
    xml = tasks.task_xml(campaign, [program, "--run", "--db", r"C:\meus dados\a.db"])
    root = ET.fromstring(xml.replace(' encoding="UTF-16"', ""))  # noqa: S314 - written here
    space = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}

    def text(path: str) -> str | None:
        return root.findtext(path, namespaces=space)

    starts = [e.text for e in root.findall(".//t:StartBoundary", space)]
    assert starts == [f"2099-01-01T{t}:00" for t in campaign.times]
    assert text(".//t:RandomDelay") == "PT15M"
    assert text(".//t:StartWhenAvailable") == "true"
    assert text(".//t:DisallowStartIfOnBatteries") == "false"
    assert text(".//t:RunLevel") == "LeastPrivilege"
    assert text(".//t:Command") == program
    assert text(".//t:Arguments") == r'--run --db "C:\meus dados\a.db"'
    assert text(".//t:Description") == "Casa & sala <1>"


def test_windows_tasks_are_listed_and_removed() -> None:
    listing = (
        '"\\OneDrive Reporting Task","23/12/2026 10:00:00","Ready"\r\n'
        '"\\ISPBench-campaign-abc","23/12/2026 10:00:00","Ready"\r\n'
        '"\\ISPBench-campaign-abc","23/12/2026 15:00:00","Ready"\r\n'
    )
    system = FakeSystem(listing=listing)
    tasks = schedule.WindowsScheduler(system, user="ana")
    assert tasks.installed() == {"abc"}
    tasks.remove("other")
    assert not any("/Delete" in call for call in system.calls)
    tasks.remove("abc")
    assert system.calls[-1] == ["schtasks", "/Delete", "/TN", "ISPBench-campaign-abc", "/F"]


# --- both together --------------------------------------------------------------------------------


def create(db: Database, tasks: FakeScheduler, **changes: object) -> Campaign:
    scenario = make_scenario(medium=Medium.WIFI)
    db.scenarios.add(scenario)
    values: dict[str, object] = {
        "title": "Semana",
        "times": plan.TIMES[5],
        "days": 7,
        "speed_tests_per_day": 2,
    }
    return service.create(db, tasks, scenario, **(values | changes))  # type: ignore[arg-type]


def test_create_pause_resume_remove(db: Database) -> None:
    tasks = FakeScheduler()
    made = create(db, tasks)
    assert db.campaigns.get(made.id) == made
    assert tasks.tasks == {made.id: ["--campaign", made.id, "--progress", "none"]}
    paused = service.pause(db, tasks, made)
    assert not tasks.tasks and db.campaigns.get(made.id) == paused and not paused.active
    service.resume(db, tasks, paused)
    assert made.id in tasks.tasks
    run = make_run(made.scenario_id, campaign_id=made.id)
    db.runs.add(RunBundle(run=run))
    service.remove(db, tasks, made)
    assert not tasks.tasks and db.campaigns.list() == []
    kept = db.runs.get(run.id)
    assert kept is not None and kept.campaign_id is None


def test_a_refused_schedule_keeps_no_campaign(db: Database) -> None:
    with pytest.raises(schedule.SchedulerError):
        create(db, FakeScheduler(refuses=True))
    assert db.campaigns.list() == []


def test_another_database_travels_in_the_arguments(tmp_path: Path) -> None:
    path = tmp_path / "outro.db"
    assert service.run_arguments("x", path)[-2:] == ["--db", str(path.resolve())]


def test_sync_puts_back_and_takes_out(db: Database) -> None:
    tasks = FakeScheduler()
    made = create(db, tasks)
    tasks.tasks = {"someone-elses": []}
    assert service.sync(db, tasks) == [made.id]
    assert set(tasks.tasks) == {made.id, "someone-elses"}
    assert service.sync(db, tasks) == []
    later = datetime.now().astimezone() + timedelta(days=30)
    assert service.sync(db, tasks, now=later) == [made.id]
    assert set(tasks.tasks) == {"someone-elses"}


def test_first_day_is_one_with_something_to_measure() -> None:
    assert service.first_useful_day(("08:00", "21:00"), at(0, "12:00")) == MONDAY
    assert service.first_useful_day(("08:00",), at(0, "12:00")) == MONDAY + timedelta(days=1)


def network(**changes: object) -> NetContext:
    values: dict[str, object] = {"os": "Linux", "interface": "wlan0", "iface_kind": Medium.WIFI}
    return NetContext(**(values | changes))  # type: ignore[arg-type]


def test_a_run_that_would_measure_something_else_is_skipped(db: Database) -> None:
    made = create(db, FakeScheduler())
    scenario = db.scenarios.get(made.scenario_id)
    assert scenario is not None
    home, office = WifiInfo(ssid="Casa"), WifiInfo(ssid="Escritório")
    assert service.reason_to_skip(db, scenario, network(wifi=home)) is None  # nothing known yet
    run = make_run(scenario.id)
    db.runs.add(RunBundle(run=run, private=RunPrivate(run_id=run.id, ssid="Casa")))
    skip = service.reason_to_skip
    assert skip(db, scenario, network(wifi=home)) is None
    assert skip(db, scenario, network(wifi=office)) is SkipReason.OTHER_NETWORK
    assert skip(db, scenario, network(wifi=WifiInfo())) is None  # Windows may hide the name
    assert skip(db, scenario, network(interface=None)) is SkipReason.NO_NETWORK
    cable = network(interface="eth0", iface_kind=Medium.ETHERNET)
    assert skip(db, scenario, cable) is SkipReason.OTHER_MEDIUM


def test_a_waking_computer_gets_time_to_connect() -> None:
    answers = [network(interface=None), network(interface=None), network()]
    slept: list[float] = []
    found = service.wait_for_network(lambda: answers.pop(0), sleep=slept.append)
    assert found.connected and len(slept) == 2
    never = service.wait_for_network(
        lambda: network(interface=None), wait_s=10, step_s=5, sleep=slept.append
    )
    assert not never.connected


def test_repeated_skips_are_told_once(db: Database) -> None:
    made = create(db, FakeScheduler())
    told = [service.record_skip(db, made, SkipReason.OTHER_NETWORK) for _ in range(5)]
    assert [m is not None for m in told] == [False, False, True, False, False]
    assert told[2] is not None and "outra rede" in told[2].text


def test_estimate_uses_what_was_measured_then_the_plan(db: Database) -> None:
    def total(plan_down: float | None) -> float | None:
        scenario = make_scenario(plan_down_mbps=plan_down, plan_up_mbps=None)
        db.scenarios.add(scenario)
        found = service.estimate(
            db, scenario, profile=Profile.STANDARD, speed_tests_per_day=1, days=1
        )
        return None if found is None else found.total_mb

    assert total(400.0) == 400 * 15 / 8
    assert total(None) is None


def test_notifications_carry_the_text_as_data(monkeypatch: pytest.MonkeyPatch) -> None:
    hostile = "'); Remove-Item C:\\ -Recurse; ('<b>"
    monkeypatch.setenv("ISPBENCH_TOAST", "")
    script = " ".join(notify.windows_command("Título", hostile))
    assert "Remove-Item" not in script
    import os

    ET.fromstring(os.environ["ISPBENCH_TOAST"])  # noqa: S314 - valid XML, whatever the text
    command = notify.linux_command("Título", hostile)
    assert command[-1] == "-1" and hostile.replace("<", "&lt;").replace(">", "&gt;") in command
    monkeypatch.setenv("ISPBENCH_NO_NOTIFICATIONS", "1")
    assert notify.notify("a", "b") is False


def test_every_campaign_counts_for_the_limit_of_mlab(db: Database) -> None:
    scenario = make_scenario()
    db.scenarios.add(scenario)
    today = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
    cases = [("ndt7", "scheduled", 0), ("ndt7", "manual", 0), ("cloudflare", "scheduled", 0),
             ("ndt7", "scheduled", 1)]  # fmt: skip
    for provider, trigger, days_ago in cases:
        run = make_run(
            scenario.id,
            trigger=Trigger(trigger),
            started_at=format_utc(today - timedelta(days=days_ago)),
        )
        tests = tuple(
            ThroughputTest(
                kind=ThroughputKind.INTERNET,
                provider=provider,
                direction=direction,
                status=ResultStatus.OK,
            )
            for direction in Direction
        )
        db.runs.add(RunBundle(run=run, throughput=tests))
    assert service.mlab_tests_today(db, today) == 1
