"""评价、举报、收藏仓储。"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

from ticketing.social.domain import Evaluation, Favorite, Report
from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.errors import ConflictError
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    ReportStatus,
    UserId,
)


class SqliteEngagementRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add_evaluation(self, evaluation: Evaluation) -> None:
        try:
            self._conn.execute(
                """
                INSERT INTO evaluation
                  (id, event_id, session_id, participant_id, rating,
                   content, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evaluation.id,
                    str(evaluation.event_id),
                    str(evaluation.session_id),
                    str(evaluation.participant_id),
                    evaluation.rating,
                    evaluation.content,
                    to_iso(evaluation.created_at),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("同一场次只能评价一次") from exc

    def get_evaluation(
        self, session_id: EventSessionId, participant_id: UserId
    ) -> Evaluation | None:
        row = self._conn.execute(
            """
            SELECT * FROM evaluation
             WHERE session_id = ? AND participant_id = ?
            """,
            (str(session_id), str(participant_id)),
        ).fetchone()
        return _to_evaluation(row) if row else None

    def average_rating(self, event_id: EventId) -> Decimal:
        value = self._conn.execute(
            "SELECT AVG(rating) FROM evaluation WHERE event_id = ?",
            (str(event_id),),
        ).fetchone()[0]
        if value is None:
            return Decimal("0")
        return Decimal(str(value)).quantize(Decimal("0.01"))

    def add_report(self, report: Report) -> None:
        self._conn.execute(
            """
            INSERT INTO report
              (id, event_id, reporter_id, reason, status, handled_by,
               result_note, created_at, handled_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.id,
                str(report.event_id),
                str(report.reporter_id),
                report.reason,
                report.status.value,
                str(report.handled_by) if report.handled_by else None,
                report.result_note,
                to_iso(report.created_at),
                to_iso(report.handled_at) if report.handled_at else None,
            ),
        )

    def get_report(self, report_id: str) -> Report | None:
        row = self._conn.execute(
            "SELECT * FROM report WHERE id = ?", (report_id,)
        ).fetchone()
        return _to_report(row) if row else None

    def save_report(self, report: Report) -> None:
        self._conn.execute(
            """
            UPDATE report
               SET status = ?, handled_by = ?, result_note = ?, handled_at = ?
             WHERE id = ?
            """,
            (
                report.status.value,
                str(report.handled_by) if report.handled_by else None,
                report.result_note,
                to_iso(report.handled_at) if report.handled_at else None,
                report.id,
            ),
        )

    def list_reports_by_reporter(self, reporter_id: UserId) -> list[Report]:
        rows = self._conn.execute(
            """
            SELECT * FROM report WHERE reporter_id = ?
             ORDER BY created_at DESC
            """,
            (str(reporter_id),),
        ).fetchall()
        return [_to_report(row) for row in rows]

    def list_pending_reports(self, page: PageRequest) -> Page[Report]:
        total = self._conn.execute(
            "SELECT COUNT(*) FROM report WHERE status = 'pending'"
        ).fetchone()[0]
        page_no = max(page.page, 1)
        size = max(page.size, 1)
        rows = self._conn.execute(
            """
            SELECT * FROM report WHERE status = 'pending'
             ORDER BY created_at
             LIMIT ? OFFSET ?
            """,
            (size, (page_no - 1) * size),
        ).fetchall()
        return Page(
            items=[_to_report(row) for row in rows],
            total=total,
            page=page_no,
            size=size,
        )

    def add_favorite(self, favorite: Favorite) -> None:
        self._conn.execute(
            """
            INSERT INTO favorite (user_id, event_id, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, event_id) DO NOTHING
            """,
            (
                str(favorite.user_id),
                str(favorite.event_id),
                to_iso(favorite.created_at),
            ),
        )

    def remove_favorite(self, user_id: UserId, event_id: EventId) -> None:
        self._conn.execute(
            "DELETE FROM favorite WHERE user_id = ? AND event_id = ?",
            (str(user_id), str(event_id)),
        )

    def is_favorite(self, user_id: UserId, event_id: EventId) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM favorite WHERE user_id = ? AND event_id = ?",
            (str(user_id), str(event_id)),
        ).fetchone()
        return row is not None


def _to_evaluation(row: sqlite3.Row) -> Evaluation:
    return Evaluation(
        id=row["id"],
        event_id=EventId(row["event_id"]),
        session_id=EventSessionId(row["session_id"]),
        participant_id=UserId(row["participant_id"]),
        rating=row["rating"],
        content=row["content"],
        created_at=from_iso(row["created_at"]),
    )


def _to_report(row: sqlite3.Row) -> Report:
    return Report(
        id=row["id"],
        event_id=EventId(row["event_id"]),
        reporter_id=UserId(row["reporter_id"]),
        reason=row["reason"],
        status=ReportStatus(row["status"]),
        handled_by=UserId(row["handled_by"]) if row["handled_by"] else None,
        result_note=row["result_note"],
        created_at=from_iso(row["created_at"]),
        handled_at=from_iso(row["handled_at"]) if row["handled_at"] else None,
    )
