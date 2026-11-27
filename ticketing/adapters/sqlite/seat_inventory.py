"""场次名额账本：唯一写入 booked_count / next_waitlist_no / sold_count 的适配器。"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ticketing.shared.dto import SeatClaim, SeatSnapshot
from ticketing.shared.errors import NotFoundError
from ticketing.shared.timeutil import from_iso
from ticketing.shared.types import (
    EventSessionId,
    SeatClaimReason,
    TicketTypeId,
)


class SqliteSeatInventory:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def claim(
        self, session_id: EventSessionId, ticket_type_id: TicketTypeId, now: datetime
    ) -> SeatClaim:
        session = self._session_row(session_id)
        if session is None:
            raise NotFoundError("场次不存在")
        if self._is_closed(session, now):
            return SeatClaim(False, SeatClaimReason.SESSION_CLOSED, ticket_type_id)
        if self._ticket_row(session_id, ticket_type_id) is None:
            raise NotFoundError("票种不存在")

        seat = self._conn.execute(
            """
            UPDATE event_session
               SET booked_count = booked_count + 1, version = version + 1
             WHERE id = ? AND booked_count < capacity
            RETURNING booked_count
            """,
            (str(session_id),),
        ).fetchone()
        if seat is None:
            return self._waitlist(session_id, ticket_type_id, SeatClaimReason.SESSION_FULL)

        sold = self._conn.execute(
            """
            UPDATE ticket_type
               SET sold_count = sold_count + 1
             WHERE id = ? AND session_id = ? AND sold_count < quota
            """,
            (str(ticket_type_id), str(session_id)),
        )
        if sold.rowcount != 1:
            self._conn.execute(
                """
                UPDATE event_session
                   SET booked_count = booked_count - 1, version = version + 1
                 WHERE id = ?
                """,
                (str(session_id),),
            )
            return self._waitlist(
                session_id, ticket_type_id, SeatClaimReason.TICKET_TYPE_FULL
            )
        return SeatClaim(
            True, SeatClaimReason.GRANTED, ticket_type_id, seat_no=seat["booked_count"]
        )

    def release(
        self, session_id: EventSessionId, ticket_type_id: TicketTypeId
    ) -> bool:
        released = self._conn.execute(
            """
            UPDATE event_session
               SET booked_count = booked_count - 1, version = version + 1
             WHERE id = ? AND booked_count > 0
            """,
            (str(session_id),),
        )
        if released.rowcount != 1:
            return False
        sold = self._conn.execute(
            """
            UPDATE ticket_type
               SET sold_count = sold_count - 1
             WHERE id = ? AND session_id = ? AND sold_count > 0
            """,
            (str(ticket_type_id), str(session_id)),
        )
        if sold.rowcount != 1:
            self._conn.execute(
                """
                UPDATE event_session
                   SET booked_count = booked_count + 1, version = version + 1
                 WHERE id = ?
                """,
                (str(session_id),),
            )
            return False
        return True

    def reserve_for_promotion(
        self,
        session_id: EventSessionId,
        outgoing_ticket_type_id: TicketTypeId,
        incoming_ticket_type_id: TicketTypeId,
        outgoing_seat_no: int,
        now: datetime,
    ) -> SeatClaim:
        session = self._session_row(session_id)
        if session is None:
            raise NotFoundError("场次不存在")
        if self._is_closed(session, now):
            return SeatClaim(
                False, SeatClaimReason.SESSION_CLOSED, incoming_ticket_type_id
            )
        if outgoing_ticket_type_id != incoming_ticket_type_id:
            incoming = self._conn.execute(
                """
                UPDATE ticket_type
                   SET sold_count = sold_count + 1
                 WHERE id = ? AND session_id = ? AND sold_count < quota
                """,
                (str(incoming_ticket_type_id), str(session_id)),
            )
            if incoming.rowcount != 1:
                return SeatClaim(
                    False, SeatClaimReason.TICKET_TYPE_FULL, incoming_ticket_type_id
                )
            outgoing = self._conn.execute(
                """
                UPDATE ticket_type
                   SET sold_count = sold_count - 1
                 WHERE id = ? AND session_id = ? AND sold_count > 0
                """,
                (str(outgoing_ticket_type_id), str(session_id)),
            )
            if outgoing.rowcount != 1:
                self._conn.execute(
                    """
                    UPDATE ticket_type
                       SET sold_count = sold_count - 1
                     WHERE id = ? AND session_id = ? AND sold_count > 0
                    """,
                    (str(incoming_ticket_type_id), str(session_id)),
                )
                return SeatClaim(
                    False,
                    SeatClaimReason.CANDIDATE_CHANGED,
                    incoming_ticket_type_id,
                )
        return SeatClaim(
            True,
            SeatClaimReason.GRANTED,
            incoming_ticket_type_id,
            seat_no=outgoing_seat_no,
        )

    def resize(self, session_id: EventSessionId, new_capacity: int) -> bool:
        cursor = self._conn.execute(
            """
            UPDATE event_session
               SET capacity = ?, version = version + 1
             WHERE id = ? AND ? >= booked_count
            """,
            (new_capacity, str(session_id), new_capacity),
        )
        return cursor.rowcount == 1

    def reset(self, session_id: EventSessionId) -> None:
        self._conn.execute(
            """
            UPDATE event_session
               SET booked_count = 0, version = version + 1
             WHERE id = ?
            """,
            (str(session_id),),
        )
        self._conn.execute(
            "UPDATE ticket_type SET sold_count = 0 WHERE session_id = ?",
            (str(session_id),),
        )

    def snapshot(self, session_id: EventSessionId) -> SeatSnapshot:
        session = self._session_row(session_id)
        if session is None:
            raise NotFoundError("场次不存在")
        tickets = self._conn.execute(
            "SELECT id, sold_count FROM ticket_type WHERE session_id = ?",
            (str(session_id),),
        ).fetchall()
        return SeatSnapshot(
            session_id=session_id,
            capacity=session["capacity"],
            booked=session["booked_count"],
            waitlist_count=self._waitlist_count(session_id),
            ticket_sold={
                TicketTypeId(row["id"]): row["sold_count"] for row in tickets
            },
        )

    def _session_row(self, session_id: EventSessionId) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM event_session WHERE id = ?", (str(session_id),)
        ).fetchone()

    def _ticket_row(
        self, session_id: EventSessionId, ticket_type_id: TicketTypeId
    ) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM ticket_type WHERE id = ? AND session_id = ?",
            (str(ticket_type_id), str(session_id)),
        ).fetchone()

    def _waitlist(
        self,
        session_id: EventSessionId,
        ticket_type_id: TicketTypeId,
        reason: SeatClaimReason,
    ) -> SeatClaim:
        row = self._conn.execute(
            """
            UPDATE event_session
               SET next_waitlist_no = next_waitlist_no + 1, version = version + 1
             WHERE id = ?
            RETURNING next_waitlist_no
            """,
            (str(session_id),),
        ).fetchone()
        return SeatClaim(
            False, reason, ticket_type_id, waitlist_no=row["next_waitlist_no"]
        )

    @staticmethod
    def _is_closed(session: sqlite3.Row, now: datetime) -> bool:
        if session["settled_at"] is not None:
            return True
        return now > from_iso(session["end_at"])

    def _waitlist_count(self, session_id: EventSessionId) -> int:
        table = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'registration'"
        ).fetchone()
        if table is None:
            return 0
        return self._conn.execute(
            """
            SELECT COUNT(*) FROM registration
             WHERE session_id = ? AND status = 'waitlisted'
            """,
            (str(session_id),),
        ).fetchone()[0]
