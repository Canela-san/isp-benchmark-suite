"""The importer against anonymized real lines of the old tool (tests/fixtures/legacy)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from ispbench.domain import AccessTech, Medium, Origin, Profile, RunStatus, Trigger
from ispbench.legacy import import_files, plan
from ispbench.legacy.importer import convert, label_from_path, read_file
from ispbench.storage import Database
from tests.conftest import LEGACY


def _lines(name: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in (LEGACY / name).read_text().splitlines() if line.strip()]


def test_every_file_becomes_a_scenario(db: Database, legacy_files: list[Path]) -> None:
    reports = import_files(legacy_files, db)
    titles = {r.scenario_title for r in reports}
    assert titles == {"5G", "Exemplo Cabo Coaxial", "quebrado"}
    assert all(r.scenario_created for r in reports)
    assert sum(r.runs_added for r in reports) == db.runs.count() == 8
    for scenario in db.scenarios.list():
        assert scenario.origin is Origin.LEGACY
        assert scenario.description.startswith("Importado da ferramenta antiga")


def test_importing_again_adds_nothing(db: Database, legacy_files: list[Path]) -> None:
    import_files(legacy_files, db)
    again = import_files(legacy_files, db)
    assert sum(r.runs_added for r in again) == 0
    assert not any(r.scenario_created for r in again)
    assert db.scenarios.count() == 3


def test_new_lines_join_the_scenario_the_user_edited(
    db: Database, tmp_path: Path, legacy_files: list[Path]
) -> None:
    source = LEGACY / "Dataset_5G.jsonl"
    partial = tmp_path / "Dataset_5G.jsonl"
    lines = source.read_text().splitlines(keepends=True)
    partial.write_text("".join(lines[:2]))
    import_files([partial], db)
    (scenario,) = db.scenarios.list()
    from tests.factories import make_scenario

    db.scenarios.update(
        make_scenario(
            id=scenario.id,
            title="Claro · Wi-Fi 5 GHz · Sala",
            medium=scenario.medium,
            created_at=scenario.created_at,
        )
    )
    shutil.copy(source, partial)
    (report,) = import_files([partial], db)
    assert report.runs_added == len(lines) - 2
    assert report.runs_skipped == 2
    assert report.scenario_title == "Claro · Wi-Fi 5 GHz · Sala"
    assert db.scenarios.count() == 1


def test_dry_run_writes_nothing(db: Database, legacy_files: list[Path]) -> None:
    reports = import_files(legacy_files, db, dry_run=True)
    assert sum(r.runs_added for r in reports) == 8
    assert db.runs.count() == 0
    assert db.scenarios.count() == 0


def test_bad_lines_are_reported_not_fatal() -> None:
    source = read_file(LEGACY / "Dataset_quebrado.jsonl")
    assert len(source.records) == 1
    assert [e.line for e in source.errors] == [2, 4]
    assert "JSON inválido" in source.errors[0].message
    assert "timestamp" in source.errors[1].message


def test_label_comes_from_the_file_name() -> None:
    assert label_from_path(Path("Dataset_Claro-fibra.jsonl")) == "Claro-fibra"
    assert label_from_path(Path("medicoes.jsonl")) == "medicoes"


def test_scenario_fields_are_inferred_only_when_certain(db: Database) -> None:
    plans = {p.source.label: p.scenario for p in plan(sorted(LEGACY.glob("*.jsonl")), db)}
    wifi = plans["5G"]
    assert wifi.medium is Medium.WIFI
    assert wifi.wifi_band_ghz == 5.0
    assert wifi.isp_name == "Claro NET"  # the most frequent one in the file
    cable = plans["Exemplo_Cabo_Coaxial"]
    assert cable.medium is Medium.ETHERNET
    assert cable.access_tech is AccessTech.CABLE
    assert cable.wifi_band_ghz is None
    assert cable.plan_down_mbps is None  # nobody told us the plan


def test_times_become_utc(db: Database) -> None:
    record = _lines("Dataset_5G.jsonl")[0]
    run = convert("5G", record, "scenario").run
    local = str(record["timestamp"])  # e.g. 2026-04-26_18-10-11, São Paulo time (UTC-3)
    hour = int(local[11:13])
    assert run.started_at.endswith("Z")
    assert int(run.started_at[11:13]) == (hour + 3) % 24
    assert run.local_tz == "America/Sao_Paulo"
    assert run.profile is Profile.LEGACY
    assert run.trigger is Trigger.IMPORTED
    assert run.method_version == 0


def test_unreachable_targets_have_no_rtt_instead_of_zero() -> None:
    bundle = convert("5G", _lines("Dataset_5G.jsonl")[0], "scenario")
    by_target = {s.target_id: s for s in bundle.latency}
    for target in ("riot", "valve"):
        series = by_target[target]
        assert series.loss_pct == 100
        assert series.received == 0
        assert series.rtt_mean_ms is None
        assert series.rtt_min_ms is None
        assert "icmp_unreachable" in series.flags


def test_rate_limited_target_is_flagged() -> None:
    bundle = convert("5G", _lines("Dataset_5G.jsonl")[0], "scenario")
    nicbr = next(s for s in bundle.latency if s.target_id == "nicbr")
    if nicbr.loss_pct > 0:
        assert "icmp_rate_limit_suspected" in nicbr.flags
    google = next(s for s in bundle.latency if s.target_id == "google")
    assert "icmp_rate_limit_suspected" not in google.flags
    assert google.rtt_stdev_ms is not None  # mdev is a standard deviation...
    assert google.jitter_ms is None  # ...not jitter


def test_failed_speedtest_is_a_failure_not_zero() -> None:
    failed = next(
        line
        for line in _lines("Dataset_Exemplo_Cabo_Coaxial.jsonl")
        if not (line.get("speedtest") or {}).get("download")  # type: ignore[attr-defined]
    )
    bundle = convert("x", failed, "scenario")
    assert bundle.run.status is RunStatus.PARTIAL
    assert "speedtest_failed" in bundle.run.flags
    assert len(bundle.throughput) == 2
    for test in bundle.throughput:
        assert test.status == "failed"
        assert test.mbps_mean is None


def test_successful_speedtest_is_a_mean_in_mbps() -> None:
    record = _lines("Dataset_5G.jsonl")[0]
    speed = record["speedtest"]
    assert isinstance(speed, dict)
    bundle = convert("5G", record, "scenario")
    down = next(t for t in bundle.throughput if t.direction == "download")
    assert down.provider == "ookla"
    assert down.mbps_mean == pytest.approx(speed["download"] / 1e6)
    assert down.mbps_p50 is None
    assert down.bytes == speed["bytes_received"]


def test_missing_target_makes_the_run_partial() -> None:
    record = next(
        line
        for line in _lines("Dataset_5G.jsonl")
        if any(v is None for v in line["ping_data"].values())  # type: ignore[attr-defined]
    )
    bundle = convert("5G", record, "scenario")
    assert bundle.run.status is RunStatus.PARTIAL
    assert "legacy_target_missing" in bundle.run.flags
    assert bundle.run.context["legacy"]["missing_targets"]


def test_link_speed_zero_means_unknown() -> None:
    wifi = convert("5G", _lines("Dataset_5G.jsonl")[0], "s").run
    cable = convert("c", _lines("Dataset_Exemplo_Cabo_Coaxial.jsonl")[0], "s").run
    assert wifi.iface_kind is Medium.WIFI
    assert wifi.link_mbps is None
    assert cable.iface_kind is Medium.ETHERNET
    assert cable.link_mbps == 1000


def test_routes_keep_hops_and_drop_the_computer_name() -> None:
    record = next(
        line
        for line in _lines("Dataset_5G.jsonl")
        if "maquina-de-teste" in json.dumps(line["mtr_data"])
        and any(
            hub["host"] == "maquina-de-teste"
            for report in line["mtr_data"].values()  # type: ignore[attr-defined]
            if report
            for hub in report["report"]["hubs"]
        )
    )
    bundle = convert("5G", record, "scenario")
    hostnames = {h.hostname for trace in bundle.routes for h in trace.hops}
    assert "maquina-de-teste" not in hostnames
    assert "localhost" in hostnames
    assert all(trace.tool == "mtr" for trace in bundle.routes)


def test_no_personal_data_reaches_the_database(db: Database, legacy_files: list[Path]) -> None:
    import_files(legacy_files, db)
    dump = "\n".join(db.conn.iterdump())
    # The fixtures carry fake personal values; none of them may survive the import.
    for value in (
        "203.0.113.250",
        "-10.0000",
        "-50.0000",
        "-11.1111",
        "-51.1111",
        "maquina-de-teste",
    ):
        assert value not in dump
    assert '"d"' not in dump  # distance to the server
    assert "isprating" not in dump
