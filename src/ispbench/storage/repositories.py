"""Reading and writing domain objects. SQL stays here; the rest of the app sees dataclasses."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from enum import StrEnum
from typing import Any

from ispbench.domain.enums import (
    AccessTech,
    Medium,
    Origin,
    Profile,
    RunStatus,
    Trigger,
    WifiStandard,
)
from ispbench.domain.models import (
    LatencySeries,
    RouteTrace,
    Run,
    RunBundle,
    Scenario,
    ThroughputTest,
)
from ispbench.storage.transactions import transaction


def _json_list(values: Iterable[str]) -> str:
    return json.dumps(list(values), ensure_ascii=False)


def _optional_enum[E: StrEnum](kind: type[E], value: str | None) -> E | None:
    return None if value is None else kind(value)


class ScenarioRepository:
    _COLUMNS = (
        "id", "title", "description", "isp_name", "isp_asn", "access_tech", "plan_down_mbps",
        "plan_up_mbps", "medium", "wifi_standard", "wifi_band_ghz", "router_label",
        "location_label", "device_label", "color", "tags", "origin", "archived", "created_at",
        "updated_at",
    )  # fmt: skip

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _to_row(s: Scenario) -> tuple[Any, ...]:
        return (
            s.id, s.title, s.description, s.isp_name, s.isp_asn,
            None if s.access_tech is None else str(s.access_tech),
            s.plan_down_mbps, s.plan_up_mbps, str(s.medium),
            None if s.wifi_standard is None else str(s.wifi_standard),
            s.wifi_band_ghz, s.router_label, s.location_label, s.device_label, s.color,
            _json_list(s.tags), str(s.origin), int(s.archived), s.created_at, s.updated_at,
        )  # fmt: skip

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Scenario:
        return Scenario(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            isp_name=row["isp_name"],
            isp_asn=row["isp_asn"],
            access_tech=_optional_enum(AccessTech, row["access_tech"]),
            plan_down_mbps=row["plan_down_mbps"],
            plan_up_mbps=row["plan_up_mbps"],
            medium=Medium(row["medium"]),
            wifi_standard=_optional_enum(WifiStandard, row["wifi_standard"]),
            wifi_band_ghz=row["wifi_band_ghz"],
            router_label=row["router_label"],
            location_label=row["location_label"],
            device_label=row["device_label"],
            color=row["color"],
            tags=tuple(json.loads(row["tags"])),
            origin=Origin(row["origin"]),
            archived=bool(row["archived"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def add(self, scenario: Scenario) -> None:
        with transaction(self._conn):
            self.insert(scenario)

    def insert(self, scenario: Scenario) -> None:
        """Insert inside a transaction the caller already opened."""
        placeholders = ", ".join("?" * len(self._COLUMNS))
        self._conn.execute(
            f"INSERT INTO scenario ({', '.join(self._COLUMNS)}) VALUES ({placeholders})",  # noqa: S608
            self._to_row(scenario),
        )

    def update(self, scenario: Scenario) -> None:
        assignments = ", ".join(f"{c} = ?" for c in self._COLUMNS[1:])
        row = self._to_row(scenario)
        with transaction(self._conn):
            cursor = self._conn.execute(
                f"UPDATE scenario SET {assignments} WHERE id = ?",  # noqa: S608
                (*row[1:], row[0]),
            )
            if cursor.rowcount != 1:
                raise KeyError(scenario.id)

    def get(self, scenario_id: str) -> Scenario | None:
        row = self._conn.execute("SELECT * FROM scenario WHERE id = ?", (scenario_id,)).fetchone()
        return None if row is None else self._from_row(row)

    def list(self, *, include_archived: bool = False) -> list[Scenario]:
        query = "SELECT * FROM scenario"
        if not include_archived:
            query += " WHERE archived = 0"
        query += " ORDER BY created_at, id"
        return [self._from_row(r) for r in self._conn.execute(query)]

    def count(self) -> int:
        return int(self._conn.execute("SELECT count(*) FROM scenario").fetchone()[0])


class RunRepository:
    _RUN_COLUMNS = (
        "id", "scenario_id", "campaign_id", "title", "notes", "profile", "trigger", "status",
        "started_at", "ended_at", "local_tz", "app_version", "method_version", "os", "iface_kind",
        "link_mbps", "wifi_standard", "wifi_freq_mhz", "wifi_channel", "wifi_width_mhz",
        "wifi_rssi_dbm", "wifi_tx_mbps", "wifi_rx_mbps", "isp_asn", "isp_name_seen",
        "background_mbps", "flags", "context_json",
    )  # fmt: skip

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def exists(self, run_id: str) -> bool:
        row = self._conn.execute("SELECT 1 FROM run WHERE id = ?", (run_id,)).fetchone()
        return row is not None

    def scenario_of(self, run_ids: Iterable[str]) -> str | None:
        """The scenario of the first of ``run_ids`` already in the database, if any."""
        for run_id in run_ids:
            row = self._conn.execute(
                "SELECT scenario_id FROM run WHERE id = ?", (run_id,)
            ).fetchone()
            if row is not None:
                return str(row[0])
        return None

    def add(self, bundle: RunBundle) -> None:
        """Save a run and all its results atomically."""
        with transaction(self._conn):
            self.insert(bundle)

    def add_many(self, bundles: Iterable[RunBundle]) -> int:
        """Save several runs in one transaction; returns how many."""
        count = 0
        with transaction(self._conn):
            for bundle in bundles:
                self.insert(bundle)
                count += 1
        return count

    def insert(self, bundle: RunBundle) -> None:
        """Insert inside a transaction the caller already opened."""
        r = bundle.run
        values = (
            r.id, r.scenario_id, r.campaign_id, r.title, r.notes, str(r.profile), str(r.trigger),
            str(r.status), r.started_at, r.ended_at, r.local_tz, r.app_version, r.method_version,
            r.os, None if r.iface_kind is None else str(r.iface_kind), r.link_mbps,
            None if r.wifi_standard is None else str(r.wifi_standard), r.wifi_freq_mhz,
            r.wifi_channel, r.wifi_width_mhz, r.wifi_rssi_dbm, r.wifi_tx_mbps, r.wifi_rx_mbps,
            r.isp_asn, r.isp_name_seen, r.background_mbps, _json_list(r.flags),
            json.dumps(r.context, ensure_ascii=False, sort_keys=True),
        )  # fmt: skip
        placeholders = ", ".join("?" * len(self._RUN_COLUMNS))
        execute = self._conn.execute
        execute(
            f"INSERT INTO run ({', '.join(self._RUN_COLUMNS)}) VALUES ({placeholders})",  # noqa: S608
            values,
        )
        if bundle.private is not None:
            execute(
                "INSERT INTO run_private (run_id, ssid, bssid) VALUES (?, ?, ?)",
                (r.id, bundle.private.ssid, bundle.private.bssid),
            )
        for series in bundle.latency:
            self._insert_series(r.id, series)
        for test in bundle.throughput:
            self._insert_throughput(r.id, test)
        for trace in bundle.routes:
            self._insert_route(r.id, trace)

    def _insert_series(self, run_id: str, s: LatencySeries) -> None:
        cursor = self._conn.execute(
            """INSERT INTO latency_series (run_id, target_id, address, probe, ip_version, phase,
                   sent, received, loss_pct, rtt_min_ms, rtt_p50_ms, rtt_p95_ms, rtt_p99_ms,
                   rtt_max_ms, rtt_mean_ms, rtt_stdev_ms, jitter_ms, max_loss_burst, flags)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, s.target_id, s.address, str(s.probe), s.ip_version, str(s.phase), s.sent,
                s.received, s.loss_pct, s.rtt_min_ms, s.rtt_p50_ms, s.rtt_p95_ms, s.rtt_p99_ms,
                s.rtt_max_ms, s.rtt_mean_ms, s.rtt_stdev_ms, s.jitter_ms, s.max_loss_burst,
                _json_list(s.flags),
            ),
        )  # fmt: skip
        if s.samples:
            series_id = cursor.lastrowid
            self._conn.executemany(
                "INSERT INTO latency_sample (series_id, seq, t_ms, rtt_us) VALUES (?, ?, ?, ?)",
                ((series_id, seq, t_ms, rtt) for seq, (t_ms, rtt) in enumerate(s.samples)),
            )

    def _insert_throughput(self, run_id: str, t: ThroughputTest) -> None:
        raw = None if t.raw is None else json.dumps(t.raw, ensure_ascii=False, sort_keys=True)
        self._conn.execute(
            """INSERT INTO throughput_test (run_id, kind, provider, direction, server_id,
                   server_name, server_location, streams, duration_s, bytes, mbps_mean, mbps_p50,
                   mbps_p90, status, error, raw_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, str(t.kind), t.provider, str(t.direction), t.server_id, t.server_name,
                t.server_location, t.streams, t.duration_s, t.bytes, t.mbps_mean, t.mbps_p50,
                t.mbps_p90, str(t.status), t.error, raw,
            ),
        )  # fmt: skip

    def _insert_route(self, run_id: str, trace: RouteTrace) -> None:
        cursor = self._conn.execute(
            """INSERT INTO route_trace (run_id, target_id, address, phase, tool, probes_per_hop,
                   reached) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, trace.target_id, trace.address, str(trace.phase), trace.tool,
                trace.probes_per_hop, None if trace.reached is None else int(trace.reached),
            ),
        )  # fmt: skip
        trace_id = cursor.lastrowid
        self._conn.executemany(
            """INSERT INTO route_hop (trace_id, hop, address, hostname, asn, sent, received,
                   loss_pct, rtt_last_ms, rtt_best_ms, rtt_avg_ms, rtt_worst_ms, rtt_stdev_ms)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                (
                    trace_id, h.hop, h.address, h.hostname, h.asn, h.sent, h.received, h.loss_pct,
                    h.rtt_last_ms, h.rtt_best_ms, h.rtt_avg_ms, h.rtt_worst_ms, h.rtt_stdev_ms,
                )
                for h in trace.hops
            ),
        )  # fmt: skip

    @staticmethod
    def _run_from_row(row: sqlite3.Row) -> Run:
        return Run(
            id=row["id"],
            scenario_id=row["scenario_id"],
            campaign_id=row["campaign_id"],
            title=row["title"],
            notes=row["notes"],
            profile=Profile(row["profile"]),
            trigger=Trigger(row["trigger"]),
            status=RunStatus(row["status"]),
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            local_tz=row["local_tz"],
            app_version=row["app_version"],
            method_version=row["method_version"],
            os=row["os"],
            iface_kind=_optional_enum(Medium, row["iface_kind"]),
            link_mbps=row["link_mbps"],
            wifi_standard=_optional_enum(WifiStandard, row["wifi_standard"]),
            wifi_freq_mhz=row["wifi_freq_mhz"],
            wifi_channel=row["wifi_channel"],
            wifi_width_mhz=row["wifi_width_mhz"],
            wifi_rssi_dbm=row["wifi_rssi_dbm"],
            wifi_tx_mbps=row["wifi_tx_mbps"],
            wifi_rx_mbps=row["wifi_rx_mbps"],
            isp_asn=row["isp_asn"],
            isp_name_seen=row["isp_name_seen"],
            background_mbps=row["background_mbps"],
            flags=tuple(json.loads(row["flags"])),
            context=json.loads(row["context_json"]),
        )

    def get(self, run_id: str) -> Run | None:
        row = self._conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
        return None if row is None else self._run_from_row(row)

    def list_for_scenario(self, scenario_id: str) -> list[Run]:
        rows = self._conn.execute(
            "SELECT * FROM run WHERE scenario_id = ? ORDER BY started_at, id", (scenario_id,)
        )
        return [self._run_from_row(r) for r in rows]

    def count(self, scenario_id: str | None = None) -> int:
        if scenario_id is None:
            row = self._conn.execute("SELECT count(*) FROM run").fetchone()
        else:
            row = self._conn.execute(
                "SELECT count(*) FROM run WHERE scenario_id = ?", (scenario_id,)
            ).fetchone()
        return int(row[0])
