"""报表只读投影：名单与容量/参与率统计。"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ticketing.registration.policies import ParticipationRatePolicy
from ticketing.shared.dto import (
    EventStats,
    PlatformStats,
    RosterRow,
    SessionStats,
)
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    RegistrationId,
    RegistrationStatus,
)


class SqliteReportingReadPort:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._rate = ParticipationRatePolicy()

    def roster_rows(self, event_id: EventId) -> list[RosterRow]:
        rows = self._conn.execute(
            """
            SELECT r.id, u.display_name, u.phone, r.status, t.name AS ticket_type,
                   r.session_id, r.waitlist_no, c.checked_in_at
              FROM registration r
              JOIN app_user u ON u.id = r.participant_id
              JOIN ticket_type t ON t.id = r.ticket_type_id
              LEFT JOIN check_in c ON c.registration_id = r.id
             WHERE r.event_id = ?
             ORDER BY r.session_id, r.created_at
            """,
            (str(event_id),),
        ).fetchall()
        return [
            RosterRow(
                registration_id=RegistrationId(row["id"]),
                participant_name=row["display_name"],
                phone=row["phone"],
                status=RegistrationStatus(row["status"]),
                ticket_type=row["ticket_type"],
                session_id=EventSessionId(row["session_id"]),
                waitlist_no=row["waitlist_no"],
                checked_in_at=(
                    from_iso(row["checked_in_at"])
                    if row["checked_in_at"]
                    else None
                ),
            )
            for row in rows
        ]

    def session_stats(self, session_id: EventSessionId) -> SessionStats | None:
        session = self._conn.execute(
            "SELECT capacity, booked_count FROM event_session WHERE id = ?",
            (str(session_id),),
        ).fetchone()
        if session is None:
            return None
        counts = self._counts(session_id)
        checked_in = counts.get(RegistrationStatus.CHECKED_IN.value, 0)
        absent = counts.get(RegistrationStatus.ABSENT.value, 0)
        registered = counts.get(RegistrationStatus.REGISTERED.value, 0)
        waitlisted = counts.get(RegistrationStatus.WAITLISTED.value, 0)
        return SessionStats(
            session_id=session_id,
            capacity=session["capacity"],
            booked=session["booked_count"],
            remaining=session["capacity"] - session["booked_count"],
            waitlisted=waitlisted,
            checked_in=checked_in,
            absent=absent,
            participation_rate=self._rate.compute(
                checked_in, registered + checked_in + absent
            ),
        )

    def event_stats(self, event_id: EventId) -> EventStats:
        session_rows = self._conn.execute(
            "SELECT id FROM event_session WHERE event_id = ? ORDER BY start_at",
            (str(event_id),),
        ).fetchall()
        stats = [
            value
            for value in (
                self.session_stats(EventSessionId(row["id"]))
                for row in session_rows
            )
            if value is not None
        ]
        total_booked = sum(item.booked for item in stats)
        total_checked_in = sum(item.checked_in for item in stats)
        total_absent = sum(item.absent for item in stats)
        total_registered = total_booked - total_checked_in - total_absent
        return EventStats(
            event_id=event_id,
            sessions=stats,
            total_capacity=sum(item.capacity for item in stats),
            total_booked=total_booked,
            total_remaining=sum(item.remaining for item in stats),
            total_waitlisted=sum(item.waitlisted for item in stats),
            total_checked_in=total_checked_in,
            total_absent=total_absent,
            participation_rate=self._rate.compute(
                total_checked_in,
                total_registered + total_checked_in + total_absent,
            ),
        )

    def platform_stats(
        self, from_at: datetime, to_at: datetime
    ) -> PlatformStats:
        activities = self._conn.execute(
            "SELECT COUNT(*) FROM event WHERE created_at >= ? AND created_at <= ?",
            (to_iso(from_at), to_iso(to_at)),
        ).fetchone()[0]
        registrations = self._conn.execute(
            """
            SELECT COUNT(*) FROM registration
             WHERE created_at >= ? AND created_at <= ?
            """,
            (to_iso(from_at), to_iso(to_at)),
        ).fetchone()[0]
        checked_in = self._conn.execute(
            """
            SELECT COUNT(*) FROM registration
             WHERE created_at >= ? AND created_at <= ? AND status = 'checked_in'
            """,
            (to_iso(from_at), to_iso(to_at)),
        ).fetchone()[0]
        effective = self._conn.execute(
            """
            SELECT COUNT(*) FROM registration
             WHERE created_at >= ? AND created_at <= ?
               AND status IN ('registered','checked_in','absent')
            """,
            (to_iso(from_at), to_iso(to_at)),
        ).fetchone()[0]
        return PlatformStats(
            from_at=from_at,
            to_at=to_at,
            activities=activities,
            registrations=registrations,
            checked_in=checked_in,
            participation_rate=self._rate.compute(checked_in, effective),
        )

    def _counts(self, session_id: EventSessionId) -> dict[str, int]:
        rows = self._conn.execute(
            """
            SELECT status, COUNT(*) AS total FROM registration
             WHERE session_id = ?
             GROUP BY status
            """,
            (str(session_id),),
        ).fetchall()
        return {row["status"]: row["total"] for row in rows}
