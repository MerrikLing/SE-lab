"""完整导出申请仓储。"""

from __future__ import annotations

import sqlite3

from ticketing.reporting.domain import ExportRequest
from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import EventId, ExportScope, ExportStatus, UserId


class SqliteExportRequestRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, request_id: str) -> ExportRequest | None:
        row = self._conn.execute(
            "SELECT * FROM export_request WHERE id = ?", (request_id,)
        ).fetchone()
        return _to_request(row) if row else None

    def add(self, request: ExportRequest) -> None:
        self._conn.execute(
            """
            INSERT INTO export_request
              (id, event_id, requester_id, purpose, scope, status,
               approved_by, created_at, decided_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request.id,
                str(request.event_id),
                str(request.requester_id),
                request.purpose,
                request.scope.value,
                request.status.value,
                str(request.approved_by) if request.approved_by else None,
                to_iso(request.created_at),
                to_iso(request.decided_at) if request.decided_at else None,
            ),
        )

    def save(self, request: ExportRequest) -> None:
        self._conn.execute(
            """
            UPDATE export_request
               SET status = ?, approved_by = ?, decided_at = ?
             WHERE id = ?
            """,
            (
                request.status.value,
                str(request.approved_by) if request.approved_by else None,
                to_iso(request.decided_at) if request.decided_at else None,
                request.id,
            ),
        )

    def find_approved(
        self, event_id: EventId, requester_id: UserId
    ) -> ExportRequest | None:
        row = self._conn.execute(
            """
            SELECT * FROM export_request
             WHERE event_id = ? AND requester_id = ? AND status = 'approved'
             ORDER BY decided_at DESC
             LIMIT 1
            """,
            (str(event_id), str(requester_id)),
        ).fetchone()
        return _to_request(row) if row else None

    def list_pending(self, page: PageRequest) -> Page[ExportRequest]:
        total = self._conn.execute(
            "SELECT COUNT(*) FROM export_request WHERE status = 'pending'"
        ).fetchone()[0]
        page_no = max(page.page, 1)
        size = max(page.size, 1)
        rows = self._conn.execute(
            """
            SELECT * FROM export_request WHERE status = 'pending'
             ORDER BY created_at
             LIMIT ? OFFSET ?
            """,
            (size, (page_no - 1) * size),
        ).fetchall()
        return Page(
            items=[_to_request(row) for row in rows],
            total=total,
            page=page_no,
            size=size,
        )


def _to_request(row: sqlite3.Row) -> ExportRequest:
    return ExportRequest(
        id=row["id"],
        event_id=EventId(row["event_id"]),
        requester_id=UserId(row["requester_id"]),
        purpose=row["purpose"],
        scope=ExportScope(row["scope"]),
        status=ExportStatus(row["status"]),
        approved_by=UserId(row["approved_by"]) if row["approved_by"] else None,
        created_at=from_iso(row["created_at"]),
        decided_at=from_iso(row["decided_at"]) if row["decided_at"] else None,
    )
