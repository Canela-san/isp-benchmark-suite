"""Reading and writing domain objects. SQL stays here; the rest of the app sees dataclasses."""

from __future__ import annotations

import builtins
import json
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from enum import StrEnum
from typing import Any

from ispbench.calm import unhurried
from ispbench.domain.backdrop import Backdrop, Placing, read_placing
from ispbench.domain.clock import utc_now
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
from ispbench.domain.flags import PORT_BELOW
from ispbench.domain.floorplan import FloorPlan, from_drawing
from ispbench.domain.models import (
    Campaign,
    CampaignSkip,
    Computer,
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
from ispbench.storage import packing
from ispbench.storage.transactions import transaction
from ispbench.storage.whole_list import lines

BATCH = 400
"""Rows asked for at once: SQLite takes at least 999 parameters in one query."""
WHOLE_TABLE = 2000
"""Past this many, reading the whole table and keeping what matters is faster than asking."""


_SERIES_COLUMNS = (
    "id, run_id, target_id, address, probe, ip_version, phase, sent, received, loss_pct, "
    "rtt_min_ms, rtt_p50_ms, rtt_p95_ms, rtt_p99_ms, rtt_max_ms, rtt_mean_ms, rtt_stdev_ms, "
    "jitter_ms, max_loss_burst, flags"
)
_TEST_COLUMNS = (
    "id, run_id, kind, provider, direction, server_id, server_name, server_location, streams, "
    "duration_s, bytes, mbps_mean, mbps_p50, mbps_p90, status, error, raw_json"
)


def _ends(identifier: str, query: str) -> bool:
    """Whether ``query`` is the short form shown to people: the last characters, the random part."""
    compact = query.replace("-", "").lower()
    return len(compact) >= 4 and identifier.replace("-", "").endswith(compact)


def _json_list(values: Iterable[str]) -> str:
    return json.dumps(list(values), ensure_ascii=False)


class StoredContext(Mapping[str, Any]):
    """The context of a run, read from the database the first time someone looks into it. It is
    most of what a run weighs, and a list of a thousand runs looks into none of them."""

    __slots__ = ("_data", "_read")

    def __init__(self, read: Callable[[], str]) -> None:
        self._read = read
        self._data: dict[str, Any] | None = None

    def _all(self) -> dict[str, Any]:
        if self._data is None:
            self._data = json.loads(self._read())
        assert self._data is not None  # noqa: S101 - for the type checker
        return self._data

    def __getitem__(self, key: str) -> Any:
        return self._all()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._all())

    def __len__(self) -> int:
        return len(self._all())

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Mapping) and self._all() == dict(other)

    __hash__ = None  # type: ignore[assignment]

    def __repr__(self) -> str:
        return repr(self._all())


def _optional_enum[E: StrEnum](kind: type[E], value: str | None) -> E | None:
    return None if value is None else kind(value)


class ScenarioRepository:
    _COLUMNS = (
        "id", "title", "description", "isp_name", "isp_asn", "access_tech", "plan_down_mbps",
        "plan_up_mbps", "medium", "wifi_standard", "wifi_band_ghz", "router_label",
        "location_label", "device_label", "color", "tags", "origin", "archived", "created_at",
        "updated_at", "plan_id", "starred", "price_month", "price_setup", "contract_months",
        "needs_json",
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
            s.plan_id, int(s.starred), s.price_month, s.price_setup, s.contract_months,
            json.dumps(dict(s.needs)),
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
            plan_id=row["plan_id"],
            tags=tuple(json.loads(row["tags"])),
            origin=Origin(row["origin"]),
            archived=bool(row["archived"]),
            starred=bool(row["starred"]),
            price_month=row["price_month"],
            price_setup=row["price_setup"],
            contract_months=row["contract_months"],
            needs=tuple(
                (str(what), int(count)) for what, count in json.loads(row["needs_json"]).items()
            ),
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
        query += " ORDER BY starred DESC, created_at, id"
        return [self._from_row(r) for r in self._conn.execute(query)]

    def set_starred(self, scenario_id: str, starred: bool) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE scenario SET starred = ? WHERE id = ?", (int(starred), scenario_id)
            )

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


class FloorPlanRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _from_row(row: sqlite3.Row) -> FloorPlan:
        return from_drawing(
            row["id"], row["title"], row["drawing_json"], row["created_at"], row["updated_at"]
        )

    def list(self) -> list[FloorPlan]:
        rows = self._conn.execute("SELECT * FROM floor_plan ORDER BY updated_at DESC, id")
        return [self._from_row(r) for r in rows]

    def get(self, plan_id: str | None) -> FloorPlan | None:
        row = self._conn.execute("SELECT * FROM floor_plan WHERE id = ?", (plan_id,)).fetchone()
        return None if row is None else self._from_row(row)

    def save(self, plan: FloorPlan) -> None:
        """Add the plan, or change the one there is."""
        with transaction(self._conn):
            self.insert(plan)

    def insert(self, plan: FloorPlan) -> None:
        """Save inside a transaction the caller already opened."""
        self._conn.execute(
            """INSERT INTO floor_plan (id, title, drawing_json, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET title = excluded.title,
               drawing_json = excluded.drawing_json, updated_at = excluded.updated_at""",
            (plan.id, plan.title, plan.drawing(), plan.created_at, plan.updated_at),
        )

    def backdrops(self, plan_id: str) -> dict[str, Backdrop]:
        """The pictures under the floors of a plan."""
        rows = self._conn.execute("SELECT * FROM floor_plan_image WHERE plan_id = ?", (plan_id,))
        return {
            r["floor"]: Backdrop(plan_id, r["floor"], r["image"], read_placing(r["place_json"]))
            for r in rows
        }

    def set_backdrop(self, backdrop: Backdrop) -> None:
        with transaction(self._conn):
            self._conn.execute(
                """INSERT INTO floor_plan_image (plan_id, floor, image, place_json)
                   VALUES (?, ?, ?, ?) ON CONFLICT (plan_id, floor) DO UPDATE SET
                   image = excluded.image, place_json = excluded.place_json""",
                (backdrop.plan_id, backdrop.floor, backdrop.image, backdrop.place.text()),
            )

    def move_backdrop(self, plan_id: str, floor: str, place: Placing) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "UPDATE floor_plan_image SET place_json = ? WHERE plan_id = ? AND floor = ?",
                (place.text(), plan_id, floor),
            )

    def drop_backdrop(self, plan_id: str, floor: str) -> None:
        with transaction(self._conn):
            self._conn.execute(
                "DELETE FROM floor_plan_image WHERE plan_id = ? AND floor = ?", (plan_id, floor)
            )

    def delete(self, plan_id: str) -> None:
        """The scenarios that used it stay, without a plan; the runs keep their rooms."""
        with transaction(self._conn):
            self._conn.execute("DELETE FROM floor_plan WHERE id = ?", (plan_id,))


class CampaignRepository:
    _COLUMNS = (
        "id", "scenario_id", "title", "profile", "runs_per_day", "speed_tests_per_day",
        "starts_on", "days", "active", "created_at", "updated_at", "times", "every_link", "room",
        "changed_at",
    )  # fmt: skip

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _to_row(c: Campaign) -> tuple[Any, ...]:
        return (
            c.id, c.scenario_id, c.title, str(c.profile), len(c.times), c.speed_tests_per_day,
            c.starts_on, c.days, int(c.active), c.created_at, c.updated_at, _json_list(c.times),
            int(c.every_link), c.room, c.changed_at,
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
            every_link=bool(row["every_link"]),
            room=row["room"],
            changed_at=row["changed_at"],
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

    def speed_tests_since(self, since: str, provider: str) -> int:
        """How many scheduled speed tests a provider served from ``since`` on, thrown away or
        not: for the provider they all count."""
        return int(
            self._conn.execute(
                "SELECT count(*) FROM throughput_test t JOIN run r ON r.id = t.run_id "
                "WHERE r.trigger = 'scheduled' AND r.started_at >= ? AND t.provider = ? "
                "AND t.direction = 'download'",
                (since, provider),
            ).fetchone()[0]
        )

    def runs(self, campaign_id: str) -> builtins.list[tuple[str, str, RunStatus]]:
        """``(run id, start, status)`` of what the campaign measured, oldest first. Measured by
        two connections, a moment still counts once, by the first of them."""
        rows = self._conn.execute(
            """SELECT id, min(started_at), status FROM run WHERE campaign_id = ?
               GROUP BY coalesce(json_extract(context_json, '$.collection'), id) ORDER BY 2""",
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


class ComputerRepository:
    _COLUMNS = (
        "id", "name", "maker", "model", "form", "cpu", "cores", "memory_gb", "system",
        "created_at", "updated_at",
    )  # fmt: skip

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def list(self) -> list[Computer]:
        """The one that measured last comes first."""
        rows = self._conn.execute("SELECT * FROM computer ORDER BY updated_at DESC, id")
        return [self.from_row(r) for r in rows]

    def get(self, computer_id: str) -> Computer | None:
        row = self._conn.execute("SELECT * FROM computer WHERE id = ?", (computer_id,)).fetchone()
        return None if row is None else self.from_row(row)

    def save(self, computer: Computer) -> None:
        with transaction(self._conn):
            self.insert(computer)

    def insert(self, computer: Computer) -> None:
        """Add it or, when it is known, bring it up to date (more memory, a newer system) without
        losing the name the person gave. An older reading, from an imported file, changes nothing.
        Inside a transaction the caller already opened."""
        details = ", ".join(
            f"{c} = excluded.{c}" for c in self._COLUMNS if c not in ("id", "name", "created_at")
        )
        self._conn.execute(
            f"""INSERT INTO computer ({", ".join(self._COLUMNS)})
                VALUES ({", ".join("?" * len(self._COLUMNS))})
                ON CONFLICT (id) DO UPDATE SET {details}, name = coalesce(name, excluded.name)
                WHERE excluded.updated_at > updated_at""",  # noqa: S608 - fixed column names
            tuple(getattr(computer, c) for c in self._COLUMNS),
        )

    def rename(self, computer_id: str, name: str | None) -> None:
        with transaction(self._conn):
            cursor = self._conn.execute(
                "UPDATE computer SET name = ? WHERE id = ?",
                ((name or "").strip() or None, computer_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(computer_id)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Computer:
        return Computer(**{c: row[c] for c in cls._COLUMNS})


class RunRepository:
    _RUN_COLUMNS = (
        "id", "scenario_id", "campaign_id", "title", "notes", "profile", "trigger", "status",
        "started_at", "ended_at", "local_tz", "app_version", "method_version", "os", "iface_kind",
        "link_mbps", "wifi_standard", "wifi_freq_mhz", "wifi_channel", "wifi_width_mhz",
        "wifi_rssi_dbm", "wifi_tx_mbps", "wifi_rx_mbps", "isp_asn", "isp_name_seen",
        "background_mbps", "computer_id", "adapter_key", "adapter_name", "router_name",
        "ignored", "flags", "context_json", "room", "spot_x", "spot_y",
        "plan_id", "tags", "starred", "floor",
    )  # fmt: skip
    _LISTED_NAMES = tuple(c for c in _RUN_COLUMNS if c != "context_json")
    _LISTED = ", ".join(_LISTED_NAMES)
    _LINE = f"json_array({_LISTED})"
    """For lists: all a run says but its context, read when someone looks (``StoredContext``)."""
    _WHOLE = f"{_LISTED}, context_json"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._kept: dict[str, tuple[str, Run]] = {}
        self._lists: dict[str | None, tuple[str | None, list[Run]]] = {}
        """By scenario (``None``: all of them), the runs since a moment, newest first."""
        self._lists_at = (0, 0)

    def forget(self) -> None:
        self._kept.clear()
        self._lists.clear()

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
            r.isp_asn, r.isp_name_seen, r.background_mbps, r.computer_id, r.adapter_key,
            r.adapter_name, r.router_name, int(r.ignored), _json_list(r.flags),
            json.dumps(dict(r.context), ensure_ascii=False, sort_keys=True), r.room,
            *(r.spot or (None, None)), r.plan_id, _json_list(r.tags), int(r.starred), r.floor,
        )  # fmt: skip
        placeholders = ", ".join("?" * len(self._RUN_COLUMNS))
        execute = self._conn.execute
        if bundle.computer is not None:
            ComputerRepository(self._conn).insert(bundle.computer)
        execute(
            f"INSERT INTO run ({', '.join(self._RUN_COLUMNS)}) VALUES ({placeholders})",  # noqa: S608
            values,
        )
        if bundle.private is not None:
            execute(
                "INSERT INTO run_private (run_id, ssid, bssid, gateway_mac) VALUES (?, ?, ?, ?)",
                (r.id, bundle.private.ssid, bundle.private.bssid, bundle.private.gateway_mac),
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
        self._conn.execute(
            """INSERT INTO latency_series (run_id, target_id, address, probe, ip_version, phase,
                   sent, received, loss_pct, rtt_min_ms, rtt_p50_ms, rtt_p95_ms, rtt_p99_ms,
                   rtt_max_ms, rtt_mean_ms, rtt_stdev_ms, jitter_ms, max_loss_burst, flags, samples)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, s.target_id, s.address, str(s.probe), s.ip_version, str(s.phase), s.sent,
                s.received, s.loss_pct, s.rtt_min_ms, s.rtt_p50_ms, s.rtt_p95_ms, s.rtt_p99_ms,
                s.rtt_max_ms, s.rtt_mean_ms, s.rtt_stdev_ms, s.jitter_ms, s.max_loss_burst,
                _json_list(s.flags), packing.pack_probes(s.samples) if s.samples else None,
            ),
        )  # fmt: skip

    def _insert_throughput(self, run_id: str, t: ThroughputTest) -> None:
        raw = None if t.raw is None else json.dumps(t.raw, ensure_ascii=False, sort_keys=True)
        self._conn.execute(
            """INSERT INTO throughput_test (run_id, kind, provider, direction, server_id,
                   server_name, server_location, streams, duration_s, bytes, mbps_mean, mbps_p50,
                   mbps_p90, status, error, raw_json, samples)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id, str(t.kind), t.provider, str(t.direction), t.server_id, t.server_name,
                t.server_location, t.streams, t.duration_s, t.bytes, t.mbps_mean, t.mbps_p50,
                t.mbps_p90, str(t.status), t.error, raw,
                packing.pack_speeds(t.samples) if t.samples else None,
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

    def _context(self, run_id: str) -> StoredContext:
        def read() -> str:
            row = self._conn.execute(
                "SELECT context_json FROM run WHERE id = ?", (run_id,)
            ).fetchone()
            return "{}" if row is None else str(row[0])  # deleted for good meanwhile

        return StoredContext(read)

    def _run_from_row(self, row: sqlite3.Row | builtins.list[Any]) -> Run:
        """A row of ``_LISTED`` or ``_WHOLE``. By position: asking a row for 40 columns by name is
        most of the time a year of runs takes to load."""
        values = dict(zip(self._LISTED_NAMES, row, strict=False))
        x, y = values.pop("spot_x"), values.pop("spot_y")
        flags, medium, standard = values["flags"], values["iface_kind"], values["wifi_standard"]
        values["profile"] = Profile(values["profile"])
        values["trigger"] = Trigger(values["trigger"])
        values["status"] = RunStatus(values["status"])
        values["iface_kind"] = None if medium is None else Medium(medium)
        values["wifi_standard"] = None if standard is None else WifiStandard(standard)
        values["spot"] = None if x is None or y is None else (x, y)
        values["ignored"], values["starred"] = bool(values["ignored"]), bool(values["starred"])
        tags = values["tags"]
        values["tags"] = () if tags == "[]" else tuple(json.loads(tags))
        values["flags"] = () if flags == "[]" else tuple(json.loads(flags))
        if isinstance(row, sqlite3.Row) and "context_json" in row.keys():  # noqa: SIM118
            context = json.loads(row["context_json"])
        else:
            context = self._context(values["id"])
        return Run(**values, context=context)

    def get(self, run_id: str) -> Run | None:
        row = self._conn.execute(
            f"SELECT {self._WHOLE} FROM run WHERE id = ?",  # noqa: S608 - fixed column names
            (run_id,),
        ).fetchone()
        return None if row is None else self._run_from_row(row)

    def previous(self, run: Run) -> str | None:
        """The id of the run just before this one in the same scenario."""
        row = self._conn.execute(
            """SELECT id FROM run WHERE scenario_id = ? AND deleted_at IS NULL
               AND (started_at, id) < (?, ?) ORDER BY started_at DESC, id DESC LIMIT 1""",
            (run.scenario_id, run.started_at, run.id),
        ).fetchone()
        return None if row is None else str(row[0])

    def together(self, run: Run) -> builtins.list[str]:
        """The ids of the runs measured one after the other in the same test, one for each
        connection, this one included; empty when it was measured alone."""
        collection = run.context.get("collection")
        if not collection:
            return []
        rows = self._conn.execute(
            """SELECT id FROM run WHERE scenario_id = ? AND deleted_at IS NULL
               AND json_extract(context_json, '$.collection') = ? ORDER BY started_at, id""",
            (run.scenario_id, collection),
        )
        found = [str(r[0]) for r in rows]
        return found if len(found) > 1 else []

    def list_for_scenario(self, scenario_id: str) -> list[Run]:
        rows = self._conn.execute(
            f"""SELECT {self._LISTED} FROM run WHERE scenario_id = ? AND deleted_at IS NULL
                ORDER BY started_at, id""",  # noqa: S608 - fixed column names
            (scenario_id,),
        )
        return [self._run_from_row(r) for r in rows]

    def networks(self, scenario_id: str) -> set[str]:
        """Names of the Wi-Fi networks this scenario was measured on (never exported)."""
        rows = self._conn.execute(
            """SELECT DISTINCT p.ssid FROM run_private p JOIN run r ON r.id = p.run_id
               WHERE r.scenario_id = ? AND r.deleted_at IS NULL AND p.ssid IS NOT NULL""",
            (scenario_id,),
        )
        return {str(r[0]) for r in rows}

    def connections(
        self,
    ) -> builtins.list[tuple[str, Medium, WifiStandard | None, int | None]]:
        """``(scenario, medium, standard, frequency)``: what each scenario was measured through."""
        rows = self._conn.execute(
            """SELECT DISTINCT scenario_id, iface_kind, wifi_standard, wifi_freq_mhz FROM run
               WHERE deleted_at IS NULL AND iface_kind IS NOT NULL"""
        )
        return [(str(r[0]), Medium(r[1]), WifiStandard(r[2]) if r[2] else None, r[3]) for r in rows]

    def stats(self) -> dict[str, tuple[int, str | None]]:
        """Per scenario: how many runs and when the newest one started."""
        rows = self._conn.execute(
            """SELECT scenario_id, count(*), max(started_at) FROM run WHERE deleted_at IS NULL
               GROUP BY scenario_id"""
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

    def speed_bytes_since(self, since: str) -> int:
        """What the speed tests took from the internet from ``since`` on, thrown away or not.
        Between two computers of the house nothing leaves it."""
        row = self._conn.execute(
            "SELECT coalesce(sum(t.bytes), 0) FROM throughput_test t JOIN run r ON r.id = t.run_id "
            "WHERE r.started_at >= ? AND t.kind = 'internet'",
            (since,),
        ).fetchone()
        return int(row[0])

    def count(self, scenario_id: str | None = None) -> int:
        if scenario_id is None:
            row = self._conn.execute("SELECT count(*) FROM run WHERE deleted_at IS NULL").fetchone()
        else:
            row = self._conn.execute(
                "SELECT count(*) FROM run WHERE scenario_id = ? AND deleted_at IS NULL",
                (scenario_id,),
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
        ignored: bool = True,
        medium: Medium | None = None,
    ) -> list[Run]:
        """Runs, newest first; ``since`` is a UTC time in the stored format, ``skip`` the profiles
        to leave out. ``ignored=False`` also leaves out what the person set aside: averages,
        verdicts and comparisons ask for that. ``medium``: only by the cable, or by the Wi-Fi. What
        is in the trash never comes."""
        found = self._at_hand(scenario_id, since)
        if found is None and limit is None:
            found = self._read(scenario_id, since)
            self._lists[scenario_id] = (since, found)
        if found is None:
            return self._read(
                scenario_id, since, limit, newest_first=newest_first, skip=skip, ignored=ignored,
                medium=medium,
            )  # fmt: skip
        left_out = frozenset(skip)
        found = [
            r for r in (found if newest_first else reversed(found))
            if (since is None or r.started_at >= since)
            and (scenario_id is None or r.scenario_id == scenario_id)
            and (ignored or not r.ignored)
            and (medium is None or r.iface_kind is medium)
            and r.profile not in left_out
        ]  # fmt: skip
        return found if limit is None else found[:limit]

    def _at_hand(self, scenario_id: str | None, since: str | None) -> list[Run] | None:
        """A list read before, with these runs in it, while nobody wrote in the database: each
        screen asks for the same thousands of them, by one filter or another."""
        stamp = (
            int(self._conn.execute("PRAGMA data_version").fetchone()[0]),  # by other connections
            self._conn.total_changes,  # by this one
        )
        if stamp != self._lists_at:
            self._lists.clear()
            self._lists_at = stamp
        for key in (scenario_id, None):
            if key in self._lists:
                start, runs = self._lists[key]
                if start is None or (since is not None and since >= start):
                    return runs
        return None

    def _read(
        self,
        scenario_id: str | None,
        since: str | None,
        limit: int | None = None,
        *,
        newest_first: bool = True,
        skip: Sequence[Profile] = (),
        ignored: bool = True,
        medium: Medium | None = None,
    ) -> list[Run]:
        params: list[Any] = []
        where = ["deleted_at IS NULL"]
        if not ignored:
            where.append("ignored = 0")
        if scenario_id is not None:
            where.append("scenario_id = ?")
            params.append(scenario_id)
        if since is not None:
            where.append("started_at >= ?")
            params.append(since)
        if medium is not None:
            where.append("iface_kind = ?")
            params.append(str(medium))
        for profile in skip:
            where.append("profile <> ?")
            params.append(str(profile))
        query = "FROM run WHERE " + " AND ".join(where)
        query += (
            " ORDER BY started_at DESC, id DESC" if newest_first else " ORDER BY started_at, id"
        )
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        return [
            self._again(line) for line in unhurried(lines(self._conn, self._LINE, query, params))
        ]

    def _again(self, line: str) -> Run:
        """The run of a ``_LINE``, the same object as last time when nothing in it changed: every
        screen lists the same thousands of them again and again."""
        run_id = line[2 : line.index('"', 2)]  # ["the id",…
        kept = self._kept.get(run_id)
        if kept is not None and kept[0] == line:
            return kept[1]
        run = self._run_from_row(json.loads(line))
        self._kept[run_id] = (line, run)
        return run

    def newest(self, most: int) -> builtins.list[str]:
        """Only the ids: what there is to load a little at a time."""
        rows = self._conn.execute(
            "SELECT id FROM run WHERE deleted_at IS NULL ORDER BY started_at DESC, id DESC LIMIT ?",
            (most,),
        )
        return [str(r[0]) for r in rows]

    def listed(self, run_ids: Sequence[str]) -> builtins.list[Run]:
        """These runs as ``select`` gives them, in any order."""
        rest = f"FROM run WHERE id IN ({', '.join('?' * len(run_ids))}) ORDER BY rowid"
        return [self._again(line) for line in lines(self._conn, self._LINE, rest, run_ids)]

    def find(self, prefix: str) -> list[Run]:
        """Runs whose id starts with ``prefix`` (the command line accepts short ids)."""
        rows = self._conn.execute(
            f"""SELECT {self._WHOLE} FROM run WHERE id LIKE ? ESCAPE '\\' AND deleted_at IS NULL
                ORDER BY started_at LIMIT 10""",  # noqa: S608 - fixed column names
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
        self,
        run_ids: Iterable[str],
        *,
        samples: bool = False,
        routes: bool = True,
        speeds: bool = False,
    ) -> list[RunBundle]:
        """Several runs, in the order asked. One query per table for each batch: a query per run
        made the lists slower with every measurement kept. ``speeds``: with the samples of the
        speed tests, and not of the probes, which are a hundred times more."""
        ids = list(run_ids)
        found: list[RunBundle] = []
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            runs = {
                r["id"]: self._run_from_row(r) for r in self._in("run", "id", batch, self._WHOLE)
            }
            series = self._series(batch, samples=samples)
            tests = self._throughput(batch, samples=samples or speeds)
            traces = self._routes(batch) if routes else {}
            events = self._events(batch)
            computers = self._computers({r.computer_id for r in runs.values() if r.computer_id})
            found += [
                RunBundle(
                    run=runs[run_id],
                    latency=tuple(series.get(run_id, ())),
                    throughput=tuple(tests.get(run_id, ())),
                    routes=tuple(traces.get(run_id, ())),
                    events=tuple(events.get(run_id, ())),
                    computer=computers.get(runs[run_id].computer_id or ""),
                )
                for run_id in batch
                if run_id in runs
            ]
        return found

    def _computers(self, ids: set[str]) -> dict[str, Computer]:
        if not ids:
            return {}
        rows = self._in("computer", "id", sorted(ids))
        return {r["id"]: ComputerRepository.from_row(r) for r in rows}

    def _in(
        self,
        table: str,
        column: str,
        values: Sequence[object],
        what: str = "*",
        order: str = "rowid",
    ) -> sqlite3.Cursor:
        marks = ", ".join("?" * len(values))
        return self._conn.execute(
            f"SELECT {what} FROM {table} WHERE {column} IN ({marks}) ORDER BY {order}",  # noqa: S608
            tuple(values),
        )

    def _private(self, run_id: str) -> RunPrivate | None:
        return self.private([run_id]).get(run_id)

    def private(self, run_ids: Iterable[str]) -> dict[str, RunPrivate]:
        """What stays on this computer: the names of the networks, for the person's own eyes."""
        ids = list(run_ids)
        found = {}
        for start in range(0, len(ids), BATCH):
            for row in self._in("run_private", "run_id", ids[start : start + BATCH]):
                found[row["run_id"]] = RunPrivate(
                    run_id=row["run_id"],
                    ssid=row["ssid"],
                    bssid=row["bssid"],
                    gateway_mac=row["gateway_mac"],
                )
        return found

    def _series(self, run_ids: Sequence[str], *, samples: bool) -> dict[str, list[LatencySeries]]:
        what = _SERIES_COLUMNS + (", samples" if samples else "")
        rows = self._in("latency_series", "run_id", run_ids, what, "id").fetchall()
        points: dict[int, tuple[Any, ...]] = {}
        if samples:
            points = {
                r["id"]: packing.unpack_probes(r["samples"])
                for r in rows
                if r["samples"] is not None
            }
        found: dict[str, list[LatencySeries]] = defaultdict(list)
        for row in unhurried(rows):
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
        what = _TEST_COLUMNS + (", samples" if samples else "")
        rows = self._in("throughput_test", "run_id", run_ids, what, "id").fetchall()
        points: dict[int, tuple[Any, ...]] = {}
        if samples:
            points = {
                r["id"]: packing.unpack_speeds(r["samples"])
                for r in rows
                if r["samples"] is not None
            }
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

    def routes(self, run_ids: Sequence[str]) -> dict[str, list[RouteTrace]]:
        """The ways measured in these runs, without the rest of them."""
        found: dict[str, list[RouteTrace]] = {}
        for start in range(0, len(run_ids), BATCH):
            found |= self._routes(run_ids[start : start + BATCH])
        return found

    def _routes(self, run_ids: Sequence[str]) -> dict[str, list[RouteTrace]]:
        traces = self._in("route_trace", "run_id", run_ids, order="id").fetchall()
        hops: dict[int, list[RouteHop]] = defaultdict(list)
        ids = [trace["id"] for trace in traces]
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            for h in self._in("route_hop", "trace_id", batch, order="trace_id, hop, id"):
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
        for r in self._in("run_event", "run_id", run_ids, order="t_ms, id"):
            found[r["run_id"]].append(
                RunEvent(
                    t_ms=r["t_ms"],
                    kind=EventKind(r["kind"]),
                    duration_ms=r["duration_ms"],
                    detail=json.loads(r["detail_json"]),
                )
            )
        return found

    # --- ready-made summaries -------------------------------------------------------------------

    def summaries(self, run_ids: Iterable[str], formulas: int) -> dict[str, str]:
        """What ``run_summary`` has for the runs, only when made by these formulas."""
        ids = list(run_ids)
        found: dict[str, str] = {}
        line, rest = "run_id || char(9) || data_json", "FROM run_summary WHERE formulas = ?"
        if len(ids) > WHOLE_TABLE:
            wanted = set(ids)
            pairs = (text.split("\t", 1) for text in lines(self._conn, line, rest, (formulas,)))
            return {run_id: data for run_id, data in pairs if run_id in wanted}
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            these = f"{rest} AND run_id IN ({', '.join('?' * len(batch))})"
            for text in lines(self._conn, line, these, (formulas, *batch)):
                run_id, data = text.split("\t", 1)
                found[run_id] = data
        return found

    def without_summary(self, formulas: int, most: int) -> builtins.list[str]:
        """Up to ``most`` runs whose numbers are still to be computed, the newest first."""
        rows = self._conn.execute(
            """SELECT id FROM run WHERE deleted_at IS NULL AND NOT EXISTS
                   (SELECT 1 FROM run_summary s WHERE s.run_id = run.id AND s.formulas = ?)
               ORDER BY started_at DESC LIMIT ?""",
            (formulas, most),
        )
        return [r[0] for r in rows]

    def save_summaries(self, data: Mapping[str, str], formulas: int) -> None:
        with transaction(self._conn):
            self._conn.executemany(
                "INSERT OR REPLACE INTO run_summary (run_id, formulas, data_json) "
                "SELECT id, ?, ? FROM run WHERE id = ?",
                ((formulas, text, run_id) for run_id, text in data.items()),
            )

    # --- setting aside, moving and deleting --------------------------------------------------

    def _change(self, run_ids: Iterable[str], assignment: str, *values: Any) -> int:
        """The same change to several runs, all or none. Returns how many changed."""
        ids = list(run_ids)
        changed = 0
        with transaction(self._conn):
            for start in range(0, len(ids), BATCH):
                batch = ids[start : start + BATCH]
                marks = ", ".join("?" * len(batch))
                cursor = self._conn.execute(
                    f"UPDATE run SET {assignment} WHERE id IN ({marks})",  # noqa: S608
                    (*values, *batch),
                )
                changed += cursor.rowcount
        return changed

    def set_ignored(self, run_ids: Iterable[str], ignored: bool) -> int:
        """Leave runs out of every average and comparison, or bring them back."""
        return self._change(run_ids, "ignored = ?", int(ignored))

    def set_starred(self, run_ids: Iterable[str], starred: bool) -> int:
        return self._change(run_ids, "starred = ?", int(starred))

    def set_tags(self, tags: Mapping[str, Sequence[str]]) -> None:
        """Of several runs, all or none."""
        with transaction(self._conn):
            self._conn.executemany(
                "UPDATE run SET tags = ? WHERE id = ?",
                [(_json_list(found), run_id) for run_id, found in tags.items()],
            )

    def tags(self) -> builtins.list[str]:
        """Every tag in use, the most used first."""
        rows = self._conn.execute(
            """SELECT value FROM run, json_each(run.tags) WHERE deleted_at IS NULL
               AND run.tags <> '[]' GROUP BY value ORDER BY count(*) DESC, value"""
        )
        return [str(r[0]) for r in rows]

    def set_room(
        self,
        run_ids: Iterable[str],
        room: str | None,
        spot: tuple[float, float] | None = None,
        plan_id: str | None = None,
        floor: str | None = None,
    ) -> int:
        """Say where runs were made. Another room is another place: the spot goes, unless given."""
        x, y = spot or (None, None)
        what = "room = ?, spot_x = ?, spot_y = ?, plan_id = ?, floor = ?"
        there = (plan_id, floor) if spot else (None, None)
        return self._change(run_ids, what, room, x, y, *there)

    def spots(self, plan_id: str) -> dict[str, tuple[str | None, tuple[float, float]]]:
        """The floor and the place of every run made on a plan, the ones in the trash included:
        they may come back."""
        rest = "FROM run WHERE plan_id = ? AND spot_x IS NOT NULL"
        rows = map(json.loads, lines(self._conn, "json_array(id, floor, spot_x, spot_y)", rest,
                                     (plan_id,)))  # fmt: skip
        return {run_id: (floor, (x, y)) for run_id, floor, x, y in rows}

    def move_spots(self, places: Mapping[str, tuple[float, float]]) -> None:
        """The home was corrected, and what was measured in it goes along."""
        with transaction(self._conn):
            self._conn.executemany(
                "UPDATE run SET spot_x = ?, spot_y = ? WHERE id = ? AND spot_x IS NOT NULL",
                [(x, y, run_id) for run_id, (x, y) in places.items()],
            )
        for run_id in places:
            self._kept.pop(run_id, None)

    def last_room(self, scenario_id: str) -> str | None:
        """Where the last run of a scenario was made, when it was said."""
        row = self._conn.execute(
            """SELECT room FROM run WHERE scenario_id = ? AND deleted_at IS NULL
               ORDER BY started_at DESC, id DESC LIMIT 1""",
            (scenario_id,),
        ).fetchone()
        return None if row is None else row["room"]

    def rooms(self, scenario_id: str) -> builtins.list[str]:
        """The rooms where a scenario was measured, the last one first."""
        rows = self._conn.execute(
            """SELECT room FROM run WHERE scenario_id = ? AND room IS NOT NULL
               AND deleted_at IS NULL GROUP BY room ORDER BY max(started_at) DESC, room""",
            (scenario_id,),
        )
        return [str(r[0]) for r in rows]

    def move(self, flags_by_run: Mapping[str, Sequence[str]], scenario_id: str) -> None:
        """Put runs in another scenario, each with the marks it has there."""
        with transaction(self._conn):
            self._conn.executemany(
                "UPDATE run SET scenario_id = ?, flags = ? WHERE id = ?",
                ((scenario_id, _json_list(flags), run) for run, flags in flags_by_run.items()),
            )

    def best_port(self, scenario_id: str) -> float:
        """The fastest the port of the cable was in the runs of a scenario; 0 without any."""
        row = self._conn.execute(
            """SELECT max(link_mbps) FROM run WHERE scenario_id = ? AND iface_kind = 'ethernet'
               AND deleted_at IS NULL""",
            (scenario_id,),
        ).fetchone()
        return float(row[0] or 0.0)

    def mark_ports(self, scenario_id: str) -> int:
        """Mark the runs by the cable whose port was slower than it already was there, with the
        same card, or than both ends said they can do. Returns how many marks changed."""
        # The best of each card in one pass. Looking for it again at each run, as it was, took two
        # seconds with 3,000 of them, after every measurement.
        rest = """FROM (SELECT id, flags, link_mbps,
                max(link_mbps) OVER (PARTITION BY computer_id, adapter_key) AS best,
                coalesce(min(json_extract(context_json, '$.port_max_mbps'),
                             json_extract(context_json, '$.port_peer_mbps')), 0) AS able
            FROM run
            WHERE scenario_id = ? AND iface_kind = 'ethernet' AND link_mbps IS NOT NULL)"""
        line = "json_array(id, flags, link_mbps < max(best, able))"
        changed = []
        for text in unhurried(lines(self._conn, line, rest, (scenario_id,))):
            run_id, marks, below = json.loads(text)
            flags = json.loads(marks)
            if bool(below) != (PORT_BELOW in flags):
                others = [f for f in flags if f != PORT_BELOW]
                changed.append((_json_list([*others, PORT_BELOW] if below else others), run_id))
        if changed:
            self._conn.executemany("UPDATE run SET flags = ? WHERE id = ?", changed)
        return len(changed)

    def discard(self, run_ids: Iterable[str]) -> int:
        """To the trash: out of every list, and back with ``restore`` until ``purge``."""
        return self._change(run_ids, "deleted_at = coalesce(deleted_at, ?)", utc_now())

    def restore(self, run_ids: Iterable[str]) -> int:
        return self._change(run_ids, "deleted_at = NULL")

    def trash(self) -> list[tuple[Run, str]]:
        """What is in the trash and since when, the last thrown away first."""
        rows = self._conn.execute(
            f"""SELECT {self._LISTED}, deleted_at FROM run WHERE deleted_at IS NOT NULL
                ORDER BY deleted_at DESC, started_at DESC, id DESC"""  # noqa: S608
        )
        return [(self._run_from_row(r), r["deleted_at"]) for r in rows]

    def trash_count(self, scenario_id: str | None = None) -> int:
        row = self._conn.execute(
            """SELECT count(*) FROM run
               WHERE deleted_at IS NOT NULL AND (?1 IS NULL OR scenario_id = ?1)""",
            (scenario_id,),
        ).fetchone()
        return int(row[0])

    def purge(self, *, run_ids: Iterable[str] | None = None, before: str | None = None) -> int:
        """Delete for good, only from the trash: the given runs, or those there since ``before``
        (a UTC time), or everything."""
        with transaction(self._conn):
            if run_ids is not None:
                return sum(
                    self._conn.execute(
                        "DELETE FROM run WHERE id = ? AND deleted_at IS NOT NULL", (run_id,)
                    ).rowcount
                    for run_id in run_ids
                )
            return self._conn.execute(
                "DELETE FROM run WHERE deleted_at IS NOT NULL AND (?1 IS NULL OR deleted_at < ?1)",
                (before,),
            ).rowcount
