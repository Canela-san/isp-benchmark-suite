"""What the system's timer runs, from the command line, on the simulated network."""

from __future__ import annotations

import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ispbench import config as config_module
from ispbench.campaigns import plan
from ispbench.campaigns.schedule import MemoryScheduler
from ispbench.cli import campaigns as commands
from ispbench.cli import main
from ispbench.domain import (
    Campaign,
    Medium,
    RunBundle,
    RunStatus,
    SkipReason,
    Trigger,
    new_id,
)
from ispbench.domain.clock import utc_now
from ispbench.runner.core import Runner
from ispbench.runner.live import Listener
from ispbench.runner.lock import RunLock
from ispbench.storage import Database
from tests.factories import make_scenario


@pytest.fixture
def scheduler(monkeypatch: pytest.MonkeyPatch) -> MemoryScheduler:
    found = MemoryScheduler()
    monkeypatch.setattr(commands, "system_scheduler", lambda: found)
    return found


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    messages: list[str] = []
    monkeypatch.setattr(commands, "tell", lambda title, text: messages.append(f"{title}. {text}"))
    return messages


def prepare(path: Path, *, medium: Medium = Medium.WIFI, **changes: object) -> Campaign:
    """A campaign with a moment that has just come."""
    now = datetime.now().astimezone()
    values: dict[str, object] = {
        "id": new_id(),
        "title": "Semana",
        "times": (now.strftime("%H:%M"),),
        "speed_tests_per_day": 1,
        "starts_on": (now.date() - timedelta(days=1)).isoformat(),
        "days": 7,
        "created_at": utc_now(),
        "updated_at": utc_now(),
    }
    scenario = make_scenario(medium=medium)
    campaign = Campaign(scenario_id=scenario.id, **(values | changes))  # type: ignore[arg-type]
    with Database.open(path) as db:
        db.scenarios.add(scenario)
        db.campaigns.add(campaign)
    return campaign


def fire(campaign: Campaign, path: Path, *options: str) -> int:
    fast = ["--simulate", "--time-scale", "0.01", "--progress", "none", "--db", str(path)]
    return main(["run", "--campaign", campaign.id, *fast, *options])


def test_a_scheduled_run_belongs_to_its_campaign(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path)
    assert fire(campaign, path) == 0
    with Database.open(path) as db:
        run = db.runs.select()[0]
        assert (run.campaign_id, run.trigger) == (campaign.id, Trigger.SCHEDULED)
        assert run.status is RunStatus.OK
        bundle = db.runs.bundle(run.id)
        assert bundle is not None and len(bundle.throughput) == 2
        found = plan.coverage(
            campaign, db.campaigns.runs(campaign.id), [], datetime.now().astimezone()
        )
        assert found.done == 1
    assert told == []  # all is well, and by default only problems are told


def test_without_its_turn_the_speed_is_left_out(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path, speed_tests_per_day=0)
    assert fire(campaign, path) == 0
    with Database.open(path) as db:
        bundle = db.runs.bundle(db.runs.select()[0].id)
        assert bundle is not None
        assert bundle.throughput == ()
        assert bundle.run.status is RunStatus.OK  # nothing failed: it was not asked


def test_an_outage_is_measured_and_told(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    """The command ends well: for the system's scheduler, a dead internet is not an error."""
    path = tmp_path / "a.db"
    campaign = prepare(path)
    assert fire(campaign, path, "--sim-preset", "isp-down") == 0
    with Database.open(path) as db:
        assert db.runs.select()[0].status is RunStatus.FAILED
    assert len(told) == 1 and "A internet não respondeu" in told[0]


def test_on_the_wrong_connection_nothing_is_measured(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path, medium=Medium.ETHERNET)
    assert fire(campaign, path) == 0
    with Database.open(path) as db:
        assert db.runs.count() == 0
        assert [s.reason for s in db.campaigns.skips(campaign.id)] == [SkipReason.OTHER_MEDIUM]


@pytest.mark.parametrize("change", ["ended", "paused", "deleted"])
def test_a_timer_left_behind_removes_itself(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str], change: str
) -> None:
    path = tmp_path / "a.db"
    changes: dict[str, dict[str, object]] = {
        "ended": {"days": 1, "times": ("00:00",), "starts_on": "2026-01-01"},
        "paused": {"active": False},
        "deleted": {},
    }
    campaign = prepare(path, **changes[change])
    if change == "deleted":
        with Database.open(path) as db:
            db.campaigns.delete(campaign.id)
    scheduler.install(campaign, [])
    assert fire(campaign, path) == 0
    assert scheduler.tasks == {}
    with Database.open(path) as db:
        assert db.runs.count() == 0


def test_the_last_run_tells_the_campaign_ended(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path, starts_on=datetime.now().astimezone().date().isoformat(), days=1)
    assert fire(campaign, path) == 0
    assert len(told) == 1
    assert "terminou" in told[0] and "1 de 1 medições" in told[0]


def test_a_moment_measured_by_the_cable_and_the_wifi(tmp_path: Path, told: list[str]) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path, medium=Medium.ANY, every_link=True)
    assert fire(campaign, path, "--sim-preset", "cable-and-wifi") == 0
    with Database.open(path) as db:
        runs = db.runs.select(newest_first=False)
        assert [r.iface_kind for r in runs] == [Medium.ETHERNET, Medium.WIFI]
        assert {r.campaign_id for r in runs} == {campaign.id}
        assert len(db.campaigns.runs(campaign.id)) == 1  # one moment, one dot on the map


def test_from_the_command_line(
    tmp_path: Path, scheduler: MemoryScheduler, capsys: pytest.CaptureFixture[str]
) -> None:
    path = str(tmp_path / "a.db")
    assert main(["scenario", "add", "Casa", "--medium", "wifi", "--db", path]) == 0
    add = ["campaign", "add", "--at", "8h, 21:30", "--days", "3", "--db", path]
    assert main(add) == 0
    out = capsys.readouterr().out
    assert "08:00, 21:30" in out and len(scheduler.tasks) == 1
    assert "--db" in next(iter(scheduler.tasks.values()))
    assert main(["campaign", "list", "--db", path]) == 0
    assert main(["campaign", "show", "2 vezes por dia", "--db", path]) == 0
    assert "21:30" in capsys.readouterr().out
    assert main(["campaign", "pause", "casa", "--db", path]) == 0
    assert scheduler.tasks == {}
    assert main(["campaign", "resume", "casa", "--db", path]) == 0
    assert len(scheduler.tasks) == 1
    assert main(["campaign", "remove", "casa", "--db", path]) == 0
    assert scheduler.tasks == {}
    assert main([*add[:-2], "--at", "25h", "--db", path]) == 2
    assert "25h" in capsys.readouterr().err
    assert main([*add[:-2], "--every-link", "--db", path]) == 2  # a scenario about the Wi-Fi only
    assert "--medium any" in " ".join(capsys.readouterr().err.split())


@pytest.mark.parametrize("gone", ["campaign", "scenario"])
def test_deleted_while_it_was_measuring(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str], gone: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The person deletes a campaign in the app in the middle of one of its runs: the run stays in
    the scenario, and nothing falls over."""
    path = tmp_path / "a.db"
    campaign = prepare(path)
    finish = Runner._finish

    def delete_and_finish(self: Runner, *, cancelled: bool) -> RunBundle:
        with Database.open(path) as db:
            if gone == "campaign":
                db.campaigns.delete(campaign.id)
            else:
                db.scenarios.delete(campaign.scenario_id)
        return finish(self, cancelled=cancelled)

    monkeypatch.setattr(Runner, "_finish", delete_and_finish)
    assert fire(campaign, path) == 0
    assert told == []
    with Database.open(path) as db:
        assert [r.campaign_id for r in db.runs.select()] == ([None] if gone == "campaign" else [])


# --- without getting in the way -------------------------------------------------------------------


def last_run(path: Path) -> tuple[int, object]:
    """How many speed tests the last run made, and why none when none."""
    with Database.open(path) as db:
        bundle = db.runs.bundle(db.runs.select()[0].id)
        assert bundle is not None
        assert bundle.latency  # the latency is always measured
        return len(bundle.throughput), bundle.run.context.get("no_speed")


def test_a_busy_network_leaves_the_speed_for_another_time(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path)
    assert fire(campaign, path, "--sim-preset", "background") == 0
    tests, why = last_run(path)
    assert tests == 0 and isinstance(why, dict)
    assert why["reason"] == "busy" and why["mbps"] == pytest.approx(60, rel=0.3)

    config_module.save(config_module.Config(wait_when_busy=False))
    assert fire(campaign, path, "--sim-preset", "background") == 0
    assert last_run(path) == (2, None)


def test_the_phone_as_a_modem_only_measures_the_latency(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path)
    assert fire(campaign, path, "--sim-preset", "phone") == 0
    assert last_run(path) == (0, {"reason": "metered"})
    config_module.save(config_module.Config(speed_on_metered=True))
    assert fire(campaign, path, "--sim-preset", "phone") == 0
    assert last_run(path) == (2, None)


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        (config_module.Config(paused_until=config_module.BY_HAND), SkipReason.PAUSED),
        (config_module.Config(battery="wait"), SkipReason.BATTERY),
    ],
)
def test_what_the_person_asked_is_noted_and_not_announced(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str], config: config_module.Config,
    reason: SkipReason,
) -> None:  # fmt: skip
    path = tmp_path / "a.db"
    campaign = prepare(path)
    scheduler.install(campaign, [])
    config_module.save(config)
    for _ in range(4):
        assert fire(campaign, path, "--sim-preset", "phone") == 0
    with Database.open(path) as db:
        assert db.runs.count() == 0
        assert [s.reason for s in db.campaigns.skips(campaign.id)] == [reason] * 4
    assert told == []
    assert set(scheduler.tasks) == {campaign.id}  # it goes on by itself


def test_pause_edit_and_rules_from_the_command_line(
    tmp_path: Path, scheduler: MemoryScheduler, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "a.db"
    campaign = prepare(path)
    db = ["--db", str(path)]
    assert main(["campaign", "pause", "--hours", "2", *db]) == 0
    assert "pausadas até" in capsys.readouterr().out
    assert config_module.load().paused_until
    assert main(["campaign", "pause", "Semana", "--hours", "2", *db]) != 0
    assert main(["campaign", "resume", *db]) == 0
    assert config_module.load().paused_until == ""

    assert main(["campaign", "edit", "Semana", "--at", "a cada hora", "--title", "Mais", *db]) == 0
    with Database.open(path) as opened:
        changed = opened.campaigns.get(campaign.id)
        assert changed is not None and len(changed.times) == 24 and changed.title == "Mais"
    assert set(scheduler.tasks) == {campaign.id}

    rules = ["campaign", "rules"]
    assert main([*rules, "--month-gb", "50", "--quiet", "9-12", "--weekdays"]) == 0
    out = capsys.readouterr().out
    assert "Até 50 GB por mês" in out and "das 09:00 às 12:00, nos dias úteis" in out
    assert main([*rules, "--quiet", "não", "--month-gb", "0", "--no-wait-when-busy"]) == 0
    assert "as campanhas medem sempre" in capsys.readouterr().out
    assert main([*rules, "--quiet", "cedo"]) != 0


def test_the_app_follows_it_and_may_end_it(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str]
) -> None:
    """Somebody wants to measure now. For the system it ends well, and what it measured is kept."""
    path = tmp_path / "a.db"
    campaign = prepare(path, room="Sala")
    listener = Listener(path.with_name("run.lock"))
    heard: list[dict[str, Any]] = []
    done = threading.Event()

    def app() -> None:
        while not done.wait(0.02):
            heard.extend(listener.poll().events)
            if any(e["event"] == "latency" for e in heard):
                listener.ask_to_stop()

    reader = threading.Thread(target=app)
    reader.start()
    try:
        assert fire(campaign, path, "--time-scale", "0.5") == 0
    finally:
        done.set()
        reader.join()
    heard.extend(listener.poll().events)
    about = heard[0]
    assert (about["campaign"], about["room"], about["legs"]) == ("Semana", "Sala", 1)
    assert heard[-1]["event"] == "finished" and heard[-1]["status"] == "cancelled"
    with Database.open(path) as db:
        (run,) = db.runs.select()
        assert (run.id, run.status) == (heard[-1]["run_id"], RunStatus.CANCELLED)


def test_nothing_is_read_from_the_disk_after_measuring(tmp_path: Path) -> None:
    """An update of the app in the middle of a run replaces its files: a part read for the first
    time then comes out broken, as happened when 0.9.1 was installed."""
    path = tmp_path / "a.db"
    campaign = prepare(path)
    code = (
        "import sys; from ispbench.cli import main, campaigns\n"
        "measure, before = campaigns.measure, set()\n"
        "def watched(*a, **k):\n"
        "    found = measure(*a, **k); before.update(sys.modules); return found\n"
        "campaigns.measure = watched; code = main(sys.argv[1:])\n"
        "print('late:', sorted(set(sys.modules) - before)); raise SystemExit(code)\n"
    )
    done = subprocess.run(  # noqa: S603 - our own interpreter
        [sys.executable, "-c", code, "run", "--campaign", campaign.id, "--simulate",
         "--time-scale", "0.01", "--progress", "none", "--db", str(path)],
        capture_output=True, text=True, encoding="utf-8", timeout=100, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert "late: []" in done.stdout


def test_the_title_is_written_as_it_is(
    tmp_path: Path, scheduler: MemoryScheduler, told: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "a.db"
    assert fire(prepare(path, title="[Casa] :house:"), path) == 0
    assert "[Casa] :house:" in capsys.readouterr().out


def test_by_hand_in_the_middle_of_another(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "a.db"
    with RunLock(path.with_name("run.lock")):
        assert main(["run", "--simulate", "--db", str(path)]) == 3
    said = " ".join(capsys.readouterr().err.split())
    assert "já há uma medição em andamento, desde as" in said and "--wait 900" in said
