"""组织者申请、黑名单与检票授权仓储。"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ticketing.identity.domain import BlacklistEntry, OrganizerApplication, SessionAssignment
from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import ApplicationStatus, EventSessionId, UserId


class SqliteAccessRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_application(self, app_id: str) -> OrganizerApplication | None:
        row = self._conn.execute(
            "SELECT * FROM organizer_application WHERE id = ?", (app_id,)
        ).fetchone()
        return _to_application(row) if row else None

    def list_pending_applications(
        self, page: PageRequest
    ) -> Page[OrganizerApplication]:
        total = self._conn.execute(
            "SELECT COUNT(*) FROM organizer_application WHERE status = ?",
            (ApplicationStatus.SUBMITTED.value,),
        ).fetchone()[0]
        page_no, size = _paging(page)
        rows = self._conn.execute(
            """
            SELECT * FROM organizer_application
             WHERE status = ?
             ORDER BY submitted_at
             LIMIT ? OFFSET ?
            """,
            (ApplicationStatus.SUBMITTED.value, size, (page_no - 1) * size),
        ).fetchall()
        return Page(
            items=[_to_application(row) for row in rows],
            total=total,
            page=page_no,
            size=size,
        )

    def add_application(self, app: OrganizerApplication) -> None:
        self._conn.execute(
            """
            INSERT INTO organizer_application
              (id, applicant_id, reason, status, submitted_at,
               reviewed_by, review_note, reviewed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                app.id,
                str(app.applicant_id),
                app.reason,
                app.status.value,
                to_iso(app.submitted_at),
                str(app.reviewed_by) if app.reviewed_by else None,
                app.review_note,
                to_iso(app.reviewed_at) if app.reviewed_at else None,
            ),
        )

    def save_application(self, app: OrganizerApplication) -> None:
        self._conn.execute(
            """
            UPDATE organizer_application
               SET status = ?, reviewed_by = ?, review_note = ?, reviewed_at = ?
             WHERE id = ?
            """,
            (
                app.status.value,
                str(app.reviewed_by) if app.reviewed_by else None,
                app.review_note,
                to_iso(app.reviewed_at) if app.reviewed_at else None,
                app.id,
            ),
        )

    def is_blacklisted(self, organizer_id: UserId, participant_id: UserId) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM blacklist_entry WHERE organizer_id = ? AND participant_id = ?",
            (str(organizer_id), str(participant_id)),
        ).fetchone()
        return row is not None

    def add_blacklist(self, entry: BlacklistEntry) -> None:
        self._conn.execute(
            """
            INSERT INTO blacklist_entry (organizer_id, participant_id, reason, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(organizer_id, participant_id) DO UPDATE SET
              reason = excluded.reason, created_at = excluded.created_at
            """,
            (
                str(entry.organizer_id),
                str(entry.participant_id),
                entry.reason,
                to_iso(entry.created_at),
            ),
        )

    def remove_blacklist(self, organizer_id: UserId, participant_id: UserId) -> None:
        self._conn.execute(
            "DELETE FROM blacklist_entry WHERE organizer_id = ? AND participant_id = ?",
            (str(organizer_id), str(participant_id)),
        )

    def is_assigned(self, session_id: EventSessionId, inspector_id: UserId) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM session_assignment
             WHERE session_id = ? AND inspector_id = ? AND revoked_at IS NULL
            """,
            (str(session_id), str(inspector_id)),
        ).fetchone()
        return row is not None

    def assign_inspector(
        self,
        session_id: EventSessionId,
        inspector_id: UserId,
        assigned_by: UserId,
        now: datetime,
    ) -> None:
        self.add_assignment(
            SessionAssignment(
                session_id=session_id,
                inspector_id=inspector_id,
                assigned_by=assigned_by,
                assigned_at=now,
            )
        )

    def add_assignment(self, assignment: SessionAssignment) -> None:
        self._conn.execute(
            """
            INSERT INTO session_assignment
              (session_id, inspector_id, assigned_by, assigned_at, revoked_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id, inspector_id) DO UPDATE SET
              assigned_by = excluded.assigned_by,
              assigned_at = excluded.assigned_at,
              revoked_at = NULL
            """,
            (
                str(assignment.session_id),
                str(assignment.inspector_id),
                str(assignment.assigned_by),
                to_iso(assignment.assigned_at),
                to_iso(assignment.revoked_at) if assignment.revoked_at else None,
            ),
        )

    def remove_assignment(
        self, session_id: EventSessionId, inspector_id: UserId, now: datetime
    ) -> None:
        self._conn.execute(
            """
            UPDATE session_assignment
               SET revoked_at = ?
             WHERE session_id = ? AND inspector_id = ? AND revoked_at IS NULL
            """,
            (to_iso(now), str(session_id), str(inspector_id)),
        )


def _paging(page: PageRequest) -> tuple[int, int]:
    return max(page.page, 1), max(page.size, 1)


def _to_application(row: sqlite3.Row) -> OrganizerApplication:
    return OrganizerApplication(
        id=row["id"],
        applicant_id=UserId(row["applicant_id"]),
        reason=row["reason"],
        status=ApplicationStatus(row["status"]),
        submitted_at=from_iso(row["submitted_at"]),
        reviewed_by=UserId(row["reviewed_by"]) if row["reviewed_by"] else None,
        review_note=row["review_note"],
        reviewed_at=from_iso(row["reviewed_at"]) if row["reviewed_at"] else None,
    )
