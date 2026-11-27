"""站内消息仓储：dedupe_key 唯一。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from ticketing.notification.domain import NotificationMessage
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import EventId, NotificationType, UserId


class SqliteNotificationRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add_message(self, message: NotificationMessage) -> None:
        self._conn.execute(
            """
            INSERT INTO notification_message
              (id, user_id, type, event_id, payload_json, created_at,
               read_at, dedupe_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, type, dedupe_key) DO NOTHING
            """,
            (
                message.id,
                str(message.user_id),
                message.type.value,
                str(message.event_id) if message.event_id else None,
                json.dumps(message.payload, ensure_ascii=False, sort_keys=True),
                to_iso(message.created_at),
                to_iso(message.read_at) if message.read_at else None,
                message.dedupe_key,
            ),
        )

    def list_messages(self, user_id: UserId) -> list[NotificationMessage]:
        rows = self._conn.execute(
            """
            SELECT * FROM notification_message
             WHERE user_id = ?
             ORDER BY created_at DESC, id
            """,
            (str(user_id),),
        ).fetchall()
        return [_to_message(row) for row in rows]

    def mark_read(
        self, message_id: str, user_id: UserId, now: datetime
    ) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM notification_message WHERE id = ? AND user_id = ?",
            (message_id, str(user_id)),
        ).fetchone()
        if row is None:
            return False
        self._conn.execute(
            """
            UPDATE notification_message SET read_at = ?
             WHERE id = ? AND read_at IS NULL
            """,
            (to_iso(now), message_id),
        )
        return True

    def exists_dedupe(
        self, user_id: UserId, type_: NotificationType, dedupe_key: str
    ) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM notification_message
             WHERE user_id = ? AND type = ? AND dedupe_key = ?
            """,
            (str(user_id), type_.value, dedupe_key),
        ).fetchone()
        return row is not None


def _to_message(row: sqlite3.Row) -> NotificationMessage:
    return NotificationMessage(
        id=row["id"],
        user_id=UserId(row["user_id"]),
        type=NotificationType(row["type"]),
        event_id=EventId(row["event_id"]) if row["event_id"] else None,
        payload=json.loads(row["payload_json"]),
        created_at=from_iso(row["created_at"]),
        read_at=from_iso(row["read_at"]) if row["read_at"] else None,
        dedupe_key=row["dedupe_key"],
    )
