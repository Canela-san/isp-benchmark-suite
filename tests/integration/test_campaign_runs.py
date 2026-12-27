"""What the system's timer runs, from the command line, on the simulated network."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from ispbench.campaigns import plan
from ispbench.campaigns.schedule import MemoryScheduler
from ispbench.cli import campaigns as commands
from ispbench.cli import main
from ispbench.domain import Campaign, Medium, RunStatus, SkipReason, Trigger, new_id
from ispbench.domain.clock import utc_now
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
    monkeypatch.setattr(commands, "notify", lambda title, text: messages.append(f"{title}. {text}"))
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
    assert main(["campaign", "show", "uma semana", "--db", path]) == 0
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
