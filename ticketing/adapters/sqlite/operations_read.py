"""定时任务与通知所需的只读查询。"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ticketing.shared.dto import SaleWindow
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import EventId, EventSessionId, UserId


class SqliteOperationsReadPort:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def sessions_to_settle(self, now: datetime) -> list[EventSessionId]:
        rows = self._conn.execute(
            """
            SELECT id FROM event_session
             WHERE settled_at IS NULL AND end_at <= ?
            """,
            (to_iso(now),),
        ).fetchall()
        return [EventSessionId(row["id"]) for row in rows]

    def events_to_close(self, now: datetime) -> list[EventId]:
        rows = self._conn.execute(
            """
            SELECT e.id FROM event e
             WHERE e.status = 'published'
               AND EXISTS (
                 SELECT 1 FROM event_session s WHERE s.event_id = e.id
               )
               AND NOT EXISTS (
                 SELECT 1 FROM event_session s
                  WHERE s.event_id = e.id AND s.end_at > ?
               )
            """,
            (to_iso(now),),
        ).fetchall()
        return [EventId(row["id"]) for row in rows]

    def events_entering_sale(
        self, now: datetime, until: datetime
    ) -> list[SaleWindow]:
        rows = self._conn.execute(
            """
            SELECT id, sale_start_at, title FROM event
             WHERE status = 'published' AND visibility = 'listed'
               AND sale_start_at > ? AND sale_start_at <= ?
            """,
            (to_iso(now), to_iso(until)),
        ).fetchall()
        return [
            SaleWindow(
                event_id=EventId(row["id"]),
                sale_start_at=from_iso(row["sale_start_at"]),
                event_title=row["title"],
            )
            for row in rows
        ]

    def favorited_user_ids(self, event_id: EventId) -> list[UserId]:
        if not self._table_exists("favorite"):
            return []
        rows = self._conn.execute(
            "SELECT user_id FROM favorite WHERE event_id = ?", (str(event_id),)
        ).fetchall()
        return [UserId(row["user_id"]) for row in rows]

    def event_affected_user_ids(self, event_id: EventId) -> list[UserId]:
        rows = self._conn.execute(
            "SELECT DISTINCT participant_id FROM registration WHERE event_id = ?",
            (str(event_id),),
        ).fetchall()
        return [UserId(row["participant_id"]) for row in rows]

    def assigned_sessions(self, inspector_id: UserId) -> list[EventSessionId]:
        rows = self._conn.execute(
            """
            SELECT session_id FROM session_assignment
             WHERE inspector_id = ? AND revoked_at IS NULL
            """,
            (str(inspector_id),),
        ).fetchall()
        return [EventSessionId(row["session_id"]) for row in rows]

    def _table_exists(self, name: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone()
        return row is not None
