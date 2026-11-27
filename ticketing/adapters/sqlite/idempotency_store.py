"""请求幂等记录：与业务同事务提交。"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ticketing.shared.dto import IdempotencyRecord
from ticketing.shared.errors import IdempotencyConflict, RequestInProgress
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import IdempotencyStatus, UserId


class SqliteIdempotencyStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(
        self, actor_id: UserId, scope: str, key: str
    ) -> IdempotencyRecord | None:
        row = self._conn.execute(
            """
            SELECT * FROM idempotency_record
             WHERE actor_id = ? AND scope = ? AND key = ?
            """,
            (str(actor_id), scope, key),
        ).fetchone()
        return _to_record(row) if row else None

    def put(self, record: IdempotencyRecord) -> None:
        cursor = self._conn.execute(
            """
            INSERT INTO idempotency_record
              (actor_id, scope, key, request_hash, status, result_json,
               created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(actor_id, scope, key) DO UPDATE SET
              request_hash = excluded.request_hash,
              status = excluded.status,
              result_json = NULL,
              updated_at = excluded.updated_at
            WHERE idempotency_record.status = 'failed'
            """,
            (
                str(record.actor_id),
                record.scope,
                record.key,
                record.request_hash,
                record.status.value,
                record.result_json,
                to_iso(record.created_at),
                to_iso(record.created_at),
            ),
        )
        if cursor.rowcount == 1:
            return
        existing = self.get(record.actor_id, record.scope, record.key)
        if existing is not None and existing.request_hash != record.request_hash:
            raise IdempotencyConflict("同一请求键对应不同请求")
        raise RequestInProgress("相同请求正在处理中")

    def mark_completed(
        self,
        actor_id: UserId,
        scope: str,
        key: str,
        result_json: str,
        now: datetime,
    ) -> None:
        self._conn.execute(
            """
            UPDATE idempotency_record
               SET status = ?, result_json = ?, updated_at = ?
             WHERE actor_id = ? AND scope = ? AND key = ?
            """,
            (
                IdempotencyStatus.COMPLETED.value,
                result_json,
                to_iso(now),
                str(actor_id),
                scope,
                key,
            ),
        )

    def mark_failed(
        self,
        actor_id: UserId,
        scope: str,
        key: str,
        message: str,
        now: datetime,
    ) -> None:
        self._conn.execute(
            """
            UPDATE idempotency_record
               SET status = ?, result_json = NULL, updated_at = ?
             WHERE actor_id = ? AND scope = ? AND key = ?
            """,
            (
                IdempotencyStatus.FAILED.value,
                to_iso(now),
                str(actor_id),
                scope,
                key,
            ),
        )


def _to_record(row: sqlite3.Row) -> IdempotencyRecord:
    return IdempotencyRecord(
        actor_id=UserId(row["actor_id"]),
        scope=row["scope"],
        key=row["key"],
        request_hash=row["request_hash"],
        status=IdempotencyStatus(row["status"]),
        result_json=row["result_json"],
        created_at=from_iso(row["created_at"]),
    )
