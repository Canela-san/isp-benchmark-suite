"""Reading and writing domain objects. SQL stays here; the rest of the app sees dataclasses."""

from __future__ import annotations

import builtins
import json
import sqlite3
from collections.abc import Iterable
from enum import StrEnum
from typing import Any

from ispbench.domain.enums import (
    AccessTech,
    Direction,
    EventKind,
    Medium,
    Origin,
    Phase,
    ProbeKind,
    Profile,
    ResultStatus,
    RunStatus,
    ThroughputKind,
    Trigger,
    WifiStandard,
)
from ispbench.domain.models import (
    LatencySeries,
    RouteHop,
    RouteTrace,
    Run,
    RunBundle,
    RunEvent,
    RunPrivate,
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

    def find(self, query: str) -> builtins.list[Scenario]:
        """Scenarios matching an id, an id prefix or a title (case and accents as typed)."""
        exact = self.get(query)
        if exact is not None:
            return [exact]
        found = [s for s in self.list(include_archived=True) if s.id.startswith(query)]
        if found:
            return found
        lowered = query.casefold()
        same = [s for s in self.list(include_archived=True) if s.title.casefold() == lowered]
        if same:
            return same
        return [s for s in self.list(include_archived=True) if lowered in s.title.casefold()]

    def delete(self, scenario_id: str) -> int:
        """Remove a scenario and all its runs; returns how many runs went with it."""
        with transaction(self._conn):
            runs = self._conn.execute(
                "SELECT count(*) FROM run WHERE scenario_id = ?", (scenario_id,)
            ).fetchone()[0]
            self._conn.execute("DELETE FROM run WHERE scenario_id = ?", (scenario_id,))
            cursor = self._conn.execute("DELETE FROM scenario WHERE id = ?", (scenario_id,))
            if cursor.rowcount != 1:
                raise KeyError(scenario_id)
        return int(runs)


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
        self._conn.executemany(
            """INSERT INTO run_event (run_id, t_ms, kind, duration_ms, detail_json)
               VALUES (?, ?, ?, ?, ?)""",
            (
                (r.id, e.t_ms, str(e.kind), e.duration_ms,
                 json.dumps(e.detail, ensure_ascii=False, sort_keys=True))
                for e in bundle.events
            ),
        )  # fmt: skip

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
        cursor = self._conn.execute(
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
        if t.samples:
            test_id = cursor.lastrowid
            self._conn.executemany(
                "INSERT OR REPLACE INTO throughput_sample (test_id, t_ms, mbps) VALUES (?, ?, ?)",
                ((test_id, t_ms, mbps) for t_ms, mbps in t.samples),
            )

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

    def stats(self) -> dict[str, tuple[int, str | None]]:
        """Per scenario: how many runs and when the newest one started."""
        rows = self._conn.execute(
            "SELECT scenario_id, count(*), max(started_at) FROM run GROUP BY scenario_id"
        )
        return {str(r[0]): (int(r[1]), r[2]) for r in rows}

    def set_notes(self, run_id: str, title: str | None, notes: str) -> None:
        """Change what the person wrote about a run (the measured data never changes)."""
        clean = (title or "").strip() or None
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE run SET title = ?, notes = ? WHERE id = ?", (clean, notes.strip(), run_id)
            )
            if cursor.rowcount != 1:
                raise KeyError(run_id)

    def count(self, scenario_id: str | None = None) -> int:
        if scenario_id is None:
            row = self._conn.execute("SELECT count(*) FROM run").fetchone()
        else:
            row = self._conn.execute(
                "SELECT count(*) FROM run WHERE scenario_id = ?", (scenario_id,)
            ).fetchone()
        return int(row[0])

    # --- reading whole runs ---------------------------------------------------------------------

    def select(
        self,
        *,
        scenario_id: str | None = None,
        limit: int | None = None,
        newest_first: bool = True,
        since: str | None = None,
    ) -> list[Run]:
        """Runs, newest first; ``since`` is a UTC time in the stored format."""
        query = "SELECT * FROM run"
        params: list[Any] = []
        where = []
        if scenario_id is not None:
            where.append("scenario_id = ?")
            params.append(scenario_id)
        if since is not None:
            where.append("started_at >= ?")
            params.append(since)
        if where:
            query += " WHERE " + " AND ".join(where)
        query += (
            " ORDER BY started_at DESC, id DESC" if newest_first else " ORDER BY started_at, id"
        )
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        return [self._run_from_row(r) for r in self._conn.execute(query, params)]

    def find(self, prefix: str) -> list[Run]:
        """Runs whose id starts with ``prefix`` (the command line accepts short ids)."""
        rows = self._conn.execute(
            "SELECT * FROM run WHERE id LIKE ? ESCAPE '\\' ORDER BY started_at LIMIT 10",
            (prefix.replace("%", "\\%").replace("_", "\\_") + "%",),
        )
        return [self._run_from_row(r) for r in rows]

    def bundle(
        self, run_id: str, *, samples: bool = True, private: bool = False
    ) -> RunBundle | None:
        """A run with everything measured in it. ``samples=False`` skips the individual probes
        and throughput intervals (the summaries are enough for statistics and lists)."""
        run = self.get(run_id)
        if run is None:
            return None
        return RunBundle(
            run=run,
            private=self._private(run_id) if private else None,
            latency=tuple(self._series(run_id, samples=samples)),
            throughput=tuple(self._throughput(run_id, samples=samples)),
            routes=tuple(self._routes(run_id)),
            events=tuple(self._events(run_id)),
        )

    def bundles(self, run_ids: Iterable[str], *, samples: bool = False) -> list[RunBundle]:
        found = []
        for run_id in run_ids:
            bundle = self.bundle(run_id, samples=samples)
            if bundle is not None:
                found.append(bundle)
        return found

    def _private(self, run_id: str) -> RunPrivate | None:
        row = self._conn.execute(
            "SELECT ssid, bssid FROM run_private WHERE run_id = ?", (run_id,)
        ).fetchone()
        return None if row is None else RunPrivate(run_id=run_id, ssid=row[0], bssid=row[1])

    def _series(self, run_id: str, *, samples: bool) -> list[LatencySeries]:
        rows = self._conn.execute(
            "SELECT * FROM latency_series WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        found = []
        for row in rows:
            points: tuple[tuple[int, int | None], ...] = ()
            if samples:
                points = tuple(
                    (r[0], r[1])
                    for r in self._conn.execute(
                        "SELECT t_ms, rtt_us FROM latency_sample WHERE series_id = ? ORDER BY seq",
                        (row["id"],),
                    )
                )
            found.append(
                LatencySeries(
                    target_id=row["target_id"],
                    address=row["address"],
                    probe=ProbeKind(row["probe"]),
                    ip_version=row["ip_version"],
                    phase=Phase(row["phase"]),
                    sent=row["sent"],
                    received=row["received"],
                    loss_pct=row["loss_pct"],
                    rtt_min_ms=row["rtt_min_ms"],
                    rtt_p50_ms=row["rtt_p50_ms"],
                    rtt_p95_ms=row["rtt_p95_ms"],
                    rtt_p99_ms=row["rtt_p99_ms"],
                    rtt_max_ms=row["rtt_max_ms"],
                    rtt_mean_ms=row["rtt_mean_ms"],
                    rtt_stdev_ms=row["rtt_stdev_ms"],
                    jitter_ms=row["jitter_ms"],
                    max_loss_burst=row["max_loss_burst"],
                    flags=tuple(json.loads(row["flags"])),
                    samples=points,
                )
            )
        return found

    def _throughput(self, run_id: str, *, samples: bool) -> list[ThroughputTest]:
        rows = self._conn.execute(
            "SELECT * FROM throughput_test WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        found = []
        for row in rows:
            points: tuple[tuple[int, float], ...] = ()
            if samples:
                points = tuple(
                    (r[0], r[1])
                    for r in self._conn.execute(
                        "SELECT t_ms, mbps FROM throughput_sample WHERE test_id = ? ORDER BY t_ms",
                        (row["id"],),
                    )
                )
            found.append(
                ThroughputTest(
                    kind=ThroughputKind(row["kind"]),
                    provider=row["provider"],
                    direction=Direction(row["direction"]),
                    status=ResultStatus(row["status"]),
                    server_id=row["server_id"],
                    server_name=row["server_name"],
                    server_location=row["server_location"],
                    streams=row["streams"],
                    duration_s=row["duration_s"],
                    bytes=row["bytes"],
                    mbps_mean=row["mbps_mean"],
                    mbps_p50=row["mbps_p50"],
                    mbps_p90=row["mbps_p90"],
                    error=row["error"],
                    raw=None if row["raw_json"] is None else json.loads(row["raw_json"]),
                    samples=points,
                )
            )
        return found

    def _routes(self, run_id: str) -> list[RouteTrace]:
        traces = self._conn.execute(
            "SELECT * FROM route_trace WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()
        found = []
        for trace in traces:
            hops = tuple(
                RouteHop(
                    hop=h["hop"],
                    address=h["address"],
                    hostname=h["hostname"],
                    asn=h["asn"],
                    sent=h["sent"],
                    received=h["received"],
                    loss_pct=h["loss_pct"],
                    rtt_last_ms=h["rtt_last_ms"],
                    rtt_best_ms=h["rtt_best_ms"],
                    rtt_avg_ms=h["rtt_avg_ms"],
                    rtt_worst_ms=h["rtt_worst_ms"],
                    rtt_stdev_ms=h["rtt_stdev_ms"],
                )
                for h in self._conn.execute(
                    "SELECT * FROM route_hop WHERE trace_id = ? ORDER BY hop, id", (trace["id"],)
                )
            )
            found.append(
                RouteTrace(
                    target_id=trace["target_id"],
                    address=trace["address"],
                    phase=Phase(trace["phase"]),
                    tool=trace["tool"],
                    probes_per_hop=trace["probes_per_hop"],
                    reached=None if trace["reached"] is None else bool(trace["reached"]),
                    hops=hops,
                )
            )
        return found

    def _events(self, run_id: str) -> list[RunEvent]:
        rows = self._conn.execute(
            "SELECT * FROM run_event WHERE run_id = ? ORDER BY t_ms, id", (run_id,)
        )
        return [
            RunEvent(
                t_ms=r["t_ms"],
                kind=EventKind(r["kind"]),
                duration_ms=r["duration_ms"],
                detail=json.loads(r["detail_json"]),
            )
            for r in rows
        ]

    def delete(self, run_id: str) -> bool:
        with transaction(self._conn):
            cursor = self._conn.execute("DELETE FROM run WHERE id = ?", (run_id,))
        return cursor.rowcount == 1
