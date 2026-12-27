"""Small builders for domain objects in tests."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from ispbench.domain import (
    Campaign,
    Medium,
    Profile,
    Run,
    RunStatus,
    Scenario,
    Trigger,
    new_id,
)

NOW = "2026-12-17T12:00:00.000Z"


def make_scenario(**changes: Any) -> Scenario:
    values: dict[str, Any] = {
        "id": new_id(),
        "title": "Claro 500 Mega · Wi-Fi 6E · Escritório",
        "medium": Medium.WIFI,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(changes)
    return Scenario(**values)


def make_run(scenario_id: str | None = None, **changes: Any) -> Run:
    values: dict[str, Any] = {
        "id": new_id(),
        "scenario_id": scenario_id or new_id(),
        "profile": Profile.STANDARD,
        "trigger": Trigger.MANUAL,
        "status": RunStatus.OK,
        "started_at": NOW,
        "local_tz": "America/Sao_Paulo",
        "app_version": "0.1.0",
        "method_version": 1,
    }
    values.update(changes)
    return Run(**values)


def make_campaign(scenario_id: str, **changes: Any) -> Campaign:
    values: dict[str, Any] = {
        "id": new_id(),
        "scenario_id": scenario_id,
        "title": "Uma semana",
        "times": ("08:00", "20:00"),
        "speed_tests_per_day": 2,
        "starts_on": datetime.now().astimezone().date().isoformat(),
        "days": 7,
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(changes)
    return Campaign(**values)


def add_old_scenario(conn: sqlite3.Connection, scenario: Scenario) -> None:
    """A scenario in a database of an older schema: only the columns every version has."""
    conn.execute(
        "INSERT INTO scenario (id, title, medium, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (scenario.id, scenario.title, str(scenario.medium), scenario.created_at,
         scenario.updated_at),
    )  # fmt: skip


def add_old_run(conn: sqlite3.Connection, run: Run) -> None:
    """A run in a database of an older schema: only the columns every version has."""
    values = {
        "id": run.id, "scenario_id": run.scenario_id, "profile": str(run.profile),
        "trigger": str(run.trigger), "status": str(run.status), "started_at": run.started_at,
        "local_tz": run.local_tz, "app_version": run.app_version,
        "method_version": run.method_version,
    }  # fmt: skip
    names = ", ".join(values)
    marks = ", ".join("?" * len(values))
    conn.execute(f"INSERT INTO run ({names}) VALUES ({marks})", tuple(values.values()))  # noqa: S608
