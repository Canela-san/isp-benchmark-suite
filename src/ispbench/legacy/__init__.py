"""Bringing the old Bash tool's measurements into the database."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from ispbench.domain.clock import utc_now
from ispbench.domain.ids import uuid7_from
from ispbench.legacy.importer import (
    FilePlan,
    FileReport,
    LegacyFile,
    LineError,
    parse_timestamp,
    convert,
    read_file,
    run_id_for,
    scenario_for,
)
from ispbench.storage.database import Database
from ispbench.storage.transactions import transaction

__all__ = ["FilePlan", "FileReport", "LineError", "apply", "import_files", "plan"]


def _plan_file(source: LegacyFile, db: Database, now: str) -> FilePlan:
    ordered = sorted(source.records, key=lambda item: parse_timestamp(item[1]["timestamp"]))
    run_ids = [run_id_for(source.label, record) for _, record in ordered]

    # The scenario already holding these runs wins: the user may have edited its title since.
    scenario_id = db.runs.scenario_of(run_ids)
    if scenario_id is None:
        first = parse_timestamp(ordered[0][1]["timestamp"]) if ordered else datetime.now(UTC)
        ts_ms = int(first.timestamp() * 1000)
        scenario_id = str(uuid7_from(ts_ms, "legacy-scenario", source.label))
    existing = db.scenarios.get(scenario_id)
    scenario = existing or scenario_for(source, scenario_id, now)

    seen: set[str] = set()
    bundles = []
    for (_, record), run_id in zip(ordered, run_ids, strict=True):
        if run_id in seen or db.runs.exists(run_id):
            continue
        seen.add(run_id)
        bundles.append(convert(source.label, record, scenario_id))
    return FilePlan(
        source=source,
        scenario=scenario,
        scenario_exists=existing is not None,
        bundles=tuple(bundles),
        errors=tuple(source.errors),
    )


def plan(files: Iterable[Path], db: Database) -> list[FilePlan]:
    """What importing ``files`` would do, without writing anything."""
    now = utc_now()
    return [_plan_file(read_file(path), db, now) for path in files]


def apply(plans: Iterable[FilePlan], db: Database) -> list[FileReport]:
    """Write the plans. Each file is one transaction: it goes in whole or not at all."""
    reports = []
    for item in plans:
        with transaction(db.conn):
            if not item.scenario_exists and item.bundles:
                db.scenarios.insert(item.scenario)
            for bundle in item.bundles:
                db.runs.insert(bundle)
        reports.append(_report(item))
    return reports


def _report(item: FilePlan) -> FileReport:
    """``scenario_created`` also means "would be created" in a dry run."""
    total = len(item.source.records)
    added = len(item.bundles)
    return FileReport(
        path=item.source.path,
        scenario_title=item.scenario.title,
        scenario_created=not item.scenario_exists and added > 0,
        runs_added=added,
        runs_skipped=total - added,
        errors=item.errors,
    )


def import_files(files: Iterable[Path], db: Database, *, dry_run: bool = False) -> list[FileReport]:
    plans = plan(files, db)
    if dry_run:
        return [_report(p) for p in plans]
    return apply(plans, db)
