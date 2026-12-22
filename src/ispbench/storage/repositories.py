"""Reading and writing domain objects. SQL stays here; the rest of the app sees dataclasses."""

from __future__ import annotations

import builtins
import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import replace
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
    SkipReason,
    ThroughputKind,
    Trigger,
    WifiStandard,
)
from ispbench.domain.models import (
    Campaign,
    CampaignSkip,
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

BATCH = 400
"""Rows asked for at once: SQLite takes at least 999 parameters in one query."""


def _ids(rows: Iterable[sqlite3.Row]) -> list[int]:
    return [row["id"] for row in rows]


def _ends(identifier: str, query: str) -> bool:
    """Whether ``query`` is the short form shown to people: the last characters, the random part."""
    compact = query.replace("-", "").lower()
    return len(compact) >= 4 and identifier.replace("-", "").endswith(compact)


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
        found = [
            s
            for s in self.list(include_archived=True)
            if s.id.startswith(query) or _ends(s.id, query)
        ]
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


class CampaignRepository:
    _COLUMNS = (
        "id", "scenario_id", "title", "profile", "runs_per_day", "speed_tests_per_day",
        "starts_on", "days", "active", "created_at", "updated_at", "times",
    )  # fmt: skip

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _to_row(c: Campaign) -> tuple[Any, ...]:
        return (
            c.id, c.scenario_id, c.title, str(c.profile), len(c.times), c.speed_tests_per_day,
            c.starts_on, c.days, int(c.active), c.created_at, c.updated_at, _json_list(c.times),
        )  # fmt: skip

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Campaign:
        return Campaign(
            id=row["id"],
            scenario_id=row["scenario_id"],
            title=row["title"],
            profile=Profile(row["profile"]),
            times=tuple(json.loads(row["times"])),
            speed_tests_per_day=row["speed_tests_per_day"],
            starts_on=row["starts_on"],
            days=row["days"],
            active=bool(row["active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def add(self, campaign: Campaign) -> None:
        with transaction(self._conn):
            self.insert(campaign)

    def insert(self, campaign: Campaign) -> None:
        """Insert inside a transaction the caller already opened."""
        placeholders = ", ".join("?" * len(self._COLUMNS))
        self._conn.execute(
            f"INSERT INTO campaign ({', '.join(self._COLUMNS)}) VALUES ({placeholders})",  # noqa: S608
            self._to_row(campaign),
        )

    def update(self, campaign: Campaign) -> None:
        assignments = ", ".join(f"{c} = ?" for c in self._COLUMNS[1:])
        row = self._to_row(campaign)
        with transaction(self._conn):
            cursor = self._conn.execute(
                f"UPDATE campaign SET {assignments} WHERE id = ?",  # noqa: S608
                (*row[1:], row[0]),
            )
            if cursor.rowcount != 1:
                raise KeyError(campaign.id)

    def get(self, campaign_id: str) -> Campaign | None:
        row = self._conn.execute("SELECT * FROM campaign WHERE id = ?", (campaign_id,)).fetchone()
        return None if row is None else self._from_row(row)

    def list(self, *, scenario_id: str | None = None) -> list[Campaign]:
        """Newest first."""
        rows = self._conn.execute(
            """SELECT * FROM campaign WHERE ?1 IS NULL OR scenario_id = ?1
               ORDER BY created_at DESC, id DESC""",
            (scenario_id,),
        )
        return [self._from_row(r) for r in rows]

    def find(self, query: str) -> builtins.list[Campaign]:
        """Campaigns matching an id, an id prefix or a title."""
        everything = self.list()
        lowered = query.casefold()
        for matches in (
            [c for c in everything if c.id == query],
            [c for c in everything if c.id.startswith(query) or _ends(c.id, query)],
            [c for c in everything if c.title.casefold() == lowered],
            [c for c in everything if lowered in c.title.casefold()],
        ):
            if matches:
                return matches
        return []

    def delete(self, campaign_id: str) -> bool:
        """Forget the schedule; its runs stay in the scenario."""
        with transaction(self._conn):
            cursor = self._conn.execute("DELETE FROM campaign WHERE id = ?", (campaign_id,))
        return cursor.rowcount == 1

    def runs(self, campaign_id: str) -> builtins.list[tuple[str, str, RunStatus]]:
        """``(run id, start, status)`` of what the campaign measured, oldest first."""
        rows = self._conn.execute(
            "SELECT id, started_at, status FROM run WHERE campaign_id = ? ORDER BY started_at",
            (campaign_id,),
        )
        return [(r[0], r[1], RunStatus(r[2])) for r in rows]

    def add_skip(self, skip: CampaignSkip) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "INSERT INTO campaign_skip (campaign_id, at, reason) VALUES (?, ?, ?)",
                (skip.campaign_id, skip.at, str(skip.reason)),
            )

    def skips(self, campaign_id: str) -> builtins.list[CampaignSkip]:
        rows = self._conn.execute(
            "SELECT campaign_id, at, reason FROM campaign_skip WHERE campaign_id = ? ORDER BY at",
            (campaign_id,),
        )
        return [CampaignSkip(campaign_id=r[0], at=r[1], reason=SkipReason(r[2])) for r in rows]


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

    def networks(self, scenario_id: str) -> set[str]:
        """Names of the Wi-Fi networks this scenario was measured on (never exported)."""
        rows = self._conn.execute(
            """SELECT DISTINCT p.ssid FROM run_private p JOIN run r ON r.id = p.run_id
               WHERE r.scenario_id = ? AND p.ssid IS NOT NULL""",
            (scenario_id,),
        )
        return {str(r[0]) for r in rows}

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
        skip: Sequence[Profile] = (),
    ) -> list[Run]:
        """Runs, newest first; ``since`` is a UTC time in the stored format, ``skip`` the profiles
        to leave out."""
        query = "SELECT * FROM run"
        params: list[Any] = []
        where = []
        if scenario_id is not None:
            where.append("scenario_id = ?")
            params.append(scenario_id)
        if since is not None:
            where.append("started_at >= ?")
            params.append(since)
        for profile in skip:
            where.append("profile <> ?")
            params.append(str(profile))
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
        found = self.bundles([run_id], samples=samples)
        if not found:
            return None
        return replace(found[0], private=self._private(run_id)) if private else found[0]

    def bundles(
        self, run_ids: Iterable[str], *, samples: bool = False, routes: bool = True
    ) -> list[RunBundle]:
        """Several runs, in the order asked. One query per table for each batch: a query per run
        made the lists slower with every measurement kept."""
        ids = list(run_ids)
        found: list[RunBundle] = []
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            runs = {r["id"]: self._run_from_row(r) for r in self._in("run", "id", batch)}
            series = self._series(batch, samples=samples)
            tests = self._throughput(batch, samples=samples)
            traces = self._routes(batch) if routes else {}
            events = self._events(batch)
            found += [
                RunBundle(
                    run=runs[run_id],
                    latency=tuple(series.get(run_id, ())),
                    throughput=tuple(tests.get(run_id, ())),
                    routes=tuple(traces.get(run_id, ())),
                    events=tuple(events.get(run_id, ())),
                )
                for run_id in batch
                if run_id in runs
            ]
        return found

    def _in(
        self, table: str, column: str, values: Sequence[object], order: str = "rowid"
    ) -> sqlite3.Cursor:
        marks = ", ".join("?" * len(values))
        return self._conn.execute(
            f"SELECT * FROM {table} WHERE {column} IN ({marks}) ORDER BY {order}",  # noqa: S608
            tuple(values),
        )

    def _points(
        self, table: str, owner: str, ids: Sequence[int], columns: str, order: str
    ) -> dict[int, tuple[Any, ...]]:
        """``(owner id) -> ((x, y), ...)`` for the two sample tables."""
        found: dict[int, list[tuple[Any, Any]]] = defaultdict(list)
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            marks = ", ".join("?" * len(batch))
            for row in self._conn.execute(
                f"SELECT {owner}, {columns} FROM {table} WHERE {owner} IN ({marks}) "  # noqa: S608
                f"ORDER BY {owner}, {order}",
                tuple(batch),
            ):
                found[row[0]].append((row[1], row[2]))
        return {key: tuple(points) for key, points in found.items()}

    def _private(self, run_id: str) -> RunPrivate | None:
        row = self._conn.execute(
            "SELECT ssid, bssid FROM run_private WHERE run_id = ?", (run_id,)
        ).fetchone()
        return None if row is None else RunPrivate(run_id=run_id, ssid=row[0], bssid=row[1])

    def _series(self, run_ids: Sequence[str], *, samples: bool) -> dict[str, list[LatencySeries]]:
        rows = self._in("latency_series", "run_id", run_ids, "id").fetchall()
        points = (
            self._points(
                "latency_sample", "series_id", [r["id"] for r in rows], "t_ms, rtt_us", "seq"
            )
            if samples
            else {}
        )
        found: dict[str, list[LatencySeries]] = defaultdict(list)
        for row in rows:
            found[row["run_id"]].append(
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
                    samples=points.get(row["id"], ()),
                )
            )
        return found

    def _throughput(
        self, run_ids: Sequence[str], *, samples: bool
    ) -> dict[str, list[ThroughputTest]]:
        rows = self._in("throughput_test", "run_id", run_ids, "id").fetchall()
        points = (
            self._points(
                "throughput_sample", "test_id", [r["id"] for r in rows], "t_ms, mbps", "t_ms"
            )
            if samples
            else {}
        )
        found: dict[str, list[ThroughputTest]] = defaultdict(list)
        for row in rows:
            found[row["run_id"]].append(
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
                    samples=points.get(row["id"], ()),
                )
            )
        return found

    def _routes(self, run_ids: Sequence[str]) -> dict[str, list[RouteTrace]]:
        traces = self._in("route_trace", "run_id", run_ids, "id").fetchall()
        hops: dict[int, list[RouteHop]] = defaultdict(list)
        ids = [trace["id"] for trace in traces]
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            for h in self._in("route_hop", "trace_id", batch, "trace_id, hop, id"):
                hops[h["trace_id"]].append(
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
                )
        found: dict[str, list[RouteTrace]] = defaultdict(list)
        for trace in traces:
            found[trace["run_id"]].append(
                RouteTrace(
                    target_id=trace["target_id"],
                    address=trace["address"],
                    phase=Phase(trace["phase"]),
                    tool=trace["tool"],
                    probes_per_hop=trace["probes_per_hop"],
                    reached=None if trace["reached"] is None else bool(trace["reached"]),
                    hops=tuple(hops.get(trace["id"], ())),
                )
            )
        return found

    def _events(self, run_ids: Sequence[str]) -> dict[str, list[RunEvent]]:
        found: dict[str, list[RunEvent]] = defaultdict(list)
        for r in self._in("run_event", "run_id", run_ids, "t_ms, id"):
            found[r["run_id"]].append(
                RunEvent(
                    t_ms=r["t_ms"],
                    kind=EventKind(r["kind"]),
                    duration_ms=r["duration_ms"],
                    detail=json.loads(r["detail_json"]),
                )
            )
        return found

    def delete(self, run_id: str) -> bool:
        with transaction(self._conn):
            cursor = self._conn.execute("DELETE FROM run WHERE id = ?", (run_id,))
        return cursor.rowcount == 1
