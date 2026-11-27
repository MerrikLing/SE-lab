"""报名与签到仓储：乐观锁 version，签到随报名级联保存。"""

from __future__ import annotations

import sqlite3
from typing import Collection, Sequence

from ticketing.registration.domain import CheckIn, Registration
from ticketing.shared.errors import ConcurrencyConflict, ConflictError
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import (
    CheckInMethod,
    EventId,
    EventSessionId,
    PaymentStatus,
    RegistrationId,
    RegistrationStatus,
    TicketTypeId,
    UserId,
)

_ACTIVE = (
    RegistrationStatus.WAITLISTED,
    RegistrationStatus.REGISTERED,
    RegistrationStatus.CHECKED_IN,
    RegistrationStatus.ABSENT,
)
_SELECT = """
SELECT r.*, c.id AS check_in_id, c.inspector_id AS check_in_inspector,
       c.checked_in_at AS check_in_at, c.method AS check_in_method,
       c.note AS check_in_note
  FROM registration r
  LEFT JOIN check_in c ON c.registration_id = r.id
"""


class SqliteRegistrationRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self, registration_id: RegistrationId) -> Registration | None:
        row = self._conn.execute(
            f"{_SELECT} WHERE r.id = ?", (str(registration_id),)
        ).fetchone()
        return _to_registration(row) if row else None

    def get_for_update(
        self, registration_id: RegistrationId
    ) -> Registration | None:
        return self.get(registration_id)

    def add(self, registration: Registration) -> None:
        try:
            self._conn.execute(
                """
                INSERT INTO registration
                  (id, event_id, session_id, ticket_type_id, participant_id,
                   purchaser_id, status, waitlist_no, seat_no, payment_status,
                   payment_ref, qr_nonce, created_at, updated_at, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(registration.id),
                    str(registration.event_id),
                    str(registration.session_id),
                    str(registration.ticket_type_id),
                    str(registration.participant_id),
                    str(registration.purchaser_id),
                    registration.status.value,
                    registration.waitlist_no,
                    registration.seat_no,
                    registration.payment_status.value,
                    registration.payment_ref,
                    registration.qr_nonce,
                    to_iso(registration.created_at),
                    to_iso(registration.updated_at),
                    registration.version,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("已有有效报名或报名数据冲突") from exc

    def save(self, registration: Registration) -> None:
        cursor = self._conn.execute(
            """
            UPDATE registration
               SET status = ?, waitlist_no = ?, seat_no = ?,
                   payment_status = ?, payment_ref = ?, qr_nonce = ?,
                   updated_at = ?, version = version + 1
             WHERE id = ? AND version = ?
            """,
            (
                registration.status.value,
                registration.waitlist_no,
                registration.seat_no,
                registration.payment_status.value,
                registration.payment_ref,
                registration.qr_nonce,
                to_iso(registration.updated_at),
                str(registration.id),
                registration.version,
            ),
        )
        if cursor.rowcount != 1:
            raise ConcurrencyConflict("报名数据已被其他操作修改")
        registration.version += 1
        if registration.check_in is not None:
            self._conn.execute(
                """
                INSERT INTO check_in
                  (id, registration_id, inspector_id, checked_in_at, method, note)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(registration_id) DO NOTHING
                """,
                (
                    registration.check_in.id,
                    str(registration.id),
                    str(registration.check_in.inspector_id),
                    to_iso(registration.check_in.checked_in_at),
                    registration.check_in.method.value,
                    registration.check_in.note,
                ),
            )

    def find_active(
        self, session_id: EventSessionId, participant_id: UserId
    ) -> Registration | None:
        row = self._conn.execute(
            f"""
            {_SELECT}
             WHERE r.session_id = ? AND r.participant_id = ?
               AND r.status IN ('waitlisted','registered','checked_in','absent')
             ORDER BY r.created_at DESC
             LIMIT 1
            """,
            (str(session_id), str(participant_id)),
        ).fetchone()
        return _to_registration(row) if row else None

    def list_by_session(
        self,
        session_id: EventSessionId,
        statuses: Collection[RegistrationStatus] | None = None,
    ) -> Sequence[Registration]:
        return self._list("r.session_id = ?", [str(session_id)], statuses)

    def list_by_event(
        self,
        event_id: EventId,
        statuses: Collection[RegistrationStatus] | None = None,
    ) -> Sequence[Registration]:
        return self._list("r.event_id = ?", [str(event_id)], statuses)

    def list_by_participant(
        self, participant_id: UserId
    ) -> Sequence[Registration]:
        return self._list("r.participant_id = ?", [str(participant_id)], None)

    def list_by_purchaser(
        self, purchaser_id: UserId
    ) -> Sequence[Registration]:
        return self._list("r.purchaser_id = ?", [str(purchaser_id)], None)

    def next_waitlist_candidates(
        self,
        session_id: EventSessionId,
        after_waitlist_no: int | None = None,
        limit: int = 50,
    ) -> Sequence[Registration]:
        clause = "r.session_id = ? AND r.status = 'waitlisted'"
        params: list[object] = [str(session_id)]
        if after_waitlist_no is not None:
            clause += " AND r.waitlist_no > ?"
            params.append(after_waitlist_no)
        rows = self._conn.execute(
            f"""
            {_SELECT} WHERE {clause}
             ORDER BY r.waitlist_no
             LIMIT ?
            """,
            [*params, max(limit, 1)],
        ).fetchall()
        return [_to_registration(row) for row in rows]

    def count_active(self, session_id: EventSessionId) -> int:
        placeholders = ",".join("?" for _ in _ACTIVE)
        return self._conn.execute(
            f"""
            SELECT COUNT(*) FROM registration
             WHERE session_id = ? AND status IN ({placeholders})
            """,
            (str(session_id), *(status.value for status in _ACTIVE)),
        ).fetchone()[0]

    def exists_checked_in(
        self, session_id: EventSessionId, participant_id: UserId
    ) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM registration
             WHERE session_id = ? AND participant_id = ? AND status = 'checked_in'
            """,
            (str(session_id), str(participant_id)),
        ).fetchone()
        return row is not None

    def _list(
        self, where: str, params: list[object], statuses
    ) -> list[Registration]:
        if statuses:
            placeholders = ",".join("?" for _ in statuses)
            where += f" AND r.status IN ({placeholders})"
            params = [*params, *(status.value for status in statuses)]
        rows = self._conn.execute(
            f"{_SELECT} WHERE {where} ORDER BY r.created_at, r.id", params
        ).fetchall()
        return [_to_registration(row) for row in rows]


def _to_registration(row: sqlite3.Row) -> Registration:
    check_in = None
    if row["check_in_id"] is not None:
        check_in = CheckIn(
            id=row["check_in_id"],
            registration_id=RegistrationId(row["id"]),
            inspector_id=UserId(row["check_in_inspector"]),
            checked_in_at=from_iso(row["check_in_at"]),
            method=CheckInMethod(row["check_in_method"]),
            note=row["check_in_note"],
        )
    return Registration(
        id=RegistrationId(row["id"]),
        event_id=EventId(row["event_id"]),
        session_id=EventSessionId(row["session_id"]),
        ticket_type_id=TicketTypeId(row["ticket_type_id"]),
        participant_id=UserId(row["participant_id"]),
        purchaser_id=UserId(row["purchaser_id"]),
        status=RegistrationStatus(row["status"]),
        waitlist_no=row["waitlist_no"],
        seat_no=row["seat_no"],
        payment_status=PaymentStatus(row["payment_status"]),
        payment_ref=row["payment_ref"],
        qr_nonce=row["qr_nonce"],
        check_in=check_in,
        created_at=from_iso(row["created_at"]),
        updated_at=from_iso(row["updated_at"]),
        version=row["version"],
    )
