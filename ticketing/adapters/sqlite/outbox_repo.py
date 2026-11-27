"""发件箱：与业务同事务写入，投递幂等。"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime

from ticketing.shared.dto import DomainEvent, OutboxMessage
from ticketing.shared.timeutil import from_iso, to_iso


class SqliteOutboxRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def enqueue(self, event: DomainEvent) -> None:
        self._conn.execute(
            """
            INSERT INTO outbox_message
              (id, event_type, payload_json, created_at, published_at,
               attempts, last_error, next_attempt_at)
            VALUES (?, ?, ?, ?, NULL, 0, NULL, NULL)
            """,
            (
                uuid.uuid4().hex,
                event.event_type,
                json.dumps(event.payload, ensure_ascii=False, sort_keys=True),
                to_iso(event.occurred_at),
            ),
        )

    def fetch_pending(
        self, limit: int, now: datetime
    ) -> list[OutboxMessage]:
        rows = self._conn.execute(
            """
            SELECT * FROM outbox_message
             WHERE published_at IS NULL
               AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
             ORDER BY created_at, id
             LIMIT ?
            """,
            (to_iso(now), max(limit, 1)),
        ).fetchall()
        return [_to_message(row) for row in rows]

    def mark_published(self, outbox_id: str, now: datetime) -> None:
        self._conn.execute(
            "UPDATE outbox_message SET published_at = ? WHERE id = ?",
            (to_iso(now), outbox_id),
        )

    def mark_failed(self, outbox_id: str, error: str, next_at: datetime) -> None:
        self._conn.execute(
            """
            UPDATE outbox_message
               SET attempts = attempts + 1,
                   last_error = ?,
                   next_attempt_at = ?
             WHERE id = ?
            """,
            (error, to_iso(next_at), outbox_id),
        )


def _to_message(row: sqlite3.Row) -> OutboxMessage:
    return OutboxMessage(
        id=row["id"],
        event_type=row["event_type"],
        payload=json.loads(row["payload_json"]),
        created_at=from_iso(row["created_at"]),
        published_at=from_iso(row["published_at"]) if row["published_at"] else None,
        attempts=row["attempts"],
        last_error=row["last_error"],
        next_attempt_at=(
            from_iso(row["next_attempt_at"]) if row["next_attempt_at"] else None
        ),
    )
