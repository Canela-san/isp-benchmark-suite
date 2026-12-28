"""Events: writing them down, the split of the runs, and the command line."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ispbench import events
from ispbench.cli import main
from ispbench.domain import Medium, RunBundle, Scenario
from ispbench.domain.clock import format_utc
from ispbench.environment import Change
from ispbench.measured import measured
from ispbench.storage import Database
from tests.factories import make_run, make_scenario

NOW = datetime.now(UTC)


def home(db: Database, title: str = "Casa", days: int = 6) -> Scenario:
    scenario = make_scenario(title=title, medium=Medium.WIFI)
    db.scenarios.add(scenario)
    for day in range(days):
        started = format_utc(NOW - timedelta(days=day, hours=1))
        db.runs.add(RunBundle(run=make_run(scenario.id, started_at=started)))
    return scenario


def test_an_event_splits_the_runs(tmp_path: Path) -> None:
    with Database.open(tmp_path / "a.db") as db:
        scenario = home(db)
        event = events.write(db, "  Troquei   o roteador ", NOW - timedelta(days=2, hours=5))
        assert event.title == "Troquei o roteador" and event.scenario_id is None
        found = events.split(event, scenario, measured(db, scenario_id=scenario.id))
        assert (len(found.before), len(found.after)) == (3, 3)
        later = events.write(db, "Outro nome", NOW - timedelta(days=1), old=event)
        assert later.id == event.id and [e.title for e in db.milestones.list()] == ["Outro nome"]
        assert events.marks(db.milestones.list(scenario.id))[0][1] == "Outro nome"
        with pytest.raises(ValueError, match="aconteceu"):
            events.write(db, "   ", NOW)
        with pytest.raises(ValueError, match="não chegou"):
            events.write(db, "Amanhã", NOW + timedelta(days=1))


def test_the_title_of_what_the_app_noticed() -> None:
    driver = Change("driver", "Driver", "1", "2")
    router = Change("router", "Roteador", "TP-Link AX55", "TP-Link AX90")
    assert events.from_changes([driver, router]) == "Roteador: de TP-Link AX55 para TP-Link AX90"
    assert events.from_changes([driver]) == "Driver: de 1 para 2"
    assert events.from_changes([]) == ""


def test_from_the_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "a.db"
    with Database.open(path) as db:
        home(db, days=1)
    db_args = ["--db", str(path)]
    assert main(["event", "list", *db_args]) == 0
    assert "Nenhum evento" in capsys.readouterr().out
    assert main(["event", "add", "Mudei de plano", "--at", "20/12/2020 14:30", *db_args]) == 0
    assert "20/12/2020 às 14:30" in capsys.readouterr().out
    assert main(["event", "add", "Veio o técnico", "-s", "Casa", *db_args]) == 0
    capsys.readouterr()
    assert main(["event", "list", "--json", *db_args]) == 0
    found = json.loads(capsys.readouterr().out)
    assert [e["title"] for e in found] == ["Veio o técnico", "Mudei de plano"]
    assert found[0]["scenario_id"] and found[1]["scenario_id"] is None
    assert main(["event", "add", "X", "--at", "ontem", *db_args]) != 0
    assert main(["event", "delete", found[1]["id"][-8:], *db_args]) == 0
    capsys.readouterr()
    assert main(["event", "list", *db_args]) == 0
    assert "Mudei de plano" not in capsys.readouterr().out
