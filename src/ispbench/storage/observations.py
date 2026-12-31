"""What is known besides the runs: the outages the watch saw, for how long it looked, and the dates
the person marked."""

from __future__ import annotations

import builtins
import json
import sqlite3
from collections.abc import Iterable
from typing import Any

from ispbench.domain.enums import Medium, Place
from ispbench.domain.models import (
    Contact,
    Milestone,
    NetworkCheck,
    Outage,
    PortDrop,
    Session,
    WatchSpan,
)
from ispbench.storage.transactions import transaction


def _medium(value: str | None) -> Medium | None:
    return None if value is None else Medium(value)


class OutageRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    # --- the time watched -----------------------------------------------------------------------

    def save_span(self, span: WatchSpan) -> None:
        """Write a stretch, or how far it already goes."""
        with transaction(self._conn):
            self.insert_span(span)

    def insert_span(self, span: WatchSpan) -> bool:
        """``save_span`` inside the caller's transaction. Returns whether it was new or longer."""
        cursor = self._conn.execute(
            """INSERT INTO watch_span (id, scenario_id, started_at, ended_at, medium)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET ended_at = max(ended_at, excluded.ended_at)""",
            (
                span.id, span.scenario_id, span.started_at, span.ended_at,
                None if span.medium is None else str(span.medium),
            ),
        )  # fmt: skip
        return cursor.rowcount == 1

    def spans(self, scenario_id: str, since: str = "") -> list[WatchSpan]:
        """Those that reach ``since``, oldest first."""
        rows = self._conn.execute(
            """SELECT * FROM watch_span WHERE scenario_id = ? AND ended_at >= ?
               ORDER BY started_at, id""",
            (scenario_id, since),
        )
        return [
            WatchSpan(
                id=r["id"],
                scenario_id=r["scenario_id"],
                started_at=r["started_at"],
                ended_at=r["ended_at"],
                medium=_medium(r["medium"]),
            )
            for r in rows
        ]

    # --- the outages ----------------------------------------------------------------------------

    def save(self, outage: Outage) -> None:
        with transaction(self._conn):
            self.insert(outage)

    def insert(self, outage: Outage) -> None:
        """``save`` inside the caller's transaction: new, or with what is known now."""
        self._conn.execute(
            """INSERT INTO outage (id, scenario_id, started_at, ended_at, place, medium)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET
                   ended_at = coalesce(excluded.ended_at, ended_at), place = excluded.place""",
            (
                outage.id, outage.scenario_id, outage.started_at, outage.ended_at,
                str(outage.place), None if outage.medium is None else str(outage.medium),
            ),
        )  # fmt: skip

    def delete(self, outage_ids: Iterable[str]) -> None:
        with transaction(self._conn):
            self._conn.executemany("DELETE FROM outage WHERE id = ?", ((i,) for i in outage_ids))

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Outage:
        return Outage(
            id=row["id"],
            scenario_id=row["scenario_id"],
            started_at=row["started_at"],
            ended_at=row["ended_at"],
            place=Place(row["place"]),
            medium=_medium(row["medium"]),
        )

    def list(self, scenario_id: str, since: str = "") -> builtins.list[Outage]:
        """Newest first."""
        rows = self._conn.execute(
            """SELECT * FROM outage WHERE scenario_id = ? AND coalesce(ended_at, '9') >= ?
               ORDER BY started_at DESC, id DESC""",
            (scenario_id, since),
        )
        return [self._from_row(r) for r in rows]

    def still_down(self) -> builtins.list[Outage]:
        """Left without an end: going on now, or by a watch that was killed."""
        rows = self._conn.execute("SELECT * FROM outage WHERE ended_at IS NULL")
        return [self._from_row(r) for r in rows]


class PortRepository:
    """When the port of the cable went to a lower speed."""

    _COLUMNS = ("id", "scenario_id", "started_at", "ended_at", "before_mbps", "after_mbps")

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save(self, drop: PortDrop) -> None:
        with transaction(self._conn):
            self.insert(drop)

    def insert(self, drop: PortDrop) -> None:
        """``save`` inside the caller's transaction: new, or with what is known now."""
        self._conn.execute(
            """INSERT INTO port_drop (id, scenario_id, started_at, ended_at, before_mbps,
                                      after_mbps)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET ended_at = coalesce(excluded.ended_at, ended_at)""",
            tuple(getattr(drop, name) for name in self._COLUMNS),
        )

    def list(self, scenario_id: str, since: str = "") -> builtins.list[PortDrop]:
        """Newest first."""
        rows = self._conn.execute(
            """SELECT * FROM port_drop WHERE scenario_id = ? AND coalesce(ended_at, '9') >= ?
               ORDER BY started_at DESC, id DESC""",
            (scenario_id, since),
        )
        return [PortDrop(**dict(r)) for r in rows]

    def still_down(self) -> builtins.list[PortDrop]:
        rows = self._conn.execute("SELECT * FROM port_drop WHERE ended_at IS NULL")
        return [PortDrop(**dict(r)) for r in rows]

    def delete(self, drop_ids: Iterable[str]) -> None:
        with transaction(self._conn):
            self._conn.executemany("DELETE FROM port_drop WHERE id = ?", ((i,) for i in drop_ids))


class ContactRepository:
    _COLUMNS = ("id", "scenario_id", "at", "who", "channel", "protocol", "notes", "promised_for",
                "solved", "created_at", "updated_at")  # fmt: skip

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Contact:
        return Contact(**{**dict(row), "solved": bool(row["solved"])})

    def save(self, contact: Contact) -> None:
        with transaction(self._conn):
            self.insert(contact)

    def insert(self, contact: Contact) -> None:
        """``save`` inside the caller's transaction."""
        names = self._COLUMNS
        kept = ("id", "scenario_id", "created_at")
        changes = ", ".join(f"{n} = excluded.{n}" for n in names if n not in kept)
        self._conn.execute(
            f"INSERT INTO contact ({', '.join(names)}) VALUES ({', '.join('?' * len(names))}) "  # noqa: S608
            f"ON CONFLICT (id) DO UPDATE SET {changes}",
            tuple(int(v) if isinstance(v := getattr(contact, n), bool) else v for n in names),
        )

    def list(self, scenario_id: str | None = None) -> builtins.list[Contact]:
        """Of a scenario, or all of them. Newest first."""
        rows = self._conn.execute(
            "SELECT * FROM contact WHERE ?1 IS NULL OR scenario_id = ?1 ORDER BY at DESC, id DESC",
            (scenario_id,),
        )
        return [self._from_row(r) for r in rows]

    def delete(self, contact_id: str) -> bool:
        with transaction(self._conn):
            cursor = self._conn.execute("DELETE FROM contact WHERE id = ?", (contact_id,))
        return cursor.rowcount == 1


class MilestoneRepository:
    _COLUMNS = ("id", "scenario_id", "at", "title", "notes", "created_at", "updated_at")

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save(self, milestone: Milestone) -> None:
        with transaction(self._conn):
            self.insert(milestone)

    def insert(self, milestone: Milestone) -> None:
        """``save`` inside the caller's transaction."""
        self._conn.execute(
            """INSERT INTO milestone (id, scenario_id, at, title, notes, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET scenario_id = excluded.scenario_id,
                   at = excluded.at, title = excluded.title, notes = excluded.notes,
                   updated_at = excluded.updated_at""",
            tuple(getattr(milestone, name) for name in self._COLUMNS),
        )

    def get(self, milestone_id: str) -> Milestone | None:
        row = self._conn.execute("SELECT * FROM milestone WHERE id = ?", (milestone_id,)).fetchone()
        return None if row is None else Milestone(**dict(row))

    def list(self, scenario_id: str | None = None) -> builtins.list[Milestone]:
        """Of a scenario, with those of every scenario; or all of them. Newest first."""
        rows = self._conn.execute(
            """SELECT * FROM milestone
               WHERE ?1 IS NULL OR scenario_id IS NULL OR scenario_id = ?1
               ORDER BY at DESC, id DESC""",
            (scenario_id,),
        )
        return [Milestone(**dict(r)) for r in rows]

    def delete(self, milestone_id: str) -> bool:
        with transaction(self._conn):
            cursor = self._conn.execute("DELETE FROM milestone WHERE id = ?", (milestone_id,))
        return cursor.rowcount == 1


def _data(text: str) -> dict[str, Any]:
    found = json.loads(text)
    return found if isinstance(found, dict) else {}


class SessionRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save(self, session: Session) -> None:
        with transaction(self._conn):
            self.insert(session)

    def insert(self, session: Session) -> None:
        """``save`` inside the caller's transaction."""
        self._conn.execute(
            """INSERT INTO session (id, scenario_id, kind, title, started_at, ended_at, data_json,
                                    created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET title = excluded.title, ended_at = excluded.ended_at,
                   data_json = excluded.data_json""",
            (session.id, session.scenario_id, session.kind, session.title, session.started_at,
             session.ended_at, json.dumps(dict(session.data), separators=(",", ":")),
             session.created_at),
        )  # fmt: skip

    def list(
        self, scenario_id: str | None = None, limit: int | None = None
    ) -> builtins.list[Session]:
        """Of a scenario, or all of them, with something in them. Newest first."""
        rows = self._conn.execute(
            """SELECT * FROM session WHERE (?1 IS NULL OR scenario_id = ?1) AND data_json != '{}'
               ORDER BY started_at DESC, id DESC LIMIT ?2""",
            (scenario_id, -1 if limit is None else limit),
        )
        return [
            Session(id=r["id"], scenario_id=r["scenario_id"], kind=r["kind"], title=r["title"],
                    started_at=r["started_at"], ended_at=r["ended_at"], data=_data(r["data_json"]),
                    created_at=r["created_at"])
            for r in rows
        ]  # fmt: skip

    def going_on(self, since: str) -> bool:
        """Whether one started, or was written down, after ``since``: it writes every minute."""
        row = self._conn.execute(
            "SELECT 1 FROM session WHERE max(started_at, coalesce(ended_at, '')) > ? LIMIT 1",
            (since,),
        ).fetchone()
        return row is not None

    def delete(self, session_id: str) -> bool:
        with transaction(self._conn):
            cursor = self._conn.execute("DELETE FROM session WHERE id = ?", (session_id,))
        return cursor.rowcount == 1


class NetworkCheckRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def save(self, check: NetworkCheck) -> None:
        with transaction(self._conn):
            self.insert(check)

    def insert(self, check: NetworkCheck) -> None:
        """``save`` inside the caller's transaction."""
        self._conn.execute(
            """INSERT INTO network_check (id, scenario_id, at, data_json) VALUES (?, ?, ?, ?)
               ON CONFLICT (id) DO NOTHING""",
            (check.id, check.scenario_id, check.at,
             json.dumps(dict(check.data), ensure_ascii=False, separators=(",", ":"))),
        )  # fmt: skip

    def list(self, scenario_id: str | None = None) -> builtins.list[NetworkCheck]:
        """Of a scenario, or all of them. Newest first."""
        rows = self._conn.execute(
            """SELECT * FROM network_check WHERE ?1 IS NULL OR scenario_id = ?1
               ORDER BY at DESC, id DESC""",
            (scenario_id,),
        )
        return [
            NetworkCheck(id=r["id"], scenario_id=r["scenario_id"], at=r["at"],
                         data=_data(r["data_json"]))
            for r in rows
        ]  # fmt: skip
