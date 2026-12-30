"""What the person arranged to look at the data: the panels they built and the filters they gave a
name. Kept as text; ``ispbench.explore`` knows what it says."""

from __future__ import annotations

import builtins
import json
import sqlite3
from typing import Any

from ispbench.domain.clock import utc_now
from ispbench.domain.models import Arranged
from ispbench.storage.transactions import transaction


class ArrangedRepository:
    """Named pieces of JSON in one table: ``board`` or ``saved_filter``."""

    def __init__(self, conn: sqlite3.Connection, table: str) -> None:
        if table not in ("board", "saved_filter"):
            raise ValueError(table)
        self._conn = conn
        self._table = table
        self._order = "position, created_at, id" if table == "board" else "name, id"

    @staticmethod
    def _from_row(row: sqlite3.Row) -> Arranged:
        data: Any = json.loads(row["data_json"])
        return Arranged(
            id=row["id"],
            name=row["name"],
            data=data if isinstance(data, dict) else {},
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list(self) -> builtins.list[Arranged]:
        rows = self._conn.execute(f"SELECT * FROM {self._table} ORDER BY {self._order}")  # noqa: S608
        return [self._from_row(r) for r in rows]

    def get(self, item_id: str) -> Arranged | None:
        row = self._conn.execute(
            f"SELECT * FROM {self._table} WHERE id = ?",  # noqa: S608
            (item_id,),
        ).fetchone()
        return None if row is None else self._from_row(row)

    def save(self, item: Arranged) -> None:
        """New, at the end of the list, or in the place of the one with the same id."""
        with transaction(self._conn):
            self._conn.execute(
                f"""INSERT INTO {self._table} (id, name, data_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (id) DO UPDATE SET name = excluded.name,
                        data_json = excluded.data_json, updated_at = excluded.updated_at""",  # noqa: S608
                (
                    item.id, item.name.strip(), json.dumps(dict(item.data), ensure_ascii=False),
                    item.created_at, item.updated_at,
                ),
            )  # fmt: skip
            if self._table == "board":
                self._conn.execute(
                    "UPDATE board SET position = (SELECT 1 + max(position) FROM board) "
                    "WHERE id = ? AND position = 0",
                    (item.id,),
                )

    def delete(self, item_id: str) -> bool:
        with transaction(self._conn):
            cursor = self._conn.execute(
                f"DELETE FROM {self._table} WHERE id = ?",  # noqa: S608
                (item_id,),
            )
        return cursor.rowcount == 1

    def arrange(self, ids: builtins.list[str]) -> None:
        """Put the panels in this order."""
        with transaction(self._conn):
            self._conn.executemany(
                "UPDATE board SET position = ?, updated_at = ? WHERE id = ?",
                ((place, utc_now(), item_id) for place, item_id in enumerate(ids, start=1)),
            )


__all__ = ["ArrangedRepository"]
